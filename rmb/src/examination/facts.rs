use serde::{Deserialize, Serialize};

/// Tag carried by typed facts so evidence and request variants stay aligned.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "variant", rename_all = "kebab-case")]
pub enum VariantFacts {
    PrStatus(PrStatusFacts),
    BranchCurrency(BranchCurrencyFacts),
    CiStatus(CiStatusFacts),
    PrFeedback(PrFeedbackFacts),
    IssueStatus(IssueStatusFacts),
    EpicGraph(EpicGraphFacts),
    WorkerStatus(WorkerStatusFacts),
    ServiceStatus(ServiceStatusFacts),
}

/// Lifecycle of a pull request, keeping merged distinct from unmerged closure.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum PrLifecycle {
    Open,
    Closed,
    Merged,
}

/// Lifecycle of a GitHub issue.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum IssueState {
    Open,
    Closed,
}

/// One matching pull request for a repository and branch.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PullRequestStatus {
    pub number: u64,
    pub state: PrLifecycle,
    pub draft: bool,
    pub labels: Vec<String>,
    pub head_sha: String,
    pub source_branch: String,
    /// GitHub may still be computing mergeability for a new head.
    #[serde(default)]
    pub mergeable: Option<bool>,
    pub target_branch: String,
    pub source_repository: Option<String>,
    pub target_repository: Option<String>,
}

/// Current PR facts for the requested repository and branch.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PrStatusFacts {
    pub pull_requests: Vec<PullRequestStatus>,
}

/// Bracketed base and head comparison plus GitHub's mergeability report.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct BranchCurrencyFacts {
    pub base_ref: String,
    pub base_tip: String,
    pub head_sha: String,
    pub includes_base: bool,
    pub merge_conflict: bool,
    pub behind_by: u64,
}

/// Aggregate CI assessment for one commit.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum CiAssessment {
    Passing,
    Pending,
    Failing,
}

/// One check run result on the relevant head.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CheckRunResult {
    pub id: u64,
    pub check_suite_id: Option<u64>,
    pub name: String,
    pub status: String,
    pub conclusion: Option<String>,
    pub summary: Option<String>,
    pub url: Option<String>,
}

/// One commit status result on the relevant head, latest per context.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CommitStatusResult {
    pub context: String,
    pub state: String,
    pub description: Option<String>,
    pub url: Option<String>,
}

/// Latest attempt of a workflow run for the relevant head.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkflowRunResult {
    pub id: u64,
    pub workflow_id: Option<u64>,
    pub event: String,
    pub name: String,
    pub path: Option<String>,
    pub run_attempt: u64,
    pub status: String,
    pub conclusion: Option<String>,
    pub url: Option<String>,
}

/// Failure details from a check run, commit status or workflow run.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CiFailureDetail {
    pub source: String,
    pub name: String,
    pub conclusion: String,
    pub details: Option<String>,
    pub url: Option<String>,
}

/// Complete CI facts for the relevant head across all three GitHub sources.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CiStatusFacts {
    pub head_sha: String,
    pub assessment: CiAssessment,
    pub checks: Vec<CheckRunResult>,
    pub statuses: Vec<CommitStatusResult>,
    pub runs: Vec<WorkflowRunResult>,
    pub failures: Vec<CiFailureDetail>,
}

/// One submitted review and the commit it covers.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReviewSummary {
    pub id: u64,
    pub author: String,
    pub state: String,
    pub body: Option<String>,
    pub commit_id: Option<String>,
    pub submitted_at: Option<String>,
}

/// One review comment or reply and its modification time.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReviewCommentSummary {
    pub id: u64,
    pub in_reply_to: Option<u64>,
    pub author: String,
    pub commit_id: Option<String>,
    pub path: Option<String>,
    pub created_at: Option<String>,
    pub updated_at: Option<String>,
    pub body: Option<String>,
}

/// One unresolved review thread.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReviewThread {
    pub id: String,
    pub path: Option<String>,
    pub line: Option<u64>,
    pub outdated: bool,
}

