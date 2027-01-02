use super::{
    Blocker, ChildCoverage, ChildHoldMap, ClosingPr, JobCondition, PullRequestLife, WorkerBindings,
    WorkerInventory, child_held, job_covers_child, open_blocker_numbers, parse_worker_inventory,
};
use crate::examination::{
    IssueState, IssueStatusQuery, NativePayload, SubjectQuery, VariantFacts, examine_subject,
};
use crate::github::{BatchRequest, Gap, Pages, Reads, Request};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

const SUB_ISSUES_QUERY: &str = r#"query RmbEpicChildren($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      subIssues(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id number state stateReason
          repository { nameWithOwner }
          parent { number repository { nameWithOwner } }
          labels(first: 50) { nodes { name } pageInfo { hasNextPage endCursor } }
        }
      }
    }
  }
}"#;

const LABELS_QUERY: &str = r#"query RmbEpicChildLabels($id: ID!, $after: String) {
  node(id: $id) {
    ... on Issue {
      id
      labels(first: 100, after: $after) { nodes { name } pageInfo { hasNextPage endCursor } }
    }
  }
}"#;

/// GraphQL node and identity facts for one direct epic child.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ChildNode {
    /// GitHub GraphQL node ID used as the batch subject.
    pub id: String,
    /// Child issue number.
    pub number: u64,
    /// Repository `owner/name` containing the child.
    pub repository: String,
    /// Whether GitHub reports the issue open.
    pub open: bool,
    /// Lowercase closure reason (`completed`, `not_planned`, ...) if closed.
    pub state_reason: Option<String>,
    /// Issue kind label such as `research` or `task`, when labelled.
    pub kind: Option<String>,
    /// Whether all label pages were read completely (false means kind unknown).
    pub labels_complete: bool,
}

/// Bounded batching parameters; controlled tests set `max_subjects` to 2.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BatchLimits {
    /// Maximum subjects per aliased GraphQL request.
    pub max_subjects: usize,
    /// Connection page size per subject (`1..=100`).
    pub page_size: u32,
}

impl Default for BatchLimits {
    fn default() -> Self {
        Self { max_subjects: super::DEFAULT_BATCH_CHILDREN, page_size: 100 }
    }
}

/// One Considerance's epic membership and per-child coverage facts.
#[derive(Clone, Debug)]
pub struct EpicSnapshot {
    /// Epic issue number.
    pub epic_number: u64,
    /// Epic repository `owner/name`.
    pub repository: String,
    /// Complete direct child membership; empty never proves completion.
    pub children: Vec<ChildNode>,
    /// Per-child coverage aligned with `children`.
    pub coverage: Vec<ChildCoverage>,
    /// Native worker inventory (capacity and jobs).
    pub workers: WorkerInventory,
    /// Earliest future quiet threshold for a covered worker in this epic.
    pub next_worker_check: Option<u64>,
    /// Verified closure/completion of the epic issue itself.
    pub epic_closed_completed: bool,
    /// True only with non-empty membership, all children completed and epic closed.
    pub coordinated_outcome: bool,
}

impl EpicSnapshot {
    /// Child coverage by issue number, when present in the current graph.
    pub fn child(&self, number: u64) -> Option<&ChildCoverage> {
        self.coverage.iter().find(|c| c.number == number)
    }

    /// Sorted child issue numbers whose verdict needs coordinator Intonation now.
    pub fn uncovered(&self) -> Vec<u64> {
        super::uncovered_children(&self.coverage, self.workers.capacity)
    }

    /// Reports whether any child's verdict lacks only native worker capacity.
    pub fn capacity_gap(&self) -> bool {
        self.coverage.iter().any(|child| child.capacity_gap(self.workers.capacity))
    }

    /// Durable `completion` value for the epic obligation record.
    pub fn completion(&self) -> Option<crate::obligations::Completion> {
        self.coordinated_outcome.then_some(crate::obligations::Completion::Coordinated)
    }
}

