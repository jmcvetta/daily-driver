use rmb::obligations::{
    Agent, Authority, Command, DeliveryState, Event, Plan, Role, Run, Scope, Step, Store,
    intonation::{Native, Ticket}, schedule::Trigger,
};
use serde_json::{Value, json};
use std::{io::Write, path::Path, process::{Command as ProcessCommand, Stdio}};
use tempfile::tempdir;
use uuid::Uuid;

const UUID_A: &str = "1200ac18-9317-40ec-8912-3cf7d9164fa4";
const UUID_B: &str = "eea526f2-beec-4149-82db-2a73a9741308";
const UUID_C: &str = "af31fa13-b172-4296-b327-006147783936";
const EPIC_CONFLICT: &str = "Epic run key already used or another active epic run covers this subject; find, adopt, or stop it first";

fn agent(letter: char) -> Value {
    json!({"role": "main", "lineage": letter.to_string().repeat(64)})
}

fn epic_key(number: u64, uuid: &str) -> String {
    format!("embark:github.com/owner/repo#{number}:run:{uuid}")
}

fn register_command() -> Value {
    json!({"op": "register", "authority": "observe", "plan": {"next": "examine", "due": 1}})
}

fn call(state: &Path, who: Value, body: Value) -> Value {
    let mut envelope = json!({"version": 1, "agent": who});
    for (k, v) in body.as_object().unwrap() { envelope[k] = v.clone(); }
    let mut child = ProcessCommand::new(env!("CARGO_BIN_EXE_rmb"))
        .env_clear()
        .env("XDG_STATE_HOME", state)
        .env("HOME", state)
        .env("RMB_GITHUB_TOKEN", "fixture")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(&serde_json::to_vec(&envelope).unwrap()).unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success(), "rmb exited nonzero: {:?}", out.stderr);
    serde_json::from_slice(&out.stdout).unwrap()
}

fn tool(state: &Path, who: Value, key: &str, scope: &str, command: Value) -> Value {
    call(state, who, json!({"key": key, "request": {"responsibility": scope, "command": command}}))
}

fn owner_register(state: &Path, who: Value, key: &str, issue: u64) -> Value {
    call(state, who, json!({"owner_register": {
        "key": key, "issue": issue, "generation": 0,
        "request": {"responsibility": "epic", "command": register_command()},
    }}))
}

fn find(state: &Path, who: Value, subject_key: &str) -> Value {
    tool(state, who, subject_key, "epic", json!({"op": "find"}))
}

fn adopt(state: &Path, who: Value, key: &str, revision: u64) -> Value {
    tool(state, who, key, "epic", json!({"op": "adopt", "revision": revision}))
}

fn make_agent(letter: char) -> Agent {
    Agent { role: Role::Main, lineage: letter.to_string().repeat(64) }
}

