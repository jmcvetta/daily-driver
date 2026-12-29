use rmb::obligations::*;
use std::{
    fs,
    os::unix::fs::{PermissionsExt, symlink},
    sync::Barrier,
    thread,
};
use tempfile::tempdir;
use uuid::Uuid;

const KEY: &str = "pr:GitHub.Example/Team/Repo#7:run:af31fa13-b172-4296-b327-006147783936";
const ID: Uuid = Uuid::from_u128(17);
const REQUEST: Uuid = Uuid::from_u128(18);

fn owner() -> Agent {
    Agent {
        role: Role::Main,
        lineage: "a".repeat(64),
    }
}
fn register() -> Command {
    Command::Register {
        authority: Authority::Observe,
        plan: Plan {
            next: Step::WaitCi,
            due: 100,
        },
    }
}
fn currency() -> Command {
    Command::Register {
        authority: Authority::CleanBranchUpdate,
        plan: Plan {
            next: Step::Examine,
            due: 200,
        },
    }
}
fn examined(blockers: Option<Vec<u64>>) -> Event {
    Event::Examined {
        blockers,
        attention: None,
        completion: None,
    }
}

#[test]
fn two_writers_cannot_both_change_one_revision() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let agent = owner();
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    store.execute(&run, Scope::Ci, register(), 1).unwrap();
    let barrier = Barrier::new(2);
    let change = |due| {
        barrier.wait();
        let command = Command::Change {
            revision: 1,
            plan: Plan {
                next: Step::WaitReview,
                due,
            },
        };
        match store.execute(&run, Scope::Ci, command, 2) {
            Ok(result) => Some(result.record.plan.due),
            Err(Error::Stale) => None,
            other => panic!("unexpected result: {other:?}"),
        }
    };
    let winners = thread::scope(|scope| {
        let writer = scope.spawn(|| change(201));
        [change(202), writer.join().unwrap()]
    });
    let winner = winners[0].xor(winners[1]).unwrap();
    let saved = store
        .execute(&run, Scope::Ci, Command::Inspect {}, 3)
        .unwrap();
    assert_eq!((saved.record.revision, saved.record.plan.due), (2, winner));
}

#[test]
fn registration_and_restart_preserve_effects_and_spent_budget() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let agent = owner();
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let scope = Scope::Currency;
    store.execute(&run, scope, currency(), 1).unwrap();
    store
        .execute(
            &run,
            scope,
            Command::Hold {
                revision: 1,
                scope: Scope::Landing,
            },
            2,
        )
        .unwrap();
    for revision in (2..17).step_by(3) {
        let now = revision * 60_000;
        store.record(&run, scope, revision, Event::Examined {
            attention: Some(Attention::Conflict), blockers: None, completion: None,
        }, now).unwrap();
        store
            .record(&run, scope, revision + 1, Event::BeginDelivery(ID), now)
            .unwrap();
        store
            .record(
                &run,
                scope,
                revision + 2,
                Event::DeliveryResult(ID, DeliveryState::Rejected),
                now,
            )
            .unwrap();
    }
    store.record(&run, scope, 17, Event::BeginUpdate(REQUEST), 1_000_000).unwrap();
    let reopened = Store::new(&path, &agent).unwrap();
    let normalized = Run::parse(&KEY.to_lowercase()).unwrap();
    let saved = reopened.execute(&normalized, scope, register(), 6).unwrap();
    assert_eq!(saved.record.revision, 18);
    assert_eq!(saved.unresolved, Some(REQUEST));
    assert!(saved.record.holds.contains(&Scope::Landing));
    assert_eq!(saved.record.plan.due, 200);
    assert_eq!(saved.record.delivery.unwrap().remaining, 0);
    assert!(matches!(
        reopened.record(&run, scope, 18, Event::BeginDelivery(ID), 1_000_001),
        Err(Error::Fenced)
    ));
    assert!(matches!(
        reopened.record(&run, scope, 18, Event::BeginUpdate(ID), 1_000_001),
        Err(Error::Fenced)
    ));
    let db = rusqlite::Connection::open(path.join(format!("main-{}.sqlite", agent.lineage))).unwrap();
    assert_eq!(
        db.query_row("SELECT COUNT(*) FROM obligations", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        1
    );
}

