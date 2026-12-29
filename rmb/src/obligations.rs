use regex::Regex;
use serde::{Deserialize, Serialize};
use std::{collections::BTreeSet, sync::LazyLock};
use uuid::Uuid;

mod store;
pub use store::lineage::EpicRunSummary;
/// Binds owner routing metadata to PR currency runs and applies scoped owner controls.
pub mod owner;
/// Reserves and imports verified legacy work under a native retirement fence.
pub mod migration;
mod ministration;
pub use ministration::{Display, Notice, UpdateBasis};
/// Admits a Remembrance and reconciles native Omp turn events.
pub mod intonation;
pub use store::Store;
/// Selects and processes due work for one live obligee.
pub mod schedule;

/// A refusal is safe to report without echoing a request or a database path.
#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("Invalid obligation request")]
    Invalid,
    #[error("Obligation not found for this agent")]
    Missing,
    #[error("Stale obligation revision")]
    Stale,
    #[error("Obligation stopped or discharged")]
    Ended,
    #[error("Another delivery turn is still active")]
    Busy,
    #[error("Control, authority or evidence prevents this transition")]
    Fenced,
    /// A private database sidecar prevents safe access to the store.
    #[error("Control, authority or evidence prevents this transition")]
    StorageFenced,
    #[error("Epic run key already used or another active epic run covers this subject; find, adopt, or stop it first")]
    EpicConflict,
    #[error("Managed version 1 requires an explicit offline upgrade before migration")]
    UpgradeRequired,
    #[error("Private obligation storage unavailable")]
    File(#[from] std::io::Error),
    #[error("Obligation database unavailable")]
    Database(#[from] rusqlite::Error),
    #[error("Invalid stored obligation")]
    Corrupt(#[from] serde_json::Error),
}

#[derive(Debug)]
struct StorageCheck(&'static str);

impl std::fmt::Display for StorageCheck {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.0)
    }
}

impl std::error::Error for StorageCheck {}

fn storage_check(error: std::io::Error, stage: &'static str) -> Error {
    Error::File(std::io::Error::new(error.kind(), StorageCheck(stage)))
}

impl Error {
    /// Returns safe recovery guidance without exposing stored state or paths.
    pub fn guidance(&self) -> Option<&'static str> {
        match self {
            Self::File(error) => {
                let stage = error.get_ref().and_then(|e| e.downcast_ref::<StorageCheck>()).map(|e| e.0);
                match (stage, error.kind()) {
                    (Some("directory"), std::io::ErrorKind::PermissionDenied) =>
                        Some("The private storage directory check was denied. Inspect its ownership, permissions and location without changing them automatically."),
                    (Some("database"), std::io::ErrorKind::PermissionDenied) =>
                        Some("The private database file check was denied. Inspect its ownership, permissions and file type without changing them automatically."),
                    (Some("sidecar"), std::io::ErrorKind::PermissionDenied) =>
                        Some("A private database sidecar check was denied. Inspect its ownership, permissions and file type without changing them automatically."),
                    (Some("directory"), _) => Some("The private storage directory check failed. Inspect the storage location and filesystem safely."),
                    (Some("database"), _) => Some("The private database file check failed. Inspect the storage location and filesystem safely."),
                    (Some("sidecar"), _) => Some("A private database sidecar check failed. Inspect the storage location and filesystem safely."),
                    _ => Some("An I/O operation failed. Inspect the runtime and filesystem safely before retrying."),
                }
            }
            Self::Fenced => Some("Registration or transition was fenced. Inspect the current agent's controls, authority and required evidence before retrying."),
            Self::StorageFenced => Some("A private database sidecar prevents safe storage access. Inspect the store and any active SQLite users before retrying; do not remove files automatically."),
            Self::Database(_) => Some("The obligation database operation failed. Inspect the private store and its SQLite availability before retrying."),
            _ => None,
        }
    }
}