#[test]
fn replacement_session_discovers_inspects_and_stops_prior_epic_run_by_tool() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let key = epic_key(1068, UUID_A);
    let reg = owner_register(state, agent('a'), &key, 1068);
    assert!(reg["error"].is_null(), "{reg}");
    assert_eq!(reg["inspection"]["record"]["revision"], json!(1));

    // Session B is a fresh lineage that never saw session A's UUID.
    let listed = find(state, agent('b'), "embark:github.com/owner/repo#1068");
    assert!(listed["error"].is_null(), "{listed}");
    assert_eq!(listed["refresh"], json!(false));
    assert_eq!(listed["epic_runs"].as_array().unwrap().len(), 1);
    let item = &listed["epic_runs"][0];
    assert_eq!(item["key"], json!(key));
    assert_eq!(item["revision"], json!(1));
    assert_eq!(item["stopped"], json!(false));
    assert_eq!(item["discharged"], json!(false));
    assert_eq!(item["current_lineage"], json!(false));
    assert_eq!(item["lineage"], json!("a".repeat(64)));

    let listed_full = find(state, agent('b'), &key);
    assert_eq!(listed_full["epic_runs"].as_array().unwrap().len(), 1);

    let inspected = tool(state, agent('b'), &key, "epic", json!({"op": "inspect"}));
    assert!(inspected["error"].is_null(), "{inspected}");
    assert_eq!(inspected["inspection"]["stopped"], json!(false));
    assert_eq!(inspected["inspection"]["record"]["revision"], json!(1));

    let stale = tool(state, agent('b'), &key, "epic", json!({"op": "stop", "revision": 99}));
    assert_eq!(stale["error"], json!("Stale obligation revision"));
    let stopped = tool(state, agent('b'), &key, "epic",
        json!({"op": "stop", "revision": inspected["inspection"]["record"]["revision"]}));
    assert!(stopped["error"].is_null(), "{stopped}");
    assert_eq!(stopped["inspection"]["stopped"], json!(true));
    assert_eq!(stopped["inspection"]["record"]["revision"], json!(2));
    assert_eq!(stopped["refresh"], json!(false));

    // Original session A sees the stop and cannot revive the run.
    let after_a = tool(state, agent('a'), &key, "epic", json!({"op": "inspect"}));
    assert_eq!(after_a["inspection"]["stopped"], json!(true));
    let reregister_a = tool(state, agent('a'), &key, "epic", register_command());
    assert!(reregister_a["error"].is_null(), "{reregister_a}");
    assert_eq!(reregister_a["inspection"]["stopped"], json!(true));
    assert_eq!(reregister_a["inspection"]["record"]["revision"], json!(2));

    // Subject lookup cannot mistake a historical stop for active coverage.
    let active = find(state, agent('b'), "embark:github.com/owner/repo#1068");
    assert_eq!(active["epic_runs"], json!([]));
    let after_stop = find(state, agent('b'), &key);
    assert_eq!(after_stop["epic_runs"][0]["stopped"], json!(true));
    assert_eq!(after_stop["epic_runs"][0]["revision"], json!(2));
    let repeat = owner_register(state, agent('b'), &key, 1068);
    assert_eq!(repeat["error"], json!(EPIC_CONFLICT));
    let new_key = epic_key(1068, UUID_B);
    let second = owner_register(state, agent('b'), &new_key, 1068);
    assert!(second["error"].is_null(), "{second}");
}

#[test]
fn second_active_epic_run_registration_is_refused_across_lineages_and_subjects_are_isolated() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let key_a = epic_key(1068, UUID_A);
    assert!(owner_register(state, agent('a'), &key_a, 1068)["error"].is_null());

    let again = owner_register(state, agent('a'), &key_a, 1068);
    assert!(again["error"].is_null(), "{again}");
    assert_eq!(again["inspection"]["record"]["revision"], json!(1));

    let key_b = epic_key(1068, UUID_B);
    let owned_conflict = owner_register(state, agent('b'), &key_b, 1068);
    assert_eq!(owned_conflict["error"], json!(EPIC_CONFLICT));
    let raw_conflict = tool(state, agent('b'), &key_b, "epic", register_command());
    assert_eq!(raw_conflict["error"], owned_conflict["error"]);

    // Rejected registration wrote no row into session B's database (or index).
    let listed = find(state, agent('b'), "embark:github.com/owner/repo#1068");
    assert_eq!(listed["epic_runs"].as_array().unwrap().len(), 1);
    assert_eq!(listed["epic_runs"][0]["key"], json!(key_a));

    // Same run key in a different lineage while active elsewhere is also refused on owned registration.
    let split_conflict = owner_register(state, agent('b'), &key_a, 1068);
    assert_eq!(split_conflict["error"], owned_conflict["error"]);

    // Different epic number and different repository remain independent.
    let other_epic = epic_key(1069, UUID_B);
    assert!(owner_register(state, agent('b'), &other_epic, 1069)["error"].is_null());
    let other_repo = format!("embark:github.com/owner/other#1068:run:{UUID_A}");
    assert!(owner_register(state, agent('a'), &other_repo, 1068)["error"].is_null());
    assert!(tool(state, agent('b'), &other_repo, "epic", json!({"op": "stop", "revision": 1}))["error"].is_null());
    let first = tool(state, agent('a'), &key_a, "epic", json!({"op": "inspect"}));
    assert_eq!(first["inspection"]["stopped"], json!(false));
    assert!(adopt(state, agent('c'), &key_a, 1)["error"].is_null());

    // Discharge also frees the subject for a later authorized run.
    let key_c = epic_key(1070, UUID_C);
    assert!(owner_register(state, agent('a'), &key_c, 1070)["error"].is_null());
    let disc = tool(state, agent('a'), &key_c, "epic", json!({"op": "discharge", "revision": 1, "reason": "terminated"}));
    assert!(disc["error"].is_null(), "{disc}");
    let replacement = epic_key(1070, "526127c4-99cf-4145-b01d-624938410e58");
    assert!(owner_register(state, agent('b'), &replacement, 1070)["error"].is_null());
}

