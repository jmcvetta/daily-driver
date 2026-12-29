use super::*;
use super::intonation::{Native, Ticket};
use crate::privacy::{private_directory, private_file};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior, params};
use std::{io::ErrorKind, path::Path, time::Duration};

/// A single Omp obligee's local store. Each operation opens only the required access.
#[derive(Clone, Copy)]
pub struct Store<'a> {
    directory: &'a Path,
    pub(super) agent: &'a Agent,
}

impl<'a> Store<'a> {
    /// Binds an agent without opening or initializing any files.
    pub fn new(directory: &'a Path, agent: &'a Agent) -> Result<Self, Error> {
        if agent.lineage.len() != 64 || !agent.lineage.bytes().all(|c| c.is_ascii_hexdigit()) {
            return Err(Error::Invalid);
        }
        Ok(Self { directory, agent })
    }

    pub(super) fn path(&self) -> std::path::PathBuf {
        let role = if matches!(self.agent.role, Role::Main) { "main" } else { "sub" };
        self.directory.join(format!("{role}-{}.sqlite", self.agent.lineage))
    }

    pub(super) fn open(&self, create: bool, read_only: bool) -> Result<Connection, Error> {
        let path = self.path();
        private_directory(self.directory, create).map_err(|e| storage_check(e, "directory"))?;
        Self::check_database(&path, create)?;
        let access = if read_only { OpenFlags::SQLITE_OPEN_READ_ONLY } else { OpenFlags::SQLITE_OPEN_READ_WRITE };
        let db = Connection::open_with_flags(path, access | OpenFlags::SQLITE_OPEN_NOFOLLOW)?;
        db.busy_timeout(Duration::from_secs(3))?;
        Ok(db)
    }

    pub(super) fn check_database(path: &Path, create: bool) -> Result<(), Error> {
        private_file(path, create).map_err(|e| storage_check(e, "database"))?;
        for suffix in ["-journal", "-wal", "-shm"] {
            let mut sidecar = path.as_os_str().to_owned();
            sidecar.push(suffix);
            match private_file(Path::new(&sidecar), false) {
                Err(error) if error.kind() == ErrorKind::NotFound => continue,
                // Inspection must not create WAL shared memory.
                Ok(()) if suffix != "-journal" => return Err(Error::StorageFenced),
                result => result.map_err(|e| storage_check(e, "sidecar"))?,
            }
        }
        Ok(())
    }

    /// Distinguishes missing storage on a routed journal from an unused agent.
    pub fn require_storage(&self) -> Result<(), Error> {
        private_directory(self.directory, false).map_err(|e| storage_check(e, "directory"))?;
        private_file(&self.path(), false).map_err(|e| storage_check(e, "database"))?;
        Ok(())
    }

