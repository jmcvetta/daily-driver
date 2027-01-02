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
    /// Intoned child numbers still unresolved in the current tracked set.
    pub children: Vec<u64>,
    /// Newly uncovered child numbers named by the Remembrance for this notice identity.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub targets: Vec<u64>,
    /// Heartbeat identifying each reported quiet spell, separate from loss of assignment.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub quiet_since: BTreeMap<u64, u64>,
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
    /// Last native heartbeat for a running task known to have no active owned jobs.
    pub idle_since: Option<u64>,
}

/// Native worker capacity, preserving an exact count when reported.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum WorkerCapacity {
    /// Exact number of free slots from native `availableSlots`.
    AvailableSlots(u64),
    /// Native `atCapacity` is false; the exact count is unknown.
    Free,
    /// Native `atCapacity` is true; no exact count was reported.
    Full,
    /// No valid native capacity evidence was reported.
    #[default]
    Unknown,
}

/// Owner-visible native job facts and capacity, obtained independently.
#[derive(Clone, Debug, Default)]
pub struct WorkerInventory {
    /// Native capacity evidence, never derived from job list lengths.
    pub capacity: WorkerCapacity,
    /// Parsed owner-visible job rows.
    pub jobs: Vec<WorkerJob>,
    /// Whether the owner-visible job list is available, independently of capacity.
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
    /// Last heartbeat of the assigned worker when a full quiet interval has elapsed.
    pub quiet_since: Option<u64>,
    /// True when worker binding or label facts are unknown for this child.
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
    /// The worker still owns the task; the coordinator must inspect its progress.
    QuietWorker,
    /// Child has open blockers or an explicit hold and must wait.
    Constrained,
    /// Capacity is confirmed exhausted; runnable work waits for capacity.
    CapacityFull,
    /// Open, unblocked, unassigned child with free capacity and no hold.
    RunnableUnassigned,
}

impl ChildCoverage {
    /// Verdict using confirmed native capacity and the child's hold state.
    pub fn verdict(&self, capacity: WorkerCapacity) -> ChildVerdict {
        if !self.open || self.held {
            return if self.open { ChildVerdict::Constrained } else { ChildVerdict::Closed };
        }
        match self.blockers.as_ref() {
            Some(blockers) if !blockers.is_empty() => return ChildVerdict::Constrained,
            None => return ChildVerdict::Unknown,
            _ => {}
        }
        if self.worker_unknown || self.open_pull_requests.is_none() {
            return ChildVerdict::Unknown;
        }
        if !self.live_jobs.is_empty() {
            return if self.quiet_since.is_some() { ChildVerdict::QuietWorker } else { ChildVerdict::CoveredByWorker };
        }
        match capacity {
            WorkerCapacity::AvailableSlots(0) | WorkerCapacity::Full => ChildVerdict::CapacityFull,
            WorkerCapacity::AvailableSlots(_) | WorkerCapacity::Free => ChildVerdict::RunnableUnassigned,
            WorkerCapacity::Unknown => ChildVerdict::Unknown,
        }
    }

    /// Reports whether missing capacity is the only gap in this child's verdict.
    pub fn capacity_gap(&self, capacity: WorkerCapacity) -> bool {
        capacity == WorkerCapacity::Unknown && self.verdict(WorkerCapacity::Free) == ChildVerdict::RunnableUnassigned
    }

    /// Open-blocker list for durable `Record.blockers` inspection (None = unknown).
    pub fn record_blockers(&self) -> Option<Vec<u64>> {
        self.blockers.clone()
    }

    /// Whether the coordinator needs a Remembrance naming this child now.
    pub fn needs_coordinator(&self, capacity: WorkerCapacity) -> bool {
        matches!(self.verdict(capacity), ChildVerdict::RunnableUnassigned | ChildVerdict::QuietWorker)
    }
}

/// Map a GitHub transport/read failure onto durable obligation failure state.
pub fn failure_for_gap(gap: &crate::github::Gap) -> Failure {
    use crate::github::Gap;
    match gap {
        Gap::Denied | Gap::Http(401 | 403) => Failure::Denied,
        Gap::Limited(_) | Gap::Http(429) => Failure::RateLimited,
        Gap::Timeout | Gap::Transport | Gap::Http(408) => Failure::Timeout,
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

fn parse_worker_capacity(bundle: &Value) -> WorkerCapacity {
    const MAX_SAFE_INTEGER: u64 = (1 << 53) - 1;
    if let Some(slots) = bundle.get("available_slots").and_then(Value::as_u64)
        .filter(|slots| *slots <= MAX_SAFE_INTEGER)
    {
        return WorkerCapacity::AvailableSlots(slots);
    }
    if bundle.get("available_slots").is_some_and(|slots| !slots.is_null()) {
        return WorkerCapacity::Unknown;
    }
    match bundle.get("at_capacity").and_then(Value::as_bool) {
        Some(false) => WorkerCapacity::Free,
        Some(true) => WorkerCapacity::Full,
        None => WorkerCapacity::Unknown,
    }
}

/// Parse the native job bundle supplied by the thin JavaScript adapter.
pub fn parse_worker_inventory(bundle: Option<&Value>) -> WorkerInventory {
    let Some(bundle) = bundle.filter(|v| v.is_object()) else {
        return WorkerInventory::default();
    };
    let capacity = parse_worker_capacity(bundle);
    let Some(rows) = bundle.get("manager_jobs").and_then(Value::as_array) else {
        return WorkerInventory { capacity, ..WorkerInventory::default() };
    };
    let mut jobs = Vec::with_capacity(rows.len());
    for row in rows {
        if let Some(job) = parse_job_row(row) {
            jobs.push(job);
        }
    }
    WorkerInventory { capacity, jobs, complete: true }
}

fn parse_job_row(row: &Value) -> Option<WorkerJob> {
    let object = row.as_object()?;
    let id = object.get("id")?.as_str().filter(|s| !s.is_empty())?.to_owned();
    let label = object.get("label").and_then(Value::as_str).map(str::to_owned);
    let agent_id = object.get("agentId").and_then(Value::as_str).map(str::to_owned);
    if object.get("found").and_then(Value::as_bool) == Some(false) {
        return Some(WorkerJob { id, condition: JobCondition::Unknown, label, agent_id, idle_since: None });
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
    let idle_since = match (object.get("startTime").and_then(Value::as_u64),
                            object.get("lastActivity").and_then(Value::as_u64)) {
        (Some(start), Some(last)) if condition == JobCondition::Running && last >= start && last > 0
            && object.get("type").and_then(Value::as_str) == Some("task")
            && object.get("hasRunningJobs").and_then(Value::as_bool) == Some(false) => Some(last),
        _ => None,
    };
    Some(WorkerJob { id, condition, label, agent_id, idle_since })
}

/// Return true only when this exact running job ID matches the durable child binding.
pub fn job_covers_child(job: &WorkerJob, _child: u64, bound_job: Option<&str>) -> bool {
    job.condition == JobCondition::Running && bound_job.is_some_and(|bound| job.id == bound)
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
pub fn uncovered_children(coverages: &[ChildCoverage], capacity: WorkerCapacity) -> Vec<u64> {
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
