//! Bounded aliased GraphQL batching for due subject connections. Batches stay local
//! to one Considerance, never cache GraphQL answers, and follow each subject's own
//! pagination and failure boundary through the shared transport.

use super::{Access, Gap, Pages, Reads, Request, transport::Reply};
use serde_json::{Map, Value, json};
use std::collections::{HashMap, HashSet};

const BATCH_OPERATION: &str = "RmbBatch";
const MAX_PAGE_SIZE: u32 = 100;
const MAX_FIELDS: usize = 32;
const MAX_SUBJECT_BYTES: usize = 512;
const MAX_BATCH_SUBJECTS: usize = 50;
const MAX_BATCH_NODES: u32 = 1_000;
const MAX_BATCH_BYTES: usize = 128 * 1024;
const MAX_PAGES: usize = 100;
// Reserved per-subject headroom for serialized cursor variables during sizing.
const CURSOR_HEADROOM: usize = 256;

/// One due GraphQL connection read on an Issue node ID (such as `blockedBy`).
/// Requests sharing connection, fields and page size form a compatible evidence
/// window; distinct windows, scopes or hosts are never combined into one query.
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct BatchRequest {
    subject: String,
    connection: String,
    fields: Vec<String>,
    page_size: u32,
}

impl BatchRequest {
    /// Build a subject read with a GitHub connection page size in `1..=100` and
    /// plain GraphQL field identifiers (introspection names are refused).
    pub fn new(
        subject: impl Into<String>,
        connection: impl Into<String>,
        fields: &[&str],
        page_size: u32,
    ) -> Result<Self, Gap> {
        let subject = subject.into();
        let connection = connection.into();
        if subject.is_empty()
            || subject.len() > MAX_SUBJECT_BYTES
            || subject.chars().any(char::is_control)
            || !valid_name(&connection)
            || fields.is_empty()
            || fields.len() > MAX_FIELDS
            || !(1..=MAX_PAGE_SIZE).contains(&page_size)
        {
            return Err(Gap::Invalid);
        }
        let mut unique: Vec<String> = Vec::with_capacity(fields.len());
        for field in fields {
            if !valid_name(field) {
                return Err(Gap::Invalid);
            }
            if !unique.iter().any(|seen| seen == field) {
                unique.push((*field).to_owned());
            }
        }
        Ok(Self {
            subject,
            connection,
            fields: unique,
            page_size,
        })
    }

    /// Node ID of the subject Issue.
    pub fn subject(&self) -> &str {
        &self.subject
    }

    /// Connection field read on the subject Issue.
    pub fn connection(&self) -> &str {
        &self.connection
    }

    /// Selected scalar field names for each node in the connection.
    pub fn fields(&self) -> &[String] {
        &self.fields
    }

    /// Evidence window size requested per connection page.
    pub fn page_size(&self) -> u32 {
        self.page_size
    }
}

/// Per-slot outcomes aligned with the caller's input slice, including duplicate
/// consumers. Callers inspect individual answers or ask for the full graph.
#[derive(Clone, Debug)]
pub struct BatchAnswers {
    slots: Vec<Result<Pages, Gap>>,
}

impl BatchAnswers {
    /// Result for one input position; duplicate slots share the same evidence pages.
    pub fn get(&self, slot: usize) -> Result<Pages, Gap> {
        self.slots[slot].clone()
    }

    /// All per-slot results in input order.
    pub fn slots(&self) -> &[Result<Pages, Gap>] {
        &self.slots
    }

    /// Number of input slots represented by this batch.
    pub fn len(&self) -> usize {
        self.slots.len()
    }

    /// Whether the batch carried no requested slots.
    pub fn is_empty(&self) -> bool {
        self.slots.is_empty()
    }

    /// Evidence for the whole dependent graph, known only when every slot succeeded.
    pub fn complete(&self) -> Result<Vec<Pages>, Gap> {
        self.slots.iter().cloned().collect()
    }
}

#[derive(PartialEq, Eq, Hash)]
struct GroupKey {
    host: String,
    identity: String,
    scope: String,
    connection: String,
    fields: Vec<String>,
    page_size: u32,
}

fn group_key(access: &Access, request: &BatchRequest) -> GroupKey {
    let host = access.endpoint.host_str().unwrap_or_default().to_owned();
    GroupKey {
        host: format!(
            "{host}:{}",
            access.endpoint.port_or_known_default().unwrap_or(0)
        ),
        identity: access.identity.clone(),
        scope: access.scope.clone(),
        connection: request.connection.clone(),
        fields: request.fields.clone(),
        page_size: request.page_size,
    }
}

