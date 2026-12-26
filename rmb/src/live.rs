use rmb::epic::EpicSnapshot;
use rmb::examination::NativePayload;
use rmb::github::{Client, Reads};
use rmb::obligations::{
    Event, Failure, Inspection, Outcome, Scope, Store,
    intonation::Ticket,
    schedule::{Consumer, Decision, Examination, Output},
};
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

/// Epic and child coverage consumer for one shared native pass.
pub mod epic;

/// One live pass owns a shared set of reads, never a shared decision or authority.
pub(crate) struct Live<'a> {
    client: Option<&'a Client>,
    reads: Option<Reads<'a>>,
    pub(crate) gaps: usize,
    pub(crate) tickets: Vec<Ticket>,
    pub(crate) native: Option<NativePayload>,
    pub(crate) store: Option<Store<'a>>,
    pub(crate) epic_snapshot: Option<EpicSnapshot>,
}

impl<'a> Live<'a> {
    pub(crate) fn new(client: Option<&'a Client>) -> Self {
        Self {
            client,
            reads: client.map(Client::considerance),
            gaps: 0,
            tickets: Vec::new(),
            native: None,
            store: None,
            epic_snapshot: None,
        }
    }

    pub(crate) fn with_store(mut self, store: Store<'a>) -> Self {
        self.store = Some(store);
        self
    }

    pub(crate) fn with_native(mut self, native: NativePayload) -> Self {
        self.native = Some(native);
        self
    }
}

impl Consumer for Live<'_> {
    fn now(&self) -> u64 {
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64
    }

    fn examine(&mut self, work: &Inspection<'_>) -> Examination {
        match work.responsibility {
            Scope::Epic => self.examine_epic(work),
            Scope::Child => self.examine_child(work),
            _ => Examination {
                evidence: Event::Failed(Failure::Incomplete),
                changed: false,
                earlier: None,
                reconciled: None,
            },
        }
    }

    fn decide(&mut self, work: &Inspection<'_>) -> Decision {
        match work.responsibility {
            Scope::Epic => self.decide_epic(work),
            _ => Decision::Wait,
        }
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
