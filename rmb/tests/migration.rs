use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs, io::Write, os::unix::fs::PermissionsExt, path::Path, process::{Command,Stdio}};

const ID: &str = "github.com/example/project/19";
const KEY: &str = "pr:github.com/example/project#19";
const REG: &str = "655a08b2-c7f9-4190-a018-4e61139d5532";

fn call(home: &Path, mut operation: Value) -> Value {
    let mut child = Command::new(env!("CARGO_BIN_EXE_rmb"))
        .env_clear().env("HOME",home).env("XDG_STATE_HOME",home)
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    operation["version"] = json!(1);
    if operation.get("agent").is_none() { operation["agent"] = agent(); }
    child.stdin.take().unwrap().write_all(operation.to_string().as_bytes()).unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    serde_json::from_slice(&out.stdout).unwrap()
}

fn agent() -> Value { json!({"role":"main","lineage":"a".repeat(64)}) }

fn source(home: &Path) -> Value {
    json!({"key":KEY,"session":"native-id","native_id":"Main","owner":agent(),"common":home,"supervisor":null,
        "journal":[{"schema":1,"sessionId":"native-id","registrationId":REG,"revision":4,
        "lifecycle":"active","key":KEY,"deadline":41,"delaySeconds":120,"pending":false,
        "lastDeliveryTime":null,"lastDeliveryError":null,
        "state":{"workflow":"pr","host":"github.com","repository":"example/project","number":19,
        "ownerIssue":33,"holds":[],"workers":[],"services":[],"observations":[],"nextAction":"read", "authorityRefs":[]}}]})
}

fn stopped_source(home: &Path) -> Value {
    let mut s = source(home);
    s["journal"][0]["lifecycle"] = json!("stopped");
    s["journal"][0]["stopCause"] = json!("control");
    let worktree = home.join("task-worktree");
    s["journal"][0]["state"]["worktree"] = json!(worktree);
    s["journal"][0]["state"]["services"] = json!(["worker-a"]);
    let dir = home.join("daily-driver-pr-currency");
    fs::create_dir(&dir).unwrap();
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
    let digest: String = Sha256::digest(ID.as_bytes()).iter().map(|b|format!("{b:02x}")).collect();
    let path = dir.join(format!("pending-{digest}.json"));
    fs::write(&path, json!({"version":1,"identity":ID,"pending_head":"c".repeat(40)}).to_string()).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    s
}

fn migrate(home: &Path, source: &Value, phase: Value) -> Value {
    call(home,json!({"migration":{"source":source,"phase":phase}}))
}

fn inspect(home:&Path,scope:&str)->Value {
    call(home,json!({"key":format!("{KEY}:run:{REG}"),"request":{"responsibility":scope,"command":{"op":"inspect"}}}))
}

fn activate(home:&Path,s:&Value,receipt:&Value)->Value {
    migrate(home,s,json!({"activate":{"receipt":receipt,"legacy":"retired","services":"drained","turn":"ended","queue":"empty","lease":"exclusive"}}))
}

#[test]
fn stopped_journal_and_lost_expected_head_survive_upgrade() {
    let tmp=tempfile::tempdir().unwrap(); let home=tmp.path();
    let mut s=source(home);
    s["journal"][0]["lifecycle"]=json!("stopped");
    let dir=home.join("daily-driver-pr-currency"); fs::create_dir(&dir).unwrap();
    fs::set_permissions(&dir,fs::Permissions::from_mode(0o700)).unwrap();
    let digest:String=Sha256::digest(ID.as_bytes()).iter().map(|b|format!("{b:02x}")).collect();
    let path=dir.join(format!("pending-{digest}.json"));
    let data=json!({"version":1,"identity":ID,"pending_head":"b".repeat(40)}).to_string();
    fs::write(&path,&data).unwrap(); fs::set_permissions(&path,fs::Permissions::from_mode(0o600)).unwrap();
    let before=migrate(home,&s,json!("inspect"));
    assert_eq!(before["migration"]["expected_head"],"b".repeat(40),"{before}");
    assert!(!home.join("daily-driver").exists());
    let staged=migrate(home,&s,json!("prepare"));
    let receipt=&staged["migration"]["receipt"];
    let result=activate(home,&s,receipt);
    assert_eq!(result["migration"]["status"],"imported","{result}");
    let after=inspect(home,"currency");
    assert_eq!(after["inspection"]["stopped"],true);
    assert!(after["inspection"]["unresolved"].is_string());
    assert_eq!(activate(home,&s,receipt),result);
    assert_eq!(fs::read_to_string(path).unwrap(),data);
    let mut offline = source(home);
    offline["journal"] = json!([]);
    offline["key"] = json!(format!("{KEY}:run:{REG}"));
    offline["common"] = json!(home.join("unavailable"));
    let saved = migrate(home, &offline, json!("reserved"));
    assert_eq!(saved["migration"]["status"], "imported");
    assert_eq!(saved["migration"]["expected_head"], "b".repeat(40));
}

