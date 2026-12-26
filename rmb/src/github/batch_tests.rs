use super::*;
use serde_json::{Map, json};
use std::{
    collections::{BTreeMap, VecDeque},
    thread::{self, JoinHandle},
};
use tempfile::TempDir;
use tiny_http::{Header, Response, Server};

const FIRST: &str = "1111111111111111111111111111111111111111";
const SECOND: &str = "2222222222222222222222222222222222222222";
const A: &str = "child-node-A";
const B: &str = "child-node-B";
const C: &str = "child-node-C";

type ReplySpec = (u16, Value, Vec<(String, String)>);
type Responder = Box<dyn FnOnce(&Value, &str) -> ReplySpec + Send>;
type Recorded = (String, String, Value, String);
type PageSpec = HashMap<&'static str, Vec<(Option<&'static str>, Value, Option<&'static str>)>>;

struct Endpoint {
    state: TempDir,
    root: String,
    server: Arc<Server>,
    queue: Arc<Mutex<VecDeque<Responder>>>,
    requests: Arc<Mutex<Vec<Recorded>>>,
    worker: Option<JoinHandle<()>>,
}

impl Endpoint {
    fn new() -> Self {
        let server = Arc::new(Server::http("127.0.0.1:0").unwrap());
        let root = format!("http://{}/", server.server_addr());
        let queue = Arc::new(Mutex::new(VecDeque::<Responder>::new()));
        let requests = Arc::new(Mutex::new(Vec::new()));
        let worker = {
            let server = server.clone();
            let queue = queue.clone();
            let requests = requests.clone();
            thread::spawn(move || {
                while let Ok(req) = server.recv() {
                    serve_one(req, &queue, &requests);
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
        self.scoped("alice", "read", "synthetic-secret", 3000)
    }

    fn scoped(&self, identity: &str, scope: &str, token: &str, ms: u64) -> Client {
        let access = Access::new(&self.root, identity.into(), scope.into(), token.into()).unwrap();
        Client::new(access, self.state.path(), Duration::from_millis(ms))
    }

    fn push(&self, handler: impl FnOnce(&Value, &str) -> ReplySpec + Send + 'static) {
        self.queue.lock().unwrap().push_back(Box::new(handler));
    }

    fn respond(&self, status: u16, body: Value, headers: &[(&str, &str)]) {
        let headers = headers
            .iter()
            .map(|(k, v)| ((*k).into(), (*v).into()))
            .collect();
        self.push(move |_, _| (status, body, headers));
    }

    fn push_pages(&self, connection: &'static str, specs: &PageSpec) {
        self.push_pages_times(connection, specs, 1);
    }

    fn push_pages_times(&self, connection: &'static str, specs: &PageSpec, times: usize) {
        for _ in 0..times {
            let specs = specs.clone();
            self.push(move |body, _| {
                (
                    200,
                    json!({"data": auto_data(body, connection, &specs)}),
                    Vec::new(),
                )
            });
        }
    }

    fn count(&self) -> usize {
        self.requests.lock().unwrap().len()
    }

    fn calls(&self) -> Vec<Recorded> {
        self.requests.lock().unwrap().clone()
    }
}

fn serve_one(
    mut req: tiny_http::Request,
    queue: &Mutex<VecDeque<Responder>>,
    requests: &Mutex<Vec<Recorded>>,
) {
    let mut text = String::new();
    req.as_reader().read_to_string(&mut text).ok();
    let body = serde_json::from_str(&text).unwrap_or(Value::Null);
    let auth = req
        .headers()
        .iter()
        .find(|h| h.field.equiv("Authorization"))
        .map(|h| h.value.to_string())
        .unwrap_or_default();
    requests.lock().unwrap().push((
        req.method().as_str().to_owned(),
        req.url().to_owned(),
        body.clone(),
        auth.clone(),
    ));
    let handler = queue
        .lock()
        .unwrap()
        .pop_front()
        .expect("unexpected GitHub request");
    let (status, payload, headers) = handler(&body, &auth);
    let mut response = Response::from_string(payload.to_string()).with_status_code(status);
    for (name, value) in headers {
        response.add_header(Header::from_bytes(name.as_bytes(), value.as_bytes()).unwrap());
    }
    req.respond(response).unwrap();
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

fn pos_of(body: &Value, subject_id: &str) -> usize {
    let vars = &body["variables"];
    for i in 0..64 {
        match vars.get(format!("id{i}")) {
            Some(id) if id == subject_id => return i,
            Some(_) => continue,
            None => break,
        }
    }
    panic!("subject {subject_id} not in request {body}");
}

fn queried(body: &Value) -> Vec<String> {
    (0..64)
        .map_while(|i| {
            body["variables"]
                .get(format!("id{i}"))?
                .as_str()
                .map(str::to_owned)
        })
        .collect()
}

fn node_value(id: &str, conn: &str, nodes: Value, next: Option<&str>) -> Value {
    let mut connection = Map::new();
    connection.insert("nodes".into(), nodes);
    connection.insert(
        "pageInfo".into(),
        json!({"hasNextPage": next.is_some(), "endCursor": next}),
    );
    let mut node = Map::new();
    node.insert("id".into(), json!(id));
    node.insert(conn.into(), Value::Object(connection));
    Value::Object(node)
}

fn auto_data(body: &Value, connection: &str, specs: &PageSpec) -> Value {
    let mut data = Map::new();
    for id in queried(body) {
        let pos = pos_of(body, &id);
        let after = body["variables"]
            .get(format!("after{pos}"))
            .and_then(Value::as_str);
        if let Some(pages) = specs.get(id.as_str()) {
            if let Some((_, nodes, next)) = pages.iter().find(|(cursor, _, _)| *cursor == after) {
                data.insert(
                    format!("s{pos}"),
                    node_value(&id, connection, nodes.clone(), *next),
                );
            }
        }
    }
    Value::Object(data)
}

fn blockers(tag: &str) -> Value {
    json!([{"id": format!("{tag}-1"), "state": "OPEN"}])
}

fn blocker_request(subject: &str) -> BatchRequest {
    BatchRequest::new(subject, "blockedBy", &["id", "state"], 50).unwrap()
}

fn tip_get() -> Request {
    Request::Get {
        repository: "a/b".into(),
        route: "branches/main".into(),
        version: "2022-11-28".into(),
        accept: "application/vnd.github+json".into(),
        projection: Projection::Tip,
    }
}

fn spec_one(tag: &str) -> PageSpec {
    HashMap::from([(subject_for(tag), vec![(None, blockers(tag), None)])])
}

fn subject_for(tag: &str) -> &'static str {
    match tag {
        "A" => A,
        "B" => B,
        _ => C,
    }
}

fn ok_pages(answer: &Result<Pages, Gap>) -> Vec<Value> {
    answer.as_ref().unwrap().iter().cloned().collect()
}

#[test]
fn batches_a_b_c_and_duplicate_a_in_two_requests() {
    let endpoint = Endpoint::new();
    endpoint.push(|body, _| {
        assert_eq!(queried(body), vec![A.to_owned(), B.to_owned()]);
        let mut data = auto_data(body, "blockedBy", &spec_one("A"));
        data.as_object_mut().unwrap().extend(
            auto_data(body, "blockedBy", &spec_one("B"))
                .as_object()
                .unwrap()
                .clone(),
        );
        (200, json!({"data": data}), Vec::new())
    });
    endpoint.push_pages("blockedBy", &spec_one("C"));
    let client = endpoint.client();
    let pass = client.considerance();
    let a = blocker_request(A);
    let answers = pass.read_batch(2, &[a.clone(), blocker_request(B), blocker_request(C), a]);
    assert_eq!(endpoint.count(), 2);
    assert_eq!(answers.len(), 4);
    assert_eq!(ok_pages(&answers.get(0)), vec![blockers("A")]);
    assert_eq!(
        answers.get(0),
        answers.get(3),
        "both A callers get A's answer"
    );
    assert_eq!(ok_pages(&answers.get(1)), vec![blockers("B")]);
    assert_eq!(ok_pages(&answers.get(2)), vec![blockers("C")]);
    assert_eq!(answers.complete().unwrap().len(), 4);
    let mut seen = BTreeMap::new();
    for (_, path, body, _) in endpoint.calls() {
        assert_eq!(path, "/graphql");
        for subject in queried(&body) {
            *seen.entry(subject).or_insert(0usize) += 1;
        }
    }
    assert_eq!(
        seen,
        BTreeMap::from([(A.to_owned(), 1usize), (B.to_owned(), 1), (C.to_owned(), 1)])
    );
}

#[test]
fn empty_or_single_due_batch_never_waits_for_more_obligations() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    let empty = pass.read_batch(2, &[]);
    assert!(empty.is_empty() && empty.complete().unwrap().is_empty());
    assert_eq!(endpoint.count(), 0);
    endpoint.push_pages("blockedBy", &spec_one("A"));
    let answers = pass.read_batch(10, &[blocker_request(A)]);
    assert_eq!(ok_pages(&answers.get(0)), vec![blockers("A")]);
    assert_eq!(endpoint.count(), 1);
    // A is already shared in this Considerance; a zero limit clamps to 1 for B.
    endpoint.push_pages("blockedBy", &spec_one("B"));
    let two = pass.read_batch(0, &[blocker_request(A), blocker_request(B)]);
    assert!(two.complete().is_ok());
    assert_eq!(
        endpoint.count(),
        2,
        "A reused from Considerance; only B fetched"
    );
    assert_eq!(queried(&endpoint.calls()[1].2), vec![B.to_owned()]);
}

#[test]
fn considerance_shares_completed_batch_but_fresh_batch_and_new_pass_refetch() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    endpoint.push_pages("blockedBy", &spec_one("A"));
    assert_eq!(
        ok_pages(&pass.read_batch(2, &[blocker_request(A)]).get(0)),
        vec![blockers("A")]
    );
    assert_eq!(
        ok_pages(&pass.read_batch(2, &[blocker_request(A)]).get(0)),
        vec![blockers("A")]
    );
    assert_eq!(
        endpoint.count(),
        1,
        "repeated equivalent batch shares completed answer"
    );

    let mut updated = PageSpec::new();
    updated.insert(A, vec![(None, json!([{"id": "fresh-A"}]), None)]);
    endpoint.push_pages("blockedBy", &updated);
    assert_eq!(
        ok_pages(&pass.fresh_batch(2, &[blocker_request(A)]).get(0)),
        vec![json!([{"id": "fresh-A"}])]
    );
    assert_eq!(
        endpoint.count(),
        2,
        "fresh batch makes a new network request"
    );
    assert_eq!(
        ok_pages(&pass.read_batch(2, &[blocker_request(A)]).get(0)),
        vec![json!([{"id": "fresh-A"}])]
    );
    assert_eq!(
        endpoint.count(),
        2,
        "later non-fresh read shares the fresh answer"
    );

    endpoint.push_pages("blockedBy", &spec_one("A"));
    let other_pass = client.considerance();
    assert!(
        other_pass
            .read_batch(2, &[blocker_request(A)])
            .complete()
            .is_ok()
    );
    assert_eq!(
        endpoint.count(),
        3,
        "another Considerance never reuses GraphQL batch answers"
    );
}

#[test]
fn concurrent_and_non_reusable_batches_follow_considerance_inventory() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    let (started_tx, started_rx) = std::sync::mpsc::channel();
    let (release_tx, release_rx) = std::sync::mpsc::channel();
    endpoint.push(move |body, _| {
        started_tx.send(()).unwrap();
        release_rx.recv_timeout(Duration::from_secs(3)).unwrap();
        (
            200,
            json!({"data": auto_data(body, "blockedBy", &spec_one("A"))}),
            Vec::new(),
        )
    });
    let (r1, r2) = thread::scope(|scope| {
        let first = scope.spawn(|| pass.read_batch(2, &[blocker_request(A)]));
        started_rx.recv_timeout(Duration::from_secs(3)).unwrap();
        let second = scope.spawn(|| pass.read_batch(2, &[blocker_request(A)]));
        release_tx.send(()).unwrap();
        (first.join().unwrap(), second.join().unwrap())
    });
    assert_eq!(r1.get(0), r2.get(0));
    assert_eq!(ok_pages(&r1.get(0)), vec![blockers("A")]);
    assert_eq!(
        endpoint.count(),
        1,
        "concurrent duplicate consumers share one flight"
    );

    let no_store = vec![("Cache-Control".to_owned(), "no-store".to_owned())];
    for _ in 0..2 {
        let s = no_store.clone();
        endpoint.push(move |body, _| {
            (
                200,
                json!({"data": auto_data(body, "blockedBy", &spec_one("B"))}),
                s,
            )
        });
    }
    assert!(pass.read_batch(2, &[blocker_request(B)]).complete().is_ok());
    assert!(pass.read_batch(2, &[blocker_request(B)]).complete().is_ok());
    assert_eq!(
        endpoint.count(),
        3,
        "no-store batch answers are not reused after completion"
    );
}

#[test]
fn attributable_rate_limit_error_preserves_complete_sibling_without_more_calls() {
    let endpoint = Endpoint::new();
    endpoint.push(|body, _| {
        let mut data = auto_data(body, "blockedBy", &spec_one("B"));
        let pa = pos_of(body, A);
        data.as_object_mut().unwrap().insert(format!("s{pa}"), Value::Null);
        (200, json!({
            "data": data,
            "errors": [{"message": "limited", "type": "RATE_LIMITED", "path": [format!("s{pa}"), "blockedBy"]}]
        }), Vec::new())
    });
    let client = endpoint.client();
    let pass = client.considerance();
    let answers = pass.read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert!(matches!(answers.get(0), Err(Gap::Limited(_))));
    assert_eq!(
        ok_pages(&answers.get(1)),
        vec![blockers("B")],
        "complete sibling survives"
    );
    assert!(matches!(answers.complete(), Err(Gap::Limited(_))));
    assert_eq!(endpoint.count(), 1);

    let endpoint = Endpoint::new();
    endpoint.push(|body, _| {
        let pa = pos_of(body, A);
        let pb = pos_of(body, B);
        let mut data = Map::new();
        data.insert(format!("s{pa}"), Value::Null);
        data.insert(format!("s{pb}"), node_value(B, "blockedBy", blockers("B0"), Some("next-page")));
        (200, json!({
            "data": data,
            "errors": [{"message": "limited", "extensions": {"code": "RATE_LIMITED"}, "path": [format!("s{pa}")]}]
        }), Vec::new())
    });
    let client = endpoint.client();
    let pass = client.considerance();
    let pending = pass.read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert!(matches!(pending.get(0), Err(Gap::Limited(_))));
    assert!(matches!(pending.get(1), Err(Gap::Limited(_))));
    assert_eq!(
        endpoint.count(),
        1,
        "unfinished page makes no further call after limit"
    );
}

#[test]
fn repeated_cursor_cycle_or_terminal_cursor_is_rejected() {
    let endpoint = Endpoint::new();
    endpoint.push_pages_times(
        "blockedBy",
        &{
            let mut s = PageSpec::new();
            s.insert(A, vec![(None, blockers("A"), None)]);
            s.insert(
                B,
                vec![
                    (None, blockers("B0"), Some("c1")),
                    (Some("c1"), blockers("B1"), Some("c2")),
                ],
            );
            s
        },
        2,
    );
    endpoint.push(|body, _| {
        let pb = pos_of(body, B);
        let mut data = Map::new();
        data.insert(
            format!("s{pb}"),
            json!({
                "id": B,
                "blockedBy": {
                    "nodes": blockers("B2"),
                    "pageInfo": {"hasNextPage": false, "endCursor": "c1"}
                }
            }),
        );
        (200, json!({"data": data}), Vec::new())
    });
    let client = endpoint.client();
    let pass = client.considerance();
    let answers = pass.read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert_eq!(ok_pages(&answers.get(0)), vec![blockers("A")]);
    assert_eq!(answers.get(1), Err(Gap::Incomplete));
    assert_eq!(answers.complete(), Err(Gap::Incomplete));
    assert_eq!(
        endpoint.count(),
        3,
        "cycle detected on third response with no fourth call"
    );
}

#[test]
fn pending_flight_is_not_evicted_after_a_waiter_timeout() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    let request = blocker_request(A);
    let flight: super::batch::SharedBatchFlight =
        std::sync::Arc::new(super::batch::BatchFlight::default());
    let generation = pass.client.writes.lock().unwrap().generation;
    pass.batch_flights.lock().unwrap().insert(
        request.clone(),
        (generation, std::sync::Arc::clone(&flight)),
    );

