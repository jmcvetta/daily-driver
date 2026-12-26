use rmb::examination::{NativeError, NativeSource};
use rmb::github::{Access, Client};
use serde_json::{Value, json};
use std::{
    path::Path,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread::{self, JoinHandle},
    time::Duration,
};
use tempfile::TempDir;
use tiny_http::{Header, Method, Response, Server};

pub const H1: &str = "1111111111111111111111111111111111111111";
pub const H2: &str = "2222222222222222222222222222222222222222";
pub const B1: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
pub const B2: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
pub const REPO: &str = "acme/widgets";

#[derive(Clone, Debug)]
pub struct RequestRecord {
    pub method: String,
    pub url: String,
    pub body: Value,
    pub if_none_match: Option<String>,
}

pub struct MockReply {
    pub status: u16,
    pub body: Value,
    pub headers: Vec<(String, String)>,
}

impl MockReply {
    pub fn ok(body: Value) -> Self {
        Self { status: 200, body, headers: Vec::new() }
    }

    pub fn status(status: u16, body: Value) -> Self {
        Self { status, body, headers: Vec::new() }
    }

    pub fn with_header(mut self, name: &str, value: &str) -> Self {
        self.headers.push((name.to_owned(), value.to_owned()));
        self
    }

    pub fn paged(self, root: &str, req_url: &str, next_page: u32) -> Self {
        let link = format!("<{}>; rel=\"next\"", next_page_url(root, req_url, next_page));
        self.with_header("Link", &link)
    }
}

pub fn next_page_url(root: &str, req_url: &str, next_page: u32) -> String {
    let base = root.trim_end_matches('/');
    let parsed = url::Url::parse(&format!("{base}{req_url}")).unwrap();
    let pairs: Vec<(String, String)> = parsed
        .query_pairs()
        .filter(|(k, _)| k != "page")
        .map(|(k, v)| (k.into_owned(), v.into_owned()))
        .collect();
    let mut out = parsed.clone();
    out.query_pairs_mut().clear().extend_pairs(pairs).append_pair("page", &next_page.to_string());
    out.to_string()
}

pub fn query_param(req_url: &str, key: &str) -> Option<String> {
    url::Url::parse(&format!("http://local{req_url}"))
        .ok()?
        .query_pairs()
        .find(|(k, _)| k == key)
        .map(|(_, v)| v.into_owned())
}

pub fn query_page(req_url: &str) -> u32 {
    query_param(req_url, "page").and_then(|v| v.parse().ok()).unwrap_or(1)
}

pub struct MockGitHub {
    pub root: String,
    pub state: TempDir,
    log: Arc<Mutex<Vec<RequestRecord>>>,
    stop: Arc<AtomicBool>,
    worker: Option<JoinHandle<()>>,
}

type Router = Box<dyn FnMut(&str, &RequestRecord) -> MockReply + Send>;

impl MockGitHub {
    pub fn new<F>(router: F) -> Self
    where
        F: FnMut(&str, &RequestRecord) -> MockReply + Send + 'static,
    {
        let server = Arc::new(Server::http("127.0.0.1:0").unwrap());
        let root = format!("http://{}/", server.server_addr());
        let log = Arc::new(Mutex::new(Vec::new()));
        let stop = Arc::new(AtomicBool::new(false));
        let router: Arc<Mutex<Router>> = Arc::new(Mutex::new(Box::new(router)));
        let thread_root = root.clone();
        let worker = {
            let server = server.clone();
            let log = log.clone();
            let stop = stop.clone();
            let router = router.clone();
            thread::spawn(move || {
                while !stop.load(Ordering::SeqCst) {
                    match server.recv_timeout(Duration::from_millis(25)) {
                        Ok(Some(req)) => serve_one(req, &thread_root, &log, &router),
                        Ok(None) => (),
                        Err(_) => break,
                    }
                }
            })
        };
        Self {
            root,
            state: tempfile::tempdir().unwrap(),
            log,
            stop,
            worker: Some(worker),
        }
    }

