//! GitHub read transport and revalidation. Only one Considerance owns a shared answer;
//! the disk cache supplies validators, never evidence on its own.
mod batch;
mod batch_pages;
#[cfg(test)]
mod batch_tests;
mod cache;
mod pages;
mod request;
mod retry;
#[cfg(test)]
mod tests;
mod transport;

pub use batch::{BatchAnswers, BatchRequest};
pub use request::{Access, Gap, Projection, Request};
use serde_json::Value;
use std::{
    collections::HashMap,
    path::Path,
    sync::{Arc, Mutex, OnceLock},
    time::{Duration, SystemTime},
};

/// A client binds one verified authorization context to its transport and retry clock.
pub struct Client {
    access: Access,
    cache: cache::Cache,
    transport: transport::Transport,
    writes: Mutex<Writes>,
}

#[derive(Default)]
struct Writes {
    generation: u64,
    pending: usize,
}

impl Client {
    /// Keep the disposable cache in its own private child of the state directory.
    pub fn new(access: Access, state: &Path, timeout: Duration) -> Self {
        let retry = retry::Limit::new(state, &access);
        Self {
            access,
            cache: cache::Cache(state.join("github-cache")),
            transport: transport::Transport::new(timeout, retry),
            writes: Mutex::default(),
        }
    }

    /// Start an independent set of in-flight and completed reads.
    pub fn considerance(&self) -> Reads<'_> {
        Reads {
            client: self,
            flights: Mutex::default(),
            batch_flights: Mutex::default(),
        }
    }

    /// Fence all potentially dependent questions before submission or on resuming a pending write.
    pub fn submitting(&self) {
        let mut writes = self.writes.lock().unwrap();
        writes.generation += 1;
        writes.pending += 1;
    }

    /// Fence pending observations once one submitted outcome is known, not merely accepted.
    pub fn established(&self) {
        let mut writes = self.writes.lock().unwrap();
        writes.generation += 1;
        writes.pending = writes
            .pending
            .checked_sub(1)
            .expect("no pending submission");
    }

    /// Expose a rate deadline even when the last successful response exhausted the quota.
    pub fn retry_at(&self) -> Option<SystemTime> {
        self.transport.deadline()
    }
}

/// Shared evidence in page order. A GraphQL response is a single envelope's data object.
pub type Pages = Arc<[Value]>;

#[derive(Clone)]
struct Observation {
    pages: Pages,
    reusable: bool,
}

type Flight = Arc<OnceLock<Result<Observation, Gap>>>;

/// Drop this handle at the end of the Considerance to release its request inventory.
pub struct Reads<'a> {
    client: &'a Client,
    flights: Mutex<HashMap<Request, (u64, Flight)>>,
    batch_flights: Mutex<batch::BatchFlights>,
}

impl Reads<'_> {
    /// Checks the web identity against this client's GitHub API host.
    pub fn serves(&self, host: &str) -> bool {
        let endpoint = &self.client.access.endpoint;
        let api = &endpoint[url::Position::BeforeHost..url::Position::AfterPort];
        api == host || (api == "api.github.com" && host == "github.com")
    }

    /// Share the exact question unless access is uncertain or verification is pending.
    pub fn read(&self, request: &Request) -> Result<Pages, Gap> {
        self.observe(request, false)
    }

    /// Start a new observation after an intervening operation, even if a read is in flight.
    pub fn fresh(&self, request: &Request) -> Result<Pages, Gap> {
        self.observe(request, true)
    }

    fn observe(&self, request: &Request, fresh: bool) -> Result<Pages, Gap> {
        let (generation, flight, share) = {
            let writes = self.client.writes.lock().unwrap();
            let generation = writes.generation;
            let share = self.client.access.shareable() && writes.pending == 0;
            let mut flights = self.flights.lock().unwrap();
            let flight = if !share {
                Flight::default()
            } else if !fresh
                && let Some((epoch, flight)) = flights.get(request)
                && *epoch == generation
                // Publication can precede the original caller's cleanup. Only
                // join unfinished work or a completed, reusable observation.
                && flight.get().is_none_or(|result| result.as_ref().is_ok_and(|o| o.reusable))
            {
                Arc::clone(flight)
            } else {
                let flight = Flight::default();
                flights.insert(request.clone(), (generation, Arc::clone(&flight)));
                flight
            };
            (generation, flight, share)
        };
        let result = flight.get_or_init(|| self.client.fetch(request, generation));
        let writes = self.client.writes.lock().unwrap();
        if writes.generation != generation {
            return Err(Gap::Invalidated);
        }
        if share
            && !result
                .as_ref()
                .is_ok_and(|observation| observation.reusable)
        {
            let mut flights = self.flights.lock().unwrap();
            if flights
                .get(request)
                .is_some_and(|(_, current)| Arc::ptr_eq(current, &flight))
            {
                flights.remove(request);
            }
        }
        result
            .as_ref()
            .map(|observation| Arc::clone(&observation.pages))
            .map_err(|gap| *gap)
    }
}
