mod process;
#[cfg(test)]
mod tests;

use super::{Gap, Request, request::GITHUB_COM_API};
use serde_json::{Value, json};
use std::{env, ffi::OsString, process::Command, time::Duration};
use ureq::http::{HeaderMap, HeaderName, HeaderValue, StatusCode};
use url::Url;

const MAX_HEADERS: usize = 64 * 1024;
const MAX_BODY: usize = 8 * 1024 * 1024;
const MAX_INPUT: usize = 512 * 1024;
const CHILD_ENV: [&str; 6] = [
    "PATH",
    "HOME",
    "XDG_CONFIG_HOME",
    "GH_CONFIG_DIR",
    "GITHUB_ORG_CREDENTIAL_URL",
    "GITHUB_PERSONAL_CREDENTIAL_URL",
];

/// Copies only the allowlisted child variables into a cleared `gh` command.
fn forward_child_environment(command: &mut Command, lookup: impl Fn(&str) -> Option<OsString>) {
    for name in CHILD_ENV {
        if let Some(value) = lookup(name) {
            command.env(name, value);
        }
    }
}

pub(super) struct Broker {
    timeout: Duration,
    #[cfg(test)]
    fixture: Option<std::path::PathBuf>,
}

impl Broker {
    pub fn new(timeout: Duration) -> Self {
        Self {
            timeout,
            #[cfg(test)]
            fixture: None,
        }
    }

    #[cfg(test)]
    pub fn set_fixture(&mut self, directory: &std::path::Path) {
        self.fixture = Some(directory.to_owned());
    }

    fn command(&self) -> Command {
        let mut command = Command::new("gh");
        command.env_clear();
        forward_child_environment(&mut command, |name| env::var_os(name));
        #[cfg(test)]
        if let Some(directory) = &self.fixture {
            command
                .env_clear()
                .env("PATH", directory)
                .env("HOME", directory);
        }
        command.envs([
            ("GH_PROMPT_DISABLED", "1"),
            ("NO_COLOR", "1"),
            ("GH_NO_UPDATE_NOTIFIER", "1"),
            ("GH_NO_EXTENSION_UPDATE_NOTIFIER", "1"),
        ]);
        command.args(["api", "--hostname", "github.com", "--include"]);
        command
    }

    pub(super) fn capture(&self, request: &Request, url: &Url) -> Result<process::Capture, Gap> {
        let endpoint = url
            .as_str()
            .strip_prefix(GITHUB_COM_API)
            .ok_or(Gap::Invalid)?;
        if url.fragment().is_some() || endpoint.contains(['{', '}']) {
            return Err(Gap::Invalid);
        }
        let mut command = self.command();
        let input = match request {
            Request::Get {
                version, accept, ..
            } if endpoint.starts_with("repos/") => {
                HeaderValue::from_str(version).map_err(|_| Gap::Invalid)?;
                HeaderValue::from_str(accept).map_err(|_| Gap::Invalid)?;
                command
                    .args(["--method", "GET", "--header", "Cache-Control: no-cache"])
                    .arg("--header")
                    .arg(format!("Accept: {accept}"))
                    .arg("--header")
                    .arg(format!("X-GitHub-Api-Version: {version}"));
                Vec::new()
            }
            Request::Graph {
                operation,
                query,
                variables,
                ..
            } if endpoint == "graphql" => {
                command.args([
                    "--method",
                    "POST",
                    "--header",
                    "Accept: application/json",
                    "--header",
                    "Content-Type: application/json",
                    "--input",
                    "-",
                ]);
                serde_json::to_vec(
                    &json!({"operationName":operation, "query":query, "variables":variables}),
                )
                .map_err(|_| Gap::Invalid)?
            }
            _ => return Err(Gap::Invalid),
        };
        if input.len() > MAX_INPUT {
            return Err(Gap::Invalid);
        }
        process::capture(command.arg(endpoint), &input, self.timeout)
    }
}

pub(super) struct Frame<'a> {
    pub status: u16,
    pub headers: HeaderMap,
    body: &'a [u8],
}

impl Frame<'_> {
    pub(super) fn json(&self) -> Result<Value, Gap> {
        if self.body.len() > MAX_BODY
            || self.headers.get("content-length").is_some_and(|value| {
                value.to_str().ok().and_then(|s| s.parse::<usize>().ok()) != Some(self.body.len())
                    || self.headers.get_all("content-length").iter().count() != 1
            })
        {
            return Err(Gap::Incomplete);
        }
        serde_json::from_slice(self.body).map_err(|_| Gap::Incomplete)
    }
}

pub(super) fn parse(bytes: &[u8]) -> Result<Frame<'_>, Gap> {
    let mut lines = bytes[..bytes.len().min(MAX_HEADERS)].split_inclusive(|&byte| byte == b'\n');
    let first = lines.next().ok_or(Gap::Incomplete)?;
    let mut parts = line(first)?.splitn(3, |&byte| byte == b' ');
    match parts.next() {
        Some(b"HTTP/1.0" | b"HTTP/1.1" | b"HTTP/2" | b"HTTP/2.0" | b"HTTP/3" | b"HTTP/3.0") => (),
        _ => return Err(Gap::Incomplete),
    }
    let status = StatusCode::from_bytes(parts.next().ok_or(Gap::Incomplete)?)
        .map_err(|_| Gap::Incomplete)?
        .as_u16();
    let mut end = first.len();
    let mut headers = HeaderMap::new();
    for raw in lines {
        end += raw.len();
        let entry = line(raw)?;
        if entry.is_empty() {
            return Ok(Frame {
                status,
                headers,
                body: &bytes[end..],
            });
        }
        let colon = entry
            .iter()
            .position(|&byte| byte == b':')
            .ok_or(Gap::Incomplete)?;
        let name = HeaderName::from_bytes(&entry[..colon]).map_err(|_| Gap::Incomplete)?;
        let value = HeaderValue::from_bytes(entry[colon + 1..].trim_ascii())
            .map_err(|_| Gap::Incomplete)?;
        headers.append(name, value);
    }
    Err(Gap::Incomplete)
}

fn line(raw: &[u8]) -> Result<&[u8], Gap> {
    let line = raw.strip_suffix(b"\n").ok_or(Gap::Incomplete)?;
    Ok(line.strip_suffix(b"\r").unwrap_or(line))
}
