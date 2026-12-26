use rmb::obligations::{
    Agent, Command, Error, Event, Failure, Inspection, Outcome, Run, Scope, Store,
    intonation::{Native, Ticket},
    schedule::{Consumer, Decision, Examination, Output, Trigger},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    env,
    io::{self, Read},
    path::PathBuf,
    time::{SystemTime, UNIX_EPOCH},
};
use uuid::Uuid;

const MAX_REQUEST: u64 = 64 * 1024;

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
    io::stdin().take(MAX_REQUEST + 1).read_to_end(&mut input)?;
    if input.len() as u64 > MAX_REQUEST {
        return Err(Error::Invalid);
    }
    let envelope: Envelope = serde_json::from_slice(&input).map_err(|_| Error::Invalid)?;
    if envelope.version != 1 {
        return Err(Error::Invalid);
    }
    let directory = env::var_os("XDG_STATE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/state")))
        .ok_or(Error::Invalid)?
        .join("daily-driver/rmb");
    let store = Store::new(&directory, &envelope.agent)?;
    let mut live = Live::default();
    match envelope.operation {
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
            // Store::select reduces hints by normalized run and scope, retaining
            // the greatest event sequence in this single combined pass.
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
