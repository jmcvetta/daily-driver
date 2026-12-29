use super::*;
use std::{fs::File, io::ErrorKind};

/// Polling history is part of the same revision as the evidence it describes.
#[derive(Debug, Default, Serialize, Deserialize)]
pub struct Cadence {
    pub(super) interval: u64,
    hint: Option<u64>,
}

/// A native hint identifies a subject and a monotonic event sequence, not a decision.
#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Trigger {
    /// Native input already has priority. Examine normally, but do not send.
    #[serde(default)]
    pub pending: bool,
    /// Reconcile uncertain effects and outstanding delivery before reuse.
    #[serde(default)]
    pub resume: bool,
    /// Events for other subjects cannot change this obligation's deadline.
    #[serde(default)]
    pub hints: Vec<Hint>,
}

/// Identifies a native result without accepting any model-supplied evidence.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Hint {
    /// Explicit run key of the source.
    pub key: String,
    /// Responsibility covered by this event.
    pub scope: Scope,
    /// Increasing identifier from the event source, stable across replay.
    pub sequence: u64,
}

/// A local selection owns no open transaction and conveys no authority to act.
pub struct Due {
    /// Run to re-read before external work.
    pub run: Run,
    /// Only this responsibility can consume the result.
    pub scope: Scope,
    pending: bool,
    revision: u64,
    hint: Option<u64>,
}

/// A complete examination may establish an earlier independent deadline.
pub struct Examination {
    /// Only Examined or Failed is accepted. No write or delivery callbacks.
    pub evidence: Event,
    /// A change in the facts resets stable polling.
    pub changed: bool,
    /// Earlier coverage required by the consumer, in Unix milliseconds.
    pub earlier: Option<u64>,
    /// Outcome verified for a previously submitted request, never a new request.
    pub reconciled: Option<(Uuid, Outcome)>,
}

/// One-way effects are distinct from evidence of action.
#[derive(Debug, PartialEq)]
pub enum Output {
    CoverageGap,
    OperatorNotice,
    Remembrance(Uuid),
}

/// The consumer chooses from current facts; only the scheduler admits the effect.
pub enum Decision {
    Wait,
    /// Defer while an earlier delivery on the same obligation is still active.
    Defer,
    Update(Uuid),
    Emit(Output),
}

