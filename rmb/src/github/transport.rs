use super::{Access, Gap, Request, broker::{self, Broker}, request::Credentials};
use serde_json::{Value, json};
use std::{
    sync::Mutex,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use ureq::{Agent, http::HeaderMap};
use url::Url;

pub(super) struct Transport {
    backend: Backend,
    retry: Mutex<Option<SystemTime>>,
    shared: super::retry::Limit,
}

enum Backend {
    Direct(Agent),
    Delegated(Broker),
}

pub(super) struct Reply {
    pub headers: HeaderMap,
    // Only a 304 has no body.
    pub body: Option<Value>,
}

impl Transport {
    pub fn new(timeout: Duration, shared: super::retry::Limit, credentials: &Credentials) -> Self {
        let backend = match credentials {
            Credentials::Direct { .. } => {
                let config = Agent::config_builder()
                    .timeout_global(Some(timeout))
                    .max_redirects(0)
                    .http_status_as_error(false)
                    .proxy(None)
                    .user_agent("daily-driver-rmb")
                    .build();
                Backend::Direct(Agent::new_with_config(config))
            }
            Credentials::Delegated => Backend::Delegated(Broker::new(timeout)),
        };
        Self { backend, retry: Mutex::default(), shared }
    }

    #[cfg(test)]
    pub fn set_fixture(&mut self, directory: &std::path::Path) {
        let Backend::Delegated(broker) = &mut self.backend else { panic!("not a delegated client") };
        broker.set_fixture(directory);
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

    fn check_limit(&self) -> Result<(), Gap> {
        if let Some(until) = self.shared.load()? {
            self.remember(until);
        }
        if let Some(deadline) = self.deadline() {
            return Err(Gap::Limited(deadline));
        }
        Ok(())
    }

    pub(super) fn update(&self, access: &Access, url: &Url, head: &str) -> crate::obligations::Outcome {
        use crate::obligations::Outcome;
        let (Backend::Direct(agent), Credentials::Direct { token, .. }) = (&self.backend, &access.credentials)
            else { return Outcome::Rejected };
        if self.check_limit().is_err() {
            return Outcome::Rejected;
        }
        let Ok(response) = agent.put(url.as_str())
            .header("authorization", format!("Bearer {token}"))
            .header("accept", "application/vnd.github+json")
            .header("x-github-api-version", "2022-11-28")
            .send_json(json!({"expected_head_sha":head})) else {
                return Outcome::Unknown;
            };
        let status = response.status().as_u16();
        // Header accounting cannot turn an accepted write into a non-effect.
        let _ = self.limits(status, response.headers(), true);
        match status {
            202 => Outcome::Pending,
            400 | 401 | 403 | 404 | 405 | 409 | 422 | 429 => Outcome::Rejected,
            _ => Outcome::Unknown,
        }
    }

    fn send_inner(
        &self,
        access: &Access,
        request: &Request,
        url: &Url,
        validator: Option<&str>,
        batch: bool,
    ) -> Result<Reply, Gap> {
        self.check_limit()?;
        let reply = match (&self.backend, &access.credentials) {
            (Backend::Direct(agent), Credentials::Direct { token, .. }) => {
                self.direct(agent, token, request, url, validator)?
            }
            (Backend::Delegated(broker), Credentials::Delegated) if validator.is_none() => {
                self.delegated(broker, request, url)?
            }
            _ => return Err(Gap::Invalid),
        };
        if matches!(request, Request::Graph { .. }) && rate_limited_body(&reply.body) {
            let until = self.deadline().unwrap_or_else(|| SystemTime::now() + Duration::from_secs(60));
            self.defer(until)?;
            if !batch {
                return Err(Gap::Limited(until));
            }
        }
        Ok(reply)
    }

    fn direct(&self, agent: &Agent, token: &str, request: &Request, url: &Url, validator: Option<&str>) -> Result<Reply, Gap> {
        let auth = format!("Bearer {token}");
        let response = match request {
            Request::Get {
                version, accept, ..
            } => {
                let mut get = agent.get(url.as_str())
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
            } => agent.post(url.as_str())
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
        self.limits(status, &headers, true)?;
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
        Ok(Reply { headers, body })
    }

    fn delegated(&self, broker: &Broker, request: &Request, url: &Url) -> Result<Reply, Gap> {
        let output = broker.capture(request, url)?;
        let frame = broker::parse(&output.bytes);
        // gh prints headers before the body and exits nonzero on HTTP errors.
        // Account for any complete headers even if the process or body failed.
        if let Ok(frame) = &frame {
            self.limits(frame.status, &frame.headers, false)?;
        }
        let exit = output.status?;
        let frame = match frame {
            Ok(frame) => frame,
            Err(_) if exit.code() == Some(4) => return Err(Gap::Http(401)),
            Err(_) if output.bytes.is_empty() && !exit.success() => return Err(Gap::Transport),
            Err(gap) => return Err(gap),
        };
        if frame.status == 304 {
            return Err(Gap::Incomplete);
        }
        if frame.status != 200 {
            return Err(self.deadline().map_or(Gap::Http(frame.status), Gap::Limited));
        }
        if !output.input_complete {
            return Err(Gap::Incomplete);
        }
        let body = frame.json()?;
        // gh exits 1 for an otherwise complete GraphQL envelope containing
        // errors. Give only those envelopes to the existing alias validator.
        let graphql_errors = matches!(request, Request::Graph { .. })
            && body["errors"].as_array().is_some_and(|errors| !errors.is_empty());
        if !(exit.success() || (exit.code() == Some(1) && graphql_errors)) {
            return Err(Gap::Incomplete);
        }
        Ok(Reply { headers: frame.headers, body: Some(body) })
    }

    fn limits(&self, status: u16, headers: &HeaderMap, direct: bool) -> Result<(), Gap> {
        let header = |name: &str| headers.get(name).and_then(|v| v.to_str().ok());
        let now = SystemTime::now();
        let fallback = now + Duration::from_secs(60);
        if let Some(value) = header("retry-after") {
            self.defer(
                value.parse().ok().and_then(|s| now.checked_add(Duration::from_secs(s)))
                    .or_else(|| httpdate::parse_http_date(value).ok()).unwrap_or(fallback),
            )?;
        }
        if header("x-ratelimit-remaining") == Some("0") {
            self.defer(
                header("x-ratelimit-reset").and_then(|s| s.parse().ok())
                    .and_then(|s| UNIX_EPOCH.checked_add(Duration::from_secs(s))).unwrap_or(fallback),
            )?;
        }
        if (status == 429 || (direct && status == 403)) && self.deadline().is_none() {
            self.defer(fallback)?;
        }
        Ok(())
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