#[test]
fn pre_index_legacy_store_is_found_routed_and_backfilled_for_conflict_checks() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let rmb_dir = state.join("daily-driver/rmb");
    let key = epic_key(1068, UUID_A);
    let run = Run::parse(&key).unwrap();
    {
        let a = make_agent('a');
        let store_a = Store::new(&rmb_dir, &a).unwrap();
        store_a.execute(&run, Scope::Epic, Command::Register {
            authority: Authority::Observe, plan: Plan { next: Step::Examine, due: 10_000 },
        }, 100).unwrap();
    }
    // Simulate a 0.109 updates.sqlite that predates the epic index tables.
    {
        let conn = rusqlite::Connection::open(rmb_dir.join("updates.sqlite")).unwrap();
        conn.execute_batch("DROP TABLE epic_runs; DROP TABLE epic_index_meta;").unwrap();
    }

    // Read-only find and cross-lineage inspect work before any index write happens.
    let listed = find(state, agent('b'), "embark:github.com/owner/repo#1068");
    assert_eq!(listed["epic_runs"].as_array().unwrap().len(), 1, "{listed}");
    assert_eq!(listed["epic_runs"][0]["key"], json!(key));
    let inspected = tool(state, agent('b'), &key, "epic", json!({"op": "inspect"}));
    assert!(inspected["error"].is_null(), "{inspected}");
    assert_eq!(inspected["inspection"]["record"]["plan"]["due"], json!(10_000));

    // First post-upgrade write backfills the index, catching a second UUID against the legacy run.
    let key_b = epic_key(1068, UUID_B);
    let conflict = owner_register(state, agent('b'), &key_b, 1068);
    assert_eq!(conflict["error"], json!(EPIC_CONFLICT));
}

#[test]
fn duplicate_legacy_owners_are_not_collapsed_during_index_backfill() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let key = epic_key(1068, UUID_A);
    assert!(owner_register(state, agent('a'), &key, 1068)["error"].is_null());
    let rmb_dir = state.join("daily-driver/rmb");
    let a_path = rmb_dir.join(format!("main-{}.sqlite", "a".repeat(64)));
    let b_path = rmb_dir.join(format!("main-{}.sqlite", "b".repeat(64)));
    std::fs::copy(a_path, b_path).unwrap();
    rusqlite::Connection::open(rmb_dir.join("updates.sqlite")).unwrap()
        .execute_batch("DROP TABLE epic_runs; DROP TABLE epic_index_meta;").unwrap();

    let candidates = find(state, agent('c'), "embark:github.com/owner/repo#1068");
    assert_eq!(candidates["epic_runs"].as_array().unwrap().len(), 2);
    let refused = tool(state, agent('c'), &key, "epic", json!({"op": "stop", "revision": 1}));
    assert_eq!(refused["error"], json!("Control, authority or evidence prevents this transition"));
    let stopped_a = tool(state, agent('a'), &key, "epic", json!({"op": "stop", "revision": 1}));
    assert_eq!(stopped_a["inspection"]["stopped"], json!(true));

    let new_key = epic_key(1068, UUID_B);
    assert_eq!(owner_register(state, agent('c'), &new_key, 1068)["error"], json!(EPIC_CONFLICT));
    let remaining = find(state, agent('c'), "embark:github.com/owner/repo#1068");
    assert_eq!(remaining["epic_runs"].as_array().unwrap().len(), 1);
    assert_eq!(remaining["epic_runs"][0]["lineage"], json!("b".repeat(64)));

    let stopped_b = tool(state, agent('b'), &key, "epic", json!({"op": "stop", "revision": 1}));
    assert_eq!(stopped_b["inspection"]["stopped"], json!(true));
    let next = owner_register(state, agent('c'), &new_key, 1068);
    assert!(next["error"].is_null(), "{next}");
}

