#!/usr/bin/env python3
"""Validate selected committed v2 batch inputs and resolved subject limits offline."""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("benchmark_v2_runner", ROOT / "scripts/evals-benchmark-v2.py")
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=tuple(runner.snapshot.BATCHES))
    parser.add_argument("--phase", choices=("smoke", "cohort"), default="cohort")
    args = parser.parse_args()
    try:
        if args.phase == "smoke" and args.batch != "core":
            raise ValueError("independent smoke validation requires --batch core")
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                  text=True, check=True).stdout.strip()
        batches = [args.batch] if args.batch else list(runner.snapshot.BATCHES)
        routes = runner.load_yaml(runner.EVALS / "experiments/cohort-695.yaml")["routes"]
        for batch in batches:
            document = runner.snapshot.freeze(revision, batch, args.phase)
            runner.snapshot.verify(document, batch, args.phase)
            source = runner.V2 / ("smoke/tasks" if args.phase == "smoke" else "tasks")
            for route in routes:
                cases, variants = runner.selected_cases(batch, route["id"], args.phase)
                selected, experiment = runner.resolve_route(route["id"])
                upstream = experiment["defaults"]["agent"].get("vercel_gateway_only")
                for variant in variants:
                    plugins = [] if variant == "bare" else [{"type": "local", "path": "/benchmark-v2-treatment"}]
                    flags = runner.command_overrides(selected["model"], plugins, upstream)
                    for case in cases:
                        runner.validate_resolved(source / f"{case}.yaml", ROOT / selected["experiment"], variant, flags)
            print(f"benchmark-v2: validated {batch} {args.phase} from {revision}")
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"benchmark-v2: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
