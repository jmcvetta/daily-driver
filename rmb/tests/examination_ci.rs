mod support;

use rmb::examination::*;
use rmb::obligations::Attention;
use serde_json::{Value, json};
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use support::exam::*;

struct CiState {
    checks: Vec<Value>,
    statuses: Vec<Value>,
    runs: Vec<Value>,
    http_status: u16,
}

impl CiState {
    fn pass() -> Self {
        Self {
            checks: vec![check_row(1, "unit", "completed", json!("success"), H1)],
            statuses: vec![json!({"id": 5, "context": "legacy-lint", "state": "success", "description": "ok", "target_url": "https://example.invalid"})],
            runs: vec![run_row(10, 99, "ci", 1, "completed", json!("success"), H1)],
            http_status: 200,
        }
    }
}

fn ci_router(state: Arc<Mutex<CiState>>) -> impl FnMut(&str, &RequestRecord) -> MockReply + Send {
    move |_, req| {
        let s = state.lock().unwrap();
        if s.http_status != 200 {
            return MockReply::status(s.http_status, json!({"message": "denied"})).with_header("Retry-After", "0");
        }
        if req.url.contains("/check-runs") {
            return MockReply::ok(json!({"total_count": s.checks.len(), "check_runs": s.checks}));
        }
        if req.url.contains("/status") {
            let sha = req.url.split("/commits/").nth(1).and_then(|r| r.split('/').next()).unwrap_or(H1);
            return MockReply::ok(json!({"sha": sha, "total_count": s.statuses.len(), "statuses": s.statuses}));
        }
        if req.url.contains("/actions/runs") {
            return MockReply::ok(json!({"total_count": s.runs.len(), "workflow_runs": s.runs}));
        }
        MockReply::status(404, json!({}))
    }
}

fn ci_query(sha: &str, required: &[&str]) -> SubjectQuery {
    SubjectQuery::CiStatus(CiStatusQuery {
        repository: REPO.into(),
        head_sha: sha.into(),
        required_workflows: required.iter().map(|s| (*s).to_owned()).collect(),
        revision: Some(3),
    })
}

fn ci_facts(ev: &SubjectEvidence) -> &CiStatusFacts {
    assert!(ev.is_complete(), "expected complete CI, got {ev:?}");
    match ev.facts.as_ref().unwrap() {
        VariantFacts::CiStatus(f) => f,
        other => panic!("expected CiStatus facts, got {other:?}"),
    }
}

#[test]
fn ci_failing_read_is_complete_and_advances_last_success() {
    let state = Arc::new(Mutex::new(CiState::pass()));
    let gh = MockGitHub::new(ci_router(state.clone()));
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let model = ModelSink::new();

    let first = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &[])] }, &native, 100).unwrap();
    assert_eq!(ci_facts(&first[0]).assessment, CiAssessment::Passing);
    assert!(ci_facts(&first[0]).failures.is_empty());
    let mut history = ExaminationHistory::default();
    assert!(first[0].apply_to(&mut history, Some(3), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));

    state.lock().unwrap().checks[0]["conclusion"] = json!("failure");
    let failing = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &[])] }, &native, 200).unwrap();
    assert_eq!(ci_facts(&failing[0]).assessment, CiAssessment::Failing);
    assert_eq!(ci_facts(&failing[0]).failures.len(), 1);
    assert_eq!(ci_facts(&failing[0]).failures[0].details.as_deref(), Some("failure-detail-text"));
    // Stored first result is unchanged.
    assert_eq!(ci_facts(&first[0]).assessment, CiAssessment::Passing);
    assert!(failing[0].apply_to(&mut history, Some(3), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(200));
    assert!(matches!(failing[0].obligation_event(), rmb::obligations::Event::Examined { attention: Some(Attention::CiFailure), .. }));

    assert_eq!(gh.source_mutations(), 0);
    assert_eq!(model.count(), 0);
    assert_eq!(native.total_calls(), 0);
}

