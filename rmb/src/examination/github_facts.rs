use super::facts::{
    IssueCommentSummary, IssueState, IssueStatusFacts, PrFeedbackFacts, PrLifecycle, PrStatusFacts,
    PullRequestStatus, ReviewCommentSummary, ReviewSummary, VariantFacts,
};
use super::outcome::{InsufficientReason, RevisionCoverage};
use super::query::{IssueStatusQuery, PrFeedbackQuery, PrStatusQuery};
use super::source::{
    SourceError, SourceResult, array_field, get, labels, object, opt_str, owner_name, rows, segment,
    str_field, u64_field,
};
use crate::github::Reads;
use serde_json::Value;

const ISSUE_KINDS: [&str; 8] = [
    "epic",
    "discovery",
    "task",
    "bug",
    "proposal",
    "specification",
    "research",
    "human",
];

pub(crate) fn pr_status(
    reads: &Reads<'_>,
    q: &PrStatusQuery,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let (owner, _) = owner_name(&q.repository);
    let head_filter = segment(&format!("{owner}:{}", q.branch));
    let pages = get(
        reads,
        &q.repository,
        format!("pulls?head={head_filter}&state=all&per_page=100"),
    )?;
    let mut pull_requests: Vec<PullRequestStatus> = rows(&pages, None)?
        .iter()
        .map(parse_pr)
        .collect::<SourceResult<Vec<_>>>()?;
    pull_requests.sort_by_key(|pr| pr.number);
    let focus = pull_requests
        .iter()
        .find(|pr| pr.state == PrLifecycle::Open)
        .or_else(|| pull_requests.first());
    let coverage = RevisionCoverage {
        revision: q.revision,
        head_sha: focus.map(|pr| pr.head_sha.clone()),
        base_sha: None,
        base_ref: focus.map(|pr| pr.target_branch.clone()),
    };
    Ok((VariantFacts::PrStatus(PrStatusFacts { pull_requests }), coverage))
}

/// Reads the exact numbered PR, bypassing earlier observations for verification.
pub fn numbered_pr(
    reads: &Reads<'_>,
    repository: &str,
    number: u64,
    verify: bool,
) -> Result<PullRequestStatus, crate::obligations::Failure> {
    use crate::obligations::Failure;
    let fetch = if verify { super::source::fresh_get } else { get };
    let pages = fetch(reads, repository, format!("pulls/{number}")).map_err(source_failure)?;
    let [value] = pages.as_ref() else { return Err(Failure::Incomplete) };
    let pr = parse_pr(value).map_err(source_failure)?;
    if pr.number != number || !pr.target_repository.as_deref().is_some_and(|r| r.eq_ignore_ascii_case(repository)) {
        return Err(Failure::Incomplete);
    }
    Ok(pr)
}

/// Confirms the comparison still covers the live base after CI and feedback reads.
pub fn verify_tip(
    reads: &Reads<'_>, repository: &str, branch: &str, expected: &str,
) -> Result<(), crate::obligations::Failure> {
    let current = super::source::fresh_tip(reads, repository, branch).map_err(source_failure)?;
    if current != expected {
        return Err(crate::obligations::Failure::Incomplete);
    }
    Ok(())
}

pub(super) fn source_failure(error: SourceError) -> crate::obligations::Failure {
    match error {
        SourceError::Failed(failure) => failure.obligation_failure(),
        SourceError::Insufficient(_) => crate::obligations::Failure::Incomplete,
    }
}

pub(super) fn parse_pr(value: &Value) -> SourceResult<PullRequestStatus> {
    object(value)?;
    let state = parse_lifecycle(value)?;
    Ok(PullRequestStatus {
        number: u64_field(value, "number")?,
        state,
        draft: value["draft"]
            .as_bool()
            .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))?,
        labels: labels(value)?,
        head_sha: str_field(&value["head"], "sha")?,
        source_branch: str_field(&value["head"], "ref")?,
        mergeable: value["mergeable"].as_bool(),
        target_branch: str_field(&value["base"], "ref")?,
        source_repository: value["head"].get("repo").and_then(|r| opt_str(r, "full_name")),
        target_repository: value["base"].get("repo").and_then(|r| opt_str(r, "full_name")),
    })
}

fn parse_lifecycle(value: &Value) -> SourceResult<PrLifecycle> {
    let state = str_field(value, "state")?;
    if value["merged"].as_bool() == Some(true)
        || opt_str(value, "merged_at").is_some()
        || state == "merged"
    {
        return Ok(PrLifecycle::Merged);
    }
    match state.as_str() {
        "open" => Ok(PrLifecycle::Open),
        "closed" => Ok(PrLifecycle::Closed),
        _ => Err(SourceError::Insufficient(InsufficientReason::MalformedData)),
    }
}

