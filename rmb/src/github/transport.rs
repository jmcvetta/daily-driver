use super::{Access, Gap, Request};
use serde_json::{Value, json};
use std::{
    sync::Mutex,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use ureq::{Agent, http::HeaderMap};
use url::Url;

pub(super) struct Transport {
    agent: Agent,
    retry: Mutex<Option<SystemTime>>,
    shared: super::retry::Limit,
}

pub(super) struct Reply {
    pub headers: HeaderMap,
    // Only a 304 has no body.
    pub body: Option<Value>,
}

impl Transport {
    pub fn new(timeout: Duration, shared: super::retry::Limit) -> Self {
        let config = Agent::config_builder()
            .timeout_global(Some(timeout))
            .max_redirects(0)
            .http_status_as_error(false)
            .proxy(None)
            .user_agent("daily-driver-rmb")
            .build();
        Self {
            agent: Agent::new_with_config(config),
            retry: Mutex::default(),
            shared,
        }
    }

    pub fn deadline(&self) -> Option<SystemTime> {
        self.retry
            .lock()
            .unwrap()
            .filter(|t| *t > SystemTime::now())
    }

    fn defer(&self, until: SystemTime) -> Result<(), Gap> {
        self.remember(until);
        self.shared.save(until)
    }

    fn remember(&self, until: SystemTime) {
        let mut retry = self.retry.lock().unwrap();
        *retry = (*retry).max(Some(until));
    }

    pub fn send(
        &self,
        access: &Access,
        request: &Request,
        url: &Url,
        validator: Option<&str>,
    ) -> Result<Reply, Gap> {
        self.send_inner(access, request, url, validator, false)
    }

    /// Send a GraphQL batch query, leaving per-alias GraphQL errors in the envelope
    /// while still recording any rate-limit deadline on the transport.
    pub fn send_batch(&self, access: &Access, request: &Request, url: &Url) -> Result<Reply, Gap> {
        self.send_inner(access, request, url, None, true)
    }

    fn send_inner(
        &self,
        access: &Access,
        request: &Request,
        url: &Url,
        validator: Option<&str>,
        batch: bool,
    ) -> Result<Reply, Gap> {
        if let Some(until) = self.shared.load()? {
            self.remember(until);
        }
        if let Some(deadline) = self.deadline() {
            return Err(Gap::Limited(deadline));
        }
        let auth = format!("Bearer {}", access.token);
        let response = match request {
            Request::Get {
                version, accept, ..
            } => {
                let mut get = self
                    .agent
                    .get(url.as_str())
                    .header("authorization", auth)
                    .header("accept", accept)
                    .header("x-github-api-version", version)
                    .header("cache-control", "no-cache");
                if let Some(tag) = validator {
                    get = get.header("if-none-match", tag);
                }
                get.call()
            }
            Request::Graph {
                operation,
                query,
                variables,
                ..
            } => self
                .agent
                .post(url.as_str())
                .header("authorization", auth)
                .header("accept", "application/json")
                .send_json(
                    json!({"operationName":operation, "query":query, "variables":variables}),
                ),
        }
        .map_err(|_| Gap::Transport)?;
        let (parts, mut body) = response.into_parts();
        let status = parts.status.as_u16();
        let headers = parts.headers;
        let header = |name: &str| headers.get(name).and_then(|v| v.to_str().ok());
        let now = SystemTime::now();
        let fallback = now + Duration::from_secs(60);
        if let Some(value) = header("retry-after") {
            self.defer(
                value
                    .parse()
                    .ok()
                    .and_then(|s| now.checked_add(Duration::from_secs(s)))
                    .or_else(|| httpdate::parse_http_date(value).ok())
                    .unwrap_or(fallback),
            )?;
        }
        if header("x-ratelimit-remaining") == Some("0") {
            self.defer(
                header("x-ratelimit-reset")
                    .and_then(|s| s.parse().ok())
                    .and_then(|s| UNIX_EPOCH.checked_add(Duration::from_secs(s)))
                    .unwrap_or(fallback),
            )?;
        }
        if matches!(status, 403 | 429) && self.deadline().is_none() {
            self.defer(fallback)?;
        }
        let body = match status {
            304 => None,
            200 => Some(
                body.with_config()
                    .limit(8 * 1024 * 1024)
                    .read_json::<Value>()
                    .map_err(|_| Gap::Incomplete)?,
            ),
            _ => return Err(self.deadline().map_or(Gap::Http(status), Gap::Limited)),
        };
        if matches!(request, Request::Graph { .. }) && rate_limited_body(&body) {
            let until = self.deadline().unwrap_or(fallback);
            self.defer(until)?;
            if batch {
                return Ok(Reply { headers, body });
            }
            return Err(Gap::Limited(until));
        }
        Ok(Reply { headers, body })
    }
}

fn rate_limited_body(body: &Option<Value>) -> bool {
    body.as_ref()
        .and_then(|v| v["errors"].as_array())
        .is_some_and(|errors| {
            errors
                .iter()
                .any(|e| e["type"] == "RATE_LIMITED" || e["extensions"]["code"] == "RATE_LIMITED")
        })
}