#[test]
fn ci_latest_run_attempts_and_commit_statuses_are_assessed() {
    let mut s = CiState::pass();
    s.checks.clear();
    s.statuses.clear();
    s.runs = vec![
        run_row(10, 99, "ci", 1, "completed", json!("failure"), H1),
        run_row(11, 99, "ci", 2, "completed", json!("success"), H1),
    ];
    let state = Arc::new(Mutex::new(s));
    let gh = MockGitHub::new(ci_router(state.clone()));
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let out = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 1).unwrap();
    assert_eq!(ci_facts(&out[0]).assessment, CiAssessment::Passing);
    assert_eq!(ci_facts(&out[0]).runs.len(), 1);
    assert_eq!(ci_facts(&out[0]).runs[0].run_attempt, 2);

    state.lock().unwrap().runs = vec![
        run_row(12, 99, "ci", 1, "completed", json!("success"), H1),
        run_row(13, 99, "ci", 2, "completed", json!("failure"), H1),
    ];
    let out2 = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 2).unwrap();
    assert_eq!(ci_facts(&out2[0]).assessment, CiAssessment::Failing);
    assert_eq!(ci_facts(&out2[0]).runs[0].id, 13);

    // Pending workflow run is Complete read with Pending assessment.
    state.lock().unwrap().runs = vec![run_row(14, 99, "ci", 1, "in_progress", Value::Null, H1)];
    let pending = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &[])] }, &native, 3).unwrap();
    assert_eq!(ci_facts(&pending[0]).assessment, CiAssessment::Pending);
}

#[test]
fn ci_shares_one_read_for_two_matching_obligations() {
    let state = Arc::new(Mutex::new(CiState::pass()));
    let gh = MockGitHub::new(ci_router(state));
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let q = ci_query(H1, &["ci"]);

    let results = examine(&client, &ExamineRequest { subjects: vec![q.clone(), q.clone()] }, &native, 10).unwrap();
    assert_eq!(results.len(), 2);
    assert!(results[0].is_complete() && results[1].is_complete());
    assert_eq!(results[0].facts, results[1].facts);
    assert_eq!(gh.count_containing("/check-runs"), 1);
    assert_eq!(gh.requests().iter().filter(|r| r.url.contains("/status")).count(), 1);
    assert_eq!(gh.count_containing("/actions/runs"), 1);

    gh.clear_log();
    let q2 = ci_query(H1, &["ci"]);
    let mut q2_rev = q2.clone();
    if let SubjectQuery::CiStatus(cq) = &mut q2_rev { cq.revision = Some(99); }
    let by_rev = examine(&client, &ExamineRequest { subjects: vec![q.clone(), q2_rev] }, &native, 15).unwrap();
    assert_eq!(by_rev[0].coverage.revision, Some(3));
    assert_eq!(by_rev[1].coverage.revision, Some(99));
    assert_eq!(by_rev[0].facts, by_rev[1].facts, "same head facts shared across matching obligations");
    assert_eq!(gh.requests().len(), 3, "CI HTTP reads shared even when obligation revisions differ");

    gh.clear_log();
    let reads = client.considerance();
    let one = examine_subject(&reads, &q, &native, 20);
    let two = examine_subject(&reads, &q, &native, 21);
    assert!(one.is_complete() && two.is_complete());
    assert_eq!(gh.requests().len(), 3);
}

