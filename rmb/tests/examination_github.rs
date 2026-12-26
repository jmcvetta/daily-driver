mod support;

use rmb::examination::*;
use serde_json::{Value, json};
use std::fs;
use std::sync::{Arc, Mutex};
use support::exam::*;

fn query_json(q: &SubjectQuery) -> ExamineRequest {
    ExamineRequest { subjects: vec![q.clone()] }
}

fn unwrap_facts(ev: &SubjectEvidence) -> &VariantFacts {
    assert!(ev.is_complete(), "expected complete evidence, got {ev:?}");
    ev.facts.as_ref().unwrap()
}

fn scan_cache_files(state: &std::path::Path) -> Vec<u8> {
    let mut bytes = Vec::new();
    let cache_dir = state.join("github-cache");
    if let Ok(entries) = fs::read_dir(cache_dir) {
        for entry in entries.flatten() {
            if entry.path().is_file() {
                if let Ok(mut content) = fs::read(entry.path()) {
                    bytes.append(&mut content);
                }
            }
        }
    }
    bytes
}

fn contains_subslice(haystack: &[u8], needle: &str) -> bool {
    haystack.windows(needle.len()).any(|w| w == needle.as_bytes())
}

fn pr_item(number: u64, sha: &str, draft: bool, label: &str) -> Value {
    json!({
        "number": number, "state": "open", "merged": false, "merged_at": null, "draft": draft,
        "labels": [{"name": label}], "body": "PR-DESCRIPTION-SECRET-MARKER",
        "head": {"sha": sha, "ref": "feature-x", "repo": {"full_name": REPO}},
        "base": {"ref": "main", "repo": {"full_name": REPO}}
    })
}

