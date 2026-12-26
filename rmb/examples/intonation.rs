//! Disposable fact source for scripts/probe-rmb.py. Only replaces workflow
//! examination and decision; registration and native events go to the product.
use rmb::obligations::{intonation::Ticket, schedule::*, *};
use serde::Deserialize;
use serde_json::json;
use std::{env, io, path::PathBuf, time::{SystemTime, UNIX_EPOCH}};
use uuid::Uuid;

#[derive(Deserialize)]
struct Pass {
    agent: Agent,
    triggers: Vec<Trigger>,
}

struct Fixture {
    failure: bool,
    tickets: Vec<Ticket>,
}

impl Consumer for Fixture {
    fn now(&self) -> u64 {
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis() as u64
    }

    fn examine(&mut self, _: &Inspection<'_>) -> Examination {
        Examination {
            evidence: Event::Examined {
                blockers: None,
                attention: self.failure.then_some(Attention::CiFailure),
                completion: None,
            },
            changed: false,
            earlier: None,
            reconciled: None,
        }
    }

    fn decide(&mut self, work: &Inspection<'_>) -> Decision {
        match work.record.attention {
            Some(Attention::CiFailure) => Decision::Emit(Output::Remembrance(Uuid::from_u128(42))),
            _ => Decision::Wait,
        }
    }

    fn update(&mut self, _: &Inspection<'_>, _: Uuid) -> Outcome {
        panic!("No write authority")
    }

    fn emit(&mut self, work: &Inspection<'_>, output: Output) {
        let Output::Remembrance(id) = output else { panic!("Unexpected output") };
        self.tickets.push(Ticket::new(work, id));
    }
}

fn main() {
    let pass: Pass = serde_json::from_reader(io::stdin()).unwrap();
    let state = PathBuf::from(env::var_os("XDG_STATE_HOME").unwrap());
    let mut fixture = Fixture { failure: state.join("failed").exists(), tickets: Vec::new() };
    let directory = state.join("daily-driver/rmb");
    let store = Store::new(&directory, &pass.agent).unwrap();
    let mut deadline = None;
    for trigger in pass.triggers {
        deadline = store.consider(&trigger, &mut fixture).unwrap();
    }
    println!("{}", json!({"version":1, "deadline":deadline, "tickets":fixture.tickets}));
}