/// Current review, comment, reply and unresolved-thread facts for a PR.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PrFeedbackFacts {
    pub requested_reviewers: Vec<String>,
    pub requested_teams: Vec<String>,
    pub reviews: Vec<ReviewSummary>,
    pub discussion: Vec<IssueCommentSummary>,
    pub comments: Vec<ReviewCommentSummary>,
    pub unresolved_threads: Vec<ReviewThread>,
}

/// One issue comment used to observe claims, handoffs and reported outcomes.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct IssueCommentSummary {
    pub id: u64,
    pub author: String,
    pub created_at: Option<String>,
    pub updated_at: Option<String>,
    pub body: Option<String>,
}

/// Current issue facts, description and comments.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct IssueStatusFacts {
    pub number: u64,
    pub state: IssueState,
    pub state_reason: Option<String>,
    pub kind: Option<String>,
    pub labels: Vec<String>,
    pub description: Option<String>,
    pub updated_at: Option<String>,
    pub comments: Vec<IssueCommentSummary>,
}

/// Repository and number identifying one issue.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct IssueCoordinate {
    pub repository: String,
    pub number: u64,
}

/// One closing pull request reference, retained even when merged historically.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ClosingPrRef {
    pub number: u64,
    pub repository: String,
    pub state: PrLifecycle,
    pub branch: Option<String>,
    pub merged_at: Option<String>,
}

impl ClosingPrRef {
    /// Whether this reference represents a currently open pull request.
    pub fn is_open(&self) -> bool {
        self.state == PrLifecycle::Open
    }
}

/// Direct epic child with its parent, blockers and closing pull requests.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct EpicChildNode {
    pub number: u64,
    pub repository: String,
    pub state: IssueState,
    pub state_reason: Option<String>,
    pub parent_number: u64,
    pub parent_repository: String,
    pub blockers: Vec<IssueCoordinate>,
    pub closing_pull_requests: Vec<ClosingPrRef>,
    pub current_pull_request: Option<ClosingPrRef>,
}

/// Epic graph facts for every direct child.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct EpicGraphFacts {
    pub epic_number: u64,
    pub children: Vec<EpicChildNode>,
}

/// Known state of a requested worker job.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum WorkerJobState {
    Running,
    Terminated,
}

/// Terminal outcome reported by Omp for a settled job.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum WorkerOutcome {
    Completed,
    Failed,
    Cancelled,
}

/// Evidence-backed worker job state and result.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkerJobEvidence {
    pub job_id: String,
    pub job_type: Option<String>,
    pub child_assignment: Option<String>,
    pub state: WorkerJobState,
    pub outcome: Option<WorkerOutcome>,
    pub result: Option<String>,
    pub started_at_ms: u64,
    pub ended_at_ms: Option<u64>,
}

/// Worker status facts with native `availableSlots` capacity context and no inferred global count.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkerStatusFacts {
    pub workers: Vec<WorkerJobEvidence>,
    pub available_capacity: Option<u64>,
    pub queued_deliveries: Option<u64>,
}

/// State of one explicitly named service from Omp's native inventory.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum ServiceLifecycle {
    Starting,
    Running,
    Ready,
    Restarting,
    Stopping,
    Exited,
    Failed,
    NotListed,
}

/// Service facts and exit result without any CI interpretation.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ServiceStateEvidence {
    pub name: String,
    pub state: ServiceLifecycle,
    pub exit_code: Option<i64>,
    pub exit_reason: Option<String>,
    pub ready_at_ms: Option<u64>,
    pub exited_at_ms: Option<u64>,
}

impl ServiceStateEvidence {
    /// Whether Omp reports this service in its ready state.
    pub fn is_ready(&self) -> bool {
        self.state == ServiceLifecycle::Ready
    }

    /// Whether Omp reports a terminal service state with exit evidence.
    pub fn has_exited(&self) -> bool {
        matches!(self.state, ServiceLifecycle::Exited | ServiceLifecycle::Failed)
    }
}

/// Facts for the services explicitly named by the obligation.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ServiceStatusFacts {
    pub services: Vec<ServiceStateEvidence>,
}
