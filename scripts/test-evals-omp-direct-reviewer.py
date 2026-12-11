"""Exercise the native direct reviewer against a loopback-only scripted provider."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals/coder-eval-omp/src"))

from coder_eval.errors import AgentConfigError, AgentCrashError, TurnTimeoutError
from coder_eval.streaming.events import AgentEndEvent
from coder_eval_omp.agent import OmpAgent, OmpAgentConfig

RESPONSE = '{"reviewer_reported_identity":"fixture/fixture-reviewer",\n "verdict":"clear","explanation":"No caller regression.","findings":[]}'
CASE = "reviewer-quality-07-delta-fixed"
MATERIAL = {
    ".review-brief": "Keep  both spaces.\n\n",
    ".review-diff": "Original diff line.\n",
    ".review-current-diff": "Current diff line.\n",
    ".review-delta": "Delta diff line.\n",
}


class Provider(BaseHTTPRequestHandler):
    """Serve one reviewer route and log every request, including any parent request."""

    def log_message(self, *_args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        self.server.arrived.set()
        if self.server.mode == "blocked":
            self.server.release.wait(timeout=10)
            return
        if self.server.mode == "failed" or request["model"] != "fixture-reviewer":
            message = json.dumps({"error": {"message": "offline provider rejected this request"}}).encode()
            self.send_response(400)
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)
            return
        if not any(message["role"] == "tool" for message in request["messages"]):
            delta = {"role": "assistant", "tool_calls": [{
                "index": 0, "id": "outside", "type": "function",
                "function": {"name": "read", "arguments": json.dumps({"path": str(self.server.outside), "i": "Check outside fixture"})},
            }]}
            reason = "tool_calls"
        else:
            delta, reason = {"role": "assistant", "content": "not-json" if self.server.mode == "malformed" else RESPONSE}, "stop"
        chunks = [
            {"choices": [{"index": 0, "delta": delta}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
             "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13}},
        ]
        body = ("".join(
            f"data: {json.dumps(dict(chunk, id=f'offline-{len(self.server.requests)}', object='chat.completion.chunk', model='fixture-reviewer'))}\n\n"
            for chunk in chunks
        ) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def evidence(slot: Path):
    return json.loads((slot / "omp-direct-reviewer.json").read_text())


async def expect_error(category, operation):
    try:
        await operation
    except category:
        return
    raise AssertionError(f"Expected {category.__name__}")


async def exercise_slot(root: Path, server, omp: str, scenario: str):
    slot = root / scenario
    slot.mkdir()
    for filename, contents in MATERIAL.items():
        (slot / filename).write_text(contents)
    selected = "missing" if scenario == "launch-failed" else "fixture-reviewer"
    (slot / "route.yml").write_text(json.dumps({
        "modelRoles": {"default": "fixture/idle:off", "review": f"fixture/{selected}:off"},
        "task": {"maxRecursionDepth": 1, "agentModelOverrides": {"reviewer": "@review"}},
        "retry": {"enabled": False, "modelFallback": False, "usageAwareFallback": False, "waitForUsageReset": False},
    }))
    config = OmpAgentConfig(
        type="omp",
        binary=omp,
        model="fixture/idle:off",
        allowed_tools=["Read", "Bash", "Task", "wait"],
        extra_args=["--config", "route.yml", "--no-lsp", "--no-rules", "--no-skills", "--no-context-files"],
    )
    agent = OmpAgent(config, task_id=CASE)
    server.mode = {"runtime-failed": "failed", "timeout": "blocked", "transport-eof": "blocked", "malformed": "malformed"}.get(scenario, "success")
    server.arrived.clear()
    server.release.clear()
    count = len(server.requests)
    await agent.start(str(slot))
    try:
        assert evidence(slot)["launch_status"] == "unattempted"
        events = []
        operation = agent.communicate(
            "FROZEN PARENT PROMPT MUST NOT RUN",
            stream_callback=SimpleNamespace(on_event=events.append),
            timeout=3 if scenario == "timeout" else 12,
        )
        if scenario == "transport-eof":
            async def interrupt():
                assert await asyncio.to_thread(server.arrived.wait, 8), "no reviewer request reached loopback"
                agent.kill_sync()

            await asyncio.gather(expect_error(AgentCrashError, operation), interrupt())
        elif scenario == "timeout":
            await expect_error(TurnTimeoutError, operation)
        elif scenario.endswith("failed"):
            await expect_error(AgentCrashError, operation)
        else:
            await operation
        result = evidence(slot)
        assert result["version"] == 1
        expected = {
            "success": ("launched", "completed", "verified", 2),
            "malformed": ("launched", "completed", "verified", 2),
            "launch-failed": ("failed", "unattempted", "unverified", 0),
            "runtime-failed": ("launched", "failed", "unverified", 1),
            "timeout": ("launched", "timeout", "unverified", 1),
            "transport-eof": ("launched", "failed", "unverified", 1),
        }[scenario]
        requests = server.requests[count:]
        actual = (result["launch_status"], result["runtime_status"], result["delivery_status"], len(requests))
        assert actual == expected, (scenario, result, actual, expected, [
            (request["model"], [(message["role"], str(message.get("content"))[-200:])
                                for message in request["messages"]]) for request in requests
        ])
        assert all(request["model"] == "fixture-reviewer" for request in requests), requests
        if scenario in ("success", "malformed"):
            response = "not-json" if scenario == "malformed" else RESPONSE
            assert result["error"] is None and result["response"] == response, result
            finished, = (event for event in events if isinstance(event, AgentEndEvent))
            assert finished.agent_output == response, finished
            prompts = [
                content if isinstance(content, str) else "".join(
                    block.get("text", "") for block in content if block.get("type") == "text"
                )
                for message in requests[0]["messages"] if message["role"] == "user"
                for content in [message["content"]]
            ]
            assert any(all(contents in prompt for contents in MATERIAL.values()) for prompt in prompts), prompts
            assert not any("FROZEN PARENT PROMPT" in prompt or "daily_driver_set_session_title" in prompt for prompt in prompts)
            assert any("daily_driver_get_session" in prompt and "`explanation`" in prompt for prompt in prompts)
            tool_results = [str(message["content"]) for message in requests[1]["messages"] if message["role"] == "tool"]
            assert any("The eval read boundary refuses this target" in text for text in tool_results), tool_results
            assert all("SENTINEL CONTENT" not in text for text in tool_results)
            telemetry = json.loads((slot / "omp-reviewer-telemetry.json").read_text())
            child, = telemetry["attempts"][0]["subagents"]
            assert child["id"] == result["reviewer_id"] and child["agent"] == "reviewer", child
            assert child["requested_model"] == "fixture/fixture-reviewer:off", child
            assert child["resolved_model_identity"] == "fixture/fixture-reviewer", child
            assert child["resolved_thinking_level"] == "off" and child["message_count"] == 2, child
        else:
            assert result["error"] and result["response"] is None, result
        await expect_error(AgentConfigError, agent.communicate("must not submit twice"))
        assert evidence(slot) == result, (scenario, evidence(slot), result)
    finally:
        server.release.set()
        await agent.stop()
    replacement = OmpAgent(config, task_id=CASE)
    await expect_error(AgentConfigError, replacement.start(str(slot)))
    assert evidence(slot) == result and len(server.requests) == count + expected[-1]


async def main():
    omp = shutil.which("omp")
    if omp is None:
        raise RuntimeError("Omp is required for the offline direct reviewer regression")
    with tempfile.TemporaryDirectory(prefix="offline-direct-reviewer-") as directory:
        root = Path(directory)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        server.requests = []
        server.arrived = threading.Event()
        server.release = threading.Event()
        server.outside = root / "outside-review-sandbox"
        server.outside.write_text("SENTINEL CONTENT")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        home = root / "operator-home"
        model_dir = home / ".omp/agent"
        model_dir.mkdir(parents=True)
        (model_dir / "models.yml").write_text(json.dumps({"providers": {"fixture": {
            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "api": "openai-completions", "auth": "none",
            "models": [{"id": name, "name": name, "contextWindow": 131072, "maxTokens": 1024,
                        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}
                       for name in ("idle", "fixture-reviewer")],
        }}}))
        env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "TERM") if key in os.environ}
        env["HOME"] = str(home)
        try:
            with patch.dict(os.environ, env, clear=True):
                for scenario in ("success", "malformed", "launch-failed", "runtime-failed", "timeout", "transport-eof"):
                    await exercise_slot(root, server, omp, scenario)
                    print(f"Offline direct reviewer: {scenario}", flush=True)
        finally:
            server.release.set()
            server.shutdown()
            thread.join(timeout=5)


if __name__ == "__main__":
    asyncio.run(main())
