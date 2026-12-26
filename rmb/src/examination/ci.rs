use super::facts::{
    CheckRunResult, CiAssessment, CiFailureDetail, CiStatusFacts, CommitStatusResult,
    VariantFacts, WorkflowRunResult,
};
use super::outcome::{InsufficientReason, RevisionCoverage};
use super::query::CiStatusQuery;
use super::source::{SourceError, SourceResult, get, object, opt_str, rows, str_field, u64_field};
use crate::github::Reads;
use std::collections::BTreeMap;

const SUCCESS_CONCLUSIONS: [&str; 3] = ["success", "neutral", "skipped"];

pub(crate) fn ci_status(
    reads: &Reads<'_>,
    q: &CiStatusQuery,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let checks = check_runs(reads, &q.repository, &q.head_sha)?;
    let statuses = commit_statuses(reads, &q.repository, &q.head_sha)?;
    let runs = workflow_runs(reads, &q.repository, &q.head_sha)?;
    check_required_workflows(&runs, &q.required_workflows)?;
    if checks.is_empty() && statuses.is_empty() && runs.is_empty() {
        return Err(SourceError::Insufficient(InsufficientReason::NoChecks));
    }
    let (assessment, failures) = summarize(&checks, &statuses, &runs)?;
    let coverage = RevisionCoverage {
        revision: q.revision,
        head_sha: Some(q.head_sha.clone()),
        base_sha: None,
        base_ref: None,
    };
    Ok((
        VariantFacts::CiStatus(CiStatusFacts {
            head_sha: q.head_sha.clone(),
            assessment,
            checks,
            statuses,
            runs,
            failures,
        }),
        coverage,
    ))
}

fn check_runs(reads: &Reads<'_>, repository: &str, sha: &str) -> SourceResult<Vec<CheckRunResult>> {
    let pages = get(
        reads,
        repository,
        format!("commits/{sha}/check-runs?filter=latest&per_page=100"),
    )?;
    rows(&pages, Some("check_runs"))?
        .iter()
        .map(|row| parse_check(row, sha))
        .collect()
}

fn parse_check(row: &serde_json::Value, sha: &str) -> SourceResult<CheckRunResult> {
    object(row)?;
    if str_field(row, "head_sha")? != sha {
        return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
    }
    let status = str_field(row, "status")?;
    let conclusion = opt_str(row, "conclusion");
    if status == "completed" && conclusion.is_none() {
        return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
    }
    Ok(CheckRunResult {
        id: u64_field(row, "id")?,
        name: str_field(row, "name")?,
        status,
        conclusion,
        summary: opt_str(&row["output"], "summary").or_else(|| opt_str(&row["output"], "title")),
        url: opt_str(row, "details_url").or_else(|| opt_str(row, "html_url")),
    })
}

fn commit_statuses(reads: &Reads<'_>, repository: &str, sha: &str) -> SourceResult<Vec<CommitStatusResult>> {
    let pages = get(reads, repository, format!("commits/{sha}/status?per_page=100"))?;
    for page in pages.iter() {
        object(page)?;
        if let Some(page_sha) = opt_str(page, "sha")
            && page_sha != sha
        {
            return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
        }
    }
    let mut latest: BTreeMap<String, CommitStatusResult> = BTreeMap::new();
    for row in rows(&pages, Some("statuses"))? {
        let context = str_field(&row, "context")?;
        let state = str_field(&row, "state")?;
        if !matches!(state.as_str(), "success" | "pending" | "failure" | "error") {
            return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
        }
        latest.insert(
            context.clone(),
            CommitStatusResult {
                context,
                state,
                description: opt_str(&row, "description"),
                url: opt_str(&row, "target_url"),
            },
        );
    }
    Ok(latest.into_values().collect())
}

fn workflow_runs(reads: &Reads<'_>, repository: &str, sha: &str) -> SourceResult<Vec<WorkflowRunResult>> {
    let pages = get(
        reads,
        repository,
        format!("actions/runs?head_sha={sha}&per_page=100"),
    )?;
    let mut latest: BTreeMap<String, WorkflowRunResult> = BTreeMap::new();
    for row in rows(&pages, Some("workflow_runs"))? {
        let run = parse_run(&row, sha)?;
        let key = run
            .workflow_id
            .map(|id| format!("id:{id}"))
            .unwrap_or_else(|| format!("name:{}", run.name));
        latest
            .entry(key)
            .and_modify(|cur| {
                if (run.run_attempt, run.id) > (cur.run_attempt, cur.id) {
                    *cur = run.clone();
                }
            })
            .or_insert(run);
    }
    Ok(latest.into_values().collect())
}