/// Identifies the native Omp lineage without recording a session or a prompt.
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Agent {
    /// Omp's main or child role.
    pub role: Role,
    /// Digest of native agent, parent and journal provenance.
    pub lineage: String,
}

/// Distinguishes child agents even if their native IDs match a main agent.
#[derive(Debug, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Role {
    Main,
    Sub,
}

/// A scope can be held independently of other work on the same subject.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(rename_all = "kebab-case")]
pub enum Scope {
    Currency,
    Ci,
    Review,
    Landing,
    Epic,
    Child,
    Delivery,
}

/// A normalized work identity shared by the responsibilities in one run.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Run {
    workflow: String,
    repository: String,
    subject: u64,
    run: Uuid,
}

impl Run {
    /// Whether this run covers PR work rather than an epic or child.
    pub fn is_pr(&self) -> bool {
        self.workflow == "pr" || self.standalone_review()
    }

    /// Whether this run belongs to the embark epic workflow.
    pub fn is_epic(&self) -> bool {
        self.workflow == "embark"
    }

    /// Standalone review includes CI; a borrowed review uses the owner's CI responsibility.
    pub fn standalone_review(&self) -> bool {
        self.workflow == "review-cycle"
    }

     /// Identifies the remote subject for shared fact reads, independent of run.
     pub fn subject(&self) -> (&str, u64) {
         (&self.repository, self.subject)
     }

    /// Same workflow, repository and run UUID with another subject issue number.
    pub fn for_subject(&self, subject: u64) -> Self {
        Self {
            workflow: self.workflow.clone(),
            repository: self.repository.clone(),
            subject,
            run: self.run,
        }
    }

    /// Parses a watch key with an explicit run so restarts cannot invent a run.
    pub fn parse(key: &str) -> Result<Self, Error> {
        static KEY: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(
            r"^(pr|review-cycle|embark):([a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?(?::[0-9]+)?/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)#([1-9][0-9]*):run:([0-9a-fA-F-]{36})$"
        ).unwrap()
        });
        let parts = KEY.captures(key).ok_or(Error::Invalid)?;
        if parts[2].len() > 512 || parts[2].split('/').any(|p| matches!(p, "." | "..")) {
            return Err(Error::Invalid);
        }
        Ok(Self {
            workflow: parts[1].into(),
            repository: parts[2].to_ascii_lowercase(),
            subject: parts[3].parse().map_err(|_| Error::Invalid)?,
            run: parts[4].parse().map_err(|_| Error::Invalid)?,
        })
    }
}

/// Only bounded, typed authority is persisted, never instructions or credentials.
#[derive(Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum Authority {
    Observe,
    CleanBranchUpdate,
}

/// A change of plan never replaces controls, evidence or retry history.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    /// Accepted action or wait condition.
    pub next: Step,
    /// Absolute deadline in Unix milliseconds.
    pub due: u64,
}

/// Names an action or wait without accepting executable commands.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Step {
    Examine,
    VerifyUpdate,
    Reconcile,
    WaitCi,
    WaitReview,
    WaitMerge,
    WaitWorker,
    WaitDependency,
    WaitOperator,
}

/// Operations available to the obligee. Evidence callbacks are not tool arguments.
#[derive(Debug, Deserialize)]
#[serde(tag = "op", rename_all = "kebab-case", deny_unknown_fields)]
pub enum Command {
    Register { authority: Authority, plan: Plan },
    Find {},
    Adopt { revision: u64 },
    Assign { revision: u64, job_id: String },
    Inspect {},
    Change { revision: u64, plan: Plan },
    Hold { revision: u64, scope: Scope },
    Release { revision: u64, scope: Scope },
    Stop { revision: u64 },
    Discharge { revision: u64, reason: Completion },
}

/// Explicit termination needs no inference from an examination.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum Completion {
    Merged,
    Closed,
    Coordinated,
    Terminated,
}

