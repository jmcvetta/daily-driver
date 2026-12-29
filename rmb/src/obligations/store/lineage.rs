use super::*;
use rusqlite::{Transaction, TransactionBehavior, params};
use std::{fs, fs::File, io::ErrorKind, path::PathBuf, time::Duration};

const MAX_EPIC_MATCHES: usize = 64;

/// Read-only cross-lineage summary of one epic run's current coverage state.
#[derive(Debug, Serialize)]
pub struct EpicRunSummary {
    /// Canonical epic run key usable in later `daily_driver_watch` calls.
    pub key: String,
    /// Current epic record revision in the owning store.
    pub revision: u64,
    /// Whether the run group is stopped in the owning store.
    pub stopped: bool,
    /// Whether the epic responsibility is discharged.
    pub discharged: bool,
    /// Owning lineage digest.
    pub lineage: String,
    /// Whether the run already lives in the requesting agent's store.
    pub current_lineage: bool,
}

struct IndexRow {
    run_id: String,
    repository: String,
    subject: i64,
    lineage: String,
    role: &'static str,
    stopped: bool,
    discharged: bool,
}

fn role_name(role: &Role) -> &'static str {
    match role { Role::Main => "main", Role::Sub => "sub" }
}

fn parse_role(value: &str) -> Result<Role, Error> {
    match value {
        "main" => Ok(Role::Main),
        "sub" => Ok(Role::Sub),
        _ => Err(Error::Fenced),
    }
}

fn subject_i64(subject: u64) -> Result<i64, Error> {
    i64::try_from(subject).map_err(|_| Error::Invalid)
}

fn has_table(db: &Connection, table: &str) -> Result<bool, Error> {
    Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?1)",
        [table], |row| row.get(0))?)
}

fn store_files(directory: &Path) -> Result<Vec<(PathBuf, &'static str, String)>, Error> {
    match private_directory(directory, false) {
        Ok(()) => {}
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => return Err(error.into()),
    }
    let entries = match fs::read_dir(directory) {
        Ok(entries) => entries,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => return Err(error.into()),
    };
    let mut files = Vec::new();
    for entry in entries {
        let entry = entry?;
        let name = entry.file_name();
        let Some(name) = name.to_str() else { continue };
        let Some(stem) = name.strip_suffix(".sqlite") else { continue };
        let Some((prefix, lineage)) = stem.split_once('-') else { continue };
        let role = match prefix { "main" => "main", "sub" => "sub", _ => continue };
        if lineage.len() == 64 && lineage.bytes().all(|b| b.is_ascii_hexdigit()) {
            files.push((entry.path(), role, lineage.to_owned()));
        }
    }
    files.sort_by(|a, b| a.0.cmp(&b.0));
    Ok(files)
}

fn open_readonly(path: &Path) -> Result<Option<Connection>, Error> {
    match Store::check_database(path, false) {
        Ok(()) => {}
        Err(Error::File(error)) if error.kind() == ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error),
    }
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NOFOLLOW)?;
    db.busy_timeout(Duration::from_secs(3))?;
    Ok(Some(db))
}

pub(super) fn group_stopped(db: &Connection, run: &Run) -> Result<bool, Error> {
    Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM stops WHERE json_extract(run,'$.run')=?1
        AND json_extract(run,'$.workflow')=?2 AND json_extract(run,'$.repository')=?3)",
        params![run.run.to_string(), run.workflow, run.repository], |row| row.get(0))?)
}

fn has_group_on(db: &Connection, run: &Run) -> Result<bool, Error> {
    if !has_table(db, "obligations")? { return Ok(false); }
    Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM obligations WHERE json_extract(run,'$.run')=?1
        AND json_extract(run,'$.workflow')='embark' AND json_extract(run,'$.repository')=?2)",
        params![run.run.to_string(), run.repository], |row| row.get(0))?)
}

fn file_has_group(path: &Path, run: &Run) -> Result<bool, Error> {
    match open_readonly(path)? {
        Some(db) => has_group_on(&db, run),
        None => Ok(false),
    }
}

fn backfill_rows(directory: &Path) -> Result<Vec<IndexRow>, Error> {
    let scope = serde_json::to_string(&Scope::Epic)?;
    let mut out = Vec::new();
    for (path, role, lineage) in store_files(directory)? {
        let Some(db) = open_readonly(&path)? else { continue };
        if !has_table(&db, "obligations")? { continue; }
        let rows = epic_rows_for(&db, None, None, &scope)?;
        let has_stops = has_table(&db, "stops")?;
        for (run, record) in rows {
            let stopped = has_stops && group_stopped(&db, &run)?;
            out.push(IndexRow {
                run_id: run.run.to_string(), repository: run.repository.clone(), subject: subject_i64(run.subject)?,
                lineage: lineage.clone(), role, stopped, discharged: record.discharged.is_some(),
            });
        }
    }
    Ok(out)
}

