use super::Live;
use rmb::epic::{
    BatchLimits, ChildCoverage, ChildVerdict, EpicSnapshot, SnapshotInputs, coverage_remembrance,
    failure_for_gap, gather_snapshot,
};
use rmb::github::Gap;
use rmb::obligations::{Attention, DeliveryState, Event, Failure, Inspection, Run, Scope};
use rmb::obligations::schedule::{Decision, Examination, Output};
use std::time::{SystemTime, UNIX_EPOCH};

fn incomplete() -> Examination {
    Examination {
        evidence: Event::Failed(Failure::Incomplete),
        changed: false,
        earlier: None,
        reconciled: None,
    }
}

fn needs_capacity(coverage: &ChildCoverage, capacity: Option<u64>) -> bool {
    capacity.is_none() && coverage.verdict(Some(0)) == ChildVerdict::CapacityFull
}

fn child_event(coverage: &ChildCoverage, capacity: Option<u64>) -> Event {
    if coverage.verdict(capacity) == ChildVerdict::Unknown {
        return Event::Failed(Failure::Incomplete);
    }
    let attention = coverage.needs_coordinator(capacity).then_some(Attention::Stalled);
    Event::Examined { blockers: coverage.record_blockers(), attention, completion: None }
}

fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64
}

impl Live<'_> {
    pub(super) fn capacity_gap(&self, work: &Inspection<'_>) -> bool {
        let epic_run = match work.responsibility {
            Scope::Epic => work.run.clone(),
            Scope::Child => match work.record.epic {
                Some(number) => work.run.for_subject(number),
                None => return false,
            },
            _ => return false,
        };
        let Ok(key) = serde_json::to_string(&epic_run) else { return false };
        let Some(snapshot) = self.epic_cache.get(&key) else { return false };
        if work.responsibility == Scope::Child {
            snapshot.child(work.run.subject().1)
                .is_some_and(|child| needs_capacity(child, snapshot.workers.capacity))
        } else {
            snapshot.coverage.iter().any(|child| needs_capacity(child, snapshot.workers.capacity))
        }
    }

    fn snapshot_for(&mut self, epic_run: &Run) -> Result<EpicSnapshot, Gap> {
        let (full_repo, epic_number) = epic_run.subject();
        let (host, repository) = full_repo.split_once('/').ok_or(Gap::Invalid)?;
        let cache_key = serde_json::to_string(epic_run).map_err(|_| Gap::Incomplete)?;
        let reads = self.reads.as_ref().ok_or(Gap::Http(403))?;
        if !reads.serves(host) {
            return Err(Gap::Http(403));
        }
        if reads.shareable_access() {
            if let Some(cached) = self.epic_cache.get(&cache_key) {
                return Ok(cached.clone());
            }
        } else {
            // Keep the new snapshot only for decisions about this examination.
            self.epic_cache.remove(&cache_key);
        }
        let native = self.native.clone().unwrap_or_default();
        let (bindings, holds) = match &self.store {
            Some(store) => store.epic_child_controls(epic_run).map_err(|_| Gap::Incomplete)?,
            None => Default::default(),
        };
        let input = SnapshotInputs {
            native: &native, repository, epic: epic_number,
            limits: BatchLimits::default(), bindings: &bindings, holds: &holds, now_ms: now_ms(),
        };
        let snapshot = gather_snapshot(reads, &input)?;
        self.epic_cache.insert(cache_key, snapshot.clone());
        Ok(snapshot)
    }

    fn sync_children(&self, epic_run: &Run, snapshot: &EpicSnapshot, now: u64) {
        let Some(store) = self.store else { return };
        let open: Vec<u64> = snapshot.children.iter().filter(|c| c.open).map(|c| c.number).collect();
        let _ = store.retire_epic_children(epic_run, &open);
        if let Ok(created) = store.ensure_epic_children(epic_run, &open, now) {
            for (child_run, revision) in created {
                if let Some(coverage) = snapshot.child(child_run.subject().1) {
                    let event = child_event(coverage, snapshot.workers.capacity);
                    let _ = store.record(&child_run, Scope::Child, revision, event, now);
                }
            }
        }
    }

    pub(crate) fn examine_epic(&mut self, work: &Inspection<'_>) -> Examination {
        if let Ok(key) = serde_json::to_string(work.run) {
            self.epic_cache.remove(&key);
        }
        let snapshot = match self.snapshot_for(work.run) {
            Ok(snapshot) => snapshot,
            Err(gap) => {
                let evidence = self.gap(failure_for_gap(&gap));
                return Examination { evidence, changed: false, earlier: None, reconciled: None };
            }
        };
        self.sync_children(work.run, &snapshot, now_ms());
        if snapshot.coverage.iter().any(|child| needs_capacity(child, snapshot.workers.capacity)) {
            return incomplete();
        }
        if let Some(store) = &self.store {
            let capacity = snapshot.workers.capacity;
            let _ = store.clear_epic_notice(work.run, |number| {
                snapshot.child(number).is_none_or(|c| !c.open || c.verdict(capacity) == ChildVerdict::CoveredByWorker)
            });
        }
        let uncovered = snapshot.uncovered();
        let attention = (!uncovered.is_empty()).then_some(Attention::Stalled);
        let changed = work.record.attention != attention;
        Examination {
            evidence: Event::Examined { blockers: None, attention, completion: snapshot.completion() },
            changed,
            earlier: None,
            reconciled: None,
        }
    }

    pub(crate) fn examine_child(&mut self, work: &Inspection<'_>) -> Examination {
        let epic_number = match work.record.epic {
            Some(number) => Some(number),
            None => match &self.store {
                Some(store) => store.epic_number_for(work.run).ok().flatten(),
                None => None,
            },
        };
        let Some(epic_number) = epic_number else { return incomplete() };
        let epic_run = work.run.for_subject(epic_number);
        let snapshot = match self.snapshot_for(&epic_run) {
            Ok(snapshot) => snapshot,
            Err(gap) => {
                let evidence = self.gap(failure_for_gap(&gap));
                return Examination { evidence, changed: false, earlier: None, reconciled: None };
            }
        };
        let coverage = snapshot.child(work.run.subject().1).filter(|c| c.open);
        let Some(coverage) = coverage else {
            if let Some(store) = &self.store {
                let open: Vec<u64> = snapshot.children.iter().filter(|c| c.open).map(|c| c.number).collect();
                let _ = store.retire_epic_children(&epic_run, &open);
            }
            return incomplete();
        };
        let event = child_event(coverage, snapshot.workers.capacity);
        let failed = matches!(event, Event::Failed(_));
        Examination {
            evidence: event,
            changed: failed || work.record.blockers != coverage.record_blockers(),
            earlier: None,
            reconciled: None,
        }
    }

    pub(crate) fn decide_epic(&mut self, work: &Inspection<'_>) -> Decision {
        self.epic_notice_plan = None;
        let Ok(cache_key) = serde_json::to_string(work.run) else { return Decision::Wait };
        let Some(snapshot) = self.epic_cache.get(&cache_key) else { return Decision::Wait };
        if work.stopped || work.record.discharged.is_some() || work.unresolved.is_some()
            || snapshot.completion().is_some()
        {
            return Decision::Wait;
        }
        let uncovered = snapshot.uncovered();
        if uncovered.is_empty() {
            return Decision::Wait;
        }
        if matches!(work.record.delivery.as_ref().map(|d| &d.state),
            Some(DeliveryState::Running | DeliveryState::Queued | DeliveryState::Admitted))
        {
            return Decision::Defer;
        }
        let (repo, epic) = work.run.subject();
        let Some(store) = &self.store else {
            return Decision::Emit(Output::Remembrance(coverage_remembrance(repo, epic, &uncovered, 1)));
        };
        match store.epic_notice_to_emit(work.run, &uncovered, now_ms()).unwrap_or_default() {
            Some(plan) => {
                let id = plan.0;
                self.epic_notice_plan = Some(plan);
                Decision::Emit(Output::Remembrance(id))
            }
            None => Decision::Wait,
        }
    }
}