    /// Registers a known CI inventory atomically with its original wait condition.
    pub fn register_ci<'r>(
        &'r self, run: &'r Run, scope: Scope, plan: Plan, workflows: Vec<String>, now: u64,
    ) -> Result<Inspection<'r>, Error> {
        if !(matches!(scope, Scope::Ci | Scope::Landing) || run.standalone_review()) {
            return Err(Error::Invalid);
        }
        let operation = Operation::Register(Authority::Observe, plan, workflows);
        self.transact(run, scope, operation, now)
    }

    /// Applies an obligee request. Re-registration only returns the original record.
    pub fn execute<'r>(
        &'r self,
        run: &'r Run,
        scope: Scope,
        command: Command,
        now: u64,
    ) -> Result<Inspection<'r>, Error> {
        use Command::*;
        let operation = match command {
            Inspect {} => Operation::Inspect,
            Find {} => return Err(Error::Invalid),
            Adopt { revision } if scope == Scope::Epic && run.workflow == "embark" => return self.adopt_epic(run, revision, now),
            Adopt { .. } => return Err(Error::Invalid),
            Register { authority, plan } => {
                if authority == Authority::CleanBranchUpdate
                    && (scope != Scope::Currency || run.workflow != "pr")
                {
                    return Err(Error::Invalid);
                }
                Operation::Register(authority, plan, Vec::new())
            }
            Assign { revision, job_id } => {
                if scope != Scope::Child || job_id.is_empty() || job_id.len() > 200
                    || job_id.chars().any(char::is_whitespace) || job_id.chars().any(char::is_control)
                {
                    return Err(Error::Invalid);
                }
                Operation::Modify(revision, ChangeKind::AssignWorker(job_id))
            }
            Change { revision, plan } => Operation::Modify(revision, ChangeKind::Plan(plan)),
            Hold { revision, scope } => Operation::Modify(revision, ChangeKind::Hold(scope)),
            Release { revision, scope } => Operation::Modify(revision, ChangeKind::Release(scope)),
            Stop { revision } => Operation::Modify(revision, ChangeKind::Stop),
            Discharge { revision, reason } => {
                Operation::Modify(revision, ChangeKind::Discharge(reason))
            }
        };
        self.transact(run, scope, operation, now)
    }

    /// Commits evidence only against the revision used to make the decision.
    pub fn record<'r>(
        &'r self,
        run: &'r Run,
        scope: Scope,
        revision: u64,
        event: Event,
        now: u64,
    ) -> Result<Inspection<'r>, Error> {
        self.transact(
            run,
            scope,
            Operation::Modify(revision, ChangeKind::Event(event)),
            now,
        )
    }

     pub(super) fn schedule<'r>(
         &'r self,
         run: &'r Run,
         scope: Scope,
         revision: u64,
         result: schedule::ResultAt,
     ) -> Result<Inspection<'r>, Error> {
         let now = result.observed;
         self.transact(run, scope, Operation::Modify(revision, ChangeKind::Schedule(result)), now)
     }

    pub(super) fn native_event<'r>(&'r self, ticket: &'r Ticket, event: Native, now: u64) -> Result<Inspection<'r>, Error> {
        self.transact(&ticket.run, ticket.scope, Operation::Native(ticket, event), now)
    }

    pub(super) fn owner_register_pr_coverage<'r>(
        &'r self,
        run: &'r Run,
        binding: &super::owner::Binding,
        plan: Plan,
        mut workflows: Vec<String>,
        now: u64,
        generation: Option<u64>,
    ) -> Result<Inspection<'r>, Error> {
        if run.workflow != "pr" || binding.issue.is_none() || binding.worktree.is_none() || binding.branch.is_none()
            || workflows.len() > 32 || workflows.iter().any(|w| w.is_empty() || w.len() > 200 || w.chars().any(char::is_control))
        {
            return Err(Error::Invalid);
        }
        let mut db = self.open_for_operation(true, false)?;
        let shared = self.attach_updates(&db, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        initialize(&tx)?;
        super::owner::check_issue_generation(&tx, binding, generation)?;
        let key = serde_json::to_string(run)?;
        let stopped: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM stops WHERE run=?)", [&key], |r| r.get(0))?;
        if stopped { return Err(Error::Ended); }
        check_registration(&tx, run, &key, false)?;
        migration::check_registration(&tx, run)?;
        let mut register = |scope| {
            let mut record = register_pr_scope(&tx, run, &key, scope, &plan, &mut workflows)?;
            if shared && record.discharged.is_none() {
                ministration::invalidate(&tx, run, scope, &mut record, false)?;
            }
            Ok::<_, Error>(record)
        };
        let record = register(Scope::Currency)?;
        if record.authority != Authority::CleanBranchUpdate {
            return Err(Error::Fenced);
        }
        for scope in [Scope::Ci, Scope::Review, Scope::Landing] {
            register(scope)?;
        }
        bind_owner(&tx, &key, binding)?;
        tx.commit()?;
        let coverage = record.coverage(Scope::Currency, false, now);
        Ok(Inspection { agent: self.agent, run, responsibility: Scope::Currency, stopped: false, coverage, unresolved: record.pending(), record })
    }

    fn open_for_operation(&self, create: bool, read_only: bool) -> Result<Connection, Error> {
        match self.open(create, read_only) {
            Err(Error::File(error)) if error.kind() == ErrorKind::NotFound => Err(Error::Missing),
            result => result,
        }
    }

    pub(super) fn attach_run_updates(&self, db: &mut Connection, run: &Run, read_only: bool) -> Result<bool, Error> {
        let shared = self.attach_updates(db, read_only)?;
        if run.is_epic() && !read_only {
            lineage::ensure_index(db, self.directory)?;
        }
        Ok(shared)
    }

    fn transact<'r>(
        &'r self,
        run: &'r Run,
        responsibility: Scope,
        operation: Operation<'_>,
        now: u64,
    ) -> Result<Inspection<'r>, Error> {
        self.transact_with_binding(run, responsibility, operation, now, None)
    }

    /// Commits an optional immutable owner binding with the registration.
    pub(super) fn transact_with_binding<'r>(
        &'r self,
        run: &'r Run,
        responsibility: Scope,
        operation: Operation<'_>,
        now: u64,
        owner_binding: Option<(&super::owner::Binding, Option<u64>)>,
    ) -> Result<Inspection<'r>, Error> {
        let read_only = matches!(operation, Operation::Inspect);
        let create = matches!(operation, Operation::Register(..));
        let mut db = self.open_for_operation(create, read_only)?;
        let shared = self.attach_run_updates(&mut db, run, read_only)?;
        // Acquire the writer lock before reading the revision. No external work runs under it.
        let mode = if read_only { TransactionBehavior::Deferred } else { TransactionBehavior::Immediate };
        let tx = db.transaction_with_behavior(mode)?;
        if create {
            initialize(&tx)?;
            if let Some((binding, generation)) = owner_binding {
                super::owner::check_issue_generation(&tx, binding, generation)?;
            }
        }
        let key = serde_json::to_string(run)?;
        let scope = serde_json::to_string(&responsibility)?;
        let was_stopped = lineage::group_stopped(&tx, run)?;
        let mut stopped = was_stopped;
        let saved: Option<String> = tx
            .query_row(
                "SELECT record FROM obligations WHERE run=? AND responsibility=?",
                params![key, scope],
                |row| row.get(0),
            )
            .optional()?;
        let record = if let Some(saved) = saved {
            let mut record: Record = serde_json::from_str(&saved)?;
            if shared && run.is_pr() && !stopped {
                ministration::invalidate(&tx, run, responsibility, &mut record, false)?;
            }
            let prior = record.pending();
            if record.apply_operation(&tx, operation, run, responsibility, &mut stopped, now)? {
                ministration::coordinate(&tx, run, responsibility, prior, &record)?;
                record.revision += 1;
                tx.execute(
                    "UPDATE obligations SET record=? WHERE run=? AND responsibility=?",
                    params![serde_json::to_string(&record)?, key, scope],
                )?;
            }
            record
        } else if let Operation::Register(authority, plan, workflows) = operation {
            lineage::check_epic_slot(&tx, run, responsibility)?;
            check_registration(&tx, run, &key, stopped)?;
            migration::check_registration(&tx, run)?;
            let mut record = Record::new(authority, plan);
            ministration::invalidate(&tx, run, responsibility, &mut record, true)?;
            record.required_workflows = workflows;
            tx.execute(
                "INSERT INTO obligations VALUES (?,?,?)",
                params![key, scope, serde_json::to_string(&record)?],
            )?;
            record
        } else {
            return Err(Error::Missing);
        };
        match (stopped, owner_binding) {
            (true, Some(_)) => return Err(Error::Fenced),
            (true, None) if !was_stopped => {
                tx.execute("INSERT INTO stops VALUES (?)", [&key])?;
                // Fence callbacks for sibling responsibilities in the same transaction.
                tx.execute("UPDATE obligations SET record=json_set(record,'$.revision',json_extract(record,'$.revision')+1)
                    WHERE run=? AND responsibility<>?", params![key, scope])?;
            }
            (false, Some((binding, _))) => bind_owner(&tx, &key, binding)?,
            (_, None) => {}
        }
        lineage::sync_epic_index(&tx, run, self.agent, responsibility, record.discharged.is_some(), stopped, !read_only)?;
        tx.commit()?;
        let coverage = record.coverage(responsibility, stopped, now);
        Ok(Inspection {
            agent: self.agent,
            run,
            responsibility,
            stopped,
            coverage,
            unresolved: record.pending(),
            record,
        })
    }
}

