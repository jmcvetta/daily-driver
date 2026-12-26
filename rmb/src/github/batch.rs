//! Bounded aliased GraphQL batching for due subject connections. Batches stay local
//! to one Considerance, share in-flight and reusable answers per subject, and follow
//! each subject's own pagination and failure boundary through the shared transport.

use super::{Gap, Observation, Pages, Reads};
use std::{
    collections::HashMap,
    sync::{Arc, Condvar, Mutex},
    time::{Duration, Instant},
};

const MAX_NAME_BYTES: usize = 128;
const MAX_PAGE_SIZE: u32 = 100;
const MAX_FIELDS: usize = 32;
const MAX_SUBJECT_BYTES: usize = 512;
const FLIGHT_WAIT: Duration = Duration::from_secs(30);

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
    /// plain GraphQL field identifiers of at most 128 bytes each (introspection
    /// names are refused).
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

fn valid_name(name: &str) -> bool {
    name.len() <= MAX_NAME_BYTES
        && !name.starts_with("__")
        && name
            .as_bytes()
            .first()
            .is_some_and(|b| b.is_ascii_alphabetic() || *b == b'_')
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

/// Multi-consumer completion cell so a batch owner never blocks on its joiners.
#[derive(Default)]
pub(super) struct BatchFlight {
    slot: Mutex<Option<Result<Observation, Gap>>>,
    ready: Condvar,
}

impl BatchFlight {
    pub(super) fn publish(&self, result: Result<Observation, Gap>) {
        let mut slot = self.slot.lock().unwrap();
        if slot.is_none() {
            *slot = Some(result);
            self.ready.notify_all();
        }
    }

    /// True only when a completed observation is non-reusable or an error.
    pub(super) fn completed_non_reusable(&self) -> bool {
        self.slot
            .lock()
            .unwrap()
            .as_ref()
            .is_some_and(|result| !result.as_ref().is_ok_and(|o| o.reusable))
    }

    fn reusable_or_pending(&self) -> bool {
        self.slot
            .lock()
            .unwrap()
            .as_ref()
            .is_none_or(|result| result.as_ref().is_ok_and(|o| o.reusable))
    }

    fn get(&self) -> Result<Observation, Gap> {
        self.get_within(FLIGHT_WAIT)
    }

    pub(super) fn get_within(&self, wait: Duration) -> Result<Observation, Gap> {
        let deadline = Instant::now() + wait;
        let mut slot = self.slot.lock().unwrap();
        while slot.is_none() {
            let Some(remaining) = deadline.checked_duration_since(Instant::now()) else {
                return Err(Gap::Transport);
            };
            let (next, timeout) = self.ready.wait_timeout(slot, remaining).unwrap();
            slot = next;
            if timeout.timed_out() && slot.is_none() {
                return Err(Gap::Transport);
            }
        }
        slot.clone().unwrap_or(Err(Gap::Transport))
    }
}

pub(super) type SharedBatchFlight = Arc<BatchFlight>;

pub(super) type BatchFlights = HashMap<BatchRequest, (u64, SharedBatchFlight)>;

struct PlannedFlight {
    flight: SharedBatchFlight,
    fetch: bool,
}

impl Reads<'_> {
    /// Collect the given reads due now without waiting for future obligations.
    /// Duplicates and equivalent calls in one Considerance share in-flight work and
    /// reusable answers under the write generation; incompatible windows group into
    /// bounded aliased queries (at most `max_subjects` subjects per request). Each
    /// slot gets its complete answer or an isolated gap, and a write fence crossing
    /// discards the pass's observations as `Gap::Invalidated`.
    pub fn read_batch(&self, max_subjects: usize, requests: &[BatchRequest]) -> BatchAnswers {
        self.batch_answers(max_subjects, requests, false)
    }

    /// Collect fresh subject observations after an intervening operation: never join
    /// or reuse earlier flights, and make later non-fresh reads share these answers.
    pub fn fresh_batch(&self, max_subjects: usize, requests: &[BatchRequest]) -> BatchAnswers {
        self.batch_answers(max_subjects, requests, true)
    }

    fn batch_answers(
        &self,
        max_subjects: usize,
        requests: &[BatchRequest],
        fresh: bool,
    ) -> BatchAnswers {
        let (unique, slots) = deduplicate(requests);
        if unique.is_empty() {
            return BatchAnswers { slots: Vec::new() };
        }
        let limit = max_subjects.clamp(1, super::batch_pages::MAX_BATCH_SUBJECTS);
        let (generation, planned) = self.plan_batch_flights(&unique, fresh);
        let to_fetch: Vec<usize> = planned
            .iter()
            .enumerate()
            .filter(|(_, p)| p.fetch)
            .map(|(i, _)| i)
            .collect();
        let mut outcomes: Vec<Option<Result<Observation, Gap>>> = vec![None; unique.len()];
        if !to_fetch.is_empty() {
            super::batch_pages::run_fetch(
                self.client,
                generation,
                &unique,
                &to_fetch,
                limit,
                &mut outcomes,
            );
        }
        for (u, p) in planned.iter().enumerate() {
            if p.fetch {
                let fallback = self.unfinished_gap(generation);
                p.flight
                    .publish(outcomes[u].take().unwrap_or(Err(fallback)));
            }
        }
        let shared: Vec<Result<Observation, Gap>> =
            planned.iter().map(|p| p.flight.get()).collect();
        self.finish_batch_flights(generation, &unique, &planned, &shared, &slots)
    }

    fn plan_batch_flights(
        &self,
        unique: &[BatchRequest],
        fresh: bool,
    ) -> (u64, Vec<PlannedFlight>) {
        let writes = self.client.writes.lock().unwrap();
        let generation = writes.generation;
        let share = self.client.access.shareable() && writes.pending == 0;
        let mut flights = self.batch_flights.lock().unwrap();
        let mut planned = Vec::with_capacity(unique.len());
        for request in unique {
            if share
                && !fresh
                && let Some((epoch, flight)) = flights.get(request)
                && *epoch == generation
                && flight.reusable_or_pending()
            {
                planned.push(PlannedFlight {
                    flight: Arc::clone(flight),
                    fetch: false,
                });
            } else {
                let flight: SharedBatchFlight = Arc::new(BatchFlight::default());
                if share {
                    flights.insert(request.clone(), (generation, Arc::clone(&flight)));
                }
                planned.push(PlannedFlight {
                    flight,
                    fetch: true,
                });
            }
        }
        (generation, planned)
    }

    fn finish_batch_flights(
        &self,
        generation: u64,
        unique: &[BatchRequest],
        planned: &[PlannedFlight],
        shared: &[Result<Observation, Gap>],
        slots: &[usize],
    ) -> BatchAnswers {
        let writes = self.client.writes.lock().unwrap();
        let fenced = writes.generation != generation;
        if !fenced {
            for (u, request) in unique.iter().enumerate() {
                self.evict_non_reusable_flight(request, &planned[u].flight);
            }
        }
        let resolved: Vec<Result<Pages, Gap>> = shared
            .iter()
            .map(|result| {
                if fenced {
                    Err(Gap::Invalidated)
                } else {
                    result
                        .as_ref()
                        .map(|o| Arc::clone(&o.pages))
                        .map_err(|gap| *gap)
                }
            })
            .collect();
        BatchAnswers {
            slots: slots.iter().map(|&u| resolved[u].clone()).collect(),
        }
    }

    /// Evict a batch map entry only if it is still this flight and the flight cell
    /// itself completed with an error or non-reusable observation. A local waiter
    /// timeout on a still-pending cell never evicts the shared read.
    pub(super) fn evict_non_reusable_flight(
        &self,
        request: &BatchRequest,
        flight: &SharedBatchFlight,
    ) {
        let mut flights = self.batch_flights.lock().unwrap();
        let ours = flights
            .get(request)
            .is_some_and(|(_, current)| Arc::ptr_eq(current, flight));
        if ours && flight.completed_non_reusable() {
            flights.remove(request);
        }
    }

    fn unfinished_gap(&self, generation: u64) -> Gap {
        if !self.generation_current(generation) {
            Gap::Invalidated
        } else {
            self.client
                .retry_at()
                .map(Gap::Limited)
                .unwrap_or(Gap::Incomplete)
        }
    }

    fn generation_current(&self, generation: u64) -> bool {
        self.client.writes.lock().unwrap().generation == generation
    }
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