/// Failed reads do not advance the last successful examination.
#[derive(Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum Failure {
    Denied,
    Timeout,
    Incomplete,
    RateLimited,
}

/// A successful examination can still identify an actionable failure.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum Attention {
    CiFailure,
    Behind,
    Conflict,
    Stalled,
    Review,
    Exhausted,
}

/// Interruption is distinct from failure to admit or normal completion.
#[derive(Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum DeliveryState {
    Running,
    /// Submitted to the native queue, not yet admitted to the conversation.
    Queued,
    Admitted,
    Interrupted,
    Rejected,
    Finished,
}

/// One recorded delivery and its remaining budget, independent of action evidence.
#[derive(Debug, Serialize, Deserialize)]
pub struct Delivery {
    /// Running revision used to fence callbacks from an earlier attempt.
    #[serde(default)]
    pub revision: u64,
    /// Native conversation admission, independent of provider activity.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub admitted: Option<u64>,
    /// Confirmed terminal outcome, not inferred from inactivity.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ended: Option<u64>,
    /// Earliest permitted fresh examination for another attempt.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub retry_at: Option<u64>,
    /// Stable identity across retries.
    pub remembrance: Uuid,
    /// Latest attempt state.
    pub state: DeliveryState,
    /// Time this attempt started, in Unix milliseconds.
    pub started: u64,
    /// Number of attempts made, including the latest.
    pub attempts: u8,
    /// Number of attempts left for this matter.
    pub remaining: u8,
}

/// A pending or uncertain request remains unresolved, even after a stop.
#[derive(Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum Outcome {
    Pending,
    Unknown,
    Verified,
    Rejected,
}

/// Durable admission and outcome evidence for a branch update.
#[derive(Debug, Serialize, Deserialize)]
pub struct Ministration {
    /// Correlates the outstanding request with later evidence.
    pub request: Uuid,
    /// Immutable comparison anchors, independent of later observations.
    #[serde(default)]
    pub basis: Option<UpdateBasis>,
    /// Count admitted requests, including the current one.
    #[serde(default)]
    pub submissions: u8,
    /// Count verifications before contacting GitHub, including interrupted reads.
    #[serde(default)]
    pub checks: u8,
    /// A hint cannot advance this retry boundary.
    #[serde(default)]
    pub retry_at: Option<u64>,
    /// Native UI observation, never a delivery obligation.
    #[serde(default)]
    pub display: Option<Display>,
    /// Commit that proved both ancestry checks.
    #[serde(default)]
    pub verified_head: Option<String>,
    /// Admission time in Unix milliseconds.
    pub started: u64,
    /// Most recent outcome known for this specific attempt.
    pub outcome: Outcome,
    /// Time the outcome was established, not the admission time.
    pub observed: Option<u64>,
}

/// Callbacks from Rust operations, never accepted from the model-facing protocol.
pub enum Event {
    /// Current PR evidence, including any independently verified terminal state.
    PullRequest(Box<PrEvidence>, Option<Attention>),
    /// Respect a server-imposed retry deadline even after a restart.
    ReadLimited(u64),
    Examined {
        blockers: Option<Vec<u64>>,
        attention: Option<Attention>,
        completion: Option<Completion>,
    },
    Failed(Failure),
    BeginUpdate(Uuid),
    /// Reserve one verification read before leaving SQLite.
    VerifyUpdate,
    /// No more automatic checks for the unresolved request.
    VerificationExhausted,
    /// One-way observation from native Omp UI.
    Displayed(Uuid, Display),
    UpdateResult(Uuid, Outcome),
    /// Keep a matter due until the native queue and prior turn are clear.
    DeferDelivery,
    BeginDelivery(Uuid),
    DeliveryResult(Uuid, DeliveryState),
    ActionObserved,
}