fn valid_name(name: &str) -> bool {
    !name.starts_with("__")
        && name
            .as_bytes()
            .first()
            .is_some_and(|b| b.is_ascii_alphabetic() || *b == b'_')
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

type PageResult = Result<(Value, Option<String>), Gap>;

struct SubjectProgress {
    unique: usize,
    pages: Vec<Value>,
    cursor: Option<String>,
}

impl Reads<'_> {
    /// Collect the given reads due now without waiting for future obligations.
    /// Duplicates collapse to one subject lookup, compatible windows group into
    /// bounded aliased queries (at most `max_subjects` subjects per request), and
    /// each slot receives its own complete answer or an isolated gap. Writes are
    /// never batched here, and any write fence crossing during the call discards
    /// the pass's observations as `Gap::Invalidated`.
    pub fn read_batch(&self, max_subjects: usize, requests: &[BatchRequest]) -> BatchAnswers {
        let generation = self.generation();
        let (unique, slots) = deduplicate(requests);
        let limit = max_subjects.clamp(1, MAX_BATCH_SUBJECTS);
        let mut outcomes: Vec<Option<Result<Pages, Gap>>> = vec![None; unique.len()];
        if !unique.is_empty() {
            let groups = group_indices(&self.client.access, &unique);
            self.run_groups(generation, &unique, &groups, limit, &mut outcomes);
        }
        let fenced = !self.generation_current(generation);
        let fallback = if fenced {
            Gap::Invalidated
        } else {
            self.client
                .retry_at()
                .map(Gap::Limited)
                .unwrap_or(Gap::Incomplete)
        };
        let resolved: Vec<Result<Pages, Gap>> = outcomes
            .into_iter()
            .map(|outcome| {
                if fenced {
                    Err(Gap::Invalidated)
                } else {
                    outcome.unwrap_or(Err(fallback))
                }
            })
            .collect();
        BatchAnswers {
            slots: slots.iter().map(|&u| resolved[u].clone()).collect(),
        }
    }

    fn generation(&self) -> u64 {
        self.client.writes.lock().unwrap().generation
    }

    fn generation_current(&self, generation: u64) -> bool {
        self.generation() == generation
    }

    fn run_groups(
        &self,
        generation: u64,
        unique: &[BatchRequest],
        groups: &[Vec<usize>],
        limit: usize,
        outcomes: &mut [Option<Result<Pages, Gap>>],
    ) {
        'groups: for group in groups {
            for chunk in chunk_group(unique, group, limit, MAX_BATCH_NODES, MAX_BATCH_BYTES) {
                if !self.generation_current(generation) {
                    break 'groups;
                }
                self.run_chunk(generation, unique, &chunk, outcomes);
            }
        }
    }

    fn run_chunk(
        &self,
        generation: u64,
        unique: &[BatchRequest],
        chunk: &[usize],
        outcomes: &mut [Option<Result<Pages, Gap>>],
    ) {
        let mut progress: Vec<SubjectProgress> = chunk
            .iter()
            .map(|&u| SubjectProgress {
                unique: u,
                pages: Vec::new(),
                cursor: None,
            })
            .collect();
        let template = &unique[chunk[0]];
        let Ok(url) = self.client.access.endpoint.join("graphql") else {
            finish_all(&progress, outcomes, Gap::Invalid);
            return;
        };
        while !progress.is_empty() {
            if !self.generation_current(generation) {
                finish_all(&progress, outcomes, Gap::Invalidated);
                return;
            }
            if let Some(deadline) = self.client.retry_at() {
                finish_all(&progress, outcomes, Gap::Limited(deadline));
                return;
            }
            let (query, variables) = build_payload(template, &progress, unique);
            let request = Request::Graph {
                repository: String::new(),
                operation: BATCH_OPERATION.into(),
                query,
                variables,
            };
            let reply = self
                .client
                .transport
                .send(&self.client.access, &request, &url, None);
            if !self.generation_current(generation) {
                finish_all(&progress, outcomes, Gap::Invalidated);
                return;
            }
            match reply {
                Err(gap) => {
                    finish_all(&progress, outcomes, gap);
                    return;
                }
                Ok(reply) => apply_pages(&reply, template, unique, &mut progress, outcomes),
            }
            progress.retain(|item| outcomes[item.unique].is_none());
        }
    }
}

fn finish_all(progress: &[SubjectProgress], outcomes: &mut [Option<Result<Pages, Gap>>], gap: Gap) {
    for item in progress {
        outcomes[item.unique] = Some(Err(gap));
    }
}

fn apply_pages(
    reply: &Reply,
    template: &BatchRequest,
    unique: &[BatchRequest],
    progress: &mut [SubjectProgress],
    outcomes: &mut [Option<Result<Pages, Gap>>],
) {
    let body = reply.body.as_ref();
    let parsed = body.map(|b| envelope_pages(b, template, unique, progress));
    let results = match parsed {
        Some(Ok(results)) => results,
        Some(Err(gap)) => {
            for item in progress.iter() {
                outcomes[item.unique] = Some(Err(gap));
            }
            return;
        }
        None => {
            finish_all(progress, outcomes, Gap::Incomplete);
            return;
        }
    };
    for (item, result) in progress.iter_mut().zip(results) {
        match result {
            Err(gap) => outcomes[item.unique] = Some(Err(gap)),
            Ok((nodes, next)) => {
                item.pages.push(nodes);
                match next {
                    Some(cursor) if item.pages.len() < MAX_PAGES => item.cursor = Some(cursor),
                    Some(_) => outcomes[item.unique] = Some(Err(Gap::Incomplete)),
                    None => {
                        let pages: Pages = std::mem::take(&mut item.pages).into();
                        outcomes[item.unique] = Some(Ok(pages));
                    }
                }
            }
        }
    }
}