/// Read complete paginated direct-child membership from GitHub.
pub fn read_membership(
    reads: &Reads<'_>,
    repository: &str,
    epic: u64,
) -> Result<Vec<ChildNode>, Gap> {
    let (owner, name) = repository.split_once('/').ok_or(Gap::Invalid)?;
    let mut nodes = Vec::new();
    let mut seen_cursors = BTreeSet::new();
    let mut cursor: Option<String> = None;
    for _ in 0..100 {
        let vars = json!({ "owner": owner, "name": name, "number": epic, "after": cursor });
        let pages = reads.read(&Request::Graph {
            repository: repository.to_owned(),
            operation: "RmbEpicChildren".to_owned(),
            query: SUB_ISSUES_QUERY.to_owned(),
            variables: vars,
        })?;
        let page = pages.first().and_then(|p| p.get("repository"))
            .and_then(|r| r.get("issue")).and_then(|i| i.get("subIssues"))
            .and_then(Value::as_object).ok_or(Gap::Incomplete)?;
        let items = page.get("nodes").and_then(Value::as_array).ok_or(Gap::Incomplete)?;
        for item in items {
            nodes.push(parse_child(reads, item, epic, repository)?);
        }
        let info = page.get("pageInfo").and_then(Value::as_object).ok_or(Gap::Incomplete)?;
        match info.get("hasNextPage").and_then(Value::as_bool) {
            Some(false) => {
                nodes.sort_by_key(|c| c.number);
                nodes.dedup_by_key(|c| c.number);
                return Ok(nodes);
            }
            Some(true) => {}
            None => return Err(Gap::Incomplete),
        }
        let next = info.get("endCursor").and_then(Value::as_str)
            .filter(|c| !c.is_empty()).ok_or(Gap::Incomplete)?;
        if !seen_cursors.insert(next.to_owned()) {
            return Err(Gap::Incomplete);
        }
        cursor = Some(next.to_owned());
    }
    Err(Gap::Incomplete)
}

type LabelPage = (Vec<String>, bool, Option<String>);

fn label_page(value: Option<&Value>) -> Option<LabelPage> {
    let obj = value?.as_object()?;
    let names: Vec<String> = obj.get("nodes")?.as_array()?.iter()
        .map(|n| n.get("name").and_then(Value::as_str).map(str::to_owned)).collect::<Option<Vec<_>>>()?;
    let info = obj.get("pageInfo")?.as_object()?;
    let has_next = info.get("hasNextPage").and_then(Value::as_bool)?;
    let cursor = info.get("endCursor").and_then(Value::as_str).map(str::to_owned);
    Some((names, has_next, cursor))
}

fn child_label_names(reads: &Reads<'_>, repository: &str, id: &str, initial: Option<&Value>) -> Option<Vec<String>> {
    let (mut names, mut has_next, mut cursor) = label_page(initial)?;
    let mut seen = BTreeSet::new();
    for _ in 0..100 {
        if !has_next {
            return Some(names);
        }
        let after = cursor.as_deref().filter(|c| !c.is_empty())?;
        if !seen.insert(after.to_owned()) {
            return None;
        }
        let pages = reads.read(&Request::Graph {
            repository: repository.to_owned(),
            operation: "RmbEpicChildLabels".to_owned(),
            query: LABELS_QUERY.to_owned(),
            variables: json!({ "id": id, "after": after }),
        }).ok()?;
        let data = pages.first()?;
        let node = data.get("node")?;
        if node.get("id").and_then(Value::as_str) != Some(id) {
            return None;
        }
        let (more, next_flag, next_cursor) = label_page(node.get("labels"))?;
        names.extend(more);
        has_next = next_flag;
        cursor = next_cursor;
    }
    None
}

fn parse_child(reads: &Reads<'_>, value: &Value, epic: u64, repository: &str) -> Result<ChildNode, Gap> {
    let obj = value.as_object().ok_or(Gap::Incomplete)?;
    let id = obj.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or(Gap::Incomplete)?;
    let number = obj.get("number").and_then(Value::as_u64).filter(|n| *n > 0).ok_or(Gap::Incomplete)?;
    let child_repo = obj.get("repository").and_then(|r| r.get("nameWithOwner"))
        .and_then(Value::as_str).ok_or(Gap::Incomplete)?;
    let parent = obj.get("parent").and_then(Value::as_object).ok_or(Gap::Incomplete)?;
    let parent_repo = parent.get("repository").and_then(|r| r.get("nameWithOwner"))
        .and_then(Value::as_str).ok_or(Gap::Incomplete)?;
    if parent.get("number").and_then(Value::as_u64) != Some(epic)
        || !parent_repo.eq_ignore_ascii_case(repository) || !child_repo.eq_ignore_ascii_case(repository)
    {
        return Err(Gap::Incomplete);
    }
    let open = match obj.get("state").and_then(Value::as_str) {
        Some("OPEN") => true,
        Some("CLOSED") => false,
        _ => return Err(Gap::Incomplete),
    };
    let label_names = child_label_names(reads, repository, id, obj.get("labels"));
    let labels_complete = label_names.is_some();
    let kind = label_names.as_ref()
        .and_then(|names| names.iter().find(|l| is_kind_label(l))).cloned();
    Ok(ChildNode {
        id: id.to_owned(), number, repository: child_repo.to_owned(), open,
        state_reason: obj.get("stateReason").and_then(Value::as_str).map(|s| s.to_ascii_lowercase()),
        kind, labels_complete,
    })
}

