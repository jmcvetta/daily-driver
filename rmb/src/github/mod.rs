//! GitHub read transport and revalidation. Only one Considerance owns a shared answer;
//! the disk cache supplies validators, never evidence on its own.
mod batch;
mod batch_pages;
#[cfg(test)]
mod batch_tests;
mod broker;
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

/// A client binds one access route to its transport and retry clock.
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
        let transport = transport::Transport::new(timeout, retry, &access.credentials);
        Self {
            access,
            cache: cache::Cache(state.join("github-cache")),
            transport,
            writes: Mutex::default(),
        }
    }

    fn repository_url(&self, repository: &str) -> Result<url::Url, Gap> {
        let valid = |name: &str| {
            !matches!(name, "" | "." | "..")
                && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
        };
        if !repository.split_once('/').is_some_and(|(owner, repo)| valid(owner) && valid(repo)) {
            return Err(Gap::Invalid);
        }
        self.access.endpoint.join(&format!("repos/{repository}/")).map_err(|_| Gap::Invalid)
    }

    /// Report whether the access route permits submitting a separately authorized update.
    pub fn can_update(&self) -> bool {
        matches!(self.access.credentials, request::Credentials::Direct { .. })
    }

    /// Submit one separately admitted update. Pending writes fence reads until established.
    pub fn update_branch(&self, repository: &str, number: u64, head: &str) -> crate::obligations::Outcome {
        use crate::obligations::Outcome;
        if !self.can_update() {
            return Outcome::Rejected;
        }
        let Ok(base) = self.repository_url(repository) else { return Outcome::Rejected };
        let Ok(url) = base.join(&format!("pulls/{number}/update-branch")) else { return Outcome::Rejected };
        self.submitting();
        let outcome = self.transport.update(&self.access, &url, head);
        if outcome == Outcome::Rejected {
            self.established();
        }
        outcome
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

    /// Report whether this access context permits reusing established answers.
    pub fn shareable_access(&self) -> bool {
        self.client.access.shareable()
    }

    fn observe(&self, request: &Request, fresh: bool) -> Result<Pages, Gap> {
        if !self.shareable_access() {
            let generation = self.client.writes.lock().unwrap().generation;
            let result = self.client.fetch(request, generation);
            if self.client.writes.lock().unwrap().generation != generation {
                return Err(Gap::Invalidated);
            }
            return result.map(|observation| observation.pages);
        }
        let (generation, flight, share) = {
            let writes = self.client.writes.lock().unwrap();
            let generation = writes.generation;
            let share = writes.pending == 0;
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
