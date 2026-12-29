use super::{Authority, Error, Record, Run, Scope};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde::{Deserialize, Serialize};
use std::{fs::File, io::Read, path::PathBuf};
use uuid::Uuid;

/// Immutable routing metadata for one native obligation run.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    /// Routing-owned issue, absent for standalone obligations.
    pub issue: Option<u64>,
    /// Verified task worktree root for task-owned PR currency runs.
    pub worktree: Option<PathBuf>,
    /// Current branch for task-owned PR currency runs.
    pub branch: Option<String>,
}

/// Read-only projection of one bound PR currency owner.
#[derive(Debug, Serialize)]
pub struct Inspection {
    /// Canonical existing run key.
    pub key: String,
    /// Routing-owned issue number.
    pub issue: u64,
    /// Bound task worktree root.
    pub worktree: PathBuf,
    /// Bound branch.
    pub branch: String,
    /// Current durable obligation revision.
    pub revision: u64,
    /// Whether the run is stopped.
    pub stopped: bool,
    /// Durable held scopes.
    pub holds: Vec<Scope>,
    /// Durable typed authority.
    pub authority: Authority,
}

/// Read-only routing projection for any responsibility of one PR run.
#[derive(Debug, Serialize)]
pub struct OwnerRouting {
    /// Canonical existing PR run key.
    pub key: String,
    /// Routing-owned issue, absent for standalone registrations.
    pub issue: Option<u64>,
    /// Bound worktree, absent for standalone registrations.
    pub worktree: Option<PathBuf>,
    /// Bound branch, absent for standalone registrations.
    pub branch: Option<String>,
    /// Whether the run is stopped.
    pub stopped: bool,
    /// Existing currency authority, absent when currency was not registered.
    pub authority: Option<Authority>,
}

/// Result of an issue-scoped stop and its publisher-reservation status.
#[derive(Debug, Serialize)]
pub struct StopResult {
    /// Native run keys fenced by this stop.
    pub stopped: Vec<String>,
    /// Whether a shared PR publisher reservation remains unresolved.
    pub unresolved: bool,
}

/// Bounded native projection of one legacy service identity.
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LegacyServiceEvidence {
    /// Native service name.
    pub name: String,
    /// Current native state, if known.
    pub state: Option<String>,
    /// Resolved PR identities; `None` means native routing could not classify it.
    pub repositories: Vec<Option<String>>,
}

/// Native inputs for an atomic owner registration.
pub struct Registration {
    /// Obligation responsibility.
    pub responsibility: Scope,
    /// Authorized operation class.
    pub authority: Authority,
    /// Initial scheduling plan.
    pub plan: super::Plan,
    /// Observation timestamp.
    pub now: u64,
    /// Register all PR responsibilities together.
    pub pr_coverage: bool,
    /// Required CI workflow names.
    pub workflows: Vec<String>,
    /// Git common directory for legacy pending-state inspection.
    pub legacy_common: Option<PathBuf>,
    /// Native legacy service inventory.
    pub legacy_services: Option<Vec<LegacyServiceEvidence>>,
    /// Issue stop generation observed before final native ownership verification.
    pub generation: Option<u64>,
}

/// Publisher completion state for a shared PR reservation.
#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum ConflictOutcome {
    /// The publisher proves no external request was admitted.
    NoWrite,
    /// The publisher verified successful completion.
    Completed,
    /// The external outcome is uncertain and remains fenced.
    Unknown,
}

