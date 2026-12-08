#!/usr/bin/env python3
"""Reject unsupported judge configurations in selected eval task files.

`llm_judge` calls Anthropic's API directly and is not supported. The optional
`--require-agent-judges-disabled` guard also checks the exact judge-materialized
task files that an Omp evaluation will pass to coder-eval.

This preflight only inspects task YAML. It never reads credentials or probes
the execution environment.
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    import yaml
except ImportError as exc:  # pragma: no cover - `make check` installs it first
    print(
        "error: PyYAML is required to read task YAML -- it is declared in the"
        " root pyproject.toml's dev group; run 'make check', which runs the"
        f" legs under uv (installed into .venv from uv.lock) ({exc})",
        file=sys.stderr,
    )
    sys.exit(1)


def has_enabled_llm_judge(task: object) -> bool:
    """True if `task` (a parsed task YAML) carries a live `llm_judge` row.

    "Live" means `type: llm_judge` and not explicitly `enabled: false` —
    the same gate `LLMJudgeChecker._check_impl_async` applies before it
    would otherwise call a model.
    """
    if not isinstance(task, dict):
        return False
    criteria = task.get("success_criteria")
    if not isinstance(criteria, list):
        return False
    for criterion in criteria:
        if not isinstance(criterion, dict):
            continue
        if criterion.get("type") == "llm_judge" and criterion.get("enabled", True) is not False:
            return True
    return False


def has_enabled_agent_judge(task: object) -> bool:
    """True if either task criterion list contains an active agent_judge."""
    if not isinstance(task, dict):
        return False
    for key in ("success_criteria", "post_failure_criteria"):
        criteria = task.get(key)
        if isinstance(criteria, list) and any(
            isinstance(criterion, dict)
            and criterion.get("type") == "agent_judge"
            and criterion.get("enabled", True) is not False
            for criterion in criteria
        ):
            return True
    return False


def main(argv: list[str]) -> int:
    require_agent_judges_disabled = "--require-agent-judges-disabled" in argv
    task_paths = [arg for arg in argv if arg != "--require-agent-judges-disabled"]
    if not task_paths:
        print("evals-preflight: no task files given; nothing to check")
        return 0

    offending: list[tuple[str, str]] = []
    agent_judge_offending: list[tuple[str, str]] = []
    read_errors: list[str] = []
    for arg in task_paths:
        path = Path(arg)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            read_errors.append(f"{arg}: {exc}")
            continue
        try:
            task = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            read_errors.append(f"{arg}: invalid YAML ({exc})")
            continue
        task_id = task.get("task_id") if isinstance(task, dict) else None
        task_id = task_id or arg
        if has_enabled_llm_judge(task):
            offending.append((arg, task_id))
        if require_agent_judges_disabled and has_enabled_agent_judge(task):
            agent_judge_offending.append((arg, task_id))

    if read_errors:
        for error in read_errors:
            print(f"error: {error}", file=sys.stderr)
        print(
            "\nevals-preflight could not read every task file given; fix the "
            "above before running.",
            file=sys.stderr,
        )
        return 1

    if not offending and not agent_judge_offending:
        print(f"evals-preflight: no enabled llm_judge criteria in {len(task_paths)} task file(s)")
        if require_agent_judges_disabled:
            print("evals-preflight: no enabled agent_judge criteria in selected task files")
        return 0

    print(
        f"error: {len(offending)} row(s) use enabled llm_judge criteria, "
        "which call the metered Anthropic API and are not supported:",
        file=sys.stderr,
    )
    for arg, task_id in offending:
        print(f"  - {task_id} ({arg})", file=sys.stderr)
    print(
        "\nReplace each judge with a suitable subscription-backed "
        "`agent_judge`, then run a Claude-judged evaluation from a Claude "
        "Code web or CLI session. Do not configure a metered API key or "
        "change the backend. See evals/README.md.",
        file=sys.stderr,
    )
    if agent_judge_offending:
        print("error: enabled agent_judge criteria remain in the selected Omp task files:", file=sys.stderr)
        for arg, task_id in agent_judge_offending:
            print(f"  - {task_id} ({arg})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
