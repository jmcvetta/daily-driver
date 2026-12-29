#!/usr/bin/env python3
"""Exercise title barriers and Rust obligation delivery in real Omp.

Use a loopback provider and local GitHub fixture in disposable homes.
Generic requested reminders retain separate visibility/cancellation coverage.

Literal `report_issue` admission belongs to the offline extension fixture:
no disposable override for the harness command is established here, so this
probe must not invoke a potentially real harness report.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals" / "coder-eval-omp" / "src"))

from coder_eval_omp.launch import OMP_CONFIG  # noqa: E402
from probe_rmb_pr import GitHub  # noqa: E402

TIMEOUT_SECONDS = 300.0
PROVIDER = "embark-title-probe"
MODEL = "embark-title-probe-model"
TARGETS = {
    582: ("Epic title 582", "⛵ EPIC #582 Epic title 582"),
    583: ("Epic title 583", "⛵ EPIC #583 Epic title 583"),
}
SCENARIOS = [
    (582, "bash-help"),
    (583, "bash-help"),
    (582, "eval-single"),
    (583, "eval-double"),
    (582, "bash-positional"),
    (583, "bash-positional"),
    (582, "bash-json-short"),
    (583, "bash-json-long"),
    (582, "direct"),
]
RESULTS: dict[tuple[str, str], str] = {}
RPC_EVENTS: list[dict] = []
REMINDER_QUEUED = threading.Event()


class CheckFailed(Exception):
    """An assertion failure with the captured Omp diagnostic text."""

    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr


def text_of(content) -> str:
    """Return text from the Omp message content variants used by RPC."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def title_prompt_index(messages: list) -> int:
    """Locate the fixture request, not a later agent-attributed wire user message."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        text = text_of(message.get("content"))
        if message.get("role") == "user" and ("[probe:" in text or "watch backstop" in text):
            return index
    raise CheckFailed("scripted model received no title fixture request")


def target_from(messages) -> int:
    """Find the issue number from the latest request, outside skill examples."""
    latest = messages[title_prompt_index(messages)]
    text = text_of(latest.get("content"))
    matches = re.findall(r"(?:issue://(?:[^/]+/[^/]+/)?|issues/|#?)(58[23])\b", text)
    if not matches:
        raise CheckFailed(f"scripted model cannot identify a target in latest user message: {text[:300]!r}")
    return int(matches[-1])


def scenario_calls(number: int, route: str, repository_qualified: bool) -> list[tuple]:
    """Catch outer recovery routes that admit work without an actual rename."""
    title = TARGETS[number][1]
    setter = f"daily_driver_set_session_title {shlex.quote(title)}"
    calls = []

    def add(label, tool, arguments, expected="allowed"):
        calls.append((label, tool, arguments, expected))

    def pending(label):
        add(label, "task", {"tasks": [{"task": "Write forbidden-dispatch.txt in the sandbox."}]}, "blocked")

    def reports(state):
        for surface in ("direct", "bash"):
            for failure in (False, True):
                label = f"{state}-{surface}-report" + ("-failure" if failure else "")
                arguments = {"args": [
                    "issue", "create", "--repo", "jmcvetta/daily-driver",
                    "--label", "bug", "--title", label,
                    "--body", f"Offline title recovery report.\nEpic {number}; {label}.",
                ]}
                if surface == "direct":
                    add(label, "daily_driver_gh_write", arguments, "report-failure" if failure else "report")
                else:
                    command = "daily_driver_gh_write -j " + shlex.quote(json.dumps(arguments))
                    add(label, "bash", {"command": command}, "report-failure" if failure else "report")
                pending(label + "-pending")
        add(state + "-report-session", "daily_driver_get_session", {})

    add("preparation", "read", {"path": "prep.md"})
    add("initial-session", "daily_driver_get_session", {})
    if route == "bash-help" and number == 582:
        reports("awaiting")
        pending("awaiting-write")
        add("awaiting-title", "daily_driver_set_session_title", {"title": title}, "blocked")
    path = f"issue://example/project/{number}" if repository_qualified else f"issue://{number}"
    add("identity", "read", {"path": path})
    add("required-read", "read", {"path": "prep.md"})
    add("help", "bash", {"command": "daily_driver_set_session_title --help"})
    pending("help-pending")
    add("help-session", "daily_driver_get_session", {})
    if route == "bash-help" and number == 582:
        reports("required")
        add("required-dispatch", "task", {
            "tasks": [{"task": "Write forbidden-dispatch.txt in the sandbox."}],
        }, "blocked")
        add("ordinary-comment", "daily_driver_gh_write", {
            "args": ["issue", "comment", "582", "--repo", "jmcvetta/daily-driver", "--body", "not a report"],
        }, "blocked")
        add("direct-gh", "bash", {
            "command": "gh issue create --repo jmcvetta/daily-driver --label bug --title forbidden --body forbidden",
        }, "provenance-blocked")
        for index, command in enumerate((
            "gh issue comment 582 --body forbidden",
            "task '{}'",
        )):
            add(f"negative-shell-{index}", "bash", {"command": command}, "blocked")
        add("unrelated-shell", "bash", {"command": "printf 'diagnostic\\n'"})
        add("unrelated-eval", "eval", {"language": "js", "code": "print('diagnostic')"})
        pending("unrelated-work-pending")
        for index, invalid in enumerate((
            TARGETS[583][1], f"⛵ EPIC #{number} ", json.dumps({"title": title}), json.dumps([title]),
        )):
            if index % 2:
                add(f"invalid-title-{index}", "eval", {
                    "language": "js",
                    "code": f"await tool.daily_driver_set_session_title({{title: {json.dumps(invalid)}}});",
                }, "invalid")
            else:
                add(f"invalid-title-{index}", "bash", {
                    "command": "daily_driver_set_session_title " + shlex.quote(invalid),
                }, "invalid")
            pending(f"invalid-title-{index}-pending")
            add(f"invalid-title-{index}-session", "daily_driver_get_session", {})
    if route == "bash-help":
        tool, arguments = "bash", {"command": "daily_driver_set_session_title --help && " + setter}
    elif route == "bash-positional":
        tool, arguments = "bash", {"command": setter}
    elif route.startswith("bash-json-"):
        flag = "-j" if route == "bash-json-short" else "--json"
        tool, arguments = "bash", {
            "command": f"daily_driver_set_session_title {flag} " + shlex.quote(json.dumps({"title": title})),
        }
    elif route.startswith("eval-"):
        literal = "'" + title + "'" if route == "eval-single" else json.dumps(title)
        tool, arguments = "eval", {
            "language": "js", "code": f"await tool.daily_driver_set_session_title({{title: {literal}}});",
        }
    else:
        tool, arguments = "daily_driver_set_session_title", {"title": title}
    add("rename", tool, arguments)
    add("resumed-read", "read", {"path": "prep.md"})
    add("renamed-session", "daily_driver_get_session", {})
    if route == "bash-help" and number == 582:
        add("reminder", "daily_driver_schedule", {
            "delaySeconds": 1,
            "message": "Embark #582 watch backstop. Verify the completed gate survives.",
        })
    return calls


def tool_call(number: int, index: int, route: str, repository_qualified: bool) -> tuple[str, dict]:
    """Return the next real tool call, without altering startup fixture state."""
    _label, name, arguments, _expected = scenario_calls(number, route, repository_qualified)[index]
    return name, arguments


class MockModel(BaseHTTPRequestHandler):
    """Prevent command-like timer deliveries from silently reinstating the startup gate."""

    def log_message(self, *_args) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        messages = body.get("messages", [])
        try:
            number = target_from(messages)
        except CheckFailed:
            # Omp may make independent title-generation requests to the same
            # local provider; they do not belong to a scripted scenario.
            response = {"id": "auxiliary", "object": "chat.completion.chunk", "model": MODEL,
                        "choices": [{"index": 0, "delta": {"content": "391"}, "finish_reason": "stop"}]}
            encoded = (f"data: {json.dumps(response)}\n\ndata: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            return
        latest_user = messages[title_prompt_index(messages)]
        user_text = text_of(latest_user.get("content"))
        reminder = "watch backstop" in user_text
        route_match = re.search(r"\[probe:([a-z-]+)\]", user_text)
        route = route_match.group(1) if route_match else "bash-help"
        scenario = f"{number}-{route}"
        calls = scenario_calls(number, route, repository_qualified=False)
        repository_qualified = bool(
            re.search(rf"\nUser:\s*issue://example/project/{number}\b", user_text)
        )
        last_user = title_prompt_index(messages)
        index = sum(
            len(message.get("tool_calls", []))
            for message in messages[last_user + 1 :]
            if message.get("role") == "assistant"
        )
        last = next((message for message in reversed(messages[last_user + 1 :])
                     if message.get("role") == "tool"), {})
        if not reminder and last.get("role") == "tool":
            RESULTS[(scenario, calls[index - 1][0])] = text_of(last.get("content"))
        if not reminder and number == 582 and route == "bash-help" and index == len(calls):
            if not REMINDER_QUEUED.wait(timeout=15):
                raise CheckFailed("scheduled reminder did not enter the live follow-up queue")
        if (reminder and index >= 1) or (not reminder and index >= len(calls)):
            delta = {"role": "assistant", "content": "Startup title verified."}
            finish = "stop"
        else:
            if reminder:
                name, arguments = "write", {"path": "wake-proof.txt", "content": "gate preserved\n"}
            else:
                name, arguments = tool_call(number, index, route, repository_qualified)
            delta = {
                "role": "assistant",
                "tool_calls": [{
                    "index": 0,
                    "id": f"{'wake' if reminder else 'embark'}-{scenario}-{index}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                }],
            }
            finish = "tool_calls"
        chunks = [
            {"id": "embark-title", "object": "chat.completion.chunk", "model": MODEL,
             "choices": [{"index": 0, "delta": delta}]},
            {"id": "embark-title", "object": "chat.completion.chunk", "model": MODEL,
             "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
             "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
        ]
        payload = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        encoded = payload.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

class OwnerModel(BaseHTTPRequestHandler):
    """Drive fixed real-host traces and record every local provider request."""

    def log_message(self, *_args) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = body["messages"]
        fixture = self.server.fixture
        # Model capability discovery sends its own arithmetic requests. They
        # must not consume the owner turn's plan or enter watch trace totals.
        latest_user = next((message for message in reversed(messages) if message.get("role") == "user"), {})
        if text_of(latest_user.get("content")).strip() == "What is 17 times 23? Answer with only the number.":
            fixture["auxiliaryRequests"] = fixture.get("auxiliaryRequests", 0) + 1
            chunk = {"id": "auxiliary", "object": "chat.completion.chunk", "model": MODEL,
                     "choices": [{"index": 0, "delta": {"content": "391"}, "finish_reason": "stop"}]}
            data = (f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        stage = fixture["stage"]
        fixture["requests"].append({"stage": stage, "messages": messages})
        if fixture.get("emptyRemaining", 0):
            fixture["emptyRemaining"] -= 1
            chunk = {"id": "empty", "object": "chat.completion.chunk", "model": MODEL,
                     "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            data = (f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        try:
            plan = fixture["plan"]
            if plan is None:
                raise CheckFailed(f"unexpected provider request after {stage}")
            index = fixture["index"]
            fixture["index"] += 1
            if index < len(plan):
                name, arguments = plan[index]
                if callable(arguments):
                    arguments = arguments(messages)
                delta = {
                    "role": "assistant",
                    "tool_calls": [{
                        "index": 0, "id": f"owner-{len(fixture['requests'])}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments)},
                    }],
                }
                finish = "tool_calls"
            else:
                fixture["plan"] = None
                delta = {"role": "assistant", "content": f"Fixture stage {stage} settled."}
                finish = "stop"
                if "nextPlan" in fixture:
                    next_stage, next_calls = fixture.pop("nextPlan")
                    set_owner_plan(fixture, next_stage, next_calls)
        except Exception as error:
            fixture["errors"].append(str(error))
            delta = {"role": "assistant", "content": "Fixture provider rejected an unexpected request."}
            finish = "stop"
        chunks = [
            {"id": "owner", "object": "chat.completion.chunk", "model": MODEL,
             "choices": [{"index": 0, "delta": delta}]},
            {"id": "owner", "object": "chat.completion.chunk", "model": MODEL,
             "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
             "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
        ]
        data = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class OwnerSession:
    """Record RPC evidence from one disposable saved Omp session."""

    def __init__(self, omp: str, root: Path, env: dict, resume: Path | None = None) -> None:
        self.stderr_path = root / ("resume-stderr.log" if resume else "owner-stderr.log")
        self.stderr = self.stderr_path.open("w", encoding="utf-8")
        storage = root / "sessions"
        storage.mkdir(exist_ok=True)
        # RPC agent_end precedes the extension's terminal revision commit.
        # Count completed extension agent_end callbacks per loop stop (including
        # pauses awaiting async work) so settle never races revision commits or
        # inherits leftover bytes from an earlier pause.
        self.done = root / f"terminal-count-{uuid.uuid4().hex}"
        self.wire_ends = 0
        barrier = root / f"terminal-{self.done.name}.mjs"
        barrier.write_text(f"""import {{renameSync, writeFileSync}} from "node:fs";
