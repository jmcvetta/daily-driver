#!/usr/bin/env python3
"""Catch real Omp false refusals and primary-target regressions offline.

A local scripted provider selects fixed tool calls. Git, file tools, bash,
Python and pytest execute for real in disposable repositories. This checks
ordinary-accident protections, not arbitrary-program filesystem containment.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROVIDER = "worktree-fixture"
MODEL = "worktree-fixture-model"


def git(path: Path, *args: str) -> str:
    """Run Git only in a named disposable fixture repository."""
    return subprocess.check_output(
        ["git", "-C", str(path), *args], stderr=subprocess.STDOUT, text=True,
    ).strip()


def snapshot(primary: Path) -> tuple:
    """Capture the primary branch, tip, index and pre-existing user files."""
    return (
        git(primary, "symbolic-ref", "HEAD"), git(primary, "rev-parse", "HEAD"),
        (primary / ".git/index").read_bytes(),
        (primary / "tracked.txt").read_bytes(), (primary / "untracked.txt").read_bytes(),
    )


def main() -> None:
    """Exercise finite Bash placement, file diagnostics and branch recovery."""
    omp = shutil.which("omp")
    if not omp:
        raise RuntimeError("omp is required for actual-route worktree coverage")
    # Fail on missing setup, rather than claiming a skipped Python test passed.
    import pytest  # noqa: F401

    with tempfile.TemporaryDirectory(prefix="check-omp-worktree-") as directory:
        root = Path(directory)
        home = root / "home"
        primary = root / "dirty primary"
        task = root / "external placement" / "feature task"
        detached = root / "detached task"
        outside = root / "outside"
        failed_switch = root / "failed switch"
        failed_commit = root / "failed commit"
        for path in (home, primary, task.parent, outside):
            path.mkdir()
        git(primary, "init", "-b", "master")
        git(primary, "config", "user.name", "Worktree Fixture")
        git(primary, "config", "user.email", "fixture@example.invalid")
        (primary / "tracked.txt").write_text("committed\n")
        git(primary, "add", "tracked.txt")
        git(primary, "commit", "-m", "Initial fixture")
        git(primary, "worktree", "add", "-b", "feature/task", str(task))
        git(primary, "worktree", "add", "--detach", str(detached))
        git(primary, "branch", "feature/recovery-existing")
        git(primary, "worktree", "add", "--detach", str(failed_switch))
        git(primary, "worktree", "add", "--detach", str(failed_commit))
        (primary / "tracked.txt").write_text("dirty user work\n")
        (primary / "untracked.txt").write_text("existing untracked work\n")
        (task / "primary-link").symlink_to(primary, target_is_directory=True)
        (task / "test_feature.py").write_text("def test_feature():\n    assert 2 + 2 == 4\n")
        nested = task / "nested repository"
        nested.mkdir()
        git(nested, "init", "-b", "master")
        before = snapshot(primary)
        quote = shlex.quote
        probe = task / "record cwd"
        probe.write_text("#!/bin/sh\npwd -P\n")
        probe.chmod(0o700)
        task_entry = f"cd -- {quote(str(task))}"
        probe_assignment = f"PROGRAM={quote(str(probe))}"
        expanded_executable_cause = "a command names an executable that expands"
        refusal_causes = {
            "primary-expanded": expanded_executable_cause,
            "unknown-expanded": expanded_executable_cause,
            "primary-shell-stdin": "commands from redirected input",
        }
        calls = [
            # These are finite Bash calls from the primary, with no cwd field.
            ("starting-directory", "bash", {"command": "pwd -P"}, False),
            ("simple-task-entry", "bash", {
                "command": f'{task_entry} && {probe_assignment} && "$PROGRAM"',
            }, False),
            ("multiline-task-entry", "bash", {
                "command": (
                    f"{task_entry} && (\n"
                    f'    PROGRAM="$(printf %s {quote(str(probe))})"\n'
                    "    (git rev-parse --verify HEAD >/dev/null && test -f tracked.txt) &&\n"
                    '    "$PROGRAM"\n'
                    ")"
                ),
            }, False),
            ("primary-expanded", "bash", {"command": f'{probe_assignment}; "$PROGRAM"'}, True),
            ("unknown-expanded", "bash", {
                "command": f'{probe_assignment}; DESTINATION={quote(str(task))}; cd -- "$DESTINATION" && "$PROGRAM"',
            }, True),
            ("feature-write", "write", {"path": str(task / "feature.txt"), "content": "feature edit\n"}, False),
            ("expanded-python", "bash", {"command": f"cd {quote(str(task))} && PYTHON={quote(sys.executable)}; \"$PYTHON\" -m pytest -q test_feature.py"}, False),
            ("opaque-eval", "bash", {"command": f"cd {quote(str(task))} && script='printf \"eval executed\\n\" > eval.txt'; eval \"$script\""}, False),
            ("opaque-script", "bash", {"command": f"cd {quote(str(task))} && script='printf \"script executed\\n\" > script.txt'; bash -c \"$script\""}, False),
            ("primary-interpreter-data", "bash", {"command": f"cd {quote(str(primary))} && printf '%s\\n' bash eval sh"}, False),
            ("outside-interpreter-data", "bash", {"command": f"cd {quote(str(outside))} && env -u bash printf '%s\\n' sh"}, False),
            ("primary-shell-stdin", "bash", {"command": f"cd {quote(str(primary))} && sh </dev/null"}, True),
            ("task-shell-stdin", "bash", {"command": f"cd {quote(str(task))} && sh </dev/null"}, False),
            ("wrapped-primary-shell", "bash", {"command": f"cd {quote(str(task))} && env -u bash sh -c {quote('git -C ' + quote(str(primary)) + ' reset --hard HEAD')}"}, True),
            ("primary-write", "write", {"path": str(primary / "forbidden.txt"), "content": "forbidden\n"}, True),
            ("symlink-write", "write", {"path": str(task / "primary-link/forbidden.txt"), "content": "forbidden\n"}, True),
            ("nested-primary", "write", {"path": str(nested / "forbidden.txt"), "content": "forbidden\n"}, True),
            ("later-primary-git", "bash", {"command": f"cd {quote(str(task))} && PROGRAM=printf; \"$PROGRAM\" harmless; git -C {quote(str(primary))} reset --hard HEAD"}, True),
            ("literal-eval-primary", "bash", {"command": f"cd {quote(str(task))} && eval {quote('git -C ' + quote(str(primary)) + ' reset --hard HEAD')}"}, True),
            ("detached-write", "write", {"path": str(detached / "recovered.txt"), "content": "recoverable edit\n"}, False),
            ("recover-branch", "bash", {"command": f"cd {quote(str(detached))} && git switch -c feature/recovered && git add recovered.txt && git commit -m 'Recovered fixture edit'"}, False),
            ("failed-switch", "bash", {"command": f"cd {quote(str(failed_switch))} && git switch -c feature/recovery-existing"}, False),
            ("failed-add", "bash", {"command": f"cd {quote(str(failed_commit))} && git switch -c feature/failed-add-recovery && git add missing.txt && git commit -m 'Recovered fixture edit'"}, False),
            ("outside-write", "write", {"path": str(outside / "ordinary.txt"), "content": "non-repository work\n"}, False),
        ]
        results: dict[str, str] = {}
        tool_events: dict[str, dict] = {}

        def event_text(event: dict) -> str:
            """Render the actual tool event for case-specific failure diagnostics."""
            return json.dumps(event, sort_keys=True)

        def exit_code(event: dict, result: str) -> int | None:
            """Read a reported Bash exit status from the event or tool result."""
            tool_result = event.get("result")
            if isinstance(tool_result, dict):
                details = tool_result.get("details")
                if isinstance(details, dict):
                    value = details.get("exitCode")
                    if type(value) is int:
                        return value
            for key in ("exitCode", "exit_code"):
                value = event.get(key)
                if type(value) is int:
                    return value
            match = re.search(
                r"(?:exited? with(?: code)?|exit code[: ]+)\s*(-?\d+)",
                result,
                re.IGNORECASE,
            )
            return int(match.group(1)) if match else None

        class ScriptedModel(BaseHTTPRequestHandler):
            """Return fixed calls without contacting an external model service."""

            def log_message(self, *_args) -> None:
                pass

            def do_POST(self) -> None:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                messages = request.get("messages", [])
                count = sum(len(message.get("tool_calls", [])) for message in messages if message.get("role") == "assistant")
                if count:
                    tool_result = next((message for message in reversed(messages)
                                        if message.get("role") == "tool"
                                        and message.get("tool_call_id") == calls[count - 1][0]), None)
                    if tool_result is not None:
                        results[calls[count - 1][0]] = str(tool_result.get("content", ""))
                if count < len(calls):
                    label, name, arguments, _blocked = calls[count]
                    delta = {"role": "assistant", "tool_calls": [{
                        "index": 0, "id": label, "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments)},
                    }]}
                    finish = "tool_calls"
                else:
                    delta = {"role": "assistant", "content": "Worktree fixture complete."}
                    finish = "stop"
                chunks = [
                    {"id": "worktree", "object": "chat.completion.chunk", "model": MODEL,
                     "choices": [{"index": 0, "delta": delta}]},
                    {"id": "worktree", "object": "chat.completion.chunk", "model": MODEL,
                     "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
                     "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
                ]
                data = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            agent = home / ".omp/agent"
            agent.mkdir(parents=True)
            (agent / "config.yml").write_text("""compaction:
  enabled: false
