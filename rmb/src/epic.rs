//! Epic membership, per-child coverage and coordinator notification decisions.
//!
//! All policy lives here in Rust. A native job covers only the child it is
//! bound to, unknown facts never count as empty or runnable, and only complete
//! evidence of the coordinated outcome can establish epic completion.

use crate::obligations::{Failure, Scope};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use uuid::Uuid;

mod graph;
pub use graph::{
    BatchLimits, ChildNode, EpicSnapshot, SnapshotInputs, gather_snapshot, read_membership,
    read_open_blockers,
};

/// Holds per child issue number used in coverage decisions.
pub type ChildHoldMap = std::collections::BTreeMap<u64, std::collections::BTreeSet<Scope>>;

/// Durable coordinator notice identity for one occurrence of an uncovered set.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoverageNotice {
    /// Remembrance identity shared by retries of this occurrence.
    pub id: Uuid,
    /// Monotonic occurrence number after each verified clearance.
    pub generation: u64,
    /// Whether this occurrence has not yet been verified cleared.
    pub active: bool,
    /// Uncovered child numbers whose matter this identity tracks.
    pub children: Vec<u64>,
}

/// Healthy epic polling interval in milliseconds (600 seconds).
pub const EPIC_INTERVAL_MS: u64 = 600_000;
/// Default maximum child subjects per aliased GraphQL batch request.
pub const DEFAULT_BATCH_CHILDREN: usize = 20;

/// One blocking issue entry from a complete `blockedBy` page sequence.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Blocker {
    /// Blocker issue number in the child's repository.
    pub number: u64,
    /// Whether GitHub currently reports this blocker as open.
    pub open: bool,
}

/// Lifecycle of a closing pull request reference for an epic child.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum PullRequestLife {
    /// Pull request is open.
    Open,
    /// Pull request closed without merging.
    Closed,
    /// Pull request merged.
    Merged,
}

/// One closing pull request reference associated with a child.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ClosingPr {
    /// Pull request number.
    pub number: u64,
    /// Current lifecycle, distinguishing merged from closed-unmerged.
    pub life: PullRequestLife,
    /// Source branch, when present.
    pub branch: Option<String>,
}

/// Known native state of one owner-visible Omp job row.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum JobCondition {
    /// Confirmed running background job.
    Running,
    /// Confirmed terminal job with native end time.
    Terminated,
    /// State not established by the native row; never treated as terminated.
    Unknown,
}

/// Native Omp worker facts relevant to child assignment.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WorkerJob {
    /// Native job identifier.
    pub id: String,
    /// Running, confirmed terminated, or unknown state.
    pub condition: JobCondition,
    /// Native job label.
    pub label: Option<String>,
    /// Native subagent registry identifier attached to the job.
    pub agent_id: Option<String>,
    /// Explicit child issue binding supplied by a verified native row, if any.
    pub child_issue: Option<u64>,
}

/// Owner-visible native job facts and native numeric capacity.
#[derive(Clone, Debug, Default)]
pub struct WorkerInventory {
    /// Native `availableSlots` only; never derived from job list lengths.
    pub capacity: Option<u64>,
    /// Parsed owner-visible job rows.
    pub jobs: Vec<WorkerJob>,
    /// False when the bundle or any row is malformed or lacks confirmation.
    pub complete: bool,
}

/// Per-child coverage and coordination facts for one epic Considerance.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct ChildCoverage {
    /// Child issue number.
    pub number: u64,
    /// Whether GitHub reports the child issue open.
    pub open: bool,
    /// Complete open-blocker numbers, or None when the blocker list is unknown.
    pub blockers: Option<Vec<u64>>,
    /// Open closing PR numbers, or None when the PR connection is incomplete.
    pub open_pull_requests: Option<Vec<u64>>,
    /// Issue kind label (such as `research`) when present.
    pub kind: Option<String>,
    /// Running native job IDs matched to this child and no other child.
    pub live_jobs: Vec<String>,
    /// True when worker, capacity, binding or label facts are unknown for this child.
    pub worker_unknown: bool,
    /// True when coverage of this child is held by its own controls.
    pub held: bool,
}

/// Decision for a child, kept independent of sibling failures.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ChildVerdict {
    /// Child is closed and needs no worker coverage.
    Closed,
    /// Child facts are incomplete or uncertain; report uncertainty, never dispatch.
    Unknown,
    /// A live native job is bound to this child and covers it.
    CoveredByWorker,
    /// Child has open blockers or an explicit hold and must wait.
    Constrained,
    /// Capacity is confirmed exhausted; runnable work waits for capacity.
    CapacityFull,
    /// Open, unblocked, unassigned child with free capacity and no hold.
    RunnableUnassigned,
}

impl ChildCoverage {
    /// Verdict using confirmed native capacity and the child's hold state.
    pub fn verdict(&self, capacity: Option<u64>) -> ChildVerdict {
        if !self.open || self.held {
            return if self.open { ChildVerdict::Constrained } else { ChildVerdict::Closed };
        }
        if self.worker_unknown || self.blockers.is_none() {
            return ChildVerdict::Unknown;
        }
        if !self.live_jobs.is_empty() {
            return ChildVerdict::CoveredByWorker;
        }
        if !self.blockers.as_ref().is_some_and(Vec::is_empty) {
            return ChildVerdict::Constrained;
        }
        match capacity {
            Some(slots) if slots > 0 => ChildVerdict::RunnableUnassigned,
            Some(_) => ChildVerdict::CapacityFull,
            None => ChildVerdict::Unknown,
        }
    }

