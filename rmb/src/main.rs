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
    Tool { key: String, request: Request, #[serde(default)] legacy: Vec<String> },
    Legacy { legacy_pr: String },
    LegacyEpic { legacy_epic: String },
    Native {
        triggers: Vec<Trigger>,
        #[serde(default)] routed: bool,
        #[serde(default)] native: Option<NativePayload>,
    },
    Examine { key: String, request: ExamineEnvelope },
    Delivery { ticket: Ticket, observation: Native },
    Context { context: Ticket },
    Display { run: Run, request: uuid::Uuid, revision: u64, display: rmb::obligations::Display },
    Journal { journal: Ticket, observation: Native },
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

fn github_client(directory: &Path) -> Result<Client, ()> {
    let mut endpoint = env::var("RMB_GITHUB_ENDPOINT")
        .or_else(|_| env::var("GITHUB_API_URL"))
        .unwrap_or_else(|_| "https://api.github.com/".to_owned());
    if !endpoint.ends_with('/') {
        endpoint.push('/');
    }
    let token = env::var("RMB_GITHUB_TOKEN")
        .or_else(|_| env::var("GH_TOKEN"))
        .or_else(|_| env::var("GITHUB_TOKEN"))
        .map_err(|_| ())?;
    let identity: String = Sha256::digest(token.as_bytes())
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let scope = env::var("RMB_GITHUB_SCOPE").unwrap_or_else(|_| "github".to_owned());
    let access = Access::new(&endpoint, identity, scope, token).map_err(|_| ())?;
    let timeout = env::var("RMB_GITHUB_TIMEOUT_MS")
        .ok()
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(10_000)
        .clamp(100, 60_000);
    Ok(Client::new(access, directory, Duration::from_millis(timeout)))
}

fn examine_reply(envelope: ExamineEnvelope, directory: &Path) -> Result<Value, Error> {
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
        github_client(directory).ok()
    } else {
        None
    };
    let evidence = examine_request(client.as_ref(), &envelope.examine, &native, now_ms()?)
        .map_err(|_| Error::Invalid)?;
    Ok(json!({"version": 1, "evidence": evidence}))
}

fn check_registration(run: &Run, request: &Request, legacy: &[String]) -> Result<(), Error> {
    if !matches!(request.command, Command::Register { .. }) || !run.is_pr() {
        return Ok(());
    }
    let (repo, number) = run.subject();
    let identity = format!("{repo}/{number}");
    if legacy.iter().any(|item| identity.eq_ignore_ascii_case(item)) {
        return Err(Error::Fenced);
    }
    if run.standalone_review() && request.responsibility != Scope::Review {
        return Err(Error::Invalid);
    }
    if !matches!(request.responsibility, Scope::Ci | Scope::Review | Scope::Currency | Scope::Landing) {
        return Err(Error::Invalid);
    }
    Ok(())
}

fn tool_reply(store: &Store<'_>, run: &Run, request: Request, legacy: &[String]) -> Result<Value, Error> {
    check_registration(run, &request, legacy)?;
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
    let client = github_client(directory).ok();
    let mut live = Live::new(client.as_ref())
        .with_store(*store)
        .with_native(native.unwrap_or_default());
    let deadline = store.consider(&trigger, &mut live)?;
    let notices = live.notice();
    Ok(json!({"version": 1, "deadline": deadline, "notice": notices, "tickets": live.tickets,
        "operator_notices": live.notices}))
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
        Operation::Examine { key, request } => {
            Run::parse(&key)?;
            examine_reply(request, &directory)
        }
        Operation::Legacy { legacy_pr } => {
            Ok(json!({"version":1, "allow": !store.covers_pr(&legacy_pr)?}))
        }
        Operation::LegacyEpic { legacy_epic } => {
            Ok(json!({"version":1, "allow": !store.covers_epic(&legacy_epic)?}))
        }
        Operation::Tool { key, request, legacy } => {
            let run = Run::parse(&key)?;
            tool_reply(&store, &run, request, &legacy)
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
    let reply = dispatch().unwrap_or_else(|error| json!({"version":1,"error":error.to_string()}));
    println!("{reply}");
}
