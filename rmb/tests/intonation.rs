use rmb::obligations::{intonation::{Native, Ticket}, *};
use tempfile::tempdir;
use uuid::Uuid;

const KEY: &str = "pr:fixture.example/team/repo#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac";
const MESSAGE: Uuid = Uuid::from_u128(42);
const REQUEST: Uuid = Uuid::from_u128(43);
const SCOPE: Scope = Scope::Currency;

fn fixture(test: impl FnOnce(&Store<'_>, &Run)) {
    let dir = tempdir().unwrap();
    let path = dir.path().join("private");
    let owner = Agent { role: Role::Main, lineage: "a".repeat(64) };
    let store = Store::new(&path, &owner).unwrap();
    let run = Run::parse(KEY).unwrap();
    store.execute(&run, SCOPE, Command::Register {
        authority: Authority::CleanBranchUpdate, plan: Plan { next: Step::Examine, due: 999_999 },
    }, 0).unwrap();
    test(&store, &run);
}

fn inspect(store: &Store<'_>, run: &Run) -> Record {
    store.execute(run, SCOPE, Command::Inspect {}, 0).unwrap().record
}

fn apply(store: &Store<'_>, run: &Run, event: Event, now: u64) -> Result<Record, Error> {
    let revision = inspect(store, run).revision;
    Ok(store.record(run, SCOPE, revision, event, now)?.record)
}

fn prepare(store: &Store<'_>, run: &Run, now: u64) -> Result<Ticket, Error> {
    let record = apply(store, run, Event::Examined {
        attention: Some(Attention::CiFailure), completion: None, blockers: None,
    }, now)?;
    let work = store.record(run, SCOPE, record.revision, Event::BeginDelivery(MESSAGE), now)?;
    Ok(Ticket::new(&work, MESSAGE))
}

fn admit(store: &Store<'_>, run: &Run) -> Ticket {
    let ticket = prepare(store, run, 1).unwrap();
    let text = store.native(&ticket, Native::Dispatch { pending: false }, 2).unwrap().unwrap();
    assert_eq!(text, "fixture.example/team/repo#42: CI failed.");
    let queued = inspect(store, run).delivery.unwrap();
    assert_eq!((queued.state, queued.admitted), (DeliveryState::Queued, None));
    assert!(store.context(&ticket, 3).unwrap().include);
    store.native(&ticket, Native::Admission, 3).unwrap();
    assert_eq!(inspect(store, run).delivery.unwrap().admitted, Some(3));
    ticket
}

fn terminal(reason: &str) -> Native {
    Native::Terminal { reason: Some(reason.into()) }
}

#[test]
fn pending_input_and_five_refusals_do_not_allow_six_after_reopen() {
    fixture(|store, run| {
        let mut now = 1;
        for attempts in 1..=5 {
            let ticket = prepare(store, run, now).unwrap();
            assert!(store.native(&ticket, Native::Dispatch { pending: true }, now).unwrap().is_none());
            let rejected = inspect(store, run).delivery.unwrap();
            assert_eq!(rejected.state, DeliveryState::Rejected);
            assert_eq!((rejected.attempts, rejected.remaining), (attempts, 5 - attempts));
            assert!(store.native(&ticket, Native::Admission, now).is_err());
            if attempts < 5 {
                now += 5_000 << (attempts - 1);
                assert_eq!(rejected.retry_at, Some(now));
                assert!(matches!(prepare(store, run, now - 1), Err(Error::Fenced)));
            } else {
                assert_eq!(rejected.retry_at, None);
            }
        }
        assert!(matches!(prepare(store, run, 1_000_000), Err(Error::Fenced)));
        assert_eq!(inspect(store, run).delivery.unwrap().attempts, 5);
    });
}

#[test]
fn interruption_requires_proven_end_reconciliation_and_fresh_facts() {
    fixture(|store, run| {
        let ticket = admit(store, run);
        apply(store, run, Event::BeginUpdate(REQUEST), 4).unwrap();
        apply(store, run, Event::UpdateResult(REQUEST, Outcome::Unknown), 5).unwrap();
        assert!(store.native(&ticket, Native::Terminal { reason: None }, 6).is_err());
        assert!(matches!(prepare(store, run, 99_999), Err(Error::Fenced)));
        store.native(&ticket, terminal("aborted"), 100_000).unwrap();
        assert!(matches!(prepare(store, run, 105_000), Err(Error::Fenced)));
        assert!(matches!(apply(store, run, Event::BeginUpdate(Uuid::nil()), 105_001), Err(Error::Fenced)));
        apply(store, run, Event::UpdateResult(REQUEST, Outcome::Verified), 105_002).unwrap();
        let next = prepare(store, run, 105_003).unwrap();
        assert!(store.native(&ticket, terminal("stop"), 105_004).is_err());
        assert!(store.native(&next, Native::Dispatch { pending: false }, 105_005).unwrap().is_some());
        let saved = inspect(store, run);
        assert_eq!(saved.delivery.unwrap().attempts, 2);
        assert_eq!(saved.ministration.unwrap().request, REQUEST);
        assert!(saved.action_at.is_none());
    });
}

#[test]
fn silent_end_and_session_change_cannot_repeat_or_overlap_a_turn() {
    fixture(|store, run| {
        let ticket = admit(store, run);
        let sibling = Scope::Ci;
        store.execute(run, sibling, Command::Register {
            authority: Authority::Observe, plan: Plan { next: Step::Examine, due: 1 },
        }, 4).unwrap();
        assert!(matches!(store.record(run, sibling, 1, Event::BeginDelivery(REQUEST), 999_999), Err(Error::Busy)));
        assert!(matches!(prepare(store, run, 1_000_000), Err(Error::Fenced)));
        store.native(&ticket, terminal("stop"), 1_000_001).unwrap();
        assert!(matches!(prepare(store, run, 2_000_000), Err(Error::Fenced)));
        let saved = inspect(store, run);
        assert_eq!(saved.delivery.unwrap().state, DeliveryState::Finished);
        assert!(saved.action_at.is_none() && saved.discharged.is_none());
    });
}

#[test]
fn recovery_replays_native_evidence_but_never_infers_a_turn_end() {
    fixture(|store, run| {
        let ticket = prepare(store, run, 1).unwrap();
        store.native(&ticket, Native::Dispatch { pending: false }, 2).unwrap();
        store.reconcile(&ticket, Native::Admission, 3).unwrap();
        assert!(matches!(prepare(store, run, 999_999), Err(Error::Fenced)));
        store.reconcile(&ticket, terminal("aborted"), 1_000_000).unwrap();
        let next = prepare(store, run, 1_005_000).unwrap();
        store.reconcile(&ticket, terminal("stop"), 1_005_001).unwrap();
        assert!(store.native(&next, Native::Dispatch { pending: false }, 1_005_002).unwrap().is_some());
        let revision = inspect(store, run).revision;
        store.execute(run, SCOPE, Command::Hold { revision, scope: Scope::Delivery }, 1_005_003).unwrap();
        let decision = store.context(&next, 1_005_004).unwrap();
        assert!(!decision.include && decision.refuse);
        store.native(&next, Native::Refused, 1_005_005).unwrap();
        assert_eq!(inspect(store, run).delivery.unwrap().state, DeliveryState::Rejected);
        assert!(store.native(&next, Native::Admission, 1_005_006).is_err());
    });
}

#[test]
fn stop_between_reservation_and_dispatch_or_during_a_request_is_final() {
    fixture(|store, run| {
        let ticket = prepare(store, run, 1).unwrap();
        store.execute(run, SCOPE, Command::Stop { revision: 3 }, 2).unwrap();
        assert!(store.native(&ticket, Native::Dispatch { pending: false }, 3).unwrap().is_none());
        assert!(!store.context(&ticket, 4).unwrap().include);
        assert_eq!(store.deadline().unwrap(), None);
    });
    fixture(|store, run| {
        let ticket = admit(store, run);
        let revision = apply(store, run, Event::BeginUpdate(REQUEST), 4).unwrap().revision;
        store.execute(run, SCOPE, Command::Stop { revision }, 5).unwrap();
        assert!(!store.context(&ticket, 6).unwrap().include);
        store.native(&ticket, terminal("aborted"), 7).unwrap();
        let saved = store.execute(run, SCOPE, Command::Inspect {}, 8).unwrap();
        assert!(saved.stopped && saved.unresolved == Some(REQUEST));
        assert_eq!(saved.record.delivery.unwrap().ended, Some(7));
        assert_eq!(store.deadline().unwrap(), None);
    });
}
