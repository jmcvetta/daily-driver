use super::facts::{
    ServiceLifecycle, ServiceStateEvidence, ServiceStatusFacts, VariantFacts, WorkerJobEvidence,
    WorkerJobState, WorkerOutcome, WorkerStatusFacts,
};
use super::outcome::{InsufficientReason, RevisionCoverage};
use super::query::{ServiceStatusQuery, WorkerStatusQuery};
use super::source::{SourceError, SourceResult, object, opt_str};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeSet;

/// Native Omp inventory could not be obtained.
#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]
pub enum NativeError {
    #[error("Native Omp inventory unavailable")]
    Unavailable,
}

/// Read-only access to native Omp job and service inventories.
///
/// Implementations never spawn, cancel or modify jobs or services.
pub trait NativeSource {
    /// Native job bundle: manager_jobs, global_jobs, at_capacity and max_running.
    fn jobs(&self) -> Result<Value, NativeError>;
    /// Return Omp's native service listing (`omp ps list --json`).
    fn services(&self) -> Result<Value, NativeError>;
    /// Omp session id supplied by the adapter, used to scope owned services.
    fn session_id(&self) -> Option<String> {
        None
    }
}

/// Native Omp facts forwarded by the thin JavaScript adapter.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NativePayload {
    #[serde(default)]
    pub jobs: Option<Value>,
    #[serde(default)]
    pub services: Option<Value>,
    #[serde(default)]
    pub session_id: Option<String>,
}

impl NativeSource for NativePayload {
    fn jobs(&self) -> Result<Value, NativeError> {
        self.jobs.clone().ok_or(NativeError::Unavailable)
    }

    fn services(&self) -> Result<Value, NativeError> {
        self.services.clone().ok_or(NativeError::Unavailable)
    }

    fn session_id(&self) -> Option<String> {
        self.session_id.clone()
    }
}

/// Adapts a native source failure into failed-read evidence.
pub(crate) fn native_unavailable(_: NativeError) -> SourceError {
    SourceError::Failed(super::outcome::ReadFailure::NativeUnavailable)
}

struct Capacity {
    available: u64,
    global_running: u64,
}