/// Current facts or, during a gap, the previous successful PR observation.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct PrEvidence {
    /// PR lifecycle, independent of draft and readiness.
    pub state: crate::examination::PrLifecycle,
    /// Whether the PR is a draft, not a landing decision.
    pub draft: bool,
    /// Exact commit examined.
    pub head: String,
    /// Same-repository source branch eligible for clean updates.
    #[serde(default)]
    pub source: Option<String>,
    /// Target branch at the time of the examination.
    pub base: String,
    /// Live comparison, absent for terminal PRs.
    pub currency: Option<crate::examination::BranchCurrencyFacts>,
    /// Complete CI assessment when requested.
    pub ci: Option<crate::examination::CiAssessment>,
    /// Stable identity of the current failure set, without logs or comment text.
    pub ci_digest: Option<Uuid>,
    /// Digest of current feedback without storing comment text.
    pub feedback: Option<Uuid>,
    /// Number of unresolved review threads when checked.
    pub unresolved_threads: Option<usize>,
    /// Identity of a matter across retries and duplicate native hints.
    pub matter: Option<Uuid>,
}

/// The durable portion of an inspection. None means unknown, not an empty list.
#[derive(Debug, Serialize, Deserialize)]
pub struct Record {
    /// Expected by every change and callback.
    pub revision: u64,
    /// Maximum permission accepted on registration.
    pub authority: Authority,
    /// Workflow names or file stems known to be required for this responsibility.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub required_workflows: Vec<String>,
    /// Next action or wait and its deadline.
    pub plan: Plan,
    /// Scopes held until explicit release.
    pub holds: BTreeSet<Scope>,
    /// Released scopes still fenced pending a fresh examination.
    pub recheck: BTreeSet<Scope>,
    /// Established terminal evidence, if any.
    pub completion: Option<Completion>,
    /// Reason the responsibility ended, distinct from completion evidence.
    pub discharged: Option<Completion>,
    /// Time of the most recent successful examination.
    pub last_success: Option<u64>,
    /// Facts as of last_success; a subsequent failure leaves coverage unknown.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub last_pr: Option<Box<PrEvidence>>,
    /// Exact verified maintenance head, to distinguish an update from a new review finding.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub maintenance_head: Option<String>,
    /// Shared verified updates already reflected in this lineage's evidence.
    #[serde(default)]
    maintenance_generation: u64,
    /// Time before which GitHub prohibited another request.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub retry_after: Option<u64>,
    /// Latest failed read and when it occurred.
    pub failure: Option<(Failure, u64)>,
    /// Complete blocker list or unknown.
    pub blockers: Option<Vec<u64>>,
    /// Last established reason for agent attention.
    pub attention: Option<Attention>,
    /// Latest update attempt including pending and uncertain outcomes.
    pub ministration: Option<Ministration>,
    /// Latest delivery, separate from evidence the agent acted.
    pub delivery: Option<Delivery>,
    /// A fresh decision is owed when higher-priority native work drains.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub deferred: bool,
    #[serde(default, skip_serializing_if = "BTreeSet::is_empty")]
    retired: BTreeSet<Uuid>,
    /// Time action was independently observed.
    pub action_at: Option<u64>,
     /// Durable polling and event history, absent on unscheduled records.
     #[serde(default, skip_serializing_if = "Option::is_none")]
     pub cadence: Option<schedule::Cadence>,
    /// Bound native Omp job ID for a child coverage record.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub worker_job: Option<String>,
    /// Epic issue number whose coverage group owns this child record.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub epic: Option<u64>,
    /// Coordinator coverage notice occurrence, retained across retries until cleared.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub coverage_notice: Option<crate::epic::CoverageNotice>,
}

impl Record {
    fn new(authority: Authority, plan: Plan) -> Self {
        Self {
            revision: 1,
            authority,
            required_workflows: Vec::new(),
            plan,
            holds: BTreeSet::new(),
            recheck: BTreeSet::new(),
            completion: None,
            discharged: None,
            last_success: None,
            last_pr: None,
            maintenance_head: None,
            maintenance_generation: 0,
            retry_after: None,
            failure: None,
            blockers: None,
            attention: None,
            ministration: None,
            delivery: None,
            deferred: false,
            retired: BTreeSet::new(),
            action_at: None,
             cadence: None,
            worker_job: None,
            epic: None,
            coverage_notice: None,
        }
    }