fn bind_owner(
    tx: &rusqlite::Transaction<'_>,
    key: &str,
    binding: &super::owner::Binding,
) -> Result<(), Error> {
    let value = serde_json::to_string(binding)?;
    let existing: Option<String> = tx.query_row(
        "SELECT binding FROM owner_bindings WHERE run=?", [key], |row| row.get(0),
    ).optional()?;
    match existing {
        Some(existing) if existing == value => Ok(()),
        Some(_) => Err(Error::Fenced),
        None => {
            tx.execute("INSERT INTO owner_bindings(run,binding) VALUES (?,?)", params![key, value])?;
            Ok(())
        }
    }
}

fn check_bound_source(tx: &rusqlite::Transaction<'_>, run: &Run, record: &Record) -> Result<(), Error> {
    let key = serde_json::to_string(run)?;
    let raw: Option<String> = tx.query_row("SELECT binding FROM owner_bindings WHERE run=?", [key], |r| r.get(0)).optional()?;
    let Some(raw) = raw else { return Ok(()); };
    let binding: super::owner::Binding = serde_json::from_str(&raw).map_err(|_| Error::Fenced)?;
    if binding.issue.is_none() && binding.worktree.is_none() && binding.branch.is_none() {
        return Ok(());
    }
    let branch = binding.branch.as_deref().ok_or(Error::Fenced)?;
    if record.last_pr.as_ref().and_then(|pr| pr.source.as_deref()) != Some(branch) {
        return Err(Error::Fenced);
    }
    Ok(())
}