/// Consumer callbacks run outside SQLite. Share facts in the consumer, not decisions.
pub trait Consumer {
    /// Returns wall time in Unix milliseconds at selection and after each result.
    fn now(&self) -> u64;
    /// Revalidate current facts, including outstanding requests and pending delivery.
    fn examine(&mut self, work: &Inspection<'_>) -> Examination;
    /// Reassess after an examination or update against the committed state.
    fn decide(&mut self, work: &Inspection<'_>) -> Decision;
    /// Submit only the admitted request; uncertainty is an outcome, not permission to repeat.
    fn update(&mut self, work: &Inspection<'_>, request: Uuid) -> Outcome;
    /// Enqueue a one-way output without waiting for a reply.
    fn emit(&mut self, work: &Inspection<'_>, output: Output);
}

struct PrimarySelection {
    due: Vec<Due>,
    epic_groups: std::collections::BTreeSet<(Uuid, String)>,
    child_subjects: std::collections::BTreeSet<(Uuid, String, u64)>,
}

fn hint_sequences(trigger: &Trigger) -> Result<std::collections::BTreeMap<(String, Scope), u64>, Error> {
    let mut hints = std::collections::BTreeMap::new();
    for event in &trigger.hints {
        let key = serde_json::to_string(&Run::parse(&event.key)?)?;
        let value = hints.entry((key, event.scope)).or_insert(event.sequence);
        *value = (*value).max(event.sequence);
    }
    Ok(hints)
}

fn retry_open(record: &Record, now: u64) -> bool {
    record.retry_after.is_none_or(|at| at <= now)
        && record.ministration.as_ref().and_then(|m| m.retry_at).is_none_or(|at| at <= now)
}

fn primary_selection(
    rows: &[(String, Scope, Record)],
    hints: &std::collections::BTreeMap<(String, Scope), u64>,
    trigger: &Trigger,
    now: u64,
) -> Result<PrimarySelection, Error> {
    let mut out = PrimarySelection { due: Vec::new(), epic_groups: Default::default(), child_subjects: Default::default() };
    for (key, scope, record) in rows {
        let prior = record.cadence.as_ref().and_then(|c| c.hint);
        let hint = hints.get(&(key.clone(), *scope)).copied().filter(|id| Some(*id) > prior);
        let available = record.deferred && !trigger.pending;
        if retry_open(record, now) && (available || record.plan.due <= now || hint.is_some()
            || (trigger.resume && (record.resume_due() || matches!(scope, Scope::Epic | Scope::Child)))) {
            let run: Run = serde_json::from_str(key)?;
            if *scope == Scope::Epic { out.epic_groups.insert((run.run, run.repository.clone())); }
            if *scope == Scope::Child {
                out.child_subjects.insert((run.run, run.repository.clone(), run.subject));
            }
            out.due.push(Due { run, scope: *scope, pending: trigger.pending, revision: record.revision, hint });
        }
    }
    Ok(out)
}

fn append_group_children(
    rows: &[(String, Scope, Record)],
    trigger: &Trigger,
    now: u64,
    out: &mut PrimarySelection,
) -> Result<(), Error> {
    for (key, scope, record) in rows {
        if *scope != Scope::Child || record.holds.contains(&Scope::Child) || !retry_open(record, now) {
            continue;
        }
        let run: Run = serde_json::from_str(key)?;
        if out.epic_groups.contains(&(run.run, run.repository.clone()))
            && out.child_subjects.insert((run.run, run.repository.clone(), run.subject))
        {
            out.due.push(Due { run, scope: *scope, pending: trigger.pending, revision: record.revision, hint: None });
        }
    }
    Ok(())
}

pub(super) struct ResultAt {
    pub observed: u64,
    examination: Examination,
    hint: Option<u64>,
}

impl Record {
    fn resume_due(&self) -> bool {
        self.pending().is_some() || self.delivery.as_ref().is_some_and(|d| {
            d.active()
                || (d.remaining > 0 && d.state != DeliveryState::Finished
                    && self.last_pr.as_ref().is_none_or(|pr| pr.matter == Some(d.remembrance)))
        })
    }

    fn interval(&self, scope: Scope, run: &Run, result: &Examination) -> u64 {
        let last = self.cadence.as_ref().map_or(0, |c| c.interval);
        if matches!(result.evidence, Event::Failed(_) | Event::ReadLimited(_)) {
            return if self.failure.is_some() { last.saturating_mul(2).clamp(30_000, 1_800_000) } else { 30_000 };
        }
        if run.workflow == "embark" || scope == Scope::Epic {
            return 600_000;
        }
        let pending_ci = matches!(&result.evidence, Event::PullRequest(pr, _)
            if pr.ci == Some(crate::examination::CiAssessment::Pending));
        if pending_ci || scope == Scope::Ci || matches!(self.plan.next, Step::WaitCi)
            || result.changed || self.failure.is_some() || !self.recheck.is_empty() {
            return 120_000;
        }
        last.saturating_mul(2).clamp(120_000, 1_800_000)
    }

    pub(super) fn reschedule(&mut self, result: ResultAt, scope: Scope, run: &Run) -> Result<(), Error> {
        let ResultAt { observed, examination, hint } = result;
        if !matches!(examination.evidence, Event::Examined { .. } | Event::PullRequest(..) | Event::ReadLimited(_) | Event::Failed(_) | Event::VerificationExhausted) {
            return Err(Error::Invalid);
        }
        let interval = self.interval(scope, run, &examination);
        let mut due = observed.saturating_add(interval);
        let early = self.plan.due > observed && self.plan.due <= due;
        if early {
            due = self.plan.due;
        }
        // A hint or resume that leaves the timer in place did not consume a
        // polling interval. Still reset on change, recovery or a new gap.
        let failed = matches!(examination.evidence, Event::Failed(_) | Event::ReadLimited(_));
        let preserve = early && self.failure.is_some() == failed
            && (failed || (!examination.changed && self.recheck.is_empty()));
        if let Some(earlier) = examination.earlier {
            due = due.min(earlier);
        }
        let verified = matches!(examination.reconciled, Some((_, Outcome::Verified)));
        if let Some((id, outcome)) = examination.reconciled {
            self.apply(Event::UpdateResult(id, outcome), observed, scope)?;
        }
        self.apply(examination.evidence, observed, scope)?;
        due = self.after_update(verified, observed, due);
        self.deferred = false;
        if let Some(retry) = self.delivery.as_ref().and_then(|d| d.retry_at).filter(|at| *at > observed) {
            due = due.min(retry);
        }
        self.plan.due = due.max(self.retry_after.unwrap_or_default());
        let cadence = self.cadence.get_or_insert_default();
        if !preserve {
            cadence.interval = interval;
        }
        cadence.hint = hint.or(cadence.hint);
        Ok(())
    }
}

impl Store<'_> {
    fn active(&self, mut visit: impl FnMut(String, Scope, Record) -> Result<(), Error>) -> Result<(), Error> {
        let db = match self.open(false, true) {
            Err(Error::File(e)) if e.kind() == ErrorKind::NotFound => return Ok(()),
            result => result?,
        };
        let shared = self.attach_updates(&db, true)?;
        let mut query = db.prepare("SELECT run, responsibility, record FROM obligations
            WHERE NOT EXISTS (SELECT 1 FROM stops WHERE
              json_extract(stops.run,'$.run')=json_extract(obligations.run,'$.run')
              AND json_extract(stops.run,'$.workflow')=json_extract(obligations.run,'$.workflow')
              AND json_extract(stops.run,'$.repository')=json_extract(obligations.run,'$.repository'))
            AND json_extract(record,'$.discharged') IS NULL ORDER BY run,responsibility")?;
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            let scope = serde_json::from_str(&row.get::<_, String>(1)?)?;
            let mut record: Record = serde_json::from_str(&row.get::<_, String>(2)?)?;
            if !record.holds.contains(&scope) {
                let key: String = row.get(0)?;
                if shared {
                    ministration::invalidate(&db, &serde_json::from_str(&key)?, scope, &mut record, false)?;
                }
                visit(key, scope, record)?;
            }
        }
        Ok(())
    }

    /// Selects local work without performing or recording an examination.
    pub fn select(&self, trigger: &Trigger, now: u64) -> Result<Vec<Due>, Error> {
        let hints = hint_sequences(trigger)?;
        let mut rows = Vec::new();
        self.active(|key, scope, record| {
            rows.push((key, scope, record));
            Ok(())
        })?;
        let mut selection = primary_selection(&rows, &hints, trigger, now)?;
        append_group_children(&rows, trigger, now, &mut selection)?;
        Ok(selection.due)
    }

    /// Returns the earliest remaining actionable deadline, including concurrent changes.
    pub fn deadline(&self) -> Result<Option<u64>, Error> {
        let mut next = None;
        self.active(|_, _, record| {
            let retry = record.ministration.as_ref().and_then(|m| m.retry_at);
            let due = record.plan.due.max(record.retry_after.max(retry).unwrap_or_default());
            next = Some(due.min(next.unwrap_or(u64::MAX)));
            Ok(())
        })?;
        Ok(next)
    }

    /// Serializes passes per lineage, without blocking control transactions during reads.
    pub fn consider(&self, trigger: &Trigger, consumer: &mut impl Consumer) -> Result<Option<u64>, Error> {
        match self.open(false, true) {
            Err(Error::File(e)) if e.kind() == ErrorKind::NotFound => return Ok(None),
            result => drop(result?),
        }
        // flock is independent of SQLite's POSIX byte-range locks. Process exit
        // releases it even on abrupt disconnect; there is no durable work queue.
        let lease = File::open(self.path())?;
        lease.lock()?;
        if trigger.resume {
            self.withdraw_unsent(consumer.now())?;
        }
        let mut selected = self.select(trigger, consumer.now())?;
        // Currency can invalidate CI and review revisions, including work not
        // initially due. Re-select siblings only after an actual head change.
        let mut changed_head = false;
        for due in selected.iter().filter(|d| d.scope == Scope::Currency) {
            changed_head |= self.process_selected(due, consumer)?;
        }
        if changed_head {
            selected = self.select(trigger, consumer.now())?;
        }
        for due in selected.iter().filter(|d| d.scope != Scope::Currency) {
            self.process_selected(due, consumer)?;
        }
        self.deadline()
    }

    fn process_selected(&self, due: &Due, consumer: &mut impl Consumer) -> Result<bool, Error> {
        match self.process(due, due.revision, consumer) {
            Err(Error::Stale | Error::Ended | Error::Fenced | Error::StorageFenced) => Ok(false),
            result => result,
        }
    }

    fn process(&self, due: &Due, revision: u64, consumer: &mut impl Consumer) -> Result<bool, Error> {
        let mut current = self.current(due, revision, consumer.now())?;
        let pending = current.record.ministration.as_ref().filter(|m| current.unresolved.is_some() && m.basis.is_some());
        let examination = if pending.is_some_and(Ministration::exhausted) {
            Examination { evidence: Event::VerificationExhausted, changed: false, earlier: None, reconciled: None }
        } else {
            if pending.is_some() {
                current = self.record(&due.run, due.scope, revision, Event::VerifyUpdate, consumer.now())?;
            }
            consumer.examine(&current)
        };
        let verified = matches!(examination.reconciled, Some((_, Outcome::Verified)));
        let result = ResultAt { examination, observed: consumer.now(), hint: due.hint };
        let fresh = self.schedule(&due.run, due.scope, current.record.revision, result)?;
        if verified {
            self.output(due, fresh.record.revision, Output::OperatorNotice, consumer)?;
            return Ok(true);
        }
        self.decide(due, &current, &fresh, consumer)
    }

    fn decide(&self, due: &Due, current: &Inspection<'_>, fresh: &Inspection<'_>, consumer: &mut impl Consumer) -> Result<bool, Error> {
        if let Some(id) = fresh.record.update_escalation() {
            self.output(due, fresh.record.revision, Output::Remembrance(id), consumer)?;
            return Ok(false);
        }
        if fresh.record.failure.is_some() {
            if current.record.failure.is_none() {
                self.output(due, fresh.record.revision, Output::CoverageGap, consumer)?;
            }
            return Ok(false);
        }
        match consumer.decide(fresh) {
            Decision::Wait => (),
            Decision::Defer => {
                self.record(&due.run, due.scope, fresh.record.revision, Event::DeferDelivery, consumer.now())?;
            }
            Decision::Emit(output) => self.output(due, fresh.record.revision, output, consumer)?,
            Decision::Update(id) => return self.update(due, fresh.record.revision, id, consumer),
        }
        Ok(false)
    }

    fn current<'a>(&'a self, due: &'a Due, revision: u64, now: u64) -> Result<Inspection<'a>, Error> {
        let work = self.execute(&due.run, due.scope, Command::Inspect {}, now)?;
        if work.stopped || work.record.discharged.is_some() || work.record.holds.contains(&due.scope) {
            return Err(Error::Ended);
        }
        if work.record.revision != revision {
            return Err(Error::Stale);
        }
        Ok(work)
    }

    fn update(&self, due: &Due, revision: u64, id: Uuid, consumer: &mut impl Consumer) -> Result<bool, Error> {
        let admitted = self.record(&due.run, due.scope, revision, Event::BeginUpdate(id), consumer.now())?;
        let outcome = consumer.update(&admitted, id);
        let observed = consumer.now();
        let rejected = outcome == Outcome::Rejected;
        let result = self.record(
            &due.run, due.scope, admitted.record.revision, Event::UpdateResult(id, outcome), observed,
        );
        // A stop or hold can race an authoritative rejection. Account for
        // that non-effect by ID, without reviving work or acting on stale facts.
        if rejected && matches!(result, Err(Error::Stale)) {
            let current = self.execute(&due.run, due.scope, Command::Inspect {}, observed)?;
            self.record(&due.run, due.scope, current.record.revision, Event::UpdateResult(id, Outcome::Rejected), observed)?;
            return Ok(false);
        }
        let fresh = result?;
        if fresh.unresolved.is_some() {
            return self.process(due, fresh.record.revision, consumer);
        }
        if let Some(matter) = fresh.record.update_escalation() {
            self.output(due, fresh.record.revision, Output::Remembrance(matter), consumer)?;
        } else if let Decision::Emit(output) = consumer.decide(&fresh) {
            self.output(due, fresh.record.revision, output, consumer)?;
        }
        Ok(false)
    }

    fn output(&self, due: &Due, revision: u64, output: Output, consumer: &mut impl Consumer) -> Result<(), Error> {
        let work = match output {
            Output::Remembrance(id) => {
                let now = consumer.now();
                let request = if due.pending { Err(Error::Busy) } else {
                    self.record(&due.run, due.scope, revision, Event::BeginDelivery(id), now)
                };
                match request {
                    Err(Error::Busy) => {
                        self.record(&due.run, due.scope, revision, Event::DeferDelivery, now)?;
                        return Ok(());
                    }
                    other => other?,
                }
            }
            _ => self.current(due, revision, consumer.now())?,
        };
        consumer.emit(&work, output);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn group_children_deduplicate_by_run_repository_and_subject() {
        let uuid_a = Uuid::from_u128(11);
        let uuid_b = Uuid::from_u128(12);
        let mk = |run_id: Uuid, repo: &str, subject: u64, scope: Scope, due: u64| {
            let run = Run { workflow: "embark".into(), repository: repo.into(), subject, run: run_id };
            (serde_json::to_string(&run).unwrap(), scope, Record::new(Authority::Observe, Plan { next: Step::Examine, due }))
        };
        let rows = vec![
            mk(uuid_a, "host/acme/widgets", 7, Scope::Epic, 1),
            mk(uuid_b, "host/other/widgets", 7, Scope::Epic, 1),
            mk(uuid_a, "host/acme/widgets", 23, Scope::Child, 50_000),
            mk(uuid_b, "host/other/widgets", 23, Scope::Child, 50_000),
        ];
        let trigger = Trigger::default();
        let mut selection = primary_selection(&rows, &Default::default(), &trigger, 100).unwrap();
        assert_eq!(selection.due.len(), 2, "only the two epics are initially due");
        append_group_children(&rows, &trigger, 100, &mut selection).unwrap();
        assert_eq!(selection.due.len(), 4, "both non-due sibling #23 rows added despite matching subject number");
    }

    #[test]
    fn unresolved_delivery_requires_revalidation_but_spent_budget_does_not() {
        let mut record = Record::new(Authority::Observe, Plan { next: Step::WaitReview, due: 100 });
        let message = Uuid::from_u128(1);
        for attempt in 1..=5 {
            let now = attempt * 60_000;
            record.apply(Event::Examined { blockers: None, attention: Some(Attention::Review), completion: None }, now, Scope::Review).unwrap();
            record.apply(Event::BeginDelivery(message), now, Scope::Review).unwrap();
            assert!(record.resume_due());
            record.apply(
                Event::DeliveryResult(message, DeliveryState::Interrupted), now, Scope::Review,
            ).unwrap();
            assert_eq!(record.resume_due(), attempt < 5);
        }
    }
}