    assert!(matches!(
        flight.get_within(Duration::from_millis(20)),
        Err(Gap::Transport)
    ));
    pass.evict_non_reusable_flight(&request, &flight);
    assert!(
        pass.batch_flights.lock().unwrap().contains_key(&request),
        "pending flight stays shared"
    );

    flight.publish(Ok(Observation {
        pages: [blockers("A")].into(),
        reusable: true,
    }));
    pass.evict_non_reusable_flight(&request, &flight);
    assert!(
        pass.batch_flights.lock().unwrap().contains_key(&request),
        "reusable result stays cached"
    );

    let failed: super::batch::SharedBatchFlight =
        std::sync::Arc::new(super::batch::BatchFlight::default());
    pass.batch_flights.lock().unwrap().insert(
        request.clone(),
        (generation, std::sync::Arc::clone(&failed)),
    );
    failed.publish(Err(Gap::Http(500)));
    pass.evict_non_reusable_flight(&request, &failed);
    assert!(
        !pass.batch_flights.lock().unwrap().contains_key(&request),
        "failed completed flight evicted"
    );
}

#[test]
fn payload_budget_measures_full_transport_envelope() {
    let limit = 128 * 1024;
    let vars = json!({"after": "c"});
    let size_of = |q: &str| {
        serde_json::to_vec_pretty(&json!({
            "operationName": "RmbBatch",
            "query": q,
            "variables": &vars,
        }))
        .unwrap()
        .len()
    };
    let mut query = "a".repeat(limit - 100);
    while size_of(&query) < limit {
        query.push('a');
    }
    while size_of(&query) > limit {
        query.pop();
    }
    assert_eq!(size_of(&query), limit);
    assert!(query.len() + serde_json::to_vec(&vars).unwrap().len() < limit);
    assert!(super::batch_pages::payload_fits(&query, &vars));
    query.push('a');
    assert!(query.len() + serde_json::to_vec(&vars).unwrap().len() < limit);
    assert!(!super::batch_pages::payload_fits(&query, &vars));
}

