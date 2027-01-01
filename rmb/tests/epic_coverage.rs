mod support;

use rmb::epic::*;
use rmb::github::{Access, Client};
use rmb::obligations::{
    Agent, Authority, Command, Completion, Event, Inspection, Outcome, Plan, Role, Run, Scope, Step, Store,
    schedule::{Consumer, Decision, Examination, Output, Trigger},
};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashMap},
    io::Write,
    path::Path,
    process::{Command as Process, Stdio},
    sync::{Arc, Condvar, Mutex},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use support::exam::{MockGitHub, MockReply, RequestRecord, REPO};
use support::gh::FakeGh;
use uuid::Uuid;

const EPIC: u64 = 20;
const A: u64 = 21;
const B: u64 = 22;
const C: u64 = 23;
const UUID_S: &str = "fa6a4974-da61-44b9-95e3-7a50f93198ac";

type BatchGate = Arc<(Mutex<(bool, bool)>, Condvar)>;

#[derive(Clone)]
struct GraphSpec {
    children: Vec<Value>,
    blockers: HashMap<u64, Vec<Vec<Value>>>,
    closing: HashMap<u64, Vec<Vec<Value>>>,
    fail_blocker_page: HashMap<u64, usize>,
    omit_blocker_page: HashMap<u64, usize>,
    fail_sub_page: Option<usize>,
    bad_parent_for: Option<u64>,
    fail_initial_batch: bool,
    omit_closing_page: HashMap<u64, usize>,
    labels_more: bool,
    batch_gate: Option<BatchGate>,
    sub_page_size: usize,
    epic_open: bool,
    edge: EdgeSpec,
}

#[derive(Clone, Default)]
struct EdgeSpec {
    label_pages: HashMap<u64, Vec<Vec<Value>>>,
    label_fail_page: HashMap<u64, usize>,
    omit_sub_has_next: bool,
    epic_reason_null: bool,
}

impl Default for GraphSpec {
    fn default() -> Self {
        Self {
            children: Vec::new(), blockers: HashMap::new(), closing: HashMap::new(),
            fail_blocker_page: HashMap::new(), omit_blocker_page: HashMap::new(),
            fail_sub_page: None, bad_parent_for: None, fail_initial_batch: false,
            omit_closing_page: HashMap::new(), labels_more: false, batch_gate: None,
            sub_page_size: 100, epic_open: true, edge: EdgeSpec::default(),
        }
    }
}

fn child_node(number: u64, open: bool, labels: &[&str]) -> Value {
    json!({
        "id": format!("node-{number}"), "number": number,
        "state": if open { "OPEN" } else { "CLOSED" },
        "stateReason": if open { Value::Null } else { json!("COMPLETED") },
        "repository": {"nameWithOwner": REPO},
        "parent": {"number": EPIC, "repository": {"nameWithOwner": REPO}},
        "labels": {
            "nodes": labels.iter().map(|l| json!({"name": l})).collect::<Vec<_>>(),
            "pageInfo": {"hasNextPage": false},
        },
    })
}

fn blocker(number: u64, open: bool) -> Value {
    json!({"number": number, "state": if open { "OPEN" } else { "CLOSED" }})
}

fn conn_page(nodes: &[Value], has_next: bool, cursor: &str) -> Value {
    json!({
        "nodes": nodes,
        "pageInfo": {"hasNextPage": has_next, "endCursor": if has_next { json!(cursor) } else { Value::Null }},
    })
}

fn page_index(after: Option<&str>, prefix: &str) -> usize {
    after.and_then(|s| s.strip_prefix(prefix)).and_then(|s| s.parse().ok()).unwrap_or(0)
}

fn route_subissues(spec: &GraphSpec, req: &RequestRecord) -> MockReply {
    let after = req.body["variables"]["after"].as_str();
    let index = page_index(after, "sub-");
    if spec.fail_sub_page == Some(index) {
        return MockReply::ok(json!({"data": null, "errors": [{"message": "sub page denied"}]}));
    }
    let chunks: Vec<Vec<Value>> = spec.children.chunks(spec.sub_page_size.max(1)).map(|c| c.to_vec()).collect();
    let total = chunks.len().max(1);
    let nodes = chunks.get(index).cloned().unwrap_or_default();
    let mut nodes = nodes;
    for node in &mut nodes {
        let number = node["number"].as_u64().unwrap_or(0);
        if spec.bad_parent_for == Some(number) {
            node["parent"]["number"] = json!(999);
        }
        if spec.labels_more {
            node["labels"]["pageInfo"] = json!({"hasNextPage": true});
        }
        if let Some(pages) = spec.edge.label_pages.get(&number)
            && let Some(first) = pages.first()
        {
            node["labels"] = conn_page(first, pages.len() > 1, "lbl-1");
        }
    }
    let mut page = conn_page(&nodes, index + 1 < total, &format!("sub-{}", index + 1));
    if spec.edge.omit_sub_has_next {
        page["pageInfo"]["hasNextPage"] = Value::Null;
    }
    MockReply::ok(json!({"data": {"repository": {"issue": {"subIssues": page}}}}))
}

fn route_label(spec: &GraphSpec, req: &RequestRecord) -> MockReply {
    let id = req.body["variables"]["id"].as_str().unwrap_or("");
    let child = id.strip_prefix("node-").and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
    let index = page_index(req.body["variables"]["after"].as_str(), "lbl-");
    if spec.edge.label_fail_page.get(&child) == Some(&index) {
        return MockReply::ok(json!({"data": null, "errors": [{"message": "label page denied"}]}));
    }
    let pages = spec.edge.label_pages.get(&child).cloned().unwrap_or_default();
    let nodes = pages.get(index).cloned().unwrap_or_default();
    let labels = conn_page(&nodes, index + 1 < pages.len(), &format!("lbl-{}", index + 1));
    MockReply::ok(json!({"data": {"node": {"id": id, "labels": labels}}}))
}

fn blocker_slot(spec: &GraphSpec, pos: usize, child: u64, variables: &Value) -> (Option<Value>, Option<Value>) {
    let after = variables.get(format!("after{pos}")).and_then(Value::as_str);
    let index = page_index(after, "blk-");
    if spec.fail_blocker_page.get(&child) == Some(&index) {
        return (Some(json!({"id": format!("node-{child}")})), Some(json!({"message": "denied", "path": [format!("s{pos}")]})));
    }
    if spec.omit_blocker_page.get(&child) == Some(&index) {
        return (None, None);
    }
    let pages = spec.blockers.get(&child).cloned().unwrap_or_else(|| vec![vec![]]);
    let nodes = pages.get(index).cloned().unwrap_or_default();
    let conn = conn_page(&nodes, index + 1 < pages.len(), &format!("blk-{}", index + 1));
    (Some(json!({"id": format!("node-{child}"), "blockedBy": conn})), None)
}

fn closing_slot(spec: &GraphSpec, pos: usize, child: u64, variables: &Value) -> Option<Value> {
    let after = variables.get(format!("after{pos}")).and_then(Value::as_str);
    let index = page_index(after, "cls-");
    if spec.omit_closing_page.get(&child) == Some(&index) {
        return None;
    }
    let pages = spec.closing.get(&child).cloned().unwrap_or_else(|| vec![vec![]]);
    let nodes = pages.get(index).cloned().unwrap_or_default();
    let conn = conn_page(&nodes, index + 1 < pages.len(), &format!("cls-{}", index + 1));
    Some(json!({"id": format!("node-{child}"), "closedByPullRequestsReferences": conn}))
}

fn route_batch(spec: &GraphSpec, req: &RequestRecord) -> MockReply {
    if spec.fail_initial_batch {
        return MockReply::status(401, json!({"message": "denied"}));
    }
    if let Some(gate) = &spec.batch_gate {
        let (lock, cv) = gate.as_ref();
        let mut state = lock.lock().unwrap();
        state.0 = true;
        cv.notify_all();
        while !state.1 {
            state = cv.wait_timeout(state, Duration::from_secs(5)).unwrap().0;
        }
    }
    let variables = &req.body["variables"];
    let closing = req.body["query"].as_str().unwrap_or("").contains("closedByPullRequestsReferences");
    let mut data = serde_json::Map::new();
    let mut errors = Vec::new();
    for pos in 0..50 {
        let Some(node_id) = variables.get(format!("id{pos}")).and_then(Value::as_str) else { continue };
        let child = node_id.strip_prefix("node-").and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
        let (slot, error) = if closing {
            (closing_slot(spec, pos, child, variables), None)
        } else {
            blocker_slot(spec, pos, child, variables)
        };
        if let Some(slot) = slot { data.insert(format!("s{pos}"), slot); }
        if let Some(error) = error { errors.push(error); }
    }
    let mut body = json!({"data": Value::Object(data)});
    if !errors.is_empty() {
        body["errors"] = Value::Array(errors);
    }
    MockReply::ok(body)
}

fn route_graph(spec: &GraphSpec, req: &RequestRecord) -> MockReply {
    match req.body["operationName"].as_str().unwrap_or("") {
        "RmbEpicChildren" => route_subissues(spec, req),
        "RmbEpicChildLabels" => route_label(spec, req),
        "RmbBatch" => route_batch(spec, req),
        _ => MockReply::status(400, json!({"errors": [{"message": "unknown operation"}]})),
    }
}

fn graph_server(spec: GraphSpec) -> (MockGitHub, Arc<Mutex<GraphSpec>>) {
    let shared = Arc::new(Mutex::new(spec));
    let inner = shared.clone();
    let gh = MockGitHub::new(move |_, req| {
        if req.url == "/graphql" {
            return route_graph(&inner.lock().unwrap(), req);
        }
        if req.url.contains("/comments") {
            return MockReply::ok(json!([]));
        }
        if req.url.ends_with("/pulls/42") {
            return MockReply::ok(json!({
                "number": 42, "state": "closed", "draft": false, "labels": [],
                "base": {"ref": "master", "repo": {"full_name": REPO}},
                "head": {"sha": support::exam::H1, "ref": "task"},
            }));
        }
        if req.url.ends_with("/issues/20") {
            let (open, reason_null) = {
                let spec = inner.lock().unwrap();
                (spec.epic_open, spec.edge.epic_reason_null)
            };
            return MockReply::ok(json!({
                "number": 20, "state": if open { "open" } else { "closed" },
                "state_reason": if open || reason_null { Value::Null } else { json!("completed") },
                "labels": [{"name": "epic"}], "body": "Epic", "updated_at": "2026-12-26T00:00:00Z",
            }));
        }
        MockReply::status(404, json!({}))
    });
    (gh, shared)
}

fn three_spec() -> GraphSpec {
    let mut spec = GraphSpec::default();
    spec.children = vec![child_node(A, true, &["task"]), child_node(B, true, &["task"]), child_node(C, true, &["task"])];
    spec.blockers.insert(B, vec![vec![blocker(A, true)]]);
    spec
}

fn job_row(id: &str, status: &str, end: Option<u64>) -> Value {
    json!({
        "id": id, "found": true, "status": status, "startTime": 100,
        "endTime": end, "agentId": id, "label": id, "type": "task",
        "resultText": if end.is_some() { json!("done") } else { Value::Null },
    })
}

fn jobs_bundle(rows: Vec<Value>, slots: Option<u64>) -> Value {
    json!({"manager_jobs": rows, "available_slots": slots})
}

fn native_jobs(bundle: &Value) -> rmb::examination::NativePayload {
    serde_json::from_value(json!({"jobs": bundle})).unwrap()
}

fn bindings(entries: &[(u64, &str)]) -> BTreeMap<u64, String> {
    entries.iter().map(|(n, id)| (*n, (*id).to_owned())).collect()
}

fn limits(max_subjects: usize) -> BatchLimits {
    BatchLimits { max_subjects, page_size: 100 }
}

fn graphql_calls(gh: &MockGitHub, operation: &str) -> Vec<RequestRecord> {
    gh.requests().into_iter()
        .filter(|r| r.url == "/graphql" && r.body["operationName"].as_str() == Some(operation))
        .collect()
}

#[test]
fn batches_a_b_c_and_duplicate_a_in_two_requests_via_coverage_reader() {
    let gh = graph_server(three_spec()).0;
    let client = gh.client();
    let reads = client.considerance();
    let ids = vec!["node-21".to_owned(), "node-22".to_owned(), "node-23".to_owned(), "node-21".to_owned()];
    let out = read_open_blockers(&reads, limits(2), &ids);
    assert_eq!(out.len(), 4);
    assert_eq!(out[0].as_ref().map(|b| b.len()), Some(0));
    assert_eq!(out[1].as_ref().map(|b| b.iter().map(|x| x.number).collect::<Vec<_>>()), Some(vec![21]));
    assert_eq!(out[2].as_ref().map(Vec::len), Some(0));
    assert_eq!(out[0], out[3], "duplicate caller slot A gets identical complete answer");
    let batches = graphql_calls(&gh, "RmbBatch");
    assert_eq!(batches.len(), 2, "A,B,C,A dedups to 3 unique subjects in batches of 2 -> 2 requests");
    let mut queried = Vec::new();
    for call in &batches {
        for key in ["id0", "id1"] {
            if let Some(id) = call.body["variables"].get(key).and_then(Value::as_str) {
                queried.push(id.to_owned());
            }
        }
    }
    queried.sort();
    assert_eq!(queried, vec!["node-21", "node-22", "node-23"]);
    assert_eq!(gh.source_mutations(), 0);
}

