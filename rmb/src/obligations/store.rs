use super::*;
use super::intonation::{Native, Ticket};
use std::collections::BTreeMap;
use crate::privacy::{private_directory, private_file};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior, params};
use std::{io::ErrorKind, path::Path, time::Duration};

/// A single Omp obligee's local store. Each operation opens only the required access.
#[derive(Clone, Copy)]
pub struct Store<'a> {
    directory: &'a Path,
    agent: &'a Agent,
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
        let role = match self.agent.role {
            Role::Main => "main",
            Role::Sub => "sub",
        };
         self.directory.join(format!("{role}-{}.sqlite", self.agent.lineage))
     }

     pub(super) fn open(&self, create: bool, read_only: bool) -> Result<Connection, Error> {
         let path = self.path();
         let file = path.file_name().unwrap().to_string_lossy();
        private_directory(self.directory, create)?;
        private_file(&path, create)?;
        for suffix in ["-journal", "-wal", "-shm"] {
            match private_file(&self.directory.join(format!("{file}{suffix}")), false) {
                Err(error) if error.kind() != ErrorKind::NotFound => return Err(error.into()),
                // This store uses rollback journals. Opening a WAL database for
                // inspection can create shared memory even in read-only mode.
                Ok(()) if suffix != "-journal" => return Err(Error::Fenced),
                _ => (),
            }
        }
        let access = if read_only {
            OpenFlags::SQLITE_OPEN_READ_ONLY
        } else {
            OpenFlags::SQLITE_OPEN_READ_WRITE
        };
        let db = Connection::open_with_flags(path, access | OpenFlags::SQLITE_OPEN_NOFOLLOW)?;
        db.busy_timeout(Duration::from_secs(3))?;
        Ok(db)
    }

    /// Distinguishes missing storage on a routed journal from an unused agent.
    pub fn require_storage(&self) -> Result<(), Error> {
        private_directory(self.directory, false)?;
        private_file(&self.path(), false)?;
        Ok(())
    }

    /// Fences legacy PR and review wakes, including held and stopped responsibilities.
    pub fn covers_pr(&self, identity: &str) -> Result<bool, Error> {
        let db = self.open(false, true)?;
        Ok(db.query_row(
            "SELECT EXISTS(SELECT 1 FROM obligations
             WHERE json_extract(run,'$.workflow') IN ('pr','review-cycle')
             AND json_extract(run,'$.repository') || '/' || json_extract(run,'$.subject') = ?)",
            [identity.to_ascii_lowercase()], |row| row.get(0),
        )?)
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

    fn transact<'r>(
        &'r self,
        run: &'r Run,
        responsibility: Scope,
        operation: Operation<'_>,
        now: u64,
    ) -> Result<Inspection<'r>, Error> {
        let read_only = matches!(operation, Operation::Inspect);
        let create = matches!(operation, Operation::Register(..));
        let mut db = match self.open(create, read_only) {
            Err(Error::File(error)) if error.kind() == ErrorKind::NotFound => {
                return Err(Error::Missing);
            }
            result => result?,
        };
        // Acquire the writer lock before reading the revision. No external work runs under it.
        let tx = db.transaction_with_behavior(if read_only {
            TransactionBehavior::Deferred
        } else {
            TransactionBehavior::Immediate
        })?;
        if create {
            tx.execute_batch(
                "CREATE TABLE IF NOT EXISTS obligations (
                run TEXT NOT NULL, responsibility TEXT NOT NULL, record TEXT NOT NULL,
                PRIMARY KEY(run, responsibility));
                CREATE TABLE IF NOT EXISTS stops (run TEXT PRIMARY KEY NOT NULL);",
            )?;
        }
        let key = serde_json::to_string(run)?;
        let scope = serde_json::to_string(&responsibility)?;
        let run_group = run.run.to_string();
        let was_stopped: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM stops WHERE json_extract(stops.run,'$.run')=?)",
            [&run_group],
            |row| row.get(0),
        )?;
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
            if record.apply_operation(&tx, operation, run, responsibility, &mut stopped, now)? {
                record.revision += 1;
                tx.execute(
                    "UPDATE obligations SET record=? WHERE run=? AND responsibility=?",
                    params![serde_json::to_string(&record)?, key, scope],
                )?;
            }
            record
        } else if let Operation::Register(authority, plan, workflows) = operation {
            if stopped {
                return Err(Error::Ended);
            }
            if conflicting_owner(&tx, run, &key)? {
                return Err(Error::Fenced);
            }
            let mut record = Record::new(authority, plan);
            record.required_workflows = workflows;
            tx.execute(
                "INSERT INTO obligations VALUES (?,?,?)",
                params![key, scope, serde_json::to_string(&record)?],
            )?;
            record
        } else {
            return Err(Error::Missing);
        };
        if stopped && !was_stopped {
            tx.execute("INSERT INTO stops VALUES (?)", [&key])?;
            // Fence callbacks for sibling responsibilities in the same transaction.
            tx.execute("UPDATE obligations SET record=json_set(record,'$.revision',json_extract(record,'$.revision')+1)
                WHERE run=? AND responsibility<>?", params![key, scope])?;
        }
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

/// Worker job bindings and child hold sets for one epic group.
pub type EpicChildControls = (BTreeMap<u64, String>, crate::epic::ChildHoldMap);

impl Store<'_> {
    /// Collects worker bindings and holds from durable child rows of one epic run.
    pub fn epic_child_controls(&self, epic_run: &Run) -> Result<EpicChildControls, Error> {
        let mut bindings = BTreeMap::new();
        let mut holds = BTreeMap::new();
        let rows = self.child_rows()?;
        for (run, rec) in rows {
            if run.run != epic_run.run || run.workflow != epic_run.workflow || run.subject == epic_run.subject {
                continue;
            }
            if let Some(job) = &rec.worker_job {
                bindings.insert(run.subject, job.clone());
            }
            holds.insert(run.subject, rec.holds);
        }
        Ok((bindings, holds))
    }

    /// Finds the epic issue number registered in the same run group, if any.
    pub fn epic_number_for(&self, child_run: &Run) -> Result<Option<u64>, Error> {
        let db = match self.open(false, true) {
            Ok(db) => db,
            Err(Error::File(e)) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(error),
        };
        let mut query = db.prepare("SELECT run FROM obligations WHERE responsibility = ?1")?;
        let rows = query.query_map([serde_json::to_string(&Scope::Epic)?], |row| row.get::<_, String>(0))?;
        for row in rows {
            let run: Run = serde_json::from_str(&row?)?;
            if run.run == child_run.run && run.workflow == child_run.workflow {
                return Ok(Some(run.subject));
            }
        }
        Ok(None)
    }

    fn child_rows(&self) -> Result<Vec<(Run, Record)>, Error> {
        let db = match self.open(false, true) {
            Ok(db) => db,
            Err(Error::File(e)) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(error) => return Err(error),
        };
        let mut query = db.prepare("SELECT run, record FROM obligations WHERE responsibility = ?1")?;
        let rows = query.query_map([serde_json::to_string(&Scope::Child)?], |row| {
            Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
        })?;
        let mut out = Vec::new();
        for row in rows {
            let (run_json, rec_json) = row?;
            out.push((serde_json::from_str(&run_json)?, serde_json::from_str(&rec_json)?));
        }
        Ok(out)
    }

    /// Lists bound native job IDs so the adapter can look up owner-visible jobs.
    pub fn bound_worker_jobs(&self) -> Result<Vec<String>, Error> {
        let mut jobs: Vec<String> = self.child_rows()?.into_iter()
            .filter_map(|(_, rec)| rec.worker_job).collect();
        jobs.sort();
        jobs.dedup();
        Ok(jobs)
    }

    /// Ensures durable child coverage rows exist for current open epic children.
    pub fn ensure_epic_children(&self, epic_run: &Run, open_children: &[u64], now: u64) -> Result<Vec<Run>, Error> {
        let mut created = Vec::new();
        for &number in open_children {
            let child_run = epic_run.for_subject(number);
            if self.insert_child_row(&child_run, epic_run.subject, now)? {
                created.push(child_run);
            }
        }
        Ok(created)
    }

    fn insert_child_row(&self, child_run: &Run, epic: u64, now: u64) -> Result<bool, Error> {
        let mut db = self.open(true, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        tx.execute_batch(
            "CREATE TABLE IF NOT EXISTS obligations (
                run TEXT NOT NULL, responsibility TEXT NOT NULL, record TEXT NOT NULL,
                PRIMARY KEY(run, responsibility));
             CREATE TABLE IF NOT EXISTS stops (run TEXT PRIMARY KEY NOT NULL);",
        )?;
        let group_stopped: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM stops WHERE json_extract(stops.run,'$.run')=?)",
            [child_run.run.to_string()],
            |row| row.get(0),
        )?;
        if group_stopped {
            return Err(Error::Ended);
        }
        let key = serde_json::to_string(child_run)?;
        let scope = serde_json::to_string(&Scope::Child)?;
        let saved: Option<String> = tx.query_row(
            "SELECT record FROM obligations WHERE run=? AND responsibility=?",
            params![key, scope], |row| row.get(0),
        ).optional()?;
        if let Some(raw) = saved {
            let rec: Record = serde_json::from_str(&raw)?;
            if rec.epic.is_none() {
                let epic_sql = i64::try_from(epic).map_err(|_| Error::Invalid)?;
                tx.execute(
                    "UPDATE obligations SET record=json_set(record,'$.epic',?1) WHERE run=?2 AND responsibility=?3",
                    params![epic_sql, key, scope],
                )?;
            }
            return Ok(false);
        }
        let mut record = Record::new(
            Authority::Observe,
            Plan { next: Step::WaitDependency, due: now.saturating_add(crate::epic::EPIC_INTERVAL_MS) },
        );
        record.epic = Some(epic);
        tx.execute("INSERT INTO obligations VALUES (?,?,?)", params![key, scope, serde_json::to_string(&record)?])?;
        tx.commit()?;
        Ok(true)
    }
}

// A review inside a PR belongs to that run. A different live run must not
// independently observe or deliver for the same owner and subject.
fn conflicting_owner(tx: &rusqlite::Transaction<'_>, run: &Run, key: &str) -> Result<bool, Error> {
    if !run.is_pr() {
        return Ok(false);
    }
    Ok(tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM obligations
         WHERE run <> ? AND json_extract(run,'$.workflow') IN ('pr','review-cycle')
         AND json_extract(run,'$.repository') = ? AND json_extract(run,'$.subject') = ?
         AND json_extract(record,'$.discharged') IS NULL
         AND NOT EXISTS (SELECT 1 FROM stops WHERE stops.run=obligations.run))",
        params![key, run.repository, i64::try_from(run.subject).map_err(|_| Error::Invalid)?], |row| row.get(0),
    )?)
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

enum Operation<'a> {
    Native(&'a Ticket, Native),
    Inspect,
    Register(Authority, Plan, Vec<String>),
    Modify(u64, ChangeKind),
}
enum ChangeKind {
    Plan(Plan),
    Hold(Scope),
    Release(Scope),
    Stop,
    Discharge(Completion),
    Event(Event),
     Schedule(schedule::ResultAt),
    AssignWorker(String),
}