#[test]
fn ci_denial_and_omitted_required_workflow_leave_unknown_and_preserve_last_success() {
    let state = Arc::new(Mutex::new(CiState::pass()));
    let gh = MockGitHub::new(ci_router(state.clone()));
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let passing = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 100).unwrap();
    let mut history = ExaminationHistory::default();
    assert!(passing[0].apply_to(&mut history, Some(3), Some(H1), None));

    // Required workflow omitted even though checks and statuses are green.
    state.lock().unwrap().runs.clear();
    let omitted = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 200).unwrap()[0].clone();
    assert_eq!(omitted.outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(omitted.insufficient, Some(InsufficientReason::MissingWorkflow { name: "ci".into() }));
    assert!(omitted.facts.is_none());
    assert!(!omitted.apply_to(&mut history, Some(3), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));

    // Deny access: 401 is Denied; 403 rate-limits per transport policy. Neither is complete CI.
    state.lock().unwrap().http_status = 401;
    let denied = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 300).unwrap()[0].clone();
    assert_eq!(denied.outcome, EvidenceOutcome::FailedRead);
    assert_eq!(denied.failure, Some(ReadFailure::Denied));
    assert!(denied.facts.is_none());
    assert!(!denied.apply_to(&mut history, Some(3), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));

    state.lock().unwrap().http_status = 403;
    let forbidden = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 320).unwrap()[0].clone();
    assert_eq!(forbidden.outcome, EvidenceOutcome::FailedRead);
    assert!(forbidden.facts.is_none());
    assert!(!forbidden.apply_to(&mut history, Some(3), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));

    // Reopening must not end the cooldown. Expire it only in the disposable fixture.
    let count = gh.requests().len();
    let limited = examine(&gh.client(), &ExamineRequest { subjects: vec![ci_query(H2, &[])] }, &native, 330).unwrap();
    assert!(matches!(limited[0].failure, Some(ReadFailure::RateLimited { .. })));
    assert_eq!(gh.requests().len(), count);
    let limits = rusqlite::Connection::open(gh.state.path().join("github-limits/limits.sqlite3")).unwrap();
    assert_eq!(limits.execute("UPDATE limits SET until_ns=1", []).unwrap(), 1);
    // After cooldown the new head has no checks of its own.
    let client = gh.client();
    {
        let mut s = state.lock().unwrap();
        s.http_status = 200;
        s.checks.clear();
        s.statuses.clear();
        s.runs.clear();
    }
    let empty_new_head = examine(&client, &ExamineRequest { subjects: vec![ci_query(H2, &[])] }, &native, 350).unwrap()[0].clone();
    assert_eq!(empty_new_head.outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(empty_new_head.insufficient, Some(InsufficientReason::NoChecks));
    assert!(!empty_new_head.apply_to(&mut history, Some(3), Some(H2), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));
}

#[test]
fn ci_present_pending_required_workflow_is_complete_pending_evidence() {
    let mut s = CiState::pass();
    s.runs = vec![run_row(11, 99, "ci", 1, "in_progress", Value::Null, H1)];
    let gh = MockGitHub::new(ci_router(Arc::new(Mutex::new(s))));
    let out = examine(&gh.client(), &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &CountingNative::new(None, None), 250).unwrap();
    let ev = &out[0];
    assert_eq!(ci_facts(ev).assessment, CiAssessment::Pending);
    let mut history = ExaminationHistory::default();
    assert!(ev.apply_to(&mut history, Some(3), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(250));
}

#[test]
fn ci_filters_superseded_suites_and_keeps_distinct_events_separate() {
    let mut old_run = run_row(100, 77, "ci", 1, "completed", json!("cancelled"), H1);
    old_run["check_suite_url"] = json!("https://api.github.com/repos/acme/widgets/check-suites/501");
    let mut new_run = run_row(101, 77, "ci", 2, "completed", json!("success"), H1);
    new_run["check_suite_url"] = json!("https://api.github.com/repos/acme/widgets/check-suites/502");
    let mut old_check = check_row(1, "test", "completed", json!("cancelled"), H1);
    old_check["check_suite"] = json!({"id": 501});
    let mut green_check = check_row(2, "test", "completed", json!("success"), H1);
    green_check["check_suite"] = json!({"id": 502});
    let mut s = CiState::pass();
    s.checks = vec![old_check, green_check];
    s.statuses = vec![];
    s.runs = vec![old_run, new_run];
    let state = Arc::new(Mutex::new(s));
    let gh = MockGitHub::new(ci_router(state.clone()));
    let client = gh.client();
    let native = CountingNative::new(None, None);

    let out = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 10).unwrap();
    let facts = ci_facts(&out[0]);
    assert_eq!(facts.assessment, CiAssessment::Passing);
    assert_eq!(facts.checks.len(), 1);
    assert_eq!(facts.checks[0].id, 2);
    assert_eq!(facts.checks[0].check_suite_id, Some(502));
    assert_eq!(facts.runs.len(), 1);
    assert_eq!(facts.runs[0].id, 101);

    // Same workflow on a distinct event (push) is not overwritten by pull_request.
    let mut push_run = run_row(102, 77, "ci", 1, "in_progress", Value::Null, H1);
    push_run["event"] = json!("push");
    state.lock().unwrap().runs.push(push_run.clone());
    let pending = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 20).unwrap();
    assert_eq!(ci_facts(&pending[0]).runs.len(), 2);
    assert!(ci_facts(&pending[0]).runs.iter().any(|r| r.event == "push"));
    assert_eq!(ci_facts(&pending[0]).assessment, CiAssessment::Pending);

    let mut failed_push = push_run.clone();
    failed_push["status"] = json!("completed");
    failed_push["conclusion"] = json!("failure");
    {
        let mut s = state.lock().unwrap();
        let pull_run = s.runs[0].clone();
        s.runs = vec![pull_run, failed_push];
    }
    let failing = examine(&client, &ExamineRequest { subjects: vec![ci_query(H1, &["ci"])] }, &native, 30).unwrap();
    assert_eq!(ci_facts(&failing[0]).assessment, CiAssessment::Failing);
}

