use rmb::obligations::{
    Agent, Authority, Command, Error, Event, Plan, Role, Run, Scope, Step, Store,
    owner::{Binding, ConflictOutcome, LegacyServiceEvidence, Registration},
};
use tempfile::tempdir;
use uuid::Uuid;

const KEY: &str = "pr:github.com/owner/repo#42:run:af31fa13-b172-4296-b327-006147783936";
const OTHER: &str = "pr:github.com/owner/repo#43:run:af31fa13-b172-4296-b327-006147783937";
const ID: &str = "github.com/owner/repo/42";
const PREVIEW: &str = "af31fa13b1724296b327006147783939";

fn plan() -> Plan { Plan { next: Step::Examine, due: 200 } }
fn owner() -> Agent { Agent { role: Role::Main, lineage: "a".repeat(64) } }
fn binding() -> Binding {
    Binding { issue: Some(1574), worktree: Some("/workspace/task".into()), branch: Some("issue-1574".into()) }
}
fn service(name: &str, state: Option<&str>, repos: Vec<Option<&str>>) -> LegacyServiceEvidence {
    LegacyServiceEvidence { name: name.into(), state: state.map(str::to_owned),
        repositories: repos.into_iter().map(|repo| repo.map(str::to_owned)).collect() }
}
fn register<'a>(store: &'a Store<'_>, run: &'a Run, scope: Scope, authority: Authority,
    services: Vec<LegacyServiceEvidence>, all: bool) -> Result<rmb::obligations::Inspection<'a>, Error> {
    store.owner_register(run, &binding(), Registration { responsibility: scope, authority, plan: plan(), now: 1,
        pr_coverage: all, workflows: Vec::new(), legacy_common: None, legacy_services: Some(services), generation: Some(0) })
}

#[test]
fn legacy_actor_evidence_blocks_only_the_matching_pr_and_unknown_identity() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let matching = || vec![service("keep-current-42", Some("running"), vec![Some("github.com/owner/repo")])];
    assert!(matches!(register(&store, &run, Scope::Ci, Authority::Observe, matching(), false), Err(Error::Busy)));
    let unknown = vec![service("ci-42-abc", Some("running"), vec![None])];
    assert!(matches!(register(&store, &run, Scope::Ci, Authority::Observe, unknown, false), Err(Error::Fenced)));
    let unrelated = vec![service("keep-current-42", Some("running"), vec![Some("github.com/other/repo")]),
        service("keep-current-142", Some("running"), vec![None])];
    assert!(register(&store, &run, Scope::Ci, Authority::Observe, unrelated, false).is_ok());
    let other = Run::parse(OTHER).unwrap();
    assert!(register(&store, &other, Scope::Ci, Authority::Observe, matching(), false).is_ok());
}

#[test]
fn ci_only_registration_retains_workflows_and_owner_without_currency() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let first = store.owner_register(&run, &binding(), Registration { responsibility: Scope::Ci, authority: Authority::Observe,
        plan: plan(), now: 1, pr_coverage: false, workflows: vec!["required".into()], legacy_common: None, legacy_services: Some(vec![]), generation: Some(0) }).unwrap();
    assert_eq!(first.record.required_workflows, vec!["required"]);
    assert!(store.owner_issue_inspect(1574).unwrap());
    let found = store.owner_pr_find(ID).unwrap().unwrap();
    assert_eq!(found.key, KEY);
    assert_eq!(found.authority, None);
    let currency = register(&store, &run, Scope::Currency, Authority::Observe, vec![], false).unwrap();
    assert_eq!(currency.record.authority, Authority::Observe);
    assert!(matches!(register(&store, &run, Scope::Currency, Authority::CleanBranchUpdate, vec![], true), Err(Error::Fenced)));
    assert_eq!(store.execute(&run, Scope::Ci, Command::Inspect {}, 2).unwrap().record.required_workflows, vec!["required"]);
}

