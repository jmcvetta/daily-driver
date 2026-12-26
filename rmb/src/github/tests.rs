use super::*;
use serde_json::json;
use std::{collections::VecDeque, fs, os::unix::fs::PermissionsExt, sync::mpsc, thread};
use tempfile::TempDir;
use tiny_http::{Header, Response, Server};

const FIRST: &str = "0000000000000000000000000000000000000001";
const SECOND: &str = "0000000000000000000000000000000000000002";
const DATE: &str = "2026-01-01T00:00:00Z";
const TAG: &str = "\"first\"";

type Handler = Box<dyn FnOnce(tiny_http::Request) + Send>;
type RecordedRequest = (String, Option<String>);

struct Endpoint {
    state: TempDir,
    root: String,
    server: Arc<Server>,
    queue: Arc<Mutex<VecDeque<Handler>>>,
    requests: Arc<Mutex<Vec<RecordedRequest>>>,
    worker: Option<thread::JoinHandle<()>>,
}

fn capture(req: &tiny_http::Request) -> RecordedRequest {
    let header = |name| {
        req.headers()
            .iter()
            .find(|h| h.field.equiv(name))
            .map(|h| h.value.to_string())
    };
    assert_eq!(
        header("Authorization").as_deref(),
        Some("Bearer synthetic-secret")
    );
    (req.url().to_owned(), header("If-None-Match"))
}

impl Endpoint {
    fn new() -> Self {
        let server = Arc::new(Server::http("127.0.0.1:0").unwrap());
        let root = format!("http://{}/", server.server_addr());
        let queue = Arc::new(Mutex::new(VecDeque::<Handler>::new()));
        let requests = Arc::new(Mutex::new(Vec::new()));
        let worker = {
            let server = server.clone();
            let queue = queue.clone();
            let requests = requests.clone();
            thread::spawn(move || {
                while let Ok(req) = server.recv() {
                    requests.lock().unwrap().push(capture(&req));
                    let handler = queue
                        .lock()
                        .unwrap()
                        .pop_front()
                        .expect("unexpected GitHub request");
                    handler(req);
                }
            })
        };
        Self {
            state: tempfile::tempdir().unwrap(),
            root,
            server,
            queue,
            requests,
            worker: Some(worker),
        }
    }

    fn client(&self) -> Client {
        self.scoped("alice", "read", 3000)
    }

    fn scoped(&self, identity: &str, scope: &str, ms: u64) -> Client {
        let access = Access::new(
            &self.root,
            identity.into(),
            scope.into(),
            "synthetic-secret".into(),
        )
        .unwrap();
        Client::new(access, self.state.path(), Duration::from_millis(ms))
    }

    fn handle(&self, handler: impl FnOnce(tiny_http::Request) + Send + 'static) {
        self.queue.lock().unwrap().push_back(Box::new(handler));
    }

    fn hold(&self) -> mpsc::Receiver<tiny_http::Request> {
        let (tx, rx) = mpsc::channel();
        self.handle(move |req| tx.send(req).unwrap());
        rx
    }

    fn respond(&self, status: u16, body: Value, headers: &[(&str, &str)]) {
        let mut response = Response::from_string(body.to_string()).with_status_code(status);
        for (name, value) in headers {
            response.add_header(Header::from_bytes(name.as_bytes(), value.as_bytes()).unwrap());
        }
        self.handle(move |req| req.respond(response).unwrap());
    }

    fn tip(&self, sha: &str) {
        let tag = if sha == FIRST { TAG } else { "\"second\"" };
        self.respond(200, branch(sha), &[("ETag", tag)]);
    }

    fn validators(&self, expected: &[Option<&str>]) {
        let requests = self.requests.lock().unwrap();
        assert_eq!(
            requests
                .iter()
                .map(|(_, tag)| tag.as_deref())
                .collect::<Vec<_>>(),
            expected
        );
    }
}