fn envelope_pages(
    body: &Value,
    template: &BatchRequest,
    unique: &[BatchRequest],
    progress: &[SubjectProgress],
) -> Result<Vec<PageResult>, Gap> {
    let failed = attributable_errors(body, progress.len())?;
    let data = body
        .get("data")
        .and_then(Value::as_object)
        .ok_or(Gap::Incomplete)?;
    Ok(progress
        .iter()
        .enumerate()
        .map(|(pos, item)| {
            if failed.contains(&pos) {
                Err(Gap::Incomplete)
            } else {
                subject_page(
                    data,
                    pos,
                    &unique[item.unique].subject,
                    &template.connection,
                    item.cursor.as_deref(),
                )
            }
        })
        .collect())
}

fn attributable_errors(body: &Value, count: usize) -> Result<HashSet<usize>, Gap> {
    let mut failed = HashSet::new();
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
        failed.insert(index);
    }
    Ok(failed)
}

fn subject_page(
    data: &Map<String, Value>,
    pos: usize,
    subject_id: &str,
    connection: &str,
    previous_cursor: Option<&str>,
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
    if !has_next {
        return Ok((Value::Array(nodes.clone()), None));
    }
    let cursor = info
        .get("endCursor")
        .and_then(Value::as_str)
        .filter(|c| !c.is_empty())
        .ok_or(Gap::Incomplete)?;
    if previous_cursor == Some(cursor) {
        return Err(Gap::Incomplete);
    }
    Ok((Value::Array(nodes.clone()), Some(cursor.to_owned())))
}

fn build_payload(
    template: &BatchRequest,
    progress: &[SubjectProgress],
    unique: &[BatchRequest],
) -> (String, Value) {
    let fields = template.fields.join(" ");
    let mut declarations = vec!["$first: Int!".to_owned()];
    let mut selections = Vec::with_capacity(progress.len());
    let mut variables = Map::new();
    variables.insert("first".into(), json!(template.page_size));
    for (pos, item) in progress.iter().enumerate() {
        let subject = &unique[item.unique].subject;
        declarations.push(format!("$id{pos}: ID!, $after{pos}: String"));
        selections.push(format!(
            "s{pos}: node(id: $id{pos}) {{ id ... on Issue {{ {}(first: $first, after: $after{pos}) {{ nodes {{ {fields} }} pageInfo {{ hasNextPage endCursor }} }} }} }}",
            template.connection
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

fn deduplicate(requests: &[BatchRequest]) -> (Vec<BatchRequest>, Vec<usize>) {
    let mut seen = HashMap::new();
    let mut unique = Vec::new();
    let mut slots = Vec::with_capacity(requests.len());
    for request in requests {
        let next = unique.len();
        let index = *seen.entry(request.clone()).or_insert(next);
        if index == next {
            unique.push(request.clone());
        }
        slots.push(index);
    }
    (unique, slots)
}

fn group_indices(access: &Access, unique: &[BatchRequest]) -> Vec<Vec<usize>> {
    let mut positions: HashMap<GroupKey, usize> = HashMap::new();
    let mut groups: Vec<Vec<usize>> = Vec::new();
    for (index, request) in unique.iter().enumerate() {
        let key = group_key(access, request);
        let next = groups.len();
        let pos = *positions.entry(key).or_insert(next);
        if pos == next {
            groups.push(Vec::new());
        }
        groups[pos].push(index);
    }
    groups
}

pub(super) fn chunk_group(
    unique: &[BatchRequest],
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
                || cost.saturating_add(unique[index].page_size) > max_nodes
                || chunk_bytes(unique, &current) + added > max_bytes);
        if full {
            chunks.push(std::mem::take(&mut current));
            cost = 0;
        }
        cost = cost.saturating_add(unique[index].page_size);
        current.push(index);
    }
    if !current.is_empty() {
        chunks.push(current);
    }
    chunks
}

fn chunk_bytes(unique: &[BatchRequest], chunk: &[usize]) -> usize {
    chunk.iter().map(|&i| item_size(&unique[i])).sum::<usize>()
        + chunk.len() * CURSOR_HEADROOM
        + template_overhead(unique, chunk)
}

fn template_overhead(unique: &[BatchRequest], chunk: &[usize]) -> usize {
    let first = &unique[chunk[0]];
    first.connection.len() + first.fields.join(" ").len() + chunk.len() * 90 + 64
}

fn item_size(request: &BatchRequest) -> usize {
    request.subject.len() + request.connection.len() + request.fields.join(" ").len()
}
