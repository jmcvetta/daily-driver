"""Exercise the offline whole-attempt watchdog and dispatch boundary."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from evals_benchmark_v2_attempt import run_attempt


class AttemptWatchdogTest(unittest.TestCase):
    def test_nonending_attempt_is_incomplete_and_cannot_be_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            attempt = root / "attempt"
            identity = {"variant_id": "bare", "task_id": "case", "replicate_index": 0,
                        "batch": "core", "route": "gpt-6.1-sol", "phase": "pilot"}
            command = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"]
            _, expired = run_attempt(command, attempt_dir=attempt, cwd=root, env=os.environ.copy(),
                                     identity=identity, timeout=0.25)
            self.assertTrue(expired)
            receipt = json.loads((attempt / "watchdog-receipt.json").read_text())
            self.assertEqual(receipt, {**identity, "limit_cause": "whole_task_watchdog",
                                      "completion": "incomplete", "score": None, "raw_run_present": False})
            self.assertIn("started", (attempt / "runner.log").read_text())
            with self.assertRaises(FileExistsError):
                run_attempt(command, attempt_dir=attempt, cwd=root, env=os.environ.copy(), identity=identity, timeout=1)

    def test_completed_attempt_preserves_output_without_watchdog_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            attempt = root / "attempt"
            code, expired = run_attempt([sys.executable, "-c", "print('complete')"], attempt_dir=attempt,
                                        cwd=root, env=os.environ.copy(), identity={"task_id": "case"}, timeout=2)
            self.assertEqual((code, expired), (0, False))
            self.assertEqual((attempt / "runner.log").read_text(), "complete\n")
            self.assertFalse((attempt / "watchdog-receipt.json").exists())


if __name__ == "__main__":
    unittest.main()