fn epic_rows_for(db: &Connection, filter: Option<(&str, i64)>, uuid: Option<String>, scope: &str) -> Result<Vec<(Run, Record)>, Error> {
    let mut statement = db.prepare("SELECT run, record FROM obligations WHERE responsibility=?1
        AND json_extract(run,'$.workflow')='embark'
        AND (?2 IS NULL OR (json_extract(run,'$.repository')=?2 AND json_extract(run,'$.subject')=?3))
        AND (?4 IS NULL OR json_extract(run,'$.run')=?4) ORDER BY run")?;
    let mapped = statement.query_map(params![scope, filter.map(|f| f.0), filter.map(|f| f.1), uuid], |row| {
        Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
    })?.collect::<Result<Vec<_>, _>>()?;
    drop(statement);
    let mut out = Vec::new();
    for (run_json, record_json) in mapped {
        out.push((serde_json::from_str(&run_json)?, serde_json::from_str(&record_json)?));
    }
    Ok(out)
}

/// Ensures the cross-lineage epic index is ready before any epic write.
pub(in crate::obligations) fn ensure_index(db: &mut Connection, directory: &Path) -> Result<(), Error> {
    if index_ready(db)? { return Ok(()); }
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if index_ready(&tx)? { return Ok(()); }
    tx.execute_batch("CREATE TABLE IF NOT EXISTS updates.epic_runs (
        run_id TEXT NOT NULL, repository TEXT NOT NULL, subject INTEGER NOT NULL,
        lineage TEXT NOT NULL, role TEXT NOT NULL, stopped INTEGER NOT NULL, discharged INTEGER NOT NULL,
        PRIMARY KEY(repository,run_id,subject,lineage,role));
        CREATE INDEX IF NOT EXISTS updates.epic_runs_subject ON epic_runs(repository, subject);
        CREATE TABLE IF NOT EXISTS updates.epic_index_meta (id INTEGER PRIMARY KEY CHECK(id=1));")?;
    let rows = backfill_rows(directory)?;
    {
        let mut insert = tx.prepare("INSERT INTO updates.epic_runs VALUES (?1,?2,?3,?4,?5,?6,?7)")?;
        for row in &rows {
            insert.execute(params![row.run_id, row.repository, row.subject, row.lineage, row.role, row.stopped, row.discharged])?;
        }
    }
    tx.execute("INSERT INTO updates.epic_index_meta(id) VALUES (1)", [])?;
    tx.commit()?;
    Ok(())
}

pub(in crate::obligations) fn index_ready(db: &Connection) -> Result<bool, Error> {
    Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM updates.sqlite_schema
        WHERE type='table' AND name='epic_index_meta')", [], |row| row.get(0))?)
}

/// Rejects reused epic run IDs and a second active run for one subject.
pub(in crate::obligations) fn check_epic_slot(tx: &Transaction<'_>, run: &Run, responsibility: Scope) -> Result<(), Error> {
    if run.is_epic() && responsibility == Scope::Epic {
        check_epic_slot_mode(tx, run, None)?;
    }
    Ok(())
}

fn check_epic_slot_mode(tx: &Transaction<'_>, run: &Run, source: Option<&Agent>) -> Result<(), Error> {
    let conflict: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM updates.epic_runs WHERE repository=?1 AND
        ((run_id=?3 AND NOT (subject=?2 AND lineage=?4 AND role=?5))
        OR (run_id<>?3 AND subject=?2 AND stopped=0 AND discharged=0)))",
        params![run.repository, subject_i64(run.subject)?, run.run.to_string(),
            source.map_or("", |a| a.lineage.as_str()), source.map_or("", |a| role_name(&a.role))],
        |row| row.get(0))?;
    if conflict { Err(Error::EpicConflict) } else { Ok(()) }
}

/// Records the active owner and terminal flags of an embark run group in the shared index.
pub fn sync_epic_index(
    tx: &Transaction<'_>, run: &Run, agent: &Agent, responsibility: Scope, discharged: bool, stopped: bool, write: bool,
) -> Result<(), Error> {
    if !write || run.workflow != "embark" { return Ok(()); }
    if responsibility == Scope::Epic {
        tx.execute("INSERT INTO updates.epic_runs(run_id,repository,subject,lineage,role,stopped,discharged)
            VALUES (?1,?2,?3,?4,?5,?6,?7) ON CONFLICT(repository,run_id,subject,lineage,role)
            DO UPDATE SET stopped=excluded.stopped,discharged=excluded.discharged",
            params![run.run.to_string(), run.repository, subject_i64(run.subject)?, agent.lineage, role_name(&agent.role), stopped, discharged])?;
    } else if stopped {
        stop_indexed_group(tx, run, agent)?;
    }
    Ok(())
}