fn prepare(home:&Path,s:&Value)->Value{
    let first=migrate(home,s,json!("prepare"));
    assert_eq!(first["migration"]["status"],"prepared","{first}");
    first["migration"]["receipt"].clone()
}

#[test]
fn sidecar_fence_reports_storage_recovery_without_private_values() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path();
    let s = source(home);
    prepare(home, &s);
    let db = home.join("daily-driver/rmb").join(format!("main-{}.sqlite", "a".repeat(64)));
    let sidecar = db.with_extension("sqlite-wal");
    fs::write(&sidecar, "").unwrap();
    fs::set_permissions(&sidecar, fs::Permissions::from_mode(0o600)).unwrap();
    let mut reserved = s.clone();
    reserved["key"] = json!(format!("{KEY}:run:{REG}"));
    let result = migrate(home, &reserved, json!("reserved"));
    assert_eq!(result["migration"]["status"], "blocked");
    let recovery = result["migration"]["recovery"].as_str().unwrap();
    assert!(recovery.contains("database sidecar"));
    assert!(!recovery.contains(home.to_str().unwrap()));
    assert!(!recovery.contains(&"a".repeat(64)));
    fs::remove_file(sidecar).unwrap();
    assert_eq!(migrate(home, &reserved, json!("reserved"))["migration"]["status"], "prepared");
}

#[test]
fn restart_after_reservation_or_lost_commit_reply_does_not_replay(){
    let tmp=tempfile::tempdir().unwrap();let home=tmp.path();
    let mut s=source(home);
    s["journal"][0]["state"]["holds"]=json!(["landing"]);
    let token=prepare(home,&s);
    assert_eq!(prepare(home,&s),token);
    assert_eq!(migrate(home,&s,json!("inspect"))["migration"]["status"],"prepared");
    assert!(inspect(home,"landing")["error"].is_string());
    let bad=migrate(home,&s,json!({"activate":{"receipt":token,"legacy":"retired","services":"drained","turn":"silent","queue":"empty","lease":"exclusive"}}));
    assert_eq!(bad["migration"]["status"],"blocked");
    let denied=call(home,json!({"agent":{"role":"sub","lineage":"a".repeat(64)},"migration":{"source":s,"phase":"inspect"}}));
    assert_eq!(denied["migration"]["status"],"blocked");
    let mut changed=s.clone();
    changed["journal"][0]["revision"]=json!(5);
    assert_eq!(activate(home,&changed,&token)["migration"]["status"],"blocked");
    let fresh=migrate(home,&changed,json!({"refresh":{"receipt":token}}));
    let receipt=&fresh["migration"]["receipt"];
    assert_eq!(activate(home,&changed,receipt)["migration"]["status"],"imported");
    assert_eq!(inspect(home,"ci")["inspection"]["record"]["plan"]["due"],41);
    assert_eq!(inspect(home,"review")["inspection"]["record"]["plan"]["due"],41);
    let currency=inspect(home,"currency");
    assert_eq!(currency["inspection"]["record"]["authority"],"observe");
    assert_eq!(currency["inspection"]["record"]["plan"]["due"],41);
    assert_eq!(currency["inspection"]["record"]["revision"],5);
    assert_eq!(inspect(home,"landing")["inspection"]["coverage"],"held");
    let stop=call(home,json!({"key":format!("{KEY}:run:{REG}"),"request":{"responsibility":"currency","command":{"op":"stop","revision":5}}}));
    assert_eq!(stop["inspection"]["stopped"],true);
    activate(home,&changed,receipt);
    assert_eq!(inspect(home,"currency")["inspection"]["stopped"],true);
}