impl Drop for Endpoint {
    fn drop(&mut self) {
        self.server.unblock();
        let joined = self.worker.take().unwrap().join();
        if !thread::panicking() {
            joined.unwrap();
            assert!(
                self.queue.lock().unwrap().is_empty(),
                "missing GitHub request"
            );
        }
    }
}

fn branch(sha: &str) -> Value {
    json!({"commit":{"sha":sha},"body":"private-description"})
}
fn get(route: &str, projection: Projection) -> Request {
    Request::Get {
        repository: "a/b".into(),
        route: route.into(),
        version: "2022-11-28".into(),
        accept: "application/vnd.github+json".into(),
        projection,
    }
}
fn tip() -> Request {
    get("branches/main", Projection::Tip)
}
fn graph(n: u32) -> Request {
    Request::Graph {
        repository: "a/b".into(),
        operation: "Node".into(),
        query: "query Node($number: Int!) { issue(number:$number) { id } }".into(),
        variables: json!({"number":n}),
    }
}

#[test]
fn sessions_revalidate_replace_and_survive_cache_loss() {
    let endpoint = Endpoint::new();
    let a = endpoint.client();
    let b = endpoint.client();
    endpoint.tip(FIRST);
    assert_eq!(a.considerance().read(&tip()).unwrap()[0], FIRST);
    endpoint.respond(304, Value::Null, &[]);
    assert_eq!(b.considerance().read(&tip()).unwrap()[0], FIRST);
    drop(a);
    endpoint.tip(SECOND);
    assert_eq!(b.considerance().read(&tip()).unwrap()[0], SECOND);
    endpoint.respond(304, Value::Null, &[]);
    assert_eq!(b.considerance().read(&tip()).unwrap()[0], SECOND);
    let dir = &b.cache.0;
    assert_eq!(fs::metadata(dir).unwrap().permissions().mode() & 0o077, 0);
    let file = dir.join("github.sqlite3");
    assert_eq!(fs::metadata(&file).unwrap().permissions().mode() & 0o077, 0);
    fs::remove_file(file).unwrap();
    endpoint.respond(304, Value::Null, &[]);
    endpoint.tip(FIRST);
    assert_eq!(b.considerance().read(&tip()).unwrap()[0], FIRST);
    endpoint.validators(&[None, Some(TAG), Some(TAG), Some("\"second\""), None, None]);
}

#[test]
fn concurrent_replacement_cannot_repair_a_different_validator() {
    let endpoint = Endpoint::new();
    let a = endpoint.client();
    endpoint.tip(FIRST);
    a.considerance().read(&tip()).unwrap();
    thread::scope(|scope| {
        let hold = endpoint.hold();
        let first = scope.spawn(|| a.considerance().read(&tip()));
        let waiting = hold.recv_timeout(Duration::from_secs(3)).unwrap();
        endpoint.tip(SECOND);
        assert_eq!(
            endpoint.client().considerance().read(&tip()).unwrap()[0],
            SECOND
        );
        waiting
            .respond(
                Response::empty(304)
                    .with_header(Header::from_bytes("Cache-Control", "no-store").unwrap()),
            )
            .unwrap();
        assert_eq!(first.join().unwrap().unwrap()[0], FIRST);
    });
    endpoint.respond(304, Value::Null, &[]);
    assert_eq!(a.considerance().read(&tip()).unwrap()[0], SECOND);
    endpoint.validators(&[None, Some(TAG), Some(TAG), Some("\"second\"")]);
}