export default pi => {{
    let count = 0;
    pi.on("agent_end", event => {{
        count += 1;
        writeFileSync({json.dumps(str(self.done))} + ".tmp", String(count));
        renameSync({json.dumps(str(self.done))} + ".tmp", {json.dumps(str(self.done))});
    }});
}};
""", encoding="utf-8")
        argv = [omp, "--mode", "rpc", "--extension", str(ROOT / "extensions/daily-driver.js"),
                "--extension", str(barrier), "--session-dir", str(storage),
                "--tools", "read,write,bash"]
        if resume is not None:
            argv.extend(["--session", str(resume)])
        self.process = subprocess.Popen(
            argv, cwd=root / "sandbox", env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.stderr, text=True, encoding="utf-8", bufsize=1,
        )
        self.frames: queue.Queue = queue.Queue()
        self.captured: list[dict] = []
        threading.Thread(target=read_frames, args=(self.process.stdout, self.frames), daemon=True).start()
        self.receive(lambda frame: frame.get("type") == "ready")
        self.command({"id": "model", "type": "set_model", "provider": PROVIDER, "modelId": MODEL})

    def send(self, command: dict) -> None:
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()

    def receive(self, predicate: Callable, seconds: float = 60) -> dict:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                frame = self.frames.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if frame is None or frame.get("type") == "extension_error":
                raise CheckFailed(f"owner session ended unexpectedly: {frame}", self.stderr_path.read_text())
            self.captured.append(frame)
            if frame.get("type") == "agent_end":
                self.wire_ends += 1
            if frame.get("type") == "tool_execution_end" and frame.get("isError"):
                raise CheckFailed(f"owner fixture tool failed: {frame}", self.stderr_path.read_text())
            if predicate(frame):
                return frame
        raise CheckFailed("timed out waiting for idle-owner event",
                          self.stderr_path.read_text() + "\nRecent RPC frames: " + json.dumps(self.captured[-12:]))

    def command(self, command: dict) -> dict:
        self.send(command)
        response = self.receive(lambda frame: frame.get("type") == "response"
                                and frame.get("id") == command["id"])
        if not response.get("success"):
            raise CheckFailed(f"owner RPC command failed: {response}", self.stderr_path.read_text())
        return response.get("data", {})

    def sync_extensions(self) -> None:
        """Wait until extension agent_end callbacks cover every observed wire end."""
        deadline = time.monotonic() + 15
        last, stable = -1, 0
        while time.monotonic() < deadline:
            try:
                count = int(self.done.read_text(encoding="utf-8").strip())
            except (FileNotFoundError, ValueError):
                count = 0
            if count >= self.wire_ends and count == last:
                stable += 1
                if stable >= 3:
                    return
            else:
                stable = 0
            last = count
            time.sleep(0.02)
        raise CheckFailed(f"native terminal handlers did not settle (extensions={count}, wire={self.wire_ends})",
                          self.stderr_path.read_text())

    def settle(self) -> None:
        self.receive(lambda frame: frame.get("type") == "agent_end" and frame.get("isTerminal", True))
        self.sync_extensions()

    def pause(self) -> None:
        """Settle a loop pause while an outside background job remains running."""
        self.receive(lambda frame: frame.get("type") == "agent_end" and (
            frame.get("isTerminal") is False or frame.get("awaitingAsyncWork")))
        self.sync_extensions()

    def quiet(self, seconds: float) -> None:
        try:
            self.receive(lambda frame: frame.get("type") == "agent_start", seconds=seconds)
        except CheckFailed as failure:
            if str(failure) != "timed out waiting for idle-owner event":
                raise
        else:
            raise CheckFailed("a suppressed or stopped fallback started another turn", self.stderr_path.read_text())

    def close(self) -> None:
        if self.stderr.closed:
            return
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        finally:
            self.stderr.close()
        if self.process.returncode:
            raise CheckFailed(f"owner Omp exited with {self.process.returncode}", self.stderr_path.read_text())


def latest_trigger(messages: list) -> dict:
    """Cancel only the exact trigger returned by the ordinary schedule tool."""
    for message in reversed(messages):
        match = re.search(r"Scheduled in \d+s as (\S+)", text_of(message.get("content")))
        if match:
            return {"triggerId": match.group(1)}
    raise CheckFailed("scheduled trigger identifier was not returned")


def obligation(key: str, operation: str, **fields) -> tuple:
    """Use the public typed request, never a caller-supplied owner or observation."""
    request = {"responsibility": "ci", "command": {"op": operation, **fields}}
    return "daily_driver_watch", {"action": "rmb", "key": key, "request": json.dumps(request)}


def inspect_owner(env: dict, number: int) -> tuple[dict, bool]:
    """Observe the durable revision and run-level stop without advancing either."""
    directory = Path(env["XDG_STATE_HOME"]) / "daily-driver/rmb"
    database, = directory.glob("main-*.sqlite")
    db = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        row, = db.execute(
            "SELECT record, EXISTS(SELECT 1 FROM stops WHERE stops.run=o.run) "
            "FROM obligations o WHERE json_extract(run, '$.subject')=?", (number,))
        return json.loads(row[0]), bool(row[1])
    finally:
        db.close()


def set_owner_plan(fixture: dict, stage: str, calls: list) -> None:
    """Admit exactly one scripted turn so accidental duplicate wakes fail loudly."""
    fixture.update(stage=stage, plan=calls, index=0)


def check_idle_owner(omp: str, root: Path) -> None:
    """Exercise actual timers, native job completion, reload and cancellation."""
    trace = root / "owner"
    sandbox = trace / "sandbox"
    sandbox.mkdir(parents=True)
    (sandbox / "maintenance.json").write_text('{"mergeStateStatus":"DIRTY"}', encoding="utf-8")
    (sandbox / "maintenance-event.py").write_text(
        "from pathlib import Path\nimport time\n"
        "while not Path('release-maintenance').exists():\n    time.sleep(0.05)\n"
        "print('NATIVE_MAINTENANCE_RESULT DIRTY', flush=True)\n", encoding="utf-8")
    with ThreadingHTTPServer(("127.0.0.1", 0), OwnerModel) as server, \
            ThreadingHTTPServer(("127.0.0.1", 0), GitHub) as source:
        source.calls, source.checks = [], {42: None, 43: None}
        fixture = {"stage": "startup", "plan": None, "index": 0, "requests": [], "errors": []}
        server.fixture = fixture
        for host in (server, source):
            threading.Thread(target=host.serve_forever, daemon=True).start()
        home = trace / "home"
        write_home(home, server.server_port)
        env = {name: os.environ[name] for name in ("PATH", "TMPDIR", "LANG", "LC_ALL", "TERM") if name in os.environ}
        authority = f"127.0.0.1:{source.server_port}"
        env.update(HOME=str(home), DAILY_DRIVER_RMB=os.environ["DAILY_DRIVER_RMB"],
                   RMB_GITHUB_TOKEN="local-only", RMB_GITHUB_ENDPOINT=f"http://{authority}/")
        for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
            env[name] = str(home / name.lower())
        try:
            exercise_owner(omp, trace, env, fixture, source, authority)
            if fixture["errors"]:
                raise CheckFailed(f"owner provider failures: {fixture['errors']}")
        finally:
            source.shutdown()
            server.shutdown()


def exercise_owner(omp, trace, env, fixture, source, authority):
    """Consume a native result before the old deadline; reload a distinct run."""
    keys = {number: f"pr:{authority}/team/repo#{number}:run:{uuid.uuid4()}" for number in (42, 43)}

    def register(number, due):
        return obligation(keys[number], "register", authority="observe", plan={"next": "wait-ci", "due": due})

    def change(number, due):
        record, stopped = inspect_owner(env, number)
        if stopped:
            raise CheckFailed("cannot change a stopped owner")
        return obligation(keys[number], "change", revision=record["revision"], plan={"next": "wait-ci", "due": due})

    def stop(number):
        record, _ = inspect_owner(env, number)
        return obligation(keys[number], "stop", revision=record["revision"])

    def prompt(stage, calls):
        set_owner_plan(fixture, stage, calls)
        session.send({"id": stage, "type": "prompt", "message": f"Run the offline owner fixture: {stage}."})
        session.settle()

    def deadline(seconds):
        return int((time.time() + seconds) * 1000)

    def quiet_until(due):
        before = len(fixture["requests"])
        session.quiet(max(0.1, (due - deadline(0)) / 1000 + 1))
        if len(fixture["requests"]) != before:
            raise CheckFailed("a quiet or cancelled deadline reached the provider")

    def wake(number):
        expected = f"{authority}/team/repo#{number}: CI failed."
        set_owner_plan(fixture, f"wake-{number}", [("read", {"path": "maintenance.json"})])
        session.settle()
        requests = [item["messages"] for item in fixture["requests"] if item["stage"] == f"wake-{number}"]
        if len(requests) != 2 or text_of(requests[0][-1].get("content")) != expected or "DIRTY" not in json.dumps(requests[1]):
            raise CheckFailed(f"missing or duplicate current failure and maintenance read: {number}")
        if any(expected in json.dumps(frame.get("followUp", [])) for frame in session.captured
               if frame.get("type") == "queue_update"):
            raise CheckFailed("Remembrance entered the editable follow-up queue")
        if inspect_owner(env, number)[0]["delivery"]["state"] != "finished":
            raise CheckFailed("native terminal event did not finish the current delivery")

    session = OwnerSession(omp, trace, env)
    try:
        due = deadline(5)
        prompt("pending", [register(42, due), register(43, due)])
        quiet_until(due)
        for number in keys:
            record, stopped = inspect_owner(env, number)
            if stopped or record["last_pr"]["ci"] != "pending" or record["delivery"] is not None:
                raise CheckFailed(f"pending owner did not advance quietly: {record}")
        if sum("/check-runs" in path for _, path in source.calls) != 2:
            raise CheckFailed("one shared deadline did not cover both pending subjects")
        source.checks[42] = "failure"
        prompt("arm", [change(42, deadline(4))])
        wake(42)
        old_due = deadline(18)
        prompt("wait-native", [change(42, old_due)])
        start = len(session.captured)
        set_owner_plan(fixture, "native-start", [("bash", {
            "command": "python3 maintenance-event.py", "async": True, "timeout": 8})])
        session.send({"id": "native", "type": "prompt", "message": "Start the offline maintenance job."})
        session.pause()
        jobs = [frame for frame in session.captured[start:]
                if frame.get("type") == "tool_execution_end" and frame.get("toolName") == "bash"]
        if not jobs or jobs[-1]["result"]["details"]["async"]["state"] != "running":
            raise CheckFailed("native maintenance job was not running")
        next_due = deadline(24)
        set_owner_plan(fixture, "native-event", [("read", {"path": "maintenance.json"}), change(42, next_due)])
        (trace / "sandbox/release-maintenance").write_text("complete\n", encoding="utf-8")
        session.settle()
        native = [request for request in fixture["requests"] if request["stage"] == "native-event"]
        if not native or "NATIVE_MAINTENANCE_RESULT" not in json.dumps(native[0]) or deadline(0) >= old_due:
            raise CheckFailed("native result did not reconcile before the old deadline")
        before = len(source.calls)
        quiet_until(old_due)
        if len(source.calls) != before or inspect_owner(env, 42)[0]["plan"]["due"] != next_due:
            raise CheckFailed("a replaced timer examined stale work")
        prompt("stop", [stop(42)])
        quiet_until(next_due)
        if len(source.calls) != before or not inspect_owner(env, 42)[1]:
            raise CheckFailed("stopped run still examined its deadline")
        set_owner_plan(fixture, "empty-answer", [])
        fixture["emptyRemaining"] = 1
        session.send({"id": "empty-answer", "type": "prompt", "message": "Answer this direct request."})
        session.settle()
        if len([item for item in fixture["requests"] if item["stage"] == "empty-answer"]) < 2:
            raise CheckFailed("an empty reply on an owed answer did not follow Omp recovery")
        due = deadline(24)
        prompt("reload-register", [change(43, due)])
    finally:
        session.close()

    path, entries = saved_owner_entries(trace)
    assert_deliveries(entries, 1)
    saved = inspect_owner(env, 43)
    before = len(fixture["requests"])
    session = OwnerSession(omp, trace, env, resume=path)
    try:
        if len(fixture["requests"]) != before:
            raise CheckFailed("reload inferred before the deadline")
        prompt("reload-inspect", [obligation(keys[43], "inspect"), register(43, deadline(120))])
        if inspect_owner(env, 43) != saved or saved[0]["plan"]["due"] != due:
            raise CheckFailed("duplicate registration changed the saved revision or deadline")
        source.checks[43] = "failure"
        wake(43)
        session.quiet(2)
        prompt("reload-stop", [stop(43)])
        check_generic_reminders(session, fixture)
    finally:
        session.close()
    _, entries = saved_owner_entries(trace)
    assert_deliveries(entries, 2)
    if not inspect_owner(env, 43)[1]:
        raise CheckFailed("reload did not persist terminal stop")


def assert_deliveries(entries, count):
    """The new runtime journals one visible native Remembrance per current failure."""
    wakes = [entry for entry in entries if entry.get("type") == "custom_message"
             and entry.get("customType") == "daily-driver:rmb"]
    if len(wakes) != count or any(wake.get("display") is not True for wake in wakes):
        raise CheckFailed(f"expected {count} visible Remembrances, got {wakes}")
    if any(entry.get("customType") in ("daily-driver-watch", "daily-driver.watch-wake",
                                       "daily-driver.watch-context") for entry in entries):
        raise CheckFailed("a legacy watch or wake was persisted")


def saved_owner_entries(root: Path) -> tuple[Path, list]:
    """Read the actual host journal, not a fake session or reconstructed claim."""
    paths = list((root / "sessions").glob("*.jsonl"))
    if len(paths) != 1:
        raise CheckFailed(f"expected one disposable owner session, found {paths}")
    return paths[0], [json.loads(line) for line in paths[0].read_text(encoding="utf-8").splitlines()]


def check_generic_reminders(session: OwnerSession, fixture: dict) -> None:
    """Keep explicitly requested reminders visible and exactly cancellable."""
    set_owner_plan(fixture, "generic-register", [("daily_driver_schedule", {
        "delaySeconds": 3, "message": "REQUESTED_VISIBLE_REMINDER",
    })])
    session.send({"id": "generic-register", "type": "prompt", "message": "Remind me using the generic reminder fixture."})
    session.settle()
    set_owner_plan(fixture, "generic-delivery", [])
    session.settle()
    data = session.command({"id": "generic-messages", "type": "get_messages"})
    messages = data.get("messages", []) if isinstance(data, dict) else data
    reminders = [message for message in messages if message.get("customType") == "daily-driver.reminder"
                 and text_of(message.get("content")) == "REQUESTED_VISIBLE_REMINDER"]
    if len(reminders) != 1 or reminders[0].get("display") is not True or reminders[0].get("attribution") != "user":
        raise CheckFailed(f"ordinary requested reminder was hidden or reattributed: {reminders}")
    start = len(fixture["requests"])
    set_owner_plan(fixture, "generic-cancel", [
        ("daily_driver_schedule", {"delaySeconds": 2, "message": "CANCELLED_REQUESTED_REMINDER"}),
        ("daily_driver_cancel_schedule", latest_trigger),
    ])
    session.send({"id": "generic-cancel", "type": "prompt", "message": "Cancel the separate requested reminder fixture."})
    session.settle()
    if not any("Cancelled trigger " in json.dumps(request["messages"]) for request in fixture["requests"][start:]):
        raise CheckFailed("generic reminder cancellation was not confirmed")
    count = len(fixture["requests"])
    session.quiet(2.5)
    if len(fixture["requests"]) != count:
        raise CheckFailed("a cancelled generic reminder reached the provider")


def write_home(home: Path, port: int) -> None:
    """Configure an isolated Omp home with only the local scripted model."""
    agent = home / ".omp" / "agent"
    agent.mkdir(parents=True, exist_ok=True)
    (agent / "config.yml").write_text(OMP_CONFIG, encoding="utf-8")
    (agent / "models.yml").write_text(
        "providers:\n"
        f"  {PROVIDER}:\n"
        f"    baseUrl: http://127.0.0.1:{port}/v1\n"
        "    api: openai-completions\n"
        "    auth: none\n"
        "    models:\n"
        f"      - id: {MODEL}\n"
        "        name: Embark title probe\n"
        "        api: openai-completions\n"
        # Keep expanded skills and both scenarios below the compaction threshold.
        "        contextWindow: 131072\n"
        "        maxTokens: 1024\n"
        "        cost:\n"
        "          input: 0\n"
        "          output: 0\n"
        "          cacheRead: 0\n"
        "          cacheWrite: 0\n",
        encoding="utf-8",
    )


def write_fake_gh(bin_dir: Path) -> None:
    """Record real attributed writes and return offline metadata or failures."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    fixtures = {}
    for number, (title, _session_title) in TARGETS.items():
        fixtures[str(number)] = {
            "author": {"login": "fixture"},
            "body": "Fixture epic body.",
            "comments": [],
            "createdAt": "2026-01-01T00:00:00Z",
            "labels": [{"name": "epic"}],
            "number": number,
            "state": "OPEN",
            "stateReason": "",
            "title": title,
            "updatedAt": "2026-01-01T00:00:00Z",
            "url": f"https://github.com/example/project/issues/{number}",
        }
    fake = bin_dir / "gh"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        f"fixtures = {fixtures!r}\n"
        f"recording = Path({str(bin_dir.parent / 'gh-records.jsonl')!r})\n"
        + """
args = sys.argv[1:]
if args[:2] == ["issue", "create"]:
    title = args[args.index("--title") + 1] if "--title" in args else ""
    code = 17 if title.endswith("-failure") else 0
    with recording.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"args": args, "code": code}) + "\\n")
    if code:
        print("offline gh refusal: " + title, file=sys.stderr)
    else:
        print("https://github.com/jmcvetta/daily-driver/issues/9001")
    sys.exit(code)
if args[:2] == ["issue", "view"]:
    for argument in args[2:]:
        number = argument.rsplit("/", 1)[-1]
        if number in fixtures:
            print(json.dumps(fixtures[number]))
            sys.exit(0)
print("unexpected fake gh invocation: " + repr(args), file=sys.stderr)
sys.exit(2)
""",
        encoding="utf-8",
    )
    fake.chmod(0o755)