#[test]
fn simultaneous_reservation_serializes_different_lineages() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path();
    let barrier = std::sync::Barrier::new(2);
    let claim = |name: &str| {
        let mut s = source(home);
        s["owner"]["lineage"] = json!(name.repeat(64));
        barrier.wait();
        call(home, json!({"agent":s["owner"],"migration":{"source":s,"phase":"prepare"}}))
    };
    let results = std::thread::scope(|scope| {
        let worker = scope.spawn(|| claim("b"));
        [claim("a"), worker.join().unwrap()]
    });
    assert_eq!(results.iter().filter(|r| r["migration"]["status"] == "prepared").count(), 1, "{results:?}");
}

#[test]
fn active_lost_response_cannot_be_replaced_by_a_fresh_registration() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path();
    let s = source(home);
    let dir = home.join("daily-driver-pr-currency");
    fs::create_dir(&dir).unwrap();
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
    let digest: String = Sha256::digest(ID.as_bytes()).iter().map(|b| format!("{b:02x}")).collect();
    let path = dir.join(format!("pending-{digest}.json"));
    fs::write(&path, json!({"version":1,"identity":ID,"pending_head":"c".repeat(40)}).to_string()).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    let token = prepare(home, &s);
    let attempted = activate(home, &s, &token);
    assert_eq!(attempted["migration"]["status"], "prepared");
    assert!(attempted["migration"]["recovery"].as_str().unwrap().contains("never resubmit"));
    let registration = call(home, json!({"key":format!("{KEY}:run:{REG}"),"request":{"responsibility":"currency",
        "command":{"op":"register","authority":"clean-branch-update","plan":{"due":1,"next":"examine"}}}}));
    assert!(registration["error"].is_string());
    assert_eq!(call(home,json!({"triggers":[{"resume":true}]}))["tickets"],json!([]));
}

#[test]
fn conflicting_native_owners_cannot_both_activate(){
    let tmp=tempfile::tempdir().unwrap();let home=tmp.path();
    let mut s=source(home);
    let token=prepare(home,&s);
    s["owner"]["lineage"]=json!("b".repeat(64));
    let other=call(home,json!({"agent":s["owner"],"migration":{"source":s,"phase":"prepare"}}));
    assert_eq!(other["migration"]["status"],"blocked");
    let other=call(home,json!({"agent":s["owner"],"key":format!("{KEY}:run:{REG}"),"request":{"responsibility":"currency","command":{"op":"register","authority":"clean-branch-update","plan":{"due":1,"next":"examine"}}}}));
    assert!(other["error"].is_string());
    assert_eq!(activate(home,&source(home),&token)["migration"]["status"],"imported");
}

#[test]
fn incomplete_records_and_unsettled_turns_publish_nothing(){
    let tmp=tempfile::tempdir().unwrap();let home=tmp.path();
    let mut s=source(home);
    s["journal"][0]["state"]["holds"]=json!(["private instruction"]);
    let reply=migrate(home,&s,json!("prepare"));
    assert_eq!(reply["migration"]["status"],"blocked");
    assert!(!reply.to_string().contains("private instruction"));
    let mut s=source(home);
    s["journal"][0]["pending"]=json!(true);
    let token=prepare(home,&s);
    let response=activate(home,&s,&token);
    assert!(response["migration"]["recovery"].is_string());
    assert!(inspect(home,"currency")["error"].is_string());
    let resume=call(home,json!({"triggers":[{"resume":true}]}));
    assert_eq!(resume["tickets"],json!([]),"{resume}");
    assert!(resume["deadline"].is_null());
}

