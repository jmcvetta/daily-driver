use super::GITHUB_COM_API;
use crate::github::{Access, BatchRequest, Client, Gap, Projection, Request, retry};
use serde_json::json;
use std::{
    collections::HashMap,
    ffi::OsString,
    fs,
    os::unix::fs::PermissionsExt,
    path::Path,
    process::Command,
    time::{Duration, Instant, SystemTime},
};
use tempfile::TempDir;

fn fixture(home: &Path, script: &str) {
    let executable = home.join("gh");
    fs::write(&executable, format!("#!/bin/sh\nset -eu\n{script}\n")).unwrap();
    fs::set_permissions(executable, fs::Permissions::from_mode(0o700)).unwrap();
}

fn client(home: &Path, timeout: Duration) -> Client {
    let mut client = Client::new(Access::delegated(GITHUB_COM_API).unwrap(), home, timeout);
    client.transport.set_fixture(home);
    client
}

fn get(route: &str, projection: Projection) -> Request {
    Request::Get {
        repository: "team/repo".into(),
        route: route.into(),
        version: "2022-11-28".into(),
        accept: "application/vnd.github+json".into(),
        projection,
    }
}

fn tip() -> Request {
    get("branches/master", Projection::Tip)
}

#[test]
fn delegated_rest_is_paginated_and_does_not_reuse_validators_or_answers() {
    let dir = TempDir::new().unwrap();
    fixture(
        dir.path(),
        r#"
        [ "$#" = 13 ]
        [ "$1 $2 $3 $4 $5 $6" = 'api --hostname github.com --include --method GET' ]
        [ "$7 $8" = '--header Cache-Control: no-cache' ]
        [ "$9 ${10}" = '--header Accept: application/vnd.github+json' ]
        [ "${11} ${12}" = '--header X-GitHub-Api-Version: 2022-11-28' ]
        [ "$GH_PROMPT_DISABLED" = 1 ]
        [ -z "${GH_TOKEN+x}${GITHUB_TOKEN+x}${RMB_GITHUB_TOKEN+x}" ]
        case "${13}" in
          'repos/team/repo/issues/1/comments?per_page=100')
            printf 'HTTP/2.0 200 OK\nLink: <https://api.github.com/repos/team/repo/issues/1/comments?per_page=100&page=2>; rel="next"\r\n\r\n[{"id":1,"updated_at":"2026-12-01T00:00:00Z"}]';;
          'repos/team/repo/issues/1/comments?per_page=100&page=2')
            printf 'HTTP/2.0 200 OK\n\r\n[{"id":2,"updated_at":"2026-12-01T00:00:00Z"}]';;
          repos/team/repo/branches/master)
            IFS= read -r sha < "$HOME/sha"
            printf 'HTTP/2.0 200 OK\nETag: "always-the-same"\r\n\r\n{"commit":{"sha":"%s"}}' "$sha";;
          *) exit 2;;
        esac
    "#,
    );
    let client = client(dir.path(), Duration::from_secs(2));
    let reads = client.considerance();
    let pages = reads
        .read(&get("issues/1/comments?per_page=100", Projection::Comments))
        .unwrap();
    assert_eq!(pages[0][0]["id"], 1);
    assert_eq!(pages[1][0]["id"], 2);
    for char in ['a', 'b', 'c'] {
        let sha = char.to_string().repeat(40);
        fs::write(dir.path().join("sha"), format!("{sha}\n")).unwrap();
        assert_eq!(reads.read(&tip()).unwrap()[0], json!(sha));
    }
    assert!(!dir.path().join("github-cache").exists());
    assert_eq!(
        client.update_branch("team/repo", 1, &"a".repeat(40)),
        crate::obligations::Outcome::Rejected
    );
    assert!(
        reads.fresh(&tip()).is_ok(),
        "a refused write must not poison reads"
    );
}