pub(crate) fn issue_status(
    reads: &Reads<'_>,
    q: &IssueStatusQuery,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let pages = get(reads, &q.repository, format!("issues/{}", q.number))?;
    if pages.len() != 1 {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    }
    let issue = &pages[0];
    object(issue)?;
    if u64_field(&pages[0], "number")? != q.number {
        return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
    }
    let state = match str_field(&pages[0], "state")?.as_str() {
        "open" => IssueState::Open,
        "closed" => IssueState::Closed,
        _ => return Err(SourceError::Insufficient(InsufficientReason::MalformedData)),
    };
    let label_names = labels(&pages[0])?;
    let kind = ISSUE_KINDS
        .iter()
        .find(|kind| label_names.iter().any(|l| l == *kind))
        .map(|kind| (*kind).to_owned())
        .or_else(|| opt_str(&issue["type"], "name"));
    let comment_pages = get(
        reads,
        &q.repository,
        format!("issues/{}/comments?per_page=100", q.number),
    )?;
    let mut comments = rows(&comment_pages, None)?
        .iter()
        .map(parse_issue_comment)
        .collect::<SourceResult<Vec<_>>>()?;
    comments.sort_by_key(|c| c.id);
    let coverage = RevisionCoverage {
        revision: q.revision,
        ..RevisionCoverage::default()
    };
    Ok((
        VariantFacts::IssueStatus(IssueStatusFacts {
            number: q.number,
            state,
            state_reason: opt_str(&pages[0], "state_reason"),
            kind,
            labels: label_names,
            description: opt_str(&pages[0], "body"),
            updated_at: opt_str(&pages[0], "updated_at"),
            comments,
        }),
        coverage,
    ))
}

fn parse_issue_comment(value: &Value) -> SourceResult<IssueCommentSummary> {
    object(value)?;
    Ok(IssueCommentSummary {
        id: u64_field(value, "id")?,
        author: opt_str(&value["user"], "login").unwrap_or_default(),
        created_at: opt_str(value, "created_at"),
        updated_at: opt_str(value, "updated_at"),
        body: opt_str(value, "body"),
    })
}

pub(crate) fn pr_feedback(
    reads: &Reads<'_>,
    q: &PrFeedbackQuery,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let requested = get(
        reads,
        &q.repository,
        format!("pulls/{}/requested_reviewers?per_page=100", q.number),
    )?;
    let (mut requested_reviewers, mut requested_teams) = parse_reviewers(&requested)?;
    requested_reviewers.sort();
    requested_reviewers.dedup();
    requested_teams.sort();
    requested_teams.dedup();

    let review_pages = get(
        reads,
        &q.repository,
        format!("pulls/{}/reviews?per_page=100", q.number),
    )?;
    let mut reviews = rows(&review_pages, None)?
        .iter()
        .map(|row| {
            object(row)?;
            Ok(ReviewSummary {
                id: u64_field(row, "id")?,
                author: opt_str(&row["user"], "login").unwrap_or_default(),
                state: str_field(row, "state")?,
                body: opt_str(row, "body"),
                commit_id: opt_str(row, "commit_id"),
                submitted_at: opt_str(row, "submitted_at"),
            })
        })
        .collect::<SourceResult<Vec<ReviewSummary>>>()?;
    reviews.sort_by_key(|r| r.id);

    let comment_pages = get(
        reads,
        &q.repository,
        format!("pulls/{}/comments?per_page=100", q.number),
    )?;
    let mut comments = rows(&comment_pages, None)?
        .iter()
        .map(parse_review_comment)
        .collect::<SourceResult<Vec<_>>>()?;
    comments.sort_by_key(|c| c.id);

    let discussion = pr_discussion(reads, &q.repository, q.number)?;
    let unresolved_threads = super::graph::review_threads(reads, &q.repository, q.number)?;
    let coverage = RevisionCoverage {
        revision: q.revision,
        ..RevisionCoverage::default()
    };
    Ok((
        VariantFacts::PrFeedback(PrFeedbackFacts {
            requested_reviewers,
            requested_teams,
            reviews,
            discussion,
            comments,
            unresolved_threads,
        }),
        coverage,
    ))
}

fn pr_discussion(
    reads: &Reads<'_>,
    repository: &str,
    number: u64,
) -> SourceResult<Vec<IssueCommentSummary>> {
    let pages = get(reads, repository, format!("issues/{number}/comments?per_page=100"))?;
    let mut comments = rows(&pages, None)?
        .iter()
        .map(parse_issue_comment)
        .collect::<SourceResult<Vec<_>>>()?;
    comments.sort_by_key(|c| c.id);
    Ok(comments)
}

fn parse_reviewers(pages: &crate::github::Pages) -> SourceResult<(Vec<String>, Vec<String>)> {
    let mut users = Vec::new();
    let mut teams = Vec::new();
    for page in pages.iter() {
        object(page)?;
        for user in array_field(page, "users")? {
            users.push(str_field(user, "login")?);
        }
        for team in array_field(page, "teams")? {
            let name = match opt_str(team, "slug") {
                Some(slug) => slug,
                None => str_field(team, "name")?,
            };
            teams.push(name);
        }
    }
    Ok((users, teams))
}

fn parse_review_comment(value: &Value) -> SourceResult<ReviewCommentSummary> {
    object(value)?;
    Ok(ReviewCommentSummary {
        id: u64_field(value, "id")?,
        in_reply_to: value.get("in_reply_to_id").and_then(Value::as_u64),
        author: opt_str(&value["user"], "login").unwrap_or_default(),
        commit_id: opt_str(value, "commit_id"),
        path: opt_str(value, "path"),
        created_at: opt_str(value, "created_at"),
        updated_at: opt_str(value, "updated_at"),
        body: opt_str(value, "body"),
    })
}
