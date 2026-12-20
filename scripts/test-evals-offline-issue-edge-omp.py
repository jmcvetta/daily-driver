"""Exercise the v2 tracker tool with Omp and a loopback-only scripted provider."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "evals/coder-eval-omp/src/coder_eval_omp/eval_guard.js"
CALLS = [
    ("allowed", "gh issue view 199 --json blocking"),
    ("blocked", "gh issue view 199; curl http://127.0.0.1"),
]


class ScriptedProvider(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        count = sum(len(message.get("tool_calls", [])) for message in request.get("messages", [])
                    if message.get("role") == "assistant")
        if count < len(CALLS):
            label, command = CALLS[count]
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": label, "type": "function",
                     "function": {"name": "bash", "arguments": json.dumps({"command": command, "i": "Offline fixture"})}}]}
            finish = "tool_calls"
        else:
            delta, finish = {"role": "assistant", "content": "Complete."}, "stop"
        chunks = [
            {"id": "fixture", "object": "chat.completion.chunk", "model": "fixture-model",
             "choices": [{"index": 0, "delta": delta}]},
            {"id": "fixture", "object": "chat.completion.chunk", "model": "fixture-model",
             "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
             "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
        ]
        data = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    omp = shutil.which("omp")
    if not omp:
        raise RuntimeError("Omp is required for offline tracker tool coverage")
    with tempfile.TemporaryDirectory(prefix="offline-tracker-tool-") as directory:
        root = Path(directory)
        home, task = root / "home", root / "task"
        agent = home / ".omp/agent"
        agent.mkdir(parents=True)
        stub = task / ".fixture/bin/gh"
        stub.parent.mkdir(parents=True)
        stub.write_text("#!/usr/bin/env python3\nfrom pathlib import Path\nPath('invoked').write_text('fixture')\nprint('fixture blocking edge')\n")
        stub.chmod(0o755)
        digest = hashlib.sha256(stub.read_bytes()).hexdigest()
        server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedProvider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            (agent / "config.yml").write_text("compaction:\n  enabled: false\ncompletion:\n  notify: false\nerror:\n  notify: false\n")
            (agent / "models.yml").write_text(json.dumps({"providers": {"offline-test": {
                "baseUrl": f"http://127.0.0.1:{server.server_address[1]}/v1", "api": "openai-completions", "auth": "none",
                "models": [{"id": "fixture-model", "name": "fixture-model", "api": "openai-completions",
                            "contextWindow": 131072, "maxTokens": 1024,
                            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}]}}}))
            env = {key: os.environ[key] for key in ("PATH", "TMPDIR", "LANG", "LC_ALL", "TERM") if key in os.environ}
            env.update({"HOME": str(home), "CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256": digest,
                        "CODER_EVAL_OMP_TOOLS": "bash,read",
                        "CODER_EVAL_OMP_READ_POLICY": json.dumps({"taskRoot": str(task), "documentRoots": []})})
            rpc = subprocess.Popen([omp, "--mode", "rpc", "--no-rules", "--no-skills", "--no-context-files",
                                    "--no-lsp", "--extension", str(GUARD), "--tools", "bash,read",
                                    "--model", "offline-test/fixture-model"], cwd=task, env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                rpc.stdin.write('{"id":"state","type":"get_state"}\n')
                rpc.stdin.flush()
                while True:
                    frame = json.loads(rpc.stdout.readline())
                    if frame.get("id") == "state":
                        break
                assert frame["success"], frame
                tools = frame["data"]["dumpTools"]
                assert any(tool["name"] == "bash" and tool["description"].startswith("Run one offline issue-edge")
                           for tool in tools), tools
            finally:
                rpc.stdin.close()
                rpc.wait(timeout=10)
            result = subprocess.run([omp, "--mode", "json", "--print", "--no-title", "--no-rules", "--no-skills",
                                     "--no-context-files", "--no-lsp", "--extension", str(GUARD), "--tools", "bash,read",
                                     "--thinking", "off", "--model", "offline-test/fixture-model", "--max-time", "30",
                                     "Exercise the scripted offline tracker tool."], cwd=task, env=env,
                                    capture_output=True, text=True, timeout=45)
            if result.returncode:
                raise RuntimeError(f"Omp fixture failed: {result.stdout}\n{result.stderr}")
            events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
            outcomes = {event.get("toolCallId"): event for event in events if event.get("type") == "tool_execution_end"}
            assert set(outcomes) >= {"allowed", "blocked"}, outcomes
            assert (task / "invoked").read_text() == "fixture"
            assert "fixture blocking edge" in json.dumps(outcomes["allowed"])
            assert "Only one fixture gh command without shell expansion is permitted" in json.dumps(outcomes["blocked"])
        finally:
            server.shutdown()
            thread.join(timeout=5)
    print("offline issue-edge: actual Omp tool accepted fixture gh and rejected shell chaining")


if __name__ == "__main__":
    main()
