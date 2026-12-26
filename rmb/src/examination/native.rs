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
    /// Return Omp's native `getAsyncJobSnapshot` result (or raw equivalent).
    fn jobs(&self) -> Result<Value, NativeError>;
    /// Return Omp's native service listing (`omp ps list --json`).
    fn services(&self) -> Result<Value, NativeError>;
    /// Omp session id supplied by the adapter, used to scope owned services.
    fn session_id(&self) -> Option<String> {
        None
    }
    /// Effective `async.maxJobs` cap from native configuration, if read.
    fn max_running(&self) -> Option<u64> {
        None
    }
    /// Raw native `async-result` journal `details` payloads, newest last.
    fn job_results(&self) -> Vec<Value> {
        Vec::new()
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
    #[serde(default)]
    pub max_running: Option<u64>,
    #[serde(default)]
    pub job_results: Option<Vec<Value>>,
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

    fn max_running(&self) -> Option<u64> {
        self.max_running
    }

    fn job_results(&self) -> Vec<Value> {
        self.job_results.clone().unwrap_or_default()
    }
}

/// Adapts an error returned by `NativeSource` into failed-read evidence.
pub(crate) fn native_unavailable(_: NativeError) -> SourceError {
    SourceError::Failed(super::outcome::ReadFailure::NativeUnavailable)
}

pub(crate) fn assess_workers(
    q: &WorkerStatusQuery,
    snapshot: &Value,
    max_running: Option<u64>,
    job_results: &[Value],
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    object(snapshot).map_err(|_| SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
    let running = snapshot
        .get("running")
        .and_then(Value::as_array)
        .ok_or(SourceError::Insufficient(InsufficientReason::NativeIncomplete))?;
    let max_running = max_running.ok_or(SourceError::Insufficient(
        InsufficientReason::WorkerCapacityUnavailable,
    ))?;
    let recent = snapshot
        .get("recent")
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or(&[]);
    let mut workers = Vec::new();
    let mut seen = BTreeSet::new();
    for job_id in &q.jobs {
        if seen.insert(job_id.as_str()) {
            workers.push(worker_evidence(running, recent, job_id, job_results)?);
        }
    }
    let running_jobs = running.len() as u64;
    let available_capacity = Some(max_running.saturating_sub(running_jobs));
    let queued_deliveries = snapshot
        .get("delivery")
        .and_then(|d| d.get("queued"))
        .and_then(Value::as_u64);
    Ok((
        VariantFacts::WorkerStatus(WorkerStatusFacts {
            workers,
            running_jobs,
            available_capacity,
            queued_deliveries,
        }),
        RevisionCoverage {
            revision: q.revision,
            ..RevisionCoverage::default()
        },
    ))
}

fn worker_evidence(
    running: &[Value],
    recent: &[Value],
    job_id: &str,
    job_results: &[Value],
) -> SourceResult<WorkerJobEvidence> {
    if let Some(item) = find_running(running, job_id) {
        return Ok(WorkerJobEvidence {
            job_id: job_id.to_owned(),
            job_type: opt_str(item, "type"),
            child_assignment: opt_str(item, "agentId"),
            state: WorkerJobState::Running,
            outcome: None,
            result: None,
            started_at_ms: item.get("startTime").and_then(Value::as_u64).unwrap_or(0),
            ended_at_ms: None,
        });
    }
    if let Some((item, outcome, end)) = find_terminated(recent, job_id) {
        let result = opt_str(item, "result")
            .or_else(|| opt_str(item, "resultText"))
            .or_else(|| opt_str(item, "output"))
            .or_else(|| journal_result(job_results, job_id))
            .ok_or_else(|| SourceError::Insufficient(InsufficientReason::WorkerResultUnavailable {
                job_id: job_id.to_owned(),
            }))?;
        return Ok(WorkerJobEvidence {
            job_id: job_id.to_owned(),
            job_type: opt_str(item, "type"),
            child_assignment: opt_str(item, "agentId"),
            state: WorkerJobState::Terminated,
            outcome: Some(outcome),
            result: Some(result),
            started_at_ms: item.get("startTime").and_then(Value::as_u64).unwrap_or(0),
            ended_at_ms: Some(end),
        });
    }
    Err(SourceError::Insufficient(InsufficientReason::MissingWorker {
        job_id: job_id.to_owned(),
    }))
}

fn journal_result(details_list: &[Value], job_id: &str) -> Option<String> {
    details_list.iter().rev().find_map(|details| result_in_details(details, job_id))
}

fn result_in_details(details: &Value, job_id: &str) -> Option<String> {
    if let Some(jobs) = details.get("jobs").and_then(Value::as_array) {
        return jobs
            .iter()
            .find(|row| row.get("jobId").and_then(Value::as_str) == Some(job_id))
            .and_then(|row| opt_str(row, "result"));
    }
    if details.get("jobId").and_then(Value::as_str) == Some(job_id) {
        return opt_str(details, "result");
    }
    None
}

fn find_running<'a>(running: &'a [Value], job_id: &str) -> Option<&'a Value> {
    running.iter().find(|item| {
        item.get("id").and_then(Value::as_str) == Some(job_id)
            && item
                .get("status")
                .and_then(Value::as_str)
                .is_none_or(|s| s == "running")
    })
}

fn find_terminated<'a>(recent: &'a [Value], job_id: &str) -> Option<(&'a Value, WorkerOutcome, u64)> {
    recent.iter().find_map(|item| {
        if item.get("id").and_then(Value::as_str) != Some(job_id) {
            return None;
        }
        let end = item.get("endTime").and_then(Value::as_u64)?;
        let outcome = match item.get("status").and_then(Value::as_str)? {
            "completed" => WorkerOutcome::Completed,
            "failed" => WorkerOutcome::Failed,
            "cancelled" => WorkerOutcome::Cancelled,
            _ => return None,
        };
        Some((item, outcome, end))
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