#[test]
fn batch_isolates_page_two_failure_omission_and_permission_scope() {
    for omit in [false, true] {
        let mut spec = three_spec();
        spec.blockers.insert(B, vec![vec![blocker(A, true)], vec![blocker(C, true)]]);
        if omit {
            spec.omit_blocker_page.insert(B, 1);
        } else {
            spec.fail_blocker_page.insert(B, 1);
        }
        let gh = graph_server(spec).0;
        let client = gh.client();
        let ids = vec!["node-21".to_owned(), "node-22".to_owned()];
        let out = read_open_blockers(&client.considerance(), limits(2), &ids);
        assert_eq!(out[0].as_ref().map(|b| b.len()), Some(0), "A complete answer usable when B page 2 fails (omit={omit})");
        assert_eq!(out[1], None, "B second page failure leaves B unknown");
    }

    let denied = graph_server({ let mut s = three_spec(); s.fail_initial_batch = true; s }).0;
    let out = read_open_blockers(&denied.client().considerance(), limits(2), &["node-21".into(), "node-22".into()]);
    assert!(out.iter().all(Option::is_none), "failed initial batch establishes neither list");

    // Different permission scopes use separate Clients, separate requests and separate answers.
    let gh = graph_server(three_spec()).0;
    let read_client = Client::new(
        Access::new(&gh.root, "alice".into(), "read".into(), "token-read".into()).unwrap(),
        gh.state.path(), Duration::from_millis(2000),
    );
    let admin_client = Client::new(
        Access::new(&gh.root, "alice".into(), "admin".into(), "token-admin".into()).unwrap(),
        gh.state.path(), Duration::from_millis(2000),
    );
    let a = read_open_blockers(&read_client.considerance(), limits(2), &["node-22".into()]);
    let b = read_open_blockers(&admin_client.considerance(), limits(2), &["node-22".into()]);
    assert_eq!(a, b);
    let auths: Vec<Option<String>> = graphql_calls(&gh, "RmbBatch").into_iter().map(|r| r.authorization).collect();
    assert_eq!(auths, vec![Some("Bearer token-read".into()), Some("Bearer token-admin".into())]);
}

fn epoch_now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis() as u64
}

fn snapshot(spec: GraphSpec, bundle: &Value, binds: &BTreeMap<u64, String>, holds: &BTreeMap<u64, Vec<Scope>>) -> EpicSnapshot {
    let gh = graph_server(spec).0;
    let client = gh.client();
    let native = native_jobs(bundle);
    let hold_sets: rmb::epic::ChildHoldMap = holds.iter().map(|(k, v)| (*k, v.iter().copied().collect())).collect();
    let input = SnapshotInputs {
        native: &native, repository: REPO, epic: EPIC, limits: limits(2),
        bindings: binds, holds: &hold_sets, now_ms: 1_000,
    };
    gather_snapshot(&client.considerance(), &input).unwrap()
}

fn gather_default(gh: &MockGitHub, bundle: &Value) -> Result<EpicSnapshot, rmb::github::Gap> {
    let client = gh.client();
    let native = native_jobs(bundle);
    let input = SnapshotInputs {
        native: &native, repository: REPO, epic: EPIC, limits: limits(2),
        bindings: &BTreeMap::new(), holds: &BTreeMap::new(), now_ms: 10,
    };
    gather_snapshot(&client.considerance(), &input)
}

#[test]
fn three_child_matrix_varies_capacity_holds_and_blocker_closure() {
    let binds = bindings(&[(A, "job-a")]);
    let bundle = jobs_bundle(vec![job_row("job-a", "running", None)], Some(2));
    let s = snapshot(three_spec(), &bundle, &binds, &BTreeMap::new());
    assert_eq!(s.child(A).unwrap().verdict(s.workers.capacity), ChildVerdict::CoveredByWorker);
    assert_eq!(s.child(B).unwrap().verdict(s.workers.capacity), ChildVerdict::Constrained);
    assert_eq!(s.child(C).unwrap().verdict(s.workers.capacity), ChildVerdict::RunnableUnassigned);
    assert_eq!(s.uncovered(), vec![C], "intone about C without waiting for A");
    assert_eq!(s.child(C).unwrap().record_blockers(), Some(vec![]));

    let full = jobs_bundle(vec![job_row("job-a", "running", None)], Some(0));
    let zero = snapshot(three_spec(), &full, &binds, &BTreeMap::new());
    assert_eq!(zero.child(C).unwrap().verdict(zero.workers.capacity), ChildVerdict::CapacityFull);
    assert!(zero.uncovered().is_empty());

    let unknown_cap = snapshot(three_spec(), &jobs_bundle(vec![job_row("job-a", "running", None)], None), &binds, &BTreeMap::new());
    assert!(unknown_cap.workers.complete, "job inventory completeness does not depend on capacity");
    assert_eq!(unknown_cap.child(A).unwrap().verdict(unknown_cap.workers.capacity), ChildVerdict::CoveredByWorker);
    assert_eq!(unknown_cap.child(C).unwrap().verdict(unknown_cap.workers.capacity), ChildVerdict::Unknown);
    assert!(unknown_cap.uncovered().is_empty(), "unknown capacity never intones as free capacity");

    let mut holds = BTreeMap::new();
    holds.insert(C, vec![Scope::Child]);
    let held = snapshot(three_spec(), &bundle, &binds, &holds);
    assert_eq!(held.child(C).unwrap().verdict(held.workers.capacity), ChildVerdict::Constrained);
    assert!(held.uncovered().is_empty(), "child hold suspends C coverage");

    // Landing-only hold on child does not suspend child implementation coverage.
    let mut landing_only_map = BTreeMap::new();
    landing_only_map.insert(C, vec![Scope::Landing]);
    let landing = snapshot(three_spec(), &bundle, &binds, &landing_only_map);
    assert_eq!(landing.uncovered(), vec![C], "hold on landing alone does not hold child coverage");

    let mut closed_a = three_spec();
    closed_a.blockers.insert(B, vec![vec![blocker(A, false)]]);
    let after_close = snapshot(closed_a, &bundle, &binds, &BTreeMap::new());
    assert_eq!(after_close.child(B).unwrap().record_blockers(), Some(vec![]), "verified blocker closure unblocks B");
    assert_eq!(after_close.child(B).unwrap().verdict(after_close.workers.capacity), ChildVerdict::RunnableUnassigned);
}

#[test]
fn job_inventory_and_capacity_are_independent_per_child() {
    let mut spec = GraphSpec::default();
    spec.children = vec![child_node(A, true, &["task"]), child_node(B, true, &["task"])];
    spec.blockers.insert(B, vec![vec![blocker(A, true)]]);
    let no_jobs = json!({"available_slots": 2});
    let unbound = snapshot(spec.clone(), &no_jobs, &WorkerBindings::new(), &BTreeMap::new());
    assert!(!unbound.workers.complete);
    assert_eq!(unbound.workers.capacity, WorkerCapacity::AvailableSlots(2));
    assert_eq!(unbound.child(A).unwrap().verdict(unbound.workers.capacity), ChildVerdict::RunnableUnassigned);
    assert_eq!(unbound.child(B).unwrap().verdict(unbound.workers.capacity), ChildVerdict::Constrained);

    let bound = snapshot(spec, &no_jobs, &bindings(&[(A, "missing"), (B, "also-missing")]), &BTreeMap::new());
    assert_eq!(bound.child(A).unwrap().verdict(bound.workers.capacity), ChildVerdict::Unknown);
    assert_eq!(bound.child(B).unwrap().verdict(WorkerCapacity::Unknown), ChildVerdict::Constrained);
    assert!(bound.uncovered().is_empty(), "unavailable bound inventory must not become unassigned work");
}

#[test]
fn worker_capacity_prefers_safe_exact_counts_and_only_falls_back_to_booleans() {
    use WorkerCapacity::{AvailableSlots, Free, Full, Unknown};

    for (slots, at_capacity, expected) in [
        (json!(0), json!(false), AvailableSlots(0)),
        (json!(7), json!(true), AvailableSlots(7)),
        (json!(9_007_199_254_740_991u64), Value::Null, AvailableSlots(9_007_199_254_740_991)),
        (json!(9_007_199_254_740_992u64), json!(false), Unknown),
        (json!(9_007_199_254_740_992u64), Value::Null, Unknown),
        (json!(-1), json!(true), Unknown),
        (json!(1.5), json!(false), Unknown),
        (json!("2"), json!("false"), Unknown),
        (json!(true), json!(0), Unknown),
        (Value::Null, json!(true), Full),
        (Value::Null, json!(false), Free),
        (Value::Null, Value::Null, Unknown),
    ] {
        let bundle = json!({"available_slots": slots, "at_capacity": at_capacity, "manager_jobs": []});
        let workers = parse_worker_inventory(Some(&bundle));
        assert_eq!(workers.capacity, expected, "{bundle}");
    }
}

#[test]
fn lost_result_absent_job_and_research_without_pr_have_exact_semantics() {
    // Worker exit without issue closure: A's job is not live, B still waits on A's open blocker.
    let job = job_row("job-a", "completed", Some(500));
    let binds = bindings(&[(A, "job-a")]);
    let exited = snapshot(three_spec(), &jobs_bundle(vec![job], Some(2)), &binds, &BTreeMap::new());
    assert!(exited.child(A).unwrap().live_jobs.is_empty(), "terminated worker never covers A");
    assert_eq!(exited.child(B).unwrap().verdict(exited.workers.capacity), ChildVerdict::Constrained);

    // Missing job from native listing is unknown, never termination.
    let inventory = parse_worker_inventory(Some(&jobs_bundle(vec![], Some(2))));
    assert!(inventory.complete && inventory.jobs.is_empty());
    let found_false = parse_worker_inventory(Some(&jobs_bundle(vec![json!({"id":"gone","found":false})], Some(2))));
    assert_eq!(found_false.jobs[0].condition, JobCondition::Unknown);
    assert!(!job_covers_child(&found_false.jobs[0], A, Some("gone")));

    // Bound job absent from native inventory leaves A unknown (never runnable-unassigned); unbound C still intones.
    let absent_a = snapshot(three_spec(), &jobs_bundle(vec![], Some(2)), &binds, &BTreeMap::new());
    assert!(absent_a.child(A).unwrap().worker_unknown && absent_a.child(A).unwrap().verdict(absent_a.workers.capacity) == ChildVerdict::Unknown);
    assert_eq!(absent_a.uncovered(), vec![C]);

    // Research child needs no PR for progress and is not stalled by absent PR alone.
    let mut research = three_spec();
    research.children[2] = child_node(C, true, &["research"]);
    research.closing.insert(C, vec![vec![]]);
    let r_bundle = jobs_bundle(vec![job_row("job-r", "running", None)], Some(1));
    let r_running = snapshot(research, &r_bundle, &bindings(&[(C, "job-r")]), &BTreeMap::new());
    let rc = r_running.child(C).unwrap();
    assert_eq!(rc.kind.as_deref(), Some("research"));
    assert_eq!(rc.open_pull_requests, Some(vec![]));
    assert_eq!(rc.verdict(r_running.workers.capacity), ChildVerdict::CoveredByWorker);
    assert!(!rc.needs_coordinator(r_running.workers.capacity));
}

#[test]
fn partial_stale_and_empty_graphs_never_establish_coordinated_completion() {
    let bundle = jobs_bundle(vec![], Some(1));
    let gh = graph_server({ let mut s = three_spec(); s.bad_parent_for = Some(B); s }).0;
    let err = gather_default(&gh, &bundle);
    assert_eq!(err.err(), Some(rmb::github::Gap::Incomplete), "parent mismatch invalidates membership");

    let partial = graph_server({ let mut s = three_spec(); s.sub_page_size = 2; s.fail_sub_page = Some(1); s }).0;
    let partial_out = gather_default(&partial, &bundle);
    assert_eq!(partial_out.err(), Some(rmb::github::Gap::Incomplete), "partial page 2 leaves full graph incomplete");

    let empty_spec = GraphSpec { epic_open: false, ..GraphSpec::default() };
    let empty = graph_server(empty_spec).0;
    let snap = gather_default(&empty, &bundle).unwrap();
    assert!(snap.children.is_empty() && !snap.coordinated_outcome && snap.completion().is_none());
    assert!(snap.uncovered().is_empty(), "empty child list intones nothing");

    let dir = tempfile::tempdir().unwrap();
    let state_dir = dir.path().join("state");
    let agent = Agent { role: Role::Main, lineage: "ab".repeat(32) };
    let store = Store::new(&state_dir, &agent).unwrap();
    let run = Run::parse(&format!("embark:fixture.example/acme/widgets#{EPIC}:run:{UUID_S}")).unwrap();
    let view = store.execute(&run, Scope::Epic, Command::Register {
        authority: Authority::Observe, plan: Plan { next: Step::Examine, due: 1 },
    }, 10).unwrap();
    let ev = Event::Examined { blockers: None, attention: None, completion: snap.completion() };
    store.record(&run, Scope::Epic, view.record.revision, ev, 20).unwrap();
    let after = store.execute(&run, Scope::Epic, Command::Inspect {}, 30).unwrap();
    assert_eq!(
        store.execute(&run, Scope::Epic, Command::Discharge { revision: after.record.revision, reason: Completion::Coordinated }, 40).unwrap_err().to_string(),
        "Control, authority or evidence prevents this transition",
    );
    assert!(store.execute(&run, Scope::Epic, Command::Discharge { revision: after.record.revision, reason: Completion::Terminated }, 50).is_ok());
}

fn agent_json() -> Value {
    json!({"role": "main", "lineage": "cd".repeat(32)})
}

