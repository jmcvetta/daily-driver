#!/usr/bin/env python3
"""Run one frozen reviewer arm serially and stop on provider pushback.

The wrapper never retries or changes providers. Run artifacts remain local;
make evals-record publishes the bounded provenance after grading.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from evals_reviewer_config import ReviewerConfig, load_reviewer_config
from evals_reviewer_resume import PUSHBACK, plan_resume, stage_resume

ROOT = Path(__file__).resolve().parent.parent

CASE_FILES = (
    "01-boundary", "02-contract", "03-authorization", "04-integrity",
    "05-clean-boundary", "06-clean-contract", "07-delta-fixed", "08-delta-incomplete",
)


def dispatch(command: list[str], execution_root: Path, run_dir: Path, arm: str, phase: str) -> int:
    """Run one arm while holding the campaign lock, and persist any pushback."""
    marker = run_dir.with_name(run_dir.name + ".direct-reviewer.json")
    with marker.open("x", encoding="utf-8") as stream:
        json.dump({"version": 1, "protocol": "direct-reviewer"}, stream)
        stream.write("\n")
    env = {**os.environ, "TELEMETRY_ENABLED": "false", "CODER_EVAL_STOP_ON_PROVIDER_PUSHBACK": "1"}
    process = subprocess.Popen(
        command, cwd=execution_root / "evals", env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, start_new_session=True, bufsize=1,
    )
    stopped = False
    assert process.stdout is not None
    try:
        for line in process.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            if not stopped and PUSHBACK.search(line):
                stopped = True
                marker = {
                    "reason": "provider quota or rate-limit pushback observed",
                    "arm": arm, "phase": phase, "run_dir": run_dir.name,
                    "action": "stop campaign dispatch; no retry",
                }
                run_dir.mkdir(parents=True, exist_ok=True)
                for directory in (run_dir.parent, run_dir):
                    (directory / "provider-stop.json").write_text(json.dumps(marker, indent=2) + "\n")
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
        status = process.wait(timeout=30)
    except BaseException:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise
    return 3 if stopped else status


def _selftest_pushback() -> None:
    """The provider stop must recognize a 402 credit refusal, not only 429s."""
    for text in (
        "omp provider error: 402 A positive credit balance is required",
        "insufficient_funds",
        "HTTP 402",
        "rate limit exceeded",
        "status 429",
        "quota exhausted",
    ):
        assert PUSHBACK.search(text), text
    for text in ("iteration 402 completed", "no error", "turn 4/2"):
        assert not PUSHBACK.search(text), text


SMOKE_GATE_CHECKS = (
    ("analysis_valid", "true", lambda value: value is True),
    ("attribution.valid", "true", lambda value: value is True),
    ("attribution.telemetry_valid", "true", lambda value: value is True),
    ("coverage.planned", "2", lambda value: value == 2),
    ("coverage.completed", "2", lambda value: value == 2),
    ("coverage.measurable_cohort", "true", lambda value: value is True),
    ("summary.reviewer_telemetry.verified", "2", lambda value: value == 2),
    ("summary.classification.full_review.tp", "1", lambda value: value == 1),
    ("summary.classification.clean.false_alarms", "0", lambda value: value == 0),
)

SMOKE_OUTCOMES = (
    ("reviewer-quality-01-boundary", "defects"),
    ("reviewer-quality-05-clean-boundary", "clear"),
)


def nested_value(record: dict, path: str) -> object:
    """Read a dotted path, returning a distinct value when a key is absent."""
    value: object = record
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return "missing"
        value = value[part]
    return value


def validate_smoke_record(record: dict, arm: str, active: ReviewerConfig) -> list[str]:
    """Check that the smoke proves the active arm's route, usage and outcomes."""
    reasons = []
    for path, expected in (
        ("arm", arm),
        ("attribution.expected_reviewer_selector", active.selector),
        ("settings.experiment_sha256", active.experiment_sha256),
        ("settings.route_overlay_sha256", active.overlay_sha256),
    ):
        value = nested_value(record, path)
        if value != expected:
            reasons.append(f"{path} is {value!r}; expected {expected!r}")
    requires_usd = active.requires_usd
    evidence_field = (
        "cost_comparison_valid" if requires_usd else "summary.reviewer_telemetry.usage_valid"
    )
    if nested_value(record, evidence_field) is not True:
        reasons.append(f"{evidence_field} is not true")
    for path, expected, accept in SMOKE_GATE_CHECKS:
        value = nested_value(record, path)
        if not accept(value):
            reasons.append(f"{path} is {value!r}; expected {expected}")
    if not requires_usd:
        attempts = record.get("attempts")
        if not isinstance(attempts, list):
            attempts = ()
        for case, verdict in SMOKE_OUTCOMES:
            if not any(
                isinstance(attempt, dict)
                and attempt.get("case_id") == case
                and attempt.get("status") == "completed"
                and attempt.get("reviewer_verdict") == verdict
                and attempt.get("score") == 1
                and attempt["score"] is not True
                for attempt in attempts
            ):
                reasons.append(f"{case} does not record a correct {verdict!r} review")
    return reasons