impl super::Store<'_> {
    /// Registers an obligation and its immutable owner binding atomically.
    pub fn owner_register<'r>(&'r self, run: &'r Run, binding: &Binding, registration: Registration) -> Result<super::Inspection<'r>, Error> {
        let Registration { responsibility: scope, authority, plan, now, pr_coverage, workflows, legacy_common, legacy_services, generation } = registration;
        validate_binding(binding)?;
        validate_scope_for_run(run, scope)?;
        validate_binding_for_run(run, binding)?;
        let _legacy_guard = legacy_registration_guard(run, legacy_common, legacy_services.as_deref())?;
        validate_authority(scope, &authority)?;
        if pr_coverage {
            if scope != Scope::Currency || authority != Authority::CleanBranchUpdate { return Err(Error::Invalid); }
            return self.owner_register_pr_coverage(run, binding, plan, workflows, now, generation);
        }
        if workflows.len() > 32 || workflows.iter().any(|w| w.is_empty() || w.len() > 200 || w.chars().any(char::is_control))
            || !workflows.is_empty() && !(matches!(scope, Scope::Ci | Scope::Landing) || run.standalone_review())
        {
            return Err(Error::Invalid);
        }
        self.transact_with_binding(run, scope, super::store::Operation::Register(authority, plan, workflows), now, Some((binding, generation)))
    }

    /// Binds immutable metadata to an existing obligation.
    pub fn owner_bind(&self, key: &str, binding: &Binding) -> Result<(), Error> {
        validate_binding(binding)?;
        let run = Run::parse(key)?;
        let responsibility = owner_scope(&run)?;
        validate_binding_for_run(&run, binding)?;
        let normalized = serde_json::to_string(&run)?;
        let scope = serde_json::to_string(&responsibility)?;
        let db = self.open_owner(false, false)?;
        let tx = db.unchecked_transaction()?;
        tx.execute_batch("CREATE TABLE IF NOT EXISTS owner_bindings (run TEXT PRIMARY KEY NOT NULL, binding TEXT NOT NULL);")?;
        let present: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM obligations WHERE run=? AND responsibility=?)", params![normalized, scope], |r| r.get(0))?;
        if !present { return Err(Error::Missing); }
        let existing: Option<String> = tx.query_row("SELECT binding FROM owner_bindings WHERE run=?", [&normalized], |r| r.get(0)).optional()?;
        let serialized = serde_json::to_string(binding)?;
        match existing {
            Some(existing) if existing == serialized => {}
            Some(_) => return Err(Error::Fenced),
            None => { tx.execute("INSERT INTO owner_bindings(run,binding) VALUES (?,?)", params![normalized, serialized])?; }
        }
        tx.commit()?;
        Ok(())
    }

    /// Reads the stop generation for an issue in this exact native lineage.
    pub fn owner_issue_generation(&self, issue: u64) -> Result<u64, Error> {
        if issue == 0 { return Err(Error::Invalid); }
        let db = match self.open_owner(false, true) {
            Err(Error::Missing) => return Ok(0),
            result => result?,
        };
        let exists: bool = db.query_row("SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE name='owner_issue_generations')", [], |r| r.get(0))?;
        if !exists { return Ok(0); }
        issue_generation(&db, issue)
    }

    /// Stops all bound runs for one issue in this exact native lineage.
    pub fn owner_issue_stop(&self, issue: u64) -> Result<StopResult, Error> {
        if issue == 0 { return Err(Error::Invalid); }
        let mut db = self.open_owner(true, false)?;
        self.attach_updates(&db, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        super::store::initialize(&tx)?;
        tx.execute("INSERT INTO owner_issue_generations(issue,generation) VALUES (?,1)
            ON CONFLICT(issue) DO UPDATE SET generation=generation+1", [i64::try_from(issue).map_err(|_| Error::Invalid)?])?;
        let direct = {
            let mut statement = tx.prepare("SELECT b.run FROM owner_bindings b WHERE json_extract(b.binding,'$.issue')=? ORDER BY b.run")?;
            statement.query_map([i64::try_from(issue).map_err(|_| Error::Invalid)?], |r| r.get::<_, String>(0))?.collect::<Result<Vec<_>, _>>()?
        };
        let unresolved = unresolved_conflicts(&tx, &direct)?;
        let mut runs = direct.clone();
        let has_epic_index = super::store::lineage::index_ready(&tx)?;
        for key in &direct {
            let run: Run = serde_json::from_str(key).map_err(|_| Error::Fenced)?;
            if run.workflow == "embark" {
                if has_epic_index {
                    super::store::lineage::stop_indexed_group(&tx, &run, self.agent)?;
                }
                let mut statement = tx.prepare("SELECT run FROM obligations WHERE json_extract(run,'$.run')=?1
                    AND json_extract(run,'$.workflow')='embark' AND json_extract(run,'$.repository')=?2 ORDER BY run")?;
                runs.extend(statement.query_map(params![run.run.to_string(), run.repository], |r| r.get::<_, String>(0))?.collect::<Result<Vec<_>, _>>()?);
            }
        }
        runs.sort();
        runs.dedup();
        for run in &runs {
            if tx.execute("INSERT OR IGNORE INTO stops(run) VALUES (?)", [run])? == 1 {
                tx.execute("UPDATE obligations SET record=json_set(record,'$.revision',json_extract(record,'$.revision')+1) WHERE run=?", [run])?;
            }
        }
        tx.commit()?;
        let stopped = runs.into_iter().map(|key| {
            let run: Run = serde_json::from_str(&key).map_err(|_| Error::Fenced)?;
            Ok(format!("{}:{}#{}:run:{}", run.workflow, run.repository, run.subject, run.run))
        }).collect::<Result<Vec<_>, Error>>()?;
        Ok(StopResult { stopped, unresolved })
    }

    /// Inspects the unique bound PR currency owner without writes or network access.
    pub fn owner_pr_inspect(&self, identity: &str) -> Result<Option<Inspection>, Error> {
        let (repo, number) = parse_identity(identity)?;
        let db = match self.open_owner(false, true) { Err(Error::Missing) => return Ok(None), result => result? };
        let mut statement = db.prepare("SELECT o.run,o.record,b.binding,EXISTS(SELECT 1 FROM stops s WHERE s.run=o.run)
            FROM obligations o LEFT JOIN owner_bindings b ON b.run=o.run
            WHERE o.responsibility=? AND json_extract(o.run,'$.workflow')='pr' AND json_extract(o.run,'$.repository')=? AND json_extract(o.run,'$.subject')=? ORDER BY o.run")?;
        let rows = statement.query_map(params![serde_json::to_string(&Scope::Currency)?, repo, i64::try_from(number).map_err(|_| Error::Invalid)?],
            |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, Option<String>>(2)?, r.get::<_, bool>(3)?)))?.collect::<Result<Vec<_>, _>>()?;
        if rows.is_empty() { return Ok(None); }
        if rows.len() != 1 { return Err(Error::Fenced); }
        let (key, raw, raw_binding, stopped) = rows.into_iter().next().ok_or(Error::Fenced)?;
        let binding: Binding = serde_json::from_str(&raw_binding.ok_or(Error::Fenced)?).map_err(|_| Error::Fenced)?;
        let run: Run = serde_json::from_str(&key).map_err(|_| Error::Fenced)?;
        validate_binding_for_run(&run, &binding).map_err(|_| Error::Fenced)?;
        let issue = binding.issue.ok_or(Error::Fenced)?;
        let worktree = binding.worktree.ok_or(Error::Fenced)?;
        let branch = binding.branch.ok_or(Error::Fenced)?;
        let record: Record = serde_json::from_str(&raw).map_err(|_| Error::Fenced)?;
        Ok(Some(Inspection { key: format!("{}:{}#{}:run:{}", run.workflow, run.repository, run.subject, run.run), issue, worktree, branch,
            revision: record.revision, stopped, holds: record.holds.into_iter().collect(), authority: record.authority }))
    }

    /// Finds the unique bound PR workflow run across any responsibility without writes.
    pub fn owner_pr_find(&self, identity: &str) -> Result<Option<OwnerRouting>, Error> {
        let (repo, number) = parse_identity(identity)?;
        let db = match self.open_owner(false, true) {
            Err(Error::Missing) => return Ok(None),
            result => result?,
        };
        let mut statement = db.prepare(
            "SELECT DISTINCT o.run,b.binding,EXISTS(SELECT 1 FROM stops s WHERE s.run=o.run)
             FROM obligations o LEFT JOIN owner_bindings b ON b.run=o.run
             WHERE json_extract(o.run,'$.workflow')='pr' AND json_extract(o.run,'$.repository')=?
               AND json_extract(o.run,'$.subject')=? AND o.responsibility IN ('\"currency\"','\"ci\"','\"review\"','\"landing\"')
             ORDER BY o.run",
        )?;
        let rows = statement.query_map(params![repo, i64::try_from(number).map_err(|_| Error::Invalid)?],
            |r| Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?, r.get::<_, bool>(2)?)))?
            .collect::<Result<Vec<_>, _>>()?;
        if rows.is_empty() { return Ok(None); }
        if rows.len() != 1 { return Err(Error::Fenced); }
        let (key, binding_json, stopped) = rows.into_iter().next().ok_or(Error::Fenced)?;
        let binding: Binding = serde_json::from_str(&binding_json.ok_or(Error::Fenced)?).map_err(|_| Error::Fenced)?;
        validate_binding(&binding).map_err(|_| Error::Fenced)?;
        let run: Run = serde_json::from_str(&key).map_err(|_| Error::Fenced)?;
        validate_binding_for_run(&run, &binding).map_err(|_| Error::Fenced)?;
        let currency: Option<String> = db.query_row(
            "SELECT record FROM obligations WHERE run=? AND responsibility=?",
            params![key, serde_json::to_string(&Scope::Currency)?], |r| r.get(0),
        ).optional()?;
        let authority = currency.map(|raw| serde_json::from_str::<Record>(&raw).map(|record| record.authority).map_err(|_| Error::Fenced)).transpose()?;
        Ok(Some(OwnerRouting {
            key: format!("{}:{}#{}:run:{}", run.workflow, run.repository, run.subject, run.run),
            issue: binding.issue, worktree: binding.worktree, branch: binding.branch, stopped, authority,
        }))
    }

    /// Requires a live epic in this lineage before adding one of its children.
    pub fn owner_epic_allows_child(&self, run: &Run) -> Result<(), Error> {
        if run.workflow != "embark" { return Err(Error::Invalid); }
        let db = self.open_owner(false, true)?;
        let allowed: bool = db.query_row(
            "SELECT EXISTS(SELECT 1 FROM obligations o
             WHERE json_extract(o.run,'$.workflow')='embark' AND json_extract(o.run,'$.run')=?
               AND json_extract(o.run,'$.repository')=? AND o.responsibility=?
               AND json_extract(o.record,'$.discharged') IS NULL
               AND NOT EXISTS(SELECT 1 FROM stops s WHERE json_extract(s.run,'$.run')=? AND
                  json_extract(s.run,'$.workflow')='embark' AND json_extract(s.run,'$.repository')=json_extract(o.run,'$.repository')))",
            params![run.run.to_string(), run.repository, serde_json::to_string(&Scope::Epic)?, run.run.to_string()],
            |row| row.get(0),
        )?;
        if allowed { Ok(()) } else { Err(Error::Fenced) }
    }

    /// Reports whether this lineage has an active obligation bound to the routing issue.
    pub fn owner_issue_inspect(&self, issue: u64) -> Result<bool, Error> {
        if issue == 0 { return Err(Error::Invalid); }
        let db = match self.open_owner(false, true) { Err(Error::Missing) => return Ok(false), result => result? };
        Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM obligations o JOIN owner_bindings b ON b.run=o.run
            WHERE json_extract(b.binding,'$.issue')=?
              AND json_extract(o.record,'$.discharged') IS NULL AND NOT EXISTS (SELECT 1 FROM stops s WHERE s.run=o.run))",
            [i64::try_from(issue).map_err(|_| Error::Invalid)?], |r| r.get(0))?)
    }

    /// Acquires a durable shared PR mutation reservation for one exact owner revision.
    pub fn owner_conflict_acquire(&self, identity: &str, revision: u64, preview_id: &str) -> Result<Uuid, Error> {
        Uuid::parse_str(preview_id).map_err(|_| Error::Invalid)?;
        let (repo, number) = parse_identity(identity)?;
        let mut db = self.open_owner(false, false)?;
        self.attach_updates(&db, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (key, record, binding, stopped) = owner_currency_row(&tx, &repo, number)?;
        check_publish_owner(&key, &record, &binding, stopped, revision)?;
        let subject = i64::try_from(number).map_err(|_| Error::Invalid)?;
        let pending: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.active WHERE repository=? AND subject=?)", params![repo, subject], |r| r.get(0))?;
        if pending { return Err(Error::Fenced); }
        let reserved: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.owner_conflicts WHERE repository=? AND subject=?)", params![repo, subject], |r| r.get(0))?;
        if reserved { return Err(Error::Fenced); }
        let token = random_token()?;
        tx.execute("INSERT INTO updates.owner_conflicts(repository,subject,token,owner_run,revision,state,preview_id) VALUES (?,?,?,?,?,'reserved',?)", params![repo, subject, token.to_string(), key, i64::try_from(revision).map_err(|_| Error::Invalid)?, preview_id])?;
        tx.commit()?;
        Ok(token)
    }

    /// Atomically revalidates and admits a publisher request for one reservation.
    pub fn owner_conflict_check(&self, identity: &str, token: Uuid) -> Result<(), Error> {
        let (repo, number) = parse_identity(identity)?;
        let mut db = self.open_owner(false, false)?;
        self.attach_updates(&db, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let row: Option<(String, i64, String)> = tx.query_row("SELECT owner_run,revision,state FROM updates.owner_conflicts WHERE repository=? AND subject=? AND token=?",
            params![repo, i64::try_from(number).map_err(|_| Error::Invalid)?, token.to_string()], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?))).optional()?;
        let (key, revision, state) = row.ok_or(Error::Fenced)?;
        if !matches!(state.as_str(), "reserved" | "admitted") { return Err(Error::Fenced); }
        let (current, record, binding, stopped) = owner_currency_row(&tx, &repo, number)?;
        if current != key { return Err(Error::Fenced); }
        check_publish_owner(&key, &record, &binding, stopped, u64::try_from(revision).map_err(|_| Error::Fenced)?)?;
        let changed = tx.execute("UPDATE updates.owner_conflicts SET state='admitted' WHERE repository=? AND subject=? AND token=? AND state IN ('reserved','admitted')",
            params![repo, i64::try_from(number).map_err(|_| Error::Invalid)?, token.to_string()])?;
        if changed != 1 { return Err(Error::Fenced); }
        tx.commit()?;
        Ok(())
    }

    /// Reconciles a publisher-verified completed preview for its exact native owner.
    pub fn owner_conflict_reconcile(&self, identity: &str, preview_id: &str, registration_id: Uuid) -> Result<(), Error> {
        Uuid::parse_str(preview_id).map_err(|_| Error::Invalid)?;
        let (repo, number) = parse_identity(identity)?;
        let mut db = self.open_owner(false, false)?;
        self.attach_updates(&db, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (key, _, binding, _) = owner_currency_row(&tx, &repo, number)?;
        let run: Run = serde_json::from_str(&key).map_err(|_| Error::Fenced)?;
        validate_binding_for_run(&run, &binding)?;
        if run.run != registration_id || binding.issue.is_none() { return Err(Error::Fenced); }
        let subject = i64::try_from(number).map_err(|_| Error::Invalid)?;
        let row: Option<(String, String, Option<String>, String)> = tx.query_row(
            "SELECT token,owner_run,preview_id,state FROM updates.owner_conflicts WHERE repository=? AND subject=?",
            params![repo, subject], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        ).optional()?;
        if let Some((token, owner, preview, state)) = row {
            if owner != key || preview.as_deref() != Some(preview_id) || !matches!(state.as_str(), "admitted" | "unknown") {
                return Err(Error::Fenced);
            }
            tx.execute("INSERT INTO updates.owner_conflict_results(token,repository,subject,outcome) VALUES (?,?,?,'completed')",
                params![token, repo, subject])?;
            tx.execute("DELETE FROM updates.owner_conflicts WHERE repository=? AND subject=?", params![repo, subject])?;
        }
        tx.commit()?;
        Ok(())
    }

    /// Inspects the durable status of a shared PR publisher reservation without writes.
    pub fn owner_conflict_inspect(&self, identity: &str) -> Result<Option<String>, Error> {
        let (repo, number) = parse_identity(identity)?;
        let db = match self.open_owner(false, true) {
            Err(Error::Missing) => return Ok(None),
            result => result?,
        };
        if !self.attach_updates(&db, true)? { return Ok(None); }
        let exists: bool = db.query_row("SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema WHERE type='table' AND name='owner_conflicts')", [], |r| r.get(0))?;
        if !exists { return Ok(None); }
        let subject = i64::try_from(number).map_err(|_| Error::Invalid)?;
        let active: Option<String> = db.query_row("SELECT state FROM updates.owner_conflicts WHERE repository=? AND subject=?", params![repo, subject], |r| r.get(0)).optional()?;
        if active.is_some() { return Ok(active); }
        let table: bool = db.query_row("SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema WHERE type='table' AND name='owner_conflict_results')", [], |r| r.get(0))?;
        if !table { return Ok(None); }
        Ok(db.query_row("SELECT outcome FROM updates.owner_conflict_results WHERE repository=? AND subject=? ORDER BY rowid DESC LIMIT 1", params![repo, subject], |r| r.get(0)).optional()?)
    }

    /// Records publisher completion; unknown outcomes remain permanently fenced.
    pub fn owner_conflict_release(&self, identity: &str, token: Uuid, outcome: ConflictOutcome) -> Result<(), Error> {
        let (repo, number) = parse_identity(identity)?;
        let mut db = self.open_owner(false, false)?;
        self.attach_updates(&db, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let subject = i64::try_from(number).map_err(|_| Error::Invalid)?;
        let state: Option<String> = tx.query_row("SELECT state FROM updates.owner_conflicts WHERE repository=? AND subject=? AND token=?", params![repo, subject, token.to_string()], |r| r.get(0)).optional()?;
        let state = state.ok_or(Error::Fenced)?;
        match outcome {
            ConflictOutcome::Unknown => {
                tx.execute("UPDATE updates.owner_conflicts SET state='unknown' WHERE repository=? AND subject=? AND token=?", params![repo, subject, token.to_string()])?;
            }
            ConflictOutcome::Completed if state == "admitted" => {
                tx.execute("INSERT INTO updates.owner_conflict_results(token,repository,subject,outcome) VALUES (?,?,?,'completed')", params![token.to_string(), repo, subject])?;
                tx.execute("DELETE FROM updates.owner_conflicts WHERE repository=? AND subject=? AND token=?", params![repo, subject, token.to_string()])?;
            }
            ConflictOutcome::NoWrite if matches!(state.as_str(), "reserved" | "admitted") => {
                tx.execute("INSERT INTO updates.owner_conflict_results(token,repository,subject,outcome) VALUES (?,?,?,'no-write')", params![token.to_string(), repo, subject])?;
                tx.execute("DELETE FROM updates.owner_conflicts WHERE repository=? AND subject=? AND token=?", params![repo, subject, token.to_string()])?;
            }
            _ => return Err(Error::Fenced),
        }
        tx.commit()?;
        Ok(())
    }

    fn open_owner(&self, create: bool, read_only: bool) -> Result<Connection, Error> {
        match self.open(create, read_only) {
            Err(Error::File(error)) if error.kind() == std::io::ErrorKind::NotFound => Err(Error::Missing),
            result => result,
        }
    }
}

fn owner_currency_row(tx: &rusqlite::Transaction<'_>, repo: &str, number: u64) -> Result<(String, Record, Binding, bool), Error> {
    let mut statement = tx.prepare("SELECT o.run,o.record,b.binding,EXISTS(SELECT 1 FROM stops s WHERE s.run=o.run)
        FROM obligations o JOIN owner_bindings b ON b.run=o.run WHERE o.responsibility=? AND json_extract(o.run,'$.workflow')='pr'
          AND json_extract(o.run,'$.repository')=? AND json_extract(o.run,'$.subject')=? ORDER BY o.run")?;
    let rows = statement.query_map(params![serde_json::to_string(&Scope::Currency)?, repo, i64::try_from(number).map_err(|_| Error::Invalid)?],
        |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, String>(2)?, r.get::<_, bool>(3)?)))?.collect::<Result<Vec<_>, _>>()?;
    if rows.len() != 1 { return Err(Error::Fenced); }
    let (key, raw, raw_binding, stopped) = rows.into_iter().next().ok_or(Error::Fenced)?;
    Ok((key, serde_json::from_str(&raw).map_err(|_| Error::Fenced)?, serde_json::from_str(&raw_binding).map_err(|_| Error::Fenced)?, stopped))
}