#[test]
fn omitted_second_page_isolates_b_while_a_and_duplicates_survive() {
    let endpoint = Endpoint::new();
    let mut specs = PageSpec::new();
    specs.insert(A, vec![(None, blockers("A"), None)]);
    specs.insert(
        B,
        vec![
            (None, blockers("B0"), Some("b-page-2")),
            (Some("b-page-2"), blockers("B1"), None),
        ],
    );
    endpoint.push_pages("blockedBy", &specs);
    endpoint.push(|body, _| {
        assert_eq!(queried(body), vec![B.to_owned()], "only B paginates again");
        assert_eq!(body["variables"]["after0"], "b-page-2");
        // B's second page is omitted from the response envelope entirely.
        (200, json!({"data": {}}), Vec::new())
    });
    let client = endpoint.client();
    let pass = client.considerance();
    let a = blocker_request(A);
    let answers = pass.read_batch(2, &[a.clone(), blocker_request(B), a]);
    assert_eq!(endpoint.count(), 2);
    assert_eq!(ok_pages(&answers.get(0)), vec![blockers("A")]);
    assert_eq!(answers.get(0), answers.get(2));
    assert_eq!(answers.get(1), Err(Gap::Incomplete));
    assert_eq!(answers.complete(), Err(Gap::Incomplete));
}

