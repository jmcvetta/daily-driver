mod support;

use rmb::examination::*;
use rmb::github::Client;
use rmb::obligations::{Agent, Authority, Command, Plan, Role, Run, Scope, Step, Store};
use serde_json::{Value, json};
use std::fs;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::process::{Command as Proc, Stdio};
use support::exam::*;

const RUN_KEY: &str = "pr:fixture.example/acme/widgets#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac";

#[test]
fn variant_enum_is_closed_eight_variants() {
    let names: Vec<&str> = Variant::ALL.iter().map(|v| v.as_str()).collect();
    assert_eq!(
        names,
        vec![
            "pr-status", "branch-currency", "ci-status", "pr-feedback",
            "issue-status", "epic-graph", "worker-status", "service-status"
        ]
    );
    assert!(serde_json::from_str::<Variant>("\"deploy\"").is_err());
    assert_eq!(Variant::PrStatus.needs_github(), true);
    assert!(!Variant::WorkerStatus.needs_github());
    assert!(!Variant::ServiceStatus.needs_github());
}

#[test]
fn unlisted_variants_and_commands_refused_with_zero_source_calls() {
    let marker_dir = tempfile::tempdir().unwrap();
    let marker = marker_dir.path().join("should-never-exist");
    let cmd = format!("touch {}", marker.display());
    let payloads = [
        json!({"subjects": [{"variant": "deploy", "repository": REPO}]}).to_string(),
        json!({"subjects": [{"variant": "shell", "command": cmd}]}).to_string(),
        json!({"subjects": [{"variant": "ci-status", "repository": REPO, "head_sha": H1, "command": cmd}]}).to_string(),
        json!({"subjects": [{"variant": "ci-status", "repository": REPO, "head_sha": H1}], "command": cmd}).to_string(),
        json!({"examine": {"subjects": []}, "command": cmd}).to_string(),
    ];
    for text in &payloads {
        assert!(ExamineRequest::from_json(text.as_bytes()).is_err(), "must refuse: {text}");
    }

    let gh = MockGitHub::new(|_, _| MockReply::ok(json!([])));
    let client = gh.client();
    let native = CountingNative::new(Some(json!({"running": []})), Some(json!([])));

    // Validly typed but out-of-bounds queries are refused before contacting sources.
    let invalid_queries = vec![
        SubjectQuery::PrStatus(PrStatusQuery { repository: REPO.into(), branch: "".into(), revision: None }),
        SubjectQuery::PrStatus(PrStatusQuery { repository: "../evil".into(), branch: "x".into(), revision: None }),
        SubjectQuery::WorkerStatus(WorkerStatusQuery { jobs: vec![], revision: None }),
        SubjectQuery::CiStatus(CiStatusQuery {
            repository: REPO.into(), head_sha: H1.into(), required_workflows: vec!["".into()], revision: None,
        }),
    ];
    let reads = client.considerance();
    for q in &invalid_queries {
        assert!(examine(&client, &ExamineRequest { subjects: vec![q.clone()] }, &native, 10).is_err());
        let ev = examine_subject(&reads, q, &native, 11);
        assert!(!ev.is_complete());
        assert_eq!(ev.failure, Some(ReadFailure::InvalidRequest));
    }

    assert_eq!(gh.requests().len(), 0, "zero HTTP requests on refused requests");
    assert_eq!(native.total_calls(), 0, "zero native source calls on refused requests");
    assert!(!marker.exists(), "caller command never executed");
}

