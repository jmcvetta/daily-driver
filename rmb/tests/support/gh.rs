//! Isolated `gh api` fixture executable for delegated read tests.

use serde_json::Value;
use std::{
    fs,
    io::Write,
    os::unix::fs::PermissionsExt,
    path::{Path, PathBuf},
    process::{Command, Stdio},
};
use tempfile::TempDir;

/// One invocation recorded by the fixture executable.
#[derive(Clone, Debug)]
pub struct GhRequest {
    pub method: String,
    pub endpoint: String,
    pub host: String,
    pub token_env: String,
    pub body: Value,
}

/// Disposable `gh` executable, HOME, state and XDG config directories.
pub struct FakeGh {
    _dir: TempDir,
    bin: PathBuf,
    responses: PathBuf,
    log: PathBuf,
    mode: PathBuf,
    pub home: PathBuf,
    pub state: PathBuf,
    pub config: PathBuf,
}

impl FakeGh {
    /// Create a token-free fixture whose `gh` answers from response files.
    pub fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let bin = dir.path().join("bin");
        let responses = dir.path().join("responses");
        let home = dir.path().join("home");
        let state = dir.path().join("state");
        let config = dir.path().join("config");
        for path in [&bin, &responses, &home, &state, &config] {
            fs::create_dir_all(path).unwrap();
        }
        let log = dir.path().join("requests.log");
        let mode = dir.path().join("mode");
        let script = format!(
            r#"#!/bin/sh
set -u
FIXTURE={fixture}
LOG={log}
RESP={responses}
MODE_FILE={mode}
method="GET"
host=""
endpoint=""
stdin_file="$FIXTURE/stdin.tmp"
: > "$stdin_file"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --method|-X) method="${{2:-GET}}"; shift 2;;
    --header|-H) shift 2;;
    --hostname) host="${{2:-}}"; shift 2;;
    --input) if [ "${{2:-}}" = "-" ]; then /bin/cat > "$stdin_file"; fi; shift 2;;
    --include|-i|--paginate|--silent) shift;;
    --) shift;;
    -*) shift;;
    *) endpoint="$1"; shift;;
  esac
done
body=$(/usr/bin/tr '\n' ' ' < "$stdin_file")
tokens=""
[ "${{GH_TOKEN+x}}" = x ] && tokens="${{tokens}}GH_TOKEN,"
[ "${{GITHUB_TOKEN+x}}" = x ] && tokens="${{tokens}}GITHUB_TOKEN,"
[ "${{RMB_GITHUB_TOKEN+x}}" = x ] && tokens="${{tokens}}RMB_GITHUB_TOKEN,"
printf '%s\t%s\t%s\t%s\t%s\n' "$method" "$endpoint" "$host" "$tokens" "$body" >> "$LOG"
mode="ok"
[ -f "$MODE_FILE" ] && mode=$(/bin/cat "$MODE_FILE")
if [ "$mode" = "auth" ]; then
  exit 4
fi
if [ "$mode" = "http401" ]; then
  printf 'HTTP/2.0 401 Unauthorized\r\ncontent-type: application/json\r\n\r\n{{}}'
  exit 0
fi
if [ "$mode" = "http408" ]; then
  printf 'HTTP/2.0 408 Request Timeout\r\ncontent-type: application/json\r\n\r\n{{}}'
  exit 0