    /// Open-blocker list for durable `Record.blockers` inspection (None = unknown).
    pub fn record_blockers(&self) -> Option<Vec<u64>> {
        self.blockers.clone()
    }

    /// Whether the coordinator needs a Remembrance naming this child now.
    pub fn needs_coordinator(&self, capacity: Option<u64>) -> bool {
        self.verdict(capacity) == ChildVerdict::RunnableUnassigned
    }
}

/// Map a GitHub transport/read failure onto durable obligation failure state.
pub fn failure_for_gap(gap: &crate::github::Gap) -> Failure {
    use crate::github::Gap;
    match gap {
        Gap::Http(401 | 403) => Failure::Denied,
        Gap::Limited(_) | Gap::Http(429) => Failure::RateLimited,
        Gap::Transport => Failure::Timeout,
        _ => Failure::Incomplete,
    }
}

/// Collect open blocker numbers from a complete blocker list.
pub fn open_blocker_numbers(rows: &[Blocker]) -> Vec<u64> {
    let mut numbers: Vec<u64> = rows.iter().filter(|b| b.open).map(|b| b.number).collect();
    numbers.sort_unstable();
    numbers.dedup();
    numbers
}

/// Parse the native job bundle supplied by the thin JavaScript adapter.
pub fn parse_worker_inventory(bundle: Option<&Value>) -> WorkerInventory {
    let Some(bundle) = bundle.filter(|v| v.is_object()) else {
        return WorkerInventory { complete: false, ..WorkerInventory::default() };
    };
    let capacity = bundle.get("available_slots").and_then(Value::as_u64);
    let Some(rows) = bundle.get("manager_jobs").and_then(Value::as_array) else {
        return WorkerInventory { capacity, complete: false, ..WorkerInventory::default() };
    };
    let mut jobs = Vec::with_capacity(rows.len());
    let mut complete = capacity.is_some();
    for row in rows {
        match parse_job_row(row) {
            Some(job) => jobs.push(job),
            None => complete = false,
        }
    }
    WorkerInventory { capacity, jobs, complete }
}

fn parse_job_row(row: &Value) -> Option<WorkerJob> {
    let object = row.as_object()?;
    let id = object.get("id")?.as_str().filter(|s| !s.is_empty())?.to_owned();
    let label = object.get("label").and_then(Value::as_str).map(str::to_owned);
    let agent_id = object.get("agentId").and_then(Value::as_str).map(str::to_owned);
    let child_issue = object
        .get("child_issue")
        .or_else(|| object.get("issue"))
        .and_then(Value::as_u64);
    if object.get("found").and_then(Value::as_bool) == Some(false) {
        return Some(WorkerJob { id, condition: JobCondition::Unknown, label, agent_id, child_issue });
    }
    let condition = match object.get("status").and_then(Value::as_str) {
        Some("running") => JobCondition::Running,
        Some("completed" | "failed" | "cancelled")
            if object.get("endTime").and_then(Value::as_u64).is_some() =>
        {
            JobCondition::Terminated
        }
        _ => JobCondition::Unknown,
    };
    Some(WorkerJob { id, condition, label, agent_id, child_issue })
}

/// Return true only when this exact running job ID covers the bound child.
pub fn job_covers_child(job: &WorkerJob, child: u64, bound_job: Option<&str>) -> bool {
    if job.condition != JobCondition::Running {
        return false;
    }
    if let Some(explicit) = job.child_issue
        && explicit != child
    {
        return false;
    }
    match bound_job {
        Some(bound) => job.id == bound,
        None => job.child_issue == Some(child),
    }
}

/// Hold scopes that suspend coordinator coverage of an individual child.
pub fn child_held(holds: &BTreeSet<Scope>) -> bool {
    [Scope::Child, Scope::Epic, Scope::Delivery]
        .iter()
        .any(|scope| holds.contains(scope))
}

/// Stable Remembrance identity for one uncovered-child set so hints and
/// restarts never replenish retry budgets or repeat a settled notification.
pub fn coverage_remembrance(repository: &str, epic: u64, children: &[u64], generation: u64) -> Uuid {
    let mut sorted = children.to_vec();
    sorted.sort_unstable();
    sorted.dedup();
    let digest = Sha256::digest(format!("rmb-epic-coverage:{repository}:{epic}:{generation}:{sorted:?}").as_bytes());
    let mut bytes = [0u8; 16];
    bytes.copy_from_slice(&digest[..16]);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    Uuid::from_bytes(bytes)
}

/// Sorted unique child issue numbers whose verdict needs coordinator Intonation now.
pub fn uncovered_children(coverages: &[ChildCoverage], capacity: Option<u64>) -> Vec<u64> {
    let mut numbers: Vec<u64> = coverages
        .iter()
        .filter(|c| c.needs_coordinator(capacity))
        .map(|c| c.number)
        .collect();
    numbers.sort_unstable();
    numbers.dedup();
    numbers
}

/// Map child number to its bound worker job ID from durable child records.
pub type WorkerBindings = BTreeMap<u64, String>;
