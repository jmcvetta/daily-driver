#!/usr/bin/env python3
"""Exercise the shipped extension and Rust binary with isolated Omp agents."""
import json
import os
from pathlib import Path
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from probe_rpc import Rpc
KEY = "pr:fixture.example/team/repo#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac"


def watch(op, *, key=KEY, responsibility="currency", **args):
    """Send only the public tool arguments, never an agent or session id."""
    request = {"responsibility": responsibility, "command": {"op": op, **args}}
    return "daily_driver_watch", {"action": "rmb", "key": key, "request": json.dumps(request)}


def examine(subjects):
    """Ask Rust to examine subjects; native facts come only from Omp."""
    return "daily_driver_watch", {
        "action": "rmb", "key": KEY,
        "request": json.dumps({"examine": {"subjects": subjects}}),
    }


FIXTURE_JS = """export default pi => {
  pi.registerTool({
    name: "rmb_fixture_job", label: "fixture", description: "disposable native job",
    parameters: pi.zod.object({}),
    execute: async (_a, _b, _c, _d, ctx) => {
      const sid = ctx.sessionManager.getSessionId();
      const ref = pi.pi.AgentRegistry.global().list().find(r => r.session && r.session.asyncJobManager);
      const manager = ref?.session?.asyncJobManager;
      if (!manager) return { content: [{ type: "text", text: "no native manager" }], details: {} };
      const ownerId = ref.session.getAgentId?.() ?? ref.session.agentId;
      const jobId = manager.register("task", "disposable-result", async () => {
        await new Promise(resolve => setTimeout(resolve, 600));
        return "LIVE_CHILD_RESULT_1527_OK";
      }, { ownerId });
      return { content: [{ type: "text", text: JSON.stringify({ jobId }) }], details: { jobId } };
    }
  });
};
"""


TITLE = ("daily_driver_set_session_title", {"title": "Obligation proof"})
REGISTER = watch("register", authority="observe", plan={"next": "wait-ci", "due": 2000000000000})
INSPECT = watch("inspect")
INSTALL_KEY = "pr:github.com/example/project#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac"
INSTALL_REGISTER = watch("register", key=INSTALL_KEY, responsibility="currency", authority="observe",
                         plan={"next": "wait-ci", "due": 2000000000000})
INSTALL_INSPECT = watch("inspect", key=INSTALL_KEY, responsibility="currency")
DUE = watch("register", authority="observe", plan={"next": "wait-ci", "due": 1})
TEXT = "fixture.example/team/repo#42: CI failed."
SCENARIOS = {
    "RMB_MAIN": [TITLE, REGISTER, watch("hold", revision=1, scope="landing"), INSPECT,
                 ("task", {"i": "Running disposable proof", "context": "Local isolated sessions only.",
                           "tasks": [{"agent": "proof", "name": "ChildProof", "task": "RMB_CHILD",
                                      "solutionSpace": "Use only extension tools in this test."}]}),
                 ("wait", {"i": "Waiting for disposable child"})],
    "RMB_INSTALL": [TITLE, INSTALL_REGISTER, INSTALL_INSPECT],
    "RMB_CHILD": [TITLE, INSPECT, REGISTER, INSPECT],
    "RMB_RESUME": [TITLE, INSPECT],
    "RMB_FORK": [TITLE, REGISTER, INSPECT],
    "RMB_OTHER": [TITLE, INSPECT],
    "RMB_EXAMINE": [
        examine([{"variant": "worker-status", "jobs": ["absent-worker-job-id"]}]),
        examine([{"variant": "unlisted-shell", "command": "touch rmb-marker-never"}]),
    ],
    "RMB_LIVE_WORKER": [
        ("rmb_fixture_job", {}),
        examine([{"variant": "worker-status", "jobs": ["__JOB_ID__"]}]),
        ("bash", {"command": "sleep 1.5"}),
        examine([{"variant": "worker-status", "jobs": ["__JOB_ID__"]}]),
    ],
    "INTONE_MAIN": [TITLE, DUE],
    "INTONE_CHILD": [TITLE, DUE],
    "INTONE_PARENT": [TITLE, ("task", {"i": "Checking child delivery", "context": "Use only local tools.",
                                      "tasks": [{"agent": "proof", "name": "Recipient", "task": "INTONE_CHILD",
                                                 "solutionSpace": "Use the local extension only."}]}),
                      ("wait", {"i": "Waiting for child delivery"})],
}