#[test]
fn subject_lookup_finds_active_run_after_a_long_terminal_history() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let key = epic_key(1068, UUID_A);
    assert!(owner_register(state, agent('a'), &key, 1068)["error"].is_null());
    let db_path = state.join("daily-driver/rmb").join(format!("main-{}.sqlite", "a".repeat(64)));
    let mut db = rusqlite::Connection::open(db_path).unwrap();
    let tx = db.transaction().unwrap();
    let active = serde_json::to_string(&Run::parse(&key).unwrap()).unwrap();
    for i in 1..=65 {
        let historic = Run::parse(&epic_key(1068, &Uuid::from_u128(i).to_string())).unwrap();
        tx.execute("INSERT INTO obligations SELECT ?1,responsibility,json_set(record,'$.discharged','terminated')
            FROM obligations WHERE run=?2", [&serde_json::to_string(&historic).unwrap(), &active]).unwrap();
    }
    tx.commit().unwrap();

    let active = find(state, agent('b'), "embark:github.com/owner/repo#1068");
    assert_eq!(active["epic_runs"].as_array().unwrap().len(), 1, "{active}");
    assert_eq!(active["epic_runs"][0]["key"], json!(key));
    let exact = find(state, agent('b'), &epic_key(1068, &Uuid::from_u128(65).to_string()));
    assert_eq!(exact["epic_runs"][0]["discharged"], json!(true));
}

