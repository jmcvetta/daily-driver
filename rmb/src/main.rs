use rmb::obligations::{Agent, Command, Error, Run, Scope, Store};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    env,
    io::{self, Read},
    path::PathBuf,
    time::{SystemTime, UNIX_EPOCH},
};

const MAX_REQUEST: u64 = 64 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {
    version: u8,
    agent: Agent,
    key: String,
    request: Request,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    responsibility: Scope,
    command: Command,
}

fn dispatch() -> Result<Value, Error> {
    let mut input = Vec::new();
    io::stdin().take(MAX_REQUEST + 1).read_to_end(&mut input)?;
    if input.len() as u64 > MAX_REQUEST {
        return Err(Error::Invalid);
    }
    let envelope: Envelope = serde_json::from_slice(&input).map_err(|_| Error::Invalid)?;
    if envelope.version != 1 {
        return Err(Error::Invalid);
    }
    let run = Run::parse(&envelope.key)?;
    let directory = env::var_os("XDG_STATE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/state")))
        .ok_or(Error::Invalid)?
        .join("daily-driver/rmb");
    let store = Store::new(&directory, &envelope.agent)?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Error::Invalid)?
        .as_millis() as u64;
    let request = envelope.request;
    let inspection = store.execute(&run, request.responsibility, request.command, now)?;
    Ok(json!({"version":1, "inspection":inspection}))
}

fn main() {
    let reply = dispatch().unwrap_or_else(|error| json!({"version":1,"error":error.to_string()}));
    println!("{reply}");
}