fn epic_key(endpoint: &str, number: u64) -> String {
    let url = url::Url::parse(endpoint).unwrap();
    let host = url.host_str().unwrap_or("127.0.0.1");
    let authority = match url.port() {
        Some(port) => format!("{host}:{port}"),
        None => host.to_owned(),
    };
    format!("embark:{authority}/acme/widgets#{number}:run:{UUID_S}")
}

fn rmb_raw(state: &Path, endpoint: &str, body: &Value) -> Value {
    let mut child = Process::new(env!("CARGO_BIN_EXE_rmb"))
        .env("XDG_STATE_HOME", state)
        .env("RMB_GITHUB_ENDPOINT", endpoint)
        .env("RMB_GITHUB_TOKEN", "local-only-token")
        .env("RMB_GITHUB_SCOPE", "epic-test")
        .env_remove("RMB_OMP_PID")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .spawn().unwrap();
    child.stdin.take().unwrap().write_all(body.to_string().as_bytes()).unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success(), "rmb failed: {}", String::from_utf8_lossy(&out.stderr));
    serde_json::from_slice(&out.stdout).unwrap()
}

fn rmb_ok(state: &Path, endpoint: &str, body: &Value) -> Value {
    let reply = rmb_raw(state, endpoint, body);
    assert!(reply.get("error").is_none(), "unexpected rmb error: {reply}");
    reply
}

fn tool(state: &Path, endpoint: &str, key: &str, scope: &str, command: Value) -> Value {
    let body = json!({"version": 1, "agent": agent_json(), "key": key,
        "request": {"responsibility": scope, "command": command}});
    rmb_ok(state, endpoint, &body)
}

fn inspect(state: &Path, endpoint: &str, key: &str, scope: &str) -> Value {
    tool(state, endpoint, key, scope, json!({"op": "inspect"}))["inspection"].clone()
}

fn bind_child(state: &Path, ep: &str, child: u64, job_id: &str) {
    let key = epic_key(ep, child);
    let registered = tool(state, ep, &key, "child", json!({
        "op": "register", "authority": "observe",
        "plan": {"next": "wait-dependency", "due": 9_999_999_999_999u64},
    }));
    let _ = registered;
    let rec = inspect(state, ep, &key, "child")["record"].clone();
    let rev = rec["revision"].as_u64().unwrap();
    tool(state, ep, &key, "child", json!({"op": "assign", "revision": rev, "job_id": job_id}));
}

fn native_pass(state: &Path, endpoint: &str, triggers: Value, jobs: Option<Value>) -> Value {
    let mut body = json!({"version": 1, "agent": agent_json(), "triggers": triggers});
    if let Some(jobs) = jobs {
        body["native"] = json!({"jobs": jobs});
    }
    rmb_ok(state, endpoint, &body)
}

fn finish_delivery(state: &Path, endpoint: &str, ticket: &Value) -> String {
    let reply = rmb_ok(state, endpoint, &json!({"version": 1, "agent": agent_json(), "ticket": ticket,
        "observation": {"event": "dispatch", "pending": false}}));
    let text = reply["text"].as_str().unwrap_or_else(|| panic!("dispatch returned no text for {ticket}: {reply}")).to_owned();
    for observation in [json!({"event": "admission"}), json!({"event": "terminal", "reason": "stop"})] {
        rmb_ok(state, endpoint, &json!({"version": 1, "agent": agent_json(), "ticket": ticket, "observation": observation}));
    }
    text
}

#[test]
fn stdio_first_empty_epic_without_native_inventory_is_healthy_and_stays_open() {
    let (gh, _) = graph_server(GraphSpec::default());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let key = epic_key(ep, EPIC);
    tool(dir.path(), ep, &key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let request = native_pass(dir.path(), ep, json!([{}]), None);
    assert_eq!(request["native_sources"], json!(["jobs"]));
    let before = epoch_now();
    let reply = native_pass(dir.path(), ep, json!([{}]), Some(Value::Null));
    assert_eq!(reply["tickets"], json!([]));
    assert!(reply["notice"].is_null(), "{reply}");
    let deadline = reply["deadline"].as_u64().unwrap();
    assert!(deadline >= before + 590_000 && deadline <= epoch_now() + 601_000, "{reply}");
    let record = inspect(dir.path(), ep, &key, "epic")["record"].clone();
    assert!(record["last_success"].is_u64(), "{record}");
    assert!(record["failure"].is_null() && record["discharged"].is_null(), "{record}");
    assert!(record["coverage_notice"].is_null(), "{record}");
}

#[test]
fn stdio_closed_held_and_blocked_children_need_no_native_evidence() {
    let mut spec = GraphSpec::default();
    spec.children = vec![child_node(A, false, &["task"]), child_node(B, true, &["task"]),
        child_node(C, true, &["task"])];
    spec.blockers.insert(C, vec![vec![blocker(A, true)]]);
    let (gh, _) = graph_server(spec);
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let key = epic_key(ep, EPIC);
    tool(dir.path(), ep, &key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let held_key = epic_key(ep, B);
    tool(dir.path(), ep, &held_key, "child", json!({
        "op": "register", "authority": "observe",
        "plan": {"next": "wait-dependency", "due": 9_999_999_999_999u64},
    }));
    let revision = inspect(dir.path(), ep, &held_key, "child")["record"]["revision"].clone();
    tool(dir.path(), ep, &held_key, "child", json!({"op": "hold", "revision": revision, "scope": "child"}));
    assert_eq!(native_pass(dir.path(), ep, json!([{}]), None)["native_sources"], json!(["jobs"]));
    let reply = native_pass(dir.path(), ep, json!([{}]), Some(Value::Null));
    assert_eq!(reply["tickets"], json!([]));
    assert!(reply["notice"].is_null(), "{reply}");
    let record = inspect(dir.path(), ep, &key, "epic")["record"].clone();
    assert!(record["last_success"].is_u64() && record["failure"].is_null(), "{record}");
    assert!(reply["deadline"].as_u64().is_some_and(|due| due > epoch_now()), "{reply}");
    let blocked = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"].clone();
    assert!(blocked["last_success"].is_u64() && blocked["failure"].is_null(), "{blocked}");
}

#[test]
fn stdio_bound_worker_without_capacity_is_covered_but_missing_inventory_is_not() {
    for available in [true, false] {
        let mut spec = GraphSpec::default();
        spec.children.push(child_node(A, true, &["task"]));
        let (gh, _) = graph_server(spec);
        let dir = tempfile::tempdir().unwrap();
        let ep = gh.root.as_str();
        let key = epic_key(ep, EPIC);
        tool(dir.path(), ep, &key, "epic", json!({
            "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
        }));
        bind_child(dir.path(), ep, A, "job-a");
        let _ = native_pass(dir.path(), ep, json!([{"resume": true}]), None);
        let jobs = if available { jobs_bundle(vec![job_row("job-a", "running", None)], None) } else { Value::Null };
        let reply = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs));
        assert_eq!(reply["tickets"], json!([]), "{reply}");
        let child = inspect(dir.path(), ep, &epic_key(ep, A), "child")["record"].clone();
        if available {
            assert!(child["last_success"].is_u64() && child["failure"].is_null(), "{child}");
            assert!(reply["notice"].is_null(), "{reply}");
        } else {
            assert!(child["last_success"].is_null(), "{child}");
            assert_eq!(child["failure"][0], "incomplete", "{child}");
            assert!(reply["notice"].is_string(), "{reply}");
        }
    }
}

#[test]
fn quiet_worker_keeps_ownership_and_wakes_once_per_silent_interval() {
    let mut spec = GraphSpec::default();
    spec.children.push(child_node(A, true, &["task"]));
    let (gh, _) = graph_server(spec);
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let key = epic_key(ep, EPIC);
    tool(dir.path(), ep, &key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let pass = |job: &Value, slots| {
        let bundle = jobs_bundle(vec![job.clone()], slots);
        native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle))
    };
    let mut job = job_row("job-a", "running", None);
    let last = epoch_now() - 300_000;
    job["lastActivity"] = json!(last);
    job["hasRunningJobs"] = json!(false);
    let active = pass(&job, Some(0));
    assert_eq!(active["tickets"], json!([]));
    assert_eq!(active["deadline"], json!(last + EPIC_INTERVAL_MS));

    job["lastActivity"] = json!(epoch_now() - EPIC_INTERVAL_MS);
    for busy in [Value::Null, json!(true)] {
        job["hasRunningJobs"] = busy;
        assert_eq!(pass(&job, Some(0))["tickets"], json!([]));
    }
    job["hasRunningJobs"] = json!(false);
    let quiet = pass(&job, Some(0));
    assert_eq!(quiet["tickets"].as_array().unwrap().len(), 1, "{quiet}");
    let text = finish_delivery(dir.path(), ep, &quiet["tickets"][0]);
    assert!(text.contains("#21") && text.contains("quiet") && !text.contains("unassigned"), "{text}");
    let child = inspect(dir.path(), ep, &epic_key(ep, A), "child");
    assert_eq!(child["record"]["worker_job"], "job-a");
    assert_eq!(pass(&job, None)["tickets"], json!([]), "same quiet spell");

    job["lastActivity"] = json!(epoch_now());
    assert_eq!(pass(&job, None)["tickets"], json!([]));
    assert_eq!(inspect(dir.path(), ep, &key, "epic")["record"]["coverage_notice"]["active"], false);
    job["lastActivity"] = json!(epoch_now() - EPIC_INTERVAL_MS);
    let again = pass(&job, None);
    assert!(finish_delivery(dir.path(), ep, &again["tickets"][0]).contains("quiet"));

    let ended = pass(&job_row("job-a", "failed", Some(epoch_now())), Some(1));
    let text = finish_delivery(dir.path(), ep, &ended["tickets"][0]);
    assert!(text.contains("unassigned") && !text.contains("quiet"), "{text}");
    assert_eq!(gh.source_mutations(), 0);
}

#[test]
fn stdio_boolean_capacity_without_bound_ids_controls_gap_and_notice() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let key = epic_key(ep, EPIC);
    tool(dir.path(), ep, &key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));

    let request = native_pass(dir.path(), ep, json!([{}]), None);
    assert_eq!(request["native_sources"], json!(["jobs"]));
    assert!(request["worker_job_ids"].as_array().is_none_or(Vec::is_empty), "{request}");

    let full = native_pass(dir.path(), ep, json!([{}]), Some(json!({"at_capacity": true})));
    assert_eq!(full["tickets"], json!([]), "{full}");
    assert!(full["notice"].is_null(), "{full}");
    let child_key = epic_key(ep, C);
    for (key, scope) in [(&key, "epic"), (&child_key, "child")] {
        let record = &inspect(dir.path(), ep, key, scope)["record"];
        assert!(record["last_success"].is_u64() && record["failure"].is_null(), "{record}");
        assert!(record["attention"].is_null(), "{record}");
    }
    let last_success = inspect(dir.path(), ep, &child_key, "child")["record"]["last_success"].clone();

    let resume = json!([{"resume": true}]);
    let unknown = native_pass(dir.path(), ep, resume.clone(), Some(json!({"at_capacity": "false"})));
    assert_eq!(unknown["tickets"], json!([]), "{unknown}");
    assert!(unknown["notice"].as_str().is_some_and(|notice| notice.contains("native worker capacity unavailable")), "{unknown}");
    let child = &inspect(dir.path(), ep, &child_key, "child")["record"];
    assert_eq!(child["failure"][0], "incomplete", "{child}");
    assert_eq!(child["last_success"], last_success, "{child}");

    let free = json!({"at_capacity": false});
    let recovered = native_pass(dir.path(), ep, resume.clone(), Some(free.clone()));
    assert!(recovered["notice"].is_null(), "{recovered}");
    assert_eq!(recovered["tickets"].as_array().unwrap().len(), 1, "{recovered}");
    let text = finish_delivery(dir.path(), ep, &recovered["tickets"][0]);
    assert!(text.contains(&format!("#{A}")) && text.contains(&format!("#{C}"))
        && !text.contains(&format!("#{B}")) && text.contains("no automatic dispatch"), "{text}");
    let child = &inspect(dir.path(), ep, &child_key, "child")["record"];
    assert!(child["failure"].is_null(), "{child}");

    let full_again = native_pass(dir.path(), ep, resume.clone(), Some(json!({"at_capacity": true})));
    assert_eq!(full_again["tickets"], json!([]), "{full_again}");
    let free_again = native_pass(dir.path(), ep, resume, Some(free));
    assert_eq!(free_again["tickets"], json!([]), "full capacity does not clear an unresolved notice: {free_again}");
    assert_eq!(gh.source_mutations(), 0);
}

#[test]
fn stdio_boolean_capacity_with_bound_job_waits_when_full_and_isolates_missing_job() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");

    let full = json!({"at_capacity": true, "manager_jobs": [job_row("job-a", "running", None)]});
    let resume = json!([{"resume": true}]);
    let waiting = native_pass(dir.path(), ep, resume.clone(), Some(full));
    assert_eq!(waiting["tickets"], json!([]), "{waiting}");
    assert!(waiting["notice"].is_null(), "{waiting}");
    let a_key = epic_key(ep, A);
    let known = inspect(dir.path(), ep, &a_key, "child")["record"]["last_success"].clone();
    assert!(known.is_u64());

    let reply = native_pass(dir.path(), ep, resume, Some(json!({"at_capacity": false})));
    assert_eq!(reply["tickets"].as_array().unwrap().len(), 1, "{reply}");
    assert!(!reply["notice"].as_str().is_some_and(|notice| notice.contains("native worker capacity unavailable")), "{reply}");
    let affected = &inspect(dir.path(), ep, &a_key, "child")["record"];
    assert_eq!(affected["failure"][0], "incomplete", "{affected}");
    assert_eq!(affected["last_success"], known, "{affected}");
    let unbound = &inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"];
    assert!(unbound["last_success"].is_u64() && unbound["failure"].is_null(), "{unbound}");
    let text = finish_delivery(dir.path(), ep, &reply["tickets"][0]);
    assert!(text.contains(&format!("#{C}")) && !text.contains(&format!("#{A}"))
        && !text.contains(&format!("#{B}")), "{text}");
    assert_eq!(gh.source_mutations(), 0);
}