#[test]
fn adopt_transfers_epic_and_children_atomically_and_fences_source_lineage() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let rmb_dir = state.join("daily-driver/rmb");
    let key = epic_key(1068, UUID_A);
    assert!(owner_register(state, agent('a'), &key, 1068)["error"].is_null());

    let epic_run = Run::parse(&key).unwrap();
    {
        let a = make_agent('a');
        let store_a = Store::new(&rmb_dir, &a).unwrap();
        store_a.ensure_epic_children(&epic_run, &[201, 202], 100).unwrap();
        let mut inspected_children = Vec::new();
        for number in [201, 202] {
            let child = epic_run.for_subject(number);
            let rev = store_a.execute(&child, Scope::Child, Command::Inspect {}, 100).unwrap().record.revision;
            inspected_children.push((child, rev));
        }
        let (first_child, first_rev) = &inspected_children[0];
        store_a.execute(first_child, Scope::Child, Command::Assign {
            revision: *first_rev, job_id: "job-a-worker-1".into(),
        }, 100).unwrap();
        let (second_child, second_rev) = &inspected_children[1];
        store_a.execute(second_child, Scope::Child, Command::Hold {
            revision: *second_rev, scope: Scope::Child,
        }, 100).unwrap();
    }

    // Session B can inspect a child key from session A before adopting.
    let child_key = |n: u64| format!("embark:github.com/owner/repo#{n}:run:{UUID_A}");
    let child_from_b = tool(state, agent('b'), &child_key(201), "child", json!({"op": "inspect"}));
    assert!(child_from_b["error"].is_null(), "{child_from_b}");
    assert_eq!(child_from_b["inspection"]["record"]["worker_job"], json!("job-a-worker-1"));
    let assign = tool(state, agent('b'), &child_key(201), "child",
        json!({"op": "assign", "revision": child_from_b["inspection"]["record"]["revision"], "job_id": "different-job"}));
    assert_eq!(assign["error"], json!("Control, authority or evidence prevents this transition"));

    // Source store mid-Considerance (holding flock) refuses adoption without blocking.
    {
        let a_path = rmb_dir.join(format!("main-{}.sqlite", "a".repeat(64)));
        let held = std::fs::File::open(&a_path).unwrap();
        held.lock().unwrap();
        assert_eq!(adopt(state, agent('b'), &key, 1)["error"], json!("Another delivery turn is still active"));
    }

    // The right UUID with another subject cannot move the group.
    let wrong_subject = adopt(state, agent('b'), &epic_key(1099, UUID_A), 1);
    assert_eq!(wrong_subject["error"], json!("Obligation not found for this agent"));

    // Wrong revision refuses adoption without moving anything.
    let stale = adopt(state, agent('b'), &key, 99);
    assert_eq!(stale["error"], json!("Stale obligation revision"));
    assert_eq!(find(state, agent('b'), "embark:github.com/owner/repo#1068")["epic_runs"][0]["current_lineage"], json!(false));

    let adopted = adopt(state, agent('b'), &key, 1);
    assert!(adopted["error"].is_null(), "{adopted}");
    assert_eq!(adopted["refresh"], json!(true));
    assert_eq!(adopted["inspection"]["agent"]["lineage"], json!("b".repeat(64)));
    assert_eq!(adopted["inspection"]["stopped"], json!(false));
    assert_eq!(adopted["inspection"]["record"]["revision"], json!(2));
    let stale_stop = tool(state, agent('a'), &key, "epic", json!({"op": "stop", "revision": 1}));
    assert_eq!(stale_stop["error"], json!("Stale obligation revision"));

    // find now reports one run in session B's lineage.
    let listed = find(state, agent('b'), "embark:github.com/owner/repo#1068");
    assert_eq!(listed["epic_runs"].as_array().unwrap().len(), 1);
    assert_eq!(listed["epic_runs"][0]["current_lineage"], json!(true));
    assert_eq!(listed["epic_runs"][0]["lineage"], json!("b".repeat(64)));

    // Child bindings and holds survive the transfer; session B controls them locally.
    let child_inspect = tool(state, agent('b'), &child_key(201), "child", json!({"op": "inspect"}));
    assert_eq!(child_inspect["inspection"]["record"]["worker_job"], json!("job-a-worker-1"));
    assert_eq!(child_inspect["inspection"]["agent"]["lineage"], json!("b".repeat(64)));
    let held_child = tool(state, agent('b'), &child_key(202), "child", json!({"op": "inspect"}));
    assert!(held_child["inspection"]["record"]["holds"].as_array().unwrap().contains(&json!("child")));

    // Session B's Considerance selection includes the adopted rows; session A has none left.
    {
        let b = make_agent('b');
        let store_b = Store::new(&rmb_dir, &b).unwrap();
        let due = store_b.select(&Trigger::default(), 200_000).unwrap();
        assert!(due.iter().any(|d| d.scope == Scope::Epic), "adopted epic is selectable in session B");

        let a = make_agent('a');
        let store_a = Store::new(&rmb_dir, &a).unwrap();
        let due_a = store_a.select(&Trigger::default(), 200_000).unwrap();
        assert!(due_a.is_empty(), "source lineage retains no active rows to schedule");
    }
    // Cross-lineage inspect from A now resolves to B's store; A cannot re-register the run locally.
    let old_inspect = tool(state, agent('a'), &key, "epic", json!({"op": "inspect"}));
    assert_eq!(old_inspect["inspection"]["agent"]["lineage"], json!("b".repeat(64)));
    let old_register = owner_register(state, agent('a'), &key, 1068);
    assert_eq!(old_register["error"],
        json!(EPIC_CONFLICT));

    // Adopted active run still blocks a third session from registering a parallel run.
    let third_key = epic_key(1068, UUID_C);
    assert_eq!(owner_register(state, agent('c'), &third_key, 1068)["error"],
        json!(EPIC_CONFLICT));
}