class Provider(BaseHTTPRequestHandler):
    """Drive real tool calls, collecting the results Omp sends back to the model."""

    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if hasattr(self.server, "inputs"):
            self.server.inputs.append(body)
        messages = json.loads(body)['messages']
        phase = next((phase for message in reversed(messages) if message["role"] == "user"
                      for phase in SCENARIOS if phase in str(message["content"])), None)
        if messages[-1]["role"] == "user" and getattr(self.server, "expected", TEXT) in str(messages[-1]["content"]):
            self.server.deliveries.append(messages[-1]["content"])
            phase = "DELIVERY"
        results = self.server.results
        for message in messages:
            if message.get("role") == "tool":
                results[message.get("tool_call_id")] = message.get("content")
                match = re.search(r'"jobId"\s*:\s*"([^"]+)"', str(message.get("content", "")))
                if match:
                    self.server.job_id = match.group(1)
        index = self.server.counts.get(phase, 0)
        self.server.counts[phase] = index + 1
        if index < len(SCENARIOS.get(phase, [])):
            tool, arguments = SCENARIOS[phase][index]
            arguments = json.loads(json.dumps(arguments).replace("__JOB_ID__", getattr(self.server, "job_id", "")))
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "type": "function", "id": f"{phase}-{index}",
                     "function": {"name": tool, "arguments": json.dumps(arguments)}}]}
            finish = "tool_calls"
        else:
            delta, finish = {"role": "assistant", "content": "Proof complete"}, "stop"
        chunks = [{"id": "proof", "object": "chat.completion.chunk", "model": "proof", "choices": [choice]}
                  for choice in ({"index": 0, "delta": delta}, {"index": 0, "delta": {}, "finish_reason": finish})]
        payload = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def exercise(server, base, managed_install=False):
    home = base / "home"
    profile = home / ".omp/agent"
    (profile / "agents").mkdir(parents=True)
    (base / "sandbox").mkdir()
    extension = ROOT / "extensions/daily-driver.js"
    config = "model: cold-proof/proof\n"
    if not managed_install:
        config += f'extensions:\n  - {json.dumps(str(extension))}\n'
    (profile / "config.yml").write_text(config)
    (profile / "agents/proof.md").write_text("---\nname: proof\ndescription: Isolated proof\nmodel: cold-proof/proof\n---\nUse the local extension only.\n")
    (profile / "models.yml").write_text(f"""providers:
  cold-proof:
    baseUrl: http://127.0.0.1:{server.server_port}/v1
    api: openai-completions
    apiKey: isolated-fixture
    models:
      - id: proof
        name: Proof
        contextWindow: 131072
        maxTokens: 1024
""")
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_STATE_HOME": str(home / "state")}
    if managed_install:
        env = {
            "PATH": os.environ["PATH"], "HOME": str(home),
            "XDG_STATE_HOME": str(home / "state"), "XDG_CACHE_HOME": str(home / "cache"),
            "XDG_CONFIG_HOME": str(home / "config"), "XDG_DATA_HOME": str(home / "data"),
        }
        subprocess.run(["omp", "plugin", "link", "."], cwd=ROOT, env=env, check=True, timeout=60)
        fixture_bin = base / "fixture-bin"
        fixture_bin.mkdir()
        cargo_log = base / "forbidden-cargo.log"
        for executable_name in ("cargo", "rustc"):
            blocker = fixture_bin / executable_name
            blocker.write_text(f"#!/bin/sh\necho called >> {json.dumps(str(cargo_log))}\nexit 99\n")
            blocker.chmod(0o755)
        requests = base / "release-requests"
        prebuilt = ROOT / "rmb/target/debug/rmb"
        assert prebuilt.is_file(), "build the test binary before running this proof"
        python = fixture_bin / "python3"
        python.write_text(f'''#!{sys.executable}
import hashlib, json, os, runpy, sys
from pathlib import Path
if len(sys.argv) != 4 or not sys.argv[1].endswith("/scripts/rmb_release.py"):
    os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])
helper, plugin, target = sys.argv[1:]
module = runpy.run_path(helper)
binary = Path({str(prebuilt)!r}).read_bytes()
version, native_target = module["release_identity"](Path(plugin))
asset = "rmb-" + native_target
base = "https://github.com/jmcvetta/daily-driver/releases/download/v" + version + "/" + asset
def download(url, limit):
    with open({str(requests)!r}, "a") as log:
        log.write(url + "\\n")
    if url == base + ".sha256":
        return (hashlib.sha256(binary).hexdigest() + "  " + asset + "\\n").encode()
    if url == base:
        return binary
    raise AssertionError(url)
module["acquire"].__defaults__ = (download,)
sys.argv = [helper, plugin, target]
sys.exit(module["main"]())
''')
        python.chmod(0o755)
        env["PATH"] = f"{fixture_bin}:{env['PATH']}"
    else:
        env["DAILY_DRIVER_RMB"] = str(ROOT / "rmb/target/debug/rmb")

    fixture_ext = base / "native-job-fixture.mjs"
    fixture_ext.write_text(FIXTURE_JS)
    def session(phase, args=(), timeout=30):
        rpc = Rpc(base, env, extensions=None if managed_install else [extension, str(fixture_ext)], extra_args=args,
                  tools="read,task,wait,bash" if managed_install else "read,task,wait,bash,rmb_fixture_job",
                  timeout=timeout)
        try:
            rpc.send({"type": "prompt", "message": phase})
            rpc.terminal()
            rpc.send({"type": "get_state", "id": phase})
            state = rpc.until(lambda f: f.get("id") == phase and f.get("type") == "response")["data"]["sessionFile"]
            if managed_install:
                stderr_text = (base / "seed.stderr").read_text(encoding="utf-8")
                assert "Failed to load extension" not in stderr_text, stderr_text
                for frame in rpc.seen:
                    if frame.get("method") == "notify":
                        encoded = json.dumps(frame)
                        assert "Remembrancer unavailable" not in encoded and "Remembrancer:" not in encoded, (frame, server.results)
            return state
        finally:
            rpc.close()

    if managed_install:
        def tool_text(key):
            value = server.results.get(key)
            assert value, (key, server.counts, server.results)
            if isinstance(value, list):
                value = value[0]["text"]
            return value

        def prove_registration(timeout):
            server.counts.clear()
            server.results.clear()
            session("RMB_INSTALL", timeout=timeout)
            title_result = tool_text("RMB_INSTALL-0")
            assert title_result and "error" not in str(title_result).lower()[:20], title_result
            responses = []
            for call in ("RMB_INSTALL-1", "RMB_INSTALL-2"):
                response = json.loads(tool_text(call))
                assert "inspection" in response and not response.get("error"), (call, response)
                assert response["inspection"]["record"]["plan"]["next"] == "wait-ci", response
                assert response["inspection"]["agent"]["role"] == "main", response
                responses.append(response)
            assert responses[0]["inspection"] == responses[1]["inspection"], (responses, server.results)

        executable = home / ".cargo" / "bin" / "rmb"
        print("Loading the linked plugin in a fresh unrelated project.", flush=True)
        prove_registration(timeout=2400)
        assert executable.is_file() and os.access(executable, os.X_OK)
        original = executable.stat()

        release_requests = requests.read_text().splitlines()
        assert len(release_requests) == 2, release_requests
        assert release_requests[0] == release_requests[1] + ".sha256", release_requests
        assert not cargo_log.exists(), "installation must not invoke a Rust toolchain"

        print("Checking managed reload without reinstall.", flush=True)
        prove_registration(timeout=90)
        current = executable.stat()
        assert os.path.samestat(original, current) and current.st_mtime_ns == original.st_mtime_ns
        assert not cargo_log.exists(), "reload must not invoke cargo when managed rmb exists"
        assert requests.read_text().splitlines() == release_requests

        print("Checking explicit override bypasses installation.", flush=True)
        override = home / "explicit-rmb"
        executable.rename(override)
        env["DAILY_DRIVER_RMB"] = str(override)
        prove_registration(timeout=90)
        assert not executable.exists() and override.stat().st_ino == original.st_ino
        assert not cargo_log.exists(), "override must not invoke cargo"
        assert requests.read_text().splitlines() == release_requests
        print("Real register/inspect passed after installation, on reload and with an override.")
        return

    if sys.argv[1:] == ["--migration"]:
        from probe_rmb_migration import proof
        return proof(base, env, extension, server, Rpc)
    if sys.argv[1:] == ["--notice"]:
        from probe_rmb_notice import isolation
        return isolation(base, env, extension, server, Rpc)

    if sys.argv[1:] in (["--pr"], ["--ministration"]):
        from probe_rmb_pr import proof
        return proof(base, env, extension, server, Rpc, SCENARIOS, TITLE, KEY,
                     updates=sys.argv[1] == "--ministration")

    if sys.argv[1:] == ["--intonation"]:
        (home / "state").mkdir()
        return intonation(base, env, extension, server)

    original = session("RMB_MAIN")
    # Seed a crash snapshot in the disposable store only. The public tool cannot
    # submit evidence. Rust integration tests exercise the actual transitions.
    database, = (home / "state/daily-driver/rmb").glob("main-*.sqlite")
    pending = "d66a0dfd-eaaf-46b6-8d03-030e0f6a8155"
    snapshot = {
        "revision": 13,
        "ministration": {"request": pending, "started": 123, "observed": None, "outcome": "pending",
                          "basis": None, "submissions": 0, "checks": 0, "retry_at": None,
                          "display": None, "verified_head": None},
        "delivery": {"remembrance": "8008af9d-574c-4494-a8dc-5d7900dbb130", "state": "rejected",
                     "revision": 12, "started": 124, "attempts": 5, "remaining": 0},
    }
    db = sqlite3.connect(database)
    try:
        with db:
            record = json.loads(db.execute("SELECT record FROM obligations").fetchone()[0])
            record.update(snapshot)
            db.execute("UPDATE obligations SET record=?", (json.dumps(record),))
    finally:
        db.close()
    session("RMB_RESUME", ["--session", original])
    assert session("RMB_FORK", ["--fork", original]) != original
    session("RMB_OTHER")
    session("RMB_EXAMINE")
    live_session_file = session("RMB_LIVE_WORKER")
    results = server.results

    def result(key):
        value = results.get(key)
        assert value, (key, server.counts, results)
        if isinstance(value, list):
            value = value[0]["text"]
        assert value.startswith("{"), (key, value)
        return json.loads(value)

    owner = result("RMB_MAIN-1")["inspection"]
    assert owner["agent"]["role"] == "main"
    held = result("RMB_MAIN-2")["inspection"]
    assert held["record"]["holds"] == ["landing"]
    assert result("RMB_MAIN-3")["inspection"] == held
    # Resume reconciles the pending request. Without a connected fact source
    # it must preserve the original attempt and budget, not invent success.
    resumed = result("RMB_RESUME-1")["inspection"]
    fork = result("RMB_FORK-1")["inspection"]
    assert fork == result("RMB_FORK-2")["inspection"]
    for view, revision in ((resumed, 14), (fork, 15)):
        saved = view["record"]
        assert view["unresolved"] == pending and view["coverage"] == "failed"
        assert saved["revision"] == revision and saved["failure"][0] == "incomplete", view
        assert saved["last_success"] is None and saved["holds"] == ["landing"]
        assert saved["ministration"] == snapshot["ministration"] and saved["delivery"] == snapshot["delivery"]
        assert saved["plan"]["due"] <= saved["failure"][1] + 30_000
    for key in ("RMB_CHILD-1", "RMB_OTHER-1"):
        assert "not found" in result(key)["error"]
    child = result("RMB_CHILD-2")["inspection"]
    assert child["agent"]["role"] == "sub" and child["agent"] != owner["agent"]
    assert child["record"]["holds"] == [] and result("RMB_CHILD-3")["inspection"] == child
    worker = result("RMB_EXAMINE-0")["evidence"][0]
    assert worker["variant"] == "worker-status" and worker["facts"] is None
    assert worker["outcome"] == "insufficient-evidence", worker
    assert worker["insufficient"]["kind"] == "missing-worker", worker
    unlisted = result("RMB_EXAMINE-1")
    assert "error" in unlisted and "evidence" not in unlisted, unlisted
    assert not (base / "sandbox/rmb-marker-never").exists()
    print("Omp main and child isolated; resume and fork preserved controls, request and budget; unrelated session denied")
    print("Live Omp native worker facts reached Rust and unlisted variant with command was refused")
    live = result("RMB_LIVE_WORKER-3")["evidence"][0]
    assert live["outcome"] == "complete", live
    workers = live["facts"]["workers"]
    assert workers[0]["state"] == "terminated", workers
    assert "LIVE_CHILD_RESULT_1527_OK" in (workers[0]["result"] or ""), workers
    slots = live["facts"]["available_capacity"]
    assert isinstance(slots, int) and 0 <= slots <= 100, live["facts"]
    assert "running_jobs" not in live["facts"], live["facts"]
    print("Live Omp native job resultText and native availableSlots capacity verified")
    lifecycle(base, env, original, database, extension, server)
    intonation(base, env, extension, server)


