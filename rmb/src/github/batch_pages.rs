//! Bounded aliased query construction, per-subject pagination and envelope error
//! isolation for GraphQL batches. Only runs network sends through the shared transport.

use super::{Access, Client, Gap, Observation, Pages, Request, cache, transport::Reply};
use serde_json::{Map, Value, json};
use std::{
    collections::{HashMap, HashSet},
    time::SystemTime,
};

const BATCH_OPERATION: &str = "RmbBatch";
pub(super) const MAX_BATCH_SUBJECTS: usize = 50;
const MAX_BATCH_NODES: u32 = 1_000;
const MAX_BATCH_BYTES: usize = 128 * 1024;
const MAX_PAGES: usize = 100;
// Reserved per-subject headroom for serialized cursor variables during sizing.
const CURSOR_HEADROOM: usize = 256;

type PageResult = Result<(Value, Option<String>), Gap>;
type SubjectOutcome = Result<Observation, Gap>;

#[derive(PartialEq, Eq, Hash)]
struct GroupKey {
    host: String,
    identity: String,
    scope: String,
    connection: String,
    fields: Vec<String>,
    page_size: u32,
}

struct SubjectProgress {
    unique: usize,
    pages: Vec<Value>,
    cursor: Option<String>,
    seen_cursors: HashSet<String>,
    reusable: bool,
}

pub(super) fn run_fetch(
    client: &Client,
    generation: u64,
    unique: &[super::BatchRequest],
    selected: &[usize],
    limit: usize,
    outcomes: &mut [Option<SubjectOutcome>],
) {
    for group in group_indices(&client.access, unique, selected) {
        for chunk in chunk_group(unique, &group, limit, MAX_BATCH_NODES, MAX_BATCH_BYTES) {
            if !generation_current(client, generation) {
                return;
            }
            run_chunk(client, generation, unique, &chunk, outcomes);
        }
    }
}

fn generation_current(client: &Client, generation: u64) -> bool {
    client.writes.lock().unwrap().generation == generation
}

fn run_chunk(
    client: &Client,
    generation: u64,
    unique: &[super::BatchRequest],
    chunk: &[usize],
    outcomes: &mut [Option<SubjectOutcome>],
) {
    let mut progress: Vec<SubjectProgress> = chunk
        .iter()
        .map(|&u| SubjectProgress {
            unique: u,
            pages: Vec::new(),
            cursor: None,
            seen_cursors: HashSet::new(),
            reusable: true,
        })
        .collect();
    let template = &unique[chunk[0]];
    let Ok(url) = client.access.endpoint.join("graphql") else {
        finish_all(&progress, outcomes, Gap::Invalid);
        return;
    };
    while !progress.is_empty() {
        if !generation_current(client, generation) {
            finish_all(&progress, outcomes, Gap::Invalidated);
            return;
        }
        if let Some(deadline) = client.retry_at() {
            finish_all(&progress, outcomes, Gap::Limited(deadline));
            return;
        }
        let (query, variables) = build_payload(template, &progress, unique);
        if !payload_fits(&query, &variables) {
            finish_all(&progress, outcomes, Gap::Invalid);
            return;
        }
        let request = Request::Graph {
            repository: String::new(),
            operation: BATCH_OPERATION.into(),
            query,
            variables,
        };
        let reply = client.transport.send_batch(&client.access, &request, &url);
        if !generation_current(client, generation) {
            finish_all(&progress, outcomes, Gap::Invalidated);
            return;
        }
        match reply {
            Err(gap) => {
                finish_all(&progress, outcomes, gap);
                return;
            }
            Ok(reply) => apply_pages(
                &reply,
                template,
                unique,
                &mut progress,
                outcomes,
                client.retry_at(),
            ),
        }
        progress.retain(|item| outcomes[item.unique].is_none());
    }
}

/// Measure the exact JSON envelope bytes serialized by `Transport::send_inner`.
/// `ureq` `send_json` uses `serde_json::to_vec_pretty` on the request object.
pub(super) fn payload_fits(query: &str, variables: &Value) -> bool {
    let envelope = json!({
        "operationName": BATCH_OPERATION,
        "query": query,
        "variables": variables,
    });
    serde_json::to_vec_pretty(&envelope).is_ok_and(|body| body.len() <= MAX_BATCH_BYTES)
}

fn finish_all(progress: &[SubjectProgress], outcomes: &mut [Option<SubjectOutcome>], gap: Gap) {
    for item in progress {
        outcomes[item.unique] = Some(Err(gap));
    }
}