#[test]
fn branch_currency_shares_initial_tip_and_refreshes_after_compare() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("/branches/") {
            return MockReply::ok(json!({"commit": {"sha": B1}}));
        }
        if req.url.contains("/compare/") {
            return MockReply::ok(json!({"status": "identical", "behind_by": 0}));
        }
        MockReply::ok(json!({"number": 7, "head": {"sha": H1}, "base": {"ref": "main"}, "mergeable": true}))
    });
    let client = gh.client();
    let q = SubjectQuery::BranchCurrency(BranchCurrencyQuery { repository: REPO.into(), number: 7, revision: Some(1) });
    let out = examine(&client, &ExamineRequest { subjects: vec![q.clone(), q] }, &CountingNative::new(None, None), 1).unwrap();
    assert!(out[0].is_complete() && out[1].is_complete());
    assert_eq!(gh.count_containing("/branches/main"), 3, "one shared initial tip plus two fresh post-compare tips");
}

#[test]
fn ci_requests_latest_check_view_not_all() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("/check-runs") {
            if req.url.contains("filter=all") {
                return MockReply::ok(json!({"total_count": 2, "check_runs": [
                    check_row(9, "unit", "completed", json!("failure"), H1),
                    check_row(10, "unit", "completed", json!("success"), H1)
                ]}));
            }
            return MockReply::ok(json!({"total_count": 1, "check_runs": [check_row(10, "unit", "completed", json!("success"), H1)]}));
        }
        if req.url.contains("/status") {
            return MockReply::ok(json!({"sha": H1, "total_count": 0, "statuses": []}));
        }
        MockReply::ok(json!({"total_count": 0, "workflow_runs": []}))
    });
    let out = examine(&gh.client(), &ExamineRequest { subjects: vec![ci_query(H1, &[])] }, &CountingNative::new(None, None), 5).unwrap();
    assert_eq!(ci_facts(&out[0]).assessment, CiAssessment::Passing);
    assert_eq!(ci_facts(&out[0]).checks.len(), 1);
    assert!(gh.requests().iter().filter(|r| r.url.contains("/check-runs")).all(|r| !r.url.contains("filter=all")));
}

