use super::facts::{BranchCurrencyFacts, CiAssessment, VariantFacts};
use crate::obligations::{Attention, Event, Failure};
use serde::{Deserialize, Serialize};

/// Revision identity covered by one evidence result.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct RevisionCoverage {
    pub revision: Option<u64>,
    pub head_sha: Option<String>,
    pub base_sha: Option<String>,
    pub base_ref: Option<String>,
}

/// Subject identity that does not depend on the source payload shape.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SubjectIdentity {
    pub repository: Option<String>,
    pub number: Option<u64>,
    pub key: String,
}

/// Whether the examination produced current complete evidence or a gap.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum EvidenceOutcome {
    Complete,
    FailedRead,
    InsufficientEvidence,
}

/// A source could not be read; no resource state is inferred from this.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case")]
pub enum ReadFailure {
    Denied,
    RateLimited { retry_at_ms: Option<u64> },
    Timeout,
    Transport,
    Unavailable,
    Http { status: u16 },
    NativeUnavailable,
    InvalidRequest,
}

impl ReadFailure {
    pub(super) fn obligation_failure(&self) -> Failure {
        match self {
            Self::Denied => Failure::Denied,
            Self::RateLimited { .. } => Failure::RateLimited,
            Self::Timeout | Self::Transport | Self::Unavailable => Failure::Timeout,
            Self::Http { status: 401 | 403 } => Failure::Denied,
            Self::Http { status: 429 } => Failure::RateLimited,
            Self::Http { .. } | Self::NativeUnavailable | Self::InvalidRequest => Failure::Incomplete,
        }
    }
}

/// The source replied, but the answer is missing, incomplete or stale.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case")]
pub enum InsufficientReason {
    IncompletePage,
    Invalidated,
    MalformedData,
    BaseMoved { before: String, after: String },
    MissingWorkflow { name: String },
    NoChecks,
    MissingWorker { job_id: String },
    WorkerCapacityUnavailable,
    WorkerResultUnavailable { job_id: String },
    ServiceOwnershipUnavailable,
    NativeIncomplete,
    AmbiguousService { name: String },
    MergeabilityUnknown,
}

/// Typed result for one requested subject, with facts only on Complete.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SubjectEvidence {
    pub variant: super::query::Variant,
    pub subject: SubjectIdentity,
    pub coverage: RevisionCoverage,
    pub observed_at_ms: u64,
    pub outcome: EvidenceOutcome,
    pub facts: Option<VariantFacts>,
    pub failure: Option<ReadFailure>,
    pub insufficient: Option<InsufficientReason>,
}

impl SubjectEvidence {
    pub(crate) fn from_parts(
        query: &super::query::SubjectQuery,
        coverage: RevisionCoverage,
        result: Result<VariantFacts, super::source::SourceError>,
        now_ms: u64,
    ) -> Self {
        use super::source::SourceError;
        let mut coverage = coverage;
        if coverage.revision.is_none() {
            coverage.revision = query.revision();
        }
        let subject = SubjectIdentity {
            repository: query.repository().map(str::to_owned),
            number: query.number(),
            key: query.subject_key(),
        };
        let base = Self {
            variant: query.variant(),
            subject,
            coverage,
            observed_at_ms: now_ms,
            outcome: EvidenceOutcome::Complete,
            facts: None,
            failure: None,
            insufficient: None,
        };
        match result {
            Ok(facts) => Self {
                facts: Some(facts),
                ..base
            },
            Err(SourceError::Failed(failure)) => Self {
                outcome: EvidenceOutcome::FailedRead,
                failure: Some(failure),
                ..base
            },
            Err(SourceError::Insufficient(insufficient)) => Self {
                outcome: EvidenceOutcome::InsufficientEvidence,
                insufficient: Some(insufficient),
                ..base
            },
        }
    }

