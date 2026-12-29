#!/usr/bin/env python3
"""Measure child ownership across real Omp resume/restore in an isolated home.

A scripted localhost provider creates one bounded child and returns constants.
Only allowlisted session/agent metadata is printed. No credentials or GitHub
access are used, and no live session or PR is touched.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("inbox_probe", ROOT / "scripts/probe-pr-inbox.py")
FIXTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FIXTURE)
COUNTS = {}
ACK_PATH = None
DELIVERIES = []
LEGACY_ACTIVE = None
LEGACY_DATABASE = None
LEGACY_FILE = None
LEGACY_RESULTS = []
ORDINARY_RESULTS = []


def text(content):
    """Read only synthetic provider input produced by this isolated fixture."""
    return content if isinstance(content, str) else "\n".join(part.get("text", "") for part in content or [] if isinstance(part, dict))


class Provider(BaseHTTPRequestHandler):
    """Drive actual title/task/write calls with a credential-free local model."""

    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        markers = ("SPAWN_CHILD_PROOF","ROOT_RELAY_CHILD","Recovery carrier only:",
                   "DAILY_DRIVER_PR_DELIVERY","CHILD_RELAY","CHILD_PROOF_TARGET","CHILD_COLD_DIRECT",
                   "LEGACY_SQLITE_PROOF","ORDINARY_TOOL_PROOF")
        latest_index = max((i for i,m in enumerate(body.get("messages",[]))
                            if m.get("role") == "user" and any(marker in text(m.get("content","")) for marker in markers)),
                           default=-1)
        prompt = text(body["messages"][latest_index].get("content","")) if latest_index>=0 else ""
        phase = ("legacy" if "LEGACY_SQLITE_PROOF" in prompt
                 else "ordinary" if "ORDINARY_TOOL_PROOF" in prompt
                 else "spawn" if "SPAWN_CHILD_PROOF" in prompt else "relay"
                 if "ROOT_RELAY_CHILD" in prompt or "Recovery carrier only:" in prompt
                 else "receipt" if "DAILY_DRIVER_PR_DELIVERY" in prompt
                 else "ack" if "CHILD_RELAY" in prompt else "child")
        index = COUNTS.get(phase, 0)
        COUNTS[phase] = index + 1
        if phase == "receipt" or "Recovery carrier only:" in prompt:
            index = sum(m.get("role") == "tool" for m in body["messages"][latest_index+1:])
        call = None
        if phase == "legacy":
            tool_results = [message for message in body["messages"][latest_index+1:] if message.get("role") == "tool"]
            if tool_results:
                LEGACY_RESULTS.append({"prompt":prompt,"tool_result":text(tool_results[-1].get("content",""))})
            else:
                import re
                match = re.search(r"DAILY_DRIVER_PR_LEGACY (\S+) (\d+) (\S+)", prompt)
                assert match, prompt
                identity = match[1]
                mode = prompt.split("LEGACY_SQLITE_PROOF ", 1)[1].split()[0]
                if mode != "valid":
                    actor = LEGACY_ACTIVE.ActiveSupervisor(LEGACY_DATABASE)
                    try:
                        if mode == "queued":
                            with actor.ledger.transaction():
                                actor.db.execute("UPDATE authorities SET legacy_running=0 WHERE identity=?",(identity,))
                        elif mode in ("hold","stop"):
                            # This callback runs inside the legacy turn the drain waits for, so a
                            # blocking drain here would wait on itself. Publish the fence and let
                            # the drain report the still-running turn at once.
                            fenced = actor.control(identity,mode,f"fixture {mode} before supervised tool boundary",timeout=0)
                            assert fenced["control"]["operation"] == mode, fenced["control"]
                            assert fenced["control"]["drain"] != "complete", fenced["control"]
                        elif mode == "transfer":
                            with actor.ledger.transaction():
                                actor.db.execute("UPDATE authorities SET state='active' WHERE identity=?",(identity,))
                        elif mode == "missing":
                            with actor.ledger.transaction():
                                actor.db.execute("DELETE FROM authorities WHERE identity=?",(identity,))
                        elif mode == "token":
                            with actor.ledger.transaction():
                                actor.db.execute("UPDATE authorities SET legacy_delivery=? WHERE identity=?",
                                    ("replacement-token",identity))
                        elif mode == "epoch":
                            with actor.ledger.transaction():
                                actor.db.execute("UPDATE authorities SET epoch=epoch+1 WHERE identity=?",(identity,))
                        else:
                            raise AssertionError(mode)
                    finally:
                        actor.close()
                call = ("read", {"path":str(LEGACY_FILE)})
        elif phase == "ordinary":
            tool_results = [message for message in body["messages"][latest_index+1:] if message.get("role") == "tool"]
            if tool_results:
                ORDINARY_RESULTS.append(text(tool_results[-1].get("content","")))
            else:
                call = ("read", {"path":str(LEGACY_FILE)})
        if phase == "spawn" and index == 0:
            call = ("daily_driver_set_session_title", {"title": "Child ownership proof"})
        elif phase == "spawn" and index == 1:
            call = ("task", {"i":"Running isolated child proof", "context":"Isolated ownership proof; no external services.",
                "tasks":[{"agent":"child-proof", "name":"ChildProof", "task":"CHILD_PROOF_TARGET: return CHILD_PARKED with no tools.",
                          "solutionSpace":"Return the specified constant in the isolated harness."}]})
        elif phase == "spawn" and index == 2:
            call = ("wait", {"i":"Waiting for isolated child"})
        elif phase == "relay" and index == 0:
            if "Recovery carrier only:" in prompt and (ACK_PATH.parent / "stop-before-child-dispatch").exists():
                spec = importlib.util.spec_from_file_location("queued_stop_product", ROOT / "scripts/pr-active-supervisor.py")
                product = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(product)
                actor = product.ActiveSupervisor(ACK_PATH.parent / "active.sqlite")
                try:
                    actor.control("isolated.example/fixture/active/8","stop","isolated queued stop")
                finally:
                    actor.close()
            call = ("write", {"i":"Reattaching isolated child", "path":"agent://ChildProof",
                "content":"CHILD_RELAY: persist CHILD_WORK_ACK using the native write tool, then return CHILD_RESUMED."})
        elif phase == "relay" and index == 1:
            call = ("wait", {"i":"Waiting for reattached child"})
        elif phase == "ack" and index == 0:
            call = ("write", {"i":"Acknowledging resumed child work", "path":str(ACK_PATH), "content":"CHILD_WORK_ACK\n"})
        elif phase == "receipt" and index in (0, 1, 2):
            import re
            token = re.search(r"DAILY_DRIVER_PR_DELIVERY (\S+) (\d+) (\d+) (\S+)", prompt)
            host, owner, repository, number = token[1].split("/")
            url = f"https://{host}/{owner}/{repository}/pull/{number}"
            call_id = f"receipt-{token[2]}-{index}"
            if "pr-supervisor-work" not in prompt:
                if index == 0:
                    DELIVERIES.append((token[1],int(token[2])))
                    call = ("daily_driver_pr_inbox_receipt", {"identity":token[1],"generation":int(token[2]),
                                                              "fence":int(token[3]),"admission":token[4]})
            elif index == 0:
                # The one supervision operation accepts the bound delivery with a fresh read.
                DELIVERIES.append((token[1],int(token[2])))
                call = ("daily_driver_pr_supervise", {"url":url})
            elif index == 1:
                # A native read of PR-specific evidence; a supervision result itself is not progress.
                evidence = ACK_PATH.parent / "pr-evidence.txt"
                evidence.write_text(f"{url}: isolated proof settled\n")
                call = ("read", {"path":str(evidence)})
            else:
                # Record progress citing that persisted native result, so the turn end does not requeue.
                call = ("daily_driver_pr_supervise", {"url":url,"continuation":{
                    "waitFor":{"kind":"merge","ref":"isolated proof settled"},
                    "evidenceRefs":[{"toolCallId":f"receipt-{token[2]}-1"}]}})
        if call:
            name, parameters = call
            message = {"role":"assistant", "tool_calls":[{"index":0,"id":call_id if phase == "receipt" else f"{phase}-{index}","type":"function",
                "function":{"name":name,"arguments":json.dumps(parameters)}}]}
            finish = "tool_calls"
        else:
            message = {"role":"assistant", "content":"CHILD_RESUMED" if "CHILD_RELAY" in prompt else "PROOF_SETTLED"}
            finish = "stop"
        chunks = [
            {"id":"child-proof","object":"chat.completion.chunk","model":"proof","choices":[{"index":0,"delta":message}]},
            {"id":"child-proof","object":"chat.completion.chunk","model":"proof","choices":[{"index":0,"delta":{},"finish_reason":finish}],
             "usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}},
        ]
        payload = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def state(rpc, identifier, command):
    """Read a supported RPC state command without publishing full snapshots."""
    rpc.send({"id":identifier,"type":command})
    response = rpc.until(lambda frame: frame.get("type") == "response" and frame.get("id") == identifier)
    assert response.get("success"), {"command":command,"success":False}
    return response.get("data", {})


def agents(snapshot):
    """Normalize only the documented registry snapshot's synthetic fixture data."""
    if isinstance(snapshot, list):
        return snapshot
    for key in ("agents", "subagents"):
        if isinstance(snapshot.get(key), list):
            return snapshot[key]
    raise AssertionError({"registry_response_keys": sorted(snapshot)})


