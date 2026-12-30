// Temporary warm-cache measurement marker.
mod live;

use live::Live;
use rmb::examination::{ExamineRequest, NativePayload, examine_request};
use rmb::github::{Access, Client};
use rmb::obligations::{
    Agent, Authority, Command, Error, Run, Scope, Store,
    intonation::{Native, Ticket},
    schedule::Trigger,
};
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    env, io,
    io::Read,
    path::{Path, PathBuf},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

const MAX_OBLIGATION_REQUEST: u64 = 64 * 1024;
const MAX_INPUT: u64 = 512 * 1024;

#[derive(Deserialize)]
struct Envelope {
    version: u8,
    agent: Agent,
    #[serde(flatten)]
    operation: Operation,
}

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Operation {
    Migration { migration: Box<rmb::obligations::migration::Migration> },
    Tool { key: String, request: Request },
    Native { triggers: Vec<Trigger>, #[serde(default)] routed: bool, #[serde(default)] native: Option<NativePayload> },
    Examine { key: String, request: ExamineEnvelope },
    Delivery { ticket: Ticket, observation: Native },
    Context { context: Ticket },
    Display { run: Run, request: uuid::Uuid, revision: u64, display: rmb::obligations::Display },
    Journal { journal: Ticket, observation: Native },
    OwnerBind { owner_bind: OwnerBind },
    OwnerRegister { owner_register: OwnerRegister },
    OwnerConflictAcquire { owner_conflict_acquire: OwnerConflictAcquire },
    OwnerConflictReconcile { owner_conflict_reconcile: OwnerConflictReconcile },
    OwnerConflictCheck { owner_conflict_check: OwnerConflictToken },
    OwnerConflictRelease { owner_conflict_release: OwnerConflictRelease },
    OwnerConflictInspect { owner_conflict_inspect: OwnerPrInspect },
    OwnerIssueStop { owner_issue_stop: OwnerIssueStop },
    OwnerPrInspect { owner_pr_inspect: OwnerPrInspect },
    OwnerPrFind { owner_pr_find: OwnerPrInspect },
    OwnerIssueInspect { owner_issue_inspect: OwnerIssueInspect },
    OwnerIssueGeneration { owner_issue_generation: OwnerIssueInspect },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerIssueInspect {
    issue: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerConflictAcquire {
    identity: String,
    revision: u64,
    preview_id: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerConflictReconcile {
    identity: String,
    preview_id: String,
    registration_id: uuid::Uuid,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerConflictToken {
    identity: String,
    token: uuid::Uuid,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerConflictRelease {
    identity: String,
    token: uuid::Uuid,
    outcome: rmb::obligations::owner::ConflictOutcome,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    responsibility: Scope,
    command: Command,
    #[serde(default)]
    required_workflows: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ExamineEnvelope {
    examine: ExamineRequest,
    #[serde(default)]
    native: Option<NativePayload>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerBind {
    key: String,
    issue: Option<u64>,
    worktree: Option<PathBuf>,
    branch: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerRegister {
    key: String,
    issue: Option<u64>,
    worktree: Option<PathBuf>,
    branch: Option<String>,
    #[serde(default)]
    pr_coverage: bool,
    #[serde(default)]
    legacy_common: Option<PathBuf>,
    #[serde(default)]
    legacy_services: Option<Vec<rmb::obligations::owner::LegacyServiceEvidence>>,
    #[serde(default)]
    generation: Option<u64>,
    request: Request,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerIssueStop {
    issue: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OwnerPrInspect {
    identity: String,
}

fn state_directory() -> Result<PathBuf, Error> {
    Ok(env::var_os("XDG_STATE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/state")))
        .ok_or(Error::Invalid)?
        .join("daily-driver/rmb"))
}

fn now_ms() -> Result<u64, Error> {
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Error::Invalid)?
        .as_millis();
    u64::try_from(millis).map_err(|_| Error::Invalid)
}

fn first_setting(names: &[&str]) -> Result<Option<String>, ()> {
    names.iter().find_map(|name| env::var_os(name))
        .map(|value| value.into_string().map_err(|_| ())).transpose()
}

fn github_client(directory: &Path, explicit_host: Option<&str>) -> Result<Client, ()> {
    let mut endpoint = first_setting(&["RMB_GITHUB_ENDPOINT", "GITHUB_API_URL"])?
        .unwrap_or_else(|| "https://api.github.com/".to_owned());
    if !endpoint.ends_with('/') {
        endpoint.push('/');
    }
    let access = match first_setting(&["RMB_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"])? {
        None if explicit_host.is_none_or(|host| matches!(host, "github.com" | "api.github.com")) => {
            Access::delegated(&endpoint)
        }
        None => return Err(()),
        Some(token) => {
            let identity: String = Sha256::digest(token.as_bytes())
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect();
            let scope = env::var("RMB_GITHUB_SCOPE").unwrap_or_else(|_| "github".to_owned());
            Access::new(&endpoint, identity, scope, token)
        }
    }.map_err(|_| ())?;
    let timeout = env::var("RMB_GITHUB_TIMEOUT_MS")
        .ok()
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(10_000)
        .clamp(100, 60_000);
    Ok(Client::new(access, directory, Duration::from_millis(timeout)))
}

fn examine_reply(envelope: ExamineEnvelope, directory: &Path, run: &Run) -> Result<Value, Error> {
    envelope.examine.validate().map_err(|_| Error::Invalid)?;
    let needed = envelope.examine.native_sources();
    let native = match envelope.native {
        None if !needed.is_empty() => {
            let worker_ids = envelope.examine.worker_job_ids();
            return Ok(json!({"version": 1, "native_sources": needed, "worker_job_ids": worker_ids}));
        }
        None => NativePayload::default(),
        Some(native) => native,
    };
    let needs_github = envelope.examine.subjects.iter().any(|q| q.variant().needs_github());
    let client = if needs_github {
        let (host, _) = run.subject().0.split_once('/').ok_or(Error::Invalid)?;
        github_client(directory, Some(host)).ok()
    } else {
        None
    };
    let evidence = examine_request(client.as_ref(), &envelope.examine, &native, now_ms()?)
        .map_err(|_| Error::Invalid)?;
    Ok(json!({"version": 1, "evidence": evidence}))
}

fn check_registration(run: &Run, request: &Request) -> Result<(), Error> {
    if !matches!(request.command, Command::Register { .. }) || !run.is_pr() {
        return Ok(());
    }
    if run.standalone_review() && request.responsibility != Scope::Review {
        return Err(Error::Invalid);
    }
    if !matches!(request.responsibility, Scope::Ci | Scope::Review | Scope::Currency | Scope::Landing) {
        return Err(Error::Invalid);
    }
    Ok(())
}

fn epic_tool_reply(store: &Store<'_>, directory: &Path, key: &str, request: Request) -> Result<Value, Error> {
    let scope = request.responsibility;
    if !request.required_workflows.is_empty() || !matches!(scope, Scope::Epic | Scope::Child) {
        return Err(Error::Invalid);
    }
    if matches!(request.command, Command::Find {}) {
        return epic_find_reply(store, key, scope);
    }
    let run = Run::parse(key)?;
    if !run.is_epic() { return Err(Error::Invalid); }
    match request.command {
        Command::Adopt { revision } if scope == Scope::Epic => {
            let inspection = store.adopt_epic(&run, revision, now_ms()?)?;
            Ok(json!({"version":1, "inspection":inspection, "refresh":true}))
        }
        Command::Adopt { .. } => Err(Error::Invalid),
        Command::Register { .. } => {
            if scope == Scope::Child { store.owner_epic_allows_child(&run)?; }
            tool_reply(store, &run, request)
        }
        _ => {
            let Some(owner) = store.epic_run_owner(&run)? else { return tool_reply(store, &run, request) };
            if !matches!(request.command, Command::Inspect {}) &&
                !(scope == Scope::Epic && matches!(request.command, Command::Stop { .. }))
            {
                return Err(Error::Fenced);
            }
            let target = Store::new(directory, &owner)?;
            let inspection = target.execute(&run, scope, request.command, now_ms()?)?;
            Ok(json!({"version":1,"inspection":inspection,"refresh":false}))
        }
    }
}

fn epic_find_reply(store: &Store<'_>, key: &str, scope: Scope) -> Result<Value, Error> {
    if scope != Scope::Epic { return Err(Error::Invalid); }
    let (run, exact) = match Run::parse(key) {
        Ok(run) => (run, true),
        Err(_) => (Run::parse(&format!("{key}:run:00000000-0000-0000-0000-000000000000"))?, false),
    };
    let runs = store.find_epic_runs(&run, exact)?;
    Ok(json!({"version":1, "epic_runs": runs, "refresh": false}))
}

fn tool_reply(store: &Store<'_>, run: &Run, request: Request) -> Result<Value, Error> {
    check_registration(run, &request)?;
    let refresh = !matches!(request.command, Command::Inspect {});
    let scope = request.responsibility;
    let inspection = if request.required_workflows.is_empty() {
        store.execute(run, scope, request.command, now_ms()?)?
    } else {
        let Command::Register { authority: Authority::Observe, plan } = request.command else {
            return Err(Error::Invalid);
        };
        let workflows = request.required_workflows;
        if !run.is_pr() || workflows.len() > 32 || workflows.iter().any(|w| {
            w.is_empty() || w.len() > 200 || w.chars().any(char::is_control)
        }) {
            return Err(Error::Invalid);
        }
        store.register_ci(run, scope, plan, workflows, now_ms()?)?
    };
    Ok(json!({"version":1, "inspection":inspection, "refresh":refresh}))
}

fn merge_triggers(triggers: Vec<Trigger>) -> Trigger {
    let mut trigger = Trigger::default();
    for incoming in triggers {
        trigger.resume |= incoming.resume;
        trigger.pending |= incoming.pending;
        trigger.hints.extend(incoming.hints);
    }
    trigger
}

fn native_reply(store: &Store<'_>, directory: &Path, triggers: Vec<Trigger>, routed: bool, native: Option<NativePayload>) -> Result<Value, Error> {
    if routed {
        store.require_storage()?;
    }
    let trigger = merge_triggers(triggers);
    // The adapter answers once. A null jobs result is unavailable evidence, not a new request.
    if native.is_none() && store.select(&trigger, now_ms()?)?.iter()
        .any(|d| matches!(d.scope, Scope::Epic | Scope::Child))
    {
        return Ok(json!({
            "version": 1,
            "native_sources": ["jobs"],
            "worker_job_ids": store.bound_worker_jobs()?,
        }));
    }
    let client = github_client(directory, None).ok();
    let mut live = Live::new(client.as_ref())
        .with_store(*store)
        .with_native(native.unwrap_or_default());
    let deadline = store.consider(&trigger, &mut live)?;
    let notices = live.notice();
    Ok(json!({"version": 1, "deadline": deadline, "notice": notices, "tickets": live.tickets,
        "operator_notices": live.notices}))
}

fn owner_register_reply(store: &Store<'_>, input: OwnerRegister) -> Result<Value, Error> {
    let binding = rmb::obligations::owner::Binding {
        issue: input.issue, worktree: input.worktree, branch: input.branch,
    };
    let run = Run::parse(&input.key)?;
    check_registration(&run, &input.request)?;
    let Command::Register { authority, plan } = input.request.command else { return Err(Error::Invalid); };
    let registration = rmb::obligations::owner::Registration {
        responsibility: input.request.responsibility, authority, plan, now: now_ms()?,
        pr_coverage: input.pr_coverage, workflows: input.request.required_workflows,
        legacy_common: input.legacy_common, legacy_services: input.legacy_services, generation: input.generation,
    };
    let inspection = store.owner_register(&run, &binding, registration)?;
    Ok(json!({"version":1,"inspection":inspection,"refresh":true}))
}

fn dispatch() -> Result<Value, Error> {
    let mut input = Vec::new();
    io::stdin().take(MAX_INPUT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > MAX_INPUT {
        return Err(Error::Invalid);
    }
    let envelope: Envelope = serde_json::from_slice(&input).map_err(|_| Error::Invalid)?;
    if envelope.version != 1 {
        return Err(Error::Invalid);
    }
    let directory = state_directory()?;
    let large_ok = matches!(envelope.operation, Operation::Examine { .. } | Operation::Migration { .. } | Operation::Native { native: Some(_), .. });
    if !large_ok && input.len() as u64 > MAX_OBLIGATION_REQUEST {
        return Err(Error::Invalid);
    }
    let store = Store::new(&directory, &envelope.agent)?;
    match envelope.operation {
        Operation::Migration { migration } => Ok(json!({"version":1,"migration":migration.apply(&store)})),
        Operation::Examine { key, request } => examine_reply(request, &directory, &Run::parse(&key)?),
        Operation::Tool { key, request } => {
            if key.starts_with("embark:") || matches!(&request.command, Command::Find {} | Command::Adopt { .. }) {
                return epic_tool_reply(&store, &directory, &key, request);
            }
            let run = Run::parse(&key)?;
            if request.responsibility == Scope::Child && matches!(request.command, Command::Register { .. }) {
                store.owner_epic_allows_child(&run)?;
            }
            tool_reply(&store, &run, request)
        }
        Operation::Delivery { ticket, observation } => {
            let text = store.native(&ticket, observation, now_ms()?)?;
            Ok(json!({"version":1, "text":text}))
        }
        Operation::Journal { journal, observation } => {
            store.reconcile(&journal, observation, now_ms()?)?;
            Ok(json!({"version":1}))
        }
        Operation::Context { context } => {
            let decision = store.context(&context, now_ms()?)?;
            Ok(json!({"version":1, "include":decision.include, "refuse":decision.refuse}))
        }
        Operation::Display { run, request, revision, display } => {
            let event = rmb::obligations::Event::Displayed(request, display);
            store.record(&run, Scope::Currency, revision, event, now_ms()?)?;
            Ok(json!({"version":1}))
        }
        Operation::Native { triggers, routed, native } => native_reply(&store, &directory, triggers, routed, native),
        Operation::OwnerBind { owner_bind } => {
            let binding = rmb::obligations::owner::Binding {
                issue: owner_bind.issue,
                worktree: owner_bind.worktree,
                branch: owner_bind.branch,
            };
            store.owner_bind(&owner_bind.key, &binding)?;
            Ok(json!({"version":1,"bound":true}))
        }
        Operation::OwnerRegister { owner_register } => owner_register_reply(&store, owner_register),
        Operation::OwnerIssueStop { owner_issue_stop } => {
            let result = store.owner_issue_stop(owner_issue_stop.issue)?;
            Ok(json!({"version":1,"stopped":result.stopped,"unresolved":result.unresolved}))
        }
        Operation::OwnerConflictAcquire { owner_conflict_acquire } => {
            let token = store.owner_conflict_acquire(&owner_conflict_acquire.identity, owner_conflict_acquire.revision, &owner_conflict_acquire.preview_id)?;
            Ok(json!({"version":1,"token":token}))
        }
        Operation::OwnerConflictReconcile { owner_conflict_reconcile } => {
            store.owner_conflict_reconcile(&owner_conflict_reconcile.identity, &owner_conflict_reconcile.preview_id, owner_conflict_reconcile.registration_id)?;
            Ok(json!({"version":1,"settled":true}))
        }
        Operation::OwnerConflictCheck { owner_conflict_check } => {
            store.owner_conflict_check(&owner_conflict_check.identity, owner_conflict_check.token)?;
            Ok(json!({"version":1,"admitted":true}))
        }
        Operation::OwnerConflictRelease { owner_conflict_release } => {
            store.owner_conflict_release(&owner_conflict_release.identity, owner_conflict_release.token, owner_conflict_release.outcome)?;
            Ok(json!({"version":1}))
        }
        Operation::OwnerConflictInspect { owner_conflict_inspect } => {
            let outcome = store.owner_conflict_inspect(&owner_conflict_inspect.identity)?;
            Ok(json!({"version":1,"outcome":outcome}))
        }
        Operation::OwnerPrInspect { owner_pr_inspect } => {
            let owner = store.owner_pr_inspect(&owner_pr_inspect.identity)?;
            Ok(json!({"version":1,"owner":owner}))
        }
        Operation::OwnerPrFind { owner_pr_find } => {
            let owner = store.owner_pr_find(&owner_pr_find.identity)?;
            Ok(json!({"version":1,"owner":owner}))
        }
        Operation::OwnerIssueInspect { owner_issue_inspect } => {
            let has_pr = store.owner_issue_inspect(owner_issue_inspect.issue)?;
            Ok(json!({"version":1,"has_pr":has_pr}))
        }
        Operation::OwnerIssueGeneration { owner_issue_generation } => {
            let generation = store.owner_issue_generation(owner_issue_generation.issue)?;
            Ok(json!({"version":1,"generation":generation}))
        }
    }
}

fn main() {
    #[cfg(target_os = "linux")]
    if let Some(parent) = env::var_os("RMB_OMP_PID") {
        use rustix::process::{Signal, getppid, set_parent_process_death_signal};
        // Arm before checking the spawning PID to close the fork/exec race.
        if set_parent_process_death_signal(Some(Signal::KILL)).is_err()
            || getppid().map(|pid| pid.as_raw_pid()) != parent.to_str().and_then(|p| p.parse().ok()) {
            std::process::exit(1);
        }
    }
    let reply = dispatch().unwrap_or_else(|error| {
        let mut reply = json!({"version":1,"error":error.to_string()});
        if let Some(guidance) = error.guidance() {
            reply["guidance"] = json!(guidance);
        }
        reply
    });
    println!("{reply}");
}