fn run_binary(input: &Value, envs: &[(&str, &str)]) -> Value {
    let mut child = Proc::new(env!("CARGO_BIN_EXE_rmb"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .envs(envs.iter().copied())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(input.to_string().as_bytes()).unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success(), "rmb binary failed: {}", String::from_utf8_lossy(&out.stderr));
    serde_json::from_slice(&out.stdout).unwrap()
}

fn base_envelope(request: Value) -> Value {
    json!({
        "version": 1,
        "agent": {"role": "main", "lineage": "b".repeat(64)},
        "key": RUN_KEY,
        "request": request
    })
}

#[test]
fn binary_refuses_unknown_variants_and_commands_with_zero_calls() {
    let marker_dir = tempfile::tempdir().unwrap();
    let marker = marker_dir.path().join("binary-pwned");
    let cmd = format!("touch {}", marker.display());
    let gh = MockGitHub::new(|_, _| MockReply::ok(json!([])));
    let state = tempfile::tempdir().unwrap();
    let home = tempfile::tempdir().unwrap();
    let envs = [
        ("XDG_STATE_HOME", state.path().to_str().unwrap()),
        ("HOME", home.path().to_str().unwrap()),
        ("RMB_GITHUB_ENDPOINT", gh.root.as_str()),
        ("RMB_GITHUB_TOKEN", "synthetic-secret"),
    ];
    let requests = [
        json!({"examine": {"subjects": [{"variant": "self-destruct"}]}}),
        json!({"examine": {"subjects": [{"variant": "ci-status", "repository": REPO, "head_sha": H1, "command": cmd}]}}),
        json!({"examine": {"subjects": [], "command": cmd}}),
        json!({"command": cmd}),
        json!({"responsibility": "ci", "command": "ls"}),
    ];
    for request in requests {
        let reply = run_binary(&base_envelope(request), &envs);
        assert!(reply.get("error").is_some(), "expected error reply, got {reply}");
        assert!(reply.get("evidence").is_none() && reply.get("inspection").is_none());
    }
    assert_eq!(gh.requests().len(), 0);
    assert!(!marker.exists());
}

#[test]
fn binary_handshake_and_end_to_end_native_and_github_evidence() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("/check-runs") {
            return MockReply::ok(json!({"total_count": 1, "check_runs": [check_row(1, "unit", "completed", json!("failure"), H1)]}));
        }
        if req.url.contains("/status") {
            return MockReply::ok(json!({"sha": H1, "total_count": 0, "statuses": []}));
        }
        MockReply::ok(json!({"total_count": 0, "workflow_runs": []}))
    });
    let state = tempfile::tempdir().unwrap();
    let home = tempfile::tempdir().unwrap();
    let envs = [
        ("XDG_STATE_HOME", state.path().to_str().unwrap()),
        ("HOME", home.path().to_str().unwrap()),
        ("RMB_GITHUB_ENDPOINT", gh.root.as_str()),
        ("RMB_GITHUB_TOKEN", "synthetic-secret"),
    ];

    let native_subjects = json!([
        {"variant": "worker-status", "jobs": ["job-1"]},
        {"variant": "service-status", "services": ["svc-1"]}
    ]);
    let pass1 = run_binary(
        &base_envelope(json!({"examine": {"subjects": native_subjects}})),
        &envs,
    );
    assert_eq!(pass1["native_sources"], json!(["jobs", "services"]));
    assert_eq!(gh.requests().len(), 0, "no GitHub contact before native handshake completes");

    let pass2 = run_binary(
        &base_envelope(json!({
            "examine": {"subjects": native_subjects},
            "native": {
                "jobs": {
                    "manager_jobs": [{"id": "job-1", "found": true, "status": "running", "agentId": "Kid", "startTime": 5}],
                    "global_jobs": [{"status": "running", "queued": false}],
                    "at_capacity": false,
                    "max_running": 8
                },
                "services": [{"key": "svc-1", "kind": "proc", "state": "exited", "owner": "sess-x", "exitCode": 3, "exitReason": "oom"}],
                "session_id": "sess-x"
            }
        })),
        &envs,
    );
    let evidence = pass2["evidence"].as_array().unwrap();
    assert_eq!(evidence.len(), 2);
    assert_eq!(evidence[0]["outcome"], "complete");
    assert_eq!(evidence[0]["facts"]["variant"], "worker-status");
    assert_eq!(evidence[0]["facts"]["workers"][0]["child_assignment"], "Kid");
    assert_eq!(evidence[0]["facts"]["available_capacity"], 7);
    assert_eq!(evidence[1]["facts"]["services"][0]["state"], "exited");
    assert_eq!(evidence[1]["facts"]["services"][0]["exit_code"], 3);

    let ci_reply = run_binary(
        &base_envelope(json!({
            "examine": {"subjects": [{"variant": "ci-status", "repository": REPO, "head_sha": H1}]}
        })),
        &envs,
    );
    assert_eq!(ci_reply["evidence"][0]["outcome"], "complete");
    assert_eq!(ci_reply["evidence"][0]["facts"]["assessment"], "failing");
    assert_eq!(gh.count_containing("/check-runs"), 1);

    // A caller attempting to inject native facts directly via the tool protocol is overwritten by the JS adapter.
    // Binary accepts native only from adapter envelope; unlisted variant still refused even with native attached.
    let forged_variant = run_binary(
        &base_envelope(json!({
            "examine": {"subjects": [{"variant": "forged", "jobs": ["job-1"]}]},
            "native": {"jobs": {"running": []}}
        })),
        &envs,
    );
    assert!(forged_variant.get("error").is_some());
}

