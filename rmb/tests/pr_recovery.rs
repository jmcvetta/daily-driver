mod support;

use serde_json::{Value, json};
use std::{io::Write, path::Path, process::{Command, Stdio}, sync::{Arc, Mutex}};
use support::exam::*;

struct Remote {
    head: &'static str,
    state: &'static str,
    result: Option<&'static str>,
    feedback: u64,
    deny: bool,
    incomplete: bool,
    moving: bool,
    tips: usize,
    during: Option<Box<dyn FnOnce() + Send>>,
}

impl Remote {
    fn answer(&mut self, req: &RequestRecord) -> MockReply {
        let url = req.url.split('?').next().unwrap();
        if self.deny { return MockReply::status(401, json!({})); }
        let data = if url.ends_with("/pulls/42") {
            json!({"number":42,"state":self.state,"draft":false,"mergeable":true,"labels":[],
                "base":{"ref":"master","repo":{"full_name":REPO}},"head":{"sha":self.head,"ref":"task"}})
        } else if url.ends_with("/branches/master") {
            self.tips += 1;
            json!({"commit":{"sha":if self.moving && self.tips % 2 == 0 { B2 } else { B1 }}})
        } else if url.contains("/compare/") {
            json!({"status":"ahead","behind_by":0})
        } else if url.ends_with("/actions/runs") {
            json!({"total_count":usize::from(self.incomplete),"workflow_runs":[]})
        } else if url.ends_with("/check-runs") {
            if let Some(f) = self.during.take() { f(); }
            let status = if self.result.is_some() { "completed" } else { "queued" };
            json!({"total_count":1,"check_runs":[check_row(1,"test",status,json!(self.result),self.head)]})
        } else if url.ends_with("/status") {
            json!({"sha":self.head,"total_count":0,"statuses":[]})
        } else {
            return self.feedback_reply(url);
        };
        MockReply::ok(data).with_header("ETag", "\"local\"")
    }

    fn feedback_reply(&self, url: &str) -> MockReply {
        let data = if url.ends_with("/requested_reviewers") {
            json!({"users":[],"teams":[]})
        } else if url.ends_with("/reviews") && self.feedback != 0 {
            json!([{"id":self.feedback,"commit_id":self.head,"state":"COMMENTED","body":"not stored"}])
        } else if url.ends_with("/reviews") || url.ends_with("/comments") {
            json!([])
        } else if url == "/graphql" {
            return graph_envelope(json!({"repository":{"pullRequest":{"reviewThreads":{
                "nodes":[],"pageInfo":{"hasNextPage":false,"endCursor":null}}}}}));
        } else { return MockReply::status(404, json!({})); };
        MockReply::ok(data).with_header("ETag", "\"local\"")
    }
}

fn invoke(root: &str, state: &Path, mut body: Value) -> Value {
    if body.get("agent").is_none() {
        body["agent"] = json!({"role":"main","lineage":"a".repeat(64)});
    }
    body["version"] = json!(1);
    let mut child = Command::new(env!("CARGO_BIN_EXE_rmb")).env_clear()
        .env("XDG_STATE_HOME",state).env("RMB_GITHUB_ENDPOINT",root)
        .env("RMB_GITHUB_TOKEN","fixture").stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    child.stdin.take().unwrap().write_all(&serde_json::to_vec(&body).unwrap()).unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    serde_json::from_slice(&out.stdout).unwrap()
}

struct Fixture {
    server: MockGitHub,
    remote: Arc<Mutex<Remote>>,
    key: String,
}

impl Fixture {
    fn new() -> Self {
        let remote = Arc::new(Mutex::new(Remote { head:H1, state:"open", result:None,
            feedback:0, deny:false, incomplete:false, moving:false, tips:0, during:None }));
        let shared = remote.clone();
        let server = MockGitHub::new(move |_, req| shared.lock().unwrap().answer(req));
        let api = server.root.trim_end_matches('/').strip_prefix("http://").unwrap();
        let key = format!("pr:{api}/{REPO}#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac");
        Self { server, remote, key }
    }
    fn call(&self, body: Value) -> Value {
        invoke(&self.server.root, self.server.state.path(), body)
    }
    fn tool(&self, scope: &str, command: Value) -> Value {
        let reply = self.call(json!({"key":self.key,"request":{"responsibility":scope,"command":command}}));
        assert!(reply["error"].is_null(),"{reply}");
        reply["inspection"].clone()
    }
    fn register(&self, scope: &str) {
        self.tool(scope,json!({"op":"register","authority":"observe","plan":{"next":"wait-review","due":1}}));
    }
    fn inspect(&self, scope: &str) -> Value { self.tool(scope,json!({"op":"inspect"})) }
    fn trigger(&self, sequence: u64, scopes: &[&str]) -> Value {
        let hints: Vec<_> = scopes.iter().map(|scope| json!({"key":self.key,"scope":scope,"sequence":sequence})).collect();
        let reply = self.call(json!({"triggers":[{"resume":true,"hints":hints}]}));
        assert!(reply["error"].is_null(),"{reply}");
        reply
    }
}

