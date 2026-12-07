"""Deterministic checks for the #695 cohort's dispatch safety guards."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


preflight = load_script("evals_preflight", "scripts/evals-preflight.py")
runner = load_script("evals_cohort_run", "scripts/evals-cohort-run.py")


class CohortPreflightTest(unittest.TestCase):
    def test_enabled_agent_judges_are_checked_in_both_criterion_lists(self):
        for key in ("success_criteria", "post_failure_criteria"):
            with self.subTest(key=key):
                task = {key: [{"type": "agent_judge"}]}
                self.assertTrue(preflight.has_enabled_agent_judge(task))

    def test_disabled_agent_judges_are_allowed_in_both_criterion_lists(self):
        for key in ("success_criteria", "post_failure_criteria"):
            with self.subTest(key=key):
                task = {key: [{"type": "agent_judge", "enabled": False}]}
                self.assertFalse(preflight.has_enabled_agent_judge(task))


class CohortRunnerTest(unittest.TestCase):
    def test_snapshot_disables_rate_limit_and_generic_api_retries(self):
        code = (
            "import os; os.environ['CODER_EVAL_STOP_ON_PROVIDER_PUSHBACK']='1'; "
            "import coder_eval_omp.agent; "
            "from coder_eval.errors.categories import ErrorCategory, RETRY_CONFIG; "
            "assert RETRY_CONFIG[ErrorCategory.AGENT_RATE_LIMIT].max_retries == 0; "
            "assert RETRY_CONFIG[ErrorCategory.AGENT_API_ERROR].max_retries == 0"
        )
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)

    def test_generic_api_429_stops_before_another_attempt_and_marks_missing_record(self):
        with tempfile.TemporaryDirectory(dir=runner.EVALS) as temporary:
            temp = Path(temporary)
            bin_dir = temp / "bin"
            bin_dir.mkdir()
            calls = temp / "dispatches.txt"
            coder_eval = bin_dir / "coder-eval"
            coder_eval.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "run_dir = Path(args[args.index('--run-dir') + 1])\n"
                "run_dir.mkdir(parents=True, exist_ok=True)\n"
                "(run_dir / 'run.json').write_text(json.dumps({'task_results': [{"
                "'task_id': 'issue/01-open-a-task-issue', "
                "'error_category': 'agent_api_error', "
                "'error_message': 'HTTP 429 Too Many Requests'}]}))\n"
                "with open(os.environ['COHORT_TEST_CALLS'], 'a', encoding='utf-8') as stream:\n"
                "    stream.write('dispatch\\n')\n",
                encoding="utf-8",
            )
            coder_eval.chmod(0o755)
            fake_make = bin_dir / "make"
            fake_make.write_text(f"#!{sys.executable}\nraise SystemExit(0)\n", encoding="utf-8")
            fake_make.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
            env["COHORT_TEST_CALLS"] = str(calls)
            old_path = os.environ.get("PATH")
            old_calls = os.environ.get("COHORT_TEST_CALLS")
            os.environ.update({"PATH": env["PATH"], "COHORT_TEST_CALLS": str(calls)})
            run_root = temp / "run"
            args = Namespace(
                experiment="evals/experiments/omp-gpt-6-luna.yaml",
                run_root=run_root.relative_to(ROOT).as_posix(),
                judge="omp-gpt-6.1-sol",
                dry_run=False,
                tasks=[],
            )
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(runner.run(args), 2)
            finally:
                if old_path is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = old_path
                if old_calls is None:
                    os.environ.pop("COHORT_TEST_CALLS", None)
                else:
                    os.environ["COHORT_TEST_CALLS"] = old_calls

            self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), ["dispatch"])
            marker = json.loads((run_root / "provider-pushback.json").read_text(encoding="utf-8"))
            self.assertEqual(marker["next_dispatch"], "stopped")
            self.assertFalse(marker["recorded"])


if __name__ == "__main__":
    unittest.main()
