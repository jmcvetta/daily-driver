#!/usr/bin/env python3
"""Freeze and verify v2 benchmark inputs without including other batches."""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
V2 = Path("evals/benchmark-v2")
BATCHES = {
    "core": (
        "issue/01-open-a-task-issue", "issue-labels/02-what-label-does-this-get",
        "epic/02-too-big-for-one-pr", "pr-title/01-fix-the-title",
        "pr-body/01-rewrite-the-description", "review-cycle/06-neg-what-did-the-reviewer-say",
        "embark/01-slash-embark", "task-worktree/01-isolate-new-task-omp",
        "session-title/04-starting-an-issue",
    ),
    "pr-currency": ("pr/08-omp-draft-currency",),
    "issue-edge": ("issue-deps/02-write-the-edge-without-asking",),
    "readiness": ("undertake/10-ready-is-marked-not-asked",),
}
PINNED = {
    "evals/experiments/cohort-695.yaml": "ca3c073f1039c15ab2dc27670f070b6a1c9cc66b8e8c8fe4300d4d0eac0e0b82",
    "evals/experiments/omp-gpt-6-luna.yaml": "b8ef8d950638dcc9642e7a2e1c26fa0f9741c94a840bea91c66365984eb9528c",
    "evals/experiments/omp-gpt-6.1-sol-ablation.yaml": "2946babe4e06f4df1741bb4af1f81b0e17a941b65df288c37a761ab8d4093e30",
    "evals/experiments/omp-gpt-6.1-terra.yaml": "f2fdb0b95675b74825d4997320c72043d0ea107a92a512fa17d3dc28dc61bd9b",
    "evals/experiments/omp-glm-5.3-flash.yaml": "3500617c3929eb9643f8923600ee07546732887def5698eca289ab8323d5b382",
    "evals/experiments/omp-deepseek-v4.1-flash.yaml": "198835819182b7d343f2779d3ef6d3f4142b422f1ffddcab73f5ec3994092d01",
    "evals/experiments/omp-minimax-m4.yaml": "5653de98bf5f9e9057846a84bcdc341845cb4779d6ea352cc64a0a078694ca1d",
    "evals/experiments/omp-hy4-flash.yaml": "f13e048021f048039d80b07d1d9d23b2a124c92c1af48ca14fd757ddc31bcab2",
    "evals/experiments/omp-inkling-2-small.yaml": "8daa79608ee4311fb576eba9bc77c9c14007542b2426a45845f687613623d9ef",
    "evals/experiments/omp-kimi-k3.1-pro-code.yaml": "dbe7c503ce13071dd84863d8e6fe9093c2ebe8ee82de9636aa82ae0e749eb231",
    "evals/judges/omp-gpt-6.1-sol.yaml": "c8416958dbb9264f1d954f07e086b61c65433f19b97e3e9dd86a59fe70a07275",
    "evals/judges/calibration/observed/omp-gpt-6.1-sol.json": "3bf21937e167804ad950cb4d53d20a71dd830daac5c2da84d19cf945e2ebe1ac",
    "evals/benchmark-v2/pricing/recorder.yaml": "a1088854173b0be6cf7e28c2acc3f8a32b1a0bd5a67033a150ac1748c5e8e843",
    "evals/benchmark-v2/pricing/omp.json": "364094d03a0b9d7206d414dea37bd7ab1a09360d9478d33e41d5212f133ca88b",
}
COMMON = (
    "evals/benchmark-v2/batches.yaml",
    *PINNED,
    "evals/coder-eval-omp/pyproject.toml",
    "scripts/evals-judge.py",
    "scripts/evals-record.py",
    "scripts/evals-cohort-run.py",
    "scripts/evals-benchmark-v2.py",
    "scripts/evals-benchmark-v2-validate.py",
    "scripts/evals_benchmark_v2_attempt.py",
    "scripts/evals-benchmark-v2-snapshot.py",
    "Makefile",
)


def git(*args: str) -> bytes:
    result = subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True)
    return result.stdout


def tracked_tree(revision: str, root: Path) -> list[str]:
    data = git("ls-tree", "-rz", "--full-tree", revision, "--", root.as_posix())
    paths = []
    for record in data.split(b"\0"):
        if not record:
            continue
        metadata, name = record.split(b"\t", 1)
        mode, kind, _ = metadata.split(b" ")
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError(f"unsupported input in {root}")
        paths.append(name.decode("utf-8"))
    return sorted(paths)


def source_bytes(revision: str, path: str) -> bytes:
    return git("show", f"{revision}:{path}")


