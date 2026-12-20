#!/usr/bin/env python3
"""Check Omp judge safeguards and calibration route stops without inference."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

SPEC = importlib.util.spec_from_file_location("evals_judge", Path(__file__).with_name("evals-judge.py"))
JUDGE_MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = JUDGE_MODULE
SPEC.loader.exec_module(JUDGE_MODULE)


class JudgeRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.judge = JUDGE_MODULE.Judge(
            "omp-gpt-6.2-sol",
            "omp",
            "openai-codex/gpt-6.2-sol",
            "candidate",
            {"thinking": "off", "timeout_seconds": 300},
            None,
        )

    def test_isolated_home_disables_all_retry_and_fallback_controls(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            overrides = JUDGE_MODULE.build_judge_home(root, root / "real-agent", self.judge)
            config = yaml.safe_load((Path(overrides["HOME"]) / ".omp/agent/config.yml").read_text())

        self.assertEqual(
            config["retry"],
            {
                "enabled": False,
                "modelFallback": False,
                "usageAwareFallback": False,
                "waitForUsageReset": False,
            },
        )


    def test_runtime_clears_config_redirects_and_pins_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            event = {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "stopReason": "stop",
                    "model": "gpt-6.2-sol",
                    "provider": "openai-codex",
                    "content": [{"type": "text", "text": "{\"score\":1,\"rationale\":\"ok\"}"}],
                },
            }
            process = subprocess.CompletedProcess([], 0, stdout=json.dumps(event), stderr="")
            env = {
                "HOME": temporary,
                "PATH": "/bin",
                "PI_CONFIG_DIR": "/external/config",
                "OMP_PROFILE": "profile",
                "PI_PROFILE": "profile",
                "PI_CODING_AGENT_DIR": "/external/agent",
            }
            observed = {}

            def invoke(argv, **kwargs):
                observed["argv"] = argv
                observed["env"] = kwargs["env"]
                observed["config"] = yaml.safe_load(
                    (Path(kwargs["env"]["HOME"]) / ".omp/agent/config.yml").read_text()
                )
                return process

            with (
                patch.object(JUDGE_MODULE, "omp_binary", return_value="/bin/omp"),
                patch.object(JUDGE_MODULE.subprocess, "run", side_effect=invoke),
            ):
                result = JUDGE_MODULE.run_omp(self.judge, "system", "prompt", env)

            argv = observed["argv"]
            child_env = observed["env"]
            config = observed["config"]
            self.assertEqual((result.observed_provider, result.observed_model), ("openai-codex", "gpt-6.2-sol"))
            self.assertEqual(argv[argv.index("--model") + 1], "openai-codex/gpt-6.2-sol")
            self.assertIn("--no-tools", argv)
            self.assertEqual(argv[argv.index("--thinking") + 1], "off")
            self.assertTrue(all(name not in child_env for name in (
                "PI_CONFIG_DIR", "OMP_PROFILE", "PI_PROFILE", "PI_CODING_AGENT_DIR"
            )))
            self.assertFalse(config["retry"]["enabled"])

    def calibration(self, observed_model, observed_provider):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            labels = {
                "set_id": "runtime-check",
                "rubric": {"task": "unused", "criterion": 0},
                "acceptance": {
                    "pass_score": 0.7,
                    "min_accuracy": 1.0,
                    "max_false_passes": 0,
                    "max_errors": 0,
                },
                "examples": [
                    {"id": "first", "kind": "true-positive", "label": "pass", "transcript": "one.txt"},
                    {"id": "second", "kind": "true-positive", "label": "pass", "transcript": "two.txt"},
                ],
            }
            (directory / "labels.yaml").write_text(yaml.safe_dump(labels))
            (directory / "one.txt").write_text("first transcript")
            (directory / "two.txt").write_text("second transcript")
            calls = []

            def runner(judge, system_prompt, user_message):
                calls.append(user_message)
                return JUDGE_MODULE.RouteResult(
                    text=json.dumps({"score": 1.0, "rationale": "supported", "findings": []}),
                    observed_model=observed_model,
                    observed_provider=observed_provider,
                )

            with (
                patch.object(JUDGE_MODULE, "calibration_criterion", return_value={"prompt": "rubric"}),
                patch.object(JUDGE_MODULE, "build_user_message", side_effect=lambda criterion, text: text),
            ):
                result = JUDGE_MODULE.run_calibration(self.judge, directory, runner)
            return result, calls

    def test_mismatched_or_unreported_route_stops_before_next_label(self):
        cases = (
            ("gpt-6.1-sol", "openai-codex"),
            ("gpt-6.2-sol", "openai"),
            (None, None),
        )
        for model, provider in cases:
            with self.subTest(model=model, provider=provider):
                result, calls = self.calibration(model, provider)
                self.assertEqual(len(calls), 1)
                self.assertFalse(result["complete"])
                self.assertEqual(result["stopped_reason"], {"kind": "route_mismatch", "example_id": "first"})
                self.assertEqual(result["errors"], 1)
                self.assertEqual(result["examples"][0]["observed_model"], model or "unavailable")
                self.assertEqual(result["examples"][0]["observed_provider"], provider or "unavailable")

    def test_matching_route_records_both_observed_identity_fields(self):
        result, calls = self.calibration("gpt-6.2-sol", "openai-codex")

        self.assertEqual(len(calls), 2)
        self.assertTrue(result["complete"])
        self.assertEqual(result["errors"], 0)
        for example in result["examples"]:
            self.assertEqual(example["observed_model"], "gpt-6.2-sol")
            self.assertEqual(example["observed_provider"], "openai-codex")


    def test_ordinary_grading_rejects_model_or_provider_mismatch(self):
        criterion = {"type": "agent_judge", "prompt": "rubric"}
        cases = (
            ("gpt-6.1-sol", "openai-codex"),
            ("gpt-6.2-sol", "openai"),
        )
        for model, provider in cases:
            with self.subTest(model=model, provider=provider):
                calls = []

                def runner(judge, system_prompt, user_message):
                    calls.append(user_message)
                    return JUDGE_MODULE.RouteResult(
                        text=json.dumps({"score": 1.0, "rationale": "supported", "findings": []}),
                        observed_model=model,
                        observed_provider=provider,
                    )

                with (
                    patch.object(JUDGE_MODULE, "task_criteria", return_value=[(0, criterion, "success_criteria")]),
                    patch.object(JUDGE_MODULE, "check_portable"),
                    patch.object(JUDGE_MODULE, "render_transcript", return_value="transcript"),
                    patch.object(JUDGE_MODULE, "build_user_message", return_value="prompt"),
                ):
                    result = JUDGE_MODULE.judge_replicate(self.judge, {}, {}, runner)

                entry = result["criteria"][0]
                self.assertEqual(len(calls), 1)
                self.assertEqual(entry["status"], "error")
                self.assertEqual(entry["error"]["kind"], "route_mismatch")
                self.assertEqual(entry["observed"], {"model": model, "provider": provider})
                self.assertNotIn("score", entry)

    def test_resume_rejects_incompatible_grades_before_any_dispatch(self):
        task = {
            "task_id": "review",
            "success_criteria": [{"type": "agent_judge", "prompt": "rubric"}],
        }
        frozen = JUDGE_MODULE.freeze_sha(self.judge, {"review": JUDGE_MODULE.rubric_identity(task)})
        row = {"task_id": "review", "variant_id": "arm", "replicate_index": 1}
        observed = {"model": "gpt-6.2-sol", "provider": "openai-codex"}
        grade = {"status": "judged", "score": 1.0, "observed": observed}
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            task_file = run / "review.yaml"
            task_file.write_text(yaml.safe_dump(task))
            sidecar_path = JUDGE_MODULE.sidecar_path(run, self.judge, "arm", "review", 1)
            sidecar_path.parent.mkdir(parents=True)
            record = {**row, "freeze_sha": frozen, "criteria": [grade, {"status": "error"}]}
            sidecar_path.write_text(json.dumps(record))
            original = sidecar_path.read_bytes()
            run_file = run / "run.json"
            run_file.write_text(json.dumps({"run_id": "resume", "task_results": [row]}))

            def forbid_dispatch(*args):
                self.fail("resuming saved grades dispatched a new grade")

            manifest = JUDGE_MODULE.judge_run(run, self.judge, [task_file], forbid_dispatch, resume=True)
            self.assertEqual((manifest["replicates_judged"], manifest["criterion_errors"]), (1, 1))
            self.assertEqual(sidecar_path.read_bytes(), original)

            # Check saved evidence before dispatching even an earlier missing replicate.
            pending = {**row, "replicate_index": 0}
            run_file.write_text(json.dumps({"run_id": "resume", "task_results": [pending, row]}))
            manifest_path = run / "judge" / self.judge.judge_id / "manifest.json"
            original_manifest = manifest_path.read_bytes()
            for incompatible in (
                {**observed, "model": "gpt-6.1-sol"},
                {**observed, "provider": "openai"},
                {"model": "unavailable", "provider": "unavailable"},
                None,
            ):
                with self.subTest(observed=incompatible):
                    if incompatible is None:
                        grade.pop("observed")
                    else:
                        grade["observed"] = incompatible
                    sidecar_path.write_text(json.dumps(record))
                    saved = sidecar_path.read_bytes()
                    with self.assertRaisesRegex(JUDGE_MODULE.JudgeError, "cannot resume sidecar") as caught:
                        JUDGE_MODULE.judge_run(run, self.judge, [task_file], forbid_dispatch, resume=True)
                    self.assertEqual(caught.exception.kind, "route_mismatch")
                    self.assertEqual(sidecar_path.read_bytes(), saved)
                    self.assertEqual(manifest_path.read_bytes(), original_manifest)


if __name__ == "__main__":
    unittest.main()
