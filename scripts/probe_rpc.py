"""Shared isolated Omp RPC subprocess driver for acceptance probes.

The driver owns only a disposable RPC subprocess: it starts Omp with the
caller's explicit extensions, reads frames with bounded deadlines, checks
extension errors, and disposes the process. It imports no inbox, supervisor
or other legacy user-facing module.
"""
from __future__ import annotations

import json
import queue
import shutil
import subprocess
import threading
import time


class Rpc:
    """Control only an owned isolated RPC subprocess with bounded frame reads."""

    def __init__(self, base, env, extensions, extra_args=(), tools="read", timeout=30):
        self.errors = (base / "seed.stderr").open("w+")
        argv = [shutil.which("omp"), "--mode", "rpc",
                "--no-skills", "--no-rules", "--no-context-files", "--no-title", "--tools", tools,
                "--session-dir", str(base / "sessions"), "--model", "cold-proof/proof"]
        if extensions is not None:
            argv.append("--no-extensions")
            for extension in extensions:
                argv += ["--extension", str(extension)]
        argv += list(extra_args)
        self.process = subprocess.Popen(argv, cwd=base / "sandbox", env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.errors, text=True, bufsize=1)
        self.frames = queue.Queue()
        self.seen = []
        self.timeout = timeout

        def collect():
            for line in self.process.stdout:
                try:
                    self.frames.put(json.loads(line))
                except json.JSONDecodeError:
                    continue
            self.frames.put(None)
        threading.Thread(target=collect, daemon=True).start()
        try:
            self.until(lambda f: f.get("type") == "ready")
        except BaseException:
            self.close()
            raise

    def send(self, command):
        """Write one supported RPC command to this process's own input."""
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()

    def until(self, predicate):
        """Fail on actual extension errors or a bounded observation deadline."""
        deadline = time.monotonic() + self.timeout
        seen = []
        while time.monotonic() < deadline:
            try:
                frame = self.frames.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            seen.append(frame)
            self.seen.append(frame)
            if frame is None or frame.get("type") == "extension_error":
                break
            if predicate(frame):
                return frame
        self.errors.seek(0)
        raise AssertionError(f"Omp RPC proof failed: {seen}; {self.errors.read()}")

    def terminal(self):
        """Observe an actual terminal run, not prompt scheduling acceptance."""
        return self.until(lambda f: f.get("type") == "agent_end" and f.get("isTerminal") is not False)

    def close(self):
        """Gracefully dispose the isolated session and any timer managed by its extensions."""
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.errors.close()