#[test]
fn delayed_old_gap_cannot_overwrite_newer_recovery() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("/branches/") {
            return MockReply::ok(json!({"commit": {"sha": B2}}));
        }
        if req.url.contains("/compare/") {
            return MockReply::ok(json!({"status": "ahead", "behind_by": 0}));
        }
        MockReply::ok(json!({"head": {"sha": H2}, "base": {"ref": "main"}, "mergeable": true}))
    });
    let client = gh.client();
    let q = SubjectQuery::BranchCurrency(BranchCurrencyQuery { repository: REPO.into(), number: 7, revision: Some(1) });
    let req = ExamineRequest { subjects: vec![q] };
    let recovered = examine(&client, &req, &CountingNative::new(None, None), 500).unwrap()[0].clone();
    assert!(recovered.is_complete());
    let mut history = ExaminationHistory::default();
    assert!(recovered.apply_to(&mut history, Some(1), Some(H2), Some(B2)));

    let stale_gap = SubjectEvidence {
        variant: Variant::BranchCurrency,
        subject: recovered.subject.clone(),
        coverage: RevisionCoverage {
            revision: Some(1), head_sha: Some(H1.into()), base_sha: Some(B1.into()), base_ref: Some("main".into()),
        },
        observed_at_ms: 400,
        outcome: EvidenceOutcome::InsufficientEvidence,
        facts: None,
        failure: None,
        insufficient: Some(InsufficientReason::BaseMoved { before: B1.into(), after: B2.into() }),
    };
    assert!(!stale_gap.apply_to(&mut history, Some(1), Some(H2), Some(B2)));
    assert!(history.last_gap.is_none(), "delayed H1/B1 gap must not recreate last_gap after H2/B2 recovery");
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(500));

    // Unknown attempted head/base coverage must not satisfy a supplied head or base.
    let mut unknown_cov = stale_gap.clone();
    unknown_cov.coverage.head_sha = None;
    unknown_cov.coverage.base_sha = None;
    assert!(!unknown_cov.apply_to(&mut history, Some(1), Some(H2), None));
    assert!(history.last_gap.is_none());

    // Mutable ref supplied as base never matches an attempted immutable base SHA.
    assert!(!stale_gap.apply_to(&mut history, Some(1), Some(H1), Some("main")));
    assert!(history.last_gap.is_none(), "base_ref main must not prove base coverage for delayed gap");

    // Same-head stale gap with base B1 cannot match base B2 by shared base_ref main either.
    let mut same_head_old = stale_gap.clone();
    same_head_old.coverage.head_sha = Some(H1.into());
    let mut h1_history = ExaminationHistory::default();
    assert!(!same_head_old.apply_to(&mut h1_history, Some(1), Some(H1), Some(B2)));
    assert!(h1_history.last_gap.is_none());

    // Positive control: matching immutable base SHA and head records the gap without advancing last_success.
    let mut matching_gap = stale_gap.clone();
    matching_gap.coverage.head_sha = Some(H1.into());
    matching_gap.coverage.base_sha = Some(B2.into());
    assert!(!matching_gap.apply_to(&mut h1_history, Some(1), Some(H1), Some(B2)));
    assert!(h1_history.last_gap.is_some(), "matching immutable SHA gap is recorded separately");
    assert!(h1_history.last_success.is_none());
}