fn check_publish_owner(key: &str, record: &Record, binding: &Binding, stopped: bool, revision: u64) -> Result<(), Error> {
    let run: Run = serde_json::from_str(key).map_err(|_| Error::Fenced)?;
    validate_binding_for_run(&run, binding)?;
    if run.workflow != "pr" || binding.issue.is_none() || binding.worktree.is_none() || binding.branch.is_none() || stopped
        || record.discharged.is_some() || record.revision != revision || record.authority != Authority::CleanBranchUpdate
        || !record.holds.is_empty() || record.pending().is_some()
        || record.ministration.as_ref().is_some_and(|m| matches!(m.outcome, super::Outcome::Pending | super::Outcome::Unknown))
    { return Err(Error::Fenced); }
    Ok(())
}

fn issue_generation(db: &Connection, issue: u64) -> Result<u64, Error> {
    let generation: Option<i64> = db.query_row("SELECT generation FROM owner_issue_generations WHERE issue=?",
        [i64::try_from(issue).map_err(|_| Error::Invalid)?], |r| r.get(0)).optional()?;
    u64::try_from(generation.unwrap_or(0)).map_err(|_| Error::Fenced)
}

pub(super) fn check_issue_generation(tx: &rusqlite::Transaction<'_>, binding: &Binding, expected: Option<u64>) -> Result<(), Error> {
    match (binding.issue, expected) {
        (None, None) => Ok(()),
        (Some(issue), Some(generation)) if issue_generation(tx, issue)? == generation => Ok(()),
        _ => Err(Error::Fenced),
    }
}