#[test]
fn graph_reuse_stops_at_the_pass_boundary() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    for owner in [&client, &client, &endpoint.client()] {
        endpoint.handle(|mut req| {
            assert_eq!(req.method().as_str(), "POST");
            let body: Value = serde_json::from_reader(req.as_reader()).unwrap();
            assert_eq!(body["operationName"], "Node");
            assert_eq!(body["variables"]["number"], 1);
            req.respond(Response::from_string(
                r#"{"data":{"issue":{"id":"private-graph"}}}"#,
            ))
            .unwrap();
        });
        let pass = owner.considerance();
        for _ in 0..2 {
            assert_eq!(
                pass.read(&graph(1)).unwrap()[0]["issue"]["id"],
                "private-graph"
            );
        }
    }
    endpoint.validators(&[None, None, None]);
    assert!(!client.cache.0.exists());
    let mut write = graph(1);
    if let Request::Graph { query, .. } = &mut write {
        *query = "mutation Node { update }".into();
    }
    assert_eq!(client.considerance().read(&write), Err(Gap::Invalid));
}

#[test]
fn ten_heads_share_one_tip_but_recheck_after_comparison() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    endpoint.tip(FIRST);
    let barrier = std::sync::Barrier::new(10);
    thread::scope(|scope| {
        for _ in 0..10 {
            scope.spawn(|| {
                barrier.wait();
                assert_eq!(pass.read(&tip()).unwrap()[0], FIRST);
            });
        }
    });
    let before = pass.read(&tip()).unwrap();
    for head in 0..10 {
        endpoint.respond(200, json!({"status":"ahead"}), &[]);
        let route = format!("compare/{FIRST}...head{head}");
        assert_eq!(
            pass.read(&get(&route, Projection::Json)).unwrap()[0]["status"],
            "ahead"
        );
        assert_eq!(
            endpoint.requests.lock().unwrap().last().unwrap().0,
            format!("/repos/a/b/{route}")
        );
    }
    endpoint.tip(SECOND);
    let after = pass.fresh(&tip()).unwrap();
    assert_ne!(before, after, "comparison is ineligible after a base move");
    assert_eq!(pass.read(&tip()).unwrap(), after);
    assert_eq!(endpoint.requests.lock().unwrap().len(), 12);
}

#[test]
fn access_and_representation_are_part_of_the_question() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    endpoint.tip(FIRST);
    pass.read(&tip()).unwrap();
    for (identity, scope) in [("bob", "read"), ("alice", "admin"), ("alice", "")] {
        let other = endpoint.scoped(identity, scope, 3000);
        let other_pass = other.considerance();
        endpoint.tip(SECOND);
        assert_eq!(other_pass.read(&tip()).unwrap()[0], SECOND);
        if scope.is_empty() {
            endpoint.tip(FIRST);
            assert_eq!(other_pass.read(&tip()).unwrap()[0], FIRST);
        }
    }
    for dimension in 0..5 {
        let mut changed = tip();
        if let Request::Get {
            repository,
            version,
            accept,
            route,
            ..
        } = &mut changed
        {
            match dimension {
                0 => *repository = "different/repo".into(),
                1 => *version = "different".into(),
                2 => *accept = "application/json".into(),
                3 => route.push_str("?filter=changed"),
                _ => route.push_str("?page=2"),
            }
        }
        endpoint.tip(SECOND);
        assert_eq!(pass.read(&changed).unwrap()[0], SECOND);
    }
    endpoint.validators(&[None; 10]);
}