def _selftest_smoke_gate() -> None:
    """Reject failed evidence, even when it names the expected arm."""
    metered = ReviewerConfig(
        "vercel-ai-gateway/openai/gpt-6-luna:high",
        {}, "vercel-experiment-sha", {}, Path("vercel-overlay.yaml"), "vercel-overlay-sha",
    )
    subscription = ReviewerConfig(
        "openai-codex/gpt-6-luna:high",
        {}, "codex-experiment-sha", {}, Path("codex-overlay.yaml"), "codex-overlay-sha",
    )
    valid = {
        "arm": "vercel-luna",
        "analysis_valid": True,
        "attribution": {
            "valid": True, "telemetry_valid": True, "expected_reviewer_selector": metered.selector,
        },
        "cost_comparison_valid": True,
        "coverage": {"planned": 2, "completed": 2, "measurable_cohort": True},
        "settings": {
            "experiment_sha256": metered.experiment_sha256,
            "route_overlay_sha256": metered.overlay_sha256,
        },
        "summary": {
            "reviewer_telemetry": {"verified": 2},
            "classification": {"full_review": {"tp": 1}, "clean": {"false_alarms": 0}},
        },
    }
    assert validate_smoke_record(valid, "vercel-luna", metered) == []
    assert validate_smoke_record(dict(valid, cost_comparison_valid=False), "vercel-luna", metered) == [
        "cost_comparison_valid is not true",
    ]
    for path in (
        *(path for path, _, _ in SMOKE_GATE_CHECKS),
        "attribution.expected_reviewer_selector",
        "settings.experiment_sha256",
        "settings.route_overlay_sha256",
    ):
        broken = json.loads(json.dumps(valid))
        target = broken
        parts = path.split(".")
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = "wrong"
        reasons = validate_smoke_record(broken, "vercel-luna", metered)
        assert any(path in reason for reason in reasons), (path, reasons)
    assert any("arm" in reason for reason in validate_smoke_record(valid, "vercel-glm", metered))
    reasons = validate_smoke_record(valid, "vercel-luna", subscription)
    assert all(any(path in reason for reason in reasons) for path in (
        "attribution.expected_reviewer_selector", "settings.experiment_sha256", "settings.route_overlay_sha256",
    )), reasons
    valid["attribution"]["expected_reviewer_selector"] = subscription.selector
    valid["settings"]["experiment_sha256"] = subscription.experiment_sha256
    valid["settings"]["route_overlay_sha256"] = subscription.overlay_sha256
    valid["cost_comparison_valid"] = False
    valid["attempts"] = [
        {"case_id": "reviewer-quality-01-boundary", "status": "completed", "reviewer_verdict": "defects", "score": 1},
        {"case_id": "reviewer-quality-05-clean-boundary", "status": "completed", "reviewer_verdict": "clear", "score": 1},
    ]
    assert validate_smoke_record(valid, "vercel-luna", subscription) == [
        "summary.reviewer_telemetry.usage_valid is not true",
    ]
    valid["summary"]["reviewer_telemetry"]["usage_valid"] = True
    assert validate_smoke_record(valid, "vercel-luna", subscription) == []
    valid["attempts"][1]["score"] = 0
    assert any("05-clean-boundary" in reason for reason in validate_smoke_record(valid, "vercel-luna", subscription))


