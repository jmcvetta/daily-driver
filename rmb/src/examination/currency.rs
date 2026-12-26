use super::facts::{BranchCurrencyFacts, VariantFacts};
use super::outcome::{InsufficientReason, RevisionCoverage};
use super::query::BranchCurrencyQuery;
use super::source::{
    SourceError, SourceResult, fresh_get, fresh_tip, object, read_tip, str_field, u64_field,
};
use crate::github::Reads;

fn comparison(reads: &Reads<'_>, repository: &str, base: &str, head: &str) -> SourceResult<(bool, u64)> {
    let pages = fresh_get(reads, repository, format!("compare/{base}...{head}"))?;
    let [compare] = pages.as_ref() else {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    };
    let behind = u64_field(compare, "behind_by")?;
    match (str_field(compare, "status")?.as_str(), behind) {
        ("ahead" | "identical", 0) => Ok((true, 0)),
        ("behind" | "diverged", 1..) => Ok((false, behind)),
        _ => Err(SourceError::Insufficient(InsufficientReason::MalformedData)),
    }
}

/// Check ancestry at the specified commits without joining an earlier comparison.
pub fn incorporates(reads: &Reads<'_>, repository: &str, base: &str, head: &str)
    -> Result<bool, crate::obligations::Failure> {
    comparison(reads, repository, base, head)
        .map(|pair| pair.0).map_err(super::github_facts::source_failure)
}

pub(crate) fn branch_currency(
    reads: &Reads<'_>,
    q: &BranchCurrencyQuery,
) -> Result<(VariantFacts, RevisionCoverage), (SourceError, RevisionCoverage)> {
    let mut coverage = RevisionCoverage {
        revision: q.revision,
        ..RevisionCoverage::default()
    };
    let result = inner(reads, q, &mut coverage, None);
    result.map_err(|err| (err, coverage))
}

/// Bracket a prospective write with fresh observations bound to the original PR.
pub fn update_currency(reads: &Reads<'_>, q: &BranchCurrencyQuery, pr: &super::PullRequestStatus)
    -> Result<BranchCurrencyFacts, crate::obligations::Failure> {
    let mut coverage = RevisionCoverage::default();
    let (VariantFacts::BranchCurrency(facts), _) =
        inner(reads, q, &mut coverage, Some(pr)).map_err(super::github_facts::source_failure)?
        else { return Err(crate::obligations::Failure::Incomplete) };
    Ok(facts)
}

fn inner(
    reads: &Reads<'_>,
    q: &BranchCurrencyQuery,
    coverage: &mut RevisionCoverage,
    expected: Option<&super::PullRequestStatus>,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let detail = fresh_get(reads, &q.repository, format!("pulls/{}", q.number))?;
    if detail.len() != 1 {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    }
    let pr = &detail[0];
    object(pr)?;
    let head_sha = str_field(&pr["head"], "sha")?;
    let base_ref = str_field(&pr["base"], "ref")?;
    coverage.head_sha = Some(head_sha.clone());
    coverage.base_ref = Some(base_ref.clone());
    let mergeable = pr["mergeable"].as_bool().ok_or(SourceError::Insufficient(
        InsufficientReason::MergeabilityUnknown,
    ))?;

    let before = if let Some(expected) = expected {
        if super::github_facts::parse_pr(pr)? != *expected {
            return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
        }
        fresh_tip(reads, &q.repository, &base_ref)?
    } else {
        read_tip(reads, &q.repository, &base_ref)?
    };
    coverage.base_sha = Some(before.clone());
    let (includes_base, behind_by) = comparison(reads, &q.repository, &before, &head_sha)?;
    let after = fresh_tip(reads, &q.repository, &base_ref)?;
    if before != after {
        return Err(SourceError::Insufficient(InsufficientReason::BaseMoved {
            before,
            after,
        }));
    }
    coverage.base_sha = Some(after.clone());
    Ok((
        VariantFacts::BranchCurrency(BranchCurrencyFacts {
            base_ref,
            base_tip: after,
            head_sha,
            includes_base,
            merge_conflict: !mergeable,
            behind_by,
        }),
        coverage.clone(),
    ))
}