pub(crate) fn assess_workers(
    q: &WorkerStatusQuery,
    bundle: &Value,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    object(bundle).map_err(|_| SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
    let manager_jobs = bundle
        .get("manager_jobs")
        .and_then(Value::as_array)
        .ok_or(SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
    let capacity = capacity(bundle)?;
    let mut workers = Vec::new();
    let mut seen = BTreeSet::new();
    for job_id in &q.jobs {
        if seen.insert(job_id.as_str()) {
            workers.push(worker_evidence(manager_jobs, job_id)?);
        }
    }
    Ok((
        VariantFacts::WorkerStatus(WorkerStatusFacts {
            workers,
            running_jobs: capacity.global_running,
            available_capacity: Some(capacity.available),
            queued_deliveries: None,
        }),
        RevisionCoverage {
            revision: q.revision,
            ..RevisionCoverage::default()
        },
    ))
}

fn capacity(bundle: &Value) -> SourceResult<Capacity> {
    let unavailable = SourceError::Insufficient(InsufficientReason::WorkerCapacityUnavailable);
    let rows = bundle
        .get("global_jobs")
        .and_then(Value::as_array)
        .ok_or_else(|| unavailable.clone())?;
    let max_running = bundle.get("max_running").and_then(Value::as_u64).ok_or_else(|| unavailable.clone())?;
    let at_capacity = bundle.get("at_capacity").and_then(Value::as_bool).ok_or_else(|| unavailable.clone())?;
    let mut global_running = 0u64;
    for row in rows {
        let status = row.get("status").and_then(Value::as_str).ok_or_else(|| unavailable.clone())?;
        let queued = row.get("queued").and_then(Value::as_bool).ok_or_else(|| unavailable.clone())?;
        if status == "running" && !queued {
            global_running += 1;
        }
    }
    // Native Omp 19.8.14 manager cap is min(100, async.maxJobs).
    let effective_cap = max_running.min(100);
    if at_capacity != (global_running >= effective_cap) {
        return Err(unavailable);
    }
    Ok(Capacity {
        available: effective_cap.saturating_sub(global_running),
        global_running,
    })
}

fn worker_evidence(manager_jobs: &[Value], job_id: &str) -> SourceResult<WorkerJobEvidence> {
    let row = manager_jobs
        .iter()
        .find(|row| row.get("id").and_then(Value::as_str) == Some(job_id))
        .ok_or_else(|| SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
    let insufficient_missing = || SourceError::Insufficient(InsufficientReason::MissingWorker {
        job_id: job_id.to_owned(),
    });
    if row.get("found").and_then(Value::as_bool) != Some(true) {
        return Err(insufficient_missing());
    }
    let status = opt_str(row, "status").ok_or_else(insufficient_missing)?;
    let started_at_ms = row.get("startTime").and_then(Value::as_u64).unwrap_or(0);
    if status == "running" {
        return Ok(WorkerJobEvidence {
            job_id: job_id.to_owned(),
            job_type: opt_str(row, "type"),
            child_assignment: opt_str(row, "agentId"),
            state: WorkerJobState::Running,
            outcome: None,
            result: None,
            started_at_ms,
            ended_at_ms: None,
        });
    }
    let outcome = match status.as_str() {
        "completed" => WorkerOutcome::Completed,
        "failed" => WorkerOutcome::Failed,
        "cancelled" => WorkerOutcome::Cancelled,
        _ => return Err(insufficient_missing()),
    };
    let end = row.get("endTime").and_then(Value::as_u64).ok_or_else(|| SourceError::Insufficient(
        InsufficientReason::MissingWorker { job_id: job_id.to_owned() },
    ))?;
    let result = opt_str(row, "resultText")
        .or_else(|| opt_str(row, "errorText"))
        .ok_or_else(|| SourceError::Insufficient(InsufficientReason::WorkerResultUnavailable {
            job_id: job_id.to_owned(),
        }))?;
    Ok(WorkerJobEvidence {
        job_id: job_id.to_owned(),
        job_type: opt_str(row, "type"),
        child_assignment: opt_str(row, "agentId"),
        state: WorkerJobState::Terminated,
        outcome: Some(outcome),
        result: Some(result),
        started_at_ms,
        ended_at_ms: Some(end),
    })
}

pub(crate) fn assess_services(
    q: &ServiceStatusQuery,
    listing: &Value,
    session_id: Option<&str>,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let session_id = session_id
        .filter(|s| !s.is_empty())
        .ok_or(SourceError::Insufficient(InsufficientReason::ServiceOwnershipUnavailable))?;
    let units = service_units(listing)?;
    let mut services = Vec::new();
    let mut seen = BTreeSet::new();
    for name in &q.services {
        if !seen.insert(name.as_str()) {
            continue;
        }
        let matches: Vec<&Value> = units
            .iter()
            .copied()
            .filter(|unit| matches_service(unit, name, q.cwd.as_deref(), session_id))
            .collect();
        services.push(match matches.as_slice() {
            [] => absent_service(name),
            [unit] => parse_service(unit, name)?,
            _ => {
                return Err(SourceError::Insufficient(
                    InsufficientReason::AmbiguousService { name: name.clone() },
                ));
            }
        });
    }
    Ok((
        VariantFacts::ServiceStatus(ServiceStatusFacts { services }),
        RevisionCoverage {
            revision: q.revision,
            ..RevisionCoverage::default()
        },
    ))
}

fn service_units(listing: &Value) -> SourceResult<Vec<&Value>> {
    if let Some(items) = listing.as_array() {
        return Ok(items.iter().collect());
    }
    if let Some(processes) = listing
        .get("processes")
        .or_else(|| listing.get("services"))
        .and_then(Value::as_array)
    {
        return Ok(processes.iter().collect());
    }
    let reports = listing
        .get("reports")
        .and_then(Value::as_array)
        .ok_or(SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
    let mut units = Vec::new();
    for report in reports {
        let rows = report
            .get("units")
            .and_then(Value::as_array)
            .ok_or(SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
        units.extend(rows.iter());
    }
    Ok(units)
}

fn matches_service(unit: &Value, name: &str, cwd: Option<&str>, session_id: &str) -> bool {
    if unit.get("kind").and_then(Value::as_str) != Some("proc") {
        return false;
    }
    if unit.get("owner").and_then(Value::as_str) != Some(session_id) {
        return false;
    }
    let key = unit
        .get("key")
        .and_then(Value::as_str)
        .or_else(|| unit.get("name").and_then(Value::as_str));
    if key != Some(name) {
        return false;
    }
    !cwd.is_some_and(|dir| unit.get("cwd").and_then(Value::as_str) != Some(dir))
}

fn absent_service(name: &str) -> ServiceStateEvidence {
    ServiceStateEvidence {
        name: name.to_owned(),
        state: ServiceLifecycle::NotListed,
        exit_code: None,
        exit_reason: None,
        ready_at_ms: None,
        exited_at_ms: None,
    }
}

fn parse_service(unit: &Value, name: &str) -> SourceResult<ServiceStateEvidence> {
    let raw = unit
        .get("state")
        .and_then(Value::as_str)
        .or_else(|| unit.get("status").and_then(Value::as_str));
    let state = match raw {
        Some("starting") => ServiceLifecycle::Starting,
        Some("running") => ServiceLifecycle::Running,
        Some("ready") => ServiceLifecycle::Ready,
        Some("restarting") => ServiceLifecycle::Restarting,
        Some("stopping") => ServiceLifecycle::Stopping,
        Some("exited") => ServiceLifecycle::Exited,
        Some("failed") => ServiceLifecycle::Failed,
        _ => return Err(SourceError::Insufficient(InsufficientReason::NativeIncomplete)),
    };
    Ok(ServiceStateEvidence {
        name: name.to_owned(),
        state,
        exit_code: unit.get("exitCode").and_then(Value::as_i64),
        exit_reason: opt_str(unit, "exitReason"),
        ready_at_ms: unit.get("readyAt").and_then(Value::as_u64),
        exited_at_ms: unit.get("exitedAt").and_then(Value::as_u64),
    })
}