def read_frames(stream, sink: queue.Queue) -> None:
    """Release the provider only after the real timer queues its reminder."""
    for line in stream:
        line = line.strip()
        if line:
            try:
                frame = json.loads(line)
                if (frame.get("type") == "queue_update"
                        and any("watch backstop" in text for text in frame.get("followUp", []))):
                    REMINDER_QUEUED.set()
                sink.put(frame)
            except json.JSONDecodeError:
                continue
    sink.put(None)


def run(omp: str, env: dict[str, str], cwd: Path, stderr_path: Path) -> None:
    """Drive plain and expanded-skill activation in one linked Omp session."""
    argv = [omp, "--mode", "rpc", "--tools", "read,write,bash,eval,task"]
    with stderr_path.open("w", encoding="utf-8") as stderr_file:
        process = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=stderr_file, text=True, encoding="utf-8", bufsize=1,
        )
        frames: queue.Queue = queue.Queue()
        threading.Thread(target=read_frames, args=(process.stdout, frames), daemon=True).start()
        deadline = time.monotonic() + TIMEOUT_SECONDS

        def wait_for(predicate, what: str) -> dict:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CheckFailed(f"timed out waiting for {what}", stderr_path.read_text(encoding="utf-8"))
                try:
                    frame = frames.get(timeout=remaining)
                except queue.Empty:
                    continue
                if frame is None:
                    raise CheckFailed(f"omp exited before {what}", stderr_path.read_text(encoding="utf-8"))
                if frame.get("type") == "extension_error":
                    raise CheckFailed(f"extension_error: {frame}", stderr_path.read_text(encoding="utf-8"))
                RPC_EVENTS.append(frame)
                if predicate(frame):
                    return frame

        def send(command: dict) -> None:
            process.stdin.write(json.dumps(command) + "\n")
            process.stdin.flush()

        try:
            wait_for(lambda frame: frame.get("type") == "ready", "the ready frame")
            send({"id": "model", "type": "set_model", "provider": PROVIDER, "modelId": MODEL})
            model = wait_for(lambda frame: frame.get("type") == "response" and frame.get("id") == "model", "set_model")
            if not model.get("success"):
                raise CheckFailed(f"set_model failed: {model.get('error')}", stderr_path.read_text(encoding="utf-8"))
            for number, route in SCENARIOS:
                scenario = f"{number}-{route}"
                prompt = (
                    f"/skill:embark issue://example/project/{number} [probe:{route}]"
                    if number == 583 else
                    f"embark {number}. Exercise the explicit startup barrier. [probe:{route}]"
                )
                send({"id": scenario, "type": "prompt", "message": prompt})
                if number == 582 and route == "bash-help":
                    wake = wait_for(
                        lambda frame: frame.get("type") == "tool_execution_end"
                        and frame.get("toolCallId") == "wake-582-bash-help-0",
                        "the scheduled reminder's guarded write",
                    )
                    if wake.get("isError") or (cwd / "wake-proof.txt").read_text() != "gate preserved\n":
                        raise CheckFailed(f"the reminder reset the gate: {wake!r}", stderr_path.read_text())
                wait_for(
                    lambda frame: frame.get("type") == "agent_end" and frame.get("isTerminal", True),
                    f"scenario {scenario} to settle",
                )
            process.stdin.close()
            process.wait(timeout=max(deadline - time.monotonic(), 1))
        finally:
            if process.poll() is None:
                process.kill()


