#!/usr/bin/env python3
"""Observe stale and mixed legacy wakes in disposable Omp RPC sessions."""
import json
import os
from pathlib import Path
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from probe_rpc import Rpc

ROOT = Path(__file__).resolve().parents[1]
MARKER = "DAILY_DRIVER_PR_LEGACY github.com/example/repo/42 1 fixture-token\nstale fixture wake"


class Provider(BaseHTTPRequestHandler):
    """Record actual model input at a loopback-only endpoint."""

    def log_message(self, *_args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.inputs.append(request["messages"])
        if len(self.server.inputs) == 1:
            self.server.started.set()
            if not self.server.release.wait(15):
                raise TimeoutError("fixture provider was not released")
        choices = ({"index": 0, "delta": {"role": "assistant", "content": "Fixture answer"}},
                   {"index": 0, "delta": {}, "finish_reason": "stop"})
        chunks = [{"id": "proof", "object": "chat.completion.chunk", "model": "proof", "choices": [choice]}
                  for choice in choices]
        payload = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run_case(base, server, mixed, wake=True):
    """Queue an old agent wake and, separately, an identical actual RPC input."""
    home = base / "home"
    profile = home / ".omp/agent"
    profile.mkdir(parents=True)
    (base / "sandbox").mkdir()
    (profile / "config.yml").write_text("model: cold-proof/proof\n")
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
    binary = base / "rmb"
    binary.write_text('#!/bin/sh\ncat >/dev/null\nprintf \'{"version":1,"deadline":null}\'\n')
    binary.chmod(0o700)
    fixture = base / "wake-fixture.mjs"
    fixture.write_text(f'''export default pi => {{
  let sent = false;
  pi.on("agent_start", () => {{
    if (sent) return;
    sent = true;
    if ({str(wake).lower()}) pi.sendUserMessage({json.dumps(MARKER)}, {{deliverAs:"followUp", attribution:"agent"}});
  }});
}};''')
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_STATE_HOME": str(home / "state"),
           "DAILY_DRIVER_RMB": str(binary)}
    rpc = Rpc(base, env, [ROOT / "extensions/daily-driver.js", fixture])
    try:
        rpc.send({"id": "mode", "type": "set_follow_up_mode", "mode": "all"})
        rpc.until(lambda frame: frame.get("id") == "mode" and frame.get("type") == "response" and frame.get("success"))
        rpc.send({"id": "initial", "type": "prompt", "message": "Start the isolated fixture."})
        if not server.started.wait(15):
            raise TimeoutError("fixture provider did not receive the initial request")
        if mixed:
            rpc.send({"id": "user", "type": "follow_up", "message": MARKER})
            rpc.until(lambda frame: frame.get("id") == "user" and frame.get("type") == "response" and frame.get("success"))
        server.release.set()
        rpc.until(lambda frame: frame.get("type") == "session_settled")
        calls = server.inputs[:]
        marker_counts = [json.dumps(messages).count("fixture-token") for messages in calls]
        if mixed:
            assert marker_counts[-1] == 1, marker_counts
        else:
            assert not any(marker_counts), marker_counts
        return len(calls), marker_counts
    finally:
        server.release.set()
        rpc.close()


def main():
    """Exercise stale-only and mixed input without contacting an external provider."""
    with tempfile.TemporaryDirectory(prefix="rmb-legacy-wake-") as directory:
        for label, mixed, wake in (("Baseline", False, False), ("Stale-only", False, True), ("Mixed", True, True)):
            with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
                server.inputs, server.started, server.release = [], threading.Event(), threading.Event()
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    count, markers = run_case(Path(directory) / label, server, mixed, wake)
                    print(f"{label}: {count} provider requests; marker counts {markers}.")
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    main()