    fn pending(&self) -> Option<Uuid> {
        self.ministration
            .as_ref()
            .filter(|m| matches!(m.outcome, Outcome::Pending | Outcome::Unknown))
            .map(|m| m.request)
    }

    fn permit(&self, scope: Scope) -> Result<(), Error> {
        if self.holds.contains(&scope) || self.recheck.contains(&scope) {
            return Err(Error::Fenced);
        }
        Ok(())
    }

    fn apply(&mut self, event: Event, now: u64, responsibility: Scope) -> Result<(), Error> {
        match event {
            Event::Examined { .. } | Event::PullRequest(..) | Event::ReadLimited(_) | Event::Failed(_) if self.holds.contains(&responsibility) => {
                return Err(Error::Fenced);
            }
            Event::PullRequest(facts, attention) => {
                use crate::examination::PrLifecycle;
                let completion = match facts.state {
                    PrLifecycle::Merged => Some(Completion::Merged),
                    PrLifecycle::Closed => Some(Completion::Closed),
                    PrLifecycle::Open => None,
                };
                self.apply(Event::Examined { blockers: None, attention, completion }, now, responsibility)?;
                let matter = self.exhausted_request().or(facts.matter);
                if let Some(delivery) = &mut self.delivery
                    && matter != Some(delivery.remembrance) {
                    delivery.retry_at = None;
                }
                self.maintenance_head = None;
                self.last_pr = Some(facts);
                if self.pending().is_none() {
                    self.discharged = completion;
                }
            }
            Event::ReadLimited(at) => {
                self.apply(Event::Failed(Failure::RateLimited), now, responsibility)?;
                self.retry_after = Some(at);
            }
            Event::Examined {
                blockers,
                attention,
                completion,
            } => {
                self.last_success = Some(now);
                self.retry_after = None;
                self.failure = None;
                self.blockers = blockers;
                self.attention = attention;
                self.completion = completion;
                self.recheck.clear();
            }
            Event::Failed(failure) => {
                self.failure = Some((failure, now));
                self.attention = None;
                self.retry_after = None;
                self.blockers = None;
                self.completion = None;
            }
            Event::BeginUpdate(request) => self.begin_update(request, responsibility, now)?,
            Event::VerifyUpdate => self.reserve_check(now)?,
            Event::VerificationExhausted => self.attention = Some(Attention::Exhausted),
            Event::UpdateResult(request, outcome) => self.update_result(request, outcome, now)?,
            Event::Displayed(id, display) => self.displayed(id, display)?,
            Event::DeferDelivery => self.deferred = true,
            Event::BeginDelivery(remembrance) => {
                self.permit(Scope::Delivery)?;
                self.permit(responsibility)?;
                self.begin_delivery(remembrance, now)?;
            }
            Event::DeliveryResult(id, state) => self.delivery_result(id, state, now)?,
            Event::ActionObserved => self.action_at = Some(now),
        }
        Ok(())
    }
}

/// Local, read-only projection at the inspection time.
#[derive(Debug, Serialize)]
pub struct Inspection<'a> {
    /// Omp-supplied owner, not a tool argument.
    pub agent: &'a Agent,
    /// Normalized identity of this run.
    pub run: &'a Run,
    /// Responsibility within the run.
    pub responsibility: Scope,
    /// Irreversible fence across the run.
    pub stopped: bool,
    /// Timeliness of examination coverage, independent of delivery.
    pub coverage: &'static str,
    /// Original request until its outcome is established.
    pub unresolved: Option<Uuid>,
    /// Stored facts and controls, unchanged by inspection.
    pub record: Record,
}
