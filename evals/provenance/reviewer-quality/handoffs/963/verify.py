#!/usr/bin/env python3
"""Verify issue 963's recovery inputs and enumerate untouched slots without inference."""

import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_hashes(root, hashes):
    for relative, expected in hashes.items():
        actual = hashlib.sha256((root / relative).read_bytes()).hexdigest()
        require(actual == expected, f"SHA-256 mismatch: {relative}")


def verify(execution, raw_root):
    receipt = read_json(Path(__file__).with_name("receipt.json"))
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=execution, text=True).strip()
    require(commit == receipt["execution_commit"], "wrong execution revision")
    status = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=execution)
    require(not status, "execution checkout has tracked changes")
    check_hashes(execution, receipt["input_sha256"])
    sys.path.insert(0, str(execution / "scripts"))
    runner = runpy.run_path(str(execution / "scripts/evals-reviewer-run.py"))
    from evals_reviewer_config import load_reviewer_config

    config = load_reviewer_config(execution / receipt["experiment"])
    require(config.overlay_path == execution / receipt["overlay"], "wrong overlay path")
    require(config.selector == receipt["reviewer"] and not config.requires_usd, "wrong reviewer route")
    parent = config.experiment["defaults"]["agent"]["model"]
    roles = config.overlay["modelRoles"]
    require(parent == receipt["parent_and_helpers"] and all(
        value == parent for role, value in roles.items() if role != "review"
    ), "wrong parent/helper route")
    require(all(config.overlay["retry"].get(key) is False for key in (
        "enabled", "modelFallback", "usageAwareFallback", "waitForUsageReset"
    )), "retry or fallback is not disabled")

    smoke = receipt["smoke"]
    attempts = smoke["attempts"]
    require([(row["case_id"], row["reviewer_verdict"]) for row in attempts] == list(runner["SMOKE_OUTCOMES"])
            and all(row["repeat"] == 0 and row["status"] == "completed" and row["score"] == 1
                    and row["reviewer_telemetry_status"] == "verified" for row in attempts), "invalid smoke receipt")
    require(smoke["gate_passed"] is True and smoke["reviewer_token_usage_verified"] is True,
            "smoke receipt does not attest to a passing gate")
    require(attempts[0]["true_positives"] == 1 and attempts[1]["false_alarms"] == 0, "wrong smoke outcomes")

    cohort = receipt["cohort"]
    require(cohort["variant"] == "reviewer" and cohort["repeats"] == 5 and cohort["max_parallel"] == 1,
            "wrong cohort execution bounds")
    repeats = set(range(cohort["repeats"]))
    require(cohort["accepted_run"] != cohort["historical_failure_run"], "run identities are not distinct")
    for field in ("accepted", "historical_failures"):
        rows = cohort[field]
        require(len(rows) == len(repeats) and {row["repeat"] for row in rows} == repeats,
                f"missing or duplicated repeat in {field}")
    outcome = cohort["accepted_outcome"]
    require(outcome["classification"] == "TP:still-open" and outcome["reviewer_telemetry_status"] == "verified"
            and outcome["reviewer_delivery_observed"] is True and outcome["judge_criterion_errors"] == 0
            and all(row["score"] == 1 for row in cohort["accepted"]), "invalid accepted case receipt")
    require(all(row["error"] == "ECONNRESET" and row["reviewer_dispatch_observed"] is (row["repeat"] == 0)
                for row in cohort["historical_failures"]), "invalid historical error receipt")
    accepted_case = cohort["accepted_case"]
    cases = [f"reviewer-quality-{suffix}" for suffix in runner["CASE_FILES"]]
    require(accepted_case == "reviewer-quality-08-delta-incomplete" and len(set(cases)) == 8
            and accepted_case in cases, "wrong frozen cohort cases")
    remaining = [case for case in cases if case != accepted_case]

    raw_verified = False
    if raw_root is not None:
        require(not (raw_root / "provider-stop.json").exists(), "campaign provider-stop marker present")
        check_hashes(raw_root, receipt["original_artifacts"]["sha256"])
        gate = read_json(raw_root / "paired-smoke-gate.json")
        reasons = runner["validate_smoke_record"](gate, receipt["runner_arm"], config)
        require(not reasons and gate["gate"]["valid"] is True and gate["execution_commit"] == commit
                and gate["judge_freeze_sha"] == receipt["judge"]["freeze_sha"], f"invalid original smoke gate: {reasons}")
        accepted = read_json(raw_root / f"{cohort['accepted_run']}-evidence.json")
        require(accepted["gate"]["valid"] and accepted["coverage"]["completed"] == 5
                and len(accepted["attempts"]) == 5 and {
                    (row["case_id"], row["repeat"]) for row in accepted["attempts"]
                } == {(accepted_case, repeat) for repeat in repeats}, "invalid original accepted evidence")
        failed = read_json(raw_root / cohort["historical_failure_run"] / "run.json")
        rows = failed["task_results"]
        require(len(rows) == 5 and {(row["task_id"], row["replicate_index"]) for row in rows}
                == {(accepted_case, repeat) for repeat in repeats} and all(
                    row["status"] == "ERROR" and "ECONNRESET" in row["error_message"] for row in rows
                ), "invalid original failure evidence")
        raw_verified = True

    return {
        "execution_commit": commit,
        "reviewer": config.selector,
        "smoke_gate": "original verified" if raw_verified else "pass attested; original unavailable to verifier",
        "original_artifacts_verified": raw_verified,
        "accepted_slots": len(cohort["accepted"]),
        "separate_historical_failures": len(cohort["historical_failures"]),
        "remaining_slots": [f"reviewer/{case}/{repeat:02d}" for case in remaining for repeat in sorted(repeats)],
        "evaluator_case_paths": [f"tasks-judged/reviewer-quality/{case.removeprefix('reviewer-quality-')}.yaml"
                                 for case in remaining],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execution", type=Path, required=True, help="clean checkout at the pinned execution revision")
    parser.add_argument("--raw-root", type=Path, help="optional original campaign directory, if accessible")
    args = parser.parse_args()
    try:
        result = verify(args.execution.resolve(), args.raw_root.resolve() if args.raw_root else None)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"handoff verification failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