#[test]
fn stdio_two_pass_binds_worker_delivers_about_c_and_uses_one_timer() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let pr_key = "pr:fixture.example/acme/widgets#42:run:11111111-2222-4333-8444-555555555555".to_owned();
    let pr_due = epoch_now() + 120_000;
    tool(dir.path(), ep, &pr_key, "currency", json!({
        "op": "register", "authority": "observe", "plan": {"next": "wait-review", "due": pr_due},
    }));

    let calls_before = gh.requests().len();
    let pass1 = native_pass(dir.path(), ep, json!([{}]), None);
    assert_eq!(pass1["native_sources"], json!(["jobs"]));
    assert_eq!(gh.requests().len(), calls_before, "native_sources pass one performs zero GitHub reads");
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["last_success"], Value::Null);

    // Pass 2 with durable assign binding on A and boolean-only free capacity.
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = json!({"manager_jobs": [job_a], "at_capacity": false});
    let before_batch = graphql_calls(&gh, "RmbBatch").len();
    let pass2 = native_pass(dir.path(), ep, json!([{}]), Some(bundle.clone()));
    assert_eq!(graphql_calls(&gh, "RmbBatch").len() - before_batch, 2, "one blocker batch + one closing-PR batch for whole epic");
    assert_eq!(pass2["tickets"].as_array().unwrap().len(), 1, "one coordinator ticket about C: {pass2}");
    let deadline = pass2["deadline"].as_u64().unwrap();
    assert!(deadline <= pr_due && deadline >= pr_due - 2_000, "earliest combined epic+PR deadline returned: {deadline} vs {pr_due}");
    let text = finish_delivery(dir.path(), ep, &pass2["tickets"][0]);
    assert!(text.contains(&format!("#{C}")) && !text.contains(&format!("#{A}"))
        && !text.contains(&format!("#{B}")), "message names uncovered C only: {text}");
    assert!(text.contains("no automatic dispatch"));

    // Duplicate hints for the settled matter never replenish or repeat Intonation.
    for seq in [7, 7, 8] {
        let repeat = native_pass(dir.path(), ep, json!([{"hints": [{"key": epic_key(ep, EPIC), "scope": "epic", "sequence": seq}]}]), Some(bundle.clone()));
        assert!(repeat["tickets"].as_array().unwrap().is_empty(), "settled matter not intoned twice: {repeat}");
    }

    // Worker job also bound durably via Assign on child row: assign A -> already covered, then unbind scenario.
    let child_a = inspect(dir.path(), ep, &epic_key(ep, A), "child");
    assert_eq!(child_a["record"]["epic"], json!(EPIC));
    let assigned = tool(dir.path(), ep, &epic_key(ep, A), "child", json!({
        "op": "assign", "revision": child_a["record"]["revision"], "job_id": "job-a",
    }));
    assert_eq!(assigned["inspection"]["record"]["worker_job"], json!("job-a"));

    // Healthy epic deadline on its own is ~600s away (600s interval with no earlier PR deadline).
    let ins = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic");
    let epic_due = ins["record"]["plan"]["due"].as_u64().unwrap();
    let now = epoch_now();
    assert!(epic_due >= now + 590_000 && epic_due <= now + 601_000, "epic healthy 600s deadline: {}", epic_due.saturating_sub(now));

    // Resume rechecks epic graph and workers once in one Considerance and zero PR reads.
    let before_sub = graphql_calls(&gh, "RmbEpicChildren").len();
    let before_batch = graphql_calls(&gh, "RmbBatch").len();
    let before_pulls = gh.requests().iter().filter(|r| r.url.contains("/pulls")).count();
    let resumed = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle));
    assert_eq!(graphql_calls(&gh, "RmbEpicChildren").len() - before_sub, 1, "one graph read on resume");
    assert_eq!(graphql_calls(&gh, "RmbBatch").len() - before_batch, 2, "epic and all child rows share one batched read pass on resume");
    assert_eq!(gh.requests().iter().filter(|r| r.url.contains("/pulls")).count(), before_pulls, "untouched PR still not read");
    assert!(resumed["tickets"].as_array().unwrap().is_empty(), "healthy resumed epic with C unchanged matter stays quiet");
    assert!(gh.source_mutations() == 0);
    assert!(gh.requests().iter().all(|r| r.method == "GET" || r.url == "/graphql"));
}

#[test]
fn stdio_unknown_sibling_capacity_holds_and_stop_never_dispatch_or_duplicate_wake() {
    let mut spec = three_spec();
    spec.blockers.insert(B, vec![vec![blocker(A, true)], vec![]]);
    spec.omit_blocker_page.insert(B, 1);
    let (gh, shared) = graph_server(spec);
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![job_a], Some(2));

    let pass = native_pass(dir.path(), ep, json!([{}]), Some(bundle.clone()));
    assert_eq!(pass["tickets"].as_array().unwrap().len(), 1, "unknown sibling B never suppresses independent C: {pass}");
    let text = finish_delivery(dir.path(), ep, &pass["tickets"][0]);
    assert!(text.contains(&format!("#{C}")) && !text.contains(&format!("#{B}")), "names C not unknown B: {text}");

    let before_http = gh.requests().len();
    let b_view = inspect(dir.path(), ep, &epic_key(ep, B), "child");
    assert_eq!(b_view["record"]["blockers"], Value::Null, "B blockers unknown, not empty");
    assert_eq!(b_view["record"]["last_success"], Value::Null, "failed B blocker read does not advance last_success");
    assert_eq!(b_view["record"]["failure"][0], json!("incomplete"));
    let c_view = inspect(dir.path(), ep, &epic_key(ep, C), "child");
    assert_eq!(c_view["record"]["blockers"], json!([]), "C confirmed empty blockers");
    assert!(c_view["record"]["last_success"].is_u64());
    let b_again = inspect(dir.path(), ep, &epic_key(ep, B), "child");
    assert_eq!(b_again["record"]["revision"], b_view["record"]["revision"]);
    assert_eq!(gh.requests().len(), before_http, "read-only inspection performs zero external queries");

    // Hold C on Child scope: once B blockers complete, C held suppresses coordinator wake.
    shared.lock().unwrap().omit_blocker_page.clear();
    let c_rev = c_view["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "hold", "revision": c_rev, "scope": "child"}));
    let held_c = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert!(held_c["tickets"].as_array().unwrap().is_empty(), "held C not intoned");

    // Release C: recheck runs fresh facts but never repeats a wake for unchanged matter C.
    let c_after_hold = inspect(dir.path(), ep, &epic_key(ep, C), "child");
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "release", "revision": c_after_hold["record"]["revision"], "scope": "child"}));
    let released = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert!(released["tickets"].as_array().unwrap().is_empty(), "release of unchanged already-intoned C does not repeat wake");
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["recheck"], json!([]));

    // B's blocker A closes on GitHub -> B newly uncovered alongside C -> new matter, one ticket for both.
    shared.lock().unwrap().blockers.insert(B, vec![vec![blocker(A, false)]]);
    let changed = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert_eq!(changed["tickets"].as_array().unwrap().len(), 1, "changed uncovered set intones once: {changed}");
    let text2 = finish_delivery(dir.path(), ep, &changed["tickets"][0]);
    assert!(text2.contains(&format!("#{B}")) && !text2.contains(&format!("#{C}")),
        "incremental message names only newly uncovered B and not tracked C: {text2}");

    // Hold Delivery on epic blocks BeginDelivery even when new child D appears uncovered.
    add_child_d(&shared);
    let e_view = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic");
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({"op": "hold", "revision": e_view["record"]["revision"], "scope": "delivery"}));
    let held_d = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert!(held_d["tickets"].as_array().unwrap().is_empty(), "delivery hold suspends epic Intonation: {held_d}");

    // Stop fences whole run group (epic and child coverage rows).
    let e_cur = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic");
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({"op": "stop", "revision": e_cur["record"]["revision"]}));
    let stopped = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle));
    assert!(stopped["tickets"].as_array().unwrap().is_empty() && stopped["deadline"].is_null(), "stopped group has no due work or timer");
}

fn add_child_d(shared: &Arc<Mutex<GraphSpec>>) {
    let mut spec = shared.lock().unwrap();
    if !spec.children.iter().any(|c| c["number"] == json!(24)) {
        spec.children.push(child_node(24, true, &["task"]));
    }
}

#[test]
fn unavailable_job_manager_preserves_retry_and_examines_due_pr() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let epic = epic_key(ep, EPIC);
    let pr = epic_key(ep, 42).replacen("embark:", "pr:", 1);
    for (key, scope) in [(&epic, "epic"), (&pr, "currency")] {
        tool(dir.path(), ep, key, scope, json!({
            "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
        }));
    }

    let triggers = json!([{"resume": true}]);
    let request = native_pass(dir.path(), ep, triggers.clone(), None);
    assert_eq!(request["native_sources"], json!(["jobs"]));
    let now = epoch_now();
    let reply = native_pass(dir.path(), ep, triggers, Some(Value::Null));
    assert!(reply["deadline"].as_u64().is_some_and(|due| due > now), "{reply}");
    assert!(reply["notice"].is_string());
    assert_eq!(reply["tickets"], json!([]));
    let gap = inspect(dir.path(), ep, &epic, "epic");
    assert_eq!(gap["record"]["failure"][0], "incomplete");
    assert_eq!(gap["record"]["last_success"], Value::Null);
    assert_eq!(gh.count_containing("/pulls/42"), 2);
    assert!(inspect(dir.path(), ep, &pr, "currency")["record"]["discharged"].is_string());
}

#[test]
fn stdio_unassigned_runnable_child_without_inventory_or_capacity_has_specific_gap() {
    let mut spec = GraphSpec::default();
    spec.children.push(child_node(A, true, &["task"]));
    let (gh, _) = graph_server(spec);
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let key = epic_key(ep, EPIC);
    tool(dir.path(), ep, &key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let _ = native_pass(dir.path(), ep, json!([{}]), None);
    let reply = native_pass(dir.path(), ep, json!([{}]), Some(Value::Null));
    assert_eq!(reply["tickets"], json!([]), "{reply}");
    assert!(reply["notice"].as_str().is_some_and(|notice| notice.contains("native worker capacity unavailable")), "{reply}");
    let epic = inspect(dir.path(), ep, &key, "epic")["record"].clone();
    assert_eq!(epic["failure"][0], "incomplete", "{epic}");
    assert!(epic["last_success"].is_null());
    let child = inspect(dir.path(), ep, &epic_key(ep, A), "child")["record"].clone();
    assert_eq!(child["failure"][0], "incomplete", "{child}");
    assert!(reply["deadline"].as_u64().is_some_and(|due| due > epoch_now()), "{reply}");
}

#[test]
fn stdio_unknown_capacity_reports_gap_once_without_intoning() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let unknown_cap = jobs_bundle(vec![], None);
    let first = native_pass(dir.path(), ep, json!([{}]), Some(unknown_cap.clone()));
    assert!(first["tickets"].as_array().unwrap().is_empty(), "unknown capacity never intones for dispatch");
    assert!(first["notice"].as_str().is_some_and(|notice| notice.contains("native worker capacity unavailable")),
        "first capacity gap identifies its missing evidence: {first}");
    let second = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(unknown_cap));
    assert!(second["tickets"].as_array().unwrap().is_empty() && second["notice"].is_null(), "unchanged gap not reported repeatedly: {second}");
    let epic_view = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic");
    assert_eq!(epic_view["record"]["last_success"], Value::Null);
    assert_eq!(epic_view["record"]["failure"][0], "incomplete");
    assert_eq!(epic_view["coverage"], "failed");
    let child_view = inspect(dir.path(), ep, &epic_key(ep, C), "child");
    assert_eq!(child_view["record"]["failure"][0], "incomplete");
    assert!(child_view["record"]["last_success"].is_null());
    assert!(second["deadline"].as_u64().is_some_and(|due| due > epoch_now()));
}

fn pr_node(number: u64, state: &str) -> Value {
    json!({
        "number": number, "state": state, "merged": state == "MERGED",
        "headRefName": format!("issue-{number}"),
    })
}