#[test]
fn different_questions_do_not_join_a_pending_graph_query() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    thread::scope(|scope| {
        let held = endpoint.hold();
        let first = scope.spawn(|| pass.read(&graph(1)));
        let waiting = held.recv_timeout(Duration::from_secs(3)).unwrap();
        endpoint.respond(200, json!({"data":{"id":2}}), &[]);
        assert_eq!(pass.read(&graph(2)).unwrap()[0]["id"], 2);
        waiting
            .respond(Response::from_string(r#"{"data":{"id":1}}"#))
            .unwrap();
        assert_eq!(first.join().unwrap().unwrap()[0]["id"], 1);
        assert_eq!(pass.read(&graph(2)).unwrap()[0]["id"], 2);
    });
    endpoint.validators(&[None, None]);
}

#[test]
fn every_comment_page_is_revalidated_and_private_payloads_are_discarded() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let comments = get("issues/1/comments", Projection::Comments);
    let link = format!(
        "<{}repos/a/b/issues/1/comments?page=2>; rel=\"next\"",
        endpoint.root
    );
    let page = |id| json!([{"id":id, "updated_at":DATE, "body":"private-comment", "diff_hunk":"private-diff", "log":"private-log"}]);
    endpoint.respond(200, page(1), &[("ETag", TAG), ("Link", &link)]);
    endpoint.respond(200, page(2), &[("ETag", "\"2\"")]);
    assert_eq!(
        client.considerance().read(&comments).unwrap()[1][0]["id"],
        2
    );
    endpoint.respond(304, Value::Null, &[]);
    endpoint.respond(200, page(3), &[("ETag", "\"3\"")]);
    assert_eq!(
        client.considerance().read(&comments).unwrap()[1][0]["id"],
        3
    );
    endpoint.respond(304, Value::Null, &[]);
    endpoint.respond(404, Value::Null, &[]);
    assert_eq!(client.considerance().read(&comments), Err(Gap::Http(404)));
    endpoint.tip(FIRST);
    client.considerance().read(&tip()).unwrap();
    endpoint.validators(&[
        None,
        None,
        Some(TAG),
        Some("\"2\""),
        Some(TAG),
        Some("\"3\""),
        None,
    ]);
    let bytes = fs::read(client.cache.0.join("github.sqlite3")).unwrap();
    for secret in [
        "private-comment",
        "private-diff",
        "private-description",
        "private-log",
        "synthetic-secret",
    ] {
        assert!(!bytes.windows(secret.len()).any(|b| b == secret.as_bytes()));
    }
}

#[test]
fn incomplete_pagination_never_proves_a_collection() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let request = get("issues", Projection::Json);
    for link in [
        "</repos/a/b/issues?page=3>; rel=next",
        "</repos/a/b/issues?page=2>; rel=last",
        "<https://elsewhere.invalid/issues?page=2>; rel=next",
        "bad",
    ] {
        endpoint.respond(200, json!([{"id":1}]), &[("Link", link)]);
        assert_eq!(client.considerance().read(&request), Err(Gap::Incomplete));
    }
    endpoint.validators(&[None; 4]);
}

#[test]
fn completed_restricted_flight_is_not_joined_before_cleanup() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    // Pause in the exact interval between publishing a result and removing it.
    endpoint.respond(200, branch(FIRST), &[("Cache-Control", "no-store")]);
    let flight = Flight::default();
    let result = flight.get_or_init(|| client.fetch(&tip(), 0));
    assert_eq!(result.as_ref().unwrap().pages[0], FIRST);
    pass.flights.lock().unwrap().insert(tip(), (0, flight));
    endpoint.tip(SECOND);
    assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
    endpoint.validators(&[None, None]);
}

#[test]
fn unrelated_link_on_validation_does_not_hide_next_page() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let request = get("issues/1/comments?page=2", Projection::Comments);
    let next = "</repos/a/b/issues/1/comments?page=3>; rel=next";
    let prev = "</repos/a/b/issues/1/comments?page=1>; rel=prev";
    endpoint.respond(
        200,
        json!([{"id":1,"updated_at":DATE}]),
        &[("ETag", TAG), ("Link", next)],
    );
    endpoint.respond(200, json!([{"id":2,"updated_at":DATE}]), &[]);
    assert_eq!(client.considerance().read(&request).unwrap()[1][0]["id"], 2);
    endpoint.respond(304, Value::Null, &[("Link", prev)]);
    endpoint.respond(404, Value::Null, &[]);
    assert_eq!(client.considerance().read(&request), Err(Gap::Http(404)));
    endpoint.validators(&[None, None, Some(TAG), None]);
}