fn apply_pages(
    reply: &Reply,
    template: &super::BatchRequest,
    unique: &[super::BatchRequest],
    progress: &mut [SubjectProgress],
    outcomes: &mut [Option<SubjectOutcome>],
    rate_deadline: Option<SystemTime>,
) {
    let share = cache::reusable(&reply.headers);
    let results = match reply.body.as_ref() {
        Some(body) => match envelope_pages(body, template, unique, progress, rate_deadline) {
            Ok(results) => results,
            Err(gap) => {
                finish_all(progress, outcomes, gap);
                return;
            }
        },
        None => {
            finish_all(progress, outcomes, Gap::Incomplete);
            return;
        }
    };
    for (item, result) in progress.iter_mut().zip(results) {
        item.reusable &= share;
        match result {
            Err(gap) => outcomes[item.unique] = Some(Err(gap)),
            Ok((nodes, next)) => {
                item.pages.push(nodes);
                match next {
                    Some(cursor) if item.pages.len() < MAX_PAGES => item.cursor = Some(cursor),
                    Some(_) => outcomes[item.unique] = Some(Err(Gap::Incomplete)),
                    None => {
                        let pages: Pages = std::mem::take(&mut item.pages).into();
                        outcomes[item.unique] = Some(Ok(Observation {
                            pages,
                            reusable: item.reusable,
                        }));
                    }
                }
            }
        }
    }
}

fn envelope_pages(
    body: &Value,
    template: &super::BatchRequest,
    unique: &[super::BatchRequest],
    progress: &mut [SubjectProgress],
    rate_deadline: Option<SystemTime>,
) -> Result<Vec<PageResult>, Gap> {
    let outer_gap = rate_deadline.map(Gap::Limited).unwrap_or(Gap::Incomplete);
    let failed = attributable_errors(body, progress.len(), rate_deadline).map_err(|_| outer_gap)?;
    let data = body
        .get("data")
        .and_then(Value::as_object)
        .ok_or(outer_gap)?;
    Ok(progress
        .iter_mut()
        .enumerate()
        .map(|(pos, item)| {
            if let Some(gap) = failed.get(&pos) {
                Err(*gap)
            } else {
                let u = item.unique;
                subject_page(
                    data,
                    pos,
                    unique[u].subject(),
                    template.connection(),
                    &mut item.seen_cursors,
                )
            }
        })
        .collect())
}

fn attributable_errors(
    body: &Value,
    count: usize,
    rate_deadline: Option<SystemTime>,
) -> Result<HashMap<usize, Gap>, Gap> {
    let mut failed = HashMap::new();
    let Some(errors) = body.get("errors").filter(|v| !v.is_null()) else {
        return Ok(failed);
    };
    for error in errors.as_array().ok_or(Gap::Incomplete)? {
        let path = error
            .get("path")
            .and_then(Value::as_array)
            .filter(|p| !p.is_empty())
            .ok_or(Gap::Incomplete)?;
        if error.get("message").and_then(Value::as_str).is_none() {
            return Err(Gap::Incomplete);
        }
        let alias = path[0].as_str().ok_or(Gap::Incomplete)?;
        let index: usize = alias
            .strip_prefix('s')
            .and_then(|n| n.parse().ok())
            .filter(|i| *i < count && format!("s{i}") == alias)
            .ok_or(Gap::Incomplete)?;
        failed
            .entry(index)
            .or_insert(error_gap(error, rate_deadline));
    }
    Ok(failed)
}

fn error_gap(error: &Value, rate_deadline: Option<SystemTime>) -> Gap {
    let limited = error.get("type").and_then(Value::as_str) == Some("RATE_LIMITED")
        || error
            .get("extensions")
            .and_then(|e| e.get("code"))
            .and_then(Value::as_str)
            == Some("RATE_LIMITED");
    if limited {
        rate_deadline.map(Gap::Limited).unwrap_or(Gap::Incomplete)
    } else {
        Gap::Incomplete
    }
}

fn subject_page(
    data: &Map<String, Value>,
    pos: usize,
    subject_id: &str,
    connection: &str,
    seen: &mut HashSet<String>,
) -> Result<(Value, Option<String>), Gap> {
    let node = data.get(&format!("s{pos}")).ok_or(Gap::Incomplete)?;
    if !node.is_object() || node.get("id").and_then(Value::as_str) != Some(subject_id) {
        return Err(Gap::Incomplete);
    }
    let connection = node
        .get(connection)
        .and_then(Value::as_object)
        .ok_or(Gap::Incomplete)?;
    let nodes = connection
        .get("nodes")
        .and_then(Value::as_array)
        .ok_or(Gap::Incomplete)?;
    let info = connection
        .get("pageInfo")
        .and_then(Value::as_object)
        .ok_or(Gap::Incomplete)?;
    let has_next = info
        .get("hasNextPage")
        .and_then(Value::as_bool)
        .ok_or(Gap::Incomplete)?;
    let end = info
        .get("endCursor")
        .and_then(Value::as_str)
        .filter(|c| !c.is_empty());
    if let Some(cursor) = end
        && !seen.insert(cursor.to_owned())
    {
        return Err(Gap::Incomplete);
    }
    if has_next {
        return end
            .map(|c| (Value::Array(nodes.clone()), Some(c.to_owned())))
            .ok_or(Gap::Incomplete);
    }
    Ok((Value::Array(nodes.clone()), None))
}

