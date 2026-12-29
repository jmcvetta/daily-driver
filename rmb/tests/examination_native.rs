mod support;

use rmb::examination::*;
use rmb::obligations::Event;
use serde_json::{Value, json};
use support::exam::*;
use support::gh::FakeGh;

fn worker_query(jobs: &[&str]) -> SubjectQuery {
    SubjectQuery::WorkerStatus(WorkerStatusQuery {
        jobs: jobs.iter().map(|s| (*s).to_owned()).collect(),
        revision: Some(1),
    })
}

fn service_query(names: &[&str]) -> SubjectQuery {
    SubjectQuery::ServiceStatus(ServiceStatusQuery {
        services: names.iter().map(|s| (*s).to_owned()).collect(),
        cwd: None,
        revision: Some(1),
    })
}

fn worker_facts(ev: &SubjectEvidence) -> &WorkerStatusFacts {
    assert!(ev.is_complete(), "expected complete worker facts, got {ev:?}");
    match ev.facts.as_ref().unwrap() {
        VariantFacts::WorkerStatus(f) => f,
        other => panic!("expected WorkerStatus facts, got {other:?}"),
    }
}

fn service_facts(ev: &SubjectEvidence) -> &ServiceStatusFacts {
    assert!(ev.is_complete(), "expected complete service facts, got {ev:?}");
    match ev.facts.as_ref().unwrap() {
        VariantFacts::ServiceStatus(f) => f,
        other => panic!("expected ServiceStatus facts, got {other:?}"),
    }
}

fn row(id: &str, status: &str) -> Value {
    json!({"id": id, "found": true, "status": status, "startTime": 100, "endTime": 900})
}

#[test]
fn worker_status_reports_running_terminated_result_and_capacity() {
    let mut done = row("w-done", "completed");
    done["resultText"] = json!("passed 42 tests");
    let running = json!({"id": "w-run", "found": true, "status": "running", "startTime": 100, "type": "task", "agentId": "Child-7"});
    let bundle = job_bundle(vec![running, done], Some(3));
    let native = CountingNative::new(Some(bundle), None);
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();

    let out = examine(&client, &ExamineRequest { subjects: vec![worker_query(&["w-run", "w-done"])] }, &native, 1000).unwrap();
    let facts = worker_facts(&out[0]);
    assert_eq!(facts.workers.len(), 2);
    assert_eq!(facts.workers[0].state, WorkerJobState::Running);
    assert_eq!(facts.workers[0].child_assignment.as_deref(), Some("Child-7"));
    assert_eq!(facts.workers[1].state, WorkerJobState::Terminated);
    assert_eq!(facts.workers[1].outcome, Some(WorkerOutcome::Completed));
    assert_eq!(facts.workers[1].result.as_deref(), Some("passed 42 tests"));
    assert_eq!(facts.available_capacity, Some(3), "native availableSlots value used directly");
    assert_eq!(native.calls(), (1, 0));
}

#[test]
fn worker_capacity_uses_native_available_slots_and_never_reconstructs_lists() {
    let native = CountingNative::new(None, None);
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let request = ExamineRequest { subjects: vec![worker_query(&["w"])] };

    for (slots, at_capacity) in [(0, false), (7, true)] {
        native.set_jobs(Some(json!({
            "manager_jobs": [row("w", "running")], "available_slots": slots, "at_capacity": at_capacity,
        })));
        let out = examine(&client, &request, &native, 10).unwrap();
        assert_eq!(worker_facts(&out[0]).available_capacity, Some(slots));
    }

    // Boolean capacity and job rows cannot establish an exact slot count.
    for at_capacity in [Value::Null, json!(true), json!(false)] {
        native.set_jobs(Some(json!({
            "manager_jobs": [row("w", "running")], "at_capacity": at_capacity,
        })));
        let out = examine(&client, &request, &native, 20).unwrap();
        let gap = &out[0];
        assert_eq!(gap.outcome, EvidenceOutcome::InsufficientEvidence);
        assert_eq!(gap.insufficient, Some(InsufficientReason::WorkerCapacityUnavailable));
        assert!(gap.facts.is_none());
    }
}

