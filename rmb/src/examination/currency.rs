use super::facts::{BranchCurrencyFacts, VariantFacts};
use super::outcome::{InsufficientReason, RevisionCoverage};
use super::query::BranchCurrencyQuery;
use super::source::{SourceError, SourceResult, fresh_get, fresh_tip, object, read_tip, str_field, u64_field};
use crate::github::Reads;

pub(crate) fn branch_currency(
    reads: &Reads<'_>,
    q: &BranchCurrencyQuery,
) -> SourceResult<(VariantFacts, RevisionCoverage)> {
    let detail = fresh_get(reads, &q.repository, format!("pulls/{}", q.number))?;
    if detail.len() != 1 {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    }
    let pr = &detail[0];
    object(pr)?;
    let head_sha = str_field(&pr["head"], "sha")?;
    let base_ref = str_field(&pr["base"], "ref")?;
    let mergeable = pr["mergeable"].as_bool().ok_or(SourceError::Insufficient(
        InsufficientReason::MergeabilityUnknown,
    ))?;

    let before = read_tip(reads, &q.repository, &base_ref)?;
    let compare = fresh_get(
        reads,
        &q.repository,
        format!("compare/{before}...{head_sha}"),
    )?;
    if compare.len() != 1 {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    }
    let status = str_field(&compare[0], "status")?;
    let behind_by = u64_field(&compare[0], "behind_by")?;
    let includes_base = match status.as_str() {
        "ahead" | "identical" => true,
        "behind" | "diverged" => false,
        _ => return Err(SourceError::Insufficient(InsufficientReason::MalformedData)),
    };
    let after = fresh_tip(reads, &q.repository, &base_ref)?;
    if before != after {
        return Err(SourceError::Insufficient(InsufficientReason::BaseMoved {
            before,
            after,
        }));
    }
    let coverage = RevisionCoverage {
        revision: q.revision,
        head_sha: Some(head_sha.clone()),
        base_sha: Some(after.clone()),
        base_ref: Some(base_ref.clone()),
    };
    Ok((
        VariantFacts::BranchCurrency(BranchCurrencyFacts {
            base_ref,
            base_tip: after,
            head_sha,
            includes_base,
            merge_conflict: !mergeable,
            behind_by,
        }),
        coverage,
    ))
}