def intonation(base, env, extension, server):
    """Exercise the production transport, replacing only the workflow consumer."""
    state = Path(env["XDG_STATE_HOME"])
    failure = state / "failed"
    failure.touch()
    log = base / "transport"
    binary = Path(env["DAILY_DRIVER_RMB"])
    consumer = binary.parent / "examples/intonation"
    assert consumer.is_file(), "cargo build --manifest-path rmb/Cargo.toml --example intonation"
    wrapper = base / "local-facts"
    wrapper.write_text(f"""#!/usr/bin/python3
import json, os, sys
raw = sys.stdin.buffer.read()
request = json.loads(raw)
with open({str(log)!r}, 'a') as stream:
    print(json.dumps(request), file=stream)
# Lose the terminal exchange after native journalling, before Rust commits.
if "ticket" in request and request["observation"].get("reason") == "aborted":
    sys.exit(1)
fd = os.memfd_create("request")
os.write(fd, raw)
os.lseek(fd, 0, 0)
os.dup2(fd, 0)
os.execl({str(consumer)!r} if 'triggers' in request else {str(binary)!r}, 'rmb')
""")
    wrapper.chmod(0o700)
    env = {**env, "DAILY_DRIVER_RMB": str(wrapper)}
    cancel = base / "cancel.mjs"
    cancel.write_text("""export default pi => {
    pi.on('message_start', ({message}, ctx) => {
        if (message.customType === 'daily-driver:rmb') ctx.abort();
    });
};
""")

    # RPC reports agent_end before extension handlers finish. Await the next
    # registered handler rather than shutting the owner down mid-callback.
    done = base / "terminal"
    os.mkfifo(done)
    barrier = base / "terminal.mjs"
    barrier.write_text(f"""import {{ writeFileSync }} from 'node:fs';
export default pi => pi.on('agent_end', event => {{
    if (event.messages.some(m => m.customType === 'daily-driver:rmb')) {{
        writeFileSync({json.dumps(str(done))}, event.messages.at(-1).stopReason ?? 'unknown');
    }}
}});
""")

    def run(phase=None, args=(), interrupt=False):
        extensions = ([cancel] if interrupt else []) + [extension, barrier, capture]
        reader = os.open(done, os.O_RDWR | os.O_NONBLOCK)
        rpc = Rpc(base, env, extensions=extensions, extra_args=args, tools="read,task,wait")
        try:
            if phase:
                rpc.send({"type": "prompt", "message": phase})
            rpc.terminal()
            if phase in ("INTONE_MAIN", "INTONE_PARENT", None):
                assert select.select([reader], [], [], 6)[0], (events(), server.counts)
                reason = os.read(reader, 32)
                assert reason == (b"aborted" if interrupt else b"stop"), (reason, server.counts)
            rpc.send({"type": "get_state", "id": "view"})
            return rpc.until(lambda f: f.get("id") == "view")["data"]["sessionFile"]
        finally:
            rpc.close()
            os.close(reader)

    def events():
        return [json.loads(line) for line in log.read_text().splitlines()]

    def inspect(role):
        owner = next(e["agent"] for e in reversed(events()) if e["agent"]["role"] == role and "ticket" in e)
        path = state / f'daily-driver/rmb/{role}-{owner["lineage"]}.sqlite'
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            record, = db.execute("SELECT record FROM obligations").fetchall()
            assert not db.execute("SELECT * FROM stops").fetchall()
            saved = json.loads(record[0])
            assert saved["discharged"] is None and saved["action_at"] is None
            return saved["delivery"]
        finally:
            db.close()

    journal = base / "child-journal"
    capture = base / "capture.mjs"
    capture.write_text(f"""import {{ writeFileSync }} from 'node:fs';
export default pi => pi.on('session_start', (_, ctx) => {{
    if (ctx.agent.kind === 'sub') writeFileSync({json.dumps(str(journal))},
        JSON.stringify([ctx.sessionManager.getSessionId(), ctx.sessionManager.getSessionFile()]));
}});
""")
    parent = run("INTONE_PARENT")
    child = inspect("sub")
    assert child["state"] == "finished" and child["attempts"] == 1, (child, [e.get("observation") for e in events()], server.counts)
    assert len(server.deliveries) == 1, server.deliveries
    child_id, child_file = json.loads(journal.read_text())
    for session in (child_file, parent):
        before = len(events())
        rpc = Rpc(base, env, extensions=[extension], extra_args=["--session", session])
        try:
            rpc.send({"type": "get_state", "id": "negative"})
            view = rpc.until(lambda f: f.get("id") == "negative")["data"]
            if session == child_file:
                assert view["sessionId"] == child_id, view.keys()
        finally:
            rpc.close()
        calls = events()[before:]
        assert calls and all(e["agent"]["role"] == "main" and "ticket" not in e for e in calls), calls
        assert len(server.deliveries) == 1
    original = run("INTONE_MAIN", interrupt=True)
    first = inspect("main")
    assert first["state"] == "admitted" and "ended" not in first, first
    assert len(server.deliveries) == 1, server.deliveries
    failure.unlink()
    # A cleared failure must not reappear even when the old custom message
    # remains in the session journal.
    run("RMB_RESUME", ["--session", original])
    recovered = inspect("main")
    assert recovered["state"] == "interrupted" and recovered["attempts"] == 1, recovered
    assert first["admitted"] == recovered["admitted"] <= recovered["ended"]
    assert len(server.deliveries) == 1
    failure.touch()
    assert run(args=["--fork", original]) != original
    last = inspect("main")
    assert last["remembrance"] == first["remembrance"] and last["attempts"] == 2, last
    assert last["state"] == "finished" and last["admitted"] <= last["ended"], last
    assert len(server.deliveries) == 2, server.deliveries
    for content in server.deliveries:
        assert content in (TEXT, [{"type": "text", "text": TEXT}]), content
    observations = [e["observation"]["event"] for e in events() if "ticket" in e]
    assert observations == ["dispatch", "admission", "terminal"] * 3, observations
    print("Child and fork: 3 attempts, 3 admissions, 1 interruption, 2 normal ends, 2 provider inputs;"
          " one active obligation each, no action inferred")