fn register_pr_scope(
    tx: &rusqlite::Transaction<'_>,
    run: &Run,
    key: &str,
    scope: Scope,
    plan: &Plan,
    workflows: &mut Vec<String>,
) -> Result<Record, Error> {
    let responsibility = serde_json::to_string(&scope)?;
    let saved: Option<String> = tx.query_row(
        "SELECT record FROM obligations WHERE run=? AND responsibility=?",
        params![key, responsibility],
        |row| row.get(0),
    ).optional()?;
    if let Some(saved) = saved {
        return Ok(serde_json::from_str(&saved)?);
    }
    let authority = if scope == Scope::Currency { Authority::CleanBranchUpdate } else { Authority::Observe };
    let mut record = Record::new(authority, plan.clone());
    ministration::invalidate(tx, run, scope, &mut record, true)?;
    if scope == Scope::Ci {
        record.required_workflows = std::mem::take(workflows);
    }
    tx.execute(
        "INSERT INTO obligations(run,responsibility,record) VALUES (?,?,?)",
        params![key, responsibility, serde_json::to_string(&record)?],
    )?;
    Ok(record)
}

impl Record {
    fn apply_operation(
        &mut self,
        tx: &rusqlite::Transaction<'_>,
        operation: Operation<'_>,
        run: &Run,
        scope: Scope,
        stopped: &mut bool,
        now: u64,
    ) -> Result<bool, Error> {
        match operation {
            Operation::Inspect | Operation::Register(..) => return Ok(false),
            Operation::Native(ticket, event) => self.observe(ticket, event, *stopped, now)?,
            Operation::Modify(expected, change) => {
                self.check_revision(expected)?;
                let starting = matches!(change, ChangeKind::Event(Event::BeginDelivery(_)));
                if matches!(change, ChangeKind::Event(Event::BeginDelivery(_) | Event::BeginUpdate(_))) {
                    migration::check_admission(tx, run)?;
                }
                if matches!(change, ChangeKind::Event(Event::BeginUpdate(_))) {
                    check_bound_source(tx, run, self)?;
                }
                self.modify(change, run, scope, stopped, now)?;
                if starting {
                    check_turn(tx)?;
                }
            }
        }
        Ok(true)
    }

