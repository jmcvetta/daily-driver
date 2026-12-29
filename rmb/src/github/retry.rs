use super::{Access, Gap};
use crate::privacy::{private_directory, private_file};
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};
use sha2::{Digest, Sha256};
use std::{io::ErrorKind, path::{Path, PathBuf}, time::{Duration, SystemTime, UNIX_EPOCH}};

// Separate from disposable validators: deleting the cache cannot clear a server limit.
pub(super) struct Limit {
    directory: PathBuf,
    key: [u8; 32],
}

impl Limit {
    pub(super) fn new(state: &Path, access: &Access) -> Self {
        use super::request::Credentials;
        let root = access.endpoint.as_str();
        let context = match &access.credentials {
            Credentials::Direct { identity, scope, .. } => serde_json::to_vec(&(root, identity, scope)),
            // Retain server backoff across invocations, without trusting the broker
            // to tell us which account or permission set answered a read.
            Credentials::Delegated => serde_json::to_vec(&(root, "delegated-gh")),
        };
        let key = Sha256::digest(context.unwrap()).into();
        Self { directory: state.join("github-limits"), key }
    }

    fn open(&self, create: bool) -> Result<Connection, Gap> {
        let path = self.directory.join("limits.sqlite3");
        private_directory(&self.directory, create).map_err(|_| Gap::Transport)?;
        private_file(&path, create).map_err(|_| Gap::Transport)?;
        for suffix in ["-journal", "-wal", "-shm"] {
            match private_file(&self.directory.join(format!("limits.sqlite3{suffix}")), false) {
                Err(e) if e.kind() == ErrorKind::NotFound => (),
                Ok(()) if suffix == "-journal" => (),
                _ => return Err(Gap::Transport),
            }
        }
        let access = if create { OpenFlags::SQLITE_OPEN_READ_WRITE } else { OpenFlags::SQLITE_OPEN_READ_ONLY };
        Connection::open_with_flags(path, access | OpenFlags::SQLITE_OPEN_NOFOLLOW).map_err(|_| Gap::Transport)
    }

    pub(super) fn load(&self) -> Result<Option<SystemTime>, Gap> {
        if !self.directory.try_exists().map_err(|_| Gap::Transport)? {
            return Ok(None);
        }
        let db = self.open(false)?;
        let saved: Option<i64> = db.query_row("SELECT until_ns FROM limits WHERE scope=?", [self.key],
            |row| row.get(0)).optional().map_err(|_| Gap::Transport)?;
        saved.map(|ns| {
            let nanos = u64::try_from(ns).map_err(|_| Gap::Transport)?;
            UNIX_EPOCH.checked_add(Duration::from_nanos(nanos)).ok_or(Gap::Transport)
        }).transpose()
    }

    pub(super) fn save(&self, until: SystemTime) -> Result<(), Gap> {
        let duration = until.duration_since(UNIX_EPOCH).map_err(|_| Gap::Transport)?;
        let ns = i64::try_from(duration.as_nanos()).map_err(|_| Gap::Transport)?;
        let db = self.open(true)?;
        db.execute_batch("CREATE TABLE IF NOT EXISTS limits(scope BLOB PRIMARY KEY, until_ns INTEGER NOT NULL)")
            .map_err(|_| Gap::Transport)?;
        db.execute("INSERT INTO limits VALUES(?,?) ON CONFLICT(scope) DO UPDATE SET until_ns=max(until_ns,excluded.until_ns)",
            params![self.key, ns]).map_err(|_| Gap::Transport)?;
        Ok(())
    }
}
