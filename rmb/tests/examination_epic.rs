mod support;

use rmb::examination::*;
use rmb::obligations::{Agent, Authority, Command, Event, Failure, Plan, Role, Run, Scope, Step, Store};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use support::exam::*;

const EPIC_RUN: &str = "pr:fixture.example/acme/widgets#20:run:fa6a4974-da61-44b9-95e3-7a50f93198ac";

fn child_node(number: u64, state: &str) -> Value {
    json!({
        "number": number, "state": state, "stateReason": null,
        "repository": {"nameWithOwner": REPO},
        "parent": {"number": 20, "repository": {"nameWithOwner": REPO}}
    })
}

fn pr_ref(number: u64, state: &str, branch: &str, merged_at: Value) -> Value {
    json!({
        "number": number, "state": state, "merged": state == "MERGED", "mergedAt": merged_at,
        "headRefName": branch, "repository": {"nameWithOwner": REPO}
    })
}

fn conn(nodes: Value, more: bool, cursor: Value) -> Value {
    json!({"pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": nodes})
}

struct EpicState {
    sub_pages: Vec<Vec<Value>>,
    blockers: HashMap<u64, Vec<Vec<Value>>>,
    closing: HashMap<u64, Vec<Vec<Value>>>,
    fail_blocker_page: HashMap<u64, u32>,
}

impl EpicState {
    fn route(&self, req: &RequestRecord) -> MockReply {
        let op = req.body["operationName"].as_str().unwrap_or_default();
        let after = req.body["variables"]["after"].as_str();
        let number = req.body["variables"]["number"].as_u64().unwrap_or(0);
        match op {
            "EpicSubIssues" => {
                let index = after.and_then(|s| s.strip_prefix("sub-")).and_then(|s| s.parse::<usize>().ok()).unwrap_or(0);
                self.sub_page(index)
            }
            "ChildBlockedBy" => self.child_connection(&self.blockers, number, after, "blk", "blockedBy"),
            "ChildClosingPullRequests" => self.child_connection(&self.closing, number, after, "cls", "closedByPullRequestsReferences"),
            _ => MockReply::status(400, json!({})),
        }
    }

    fn sub_page(&self, index: usize) -> MockReply {
        let nodes = self.sub_pages.get(index).cloned().unwrap_or_default();
        let more = index + 1 < self.sub_pages.len();
        let cursor = if more { json!(format!("sub-{}", index + 1)) } else { Value::Null };
        graph_envelope(json!({"repository": {"issue": {"subIssues": conn(json!(nodes), more, cursor)}}}))
    }

    fn child_connection(
        &self,
        map: &HashMap<u64, Vec<Vec<Value>>>,
        number: u64,
        after: Option<&str>,
        prefix: &str,
        key: &str,
    ) -> MockReply {
        let pages = map.get(&number).cloned().unwrap_or_else(|| vec![vec![]]);
        let index = after.and_then(|s| s.strip_prefix(prefix)).and_then(|s| s.parse::<usize>().ok()).unwrap_or(1);
        let page_index = if after.is_some() { index } else { 0 };
        if self.fail_blocker_page.get(&number) == Some(&(page_index as u32)) {
            return MockReply::ok(json!({"data": null, "errors": [{"message": "page denied"}]}));
        }
        let nodes = pages.get(page_index).cloned().unwrap_or_default();
        let more = page_index + 1 < pages.len();
        let cursor = if more { json!(format!("{prefix}{}", page_index + 1)) } else { Value::Null };
        let mut inner = serde_json::Map::new();
        inner.insert(key.to_owned(), conn(json!(nodes), more, cursor));
        graph_envelope(json!({"repository": {"issue": Value::Object(inner)}}))
    }
}

fn graph_client(state: EpicState) -> (MockGitHub, Arc<Mutex<EpicState>>) {
    let shared = Arc::new(Mutex::new(state));
    let router_state = shared.clone();
    let gh = MockGitHub::new(move |_, req| router_state.lock().unwrap().route(req));
    (gh, shared)
}

fn epic_query(workers: Vec<WorkerLink>) -> ExamineRequest {
    ExamineRequest {
        subjects: vec![SubjectQuery::EpicGraph(EpicGraphQuery {
            repository: REPO.into(),
            number: 20,
            workers,
            revision: Some(2),
        })],
    }
}

fn epic_facts(ev: &SubjectEvidence) -> &EpicGraphFacts {
    assert!(ev.is_complete(), "expected complete epic graph, got {ev:?}");
    match ev.facts.as_ref().unwrap() {
        VariantFacts::EpicGraph(f) => f,
        other => panic!("expected EpicGraph facts, got {other:?}"),
    }
}

