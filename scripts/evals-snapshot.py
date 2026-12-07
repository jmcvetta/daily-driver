#!/usr/bin/env python3
"""Validate the pinned input hashes in the issue 695 cohort manifest."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "evals/experiments/cohort-695.yaml"
FIXTURE_ROOTS = (
    ROOT / "evals/fixtures/undertake-readiness/shared",
    ROOT / "evals/fixtures/task-worktree/shared",
)
JUDGE_INPUTS = (
    "evals/judges/omp-gpt-6.1-sol.yaml",
    "evals/judges/calibration/observed/omp-gpt-6.1-sol.json",
)


def input_paths(manifest: dict[str, Any]) -> dict[str, list[Path]]:
    routes = manifest["routes"]
    experiments = [
        ROOT / route[key]
        for route in routes
        for key in ("experiment", "smoke_experiment")
    ]
    tasks = [ROOT / "evals/tasks" / f"{case}.yaml" for case in manifest["cases"]]
    fixtures = sorted(
        path
        for directory in FIXTURE_ROOTS
        for path in directory.rglob("*")
        if path.is_file()
    )
    return {
        "experiments": experiments,
        "tasks_and_rubrics": tasks,
        "fixtures": fixtures,
        "judge_and_calibration": [ROOT / path for path in JUDGE_INPUTS],
        "price_cards": [ROOT / "evals/coder-eval-omp/prices.json", ROOT / "evals/prices.yaml"],
    }


def digest(paths: list[Path]) -> str:
    records = bytearray()
    for path in sorted(paths):
        if not path.is_file():
            raise ValueError(f"missing pinned input: {path.relative_to(ROOT)}")
        name = path.relative_to(ROOT).as_posix().encode("utf-8")
        records.extend(hashlib.sha256(path.read_bytes()).hexdigest().encode("ascii"))
        records.extend(b"  ")
        records.extend(name)
        records.append(0)
    return hashlib.sha256(records).hexdigest()


def main() -> int:
    document = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    expected = document["baseline"]["input_sha256"]
    errors = []
    for name, paths in input_paths(document).items():
        actual = digest(paths)
        pinned = expected.get(name)
        if actual != pinned:
            errors.append(f"{name}: expected {pinned}, got {actual}")
    if errors:
        print("evals-snapshot: frozen input hash mismatch", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        return 1
    print("evals-snapshot: all frozen input hashes match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