def input_paths(revision: str, batch: str, phase: str) -> list[str]:
    if batch not in BATCHES or phase not in ("smoke", "cohort"):
        raise ValueError("unknown batch or snapshot phase")
    if phase == "smoke":
        if batch != "core":
            raise ValueError("smoke inputs are independent and use batch core")
        tasks = [V2 / "smoke/tasks/task-worktree/01-isolate-new-task-omp.yaml"]
        fixture = V2 / "smoke/fixtures"
    else:
        tasks = [V2 / "tasks" / f"{case}.yaml" for case in BATCHES[batch]]
        fixture = V2 / "fixtures" / batch
    fixtures = tracked_tree(revision, fixture)
    if not fixtures:
        raise ValueError(f"missing required fixture root: {fixture}")
    paths = sorted(set(COMMON) | {path.as_posix() for path in tasks} | set(fixtures))
    adapter = tracked_tree(revision, Path("evals/coder-eval-omp/src"))
    if not adapter:
        raise ValueError("missing Omp adapter source")
    paths = sorted(set(paths) | set(adapter))
    fixture_prefix = fixture.as_posix() + "/"
    fixture_set = set(fixtures)
    for task in tasks:
        definition = yaml.safe_load(source_bytes(revision, task.as_posix()))
        if not isinstance(definition, dict):
            raise ValueError(f"invalid task: {task}")
        for source in (definition.get("sandbox") or {}).get("template_sources", []):
            kind = source.get("type")
            if kind == "starter_files":
                continue
            if kind != "template_dir" or not isinstance(source.get("path"), str):
                raise ValueError(f"unsupported template source in {task}")
            target = posixpath.normpath(posixpath.join(task.parent.as_posix(), source["path"]))
            if target != fixture.as_posix() and not target.startswith(fixture_prefix):
                raise ValueError(f"fixture escapes selected input root: {task}: {target}")
            if not any(path.startswith(target + "/") for path in fixture_set):
                raise ValueError(f"missing required fixture: {target}")
    for path in paths:
        contents = source_bytes(revision, path)
        if path in PINNED and hashlib.sha256(contents).hexdigest() != PINNED[path]:
            raise ValueError(f"fixed protocol input changed: {path}")
    return paths


def digest(entries: list[tuple[str, bytes]]) -> str:
    records = bytearray()
    for path, contents in entries:
        records.extend(hashlib.sha256(contents).hexdigest().encode("ascii"))
        records.extend(b"  " + path.encode("utf-8") + b"\0")
    return hashlib.sha256(records).hexdigest()


def freeze(revision: str, batch: str, phase: str) -> dict:
    resolved = git("rev-parse", "--verify", f"{revision}^{{commit}}").decode().strip()
    if revision != resolved or len(resolved) != 40:
        raise ValueError("source revision must be an explicit full commit SHA")
    paths = input_paths(resolved, batch, phase)
    entries = [(path, source_bytes(resolved, path)) for path in paths]
    return {"version": 1, "source_revision": resolved, "batch": batch,
            "phase": phase, "paths": paths, "sha256": digest(entries)}


def verify(document: dict, batch: str, phase: str) -> None:
    if set(document) != {"version", "source_revision", "batch", "phase", "paths", "sha256"}:
        raise ValueError("unknown or missing snapshot fields")
    if document["version"] != 1 or document["batch"] != batch or document["phase"] != phase:
        raise ValueError("snapshot does not match selected batch and phase")
    expected = freeze(document["source_revision"], batch, phase)
    if document != expected:
        raise ValueError("snapshot does not match its audited source revision")
    entries = []
    for path in expected["paths"]:
        file = ROOT / path
        if file.is_symlink() or not file.is_file():
            raise ValueError(f"missing or non-regular input: {path}")
        entries.append((path, file.read_bytes()))
    if digest(entries) != expected["sha256"]:
        raise ValueError("selected input digest changed")
    fixture = V2 / ("smoke/fixtures" if phase == "smoke" else f"fixtures/{batch}")
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / fixture).rglob("*") if p.is_file() or p.is_symlink()}
    pinned = {p for p in expected["paths"] if p.startswith(f"{fixture.as_posix()}/")}
    if actual != pinned:
        raise ValueError(f"untracked or missing fixture inputs under {fixture}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify"))
    parser.add_argument("--batch", required=True, choices=tuple(BATCHES))
    parser.add_argument("--phase", choices=("smoke", "cohort"), default="cohort")
    parser.add_argument("--source-revision")
    parser.add_argument("--snapshot", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "freeze":
            if not args.source_revision or args.snapshot:
                raise ValueError("freeze requires --source-revision and writes JSON to stdout")
            print(json.dumps(freeze(args.source_revision, args.batch, args.phase), indent=2, sort_keys=True))
        else:
            if args.source_revision or not args.snapshot:
                raise ValueError("verify requires --snapshot")
            document = json.loads(args.snapshot.read_text(encoding="utf-8"))
            verify(document, args.batch, args.phase)
            print("benchmark-v2 snapshot verified")
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"benchmark-v2 snapshot: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
