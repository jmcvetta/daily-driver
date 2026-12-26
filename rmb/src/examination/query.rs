use serde::{Deserialize, Serialize};

/// The eight shipped Examination variants; no other variant can be named.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Variant {
    PrStatus,
    BranchCurrency,
    CiStatus,
    PrFeedback,
    IssueStatus,
    EpicGraph,
    WorkerStatus,
    ServiceStatus,
}

impl Variant {
    /// Every supported variant in specification order.
    pub const ALL: [Variant; 8] = [
        Variant::PrStatus,
        Variant::BranchCurrency,
        Variant::CiStatus,
        Variant::PrFeedback,
        Variant::IssueStatus,
        Variant::EpicGraph,
        Variant::WorkerStatus,
        Variant::ServiceStatus,
    ];

    /// Kebab-case wire name of the variant.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::PrStatus => "pr-status",
            Self::BranchCurrency => "branch-currency",
            Self::CiStatus => "ci-status",
            Self::PrFeedback => "pr-feedback",
            Self::IssueStatus => "issue-status",
            Self::EpicGraph => "epic-graph",
            Self::WorkerStatus => "worker-status",
            Self::ServiceStatus => "service-status",
        }
    }

    /// Whether GitHub is a source for this variant.
    pub fn needs_github(self) -> bool {
        !matches!(self, Self::WorkerStatus | Self::ServiceStatus)
    }
}