#[test]
fn conflict_admission_excludes_updates_and_unknown_survives_restart() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let initial = register(&store, &run, Scope::Currency, Authority::CleanBranchUpdate, vec![], true).unwrap();
    let token = store.owner_conflict_acquire(ID, initial.record.revision, PREVIEW).unwrap();
    let attempt = Uuid::parse_str("af31fa13-b172-4296-b327-006147783938").unwrap();
    assert!(store.record(&run, Scope::Currency, initial.record.revision, Event::BeginUpdate(attempt), 2).is_err());
    store.owner_conflict_check(ID, token).unwrap();
    store.owner_conflict_check(ID, token).unwrap();
    store.owner_conflict_release(ID, token, ConflictOutcome::Unknown).unwrap();
    let reopened = Store::new(&path, &agent).unwrap();
    assert_eq!(reopened.owner_conflict_inspect(ID).unwrap().as_deref(), Some("unknown"));
    assert!(reopened.owner_conflict_acquire(ID, initial.record.revision, PREVIEW).is_err());
    let registration = Uuid::parse_str("af31fa13-b172-4296-b327-006147783936").unwrap();
    assert!(reopened.owner_conflict_reconcile(ID, "af31fa13b1724296b327006147783940", registration).is_err());
    assert!(reopened.owner_conflict_reconcile(ID, PREVIEW, Uuid::nil()).is_err());
    reopened.owner_conflict_reconcile(ID, PREVIEW, registration).unwrap();
    reopened.owner_conflict_reconcile(ID, PREVIEW, registration).unwrap();
    let other = Run::parse(OTHER).unwrap();
    assert!(register(&reopened, &other, Scope::Currency, Authority::CleanBranchUpdate, vec![], true).is_ok());
}

#[test]
fn denied_callback_releases_an_admitted_reservation_without_a_write() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let initial = register(&store, &run, Scope::Currency, Authority::CleanBranchUpdate, vec![], true).unwrap();
    let token = store.owner_conflict_acquire(ID, initial.record.revision, PREVIEW).unwrap();
    store.owner_conflict_check(ID, token).unwrap();
    store.owner_conflict_release(ID, token, ConflictOutcome::NoWrite).unwrap();
    assert!(store.owner_conflict_acquire(ID, initial.record.revision, PREVIEW).is_ok());
}

#[test]
fn update_admission_requires_the_bound_source_branch() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let initial = register(&store, &run, Scope::Currency, Authority::CleanBranchUpdate, vec![], true).unwrap();
    let evidence = |source: &str| serde_json::from_value(serde_json::json!({
        "state": "open", "draft": true, "head": "a".repeat(40), "source": source, "base": "master",
        "currency": {"base_ref":"master", "base_tip":"b".repeat(40), "head_sha":"a".repeat(40),
            "includes_base":false, "merge_conflict":false, "behind_by":1},
        "ci": null, "ci_digest": null, "feedback": null, "unresolved_threads": null, "matter": null
    })).unwrap();
    let mismatch = store.record(&run, Scope::Currency, initial.record.revision,
        Event::PullRequest(Box::new(evidence("other-branch")), None), 2).unwrap();
    let request = Uuid::parse_str("af31fa13-b172-4296-b327-006147783938").unwrap();
    assert!(matches!(store.record(&run, Scope::Currency, mismatch.record.revision, Event::BeginUpdate(request), 3), Err(Error::Fenced)));
    let matched = store.record(&run, Scope::Currency, mismatch.record.revision,
        Event::PullRequest(Box::new(evidence("issue-1574")), None), 4).unwrap();
    assert!(store.record(&run, Scope::Currency, matched.record.revision, Event::BeginUpdate(request), 5).is_ok());
}