#[test]
fn epic_graph_paginates_children_blockers_and_retains_historical_prs() {
    let mut blockers = HashMap::new();
    blockers.insert(22, vec![vec![json!({"number": 31, "repository": {"nameWithOwner": REPO}})], vec![json!({"number": 32, "repository": {"nameWithOwner": REPO}})]]);
    blockers.insert(23, vec![vec![]]);
    let mut closing = HashMap::new();
    // #1556: reopened child 23 has historical merged #1537 and open #1555.
    closing.insert(23, vec![vec![
        pr_ref(1537, "MERGED", "issue-1523-rust", json!("2026-12-20T00:00:00Z")),
        pr_ref(1555, "OPEN", "issue-1523-rust", Value::Null),
    ]]);
    // Reopened child 24 has only a historical merged closing PR so far.
    closing.insert(24, vec![vec![pr_ref(1538, "MERGED", "old-branch", json!("2026-12-21T00:00:00Z"))]]);

    let (gh, _) = graph_client(EpicState {
        sub_pages: vec![vec![child_node(22, "CLOSED")], vec![child_node(23, "OPEN"), child_node(24, "OPEN")]],
        blockers,
        closing,
        fail_blocker_page: HashMap::new(),
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let model = ModelSink::new();
    let results = examine(&client, &epic_query(vec![]), &native, 100).unwrap();
    let facts = epic_facts(&results[0]);

    assert_eq!(facts.epic_number, 20);
    assert_eq!(facts.children.len(), 3);
    assert_eq!(facts.children[0].number, 22);
    assert_eq!(facts.children[0].parent_number, 20);
    assert_eq!(facts.children[0].parent_repository, REPO);
    assert_eq!(facts.children[0].blockers.iter().map(|b| b.number).collect::<Vec<_>>(), vec![31, 32]);

    let child23 = &facts.children[1];
    assert_eq!(child23.state, IssueState::Open);
    assert!(child23.blockers.is_empty(), "complete empty blocker list means no blockers");
    assert_eq!(child23.closing_pull_requests.len(), 2);
    assert_eq!(child23.closing_pull_requests[0].number, 1537);
    assert_eq!(child23.closing_pull_requests[0].state, PrLifecycle::Merged);
    assert_eq!(child23.current_pull_request.as_ref().map(|p| p.number), Some(1555));

    let child24 = &facts.children[2];
    assert_eq!(child24.closing_pull_requests.len(), 1);
    assert_eq!(child24.current_pull_request, None, "historical merged PR is not current work");

    assert_eq!(gh.source_mutations(), 0);
    gh.assert_graphql_queries_only();
    assert_eq!(model.count(), 0);
    assert_eq!(native.total_calls(), 0);
}

#[test]
fn epic_graph_recorded_worker_hints_disambiguate_current_pr() {
    let mut closing = HashMap::new();
    closing.insert(23, vec![vec![
        pr_ref(1537, "MERGED", "issue-1523-rust", json!("2026-12-20T00:00:00Z")),
        pr_ref(1555, "OPEN", "issue-1523-rust", Value::Null),
        pr_ref(1556, "OPEN", "other-branch", Value::Null),
    ]]);
    let (gh, _) = graph_client(EpicState {
        sub_pages: vec![vec![child_node(23, "OPEN")]],
        blockers: HashMap::new(),
        closing,
        fail_blocker_page: HashMap::new(),
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);

    let ambiguous = examine(&client, &epic_query(vec![]), &native, 10).unwrap();
    assert_eq!(epic_facts(&ambiguous[0]).children[0].current_pull_request, None);

    let by_branch = examine(
        &client,
        &epic_query(vec![WorkerLink { issue: 23, branch: Some("issue-1523-rust".into()), pull_request: None }]),
        &native,
        20,
    )
    .unwrap();
    assert_eq!(epic_facts(&by_branch[0]).children[0].current_pull_request.as_ref().map(|p| p.number), Some(1555));

    let by_pr = examine(
        &client,
        &epic_query(vec![WorkerLink { issue: 23, branch: None, pull_request: Some(1556) }]),
        &native,
        30,
    )
    .unwrap();
    assert_eq!(epic_facts(&by_pr[0]).children[0].current_pull_request.as_ref().map(|p| p.number), Some(1556));
    assert_eq!(epic_facts(&by_pr[0]).children[0].closing_pull_requests.len(), 3);

    // Recorded hint pointing at a terminal merged PR is refused and open branch work is used.
    let merged_hint = examine(
        &client,
        &epic_query(vec![WorkerLink { issue: 23, branch: Some("issue-1523-rust".into()), pull_request: Some(1537) }]),
        &native,
        40,
    )
    .unwrap();
    assert_eq!(epic_facts(&merged_hint[0]).children[0].current_pull_request.as_ref().map(|p| p.number), Some(1555));
}

#[test]
fn epic_graph_terminal_recorded_pr_with_no_open_work_is_null() {
    let mut closing = HashMap::new();
    closing.insert(23, vec![vec![pr_ref(1537, "MERGED", "issue-1523-rust", json!("2026-12-20T00:00:00Z"))]]);
    let (gh, _) = graph_client(EpicState {
        sub_pages: vec![vec![child_node(23, "OPEN")]],
        blockers: HashMap::new(),
        closing,
        fail_blocker_page: HashMap::new(),
    });
    let out = examine(
        &gh.client(),
        &epic_query(vec![WorkerLink { issue: 23, branch: None, pull_request: Some(1537) }]),
        &CountingNative::new(None, None),
        10,
    )
    .unwrap();
    let child = &epic_facts(&out[0]).children[0];
    assert_eq!(child.current_pull_request, None);
    assert_eq!(child.closing_pull_requests.len(), 1);
    assert_eq!(child.closing_pull_requests[0].state, PrLifecycle::Merged);
}

#[test]
fn epic_graph_incomplete_empty_blocker_page_leaves_fact_unknown() {
    let mut blockers = HashMap::new();
    // Page 1 shows zero blockers but more pages exist; page 2 fails.
    blockers.insert(22, vec![vec![], vec![json!({"number": 31, "repository": {"nameWithOwner": REPO}})]]);
    let mut fail_blocker_page = HashMap::new();
    fail_blocker_page.insert(22, 1u32);
    let (gh, _) = graph_client(EpicState {
        sub_pages: vec![vec![child_node(22, "OPEN")]],
        blockers,
        closing: HashMap::new(),
        fail_blocker_page,
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let results = examine(&client, &epic_query(vec![]), &native, 200).unwrap();
    let ev = &results[0];
    assert_eq!(ev.outcome, EvidenceOutcome::InsufficientEvidence);
    assert!(ev.facts.is_none(), "incomplete list must not report an empty blocker list");

    let mut history = ExaminationHistory {
        last_success: Some(SuccessRecord {
            observed_at_ms: 100,
            coverage: RevisionCoverage::default(),
            facts: VariantFacts::EpicGraph(EpicGraphFacts { epic_number: 20, children: vec![] }),
        }),
        last_gap: None,
    };
    assert!(!ev.apply_to(&mut history, Some(2), None, None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));
    assert_eq!(history.last_gap.as_ref().map(|g| g.outcome), Some(EvidenceOutcome::InsufficientEvidence));
}

#[test]
fn obligation_store_only_advances_last_success_on_complete() {
    let dir = tempfile::tempdir().unwrap();
    let state_dir = dir.path().join("state");
    let agent = Agent { role: Role::Main, lineage: "a".repeat(64) };
    let store = Store::new(&state_dir, &agent).unwrap();
    let run = Run::parse(EPIC_RUN).unwrap();
    store
        .execute(
            &run,
            Scope::Child,
            Command::Register {
                authority: Authority::Observe,
                plan: Plan { next: Step::WaitDependency, due: 999_999_999_999 },
            },
            50,
        )
        .unwrap();

    let failed = examine(&MockGitHub::new(|_, _| MockReply::status(401, json!({"message": "denied"}))).client(), &pr_query(), &CountingNative::new(None, None), 100)
        .unwrap()[0]
        .clone();
    store.record(&run, Scope::Child, 1, failed.obligation_event(), 100).unwrap();
    let after_fail = store.execute(&run, Scope::Child, Command::Inspect {}, 110).unwrap();
    assert_eq!(after_fail.record.last_success, None);
    assert_eq!(after_fail.record.revision, 2);

    let complete = ExamineRequest {
        subjects: vec![SubjectQuery::IssueStatus(IssueStatusQuery { repository: REPO.into(), number: 22, revision: None })],
    };
    let gh = MockGitHub::new(|_, req| {
        if req.url.ends_with("/comments?per_page=100") {
            MockReply::ok(json!([]))
        } else {
            MockReply::ok(json!({"number": 22, "state": "open", "state_reason": null, "body": "b", "labels": [{"name": "task"}], "updated_at": "2026-12-26T00:00:00Z"}))
        }
    });
    let ok_ev = examine(&gh.client(), &complete, &CountingNative::new(None, None), 200).unwrap()[0].clone();
    store.record(&run, Scope::Child, after_fail.record.revision, ok_ev.obligation_event(), 200).unwrap();
    let after_ok = store.execute(&run, Scope::Child, Command::Inspect {}, 210).unwrap();
    assert_eq!(after_ok.record.last_success, Some(200));

    store.record(&run, Scope::Child, after_ok.record.revision, Event::Failed(Failure::Incomplete), 300).unwrap();
    let after_inc = store.execute(&run, Scope::Child, Command::Inspect {}, 310).unwrap();
    assert_eq!(after_inc.record.last_success, Some(200), "incomplete must not advance last_success");
}

fn pr_query() -> ExamineRequest {
    ExamineRequest {
        subjects: vec![SubjectQuery::PrStatus(PrStatusQuery { repository: REPO.into(), branch: "x".into(), revision: None })],
    }
}

#[test]
fn epic_graph_empty_children_is_complete_confirmed_absence() {
    let (gh, _) = graph_client(EpicState {
        sub_pages: vec![vec![]],
        blockers: HashMap::new(),
        closing: HashMap::new(),
        fail_blocker_page: HashMap::new(),
    });
    let results = examine(&gh.client(), &epic_query(vec![]), &CountingNative::new(None, None), 5).unwrap();
    assert!(epic_facts(&results[0]).children.is_empty());
}
