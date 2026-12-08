"""Run one isolated benchmark attempt with an identity-bound watchdog receipt."""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path
from typing import Any


def write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def run_attempt(command: list[str], *, attempt_dir: Path, cwd: Path, env: dict[str, str],
                identity: dict[str, Any], run_dir: Path | None = None,
                timeout: float = 1200) -> tuple[int, bool]:
    """Dispatch once; retain the raw exit and mark watchdog expiry incomplete."""
    if timeout <= 0:
        raise ValueError("watchdog must be positive")
    attempt_dir.mkdir(parents=True, exist_ok=False)
    write_json(attempt_dir / "dispatch.json", identity)
    with (attempt_dir / "runner.log").open("wb") as output:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            write_json(attempt_dir / "watchdog-receipt.json", {
                **identity, "limit_cause": "whole_task_watchdog", "completion": "incomplete",
                "score": None, "raw_run_present": run_dir is not None and (run_dir / "run.json").is_file(),
                "subprocess_returncode": process.returncode,
            })
            return process.returncode, True
        write_json(attempt_dir / "process-exit.json", {**identity, "subprocess_returncode": process.returncode})
        return process.returncode, False