    pub fn access(&self) -> Access {
        Access::new(
            &self.root,
            "alice".to_owned(),
            "read".to_owned(),
            "synthetic-secret".to_owned(),
        )
        .unwrap()
    }

    pub fn client(&self) -> Client {
        self.client_with_timeout(2000)
    }

    pub fn client_with_timeout(&self, ms: u64) -> Client {
        Client::new(self.access(), self.state.path(), Duration::from_millis(ms))
    }

    pub fn requests(&self) -> Vec<RequestRecord> {
        self.log.lock().unwrap().clone()
    }

    pub fn clear_log(&self) {
        self.log.lock().unwrap().clear();
    }

    pub fn count_containing(&self, needle: &str) -> usize {
        self.log.lock().unwrap().iter().filter(|r| r.url.contains(needle)).count()
    }

    /// Source mutations plus non-GraphQL POSTs; GraphQL bodies must be `query` only.
    pub fn source_mutations(&self) -> usize {
        self.log
            .lock()
            .unwrap()
            .iter()
            .filter(|r| !is_read_request(r))
            .count()
    }

    /// Verify all recorded GraphQL queries are non-mutating query operations.
    pub fn assert_graphql_queries_only(&self) {
        for record in self.requests() {
            if record.url == "/graphql" {
                let query = record.body["query"].as_str().unwrap_or_default();
                assert!(query.trim_start().starts_with("query "), "non-query GraphQL: {query}");
            }
        }
    }
}

fn is_read_request(record: &RequestRecord) -> bool {
    if record.url != "/graphql" {
        return record.method == "GET";
    }
    record.body["query"].as_str().is_some_and(|q| q.trim_start().starts_with("query "))
}

fn serve_one(
    mut req: tiny_http::Request,
    root: &str,
    log: &Arc<Mutex<Vec<RequestRecord>>>,
    router: &Arc<Mutex<Router>>,
) {
    let if_none_match = req
        .headers()
        .iter()
        .find(|h| h.field.equiv("if-none-match"))
        .map(|h| h.value.to_string());
    let method = req.method().as_str().to_owned();
    let url = req.url().to_owned();
    let mut text = String::new();
    if method != Method::Get.as_str() {
        let _ = req.as_reader().read_to_string(&mut text);
    }
    let record = RequestRecord {
        method,
        url,
        body: serde_json::from_str(&text).unwrap_or(Value::Null),
        if_none_match,
    };
    log.lock().unwrap().push(record.clone());
    let reply = (router.lock().unwrap())(root, &record);
    let mut response = Response::from_string(reply.body.to_string()).with_status_code(reply.status);
    for (name, value) in reply.headers {
        response.add_header(Header::from_bytes(name.as_bytes(), value.as_bytes()).unwrap());
    }
    let _ = req.respond(response);
}

impl Drop for MockGitHub {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

fn run_model_sink(server: &Server, stop: &AtomicBool, count: &AtomicUsize) {
    while !stop.load(Ordering::SeqCst) {
        let Ok(received) = server.recv_timeout(Duration::from_millis(25)) else { break };
        if let Some(req) = received {
            count.fetch_add(1, Ordering::SeqCst);
            let _ = req.respond(Response::from_string("{}").with_status_code(500));
        }
    }
}

/// Loopback HTTP sink that counts requests, standing in for a model endpoint.
pub struct ModelSink {
    stop: Arc<AtomicBool>,
    count: Arc<AtomicUsize>,
    worker: Option<JoinHandle<()>>,
}

impl ModelSink {
    pub fn new() -> Self {
        let server = Arc::new(Server::http("127.0.0.1:0").unwrap());
        let stop = Arc::new(AtomicBool::new(false));
        let count = Arc::new(AtomicUsize::new(0));
        let worker = {
            let server = server.clone();
            let stop = stop.clone();
            let count = count.clone();
            thread::spawn(move || run_model_sink(&server, &stop, &count))
        };
        Self { stop, count, worker: Some(worker) }
    }