fn contains_subslice(haystack: &[u8], needle: &str) -> bool {
    !needle.is_empty() && haystack.windows(needle.len()).any(|w| w == needle.as_bytes())
}

#[test]
fn cache_and_obligation_store_separate_private_and_drop_bodies() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("/issues/9/comments") {
            return MockReply::ok(json!([{
                "id": 1, "body": "DISTINCTIVE_COMMENT_BODY_XYZ", "user": {"login": "a"},
                "updated_at": "2026-12-26T00:00:00Z"
            }]));
        }
        if req.url.ends_with("/issues/9") {
            return MockReply::ok(json!({
                "number": 9, "state": "open", "state_reason": null,
                "body": "DISTINCTIVE_DESCRIPTION_XYZ", "labels": [{"name": "task"}]
            }));
        }
        if req.url.ends_with("/pulls/4") {
            return MockReply::ok(json!({
                "number": 4, "state": "open", "head": {"sha": H1, "ref": "feature"},
                "base": {"ref": "main"}, "mergeable": true
            }));
        }
        if req.url.contains("/branches/") {
            return MockReply::ok(json!({"commit": {"sha": B1}})).with_header("ETag", "\"tip-etag-1\"");
        }
        if req.url.contains("/compare/") {
            return MockReply::ok(json!({"status": "identical", "behind_by": 0}));
        }
        MockReply::status(404, json!({}))
    });
    let base = tempfile::tempdir().unwrap();
    let store_dir = base.path().join("state/daily-driver/rmb");
    let agent = Agent { role: Role::Main, lineage: "c".repeat(64) };
    let store = Store::new(&store_dir, &agent).unwrap();
    let run = Run::parse(RUN_KEY).unwrap();
    store
        .execute(
            &run,
            Scope::Currency,
            Command::Register {
                authority: Authority::Observe,
                plan: Plan { next: Step::WaitCi, due: 999_999_999_999 },
            },
            10,
        )
        .unwrap();

    let client = Client::new(gh.access(), &store_dir, std::time::Duration::from_secs(2));
    let native = CountingNative::new(None, None);
    let req = ExamineRequest {
        subjects: vec![
            SubjectQuery::IssueStatus(IssueStatusQuery { repository: REPO.into(), number: 9, revision: None }),
            SubjectQuery::BranchCurrency(BranchCurrencyQuery { repository: REPO.into(), number: 4, revision: None }),
        ],
    };
    let results = examine(&client, &req, &native, 30).unwrap();
    assert!(results.iter().all(SubjectEvidence::is_complete), "{results:?}");

    // Conditional revalidation uses the saved ETag on a later Considerance read.
    let again = examine(&client, &req, &native, 31).unwrap();
    assert!(again[1].is_complete());
    assert!(gh.requests().iter().any(|r| r.if_none_match.as_deref() == Some("\"tip-etag-1\"")));

    let cache_dir = store_dir.join("github-cache");
    assert!(cache_dir.is_dir(), "cache lives in own github-cache subdirectory");
    assert!(dir_is_private(&cache_dir));
    assert!(dir_is_private(&store_dir));
    let mut saw_store_db = false;
    for entry in fs::read_dir(&store_dir).unwrap().flatten() {
        let meta = fs::metadata(entry.path()).unwrap();
        if meta.is_file() && entry.path().extension().is_some_and(|e| e == "sqlite") {
            saw_store_db = true;
            assert_eq!(meta.permissions().mode() & 0o077, 0, "store db owner-only");
            assert!(entry.path().parent() != Some(cache_dir.as_path()));
        }
    }
    assert!(saw_store_db);
    for entry in fs::read_dir(&cache_dir).unwrap().flatten() {
        let meta = fs::metadata(entry.path()).unwrap();
        if meta.is_file() {
            assert_eq!(meta.permissions().mode() & 0o077, 0, "cache file owner-only");
            let bytes = fs::read(entry.path()).unwrap();
            assert!(!contains_subslice(&bytes, "DISTINCTIVE_COMMENT_BODY_XYZ"));
            assert!(!contains_subslice(&bytes, "DISTINCTIVE_DESCRIPTION_XYZ"));
        }
    }

    // Delete cache: obligation survives and next read fetches fresh data.
    fs::remove_dir_all(&cache_dir).unwrap();
    let inspected = store.execute(&run, Scope::Currency, Command::Inspect {}, 40).unwrap();
    assert_eq!(inspected.record.revision, 1);
    let before = gh.count_containing("/branches/");
    let after = examine(&client, &req, &native, 50).unwrap();
    assert!(after[1].is_complete());
    assert!(gh.count_containing("/branches/") > before);
}