#[test]
fn two_lineages_racing_for_one_pr_cannot_both_admit() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let agents = [owner(), Agent { role: Role::Sub, lineage: "b".repeat(64) }];
    let run = Run::parse(KEY).unwrap();
    for agent in &agents {
        Store::new(&path, agent).unwrap()
            .execute(&run, Scope::Currency, currency(), 1).unwrap();
    }
    let barrier = Barrier::new(2);
    thread::scope(|s| {
        let writers = agents.each_ref().map(|agent| s.spawn(|| {
            let store = Store::new(&path, agent).unwrap();
            barrier.wait();
            match store.record(&run, Scope::Currency, 1, Event::BeginUpdate(REQUEST), 2) {
                Ok(result) => { assert_eq!(result.unresolved, Some(REQUEST)); true }
                Err(Error::Fenced) => false,
                Err(error) => panic!("{error:?}"),
            }
        }));
        let admitted = writers.map(|w| w.join().unwrap());
        assert_ne!(admitted[0], admitted[1]);
    });
}

#[test]
fn stop_fences_all_responsibilities_but_not_another_run() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let agent = owner();
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let ci = Scope::Ci;
    let scope = Scope::Currency;
    store.execute(&run, ci, register(), 1).unwrap();
    store.execute(&run, scope, currency(), 1).unwrap();
    store
        .record(&run, scope, 1, Event::BeginDelivery(ID), 2)
        .unwrap();
    store
        .record(&run, scope, 2, Event::BeginUpdate(REQUEST), 3)
        .unwrap();
    store
        .execute(&run, ci, Command::Stop { revision: 1 }, 4)
        .unwrap();
    let store = Store::new(&path, &agent).unwrap();
    assert!(matches!(
        store.record(&run, ci, 2, Event::BeginDelivery(ID), 5),
        Err(Error::Ended)
    ));
    assert!(matches!(
        store.execute(&run, Scope::Review, register(), 5),
        Err(Error::Ended)
    ));
    assert!(matches!(
        store.record(
            &run,
            scope,
            3,
            Event::UpdateResult(REQUEST, Outcome::Verified),
            5
        ),
        Err(Error::Stale)
    ));
    assert!(matches!(
        store.record(
            &run,
            scope,
            4,
            Event::DeliveryResult(ID, DeliveryState::Admitted),
            5
        ),
        Err(Error::Ended)
    ));
    assert!(matches!(
        store.execute(&run, scope, Command::Release { revision: 4, scope }, 5),
        Err(Error::Ended)
    ));
    let saved = store.execute(&run, scope, currency(), 5).unwrap();
    assert!(saved.stopped);
    assert_eq!(saved.unresolved, Some(REQUEST));
    assert_eq!(saved.record.delivery.unwrap().state, DeliveryState::Running);
    let resolved = store
        .record(
            &run,
            scope,
            4,
            Event::UpdateResult(REQUEST, Outcome::Verified),
            6,
        )
        .unwrap();
    assert!(resolved.stopped && resolved.unresolved.is_none());
    let other = Run::parse(&KEY.replace("3936", "3937")).unwrap();
    assert!(!store.execute(&other, ci, register(), 7).unwrap().stopped);
}

#[test]
fn release_needs_fresh_facts_and_discharge_needs_completion() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let agent = owner();
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let scope = Scope::Currency;
    store.execute(&run, scope, currency(), 1).unwrap();
    store
        .execute(&run, scope, Command::Hold { revision: 1, scope }, 2)
        .unwrap();
    assert!(matches!(
        store.record(&run, scope, 2, Event::BeginUpdate(ID), 3),
        Err(Error::Fenced)
    ));
    for event in [examined(Some(vec![])), Event::Failed(Failure::Timeout)] {
        assert!(matches!(
            store.record(&run, scope, 2, event, 3),
            Err(Error::Fenced)
        ));
    }
    let held = store.execute(&run, scope, Command::Inspect {}, 3).unwrap();
    assert_eq!(held.coverage, "held");
    assert!(held.record.last_success.is_none() && held.record.failure.is_none());
    store
        .execute(&run, scope, Command::Release { revision: 2, scope }, 4)
        .unwrap();
    store
        .record(&run, scope, 3, Event::Failed(Failure::Timeout), 5)
        .unwrap();
    assert!(matches!(
        store.record(&run, scope, 4, Event::BeginUpdate(ID), 6),
        Err(Error::Fenced)
    ));
    store.record(&run, scope, 4, examined(None), 7).unwrap();
    store
        .record(&run, scope, 5, Event::BeginUpdate(ID), 8)
        .unwrap();
    let discharge = |revision| Command::Discharge {
        revision,
        reason: Completion::Merged,
    };
    assert!(matches!(
        store.execute(&run, scope, discharge(6), 9),
        Err(Error::Fenced)
    ));
    store
        .record(
            &run,
            scope,
            6,
            Event::Examined {
                blockers: None,
                attention: None,
                completion: Some(Completion::Merged),
            },
            10,
        )
        .unwrap();
    assert_eq!(
        store
            .execute(&run, scope, discharge(7), 11)
            .unwrap()
            .coverage,
        "discharged"
    );
    assert_eq!(
        store.execute(&run, scope, currency(), 12).unwrap().coverage,
        "discharged"
    );
}