#[test]
fn successor_must_advance_without_changing_filters() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let request = get("issues?since=old&page=2", Projection::Json);
    for query in [
        "since=old",
        "since=new&page=3",
        "since=old&after=next",
        "since=old&page=3&page=4",
    ] {
        let link = format!("</repos/a/b/issues?{query}>; rel=next");
        endpoint.respond(200, json!([2]), &[("Link", &link)]);
        assert_eq!(client.considerance().read(&request), Err(Gap::Incomplete));
    }
    let cursor = get("issues?since=old&after=one", Projection::Json);
    endpoint.respond(
        200,
        json!([1]),
        &[("Link", "</repos/a/b/issues?since=old&after=two>; rel=next")],
    );
    endpoint.respond(200, json!([2]), &[]);
    assert_eq!(client.considerance().read(&cursor).unwrap()[1], json!([2]));
    endpoint.validators(&[None; 6]);
}

#[test]
fn no_store_prohibits_completed_reuse_and_missing_data_forces_a_normal_get() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    endpoint.respond(
        200,
        branch(FIRST),
        &[("ETag", TAG), ("Cache-Control", "private, no-store")],
    );
    assert_eq!(pass.read(&tip()).unwrap()[0], FIRST);
    endpoint.tip(SECOND);
    assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
    let db = rusqlite::Connection::open(client.cache.0.join("github.sqlite3")).unwrap();
    db.execute("UPDATE entries SET facts='null'", []).unwrap();
    endpoint.tip(FIRST);
    assert_eq!(pass.fresh(&tip()).unwrap()[0], FIRST);
    endpoint.validators(&[None, None, None]);
}

#[test]
fn interrupted_update_eviction_and_unavailable_cache_never_supply_old_evidence() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    endpoint.tip(FIRST);
    client.considerance().read(&tip()).unwrap();
    let file = client.cache.0.join("github.sqlite3");
    {
        let db = rusqlite::Connection::open(&file).unwrap();
        db.execute_batch("BEGIN; UPDATE entries SET etag='\"interrupted\"'")
            .unwrap();
        endpoint.respond(304, Value::Null, &[]);
        assert_eq!(client.considerance().read(&tip()).unwrap()[0], FIRST);
    }
    endpoint.respond(304, Value::Null, &[]);
    assert_eq!(client.considerance().read(&tip()).unwrap()[0], FIRST);
    endpoint.validators(&[None, Some(TAG), Some(TAG)]);
    for i in 0..cache::CAPACITY {
        endpoint.tip(FIRST);
        let other = get(&format!("branches/branch-{i}"), Projection::Tip);
        client.considerance().read(&other).unwrap();
    }
    endpoint.tip(SECOND);
    assert_eq!(client.considerance().read(&tip()).unwrap()[0], SECOND);
    assert!(
        endpoint
            .requests
            .lock()
            .unwrap()
            .last()
            .unwrap()
            .1
            .is_none()
    );
    fs::remove_file(&file).unwrap();
    fs::create_dir(&file).unwrap();
    endpoint.tip(FIRST);
    assert_eq!(client.considerance().read(&tip()).unwrap()[0], FIRST);
    assert!(
        endpoint
            .requests
            .lock()
            .unwrap()
            .last()
            .unwrap()
            .1
            .is_none()
    );
}

#[test]
fn errors_and_retry_limits_never_fall_back_to_a_cached_success() {
    let endpoint = Endpoint::new();
    endpoint.tip(FIRST);
    endpoint.client().considerance().read(&tip()).unwrap();
    let client = endpoint.client();
    endpoint.respond(401, Value::Null, &[]);
    assert_eq!(client.considerance().read(&tip()), Err(Gap::Http(401)));
    let stalled = endpoint.hold();
    assert_eq!(
        endpoint
            .scoped("alice", "read", 150)
            .considerance()
            .read(&tip()),
        Err(Gap::Transport)
    );
    drop(stalled.recv_timeout(Duration::from_secs(3)).unwrap());
    endpoint.respond(200, json!({"commit":{}}), &[]);
    assert_eq!(client.considerance().read(&tip()), Err(Gap::Incomplete));
    let reset = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .unwrap()
        .as_secs()
        + 180;
    endpoint.respond(
        429,
        Value::Null,
        &[
            ("Retry-After", "60"),
            ("X-RateLimit-Remaining", "0"),
            ("X-RateLimit-Reset", &reset.to_string()),
        ],
    );
    let deadline = SystemTime::UNIX_EPOCH + Duration::from_secs(reset);
    assert_eq!(
        client.considerance().read(&tip()),
        Err(Gap::Limited(deadline))
    );
    assert_eq!(
        client.considerance().fresh(&graph(1)),
        Err(Gap::Limited(deadline))
    );
    endpoint.validators(&[None, Some(TAG), Some(TAG), Some(TAG), Some(TAG)]);
}

