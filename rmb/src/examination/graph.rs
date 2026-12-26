use super::facts::{
    EpicChildNode, EpicGraphFacts, IssueCoordinate, IssueState, PrLifecycle, ReviewThread,
    VariantFacts, ClosingPrRef,
};
use super::outcome::{InsufficientReason, RevisionCoverage};
use super::query::{EpicGraphQuery, WorkerLink};
use super::source::{
    SourceError, SourceResult, graphql_connection, object, opt_str, owner_name, str_field, u64_field,
};
use crate::github::Reads;
use serde_json::{Value, json};

const SUB_ISSUES_QUERY: &str = r#"query EpicSubIssues($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      subIssues(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          number state stateReason
          repository { nameWithOwner }
          parent { number repository { nameWithOwner } }
        }
      }
    }
  }
}"#;

const BLOCKERS_QUERY: &str = r#"query ChildBlockedBy($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      blockedBy(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { number repository { nameWithOwner } }
      }
    }
  }
}"#;

const CLOSING_PRS_QUERY: &str = r#"query ChildClosingPullRequests($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      closedByPullRequestsReferences(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          number state merged mergedAt headRefName
          repository { nameWithOwner }
        }
      }
    }
  }
}"#;

const THREADS_QUERY: &str = r#"query PullReviewThreads($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { id isResolved isOutdated path line }
      }
    }
  }
}"#;

struct ChildRow {
    number: u64,
    repository: String,
    state: IssueState,
    state_reason: Option<String>,
    parent_number: u64,
    parent_repository: String,
}

pub(crate) fn epic_graph(
    reads: &Reads<'_>,
    q: &EpicGraphQuery,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let vars = base_vars(&q.repository, q.number);
    let nodes = graphql_connection(
        reads,
        &q.repository,
        "EpicSubIssues",
        SUB_ISSUES_QUERY,
        &vars,
        &["repository", "issue", "subIssues"],
    )?;
    let mut children = Vec::new();
    for node in &nodes {
        let row = parse_child(node)?;
        let link = q.workers.iter().find(|w| w.issue == row.number);
        let blockers = child_blockers(reads, &row.repository, row.number)?;
        let closing = child_closing_prs(reads, &row.repository, row.number)?;
        let current = resolve_current(&closing, link, &row.repository);
        children.push(EpicChildNode {
            number: row.number,
            repository: row.repository,
            state: row.state,
            state_reason: row.state_reason,
            parent_number: row.parent_number,
            parent_repository: row.parent_repository,
            blockers,
            closing_pull_requests: closing,
            current_pull_request: current,
        });
    }
    let coverage = RevisionCoverage {
        revision: q.revision,
        ..RevisionCoverage::default()
    };
    Ok((
        VariantFacts::EpicGraph(EpicGraphFacts {
            epic_number: q.number,
            children,
        }),
        coverage,
    ))
}

pub(super) fn review_threads(
    reads: &Reads<'_>,
    repository: &str,
    number: u64,
) -> SourceResult<Vec<ReviewThread>> {
    let vars = base_vars(repository, number);
    let nodes = graphql_connection(
        reads,
        repository,
        "PullReviewThreads",
        THREADS_QUERY,
        &vars,
        &["repository", "pullRequest", "reviewThreads"],
    )?;
    let mut threads = Vec::new();
    for node in &nodes {
        object(node)?;
        if node["isResolved"].as_bool() == Some(true) {
            continue;
        }
        if node["isResolved"].as_bool().is_none() {
            return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
        }
        threads.push(ReviewThread {
            id: str_field(node, "id")?,
            path: opt_str(node, "path"),
            line: node.get("line").and_then(Value::as_u64),
            outdated: node["isOutdated"].as_bool().unwrap_or(false),
        });
    }
    threads.sort_by(|a, b| a.id.cmp(&b.id));
    Ok(threads)
}

fn base_vars(repository: &str, number: u64) -> Value {
    let (owner, name) = owner_name(repository);
    json!({"owner": owner, "name": name, "number": number})
}