#[test]
fn inspection_uses_only_existing_local_facts_and_time() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("state");
    let agent = owner();
    let store = Store::new(&path, &agent).unwrap();
    let run = Run::parse(KEY).unwrap();
    let scope = Scope::Ci;
    let inspect = |now| store.execute(&run, scope, Command::Inspect {}, now);
    assert!(matches!(inspect(0), Err(Error::Missing)));
    assert!(!path.exists());
    store.execute(&run, scope, register(), 1).unwrap();
    store
        .record(&run, scope, 1, examined(Some(vec![])), 2)
        .unwrap();
    let db = path.join(format!("main-{}.sqlite", agent.lineage));
    let before = fs::read(&db).unwrap();
    let healthy = inspect(50).unwrap();
    assert_eq!(healthy.coverage, "current");
    assert_eq!(healthy.record.blockers, Some(vec![]));
    let late = inspect(100).unwrap();
    assert_eq!(late.coverage, "overdue");
    assert_eq!(late.record.plan.due, 100);
    assert_eq!(before, fs::read(&db).unwrap());
    store
        .record(&run, scope, 2, Event::Failed(Failure::Incomplete), 101)
        .unwrap();
    let failed = inspect(102).unwrap();
    assert_eq!(failed.coverage, "failed");
    assert_eq!(failed.record.last_success, Some(2));
    assert_eq!(failed.record.blockers, None);
    store
        .execute(
            &run,
            scope,
            Command::Hold {
                revision: 3,
                scope: Scope::Landing,
            },
            103,
        )
        .unwrap();
    store
        .record(
            &run,
            scope,
            4,
            Event::Examined {
                blockers: None,
                attention: Some(Attention::CiFailure),
                completion: None,
            },
            104,
        )
        .unwrap();
    store
        .record(&run, scope, 5, Event::BeginDelivery(ID), 105)
        .unwrap();
    store
        .record(
            &run,
            scope,
            6,
            Event::DeliveryResult(ID, DeliveryState::Admitted),
            106,
        )
        .unwrap();
    store
        .record(
            &run,
            scope,
            7,
            Event::DeliveryResult(ID, DeliveryState::Interrupted),
            107,
        )
        .unwrap();
    let before = fs::read(&db).unwrap();
    let saved = inspect(108).unwrap().record;
    assert_eq!(saved.delivery.unwrap().state, DeliveryState::Interrupted);
    assert!(matches!(saved.attention, Some(Attention::CiFailure)));
    assert!(saved.action_at.is_none() && saved.discharged.is_none());
    assert_eq!(before, fs::read(db).unwrap());
}

#[test]
fn protocol_rejects_asserted_identity_and_untrusted_evidence_before_storage() {
    use serde_json::json;
    use std::{
        io::Write,
        process::{Command as Process, Stdio},
    };
    let dir = tempdir().unwrap();
    let invoke = |version, request| {
        let mut child = Process::new(env!("CARGO_BIN_EXE_rmb"))
            .env_clear()
            .env("XDG_STATE_HOME", dir.path())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let input = json!({"version":version, "agent":owner(), "key":KEY, "request":request});
        child
            .stdin
            .take()
            .unwrap()
            .write_all(input.to_string().as_bytes())
            .unwrap();
        let output = child.wait_with_output().unwrap();
        assert!(output.status.success());
        serde_json::from_slice::<serde_json::Value>(&output.stdout).unwrap()
    };
    let mut request = json!({"responsibility":"ci","command":{
        "op":"register","authority":"observe","plan":{"next":"wait-ci","due":100}
    }});
    let invalid = json!({"version":1,"error":"Invalid obligation request"});
    assert_eq!(invoke(2, request.clone()), invalid);
    request["agent"] = json!(owner());
    assert_eq!(invoke(1, request.clone()), invalid);
    request.as_object_mut().unwrap().remove("agent");
    request["command"]["completion"] = json!("merged");
    assert_eq!(invoke(1, request), invalid);
    assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 0);
}

#[test]
fn unclassified_io_guidance_does_not_claim_storage_failure() {
    let error = Error::File(std::io::Error::other("private sentinel"));
    let guidance = error.guidance().unwrap();
    assert!(guidance.contains("I/O operation"));
    assert!(!guidance.contains("storage"));
    assert!(!guidance.contains("private sentinel"));
}