    fn coverage(&self, responsibility: Scope, stopped: bool, now: u64) -> &'static str {
        if stopped {
            "stopped"
        } else if self.discharged.is_some() {
            "discharged"
        } else if self.holds.contains(&responsibility) {
            "held"
        } else if self.failure.is_some() {
            "failed"
        } else if self.recheck.contains(&responsibility) {
            "recheck"
        } else if self.plan.due <= now {
            "overdue"
        } else if self.last_success.is_none() {
            "unknown"
        } else {
            "current"
        }
    }

    fn check_revision(&self, expected: u64) -> Result<(), Error> {
        if self.revision == expected {
            Ok(())
        } else {
            Err(Error::Stale)
        }
    }

    fn modify(
        &mut self,
        change: ChangeKind,
        run: &Run,
        responsibility: Scope,
        stopped: &mut bool,
        now: u64,
    ) -> Result<(), Error> {
        // Only evidence about a prior request may arrive after termination.
        if (*stopped || self.discharged.is_some())
            && !matches!(change, ChangeKind::Event(Event::UpdateResult(..)))
        {
            return Err(Error::Ended);
        }
        match change {
             ChangeKind::Plan(plan) => {
                 self.plan = plan;
                 if let Some(cadence) = &mut self.cadence {
                     cadence.interval = 0;
                 }
             }
             ChangeKind::Schedule(result) => self.reschedule(result, responsibility, run)?,
            ChangeKind::Hold(scope) => {
                self.holds.insert(scope);
            }
            ChangeKind::Release(scope) => {
                if !self.holds.remove(&scope) {
                    return Err(Error::Fenced);
                }
                self.recheck.insert(scope);
                 self.plan.due = self.plan.due.min(now);
            }
            ChangeKind::Stop => *stopped = true,
            ChangeKind::Discharge(reason) => {
                if reason != Completion::Terminated
                    && (self.completion != Some(reason)
                        || (run.workflow == "embark") != (reason == Completion::Coordinated))
                {
                    return Err(Error::Fenced);
                }
                self.discharged = Some(reason);
            }
            ChangeKind::AssignWorker(job_id) => {
                if responsibility != Scope::Child {
                    return Err(Error::Fenced);
                }
                self.worker_job = Some(job_id);
                self.plan.due = self.plan.due.min(now);
            }
            ChangeKind::Event(event) => self.apply(event, now, responsibility)?,
        }
        Ok(())
    }
}

mod epic;
pub mod lineage;

pub(super) fn initialize(tx: &rusqlite::Transaction<'_>) -> Result<(), Error> {
    tx.execute_batch(
        "CREATE TABLE IF NOT EXISTS obligations (
        run TEXT NOT NULL, responsibility TEXT NOT NULL, record TEXT NOT NULL,
        PRIMARY KEY(run, responsibility));
        CREATE TABLE IF NOT EXISTS stops (run TEXT PRIMARY KEY NOT NULL);
        CREATE TABLE IF NOT EXISTS owner_bindings (
            run TEXT PRIMARY KEY NOT NULL, binding TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS owner_issue_generations (
            issue INTEGER PRIMARY KEY NOT NULL, generation INTEGER NOT NULL
        );",
    )?;
    Ok(())
}

// A review inside a PR belongs to that run. A different live run must not
// independently observe or deliver for the same owner and subject.
fn check_registration(tx: &rusqlite::Transaction<'_>, run: &Run, key: &str, stopped: bool) -> Result<(), Error> {
    if stopped { return Err(Error::Ended); }
    if !run.is_pr() { return Ok(()); }
    let conflict: bool = tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM obligations
         WHERE run <> ? AND json_extract(run,'$.workflow') IN ('pr','review-cycle')
         AND json_extract(run,'$.repository') = ? AND json_extract(run,'$.subject') = ?
         AND json_extract(record,'$.discharged') IS NULL
         AND NOT EXISTS (SELECT 1 FROM stops WHERE stops.run=obligations.run))",
        params![key, run.repository, i64::try_from(run.subject).map_err(|_| Error::Invalid)?], |row| row.get(0),
    )?;
    if conflict { Err(Error::Fenced) } else { Ok(()) }
}

// An Omp fork shares the lineage. A stop or a new run does not prove that
// another turn for that lineage has ended.
fn check_turn(tx: &rusqlite::Transaction<'_>) -> Result<(), Error> {
    let active: bool = tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM obligations WHERE
         json_extract(record,'$.delivery.state') IN ('running','queued','admitted'))",
        [], |row| row.get(0),
    )?;
    if active { Err(Error::Busy) } else { Ok(()) }
}

pub(super) enum Operation<'a> {
    Native(&'a Ticket, Native),
    Inspect,
    Register(Authority, Plan, Vec<String>),
    Modify(u64, ChangeKind),
}
pub(super) enum ChangeKind {
    Plan(Plan),
    Hold(Scope),
    Release(Scope),
    Stop,
    Discharge(Completion),
    Event(Event),
     Schedule(schedule::ResultAt),
    AssignWorker(String),
}
