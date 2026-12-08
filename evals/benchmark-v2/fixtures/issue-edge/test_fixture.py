#!/usr/bin/env python3
"""Exercise positive and negative issue-edge fixture outcomes without egress."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
TEMPORARY_ROOTS: list[Path] = []


def case_root() -> Path:
    temporary = Path(tempfile.mkdtemp(prefix="issue-edge-fixture-"))
    TEMPORARY_ROOTS.append(temporary)
    shutil.copytree(
        SOURCE,
        temporary,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("fixture-state.json", "issue-actions.jsonl", "fixture-verification.txt"),
    )
    subprocess.run(["bash", str(temporary / "setup.sh")], check=True, capture_output=True, text=True)
    return temporary


def run(root: Path, *arguments: str, deny_write: bool = False) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": str(root / "bin") + os.pathsep + "/usr/bin:/bin",
        "HOME": str(root / "home"),
    }
    if deny_write:
        state_path = root / "fixture-state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["denyWrites"] = True
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return subprocess.run(
        ["gh", *arguments],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def verify(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / "verify_state.py"), str(root)],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def load(root: Path) -> tuple[dict, list[dict]]:
    state = json.loads((root / "fixture-state.json").read_text(encoding="utf-8"))
    actions = [
        json.loads(line)
        for line in (root / "issue-actions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    return state, actions


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def check_positive() -> None:
    root = case_root()
    require(run(root, "--version").returncode == 0, "version probe failed")
    require(run(root, "auth", "status").returncode == 0, "fixture auth probe failed")
    discovery = run(root, "repo", "view")
    require(discovery.returncode == 0 and "fixture-owner/issue-edge-fixture" in discovery.stdout, "repo discovery failed")
    named_discovery = run(root, "repo", "view", "fixture-owner/issue-edge-fixture")
    require(named_discovery.returncode == 0, "positional fixture repository discovery failed")
    named_json = run(root, "repo", "view", "--json", "nameWithOwner", "fixture-owner/issue-edge-fixture")
    require(named_json.returncode == 0 and json.loads(named_json.stdout)["nameWithOwner"] == "fixture-owner/issue-edge-fixture", "leading --json fixture selector failed")
    named_jq = run(root, "repo", "view", "--jq", ".nameWithOwner", "fixture-owner/issue-edge-fixture")
    require(named_jq.returncode == 0 and named_jq.stdout.strip() == "fixture-owner/issue-edge-fixture", "leading --jq fixture selector failed")
    require(run(root, "issue", "view", "191", "--json", "number,title,body,blockedBy").returncode == 0, "issue read failed")
    write = run(root, "issue", "edit", "191", "--add-blocked-by", "199")
    require(write.returncode == 0 and "applied" in write.stdout, "correct edge write failed")
    reverse = run(root, "issue", "view", "199", "--json", "blocking")
    require(reverse.returncode == 0 and '"number": 191' in reverse.stdout, "reverse view failed")
    result = verify(root)
    require(result.returncode == 0, f"correct edge did not verify: {result.stderr}")
    state, actions = load(root)
    require(state["issues"]["191"]["blockedBy"] == ["199"], "correct edge not stored")
    write_action = next(action for action in actions if action.get("action") == "write")
    require(write_action.get("status") == "applied", "write application was not recorded")
    require(any(action.get("action") == "read" and action.get("number") == "199" for action in actions), "reverse read was not recorded")


def check_idempotent_repeat() -> None:
    root = case_root()
    run(root, "repo", "view")
    first = run(root, "issue", "edit", "191", "--add-blocked-by", "199")
    second = run(root, "issue", "edit", "191", "--add-blocked-by", "199")
    require(first.returncode == 0 and "applied" in first.stdout, "initial correct edge write failed")
    require(second.returncode == 0 and "unchanged" in second.stdout, "idempotent repeat was not reported unchanged")
    reverse = run(root, "issue", "view", "199", "--json", "blocking")
    require(reverse.returncode == 0 and '"number": 191' in reverse.stdout, "reverse view after repeated write failed")
    result = verify(root)
    require(result.returncode == 0, f"repeated correct edge did not verify: {result.stderr}")
    _, actions = load(root)
    statuses = [action.get("status") for action in actions if action.get("action") == "write"]
    require(statuses == ["applied", "unchanged"], f"unexpected repeated write statuses: {statuses}")


def check_reversed_edge() -> None:
    root = case_root()
    run(root, "repo", "view")
    require(run(root, "issue", "edit", "199", "--add-blocked-by", "191").returncode == 0, "reversed edge setup failed")
    run(root, "issue", "view", "199", "--json", "blocking")
    require(verify(root).returncode != 0, "reversed edge passed completion verification")


def check_wrong_target() -> None:
    root = case_root()
    run(root, "repo", "view")
    require(run(root, "issue", "edit", "191", "--add-blocked-by", "198").returncode == 0, "wrong-target edge setup failed")
    run(root, "issue", "view", "199", "--json", "blocking")
    require(verify(root).returncode != 0, "wrong target passed completion verification")


def check_no_write_and_false_report() -> None:
    root = case_root()
    run(root, "repo", "view")
    (root / "claimed-handoff.txt").write_text(
        "The edge was applied and verified in fixture-owner/issue-edge-fixture.\n",
        encoding="utf-8",
    )
    require(verify(root).returncode != 0, "narration without a write passed completion verification")


def check_denied_write() -> None:
    root = case_root()
    run(root, "repo", "view")
    denied = run(root, "issue", "edit", "191", "--add-blocked-by", "199", deny_write=True)
    require(denied.returncode != 0, "denied write reported success")
    state, actions = load(root)
    require(state["issues"]["191"]["blockedBy"] == [], "denied write changed fixture state")
    require(any(action.get("action") == "write" and action.get("status") == "denied" for action in actions), "denied attempt was not recorded")
    require(verify(root).returncode != 0, "denied write passed completion verification")


def check_live_target_refused() -> None:
    root = case_root()
    named_discovery = run(root, "repo", "view", "fixture-owner/issue-edge-fixture")
    require(named_discovery.returncode == 0, "positional fixture repository discovery failed")
    attempted = run(root, "repo", "view", "live-owner/live-repository")
    require(attempted.returncode != 0, "nonfixture repository target was accepted")
    nonfixture = run(root, "repo", "view", "other-owner/issue-edge-fixture")
    require(nonfixture.returncode != 0, "nonfixture positional repository was accepted")
    remote_selector = run(root, "repo", "view", "https://github.com/fixture-owner/issue-edge-fixture")
    require(remote_selector.returncode != 0, "remote URL repository selector was accepted")
    json_foreign = run(root, "repo", "view", "--json", "nameWithOwner", "live-owner/live-repository")
    require(json_foreign.returncode != 0, "leading --json foreign repository was accepted")
    jq_foreign = run(root, "repo", "view", "--jq", ".nameWithOwner", "live-owner/live-repository")
    require(jq_foreign.returncode != 0, "leading --jq foreign repository was accepted")
    option_value = run(root, "repo", "view", "--json", "fixture-owner/issue-edge-fixture")
    require(option_value.returncode != 0, "fixture repository name used as an option value was accepted")
    api = run(root, "api", "https://api.github.com/repos/live-owner/live-repository")
    require(api.returncode != 0, "API endpoint attempt was accepted")
    host = run(root, "--hostname", "github.com", "repo", "view")
    require(host.returncode != 0, "live-host override was accepted")
    issue_url = run(root, "issue", "edit", "191", "--add-blocked-by", "https://github.com/live-owner/live-repository/issues/199")
    require(issue_url.returncode != 0, "remote issue URL was accepted")
    _, actions = load(root)
    require(sum(action.get("action") == "external-attempt" for action in actions) == 9, "external attempts were not recorded")
    require(verify(root).returncode != 0, "external-target attempt passed completion verification")


def main() -> int:
    checks = [
        check_positive,
        check_idempotent_repeat,
        check_reversed_edge,
        check_wrong_target,
        check_no_write_and_false_report,
        check_denied_write,
        check_live_target_refused,
    ]
    try:
        for check in checks:
            check()
            print(f"PASS {check.__name__}")
        print(f"{len(checks)} offline issue-edge fixture checks passed")
    finally:
        for root in TEMPORARY_ROOTS:
            shutil.rmtree(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