/// Query for the pull request on a repository and branch, if any.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PrStatusQuery {
    pub repository: String,
    pub branch: String,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Query for live base currency and merge conflict of a pull request.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BranchCurrencyQuery {
    pub repository: String,
    pub number: u64,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Query for CI on one commit, optionally requiring named workflows to finish.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CiStatusQuery {
    pub repository: String,
    pub head_sha: String,
    #[serde(default)]
    pub required_workflows: Vec<String>,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Query for review, comment, reply and unresolved-thread facts on a PR.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PrFeedbackQuery {
    pub repository: String,
    pub number: u64,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Query for issue state, closure reason, kind and description/comment changes.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IssueStatusQuery {
    pub repository: String,
    pub number: u64,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Recorded worker branch or PR hint used only to disambiguate current work.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorkerLink {
    pub issue: u64,
    #[serde(default)]
    pub branch: Option<String>,
    #[serde(default)]
    pub pull_request: Option<u64>,
}

/// Query for an epic's direct children, parents, blockers and closing PRs.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EpicGraphQuery {
    pub repository: String,
    pub number: u64,
    #[serde(default)]
    pub workers: Vec<WorkerLink>,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Query for explicitly tracked Omp worker jobs by job id.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorkerStatusQuery {
    pub jobs: Vec<String>,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// Query for Omp services explicitly named by the obligation.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ServiceStatusQuery {
    pub services: Vec<String>,
    #[serde(default)]
    pub cwd: Option<String>,
    #[serde(default)]
    pub revision: Option<u64>,
}

/// One typed subject query; unknown fields (including commands) are refused.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "variant", rename_all = "kebab-case")]
pub enum SubjectQuery {
    PrStatus(PrStatusQuery),
    BranchCurrency(BranchCurrencyQuery),
    CiStatus(CiStatusQuery),
    PrFeedback(PrFeedbackQuery),
    IssueStatus(IssueStatusQuery),
    EpicGraph(EpicGraphQuery),
    WorkerStatus(WorkerStatusQuery),
    ServiceStatus(ServiceStatusQuery),
}

impl SubjectQuery {
    /// The closed variant selected by this query.
    pub fn variant(&self) -> Variant {
        match self {
            Self::PrStatus(_) => Variant::PrStatus,
            Self::BranchCurrency(_) => Variant::BranchCurrency,
            Self::CiStatus(_) => Variant::CiStatus,
            Self::PrFeedback(_) => Variant::PrFeedback,
            Self::IssueStatus(_) => Variant::IssueStatus,
            Self::EpicGraph(_) => Variant::EpicGraph,
            Self::WorkerStatus(_) => Variant::WorkerStatus,
            Self::ServiceStatus(_) => Variant::ServiceStatus,
        }
    }

    /// Obligation revision supplied by the caller, if any.
    pub fn revision(&self) -> Option<u64> {
        match self {
            Self::PrStatus(q) => q.revision,
            Self::BranchCurrency(q) => q.revision,
            Self::CiStatus(q) => q.revision,
            Self::PrFeedback(q) => q.revision,
            Self::IssueStatus(q) => q.revision,
            Self::EpicGraph(q) => q.revision,
            Self::WorkerStatus(q) => q.revision,
            Self::ServiceStatus(q) => q.revision,
        }
    }

    /// Repository targeted by GitHub queries, or None for native-only queries.
    pub fn repository(&self) -> Option<&str> {
        match self {
            Self::PrStatus(q) => Some(&q.repository),
            Self::BranchCurrency(q) => Some(&q.repository),
            Self::CiStatus(q) => Some(&q.repository),
            Self::PrFeedback(q) => Some(&q.repository),
            Self::IssueStatus(q) => Some(&q.repository),
            Self::EpicGraph(q) => Some(&q.repository),
            Self::WorkerStatus(_) | Self::ServiceStatus(_) => None,
        }
    }

    /// Issue or pull request number targeted by this query, if applicable.
    pub fn number(&self) -> Option<u64> {
        match self {
            Self::BranchCurrency(q) => Some(q.number),
            Self::PrFeedback(q) => Some(q.number),
            Self::IssueStatus(q) => Some(q.number),
            Self::EpicGraph(q) => Some(q.number),
            _ => None,
        }
    }

    /// Canonical identity of the examined subject for sharing and correlation.
    pub fn subject_key(&self) -> String {
        let v = self.variant().as_str();
        match self {
            Self::PrStatus(q) => format!("{v}:{}:{}", q.repository, q.branch),
            Self::BranchCurrency(q) => format!("{v}:{}:{}", q.repository, q.number),
            Self::CiStatus(q) => format!("{v}:{}:{}", q.repository, q.head_sha),
            Self::PrFeedback(q) => format!("{v}:{}:{}", q.repository, q.number),
            Self::IssueStatus(q) => format!("{v}:{}:{}", q.repository, q.number),
            Self::EpicGraph(q) => format!("{v}:{}:{}", q.repository, q.number),
            Self::WorkerStatus(q) => format!("{v}:{}", q.jobs.join(",")),
            Self::ServiceStatus(q) => format!("{v}:{}", q.services.join(",")),
        }
    }

    /// Native Omp inventory needed by this query, if any.
    pub fn native_source(&self) -> Option<&'static str> {
        match self {
            Self::WorkerStatus(_) => Some("jobs"),
            Self::ServiceStatus(_) => Some("services"),
            _ => None,
        }
    }

    /// Validate subject bounds without contacting any source.
    pub fn validate(&self) -> Result<(), RequestError> {
        if let Some(repo) = self.repository()
            && !valid_repository(repo)
        {
            return Err(RequestError::Invalid);
        }
        match self {
            Self::PrStatus(q) => valid_ref_name(&q.branch).then_some(()).ok_or(RequestError::Invalid),
            Self::CiStatus(q) => self.validate_ci(q),
            Self::EpicGraph(q) => self.validate_epic(q),
            Self::WorkerStatus(q) => valid_names(&q.jobs).then_some(()).ok_or(RequestError::Invalid),
            Self::ServiceStatus(q) => self.validate_service(q),
            _ => self
                .number()
                .is_none_or(valid_number)
                .then_some(())
                .ok_or(RequestError::Invalid),
        }
    }

    fn validate_ci(&self, q: &CiStatusQuery) -> Result<(), RequestError> {
        let workflows_ok = q.required_workflows.len() <= 32
            && q.required_workflows.iter().all(|w| !w.trim().is_empty() && w.len() <= 200 && !w.chars().any(char::is_control));
        (valid_token(&q.head_sha) && workflows_ok)
            .then_some(())
            .ok_or(RequestError::Invalid)
    }

    fn validate_epic(&self, q: &EpicGraphQuery) -> Result<(), RequestError> {
        let workers_ok = q.workers.len() <= 256 && q.workers.iter().all(valid_worker_link);
        (workers_ok && valid_number(q.number))
            .then_some(())
            .ok_or(RequestError::Invalid)
    }

    fn validate_service(&self, q: &ServiceStatusQuery) -> Result<(), RequestError> {
        let cwd_ok = q
            .cwd
            .as_ref()
            .is_none_or(|d| !d.is_empty() && d.len() <= 1024 && !d.chars().any(char::is_control));
        (valid_names(&q.services) && cwd_ok)
            .then_some(())
            .ok_or(RequestError::Invalid)
    }
}

/// Batch envelope carrying per-subject queries and no executable commands.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExamineRequest {
    pub subjects: Vec<SubjectQuery>,
}

impl ExamineRequest {
    /// Parse JSON strictly, refusing unknown variants and caller command fields.
    pub fn from_json(input: &[u8]) -> Result<Self, RequestError> {
        serde_json::from_slice(input).map_err(|error| {
            if error.to_string().contains("variant") {
                RequestError::UnknownVariant
            } else {
                RequestError::Invalid
            }
        })
    }

    /// Validate every subject before any GitHub or native source call.
    pub fn validate(&self) -> Result<(), RequestError> {
        if self.subjects.is_empty() {
            return Err(RequestError::Empty);
        }
        if self.subjects.len() > 128 {
            return Err(RequestError::TooMany);
        }
        for subject in &self.subjects {
            subject.validate()?;
        }
        Ok(())
    }

    /// Sorted unique worker job ids named by worker-status queries.
    pub fn worker_job_ids(&self) -> Vec<String> {
        let ids: std::collections::BTreeSet<String> = self
            .subjects
            .iter()
            .filter_map(|subject| match subject {
                SubjectQuery::WorkerStatus(q) => Some(q.jobs.iter()),
                _ => None,
            })
            .flatten()
            .cloned()
            .collect();
        ids.into_iter().collect()
    }

    /// Sorted unique native Omp inventories this request requires.
    pub fn native_sources(&self) -> Vec<String> {
        let mut names: Vec<String> = self
            .subjects
            .iter()
            .filter_map(SubjectQuery::native_source)
            .map(str::to_owned)
            .collect();
        names.sort();
        names.dedup();
        names
    }
}

/// Refusal before any source is contacted.
#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]
pub enum RequestError {
    #[error("Invalid examination request")]
    Invalid,
    #[error("Unsupported examination variant")]
    UnknownVariant,
    #[error("Examination request names no subjects")]
    Empty,
    #[error("Examination request has too many subjects")]
    TooMany,
}

fn valid_repository(repo: &str) -> bool {
    let Some((owner, name)) = repo.split_once('/') else {
        return false;
    };
    if name.contains('/') || repo.len() > 200 {
        return false;
    }
    [owner, name].into_iter().all(|part| {
        !part.is_empty()
            && part != "."
            && part != ".."
            && part.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
    })
}

const MAX_GRAPH_NUMBER: u64 = 2_147_483_647;

fn valid_worker_link(link: &WorkerLink) -> bool {
    link.issue > 0
        && link.issue <= MAX_GRAPH_NUMBER
        && link.branch.as_ref().is_none_or(|b| valid_ref_name(b))
        && link.pull_request.is_none_or(valid_number)
}

fn valid_number(number: u64) -> bool {
    number > 0 && number <= MAX_GRAPH_NUMBER
}

fn valid_token(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 200
        && value.bytes().all(|b| !b.is_ascii_control() && !b.is_ascii_whitespace())
}

fn valid_ref_name(branch: &str) -> bool {
    valid_token(branch) && !branch.starts_with('-') && !branch.starts_with('/') && !branch.contains("..")
}

fn valid_names(names: &[String]) -> bool {
    !names.is_empty() && names.len() <= 64 && names.iter().all(|n| valid_token(n))
}