    /// Failed-read evidence for a subject that could not be attempted.
    pub(crate) fn failed_without_read(
        query: &super::query::SubjectQuery,
        failure: ReadFailure,
        now_ms: u64,
    ) -> Self {
        let error = super::source::SourceError::Failed(failure);
        Self::from_parts(query, RevisionCoverage::default(), Err(error), now_ms)
    }

    /// Whether the read succeeded and `facts` holds complete current facts.
    pub fn is_complete(&self) -> bool {
        self.outcome == EvidenceOutcome::Complete && self.facts.is_some()
    }

    /// Whether head, base and obligation revision still match supplied values.
    pub fn covers(&self, revision: Option<u64>, head: Option<&str>, base: Option<&str>) -> bool {
        revision.is_none_or(|r| self.coverage.revision == Some(r))
            && head.is_none_or(|h| self.coverage.head_sha.as_deref() == Some(h))
            && base.is_none_or(|b| {
                self.coverage.base_sha.as_deref() == Some(b)
                    || self.coverage.base_ref.as_deref() == Some(b)
            })
    }

    /// Applies evidence to local history without letting gaps advance last success.
    pub fn apply_to(
        &self,
        history: &mut ExaminationHistory,
        revision: Option<u64>,
        head: Option<&str>,
        base: Option<&str>,
    ) -> bool {
        if self.is_complete() {
            let Some(facts) = self.facts.clone() else { return false };
            if !self.covers(revision, head, base) {
                return false;
            }
            history.last_success = Some(SuccessRecord {
                observed_at_ms: self.observed_at_ms,
                coverage: self.coverage.clone(),
                facts,
            });
            history.last_gap = None;
            return true;
        }
        if self.gap_covers(revision, head, base) {
            history.last_gap = Some(GapRecord {
                outcome: self.outcome,
                observed_at_ms: self.observed_at_ms,
                failure: self.failure.clone(),
                insufficient: self.insufficient.clone(),
            });
        }
        false
    }

    // Gaps match immutable base tip SHAs only; mutable refs never prove base coverage.
    fn gap_covers(&self, revision: Option<u64>, head: Option<&str>, base: Option<&str>) -> bool {
        revision.is_none_or(|r| self.coverage.revision == Some(r))
            && head.is_none_or(|h| self.coverage.head_sha.as_deref() == Some(h))
            && base.is_none_or(|b| self.coverage.base_sha.as_deref() == Some(b))
    }

    /// Maps to an obligation store event; only Complete advances `last_success`.
    pub fn obligation_event(&self) -> Event {
        if self.is_complete() {
            let attention = match self.facts.as_ref() {
                Some(VariantFacts::CiStatus(f)) if f.assessment == CiAssessment::Failing => {
                    Some(Attention::CiFailure)
                }
                Some(VariantFacts::BranchCurrency(BranchCurrencyFacts {
                    merge_conflict: true,
                    ..
                })) => Some(Attention::Conflict),
                _ => None,
            };
            return Event::Examined {
                blockers: None,
                attention,
                completion: None,
            };
        }
        if self.outcome == EvidenceOutcome::FailedRead {
            let failure = self
                .failure
                .as_ref()
                .map(ReadFailure::obligation_failure)
                .unwrap_or(Failure::Incomplete);
            return Event::Failed(failure);
        }
        Event::Failed(Failure::Incomplete)
    }

}

/// One established successful examination kept separate from current gaps.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SuccessRecord {
    pub observed_at_ms: u64,
    pub coverage: RevisionCoverage,
    pub facts: VariantFacts,
}

/// Latest gap for the subject, recorded without advancing `last_success`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct GapRecord {
    pub outcome: EvidenceOutcome,
    pub observed_at_ms: u64,
    pub failure: Option<ReadFailure>,
    pub insufficient: Option<InsufficientReason>,
}

/// Per-subject caller state showing the gap separately from last success.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct ExaminationHistory {
    pub last_success: Option<SuccessRecord>,
    pub last_gap: Option<GapRecord>,
}