def main():
    """Compare actual agent bindings, not just a saved session's continued text."""
    global ACK_PATH, LEGACY_ACTIVE, LEGACY_DATABASE, LEGACY_FILE, LEGACY_RESULTS, ORDINARY_RESULTS
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="omp-child-ownership-") as temporary:
            base = Path(temporary)
            ACK_PATH = base / "child-work-ack.txt"
            home = base / "home"
            agent = home / ".omp/agent"
            (agent / "agents").mkdir(parents=True)
            (base / "sandbox").mkdir()
            (agent / "config.yml").write_text("model: cold-proof/proof\n")
            (agent / "models.yml").write_text("providers:\n  cold-proof:\n"
                f"    baseUrl: http://127.0.0.1:{server.server_address[1]}/v1\n"
                "    api: openai-completions\n    apiKey: isolated-proof\n    models:\n"
                "      - id: proof\n        name: Child proof\n        api: openai-completions\n"
                "        contextWindow: 131072\n        maxTokens: 1024\n"
                "        cost: {input: 0, output: 0, cacheRead: 0, cacheWrite: 0}\n")
            (agent / "agents/child-proof.md").write_text("---\nname: child-proof\ndescription: Isolated child ownership proof\nmodel: cold-proof/proof\n---\nReturn only the requested constant. Never use a network or tool.\n")
            metadata_path = base / "agent-metadata.jsonl"
            (agent / "extensions").mkdir()
            observer = agent / "extensions/metadata.js"
            observer.write_text('''import { appendFileSync } from "node:fs";
export default function(pi) {
 pi.on("before_agent_start", (_event,ctx) => {
  appendFileSync(''' + json.dumps(str(metadata_path)) + ''',JSON.stringify({
   session:ctx.sessionManager.getSessionId(),file:ctx.sessionManager.getSessionFile(),
   agent:{kind:ctx.agent.kind,id:ctx.agent.id,name:ctx.agent.name,parentId:ctx.agent.parentId}
  })+"\\n",{mode:0o600});
 });
}
''')
            (agent / "config.yml").write_text("model: cold-proof/proof\nextensions:\n  - " + json.dumps(str(observer)) + "\n")
            env = {key:os.environ[key] for key in ("PATH","LANG","TERM","TMPDIR") if key in os.environ}
            env["HOME"] = str(home)
            fake_rmb = home / ".cargo" / "bin" / "rmb"
            fake_rmb.parent.mkdir(parents=True, exist_ok=True)
            fake_rmb.write_text(
                "#!/bin/sh\ncat >/dev/null\necho '{\"version\":1,\"allow\":true,\"inspection\":{},\"deadline\":null}'\n",
                encoding="utf-8",
            )
            fake_rmb.chmod(0o700)
            for key in ("XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_STATE_HOME","XDG_CACHE_HOME"):
                env[key] = str(home / key.lower())
            extensions = [ROOT / "extensions/daily-driver.js", observer]
            inbox = FIXTURE.INBOX.Inbox(base / "inbox.sqlite")
            env["DAILY_DRIVER_PR_INBOX"] = str(inbox.path)
            env["DAILY_DRIVER_PR_SUPERVISOR"] = str(inbox.path)
            # The runtime extension installs the inbox itself once a supervisor
            # database is configured; listing it again would bind a second
            # owner to the same session and trip the live-owner fence.
            rpc = FIXTURE.Rpc(base, env, extensions=extensions, tools="read,write,task,wait")
            try:
                rpc.send({"id":"spawn","type":"prompt","message":"SPAWN_CHILD_PROOF: run the single isolated child."})
                rpc.terminal()
                root_state = state(rpc, "root-state", "get_state")
                before = state(rpc, "children", "get_subagents")
            finally:
                rpc.close()
            metadata = [json.loads(line) for line in metadata_path.read_text().splitlines()]
            child = next((entry for entry in metadata if entry["agent"]["kind"] == "sub"), None)
            assert child, {"metadata_kinds":[item["agent"]["kind"] for item in metadata],"counts":COUNTS}
            child_header = None
            with open(child["file"]) as source:
                for _ in range(3):
                    entry = json.loads(source.readline())
                    if entry.get("type") == "session":
                        child_header = {key:entry.get(key) for key in ("id","parentSession","cwd")}
                        break
            attempts = []
            for flag in ("--resume", "--restore"):
                try:
                    restored = FIXTURE.Rpc(base, env, extensions=extensions, extra_args=[flag,root_state["sessionFile"]], tools="read,write,task,wait")
                except AssertionError as error:
                    if flag == "--restore" and "--restore requires an interactive terminal" in str(error):
                        attempts.append({"flag":flag,"unsupported":"requires interactive terminal; RPC rejected"})
                        continue
                    raise
                try:
                    children = state(restored, "restored-children", "get_subagents")
                    snapshots = agents(children)
                    attempts.append({"flag":flag,"children":[{key:item.get(key) for key in ("id","name","status","sessionFile")} for item in snapshots]})
                    # The visible RPC registry is not the native write resolver.
                    # Exercise revival even when get_subagents returns no entries.
                    COUNTS["relay"] = 0
                    COUNTS["ack"] = 0
                    restored.send({"id":"relay","type":"prompt","message":"ROOT_RELAY_CHILD: reattach only the existing ChildProof child."})
                    restored.terminal()
                    recovered = [json.loads(line) for line in metadata_path.read_text().splitlines()]
                    resumed_children = [entry for entry in recovered[len(metadata):]
                                        if entry["session"] == child["session"]]
                    attempts[-1].update({
                        "relay_requested": True,
                        "child_bindings": [entry["agent"] for entry in resumed_children],
                        "correct_child_binding": any(entry["agent"] == child["agent"] for entry in resumed_children),
                        "persisted_work_ack": ACK_PATH.exists() and ACK_PATH.read_text() == "CHILD_WORK_ACK\n",
                    })
                finally:
                    restored.close()
            owner = dict(inbox.db.execute("SELECT * FROM owners WHERE session=?", (child["session"],)).fetchone())
            inbox.enqueue("isolated.example/fixture/project/7", child["session"], 1, {"action":"isolated receipt"})
            COUNTS["relay"] = COUNTS["receipt"] = 0
            with patch.dict(os.environ, env, clear=True):
                host_result = FIXTURE.HOST.activate(inbox, owner, "omp", timeout=30)
            assert host_result == "received", host_result
            assert inbox.get("isolated.example/fixture/project/7")["status"] == "received"
            active_spec = importlib.util.spec_from_file_location("active_proof", ROOT / "scripts/probe-pr-active-supervisor.py")
            active_proof = importlib.util.module_from_spec(active_spec)
            active_spec.loader.exec_module(active_proof)
            active_summary = active_proof.run(base, env, inbox, owner)
            assert [generation for identity, generation in DELIVERIES if identity == active_proof.IDENTITY] == \
                active_summary["native_work_acceptances"], DELIVERIES
            LEGACY_ACTIVE = active_proof.ACTIVE
            LEGACY_DATABASE = inbox.path
            LEGACY_FILE = base / "legacy-tool-input.txt"
            LEGACY_FILE.write_text("legacy-fixture-content\n")
            legacy_actor = LEGACY_ACTIVE.ActiveSupervisor(LEGACY_DATABASE)
            try:
                for number, mode in enumerate(("valid","queued","hold","stop","transfer","token","epoch","missing"), start=10):
                    # Registration requires a registered non-primary task worktree; reuse the
                    # linked fixture worktree the active proof provisioned, on its own branch.
                    context = {"session":"legacy-fixture-owner","worktree":str(base / "active-task"),
                        "branch":"isolated-proof","task":"bounded legacy admission query proof"}
                    registered = legacy_actor.register("isolated.example","fixture/legacy",number,"fixture-author",context)
                    identity = registered["identity"]
                    admitted = legacy_actor.legacy_wake(identity,"admit",context={
                        "message":"Use the supervised legacy SQLite proof only.","delaySeconds":30})
                    assert admitted["authorized"], admitted
                    LEGACY_RESULTS.clear()
                    proof = FIXTURE.Rpc(base,env,extensions=extensions,tools="read")
                    try:
                        proof.send({"id":f"legacy-{mode}","type":"prompt","message":
                            f"DAILY_DRIVER_PR_LEGACY {identity} {admitted['epoch']} {admitted['token']}\n"
                            f"LEGACY_SQLITE_PROOF {mode}"})
                        proof.terminal()
                    finally:
                        proof.close()
                    assert len(LEGACY_RESULTS) == 1, LEGACY_RESULTS
                    observed = LEGACY_RESULTS[0]["tool_result"]
                    if mode in ("valid","queued"):
                        assert "legacy-fixture-content" in observed, {"mode":mode,"tool_result":observed}
                    else:
                        assert "legacy-fixture-content" not in observed, {"mode":mode,"tool_result":observed}
                        assert "Legacy admission" in observed, {"mode":mode,"tool_result":observed}
            finally:
                legacy_actor.close()
            ORDINARY_RESULTS.clear()
            ordinary = FIXTURE.Rpc(base,env,extensions=extensions,tools="read")
            try:
                ordinary.send({"id":"ordinary-tool","type":"prompt","message":"ORDINARY_TOOL_PROOF"})
                ordinary.terminal()
            finally:
                ordinary.close()
            assert len(ORDINARY_RESULTS) == 1, ORDINARY_RESULTS
            assert "legacy-fixture-content" in ORDINARY_RESULTS[0], ORDINARY_RESULTS
            recorded_child = dict(inbox.db.execute("SELECT * FROM owners WHERE session=?", (child["session"],)).fetchone())
            inbox.close()
            # A child reopened directly runs as a main session. The inbox must refuse that
            # replacement of the recorded sub binding; the parent-mediated resume above is the
            # supported recovery route.
            refusal = None
            direct = None
            try:
                direct = FIXTURE.Rpc(base, env, extensions=extensions, extra_args=["--resume",child["file"]],tools="read,write")
                direct.send({"id":"direct","type":"prompt","message":"CHILD_COLD_DIRECT: return the bounded constant."})
                direct.terminal()
            except AssertionError as error:
                refusal = str(error)
            finally:
                if direct:
                    direct.close()
            assert refusal and "PR inbox recorded agent binding changed; refusing replacement" in refusal, refusal
            reopened = FIXTURE.INBOX.Inbox(base / "inbox.sqlite")
            try:
                after = dict(reopened.db.execute("SELECT * FROM owners WHERE session=?", (child["session"],)).fetchone())
            finally:
                reopened.close()
            assert after == recorded_child, "a refused direct resume changed the recorded child owner"
            print(json.dumps({"original_child_agent":child["agent"],
                "direct_child_resume":"refused: recorded sub binding retained",
                "child_header_has_parent":bool(child_header and child_header.get("parentSession")),
                "original_children":len(agents(before)),"root_recovery":attempts,
                "parent_adapter_receipt":host_result,
                "active_lifecycle":active_summary,
                "legacy_sqlite_boundaries":["valid running","valid queued","held","stopped","transferred",
                    "token mismatch","epoch mismatch","missing authority"],
                "ordinary_tool_without_legacy_token":True,
                "external_requests":0},indent=2))
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