#[test]
fn write_boundaries_fence_late_replies_and_dependent_reads() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    let ci = get("commits/old/check-runs", Projection::Json);
    endpoint.respond(200, json!({"state":"green"}), &[]);
    pass.read(&ci).unwrap();
    thread::scope(|scope| {
        let held = endpoint.hold();
        let before = scope.spawn(|| pass.read(&tip()));
        let pre = held.recv_timeout(Duration::from_secs(3)).unwrap();
        client.submitting();
        let held = endpoint.hold();
        let during = scope.spawn(|| pass.read(&tip()));
        let pending = held.recv_timeout(Duration::from_secs(3)).unwrap();
        for _ in 0..2 {
            endpoint.respond(200, json!({"state":"pending"}), &[]);
            assert_eq!(pass.read(&ci).unwrap()[0]["state"], "pending");
        }
        client.established();
        endpoint.tip(SECOND);
        assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
        for req in [pre, pending] {
            req.respond(
                Response::from_string(branch(FIRST).to_string())
                    .with_header(Header::from_bytes("ETag", TAG).unwrap()),
            )
            .unwrap();
        }
        assert_eq!(before.join().unwrap(), Err(Gap::Invalidated));
        assert_eq!(during.join().unwrap(), Err(Gap::Invalidated));
    });
    endpoint.respond(304, Value::Null, &[]);
    assert_eq!(pass.fresh(&tip()).unwrap()[0], SECOND);
    endpoint.respond(200, json!({"state":"red"}), &[]);
    assert_eq!(pass.read(&ci).unwrap()[0]["state"], "red");
    endpoint.validators(&[None, None, None, None, None, None, Some("\"second\""), None]);
}

#[test]
fn fresh_does_not_join_an_earlier_flight() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    thread::scope(|scope| {
        let held = endpoint.hold();
        let first = scope.spawn(|| pass.read(&tip()));
        let waiting = held.recv_timeout(Duration::from_secs(3)).unwrap();
        endpoint.tip(SECOND);
        assert_eq!(pass.fresh(&tip()).unwrap()[0], SECOND);
        waiting
            .respond(Response::from_string(branch(FIRST).to_string()))
            .unwrap();
        assert_eq!(first.join().unwrap().unwrap()[0], FIRST);
        assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
    });
    endpoint.validators(&[None, None]);
}

#[test]
fn invalid_validator_and_restricted_responses_require_new_reads() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    endpoint.tip(FIRST);
    client.considerance().read(&tip()).unwrap();
    let pass = client.considerance();
    endpoint.respond(304, Value::Null, &[("ETag", "\"other\"")]);
    endpoint.respond(
        200,
        branch(SECOND),
        &[("ETag", TAG), ("Cache-Control", "No-Store")],
    );
    assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
    endpoint.respond(200, branch(FIRST), &[("ETag", TAG), ("Vary", "*")]);
    assert_eq!(pass.read(&tip()).unwrap()[0], FIRST);
    endpoint.tip(SECOND);
    assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
    endpoint.validators(&[None, Some(TAG), None, None, None]);
}

