use rmb::obligations::{schedule::*, *};
use tempfile::tempdir;
use uuid::Uuid;

const KEY: &str = "pr:github.example/a/b#7:run:af31fa13-b172-4296-b327-006147783936";
const REQUEST: Uuid = Uuid::from_u128(4);
const MESSAGE: Uuid = Uuid::from_u128(5);

fn fixture(test: impl FnOnce(&Store<'_>, &Run)) {
    let dir = tempdir().unwrap();
    let path = dir.path().join("store");
    let owner = Agent { role: Role::Main, lineage: "a".repeat(64) };
    test(&Store::new(&path, &owner).unwrap(), &Run::parse(KEY).unwrap());
}

fn register(store: &Store<'_>, run: &Run, scope: Scope, due: u64) {
    let authority = if scope == Scope::Currency { Authority::CleanBranchUpdate } else { Authority::Observe };
    let plan = Plan { next: Step::Examine, due };
    store.execute(run, scope, Command::Register { authority, plan }, 0).unwrap();
}

fn inspect(store: &Store<'_>, run: &Run, scope: Scope) -> Record {
    store.execute(run, scope, Command::Inspect {}, 0).unwrap().record
}

#[derive(Default)]
struct Facts<'a> {
    now: u64,
    calls: Vec<Scope>,
    denied: Option<Scope>,
    changed: bool,
    earlier: Option<u64>,
    notices: Vec<Output>,
    decision: Option<Decision>,
    during_read: Option<&'a dyn Fn()>,
    during_update: Option<&'a dyn Fn()>,
    updates: usize,
    reconciled: Option<(Uuid, Outcome)>,
}

impl Consumer for Facts<'_> {
    fn now(&self) -> u64 { self.now }
    fn examine(&mut self, work: &Inspection<'_>) -> Examination {
        self.calls.push(work.responsibility);
        if let Some(change) = self.during_read.take() { change(); }
        let evidence = if self.denied == Some(work.responsibility) {
            Event::Failed(Failure::Denied)
        } else {
            Event::Examined { blockers: None, attention: None, completion: None }
        };
        Examination { evidence, changed: self.changed, earlier: self.earlier, reconciled: self.reconciled.take() }
    }
    fn decide(&mut self, work: &Inspection<'_>) -> Decision {
        if work.record.ministration.as_ref().is_some_and(|m| m.outcome == Outcome::Verified) {
            return Decision::Emit(Output::OperatorNotice);
        }
        self.decision.take().unwrap_or(Decision::Wait)
    }
    fn update(&mut self, work: &Inspection<'_>, id: Uuid) -> Outcome {
        assert_eq!(work.unresolved, Some(id));
        self.updates += 1;
        if let Some(stop) = self.during_update.take() { stop(); }
        Outcome::Verified
    }
    fn emit(&mut self, _: &Inspection<'_>, output: Output) { self.notices.push(output); }
}

fn pass(store: &Store<'_>, facts: &mut Facts<'_>) -> Option<u64> {
    store.consider(&Trigger::default(), facts).unwrap()
}

#[test]
fn selection_is_local_and_success_is_scoped() {
    fixture(|store, run| {
        let mut facts = Facts { now: 100, denied: Some(Scope::Review), ..Facts::default() };
        assert_eq!(pass(store, &mut facts), None);
        for scope in [Scope::Ci, Scope::Review, Scope::Epic] { register(store, run, scope, 99); }
        for _ in 0..2 {
            let selected = store.select(&Trigger::default(), 100).unwrap();
            assert_eq!(selected.len(), 3);
            for item in selected { assert_eq!(inspect(store, &item.run, item.scope).last_success, None); }
        }
        assert_eq!(pass(store, &mut facts), Some(30_100));
        assert_eq!(facts.calls, [Scope::Ci, Scope::Epic, Scope::Review]);
        assert_eq!(inspect(store, run, Scope::Ci).last_success, Some(100));
        assert_eq!(inspect(store, run, Scope::Review).last_success, None);
        assert_eq!(facts.notices, [Output::CoverageGap]);
    });
}