fn is_kind_label(label: &str) -> bool {
    ["epic", "discovery", "task", "bug", "proposal", "specification", "research", "human"]
        .contains(&label)
}

fn closing_prs_batch(
    reads: &Reads<'_>,
    limits: BatchLimits,
    children: &[&ChildNode],
) -> Vec<Option<Vec<ClosingPr>>> {
    let specs: Vec<Result<BatchRequest, Gap>> = children.iter()
        .map(|c| BatchRequest::new(
            &c.id, "closedByPullRequestsReferences",
            &["number", "state", "merged", "headRefName"], limits.page_size,
        ))
        .collect();
    let Ok(batch) = specs.into_iter().collect::<Result<Vec<_>, _>>() else {
        return vec![None; children.len()];
    };
    let answers = reads.read_batch(limits.max_subjects, &batch);
    answers.slots().iter().map(|slot| slot.as_ref().ok().and_then(prs_from_pages)).collect()
}

/// Read complete blocker rows per child node ID with per-slot failure isolation.
///
/// Duplicate node IDs share one batched fetch while every caller slot receives
/// its own complete answer or its own isolated `None`.
pub fn read_open_blockers(
    reads: &Reads<'_>,
    limits: BatchLimits,
    node_ids: &[String],
) -> Vec<Option<Vec<Blocker>>> {
    let specs: Vec<Result<BatchRequest, Gap>> = node_ids.iter()
        .map(|id| BatchRequest::new(id, "blockedBy", &["number", "state"], limits.page_size))
        .collect();
    let Ok(batch) = specs.into_iter().collect::<Result<Vec<_>, _>>() else {
        return vec![None; node_ids.len()];
    };
    let answers = reads.read_batch(limits.max_subjects, &batch);
    answers.slots().iter()
        .map(|slot| slot.as_ref().ok().and_then(blockers_from_pages))
        .collect()
}

fn blockers_from_pages(pages: &Pages) -> Option<Vec<Blocker>> {
    let mut rows = Vec::new();
    for page in pages.iter() {
        for node in page.as_array()? {
            let number = node.get("number").and_then(Value::as_u64)?;
            let open = match node.get("state").and_then(Value::as_str) {
                Some("OPEN") => true,
                Some("CLOSED") => false,
                _ => return None,
            };
            rows.push(Blocker { number, open });
        }
    }
    Some(rows)
}

fn prs_from_pages(pages: &Pages) -> Option<Vec<ClosingPr>> {
    let mut out = Vec::new();
    for page in pages.iter() {
        for node in page.as_array()? {
            let number = node.get("number").and_then(Value::as_u64)?;
            let life = match (
                node.get("merged").and_then(Value::as_bool),
                node.get("state").and_then(Value::as_str),
            ) {
                (Some(true), _) | (_, Some("MERGED")) => PullRequestLife::Merged,
                (_, Some("OPEN")) => PullRequestLife::Open,
                (_, Some("CLOSED")) => PullRequestLife::Closed,
                _ => return None,
            };
            out.push(ClosingPr {
                number, life,
                branch: node.get("headRefName").and_then(Value::as_str).map(str::to_owned),
            });
        }
    }
    Some(out)
}

/// Inputs to one epic snapshot gathering step for a single Considerance.
pub struct SnapshotInputs<'a> {
    /// Native job bundle supplied by the adapter.
    pub native: &'a NativePayload,
    /// Repository `owner/name` without host prefix.
    pub repository: &'a str,
    /// Epic issue number.
    pub epic: u64,
    /// Bounded batch parameters.
    pub limits: BatchLimits,
    /// Bound native job IDs per child issue number.
    pub bindings: &'a WorkerBindings,
    /// Durable holds per child issue number.
    pub holds: &'a ChildHoldMap,
    /// Current wall time in Unix milliseconds.
    pub now_ms: u64,
}