#[test]
fn pr_status_observes_source_changes_without_touching_sources() {
    let items = Arc::new(Mutex::new(Vec::<Value>::new()));
    let state_for_router = items.clone();
    let gh = MockGitHub::new(move |_, req| {
        let _ = req;
        MockReply::ok(json!(state_for_router.lock().unwrap().clone()))
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let model = ModelSink::new();
    let q = SubjectQuery::PrStatus(PrStatusQuery {
        repository: REPO.into(),
        branch: "feature-x".into(),
        revision: Some(4),
    });

    let empty = examine(&client, &query_json(&q), &native, 1000).unwrap();
    assert!(expect_pr_facts(&empty[0]).pull_requests.is_empty());

    items.lock().unwrap().push(pr_item(7, H1, true, "task"));
    let first = examine(&client, &query_json(&q), &native, 1100).unwrap();
    {
        let facts = expect_pr_facts(&first[0]);
        assert_eq!(facts.pull_requests.len(), 1);
        let pr = &facts.pull_requests[0];
        assert_eq!(pr.number, 7);
        assert_eq!(pr.state, PrLifecycle::Open);
        assert!(pr.draft);
        assert_eq!(pr.labels, vec!["task"]);
        assert_eq!(pr.head_sha, H1);
        assert_eq!(pr.source_branch, "feature-x");
        assert_eq!(pr.target_branch, "main");
        assert_eq!(pr.source_repository.as_deref(), Some(REPO));
        assert_eq!(pr.target_repository.as_deref(), Some(REPO));
        assert_eq!(first[0].coverage.head_sha.as_deref(), Some(H1));
    }

    {
        let mut rows = items.lock().unwrap();
        rows[0]["draft"] = json!(false);
        rows[0]["labels"] = json!([{"name": "bug"}]);
        rows[0]["head"]["sha"] = json!(H2);
    }
    let second = examine(&client, &query_json(&q), &native, 1200).unwrap();
    assert_eq!(expect_pr_facts(&second[0]).pull_requests[0].head_sha, H2);
    assert!(!expect_pr_facts(&second[0]).pull_requests[0].draft);
    // Earlier stored evidence is unchanged and new head invalidates its coverage for the old head.
    assert_eq!(expect_pr_facts(&first[0]).pull_requests[0].head_sha, H1);
    assert!(first[0].covers(Some(4), Some(H1), None));
    assert!(!first[0].covers(Some(4), Some(H2), None));
    assert!(!second[0].covers(Some(4), Some(H1), None));
    assert!(second[0].covers(Some(4), Some(H2), None));

    {
        let mut rows = items.lock().unwrap();
        rows[0]["state"] = json!("closed");
        rows[0]["merged"] = json!(true);
        rows[0]["merged_at"] = json!("2026-12-26T01:00:00Z");
    }
    let merged = examine(&client, &query_json(&q), &native, 1300).unwrap();
    assert_eq!(expect_pr_facts(&merged[0]).pull_requests[0].state, PrLifecycle::Merged);

    assert_eq!(gh.source_mutations(), 0);
    assert_eq!(model.count(), 0);
    assert_eq!(native.total_calls(), 0);
    assert!(!contains_subslice(&scan_cache_files(gh.state.path()), "PR-DESCRIPTION-SECRET-MARKER"));
}

fn expect_pr_facts(ev: &SubjectEvidence) -> &PrStatusFacts {
    match unwrap_facts(ev) {
        VariantFacts::PrStatus(f) => f,
        other => panic!("expected PrStatus facts, got {other:?}"),
    }
}

#[test]
fn pr_status_follows_paginated_branches_and_preserves_confirmed_empty() {
    let gh = MockGitHub::new(move |root, req| {
        if query_page(&req.url) == 1 {
            MockReply::ok(json!([pr_item(1, H1, false, "task")]))
                .paged(root, &req.url, 2)
        } else {
            MockReply::ok(json!([pr_item(2, H2, false, "bug")]))
        }
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let q = SubjectQuery::PrStatus(PrStatusQuery {
        repository: REPO.into(),
        branch: "feature-x".into(),
        revision: None,
    });
    let results = examine(&client, &query_json(&q), &native, 50).unwrap();
    let facts = expect_pr_facts(&results[0]);
    assert_eq!(facts.pull_requests.iter().map(|p| p.number).collect::<Vec<_>>(), vec![1, 2]);
    assert_eq!(gh.count_containing("pulls?head="), 2);

}

#[test]
fn pr_status_incomplete_page_list_leaves_pr_facts_unknown() {
    let gh = MockGitHub::new(|root, req| {
        let next = format!("<{}>; rel=\"next\"", next_page_url(root, &req.url, 2));
        MockReply::ok(json!([])).with_header("Link", &next)
    });
    // Page 1 is an empty array with a Link to page 2; page 2 links to itself, a pagination cycle.
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let q = SubjectQuery::PrStatus(PrStatusQuery {
        repository: REPO.into(),
        branch: "feature-x".into(),
        revision: None,
    });
    let results = examine(&client, &query_json(&q), &native, 50).unwrap();
    let ev = &results[0];
    assert_eq!(ev.outcome, EvidenceOutcome::InsufficientEvidence);
    assert!(ev.facts.is_none());
    assert!(gh.count_containing("pulls?head=") >= 2);
}

#[test]
fn issue_status_tracks_state_reason_kind_description_and_comments() {
    let issue = Arc::new(Mutex::new(json!({
        "number": 12, "state": "open", "state_reason": null, "body": "initial body",
        "labels": [{"name": "task"}, {"name": "story"}], "updated_at": "2026-12-26T00:00:00Z",
        "user": {"login": "author"}
    })));
    let comments = Arc::new(Mutex::new(vec![
        json!({"id": 101, "user": {"login": "alice"}, "body": "Branch: issue-12", "created_at": "2026-12-26T00:01:00Z", "updated_at": "2026-12-26T00:01:00Z"}),
    ]));
    let issue_r = issue.clone();
    let comments_r = comments.clone();
    let gh = MockGitHub::new(move |root, req| {
        if req.url.starts_with("/repos/acme/widgets/issues/12/comments") {
            if query_page(&req.url) == 1 {
                MockReply::ok(json!(comments_r.lock().unwrap().clone())).paged(root, &req.url, 2)
            } else {
                MockReply::ok(json!([json!({
                    "id": 102, "user": {"login": "bob"}, "body": "handoff to next worker",
                    "created_at": "2026-12-26T00:02:00Z", "updated_at": "2026-12-26T00:02:00Z"
                })]))
            }
        } else {
            MockReply::ok(issue_r.lock().unwrap().clone())
        }
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let q = SubjectQuery::IssueStatus(IssueStatusQuery {
        repository: REPO.into(),
        number: 12,
        revision: Some(1),
    });
    let first = examine(&client, &query_json(&q), &native, 10).unwrap();
    {
        let facts = expect_issue_facts(&first[0]);
        assert_eq!(facts.state, IssueState::Open);
        assert_eq!(facts.kind.as_deref(), Some("task"));
        assert_eq!(facts.description.as_deref(), Some("initial body"));
        assert_eq!(facts.comments.len(), 2);
        assert_eq!(facts.comments[0].body.as_deref(), Some("Branch: issue-12"));
        assert_eq!(facts.comments[1].body.as_deref(), Some("handoff to next worker"));
    }

    {
        let mut issue = issue.lock().unwrap();
        issue["state"] = json!("closed");
        issue["state_reason"] = json!("not_planned");
        issue["body"] = json!("edited description with reported outcome");
        issue["labels"] = json!([{"name": "bug"}]);
    }
    comments.lock().unwrap()[0]["body"] = json!("Branch: issue-12-updated");
    let second = examine(&client, &query_json(&q), &native, 20).unwrap();
    let facts = expect_issue_facts(&second[0]);
    assert_eq!(facts.state, IssueState::Closed);
    assert_eq!(facts.state_reason.as_deref(), Some("not_planned"));
    assert_eq!(facts.kind.as_deref(), Some("bug"));
    assert_eq!(facts.description.as_deref(), Some("edited description with reported outcome"));
    assert_eq!(facts.comments[0].body.as_deref(), Some("Branch: issue-12-updated"));
    // Previous stored result was not altered in place.
    assert_eq!(expect_issue_facts(&first[0]).state, IssueState::Open);
    assert_eq!(gh.source_mutations(), 0);
}

fn expect_issue_facts(ev: &SubjectEvidence) -> &IssueStatusFacts {
    match unwrap_facts(ev) {
        VariantFacts::IssueStatus(f) => f,
        other => panic!("expected IssueStatus facts, got {other:?}"),
    }
}

struct FeedbackState {
    reviews_page2_added: bool,
    resolved_all: bool,
    body_bump: bool,
}

fn route_feedback(state: &FeedbackState, root: &str, req: &RequestRecord) -> MockReply {
    if req.url == "/graphql" {
        return route_threads(req, state.resolved_all);
    }
    if req.url.starts_with("/repos/acme/widgets/pulls/9/requested_reviewers") {
        return MockReply::ok(json!({
            "users": [{"login": "reviewer-a"}], "teams": [{"slug": "platform-team"}]
        }));
    }
    if req.url.starts_with("/repos/acme/widgets/issues/9/comments") {
        let body = if state.body_bump { "edited conversation" } else { "initial conversation" };
        return MockReply::ok(json!([{
            "id": 70, "user": {"login": "talker"}, "body": body,
            "created_at": "2026-12-26T00:00:00Z", "updated_at": "2026-12-26T00:00:00Z"
        }]));
    }
    if req.url.starts_with("/repos/acme/widgets/pulls/9/reviews") {
        let body = if state.body_bump { "review body v2" } else { "review body v1" };
        if query_page(&req.url) == 1 {
            return MockReply::ok(json!([{
                "id": 1, "user": {"login": "r1"}, "state": "APPROVED", "body": body, "commit_id": H1,
                "submitted_at": "2026-12-26T00:00:00Z"
            }]))
            .paged(root, &req.url, 2);
        }
        let mut rows = vec![json!({
            "id": 2, "user": {"login": "r2"}, "state": "CHANGES_REQUESTED", "commit_id": H2,
            "submitted_at": "2026-12-26T00:05:00Z"
        })];
        if state.reviews_page2_added {
            rows.push(json!({
                "id": 3, "user": {"login": "r3"}, "state": "COMMENTED", "commit_id": H2,
                "submitted_at": "2026-12-26T00:06:00Z"
            }));
        }
        return MockReply::ok(json!(rows));
    }
    MockReply::ok(json!([
        {"id": 50, "in_reply_to_id": null, "user": {"login": "c1"}, "body": "root", "commit_id": H1, "path": "a.rs", "updated_at": "2026-12-26T00:00:00Z"},
        {"id": 51, "in_reply_to_id": 50, "user": {"login": "c2"}, "body": "reply", "commit_id": H1, "path": "a.rs", "updated_at": "2026-12-26T00:01:00Z"}
    ]))
}

fn route_threads(req: &RequestRecord, resolved_all: bool) -> MockReply {
    let after = req.body["variables"]["after"].as_str();
    if after.is_none() {
        return graph_envelope(json!({"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": true, "endCursor": "cur-2"},
            "nodes": [{"id": "T1", "isResolved": false, "isOutdated": false, "path": "a.rs", "line": 10}]
        }}}}));
    }
    assert_eq!(after, Some("cur-2"), "cursor must come from prior pageInfo endCursor");
    let nodes = if resolved_all {
        json!([{"id": "T2", "isResolved": true, "isOutdated": true, "path": "b.rs", "line": null}])
    } else {
        json!([
            {"id": "T2", "isResolved": true, "isOutdated": true, "path": "b.rs", "line": null},
            {"id": "T3", "isResolved": false, "isOutdated": true, "path": "b.rs", "line": null}
        ])
    };
    graph_envelope(json!({"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": false, "endCursor": null}, "nodes": nodes
    }}}}))
}