#[test]
fn cli_graph_errors_isolate_aliases_and_do_not_reuse_batch_results() {
    let dir = TempDir::new().unwrap();
    fixture(
        dir.path(),
        r#"
        [ "$#" = 13 ]
        [ "$1 $2 $3 $4 $5 $6" = 'api --hostname github.com --include --method POST' ]
        [ "$7 $8 $9 ${10}" = '--header Accept: application/json --header Content-Type: application/json' ]
        [ "${11} ${12} ${13}" = '--input - graphql' ]
        /bin/cat > "$HOME/query"
        IFS= read -r number < "$HOME/number"
        printf 'HTTP/2.0 200 OK\nContent-Type: application/json\r\n\r\n'
        printf '{"data":{"s0":null,"s1":{"id":"B","blockedBy":{"nodes":[{"number":%s}],"pageInfo":{"hasNextPage":false,"endCursor":null}}}},"errors":[{"path":["s0"],"message":"fixture secret"}]}' "$number"
        printf 'fixture secret stderr\n' >&2
        exit 1
    "#,
    );
    let client = client(dir.path(), Duration::from_secs(2));
    let reads = client.considerance();
    let requests =
        ["A", "B"].map(|id| BatchRequest::new(id, "blockedBy", &["number"], 10).unwrap());
    for number in [1, 2] {
        fs::write(dir.path().join("number"), format!("{number}\n")).unwrap();
        let results = reads.read_batch(2, &requests);
        assert_eq!(results.get(0), Err(Gap::Incomplete));
        assert_eq!(results.get(1).unwrap()[0][0]["number"], number);
        let input: serde_json::Value =
            serde_json::from_slice(&fs::read(dir.path().join("query")).unwrap()).unwrap();
        assert_eq!(input["operationName"], "RmbBatch");
        assert!(input["query"].as_str().unwrap().starts_with("query "));
        assert_eq!(input["variables"]["id0"], "A");
        assert_eq!(input["variables"]["id1"], "B");
    }
}

#[test]
fn broker_rate_deadline_survives_process_failure_and_isolated_from_token_limits() {
    let dir = TempDir::new().unwrap();
    fixture(
        dir.path(),
        r#"
        printf 'HTTP/2.0 403 Forbidden\nRetry-After: 90\r\n\r\n{"message":"fixture secret"}'
        exit 1
    "#,
    );
    let before = SystemTime::now();
    let first = client(dir.path(), Duration::from_secs(2));
    let Err(Gap::Limited(until)) = first.considerance().read(&tip()) else {
        panic!("no rate deadline")
    };
    assert!(until >= before + Duration::from_secs(90));
    fs::remove_file(dir.path().join("gh")).unwrap();
    assert_eq!(
        client(dir.path(), Duration::from_secs(2))
            .considerance()
            .read(&tip()),
        Err(Gap::Limited(until))
    );
    let direct = Access::new(
        GITHUB_COM_API,
        "identity".into(),
        "scope".into(),
        "synthetic".into(),
    )
    .unwrap();
    assert_eq!(retry::Limit::new(dir.path(), &direct).load().unwrap(), None);
}

#[test]
fn broker_denial_incomplete_output_and_timeout_remain_distinct() {
    let dir = TempDir::new().unwrap();
    let client = client(dir.path(), Duration::from_millis(500));
    let reads = client.considerance();
    assert_eq!(reads.read(&tip()), Err(Gap::Denied), "missing CLI");
    for (script, gap) in [
        ("printf 'fixture secret' >&2; exit 4", Gap::Denied),
        (
            "printf 'HTTP/2.0 403 Forbidden\n\r\n{}'; exit 1",
            Gap::Http(403),
        ),
        (
            "printf 'HTTP/2.0 200 OK\nContent-Length: 42\r\n\r\n{}'",
            Gap::Incomplete,
        ),
        (
            "printf 'HTTP/2.0 200 OK\n\r\n{\"commit\":'",
            Gap::Incomplete,
        ),
        (
            "printf 'HTTP/2.0 200 OK\n\r\n{}'; /bin/dd if=/dev/zero bs=1048576 count=9",
            Gap::Incomplete,
        ),
    ] {
        fixture(dir.path(), script);
        assert_eq!(reads.read(&tip()), Err(gap));
    }
    fixture(dir.path(), "echo $$ > \"$HOME/pid\"; exec /bin/sleep 30");
    let started = Instant::now();
    assert_eq!(reads.read(&tip()), Err(Gap::Timeout));
    assert!(started.elapsed() < Duration::from_secs(4));
    let pid = fs::read_to_string(dir.path().join("pid")).unwrap();
    let pid = rustix::process::Pid::from_raw(pid.trim().parse().unwrap()).unwrap();
    assert_eq!(
        rustix::process::test_kill_process(pid),
        Err(rustix::io::Errno::SRCH)
    );
    fixture(
        dir.path(),
        r#"printf 'HTTP/2.0 200 OK\n\r\n{"commit":{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}'"#,
    );
    assert_eq!(reads.read(&tip()).unwrap()[0], json!("a".repeat(40)));
}

