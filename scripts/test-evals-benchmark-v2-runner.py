"""Offline v2 route, batch, and evaluator precedence checks."""

from __future__ import annotations

import contextlib
import io
import sys
import importlib.util
import tempfile
import json
import hashlib
import os
import subprocess
from argparse import Namespace
from unittest.mock import patch
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("benchmark_v2_runner", ROOT / "scripts/evals-benchmark-v2.py")
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class RunnerPlanTest(unittest.TestCase):
    def test_v2_prices_do_not_use_reviewer_fallback_rates(self):
        from coder_eval_omp.pricing import UNREPORTED, cost_usd

        model = "vercel-ai-gateway/thinkingmachines/inkling-2-small"
        message = {"tokens": {"uncached_input_tokens": 1000}}
        with patch.dict(os.environ, {
            "CODER_EVAL_BENCHMARK_V2": "1",
            "CODER_EVAL_BENCHMARK_V2_OMP_PRICES": str(runner.V2 / "pricing/omp.json"),
        }):
            self.assertEqual(cost_usd(model, [message]), UNREPORTED)
            self.assertIsInstance(cost_usd(model, [{**message, "upstream": "fireworks"}]), float)

    def test_batch_phases_are_disjoint_and_smoke_is_independent(self):
        all_cases = [case for cases in runner.snapshot.BATCHES.values() for case in cases]
        self.assertEqual(len(all_cases), 12)
        self.assertEqual(len(set(all_cases)), 12)
        routes = [route["id"] for route in runner.load_yaml(ROOT / "evals/experiments/cohort-695.yaml")["routes"]]
        self.assertEqual(len(routes), 9)
        for batch, cases in runner.snapshot.BATCHES.items():
            for route in routes:
                cohort, arms = runner.selected_cases(batch, route, "cohort")
                self.assertEqual((cohort, arms), (list(cases), ["bare", "with-plugin"]))
            for route in runner.PILOT_ROUTES:
                pilot, arms = runner.selected_cases(batch, route, "pilot")
                self.assertEqual(pilot, [runner.PILOTS[batch]])
                self.assertEqual(arms, ["bare", "with-plugin"])
        for route in routes:
            self.assertEqual(runner.selected_cases("core", route, "smoke"),
                             (["task-worktree/01-isolate-new-task-omp"], ["with-plugin"]))
        for args in [("core", "gpt-6-luna", "pilot"), ("readiness", "gpt-6-luna", "smoke"),
                     ("core", "other", "cohort"), ("other", "gpt-6-luna", "cohort")]:
            with self.assertRaises(ValueError):
                runner.selected_cases(*args)
    def test_dry_runs_enumerate_each_batch_and_phase_without_dispatch(self):
        source = yaml.safe_load((ROOT / "evals/tasks/issue/01-open-a-task-issue.yaml").read_text())
        source["run_limits"] = {"max_turns": 5, "turn_timeout": 60, "task_timeout": 90}
        with tempfile.TemporaryDirectory() as directory:
            v2 = Path(directory)
            for cases in runner.snapshot.BATCHES.values():
                for case in cases:
                    path = v2 / "tasks" / f"{case}.yaml"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    source["task_id"] = case.replace("/", "-")
                    path.write_text(yaml.safe_dump(source, sort_keys=False))
            smoke = v2 / "smoke/tasks/task-worktree/01-isolate-new-task-omp.yaml"
            smoke.parent.mkdir(parents=True)
            source["task_id"] = "task-worktree-01-isolate-new-task-omp"
            smoke.write_text(yaml.safe_dump(source, sort_keys=False))
            with patch.object(runner, "V2", v2), patch.object(runner, "dispatch") as dispatch:
                for batch, cases in runner.snapshot.BATCHES.items():
                    for phase, route, count in (("cohort", "gpt-6-luna", len(cases) * 2),
                                                ("pilot", "gpt-6.1-sol", 2),
                                                ("pilot", "k3.1-pro", 2)):
                        argv = ["runner", "--batch", batch, "--route", route, "--phase", phase,
                                "--run", f"evals/runs/v2-test-{batch}-{phase}-{route}",
                                "--judge", runner.JUDGE, "--dry-run"]
                        output = io.StringIO()
                        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
                            self.assertEqual(runner.main(), 0)
                        self.assertEqual(len(output.getvalue().splitlines()), count)
                argv = ["runner", "--batch", "core", "--route", "gpt-6-luna", "--phase", "smoke",
                        "--run", "evals/runs/v2-test-smoke", "--judge", runner.JUDGE, "--dry-run"]
                output = io.StringIO()
                with patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
                    self.assertEqual(runner.main(), 0)
                self.assertEqual(len(output.getvalue().splitlines()), 1)
                dispatch.assert_not_called()


    def test_task_local_and_experiment_limits_cannot_override_cli(self):
        source = ROOT / "evals/tasks/issue/01-open-a-task-issue.yaml"
        experiment = ROOT / "evals/experiments/omp-gpt-6.1-sol-ablation.yaml"
        with tempfile.TemporaryDirectory() as directory:
            task = yaml.safe_load(source.read_text())
            task["run_limits"] = {"max_turns": 5, "turn_timeout": 60, "task_timeout": 90}
            task_path = Path(directory) / "task.yaml"
            task_path.write_text(yaml.safe_dump(task, sort_keys=False))
            for variant, plugins in [("bare", []), ("with-plugin", [{"type": "local", "path": directory}])]:
                flags = runner.command_overrides("openai-codex/gpt-6.1-sol", plugins, None)
                runner.validate_resolved(task_path, experiment, variant, flags)

    def test_unlisted_judge_variant_model_and_repeat_are_refused(self):
        base = ["runner", "--batch", "core", "--route", "gpt-6-luna", "--phase", "cohort",
                "--run", "evals/runs/v2-invalid-test", "--judge", runner.JUDGE, "--dry-run"]
        with patch.object(runner, "dispatch") as dispatch, contextlib.redirect_stderr(io.StringIO()):
            wrong_judge = base.copy()
            wrong_judge[wrong_judge.index(runner.JUDGE)] = "other-judge"
            with patch.object(sys, "argv", wrong_judge):
                self.assertEqual(runner.main(), 1)
            for extra in (["--variant", "other"], ["--model", "other"], ["--repeats", "2"]):
                with patch.object(sys, "argv", base + extra), self.assertRaises(SystemExit) as error:
                    runner.main()
                self.assertEqual(error.exception.code, 2)
            dispatch.assert_not_called()

    def test_only_dispatch_requires_a_committed_freeze(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            argv = ["runner", "--batch", "core", "--route", "gpt-6-luna", "--phase", "cohort",
                    "--run", str(path / "unused"), "--judge", runner.JUDGE]
            errors = io.StringIO()
            with (patch.object(runner, "V2", path), patch.object(sys, "argv", argv),
                  patch.object(runner, "dispatch") as dispatch, contextlib.redirect_stderr(errors)):
                self.assertEqual(runner.main(), 1)
                self.assertIn("frozen/core.json", errors.getvalue())
                dispatch.assert_not_called()

    def test_generic_timeout_requires_evidence_to_name_a_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            result = {"variant_id": "bare", "task_id": "case", "status": "TIMEOUT"}
            self.assertIsNone(runner.limit_cause(run, result, watchdog=False))
            self.assertEqual(runner.limit_cause(run, result, watchdog=True), "whole_task_watchdog")
            runner.write_json(run / "omp-protocol-observations.json", {
                "omp_settlement_evidence": {"attempts": [{"exit_reason": "timeout"}]},
            })
            self.assertEqual(runner.limit_cause(run, result, watchdog=False), "subject_elapsed_limit")
            self.assertEqual(runner.limit_cause(run, result, watchdog=True), "whole_task_watchdog")

    def test_nonfresh_and_latest_run_paths_are_refused(self):
        with self.assertRaises(ValueError):
            runner.run_path("evals/runs/latest", False)
        with self.assertRaises(ValueError):
            runner.run_path("", False)
        with tempfile.TemporaryDirectory(dir=ROOT / "evals") as directory:
            with self.assertRaises(ValueError):
                runner.run_path(directory, False)


    def test_pushback_stops_dispatch_and_blocks_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evals = root / "evals"
            evals.mkdir()
            run = evals / "runs" / "pilot"
            case = "epic/02-too-big-for-one-pr"
            args = Namespace(batch="core", route="gpt-6.1-sol", phase="pilot", judge=runner.JUDGE, resume=False)
            route, experiment = runner.resolve_route(args.route)
            calls = []

            def prepare(root, cases, batch, phase):
                original, judged = root / "tasks", root / "tasks-judged"
                for tree in (original, judged):
                    path = tree / f"{case}.yaml"
                    path.parent.mkdir(parents=True)
                    path.write_text("task_id: epic-02-too-big-for-one-pr\n")
                return original, judged

            def treatment(root):
                result = root / "treatment"
                result.mkdir()
                return result

            def attempt(command, *, attempt_dir, run_dir, cwd, env, identity):
                calls.append(identity)
                attempt_dir.mkdir(parents=True)
                runner.write_json(attempt_dir / "dispatch.json", identity)
                run_dir.mkdir()
                runner.write_json(run_dir / "run.json", {"run_id": run_dir.name, "task_results": [{
                    "task_id": identity["task_id"], "variant_id": identity["variant_id"],
                    "error_category": "agent_rate_limit", "status": "ERROR"}]})
                return 1, False

            with (patch.object(runner, "EVALS", evals), patch.object(runner, "check_toolchain"),
                  patch.object(runner, "check_execution_prerequisites"),
                  patch.object(runner, "prepare_inputs", side_effect=prepare),
                  patch.object(runner, "treatment", side_effect=treatment),
                  patch.object(runner.shutil, "which", return_value="coder-eval"),
                  patch.object(runner, "run_attempt", side_effect=attempt),
                  patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", ""))):
                self.assertEqual(runner.dispatch(args, run, {}, route, experiment, [case], ["bare", "with-plugin"]), 2)
                self.assertEqual(len(calls), 1)
                marker = json.loads((run / "provider-pushback.json").read_text())
                self.assertEqual(marker["next_dispatch"], "stopped")
                args.resume = True
                with self.assertRaisesRegex(ValueError, "pushback"):
                    runner.dispatch(args, run, {}, route, experiment, [case], ["bare", "with-plugin"])
                self.assertEqual(len(calls), 1)

    def test_existing_unrecorded_attempt_is_not_replayed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evals = root / "evals"
            evals.mkdir()
            run = evals / "runs" / "pilot"
            case = "epic/02-too-big-for-one-pr"
            args = Namespace(batch="core", route="gpt-6.1-sol", phase="pilot", judge=runner.JUDGE, resume=False)
            route, experiment = runner.resolve_route(args.route)
            calls = []

            def prepare(root, cases, batch, phase):
                original, judged = root / "tasks", root / "tasks-judged"
                for tree in (original, judged):
                    path = tree / f"{case}.yaml"
                    path.parent.mkdir(parents=True)
                    path.write_text("task_id: epic-02-too-big-for-one-pr\n")
                return original, judged

            def treatment(root):
                result = root / "treatment"
                result.mkdir()
                return result

            def missing(command, *, attempt_dir, run_dir, cwd, env, identity):
                calls.append(identity)
                attempt_dir.mkdir(parents=True)
                runner.write_json(attempt_dir / "dispatch.json", identity)
                return -15, True

            with (patch.object(runner, "EVALS", evals), patch.object(runner, "check_toolchain"),
                  patch.object(runner, "check_execution_prerequisites"),
                  patch.object(runner, "prepare_inputs", side_effect=prepare),
                  patch.object(runner, "treatment", side_effect=treatment),
                  patch.object(runner.shutil, "which", return_value="coder-eval"),
                  patch.object(runner, "run_attempt", side_effect=missing)):
                self.assertEqual(runner.dispatch(args, run, {}, route, experiment, [case], ["bare"]), 1)
                args.resume = True
                with patch.object(runner, "verify_resume_inputs", return_value=(run / "tasks", run / "tasks-judged", run / "treatment")):
                    with self.assertRaisesRegex(ValueError, "ambiguous or unrecorded"):
                        runner.dispatch(args, run, {}, route, experiment, [case], ["bare"])
                self.assertEqual(len(calls), 1)

    def test_identity_verified_incomplete_record_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            evals = Path(directory) / "evals"
            attempt = evals / "runs" / "pilot" / "attempt"
            raw = attempt / "raw"
            raw.mkdir(parents=True)
            provenance = evals / "provenance"
            provenance.mkdir()
            identity = {"variant_id": "bare", "task_id": "case", "replicate_index": 0,
                        "campaign": "benchmark-v2-core-gpt-6.1-sol-pilot"}
            runner.write_json(attempt / "dispatch.json", identity)
            runner.write_json(raw / "run.json", {"run_id": "raw", "task_results": [identity]})
            record = provenance / "record.json"
            runner.write_json(record, {"experiment_id": identity["campaign"], "run_id": "raw",
                                       "cases": [{**identity, "outcome": "incomplete", "metadata": identity}]})
            runner.write_json(attempt / "record-receipt.json", {
                "path": str(record), "sha256": hashlib.sha256(record.read_bytes()).hexdigest()})
            with patch.object(runner, "EVALS", evals):
                self.assertTrue(runner.preserved_attempt(attempt, raw, identity))
                runner.write_json(raw / "run.json", {"run_id": "other", "task_results": [identity]})
                self.assertFalse(runner.preserved_attempt(attempt, raw, identity))

if __name__ == "__main__":
    unittest.main()