/// Gather one Considerance snapshot for an epic and its per-child coverage.
pub fn gather_snapshot(
    reads: &Reads<'_>,
    input: &SnapshotInputs<'_>,
) -> Result<EpicSnapshot, Gap> {
    let children = read_membership(reads, input.repository, input.epic)?;
    let open_refs: Vec<&ChildNode> = children.iter().filter(|c| c.open).collect();
    let node_ids: Vec<String> = open_refs.iter().map(|c| c.id.clone()).collect();
    let blocker_slots = read_open_blockers(reads, input.limits, &node_ids);
    let pr_slots = closing_prs_batch(reads, input.limits, &open_refs);
    let blockers_map: BTreeMap<u64, Option<Vec<u64>>> = open_refs.iter()
        .zip(blocker_slots).map(|(c, b)| (c.number, b.map(|rows| open_blocker_numbers(&rows)))).collect();
    let prs_map: BTreeMap<u64, Option<Vec<u64>>> = open_refs.iter().zip(pr_slots).map(|(c, prs)| {
        (c.number, prs.map(|rows| rows.into_iter()
            .filter(|p| p.life == PullRequestLife::Open).map(|p| p.number).collect()))
    }).collect();
    let workers = parse_worker_inventory(input.native.jobs.as_ref());
    let ambiguous = ambiguous_bindings(input.bindings);
    let mut next_worker_check: Option<u64> = None;
    let coverage = children.iter().map(|child| {
        let open_blockers = if child.open { blockers_map.get(&child.number).cloned().flatten() } else { Some(Vec::new()) };
        let open_prs = if child.open { prs_map.get(&child.number).cloned().flatten() } else { Some(Vec::new()) };
        let worker_unknown = !child.labels_complete
            || bound_job_unknown(input.bindings.get(&child.number), &workers, &ambiguous);
        let live_jobs = running_jobs_for(child.number, &workers, input.bindings, &ambiguous);
        let mut coverage = ChildCoverage {
            number: child.number, open: child.open, blockers: open_blockers,
            open_pull_requests: open_prs,
            kind: child.kind.clone(),
            live_jobs, quiet_since: None, worker_unknown,
            held: input.holds.get(&child.number).is_some_and(child_held),
        };
        if coverage.verdict(workers.capacity) == super::ChildVerdict::CoveredByWorker
            && let Some(last) = workers.jobs.iter().find(|job| coverage.live_jobs.contains(&job.id))
                .and_then(|job| job.idle_since).filter(|last| *last <= input.now_ms)
        {
            let due = last.saturating_add(super::EPIC_INTERVAL_MS);
            if due <= input.now_ms {
                coverage.quiet_since = Some(last);
            } else {
                next_worker_check = Some(next_worker_check.map_or(due, |other| other.min(due)));
            }
        }
        coverage
    }).collect();
    let epic_closed_completed = epic_closed_completed(reads, input.repository, input.epic, input.native, input.now_ms);
    let coordinated_outcome = coordinated_outcome(&children, epic_closed_completed);
    Ok(EpicSnapshot {
        epic_number: input.epic, repository: input.repository.to_owned(), children, coverage,
        workers, next_worker_check, epic_closed_completed, coordinated_outcome,
    })
}

fn ambiguous_bindings(bindings: &WorkerBindings) -> BTreeSet<String> {
    let mut owner = BTreeMap::<&str, u64>::new();
    let mut duplicates = BTreeSet::new();
    for (child, job) in bindings {
        if let Some(first) = owner.insert(job.as_str(), *child)
            && first != *child
        {
            duplicates.insert(job.clone());
        }
    }
    duplicates
}

fn bound_job_unknown(bound: Option<&String>, workers: &WorkerInventory, ambiguous: &BTreeSet<String>) -> bool {
    let Some(bound) = bound.map(String::as_str) else { return false };
    if !workers.complete || ambiguous.contains(bound) {
        return true;
    }
    let matching: Vec<&super::WorkerJob> = workers.jobs.iter().filter(|job| job.id == bound).collect();
    matching.is_empty() || matching.iter().any(|job| job.condition == JobCondition::Unknown)
}

fn running_jobs_for(
    child: u64,
    workers: &WorkerInventory,
    bindings: &WorkerBindings,
    ambiguous: &BTreeSet<String>,
) -> Vec<String> {
    let bound = bindings.get(&child).map(String::as_str);
    if bound.is_some_and(|id| ambiguous.contains(id)) {
        return Vec::new();
    }
    let mut ids: Vec<String> = workers.jobs.iter()
        .filter(|job| job_covers_child(job, child, bound))
        .map(|job| job.id.clone()).collect();
    ids.sort();
    ids.dedup();
    ids
}

fn epic_closed_completed(
    reads: &Reads<'_>,
    repository: &str,
    epic: u64,
    native: &NativePayload,
    now_ms: u64,
) -> bool {
    let query = SubjectQuery::IssueStatus(IssueStatusQuery {
        repository: repository.to_owned(), number: epic, revision: None,
    });
    match examine_subject(reads, &query, native, now_ms).facts {
        Some(VariantFacts::IssueStatus(f)) => {
            f.state == IssueState::Closed
                && f.state_reason.as_deref().is_some_and(|r| r.eq_ignore_ascii_case("completed"))
        }
        _ => false,
    }
}

fn coordinated_outcome(children: &[ChildNode], epic_closed_completed: bool) -> bool {
    !children.is_empty() && epic_closed_completed
        && children.iter().all(|c| !c.open && c.state_reason.as_deref() == Some("completed"))
}