fi
ep="${{endpoint#https://api.github.com/}}"
ep="${{ep#https://github.com/}}"
ep="${{ep#/}}"
path="${{ep%%\?*}}"
key=""
if [ "$ep" = "graphql" ] || [ "$method" = "POST" ]; then
  op=$(/usr/bin/sed -n 's/.*"operationName"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$stdin_file" | /usr/bin/head -n 1)
  if [ -n "$op" ]; then key="POST_graphql_$op"; else key="POST_graphql"; fi
  after=$(/usr/bin/sed -n 's/.*"after"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$stdin_file" | /usr/bin/head -n 1)
  if [ -n "$after" ]; then
    safe_after=$(printf '%s' "$after" | /usr/bin/sed 's/[^A-Za-z0-9._-]/_/g')
    if [ -f "$RESP/${{key}}@${{safe_after}}" ]; then key="${{key}}@${{safe_after}}"; fi
  fi
else
  safe_path=$(printf '%s' "$path" | /usr/bin/sed 's/[^A-Za-z0-9._-]/_/g')
  key="${{method}}_${{safe_path}}"
fi
file="$RESP/$key"
if [ ! -f "$file" ]; then
  printf 'HTTP/2.0 404 Not Found\r\ncontent-type: application/json\r\n\r\n{{}}'
  exit 0
fi
/bin/cat "$file"
exit 0
"#,
            fixture = shell_quote(dir.path()),
            log = shell_quote(&log),
            responses = shell_quote(&responses),
            mode = shell_quote(&mode),
        );
        let script_path = bin.join("gh");
        fs::write(&script_path, script).unwrap();
        let mut permissions = fs::metadata(&script_path).unwrap().permissions();
        permissions.set_mode(0o755);
        fs::set_permissions(&script_path, permissions).unwrap();
        Self {
            _dir: dir,
            bin,
            responses,
            log,
            mode,
            home,
            state,
            config,
        }
    }

    /// Record a REST response for a normalized GitHub API endpoint.
    pub fn rest(&self, method: &str, endpoint: &str, body: &Value) {
        self.rest_status(method, endpoint, 200, &[], body);
    }

    /// Record a REST response with status and headers.
    pub fn rest_status(
        &self,
        method: &str,
        endpoint: &str,
        status: u16,
        headers: &[(&str, &str)],
        body: &Value,
    ) {
        let path = endpoint.split('?').next().unwrap_or(endpoint);
        let key = format!("{}_{}", method.to_ascii_uppercase(), sanitize(path));
        let text = http_response(status, headers, &body.to_string());
        fs::write(self.responses.join(key), text).unwrap();
    }

    /// Record a GraphQL response envelope with `data`.
    pub fn graphql(&self, operation: &str, data: &Value) {
        self.graphql_body(operation, &serde_json::json!({ "data": data }));
    }

    /// Record a GraphQL response keyed by the pagination `after` variable.
    pub fn graphql_after(&self, operation: &str, after: &str, data: &Value) {
        self.graphql_after_body(operation, after, &serde_json::json!({ "data": data }));
    }

    /// Record an arbitrary GraphQL response body keyed by the pagination `after` variable.
    pub fn graphql_after_body(&self, operation: &str, after: &str, body: &Value) {
        let key = format!("POST_graphql_{operation}@{}", sanitize(after));
        let text = http_response(200, &[], &body.to_string());
        fs::write(self.responses.join(key), text).unwrap();
    }

    /// Record an arbitrary GraphQL response body for one operation name.
    pub fn graphql_body(&self, operation: &str, body: &Value) {
        let key = format!("POST_graphql_{operation}");
        let text = http_response(200, &[], &body.to_string());
        fs::write(self.responses.join(key), text).unwrap();
    }

    /// Select a failure mode: `ok`, `auth`, `http401` or `http408`.
    pub fn mode(&self, mode: &str) {
        fs::write(&self.mode, mode).unwrap();
    }

    /// Requests logged by fixture invocations in order.
    pub fn requests(&self) -> Vec<GhRequest> {
        let Ok(text) = fs::read_to_string(&self.log) else {
            return Vec::new();
        };
        text.lines()
            .filter_map(|line| {
                let mut fields = line.splitn(5, '\t');
                Some(GhRequest {
                    method: fields.next()?.to_owned(),
                    endpoint: fields.next()?.to_owned(),
                    host: fields.next()?.to_owned(),
                    token_env: fields.next()?.to_owned(),
                    body: serde_json::from_str(fields.next().unwrap_or("")).unwrap_or(Value::Null),
                })
            })
            .collect()
    }

    /// Forget recorded invocations.
    pub fn clear_requests(&self) {
        let _ = fs::remove_file(&self.log);
    }

    /// Run the `rmb` binary with only this fixture's isolated environment.
    pub fn call(&self, body: Value) -> Value {
        self.call_env(body, &[])
    }

    /// Run the `rmb` binary with isolated HOME/PATH/state plus explicit extra settings.
    pub fn call_env(&self, body: Value, extra: &[(&str, &str)]) -> Value {
        let mut body = body;
        body["version"] = serde_json::json!(1);
        if body.get("agent").is_none() {
            body["agent"] = serde_json::json!({"role":"main","lineage":"a".repeat(64)});
        }
        let mut command = Command::new(env!("CARGO_BIN_EXE_rmb"));
        command
            .env_clear()
            .env("HOME", &self.home)
            .env("PATH", &self.bin)
            .env("XDG_STATE_HOME", &self.state)
            .env("XDG_CONFIG_HOME", &self.config);
        for (name, value) in extra {
            command.env(name, value);
        }
        let mut child = command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        child
            .stdin
            .take()
            .unwrap()
            .write_all(&serde_json::to_vec(&body).unwrap())
            .unwrap();
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "rmb failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::from_slice(&output.stdout).unwrap()
    }
}

fn sanitize(value: &str) -> String {
    value
        .trim_start_matches('/')
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-') {
                c
            } else {
                '_'
            }
        })
        .collect()
}

fn shell_quote(value: &Path) -> String {
    format!("'{}'", value.display().to_string().replace('\'', "'\\''"))
}

fn http_response(status: u16, headers: &[(&str, &str)], body: &str) -> String {
    let reason = match status {
        200 => "OK",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        408 => "Request Timeout",
        422 => "Unprocessable Entity",
        429 => "Too Many Requests",
        _ => "Status",
    };
    let mut out = format!("HTTP/2.0 {status} {reason}\r\ncontent-type: application/json\r\n");
    for (name, value) in headers {
        out.push_str(&format!("{name}: {value}\r\n"));
    }
    out.push_str("\r\n");
    out.push_str(body);
    out.push('\n');
    out
}