#[test]
fn ci_incomplete_total_count_is_insufficient_not_success() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("/check-runs") {
            return MockReply::ok(json!({"total_count": 5, "check_runs": [check_row(1, "unit", "completed", json!("success"), H1)]}));
        }
        if req.url.contains("/status") {
            return MockReply::ok(json!({"sha": H1, "total_count": 0, "statuses": []}));
        }
        MockReply::ok(json!({"total_count": 0, "workflow_runs": []}))
    });
    let out = examine(&gh.client(), &ExamineRequest { subjects: vec![ci_query(H1, &[])] }, &CountingNative::new(None, None), 5).unwrap();
    assert_eq!(out[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert!(out[0].facts.is_none());
}

#[test]
fn ci_paginated_check_runs_collect_all_pages() {
    let gh = MockGitHub::new(|root, req| {
        if req.url.contains("/check-runs") {
            if query_page(&req.url) == 1 {
                return MockReply::ok(json!({"total_count": 2, "check_runs": [check_row(1, "a", "completed", json!("success"), H1)]}))
                    .paged(root, &req.url, 2);
            }
            return MockReply::ok(json!({"total_count": 2, "check_runs": [check_row(2, "b", "completed", json!("neutral"), H1)]}));
        }
        if req.url.contains("/status") {
            return MockReply::ok(json!({"sha": H1, "total_count": 0, "statuses": []}));
        }
        MockReply::ok(json!({"total_count": 0, "workflow_runs": []}))
    });
    let out = examine(&gh.client(), &ExamineRequest { subjects: vec![ci_query(H1, &[])] }, &CountingNative::new(None, None), 5).unwrap();
    assert_eq!(ci_facts(&out[0]).assessment, CiAssessment::Passing);
    assert_eq!(ci_facts(&out[0]).checks.len(), 2);
    assert_eq!(gh.count_containing("/check-runs"), 2);
}

fn pr_detail(head: &str, mergeable: Value) -> Value {
    json!({
        "number": 7, "state": "open", "head": {"sha": head, "ref": "feature-x"},
        "base": {"ref": "main", "sha": H2}, "mergeable": mergeable
    })
}

struct CurrencyState {
    tips: VecDeque<String>,
    head: String,
    mergeable: Value,
    compare_status: String,
    deny: bool,
    compares: usize,
}

#[test]
fn branch_currency_uses_live_base_and_merge_conflict() {
    let state = Arc::new(Mutex::new(CurrencyState {
        tips: VecDeque::from([B1.to_owned(), B1.to_owned()]),
        head: H1.to_owned(),
        mergeable: json!(true),
        compare_status: "ahead".into(),
        deny: false,
        compares: 0,
    }));
    let router_state = state.clone();
    let gh = MockGitHub::new(move |_, req| {
        if req.url.contains("/branches/") {
            let tip = router_state.lock().unwrap().tips.pop_front().unwrap_or(B1.to_owned());
            return MockReply::ok(json!({"name": "main", "commit": {"sha": tip}}));
        }
        if req.url.contains("/compare/") {
            let mut s = router_state.lock().unwrap();
            s.compares += 1;
            let behind = if s.compare_status == "diverged" { 3 } else { 0 };
            return MockReply::ok(json!({"status": s.compare_status, "behind_by": behind}));
        }
        if req.url.ends_with("/pulls/7") {
            let s = router_state.lock().unwrap();
            return MockReply::ok(pr_detail(&s.head, s.mergeable.clone()));
        }
        MockReply::status(404, json!({}))
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let q = SubjectQuery::BranchCurrency(BranchCurrencyQuery { repository: REPO.into(), number: 7, revision: Some(1) });
    let req = ExamineRequest { subjects: vec![q] };

    let out = examine(&client, &req, &native, 10).unwrap();
    let facts = match out[0].facts.as_ref().unwrap() {
        VariantFacts::BranchCurrency(f) => f,
        other => panic!("unexpected facts {other:?}"),
    };
    assert_eq!(facts.base_tip, B1, "live base tip wins over PR base.sha");
    assert_ne!(facts.base_tip, H2);
    assert_eq!(facts.head_sha, H1);
    assert!(facts.includes_base);
    assert!(!facts.merge_conflict);
    assert_eq!(out[0].coverage.base_sha.as_deref(), Some(B1));
    assert_eq!(state.lock().unwrap().compares, 1);
    assert!(out[0].covers(Some(1), Some(H1), Some(B1)));
    assert!(!out[0].covers(Some(1), Some(H1), Some(B2)), "base change invalidates base-dependent evidence");
    assert_eq!(gh.source_mutations(), 0);

    {
        let mut s = state.lock().unwrap();
        s.tips.extend([B1.to_owned(), B1.to_owned()]);
        s.compare_status = "diverged".into();
        s.mergeable = json!(false);
    }
    let out2 = examine(&client, &req, &native, 20).unwrap();
    let VariantFacts::BranchCurrency(f2) = out2[0].facts.as_ref().unwrap() else { panic!() };
    assert!(!f2.includes_base && f2.merge_conflict && f2.behind_by == 3);

    {
        let mut s = state.lock().unwrap();
        s.tips.extend([B1.to_owned()]);
        s.mergeable = Value::Null;
    }
    let unknown_merge = examine(&client, &req, &native, 30).unwrap();
    assert_eq!(unknown_merge[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(unknown_merge[0].insufficient, Some(InsufficientReason::MergeabilityUnknown));
}

#[test]
fn branch_currency_missing_pr_fields_are_insufficient_not_panic() {
    let gh = MockGitHub::new(|_, _| MockReply::ok(json!({"number": 7})));
    let q = SubjectQuery::BranchCurrency(BranchCurrencyQuery { repository: REPO.into(), number: 7, revision: None });
    let out = examine(&gh.client(), &ExamineRequest { subjects: vec![q] }, &CountingNative::new(None, None), 1).unwrap();
    assert_eq!(out[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert!(out[0].facts.is_none());
}

#[test]
fn branch_currency_base_moves_then_denied_then_recovers_without_stale_advance() {
    let state = Arc::new(Mutex::new(CurrencyState {
        tips: VecDeque::from([B1.to_owned(), B2.to_owned()]),
        head: H1.to_owned(),
        mergeable: json!(true),
        compare_status: "ahead".into(),
        deny: false,
        compares: 0,
    }));
    let router_state = state.clone();
    let gh = MockGitHub::new(move |_, req| {
        if req.url.contains("/branches/") {
            if router_state.lock().unwrap().deny {
                return MockReply::status(401, json!({"message": "unauthorized"}));
            }
            let tip = router_state.lock().unwrap().tips.pop_front().unwrap_or(B2.to_owned());
            return MockReply::ok(json!({"name": "main", "commit": {"sha": tip}}));
        }
        if req.url.contains("/compare/") {
            router_state.lock().unwrap().compares += 1;
            return MockReply::ok(json!({"status": "ahead", "behind_by": 0}));
        }
        if req.url.ends_with("/pulls/7") {
            let s = router_state.lock().unwrap();
            return MockReply::ok(pr_detail(&s.head, s.mergeable.clone()));
        }
        MockReply::status(404, json!({}))
    });
    let client = gh.client();
    let native = CountingNative::new(None, None);
    let req = ExamineRequest {
        subjects: vec![SubjectQuery::BranchCurrency(BranchCurrencyQuery { repository: REPO.into(), number: 7, revision: Some(1) })],
    };
    let mut history = ExaminationHistory::default();

    // Establish a prior Complete success so later gaps must not advance it.
    state.lock().unwrap().tips = VecDeque::from([B1.to_owned(), B1.to_owned()]);
    let baseline = examine(&client, &req, &native, 50).unwrap()[0].clone();
    assert!(baseline.is_complete());
    assert!(baseline.apply_to(&mut history, Some(1), Some(H1), Some(B1)));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(50));

    // 1. Base moves from B1 to B2 mid-read: last success unchanged, gap recorded.
    state.lock().unwrap().tips = VecDeque::from([B1.to_owned(), B2.to_owned()]);
    let moved = examine(&client, &req, &native, 100).unwrap()[0].clone();
    assert_eq!(moved.outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(moved.insufficient, Some(InsufficientReason::BaseMoved { before: B1.into(), after: B2.into() }));
    assert!(moved.facts.is_none());
    assert!(!moved.apply_to(&mut history, Some(1), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(50));
    assert_eq!(history.last_gap.as_ref().map(|g| g.outcome), Some(EvidenceOutcome::InsufficientEvidence));

    // 2. Next read is denied (base tip denied): comparison is not even attempted.
    let compares_before_denial = state.lock().unwrap().compares;
    state.lock().unwrap().deny = true;
    let denied = examine(&client, &req, &native, 200).unwrap()[0].clone();
    assert_eq!(denied.outcome, EvidenceOutcome::FailedRead);
    assert_eq!(denied.failure, Some(ReadFailure::Denied));
    assert!(!denied.apply_to(&mut history, Some(1), Some(H1), None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(50));
    assert!(history.last_gap.as_ref().is_some_and(|g| g.failure.is_some()));
    assert_eq!(state.lock().unwrap().compares, compares_before_denial, "denied base read must not reach compare");

    // 3. Restore access: fresh base B2 and new head H2 are compared and advance last success.
    {
        let mut s = state.lock().unwrap();
        s.deny = false;
        s.head = H2.to_owned();
        s.tips.extend([B2.to_owned(), B2.to_owned()]);
    }
    let recovered = examine(&client, &req, &native, 300).unwrap()[0].clone();
    assert!(recovered.is_complete(), "expected recovery, got {recovered:?}");
    assert_eq!(recovered.coverage.head_sha.as_deref(), Some(H2));
    assert_eq!(recovered.coverage.base_sha.as_deref(), Some(B2));
    assert!(recovered.apply_to(&mut history, Some(1), Some(H2), Some(B2)));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(300));
    assert!(history.last_gap.is_none(), "recovery clears recorded gap");
    assert!(!recovered.apply_to(&mut history, Some(1), Some(H1), Some(B2)), "old head cannot match new evidence");
    assert!(gh.requests().iter().any(|r| r.url.contains(&format!("/compare/{B2}...{H2}"))));
}