#[test]
fn pr_feedback_reads_paginated_threads_reviews_and_replies() {
    let state = Arc::new(Mutex::new(FeedbackState {
        reviews_page2_added: false,
        resolved_all: false,
        body_bump: false,
    }));
    let router_state = state.clone();
    let gh = MockGitHub::new(move |root, req| route_feedback(&router_state.lock().unwrap(), root, req));
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let model = ModelSink::new();
    let q = SubjectQuery::PrFeedback(PrFeedbackQuery {
        repository: REPO.into(),
        number: 9,
        revision: None,
    });
    let first = examine(&client, &query_json(&q), &native, 100).unwrap();
    {
        let facts = expect_feedback_facts(&first[0]);
        assert_eq!(facts.requested_reviewers, vec!["reviewer-a"]);
        assert_eq!(facts.requested_teams, vec!["platform-team"]);
        assert_eq!(facts.reviews.len(), 2);
        assert_eq!(facts.reviews[0].commit_id.as_deref(), Some(H1));
        assert_eq!(facts.reviews[1].commit_id.as_deref(), Some(H2));
        assert_eq!(facts.reviews[0].body.as_deref(), Some("review body v1"));
        assert_eq!(facts.discussion.len(), 1);
        assert_eq!(facts.discussion[0].body.as_deref(), Some("initial conversation"));
        assert_eq!(facts.comments.len(), 2);
        assert_eq!(facts.comments[1].in_reply_to, Some(50));
        assert_eq!(facts.unresolved_threads.iter().map(|t| t.id.as_str()).collect::<Vec<_>>(), vec!["T1", "T3"]);
    }

    {
        let mut s = state.lock().unwrap();
        s.reviews_page2_added = true;
        s.resolved_all = true;
        s.body_bump = true;
    }
    let second = examine(&client, &query_json(&q), &native, 200).unwrap();
    let facts = expect_feedback_facts(&second[0]);
    assert_eq!(facts.reviews.len(), 3);
    assert_eq!(facts.reviews[0].body.as_deref(), Some("review body v2"));
    assert_eq!(facts.discussion[0].body.as_deref(), Some("edited conversation"));
    assert_eq!(expect_feedback_facts(&first[0]).discussion[0].body.as_deref(), Some("initial conversation"));
    assert!(facts.unresolved_threads.iter().all(|t| t.id != "T3"));
    assert_eq!(expect_feedback_facts(&first[0]).reviews.len(), 2);
    assert_eq!(gh.source_mutations(), 0);
    gh.assert_graphql_queries_only();
    assert_eq!(model.count(), 0);
    assert_eq!(native.total_calls(), 0);
}

