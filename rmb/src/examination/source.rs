use super::outcome::{InsufficientReason, ReadFailure};
use crate::github::{Gap, Pages, Projection, Reads, Request};
use serde_json::{Map, Value};
use std::collections::BTreeSet;
use std::time::{SystemTime, UNIX_EPOCH};

/// Internal classification of a failed source call before typed evidence wraps it.
#[derive(Clone, Debug)]
pub(crate) enum SourceError {
    Failed(ReadFailure),
    Insufficient(InsufficientReason),
}

pub(crate) type SourceResult<T> = Result<T, SourceError>;

impl From<Gap> for SourceError {
    fn from(gap: Gap) -> Self {
        match gap {
            Gap::Incomplete => Self::Insufficient(InsufficientReason::IncompletePage),
            Gap::Invalidated => Self::Insufficient(InsufficientReason::Invalidated),
            Gap::Transport => Self::Failed(ReadFailure::Transport),
            Gap::Limited(at) => Self::Failed(ReadFailure::RateLimited {
                retry_at_ms: epoch_ms(at),
            }),
            Gap::Denied | Gap::Http(401 | 403) => Self::Failed(ReadFailure::Denied),
            Gap::Timeout | Gap::Http(408) => Self::Failed(ReadFailure::Timeout),
            Gap::Http(status) => Self::Failed(ReadFailure::Http { status }),
            Gap::Invalid => Self::Failed(ReadFailure::Unavailable),
        }
    }
}

fn epoch_ms(at: SystemTime) -> Option<u64> {
    at.duration_since(UNIX_EPOCH)
        .ok()
        .map(|d| u64::try_from(d.as_millis()).unwrap_or(u64::MAX))
}

fn rest_request(repository: &str, route: String) -> Request {
    Request::Get {
        repository: repository.to_owned(),
        route,
        version: "2022-11-28".to_owned(),
        accept: "application/vnd.github+json".to_owned(),
        projection: Projection::Json,
    }
}

pub(crate) fn get(reads: &Reads<'_>, repository: &str, route: String) -> SourceResult<Pages> {
    reads.read(&rest_request(repository, route)).map_err(Into::into)
}

pub(crate) fn fresh_get(reads: &Reads<'_>, repository: &str, route: String) -> SourceResult<Pages> {
    reads.fresh(&rest_request(repository, route)).map_err(Into::into)
}

fn tip_request(repository: &str, branch: &str) -> Request {
    Request::Get {
        repository: repository.to_owned(),
        route: format!("branches/{}", segment(branch)),
        version: "2022-11-28".to_owned(),
        accept: "application/vnd.github+json".to_owned(),
        projection: Projection::Tip,
    }
}

pub(crate) fn read_tip(reads: &Reads<'_>, repository: &str, branch: &str) -> SourceResult<String> {
    tip_from_pages(reads.read(&tip_request(repository, branch))?)
}

pub(crate) fn fresh_tip(reads: &Reads<'_>, repository: &str, branch: &str) -> SourceResult<String> {
    tip_from_pages(reads.fresh(&tip_request(repository, branch))?)
}

fn tip_from_pages(pages: Pages) -> SourceResult<String> {
    if pages.len() != 1 {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    }
    pages[0]
        .as_str()
        .map(str::to_owned)
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))
}

/// Collects complete paginated items, verifying `total_count` when the endpoint reports it.
pub(crate) fn rows(pages: &Pages, field: Option<&str>) -> SourceResult<Vec<Value>> {
    let mut out = Vec::new();
    let mut expected: Option<u64> = None;
    for page in pages.iter() {
        let items = match field {
            None => page.as_array(),
            Some(key) => page.get(key).and_then(Value::as_array),
        }
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))?;
        out.extend(items.iter().cloned());
        if field.is_some()
            && let Some(total) = page.get("total_count").and_then(Value::as_u64)
            && expected.replace(total).is_some_and(|prev| prev != total)
        {
            return Err(SourceError::Insufficient(InsufficientReason::MalformedData));
        }
    }
    if expected.is_some_and(|total| total != out.len() as u64) {
        return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
    }
    Ok(out)
}