    pub fn count(&self) -> usize {
        self.count.load(Ordering::SeqCst)
    }
}

impl Drop for ModelSink {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

pub struct CountingNative {
    jobs: Mutex<Option<Result<Value, NativeError>>>,
    services: Mutex<Option<Result<Value, NativeError>>>,
    pub session: Option<String>,
    max_running: Mutex<Option<u64>>,
    job_results: Mutex<Vec<Value>>,
    job_calls: AtomicUsize,
    service_calls: AtomicUsize,
}

impl CountingNative {
    pub fn new(jobs: Option<Value>, services: Option<Value>) -> Self {
        Self {
            jobs: Mutex::new(jobs.map(Ok)),
            services: Mutex::new(services.map(Ok)),
            session: None,
            max_running: Mutex::new(Some(4)),
            job_results: Mutex::new(Vec::new()),
            job_calls: AtomicUsize::new(0),
            service_calls: AtomicUsize::new(0),
        }
    }

    pub fn set_max_running(&self, value: Option<u64>) {
        *self.max_running.lock().unwrap() = value;
    }

    pub fn set_job_results(&self, values: Vec<Value>) {
        *self.job_results.lock().unwrap() = values;
    }

    pub fn with_session(mut self, session: &str) -> Self {
        self.session = Some(session.to_owned());
        self
    }

    pub fn set_jobs(&self, jobs: Option<Value>) {
        *self.jobs.lock().unwrap() = jobs.map(Ok);
    }

    pub fn set_services(&self, services: Option<Value>) {
        *self.services.lock().unwrap() = services.map(Ok);
    }

    pub fn fail_jobs(&self) {
        *self.jobs.lock().unwrap() = Some(Err(NativeError::Unavailable));
    }

    pub fn fail_services(&self) {
        *self.services.lock().unwrap() = Some(Err(NativeError::Unavailable));
    }

    pub fn calls(&self) -> (usize, usize) {
        (
            self.job_calls.load(Ordering::SeqCst),
            self.service_calls.load(Ordering::SeqCst),
        )
    }

    pub fn total_calls(&self) -> usize {
        self.job_calls.load(Ordering::SeqCst) + self.service_calls.load(Ordering::SeqCst)
    }
}

impl NativeSource for CountingNative {
    fn jobs(&self) -> Result<Value, NativeError> {
        self.job_calls.fetch_add(1, Ordering::SeqCst);
        self.jobs.lock().unwrap().clone().unwrap_or(Err(NativeError::Unavailable))
    }

    fn services(&self) -> Result<Value, NativeError> {
        self.service_calls.fetch_add(1, Ordering::SeqCst);
        self.services.lock().unwrap().clone().unwrap_or(Err(NativeError::Unavailable))
    }

    fn session_id(&self) -> Option<String> {
        self.session.clone()
    }

    fn max_running(&self) -> Option<u64> {
        *self.max_running.lock().unwrap()
    }

    fn job_results(&self) -> Vec<Value> {
        self.job_results.lock().unwrap().clone()
    }
}

pub fn dir_is_private(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(path).unwrap().permissions().mode() & 0o077 == 0
}

pub fn graph_envelope(data: Value) -> MockReply {
    MockReply::ok(json!({"data": data}))
}

pub fn check_row(id: u64, name: &str, status: &str, conclusion: Value, sha: &str) -> Value {
    json!({
        "id": id, "name": name, "status": status, "conclusion": conclusion, "head_sha": sha,
        "output": {"title": "summary-title", "summary": "failure-detail-text"},
        "details_url": format!("https://example.invalid/check/{id}")
    })
}

pub fn run_row(id: u64, workflow_id: u64, name: &str, attempt: u64, status: &str, conclusion: Value, sha: &str) -> Value {
    json!({
        "id": id, "workflow_id": workflow_id, "name": name, "run_attempt": attempt,
        "status": status, "conclusion": conclusion, "head_sha": sha,
        "event": "pull_request",
        "check_suite_url": format!("https://api.github.com/repos/acme/widgets/check-suites/{}", 900_000 + id),
        "path": format!(".github/workflows/{name}.yml@refs/heads/main"),
        "html_url": format!("https://example.invalid/run/{id}")
    })
}