#[test]
fn registration_diagnostics_are_private_and_retryable() {
    use serde_json::json;
    use std::{io::Write, process::{Command as Process, Stdio}};

    let dir = tempdir().unwrap();
    let root = dir.path().join("daily-driver/rmb");
    fs::create_dir_all(&root).unwrap();
    fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();
    let db = root.join(format!("main-{}.sqlite", owner().lineage));
    fs::write(&db, "").unwrap();
    fs::set_permissions(&db, fs::Permissions::from_mode(0o644)).unwrap();
    let request = json!({"responsibility":"ci","command":{
        "op":"register","authority":"observe","plan":{"next":"wait-ci","due":100}
    }});
    let invoke = |key: &str, request: &serde_json::Value| {
        let mut child = Process::new(env!("CARGO_BIN_EXE_rmb"))
            .env_clear().env("XDG_STATE_HOME", dir.path())
            .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        let input = json!({"version":1,"agent":owner(),"key":key,"request":request});
        child.stdin.take().unwrap().write_all(input.to_string().as_bytes()).unwrap();
        let output = child.wait_with_output().unwrap();
        assert!(output.status.success());
        serde_json::from_slice::<serde_json::Value>(&output.stdout).unwrap()
    };
    let refused = invoke(KEY, &request);
    assert_eq!(refused["error"], "Private obligation storage unavailable");
    assert!(refused["guidance"].as_str().unwrap().contains("database file check was denied"));
    assert!(refused.get("inspection").is_none());
    let diagnostic = refused.to_string();
    assert!(!diagnostic.contains(dir.path().to_str().unwrap()));
    assert!(!diagnostic.contains(&owner().lineage));
    assert!(!diagnostic.contains(KEY));

    fs::set_permissions(&db, fs::Permissions::from_mode(0o600)).unwrap();
    let registered = invoke(KEY, &request);
    assert!(registered.get("inspection").is_some(), "{registered}");
    let sidecar = db.with_extension("sqlite-wal");
    fs::write(&sidecar, "").unwrap();
    fs::set_permissions(&sidecar, fs::Permissions::from_mode(0o600)).unwrap();
    let storage_fence = invoke(KEY, &request);
    assert_eq!(storage_fence["error"], "Control, authority or evidence prevents this transition");
    assert!(storage_fence["guidance"].as_str().unwrap().contains("database sidecar"));
    assert!(storage_fence.get("inspection").is_none());
    assert!(!storage_fence.to_string().contains(dir.path().to_str().unwrap()));
    fs::remove_file(sidecar).unwrap();
    let other = KEY.replace("af31fa13-b172-4296-b327-006147783936", "bf31fa13-b172-4296-b327-006147783936");
    let fenced = invoke(&other, &request);
    assert_eq!(fenced["error"], "Control, authority or evidence prevents this transition");
    assert!(fenced["guidance"].as_str().unwrap().contains("controls, authority and required evidence"));
    assert!(fenced.get("inspection").is_none());
    assert!(!fenced.to_string().contains(&owner().lineage));
    let again = invoke(KEY, &request);
    assert_eq!(registered["inspection"]["record"]["revision"], again["inspection"]["record"]["revision"]);
}

#[test]
fn private_database_rejects_unsafe_paths_and_sidecars() {
    let dir = tempdir().unwrap();
    let agent = owner();
    let run = Run::parse(KEY).unwrap();
    let root = dir.path().join("state");
    let store = Store::new(&root, &agent).unwrap();
    store.execute(&run, Scope::Ci, register(), 1).unwrap();
    let db = root.join(format!("main-{}.sqlite", agent.lineage));
    let mode = |path| fs::metadata(path).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode(&root), 0o700);
    assert_eq!(mode(&db), 0o600);
    let connection = rusqlite::Connection::open(&db).unwrap();
    connection
        .execute_batch("BEGIN IMMEDIATE; DELETE FROM obligations;")
        .unwrap();
    let journal = db.with_extension("sqlite-journal");
    assert_eq!(mode(&journal), 0o600);
    connection.execute_batch("ROLLBACK").unwrap();
    symlink(&db, &journal).unwrap();
    assert!(matches!(
        store.execute(&run, Scope::Ci, Command::Inspect {}, 2),
        Err(Error::File(_))
    ));
    fs::create_dir(dir.path().join(".git")).unwrap();
    for path in [
        dir.path().join("state2"),
        dir.path().join("plugins/cache/state"),
    ] {
        let unsafe_store = Store::new(&path, &agent).unwrap();
        assert!(matches!(
            unsafe_store.execute(&run, Scope::Ci, register(), 3),
            Err(Error::File(_))
        ));
        assert!(!path.exists());
    }
}