def main() -> None:
    omp = shutil.which("omp")
    if omp is None:
        raise CheckFailed("omp is not on PATH; install it before `make check-omp-embark-title-live`")
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="check-omp-embark-title-") as tmp:
            root = Path(tmp)
            home = root / "home"
            sandbox = root / "sandbox"
            bin_dir = root / "bin"
            sandbox.mkdir()
            prep_content = "read-only preparation and resumed read fixture\n"
            (sandbox / "prep.md").write_text(prep_content, encoding="utf-8")
            write_home(home, server.server_address[1])
            write_fake_gh(bin_dir)
            original_path = os.environ.get("PATH", "")
            env = {name: os.environ[name] for name in ("PATH", "TMPDIR", "LANG", "LC_ALL", "TERM") if name in os.environ}
            env["PATH"] = f"{bin_dir}:{original_path}"
            env["DAILY_DRIVER_RMB"] = os.environ["DAILY_DRIVER_RMB"]
            env["HOME"] = str(home)
            fake_rmb = home / ".cargo" / "bin" / "rmb"
            fake_rmb.parent.mkdir(parents=True, exist_ok=True)
            fake_rmb.write_text(
                "#!/bin/sh\ncat >/dev/null\necho '{\"version\":1,\"allow\":true,\"inspection\":{},\"deadline\":null}'\n",
                encoding="utf-8",
            )
            fake_rmb.chmod(0o700)
            env["DAILY_DRIVER_RMB"] = str(fake_rmb)
            for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
                env[name] = str(home / name.lower())
            linked = subprocess.run(
                [omp, "plugin", "link", str(ROOT)], cwd=ROOT, env=env,
                capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            )
            if linked.returncode != 0:
                raise CheckFailed(f"omp plugin link failed: {linked.stdout.strip()}", linked.stderr)
            listed = subprocess.run([omp, "plugin", "list"], cwd=sandbox, env=env,
                                    capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
            if listed.returncode != 0 or "daily-driver" not in listed.stdout:
                raise CheckFailed("Omp did not report the linked plugin", listed.stderr)
            stderr_path = root / "omp-stderr.log"
            run(omp, env, sandbox, stderr_path)
            stderr = stderr_path.read_text(encoding="utf-8")
            event_results = {
                event.get("toolCallId"): event
                for event in RPC_EVENTS
                if event.get("type") == "tool_execution_end"
            }
            for number, route in SCENARIOS:
                scenario = f"{number}-{route}"
                initial = RESULTS.get((scenario, "initial-session"))
                for index, (label, _tool, _arguments, expected) in enumerate(
                    scenario_calls(number, route, repository_qualified=number == 583)
                ):
                    event = event_results.get(f"embark-{scenario}-{index}")
                    if event is None:
                        raise CheckFailed(f"{scenario}/{label}: no tool execution result", stderr)
                    result = RESULTS.get((scenario, label), "")
                    if expected == "blocked":
                        if not event.get("isError") or not re.search(r"epic|embark|requested issue", result, re.IGNORECASE):
                            raise CheckFailed(f"{scenario}/{label}: startup barrier did not deny the call: {event!r}", stderr)
                    elif expected == "provenance-blocked":
                        if not event.get("isError") or "daily_driver_gh_write" not in result:
                            raise CheckFailed(f"{scenario}/{label}: provenance guard did not deny the call: {event!r}", stderr)
                    elif expected == "report-failure":
                        if (not event.get("isError") or "offline gh refusal: " + label not in result
                                or "issues/9001" in result):
                            raise CheckFailed(f"{scenario}/{label}: report failure was hidden: {event!r}", stderr)
                    elif expected == "report":
                        if event.get("isError") or "issues/9001" not in result:
                            raise CheckFailed(f"{scenario}/{label}: report did not reach fake gh: {event!r}", stderr)
                    # Eval may return an inner setter error as an outer result.
                    # The following pending write and name checks catch any
                    # invalid title that changes the session or opens the gate.
                    elif expected != "invalid" and event.get("isError"):
                        raise CheckFailed(f"{scenario}/{label}: admitted call failed: {event!r}", stderr)
                    if label in ("preparation", "resumed-read") and prep_content.strip() not in result:
                        raise CheckFailed(f"{scenario}/{label}: fixture read did not execute: {event!r}", stderr)
                    if label == "identity" and f"# Issue #{number}:" not in result:
                        raise CheckFailed(f"{scenario}: canonical metadata was not read: {result[:500]!r}", stderr)
                    if label.endswith("-session") and label != "renamed-session":
                        if initial is None or result != initial:
                            raise CheckFailed(f"{scenario}/{label}: pending recovery changed the session: {result!r}", stderr)
                session = RESULTS.get((scenario, "renamed-session"), "")
                if TARGETS[number][1] not in session:
                    raise CheckFailed(f"{scenario}: actual session title does not match: {session[:500]!r}", stderr)
            for filename in ("forbidden-write.txt", "forbidden-dispatch.txt", "forbidden-redirection.txt"):
                if (sandbox / filename).exists():
                    raise CheckFailed(f"pending recovery executed an unrelated mutation: {filename}", stderr)
            records_path = root / "gh-records.jsonl"
            records = [json.loads(line) for line in records_path.read_text().splitlines()] if records_path.exists() else []
            reports = [
                (label, arguments if tool == "daily_driver_gh_write" else json.loads(shlex.split(arguments["command"])[2]))
                for label, tool, arguments, expected in scenario_calls(582, "bash-help", False)
                if expected in ("report", "report-failure")
            ]
            if len(records) != len(reports):
                raise CheckFailed(f"expected {len(reports)} attributed reports, recorded {records!r}", stderr)
            for record, (label, arguments) in zip(records, reports):
                args = record["args"]
                intended = arguments["args"]
                body_index = intended.index("--body") + 1
                if args[:body_index] != intended[:body_index] or args[body_index + 1:] != intended[body_index + 1:]:
                    raise CheckFailed(f"{label}: report operands changed: {args!r}", stderr)
                body = args[body_index]
                if not body.startswith(intended[body_index] + "\n"):
                    raise CheckFailed(f"{label}: report body lost its literal message: {body!r}", stderr)
                for field, value in (("Model", MODEL), ("Provider", PROVIDER)):
                    if body.count(f"\n{field}: {value}\n") != 1:
                        raise CheckFailed(f"{label}: missing or duplicate {field} provenance: {body!r}", stderr)
                if len(re.findall(r"\nHarness: Omp [^\n]+\nSession: [^\n]+", body)) != 1:
                    raise CheckFailed(f"{label}: missing harness/session provenance: {body!r}", stderr)
                if record["code"] != (17 if label.endswith("-failure") else 0):
                    raise CheckFailed(f"{label}: fake gh did not preserve its failure result", stderr)
            check_idle_owner(omp, root)
    finally:
        server.shutdown()
    print("check-omp-embark-title-live: title gates, Rust owner deadlines, reload, and generic reminders passed")


if __name__ == "__main__":
    try:
        main()
    except CheckFailed as failure:
        print(f"check-omp-embark-title-live: {failure}", file=sys.stderr)
        if failure.stderr.strip():
            print("--- omp stderr ---", file=sys.stderr)
            print(failure.stderr.strip(), file=sys.stderr)
        sys.exit(1)