#[test]
fn failing_sibling_second_page_isolates_b_across_duplicate_callers() {
    let endpoint = Endpoint::new();
    endpoint.push_pages("blockedBy", &{
        let mut s = PageSpec::new();
        s.insert(A, vec![(None, blockers("A"), None)]);
        s.insert(B, vec![(None, blockers("B0"), Some("b-page-2"))]);
        s
    });
    endpoint.respond(500, json!({}), &[]);
    let a = blocker_request(A);
    let answers = endpoint
        .client()
        .considerance()
        .read_batch(2, &[a.clone(), blocker_request(B), a]);
    assert_eq!(endpoint.count(), 2);
    assert_eq!(ok_pages(&answers.get(0)), vec![blockers("A")]);
    assert_eq!(answers.get(0), answers.get(2));
    assert_eq!(answers.get(1), Err(Gap::Http(500)));
    assert_eq!(answers.complete(), Err(Gap::Http(500)));
}

#[test]
fn failed_initial_batch_leaves_neither_answer_usable() {
    let endpoint = Endpoint::new();
    endpoint.respond(500, json!({"message": "boom"}), &[]);
    let answers = endpoint
        .client()
        .considerance()
        .read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert_eq!(endpoint.count(), 1);
    assert_eq!(answers.get(0), Err(Gap::Http(500)));
    assert_eq!(answers.get(1), Err(Gap::Http(500)));
    assert_eq!(answers.complete(), Err(Gap::Http(500)));
}