#[test]
fn neither_output_waits_for_a_reply_or_counts_as_action() {
    for output in [Output::OperatorNotice, Output::Remembrance(MESSAGE)] {
        fixture(|store, run| {
            register(store, run, Scope::Ci, 0);
            register(store, run, Scope::Review, 0);
            register(store, run, Scope::Epic, 500);
            store.execute(run, Scope::Ci, Command::Hold { revision: 1, scope: Scope::Landing }, 1).unwrap();
            let mut facts = Facts { now: 2, decision: Some(Decision::Emit(output)), ..Facts::default() };
            assert_eq!(pass(store, &mut facts), Some(500));
            assert_eq!(pass(store, &mut facts), Some(500));
            assert_eq!(facts.notices.len(), 1);
            assert_eq!(facts.calls, [Scope::Ci, Scope::Review]);
            assert_eq!(inspect(store, run, Scope::Ci).action_at, None);
            assert_eq!(inspect(store, run, Scope::Epic).revision, 1);
        });
    }
}

#[test]
fn earlier_wait_and_duplicate_hints_never_delay_coverage() {
    fixture(|store, run| {
        register(store, run, Scope::Ci, 100);
        register(store, run, Scope::Review, 10);
        store.execute(run, Scope::Review, Command::Hold { revision: 1, scope: Scope::Review }, 1).unwrap();
        let mut facts = Facts { now: 20, ..Facts::default() };
        assert_eq!(pass(store, &mut facts), Some(100));
        assert!(facts.calls.is_empty() && facts.notices.is_empty());
        let hint = || Hint { key: KEY.into(), scope: Scope::Ci, sequence: 10 };
        let trigger = Trigger { hints: vec![hint(),hint()], resume: true, pending: false };
        for _ in 0..2 { assert_eq!(store.consider(&trigger, &mut facts).unwrap(), Some(100)); }
        assert_eq!(facts.calls, [Scope::Ci]);
        facts.now = 100;
        facts.earlier = Some(400);
        assert_eq!(pass(store, &mut facts), Some(400));
        assert_eq!(inspect(store, run, Scope::Review).last_success, None);
    });
}

#[test]
fn early_hints_do_not_spend_the_next_poll_or_retry() {
    for (denied, first) in [(None, 120_000), (Some(Scope::Review), 30_000)] {
        fixture(|store, run| {
            register(store, run, Scope::Review, 0);
            let mut facts = Facts { denied, ..Facts::default() };
            assert_eq!(pass(store, &mut facts), Some(first));
            facts.now = 10_000;
            let hint = |sequence| Hint { key: KEY.into(), scope: Scope::Review, sequence };
            let trigger = Trigger { hints: vec![hint(1), hint(3), hint(2)], ..Trigger::default() };
            assert_eq!(store.consider(&trigger, &mut facts).unwrap(), Some(first));
            let duplicate = Trigger { hints: vec![hint(3)], ..Trigger::default() };
            assert_eq!(store.consider(&duplicate, &mut facts).unwrap(), Some(first));
            assert_eq!(facts.calls, [Scope::Review, Scope::Review]);
            facts.now = first;
            assert_eq!(pass(store, &mut facts), Some(first * 3));
        });
    }
}

#[test]
fn polling_resets_caps_and_uses_the_current_clock() {
    for (scope, seconds) in [(Scope::Ci, vec![120,120,120]), (Scope::Epic, vec![600,600]),
                             (Scope::Review, vec![120,240,480,960,1800,1800])] {
        fixture(|store, run| {
            register(store, run, scope, 1);
            let mut facts = Facts { now: 1, ..Facts::default() };
            for interval in seconds {
                let expected = facts.now + interval*1000;
                assert_eq!(pass(store, &mut facts), Some(expected));
                facts.now = expected;
            }
            assert!(facts.notices.is_empty());
            facts.changed = true;
            let expected = facts.now + if scope == Scope::Epic { 600_000 } else { 120_000 };
            assert_eq!(pass(store, &mut facts), Some(expected));
            facts.now = 0;
            assert_eq!(pass(store, &mut facts), Some(expected));
            assert_eq!(inspect(store, run, scope).last_success, Some(expected - if scope == Scope::Epic {600_000} else {120_000}));
        });
    }
}