fn parse_run(row: &serde_json::Value, sha: &str) -> SourceResult<WorkflowRunResult> {
    object(row)?;
    if str_field(row, "head_sha")? != sha {
        return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
    }
    let status = str_field(row, "status")?;
    let conclusion = opt_str(row, "conclusion");
    if status == "completed" && conclusion.is_none() {
        return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
    }
    Ok(WorkflowRunResult {
        id: u64_field(row, "id")?,
        workflow_id: row.get("workflow_id").and_then(serde_json::Value::as_u64),
        name: str_field(row, "name")?,
        path: opt_str(row, "path"),
        run_attempt: row.get("run_attempt").and_then(serde_json::Value::as_u64).unwrap_or(1),
        status,
        conclusion,
        url: opt_str(row, "html_url"),
    })
}

fn matches_workflow(run: &WorkflowRunResult, required: &str) -> bool {
    if run.name == required {
        return true;
    }
    let Some(path) = &run.path else { return false };
    let file = path.split('@').next().unwrap_or(path);
    let leaf = file.rsplit('/').next().unwrap_or(file);
    let stem = leaf.strip_suffix(".yml").or_else(|| leaf.strip_suffix(".yaml")).unwrap_or(leaf);
    leaf == required || stem == required
}

fn check_required_workflows(runs: &[WorkflowRunResult], required: &[String]) -> SourceResult<()> {
    for name in required {
        let found = runs.iter().find(|run| matches_workflow(run, name));
        match found {
            Some(run) if run.status == "completed" && run.conclusion.is_some() => (),
            _ => {
                return Err(SourceError::Insufficient(InsufficientReason::MissingWorkflow {
                    name: name.clone(),
                }));
            }
        }
    }
    Ok(())
}

#[derive(Default)]
struct Tally {
    failing: bool,
    pending: bool,
    failures: Vec<CiFailureDetail>,
}

fn summarize(
    checks: &[CheckRunResult],
    statuses: &[CommitStatusResult],
    runs: &[WorkflowRunResult],
) -> SourceResult<(CiAssessment, Vec<CiFailureDetail>)> {
    let mut tally = Tally::default();
    tally_checks(&mut tally, checks);
    tally_statuses(&mut tally, statuses);
    tally_runs(&mut tally, runs);
    let assessment = if tally.failing {
        CiAssessment::Failing
    } else if tally.pending {
        CiAssessment::Pending
    } else {
        CiAssessment::Passing
    };
    Ok((assessment, tally.failures))
}

fn tally_checks(tally: &mut Tally, checks: &[CheckRunResult]) {
    for check in checks {
        if check.status != "completed" {
            tally.pending = true;
        } else if !is_success(check.conclusion.as_deref()) {
            tally.failing = true;
            tally.failures.push(CiFailureDetail {
                source: "check-run".to_owned(),
                name: check.name.clone(),
                conclusion: check.conclusion.clone().unwrap_or_default(),
                details: check.summary.clone(),
                url: check.url.clone(),
            });
        }
    }
}

fn tally_statuses(tally: &mut Tally, statuses: &[CommitStatusResult]) {
    for status in statuses {
        match status.state.as_str() {
            "success" => (),
            "pending" => tally.pending = true,
            _ => {
                tally.failing = true;
                tally.failures.push(CiFailureDetail {
                    source: "commit-status".to_owned(),
                    name: status.context.clone(),
                    conclusion: status.state.clone(),
                    details: status.description.clone(),
                    url: status.url.clone(),
                });
            }
        }
    }
}

fn tally_runs(tally: &mut Tally, runs: &[WorkflowRunResult]) {
    for run in runs {
        if run.status != "completed" {
            tally.pending = true;
        } else if !is_success(run.conclusion.as_deref()) {
            tally.failing = true;
            tally.failures.push(CiFailureDetail {
                source: "workflow-run".to_owned(),
                name: run.name.clone(),
                conclusion: run.conclusion.clone().unwrap_or_default(),
                details: None,
                url: run.url.clone(),
            });
        }
    }
}

fn is_success(conclusion: Option<&str>) -> bool {
    conclusion.is_some_and(|c| SUCCESS_CONCLUSIONS.contains(&c))
}