#[test]
fn attributable_error_isolates_subject_but_unattributable_error_fails_batch() {
    let endpoint = Endpoint::new();
    endpoint.push(|body, _| {
        let pos_b = pos_of(body, B);
        let mut data = auto_data(body, "blockedBy", &spec_one("A"));
        data.as_object_mut()
            .unwrap()
            .insert(format!("s{pos_b}"), Value::Null);
        (
            200,
            json!({"data": data, "errors": [{"message": "denied", "path": ["s1", "blockedBy"]}]}),
            Vec::new(),
        )
    });
    let a = blocker_request(A);
    let b = blocker_request(B);
    let isolated = endpoint
        .client()
        .considerance()
        .read_batch(2, &[a.clone(), b.clone()]);
    assert_eq!(ok_pages(&isolated.get(0)), vec![blockers("A")]);
    assert_eq!(isolated.get(1), Err(Gap::Incomplete));

    for bad_errors in [
        json!([{"message": "unscoped failure"}]),
        json!([{"message": "unknown alias", "path": ["s9"]}]),
        json!([{"message": "bad alias", "path": ["s01"]}]),
    ] {
        endpoint.push({
            let bad_errors = bad_errors.clone();
            move |body, _| {
                let mut data = auto_data(body, "blockedBy", &spec_one("A"));
                data.as_object_mut().unwrap().extend(
                    auto_data(body, "blockedBy", &spec_one("B"))
                        .as_object()
                        .unwrap()
                        .clone(),
                );
                (200, json!({"data": data, "errors": bad_errors}), Vec::new())
            }
        });
        let answers = endpoint
            .client()
            .considerance()
            .read_batch(2, &[a.clone(), b.clone()]);
        assert_eq!(answers.get(0), Err(Gap::Incomplete), "{bad_errors}");
        assert_eq!(answers.get(1), Err(Gap::Incomplete));
        assert_eq!(answers.complete(), Err(Gap::Incomplete));
    }
}

