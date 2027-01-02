use super::*;

/// Identifies one attempt, independent of the Omp session that serves it.
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Ticket {
    pub(super) run: Run,
    pub(super) scope: Scope,
    remembrance: Uuid,
    revision: u64,
}

impl Ticket {
    /// Captures the committed running revision, not the preceding examination.
    pub fn new(work: &Inspection<'_>, remembrance: Uuid) -> Self {
        Self { run: work.run.clone(), scope: work.responsibility, remembrance, revision: work.record.revision }
    }
}

/// Observations from the bound native extension, never tool arguments.
#[derive(Deserialize)]
#[serde(rename_all = "kebab-case", deny_unknown_fields, tag = "event")]
pub enum Native {
    Dispatch { pending: bool },
    /// Cancel only a reservation for which Rust has not returned send permission.
    Withdraw,
    Refused,
    Admission,
    Terminal { reason: Option<String> },
}

impl Delivery {
    pub(super) fn active(&self) -> bool {
        matches!(self.state, DeliveryState::Running | DeliveryState::Queued | DeliveryState::Admitted)
    }

    fn finish(&mut self, state: DeliveryState, now: u64) {
        self.ended = Some(now);
        if state != DeliveryState::Finished && self.remaining > 0 {
            self.retry_at = Some(now.saturating_add(5_000 << (self.attempts - 1)));
        }
        self.state = state;
    }

    fn transition(&mut self, state: DeliveryState, now: u64) -> Result<(), Error> {
        use DeliveryState::*;
        match (&self.state, &state) {
            (Running, Queued) => self.state = state,
            (Running | Queued, Admitted) => {
                self.admitted = Some(now);
                self.state = state;
            }
            (Running | Queued, Rejected | Interrupted) | (Admitted, Interrupted | Finished) => self.finish(state, now),
            _ => return Err(Error::Fenced),
        }
        Ok(())
    }
}

impl Record {
    pub(super) fn begin_delivery(&mut self, remembrance: Uuid, now: u64) -> Result<(), Error> {
        let escalation = self.update_escalation() == Some(remembrance);
        if !escalation && !self.actionable() {
            return Err(Error::Fenced);
        }
        let mut attempts = 0;
        if let Some(last) = &self.delivery {
            if last.active() || self.retired.contains(&remembrance) {
                return Err(Error::Fenced);
            }
            if last.remembrance == remembrance {
                let due = last.retry_at.ok_or(Error::Fenced)?;
                if last.remaining == 0 || last.attempts >= 5 || due > now
                    || (!escalation && self.last_success.is_none_or(|at| at < due)) {
                    return Err(Error::Fenced);
                }
                attempts = last.attempts;
            } else {
                self.retired.insert(last.remembrance);
            }
        }
        self.delivery = Some(Delivery {
            remembrance, revision: self.revision + 1, state: DeliveryState::Running,
            started: now, attempts: attempts + 1, remaining: 4 - attempts,
            admitted: None, ended: None, retry_at: None,
        });
        Ok(())
    }

    pub(super) fn delivery_result(&mut self, id: Uuid, state: DeliveryState, now: u64) -> Result<(), Error> {
        let attempt = self.delivery.as_mut().filter(|d| d.remembrance == id).ok_or(Error::Fenced)?;
        attempt.transition(state, now)?;
        if let Some(at) = attempt.retry_at {
            self.plan.due = self.plan.due.min(at);
        }
        Ok(())
    }

    // Adoption withdraws only an unsubmitted reservation; submitted turns are uncertain.
    pub(super) fn withdraw_for_transfer(&mut self, now: u64) -> Result<(), Error> {
        let Some(attempt) = self.delivery.as_ref() else { return Ok(()) };
        match attempt.state {
            DeliveryState::Running => self.delivery_result(attempt.remembrance, DeliveryState::Rejected, now),
            DeliveryState::Queued | DeliveryState::Admitted => Err(Error::Busy),
            _ => Ok(()),
        }
    }

    fn actionable(&self) -> bool {
        self.pending().is_none() && self.failure.is_none() && self.completion.is_none()
    }

