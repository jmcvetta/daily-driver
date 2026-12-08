"""Stage interrupted reviewer runs without letting the evaluator replay started slots."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys

PUSHBACK = re.compile(
    r"\brate[ _-]?limit(?:ed| exceeded| reached)?\b|quota (?:exceeded|exhausted|reached)|"
    r"usage limit (?:exceeded|reached)|too many requests|(?:HTTP|status)[ :=]+429|"
    r"agent_(?:rate_limit|billing_error)|"
    r"insufficient[_ ]funds|positive credit balance|(?:HTTP|status)[ :=]+402",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ResumePlan:
    """Keep terminal and interrupted evidence separate from untouched slots."""

    source: Path
    terminal: tuple[Path, ...]
    interrupted: tuple[Path, ...]
    remaining: tuple[Path, ...]

    @property
    def target(self) -> Path:
        """Give each source one successor so it cannot be resumed twice."""
        return self.source.with_name(self.source.name + "-resume")


def _json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return data


def plan_resume(source: Path, experiment: str, cases: dict[str, Path]) -> ResumePlan:
    """Refuse mixed or ambiguous evidence before choosing any untouched slot."""
    if not source.is_dir() or (source / "provider-stop.json").exists():
        raise ValueError("resume requires an interrupted run without a provider-stop record")
    stamp = _json(source / "resume_fingerprint.json")
    if stamp.get("run_dir") != str(source) and not (source / "reviewer-resume-plan.json").is_file():
        raise ValueError("source run path differs from its evaluator fingerprint")
    expected = {"experiment_id": experiment, "repeats": 5, "max_parallel": 1, "include_skipped": True,
                "backend": "direct", "overrides": {}}
    if any(stamp.get(key) != value for key, value in expected.items()):
        raise ValueError("source run does not match the five-repeat reviewer configuration")
    plan = ResumePlan(source, (), (), ())
    if plan.target.exists() or plan.target.is_symlink():
        raise ValueError(f"resume successor already exists: {plan.target}; inspect it instead of reusing the source")
    variant = source / "reviewer"
    if variant.is_symlink() or not variant.is_dir():
        raise ValueError("source run is missing the reviewer variant directory")
    unexpected = {path.name for path in variant.iterdir()} - cases.keys()
    if unexpected:
        raise ValueError(f"unexpected cases in source run: {', '.join(sorted(unexpected))}")
    terminal, interrupted, remaining = [], [], []
    for case, task_file in sorted(cases.items()):
        case_dir = variant / case
        if case_dir.is_symlink() or (case_dir.exists() and not case_dir.is_dir()):
            raise ValueError(f"invalid case directory: {case_dir}")
        labels = {f"{index:02d}" for index in range(5)}
        if case_dir.exists() and {path.name for path in case_dir.iterdir()} - labels:
            raise ValueError(f"unexpected slot in {case_dir}")
        task_text = task_file.read_text(encoding="utf-8")
        for label in sorted(labels):
            slot = case_dir / label
            relative = slot.relative_to(source)
            if slot.is_symlink() or (slot.exists() and not slot.is_dir()):
                raise ValueError(f"invalid slot directory: {relative}")
            if not slot.exists():
                remaining.append(relative)
                continue
            report = slot / "task.json"
            log = slot / "task.log"
            if report.is_symlink() or log.is_symlink():
                raise ValueError(f"linked slot evidence: {relative}")
            if log.is_file() and PUSHBACK.search(log.read_text(encoding="utf-8", errors="replace")):
                raise ValueError(f"possible provider pushback in {relative}; inspect before dispatch")
            if not report.exists():
                interrupted.append(relative)
                continue
            record = _json(report)
            if (record.get("task_id") != case or record.get("variant_id") != "reviewer"
                    or not record.get("final_status")):
                raise ValueError(f"terminal record identity or status does not match {relative}")
            errors = " ".join(str(record.get(key) or "") for key in ("error_message", "error_details", "error_log_tail"))
            if PUSHBACK.search(errors):
                raise ValueError(f"possible provider pushback in {relative}; inspect before dispatch")
            task_config = record.get("task_config") or {}
            if (record.get("error_details") or {}).get("origin") == "manual interruption reconciliation":
                marker_hash = (record.get("error_details") or {}).get("case_sha256")
                if marker_hash != sha256(task_text.encode("utf-8")).hexdigest():
                    raise ValueError(f"materialized case differs from interruption marker at {relative}")
                interrupted.append(relative)
                continue
            elif task_config.get("source_yaml") != task_text:
                raise ValueError(f"materialized case differs from source evidence at {relative}")
            terminal.append(relative)
    if not terminal and not interrupted:
        raise ValueError("source run has no attempt evidence")
    return ResumePlan(source, tuple(terminal), tuple(interrupted), tuple(remaining))


def stage_resume(plan: ResumePlan, cases: dict[str, Path]) -> None:
    """Prepare a fresh successor and leave every file in the source unchanged."""
    plan.target.mkdir()
    shutil.copyfile(plan.source / "resume_fingerprint.json", plan.target / "resume_fingerprint.json")
    for relative in (*plan.terminal, *plan.interrupted):
        shutil.copytree(plan.source / relative, plan.target / relative, symlinks=True)
    for relative in plan.interrupted:
        if (plan.target / relative / "task.json").exists():
            continue
        # This is a preservation marker, not a model outcome. The collector
        # recognizes its origin and does not score it or dispatch it again.
        record = {
            "task_id": relative.parent.name, "task_description": "Interrupted reviewer attempt",
            "variant_id": "reviewer", "agent_type": "omp", "started_at": datetime.now(timezone.utc).isoformat(),
            "final_status": "ERROR", "iteration_count": 0,
            "error_message": "Interrupted before a terminal result; timestamp is reconciliation time",
            "error_details": {
                "origin": "manual interruption reconciliation",
                "case_sha256": sha256(cases[relative.parent.name].read_text(encoding="utf-8").encode("utf-8")).hexdigest(),
            },
        }
        (plan.target / relative / "task.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    (plan.target / "reviewer-resume-plan.json").write_text(json.dumps({
        "source": plan.source.name,
        "preserved_terminal": [path.as_posix() for path in plan.terminal],
        "preserved_interrupted": [path.as_posix() for path in plan.interrupted],
        "remaining": [path.as_posix() for path in plan.remaining],
    }, indent=2) + "\n", encoding="utf-8")


def run_evaluator(run_dir: Path, *, validate_only: bool) -> None:
    """Check native resume partitioning before the serial evaluator can dispatch."""
    from coder_eval.cli import app
    from coder_eval.errors.categories import ErrorCategory, RETRY_CONFIG, RetryConfig
    from coder_eval.orchestration import batch

    for category in (ErrorCategory.AGENT_RATE_LIMIT, ErrorCategory.AGENT_API_ERROR):
        RETRY_CONFIG[category] = RetryConfig()

    plan_path = run_dir / "reviewer-resume-plan.json"
    resume_checked = False
    if plan_path.is_file():
        plan = _json(plan_path)
        partition = batch.partition_for_resume
        fingerprint_diff = batch.fingerprint_diff

        def checked_fingerprint(prior, current):
            if fingerprint_diff(prior, current).keys() - {"run_dir"}:
                raise ValueError("native evaluator configuration differs from the source run")
            return {}

        batch.fingerprint_diff = checked_fingerprint

        def checked_partition(resolved):
            nonlocal resume_checked
            remaining, results, preserved = partition(resolved)
            expected_preserved = set(plan["preserved_terminal"] + plan["preserved_interrupted"])
            actual_preserved = {task.run_dir.relative_to(run_dir).as_posix() for task in preserved}
            actual_remaining = {task.run_dir.relative_to(run_dir).as_posix() for task in remaining}
            if actual_preserved != expected_preserved or actual_remaining != set(plan["remaining"]):
                raise ValueError("native resume partition differs from the reconciled slot plan")
            if validate_only:
                print(f"Native resume: {len(preserved)} preserved, {len(remaining)} untouched")
                raise SystemExit(0)
            resume_checked = True
            return remaining, results, preserved

        batch.partition_for_resume = checked_partition

    run_batch = batch.run_batch

    async def checked_batch(*args, on_task_complete=None, **kwargs):
        if validate_only or (plan_path.is_file() and not resume_checked):
            raise ValueError("native evaluator did not verify the resume partition")

        def on_complete(task):
            result = task.result
            errors = " ".join(str(value or "") for value in
                              (result.error_message, result.error_details, result.error_log_tail))
            if PUSHBACK.search(errors):
                print("provider rate limit or billing pushback recorded; stopping", flush=True)
                raise SystemExit(3)
            if on_task_complete is not None:
                on_task_complete(task)

        return await run_batch(*args, on_task_complete=on_complete, **kwargs)

    batch.run_batch = checked_batch
    app()


if __name__ == "__main__":
    try:
        run_dir = Path(sys.argv.pop(1))
        validate_only = sys.argv[1] == "--validate-only"
        if validate_only:
            sys.argv.pop(1)
        run_evaluator(run_dir, validate_only=validate_only)
    except (OSError, ValueError) as error:
        raise SystemExit(f"error: {error}") from error