#[test]
fn known_required_workflow_survives_duplicate_registration_and_other_green_results() {
    let f = Fixture::new();
    let request = json!({"responsibility":"ci","required_workflows":["required suite"],
        "command":{"op":"register","authority":"observe","plan":{"next":"wait-ci","due":1}}});
    let identity = f.key.trim_start_matches("pr:").split(":run:").next().unwrap().replace('#',"/");
    let blocked = f.call(json!({"key":f.key,"request":request,"legacy":[identity]}));
    assert!(blocked["error"].is_string());
    assert_eq!(f.call(json!({"legacy_pr":identity}))["allow"],true);
    let registered = f.call(json!({"key":f.key,"request":request}));
    assert_eq!(registered["inspection"]["record"]["required_workflows"],json!(["required suite"]));
    f.register("ci");
    assert_eq!(f.call(json!({"legacy_pr":identity}))["allow"],false);
    let other = f.call(json!({"key":f.key.replace("pr:", "review-cycle:"),
        "request":{"responsibility":"review","command":request["command"]}}));
    assert!(other["error"].is_string());
    f.remote.lock().unwrap().result = Some("success");
    let gap = f.trigger(1,&[]);
    assert!(gap["notice"].as_str().unwrap().contains("#42 Ci:"));
    assert!(f.trigger(2,&["ci"])["notice"].is_null());
    let saved = f.inspect("ci");
    assert!(saved["record"]["last_success"].is_null());
    assert_eq!(saved["record"]["failure"][0],"incomplete");
}

#[test]
fn cleared_ci_withdraws_interrupted_retry_without_forgetting_admission() {
    let f = Fixture::new();
    f.register("ci");
    f.remote.lock().unwrap().result = Some("failure");
    let failed = f.trigger(1,&[]);
    for observation in [json!({"event":"dispatch","pending":false}),json!({"event":"admission"}),json!({"event":"terminal","reason":"aborted"})] {
        let reply = f.call(json!({"ticket":failed["tickets"][0],"observation":observation}));
        assert!(reply["error"].is_null(),"{reply}");
    }
    f.remote.lock().unwrap().result = Some("success");
    assert_eq!(f.trigger(2,&[])["tickets"],json!([]));
    let saved = f.inspect("ci");
    assert!(saved["record"]["attention"].is_null());
    assert!(saved["record"]["delivery"]["retry_at"].is_null());
    assert!(saved["record"]["delivery"]["admitted"].is_number());
    let count = f.server.requests().len();
    assert_eq!(f.trigger(3,&[])["tickets"],json!([]));
    assert_eq!(f.server.requests().len(),count);
}

#[test]
fn current_head_failure_survives_landing_hold_but_not_stop() {
    let f = Fixture::new();
    f.register("ci");
    f.register("landing");
    f.tool("landing",json!({"op":"hold","scope":"landing","revision":1}));
    let pending = f.trigger(1,&["ci"]);
    let saved = f.inspect("ci");
    assert_eq!(saved["record"]["last_pr"]["ci"],"pending");
    assert_eq!(pending["deadline"].as_u64().unwrap()-saved["record"]["last_success"].as_u64().unwrap(),120000);
    assert_eq!(pending["tickets"],json!([]));
    assert_eq!(f.inspect("landing")["coverage"],"held");
    let count = f.server.requests().len();
    assert_eq!(f.trigger(1,&["ci"]),pending);
    assert_eq!(f.server.requests().len(),count);
    std::fs::remove_dir_all(f.server.state.path().join("daily-driver/rmb/github-cache")).unwrap();
    f.remote.lock().unwrap().head = H2;
    f.remote.lock().unwrap().result = Some("failure");
    let failed = f.trigger(2,&["ci"]);
    let current = f.inspect("ci");
    assert_eq!(current["record"]["last_pr"]["head"],H2);
    assert_eq!(current["record"]["attention"],"ci-failure");
    assert_eq!(f.server.count_containing(&format!("{H2}/check-runs")),1);
    let ticket = &failed["tickets"][0];
    let wrong = f.call(json!({"agent":{"role":"sub","lineage":"a".repeat(64)},"ticket":ticket,
        "observation":{"event":"dispatch","pending":false}}));
    assert!(wrong["error"].is_string() && wrong["text"].is_null());
    f.tool("ci",json!({"op":"stop","revision":current["record"]["revision"]}));
    let stopped = f.call(json!({"ticket":ticket,"observation":{"event":"dispatch","pending":false}}));
    assert!(stopped["text"].is_null() && stopped["error"].is_null());
    assert!(f.trigger(3,&["ci"])["deadline"].is_null());
    assert_eq!(f.server.source_mutations(),0);
}

