use rmb::examination::{ExamineRequest, NativePayload, examine_request};
use rmb::github::{Access, Client};
use rmb::obligations::{Agent, Command, Error, Run, Scope, Store};
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    env, io,
    io::Read,
    path::{Path, PathBuf},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

const MAX_OBLIGATION_REQUEST: u64 = 64 * 1024;
const MAX_INPUT: u64 = 512 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {
    version: u8,
    agent: Agent,
    key: String,
    request: IncomingRequest,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum IncomingRequest {
    Obligation(ObligationRequest),
    Examine(ExamineEnvelope),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ObligationRequest {
    responsibility: Scope,
    command: Command,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ExamineEnvelope {
    examine: ExamineRequest,
    #[serde(default)]
    native: Option<NativePayload>,
}

fn state_directory() -> Result<PathBuf, Error> {
    Ok(env::var_os("XDG_STATE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/state")))
        .ok_or(Error::Invalid)?
        .join("daily-driver/rmb"))
}

fn now_ms() -> Result<u64, Error> {
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Error::Invalid)?
        .as_millis();
    u64::try_from(millis).map_err(|_| Error::Invalid)
}

fn github_client(directory: &Path) -> Result<Client, ()> {
    let mut endpoint = env::var("RMB_GITHUB_ENDPOINT")
        .or_else(|_| env::var("GITHUB_API_URL"))
        .unwrap_or_else(|_| "https://api.github.com/".to_owned());
    if !endpoint.ends_with('/') {
        endpoint.push('/');
    }
    let token = env::var("RMB_GITHUB_TOKEN")
        .or_else(|_| env::var("GH_TOKEN"))
        .or_else(|_| env::var("GITHUB_TOKEN"))
        .map_err(|_| ())?;
    let identity: String = Sha256::digest(token.as_bytes())
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let scope = env::var("RMB_GITHUB_SCOPE").unwrap_or_else(|_| "github".to_owned());
    let access = Access::new(&endpoint, identity, scope, token).map_err(|_| ())?;
    let timeout = env::var("RMB_GITHUB_TIMEOUT_MS")
        .ok()
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(10_000)
        .clamp(100, 60_000);
    Ok(Client::new(access, directory, Duration::from_millis(timeout)))
}

fn examine_reply(envelope: ExamineEnvelope, directory: &Path) -> Result<Value, Error> {
    envelope.examine.validate().map_err(|_| Error::Invalid)?;
    let needed = envelope.examine.native_sources();
    let native = match envelope.native {
        None if !needed.is_empty() => return Ok(json!({"version": 1, "native_sources": needed})),
        None => NativePayload::default(),
        Some(native) => native,
    };
    let needs_github = envelope.examine.subjects.iter().any(|q| q.variant().needs_github());
    let client = if needs_github {
        github_client(directory).ok()
    } else {
        None
    };
    let evidence = examine_request(client.as_ref(), &envelope.examine, &native, now_ms()?)
        .map_err(|_| Error::Invalid)?;
    Ok(json!({"version": 1, "evidence": evidence}))
}

fn dispatch() -> Result<Value, Error> {
    let mut input = Vec::new();
    io::stdin().take(MAX_INPUT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > MAX_INPUT {
        return Err(Error::Invalid);
    }
    let envelope: Envelope = serde_json::from_slice(&input).map_err(|_| Error::Invalid)?;
    if envelope.version != 1 {
        return Err(Error::Invalid);
    }
    let directory = state_directory()?;
    match envelope.request {
        IncomingRequest::Examine(examine) => examine_reply(examine, &directory),
        IncomingRequest::Obligation(request) => {
            if input.len() as u64 > MAX_OBLIGATION_REQUEST {
                return Err(Error::Invalid);
            }
            let run = Run::parse(&envelope.key)?;
            let store = Store::new(&directory, &envelope.agent)?;
            let inspection = store.execute(
                &run,
                request.responsibility,
                request.command,
                now_ms()?,
            )?;
            Ok(json!({"version": 1, "inspection": inspection}))
        }
    }
}

fn main() {
    let reply = dispatch().unwrap_or_else(|error| json!({"version":1,"error":error.to_string()}));
    println!("{reply}");
}