fn build_payload(
    template: &super::BatchRequest,
    progress: &[SubjectProgress],
    unique: &[super::BatchRequest],
) -> (String, Value) {
    let fields = template.fields().join(" ");
    let mut declarations = vec!["$first: Int!".to_owned()];
    let mut selections = Vec::with_capacity(progress.len());
    let mut variables = Map::new();
    variables.insert("first".into(), json!(template.page_size()));
    for (pos, item) in progress.iter().enumerate() {
        let subject = unique[item.unique].subject();
        declarations.push(format!("$id{pos}: ID!, $after{pos}: String"));
        selections.push(format!(
            "s{pos}: node(id: $id{pos}) {{ id ... on Issue {{ {}(first: $first, after: $after{pos}) {{ nodes {{ {fields} }} pageInfo {{ hasNextPage endCursor }} }} }} }}",
            template.connection()
        ));
        variables.insert(format!("id{pos}"), json!(subject));
        let cursor = item.cursor.clone().map_or(Value::Null, Value::String);
        variables.insert(format!("after{pos}"), cursor);
    }
    (
        format!(
            "query {BATCH_OPERATION}({}) {{ {} }}",
            declarations.join(", "),
            selections.join(" ")
        ),
        Value::Object(variables),
    )
}

fn group_indices(
    access: &Access,
    unique: &[super::BatchRequest],
    selected: &[usize],
) -> Vec<Vec<usize>> {
    let mut positions: HashMap<GroupKey, usize> = HashMap::new();
    let mut groups: Vec<Vec<usize>> = Vec::new();
    for &index in selected {
        let key = group_key(access, &unique[index]);
        let next = groups.len();
        let pos = *positions.entry(key).or_insert(next);
        if pos == next {
            groups.push(Vec::new());
        }
        groups[pos].push(index);
    }
    groups
}

fn group_key(access: &Access, request: &super::BatchRequest) -> GroupKey {
    let host = access.endpoint.host_str().unwrap_or_default().to_owned();
    GroupKey {
        host: format!(
            "{host}:{}",
            access.endpoint.port_or_known_default().unwrap_or(0)
        ),
        identity: access.identity.clone(),
        scope: access.scope.clone(),
        connection: request.connection().to_owned(),
        fields: request.fields().to_vec(),
        page_size: request.page_size(),
    }
}

pub(super) fn chunk_group(
    unique: &[super::BatchRequest],
    group: &[usize],
    limit: usize,
    max_nodes: u32,
    max_bytes: usize,
) -> Vec<Vec<usize>> {
    let mut chunks: Vec<Vec<usize>> = Vec::new();
    let mut current: Vec<usize> = Vec::new();
    let mut cost: u32 = 0;
    for &index in group {
        let added = item_size(&unique[index]) + CURSOR_HEADROOM;
        let full = !current.is_empty()
            && (current.len() >= limit
                || cost.saturating_add(unique[index].page_size()) > max_nodes
                || chunk_bytes(unique, &current) + added > max_bytes);
        if full {
            chunks.push(std::mem::take(&mut current));
            cost = 0;
        }
        cost = cost.saturating_add(unique[index].page_size());
        current.push(index);
    }
    if !current.is_empty() {
        chunks.push(current);
    }
    chunks
}

fn chunk_bytes(unique: &[super::BatchRequest], chunk: &[usize]) -> usize {
    chunk.iter().map(|&i| item_size(&unique[i])).sum::<usize>()
        + chunk.len() * CURSOR_HEADROOM
        + template_overhead(unique, chunk)
}

fn template_overhead(unique: &[super::BatchRequest], chunk: &[usize]) -> usize {
    let first = &unique[chunk[0]];
    first.connection().len() + first.fields().join(" ").len() + chunk.len() * 90 + 64
}

fn item_size(request: &super::BatchRequest) -> usize {
    request.subject().len() + request.connection().len() + request.fields().join(" ").len()
}