#[test]
fn broker_child_environment_forwards_endpoint_configuration_and_strips_tokens() {
    let lookup = |name: &str| -> Option<OsString> {
        match name {
            "PATH" => Some("/fixture/bin".into()),
            "HOME" => Some("/fixture/home".into()),
            "XDG_CONFIG_HOME" => Some("/fixture/config".into()),
            "GH_CONFIG_DIR" => Some("/fixture/gh-config".into()),
            "GITHUB_ORG_CREDENTIAL_URL" => Some("http://127.0.0.1:9/fixture-org".into()),
            "GITHUB_PERSONAL_CREDENTIAL_URL" => Some("http://127.0.0.1:9/fixture-personal".into()),
            "GH_TOKEN" | "GITHUB_TOKEN" | "RMB_GITHUB_TOKEN" => Some("fixture-secret".into()),
            _ => None,
        }
    };
    let mut command = Command::new("gh");
    command.env_clear();
    super::forward_child_environment(&mut command, lookup);
    let forwarded: HashMap<String, String> = command
        .get_envs()
        .filter_map(|(name, value)| {
            Some((
                name.to_string_lossy().into_owned(),
                value?.to_string_lossy().into_owned(),
            ))
        })
        .collect();
    assert_eq!(
        forwarded.get("GITHUB_ORG_CREDENTIAL_URL").map(String::as_str),
        Some("http://127.0.0.1:9/fixture-org")
    );
    assert_eq!(
        forwarded
            .get("GITHUB_PERSONAL_CREDENTIAL_URL")
            .map(String::as_str),
        Some("http://127.0.0.1:9/fixture-personal")
    );
    for token in ["GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN"] {
        assert!(!forwarded.contains_key(token), "{token} must not reach gh");
    }

    let mut command = Command::new("gh");
    command.env_clear();
    super::forward_child_environment(&mut command, |name| {
        (name == "PATH").then(|| OsString::from("/fixture/bin"))
    });
    let names: Vec<_> = command.get_envs().map(|(name, _)| name).collect();
    assert_eq!(
        names,
        [std::ffi::OsStr::new("PATH")],
        "unset credential endpoints are omitted"
    );
}

#[test]
fn invalid_read_routes_and_graphql_mutations_never_start_the_broker() {
    let dir = TempDir::new().unwrap();
    fixture(dir.path(), "echo started > \"$HOME/called\"");
    let client = client(dir.path(), Duration::from_secs(2));
    let reads = client.considerance();
    assert_eq!(
        reads.read(&get(
            "https://evil.invalid/repos/team/repo/",
            Projection::Json
        )),
        Err(Gap::Invalid)
    );
    assert_eq!(
        reads.read(&Request::Graph {
            repository: "team/repo".into(),
            operation: "Mutate".into(),
            query: "mutation Mutate { closeIssue(input: {issueId: \"1\"}) { clientMutationId } }"
                .into(),
            variables: json!({})
        }),
        Err(Gap::Invalid)
    );
    assert!(!dir.path().join("called").exists());
}
