//! Closed read-only Examination dispatcher for the eight shipped variants.

mod ci;
mod currency;
pub mod facts;
mod github_facts;
mod graph;
mod native;
mod outcome;
mod query;
mod source;

pub use currency::{incorporates, update_currency};
pub use facts::*;
pub use github_facts::{numbered_pr, verify_tip};
pub use native::{NativeError, NativePayload, NativeSource};
pub use outcome::*;
pub use query::*;

use crate::github::{Client, Reads};
use serde_json::Value;

/// Examines every requested subject in one new Considerance scope.
///
/// Validation runs before any source is contacted. One `Client` Considerance
/// `Reads` inventory is shared across the batch so equivalent CI reads are
/// fetched once, while each subject receives its own independent result.
pub fn examine(
    client: &Client,
    request: &ExamineRequest,
    native: &dyn NativeSource,
    now_ms: u64,
) -> Result<Vec<SubjectEvidence>, RequestError> {
    examine_request(Some(client), request, native, now_ms)
}

/// Examines subjects when GitHub has no usable client; GitHub subjects read as denied.
pub fn examine_request(
    client: Option<&Client>,
    request: &ExamineRequest,
    native: &dyn NativeSource,
    now_ms: u64,
) -> Result<Vec<SubjectEvidence>, RequestError> {
    request.validate()?;
    let reads = client.map(Client::considerance);
    let want_jobs = request.subjects.iter().any(|q| q.native_source() == Some("jobs"));
    let want_services = request.subjects.iter().any(|q| q.native_source() == Some("services"));
    let batch = NativeBatch::collect(want_jobs, want_services, native);
    Ok(request
        .subjects
        .iter()
        .map(|query| run_one(reads.as_ref(), query, &batch, now_ms))
        .collect())
}

/// Examines one subject against a caller-owned Considerance `Reads` scope.
pub fn examine_subject(
    reads: &Reads<'_>,
    query: &SubjectQuery,
    native: &dyn NativeSource,
    now_ms: u64,
) -> SubjectEvidence {
    if query.validate().is_err() {
        return SubjectEvidence::failed_without_read(query, ReadFailure::InvalidRequest, now_ms);
    }
    let batch = NativeBatch::collect(
        query.native_source() == Some("jobs"),
        query.native_source() == Some("services"),
        native,
    );
    run_one(Some(reads), query, &batch, now_ms)
}

struct NativeBatch {
    jobs: Option<Result<Value, source::SourceError>>,
    services: Option<Result<Value, source::SourceError>>,
    session_id: Option<String>,
}

impl NativeBatch {
    fn collect(want_jobs: bool, want_services: bool, native: &dyn NativeSource) -> Self {
        Self {
            jobs: want_jobs.then(|| native.jobs().map_err(native::native_unavailable)),
            services: want_services.then(|| native.services().map_err(native::native_unavailable)),
            session_id: want_services.then(|| native.session_id()).flatten(),
        }
    }
}

fn run_one(
    reads: Option<&Reads<'_>>,
    query: &SubjectQuery,
    batch: &NativeBatch,
    now_ms: u64,
) -> SubjectEvidence {
    if query.validate().is_err() {
        return SubjectEvidence::failed_without_read(query, ReadFailure::InvalidRequest, now_ms);
    }
    match query {
        SubjectQuery::WorkerStatus(q) => match batch.jobs.as_ref() {
            Some(Ok(value)) => from_result(query, native::assess_workers(q, value), now_ms),
            Some(Err(err)) => SubjectEvidence::from_parts(query, RevisionCoverage::default(), Err(err.clone()), now_ms),
            None => SubjectEvidence::from_parts(
                query,
                RevisionCoverage::default(),
                Err(source::SourceError::Failed(ReadFailure::NativeUnavailable)),
                now_ms,
            ),
        },
        SubjectQuery::ServiceStatus(q) => match batch.services.as_ref() {
            Some(Ok(value)) => from_result(
                query,
                native::assess_services(q, value, batch.session_id.as_deref()),
                now_ms,
            ),
            Some(Err(err)) => SubjectEvidence::from_parts(query, RevisionCoverage::default(), Err(err.clone()), now_ms),
            None => SubjectEvidence::from_parts(
                query,
                RevisionCoverage::default(),
                Err(source::SourceError::Failed(ReadFailure::NativeUnavailable)),
                now_ms,
            ),
        },
        _ => run_github(reads, query, now_ms),
    }
}

fn run_github(reads: Option<&Reads<'_>>, query: &SubjectQuery, now_ms: u64) -> SubjectEvidence {
    let Some(reads) = reads else {
        return SubjectEvidence::failed_without_read(query, ReadFailure::Denied, now_ms);
    };
    if let SubjectQuery::BranchCurrency(q) = query {
        return match currency::branch_currency(reads, q) {
            Ok((facts, cov)) => SubjectEvidence::from_parts(query, cov, Ok(facts), now_ms),
            Err((err, cov)) => SubjectEvidence::from_parts(query, cov, Err(err), now_ms),
        };
    }
    let result = match query {
        SubjectQuery::PrStatus(q) => github_facts::pr_status(reads, q),
        SubjectQuery::CiStatus(q) => ci::ci_status(reads, q),
        SubjectQuery::PrFeedback(q) => github_facts::pr_feedback(reads, q),
        SubjectQuery::IssueStatus(q) => github_facts::issue_status(reads, q),
        SubjectQuery::EpicGraph(q) => graph::epic_graph(reads, q),
        SubjectQuery::BranchCurrency(_) | SubjectQuery::WorkerStatus(_) | SubjectQuery::ServiceStatus(_) => {
            unreachable!("handled above")
        }
    };
    from_result(query, result, now_ms)
}

fn from_result(
    query: &SubjectQuery,
    result: source::SourceResult<(VariantFacts, RevisionCoverage)>,
    now_ms: u64,
) -> SubjectEvidence {
    let coverage = match &result {
        Ok((_, coverage)) => coverage.clone(),
        Err(_) => attempt_coverage(query),
    };
    match result {
        Ok((facts, _)) => SubjectEvidence::from_parts(query, coverage, Ok(facts), now_ms),
        Err(err) => SubjectEvidence::from_parts(query, coverage, Err(err), now_ms),
    }
}

fn attempt_coverage(query: &SubjectQuery) -> RevisionCoverage {
    RevisionCoverage {
        revision: query.revision(),
        head_sha: match query {
            SubjectQuery::CiStatus(q) => Some(q.head_sha.clone()),
            _ => None,
        },
        ..RevisionCoverage::default()
    }
}
