#!/usr/bin/env python3
"""Exercise the shipped extension and Rust binary with isolated Omp agents."""
import json
import os
from pathlib import Path
import runpy
import sqlite3
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
Rpc = runpy.run_path(str(ROOT / "scripts/probe-pr-inbox.py"))["Rpc"]
KEY = "pr:fixture.example/team/repo#42:run:fa6a4974-da61-44b9-95e3-7a50f93198ac"


def watch(op, **args):
    """Send only the public tool arguments, never an agent or session id."""
    request = {"responsibility": "currency", "command": {"op": op, **args}}
    return "daily_driver_watch", {"action": "rmb", "key": KEY, "request": json.dumps(request)}


def examine(subjects):
    """Ask Rust to examine subjects; native facts come only from Omp."""
    return "daily_driver_watch", {
        "action": "rmb", "key": KEY,
        "request": json.dumps({"examine": {"subjects": subjects}}),
    }


TITLE = ("daily_driver_set_session_title", {"title": "Obligation proof"})
REGISTER = watch("register", authority="clean-branch-update", plan={"next": "wait-ci", "due": 2000000000000})
INSPECT = watch("inspect")
SCENARIOS = {
    "RMB_MAIN": [TITLE, REGISTER, watch("hold", revision=1, scope="landing"), INSPECT,
                 ("task", {"i": "Running disposable proof", "context": "Local isolated sessions only.",
                           "tasks": [{"agent": "proof", "name": "ChildProof", "task": "RMB_CHILD",
                                      "solutionSpace": "Use only extension tools in this test."}]}),
                 ("wait", {"i": "Waiting for disposable child"})],
    "RMB_CHILD": [TITLE, INSPECT, REGISTER, INSPECT],
    "RMB_RESUME": [TITLE, INSPECT],
    "RMB_FORK": [TITLE, REGISTER, INSPECT],
    "RMB_OTHER": [TITLE, INSPECT],
    "RMB_EXAMINE": [
        examine([{"variant": "worker-status", "jobs": ["absent-worker-job-id"]}]),
        examine([{"variant": "unlisted-shell", "command": "touch rmb-marker-never"}]),
    ],
}


class Provider(BaseHTTPRequestHandler):
    """Drive real tool calls, collecting the results Omp sends back to the model."""

    def log_message(self, *_args):
        pass

    def do_POST(self):
        messages = json.loads(self.rfile.read(int(self.headers["Content-Length"])))['messages']
        phase = next((phase for message in reversed(messages) if message["role"] == "user"
                      for phase in SCENARIOS if phase in str(message["content"])), None)
        results = self.server.results
        for message in messages:
            if message["role"] == "tool":
                results[message["tool_call_id"]] = message["content"]
        index = self.server.counts.get(phase, 0)
        self.server.counts[phase] = index + 1
        if index < len(SCENARIOS.get(phase, [])):
            tool, arguments = SCENARIOS[phase][index]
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


def exercise(server, base):
    home = base / "home"
    profile = home / ".omp/agent"
    (profile / "agents").mkdir(parents=True)
    (base / "sandbox").mkdir()
    extension = ROOT / "extensions/daily-driver.js"
    (profile / "config.yml").write_text(f'model: cold-proof/proof\nextensions:\n  - {json.dumps(str(extension))}\n')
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
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_STATE_HOME": str(home / "state"),
           "DAILY_DRIVER_RMB": str(ROOT / "rmb/target/debug/rmb")}

    def session(phase, args=()):
        rpc = Rpc(base, env, extensions=[extension], extra_args=args, tools="read,task,wait")
        try:
            rpc.send({"type": "prompt", "message": phase})
            rpc.terminal()
            rpc.send({"type": "get_state", "id": phase})
            return rpc.until(lambda f: f.get("id") == phase and f.get("type") == "response")["data"]["sessionFile"]
        finally:
            rpc.close()

    original = session("RMB_MAIN")
    # Seed a crash snapshot in the disposable store only. The public tool cannot
    # submit evidence. Rust integration tests exercise the actual transitions.
    database, = (home / "state/daily-driver/rmb").glob("main-*.sqlite")
    pending = "d66a0dfd-eaaf-46b6-8d03-030e0f6a8155"
    snapshot = {
        "revision": 13,
        "ministration": {"request": pending, "started": 123, "observed": None, "outcome": "pending"},
        "delivery": {"remembrance": "8008af9d-574c-4494-a8dc-5d7900dbb130", "state": "rejected",
                     "started": 124, "attempts": 5, "remaining": 0},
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
    expected = {**held, "record": {**held["record"], **snapshot}, "unresolved": pending}
    assert result("RMB_RESUME-1")["inspection"] == expected
    assert result("RMB_FORK-1")["inspection"] == result("RMB_FORK-2")["inspection"] == expected
    for key in ("RMB_CHILD-1", "RMB_OTHER-1"):
        assert "not found" in result(key)["error"]
    child = result("RMB_CHILD-2")["inspection"]
    assert child["agent"]["role"] == "sub" and child["agent"] != owner["agent"]
    assert child["record"]["holds"] == [] and result("RMB_CHILD-3")["inspection"] == child
    worker = result("RMB_EXAMINE-0")["evidence"][0]
    assert worker["variant"] == "worker-status" and worker["facts"] is None
    assert worker["outcome"] in ("insufficient-evidence", "failed-read"), worker
    unlisted = result("RMB_EXAMINE-1")
    assert "error" in unlisted and "evidence" not in unlisted, unlisted
    assert not (base / "sandbox/rmb-marker-never").exists()
    print("Omp main and child isolated; resume and fork preserved controls, request and budget; unrelated session denied")
    print("Live Omp native worker facts reached Rust and unlisted variant with command was refused")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        server.results, server.counts = {}, {}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory(prefix="rmb-proof-") as directory:
                exercise(server, Path(directory))
        finally:
            server.shutdown()
