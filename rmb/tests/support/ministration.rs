use super::*;

#[derive(Default, PartialEq)]
enum State {
    #[default]
    Behind,
    Current,
    Conflict,
    MoveBase,
    MoveHead,
    Retarget,
    Transfer,
    TransferAfterComparison,
    Rename,
    Unrelated,
    MissingBase,
    LaterBase,
    Pending,
}

#[derive(Default)]
pub(super) struct Update {
    state: State,
    response: u16,
    observations: usize,
    during: Option<Box<dyn FnOnce() + Send>>,
}

impl Update {
    pub(super) fn answer(&mut self, req: &RequestRecord, head: &mut &'static str,
                         result: &mut Option<&'static str>) -> Option<MockReply> {
        use State::*;
        let url = req.url.split('?').next().unwrap();
        let data = if url.ends_with("/update-branch") {
            return Some(self.submit(head, result));
        } else if url.ends_with("/pulls/42") {
            self.pr(head)
        } else if url.ends_with("/branches/master") {
            let moved = self.state == LaterBase && *head == H2;
            json!({"commit":{"sha":if moved { B2 } else { B1 }}})
        } else if url.contains("/compare/") {
            self.compare(url, head)
        } else { return None };
        Some(MockReply::ok(data))
    }

    fn submit(&mut self, head: &mut &'static str, result: &mut Option<&'static str>) -> MockReply {
        if let Some(f) = self.during.take() { f(); }
        if self.response == 202 && self.state != State::Pending {
            *head = H2;
            *result = None;
            if !matches!(self.state, State::LaterBase | State::TransferAfterComparison) { self.state = State::Current; }
        }
        MockReply::status(self.response, json!({}))
    }

    fn pr(&mut self, head: &mut &'static str) -> Value {
        use State::*;
        self.observations += 1;
        let last = self.observations == 3;
        if last && self.state == MoveHead { *head = H2; }
        let source = if last && self.state == Rename { "other" } else { "task" };
        let target = if last && self.state == Retarget { "other" } else { "master" };
        let transfer = (last && self.state == Transfer)
            || (self.state == TransferAfterComparison && self.observations == 7);
        let repo = if transfer { "other/widgets" } else { REPO };
        json!({"number":42,"state":"open","draft":false,"mergeable":self.state != Conflict,"labels":[],
            "base":{"ref":target,"repo":{"full_name":repo}},"head":{"sha":*head,"ref":source,"repo":{"full_name":REPO}}})
    }

    fn compare(&mut self, url: &str, head: &mut &'static str) -> Value {
        use State::*;
        let contains = self.state == Current || *head == H2 && (
            url.contains(&format!("/{B1}...")) && self.state != MissingBase
            || url.contains(&format!("/{H1}...")) && self.state != Unrelated);
        if self.state == MoveBase { self.state = LaterBase; *head = H2; }
        if contains { json!({"status":"ahead","behind_by":0}) } else { json!({"status":"diverged","behind_by":1}) }
    }
}