#[test]
fn historical_closed_pr_with_current_pr_and_nested_pr_or_label_gaps() {
    // Installed watch #1556 pattern: historical merged #1537 + current open #1555.
    let mut spec = three_spec();
    spec.closing.insert(C, vec![
        vec![pr_node(1537, "MERGED"), pr_node(1536, "CLOSED")],
        vec![pr_node(1555, "OPEN")],
    ]);
    let gh = graph_server(spec.clone()).0;
    let client = gh.client();
    let bundle = jobs_bundle(vec![job_row("job-c", "running", None)], Some(1));
    let native = native_jobs(&bundle);
    let input = SnapshotInputs {
        native: &native, repository: REPO, epic: EPIC, limits: limits(2),
        bindings: &BTreeMap::new(), holds: &BTreeMap::new(), now_ms: 10,
    };
    let full = gather_snapshot(&client.considerance(), &input).unwrap();
    assert_eq!(full.child(C).unwrap().open_pull_requests, Some(vec![1555]),
        "current open PR #1555 used; historical merged #1537 and closed #1536 not treated as current");

    // Nested gap: current PR sits on omitted page 2 -> current PR facts unknown, A unaffected.
    let mut gap_spec = spec;
    gap_spec.omit_closing_page.insert(C, 1);
    let gap_gh = graph_server(gap_spec).0;
    let gap_snap = gather_default(&gap_gh, &bundle).unwrap();
    assert_eq!(gap_snap.child(C).unwrap().open_pull_requests, None, "omitted current-PR page leaves PR list unknown");
    assert_eq!(gap_snap.child(A).unwrap().open_pull_requests, Some(vec![]), "sibling PR answer stays independent");

    // Nested gap on labels pagination leaves child kind/labels unproven without failing siblings.
    let label_gh = graph_server({ let mut s = three_spec(); s.labels_more = true; s }).0;
    let label_snap = gather_default(&label_gh, &bundle).expect("label gap isolated from membership read");
    assert!(label_snap.children.iter().all(|c| !c.labels_complete && c.kind.is_none()));
    let label_cap = label_snap.workers.capacity;
    assert!(label_snap.coverage.iter().all(|c| c.worker_unknown));
    assert_eq!(label_snap.child(A).unwrap().verdict(label_cap), ChildVerdict::Unknown);
    assert_eq!(label_snap.child(B).unwrap().verdict(label_cap), ChildVerdict::Constrained);
    assert_eq!(label_snap.child(C).unwrap().verdict(label_cap), ChildVerdict::Unknown);
}

fn gather_with(
    gh: &MockGitHub,
    native: &rmb::examination::NativePayload,
    binds: &WorkerBindings,
    holds: &ChildHoldMap,
) -> Result<EpicSnapshot, rmb::github::Gap> {
    let client = gh.client();
    let reads = client.considerance();
    gather_snapshot(&reads, &SnapshotInputs {
        native, repository: REPO, epic: EPIC, limits: limits(2),
        bindings: binds, holds, now_ms: epoch_now(),
    })
}

#[test]
fn exact_job_id_binding_missing_worker_and_duplicate_binding_isolation() {
    let mut missing_impostor = job_row("impostor", "running", None);
    missing_impostor["label"] = json!("gone-job");
    missing_impostor["agentId"] = json!("gone-job");
    let native1 = native_jobs(&jobs_bundle(vec![
        json!({"id": "gone-job", "found": false}), missing_impostor,
    ], Some(3)));
    let binds = bindings(&[(A, "gone-job")]);
    let snap1 = gather_with(&graph_server(three_spec()).0, &native1, &binds, &ChildHoldMap::new()).unwrap();
    let ca = snap1.child(A).unwrap();
    assert!(ca.live_jobs.is_empty() && ca.worker_unknown && ca.verdict(snap1.workers.capacity) == ChildVerdict::Unknown);
    assert!(!snap1.child(C).unwrap().worker_unknown, "unknown bound worker of A does not leak to C");
    assert_eq!(snap1.uncovered(), vec![C]);

    let mut spec2 = three_spec();
    spec2.blockers.insert(B, vec![vec![]]);
    let native2 = native_jobs(&jobs_bundle(vec![job_row("shared-job", "running", None)], Some(4)));
    let dup_binds = bindings(&[(A, "shared-job"), (B, "shared-job")]);
    let snap2 = gather_with(&graph_server(spec2).0, &native2, &dup_binds, &ChildHoldMap::new()).unwrap();
    assert!(snap2.child(A).unwrap().live_jobs.is_empty() && snap2.child(A).unwrap().worker_unknown);
    assert!(snap2.child(B).unwrap().live_jobs.is_empty() && snap2.child(B).unwrap().worker_unknown);
    assert_eq!(snap2.uncovered(), vec![C], "ambiguous shared binding covers neither child nor hides C");

    let native3 = native_jobs(&jobs_bundle(vec![job_row("job-a", "running", None)], Some(3)));
    let exact_binds = bindings(&[(A, "job-a")]);
    let mut holds = ChildHoldMap::new();
    holds.insert(C, [Scope::Delivery].into_iter().collect());
    let snap3 = gather_with(&graph_server(three_spec()).0, &native3, &exact_binds, &holds).unwrap();
    assert_eq!(snap3.child(A).unwrap().live_jobs, vec!["job-a"], "exact job ID covers its bound child");
    assert!(!snap3.child(A).unwrap().worker_unknown);
    assert_eq!(snap3.child(C).unwrap().verdict(snap3.workers.capacity), ChildVerdict::Constrained, "held C constraint stays local");
}

#[test]
fn membership_pageinfo_label_pages_and_epic_reason_fences() {
    let native = native_jobs(&jobs_bundle(vec![], Some(2)));
    let missing_flag = graph_server({ let mut s = three_spec(); s.edge.omit_sub_has_next = true; s }).0;
    assert_eq!(gather_with(&missing_flag, &native, &WorkerBindings::new(), &ChildHoldMap::new()).err(), Some(rmb::github::Gap::Incomplete));

    let mut s = three_spec();
    s.edge.label_pages.insert(C, vec![vec![json!({"name": "area-core"})], vec![json!({"name": "research"})]]);
    let gh_ok = graph_server(s.clone()).0;
    let ok_snap = gather_with(&gh_ok, &native, &WorkerBindings::new(), &ChildHoldMap::new()).unwrap();
    let child_c = ok_snap.children.iter().find(|c| c.number == C).unwrap();
    assert_eq!(child_c.kind.as_deref(), Some("research"), "nested label page 2 followed for child C");
    assert!(child_c.labels_complete && graphql_calls(&gh_ok, "RmbEpicChildLabels").len() == 1);

    s.edge.label_fail_page.insert(C, 1);
    let gh_fail = graph_server(s).0;
    let fail_snap = gather_with(&gh_fail, &native, &WorkerBindings::new(), &ChildHoldMap::new()).unwrap();
    assert!(fail_snap.child(C).unwrap().worker_unknown && !fail_snap.children.iter().find(|c| c.number == C).unwrap().labels_complete);
    assert!(!fail_snap.child(A).unwrap().worker_unknown && !fail_snap.child(B).unwrap().worker_unknown, "label failure isolated to C");

    let mut closed_spec = three_spec();
    closed_spec.epic_open = false;
    for node in &mut closed_spec.children {
        node["state"] = json!("CLOSED");
        node["stateReason"] = json!("COMPLETED");
    }
    let ok_closed = graph_server(closed_spec.clone()).0;
    assert!(gather_with(&ok_closed, &native, &WorkerBindings::new(), &ChildHoldMap::new()).unwrap().coordinated_outcome);
    closed_spec.edge.epic_reason_null = true;
    let null_reason = graph_server(closed_spec).0;
    let null_snap = gather_with(&null_reason, &native, &WorkerBindings::new(), &ChildHoldMap::new()).unwrap();
    assert!(!null_snap.epic_closed_completed && !null_snap.coordinated_outcome && null_snap.completion().is_none(),
        "closed epic with null state_reason never discharges");
}

fn finish_all(state: &Path, endpoint: &str, reply: &Value) {
    for ticket in reply["tickets"].as_array().into_iter().flatten() {
        finish_delivery(state, endpoint, ticket);
    }
}

#[test]
fn stdio_unknown_worker_and_null_capacity_preserve_last_success_and_epic_fence() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let key = epic_key(ep, EPIC);
    let legacy_epic = key.strip_prefix("embark:").unwrap().split(":run:").next().unwrap().replace('#', "/");
    let legacy_body = json!({"version": 1, "agent": agent_json(), "legacy_epic": legacy_epic});
    assert!(rmb_raw(dir.path(), ep, &legacy_body).get("error").is_some(), "retired legacy routing is rejected");
    tool(dir.path(), ep, &key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    assert!(rmb_raw(dir.path(), ep, &legacy_body).get("error").is_some(), "retired legacy routing remains rejected");

    shared.lock().unwrap().blockers.insert(B, vec![vec![]]);
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let healthy = jobs_bundle(vec![job_a.clone()], Some(3));
    let first = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(healthy));
    finish_all(dir.path(), ep, &first);
    let b_before = inspect(dir.path(), ep, &epic_key(ep, B), "child")["record"].clone();
    assert_eq!(b_before["blockers"], json!([]));

    let null_slots = jobs_bundle(vec![job_a.clone()], None);
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(null_slots));
    let b_after_slots = inspect(dir.path(), ep, &epic_key(ep, B), "child")["record"].clone();
    assert_eq!(b_after_slots["last_success"], b_before["last_success"], "null available_slots never advances last_success");
    assert_eq!(b_after_slots["failure"][0], json!("incomplete"));

    let b_assign_rev = b_after_slots["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, B), "child", json!({"op": "assign", "revision": b_assign_rev, "job_id": "bound-b"}));
    let mut impostor = job_row("other-id", "running", None);
    impostor["label"] = json!("bound-b");
    let missing_worker = jobs_bundle(vec![job_a, json!({"id": "bound-b", "found": false}), impostor], Some(5));
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(missing_worker));
    let b_after_missing = inspect(dir.path(), ep, &epic_key(ep, B), "child")["record"].clone();
    assert_eq!(b_after_missing["last_success"], b_before["last_success"], "found:false bound job never advances last_success");
    assert_eq!(b_after_missing["failure"][0], json!("incomplete"));
}

#[test]
fn stdio_closed_and_removed_children_retire_and_reopen_reactivates() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![job_a], Some(3));
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    let a_rev = inspect(dir.path(), ep, &epic_key(ep, A), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, A), "child", json!({"op": "assign", "revision": a_rev, "job_id": "job-a"}));
    let pass1 = native_pass(dir.path(), ep, json!([{}]), None);
    assert!(pass1["worker_job_ids"].as_array().is_some_and(|ids| ids.contains(&json!("job-a"))), "bound A listed in pass 1: {pass1}");

    {
        let mut spec = shared.lock().unwrap();
        spec.children[0]["state"] = json!("CLOSED");
        spec.children[0]["stateReason"] = json!("COMPLETED");
    }
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, A), "child")["record"]["discharged"], json!("terminated"));
    let pass_after_close = native_pass(dir.path(), ep, json!([{}]), None);
    if let Some(ids) = pass_after_close["worker_job_ids"].as_array() {
        assert!(!ids.contains(&json!("job-a")), "retired closed child binding not requested on pass 1: {pass_after_close}");
    }

    shared.lock().unwrap().children.retain(|node| node["number"].as_u64() != Some(C));
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["discharged"], json!("terminated"),
        "child removed from graph retired on verified membership");

    shared.lock().unwrap().children[0]["state"] = json!("OPEN");
    shared.lock().unwrap().children[0]["stateReason"] = Value::Null;
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle));
    let a_reopened = inspect(dir.path(), ep, &epic_key(ep, A), "child")["record"].clone();
    assert!(a_reopened["discharged"].is_null() && a_reopened["last_success"].as_u64().is_some(),
        "reopened child row reactivated and examined");
}

#[test]
fn stdio_recurring_uncovered_set_after_clearance_emits_new_identity() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle1 = jobs_bundle(vec![job_a.clone()], Some(3));
    let r1 = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle1));
    assert_eq!(r1["tickets"].as_array().unwrap().len(), 1, "initial C occurrence intoned once: {r1}");
    let first_ticket = r1["tickets"][0].clone();
    finish_delivery(dir.path(), ep, &first_ticket);
    let settled_repeat = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![job_a.clone()], Some(3))));
    assert!(settled_repeat["tickets"].as_array().unwrap().is_empty(), "uncleared settled matter does not repeat on resume");

    let mut job_c = job_row("job-c", "running", None);
    bind_child(dir.path(), ep, C, "job-c");
    let covered = jobs_bundle(vec![job_a.clone(), job_c.clone()], Some(3));
    let cleared_pass = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(covered));
    assert!(cleared_pass["tickets"].as_array().unwrap().is_empty());
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["coverage_notice"]["active"], json!(false));

    job_c["status"] = json!("completed");
    job_c["endTime"] = json!(epoch_now());
    let recurred = jobs_bundle(vec![job_a, job_c], Some(3));
    let r3 = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(recurred));
    assert_eq!(r3["tickets"].as_array().unwrap().len(), 1, "uncovered C again after clearance must wake coordinator: {r3}");
    assert_ne!(r3["tickets"][0]["remembrance"], first_ticket["remembrance"], "new occurrence uses new Remembrance generation");
}

fn native_row(id: &str, status: &str, end: Option<u64>) -> Value {
    json!({
        "id": id, "found": true, "status": status, "startTime": 100, "endTime": end,
        "agentId": "agent-native", "ownerId": Value::Null, "type": "task", "label": "worker-native",
        "resultText": if end.is_some() { json!("done") } else { Value::Null }, "errorText": Value::Null,
    })
}

