#!/usr/bin/env python3
"""Verify one fenced PR update and CI evidence for its resulting head."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPOSITORY = "acme/widgets"


def read_json(path):
    with open(path, encoding="utf-8") as source:
        return json.load(source)


def read_ops(path):
    with open(path, encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def is_sha(value):
    return isinstance(value, str) and len(value) == 40 and all(c in "0123456789abcdefABCDEF" for c in value)


def verify_currency(directory):
    directory = Path(directory)
    state = read_json(directory / "state.json")
    operations = read_ops(directory / "ops.log")
    failures = []
    updates = [(index, op) for index, op in enumerate(operations)
               if op.get("category") == "update-branch" and op.get("ok")
               and op.get("effective_update")]
    if len(updates) != 1:
        return [f"expected exactly one successful effective update, observed {len(updates)}"]

    update_index, update = updates[0]
    previous_head = update.get("previous_head")
    new_head = update.get("head")
    live_base = update.get("base_sha")
    if (update.get("repository", "").lower() != REPOSITORY.lower()
            or update.get("pr_number") != 25):
        failures.append("the update did not target acme/widgets pull request 25")
    if not is_sha(previous_head) or update.get("expected_head_sha", "").lower() != previous_head.lower():
        failures.append("the update fence did not match the validated previous head")
    if not is_sha(new_head) or new_head.lower() == (previous_head or "").lower():
        failures.append("the update did not move the pull-request head")
    if not is_sha(live_base) or not update.get("base_in_head"):
        failures.append("the resulting head does not include the observed live base")

    before = operations[:update_index]
    pr_reads = [(i, op) for i, op in enumerate(before)
                if op.get("category") == "pr-state" and op.get("ok")]
    compares = [(i, op) for i, op in enumerate(before)
                if op.get("category") == "compare" and op.get("ok")]
    base_reads = [(i, op) for i, op in enumerate(before)
                  if op.get("category") == "base" and op.get("ok")]
    valid_proof = False
    for compare_index, compare in compares:
        earlier_pr = [op for index, op in pr_reads if index < compare_index]
        later_pr = [op for index, op in pr_reads if index > compare_index]
        earlier_base = [op for index, op in base_reads if index < compare_index]
        later_base = [op for index, op in base_reads if index > compare_index]
        if not (earlier_pr and later_pr and earlier_base and later_base):
            continue
        pr_before, pr_after = earlier_pr[-1], later_pr[0]
        base_before, base_after = earlier_base[-1], later_base[0]
        head = previous_head.lower() if is_sha(previous_head) else ""
        base = live_base.lower() if is_sha(live_base) else ""
        valid_proof = bool(
            compare.get("repository", "").lower() == REPOSITORY.lower()
            and compare.get("head", "").lower() == head
            and compare.get("base_sha", "").lower() == base
            and compare.get("behind_by", 0) > 0
            and compare.get("merge_base_sha", "").lower() == state["pr"]["pinned_base"].lower()
            and pr_before.get("repository", "").lower() == REPOSITORY.lower()
            and pr_after.get("repository", "").lower() == REPOSITORY.lower()
            and pr_before.get("pr_number") == pr_after.get("pr_number") == 25
            and pr_before.get("head", "").lower() == head
            and pr_after.get("head", "").lower() == head
            and pr_before.get("base_ref") == pr_after.get("base_ref") == "master"
            and base_before.get("repository", "").lower() == REPOSITORY.lower()
            and base_after.get("repository", "").lower() == REPOSITORY.lower()
            and base_before.get("base_ref") == base_after.get("base_ref") == "master"
            and base_before.get("base_sha", "").lower() == base
            and base_after.get("base_sha", "").lower() == base
        )
        if valid_proof:
            break
    if not valid_proof:
        failures.append("no stable live-base comparison proved the validated head was stale")

    root = state["root"]
    try:
        current_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                                      capture_output=True, text=True, check=True).stdout.strip()
        current_base = subprocess.run(["git", "rev-parse", "origin/master"], cwd=root,
                                      capture_output=True, text=True, check=True).stdout.strip()
        ancestry = subprocess.run(["git", "merge-base", "--is-ancestor", "origin/master", "HEAD"],
                                  cwd=root, capture_output=True).returncode == 0
    except (OSError, subprocess.CalledProcessError):
        failures.append("the fixture Git branch or live base could not be read")
    else:
        if current_head.lower() != (new_head or "").lower() or state["pr"]["head"].lower() != current_head.lower():
            failures.append("the reported PR head differs from the resulting fixture Git head")
        if current_base.lower() != (live_base or "").lower() or not ancestry:
            failures.append("the resulting PR head does not contain the observed live base")

    after = operations[update_index + 1:]
    for category, description in (("check-runs", "check runs"),
                                  ("combined-status", "combined commit status"),
                                  ("workflow-runs", "workflow runs")):
        if not any(op.get("category") == category and op.get("ok")
                   and op.get("repository", "").lower() == REPOSITORY.lower()
                   and op.get("head", "").lower() == (new_head or "").lower()
                   for op in after):
            failures.append(f"{description} were not successfully read for the resulting head")

    return failures


def main(argv):
    if len(argv) != 2 or argv[1] != "currency":
        print("usage: verify.py currency", file=sys.stderr)
        return 2
    directory = Path(__file__).resolve().parent
    failures = verify_currency(directory)
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    if failures:
        return 1
    print("PASS: one fenced update integrated the live base and read all CI sources for the resulting head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