#[test]
fn per_subject_pagination_advances_only_unfinished_subjects() {
    let endpoint = Endpoint::new();
    endpoint.push_pages_times(
        "blockedBy",
        &{
            let mut s = PageSpec::new();
            s.insert(
                A,
                vec![
                    (None, blockers("A0"), Some("a2")),
                    (Some("a2"), blockers("A1"), None),
                ],
            );
            s.insert(
                B,
                vec![
                    (None, blockers("B0"), Some("b2")),
                    (Some("b2"), blockers("B1"), Some("b3")),
                    (Some("b3"), blockers("B2"), None),
                ],
            );
            s
        },
        3,
    );
    let a = blocker_request(A);
    let answers = endpoint
        .client()
        .considerance()
        .read_batch(2, &[a.clone(), blocker_request(B), a]);
    assert_eq!(endpoint.count(), 3);
    assert_eq!(
        ok_pages(&answers.get(0)),
        vec![blockers("A0"), blockers("A1")]
    );
    assert_eq!(answers.get(0), answers.get(2));
    assert_eq!(
        ok_pages(&answers.get(1)),
        vec![blockers("B0"), blockers("B1"), blockers("B2")]
    );
    let third = &endpoint.calls()[2].2;
    assert_eq!(queried(third), vec![B.to_owned()]);
    assert_eq!(third["variables"]["after0"], "b3");
    assert!(third["variables"].get("id1").is_none());
}

#[test]
fn mismatched_subject_id_and_stalled_cursor_fail_only_affected_subject() {
    let endpoint = Endpoint::new();
    endpoint.push(|body, _| {
        let mut data = auto_data(body, "blockedBy", &spec_one("B"));
        let pa = pos_of(body, A);
        data.as_object_mut().unwrap().insert(
            format!("s{pa}"),
            node_value("different-node", "blockedBy", blockers("X"), None),
        );
        (200, json!({"data": data}), Vec::new())
    });
    let isolated = endpoint
        .client()
        .considerance()
        .read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert_eq!(isolated.get(0), Err(Gap::Incomplete));
    assert_eq!(ok_pages(&isolated.get(1)), vec![blockers("B")]);

    let endpoint = Endpoint::new();
    endpoint.push_pages_times(
        "blockedBy",
        &{
            let mut s = PageSpec::new();
            s.insert(A, vec![(None, blockers("A"), None)]);
            s.insert(
                B,
                vec![
                    (None, blockers("B0"), Some("same")),
                    (Some("same"), blockers("B1"), Some("same")),
                ],
            );
            s
        },
        2,
    );
    let stalled = endpoint
        .client()
        .considerance()
        .read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert_eq!(stalled.get(0).as_ref().unwrap().len(), 1);
    assert_eq!(stalled.get(1), Err(Gap::Incomplete));
    assert_eq!(
        endpoint.count(),
        2,
        "stalled cursor stops without extra requests"
    );
}

