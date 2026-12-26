use super::*;
use rusqlite::{OptionalExtension, TransactionBehavior, params};
use std::collections::BTreeMap;

pub type NoticePlanTuple = (uuid::Uuid, u64, Vec<u64>, Vec<u64>, bool);

/// Worker job bindings and child hold sets for one epic group.
pub type EpicChildControls = (BTreeMap<u64, String>, crate::epic::ChildHoldMap);

impl Store<'_> {
    /// Fences legacy embark watches for epics already owned by Remembrancer.
    pub fn covers_epic(&self, identity: &str) -> Result<bool, Error> {
        let db = match self.open(false, true) {
            Ok(db) => db,
            Err(Error::File(e)) if e.kind() == std::io::ErrorKind::NotFound => return Ok(false),
            Err(error) => return Err(error),
        };
        Ok(db.query_row(
            "SELECT EXISTS(SELECT 1 FROM obligations
             WHERE responsibility = ?1
             AND json_extract(run,'$.repository') || '/' || json_extract(run,'$.subject') = ?2)",
            params![serde_json::to_string(&Scope::Epic)?, identity.to_ascii_lowercase()], |row| row.get(0),
        )?)
    }

    /// Collects worker bindings and holds from durable child rows of one epic run.
    pub fn epic_child_controls(&self, epic_run: &Run) -> Result<EpicChildControls, Error> {
        let mut bindings = BTreeMap::new();
        let mut holds = BTreeMap::new();
        let rows = self.child_rows()?;
        for (run, rec) in rows {
            if run.run != epic_run.run || run.repository != epic_run.repository
                || run.workflow != epic_run.workflow || run.subject == epic_run.subject
                || rec.discharged.is_some()
            {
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
            if run.run == child_run.run && run.workflow == child_run.workflow
                && run.repository == child_run.repository
            {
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

    /// Lists bound native job IDs on active child rows for adapter job lookup.
    pub fn bound_worker_jobs(&self) -> Result<Vec<String>, Error> {
        let mut jobs: Vec<String> = self.child_rows()?.into_iter()
            .filter(|(_, rec)| rec.discharged.is_none())
            .filter_map(|(_, rec)| rec.worker_job).collect();
        jobs.sort();
        jobs.dedup();
        Ok(jobs)
    }

    /// Ensures durable child coverage rows exist for current open epic children.
    pub fn ensure_epic_children(&self, epic_run: &Run, open_children: &[u64], now: u64) -> Result<Vec<(Run, u64)>, Error> {
        let mut created = Vec::new();
        for &number in open_children {
            let child_run = epic_run.for_subject(number);
            if let Some(revision) = self.insert_child_row(&child_run, epic_run.subject, now)? {
                created.push((child_run, revision));
            }
        }
        Ok(created)
    }

    fn insert_child_row(&self, child_run: &Run, epic: u64, now: u64) -> Result<Option<u64>, Error> {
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
            let mut rec: Record = serde_json::from_str(&raw)?;
            let reactivated = rec.discharged.is_some();
            if rec.epic != Some(epic) || reactivated {
                rec.epic = Some(epic);
                if reactivated {
                    rec.discharged = None;
                    rec.completion = None;
                    rec.plan.due = now;
                }
                let revision = rec.revision;
                tx.execute("UPDATE obligations SET record=?1 WHERE run=?2 AND responsibility=?3",
                    params![serde_json::to_string(&rec)?, key, scope])?;
                tx.commit()?;
                return Ok(if reactivated { Some(revision) } else { None });
            }
            return Ok(None);
        }
        let mut record = Record::new(
            Authority::Observe,
            Plan { next: Step::WaitDependency, due: now.saturating_add(crate::epic::EPIC_INTERVAL_MS) },
        );
        record.epic = Some(epic);
        let revision = record.revision;
        tx.execute("INSERT INTO obligations VALUES (?,?,?)", params![key, scope, serde_json::to_string(&record)?])?;
        tx.commit()?;
        Ok(Some(revision))
    }

    /// Retires closed or removed child rows on verified graph evidence so they never reschedule.
    pub fn retire_epic_children(&self, epic_run: &Run, keep_open: &[u64]) -> Result<(), Error> {
        let mut db = self.open(true, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let scope = serde_json::to_string(&Scope::Child)?;
        let rows: Vec<(String, String)> = {
            let mut query = tx.prepare("SELECT run, record FROM obligations WHERE responsibility = ?1")?;
            let mapped = query.query_map([&scope], |row| {
                Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
            })?;
            mapped.collect::<Result<Vec<_>, _>>()?
        };
        for (key, raw) in rows {
            let run: Run = serde_json::from_str(&key)?;
            let mut rec: Record = serde_json::from_str(&raw)?;
            if run.run == epic_run.run && run.repository == epic_run.repository
                && run.workflow == epic_run.workflow && rec.epic == Some(epic_run.subject)
                && rec.discharged.is_none() && !keep_open.contains(&run.subject)
            {
                rec.discharged = Some(Completion::Terminated);
                tx.execute("UPDATE obligations SET record=?1 WHERE run=?2 AND responsibility=?3",
                    params![serde_json::to_string(&rec)?, key, scope])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    fn edit_epic_record<T>(&self, epic_run: &Run, edit: impl FnOnce(&mut Record) -> T) -> Result<Option<T>, Error> {
        let mut db = self.open(true, false)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let key = serde_json::to_string(epic_run)?;
        let scope = serde_json::to_string(&Scope::Epic)?;
        let raw: Option<String> = tx.query_row(
            "SELECT record FROM obligations WHERE run=?1 AND responsibility=?2",
            params![key, scope], |row| row.get(0),
        ).optional()?;
        let Some(raw) = raw else { return Ok(None) };
        let mut rec: Record = serde_json::from_str(&raw)?;
        let value = edit(&mut rec);
        tx.execute("UPDATE obligations SET record=?1 WHERE run=?2 AND responsibility=?3",
            params![serde_json::to_string(&rec)?, key, scope])?;
        tx.commit()?;
        Ok(Some(value))
    }

    /// Prunes only verified-resolved children (worker-covered, closed, removed) from tracked set.
    pub fn clear_epic_notice(&self, epic_run: &Run, is_resolved: impl Fn(u64) -> bool) -> Result<(), Error> {
        self.edit_epic_record(epic_run, |rec| {
            if let Some(notice) = &mut rec.coverage_notice
                && notice.active
            {
                notice.children.retain(|n| !is_resolved(*n));
                if notice.children.is_empty() {
                    notice.active = false;
                }
            }
        })?;
        Ok(())
    }

    /// Read-only notice plan returning (id, generation, tracked children, target children) for only new matters or due retries.
    pub fn epic_notice_to_emit(&self, epic_run: &Run, uncovered: &[u64], now: u64) -> Result<Option<NoticePlanTuple>, Error> {
        let db = match self.open(false, true) {
            Ok(db) => db,
            Err(Error::File(e)) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(error),
        };
        let raw: Option<String> = db.query_row(
            "SELECT record FROM obligations WHERE run=?1 AND responsibility=?2",
            params![serde_json::to_string(epic_run)?, serde_json::to_string(&Scope::Epic)?],
            |row| row.get(0),
        ).optional()?;
        let Some(raw) = raw else { return Ok(None) };
        let rec: Record = serde_json::from_str(&raw)?;
        Ok(plan_epic_notice(epic_run, &rec, uncovered, now))
    }

    /// Commits exact planned notice identity, targets and remaining-new-child deferral after BeginDelivery admission.
    pub fn commit_epic_notice(&self, epic_run: &Run, plan: (uuid::Uuid, u64, Vec<u64>, Vec<u64>, bool)) -> Result<(), Error> {
        let (id, generation, tracked, targets, defer_rest) = plan;
        self.edit_epic_record(epic_run, |rec| {
            rec.coverage_notice = Some(crate::epic::CoverageNotice {
                id, generation, active: true, children: tracked, targets,
            });
            rec.deferred = defer_rest;
        })?;
        Ok(())
    }
}

fn retry_at_for(rec: &Record, notice: Option<&crate::epic::CoverageNotice>) -> Option<u64> {
    let d = rec.delivery.as_ref()?;
    let n = notice?;
    (d.remembrance == n.id && d.state != crate::obligations::DeliveryState::Finished && d.remaining > 0)
        .then_some(d.retry_at).flatten()
}

fn plan_epic_notice(epic_run: &Run, rec: &Record, uncovered: &[u64], now: u64) -> Option<NoticePlanTuple> {
    let prior = rec.coverage_notice.as_ref();
    let notice = prior.filter(|n| n.active);
    let tracked = notice.map_or_else(Vec::new, |n| n.children.clone());
    let mut surviving_targets: Vec<u64> = notice.into_iter()
        .flat_map(|n| n.targets.iter())
        .filter(|t| uncovered.contains(t))
        .copied().collect();
    surviving_targets.sort_unstable();
    surviving_targets.dedup();
    if let Some(at) = retry_at_for(rec, notice)
        && !surviving_targets.is_empty()
    {
        if at > now {
            return None;
        }
        let n = notice?;
        let defer_rest = uncovered.iter().any(|u| !tracked.contains(u));
        return Some((n.id, n.generation, tracked, surviving_targets, defer_rest));
    }
    let mut newly: Vec<u64> = uncovered.iter().filter(|n| !tracked.contains(n)).copied().collect();
    newly.sort_unstable();
    newly.dedup();
    if newly.is_empty() {
        return None;
    }
    let generation = prior.map_or(1, |n| n.generation.saturating_add(1));
    let mut children = tracked;
    children.extend(newly.iter().copied());
    children.sort_unstable();
    children.dedup();
    let (repo, epic) = epic_run.subject();
    let id = crate::epic::coverage_remembrance(repo, epic, &newly, generation);
    Some((id, generation, children, newly, false))
}