pub(in crate::obligations) fn stop_indexed_group(tx: &Transaction<'_>, run: &Run, agent: &Agent) -> Result<(), Error> {
    tx.execute("UPDATE updates.epic_runs SET stopped=1 WHERE repository=?1 AND run_id=?2 AND lineage=?3 AND role=?4",
        params![run.repository, run.run.to_string(), agent.lineage, role_name(&agent.role)])?;
    Ok(())
}

fn indexed_owner(directory: &Path, run: &Run) -> Result<Option<Agent>, Error> {
    let Some(db) = open_readonly(&directory.join("updates.sqlite"))? else { return Ok(None) };
    if !has_table(&db, "epic_runs")? { return Ok(None); }
    let mut statement = db.prepare("SELECT DISTINCT lineage, role FROM epic_runs WHERE repository=?1 AND run_id=?2 LIMIT 2")?;
    let mut rows = statement.query(params![run.repository, run.run.to_string()])?;
    let Some(row) = rows.next()? else { return Ok(None) };
    let (lineage, role): (String, String) = (row.get(0)?, row.get(1)?);
    if rows.next()?.is_some() { return Err(Error::Fenced); }
    let agent = Agent { role: parse_role(&role)?, lineage };
    let path = Store::new(directory, &agent)?.path();
    Ok(if file_has_group(&path, run)? { Some(agent) } else { None })
}

fn scan_owner(directory: &Path, current: &Agent, run: &Run) -> Result<Option<Agent>, Error> {
    let mut owner = None;
    for (path, role, lineage) in store_files(directory)? {
        if lineage == current.lineage && role == role_name(&current.role) { continue; }
        if !file_has_group(&path, run)? { continue; }
        if owner.is_some() { return Err(Error::Fenced); }
        owner = Some(Agent { role: parse_role(role)?, lineage });
    }
    Ok(owner)
}

fn source_group_rows(tx: &Transaction<'_>, run: &Run, revision: u64) -> Result<Vec<(String, String, String)>, Error> {
    let uuid = run.run.to_string();
    let raw: Option<String> = tx.query_row("SELECT record FROM prior_store.obligations
        WHERE run=?1 AND responsibility=?2",
        params![serde_json::to_string(run)?, serde_json::to_string(&Scope::Epic)?], |row| row.get(0)).optional()?;
    let record: Record = serde_json::from_str(&raw.ok_or(Error::Missing)?)?;
    let stopped: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM prior_store.stops
        WHERE json_extract(run,'$.run')=?1 AND json_extract(run,'$.workflow')='embark' AND json_extract(run,'$.repository')=?2)",
        params![uuid, run.repository], |row| row.get(0))?;
    if stopped || record.discharged.is_some() { return Err(Error::Ended); }
    record.check_revision(revision)?;
    let mut statement = tx.prepare("SELECT run, responsibility, record FROM prior_store.obligations
        WHERE json_extract(run,'$.run')=?1 AND json_extract(run,'$.workflow')='embark'
          AND json_extract(run,'$.repository')=?2 ORDER BY run,responsibility")?;
    let rows = statement.query_map(params![uuid, run.repository], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))?
        .collect::<Result<Vec<_>, _>>()?;
    Ok(rows)
}

fn insert_transferred_rows(tx: &Transaction<'_>, rows: Vec<(String, String, String)>, now: u64) -> Result<(), Error> {
    for (key, scope, raw) in rows {
        let mut record: Record = serde_json::from_str(&raw)?;
        record.withdraw_for_transfer(now)?;
        // Ownership is a control change even when there was no delivery to withdraw.
        record.revision += 1;
        tx.execute("INSERT INTO obligations(run,responsibility,record) VALUES (?1,?2,?3)",
            params![key, scope, serde_json::to_string(&record)?])?;
    }
    Ok(())
}