#[test]
fn standalone_registration_admits_updates_without_a_task_binding() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let standalone = Binding { issue: None, worktree: None, branch: None };
    let initial = store.owner_register(&run, &standalone, Registration {
        responsibility: Scope::Currency, authority: Authority::CleanBranchUpdate, plan: plan(), now: 1,
        pr_coverage: false, workflows: vec![], legacy_common: None, legacy_services: Some(vec![]), generation: None,
    }).unwrap();
    let found = store.owner_pr_find(ID).unwrap().unwrap();
    assert_eq!(found.key, KEY);
    assert_eq!(found.issue, None);
    assert_eq!(found.worktree, None);
    assert_eq!(found.branch, None);
    assert!(!found.stopped);
    assert_eq!(found.authority, Some(Authority::CleanBranchUpdate));
    let evidence = serde_json::from_value(serde_json::json!({
        "state": "open", "draft": false, "head": "a".repeat(40), "source": "feature", "base": "master",
        "currency": {"base_ref":"master", "base_tip":"b".repeat(40), "head_sha":"a".repeat(40),
            "includes_base":false, "merge_conflict":false, "behind_by":1},
        "ci": null, "ci_digest": null, "feedback": null, "unresolved_threads": null, "matter": null
    })).unwrap();
    let examined = store.record(&run, Scope::Currency, initial.record.revision,
        Event::PullRequest(Box::new(evidence), None), 2).unwrap();
    let request = Uuid::parse_str("af31fa13-b172-4296-b327-006147783938").unwrap();
    assert!(store.record(&run, Scope::Currency, examined.record.revision, Event::BeginUpdate(request), 3).is_ok());
}

#[test]
fn issue_inspection_includes_a_bound_epic() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse("embark:github.com/owner/repo#1574:run:af31fa13-b172-4296-b327-006147783936").unwrap();
    let epic_binding = Binding { issue: Some(1574), worktree: None, branch: None };
    let registration = Registration { responsibility: Scope::Epic, authority: Authority::Observe, plan: plan(), now: 1,
        pr_coverage: false, workflows: vec![], legacy_common: None, legacy_services: None, generation: Some(0) };
    store.owner_register(&run, &epic_binding, registration).unwrap();
    assert!(store.owner_issue_inspect(1574).unwrap());
    store.owner_issue_stop(1574).unwrap();
    assert!(!store.owner_issue_inspect(1574).unwrap());
}

#[test]
fn issue_stop_fences_a_registration_that_started_before_cancellation() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    assert_eq!(store.owner_issue_generation(1574).unwrap(), 0);
    assert!(store.owner_issue_stop(1574).unwrap().stopped.is_empty());
    assert_eq!(store.owner_issue_generation(1574).unwrap(), 1);
    assert!(matches!(register(&store, &run, Scope::Ci, Authority::Observe, vec![], false), Err(Error::Fenced)));
    let fresh = Registration { responsibility: Scope::Ci, authority: Authority::Observe, plan: plan(), now: 1,
        pr_coverage: false, workflows: vec![], legacy_common: None, legacy_services: Some(vec![]), generation: Some(1) };
    assert!(store.owner_register(&run, &binding(), fresh).is_ok());
}

#[test]
fn stop_fences_admission_and_repeated_stop_keeps_revision_stable() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let path = dir.path().join("state");
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let initial = register(&store, &run, Scope::Currency, Authority::CleanBranchUpdate, vec![], true).unwrap();
    let token = store.owner_conflict_acquire(ID, initial.record.revision, PREVIEW).unwrap();
    assert!(store.owner_issue_stop(1574).unwrap().unresolved);
    assert!(store.owner_conflict_check(ID, token).is_err());
    store.owner_conflict_release(ID, token, ConflictOutcome::NoWrite).unwrap();
    let first = store.execute(&run, Scope::Currency, Command::Inspect {}, 2).unwrap();
    assert!(!store.owner_issue_stop(1574).unwrap().unresolved);
    let second = store.execute(&run, Scope::Currency, Command::Inspect {}, 3).unwrap();
    assert_eq!(first.record.revision, second.record.revision);
    assert!(second.stopped);
}
