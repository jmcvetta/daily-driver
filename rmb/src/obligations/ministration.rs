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
        } else if attempt.exhausted() && attempt.requires_attention(self.attention.as_ref()) {
            self.attention = Some(Attention::Exhausted);
            attempt.retry_at = None;
        } else if let Some(at) = attempt.retry_at.filter(|at| *at > observed) {
            return at;
        }
        due
    }

    pub(super) fn exhausted_request(&self) -> Option<Uuid> {
        self.ministration.as_ref().filter(|m| m.exhausted() && m.requires_attention(self.attention.as_ref()))
            .map(|m| m.request)
    }

    pub(super) fn update_escalation(&self) -> Option<Uuid> {
        self.ministration.as_ref().filter(|m| m.exhausted() && matches!(self.attention, Some(Attention::Exhausted)))
            .map(|m| m.request)
    }
}

impl Ministration {
    fn requires_attention(&self, attention: Option<&Attention>) -> bool {
        self.outcome != Outcome::Rejected || matches!(attention, Some(Attention::Behind))
    }
}

// One private uniqueness constraint spans agent stores. ATTACH with rollback
// journals commits the exclusion and the obligation together, including on crash.
impl Store<'_> {
    pub(super) fn attach_updates(&self, db: &Connection, read_only: bool) -> Result<bool, Error> {
        let path = self.path().with_file_name("updates.sqlite");
        match Self::check_database(&path, !read_only) {
            Err(Error::File(e)) if read_only && e.kind() == std::io::ErrorKind::NotFound => return Ok(false),
            result => result?,
        }
        db.execute("ATTACH DATABASE ? AS updates", [path.to_str().ok_or(Error::Invalid)?])?;
        if read_only {
            return Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema WHERE name='verified')",
                [], |row| row.get(0))?);
        }
        db.execute_batch("CREATE TABLE IF NOT EXISTS updates.active (
            repository TEXT NOT NULL, subject INTEGER NOT NULL, PRIMARY KEY(repository, subject));
            CREATE TABLE IF NOT EXISTS updates.owner_conflicts (
            repository TEXT NOT NULL, subject INTEGER NOT NULL, token TEXT NOT NULL UNIQUE,
            owner_run TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL,
            PRIMARY KEY(repository, subject));
            CREATE TABLE IF NOT EXISTS updates.owner_conflict_results (
            token TEXT PRIMARY KEY NOT NULL, repository TEXT NOT NULL, subject INTEGER NOT NULL,
            outcome TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS updates.registrations (subject TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS updates.handoffs (
            subject TEXT PRIMARY KEY, owner TEXT NOT NULL, receipt TEXT NOT NULL,
            snapshot TEXT NOT NULL, imported INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS updates.verified (
            repository TEXT NOT NULL, subject INTEGER NOT NULL, generation INTEGER NOT NULL,
            head TEXT NOT NULL, PRIMARY KEY(repository, subject))")?;
        let has_preview: bool = db.query_row(
            "SELECT EXISTS(SELECT 1 FROM pragma_table_info('owner_conflicts','updates') WHERE name='preview_id')",
            [], |row| row.get(0),
        )?;
        if !has_preview {
            db.execute_batch("ALTER TABLE updates.owner_conflicts ADD COLUMN preview_id TEXT")?;
        }
        super::store::lineage::ensure_index(db)?;
        Ok(true)
    }
}

fn latest_update(db: &Connection, run: &Run) -> Result<Option<(u64,String)>, Error> {
    use rusqlite::OptionalExtension;
    let (repo, number) = run.subject();
    let number = i64::try_from(number).map_err(|_| Error::Invalid)?;
    let latest: Option<(i64, String)> = db.query_row(
        "SELECT generation,head FROM updates.verified WHERE repository=? AND subject=?",
        params![repo,number], |row| Ok((row.get(0)?, row.get(1)?))).optional()?;
    latest.map(|(n,h)| Ok((u64::try_from(n).map_err(|_| Error::Invalid)?, h))).transpose()
}

// Project the shared generation on every read, including read-only selection.
// The next local mutation persists it; no lineage opens another owner's store.
pub(super) fn invalidate(db: &Connection, run: &Run, scope: Scope, record: &mut Record, registering: bool) -> Result<(), Error> {
    if !run.is_pr() || !matches!(scope, Scope::Ci | Scope::Review | Scope::Landing) || record.discharged.is_some() {
        return Ok(());
    }
    let Some((generation, head)) = latest_update(db, run)? else { return Ok(()) };
    let delta = generation.checked_sub(record.maintenance_generation).ok_or(Error::Fenced)?;
    record.maintenance_generation = generation;
    if registering || delta == 0 { return Ok(()); }
    record.revision += delta;
    let Some(pr) = &mut record.last_pr else { return Ok(()) };
    record.plan.due = 0;
    record.last_success = None;
    record.attention = None;
    record.maintenance_head = Some(head);
    // Preserve the feedback digest so real findings still cause delivery.
    pr.ci = None;
    pr.ci_digest = None;
    pr.currency = None;
    pr.matter = None;
    Ok(())
}

pub(super) fn coordinate(tx: &Transaction<'_>, run: &Run, scope: Scope, prior: Option<Uuid>, record: &Record)
    -> Result<(), Error> {
    if scope != Scope::Currency || prior == record.pending() { return Ok(()); }
    let (repo, number) = run.subject();
    let number = i64::try_from(number).map_err(|_| Error::Invalid)?;
    if prior.is_none() {
        let conflict_table: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema WHERE type='table' AND name='owner_conflicts')",
            [], |row| row.get(0),
        )?;
        if conflict_table {
            let reserved: bool = tx.query_row(
                "SELECT EXISTS(SELECT 1 FROM updates.owner_conflicts WHERE repository=? AND subject=?)",
                params![repo, number], |row| row.get(0),
            )?;
            if reserved { return Err(Error::Fenced); }
        }
        if run.workflow != "pr" || tx.execute("INSERT OR IGNORE INTO updates.active VALUES (?,?)", params![repo,number])? != 1 {
            return Err(Error::Fenced);
        }
    } else {
        tx.execute("DELETE FROM updates.active WHERE repository=? AND subject=?", params![repo,number])?;
        let Some(head) = record.ministration.as_ref().and_then(|m| m.verified_head.as_ref()) else { return Ok(()) };
        tx.execute("INSERT INTO updates.verified VALUES (?,?,1,?)
            ON CONFLICT(repository,subject) DO UPDATE SET generation=generation+1,head=excluded.head",
            params![repo,number,head])?;
    }
    Ok(())
}