    fn allowed(&self, scope: Scope) -> bool {
        self.permit(scope).is_ok() && self.permit(Scope::Delivery).is_ok()
            && self.discharged.is_none()
            && (self.update_escalation().is_some_and(|id| self.delivery.as_ref().is_some_and(|d| d.remembrance == id))
                || self.actionable())
    }

    pub(super) fn observe(&mut self, ticket: &Ticket, event: Native, stopped: bool, now: u64) -> Result<(), Error> {
        use DeliveryState::*;
        let attempt = self.delivery.as_ref().filter(|d| d.remembrance == ticket.remembrance
            && d.revision == ticket.revision && d.active()).ok_or(Error::Stale)?;
        let next = match event {
            Native::Dispatch { pending } if attempt.state == Running => {
                if pending || stopped || self.revision != ticket.revision || !self.allowed(ticket.scope) {
                    Rejected
                } else {
                    Queued
                }
            }
            Native::Withdraw if attempt.state == Running => Rejected,
            Native::Refused if attempt.state == Queued => Rejected,
            Native::Admission if attempt.state == Queued => Admitted,
            Native::Terminal { reason: Some(reason) } if attempt.state == Admitted => match reason.as_str() {
                "stop" => Finished,
                "aborted" | "error" | "length" => Interrupted,
                _ => return Err(Error::Fenced),
            },
            _ => return Err(Error::Fenced),
        };
        self.delivery_result(ticket.remembrance, next, now)
    }
}

