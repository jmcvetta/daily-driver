use rmb::examination::{ExamineRequest, NativePayload, examine_request};
use rmb::github::{Access, Client};
use rmb::obligations::{
    Agent, Command, Error, Event, Failure, Inspection, Outcome, Run, Scope, Store,
    intonation::{Native, Ticket},
    schedule::{Consumer, Decision, Examination, Output, Trigger},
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
use uuid::Uuid;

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
    Tool { key: String, request: Request },
    Native { triggers: Vec<Trigger> },
    Examine { key: String, request: ExamineEnvelope },
    Delivery { ticket: Ticket, observation: Native },
    Context { context: Ticket },
    Journal { journal: Ticket, observation: Native },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    responsibility: Scope,
    command: Command,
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

// An unconnected fact source is a gap, never success or permission to act.
#[derive(Default)]
struct Live {
    gaps: usize,
    tickets: Vec<Ticket>,
}

impl Consumer for Live {
    fn now(&self) -> u64 {
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64
    }

    fn examine(&mut self, _: &Inspection<'_>) -> Examination {
        Examination { evidence: Event::Failed(Failure::Incomplete), changed: false, earlier: None, reconciled: None }
    }

    fn decide(&mut self, _: &Inspection<'_>) -> Decision {
        Decision::Wait
    }

    fn update(&mut self, _: &Inspection<'_>, _: Uuid) -> Outcome {
        Outcome::Rejected
    }

    fn emit(&mut self, work: &Inspection<'_>, output: Output) {
        match output {
            Output::Remembrance(id) => self.tickets.push(Ticket::new(work, id)),
            Output::CoverageGap => self.gaps += 1,
            Output::OperatorNotice => (),
        }
    }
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
    if !matches!(envelope.operation, Operation::Examine { .. })
        && input.len() as u64 > MAX_OBLIGATION_REQUEST
    {
        return Err(Error::Invalid);
    }
    let store = Store::new(&directory, &envelope.agent)?;
    let mut live = Live::default();
    match envelope.operation {
        Operation::Examine { key, request } => {
            Run::parse(&key)?;
            examine_reply(request, &directory)
        }
        Operation::Tool { key, request } => {
            let run = Run::parse(&key)?;
            let refresh = !matches!(request.command, Command::Inspect {});
            let inspection = store.execute(&run, request.responsibility, request.command, live.now())?;
            Ok(json!({"version":1, "inspection":inspection, "refresh":refresh}))
        }
        Operation::Delivery { ticket, observation } => {
            let text = store.native(&ticket, observation, live.now())?;
            Ok(json!({"version":1, "text":text}))
        }
        Operation::Journal { journal, observation } => {
            store.reconcile(&journal, observation, live.now())?;
            Ok(json!({"version":1}))
        }
        Operation::Context { context } => {
            let decision = store.context(&context, live.now())?;
            Ok(json!({"version":1, "include":decision.include, "refuse":decision.refuse}))
        }
        Operation::Native { triggers } => {
            let mut trigger = Trigger::default();
            for incoming in triggers {
                trigger.resume |= incoming.resume;
                trigger.pending |= incoming.pending;
                trigger.hints.extend(incoming.hints);
            }
            let deadline = store.consider(&trigger, &mut live)?;
            let notices = (live.gaps > 0).then(|| format!("Remembrancer: examination coverage unavailable for {} obligation(s)", live.gaps));
            Ok(json!({"version":1, "deadline":deadline, "notice":notices, "tickets":live.tickets}))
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
    let reply = dispatch().unwrap_or_else(|error| json!({"version":1,"error":error.to_string()}));
    println!("{reply}");
}
