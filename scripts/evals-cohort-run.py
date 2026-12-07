#!/usr/bin/env python3
"""Run approved cohort attempts serially and stop dispatch on provider pushback."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
MANIFEST = EVALS / "experiments/cohort-695.yaml"
PUSHBACK = re.compile(
    r"rate.?limit|too many requests|\b429\b|quota|insufficient.{0,30}(credit|balance)|"
    r"(credit|balance).{0,30}(exhausted|insufficient)|spending limit",
    re.IGNORECASE,
)


def load_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a YAML mapping in {path}")
    return value


def expected_tasks(manifest: dict[str, Any], experiment: Path) -> list[str]:
    for route in manifest["routes"]:
        if (ROOT / route["smoke_experiment"]).resolve() == experiment.resolve():
            case = manifest["smoke"]["case"]
            return [f"tasks-judged/{case}.yaml"]
        if (ROOT / route["experiment"]).resolve() == experiment.resolve():
            return [f"tasks-judged/{case}.yaml" for case in manifest["cases"]]
    raise ValueError(f"experiment is not listed in {MANIFEST.relative_to(ROOT)}")


def pushback_reason(result: dict[str, Any]) -> str | None:
    details = result.get("error_details")
    category = result.get("error_category")
    if isinstance(details, dict):
        category = category or details.get("error_category")
    message = " ".join(
        str(value)
        for value in (
            result.get("error_message"),
            result.get("error_log_tail"),
            details.get("error_message") if isinstance(details, dict) else None,
        )
        if value
    )
    if category in {"agent_rate_limit", "agent_billing_error"}:
        return f"provider error category {category}"
    match = PUSHBACK.search(message)
    return match.group(0) if match else None



def _has_record_artifact(output: str) -> bool:
    """True only when recorder output names an existing JSON artifact."""
    for line in output.splitlines():
        candidate = Path(line.strip())
        if not line.strip() or candidate.suffix != ".json":
            continue
        path = candidate if candidate.is_absolute() else ROOT / candidate
        if path.is_file():
            return True
    return False


def _preserved_record(attempt_dir: Path, experiment_id: str, variant_id: str) -> bool:
    """Require matching terminal run and provenance artifacts before skipping a tuple."""
    run = json.loads((attempt_dir / "run.json").read_text(encoding="utf-8"))
    (result,) = run["task_results"]
    if (
        result["variant_id"] != variant_id
        or result.get("replicate_index", 0) != 0
        or pushback_reason(result)
    ):
        return False
    date = run["start_time"][:10]
    record = ROOT / "evals/provenance" / f"{experiment_id}-{date}-{attempt_dir.name}.json"
    if not record.is_file():
        return False
    evidence = json.loads(record.read_text(encoding="utf-8"))
    (case,) = evidence["cases"]
    return (
        evidence["experiment_id"] == experiment_id
        and evidence["run_id"] == run["run_id"] == attempt_dir.name
        and evidence["started_at"] == run["start_time"]
        and evidence["completed_at"] == run["end_time"]
        and case["variant_id"] == variant_id
        and case["task_id"] == result["task_id"]
        and case.get("replicate_index", 0) == 0
        and case["outcome"] in {"succeeded", "failed", "error"}
    )


def run(args: argparse.Namespace) -> int:
    manifest = load_yaml(MANIFEST)
    experiment_path = (ROOT / args.experiment).resolve()
    experiment = load_yaml(experiment_path)
    expected = expected_tasks(manifest, experiment_path)
    selected_tasks = [str(Path(task)) for task in args.tasks] or expected
    if selected_tasks != expected:
        raise ValueError("task paths do not match the selected manifest case set")
    if args.judge != manifest["judge"]["id"]:
        raise ValueError("judge does not match the cohort manifest")

    variants = experiment.get("variants")
    if not isinstance(variants, list) or not variants:
        raise ValueError("experiment must declare at least one variant")
    if manifest["repeats"] != 1:
        raise ValueError("cohort manifest must use one repeat")
    if len(variants) == 1:
        if variants[0].get("variant_id") != manifest["smoke"]["variant"]:
            raise ValueError("smoke variant does not match the cohort manifest")
    elif [variant.get("variant_id") for variant in variants] != manifest["variants"]:
        raise ValueError("cohort variants do not match the manifest")

    if args.dry_run:
        print(f"cohort runner: {len(variants) * len(selected_tasks)} attempt(s) from {experiment_path.relative_to(ROOT)}")
        for variant in variants:
            for task_path in selected_tasks:
                print(f"  {variant.get('variant_id')} {task_path}")
        return 0

    run_root = (ROOT / args.run_root).resolve()
    resume = getattr(args, "resume", False)
    if run_root.exists() != resume:
        raise ValueError("resume requires an existing run root; a fresh run requires an unused root")
    if resume and (run_root / "provider-pushback.json").exists():
        raise ValueError("provider pushback is recorded; do not resume dispatch")
    command = shutil.which("coder-eval")
    if not command:
        raise RuntimeError("coder-eval is not available in the isolated runner environment")
    run_root.mkdir(parents=True, exist_ok=resume)
    experiment_root = run_root / "experiments"
    experiment_root.mkdir(exist_ok=resume)
    env = os.environ.copy()
    env["CODER_EVAL_STOP_ON_PROVIDER_PUSHBACK"] = "1"
    env["TELEMETRY_ENABLED"] = "false"

    for variant in variants:
        variant_id = variant.get("variant_id")
        if not isinstance(variant_id, str) or not variant_id:
            raise ValueError("variant is missing its id")
        variant_experiment = copy.deepcopy(experiment)
        variant_experiment["variants"] = [variant]
        experiment_file = experiment_root / f"{variant_id}.yaml"
        experiment_text = yaml.safe_dump(variant_experiment, sort_keys=False, allow_unicode=True, width=10**6)
        if experiment_file.exists():
            if experiment_file.read_text(encoding="utf-8") != experiment_text:
                raise ValueError(f"existing experiment differs from the frozen variant: {experiment_file.name}")
        else:
            experiment_file.write_text(experiment_text, encoding="utf-8")
        experiment_arg = experiment_file.relative_to(EVALS).as_posix()

        for task_path in selected_tasks:
            task_id = Path(task_path).relative_to("tasks-judged").with_suffix("").as_posix()
            run_id = f"{variant_id}__{task_id.replace('/', '__')}"
            attempt_dir = run_root / "attempts" / run_id
            if attempt_dir.exists():
                if not resume or not _preserved_record(attempt_dir, experiment["experiment_id"], variant_id):
                    raise ValueError(f"cannot resume {run_id}: terminal run and provenance do not reconcile")
                print(f"cohort runner: preserving recorded {run_id}", flush=True)
                continue
            attempt_dir.parent.mkdir(parents=True, exist_ok=True)
            attempt_arg = attempt_dir.relative_to(EVALS).as_posix()
            task = subprocess.run(
                [
                    command,
                    "run",
                    "--run-dir",
                    attempt_arg,
                    "--max-parallel",
                    "1",
                    "--repeats",
                    "1",
                    "-e",
                    experiment_arg,
                    "--exclude-tags",
                    "claude-only,codex-only,skip:omp,model-classes",
                    task_path,
                ],
                cwd=EVALS,
                env=env,
                check=False,
            )
            run_json = attempt_dir / "run.json"
            if not run_json.is_file():
                print(f"cohort runner: no terminal run record for {run_id}; stopping", file=sys.stderr)
                return task.returncode or 1
            run_record = json.loads(run_json.read_text(encoding="utf-8"))
            task_results = run_record.get("task_results") or []
            if len(task_results) != 1:
                print(f"cohort runner: expected one task result for {run_id}; stopping", file=sys.stderr)
                return 1

            reason = pushback_reason(task_results[0])
            recording = subprocess.run(
                [
                    "make",
                    "evals-record",
                    f"RUN={attempt_dir.relative_to(ROOT).as_posix()}",
                    f"EXPERIMENT={experiment_file.relative_to(ROOT).as_posix()}",
                    f"JUDGE={args.judge}",
                    "JOBS=1",
                ],
                cwd=ROOT,
                env=env,
                check=False,
                capture_output=True,
                text=True,
            )
            if recording.stdout:
                print(recording.stdout, end="")
            if recording.stderr:
                print(recording.stderr, end="", file=sys.stderr)
            recorded_file = _has_record_artifact(recording.stdout)
            recorded_ok = recording.returncode == 0 and recorded_file
            if reason:
                marker = {
                    "attempt": attempt_dir.relative_to(ROOT).as_posix(),
                    "task_id": task_results[0].get("task_id"),
                    "variant_id": variant_id,
                    "reason": reason,
                    "recorded": recorded_ok,
                    "next_dispatch": "stopped",
                }
                (run_root / "provider-pushback.json").write_text(
                    json.dumps(marker, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
                print(f"cohort runner: provider pushback observed; no further attempts dispatched: {reason}", file=sys.stderr)
                return 2
            if not recorded_ok:
                print(f"cohort runner: could not verify a record for {run_id}; stopping", file=sys.stderr)
                return recording.returncode or 1
            if task.returncode and not (task.returncode == 1 and task_results[0].get("status") == "FAILURE"):
                print(f"cohort runner: runner exited {task.returncode}; stopping", file=sys.stderr)
                return task.returncode
    print(f"cohort runner: completed {len(variants) * len(selected_tasks)} isolated attempt(s)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", required=True, help="approved experiment path relative to repository root")
    parser.add_argument("--run-root", default="", help="unique run root relative to the repository")
    parser.add_argument("--judge", required=True)
    parser.add_argument("--resume", action="store_true", help="skip verified terminal tuples in an existing run")
    parser.add_argument("--dry-run", action="store_true", help="validate and list attempts without inference")
    parser.add_argument("tasks", nargs="*")
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        print(f"cohort runner: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