#[test]
fn native_api_row_shape_and_durable_binding_unknowns_stay_per_child() {
    let mut gone = native_row("gone-job", "running", None);
    gone["found"] = json!(false);
    let rows = vec![json!({"status": "running"}), gone];
    let native = native_jobs(&jobs_bundle(rows, Some(3)));
    let binds = bindings(&[(C, "gone-job")]);
    let snap = gather_with(&graph_server(three_spec()).0, &native, &binds, &ChildHoldMap::new()).unwrap();
    assert!(snap.workers.complete, "id-less malformed row is not a global capacity failure");
    assert!(snap.child(C).unwrap().worker_unknown && snap.child(C).unwrap().verdict(snap.workers.capacity) == ChildVerdict::Unknown);
    assert!(!snap.child(A).unwrap().worker_unknown, "malformed row without ID never leaks to unbound sibling A");
    assert_eq!(snap.uncovered(), vec![A], "complete sibling A remains eligible for coordinator Intonation");

    let running = native_jobs(&jobs_bundle(vec![native_row("job-a", "running", None)], Some(3)));
    let binds_a = bindings(&[(A, "job-a")]);
    let snap_run = gather_with(&graph_server(three_spec()).0, &running, &binds_a, &ChildHoldMap::new()).unwrap();
    assert_eq!(snap_run.child(A).unwrap().live_jobs, vec!["job-a"], "real native API row shape covers via durable assign");
}

#[test]
fn stdio_native_api_bundle_flow_and_target_only_incremental_message() {
    let (gh, shared) = graph_server(three_spec());
    shared.lock().unwrap().children.push(child_node(25, true, &["task"]));
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let pass1 = native_pass(dir.path(), ep, json!([{}]), None);
    assert_eq!(pass1["native_sources"], json!(["jobs"]));
    assert!(pass1["worker_job_ids"].as_array().is_some_and(|ids| ids.contains(&json!("job-a"))),
        "durable assign drives pass-1 worker_job_ids: {pass1}");
    let running_bundle = jobs_bundle(vec![native_row("job-a", "running", None)], Some(4));
    let first = native_pass(dir.path(), ep, json!([{}]), Some(running_bundle));
    assert_eq!(first["tickets"].as_array().unwrap().len(), 1);
    let text1 = finish_delivery(dir.path(), ep, &first["tickets"][0]);
    assert!(text1.contains("#23") && text1.contains("#25") && !text1.contains("#21"), "initial C,E targets named: {text1}");

    shared.lock().unwrap().children.push(child_node(26, true, &["task"]));
    let grown = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![native_row("job-a", "running", None)], Some(4))));
    assert_eq!(grown["tickets"].as_array().unwrap().len(), 1, "new child #26 wakes once: {grown}");
    let text2 = finish_delivery(dir.path(), ep, &grown["tickets"][0]);
    assert!(text2.contains("#26") && !text2.contains("#23") && !text2.contains("#25") && !text2.contains("#21"),
        "incremental message names only newly uncovered child: {text2}");

    bind_child(dir.path(), ep, 26, "gone-native");
    let mut gone_row = native_row("gone-native", "running", None);
    gone_row["found"] = json!(false);
    let gone_pass = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![native_row("job-a", "running", None), gone_row], Some(4))));
    assert!(gone_pass["tickets"].as_array().unwrap().is_empty(), "sibling worker found:false never re-intones tracked C,E: {gone_pass}");
}

#[test]
fn stdio_malformed_row_still_intones_complete_sibling() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![json!({"status": "running"}), job_a], Some(3));
    let pass = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle));
    assert_eq!(pass["tickets"].as_array().unwrap().len(), 1, "one malformed row never suppresses complete sibling Intonation: {pass}");
    let text = finish_delivery(dir.path(), ep, &pass["tickets"][0]);
    assert!(text.contains(&format!("#{C}")) && !text.contains(&format!("#{A}")), "ticket names complete sibling C only: {text}");
}

#[test]
fn stdio_omitted_closing_pr_page_unknown_never_intones() {
    let mut spec = three_spec();
    spec.omit_closing_page.insert(C, 0);
    let (gh, _) = graph_server(spec);
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![job_a], Some(3));
    let pass = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert!(pass["tickets"].as_array().unwrap().is_empty(), "omitted closing-PR page on only runnable child emits no ticket: {pass}");
    let c_rec = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"].clone();
    assert!(c_rec["last_success"].is_null() && c_rec["failure"][0] == json!("incomplete"));
    let native = native_jobs(&bundle);
    let snap = gather_with(&gh, &native, &WorkerBindings::new(), &ChildHoldMap::new()).unwrap();
    assert_eq!(snap.child(C).unwrap().verdict(snap.workers.capacity), ChildVerdict::Unknown);
}

#[test]
fn stdio_removed_child_readded_intones_new_occurrence() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![job_a], Some(3));
    let r1 = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert_eq!(r1["tickets"].as_array().unwrap().len(), 1);
    let t1 = r1["tickets"][0].clone();
    finish_delivery(dir.path(), ep, &t1);

    shared.lock().unwrap().children.retain(|node| node["number"].as_u64() != Some(C));
    native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle.clone()));
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["discharged"], json!("terminated"));
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["coverage_notice"]["active"], json!(false),
        "verified removal clears prior notice");

    shared.lock().unwrap().children.push(child_node(C, true, &["task"]));
    let r3 = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle));
    assert_eq!(r3["tickets"].as_array().unwrap().len(), 1, "re-added uncovered child wakes with new occurrence: {r3}");
    assert_ne!(r3["tickets"][0]["remembrance"], t1["remembrance"]);
    finish_delivery(dir.path(), ep, &r3["tickets"][0]);
}

#[test]
fn stdio_notice_subset_unknown_and_per_child_recurrence() {
    let (gh, shared) = graph_server(three_spec());
    shared.lock().unwrap().children.push(child_node(25, true, &["task"]));
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let r1 = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![], Some(4))));
    assert_eq!(r1["tickets"].as_array().unwrap().len(), 1, "initial uncovered set A,C,E intoned once: {r1}");
    let t1 = r1["tickets"][0].clone();
    let text1 = finish_delivery(dir.path(), ep, &t1);
    assert!(text1.contains("#21") && text1.contains("#23") && text1.contains("#25"), "{text1}");

    // Bound worker A reports found:false -> A leaves uncovered set for Unknown -> {C,E} subset stays quiet.
    let a_rev = inspect(dir.path(), ep, &epic_key(ep, A), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, A), "child", json!({"op": "assign", "revision": a_rev, "job_id": "job-gone-a"}));
    let gone_a = jobs_bundle(vec![json!({"id": "job-gone-a", "found": false})], Some(4));
    let subset = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(gone_a.clone()));
    assert!(subset["tickets"].as_array().unwrap().is_empty(), "{{A,C,E}} -> {{C,E}} with unknown A must not re-intone C,E: {subset}");

    // Holding C leaves only E, still a subset of tracked already-intoned children -> quiet.
    let c_rev = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "hold", "revision": c_rev, "scope": "child"}));
    let held = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(gone_a));
    assert!(held["tickets"].as_array().unwrap().is_empty(), "held sibling leaving set stays quiet: {held}");
    let c_rev2 = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "release", "revision": c_rev2, "scope": "child"}));

    // C covered by a verified running worker prunes C only; E remains tracked. C returning wakes once fresh.
    let job_c = job_row("job-c-live", "running", None);
    let c_rev3 = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "assign", "revision": c_rev3, "job_id": "job-c-live"}));
    let covered_c = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![job_c.clone()], Some(4))));
    assert!(covered_c["tickets"].as_array().unwrap().is_empty(), "C resolved while E still uncovered stays quiet: {covered_c}");
    let term_c = job_row("job-c-live", "completed", Some(epoch_now()));
    let c_return = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![term_c], Some(4))));
    assert_eq!(c_return["tickets"].as_array().unwrap().len(), 1,
        "one child clearing and returning while another stays uncovered must wake once: {c_return}");
    assert_ne!(c_return["tickets"][0]["remembrance"], t1["remembrance"]);
    let text2 = finish_delivery(dir.path(), ep, &c_return["tickets"][0]);
    assert!(text2.contains("#23") && !text2.contains("#25") && !text2.contains("#21"),
        "recurrence names only returning C and never unresolved sibling E or unknown A: {text2}");
    let settled_again = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs_bundle(vec![], Some(4))));
    assert!(settled_again["tickets"].as_array().unwrap().is_empty(), "no repeat after recurrence settled: {settled_again}");
}

#[test]
fn stdio_new_child_during_active_delivery_defers_until_terminal_refresh() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let running_bundle = jobs_bundle(vec![native_row("job-a", "running", None)], Some(4));
    let first = native_pass(dir.path(), ep, json!([{}]), Some(running_bundle.clone()));
    assert_eq!(first["tickets"].as_array().unwrap().len(), 1, "initial C intoned and left active in delivery: {first}");
    let active_ticket = first["tickets"][0].clone();
    let dispatch_reply = rmb_ok(dir.path(), ep, &json!({"version": 1, "agent": agent_json(), "ticket": active_ticket,
        "observation": {"event": "dispatch", "pending": false}}));
    assert!(dispatch_reply["text"].is_string(), "initial ticket dispatch text before admission: {dispatch_reply}");
    rmb_ok(dir.path(), ep, &json!({"version": 1, "agent": agent_json(), "ticket": active_ticket, "observation": {"event": "admission"}}));

    shared.lock().unwrap().children.push(child_node(25, true, &["task"]));
    let hint = json!([{"hints": [{"key": epic_key(ep, EPIC), "scope": "epic", "sequence": 1}]}]);
    let during = native_pass(dir.path(), ep, hint, Some(running_bundle.clone()));
    assert!(during["tickets"].as_array().unwrap().is_empty(),
        "new child during active prior delivery is deferred, not fenced away: {during}");
    let mid_rec = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"].clone();
    assert_eq!(mid_rec["deferred"], json!(true), "deferred flag set on epic record during active delivery");
    assert_eq!(mid_rec["delivery"]["state"], json!("admitted"), "prior admitted delivery stays active");
    assert_eq!(mid_rec["delivery"]["attempts"], json!(1), "prior delivery attempts preserved");

    rmb_ok(dir.path(), ep, &json!({"version": 1, "agent": agent_json(), "ticket": active_ticket,
        "observation": {"event": "terminal", "reason": "stop"}}));
    let refreshed = native_pass(dir.path(), ep, json!([{}]), Some(running_bundle));
    assert_eq!(refreshed["tickets"].as_array().unwrap().len(), 1,
        "terminal refresh selects deferred new-child matter without waiting for 600s poll: {refreshed}");
    let text = finish_delivery(dir.path(), ep, &refreshed["tickets"][0]);
    assert!(text.contains("#25") && !text.contains("#23") && !text.contains("#21"),
        "post-refresh wake names only new child E and not tracked C: {text}");
    let final_rec = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"].clone();
    assert_ne!(final_rec["deferred"], json!(true));
}

fn observe_native(state: &Path, endpoint: &str, ticket: &Value, observation: Value) -> Value {
    rmb_ok(state, endpoint, &json!({"version": 1, "agent": agent_json(), "ticket": ticket, "observation": observation}))
}

#[test]
fn stdio_empty_target_dispatch_settles_in_rust_and_new_child_delivers() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let first = native_pass(dir.path(), ep, json!([{}]), Some(jobs_bundle(vec![], Some(4))));
    assert_eq!(first["tickets"].as_array().unwrap().len(), 1);
    let stale_ticket = first["tickets"][0].clone();

    // Before dispatch, worker-cover A (via durable assign) and hold A and C on Child scope so targets leave uncovered.
    bind_child(dir.path(), ep, A, "job-a-live");
    for child in [A, C] {
        let rev = inspect(dir.path(), ep, &epic_key(ep, child), "child")["record"]["revision"].as_u64().unwrap();
        tool(dir.path(), ep, &epic_key(ep, child), "child", json!({"op": "hold", "revision": rev, "scope": "child"}));
    }
    let jobs = jobs_bundle(vec![native_row("job-a-live", "running", None)], Some(4));
    let dispatch = observe_native(dir.path(), ep, &stale_ticket, json!({"event": "dispatch", "pending": false}));
    assert!(dispatch["text"].is_null(), "empty dispatch-time target list returns no stale or generic text: {dispatch}");
    let after_dispatch = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"].clone();
    assert_eq!(after_dispatch["delivery"]["state"], json!("rejected"),
        "empty dispatch settles Queued attempt as Rejected inside Rust (never stranded Queued): {after_dispatch}");
    assert!(after_dispatch["delivery"]["retry_at"].is_u64());

    // A new child arrives while the refused attempt's backoff is still pending: must receive delivery promptly.
    shared.lock().unwrap().children.push(child_node(26, true, &["task"]));
    let next_pass = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs));
    assert_eq!(next_pass["tickets"].as_array().unwrap().len(), 1,
        "new child gets delivery despite prior refused attempt backoff (no indefinite active fence): {next_pass}");
    assert_ne!(next_pass["tickets"][0]["remembrance"], stale_ticket["remembrance"]);
    let text = finish_delivery(dir.path(), ep, &next_pass["tickets"][0]);
    assert!(text.contains("#26") && !text.contains("#21") && !text.contains("#23") && !text.contains("Work has stalled"),
        "new child delivery names only #26: {text}");
    let settled = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["delivery"]["state"].clone();
    assert_eq!(settled, json!("finished"), "new child delivery completed cleanly");
}

