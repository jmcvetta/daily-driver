use super::*;
use rusqlite::{Connection, Transaction, params};

const MAX_SUBMISSIONS: u8 = 3;
const MAX_CHECKS: u8 = 5;

fn valid_commit(value: &str) -> bool {
    value.len() == 40 && value.bytes().all(|b| b.is_ascii_hexdigit())
}

/// Immutable expected head and target used for reconciliation, not a cached answer.
#[derive(Debug, Serialize, Deserialize, PartialEq)]
pub struct UpdateBasis {
    /// PR head before admission.
    pub head: String,
    /// Source branch in the target repository.
    pub source: String,
    /// Target ref at admission.
    pub base: String,
    /// Live target commit bracketed around the comparison.
    pub tip: String,
}

impl UpdateBasis {
    /// Extract a clean, behind, same-repository comparison only.
    pub fn from_pr(pr: &PrEvidence) -> Option<Self> {
        let currency = pr.currency.as_ref()?;
        let source = pr.source.as_ref()?;
        if currency.merge_conflict || currency.includes_base || source == &pr.base
            || pr.state != crate::examination::PrLifecycle::Open
            || !valid_commit(&pr.head) || !valid_commit(&currency.base_tip)
            || pr.base.chars().any(char::is_control) || source.chars().any(char::is_control) {
            return None;
        }
        Some(Self { head: pr.head.clone(), source: source.clone(), base: pr.base.clone(), tip: currency.base_tip.clone() })
    }
}

/// Native UI submission is informational, never a reason to repeat a notice.
#[derive(Debug, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Display {
    Submitted,
    Failed,
    Unavailable,
}

/// One-way text for the operator and correlation data for the native UI result.
#[derive(Serialize)]
pub struct Notice {
    text: String,
    run: Run,
    request: Uuid,
    revision: u64,
}

impl Notice {
    /// Attribute neither authorship nor a commit count to the verified ancestry.
    pub fn verified(work: &Inspection<'_>) -> Option<Self> {
        let attempt = work.record.ministration.as_ref()?;
        let basis = attempt.basis.as_ref()?;
        let (repo, number) = work.run.subject();
        (attempt.outcome == Outcome::Verified).then(|| Self {
            text: format!("{repo}#{number}: branch includes the examined tip of {}.", basis.base),
            run: work.run.clone(), request: attempt.request, revision: work.record.revision,
        })
    }
}

impl Ministration {
    /// Whether automatic work has ended for this unresolved or rejected request.
    pub fn exhausted(&self) -> bool {
        match self.outcome {
            Outcome::Rejected => self.submissions >= MAX_SUBMISSIONS,
            Outcome::Pending | Outcome::Unknown => self.checks >= MAX_CHECKS,
            Outcome::Verified => false,
        }
    }
}

impl Record {
    pub(super) fn begin_update(&mut self, request: Uuid, scope: Scope, now: u64) -> Result<(), Error> {
        self.permit(Scope::Currency)?;
        if scope != Scope::Currency || self.authority != Authority::CleanBranchUpdate || self.pending().is_some()
            || self.failure.is_some() || self.completion.is_some() {
            return Err(Error::Fenced);
        }
        let basis = self.last_pr.as_deref().and_then(UpdateBasis::from_pr);
        if self.last_pr.is_some() && basis.is_none() { return Err(Error::Fenced); }
        let prior = self.ministration.as_ref().filter(|m| m.outcome == Outcome::Rejected);
        if prior.is_some_and(|m| m.exhausted() || m.retry_at.is_some_and(|at| at > now)) {
            return Err(Error::Fenced);
        }
        self.ministration = Some(Ministration {
            request, basis, started: now, outcome: Outcome::Pending, observed: None,
            submissions: prior.map_or(1, |m| m.submissions + 1), checks: 0, retry_at: None,
            display: None, verified_head: None,
        });
        Ok(())
    }

    pub(super) fn reserve_check(&mut self, now: u64) -> Result<(), Error> {
        if self.holds.contains(&Scope::Currency) { return Err(Error::Fenced); }
        let m = self.ministration.as_mut().ok_or(Error::Fenced)?;
        if !matches!(m.outcome, Outcome::Pending | Outcome::Unknown) || m.exhausted()
            || m.retry_at.is_some_and(|at| at > now) { return Err(Error::Fenced); }
        m.checks += 1;
        self.plan.due = now.saturating_add(5_000 << (m.checks - 1));
        m.retry_at = Some(self.plan.due);
        Ok(())
    }