#[test]
fn selects_only_needed_variants_and_keeps_subjects_independent() {
    let gh = MockGitHub::new(|_, req| {
        if req.url.contains("branchA") {
            return MockReply::status(401, json!({"message": "denied"}));
        }
        if req.url.contains("/issues/9/comments") {
            return MockReply::ok(json!([]));
        }
        if req.url.ends_with("/issues/9") {
            return MockReply::ok(json!({"number": 9, "state": "open", "state_reason": null, "body": "ok", "labels": []}));
        }
        MockReply::status(404, json!({}))
    });
    let client = gh.client();
    let native = CountingNative::new(Some(json!({"running": []})), None);
    let mixed = ExamineRequest {
        subjects: vec![
            SubjectQuery::PrStatus(PrStatusQuery { repository: REPO.into(), branch: "branchA".into(), revision: Some(1) }),
            SubjectQuery::IssueStatus(IssueStatusQuery { repository: REPO.into(), number: 9, revision: Some(2) }),
        ],
    };
    let out = examine(&client, &mixed, &native, 1).unwrap();
    assert_eq!(out.len(), 2);
    assert_eq!(out[0].outcome, EvidenceOutcome::FailedRead);
    assert_eq!(out[0].variant, Variant::PrStatus);
    assert!(out[1].is_complete());
    assert_eq!(out[1].variant, Variant::IssueStatus);
    assert_eq!(native.total_calls(), 0, "issue/pr status never touch native source");

    gh.clear_log();
    let only_worker = examine(&client, &ExamineRequest { subjects: vec![SubjectQuery::WorkerStatus(WorkerStatusQuery { jobs: vec!["j".into()], revision: None })] }, &native, 2).unwrap();
    assert_eq!(gh.requests().len(), 0, "worker-only query contacts zero GitHub endpoints");
    assert_eq!(native.calls(), (1, 0), "worker-only query reads jobs and never services");
    assert_eq!(only_worker[0].outcome, EvidenceOutcome::InsufficientEvidence); // j absent from empty running -> unknown
}