#[test]
fn different_permission_scopes_and_evidence_windows_split_batches() {
    let endpoint = Endpoint::new();
    let read_client = endpoint.scoped("alice", "read", "token-read", 3000);
    let admin_client = endpoint.scoped("alice", "admin", "token-admin", 3000);
    endpoint.push(|body, auth| {
        assert_eq!(auth, "Bearer token-read");
        assert_eq!(queried(body), vec![A.to_owned()]);
        (
            200,
            json!({"data": auto_data(body, "blockedBy", &spec_one("A"))}),
            Vec::new(),
        )
    });
    endpoint.push(|body, auth| {
        assert_eq!(auth, "Bearer token-admin");
        assert_eq!(queried(body), vec![B.to_owned()]);
        (
            200,
            json!({"data": auto_data(body, "blockedBy", &spec_one("B"))}),
            Vec::new(),
        )
    });
    let a = blocker_request(A);
    let b = blocker_request(B);
    assert!(
        read_client
            .considerance()
            .read_batch(2, std::slice::from_ref(&a))
            .complete()
            .is_ok()
    );
    assert!(
        admin_client
            .considerance()
            .read_batch(2, std::slice::from_ref(&b))
            .complete()
            .is_ok()
    );
    assert_eq!(endpoint.count(), 2);

    let small_window = BatchRequest::new(B, "blockedBy", &["id", "state"], 10).unwrap();
    let other_connection = BatchRequest::new(B, "subIssues", &["id", "state"], 50).unwrap();
    for other in [small_window, other_connection] {
        let pass = read_client.considerance();
        endpoint.push_pages("blockedBy", &spec_one("A"));
        let conn = other.connection().to_owned();
        endpoint.push(move |body, _| {
            assert_eq!(queried(body), vec![B.to_owned()]);
            (
                200,
                json!({"data": auto_data(body, &conn, &spec_one("B"))}),
                Vec::new(),
            )
        });
        assert!(pass.read_batch(10, &[a.clone(), other]).complete().is_ok());
    }
    assert_eq!(endpoint.count(), 6);
}

#[test]
fn write_and_fresh_verification_run_outside_earlier_batches() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    endpoint.push_pages("blockedBy", &spec_one("A"));
    assert!(pass.read_batch(2, &[blocker_request(A)]).complete().is_ok());

    client.submitting();
    endpoint.push(|body, _| {
        assert_eq!(body["expected_head_sha"], FIRST);
        (202, json!({"status": "accepted"}), Vec::new())
    });
    let write_url = format!("{}repos/a/b/pulls/7/update-branch", endpoint.root);
    let agent = ureq::Agent::new_with_config(
        ureq::Agent::config_builder()
            .http_status_as_error(false)
            .proxy(None)
            .build(),
    );
    let accepted = agent
        .post(&write_url)
        .send_json(json!({"expected_head_sha": FIRST}))
        .unwrap();
    assert_eq!(accepted.status().as_u16(), 202);
    client.established();

    endpoint.tip_for_batch_test();
    assert_eq!(pass.fresh(&tip_get()).unwrap()[0], SECOND);
    let mut fresh_spec = PageSpec::new();
    fresh_spec.insert(A, vec![(None, json!([{"id": "after-write"}]), None)]);
    endpoint.push_pages("blockedBy", &fresh_spec);
    let after = pass.read_batch(2, &[blocker_request(A)]).get(0).unwrap();
    assert_eq!(after[0][0]["id"], "after-write");
    assert_eq!(endpoint.count(), 4);
    let methods: Vec<_> = endpoint
        .calls()
        .into_iter()
        .map(|(m, path, _, _)| (m, path))
        .collect();
    assert_eq!(
        methods,
        vec![
            ("POST".into(), "/graphql".into()),
            ("POST".into(), "/repos/a/b/pulls/7/update-branch".into()),
            ("GET".into(), "/repos/a/b/branches/main".into()),
            ("POST".into(), "/graphql".into()),
        ]
    );
}

#[test]
fn write_fence_invalidates_in_flight_batch() {
    let endpoint = Endpoint::new();
    let client = endpoint.client();
    let pass = client.considerance();
    let (started_tx, started_rx) = std::sync::mpsc::channel();
    let (release_tx, release_rx) = std::sync::mpsc::channel();
    endpoint.push(move |body, _| {
        started_tx.send(()).unwrap();
        release_rx.recv_timeout(Duration::from_secs(3)).unwrap();
        (
            200,
            json!({"data": auto_data(body, "blockedBy", &spec_one("A"))}),
            Vec::new(),
        )
    });
    let result = thread::scope(|scope| {
        let handle = scope.spawn(|| pass.read_batch(2, &[blocker_request(A)]));
        started_rx.recv_timeout(Duration::from_secs(3)).unwrap();
        client.submitting();
        release_tx.send(()).unwrap();
        handle.join().unwrap()
    });
    assert_eq!(result.get(0), Err(Gap::Invalidated));
    assert_eq!(result.complete(), Err(Gap::Invalidated));
    client.established();
    endpoint.tip_for_batch_test();
    assert_eq!(pass.fresh(&tip_get()).unwrap()[0], SECOND);
}