def main() -> int:
    """Dispatch only the named arm and phase into a fresh explicit run directory."""
    _selftest_pushback()
    _selftest_smoke_gate()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--arm",
        choices=(
            "glm",
            "deepseek",
            "vercel-deepseek-pro",
            "vercel-luna",
            "vercel-kimi",
            "vercel-glm",
            "vercel-glm-flash",
            "vercel-glm-flash-deterministic",
            "vercel-qwen",
            "vercel-mimo",
            "vercel-mistral",
            "vercel-inkling",
            "vercel-hy4-flash",
            "vercel-minimax-m4",
        ),
        required=True,
    )
    parser.add_argument("--phase", choices=("smoke", "cohort", "delta"), required=True)
    parser.add_argument(
        "--smoke-case", choices=("01-boundary", "05-clean-boundary"),
        help="run only the named case of a bounded replacement smoke",
    )
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true", help="preserve started slots from the named cohort run")
    parser.add_argument("--plan-only", action="store_true", help="validate and list the resume slots without dispatch")
    parser.add_argument("--execution-root", type=Path, default=ROOT, help="checkout that supplies the original resume inputs")
    parser.add_argument("--execution-commit", help="full Git commit of a separate frozen execution checkout")
    parser.add_argument(
        "--smoke-record",
        type=Path,
        help="collected smoke artifact that must pass before --phase cohort dispatches",
    )
    args = parser.parse_args()
    if args.smoke_case and args.phase != "smoke":
        parser.error("--smoke-case requires --phase smoke")
    if args.arm == "vercel-glm-flash-deterministic" and args.smoke_case != "01-boundary":
        parser.error("deterministic GLM Flash is a single 01-boundary diagnostic, not a cohort arm")
    if args.resume and args.phase != "cohort":
        parser.error("--resume applies to cohorts only")
    if args.plan_only and not args.resume:
        parser.error("--plan-only requires --resume")
    if not (args.resume or args.smoke_case) and (args.execution_root != ROOT or args.execution_commit):
        parser.error("frozen checkout options require a resume or single-case smoke")
    execution_root = args.execution_root.resolve()
    if execution_root != ROOT and not args.execution_commit:
        parser.error("an external execution checkout requires --execution-commit")
    if args.execution_commit:
        try:
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=execution_root, text=True).strip()
            clean = subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=execution_root).returncode == 0
        except (OSError, subprocess.CalledProcessError) as exc:
            parser.error(str(exc))
        if head != args.execution_commit or not clean:
            parser.error("execution checkout does not match the pinned clean commit")
    experiment = {
        "glm": "omp-reviewer-glm-5.3-go.yaml",
        "deepseek": "omp-reviewer-deepseek-v4-pro-go.yaml",
        "vercel-deepseek-pro": "omp-reviewer-deepseek-v4-pro-vercel.yaml",
        "vercel-luna": "omp-reviewer-luna-vercel.yaml",
        "vercel-kimi": "omp-reviewer-kimi-vercel.yaml",
        "vercel-glm": "omp-reviewer-glm-5.3-vercel.yaml",
        "vercel-glm-flash": "omp-reviewer-glm-5.3-flash-vercel.yaml",
        "vercel-glm-flash-deterministic": "omp-reviewer-glm-5-3-flash-deterministic-vercel.yaml",
        "vercel-qwen": "omp-reviewer-qwen4-max-vercel.yaml",
        "vercel-mimo": "omp-reviewer-mimo-v2.6-pro-vercel.yaml",
        "vercel-mistral": "omp-reviewer-mistral-large-4-vercel.yaml",
        "vercel-hy4-flash": "omp-reviewer-hy4-flash-vercel.yaml",
        "vercel-minimax-m4": "omp-reviewer-minimax-m4-vercel.yaml",
        "vercel-inkling": "omp-reviewer-inkling-2-small-vercel.yaml",
    }[args.arm]
    if args.phase == "cohort" or execution_root != ROOT:
        try:
            active = load_reviewer_config(execution_root / "evals" / "experiments" / experiment)
            if execution_root != ROOT:
                current = load_reviewer_config(ROOT / "evals" / "experiments" / experiment)
                if (active.experiment_sha256, active.overlay_sha256) != (current.experiment_sha256, current.overlay_sha256):
                    parser.error("frozen reviewer route or experiment differs from the current arm")
        except (OSError, ValueError) as exc:
            parser.error(f"cannot load reviewer arm {args.arm}: {exc}")
    if args.phase == "cohort":
        if args.smoke_record is None:
            parser.error(
                "--phase cohort requires --smoke-record; run the smoke phase and collect it first"
            )
        try:
            smoke = json.loads(args.smoke_record.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parser.error(f"cannot read --smoke-record {args.smoke_record}: {exc}")
        if not isinstance(smoke, dict):
            parser.error(f"--smoke-record {args.smoke_record} must contain a JSON object")
        reasons = validate_smoke_record(smoke, args.arm, active)
        if reasons:
            print(
                f"error: smoke record {args.smoke_record} cannot open the cohort:",
                file=sys.stderr,
            )
            for reason in reasons:
                print(f"  {reason}", file=sys.stderr)
            print(
                "collect a passing smoke with scripts/evals-reviewer-quality.py; "
                "do not dispatch the cohort",
                file=sys.stderr,
            )
            return 2
    run_dir = args.run_dir.resolve()
    cases = {
        f"reviewer-quality-{case}": execution_root / "evals" / "tasks-judged" / "reviewer-quality" / f"{case}.yaml"
        for case in CASE_FILES
    }
    if not all(path.is_file() for path in cases.values()):
        parser.error("materialize all eight tasks with evals-judge preflight first")
    if args.resume:
        marker = run_dir.with_name(run_dir.name + ".direct-reviewer.json")
        try:
            protocol = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parser.error(f"cannot verify the source direct-reviewer protocol: {exc}")
        if protocol != {"version": 1, "protocol": "direct-reviewer"}:
            parser.error("source run does not use the direct-reviewer protocol")
        try:
            plan = plan_resume(run_dir, active.experiment["experiment_id"], cases)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"{len(plan.terminal)} terminal, {len(plan.interrupted)} interrupted, {len(plan.remaining)} untouched")
        if args.plan_only:
            for label, slots in (("terminal", plan.terminal), ("interrupted", plan.interrupted), ("untouched", plan.remaining)):
                for slot in slots:
                    print(f"{label:11} {slot.as_posix()}")
            return 0
        run_dir = plan.target
    else:
        plan = None
    if args.phase == "smoke":
        cases = {case: path for case, path in cases.items() if case.endswith(("01-boundary", "05-clean-boundary"))}
        if args.smoke_case:
            case = f"reviewer-quality-{args.smoke_case}"
            cases = {case: cases[case]}
    elif args.phase == "delta":
        cases = {case: path for case, path in cases.items() if case.endswith(("07-delta-fixed", "08-delta-incomplete"))}
    command = [
        "uv", "tool", "run", "--isolated", "--python", "3.13",
        "--from", "coder-eval==0.11.6",
        "--with", "typer==0.24.1",
        "--with-editable", str(execution_root / "evals/coder-eval-omp"),
        "--with-editable", str(execution_root / "evals/coder-eval-codex"),
    ]
    command.extend(("python", str(ROOT / "scripts/evals_reviewer_resume.py"), str(run_dir)))
    command.extend((
        "run", "--include-skipped", "--max-parallel", "1", "--stream", "full",
        "--repeats", "1" if args.phase == "smoke" else "5",
        "--run-dir", str(run_dir), "-e", f"experiments/{experiment}",
        *(("--resume",) if plan is not None else ()),
        *(str(path.relative_to(execution_root / "evals")) for path in cases.values()),
    ))
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    with (run_dir.parent / ".reviewer-campaign.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("another reviewer arm is running in this campaign")
        if (run_dir.parent / "provider-stop.json").exists():
            parser.error("campaign provider-stop record exists; do not dispatch")
        if run_dir.exists() or run_dir.is_symlink():
            parser.error("run directory already exists; attempts are never silently retried")
        if plan is not None:
            try:
                stage_resume(plan_resume(plan.source, active.experiment["experiment_id"], cases), cases)
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
        return dispatch(command, execution_root, run_dir, args.arm, args.phase)


if __name__ == "__main__":
    raise SystemExit(main())