#[test]
fn gap_is_reported_once_and_old_success_cannot_discharge_an_open_pr() {
    let f = Fixture::new();
    f.register("landing");
    f.remote.lock().unwrap().result = Some("success");
    f.trigger(1,&["landing"]);
    let old = f.inspect("landing");
    assert_eq!(old["coverage"],"current");
    assert_eq!(old["record"]["last_pr"]["draft"],false);
    assert!(old["record"]["discharged"].is_null());
    f.remote.lock().unwrap().moving = true;
    assert!(f.trigger(2,&["landing"])["notice"].is_string());
    f.remote.lock().unwrap().deny = true;
    assert!(f.trigger(3,&["landing"])["notice"].is_null());
    assert_eq!(f.inspect("landing")["record"]["failure"][0],"denied");
    { let mut r = f.remote.lock().unwrap(); r.deny=false; r.moving=false; r.incomplete=true; }
    assert!(f.trigger(4,&["landing"])["notice"].is_null());
    let gap = f.inspect("landing");
    assert_eq!(gap["coverage"],"failed");
    assert_eq!(gap["record"]["failure"][0],"incomplete");
    assert_eq!(gap["record"]["last_success"],old["record"]["last_success"]);
    f.remote.lock().unwrap().state = "closed";
    assert!(f.trigger(5,&["landing"])["deadline"].is_null());
    assert_eq!(f.inspect("landing")["record"]["discharged"],"closed");
    assert_eq!(f.server.source_mutations(),0);
}

#[test]
fn shared_ci_rechecks_each_revision_before_admission() {
    let f = Fixture::new();
    f.register("ci");
    f.register("landing");
    let root = f.server.root.clone();
    let path = f.server.state.path().to_owned();
    let key = f.key.clone();
    f.remote.lock().unwrap().result = Some("failure");
    f.remote.lock().unwrap().during = Some(Box::new(move || {
        let reply = invoke(&root,&path,json!({"key":key,"request":{"responsibility":"ci",
            "command":{"op":"hold","revision":1,"scope":"ci"}}}));
        assert_eq!(reply["inspection"]["coverage"],"held");
    }));
    assert_eq!(f.trigger(1,&[])["tickets"],json!([]));
    assert_eq!(f.server.count_containing("/check-runs"),1);
    assert!(f.inspect("ci")["record"]["last_success"].is_null());
    assert_eq!(f.inspect("landing")["record"]["last_pr"]["ci"],"failing");
    assert_eq!(f.server.source_mutations(),0);
}

#[test]
fn new_feedback_resets_backoff_and_late_hints_do_not_repeat_a_finished_turn() {
    let f = Fixture::new();
    f.register("review");
    f.trigger(1,&[]);
    let previous = f.inspect("review");
    f.tool("review",json!({"op":"change","revision":previous["record"]["revision"],"plan":{"next":"wait-review","due":1}}));
    f.remote.lock().unwrap().feedback = 91;
    let next = f.trigger(2,&["review"]);
    let saved = f.inspect("review");
    assert_eq!(saved["record"]["cadence"]["interval"],120000);
    assert!(!saved.to_string().contains("not stored"));
    let ticket = &next["tickets"][0];
    for observation in [json!({"event":"dispatch","pending":false}),json!({"event":"admission"}),json!({"event":"terminal","reason":"stop"})] {
        let reply=f.call(json!({"ticket":ticket,"observation":observation}));
        assert!(reply["error"].is_null(),"{reply}");
    }
    for id in [2,3,3] { assert_eq!(f.trigger(id,&["review"])["tickets"],json!([])); }
    assert_eq!(f.inspect("review")["record"]["delivery"]["attempts"],1);
    f.server.assert_graphql_queries_only();
}