fn move_group(tx: &Transaction<'_>, run: &Run, rows: &[(String, String, String)]) -> Result<(), Error> {
    let epic_key = serde_json::to_string(run)?;
    tx.execute("INSERT INTO owner_bindings(run,binding) SELECT run,binding FROM prior_store.owner_bindings
        WHERE run=?1", [&epic_key])?;
    tx.execute("DELETE FROM prior_store.owner_bindings WHERE run=?1", [&epic_key])?;
    for (key, scope, _) in rows {
        tx.execute("INSERT OR IGNORE INTO prior_store.stops(run) VALUES (?1)", [key])?;
        tx.execute("DELETE FROM prior_store.obligations WHERE run=?1 AND responsibility=?2", params![key, scope])?;
    }
    Ok(())
}

fn find_in_store(path: &Path, run: &Run, exact: bool) -> Result<Vec<(Run, Record, bool)>, Error> {
    let Some(db) = open_readonly(path)? else { return Ok(Vec::new()) };
    let snapshot = db.unchecked_transaction()?;
    if !has_table(&snapshot, "obligations")? { return Ok(Vec::new()); }
    let has_stops = has_table(&snapshot, "stops")?;
    let scope = serde_json::to_string(&Scope::Epic)?;
    let filter = Some((run.repository.as_str(), subject_i64(run.subject)?));
    let rows = epic_rows_for(&snapshot, filter, exact.then(|| run.run.to_string()), &scope)?;
    let mut found = Vec::new();
    for (item, record) in rows {
        let stopped = has_stops && group_stopped(&snapshot, &item)?;
        if exact || (!stopped && record.discharged.is_none()) {
            found.push((item, record, stopped));
        }
    }
    Ok(found)
}

impl Store<'_> {
    /// Reports which other lineage store holds an embark run group, if any.
    pub fn epic_run_owner(&self, run: &Run) -> Result<Option<Agent>, Error> {
        if !run.is_epic() { return Ok(None); }
        match private_directory(self.directory, false) {
            Ok(()) => {}
            Err(error) if error.kind() == ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(error.into()),
        }
        if file_has_group(&self.path(), run)? { return Ok(None); }
        if let Some(agent) = indexed_owner(self.directory, run)? { return Ok(Some(agent)); }
        scan_owner(self.directory, self.agent, run)
    }

    /// Lists active runs for an epic subject, or the exact run including terminal state.
    pub fn find_epic_runs(&self, run: &Run, exact: bool) -> Result<Vec<EpicRunSummary>, Error> {
        if !run.is_epic() { return Err(Error::Invalid); }
        let mut out = Vec::new();
        for (path, role, lineage) in store_files(self.directory)? {
            let current_lineage = lineage == self.agent.lineage && role == role_name(&self.agent.role);
            for (item, record, stopped) in find_in_store(&path, run, exact)? {
                let discharged = record.discharged.is_some();
                out.push(EpicRunSummary {
                    key: format!("{}:{}#{}:run:{}", item.workflow, item.repository, item.subject, item.run),
                    revision: record.revision, stopped, discharged, current_lineage, lineage: lineage.clone(),
                });
            }
            if out.len() > MAX_EPIC_MATCHES { return Err(Error::Fenced); }
        }
        out.sort_by(|a, b| a.key.cmp(&b.key));
        Ok(out)
    }

    /// Moves an active epic run group from another lineage into this store under one atomic transaction.
    pub fn adopt_epic<'r>(&'r self, run: &'r Run, revision: u64, now: u64) -> Result<Inspection<'r>, Error> {
        if !run.is_epic() { return Err(Error::Invalid); }
        let Some(agent) = self.epic_run_owner(run)? else {
            let current = self.execute(run, Scope::Epic, Command::Inspect {}, now)?;
            if current.stopped || current.record.discharged.is_some() { return Err(Error::Ended); }
            current.record.check_revision(revision)?;
            return Ok(current);
        };
        let source = Store::new(self.directory, &agent)?;
        let source_path = source.path();
        Store::check_database(&source_path, false)?;
        let lease = File::open(&source_path)?;
        match lease.try_lock() {
            Ok(()) => {}
            Err(std::fs::TryLockError::WouldBlock) => return Err(Error::Busy),
            Err(std::fs::TryLockError::Error(error)) => return Err(error.into()),
        }
        let mut db = self.open_for_operation(true, false)?;
        self.attach_run_updates(&mut db, run, false)?;
        db.execute("ATTACH DATABASE ?1 AS prior_store", [source_path.to_str().ok_or(Error::Invalid)?])?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        initialize(&tx)?;
        if group_stopped(&tx, run)? || has_group_on(&tx, run)? { return Err(Error::Fenced); }
        let rows = source_group_rows(&tx, run, revision)?;
        check_epic_slot_mode(&tx, run, Some(&agent))?;
        move_group(&tx, run, &rows)?;
        insert_transferred_rows(&tx, rows, now)?;
        tx.execute("DELETE FROM updates.epic_runs WHERE repository=?1 AND run_id=?2 AND subject=?3 AND lineage=?4 AND role=?5",
            params![run.repository, run.run.to_string(), subject_i64(run.subject)?, agent.lineage, role_name(&agent.role)])?;
        sync_epic_index(&tx, run, self.agent, Scope::Epic, false, false, true)?;
        tx.commit()?;
        drop(lease);
        self.execute(run, Scope::Epic, Command::Inspect {}, now)
    }
}