def lifecycle(base, env, original, database, extension, server):
    """Stop a real native timer pass while SQLite blocks, then miss three scaled deadlines."""
    log = base / "native-passes"
    started = base / "timer-started"
    gate = base / "timer-gate"
    arm = base / "arm-timer"
    os.mkfifo(started)
    os.mkfifo(gate)
    reader = os.open(started, os.O_RDWR | os.O_NONBLOCK)
    gate_fd = os.open(gate, os.O_RDWR)
    wrapper = base / "record-pass"
    wrapper.write_text(f"""#!/usr/bin/python3
import json, os, sqlite3, sys, time
raw = sys.stdin.buffer.read()
if os.path.exists({str(arm)!r}):
    os.unlink({str(arm)!r})
    with sqlite3.connect({str(database)!r}) as db:
        db.execute("UPDATE obligations SET record=json_set(record,'$.plan.due',?)",
                   (time.time_ns() // 1_000_000 + 30000,))
fd = os.memfd_create("request")
os.write(fd, raw)
os.lseek(fd, 0, 0)
os.dup2(fd, 0)
with open({str(log)!r}, "a") as out:
    print(os.getpid(), *json.loads(raw)["triggers"], file=out)
with open({str(started)!r}, "w") as out:
    print(os.getpid(), file=out)
if json.loads(raw)["triggers"] == [{{}}]:
    with open({str(gate)!r}) as release:
        release.read(1)
os.execl({env['DAILY_DRIVER_RMB']!r}, "rmb")
""")
    wrapper.chmod(0o700)
    env_binary = env["DAILY_DRIVER_RMB"]
    env = {**env, "DAILY_DRIVER_RMB": str(wrapper)}
    profile = dict(extensions=[extension], extra_args=["--session", original])

    def resume():
        rpc = Rpc(base, env, **profile)
        try:
            assert select.select([reader], [], [], 6)[0], log.read_text()
            os.read(reader, 32)
            rpc.send({"type": "get_state", "id": "resumed"})
            rpc.until(lambda frame: frame.get("id") == "resumed")
            return rpc
        except BaseException:
            rpc.close()
            raise

    counts = dict(server.counts)
    db = sqlite3.connect(database)
    try:
        with db:
            db.execute("UPDATE obligations SET record=json_set(record,'$.ministration',NULL,'$.delivery',NULL)")
            db.execute("""INSERT INTO obligations SELECT run, '"ci"', record FROM obligations""")
        for abrupt in (False, True):
            # Arm the real deadline when the resume process starts, not before
            # Omp startup; the gate lets us acquire the lock before its due pass.
            arm.touch()
            log.write_text("")
            rpc = resume()
            try:
                deadline = db.execute("SELECT json_extract(record,'$.plan.due') FROM obligations LIMIT 1").fetchone()[0]
                db.execute("BEGIN EXCLUSIVE")
                assert select.select([reader], [], [], 45)[0], log.read_text()
                pid = int(os.read(reader, 32))
                lines = log.read_text().splitlines()
                assert len(lines) == 2 and "'resume': True" in lines[0] and lines[1].endswith("{}"), lines
                assert pid == int(lines[1].split()[0])
                pidfd = os.pidfd_open(pid)
                os.write(gate_fd, b"1")
                try:
                    assert not select.select([pidfd], [], [], 0.1)[0], "pass was not blocked"
                    assert Path(f"/proc/{pid}/exe").resolve() == Path(env_binary)
                    if abrupt:
                        rpc.process.kill()
                    rpc.close()
                    assert select.select([pidfd], [], [], 0.5)[0], "orphaned rmb"
                finally:
                    os.close(pidfd)
            finally:
                if rpc.process.poll() is None:
                    rpc.close()
                db.rollback()
            # Advance the disposable deadlines by three healthy CI intervals.
            with db:
                db.execute("UPDATE obligations SET record=json_set(record,'$.plan.due',?)", (deadline - 360_000,))
            before = db.execute("SELECT record FROM obligations ORDER BY responsibility").fetchall()
            assert log.read_text().splitlines() == lines and server.counts == counts
            resumed = resume()
            try:
                passes = log.read_text().splitlines()[len(lines):]
                assert len(passes) == 1 and "'resume': True" in passes[0], passes
                after = db.execute("SELECT record FROM obligations ORDER BY responsibility").fetchall()
                assert len(after) == 2
                for old, new in zip(before, after):
                    record = json.loads(new[0])
                    assert record["revision"] == json.loads(old[0])["revision"] + 1
                    assert record["plan"]["due"] > time.time_ns() // 1_000_000
                    assert record["failure"][0] == "incomplete" and record["last_success"] is None
                assert server.counts == counts
            finally:
                resumed.close()
            print("Abrupt" if abrupt else "Normal", "disconnect stopped the pass; one resume covered both overdue obligations")
    finally:
        os.close(reader)
        os.close(gate_fd)
        db.close()


if __name__ == "__main__":
    managed_install = sys.argv[1:] == ["--managed-install"]
    modes = ("--pr", "--notice", "--ministration", "--migration", "--intonation", "--managed-install")
    if sys.argv[1:] and (len(sys.argv) != 2 or sys.argv[1] not in modes):
        raise SystemExit(f"usage: probe-rmb.py [{' | '.join(modes)}]")
    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        server.results, server.counts, server.deliveries = {}, {}, []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory(prefix="rmb-proof-") as directory:
                exercise(server, Path(directory), managed_install)
        finally:
            server.shutdown()