#[test]
fn graph_errors_do_not_reuse_partial_evidence_or_ignore_a_retry() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    endpoint.respond(
        200,
        json!({"data":{"id":1},"errors":[{"type":"NOT_FOUND"}]}),
        &[],
    );
    assert_eq!(pass.read(&graph(1)), Err(Gap::Incomplete));
    endpoint.respond(
        200,
        json!({"data":null,"errors":[{"type":"RATE_LIMITED"}]}),
        &[],
    );
    let Err(Gap::Limited(deadline)) = pass.read(&graph(1)) else {
        panic!("missing retry deadline")
    };
    assert_eq!(pass.fresh(&tip()), Err(Gap::Limited(deadline)));
    endpoint.validators(&[None, None]);
}

#[test]
fn shared_read_commits_only_to_current_obligations() {
    use crate::obligations::*;
    let endpoint = Endpoint::new();
    fs::set_permissions(endpoint.state.path(), fs::Permissions::from_mode(0o700)).unwrap();
    let agent = Agent {
        role: Role::Main,
        lineage: "b".repeat(64),
    };
    let store = Store::new(endpoint.state.path(), &agent).unwrap();
    let run = |n| {
        Run::parse(&format!(
            "pr:github.example/a/b#{n}:run:af31fa13-b172-4296-b327-006147783936"
        ))
        .unwrap()
    };
    let (a, b) = (run(1), run(2));
    let plan = || Plan {
        next: Step::Examine,
        due: 100,
    };
    for subject in [&a, &b] {
        store
            .execute(
                subject,
                Scope::Currency,
                Command::Register {
                    authority: Authority::CleanBranchUpdate,
                    plan: plan(),
                },
                1,
            )
            .unwrap();
    }
    let file = fs::read_dir(endpoint.state.path())
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .path();
    assert_eq!(fs::metadata(&file).unwrap().permissions().mode() & 0o077, 0);
    let client = endpoint.client();
    let pass = client.considerance();
    let evidence = || Event::Examined {
        blockers: None,
        attention: None,
        completion: None,
    };
    thread::scope(|scope| {
        let held = endpoint.hold();
        let first = scope.spawn(|| pass.read(&tip()));
        let waiting = held.recv_timeout(Duration::from_secs(3)).unwrap();
        store
            .execute(
                &a,
                Scope::Currency,
                Command::Change {
                    revision: 1,
                    plan: plan(),
                },
                2,
            )
            .unwrap();
        waiting
            .respond(
                Response::from_string(branch(FIRST).to_string())
                    .with_header(Header::from_bytes("ETag", TAG).unwrap()),
            )
            .unwrap();
        assert_eq!(first.join().unwrap().unwrap()[0], FIRST);
        assert!(matches!(
            store.record(&a, Scope::Currency, 1, evidence(), 3),
            Err(Error::Stale)
        ));
        assert_eq!(pass.read(&tip()).unwrap()[0], FIRST);
        store.record(&b, Scope::Currency, 1, evidence(), 3).unwrap();
    });
    let update = uuid::Uuid::from_u128(19);
    store
        .record(&b, Scope::Currency, 2, Event::BeginUpdate(update), 4)
        .unwrap();
    client.submitting();
    fs::remove_dir_all(&client.cache.0).unwrap();
    endpoint.respond(401, Value::Null, &[]);
    assert_eq!(pass.read(&tip()), Err(Gap::Http(401)));
    store
        .record(&b, Scope::Currency, 3, Event::Failed(Failure::Denied), 5)
        .unwrap();
    let reopened = Store::new(endpoint.state.path(), &agent).unwrap();
    let snapshot = reopened
        .execute(&b, Scope::Currency, Command::Inspect {}, 6)
        .unwrap();
    assert_eq!(snapshot.record.last_success, Some(3));
    assert_eq!(snapshot.unresolved, Some(update));
    assert!(matches!(
        reopened.record(&b, Scope::Currency, 4, Event::BeginUpdate(update), 7),
        Err(Error::Fenced)
    ));
    endpoint.tip(SECOND);
    assert_eq!(pass.read(&tip()).unwrap()[0], SECOND);
    endpoint.validators(&[None, None, None]);
}