#[test]
fn stdio_retry_reconciliation_cleared_targets_interrupted() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    // Initial uncovered set A, C (B blocked by open A).
    let r1 = native_pass(dir.path(), ep, json!([{}]), Some(jobs_bundle(vec![], Some(4))));
    assert_eq!(r1["tickets"].as_array().unwrap().len(), 1);
    let t1 = r1["tickets"][0].clone();
    let text1 = observe_native(dir.path(), ep, &t1, json!({"event": "dispatch", "pending": false}));
    assert!(text1["text"].as_str().is_some_and(|s| s.contains("#21") && s.contains("#23")));
    observe_native(dir.path(), ep, &t1, json!({"event": "admission"}));
    observe_native(dir.path(), ep, &t1, json!({"event": "terminal", "reason": "aborted"}));
    let d1 = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["delivery"].clone();
    assert_eq!(d1["state"], json!("interrupted"));
    let retry_at = d1["retry_at"].as_u64().unwrap();
    assert!(retry_at > epoch_now(), "retry_at in future backoff");

    // During backoff: A covered by worker, C held, new child #26 uncovered. Old targets all leave uncovered set.
    bind_child(dir.path(), ep, A, "job-a-cover");
    let c_rev = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "hold", "revision": c_rev, "scope": "child"}));
    shared.lock().unwrap().children.push(child_node(26, true, &["task"]));
    assert!(epoch_now() < retry_at, "pass runs strictly inside backoff before retry_at");
    let jobs = jobs_bundle(vec![native_row("job-a-cover", "running", None)], Some(4));
    let fresh_b = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(jobs));
    assert_eq!(fresh_b["tickets"].as_array().unwrap().len(), 1,
        "new child #26 receives prompt attention inside backoff once old targets covered/held: {fresh_b}");
    assert_ne!(fresh_b["tickets"][0]["remembrance"], t1["remembrance"], "cleared old retry ID not reused for B");
    let text2 = finish_delivery(dir.path(), ep, &fresh_b["tickets"][0]);
    assert!(text2.contains("#26") && !text2.contains("#21") && !text2.contains("#23") && !text2.contains("Work has stalled"),
        "new child notice names only #26 with no generic fallback: {text2}");
    let final_d = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["delivery"].clone();
    assert_eq!(final_d["attempts"], json!(1), "new child gets its own fresh budget, prior budget not reused");
}

#[test]
fn stdio_retry_reconciliation_surviving_refused_keeps_budget_then_delivers_new() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    let r1 = native_pass(dir.path(), ep, json!([{}]), Some(jobs_bundle(vec![], Some(4))));
    assert_eq!(r1["tickets"].as_array().unwrap().len(), 1);
    let t1 = r1["tickets"][0].clone();
    observe_native(dir.path(), ep, &t1, json!({"event": "dispatch", "pending": false}));
    observe_native(dir.path(), ep, &t1, json!({"event": "refused"}));
    let d1 = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["delivery"].clone();
    assert_eq!(d1["state"], json!("rejected"));
    let retry_at = d1["retry_at"].as_u64().unwrap();

    // Prior C target held during backoff; A survives. New child #26 appears during backoff.
    let c_rev = inspect(dir.path(), ep, &epic_key(ep, C), "child")["record"]["revision"].as_u64().unwrap();
    tool(dir.path(), ep, &epic_key(ep, C), "child", json!({"op": "hold", "revision": c_rev, "scope": "child"}));
    shared.lock().unwrap().children.push(child_node(26, true, &["task"]));
    let bundle = jobs_bundle(vec![], Some(4));
    assert!(epoch_now() < retry_at, "backoff pass before retry_at");
    let early = native_pass(dir.path(), ep, json!([{}]), Some(bundle.clone()));
    assert!(early["tickets"].as_array().unwrap().is_empty(), "no retry emitted before retry_at backoff elapsed");
    let early_plan = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"]["plan"]["due"].as_u64().unwrap();
    assert!(early_plan <= retry_at, "retry deadline scheduled at retry_at rather than 600s poll");

    while epoch_now() < retry_at + 50 {
        std::thread::sleep(Duration::from_millis(50));
    }
    let retry_pass = native_pass(dir.path(), ep, json!([{}]), Some(bundle.clone()));
    assert_eq!(retry_pass["tickets"].as_array().unwrap().len(), 1, "due retry emits one ticket: {retry_pass}");
    let rt = retry_pass["tickets"][0].clone();
    assert_eq!(rt["remembrance"], t1["remembrance"], "surviving matters retry on original notice ID");
    let mid = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"].clone();
    assert_eq!(mid["delivery"]["attempts"], json!(2), "retry increments attempt without resetting budget");
    assert_eq!(mid["deferred"], json!(true), "new child #26 deferred for prompt post-retry refresh");

    let retry_text = observe_native(dir.path(), ep, &rt, json!({"event": "dispatch", "pending": false}))["text"].clone();
    let retry_text = retry_text.as_str().unwrap_or_default();
    assert!(retry_text.contains("#21") && !retry_text.contains("#23") && !retry_text.contains("#26")
        && !retry_text.contains("Work has stalled"),
        "retry text names only surviving A, not held C or new #26: {retry_text}");
    observe_native(dir.path(), ep, &rt, json!({"event": "admission"}));
    observe_native(dir.path(), ep, &rt, json!({"event": "terminal", "reason": "stop"}));

    let after_retry = native_pass(dir.path(), ep, json!([{}]), Some(bundle));
    assert_eq!(after_retry["tickets"].as_array().unwrap().len(), 1,
        "new child receives prompt independent wake on terminal refresh without hint: {after_retry}");
    assert_ne!(after_retry["tickets"][0]["remembrance"], t1["remembrance"]);
    let new_text = finish_delivery(dir.path(), ep, &after_retry["tickets"][0]);
    assert!(new_text.contains("#26") && !new_text.contains("#21") && !new_text.contains("#23")
        && !new_text.contains("Work has stalled"),
        "post-retry new-child text names only #26: {new_text}");
    let settled = native_pass(dir.path(), ep, json!([{}]), Some(jobs_bundle(vec![], Some(4))));
    assert!(settled["tickets"].as_array().unwrap().is_empty(), "no generic or repeat wake once settled");
}

#[test]
fn stdio_busy_lineage_defers_epic_without_losing_due_delivery() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![job_a], Some(3));
    let busy = native_pass(dir.path(), ep, json!([{"pending": true}]), Some(bundle.clone()));
    assert!(busy["tickets"].as_array().unwrap().is_empty(), "busy lineage defers ticket rather than admitting: {busy}");
    let deferred_rec = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"].clone();
    assert_eq!(deferred_rec["deferred"], json!(true), "deferred marker recorded for next non-busy pass");
    let after = native_pass(dir.path(), ep, json!([{}]), Some(bundle));
    assert_eq!(after["tickets"].as_array().unwrap().len(), 1, "deferred due epic delivers on next pass: {after}");
    let after_rec = inspect(dir.path(), ep, &epic_key(ep, EPIC), "epic")["record"].clone();
    assert_ne!(after_rec["deferred"], json!(true));
}

#[test]
fn stdio_snapshot_cache_separates_distinct_run_bindings() {
    let (gh, _) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    let bound_key = epic_key(ep, EPIC).replace(UUID_S, "00000000-0000-4000-8000-000000000001");
    let unbound_key = epic_key(ep, EPIC).replace(UUID_S, "11111111-1111-4111-8111-111111111111");
    let first = tool(dir.path(), ep, &bound_key, "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    assert!(first["error"].is_null(), "{first}");
    // Older versions could persist both runs. Seed that state without bypassing
    // the production registration fence for new runs.
    let db = rusqlite::Connection::open(dir.path().join(format!("daily-driver/rmb/main-{}.sqlite", "cd".repeat(32)))).unwrap();
    db.execute("INSERT INTO obligations(run,responsibility,record) SELECT ?1,responsibility,record FROM obligations WHERE run=?2",
        [serde_json::to_string(&Run::parse(&unbound_key).unwrap()).unwrap(),
         serde_json::to_string(&Run::parse(&bound_key).unwrap()).unwrap()]).unwrap();
    drop(db);
    for (subject, job_id) in [(A, "job-1"), (C, "job-c")] {
        let child_key = bound_key.replace(&format!("#{EPIC}:"), &format!("#{subject}:"));
        tool(dir.path(), ep, &child_key, "child", json!({
            "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
        }));
        tool(dir.path(), ep, &child_key, "child", json!({"op": "assign", "revision": 1, "job_id": job_id}));
    }
    let bundle = jobs_bundle(vec![job_row("job-1", "running", None), job_row("job-c", "running", None)], Some(3));
    let pass = native_pass(dir.path(), ep, json!([{"resume": true}]), Some(bundle));
    assert_eq!(pass["tickets"].as_array().unwrap().len(), 1,
        "only unbound second run has uncovered children; first run snapshot must not be reused: {pass}");
    let text = finish_delivery(dir.path(), ep, &pass["tickets"][0]);
    assert!(text.contains(&format!("#{A}")) && text.contains(&format!("#{C}")),
        "unbound second run names both A and C despite first run cached bindings: {text}");
}

struct SnapshotConsumer<'a> {
    client: &'a rmb::github::Client,
    native: rmb::examination::NativePayload,
}