fn legacy_registration_guard(run: &Run, common: Option<PathBuf>, services: Option<&[LegacyServiceEvidence]>) -> Result<Option<File>, Error> {
    if run.workflow == "pr" {
        validate_legacy_services(run, services.ok_or(Error::Invalid)?)?;
    } else if common.is_some() || services.is_some() {
        return Err(Error::Invalid);
    }
    let Some(common) = common else { return Ok(None); };
    let identity = format!("{}/{}", run.repository, run.subject);
    let (pending, guard) = super::migration::legacy_pr_pending(&common, &identity)?;
    if pending.is_some() { return Err(Error::Busy); }
    Ok(guard)
}

fn validate_authority(scope: Scope, authority: &Authority) -> Result<(), Error> {
    match (scope, authority) {
        (Scope::Currency, Authority::CleanBranchUpdate)
        | (Scope::Currency | Scope::Ci | Scope::Review | Scope::Landing | Scope::Epic, Authority::Observe) => Ok(()),
        _ => Err(Error::Invalid),
    }
}

fn unresolved_conflicts(tx: &rusqlite::Transaction<'_>, keys: &[String]) -> Result<bool, Error> {
    let exists: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema WHERE type='table' AND name='owner_conflicts')", [], |r| r.get(0))?;
    if !exists { return Ok(false); }
    for key in keys {
        let run: Run = serde_json::from_str(key).map_err(|_| Error::Fenced)?;
        if run.workflow != "pr" { continue; }
        let reserved: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM updates.owner_conflicts WHERE repository=? AND subject=?)",
            params![run.repository, i64::try_from(run.subject).map_err(|_| Error::Invalid)?],
            |r| r.get(0),
        )?;
        if reserved { return Ok(true); }
    }
    Ok(false)
}