fn expect_feedback_facts(ev: &SubjectEvidence) -> &PrFeedbackFacts {
    match unwrap_facts(ev) {
        VariantFacts::PrFeedback(f) => f,
        other => panic!("expected PrFeedback facts, got {other:?}"),
    }
}

#[test]
fn pr_feedback_incomplete_graphql_page_is_insufficient_not_empty() {
    let gh = MockGitHub::new(|_, req| {
        let after = req.body["variables"]["after"].as_str();
        if after.is_none() {
            return graph_envelope(json!({"repository": {"pullRequest": {"reviewThreads": {
                "pageInfo": {"hasNextPage": true, "endCursor": "next-cursor"},
                "nodes": []
            }}}}));
        }
        MockReply::ok(json!({"data": null, "errors": [{"message": "field unavailable"}]}))
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let q = SubjectQuery::PrFeedback(PrFeedbackQuery {
        repository: REPO.into(),
        number: 9,
        revision: None,
    });
    let results = examine(&client, &query_json(&q), &native, 100).unwrap();
    let ev = &results[0];
    assert_eq!(ev.outcome, EvidenceOutcome::InsufficientEvidence);
    assert!(ev.facts.is_none());
    let mut history = ExaminationHistory::default();
    assert!(!ev.apply_to(&mut history, None, None, None));
    assert!(history.last_success.is_none());
    assert!(history.last_gap.is_some());
    assert_eq!(gh.source_mutations(), 0);
}