impl Fixture {
    fn update_fixture(response: u16) -> Self {
        let f = Self::new();
        f.remote.lock().unwrap().update = Some(Update { response, ..Update::default() });
        f
    }
    fn state(&self, state: State) { self.remote.lock().unwrap().update.as_mut().unwrap().state = state; }
    fn authorize(&self) {
        self.tool("currency",json!({"op":"register","authority":"clean-branch-update","plan":{"next":"examine","due":1}}));
    }
    fn due(&self) {
        // Advance only this synthetic agent's retry boundary. Every consideration
        // uses a new process and the real, durable remaining budget.
        let path = self.server.state.path().join("daily-driver/rmb").join(format!("main-{}.sqlite", "a".repeat(64)));
        let db = rusqlite::Connection::open(path).unwrap();
        assert_eq!(db.execute("UPDATE obligations SET record=json_set(record,'$.plan.due',1,'$.ministration.retry_at',1)
            WHERE responsibility='\"currency\"'", []).unwrap(),1);
    }
    fn verify_delivery(&self, reply: &Value, text: &str) {
        assert_eq!(reply["operator_notices"],json!([]));
        assert_eq!(reply["tickets"].as_array().unwrap().len(),1);
        let ticket = &reply["tickets"][0];
        let dispatch = self.call(json!({"ticket":ticket,"observation":{"event":"dispatch","pending":false}}));
        assert!(dispatch["text"].as_str().unwrap().contains(text),"{dispatch}");
        for observation in [json!({"event":"admission"}),json!({"event":"terminal","reason":"stop"})] {
            assert!(self.call(json!({"ticket":ticket,"observation":observation}))["error"].is_null());
        }
        assert_eq!(self.trigger(99,&["currency"])["tickets"],json!([]));
    }
}

#[test]
fn verified_update_invalidates_green_and_refreshes_feedback_but_does_not_intone() {
    let f = Fixture::update_fixture(202);
    f.authorize(); f.register("ci"); f.register("review");
    f.state(State::Current);
    f.remote.lock().unwrap().result = Some("success");
    let current = f.trigger(1,&["currency"]);
    assert_eq!(current["tickets"],json!([]));
    assert_eq!(current["operator_notices"],json!([]));
    assert_eq!(f.server.source_mutations(),0);
    assert_eq!(f.inspect("ci")["record"]["last_pr"]["ci"],"passing");
    f.state(State::Behind);
    f.server.clear_log();
    let next = f.trigger(2,&["currency"]);
    assert_eq!(next["tickets"],json!([]),"{next}");
    let notices = next["operator_notices"].as_array().unwrap();
    assert_eq!(notices.len(),1,"{next}");
    assert!(notices[0]["text"].as_str().unwrap().ends_with("#42: branch includes the examined tip of master."));
    let calls = f.server.requests();
    let i = calls.iter().position(|r| r.method == "PUT").unwrap();
    assert_eq!(calls[i].url,"/repos/acme/widgets/pulls/42/update-branch");
    assert_eq!(calls[i].body,json!({"expected_head_sha":H1}));
    for path in ["/pulls/42", "/branches/master", &format!("/compare/{H1}...{H2}"), &format!("/compare/{B1}...{H2}"), "/reviews", "/check-runs"] {
        assert!(calls[i+1..].iter().any(|r| r.url.contains(path)),"missing {path}");
    }
    assert_eq!(f.inspect("ci")["record"]["last_pr"]["ci"],"pending");
    assert_eq!(f.inspect("review")["record"]["last_pr"]["head"],H2);
    let again = f.trigger(2,&["currency"]);
    assert_eq!(again["operator_notices"],json!([]));
    assert_eq!(again["tickets"],json!([]));
    assert_eq!(f.server.source_mutations(),1);
    assert_eq!(f.inspect("currency")["record"]["ministration"]["verified_head"],H2);
}

#[test]
fn no_write_on_changed_inputs_observation_hold_or_stop() {
    for state in [State::MoveBase, State::MoveHead, State::Retarget, State::Rename, State::Transfer] {
        let f = Fixture::update_fixture(202);
        f.authorize(); f.state(state);
        assert!(f.trigger(1,&[])["notice"].is_string());
        assert_eq!(f.server.source_mutations(),0);
    }
    for scope in ["currency", "review"] {
        let f = Fixture::update_fixture(202);
        f.register(scope); f.trigger(1,&[]);
        assert_eq!(f.server.source_mutations(),0);
    }
    for control in [json!({"op":"hold","scope":"currency","revision":1}),json!({"op":"stop","revision":1})] {
        let f = Fixture::update_fixture(202);
        f.authorize(); f.tool("currency",control);
        assert!(f.trigger(1,&["currency"])["deadline"].is_null());
        assert!(f.server.requests().is_empty());
    }
}

#[test]
fn target_repository_changed_after_ancestry_keeps_effect_unresolved() {
    let f = Fixture::update_fixture(202);
    f.authorize();
    f.state(State::TransferAfterComparison);
    let reply = f.trigger(1,&[]);
    assert!(reply["notice"].is_string(),"{reply}");
    assert_eq!(reply["operator_notices"],json!([]));
    assert!(f.inspect("currency")["unresolved"].is_string());
    assert_eq!(f.server.source_mutations(),1);
}

#[test]
fn another_lineage_sees_invalidated_evidence_and_refreshes_without_a_turn() {
    let f = Fixture::update_fixture(202);
    f.state(State::Current);
    f.remote.lock().unwrap().result = Some("success");
    f.register("ci");
    f.register("review");
    f.trigger(1,&[]);
    let green = f.inspect("ci");
    assert_eq!(green["record"]["last_pr"]["ci"],"passing");
    let agent = json!({"role":"main","lineage":"b".repeat(64)});
    f.state(State::Behind);
    let reg = f.call(json!({"agent":agent,"key":f.key,"request":{"responsibility":"currency",
        "command":{"op":"register","authority":"clean-branch-update","plan":{"next":"examine","due":1}}}}));
    assert!(reg["inspection"].is_object());
    let reply = f.call(json!({"agent":agent,"triggers":[{"resume":true}]}));
    assert_eq!(reply["operator_notices"].as_array().unwrap().len(),1);
    let stale = f.inspect("ci");
    assert_eq!(stale["coverage"],"overdue");
    assert!(stale["record"]["last_success"].is_null());
    assert!(stale["record"]["last_pr"]["ci"].is_null());
    assert_ne!(stale["record"]["revision"],green["record"]["revision"]);
    assert_eq!(f.inspect("review")["record"]["maintenance_head"],H2);
    let refresh = f.call(json!({"triggers":[{}]}));
    assert_eq!(refresh["tickets"],json!([]));
    assert_eq!(f.inspect("ci")["record"]["last_pr"]["ci"],"pending");
    assert_eq!(f.inspect("review")["record"]["last_pr"]["head"],H2);
    assert_eq!(f.server.source_mutations(),1);
}

#[test]
fn interrupted_rejection_escalation_retries_the_same_request_after_fresh_examination() {
    let f = Fixture::update_fixture(422);
    f.authorize();
    f.trigger(1,&[]);
    f.due(); f.trigger(2,&[]);
    f.due();
    let first = f.trigger(3,&[]);
    let ticket = &first["tickets"][0];
    for observation in [json!({"event":"dispatch","pending":false}),json!({"event":"admission"}),
        json!({"event":"terminal","reason":"aborted"})] {
        assert!(f.call(json!({"ticket":ticket,"observation":observation}))["error"].is_null());
    }
    assert_eq!(f.trigger(4,&["currency"])["tickets"],json!([]));
    let path = f.server.state.path().join("daily-driver/rmb").join(format!("main-{}.sqlite", "a".repeat(64)));
    let db = rusqlite::Connection::open(path).unwrap();
    db.execute("UPDATE obligations SET record=json_set(record,'$.plan.due',1,'$.delivery.retry_at',1)", []).unwrap();
    let retry = f.trigger(5,&[]);
    assert_eq!(retry["tickets"][0]["remembrance"],ticket["remembrance"]);
    assert_eq!(f.inspect("currency")["record"]["delivery"]["attempts"],2);
    f.verify_delivery(&retry,"rejected");
    assert_eq!(f.server.source_mutations(),3);
}

#[test]
fn conflict_intones_and_landing_hold_permits_update_against_original_tip() {
    let f = Fixture::update_fixture(202);
    f.authorize(); f.state(State::Conflict);
    f.verify_delivery(&f.trigger(1,&[]),"conflict");
    assert_eq!(f.server.source_mutations(),0);
    let f = Fixture::update_fixture(202);
    f.authorize(); f.state(State::LaterBase);
    f.tool("currency",json!({"op":"hold","scope":"landing","revision":1}));
    let reply = f.trigger(1,&[]);
    assert_eq!(reply["operator_notices"].as_array().unwrap().len(),1);
    assert_eq!(f.server.source_mutations(),1);
    let record = &f.inspect("currency")["record"];
    assert_eq!(record["ministration"]["basis"]["tip"],B1);
    assert_eq!(record["last_pr"]["currency"]["base_tip"],B2);
    assert_eq!(record["last_pr"]["currency"]["includes_base"],false);
}

#[test]
fn acceptance_and_unrelated_heads_are_not_success() {
    let f = Fixture::update_fixture(202);
    f.state(State::Pending);
    f.authorize();
    let first = f.trigger(1,&[]);
    assert_eq!(first["operator_notices"],json!([]));
    assert!(f.inspect("currency")["unresolved"].is_string());
    assert_eq!(f.inspect("currency")["record"]["ministration"]["outcome"],"pending");
    f.remote.lock().unwrap().head=H2;
    for state in [State::Unrelated,State::MissingBase] {
        f.due(); f.state(state);
        let reply = f.trigger(2,&[]);
        assert_eq!(reply["operator_notices"],json!([]));
        assert_eq!(reply["tickets"],json!([]));
        assert!(f.inspect("currency")["unresolved"].is_string());
    }
    f.state(State::Current); f.due();
    assert_eq!(f.trigger(3,&[])["operator_notices"].as_array().unwrap().len(),1);
    assert!(f.inspect("currency")["unresolved"].is_null());
    assert_eq!(f.server.source_mutations(),1);
}

#[test]
fn bounded_rejections_and_unknowns_have_independent_durable_limits() {
    for (response, limit, writes, message) in [(422,3,3,"rejected"),(500,5,1,"outcome unknown")] {
        let f = Fixture::update_fixture(response);
        f.authorize();
        for n in 1..=limit {
            if n > 1 { f.due(); }
            let reply = f.trigger(n,&["currency"]);
            let log = f.server.requests();
            if response == 422 { assert_eq!(log.last().unwrap().method,"PUT"); }
            let record = &f.inspect("currency")["record"];
            if n < limit {
                assert_eq!(reply["tickets"],json!([]));
                assert_eq!(record["ministration"]["retry_at"],reply["deadline"]);
                assert!(reply["deadline"].as_u64().unwrap() >= record["last_success"].as_u64().unwrap()+4_000);
                f.authorize(); f.trigger(n+10,&["currency"]);
                assert_eq!(f.server.requests().len(),log.len());
            } else {
                f.verify_delivery(&reply,message);
                assert_eq!(record["attention"],"exhausted");
            }
        }
        assert_eq!(f.server.source_mutations(),writes);
        assert_eq!(f.inspect("currency")["unresolved"].is_string(),response == 500);
    }
}

#[test]
fn stop_in_flight_and_competing_lineage_cannot_repeat_the_request() {
    let f = Fixture::update_fixture(503);
    f.authorize();
    let key = f.key.clone();
    let path = f.server.state.path().to_owned();
    let root = f.server.root.clone();
    f.remote.lock().unwrap().update.as_mut().unwrap().during = Some(Box::new(move || {
        let request = |command| invoke(&root,&path,json!({"key":key,"request":{"responsibility":"currency","command":command}}));
        let prior = request(json!({"op":"inspect"}));
        assert!(prior["inspection"]["unresolved"].is_string());
        assert_eq!(request(json!({"op":"stop","revision":prior["inspection"]["record"]["revision"]}))["inspection"]["stopped"],true);
    }));
    assert!(f.trigger(1,&[])["deadline"].is_null());
    assert!(f.inspect("currency")["unresolved"].is_string());
    let agent = json!({"role":"main","lineage":"b".repeat(64)});
    let reg = f.call(json!({"agent":agent,"key":f.key,"request":{"responsibility":"currency",
        "command":{"op":"register","authority":"clean-branch-update","plan":{"next":"examine","due":1}}}}));
    assert!(reg["inspection"].is_object());
    let reply = f.call(json!({"agent":agent,"triggers":[{"resume":true}]}));
    assert!(reply["error"].is_null(),"{reply}");
    assert_eq!(f.server.source_mutations(),1);
}