fn validate_legacy_service(run: &Run, service: &LegacyServiceEvidence) -> Result<(), Error> {
    if service.repositories.is_empty() || service.repositories.iter().any(Option::is_none) {
        return Err(Error::Fenced);
    }
    for repo in service.repositories.iter().flatten() {
        let key = format!("pr:{repo}#1:run:00000000-0000-4000-8000-000000000001");
        Run::parse(&key).map_err(|_| Error::Fenced)?;
        if repo.eq_ignore_ascii_case(&run.repository) { return Err(Error::Busy); }
    }
    Ok(())
}

fn validate_legacy_services(run: &Run, services: &[LegacyServiceEvidence]) -> Result<(), Error> {
    if services.len() > 256 { return Err(Error::Invalid); }
    let keep_current = format!("keep-current-{}", run.subject);
    let ci_prefix = format!("ci-{}-", run.subject);
    for service in services {
        if service.name.is_empty() || service.name.len() > 256 || service.repositories.len() > 32 {
            return Err(Error::Invalid);
        }
        if service.name != keep_current && !service.name.starts_with(&ci_prefix) { continue; }
        if service.state.as_deref().is_some_and(|state| matches!(state, "stopped" | "exited" | "failed" | "cancelled")) {
            continue;
        }
        validate_legacy_service(run, service)?;
    }
    Ok(())
}