#[test]
fn one_notice_per_contiguous_gap_and_bounded_backoff() {
    fixture(|store, run| {
        register(store, run, Scope::Ci, 0);
        let mut facts = Facts::default();
        facts.now = pass(store, &mut facts).unwrap();
        facts.denied = Some(Scope::Ci);
        for seconds in [30,60,120,240,480,960,1800,1800] {
            let expected = facts.now + seconds*1000;
            assert_eq!(pass(store, &mut facts), Some(expected));
            facts.now = expected;
            assert_eq!(inspect(store, run, Scope::Ci).last_success, Some(0));
        }
        assert_eq!(facts.notices, [Output::CoverageGap]);
        facts.denied = None;
        facts.now = pass(store, &mut facts).unwrap();
        facts.denied = Some(Scope::Ci);
        assert_eq!(pass(store, &mut facts), Some(facts.now + 30_000));
        assert_eq!(facts.notices, [Output::CoverageGap, Output::CoverageGap]);
    });
}

#[test]
fn resumed_delivery_uses_current_facts_not_the_interrupted_decision() {
    for (relevant, pending) in [(false, false), (true, true), (true, false)] {
        fixture(|store, run| {
            register(store, run, Scope::Ci, 1_000_000);
            store.record(run, Scope::Ci, 1, Event::BeginDelivery(MESSAGE), 1).unwrap();
            store.record(run, Scope::Ci, 2, Event::DeliveryResult(MESSAGE, DeliveryState::Interrupted), 2).unwrap();
            let mut facts = Facts {
                now: 5_002,
                decision: relevant.then_some(Decision::Emit(Output::Remembrance(MESSAGE))),
                ..Facts::default()
            };
            let mut trigger = Trigger {
                resume: true,
                pending,
                hints: vec![Hint { key: KEY.into(), scope: Scope::Ci, sequence: 1 }],
            };
            assert_eq!(store.consider(&trigger, &mut facts).unwrap(), Some(125_002));
            trigger.resume = false;
            assert_eq!(store.consider(&trigger, &mut facts).unwrap(), Some(125_002));
            assert_eq!(facts.calls, [Scope::Ci]);
            assert_eq!(facts.notices.len(), usize::from(relevant && !pending));
            let record = inspect(store, run, Scope::Ci);
            assert_eq!(record.last_success, Some(5_002));
            assert_eq!(record.delivery.unwrap().attempts, if relevant && !pending { 2 } else { 1 });
            if pending {
                assert!(record.deferred);
                facts.decision = Some(Decision::Emit(Output::Remembrance(MESSAGE)));
                pass(store, &mut facts);
                assert_eq!(facts.notices, [Output::Remembrance(MESSAGE)]);
                assert_eq!(inspect(store, run, Scope::Ci).delivery.unwrap().attempts, 2);
            }
        });
    }
}

#[test]
fn a_deferred_matter_is_reexamined_as_soon_as_the_current_turn_ends() {
    fixture(|store, run| {
        register(store, run, Scope::Ci, 100_000);
        register(store, run, Scope::Review, 1);
        store.record(run, Scope::Ci, 1, Event::BeginDelivery(MESSAGE), 0).unwrap();
        store.record(run, Scope::Ci, 2, Event::DeliveryResult(MESSAGE, DeliveryState::Admitted), 1).unwrap();
        let decision = || Some(Decision::Emit(Output::Remembrance(REQUEST)));
        let mut facts = Facts { now: 2, decision: decision(), ..Facts::default() };
        pass(store, &mut facts);
        let waiting = inspect(store, run, Scope::Review);
        assert!(waiting.deferred && waiting.delivery.is_none());
        store.record(run, Scope::Ci, 3, Event::DeliveryResult(MESSAGE, DeliveryState::Finished), 3).unwrap();
        facts.now = 4;
        facts.decision = decision();
        pass(store, &mut facts);
        assert_eq!(facts.calls, [Scope::Review, Scope::Review]);
        assert_eq!(facts.notices, [Output::Remembrance(REQUEST)]);
        assert!(!inspect(store, run, Scope::Review).deferred);
    });
}