#[test]
fn worker_settled_outcomes_and_shared_batch_reads() {
    let bundle = job_bundle(
        vec![
            { let mut r = row("j-fail", "failed"); r["resultText"] = json!("compile error"); r },
            { let mut r = row("j-cancel", "cancelled"); r["resultText"] = json!("cancelled"); r },
        ],
        Some(4),
    );
    let native = CountingNative::new(Some(bundle), None);
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let out = examine(
        &client,
        &ExamineRequest { subjects: vec![worker_query(&["j-fail"]), worker_query(&["j-cancel"])] },
        &native,
        700,
    )
    .unwrap();
    assert_eq!(native.calls().0, 1);
    assert_eq!(worker_facts(&out[0]).workers[0].outcome, Some(WorkerOutcome::Failed));
    assert_eq!(worker_facts(&out[1]).workers[0].outcome, Some(WorkerOutcome::Cancelled));
}

#[test]
fn missing_worker_without_termination_evidence_is_unknown_and_no_replacement() {
    let bundle = job_bundle(vec![row("w1", "running")], Some(3));
    let native = CountingNative::new(Some(bundle), None);
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let first = examine(&client, &ExamineRequest { subjects: vec![worker_query(&["w1"])] }, &native, 100).unwrap();
    let mut history = ExaminationHistory::default();
    assert!(first[0].apply_to(&mut history, None, None, None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));

    native.set_jobs(Some(job_bundle(vec![json!({"id": "w1", "found": false})], Some(4))));
    let missing = examine(&client, &ExamineRequest { subjects: vec![worker_query(&["w1"])] }, &native, 200).unwrap()[0].clone();
    assert_eq!(missing.outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(missing.insufficient, Some(InsufficientReason::MissingWorker { job_id: "w1".into() }));
    assert!(missing.facts.is_none());
    assert!(!missing.apply_to(&mut history, None, None, None));
    assert_eq!(history.last_success.as_ref().map(|s| s.observed_at_ms), Some(100));

    // Settled status without endTime or reported result is never Complete.
    let no_end = job_bundle(vec![row("w1", "completed")], Some(4));
    native.set_jobs(Some({ let mut b = no_end; b["manager_jobs"][0]["endTime"] = Value::Null; b }));
    let no_end_gap = examine(&client, &ExamineRequest { subjects: vec![worker_query(&["w1"])] }, &native, 210).unwrap();
    assert_eq!(no_end_gap[0].outcome, EvidenceOutcome::InsufficientEvidence);
}

#[test]
fn worker_result_unavailable_and_cap_unavailable_are_explicit_gaps() {
    let native = CountingNative::new(Some(job_bundle(vec![row("j1", "completed")], Some(4))), None);
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let out = examine(&client, &ExamineRequest { subjects: vec![worker_query(&["j1"])] }, &native, 10).unwrap();
    assert_eq!(out[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(out[0].insufficient, Some(InsufficientReason::WorkerResultUnavailable { job_id: "j1".into() }));

    let mut no_cap = job_bundle(vec![row("j1", "completed")], Some(4));
    no_cap["available_slots"] = Value::Null;
    native.set_jobs(Some(no_cap));
    let cap_gap = examine(&client, &ExamineRequest { subjects: vec![worker_query(&["j1"])] }, &native, 20).unwrap();
    assert_eq!(cap_gap[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(cap_gap[0].insufficient, Some(InsufficientReason::WorkerCapacityUnavailable));
}

fn unit(key: &str, state: &str, owner: &str, extra: Value) -> Value {
    let mut base = json!({"id": format!("u-{key}-{owner}"), "kind": "proc", "key": key, "state": state, "owner": owner});
    if let (Some(b), Some(e)) = (base.as_object_mut(), extra.as_object()) {
        for (k, v) in e {
            b.insert(k.clone(), v.clone());
        }
    }
    base
}

#[test]
fn service_status_requires_proc_kind_exact_owner_and_session() {
    let mut module_unit = unit("svc", "exited", "sess-1", json!({"exitCode": 1}));
    module_unit["kind"] = json!("mcp");
    let mut unowned = unit("svc", "exited", "sess-1", json!({"exitCode": 2}));
    unowned["owner"] = Value::Null;
    let listing = json!([module_unit, unowned]);
    let native = CountingNative::new(None, Some(listing)).with_session("sess-1");
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let out = examine(&client, &ExamineRequest { subjects: vec![service_query(&["svc"])] }, &native, 10).unwrap();
    assert_eq!(service_facts(&out[0]).services[0].state, ServiceLifecycle::NotListed);
    assert!(!service_facts(&out[0]).services[0].has_exited());

    let no_owner_context = CountingNative::new(None, Some(json!([unit("svc", "running", "sess-1", json!({}))])));
    let gap = examine(&client, &ExamineRequest { subjects: vec![service_query(&["svc"])] }, &no_owner_context, 20).unwrap()[0].clone();
    assert_eq!(gap.outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(gap.insufficient, Some(InsufficientReason::ServiceOwnershipUnavailable));
    assert!(gap.facts.is_none());
}

#[test]
fn service_status_named_states_ignore_other_owners_and_unrelated_exits() {
    let services = json!({
        "reports": [{
            "scope": {"kind": "session"},
            "units": [
                unit("web", "running", "sess-1", json!({})),
                unit("web", "exited", "sess-2", json!({"exitCode": 1})),
                unit("api", "ready", "sess-1", json!({"readyAt": 123})),
                unit("old-job", "exited", "sess-1", json!({"exitCode": 0, "exitedAt": 555, "exitReason": "done"})),
                unit("unrelated-exit", "exited", "sess-1", json!({"exitCode": 9}))
            ]
        }]
    });
    let native = CountingNative::new(None, Some(services)).with_session("sess-1");
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let q = service_query(&["web", "api", "old-job", "never-seen"]);
    let out = examine(&client, &ExamineRequest { subjects: vec![q] }, &native, 100).unwrap();
    let facts = service_facts(&out[0]);
    assert_eq!(facts.services.len(), 4);
    assert_eq!(facts.services[0].state, ServiceLifecycle::Running);
    assert_eq!(facts.services[1].state, ServiceLifecycle::Ready);
    assert!(facts.services[1].is_ready());
    assert_eq!(facts.services[2].state, ServiceLifecycle::Exited);
    assert!(facts.services[2].has_exited());
    assert_eq!(facts.services[2].exit_code, Some(0));
    assert_eq!(facts.services[3].state, ServiceLifecycle::NotListed);
    assert!(!facts.services[3].has_exited());
    assert_eq!(native.calls(), (0, 1), "only native services read");

    // Change a service fact at the native source without changing stored results.
    native.set_services(Some(json!([
        unit("web", "exited", "sess-1", json!({"exitCode": 7, "exitReason": "killed"}))
    ])));
    let changed = examine(&client, &ExamineRequest { subjects: vec![service_query(&["web"])] }, &native, 200).unwrap();
    assert_eq!(service_facts(&changed[0]).services[0].state, ServiceLifecycle::Exited);
    assert_eq!(service_facts(&changed[0]).services[0].exit_code, Some(7));
    assert_eq!(service_facts(&out[0]).services[0].state, ServiceLifecycle::Running);
}

#[test]
fn incomplete_service_inventory_and_ambiguous_units_are_insufficient() {
    let incomplete = CountingNative::new(None, Some(json!({"reports": [{"scope": {"kind": "session"}}]}))).with_session("s1");
    let client = MockGitHub::new(|_, _| MockReply::ok(json!([]))).client();
    let out = examine(&client, &ExamineRequest { subjects: vec![service_query(&["web"])] }, &incomplete, 1).unwrap();
    assert_eq!(out[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert_eq!(out[0].insufficient, Some(InsufficientReason::NativeIncomplete));
    assert!(out[0].facts.is_none());

    let ambiguous = CountingNative::new(
        None,
        Some(json!([unit("dup", "running", "s1", json!({})), unit("dup", "exited", "s1", json!({"exitCode": 0}))])),
    )
    .with_session("s1");
    let out2 = examine(&client, &ExamineRequest { subjects: vec![service_query(&["dup"])] }, &ambiguous, 2).unwrap();
    assert_eq!(out2[0].outcome, EvidenceOutcome::InsufficientEvidence);
    assert!(matches!(out2[0].insufficient, Some(InsufficientReason::AmbiguousService { .. })));
}

fn explicit_request(subjects: Value, native: Option<Value>) -> Value {
    let mut request = json!({"examine": {"subjects": subjects}});
    if let Some(native) = native {
        request["native"] = native;
    }
    json!({
        "key": "pr:github.com/acme/widgets#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac",
        "request": request,
    })
}

fn delegated_ci_fixture(fake: &FakeGh) {
    fake.rest(
        "GET",
        &format!("repos/acme/widgets/actions/runs?head_sha={H1}&per_page=100"),
        &json!({"total_count": 1, "workflow_runs": [run_row(7, 10, "test", 1, "completed", json!("success"), H1)]}),
    );
    fake.rest(
        "GET",
        &format!("repos/acme/widgets/commits/{H1}/check-runs?per_page=100"),
        &json!({"total_count": 1, "check_runs": [check_row(1, "test", "completed", json!("success"), H1)]}),
    );
    fake.rest(
        "GET",
        &format!("repos/acme/widgets/commits/{H1}/status?per_page=100"),
        &json!({"sha": H1, "total_count": 0, "statuses": []}),
    );
}

fn native_jobs_bundle() -> Value {
    json!({
        "jobs": job_bundle(
            vec![json!({"id": "w1", "found": true, "status": "running", "startTime": 100, "agentId": "Child-1"})],
            Some(2),
        )
    })
}

#[test]
fn delegated_explicit_examination_coexists_with_native_and_never_probes_native_only() {
    let fake = FakeGh::new();
    delegated_ci_fixture(&fake);
    let native = native_jobs_bundle();
    let body = explicit_request(
        json!([
            {"variant": "worker-status", "jobs": ["w1"], "revision": 1},
            {"variant": "ci-status", "repository": REPO, "head_sha": H1, "required_workflows": [], "revision": 1}
        ]),
        Some(native.clone()),
    );
    let reply = fake.call(body);
    assert!(reply["error"].is_null(), "{reply}");
    let evidence = reply["evidence"].as_array().unwrap();
    assert_eq!(evidence.len(), 2);
    assert_eq!(evidence[0]["outcome"], "complete");
    assert_eq!(evidence[0]["facts"]["variant"], "worker-status");
    assert_eq!(evidence[1]["outcome"], "complete");
    assert_eq!(evidence[1]["facts"]["variant"], "ci-status");
    assert_eq!(evidence[1]["facts"]["assessment"], "passing");
    let requests = fake.requests();
    assert!(!requests.is_empty());
    assert!(requests.iter().all(|r| r.method == "GET" && r.host == "github.com" && r.token_env.is_empty()));
    assert!(requests.iter().any(|r| r.endpoint.contains(&format!("commits/{H1}/check-runs"))));

    fake.clear_requests();
    let native_only = explicit_request(
        json!([{"variant": "worker-status", "jobs": ["w1"], "revision": 1}]),
        Some(native),
    );
    let reply = fake.call(native_only);
    assert!(reply["error"].is_null(), "{reply}");
    assert_eq!(reply["evidence"][0]["outcome"], "complete");
    assert!(fake.requests().is_empty(), "native-only examination never probes or invokes the broker");
}

#[test]
fn delegated_explicit_examination_does_not_read_github_com_for_an_enterprise_run() {
    let fake = FakeGh::new();
    delegated_ci_fixture(&fake);
    let mut body = explicit_request(json!([
        {"variant": "ci-status", "repository": REPO, "head_sha": H1, "required_workflows": [], "revision": 1}
    ]), None);
    body["key"] = json!("pr:fixture.example/acme/widgets#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac");
    let reply = fake.call(body);
    assert_eq!(reply["evidence"][0]["failure"], json!({"kind": "denied"}), "{reply}");
    assert!(fake.requests().is_empty());
}

#[test]
fn absent_delegated_access_denies_only_github_subject_and_keeps_native_facts() {
    let fake = FakeGh::new();
    let empty = tempfile::tempdir().unwrap();
    let body = explicit_request(
        json!([
            {"variant": "worker-status", "jobs": ["w1"], "revision": 1},
            {"variant": "ci-status", "repository": REPO, "head_sha": H1, "required_workflows": [], "revision": 1}
        ]),
        Some(native_jobs_bundle()),
    );
    let reply = fake.call_env(body, &[("PATH", empty.path().to_str().unwrap())]);
    assert!(reply["error"].is_null(), "{reply}");
    let evidence = reply["evidence"].as_array().unwrap();
    assert_eq!(evidence[0]["outcome"], "complete");
    assert_eq!(evidence[0]["facts"]["variant"], "worker-status");
    assert_eq!(evidence[1]["outcome"], "failed-read");
    assert_eq!(evidence[1]["failure"], json!({"kind": "denied"}));
    assert!(evidence[1]["facts"].is_null());
    assert!(fake.requests().is_empty());
}

#[test]
fn named_service_exit_while_github_unavailable_proves_nothing_about_ci() {
    let gh = MockGitHub::new(|_, _| {
        MockReply::status(401, json!({"message": "bad credentials"})).with_header("Retry-After", "0")
    });
    let services = json!([
        unit("worker-svc", "exited", "sess-1", json!({"exitCode": 1, "exitReason": "crashed", "exitedAt": 400})),
        unit("other-svc", "exited", "sess-1", json!({"exitCode": 2}))
    ]);
    let native = CountingNative::new(None, Some(services)).with_session("sess-1");
    let req = ExamineRequest {
        subjects: vec![service_query(&["worker-svc"]), SubjectQuery::CiStatus(CiStatusQuery {
            repository: REPO.into(),
            head_sha: H1.into(),
            required_workflows: vec![],
            revision: None,
        })],
    };
    let out = examine(&gh.client(), &req, &native, 500).unwrap();
    assert_eq!(out.len(), 2);
    assert_eq!(out[0].variant, Variant::ServiceStatus);
    let sf = service_facts(&out[0]);
    assert!(sf.services[0].has_exited());
    assert_eq!(sf.services[0].exit_code, Some(1));
    assert_eq!(sf.services[0].exit_reason.as_deref(), Some("crashed"));

    // CI is unknown (failed read), neither passing nor failing, and did not advance last success.
    assert_eq!(out[1].outcome, EvidenceOutcome::FailedRead);
    assert!(out[1].facts.is_none());
    assert!(matches!(out[1].obligation_event(), Event::Failed(_)));
    let mut history = ExaminationHistory::default();
    assert!(!out[1].apply_to(&mut history, None, None, None));
    assert!(history.last_success.is_none());

    // Unrelated service exit leaves a named running service's facts running.
    let native2 = CountingNative::new(None, Some(json!([
        unit("worker-svc", "ready", "sess-1", json!({"readyAt": 10})),
        unit("other-svc", "exited", "sess-1", json!({"exitCode": 2}))
    ]))).with_session("sess-1");
    let out2 = examine(&gh.client(), &ExamineRequest { subjects: vec![service_query(&["worker-svc"])] }, &native2, 600).unwrap();
    assert_eq!(service_facts(&out2[0]).services[0].state, ServiceLifecycle::Ready);
}