impl Store<'_> {
    // Only Dispatch can release text, and it first commits Queued. If it
    // races this withdrawal exactly one transaction wins. Never withdraw a
    // possibly submitted copy, even when the session lease has expired.
    pub(super) fn withdraw_unsent(&self, now: u64) -> Result<(), Error> {
        use rusqlite::OptionalExtension;
        let db = self.open(false, true)?;
        let row: Option<(String, String, String)> = db.query_row(
            "SELECT run,responsibility,json_extract(record,'$.delivery') FROM obligations
             WHERE json_extract(record,'$.delivery.state')='running' LIMIT 1",
            [], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        ).optional()?;
        if let Some((run, scope, saved)) = row {
            let delivery: Delivery = serde_json::from_str(&saved)?;
            if delivery.revision == 0 {
                return Ok(());
            }
            let ticket = Ticket {
                run: serde_json::from_str(&run)?, scope: serde_json::from_str(&scope)?,
                remembrance: delivery.remembrance, revision: delivery.revision,
            };
            match self.native(&ticket, Native::Withdraw, now) {
                Ok(_) | Err(Error::Stale | Error::Fenced) => (),
                Err(error) => return Err(error),
            }
        }
        Ok(())
    }

    /// Replays only native observations that match an outstanding attempt.
    /// A journal record can be older than the store or belong to a fork.
    pub fn reconcile(&self, ticket: &Ticket, event: Native, now: u64) -> Result<(), Error> {
        if !matches!(event, Native::Admission | Native::Terminal { .. } | Native::Refused) {
            return Err(Error::Invalid);
        }
        match self.native(ticket, event, now) {
            Ok(_) | Err(Error::Missing | Error::Stale | Error::Fenced) => Ok(()),
            Err(error) => Err(error),
        }
    }

    /// Rechecks the attempt before queueing. Later callbacks can settle only that
    /// attempt, including after a concurrent control change or examination.
    pub fn native(&self, ticket: &Ticket, event: Native, now: u64) -> Result<Option<String>, Error> {
        let work = self.native_event(ticket, event, now)?;
        if !matches!(work.record.delivery.as_ref().map(|d| &d.state), Some(DeliveryState::Queued)) {
            return Ok(None);
        }
        let (repo, subject) = ticket.run.subject();
        if work.responsibility == Scope::Epic {
            let mut children = self.uncovered_child_numbers(&ticket.run)?;
            if let Some(notice) = &work.record.coverage_notice
                && !notice.targets.is_empty()
                && work.record.delivery.as_ref().is_some_and(|d| d.remembrance == notice.id)
            {
                children.retain(|n| notice.targets.contains(n));
            }
            if children.is_empty() {
                // Dispatch already committed Queued: explicitly refuse the queued attempt
                // so no active delivery strands later coordinator wakes.
                return self.native(ticket, Native::Refused, now);
            }
            let (quiet, free): (Vec<_>, Vec<_>) = children.into_iter().partition(|n|
                work.record.coverage_notice.as_ref().is_some_and(|notice| notice.quiet_since.contains_key(n)));
            let list = |numbers: &[u64]| numbers.iter().map(u64::to_string).collect::<Vec<_>>().join(", #");
            let mut text = format!("{repo}#{subject}: epic coverage needs coordinator attention (no automatic dispatch).");
            if !free.is_empty() {
                text.push_str(&format!(" Uncovered child(ren) #{} (runnable, unassigned, capacity free).", list(&free)));
            }
            if !quiet.is_empty() {
                text.push_str(&format!(" Running worker(s) for #{} quiet for at least ten minutes. Inspect current progress and active work now; recover confirmed stalls in the same session. Silence alone is not termination or authority to replace a writer.", list(&quiet)));
            }
            return Ok(Some(text));
        }
        if let Some(id) = work.record.update_escalation() {
            let reason = if work.unresolved.is_some() {
                "outcome unknown after verification; reconcile before any further write"
            } else {
                "rejected on all attempts; inspect the rejection before retrying"
            };
            return Ok(Some(format!("{repo}#{subject}: branch update {id} {reason}.")));
        }
        let reason = match work.record.attention {
            Some(Attention::CiFailure) => "CI failed",
            Some(Attention::Behind) => "The branch is behind its base",
            Some(Attention::Conflict) => "The branch has a conflict",
            Some(Attention::Stalled) => "Work has stalled",
            Some(Attention::Review) => "Review needs attention",
            Some(Attention::Exhausted) => "The retry budget is exhausted",
            None => "The obligation needs attention",
        };
        Ok(Some(format!("{repo}#{subject}: {reason}.")))
    }

    fn uncovered_child_numbers(&self, epic_run: &Run) -> Result<Vec<u64>, Error> {
        let mut numbers = Vec::new();
        let db = self.open(false, true)?;
        let mut query = db.prepare("SELECT run, record FROM obligations WHERE responsibility = ?1")?;
        let rows = query.query_map([serde_json::to_string(&Scope::Child)?], |row| {
            Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
        })?;
        for row in rows {
            let (run_json, rec_json) = row?;
            let run: Run = serde_json::from_str(&run_json)?;
            let rec: Record = serde_json::from_str(&rec_json)?;
            if run.run == epic_run.run && run.workflow == epic_run.workflow
                && rec.attention == Some(Attention::Stalled) && rec.discharged.is_none()
                && rec.failure.is_none() && !crate::epic::child_held(&rec.holds)
            {
                numbers.push(run.subject);
            }
        }
        numbers.sort_unstable();
        numbers.dedup();
        Ok(numbers)
    }

    /// A queued copy is not admission. Check controls once more when Omp builds
    /// the conversation, including after a stop while waiting behind user input.
    pub fn context(&self, ticket: &Ticket, now: u64) -> Result<Context, Error> {
        let work = self.execute(&ticket.run, ticket.scope, Command::Inspect {}, now)?;
        let record = &work.record;
        let attempt = record.delivery.as_ref().filter(|d| d.revision == ticket.revision
            && d.remembrance == ticket.remembrance).ok_or(Error::Stale)?;
        let queued = attempt.state == DeliveryState::Queued;
        let include = !work.stopped && record.allowed(ticket.scope)
            && ((queued && record.revision == ticket.revision + 1) || attempt.state == DeliveryState::Admitted);
        Ok(Context { include, refuse: queued && !include })
    }
}

#[derive(Serialize)]
/// Distinguishes refusal before admission from hiding a prior message.
pub struct Context {
    /// Omp may include this message in the provider context.
    pub include: bool,
    /// Settle an excluded queued copy, never an admitted turn.
    pub refuse: bool,
}