#[test]
fn adopt_refuses_submitted_delivery_until_settled_and_withdraws_unsubmitted_running() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let rmb_dir = state.join("daily-driver/rmb");
    let key = epic_key(1068, UUID_A);
    let run = Run::parse(&key).unwrap();
    let child = run.for_subject(301);
    let a = make_agent('a');
    let store_a = Store::new(&rmb_dir, &a).unwrap();
    store_a.execute(&run, Scope::Epic, Command::Register {
        authority: Authority::Observe, plan: Plan { next: Step::Examine, due: 1 },
    }, 100).unwrap();
    store_a.ensure_epic_children(&run, &[301], 100).unwrap();

    // Begin a Running reservation on a child row, then dispatch it to Queued (submitted).
    let remembrance = Uuid::parse_str(UUID_C).unwrap();
    let after_begin = store_a.record(&child, Scope::Child, 1, Event::BeginDelivery(remembrance), 200).unwrap();
    assert_eq!(after_begin.record.delivery.as_ref().unwrap().state, DeliveryState::Running);
    let ticket = Ticket::new(&after_begin, remembrance);
    let queued = store_a.native(&ticket, Native::Dispatch { pending: false }, 300).unwrap();
    assert!(queued.is_some(), "child dispatch must remain queued");

    // Adoption moves the whole group, so a queued child delivery fences adoption with Busy.
    let epic_rev = store_a.execute(&run, Scope::Epic, Command::Inspect {}, 300).unwrap().record.revision;
    let busy = adopt(state, agent('b'), &key, epic_rev);
    assert_eq!(busy["error"], json!("Another delivery turn is still active"));
    assert_eq!(find(state, agent('b'), "embark:github.com/owner/repo#1068")["epic_runs"][0]["current_lineage"], json!(false));
    assert_eq!(store_a.execute(&child, Scope::Child, Command::Inspect {}, 350).unwrap().record.delivery.as_ref().map(|d| &d.state), Some(&DeliveryState::Queued));

    // After Refused settles Queued -> Rejected, adoption proceeds and preserves the run key.
    store_a.native(&ticket, Native::Refused, 400).unwrap();
    let adopted = adopt(state, agent('b'), &key, epic_rev);
    assert!(adopted["error"].is_null(), "{adopted}");

    // Now a Running unsubmitted reservation on an adopted-back cycle is withdrawn on transfer.
    let adopted_run = Run::parse(&key).unwrap();
    let b = make_agent('b');
    let store_b = Store::new(&rmb_dir, &b).unwrap();
    let rev_b = store_b.execute(&adopted_run, Scope::Epic, Command::Inspect {}, 500).unwrap().record.revision;
    let r2 = Uuid::parse_str(UUID_B).unwrap();
    let begun_b = store_b.record(&adopted_run, Scope::Epic, rev_b, Event::BeginDelivery(r2), 500).unwrap();
    assert_eq!(begun_b.record.delivery.as_ref().unwrap().state, DeliveryState::Running);
    let adopted_c = adopt(state, agent('c'), &key, begun_b.record.revision);
    assert!(adopted_c["error"].is_null(), "{adopted_c}");
    assert_eq!(adopted_c["inspection"]["record"]["delivery"]["state"], json!("rejected"));

    let c = make_agent('c');
    let store_c = Store::new(&rmb_dir, &c).unwrap();
    let rec_c = store_c.execute(&adopted_run, Scope::Epic, Command::Inspect {}, 600).unwrap();
    assert_eq!(rec_c.record.delivery.unwrap().state, DeliveryState::Rejected);
    assert_eq!(rec_c.record.revision, begun_b.record.revision + 1);
}

#[test]
fn adopt_rejects_stopped_source_and_stopped_target_group() {
    let dir = tempdir().unwrap();
    let state = dir.path();
    let key = epic_key(1068, UUID_A);
    assert!(owner_register(state, agent('a'), &key, 1068)["error"].is_null());
    assert!(tool(state, agent('a'), &key, "epic", json!({"op": "stop", "revision": 1}))["error"].is_null());
    assert_eq!(adopt(state, agent('b'), &key, 2)["error"], json!("Obligation stopped or discharged"));
}