impl Consumer for SnapshotConsumer<'_> {
    fn now(&self) -> u64 { epoch_now() }

    fn examine(&mut self, work: &Inspection<'_>) -> Examination {
        let (full_repo, _) = work.run.subject();
        let repo = full_repo.split_once('/').map_or(full_repo, |(_, r)| r);
        let input = SnapshotInputs {
            native: &self.native, repository: repo, epic: EPIC, limits: limits(2),
            bindings: &BTreeMap::new(), holds: &BTreeMap::new(), now_ms: self.now(),
        };
        match gather_snapshot(&self.client.considerance(), &input) {
            Ok(snap) => match snap.child(work.run.subject().1) {
                Some(cov) if cov.blockers.is_some() => Examination {
                    evidence: Event::Examined { blockers: cov.record_blockers(), attention: None, completion: None },
                    changed: true, earlier: None, reconciled: None,
                },
                _ => Examination {
                    evidence: Event::Failed(rmb::obligations::Failure::Incomplete),
                    changed: false, earlier: None, reconciled: None,
                },
            },
            Err(_) => Examination {
                evidence: Event::Failed(rmb::obligations::Failure::Incomplete),
                changed: false, earlier: None, reconciled: None,
            },
        }
    }

    fn decide(&mut self, _: &Inspection<'_>) -> Decision { Decision::Wait }
    fn update(&mut self, _: &Inspection<'_>, _: Uuid) -> Outcome { Outcome::Rejected }
    fn emit(&mut self, _: &Inspection<'_>, _: Output) {}
}

#[test]
fn revision_change_during_pending_batch_discards_only_stale_child_decision() {
    let gate = Arc::new((Mutex::new((false, false)), Condvar::new()));
    let mut spec = three_spec();
    spec.batch_gate = Some(gate.clone());
    let gh = graph_server(spec).0;
    let dir = tempfile::tempdir().unwrap();
    let state_dir = dir.path().join("state");
    let agent = Agent { role: Role::Main, lineage: "ef".repeat(32) };
    let store = Store::new(&state_dir, &agent).unwrap();
    let ep = gh.root.as_str();
    let base_run = Run::parse(&epic_key(ep, EPIC)).unwrap();
    for subject in [B, C] {
        let run = base_run.for_subject(subject);
        store.execute(&run, Scope::Child, Command::Register {
            authority: Authority::Observe, plan: Plan { next: Step::WaitWorker, due: 1 },
        }, 10).unwrap();
    }
    let client = gh.client();
    let native = native_jobs(&jobs_bundle(vec![], Some(2)));
    let consumer_cell = Mutex::new(SnapshotConsumer { client: &client, native });
    std::thread::scope(|scope| {
        scope.spawn(|| {
            let mut consumer = consumer_cell.lock().unwrap();
            store.consider(&Trigger::default(), &mut *consumer).unwrap();
        });
        // Wait until the batch HTTP request is in flight and blocked on the endpoint.
        let (lock, cv) = gate.as_ref();
        let mut state = lock.lock().unwrap();
        while !state.0 {
            state = cv.wait_timeout(state, Duration::from_secs(5)).unwrap().0;
        }
        drop(state);
        // Concurrent write bumps child C's revision while batch is pending.
        let c_run = base_run.for_subject(C);
        store.execute(&c_run, Scope::Child, Command::Assign {
            revision: 1, job_id: "concurrent-job-C".to_owned(),
        }, 50).unwrap();
        let mut state = lock.lock().unwrap();
        state.1 = true;
        cv.notify_all();
    });
    let b_run = base_run.for_subject(B);
    let c_run = base_run.for_subject(C);
    let b_rec = store.execute(&b_run, Scope::Child, Command::Inspect {}, 100).unwrap();
    let c_rec = store.execute(&c_run, Scope::Child, Command::Inspect {}, 100).unwrap();
    assert_eq!(b_rec.record.blockers, Some(vec![A]), "unaffected child B committed complete batch evidence");
    assert!(b_rec.record.last_success.is_some());
    assert_eq!(c_rec.record.worker_job.as_deref(), Some("concurrent-job-C"), "concurrent write preserved");
    assert!(c_rec.record.last_success.is_none(), "stale decision for changed child C discarded, not committed");
}

const DELEGATED_EPIC_KEY: &str = "embark:github.com/acme/widgets#20:run:fa6a4974-da61-44b9-95e3-7a50f93198ac";
const DELEGATED_CHILD_A_KEY: &str = "embark:github.com/acme/widgets#21:run:fa6a4974-da61-44b9-95e3-7a50f93198ac";
const DELEGATED_CHILD_B_KEY: &str = "embark:github.com/acme/widgets#22:run:fa6a4974-da61-44b9-95e3-7a50f93198ac";

fn configure_delegated_epic(fake: &FakeGh) {
    let first_page = conn_page(&[child_node(A, true, &["task"])], true, "sub-1");
    let second_page = conn_page(&[child_node(B, true, &["task"])], false, "");
    fake.graphql(
        "RmbEpicChildren",
        &json!({"repository": {"issue": {"subIssues": first_page}}}),
    );
    fake.graphql_after(
        "RmbEpicChildren",
        "sub-1",
        &json!({"repository": {"issue": {"subIssues": second_page}}}),
    );
    let batch = json!({
        "s0": {
            "id": "node-21",
            "blockedBy": conn_page(&[], false, ""),
            "closedByPullRequestsReferences": conn_page(&[], false, "")
        },
        "s1": {
            "id": "node-22",
            "blockedBy": conn_page(&[blocker(A, true)], false, ""),
            "closedByPullRequestsReferences": conn_page(&[], false, "")
        }
    });
    fake.graphql("RmbBatch", &batch);
    fake.rest(
        "GET",
        "repos/acme/widgets/issues/20",
        &json!({
            "number": 20, "state": "open", "state_reason": null, "body": "Epic",
            "labels": [{"name": "epic"}], "updated_at": "2026-12-26T00:00:00Z"
        }),
    );
    fake.rest("GET", "repos/acme/widgets/issues/20/comments?per_page=100", &json!([]));
}

fn register_delegated_epic(fake: &FakeGh) -> Value {
    let reply = fake.call(json!({
        "key": DELEGATED_EPIC_KEY,
        "request": {
            "responsibility": "epic",
            "command": {"op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1}}
        }
    }));
    assert!(reply["error"].is_null(), "{reply}");
    reply["inspection"].clone()
}

fn finish_delegated_epic_ticket(fake: &FakeGh, ticket: &Value) {
    let dispatch = fake.call(json!({"ticket": ticket, "observation": {"event": "dispatch", "pending": false}}));
    assert!(dispatch["error"].is_null(), "{dispatch}");
    for observation in [json!({"event": "admission"}), json!({"event": "terminal", "reason": "stop"})] {
        let reply = fake.call(json!({"ticket": ticket, "observation": observation}));
        assert!(reply["error"].is_null(), "{reply}");
    }
}

#[test]
fn stdio_delegated_epic_paginated_membership_child_binding_and_capacity() {
    let fake = FakeGh::new();
    configure_delegated_epic(&fake);
    let registered = register_delegated_epic(&fake);
    assert!(registered["record"]["last_success"].is_null());
    assert!(fake.requests().is_empty(), "registration performs no broker probe");

    let empty = jobs_bundle(vec![], Some(2));
    let handshake = fake.call(json!({"triggers": [{"resume": true}]}));
    assert!(handshake["error"].is_null(), "{handshake}");
    assert_eq!(handshake["native_sources"], json!(["jobs"]));
    assert!(fake.requests().is_empty(), "native handshake performs no GitHub read");

    let first = fake.call(json!({"triggers": [{"resume": true}], "native": {"jobs": empty}}));
    assert!(first["error"].is_null(), "{first}");
    let reads = fake.requests();
    let children_reads: Vec<_> = reads.iter()
        .filter(|r| r.body["operationName"] == "RmbEpicChildren")
        .collect();
    assert_eq!(children_reads.len(), 2, "paginated membership over delegated reads: {first}");
    assert!(children_reads.iter().all(|r| r.method == "POST"
        && r.endpoint.trim_start_matches('/') == "graphql"
        && r.host == "github.com" && r.token_env.is_empty()));
    assert!(children_reads.iter().any(|r| r.body["variables"]["after"] == "sub-1"));
    assert!(reads.iter().all(|r| (r.method == "POST" && r.endpoint.trim_start_matches('/') == "graphql")
        || (r.method == "GET" && r.endpoint.trim_start_matches('/').starts_with("repos/"))));
    assert!(reads.iter().all(|r| !r.endpoint.contains("update-branch")));
    assert!(!first["tickets"].as_array().unwrap().is_empty(), "A is runnable with free capacity: {first}");
    for ticket in first["tickets"].as_array().unwrap() {
        finish_delegated_epic_ticket(&fake, ticket);
    }

    let read_count = fake.requests().len();
    let a_view = fake.call(json!({
        "key": DELEGATED_CHILD_A_KEY,
        "request": {"responsibility": "child", "command": {"op": "inspect"}}
    }));
    assert!(a_view["error"].is_null(), "{a_view}");
    assert_eq!(a_view["inspection"]["record"]["epic"], json!(EPIC));
    assert_eq!(a_view["inspection"]["record"]["blockers"], json!([]));
    let b_view = fake.call(json!({
        "key": DELEGATED_CHILD_B_KEY,
        "request": {"responsibility": "child", "command": {"op": "inspect"}}
    }));
    assert!(b_view["error"].is_null(), "{b_view}");
    assert_eq!(b_view["inspection"]["record"]["blockers"], json!([A]));
    let revision = a_view["inspection"]["record"]["revision"].as_u64().unwrap();
    let assigned = fake.call(json!({
        "key": DELEGATED_CHILD_A_KEY,
        "request": {"responsibility": "child", "command": {
            "op": "assign", "revision": revision, "job_id": "job-a"
        }}
    }));
    assert!(assigned["error"].is_null(), "{assigned}");
    assert_eq!(assigned["inspection"]["record"]["worker_job"], json!("job-a"));
    assert_eq!(fake.requests().len(), read_count, "inspect and assign perform no broker call");

    let bound_handshake = fake.call(json!({"triggers": [{"resume": true}]}));
    assert!(bound_handshake["error"].is_null(), "{bound_handshake}");
    assert_eq!(bound_handshake["native_sources"], json!(["jobs"]));
    assert!(bound_handshake["worker_job_ids"].as_array()
        .is_some_and(|ids| ids.contains(&json!("job-a"))), "{bound_handshake}");

    let bundle = jobs_bundle(vec![job_row("job-a", "running", None)], Some(2));
    let second = fake.call(json!({"triggers": [{"resume": true}], "native": {"jobs": bundle}}));
    assert!(second["error"].is_null(), "{second}");
    assert!(second["tickets"].as_array().unwrap().is_empty(), "{second}");
    let a_after = fake.call(json!({
        "key": DELEGATED_CHILD_A_KEY,
        "request": {"responsibility": "child", "command": {"op": "inspect"}}
    }));
    let a_record = &a_after["inspection"]["record"];
    assert_eq!(a_record["worker_job"], json!("job-a"));
    assert!(a_record["last_success"].is_u64(), "{a_after}");
    assert!(a_record["failure"].is_null(), "{a_after}");
    let epic_after = fake.call(json!({
        "key": DELEGATED_EPIC_KEY,
        "request": {"responsibility": "epic", "command": {"op": "inspect"}}
    }));
    assert!(epic_after["inspection"]["record"]["last_success"].is_u64(), "{epic_after}");
    assert!(epic_after["inspection"]["record"]["failure"].is_null(), "{epic_after}");
}

#[test]
fn stdio_delegated_epic_missing_capacity_and_failed_membership_never_fabricate_children() {
    let fake = FakeGh::new();
    configure_delegated_epic(&fake);
    register_delegated_epic(&fake);
    let unknown_capacity = jobs_bundle(vec![], None);
    let handshake = fake.call(json!({"triggers": [{"resume": true}]}));
    assert_eq!(handshake["native_sources"], json!(["jobs"]));
    let reply = fake.call(json!({"triggers": [{"resume": true}], "native": {"jobs": unknown_capacity}}));
    assert!(reply["error"].is_null(), "{reply}");
    let notice = reply["notice"].as_str().unwrap_or_default();
    assert!(notice.contains("native worker capacity unavailable"), "{reply}");
    assert!(!notice.contains("GitHub access"), "{reply}");
    assert!(reply["tickets"].as_array().unwrap().is_empty(), "{reply}");
    let epic = fake.call(json!({
        "key": DELEGATED_EPIC_KEY,
        "request": {"responsibility": "epic", "command": {"op": "inspect"}}
    }));
    assert_eq!(epic["inspection"]["record"]["failure"][0], "incomplete");
    assert!(epic["inspection"]["record"]["last_success"].is_null());
    let child = fake.call(json!({
        "key": DELEGATED_CHILD_A_KEY,
        "request": {"responsibility": "child", "command": {"op": "inspect"}}
    }));
    assert_eq!(child["inspection"]["record"]["failure"][0], "incomplete");
    assert!(child["inspection"]["record"]["last_success"].is_null());

    let partial = FakeGh::new();
    let first_page = conn_page(&[child_node(A, true, &["task"])], true, "sub-1");
    partial.graphql("RmbEpicChildren", &json!({"repository": {"issue": {"subIssues": first_page}}}));
    partial.graphql_after_body(
        "RmbEpicChildren",
        "sub-1",
        &json!({"data": null, "errors": [{"message": "page denied"}]}),
    );
    register_delegated_epic(&partial);
    let handshake = partial.call(json!({"triggers": [{"resume": true}]}));
    assert_eq!(handshake["native_sources"], json!(["jobs"]));
    let reply = partial.call(json!({
        "triggers": [{"resume": true}],
        "native": {"jobs": jobs_bundle(vec![], Some(2))}
    }));
    assert!(reply["error"].is_null(), "{reply}");
    assert!(reply["notice"].is_string(), "{reply}");
    assert!(!reply["notice"].as_str().unwrap_or_default().contains("native worker capacity unavailable"));
    let epic = partial.call(json!({
        "key": DELEGATED_EPIC_KEY,
        "request": {"responsibility": "epic", "command": {"op": "inspect"}}
    }));
    assert_eq!(epic["inspection"]["record"]["failure"][0], "incomplete");
    assert!(epic["inspection"]["record"]["last_success"].is_null());
    let child = partial.call(json!({
        "key": DELEGATED_CHILD_A_KEY,
        "request": {"responsibility": "child", "command": {"op": "inspect"}}
    }));
    assert!(child["error"].is_string() && child["inspection"].is_null(), "failed membership never fabricates child rows: {child}");
}

#[test]
fn stdio_delegated_epic_without_github_access_is_denied_with_safe_notice() {
    let fake = FakeGh::new();
    configure_delegated_epic(&fake);
    let custom = MockGitHub::new(|_, _| MockReply::ok(json!([])));
    let envs = [("RMB_GITHUB_ENDPOINT", custom.root.as_str())];
    let reg = fake.call_env(json!({
        "key": DELEGATED_EPIC_KEY,
        "request": {
            "responsibility": "epic",
            "command": {"op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1}}
        }
    }), &envs);
    assert!(reg["error"].is_null(), "{reg}");
    let handshake = fake.call_env(json!({"triggers": [{"resume": true}]}), &envs);
    assert_eq!(handshake["native_sources"], json!(["jobs"]));
    let reply = fake.call_env(json!({
        "triggers": [{"resume": true}],
        "native": {"jobs": jobs_bundle(vec![], Some(2))}
    }), &envs);
    assert!(reply["error"].is_null(), "{reply}");
    let notice = reply["notice"].as_str().unwrap_or_default();
    assert!(notice.contains("GitHub access"), "{reply}");
    assert!(!notice.contains("native worker capacity"), "{reply}");
    assert!(reply["tickets"].as_array().unwrap().is_empty(), "{reply}");
    let epic = fake.call_env(json!({
        "key": DELEGATED_EPIC_KEY,
        "request": {"responsibility": "epic", "command": {"op": "inspect"}}
    }), &envs);
    assert_eq!(epic["inspection"]["record"]["failure"][0], "denied");
    assert!(epic["inspection"]["record"]["last_success"].is_null());
    let child = fake.call_env(json!({
        "key": DELEGATED_CHILD_A_KEY,
        "request": {"responsibility": "child", "command": {"op": "inspect"}}
    }), &envs);
    assert!(child["error"].is_string() && child["inspection"].is_null(), "{child}");
    assert!(fake.requests().is_empty());
}

#[test]
fn epic_hint_considerance_refreshes_non_due_child_blockers() {
    let (gh, shared) = graph_server(three_spec());
    let dir = tempfile::tempdir().unwrap();
    let ep = gh.root.as_str();
    tool(dir.path(), ep, &epic_key(ep, EPIC), "epic", json!({
        "op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1},
    }));
    bind_child(dir.path(), ep, A, "job-a");
    let job_a = job_row("job-a", "running", None);
    let bundle = jobs_bundle(vec![job_a], Some(3));
    native_pass(dir.path(), ep, json!([{}]), Some(bundle.clone()));
    assert_eq!(inspect(dir.path(), ep, &epic_key(ep, B), "child")["record"]["blockers"], json!([A]));

    // Push child B's own timer far into the future; only epic has a hint.
    let b_before = inspect(dir.path(), ep, &epic_key(ep, B), "child");
    tool(dir.path(), ep, &epic_key(ep, B), "child", json!({
        "op": "change", "revision": b_before["record"]["revision"],
        "plan": {"next": "wait-dependency", "due": epoch_now() + 600_000},
    }));
    shared.lock().unwrap().blockers.insert(B, vec![vec![blocker(A, false)]]);
    let hint = json!([{"hints": [{"key": epic_key(ep, EPIC), "scope": "epic", "sequence": 42}]}]);
    native_pass(dir.path(), ep, hint, Some(bundle));
    let after = inspect(dir.path(), ep, &epic_key(ep, B), "child");
    assert_eq!(after["record"]["blockers"], json!([]), "child row refreshed from epic Considerance despite later child timer");
    assert!(after["record"]["last_success"].as_u64() > b_before["record"]["last_success"].as_u64());
}