    pub(super) fn update_result(&mut self, request: Uuid, outcome: Outcome, now: u64) -> Result<(), Error> {
        if self.pending() != Some(request) { return Err(Error::Fenced); }
        let m = self.ministration.as_mut().ok_or(Error::Fenced)?;
        m.outcome = outcome;
        m.observed = Some(now);
        if m.outcome == Outcome::Verified {
            m.retry_at = None;
        } else if m.outcome == Outcome::Rejected && m.basis.is_some() {
            if m.exhausted() {
                self.attention = Some(Attention::Exhausted);
            } else {
                self.plan.due = now.saturating_add(5_000 << (m.submissions - 1));
                m.retry_at = Some(self.plan.due);
            }
        }
        Ok(())
    }

    pub(super) fn displayed(&mut self, request: Uuid, status: Display) -> Result<(), Error> {
        let m = self.ministration.as_mut().filter(|m| m.request == request && m.outcome == Outcome::Verified
            && m.display.is_none()).ok_or(Error::Fenced)?;
        m.display = Some(status);
        Ok(())
    }

    pub(super) fn after_update(&mut self, verified: bool, observed: u64, due: u64) -> u64 {
        let Some(attempt) = self.ministration.as_mut().filter(|m| m.basis.is_some()) else { return due };
        if verified {
            attempt.verified_head = self.last_pr.as_ref().map(|pr| pr.head.clone());
            if self.last_pr.as_ref().and_then(|pr| pr.currency.as_ref()).is_some_and(|c| !c.includes_base) {
                return observed;
            }
        } else if attempt.exhausted() && (attempt.outcome != Outcome::Rejected || matches!(self.attention, Some(Attention::Behind))) {
            self.attention = Some(Attention::Exhausted);
            attempt.retry_at = None;
        } else if let Some(at) = attempt.retry_at.filter(|at| *at > observed) {
            return at;
        }
        due
    }

    pub(super) fn update_escalation(&self) -> Option<Uuid> {
        self.ministration.as_ref().filter(|m| m.exhausted() && matches!(self.attention, Some(Attention::Exhausted)))
            .map(|m| m.request)
    }
}

// One private uniqueness constraint spans agent stores. ATTACH with rollback
// journals commits the exclusion and the obligation together, including on crash.
impl Store<'_> {
    pub(super) fn attach_updates(&self, db: &Connection) -> Result<(), Error> {
        let path = self.path().with_file_name("updates.sqlite");
        Self::check_database(&path, true)?;
        db.execute("ATTACH DATABASE ? AS updates", [path.to_str().ok_or(Error::Invalid)?])?;
        db.execute_batch("CREATE TABLE IF NOT EXISTS updates.active (
            repository TEXT NOT NULL, subject INTEGER NOT NULL, PRIMARY KEY(repository, subject))")?;
        Ok(())
    }
}

pub(super) fn coordinate(tx: &Transaction<'_>, run: &Run, scope: Scope, prior: Option<Uuid>, record: &Record)
    -> Result<(), Error> {
    if scope != Scope::Currency || prior == record.pending() { return Ok(()); }
    let (repo, number) = run.subject();
    let number = i64::try_from(number).map_err(|_| Error::Invalid)?;
    if prior.is_none() {
        if run.workflow != "pr" || tx.execute("INSERT OR IGNORE INTO updates.active VALUES (?,?)", params![repo,number])? != 1 {
            return Err(Error::Fenced);
        }
    } else {
        tx.execute("DELETE FROM updates.active WHERE repository=? AND subject=?", params![repo,number])?;
        let Some(head) = record.ministration.as_ref().and_then(|m| m.verified_head.as_ref()) else { return Ok(()) };
        // Keep the prior feedback digest to detect new findings. Invalidate all
        // head-dependent conclusions even if the sibling's next read fails.
        tx.execute("UPDATE obligations SET record=json_set(record,
            '$.revision',json_extract(record,'$.revision')+1,'$.plan.due',0,
            '$.last_success',null,'$.last_pr.ci',null,'$.last_pr.ci_digest',null,
            '$.last_pr.currency',null,'$.last_pr.matter',null,'$.attention',null,'$.maintenance_head',?)
            WHERE run=? AND responsibility IN ('\"ci\"','\"landing\"','\"review\"')
            AND json_extract(record,'$.last_pr') IS NOT NULL AND json_extract(record,'$.discharged') IS NULL",
            params![head, serde_json::to_string(run)?])?;
    }
    Ok(())
}