#[test]
fn resume_can_revoke_unsent_permission_but_not_an_already_queued_copy() {
    use rmb::obligations::intonation::{Native, Ticket};
    for queued in [false, true] {
        fixture(|store, run| {
            register(store, run, Scope::Ci, 10_000);
            let saved = store.record(run, Scope::Ci, 1, Event::BeginDelivery(MESSAGE), 1).unwrap();
            let ticket = Ticket::new(&saved, MESSAGE);
            if queued {
                store.native(&ticket, Native::Dispatch { pending: false }, 2).unwrap();
            }
            let mut facts = Facts { now: 3, ..Facts::default() };
            store.consider(&Trigger { resume: true, ..Trigger::default() }, &mut facts).unwrap();
            let state = inspect(store, run, Scope::Ci).delivery.unwrap().state;
            assert_eq!(state, if queued { DeliveryState::Queued } else { DeliveryState::Rejected });
            assert!(store.native(&ticket, Native::Dispatch { pending: false }, 4).is_err());
        });
    }
}

#[test]
fn stale_evidence_cannot_start_delivery() {
    fixture(|store, run| {
        register(store, run, Scope::Ci, 0);
        let stop = || {store.execute(run, Scope::Ci, Command::Stop { revision: 1 }, 1).unwrap();};
        let mut facts = Facts { during_read: Some(&stop), decision: Some(Decision::Emit(Output::Remembrance(MESSAGE))), ..Facts::default() };
        assert_eq!(pass(store, &mut facts), None);
        assert!(facts.notices.is_empty());
        assert_eq!(inspect(store, run, Scope::Ci).last_success, None);
    });
}

#[test]
fn late_update_never_revives_a_stopped_run() {
    fixture(|store, run| {
        register(store, run, Scope::Currency, 0);
        let stop = || {store.execute(run, Scope::Currency, Command::Stop { revision: 3 }, 1).unwrap();};
        let mut facts = Facts { during_update: Some(&stop), decision: Some(Decision::Update(REQUEST)), ..Facts::default() };
        assert_eq!(pass(store, &mut facts), None);
        register(store, run, Scope::Currency, 0);
        assert_eq!(store.consider(&Trigger {resume:true, ..Trigger::default()}, &mut facts).unwrap(), None);
        assert_eq!(facts.updates, 1);
        assert!(facts.notices.is_empty());
        assert_eq!(inspect(store, run, Scope::Currency).ministration.unwrap().outcome, Outcome::Pending);
    });
}

#[test]
fn update_is_reassessed_and_resume_reconciles_without_repeating() {
    fixture(|store, run| {
        register(store, run, Scope::Currency, 0);
        let mut facts = Facts { decision: Some(Decision::Update(REQUEST)), ..Facts::default() };
        assert_eq!(pass(store, &mut facts), Some(120_000));
        assert_eq!(facts.notices, [Output::OperatorNotice]);
        assert_eq!(facts.updates, 1);
        let other = Uuid::from_u128(6);
        store.record(run, Scope::Currency, 4, Event::BeginUpdate(other), 1).unwrap();
        facts.now = 2;
        facts.reconciled = Some((other, Outcome::Rejected));
        assert_eq!(store.consider(&Trigger {resume:true, ..Trigger::default()}, &mut facts).unwrap(), Some(120_000));
        let saved = inspect(store, run, Scope::Currency).ministration.unwrap();
        assert_eq!((saved.outcome, saved.observed), (Outcome::Rejected, Some(2)));
        assert_eq!(facts.updates, 1);
    });
}