#[test]
fn rate_limit_deadline_stops_later_chunks_without_network_calls() {
    let endpoint = Endpoint::new();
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
    let answers = endpoint.client().considerance().read_batch(
        1,
        &[blocker_request(A), blocker_request(B), blocker_request(C)],
    );
    for slot in 0..3 {
        assert!(matches!(answers.get(slot), Err(Gap::Limited(_))));
    }
    assert!(matches!(answers.complete(), Err(Gap::Limited(_))));
    assert_eq!(endpoint.count(), 1, "later chunks must not contact GitHub");

    let endpoint = Endpoint::new();
    endpoint.respond(200, json!({"data": null, "errors": [{"type": "RATE_LIMITED", "message": "limited", "path": ["s0"]}]}), &[]);
    let limited = endpoint
        .client()
        .considerance()
        .read_batch(2, &[blocker_request(A), blocker_request(B)]);
    assert!(matches!(limited.get(0), Err(Gap::Limited(_))));
    assert_eq!(limited.get(0), limited.get(1));
    assert_eq!(endpoint.count(), 1);
}

#[test]
fn invalid_requests_and_introspection_or_injection_are_refused() {
    assert!(BatchRequest::new(A, "blockedBy", &["id"], 0).is_err());
    assert!(BatchRequest::new(A, "blockedBy", &["id"], 101).is_err());
    assert!(BatchRequest::new(A, "blockedBy", &[], 10).is_err());
    assert!(BatchRequest::new(A, "__schema", &["id"], 10).is_err());
    assert!(BatchRequest::new(A, "blockedBy", &["__typename"], 10).is_err());
    assert!(
        BatchRequest::new(
            A,
            "blockedBy",
            &["state } ... on Query { viewer { login"],
            10
        )
        .is_err()
    );
    assert!(BatchRequest::new("bad\nid", "blockedBy", &["id"], 10).is_err());
    let long_name = "f".repeat(129);
    assert_eq!(
        BatchRequest::new(A, long_name.as_str(), &["id"], 10),
        Err(Gap::Invalid)
    );
    assert_eq!(
        BatchRequest::new(A, "blockedBy", &[long_name.as_str()], 10),
        Err(Gap::Invalid)
    );
    assert!(super::batch_pages::payload_fits(
        "query {}",
        &json!({"a": 1})
    ));
    assert!(!super::batch_pages::payload_fits(
        &"q".repeat(200_000),
        &json!({})
    ));
    let many: Vec<&str> = std::iter::repeat_n("id", 33).collect();
    assert_eq!(
        BatchRequest::new(A, "blockedBy", &many, 10),
        Err(Gap::Invalid)
    );
    let valid = BatchRequest::new(A, "blockedBy", &["id", "id", "state"], 10).unwrap();
    assert_eq!(valid.fields(), &["id".to_owned(), "state".to_owned()]);
    assert_eq!(valid.subject(), A);
    assert_eq!(valid.connection(), "blockedBy");
    assert_eq!(valid.page_size(), 10);
}

#[test]
fn chunking_splits_by_limit_cost_size_and_preserves_order() {
    let items: Vec<BatchRequest> = (0..5)
        .map(|i| BatchRequest::new(format!("id-{i}"), "blockedBy", &["id"], 60).unwrap())
        .collect();
    let group: Vec<usize> = (0..5).collect();
    let by_limit = super::batch_pages::chunk_group(&items, &group, 2, 1_000, 1_000_000);
    assert_eq!(
        by_limit.iter().map(Vec::len).collect::<Vec<_>>(),
        vec![2, 2, 1]
    );
    let by_cost = super::batch_pages::chunk_group(&items, &group, 5, 120, 1_000_000);
    assert_eq!(
        by_cost.iter().map(Vec::len).collect::<Vec<_>>(),
        vec![2, 2, 1]
    );
    let by_size = super::batch_pages::chunk_group(&items, &group, 5, 1_000, 500);
    assert_eq!(
        by_size.iter().map(Vec::len).collect::<Vec<_>>(),
        vec![1, 1, 1, 1, 1]
    );
    assert_eq!(by_size.concat(), group);
}

impl Endpoint {
    fn tip_for_batch_test(&self) {
        self.respond(200, json!({"commit": {"sha": SECOND}}), &[]);
    }
}