pub(crate) fn object(value: &Value) -> SourceResult<&Map<String, Value>> {
    value
        .as_object()
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))
}

pub(crate) fn array_field<'a>(value: &'a Value, key: &str) -> SourceResult<&'a Vec<Value>> {
    value
        .get(key)
        .and_then(Value::as_array)
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))
}

pub(crate) fn str_field(value: &Value, key: &str) -> SourceResult<String> {
    opt_str(value, key)
        .filter(|s| !s.is_empty())
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))
}

pub(crate) fn opt_str(value: &Value, key: &str) -> Option<String> {
    value.get(key).and_then(Value::as_str).map(str::to_owned)
}

pub(crate) fn u64_field(value: &Value, key: &str) -> SourceResult<u64> {
    value
        .get(key)
        .and_then(Value::as_u64)
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))
}

pub(crate) fn labels(value: &Value) -> SourceResult<Vec<String>> {
    array_field(value, "labels")?
        .iter()
        .map(|label| {
            label
                .as_str()
                .map(str::to_owned)
                .or_else(|| opt_str(label, "name"))
                .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))
        })
        .collect()
}

pub(crate) fn segment(value: &str) -> String {
    let mut out = String::new();
    for byte in value.bytes() {
        if byte.is_ascii_alphanumeric() || b"-_.".contains(&byte) {
            out.push(char::from(byte));
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

pub(crate) fn owner_name(repository: &str) -> (&str, &str) {
    repository.split_once('/').unwrap_or(("", ""))
}

/// Paginates a GraphQL connection in Rust and fails closed on missing pages or null parents.
pub(crate) fn graphql_connection(
    reads: &Reads<'_>,
    repository: &str,
    operation: &str,
    query: &str,
    base_vars: &Value,
    path: &[&str],
) -> SourceResult<Vec<Value>> {
    let mut nodes = Vec::new();
    let mut cursor: Option<String> = None;
    let mut seen = BTreeSet::new();
    for _ in 0..100 {
        let mut vars = object(base_vars)?.clone();
        vars.insert(
            "after".to_owned(),
            cursor.clone().map(Value::String).unwrap_or(Value::Null),
        );
        let request = Request::Graph {
            repository: repository.to_owned(),
            operation: operation.to_owned(),
            query: query.to_owned(),
            variables: Value::Object(vars),
        };
        let pages = reads.read(&request).map_err(SourceError::from)?;
        if pages.len() != 1 {
            return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
        }
        let connection = connection_at(&pages[0], path)?;
        nodes.extend(array_field(connection, "nodes")?.iter().cloned());
        let info = page_info(connection)?;
        if !info.0 {
            return Ok(nodes);
        }
        let next = info.1.ok_or(SourceError::Insufficient(InsufficientReason::IncompletePage))?;
        if !seen.insert(next.clone()) {
            return Err(SourceError::Insufficient(InsufficientReason::IncompletePage));
        }
        cursor = Some(next);
    }
    Err(SourceError::Insufficient(InsufficientReason::IncompletePage))
}

fn connection_at<'a>(data: &'a Value, path: &[&str]) -> SourceResult<&'a Value> {
    let mut current = data;
    for key in path {
        current = current
            .get(*key)
            .filter(|v| !v.is_null())
            .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))?;
    }
    object(current)?;
    Ok(current)
}

fn page_info(connection: &Value) -> SourceResult<(bool, Option<String>)> {
    let info = connection
        .get("pageInfo")
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))?;
    let more = info
        .get("hasNextPage")
        .and_then(Value::as_bool)
        .ok_or(SourceError::Insufficient(InsufficientReason::MalformedData))?;
    Ok((more, opt_str(info, "endCursor").filter(|s| !s.is_empty())))
}
