use crate::privacy::{private_directory, private_file};
use headers::{CacheControl, ETag, HeaderMapExt};
use rusqlite::{Connection, OpenFlags, params};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{path::PathBuf, time::Duration};
use ureq::http::HeaderMap;

use super::{Access, Projection, Request};

pub(super) const CAPACITY: u32 = 256;
const MAX_BYTES: usize = 64 * 1024;

pub(super) struct Cache(pub PathBuf);

// Never persist a raw URL, access context, or pagination query. Only a numeric
// successor on the same route can be reconstructed without retaining secrets.
pub(super) struct Entry {
    pub tag: String,
    pub facts: Value,
    pub next: Option<u32>,
}

pub(super) type Key = [u8; 32];

pub(super) fn key(access: &Access, request: &Request, url: &str) -> Option<Key> {
    if !access.shareable()
        || !matches!(
            request,
            Request::Get {
                projection: Projection::Tip | Projection::Comments,
                ..
            }
        )
    {
        return None;
    }
    let super::request::Credentials::Direct { identity, scope, .. } = &access.credentials else {
        return None;
    };
    let identity = serde_json::to_vec(&(identity, scope, request, url)).ok()?;
    Some(Sha256::digest(identity).into())
}

fn directive(headers: &HeaderMap, name: &str) -> bool {
    headers.get_all("cache-control").iter().any(|v| {
        v.to_str().is_ok_and(|s| {
            s.split(',').any(|part| {
                part.split('=')
                    .next()
                    .unwrap()
                    .trim()
                    .eq_ignore_ascii_case(name)
            })
        })
    })
}

pub(super) fn reusable(headers: &HeaderMap) -> bool {
    storable(headers) && !directive(headers, "no-cache")
}

pub(super) fn storable(headers: &HeaderMap) -> bool {
    // A private cache can revalidate no-cache, but may not retain no-store.
    (!headers.contains_key("cache-control")
        || headers
            .typed_get::<CacheControl>()
            .is_some_and(|c| !c.no_store()))
        && !directive(headers, "no-store")
        && headers.get_all("vary").iter().all(|v| {
            v.to_str().is_ok_and(|v| {
                v.split(',').all(|part| {
                    matches!(
                        part.trim().to_ascii_lowercase().as_str(),
                        "accept"
                            | "accept-encoding"
                            | "authorization"
                            | "x-github-api-version"
                            | "user-agent"
                    )
                })
            })
        })
}

pub(super) fn validator(headers: &HeaderMap) -> Option<&str> {
    headers.typed_get::<ETag>()?;
    let tag = headers.get("etag")?.to_str().ok()?;
    (tag.len() <= 256 && headers.get_all("etag").iter().count() == 1).then_some(tag)
}

impl Cache {
    fn open(&self) -> Option<Connection> {
        let path = self.0.join("github.sqlite3");
        private_directory(&self.0, true).ok()?;
        private_file(&path, true).ok()?;
        for suffix in ["-journal", "-wal", "-shm"] {
            match private_file(&self.0.join(format!("github.sqlite3{suffix}")), false) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
                Ok(()) if suffix == "-journal" => (),
                _ => return None,
            }
        }
        let db = Connection::open_with_flags(
            path,
            OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NOFOLLOW,
        )
        .ok()?;
        db.busy_timeout(Duration::from_millis(100)).ok()?;
        db.execute_batch(
            "CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY, key BLOB UNIQUE NOT NULL, etag TEXT NOT NULL,
            facts BLOB NOT NULL, next INTEGER)",
        )
        .ok()?;
        Some(db)
    }

    pub fn load(&self, key: &Key) -> Option<Entry> {
        let db = self.open()?;
        let (tag, data, next): (String, Vec<u8>, Option<u32>) = db
            .query_row(
                "SELECT etag, facts, next FROM entries WHERE key=? AND length(facts)<=?",
                params![key, MAX_BYTES as u32],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )
            .ok()?;
        let mut headers = HeaderMap::new();
        headers.insert("etag", tag.parse().ok()?);
        validator(&headers)?;
        Some(Entry {
            tag,
            facts: serde_json::from_slice(&data).ok()?,
            next,
        })
    }

    // Never retain an open handle or a transaction while waiting on GitHub.
    pub fn replace(
        &self,
        key: &Key,
        entry: Option<(&str, &Value, Option<u32>)>,
        validated: Option<&str>,
    ) -> Option<()> {
        let mut db = self.open()?;
        let tx = db.transaction().ok()?;
        // A 304 can evict only the validator actually sent. A 200 supersedes it.
        tx.execute(
            "DELETE FROM entries WHERE key=?1 AND (?2 IS NULL OR etag=?2)",
            params![key, validated],
        )
        .ok()?;
        if let Some((tag, facts, next)) = entry {
            let data = serde_json::to_vec(facts).ok()?;
            if data.len() <= MAX_BYTES {
                tx.execute(
                    "INSERT INTO entries(key,etag,facts,next) VALUES (?,?,?,?)",
                    params![key, tag, data, next],
                )
                .ok()?;
                tx.execute("DELETE FROM entries WHERE id IN (SELECT id FROM entries ORDER BY id DESC LIMIT -1 OFFSET ?)", [CAPACITY]).ok()?;
            }
        }
        tx.commit().ok()
    }
}