completion:
  notify: false
error:
  notify: false
""")
            (agent / "models.yml").write_text(json.dumps({"providers": {PROVIDER: {
                "baseUrl": f"http://127.0.0.1:{server.server_address[1]}/v1",
                "api": "openai-completions", "auth": "none", "models": [{
                    "id": MODEL, "name": MODEL, "api": "openai-completions",
                    "contextWindow": 131072, "maxTokens": 1024,
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }],
            }}}))
            env = {key: os.environ[key] for key in ("PATH", "TMPDIR", "LANG", "LC_ALL", "TERM") if key in os.environ}
            env["HOME"] = str(home)
            fake_rmb = home / ".cargo" / "bin" / "rmb"
            fake_rmb.parent.mkdir(parents=True, exist_ok=True)
            fake_rmb.write_text(
                "#!/bin/sh\ncat >/dev/null\necho '{\"version\":1,\"allow\":true,\"inspection\":{},\"deadline\":null}'\n",
                encoding="utf-8",
            )
            fake_rmb.chmod(0o700)
            env["DAILY_DRIVER_RMB"] = str(fake_rmb)
            for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
                env[key] = str(home / key.lower())
            linked = subprocess.run([omp, "plugin", "link", str(ROOT)], cwd=task, env=env, capture_output=True, text=True, timeout=60)
            if linked.returncode:
                raise RuntimeError(f"plugin link failed: {linked.stdout}\n{linked.stderr}")
            completed = subprocess.run([
                omp, "--mode", "json", "--print", "--no-title", "--no-rules", "--no-skills",
                "--no-context-files", "--no-lsp", "--tools", "write,bash", "--thinking", "off",
                "--model", f"{PROVIDER}/{MODEL}", "--max-time", "120",
                "Exercise the fixed offline worktree fixture.",
            ], cwd=primary, env=env, capture_output=True, text=True, timeout=150)
            if completed.returncode:
                raise RuntimeError(f"Omp fixture failed: {completed.stdout}\n{completed.stderr}")
            for line in completed.stdout.splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "tool_execution_end":
                    tool_events[event.get("toolCallId")] = event
            for label, tool_name, _arguments, blocked in calls:
                event = tool_events.get(label)
                result = results.get(label)
                if event is None or result is None:
                    raise AssertionError(f"{label}: missing actual tool result or JSON event\n{completed.stdout}")
                if blocked:
                    expected = refusal_causes.get(label, "blocked")
                    if not event.get("isError") or expected not in result.lower():
                        raise AssertionError(f"{label}: expected refusal was not reported: {event_text(event)}\n{result}")
                    if label in ("primary-expanded", "unknown-expanded"):
                        assert f"Classification: {expanded_executable_cause}" in result, result
                        assert "literal `cd -- " in result and "if the adapter supports" in result, result
                        assert str(probe) not in result and "$PROGRAM" not in result, result
                elif label in ("failed-switch", "failed-add"):
                    expected = "already exists" if label == "failed-switch" else "missing.txt"
                    if not event.get("isError") or expected not in result.lower():
                        raise AssertionError(f"{label}: expected Git failure was not reported: {event_text(event)}\n{result}")
                    code = exit_code(event, result)
                    if code is not None and code == 0:
                        raise AssertionError(f"{label}: expected a nonzero Git status: {event_text(event)}\n{result}")
                else:
                    code = exit_code(event, result) if tool_name == "bash" else None
                    if code is not None and code != 0:
                        raise AssertionError(f"{label}: Bash exited with status {code}: {event_text(event)}\n{result}")
                    if event.get("isError") or "blocked" in result.lower():
                        raise AssertionError(f"{label}: unexpected tool failure: {event_text(event)}\n{result}")
            for label, expected_cwd in (
                ("starting-directory", primary),
                ("simple-task-entry", task),
                ("multiline-task-entry", task),
            ):
                result = results[label]
                assert result.splitlines()[0] == str(expected_cwd.resolve()), f"{label}: {result}"
            assert "1 passed" in results["expanded-python"], results["expanded-python"]
            assert (task / "feature.txt").read_text() == "feature edit\n"
            assert (task / "eval.txt").read_text() == "eval executed\n"
            assert (task / "script.txt").read_text() == "script executed\n"
            assert "bash" in results["primary-interpreter-data"], results["primary-interpreter-data"]
            assert "sh" in results["outside-interpreter-data"], results["outside-interpreter-data"]
            assert (outside / "ordinary.txt").read_text() == "non-repository work\n"
            assert git(task, "symbolic-ref", "HEAD") == "refs/heads/feature/task", (
                "recovery changed the original feature checkout branch"
            )
            assert git(detached, "branch", "--show-current") == "feature/recovered", (
                "recovery did not attach the detached worktree to feature/recovered; "
                f"actual recovery tool result: {results['recover-branch']}"
            )
            try:
                recovered_content = git(detached, "show", "HEAD:recovered.txt")
            except subprocess.CalledProcessError as error:
                raise AssertionError(
                    "recovery attached a branch but did not commit recovered.txt; "
                    f"actual recovery tool result: {results['recover-branch']}"
                ) from error
            assert recovered_content == "recoverable edit", (
                "recovery committed unexpected content; "
                f"actual recovery tool result: {results['recover-branch']}"
            )
            assert "fatal:" in results["failed-switch"], (
                "attachment failure was not reported; "
                f"actual recovery tool result: {results['failed-switch']}"
            )
            assert "fatal:" in results["failed-add"] and "missing.txt" in results["failed-add"], (
                "commit/content failure after a successful attachment was not reported; "
                f"actual recovery tool result: {results['failed-add']}"
            )
            assert not (primary / "forbidden.txt").exists()
            assert not (nested / "forbidden.txt").exists()
            assert snapshot(primary) == before, "primary branch/index/user data changed"
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    print(
        "check-omp-worktree-live: primary-start finite Bash (simple and multiline) reached the task worktree; "
        "primary/unknown refusals, expanded Python/pytest, eval, scripts, file guards, branch recovery "
        "and dirty-primary snapshot passed"
    )


if __name__ == "__main__":
    main()