fn owner_scope(run: &Run) -> Result<Scope, Error> {
    match run.workflow.as_str() { "pr" => Ok(Scope::Currency), "review-cycle" => Ok(Scope::Review), "embark" => Ok(Scope::Epic), _ => Err(Error::Invalid) }
}

fn validate_scope_for_run(run: &Run, scope: Scope) -> Result<(), Error> {
    match (run.workflow.as_str(), scope) {
        ("pr", Scope::Currency | Scope::Ci | Scope::Review | Scope::Landing)
        | ("review-cycle", Scope::Review)
        | ("embark", Scope::Epic) => Ok(()),
        _ => Err(Error::Invalid),
    }
}

fn validate_binding_for_run(run: &Run, binding: &Binding) -> Result<(), Error> {
    let empty = binding.issue.is_none() && binding.worktree.is_none() && binding.branch.is_none();
    match run.workflow.as_str() {
        "pr" if empty || (binding.issue.is_some() && binding.worktree.is_some() && binding.branch.is_some()) => Ok(()),
        "review-cycle" if binding.worktree.is_none() && binding.branch.is_none() => Ok(()),
        "embark" if (binding.issue.is_none() || binding.issue == Some(run.subject)) && binding.worktree.is_none() && binding.branch.is_none() => Ok(()),
        _ => Err(Error::Invalid),
    }
}

fn validate_binding(binding: &Binding) -> Result<(), Error> {
    if binding.issue == Some(0)
        || binding.worktree.as_ref().is_some_and(|path| !path.is_absolute() || path.as_os_str().to_string_lossy().len() > 4096 || path.to_string_lossy().chars().any(char::is_control))
        || binding.branch.as_ref().is_some_and(|branch| branch.is_empty() || branch.len() > 512 || branch.chars().any(|c| c.is_control() || c.is_whitespace()))
    { return Err(Error::Invalid); }
    Ok(())
}

fn parse_identity(identity: &str) -> Result<(String, u64), Error> {
    let (repo, number) = identity.rsplit_once('/').ok_or(Error::Invalid)?;
    if repo.len() > 512 || repo.split('/').count() != 3 || repo.chars().any(char::is_whitespace) { return Err(Error::Invalid); }
    let number = number.parse::<u64>().map_err(|_| Error::Invalid)?;
    if number == 0 || format!("{repo}/{number}") != identity { return Err(Error::Invalid); }
    Ok((repo.to_ascii_lowercase(), number))
}

fn random_token() -> Result<Uuid, Error> {
    let mut bytes = [0; 16];
    File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    Ok(Uuid::from_bytes(bytes))
}