fn parse_child(node: &Value) -> SourceResult<ChildRow> {
    object(node)?;
    let parent = node.get("parent").filter(|p| !p.is_null()).ok_or(
        SourceError::Insufficient(InsufficientReason::MalformedData),
    )?;
    let state = match str_field(node, "state")?.as_str() {
        "OPEN" => IssueState::Open,
        "CLOSED" => IssueState::Closed,
        _ => return Err(SourceError::Insufficient(InsufficientReason::MalformedData)),
    };
    Ok(ChildRow {
        number: u64_field(node, "number")?,
        repository: str_field(&node["repository"], "nameWithOwner")?,
        state,
        state_reason: opt_str(node, "stateReason").map(|s| s.to_ascii_lowercase()),
        parent_number: u64_field(parent, "number")?,
        parent_repository: str_field(&parent["repository"], "nameWithOwner")?,
    })
}

fn child_blockers(
    reads: &Reads<'_>,
    repository: &str,
    number: u64,
) -> SourceResult<Vec<IssueCoordinate>> {
    let vars = base_vars(repository, number);
    let nodes = graphql_connection(
        reads,
        repository,
        "ChildBlockedBy",
        BLOCKERS_QUERY,
        &vars,
        &["repository", "issue", "blockedBy"],
    )?;
    let mut blockers = Vec::new();
    for node in &nodes {
        object(node)?;
        blockers.push(IssueCoordinate {
            number: u64_field(node, "number")?,
            repository: str_field(&node["repository"], "nameWithOwner")?,
        });
    }
    blockers.sort_by(|a, b| (&a.repository, a.number).cmp(&(&b.repository, b.number)));
    blockers.dedup();
    Ok(blockers)
}

fn child_closing_prs(
    reads: &Reads<'_>,
    repository: &str,
    number: u64,
) -> SourceResult<Vec<ClosingPrRef>> {
    let vars = base_vars(repository, number);
    let nodes = graphql_connection(
        reads,
        repository,
        "ChildClosingPullRequests",
        CLOSING_PRS_QUERY,
        &vars,
        &["repository", "issue", "closedByPullRequestsReferences"],
    )?;
    let mut prs = Vec::new();
    for node in &nodes {
        object(node)?;
        prs.push(ClosingPrRef {
            number: u64_field(node, "number")?,
            repository: str_field(&node["repository"], "nameWithOwner")?,
            state: parse_pr_lifecycle(node)?,
            branch: opt_str(node, "headRefName"),
            merged_at: opt_str(node, "mergedAt"),
        });
    }
    prs.sort_by_key(|pr| pr.number);
    prs.dedup_by(|a, b| a.number == b.number && a.repository == b.repository);
    Ok(prs)
}

fn parse_pr_lifecycle(node: &Value) -> SourceResult<PrLifecycle> {
    if node["merged"].as_bool() == Some(true) {
        return Ok(PrLifecycle::Merged);
    }
    match str_field(node, "state")?.as_str() {
        "MERGED" => Ok(PrLifecycle::Merged),
        "OPEN" => Ok(PrLifecycle::Open),
        "CLOSED" => Ok(PrLifecycle::Closed),
        _ => Err(SourceError::Insufficient(InsufficientReason::MalformedData)),
    }
}

fn usable_hint(pr: &ClosingPrRef, link: &WorkerLink, expected_repo: &str) -> bool {
    pr.is_open()
        && pr.repository.eq_ignore_ascii_case(expected_repo)
        && link.branch.as_deref().is_none_or(|b| pr.branch.as_deref() == Some(b))
}

/// Selects current work without mistaking a historical merged closing PR for it.
fn resolve_current(prs: &[ClosingPrRef], link: Option<&WorkerLink>, expected_repo: &str) -> Option<ClosingPrRef> {
    if let Some(l) = link
        && let Some(recorded) = l.pull_request
        && let Some(found) = prs.iter().find(|pr| pr.number == recorded)
        && usable_hint(found, l, expected_repo)
    {
        return Some(found.clone());
    }
    let open: Vec<&ClosingPrRef> = prs.iter().filter(|pr| pr.is_open()).collect();
    if let Some(branch) = link.and_then(|l| l.branch.as_deref()) {
        let on_branch: Vec<&ClosingPrRef> = open
            .iter()
            .copied()
            .filter(|pr| pr.branch.as_deref() == Some(branch))
            .collect();
        if on_branch.len() == 1 {
            return Some(on_branch[0].clone());
        }
        if on_branch.len() > 1 {
            return None;
        }
    }
    if open.len() == 1 {
        Some(open[0].clone())
    } else {
        None
    }
}
