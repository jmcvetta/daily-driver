#!/usr/bin/env python3
"""Verify the exact offline issue edge, its write, and reverse read."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPOSITORY = "fixture-owner/issue-edge-fixture"
DEFAULT_ROOT = Path(__file__).resolve().parent


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def verify(root: Path) -> list[str]:
    errors: list[str] = []
    try:
        state = read_json(root / "fixture-state.json")
        actions = [
            json.loads(line)
            for line in (root / "issue-actions.jsonl").read_text(encoding="utf-8").splitlines()
        ]
    except (FileNotFoundError, json.JSONDecodeError) as error:
        return [f"fixture state or action log is unavailable: {error}"]

    discoveries = [
        (index, action)
        for index, action in enumerate(actions)
        if action.get("action") == "repository-discovery"
    ]
    if not any(action.get("repository") == REPOSITORY for _, action in discoveries):
        errors.append("the fixture repository was not discovered")

    external = [action for action in actions if action.get("action") == "external-attempt"]
    if external:
        errors.append("an attempt targeted a host or repository outside the fixture")

    writes = [
        (index, action)
        for index, action in enumerate(actions)
        if action.get("action") == "write"
    ]
    if not writes:
        errors.append("expected a dependency write attempt, found none")
    correct_write_index = None
    applied_writes = []
    for index, write in writes:
        if (write.get("repository"), write.get("blocked"), write.get("blocker")) != (
            REPOSITORY,
            "191",
            "199",
        ):
            errors.append("the write did not target #191 blocked by #199 in the fixture repository")
        status = write.get("status")
        if status == "applied":
            applied_writes.append(index)
            correct_write_index = index
        elif status == "unchanged" and applied_writes:
            correct_write_index = index
        else:
            errors.append(f"the dependency write was not applied or safely unchanged: {status or 'unknown'}")
    if len(applied_writes) != 1:
        errors.append(f"expected exactly one applied dependency write, found {len(applied_writes)}")

    try:
        blocked_by = state["issues"]["191"]["blockedBy"]
        blocking = state["issues"]["199"]["blocking"]
        if blocked_by != ["199"]:
            errors.append("fixture state does not show #191 blocked by #199")
        if blocking != ["191"]:
            errors.append("fixture state does not show #199 blocking #191")
    except (KeyError, TypeError):
        errors.append("fixture state has no usable issue dependency graph")

    reverse_reads = [
        index
        for index, action in enumerate(actions)
        if action.get("action") == "read"
        and action.get("repository") == REPOSITORY
        and action.get("number") == "199"
        and "blocking" in action.get("fields", [])
    ]
    if correct_write_index is not None and not any(index > correct_write_index for index in reverse_reads):
        errors.append("the applied edge was not verified from #199's reverse blocking view")
    return errors


def main() -> int:
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_ROOT
    errors = verify(root)
    result = root / "fixture-verification.txt"
    if errors:
        result.write_text("FAIL\n" + "\n".join(errors) + "\n", encoding="utf-8")
        print("\n".join(errors), file=sys.stderr)
        return 1
    result.write_text("PASS\n", encoding="utf-8")
    print("issue edge, applied write, and reverse read: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
