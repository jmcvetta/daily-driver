use rmb::obligations::{Agent, Authority, Command, Error, Plan, Role, Run, Scope, Step, Store, owner::Binding};
use tempfile::tempdir;

const KEY: &str = "pr:github.com/owner/repo#42:run:af31fa13-b172-4296-b327-006147783936";

fn agent(letter: char) -> Agent {
    Agent { role: Role::Main, lineage: letter.to_string().repeat(64) }
}

fn currency() -> Command {
    Command::Register {
        authority: Authority::CleanBranchUpdate,
        plan: Plan { next: Step::Examine, due: 200 },
    }
}

fn binding(issue: u64, root: &str, branch: &str) -> Binding {
    Binding { issue: Some(issue), worktree: Some(root.into()), branch: Some(branch.into()) }
}

#[test]
fn binding_is_immutable_and_inspection_is_read_only() {
    let dir = tempdir().unwrap();
    let owner = agent('a');
    let path = dir.path().join("state");
    let store = Store::new(&path, &owner).unwrap();
    let run = Run::parse(KEY).unwrap();
    store.execute(&run, Scope::Currency, currency(), 1).unwrap();
    let bound = binding(1574, "/workspace/task", "issue-1574");
    store.owner_bind(KEY, &bound).unwrap();
    store.owner_bind(KEY, &bound).unwrap();
    assert!(matches!(store.owner_bind(KEY, &binding(1575, "/workspace/task", "issue-1574")), Err(Error::Fenced)));
    let before = store.execute(&run, Scope::Currency, Command::Inspect {}, 2).unwrap();
    let inspected = store.owner_pr_inspect("github.com/owner/repo/42").unwrap().unwrap();
    assert_eq!(inspected.issue, 1574);
    assert_eq!(inspected.key, KEY);
    assert_eq!(inspected.revision, before.record.revision);
    assert!(!inspected.stopped);
    assert_eq!(inspected.authority, Authority::CleanBranchUpdate);
    assert!(store.owner_issue_inspect(1574).unwrap());
    assert!(!store.owner_issue_inspect(1575).unwrap());
}

#[test]
fn issue_stop_is_lineage_scoped_and_fences_every_responsibility() {
    let dir = tempdir().unwrap();
    let first = agent('a');
    let other = agent('b');
    let path = dir.path().join("state");
    let store = Store::new(&path, &first).unwrap();
    let other_store = Store::new(&path, &other).unwrap();
    let run = Run::parse(KEY).unwrap();
    store.execute(&run, Scope::Currency, currency(), 1).unwrap();
    store.execute(&run, Scope::Ci, Command::Register {
        authority: Authority::Observe,
        plan: Plan { next: Step::WaitCi, due: 200 },
    }, 1).unwrap();
    other_store.execute(&run, Scope::Currency, currency(), 1).unwrap();
    other_store.owner_bind(KEY, &binding(1574, "/workspace/other", "other-branch")).unwrap();
    store.owner_bind(KEY, &binding(1574, "/workspace/task", "issue-1574")).unwrap();

    assert_eq!(store.owner_issue_stop(1574).unwrap().stopped, vec![KEY.to_owned()]);
    assert!(!store.owner_issue_inspect(1574).unwrap());
    assert!(other_store.owner_issue_inspect(1574).unwrap());
    let currency = store.execute(&run, Scope::Currency, Command::Inspect {}, 2).unwrap();
    let ci = store.execute(&run, Scope::Ci, Command::Inspect {}, 2).unwrap();
    assert!(currency.stopped && ci.stopped);
    assert_eq!(currency.record.revision, 2);
    assert_eq!(ci.record.revision, 2);
    let re_registered = store.execute(&run, Scope::Ci, Command::Register {
        authority: Authority::Observe,
        plan: Plan { next: Step::WaitCi, due: 300 },
    }, 3).unwrap();
    assert!(re_registered.stopped);
}

#[test]
fn inspect_fails_closed_for_unbound_or_ambiguous_currency_runs() {
    let dir = tempdir().unwrap();
    let owner = agent('a');
    let path = dir.path().join("state");
    let store = Store::new(&path, &owner).unwrap();
    let run = Run::parse(KEY).unwrap();
    store.execute(&run, Scope::Currency, currency(), 1).unwrap();
    assert!(matches!(store.owner_pr_inspect("github.com/owner/repo/42"), Err(Error::Fenced)));
    assert!(matches!(store.owner_bind(KEY, &binding(1574, "relative", "issue-1574")), Err(Error::Invalid)));
}
#[test]
fn unknown_publisher_outcome_remains_fenced() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let owner = agent('a');
    let store = Store::new(&path, &owner).unwrap();
    let run = Run::parse(KEY).unwrap();
    store.execute(&run, Scope::Currency, currency(), 1).unwrap();
    store.owner_bind(KEY, &binding(1574, "/workspace/task", "issue-1574")).unwrap();

    let token = store.owner_conflict_acquire("github.com/owner/repo/42", 1, "af31fa13b1724296b327006147783939").unwrap();
    store.owner_conflict_release("github.com/owner/repo/42", token, rmb::obligations::owner::ConflictOutcome::Unknown).unwrap();
    assert_eq!(store.owner_conflict_inspect("github.com/owner/repo/42").unwrap().as_deref(), Some("unknown"));
    assert!(matches!(store.owner_conflict_acquire("github.com/owner/repo/42", 1, "af31fa13b1724296b327006147783939"), Err(Error::Fenced)));
    assert_eq!(store.owner_conflict_inspect("github.com/other/repo/42").unwrap(), None);
}
