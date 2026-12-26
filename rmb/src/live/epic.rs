use super::Live;
use rmb::epic::{
    BatchLimits, ChildCoverage, EpicSnapshot, SnapshotInputs, coverage_remembrance,
    failure_for_gap, gather_snapshot,
};
use rmb::github::{Client, Gap};
use rmb::obligations::{Attention, Event, Failure, Inspection, Run, Scope};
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

fn child_event(coverage: &ChildCoverage, capacity: Option<u64>) -> Event {
    if coverage.blockers.is_none() {
        return Event::Failed(Failure::Incomplete);
    }
    let attention = coverage.needs_coordinator(capacity).then_some(Attention::Stalled);
    Event::Examined { blockers: coverage.record_blockers(), attention, completion: None }
}

fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64
}

impl Live<'_> {
    fn snapshot_for(&mut self, epic_run: &Run) -> Result<EpicSnapshot, Gap> {
        let (full_repo, epic_number) = epic_run.subject();
        let repository = full_repo.split_once('/').map_or(full_repo, |(_, r)| r).to_owned();
        if let Some(cached) = self.epic_snapshot.as_ref()
            && cached.epic_number == epic_number && cached.repository == repository
        {
            return Ok(cached.clone());
        }
        let reads = self.reads.as_ref().ok_or(Gap::Incomplete)?;
        let native = self.native.clone().unwrap_or_default();
        let (bindings, holds) = match &self.store {
            Some(store) => store.epic_child_controls(epic_run).map_err(|_| Gap::Incomplete)?,
            None => Default::default(),
        };
        let input = SnapshotInputs {
            native: &native, repository: &repository, epic: epic_number,
            limits: BatchLimits::default(), bindings: &bindings, holds: &holds, now_ms: now_ms(),
        };
        let snapshot = gather_snapshot(reads, &input)?;
        self.epic_snapshot = Some(snapshot.clone());
        Ok(snapshot)
    }

    fn sync_children(&self, epic_run: &Run, snapshot: &EpicSnapshot, now: u64) {
        let Some(store) = self.store else { return };
        let open: Vec<u64> = snapshot.children.iter().filter(|c| c.open).map(|c| c.number).collect();
        if let Ok(created) = store.ensure_epic_children(epic_run, &open, now) {
            for child_run in created {
                if let Some(coverage) = snapshot.child(child_run.subject().1) {
                    let event = child_event(coverage, snapshot.workers.capacity);
                    let _ = store.record(&child_run, Scope::Child, 1, event, now);
                }
            }
        }
    }

    pub(crate) fn examine_epic(&mut self, work: &Inspection<'_>) -> Examination {
        let snapshot = match self.snapshot_for(work.run) {
            Ok(snapshot) => snapshot,
            Err(gap) => {
                let failure = failure_for_gap(&gap);
                let earlier = if matches!(failure, Failure::RateLimited) { retry_at_ms(self) } else { None };
                return Examination { evidence: Event::Failed(failure), changed: false, earlier, reconciled: None };
            }
        };
        self.sync_children(work.run, &snapshot, now_ms());
        if !snapshot.workers.complete {
            return incomplete();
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
                return Examination {
                    evidence: Event::Failed(failure_for_gap(&gap)), changed: false, earlier: None, reconciled: None,
                };
            }
        };
        let Some(coverage) = snapshot.child(work.run.subject().1) else { return incomplete() };
        if coverage.blockers.is_none() {
            return Examination {
                evidence: Event::Failed(Failure::Incomplete),
                changed: work.record.blockers.is_some(),
                earlier: None,
                reconciled: None,
            };
        }
        Examination {
            evidence: child_event(coverage, snapshot.workers.capacity),
            changed: work.record.blockers != coverage.record_blockers(),
            earlier: None,
            reconciled: None,
        }
    }

    pub(crate) fn decide_epic(&mut self, work: &Inspection<'_>) -> Decision {
        let Some(snapshot) = self.epic_snapshot.as_ref() else { return Decision::Wait };
        if work.stopped || work.record.discharged.is_some() || work.unresolved.is_some()
            || !snapshot.workers.complete || snapshot.completion().is_some()
        {
            return Decision::Wait;
        }
        let uncovered = snapshot.uncovered();
        if uncovered.is_empty() {
            return Decision::Wait;
        }
        let (repo, epic) = work.run.subject();
        let id = coverage_remembrance(repo, epic, &uncovered);
        Decision::Emit(Output::Remembrance(id))
    }
}

fn retry_at_ms(live: &Live<'_>) -> Option<u64> {
    let at = live.client.and_then(Client::retry_at)?;
    at.duration_since(UNIX_EPOCH).ok().and_then(|d| u64::try_from(d.as_millis()).ok())
}