#[test]
fn managed_drain_and_attempts_are_not_reset_by_restart(){
    let tmp=tempfile::tempdir().unwrap();let home=tmp.path();
    let mut s=source(home);
    let path=home.join("legacy.sqlite");
    fs::set_permissions(home,fs::Permissions::from_mode(0o700)).unwrap();
    let db=rusqlite::Connection::open(&path).unwrap();
    fs::set_permissions(&path,fs::Permissions::from_mode(0o600)).unwrap();
    db.execute_batch(r#"PRAGMA user_version=2;
        CREATE TABLE records(identity,context,stopped,held,next_due,lease_owner,mode);
        INSERT INTO records VALUES('github.com/example/project/19','{"session":"native-id"}',NULL,NULL,1,NULL,'shadow');
        CREATE TABLE authorities(identity,state,epoch,update_head,control_drain,legacy_attempts,legacy_running,legacy_active,legacy_delivery);
        INSERT INTO authorities VALUES('github.com/example/project/19','active',1,NULL,'pending',0,0,NULL,NULL);
        CREATE TABLE activations(session);
        CREATE TABLE owners(session,agent);
        INSERT INTO owners VALUES('native-id','{"kind":"main","id":"Main"}');
        CREATE TABLE handoff_effects(identity,state);
        CREATE TABLE obligations(identity,session,revision,state);
        INSERT INTO obligations VALUES('github.com/example/project/19','native-id',8,'waiting');
        CREATE TABLE deliveries(identity,session,generation,status,attempts,held,running);
        INSERT INTO deliveries VALUES('github.com/example/project/19','native-id',2,'pending',5,NULL,NULL);
    "#).unwrap();
    s["supervisor"]=json!(path);
    let mut impostor=s.clone();
    impostor["native_id"]=json!("another-agent");
    assert_eq!(migrate(home,&impostor,json!("prepare"))["migration"]["status"],"blocked");
    let token=prepare(home,&s);
    let result=activate(home,&s,&token);
    assert_eq!(result["migration"]["managed"]["attempts"],5);
    assert_eq!(result["migration"]["status"],"prepared");
    assert!(inspect(home,"review")["error"].is_string());
    db.execute_batch("UPDATE authorities SET control_drain='complete'; UPDATE deliveries SET status='received'").unwrap();
    assert_eq!(activate(home,&s,&token)["migration"]["status"],"blocked");
    let fresh=migrate(home,&s,json!({"refresh":{"receipt":token}}));
    let result=activate(home,&s,&fresh["migration"]["receipt"]);
    assert_eq!(result["migration"]["managed"]["attempts"],5);
    assert_eq!(result["migration"]["status"],"prepared");
    assert_eq!(call(home,json!({"triggers":[{"resume":true}]}))["tickets"],json!([]));
}

#[test]
fn shadow_observation_is_not_authority(){
    let tmp=tempfile::tempdir().unwrap();let home=tmp.path();
    let mut s=source(home);
    let path=home.join("shadow.sqlite");
    fs::set_permissions(home,fs::Permissions::from_mode(0o700)).unwrap();
    let db=rusqlite::Connection::open(&path).unwrap();
    fs::set_permissions(&path,fs::Permissions::from_mode(0o600)).unwrap();
    db.execute_batch(r#"PRAGMA user_version=1;
        CREATE TABLE records(identity,context,stopped,held,next_due,lease_owner,mode);
        INSERT INTO records VALUES('github.com/example/project/19','{"session":"native-id"}',NULL,NULL,1,NULL,'shadow');"#).unwrap();
    s["supervisor"]=json!(path);
    s["journal"]=json!([]);
    s["key"]=json!(format!("{KEY}:run:{REG}"));
    assert_eq!(migrate(home,&s,json!("prepare"))["migration"]["status"],"blocked");
    let mut s=source(home);
    s["supervisor"]=json!(path);
    let token=prepare(home,&s);
    let response=activate(home,&s,&token);
    assert_eq!(response["migration"]["status"],"imported");
    assert_eq!(inspect(home,"currency")["inspection"]["record"]["authority"],"observe");
}

#[test]
fn managed_v1_is_not_a_shadow_ledger() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path();
    fs::set_permissions(home, fs::Permissions::from_mode(0o700)).unwrap();
    let path = home.join("old-managed.sqlite");
    let db = rusqlite::Connection::open(&path).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    db.execute_batch(r#"PRAGMA user_version=1;
        CREATE TABLE records(identity,context,stopped,held,next_due,lease_owner,mode);
        INSERT INTO records VALUES('github.com/example/project/19','{"session":"native-id"}',NULL,NULL,1,NULL,'shadow');
        CREATE TABLE authorities(identity,state,update_head);
        INSERT INTO authorities VALUES('github.com/example/project/19','active','bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb');"#).unwrap();
    let mut s = source(home);
    s["supervisor"] = json!(path);
    let result = migrate(home, &s, json!("prepare"));
    assert_eq!(result["migration"]["status"], "blocked");
    assert!(result["migration"]["recovery"].as_str().unwrap().contains("offline upgrade"));
    assert!(!home.join("daily-driver").exists());
    assert_eq!(db.query_row("PRAGMA user_version", [], |r| r.get::<_, i32>(0)).unwrap(), 1);
}

#[test]
fn cleared_pending_does_not_replenish_a_prior_wake() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path();
    let mut s = source(home);
    s["journal"][0]["lastDeliveryTime"] = json!(37);
    let receipt = prepare(home, &s);
    let result = activate(home, &s, &receipt);
    assert_eq!(result["migration"]["status"], "prepared");
    assert!(result["migration"]["recovery"].as_str().unwrap().contains("attempt budget"));
    assert_eq!(prepare(home, &s), receipt);
    let mut changed = s.clone();
    changed["journal"][0]["revision"] = json!(5);
    changed["journal"][0]["lastDeliveryTime"] = Value::Null;
    let stale = migrate(home, &changed, json!({"refresh":{"receipt":receipt}}));
    assert_eq!(stale["migration"]["status"], "blocked");
    assert_eq!(call(home, json!({"triggers":[{"resume":true}]}))["tickets"], json!([]));
    assert!(inspect(home, "review")["error"].is_string());
}

#[test]
fn child_and_explicit_run_survive_upgrade(){
    let tmp=tempfile::tempdir().unwrap(); let home=tmp.path();
    let mut s=source(home);
    let key="embark:github.com/example/project#19:run:de253040-9134-48e5-b157-cf13cf4b03e3";
    s["key"]=json!(key);
    s["journal"][0]["key"]=json!(key);
    s["journal"][0]["state"]["workflow"]=json!("embark");
    s["journal"][0]["state"]["workers"]=json!([{"issue":20,"jobId":"child-20"}]);
    let receipt=prepare(home,&s);
    assert_eq!(activate(home,&s,&receipt)["migration"]["status"],"imported");
    let child=call(home,json!({"key":key.replace("#19","#20"),"request":{"responsibility":"child","command":{"op":"inspect"}}}));
    assert_eq!(child["inspection"]["record"]["worker_job"],"child-20");
    assert_eq!(child["inspection"]["record"]["epic"],19);
}
#[test]
fn stopped_import_requires_control_stop_empty_queue_and_confirmed_terminal_services() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path();
    let s = stopped_source(home);
    let receipt = prepare(home, &s);
    let worktree = home.join("task-worktree");
    let services = json!([{"name":"worker-a","cwd":worktree,"owner":"native-id","state":"stopped"}]);
    let imported = migrate(home, &s, json!({"import-stopped":{"receipt":receipt,"services":services,"queue":"empty"}}));
    assert_eq!(imported["migration"]["status"], "stopped", "{imported}");
    assert_eq!(imported["migration"]["expected_head"], "c".repeat(40));
    let currency = inspect(home, "currency");
    assert_eq!(currency["inspection"]["stopped"], true);
    assert_eq!(currency["inspection"]["record"]["ministration"]["outcome"], "unknown");

    for (queue, state) in [("unknown", "stopped"), ("empty", "running")] {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path();
        let s = stopped_source(home);
        let receipt = prepare(home, &s);
        let worktree = home.join("task-worktree");
        let services = json!([{"name":"worker-a","cwd":worktree,"owner":"native-id","state":state}]);
        let rejected = migrate(home, &s, json!({"import-stopped":{"receipt":receipt,"services":services,"queue":queue}}));
        assert_ne!(rejected["migration"]["status"], "stopped", "{rejected}");
    }
}
