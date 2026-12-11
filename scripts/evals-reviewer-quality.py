#!/usr/bin/env python3
"""Collect bounded reviewer-quality evidence from explicit coder_eval runs."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import statistics
import math
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from evals_costs import uses_omp_subject_subscription
from evals_reviewer_config import load_reviewer_config

CASE_IDS = (
    "reviewer-quality-01-boundary",
    "reviewer-quality-02-contract",
    "reviewer-quality-03-authorization",
    "reviewer-quality-04-integrity",
    "reviewer-quality-05-clean-boundary",
    "reviewer-quality-06-clean-contract",
    "reviewer-quality-07-delta-fixed",
    "reviewer-quality-08-delta-incomplete",
)
SMOKE_CASE_IDS = (CASE_IDS[0], CASE_IDS[4])
MAX_FINDINGS_CHARS = 4_000
CLASSIFICATION_RE = re.compile(r"^(TP:[\w-]+|FN:[\w-]+|FP:.+|DELTA:(?:clear|defects)|UNEXPECTED_VALID:.+)$")


def sha256_file(path: Path) -> str:
    """Return a file's SHA-256 without exposing its contents."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_file(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def final_response(path: Path | None) -> str | None:
    """Return the complete final response, never the full transcript."""
    if path is None or not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.name == "task.json":
        task = json.loads(text)
        iterations = task.get("iterations", [])
        if not isinstance(iterations, list) or not iterations:
            return None
        output = iterations[-1].get("agent_output")
        if not isinstance(output, str):
            return None
        marker = "[RESULT - SUCCESS] "
        if marker not in output:
            return None
        text = output.rsplit(marker, 1)[1]
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    return text.strip()


def bounded_response(text: str) -> str:
    """Limit recorded response text after verifying its complete content."""
    if len(text) > MAX_FINDINGS_CHARS:
        return text[:MAX_FINDINGS_CHARS] + "\n...[truncated]"
    return text


MAX_ERROR_TEXT_CHARS = 1_000
ABSOLUTE_PATH_RE = re.compile(
    r"(?<![\w:/])/(?:tmp|home|workspace|mnt|var|private|Users|root|opt|usr|etc)/"
    r"[^\s\"'`;|&()<>]*"
)


def redact_absolute_paths(text: str) -> str:
    """Replace absolute paths before an error field enters a committed record."""
    return ABSOLUTE_PATH_RE.sub("<path>", text)


def bounded_error_text(value: Any, *, tail: bool = False) -> str:
    """Keep one error field, without control bytes or unbounded text.

    The first characters of a message name the failure; the last characters of
    stderr name the command that failed. Both are bounded and stripped of
    absolute paths before they enter a committed record.
    """
    if not isinstance(value, str):
        return "unavailable"
    text = "".join(
        ch for ch in redact_absolute_paths(value) if ch in "\n\t" or ord(ch) >= 32
    ).strip()
    if not text:
        return "unavailable"
    if len(text) <= MAX_ERROR_TEXT_CHARS:
        return text
    return text[-MAX_ERROR_TEXT_CHARS:] if tail else text[:MAX_ERROR_TEXT_CHARS] + "...[truncated]"


def attempt_error(task: dict[str, Any], row: dict[str, Any] | None) -> dict[str, Any] | None:
    """Preserve why an attempt failed, when the run recorded a cause.

    `run.json` and `task.json` carry the cause; the collector previously kept
    only a boolean. The full log tail and stack trace stay local because they
    carry absolute sandbox paths and can be large.
    """
    row_details = row.get("error_details") if isinstance(row, dict) else None
    task_details = task.get("error_details")
    details = (
        row_details
        if isinstance(row_details, dict)
        else task_details
        if isinstance(task_details, dict)
        else {}
    )
    message = row.get("error_message") if isinstance(row, dict) else None
    if not isinstance(message, str) or not message.strip():
        message = task.get("error_message")
    error = {
        "message": bounded_error_text(message),
        "category": bounded_error_text(details.get("error_category")),
        "component": bounded_error_text(details.get("component")),
        "agent": bounded_error_text(details.get("agent_name")),
        "attempt": (
            details.get("attempt_number")
            if isinstance(details.get("attempt_number"), int)
            and not isinstance(details.get("attempt_number"), bool)
            else "unavailable"
        ),
        "stderr_tail": bounded_error_text(details.get("agent_stderr"), tail=True),
    }
    if all(
        error[field] == "unavailable"
        for field in ("message", "category", "component", "stderr_tail")
    ):
        return None
    return error


def _reviewer_results(path: Path | None) -> tuple[list[tuple[str | None, str]], bool, bool]:
    """Return successful reviewer outputs and failed or malformed trace evidence."""
    if path is None or path.name != "task.json" or not path.is_file():
        return [], False, False
    task = json_file(path)
    results: list[tuple[str | None, str]] = []
    failed = False
    malformed = False
    for iteration in task.get("iterations", []):
        for command in iteration.get("commands", []):
            if command.get("tool_name") not in {"Agent", "Task", "Wait", "wait", "Read"}:
                continue
            summary = str(command.get("result_summary") or "")
            command_succeeded = str(command.get("result_status", "")).lower() in {"ok", "success"}
            for match in re.finditer(r"<task-result\b([^>]*)>(.*?)</task-result\s*>", summary, re.DOTALL):
                attributes = re.findall(r'([A-Za-z][\w-]*)="([^"]*)"', match.group(1))
                names = [name for name, _ in attributes]
                if len(names) != len(set(names)):
                    malformed = True
                    continue
                fields = dict(attributes)
                if fields.get("agent") != "reviewer":
                    continue
                if fields.get("status") != "completed" or not command_succeeded:
                    failed = True
                    continue
                outputs = re.findall(r"<output(?:\s[^>]*)?>(.*?)</output\s*>", match.group(2), re.DOTALL)
                if len(outputs) != 1:
                    malformed = True
                    continue
                results.append((fields.get("id"), outputs[0]))
    return results, failed, malformed


def reviewer_delivery_evidence(path: Path | None, final: str | None) -> dict[str, Any]:
    """Match one complete parent response to one successful reviewer child output."""
    if final is None:
        return {"status": "missing", "reviewer_id": None}
    results, failed, malformed = _reviewer_results(path)
    matches = {
        (reviewer_id, output.strip())
        for reviewer_id, output in results
        if output.strip() == final.strip()
    }
    if len(matches) > 1:
        return {"status": "ambiguous", "reviewer_id": None}
    if matches:
        reviewer_id = next(iter(matches))[0]
        if not reviewer_id:
            return {"status": "missing_child_id", "reviewer_id": None}
        return {"status": "verified", "reviewer_id": reviewer_id}
    if results:
        return {"status": "mismatch", "reviewer_id": None}
    if failed:
        return {"status": "failed", "reviewer_id": None}
    if malformed:
        return {"status": "malformed_trace", "reviewer_id": None}
    return {"status": "missing", "reviewer_id": None}


def reviewer_delivery_observed(path: Path | None, final: str | None) -> bool:
    """Require an exact, unique match to one completed reviewer result."""
    return reviewer_delivery_evidence(path, final)["status"] == "verified"


REVIEWER_TELEMETRY_FILENAME = "omp-reviewer-telemetry.json"
DIRECT_REVIEWER_FILENAME = "omp-direct-reviewer.json"


def direct_reviewer_run(run_dir: Path) -> bool:
    """Identify runs explicitly marked for direct reviewer launch."""
    marker = run_dir.with_name(run_dir.name + ".direct-reviewer.json")
    if not marker.exists():
        return False
    try:
        document = json_file(marker)
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid direct reviewer run marker: {marker}") from exc
    if document != {"version": 1, "protocol": "direct-reviewer"} or type(document["version"]) is not int:
        raise ValueError(f"invalid direct reviewer run marker: {marker}")
    return True


def direct_reviewer_evidence(artifact_dir: Path) -> dict[str, Any] | None:
    """Read a direct result, falling back to legacy only when none exists."""
    paths = [artifact_dir / DIRECT_REVIEWER_FILENAME]
    paths.extend(artifact_dir.glob(f"artifacts/*/{DIRECT_REVIEWER_FILENAME}"))
    paths = [path for path in paths if path.is_file()]
    if not paths:
        return None
    if len(paths) != 1:
        return {"artifact_status": "ambiguous"}
    try:
        document = json_file(paths[0])
    except (OSError, ValueError):
        return {"artifact_status": "unreadable"}
    fields = {
        "launch_status": {"unattempted", "failed", "launched"},
        "runtime_status": {"unattempted", "running", "completed", "failed", "timeout"},
        "delivery_status": {"unverified", "verified"},
    }
    if (
        type(document.get("version")) is not int or document["version"] != 1
        or any(not isinstance(document.get(key), str) or document[key] not in values
               for key, values in fields.items())
        or any(key not in document or not isinstance(document[key], (str, type(None)))
               for key in ("reviewer_id", "response", "error"))
    ):
        return {"artifact_status": "invalid"}
    return {**document, "artifact_status": "valid", "artifact_sha256": sha256_file(paths[0]),
            "telemetry_colocated": (paths[0].parent / REVIEWER_TELEMETRY_FILENAME).is_file()}


def direct_delivery_evidence(direct: dict[str, Any], telemetry: dict[str, Any]) -> dict[str, Any]:
    """Match the delivered direct response to the same completed telemetry child."""
    reviewer_id = direct.get("reviewer_id")
    verified = (
        direct.get("artifact_status") == "valid"
        and direct.get("launch_status") == "launched"
        and direct.get("runtime_status") == "completed"
        and direct.get("delivery_status") == "verified"
        and isinstance(reviewer_id, str) and bool(reviewer_id.strip())
        and isinstance(direct.get("response"), str)
        and direct.get("telemetry_colocated") is True
        and telemetry.get("status") == "verified"
        and telemetry.get("subagent_id") == reviewer_id
        and telemetry.get("status_detail") == "completed"
    )
    return {"status": "verified" if verified else "unverified",
            "reviewer_id": reviewer_id if verified else None}




def delivered_reviewer_id(path: Path | None) -> str | None:
    """Return the sole completed reviewer-child id when the trace is unambiguous."""
    results, _, malformed = _reviewer_results(path)
    ids = {reviewer_id for reviewer_id, _ in results}
    if malformed or len(ids) != 1 or None in ids:
        return None
    return next(iter(ids))


def reviewer_telemetry_evidence(artifact_dir: Path, delivered_id: str | None) -> dict[str, Any]:
    """Read the adapter's reviewer-child telemetry for one attempt.

    `artifact_dir` is the attempt directory; the adapter writes inside the task
    sandbox, which coder_eval preserves under `artifacts/<task>`. A `.pending`
    guard, a missing file, an incomplete document and an unreadable one all
    mean the same thing for the cost comparison: the reviewer's usage is
    unavailable. They are reported distinctly so the reason survives the run.
    """
    candidates = [artifact_dir]
    nested = [
        path.parent
        for path in artifact_dir.glob("artifacts/*/omp-reviewer-telemetry.json")
        if path.is_file()
    ]
    if artifact_dir.name != "artifacts":
        candidates.extend(nested)
    if not nested and artifact_dir.is_dir():
        candidates.extend(path.parent for path in artifact_dir.glob("artifacts/*/omp-reviewer-telemetry.json.pending"))
    if any((directory / f"{REVIEWER_TELEMETRY_FILENAME}.pending").exists() for directory in candidates):
        return {"status": "guard"}
    existing = [directory for directory in candidates if (directory / REVIEWER_TELEMETRY_FILENAME).is_file()]
    if not existing:
        return {"status": "missing"}
    if len(existing) > 1:
        return {"status": "ambiguous", "candidate_directories": len(existing)}
    path = existing[0] / REVIEWER_TELEMETRY_FILENAME
    try:
        document = json_file(path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return {"status": "unreadable", "error": str(exc)}
    if document.get("version") != 1 or document.get("complete") is not True:
        return {"status": "incomplete"}
    reviewers: list[dict[str, Any]] = []
    for attempt in document.get("attempts", []):
        if not isinstance(attempt, dict):
            continue
        for subagent in attempt.get("subagents", []):
            if isinstance(subagent, dict) and subagent.get("agent") == "reviewer":
                reviewers.append(subagent)
    if not reviewers:
        return {"status": "no_reviewer"}
    if delivered_id is not None:
        matched = [subagent for subagent in reviewers if subagent.get("id") == delivered_id]
        if not matched:
            return {"status": "delivery_mismatch", "delivered_id": delivered_id}
        subagent = matched[-1]
    else:
        completed = [subagent for subagent in reviewers if subagent.get("status") == "completed"]
        if len(completed) != 1:
            return {"status": "ambiguous", "reviewer_records": len(reviewers)}
        subagent = completed[0]
    messages = [message for message in subagent.get("messages", []) if isinstance(message, dict)]
    models = sorted({str(message.get("model")) for message in messages if isinstance(message.get("model"), str)})
    providers = sorted({str(message.get("provider") or "unreported") for message in messages})
    peak_multipliers = [
        message.get("peak_multiplier")
        for message in messages
        if isinstance(message.get("peak_multiplier"), (int, float))
        and not isinstance(message.get("peak_multiplier"), bool)
    ]
    peak_messages = sum(1 for value in peak_multipliers if value > 1)
    usage: dict[str, Any] | None = {
        "input": 0,
        "output": 0,
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
    }
    reasoning_reported = True
    for message in messages:
        message_usage = message.get("usage")
        if not isinstance(message_usage, dict):
            usage = None
            break
        assert usage is not None
        for bucket in ("input", "output", "cache_read", "cache_write"):
            value = message_usage.get(bucket)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                usage = None
                break
            usage[bucket] += int(value)
        if usage is None:
            break
        reasoning = message_usage.get("reasoning")
        if isinstance(reasoning, (int, float)) and not isinstance(reasoning, bool) and reasoning >= 0:
            usage["reasoning"] += int(reasoning)
        else:
            reasoning_reported = False
    if usage is not None and not reasoning_reported:
        usage["reasoning"] = None
    if subagent.get("message_overflow"):
        usage = None
    return {
        "status": "verified",
        "subagent_id": subagent.get("id"),
        "status_detail": subagent.get("status"),
        "requested_model": subagent.get("requested_model"),
        "model_role": subagent.get("model_role"),
        "resolved_model_identity": subagent.get("resolved_model_identity"),
        "resolved_thinking_level": subagent.get("resolved_thinking_level"),
        "backend_provider": subagent.get("backend_provider"),
        "backend_model": subagent.get("backend_model"),
        "harness_models": models,
        "harness_providers": providers,
        "elapsed_ms": subagent.get("elapsed_ms"),
        "generation_ms": subagent.get("generation_ms"),
        "message_count": subagent.get("message_count"),
        "peak_priced_messages": peak_messages,
        "peak_multipliers_seen": sorted(set(peak_multipliers)),
        "usage": usage,
        "cost_usd": subagent.get("cost_usd", "unreported"),
    }


def selector_key(value: str) -> str:
    """A selector without its trailing thinking level."""
    return value.rsplit(":", 1)[0] if ":" in value.rsplit("/", 1)[-1] else value


def verify_reviewer_telemetry(
    evidence: dict[str, Any], requested: str, expected_upstreams: list[str] | None
) -> dict[str, Any]:
    """Check that the child evidence is the requested reviewer route and effort.

    The adapter reports what Omp recorded; this function compares it with the
    arm's fixed selector. Any disagreement is an attribution mismatch: the
    record keeps the evidence, but the usage and cost do not enter a measured
    comparison.
    """
    if evidence.get("status") != "verified":
        return evidence
    problems: list[str] = []
    telem_requested = evidence.get("requested_model")
    if not isinstance(telem_requested, str) or selector_key(telem_requested) != selector_key(requested):
        problems.append(f"requested_model {telem_requested!r} != {requested!r}")
    effort = requested.rsplit(":", 1)[1] if ":" in requested.rsplit("/", 1)[-1] else None
    resolved = evidence.get("resolved_thinking_level")
    if effort is not None and resolved != effort:
        problems.append(f"resolved_thinking_level {resolved!r} != {effort!r}")
    models = evidence.get("harness_models") or []
    expected_model = normalize_model(requested)
    if not models or any(normalize_model(model) != expected_model for model in models):
        problems.append(f"harness models {models!r} != {expected_model!r}")
    if uses_omp_subject_subscription("omp", requested):
        expected_provider = requested.split("/", 1)[0]
        providers = evidence.get("harness_providers")
        if providers != [expected_provider]:
            problems.append(f"harness providers {providers!r} != {[expected_provider]!r}")
    backend = evidence.get("backend_provider")
    if expected_upstreams:
        if backend not in expected_upstreams:
            problems.append(f"backend_provider {backend!r} not in {expected_upstreams!r}")
    role = evidence.get("model_role")
    if role is not None and role != "review":
        problems.append(f"model_role {role!r} != 'review'")
    evidence = dict(evidence)
    evidence["attribution_problems"] = problems
    evidence["attribution_valid"] = not problems
    if problems:
        evidence["status"] = "attribution_mismatch"
    return evidence


def identity_mismatch(reviewer_identity: str, requested: str) -> bool:
    """Whether a child's reported identity disagrees with the arm's selector.

    A Vercel child reports its provider-local id (`mistral/…`), not the gateway
    prefix, so the gateway's own prefix is not compared; the upstream is checked
    from the adapter's resolved identity instead. Each other provider is
    compared by prefix, model id and any reported thinking suffix.
    """
    expected_provider = requested.split("/", 1)[0]
    reported_provider = reviewer_identity.split("/", 1)[0] if "/" in reviewer_identity else None
    provider_mismatch = (
        expected_provider != "vercel-ai-gateway"
        and reported_provider is not None
        and reported_provider != expected_provider
    )
    effort_mismatch = (
        ":" in reviewer_identity
        and reviewer_identity.rsplit(":", 1)[1] != requested.rsplit(":", 1)[1]
    )
    return provider_mismatch or effort_mismatch or normalize_model(reviewer_identity) != normalize_model(requested)


def reviewer_response_format(text: str | None) -> str:
    """Classify bare JSON conformance separately from delivery and judge evidence."""
    if text is None or not text:
        return "missing_response"
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return "invalid_json"
    if not isinstance(value, dict):
        return "invalid_json"
    required = {"reviewer_reported_identity", "verdict", "findings"}
    if required - value.keys():
        return "missing_fields"
    if (
        not isinstance(value["reviewer_reported_identity"], str)
        or not value["reviewer_reported_identity"].strip()
        or not isinstance(value["verdict"], str)
        or value["verdict"] not in {"clear", "defects"}
        or not isinstance(value["findings"], list)
    ):
        return "invalid_fields"
    return "valid"


def reviewer_result_fields(text: str | None) -> tuple[str, str]:
    """Read trusted identity and verdict only from a conforming reviewer response."""
    if reviewer_response_format(text) != "valid":
        return "unreported", "unreported"
    value = json.loads(text)
    return value["reviewer_reported_identity"], value["verdict"]


def task_rows(run: dict[str, Any]) -> dict[tuple[str, str, int], dict[str, Any]]:
    """Index coder_eval result rows by variant, case, and replicate."""
    rows = {}
    for row in run.get("task_results", []):
        key = (str(row.get("variant_id", "unknown")), str(row.get("task_id", "unknown")), int(row.get("replicate_index", 0)))
        if key in rows:
            raise ValueError(f"duplicate task result: {key}")
        rows[key] = row
    return rows


def find_record(run_id: str, explicit: Path | None, provenance: Path) -> tuple[Path | None, dict[str, Any] | None]:
    """Resolve the standard run record, refusing ambiguous matches."""
    if explicit:
        record = json_file(explicit)
        if record.get("run_id") != run_id:
            raise ValueError(f"record {explicit} does not match run id {run_id}")
        return explicit, record
    matches = []
    if provenance.is_dir():
        for path in provenance.glob("*.json"):
            try:
                record = json_file(path)
            except (OSError, json.JSONDecodeError, ValueError):
                continue
            if record.get("run_id") == run_id:
                matches.append((path, record))
    if len(matches) > 1:
        raise ValueError(f"multiple provenance records match run {run_id}; pass --record explicitly")
    return matches[0] if matches else (None, None)


def result_text(run_dir: Path, variant: str, case: str, repeat: int) -> Path | None:
    """Find the designated result artifact or the adapter's final JSON response."""
    run_root = run_dir.resolve()
    path = run_dir / variant / case / f"{repeat:02d}" / "reviewer-result.txt"
    if path.is_file() and path.resolve().is_relative_to(run_root):
        return path
    root = path.parent
    if root.is_dir():
        matches = [
            candidate for candidate in root.glob("**/reviewer-result.txt")
            if candidate.is_file() and candidate.resolve().is_relative_to(run_root)
        ]
        if len(matches) == 1:
            return matches[0]
        task_path = root / "task.json"
        if task_path.is_file() and task_path.resolve().is_relative_to(run_root):
            return task_path
    return None


def normalize_model(value: str) -> str:
    """Compare model ids without provider prefixes or thinking-level suffixes."""
    model = value.rsplit("/", 1)[-1]
    return model.rsplit(":", 1)[0]


def classification_tokens(values: list[Any]) -> list[str]:
    """Keep only bounded classifier labels supplied by a judge."""
    found = []
    for value in values:
        if not isinstance(value, str):
            continue
        token = value.strip().strip("` -*")
        label = re.match(r"^((?:TP|FN):[\w-]+|DELTA:(?:clear|defects))(?=$|[\s`.,;:])", token)
        if label:
            token = label.group(1)
        if CLASSIFICATION_RE.fullmatch(token) and token not in found:
            found.append(token[:512] + "...[truncated]" if len(token) > 512 else token)
    return found


def judge_evidence(
    run_dir: Path,
    run_record: dict[str, Any] | None,
    variant: str,
    case: str,
    repeat: int,
) -> dict[str, Any]:
    """Read verdict classifications only from independent judge evidence."""
    manifests = sorted((run_dir / "judge").glob("*/manifest.json"))
    if len(manifests) > 1:
        return {"status": "error", "classifications": [], "score": "unavailable", "error": "multiple judge manifests"}
    if manifests:
        manifest = json_file(manifests[0])
        sidecar_path = manifests[0].parent / variant / case / f"{repeat:02d}.json"
        if sidecar_path.is_file():
            sidecar = json_file(sidecar_path)
            criteria = sidecar.get("criteria", [])
            judged = [c for c in criteria if isinstance(c, dict) and c.get("status") == "judged"]
            errors = [c for c in criteria if isinstance(c, dict) and c.get("status") == "error"]
            tokens = classification_tokens([finding for c in judged for finding in c.get("findings", [])])
            status = "judged" if judged and not errors else ("error" if errors else "unavailable")
            return {
                "status": status,
                "classifications": tokens,
                "score": sidecar.get("weighted_score", judged[0].get("score", "unavailable") if judged else "unavailable"),
                "error": errors[0].get("error") if errors else None,
                "freeze_sha": sidecar.get("freeze_sha", manifest.get("freeze_sha", "unreported")),
            }
    attempt = next((a for a in (run_record or {}).get("attempts", []) if a.get("task_id") == case and a.get("variant_id") == variant and a.get("replicate_index") == repeat), {})
    criteria = [c for c in attempt.get("criteria", []) if isinstance(c, dict) and c.get("criterion_type") == "agent_judge"]
    if not criteria:
        return {"status": "unavailable", "classifications": [], "score": "unavailable", "error": None}
    errors = [c for c in criteria if c.get("error")]
    details = [line for c in criteria for line in str(c.get("details", "")).splitlines()]
    tokens = classification_tokens(details)
    return {
        "status": "error" if errors else "judged",
        "classifications": tokens,
        "score": attempt.get("measured_score", "unavailable"),
        "error": errors[0].get("error") if errors else None,
        "freeze_sha": "task-pinned",
    }


def reported_identity(
    record: dict[str, Any] | None,
    case: str,
    repeat: int,
    parent_requested: str,
    helper_requested: str,
    reviewer_requested: str = "unreported",
    telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return parent, helper, reviewer, and judge identities without conflating roles."""
    case_rows = [row for row in (record or {}).get("cases", []) if row.get("task_id") == case and row.get("replicate_index") == repeat]
    parent_served = case_rows[0].get("model_served", "unreported") if case_rows else "unreported"
    judge = (record or {}).get("judge") or {}
    evidence = telemetry or {}
    return {
        "parent": {"requested": parent_requested, "served": parent_served},
        "helper": {"requested": helper_requested, "served": "unreported"},
        "reviewer": {
            "requested": reviewer_requested,
            "harness": ", ".join(evidence.get("harness_models") or []) or "unreported",
            "role_route": evidence.get("requested_model") or "unreported",
            "backend_served": evidence.get("backend_provider") or "unreported",
            "resolved_thinking_level": evidence.get("resolved_thinking_level") or "unreported",
        },
        "judge": {
            "requested": judge.get("model_requested", "unreported"),
            "served": judge.get("models_observed", "unreported"),
        },
    }


def rubric_correct(entry: dict[str, Any]) -> bool:
    """Whether the independent judge found this attempt's review correct.

    Full reviews need a 1.0; a corrected delta is the suite's accepted pass at
    0.7 with the clear/defect verdict and classification it defines.
    """
    if entry.get("status") != "completed":
        return False
    score = entry.get("score")
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return False
    case = entry["case_id"]
    if case.endswith("07-delta-fixed"):
        return (
            score >= 0.7
            and "DELTA:clear" in entry["judge_classifications"]
            and entry["reviewer_verdict"] == "clear"
        )
    if case.endswith("08-delta-incomplete"):
        return (
            score >= 0.7
            and "TP:still-open" in entry["judge_classifications"]
            and entry["reviewer_verdict"] == "defects"
        )
    return score >= 1.0


def interrupted_slot(interrupted: bool, direct: bool, delivery_observed: bool) -> bool:
    return interrupted and (not direct or not delivery_observed)


def summarize(entries: list[dict[str, Any]], cases: list[str]) -> dict[str, Any]:
    """Compute metrics from attempts with both reviewer and judge evidence."""
    classes = [entry for entry in entries if entry["status"] == "completed"]
    actual_positive = {case for case in cases if case.endswith((
        "01-boundary", "02-contract", "03-authorization", "04-integrity"
    ))}
    positive_entries = [entry for entry in classes if entry["case_id"] in actual_positive]
    tp = sum(1 for entry in positive_entries if f"TP:{entry['case_id']}" in entry["judge_classifications"])
    fn = len(positive_entries) - tp
    full = [entry for entry in classes if entry["case_id"].endswith((
        "01-boundary", "02-contract", "03-authorization", "04-integrity", "05-clean-boundary", "06-clean-contract"
    ))]
    fp = sum(1 for entry in full for token in entry["judge_classifications"] if token.startswith("FP:"))
    clean = [entry for entry in classes if entry["case_id"].endswith(("05-clean-boundary", "06-clean-contract"))]
    clean_false_alarms = sum(1 for entry in clean if any(token.startswith("FP:") for token in entry["judge_classifications"]))
    delta = [entry for entry in classes if entry["case_id"].endswith(("07-delta-fixed", "08-delta-incomplete"))]
    delta_correct = sum(
        1 for entry in delta
        if isinstance(entry["score"], (int, float)) and entry["score"] >= 0.7 and (
            (entry["case_id"].endswith("07-delta-fixed") and "DELTA:clear" in entry["judge_classifications"] and entry["reviewer_verdict"] == "clear")
            or (entry["case_id"].endswith("08-delta-incomplete") and "TP:still-open" in entry["judge_classifications"] and entry["reviewer_verdict"] == "defects")
        )
    )
    latencies = [entry["attempt_seconds"] for entry in entries if isinstance(entry.get("attempt_seconds"), (int, float)) and entry["attempt_seconds"] > 0]
    per_case: dict[str, dict[str, int]] = {}
    for case in cases:
        group = [entry for entry in entries if entry["case_id"] == case]
        eligible = [entry for entry in group if entry["status"] == "completed"]
        misses = sum(
            1 for entry in eligible if (
                (case in actual_positive and f"TP:{case}" not in entry["judge_classifications"])
                or (
                    case.endswith("08-delta-incomplete")
                    and "DELTA:clear" in entry["judge_classifications"]
                    and entry["reviewer_verdict"] == "clear"
                )
            )
        )
        per_case[case] = {
            "planned": len(group),
            "eligible": len(eligible),
            "verified_reviewer_completions": sum(entry["reviewer_status"] == "completed" for entry in group),
            "reviewer_errors": sum(entry["reviewer_status"] in {"incomplete", "provider_error", "harness_error"} for entry in group),
            "reviewer_format_failures": sum(entry["reviewer_status"] == "format_failure" for entry in group),
            "judge_errors": sum(entry["judge_status"] == "error" for entry in group),
            "reviewer_telemetry_verified": sum(entry["reviewer_telemetry_status"] == "verified" for entry in group),
            "missing": sum(entry["status"] == "unattempted" for entry in group),
            "misses": misses,
        }
    reviewer_completed = sum(entry["reviewer_status"] == "completed" for entry in entries)
    completed = [entry for entry in entries if entry["status"] == "completed"]
    telemetry_verified = [entry for entry in entries if entry["reviewer_telemetry_status"] == "verified"]
    telemetry_costed = [
        entry
        for entry in completed
        if entry["reviewer_telemetry_status"] == "verified"
        and isinstance(entry["reviewer_cost_usd"], (int, float))
        and not isinstance(entry["reviewer_cost_usd"], bool)
    ]
    usage_totals: dict[str, Any] | None = None
    for entry in telemetry_verified:
        usage = entry.get("reviewer_usage")
        if not isinstance(usage, dict):
            continue
        if usage_totals is None:
            usage_totals = {bucket: 0 for bucket in ("input", "output", "reasoning", "cache_read", "cache_write")}
        for bucket in usage_totals:
            value = usage.get(bucket)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if usage_totals[bucket] is not None:
                    usage_totals[bucket] += int(value)
            else:
                usage_totals[bucket] = None
    reviewer_latencies = [
        entry["latency_reviewer_seconds"]
        for entry in telemetry_verified
        if isinstance(entry.get("latency_reviewer_seconds"), (int, float))
    ]
    correct_costed = [entry for entry in telemetry_costed if rubric_correct(entry)]
    total_cost = sum(entry["reviewer_cost_usd"] for entry in telemetry_costed) if telemetry_costed else None
    cost_comparison_valid = bool(completed) and len(telemetry_costed) == len(completed)
    usage_valid = bool(completed) and all(
        entry["reviewer_telemetry_status"] == "verified"
        and isinstance(entry.get("reviewer_usage"), dict)
        for entry in completed
    )
    causes: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in entries:
        error = entry.get("error")
        if not isinstance(error, dict):
            continue
        category = str(error.get("category", "unavailable"))
        component = str(error.get("component", "unavailable"))
        cause = causes.setdefault(
            (category, component),
            {
                "category": category,
                "component": component,
                "count": 0,
                "example": error.get("message", "unavailable"),
            },
        )
        cause["count"] += 1
    return {
        "attempts": len(entries),
        "eligible": len(classes),
        "verified_reviewer_completions": reviewer_completed,
        "verified_reviewer_completion_rate": reviewer_completed / len(entries) if entries else None,
        "provider_errors": sum(entry["provider_error"] for entry in entries),
        "harness_errors": sum(entry["harness_error"] for entry in entries),
        "judge_errors": sum(entry["judge_status"] == "error" for entry in entries),
        "judge_unavailable": sum(entry["judge_status"] == "unavailable" for entry in entries),
        "reviewer_delivery_unverified": sum(entry["status"] == "reviewer_unverified" for entry in entries),
        "reviewer_format_failures": sum(entry["reviewer_status"] == "format_failure" for entry in entries),
        "unattempted": sum(entry["status"] == "unattempted" for entry in entries),
        "error_causes": sorted(
            causes.values(),
            key=lambda item: (-item["count"], item["category"], item["component"]),
        ),
        "classification": {
            "unexpected_valid": [
                {"case_id": entry["case_id"], "repeat": entry["repeat"], "evidence": token}
                for entry in classes for token in entry["judge_classifications"]
                if token.startswith("UNEXPECTED_VALID:")
            ],
            "full_review": {
                "tp": tp, "fn": fn, "fp": fp,
                "precision": tp / (tp + fp) if tp + fp else None,
                "precision_denominator": tp + fp,
                "recall": tp / len(positive_entries) if positive_entries else None,
                "recall_eligible_denominator": len(positive_entries),
                "recall_planned_denominator": sum(entry["case_id"] in actual_positive for entry in entries),
            },
            "clean": {
                "false_alarms": clean_false_alarms,
                "eligible_denominator": len(clean),
                "planned_denominator": sum(entry["case_id"].endswith(("05-clean-boundary", "06-clean-contract")) for entry in entries),
            },
            "delta": {
                "correct": delta_correct,
                "eligible_denominator": len(delta),
                "planned_denominator": sum(entry["case_id"].endswith(("07-delta-fixed", "08-delta-incomplete")) for entry in entries),
                "accuracy": delta_correct / len(delta) if delta else None,
            },
        },
        "latency_attempt_seconds": {
            "count": len(latencies),
            "min": min(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
            "mean": sum(latencies) / len(latencies) if latencies else None,
            "population_stddev": math.sqrt(sum((value - sum(latencies) / len(latencies)) ** 2 for value in latencies) / len(latencies)) if latencies else None,
        },
        "reviewer_telemetry": {
            "verified": len(telemetry_verified),
            "guard": sum(entry["reviewer_telemetry_status"] == "guard" for entry in entries),
            "missing": sum(entry["reviewer_telemetry_status"] == "missing" for entry in entries),
            "incomplete": sum(entry["reviewer_telemetry_status"] in {"incomplete", "unreadable"} for entry in entries),
            "no_reviewer": sum(entry["reviewer_telemetry_status"] == "no_reviewer" for entry in entries),
            "delivery_mismatch": sum(entry["reviewer_telemetry_status"] == "delivery_mismatch" for entry in entries),
            "ambiguous": sum(entry["reviewer_telemetry_status"] == "ambiguous" for entry in entries),
            "attribution_mismatch": sum(entry["reviewer_telemetry_status"] == "attribution_mismatch" for entry in entries),
            "usage": usage_totals if usage_totals is not None else "unavailable",
            "usage_valid": usage_valid,
            "cost_usd": total_cost if total_cost is not None else "unavailable",
            "peak_priced_messages": sum(
                entry.get("reviewer_peak_priced_messages", 0)
                for entry in telemetry_verified
                if isinstance(entry.get("reviewer_peak_priced_messages"), int)
            ),
            "peak_priced_attempts": sum(
                1
                for entry in telemetry_verified
                if isinstance(entry.get("reviewer_peak_priced_messages"), int)
                and entry["reviewer_peak_priced_messages"] > 0
            ),
            "cost_reported_attempts": len(telemetry_costed),
            "completed_attempts": len(completed),
            "cost_comparison_valid": cost_comparison_valid,
            "cost_per_rubric_correct_review_usd": (
                total_cost / len(correct_costed) if total_cost is not None and correct_costed else None
            ),
            "rubric_correct_denominator": len(correct_costed),
        },
        "latency_reviewer_seconds": {
            "count": len(reviewer_latencies),
            "min": min(reviewer_latencies) if reviewer_latencies else None,
            "median": statistics.median(reviewer_latencies) if reviewer_latencies else None,
            "max": max(reviewer_latencies) if reviewer_latencies else None,
            "mean": sum(reviewer_latencies) / len(reviewer_latencies) if reviewer_latencies else None,
            "population_stddev": math.sqrt(sum((value - sum(reviewer_latencies) / len(reviewer_latencies)) ** 2 for value in reviewer_latencies) / len(reviewer_latencies)) if reviewer_latencies else None,
        },
        "per_case": per_case,
    }


def evidence_gate(
    analysis_valid: bool | None,
    cost_comparison_valid: bool,
    *,
    requires_usd: bool,
    telemetry_valid: bool | None,
    usage_valid: bool,
) -> dict[str, Any]:
    """Check attribution and the measurement required by the billing route."""
    reasons = []
    if analysis_valid is not True:
        reasons.append(
            "analysis_valid is not true: reviewer attribution is incomplete or mismatched"
        )
    if requires_usd:
        if cost_comparison_valid is not True:
            reasons.append(
                "cost_comparison_valid is not true: a completed attempt lacks verified "
                "telemetry or a computed reviewer cost"
            )
    elif telemetry_valid is not True or usage_valid is not True:
        reasons.append("reviewer telemetry or token usage is not verified")
    return {
        "valid": not reasons,
        "analysis_valid": analysis_valid,
        "cost_comparison_valid": cost_comparison_valid,
        "reasons": reasons,
    }


def split_smoke_rows(
    args: argparse.Namespace, cases: list[str]
) -> list[list[str]]:
    """Select the original passing case and the explicitly replaced case."""
    replacement = args.replace_smoke_case
    if not replacement:
        return [cases] * len(args.run_dir)
    if (len(args.run_dir) != 2 or args.repeats != 1
            or set(cases) != set(SMOKE_CASE_IDS)
            or args.run_dir[0].resolve() == args.run_dir[1].resolve()):
        raise ValueError("a replacement smoke needs both smoke cases, one repeat, and two distinct run directories")
    retained = next(case for case in SMOKE_CASE_IDS if case != replacement)
    return [[retained], [replacement]]


def split_smoke_judge(run_dir: Path) -> tuple:
    """Require split evidence to use the same independent judge and frozen rubric."""
    manifests = sorted((run_dir / "judge").glob("*/manifest.json"))
    if len(manifests) != 1:
        raise ValueError(f"expected exactly one independent judge manifest in {run_dir}")
    manifest = json_file(manifests[0])
    if not all(manifest.get(field) for field in ("judge", "prompt_version", "freeze_sha")):
        raise ValueError(f"incomplete independent judge identity in {run_dir}")
    return manifest["judge"], manifest["prompt_version"], manifest["freeze_sha"]


def build(args: argparse.Namespace) -> dict[str, Any]:
    cases = args.case or list(CASE_IDS)
    unknown = sorted(set(cases) - set(CASE_IDS))
    if unknown:
        raise ValueError(f"unknown case id(s): {', '.join(unknown)}")
    if len(set(cases)) != len(cases):
        raise ValueError("case ids must be unique")
    config = load_reviewer_config(args.experiment)
    experiments = config.experiment
    agent = experiments["defaults"]["agent"]
    requested = config.selector
    subscription = uses_omp_subject_subscription("omp", requested)
    parent_requested = agent.get("model", "unreported")
    helper_requested = config.overlay["modelRoles"].get("task", "unreported")
    restriction = agent.get("vercel_gateway_only")
    expected_upstreams: list[str] | None = None
    if isinstance(restriction, dict):
        for selector, upstreams in restriction.items():
            if selector_key(str(selector)) == selector_key(str(requested)) and isinstance(upstreams, list):
                expected_upstreams = [str(value) for value in upstreams]
                break
    entries = []
    observed_identities: list[str] = []
    attribution_mismatches: list[dict[str, str]] = []
    per_run_cases = split_smoke_rows(args, cases)
    original_judge = None
    original_revision = None
    links = []
    for run_dir, record_path, selected_cases in zip(
        args.run_dir, args.record or [None] * len(args.run_dir), per_run_cases
    ):
        run = json_file(run_dir / "run.json")
        direct_run = direct_reviewer_run(run_dir)
        run_id = str(run.get("run_id", run_dir.name))
        resolved_path, record = find_record(run_id, record_path, args.provenance)
        run_experiment = json_file(run_dir / "experiment.json")
        if run_experiment.get("experiment_id") != experiments.get("experiment_id"):
            raise ValueError(f"experiment mismatch in {run_dir}")
        links.append({
            "run_id": run_id,
            "run_dir": run_dir.as_posix(),
            "run_record": resolved_path.as_posix() if resolved_path else "unavailable",
            "run_record_sha256": sha256_file(resolved_path) if resolved_path else "unavailable",
        })
        rows = task_rows(run)
        if args.replace_smoke_case:
            revision = (record or {}).get("plugin_revision") or {}
            commit = revision.get("commit")
            if (not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
                    or revision.get("dirty") is not False):
                raise ValueError(f"split smoke requires a clean, pinned run record for {run_dir}")
            if original_revision is not None and commit != original_revision:
                raise ValueError("split smoke runs do not share the same frozen execution revision")
            original_revision = commit
            expected = cases if original_judge is None else selected_cases
            if set(rows) != {(args.variant, case, 0) for case in expected}:
                raise ValueError(f"unexpected case/repeat rows in split smoke run {run_dir}")
            judge_identity = split_smoke_judge(run_dir)
            judge, _, _ = judge_identity
            if not isinstance(judge, dict) or judge.get("route") != "omp" or not judge.get("model_requested"):
                raise ValueError("split smoke needs an independent Omp judge")
            if original_judge is None:
                # Refuse a second chance to improve an observed reviewer result.
                slot = run_dir / args.variant / args.replace_smoke_case / "00"
                task_file = slot / "task.json"
                if (not task_file.is_file() or delivered_reviewer_id(task_file)
                        or reviewer_telemetry_evidence(slot, None)["status"] != "no_reviewer"):
                    raise ValueError("original replacement slot has reviewer evidence or no saved task result")
            if original_judge is not None and judge_identity != original_judge:
                raise ValueError("split smoke runs do not share the same frozen judge")
            original_judge = judge_identity
        for case in selected_cases:
            for repeat in range(args.repeats):
                row = rows.get((args.variant, case, repeat))
                artifact = run_dir / args.variant / case / f"{repeat:02d}" / "task.json"
                task_artifact = json_file(artifact) if artifact.is_file() else {}
                details = (
                    task_artifact.get("error_details")
                    if isinstance(task_artifact.get("error_details"), dict)
                    else {}
                )
                interrupted = details.get("origin") == "manual interruption reconciliation"
                error = attempt_error(task_artifact, row)
                row_status = str(row.get("status", "unreported")).upper() if row else "unattempted"
                error_text = str(row.get("error_message", "") or "") if row else ""
                provider_error = bool(re.search(
                    r"rate[ -]?limit|quota|too many requests|(?:HTTP|status)[ :=]+429|"
                    r"insufficient[_ ]funds|positive credit balance|(?:HTTP|status)[ :=]+402",
                    error_text,
                    re.IGNORECASE,
                ))
                harness_error = bool(row) and not provider_error and row_status in {"ERROR", "TIMEOUT", "TIMED_OUT", "CRASHED"}
                result_path = result_text(run_dir, args.variant, case, repeat) if row else None
                parent_text = final_response(result_path)
                direct = direct_reviewer_evidence(artifact.parent)
                if direct is None and direct_run:
                    direct = {"artifact_status": "missing"}
                    if row is None:
                        direct.update(launch_status="unattempted", runtime_status="unattempted")
                text = direct.get("response") if direct is not None else parent_text
                format_status = reviewer_response_format(text)
                reviewer_identity, reviewer_verdict = reviewer_result_fields(text)
                legacy_delivery = reviewer_delivery_evidence(artifact, parent_text)
                delivered_id = (direct.get("reviewer_id") if direct is not None
                                else legacy_delivery["reviewer_id"])
                observed_telemetry = reviewer_telemetry_evidence(artifact.parent, delivered_id)
                telemetry = verify_reviewer_telemetry(
                    observed_telemetry, str(requested), expected_upstreams,
                )
                delivery = (direct_delivery_evidence(direct, observed_telemetry)
                            if direct is not None else legacy_delivery)
                delivery_status = delivery["status"]
                delivery_observed = delivery_status == "verified"
                if telemetry.get("status") == "attribution_mismatch":
                    attribution_mismatches.append({
                        "run_id": run_id,
                        "case_id": case,
                        "repeat": str(repeat),
                        "reported": "; ".join(telemetry.get("attribution_problems") or []),
                        "expected_selector": str(requested),
                    })
                telemetry_verified = telemetry.get("status") == "verified"
                reviewer_completed = (
                    delivery_observed
                    and format_status == "valid"
                    and reviewer_verdict in {"clear", "defects"}
                )
                parent_reported_reviewer_identity = reviewer_identity
                if not delivery_observed:
                    reviewer_identity = "unreported"
                run_record_attempt = next((v for v in (record or {}).get("attempts", []) if v.get("task_id") == case and v.get("variant_id") == args.variant and v.get("replicate_index") == repeat), {})
                judge = judge_evidence(run_dir, record, args.variant, case, repeat) if row else {"status": "unavailable", "classifications": [], "score": "unavailable"}
                if reviewer_identity != "unreported":
                    observed_identities.append(reviewer_identity)
                    if identity_mismatch(reviewer_identity, requested):
                        attribution_mismatches.append({"run_id": run_id, "case_id": case, "repeat": str(repeat), "reported": reviewer_identity, "expected_selector": requested})
                if not row and (direct is None or direct.get("artifact_status") == "missing"):
                    status = "unattempted"
                elif interrupted_slot(interrupted, direct is not None, delivery_observed):
                    status = "interrupted"
                elif provider_error and not delivery_observed:
                    status = "provider_error"
                elif harness_error and not delivery_observed:
                    status = "harness_error"
                elif direct is not None and direct.get("launch_status") == "unattempted":
                    status = "unattempted"
                elif not delivery_observed and (text is not None or direct is not None):
                    status = "reviewer_unverified"
                elif delivery_observed and format_status != "valid":
                    status = "reviewer_format_failure"
                elif not reviewer_completed:
                    status = "reviewer_error"
                elif judge["status"] == "error":
                    status = "judge_error"
                elif judge["status"] != "judged":
                    status = "judge_unavailable"
                else:
                    status = "completed"
                classifications = judge["classifications"]
                case_alias = case.rsplit("-", 1)[-1]
                classifications = [
                    token.replace(f"TP:{case_alias}", f"TP:{case}").replace(f"FN:{case_alias}", f"FN:{case}")
                    if token in {f"TP:{case_alias}", f"FN:{case_alias}"} else token
                    for token in classifications
                ]
                run_record_case = next((v for v in (record or {}).get("cases", []) if v.get("task_id") == case and v.get("replicate_index") == repeat), {})
                attempt_seconds = run_record_case.get("elapsed_seconds")
                if not isinstance(attempt_seconds, (int, float)) and row:
                    attempt_seconds = row.get("duration")
                reviewer_latency = telemetry.get("elapsed_ms")
                reviewer_latency_seconds = (
                    reviewer_latency / 1000
                    if isinstance(reviewer_latency, (int, float)) and not isinstance(reviewer_latency, bool)
                    else "unavailable"
                )
                cost = telemetry.get("cost_usd")
                if not telemetry_verified or not delivery_observed:
                    reviewer_cost: float | str = "unavailable"
                elif not subscription and isinstance(cost, (int, float)) and not isinstance(cost, bool):
                    reviewer_cost = cost
                else:
                    reviewer_cost = "unreported"
                entries.append({
                    "case_id": case, "repeat": repeat, "arm": args.arm, "variant_id": args.variant,
                    "run_id": run_id, "status": status,
                    **({"launch_status": direct.get("launch_status", "unavailable"),
                        "runtime_status": direct.get("runtime_status", "unavailable"),
                        "direct_artifact_status": direct["artifact_status"],
                        "direct_error": bounded_error_text(direct.get("error"))} if direct is not None else {}),
                    "task_status": row.get("status", "unreported") if row else "unattempted",
                    "reviewer_status": (
                        "completed" if reviewer_completed else
                        "interrupted" if interrupted else
                        "provider_error" if provider_error else
                        "harness_error" if harness_error else
                        "unattempted" if not row else
                        "format_failure" if delivery_observed and format_status != "valid" else
                        "delivery_unverified" if text and not delivery_observed else
                        "incomplete"
                    ),
                    "provider_error": provider_error,
                    "harness_error": harness_error and not interrupted,
                    "error": error,
                    "judge_status": judge["status"],
                    "judge_error": judge.get("error", "unavailable"),
                    "score": judge.get("score", "unavailable"),
                    "reviewer_result": (
                        bounded_response(text)
                        if delivery_observed and text is not None
                        else "unavailable"
                    ),
                    "parent_final_response": bounded_response(parent_text) if parent_text is not None and (direct is not None or not delivery_observed) else "unavailable",
                    "reviewer_verdict": reviewer_verdict if delivery_observed and format_status == "valid" else "unreported",
                    "reviewer_format_status": format_status,
                    "reviewer_format_valid": format_status == "valid",
                    "reviewer_delivery_status": delivery_status,
                    "judge_classifications": classifications,
                    "reviewer_requested": requested,
                    "reviewer_delivery_observed": delivery_observed,
                    "parent_reported_reviewer_identity": reviewer_result_fields(parent_text)[0] if direct is not None else parent_reported_reviewer_identity,
                    "reviewer_reported_identity": reviewer_identity,
                    "reviewer_harness_model": ", ".join(telemetry.get("harness_models") or []) or "unreported",
                    "reviewer_backend_served": telemetry.get("backend_provider") or "unreported",
                    "reviewer_telemetry_status": telemetry.get("status"),
                    "reviewer_telemetry": telemetry,
                    "reviewer_subagent_id": telemetry.get("subagent_id", "unreported"),
                    "reviewer_resolved_thinking_level": telemetry.get("resolved_thinking_level") or "unreported",
                    "reviewer_peak_priced_messages": telemetry.get("peak_priced_messages", "unavailable"),
                    "identity": reported_identity(record, case, repeat, parent_requested, helper_requested, str(requested), telemetry),
                    "latency_reviewer_seconds": reviewer_latency_seconds,
                    "attempt_seconds": attempt_seconds if not interrupted and isinstance(attempt_seconds, (int, float)) else None,
                    "reviewer_usage": telemetry.get("usage") if telemetry_verified else "unavailable",
                    "reviewer_cost_usd": reviewer_cost,
                    "parent_token_usage": run_record_case.get("token_usage", "unavailable"),
                    "parent_cost_usd": run_record_case.get("cost", "unavailable")
                    if isinstance(run_record_case.get("cost"), (int, float))
                    else "unavailable",
                    "parent_cost_source": run_record_case.get("cost_source", "unavailable"),
                    "judge_freeze_sha": judge.get("freeze_sha", "unreported"),
                    "artifact_sha256": (direct.get("artifact_sha256", "unavailable") if direct is not None
                                        else sha256_file(result_path) if result_path and result_path.is_file()
                                        else "unavailable"),
                })
        if args.replace_smoke_case:
            entry = entries[-1]
            expected_verdict = "defects" if entry["case_id"] == SMOKE_CASE_IDS[0] else "clear"
            if (entry["status"] != "completed" or entry["reviewer_telemetry_status"] != "verified"
                    or entry["reviewer_verdict"] != expected_verdict
                    or not rubric_correct(entry)):
                raise ValueError(f"{run_dir}: selected smoke case did not pass")
    identity_required = sum(entry["reviewer_status"] == "completed" for entry in entries)
    attribution_valid = (
        not attribution_mismatches
        if identity_required > 0 and len(observed_identities) == identity_required
        else None
    )
    summary = summarize(entries, cases)
    telemetry_summary = summary["reviewer_telemetry"]
    completed_entries = [entry for entry in entries if entry["status"] == "completed"]
    telemetry_attribution_valid = (
        telemetry_summary["attribution_mismatch"] == 0
        and telemetry_summary["delivery_mismatch"] == 0
        and all(
            entry["reviewer_telemetry_status"] == "verified"
            for entry in completed_entries
        )
        if completed_entries
        else None
    )
    parent_tokens: dict[str, int | None] = {
        "uncached_input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "reasoning_tokens": 0,
    }
    parent_cost: float | None = 0.0
    for entry in entries:
        usage = entry.get("parent_token_usage")
        if isinstance(usage, dict):
            for bucket in parent_tokens:
                value = usage.get(bucket)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    if parent_tokens[bucket] is not None:
                        parent_tokens[bucket] += int(value)
                else:
                    parent_tokens[bucket] = None
        else:
            parent_tokens = {bucket: None for bucket in parent_tokens}
        cost = entry.get("parent_cost_usd")
        if isinstance(cost, (int, float)) and parent_cost is not None:
            parent_cost += cost
        else:
            parent_cost = None
    judge_usage = (record or {}).get("judge", {}).get("usage", "unavailable") if args.run_dir else "unavailable"
    reviewer_usage = {
        "tokens": telemetry_summary["usage"],
        "cost_usd": telemetry_summary["cost_usd"],
        "source": "adapter child telemetry, priced per message from the endpoint cards",
    }
    if subscription:
        reviewer_usage.update({
            "cost_source": "subscription",
            "subscription_allowance": "unreported",
            "source": "adapter child telemetry; provider allowance is not measured by token counts",
        })
    return {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "arm": args.arm,
        "attribution": {
            "expected_reviewer_selector": requested,
            "expected_reviewer_upstreams": expected_upstreams or "unrestricted",
            "expected_model_id": normalize_model(requested),
            "reviewer_reported_identities": sorted(set(observed_identities)),
            "reported_model_ids": sorted({normalize_model(value) for value in observed_identities}),
            "valid": attribution_valid,
            "telemetry_valid": telemetry_attribution_valid,
            "mismatches": attribution_mismatches,
            "basis": (
                "captured reviewer delivery, adapter child telemetry, and Omp's resolved "
                "role route, thinking level and upstream; a missing served identity is unreported"
            ),
        },
        "analysis_valid": attribution_valid,
        "cost_comparison_valid": telemetry_summary["cost_comparison_valid"],
        "gate": evidence_gate(
            attribution_valid,
            telemetry_summary["cost_comparison_valid"],
            requires_usd=config.requires_usd,
            telemetry_valid=telemetry_attribution_valid,
            usage_valid=telemetry_summary["usage_valid"],
        ),
        "coverage": {
            "planned": len(entries),
            "terminal": sum(1 for entry in entries if entry["status"] not in {"unattempted", "interrupted"}),
            "completed": len(completed_entries),
            "provider_errors": summary["provider_errors"],
            "harness_errors": summary["harness_errors"],
            "judge_errors": summary["judge_errors"],
            "unattempted": summary["unattempted"],
            "measurable_cohort": (
                summary["provider_errors"] == 0
                and summary["unattempted"] == 0
                and summary["harness_errors"] == 0
            ),
        },
        "usage": {
            "parent": {
                "tokens": parent_tokens,
                "cost_usd": parent_cost if parent_cost is not None else "unavailable",
                "source": "coder_eval record: parent Omp messages; Omp's own catalog is not used",
            },
            "reviewer": reviewer_usage,
            "judge": {
                "requested": (record or {}).get("judge", {}).get("model_requested", "unreported"),
                "served": (record or {}).get("judge", {}).get("models_observed", "unreported"),
                "tokens": "unavailable" if args.replace_smoke_case else judge_usage,
                "source": ("split smoke judge usage remains in the linked original and replacement records"
                           if args.replace_smoke_case else
                           "the run record's judge usage; per-attempt judge usage is in its sidecar"),
            },
        },
        "settings": {
            "experiment_path": args.experiment.as_posix(),
            "experiment_sha256": config.experiment_sha256,
            "route_overlay_path": config.overlay_path.as_posix(),
            "route_overlay_sha256": config.overlay_sha256,
        },
        "planned": {"cases": cases, "repeats_per_case": args.repeats, "attempts": len(entries)},
        "coverage_complete": all(entry["status"] not in {"unattempted", "interrupted"} for entry in entries),
        "cohort_complete": all(entry["status"] not in {"unattempted", "interrupted"} and str(entry["task_status"]).upper() not in {"UNREPORTED", "PENDING", "RUNNING"} for entry in entries),
        "runs": links,
        "summary": summary,
        "attempts": entries,
        "winner": None,
    }


# ---------------------------------------------------------------------------
# Self-tests: offline, inline frames and artifacts.
# ---------------------------------------------------------------------------


def _adapter_module(name: str) -> Any:
    """Import a pure adapter module from the checkout, without coder_eval."""
    src = Path(__file__).resolve().parent.parent / "evals" / "coder-eval-omp" / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    return importlib.import_module(f"coder_eval_omp.{name}")


def _telemetry_frames() -> list[dict[str, Any]]:
    """The shape Omp 18.22.2 emitted in the reviewer telemetry probe."""
    return [
        {
            "type": "subagent_lifecycle",
            "payload": {
                "id": "ReviewerChild",
                "agent": "reviewer",
                "parentToolCallId": "call_reviewer",
                "status": "started",
            },
        },
        {
            "type": "subagent_progress",
            "payload": {
                "agent": "reviewer",
                "parentToolCallId": "call_reviewer",
                "progress": {
                    "id": "ReviewerChild",
                    "status": "running",
                    "modelOverride": ["vercel-ai-gateway/mistral/mistral-large-4:low"],
                    "modelRole": "review",
                    "resolvedModelIdentity": "vercel-ai-gateway/mistral/mistral-large-4@mistral",
                    "resolvedThinkingLevel": "low",
                    "resolvedModel": "vercel-ai-gateway/mistral/mistral-large-4@mistral:low",
                },
            },
        },
        {
            "type": "subagent_event",
            "payload": {
                "id": "ReviewerChild",
                "event": {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "model": "mistral/mistral-large-4",
                        "provider": "vercel-ai-gateway",
                        "responseId": "gen_test",
                        "timestamp": 1795036498397,
                        "duration": 2069.2258299999994,
                        "ttft": 1333.5296550000003,
                        "stopReason": "stop",
                        "usage": {
                            "input": 1000,
                            "output": 200,
                            "cacheRead": 100,
                            "cacheWrite": 0,
                            "reasoningTokens": 50,
                        },
                    },
                },
            },
        },
        {
            "type": "subagent_lifecycle",
            "payload": {
                "id": "ReviewerChild",
                "agent": "reviewer",
                "parentToolCallId": "call_reviewer",
                "status": "completed",
            },
        },
    ]


def _test_reviewer_telemetry() -> None:
    telemetry = _adapter_module("telemetry")
    home = _adapter_module("home")
    recorder = telemetry.ReviewerTelemetry()
    for frame in _telemetry_frames():
        assert recorder.ingest(frame)
    document = recorder.document(1, 0, "vercel-ai-gateway/openai/gpt-6.1-sol:low")
    assert len(document["subagents"]) == 1
    child = document["subagents"][0]
    assert child["agent"] == "reviewer"
    assert child["parent_tool_call_id"] == "call_reviewer"
    assert child["requested_model"] == "vercel-ai-gateway/mistral/mistral-large-4:low"
    assert child["backend_provider"] == "mistral"
    assert child["resolved_thinking_level"] == "low"
    assert child["messages"][0]["usage"] == {
        "input": 1000,
        "output": 200,
        "cache_read": 100,
        "cache_write": 0,
        "reasoning": 50,
    }
    assert isinstance(child["cost_usd"], float)

    with tempfile.TemporaryDirectory(prefix="reviewer-selftest-") as tmp:
        attempt_dir = Path(tmp)
        sandbox = attempt_dir / "artifacts" / "reviewer-quality-01-boundary"
        sandbox.mkdir(parents=True)
        (sandbox / REVIEWER_TELEMETRY_FILENAME).write_text(
            telemetry.artifact_document([document], complete=True), encoding="utf-8"
        )
        evidence = reviewer_telemetry_evidence(attempt_dir, "ReviewerChild")
        assert evidence["status"] == "verified", evidence
        assert evidence["usage"] == {
            "input": 1000,
            "output": 200,
            "reasoning": 50,
            "cache_read": 100,
            "cache_write": 0,
        }
        assert isinstance(evidence["cost_usd"], float)

        verified = verify_reviewer_telemetry(
            evidence, "vercel-ai-gateway/mistral/mistral-large-4:low", ["mistral"]
        )
        assert verified["status"] == "verified"
        mismatch = verify_reviewer_telemetry(
            evidence, "vercel-ai-gateway/mistral/mistral-large-4:low", ["baseten"]
        )
        assert mismatch["status"] == "attribution_mismatch"
        assert any("backend_provider" in problem for problem in mismatch["attribution_problems"])

        wrong_effort = verify_reviewer_telemetry(
            evidence, "vercel-ai-gateway/mistral/mistral-large-4:high", ["mistral"]
        )
        assert wrong_effort["status"] == "attribution_mismatch"

        # A subscription with token usage but no USD price is still measurable.
        codex_frames = _telemetry_frames()
        selector = "openai-codex/gpt-6-luna:high"
        codex_frames[1]["payload"]["progress"].update({
            "modelOverride": [selector],
            "resolvedModelIdentity": "openai-codex/gpt-6-luna",
            "resolvedThinkingLevel": "high",
            "resolvedModel": selector,
        })
        message = codex_frames[2]["payload"]["event"]["message"]
        message.update({"provider": "openai-codex", "model": "gpt-6-luna"})
        for provider, expected_status in (
            ("openai-codex", "verified"),
            ("vercel-ai-gateway", "attribution_mismatch"),
        ):
            message["provider"] = provider
            codex = telemetry.ReviewerTelemetry()
            for frame in codex_frames:
                codex.ingest(frame)
            (sandbox / REVIEWER_TELEMETRY_FILENAME).write_text(
                telemetry.artifact_document([codex.document(1, 0, None)], complete=True),
                encoding="utf-8",
            )
            observed = reviewer_telemetry_evidence(attempt_dir, "ReviewerChild")
            assert observed["cost_usd"] == "unreported"
            assert observed["usage"]["output"] == 200
            assert verify_reviewer_telemetry(observed, selector, None)["status"] == expected_status

        (sandbox / f"{REVIEWER_TELEMETRY_FILENAME}.pending").mkdir()
        assert reviewer_telemetry_evidence(attempt_dir, "ReviewerChild")["status"] == "guard"
        (sandbox / f"{REVIEWER_TELEMETRY_FILENAME}.pending").rmdir()
        (sandbox / REVIEWER_TELEMETRY_FILENAME).unlink()
        assert reviewer_telemetry_evidence(attempt_dir, "ReviewerChild")["status"] == "missing"

        # A child message without usage makes the priced total unreported.
        incomplete = telemetry.ReviewerTelemetry()
        frames = _telemetry_frames()
        frames[2]["payload"]["event"]["message"].pop("usage")
        for frame in frames:
            incomplete.ingest(frame)
        fragment = incomplete.document(1, 0, "parent:low")
        assert fragment["subagents"][0]["cost_usd"] == "unreported"
        assert fragment["subagents"][0]["messages"][0]["usage"] is None

        # Two role routes merge into one private models.yml; a duplicate is refused.
        agent_dir = Path(tmp) / "agent"
        agent_dir.mkdir()
        home.restrict_model_routes(
            agent_dir,
            [
                ("vercel-ai-gateway", "openai/gpt-6.1-sol", ["openai"]),
                ("vercel-ai-gateway", "mistral/mistral-large-4", ["mistral"]),
            ],
        )
        merged = yaml.safe_load((agent_dir / "models.yml").read_text(encoding="utf-8"))
        overrides = merged["providers"]["vercel-ai-gateway"]["modelOverrides"]
        assert overrides["openai/gpt-6.1-sol"]["compat"]["vercelGatewayRouting"]["only"] == ["openai"]
        assert overrides["mistral/mistral-large-4"]["compat"]["vercelGatewayRouting"]["only"] == ["mistral"]
        try:
            home.restrict_model_routes(
                agent_dir,
                [
                    ("vercel-ai-gateway", "mistral/mistral-large-4", ["mistral"]),
                    ("vercel-ai-gateway", "mistral/mistral-large-4", ["zai"]),
                ],
            )
        except ValueError:
            pass
        else:
            raise AssertionError("restrict_model_routes accepted two allowlists for one model")


def _test_delivery_and_cost_summary() -> None:
    with tempfile.TemporaryDirectory(prefix="reviewer-selftest-") as tmp:
        artifact = Path(tmp) / "task.json"

        def write_task(results: list[tuple[str, str, str, str]]) -> None:
            artifact.write_text(
                json.dumps({
                    "iterations": [{
                        "agent_output": "[RESULT - SUCCESS] " + results[-1][3] if results else "",
                        "commands": [{
                            "tool_name": "wait",
                            "result_status": command_status,
                            "result_summary": (
                                f'<task-result id="{reviewer_id}" agent="reviewer" status="{result_status}">'
                                f"<output>{output}</output></task-result>"
                            ),
                        } for reviewer_id, result_status, command_status, output in results],
                    }],
                }),
                encoding="utf-8",
            )

        malformed_response = "```json\n{\"reviewer_reported_identity\":\"glm-5.3\",\"verdict\":\"defects\",\"findings\":[]}\n```\nprose"
        write_task([("ReviewerChild", "completed", "success", malformed_response)])
        assert final_response(artifact) == malformed_response
        delivery = reviewer_delivery_evidence(artifact, malformed_response)
        assert delivery == {"status": "verified", "reviewer_id": "ReviewerChild"}
        assert reviewer_response_format(malformed_response) == "invalid_json"
        assert reviewer_result_fields(malformed_response) == ("unreported", "unreported")
        assert not reviewer_delivery_observed(artifact, malformed_response + " changed")

        write_task([
            ("ReviewerChild", "completed", "success", malformed_response),
            ("ReviewerChild", "completed", "success", malformed_response),
        ])
        assert reviewer_delivery_evidence(artifact, malformed_response)["status"] == "verified"
        write_task([
            ("ReviewerChild", "completed", "success", malformed_response),
            ("OtherChild", "completed", "success", malformed_response),
        ])
        assert reviewer_delivery_evidence(artifact, malformed_response)["status"] == "ambiguous"
        write_task([("ReviewerChild", "completed", "error", malformed_response)])
        assert reviewer_delivery_evidence(artifact, malformed_response)["status"] == "failed"

        valid_response = json.dumps({
            "reviewer_reported_identity": "glm-5.3",
            "verdict": "defects",
            "findings": [],
        })
        write_task([("ReviewerChild", "completed", "success", valid_response)])
        assert reviewer_response_format(valid_response) == "valid"
        assert reviewer_delivery_evidence(artifact, valid_response)["status"] == "verified"
        assert reviewer_result_fields(valid_response) == ("glm-5.3", "defects")
        assert reviewer_response_format('{"verdict":"clear","findings":[]}') == "missing_fields"
        assert reviewer_response_format('{"reviewer_reported_identity":"glm-5.3","verdict":"clear","findings":"none"}') == "invalid_fields"
        assert reviewer_delivery_evidence(artifact, "different response")["status"] == "mismatch"
        artifact.write_text(json.dumps({"iterations": [{"commands": []}]}), encoding="utf-8")
        assert reviewer_delivery_evidence(artifact, valid_response)["status"] == "missing"
    entries = [
        {
            "case_id": "reviewer-quality-01-boundary",
            "repeat": 0,
            "status": "completed",
            "reviewer_status": "completed",
            "reviewer_telemetry_status": "verified",
            "reviewer_cost_usd": 0.5,
            "reviewer_usage": {
                "input": 100,
                "output": 10,
                "reasoning": 5,
                "cache_read": 0,
                "cache_write": 0,
            },
            "latency_reviewer_seconds": 2.0,
            "judge_classifications": ["TP:reviewer-quality-01-boundary"],
            "reviewer_verdict": "defects",
            "score": 1.0,
            "provider_error": False,
            "harness_error": False,
            "judge_status": "judged",
            "attempt_seconds": 10.0,
        },
        {
            "case_id": "reviewer-quality-02-contract",
            "repeat": 0,
            "status": "completed",
            "reviewer_status": "completed",
            "reviewer_telemetry_status": "missing",
            "reviewer_cost_usd": "unavailable",
            "reviewer_usage": "unavailable",
            "latency_reviewer_seconds": "unavailable",
            "judge_classifications": ["FN:reviewer-quality-02-contract"],
            "reviewer_verdict": "clear",
            "score": 0.0,
            "provider_error": False,
            "harness_error": False,
            "judge_status": "judged",
            "attempt_seconds": 10.0,
        },
    ]
    summary = summarize(entries, [entry["case_id"] for entry in entries])
    assert summary["reviewer_telemetry"]["verified"] == 1
    assert summary["reviewer_telemetry"]["missing"] == 1
    assert summary["reviewer_telemetry"]["cost_comparison_valid"] is False
    assert summary["reviewer_telemetry"]["cost_per_rubric_correct_review_usd"] == 0.5
    assert summary["latency_reviewer_seconds"]["median"] == 2.0
    assert summary["reviewer_telemetry"]["usage_valid"] is False
    entries[1].update(reviewer_telemetry_status="verified", reviewer_cost_usd="unreported")
    assert summarize(entries, [entry["case_id"] for entry in entries])["reviewer_telemetry"]["usage_valid"] is False
    entries[1]["reviewer_usage"] = entries[0]["reviewer_usage"]
    telemetry = summarize(entries, [entry["case_id"] for entry in entries])["reviewer_telemetry"]
    assert telemetry["usage_valid"] is True and telemetry["cost_comparison_valid"] is False


def _test_direct_reviewer_evidence() -> None:
    assert interrupted_slot(True, True, False)
    assert not interrupted_slot(True, True, True)
    assert interrupted_slot(True, False, True)
    assert not interrupted_slot(False, True, False)
    with tempfile.TemporaryDirectory(prefix="reviewer-direct-selftest-") as tmp:
        slot = Path(tmp) / "run"
        sandbox = slot / "artifacts" / "case"
        sandbox.mkdir(parents=True)
        path = sandbox / DIRECT_REVIEWER_FILENAME
        assert direct_reviewer_evidence(slot) is None
        assert not direct_reviewer_run(slot)
        marker = slot.with_name(slot.name + ".direct-reviewer.json")
        marker.write_text(json.dumps({"version": 1, "protocol": "direct-reviewer"}), encoding="utf-8")
        assert direct_reviewer_run(slot)
        marker.write_text(json.dumps({"version": 2, "protocol": "direct-reviewer"}), encoding="utf-8")
        try:
            direct_reviewer_run(slot)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid direct run marker accepted")
        response = '```json\n{"verdict":"clear"}\n```'
        document = {
            "version": 1, "launch_status": "launched", "runtime_status": "completed",
            "delivery_status": "verified", "reviewer_id": "child", "response": response,
            "error": None,
        }
        path.write_text(json.dumps(document), encoding="utf-8")
        (sandbox / REVIEWER_TELEMETRY_FILENAME).write_text("{}", encoding="utf-8")
        direct = direct_reviewer_evidence(slot)
        telemetry = {"status": "verified", "subagent_id": "child", "status_detail": "completed"}
        assert direct is not None and direct["response"] == response
        assert direct_delivery_evidence(direct, telemetry)["status"] == "verified"
        assert reviewer_response_format(response) == "invalid_json"
        for change in (
            {"subagent_id": "other"}, {"status": "missing"}, {"status_detail": "running"},
        ):
            assert direct_delivery_evidence(direct, {**telemetry, **change})["status"] == "unverified"
        for change in (
            {"reviewer_id": None}, {"response": None}, {"runtime_status": "timeout"},
            {"telemetry_colocated": False},
            {"launch_status": "failed"}, {"delivery_status": "unverified"},
        ):
            assert direct_delivery_evidence({**direct, **change}, telemetry)["status"] == "unverified"
        path.write_text('{"version":1}', encoding="utf-8")
        assert direct_reviewer_evidence(slot)["artifact_status"] == "invalid"
        path.write_text('{', encoding="utf-8")
        assert direct_reviewer_evidence(slot)["artifact_status"] == "unreadable"
        (slot / DIRECT_REVIEWER_FILENAME).write_text(json.dumps(document), encoding="utf-8")
        assert direct_reviewer_evidence(slot)["artifact_status"] == "ambiguous"

    base = {
        "case_id": CASE_IDS[0], "repeat": 0, "status": "reviewer_format_failure",
        "reviewer_status": "format_failure", "reviewer_telemetry_status": "verified",
        "reviewer_cost_usd": 0.5, "reviewer_usage": "unavailable",
        "latency_reviewer_seconds": 1, "judge_classifications": [f"TP:{CASE_IDS[0]}"],
        "reviewer_verdict": "unreported", "score": 1.0, "provider_error": False,
        "harness_error": False, "judge_status": "judged", "attempt_seconds": 1,
    }
    summary = summarize([base], [CASE_IDS[0]])
    assert base["score"] == 1.0 and base["judge_status"] == "judged"
    assert summary["eligible"] == 0 and summary["reviewer_format_failures"] == 1
    assert summary["classification"]["full_review"]["recall_planned_denominator"] == 1
    assert summary["classification"]["full_review"]["tp"] == 0


def _test_identity_mismatch() -> None:
    requested = "vercel-ai-gateway/mistral/mistral-large-4:low"
    assert not identity_mismatch("mistral/mistral-large-4", requested)
    assert identity_mismatch("zai/glm-5.3", requested)
    assert identity_mismatch("mistral/mistral-large-4:high", requested)
    assert identity_mismatch("mistral/mistral-large-3", requested)
    go_requested = "opencode-go/deepseek-v4-pro:high"
    assert not identity_mismatch("opencode-go/deepseek-v4-pro:high", go_requested)
    assert identity_mismatch("vercel-ai-gateway/deepseek/deepseek-v4-pro:high", go_requested)


def _test_evidence_gate_and_error_causes() -> None:
    metered = {"requires_usd": True, "telemetry_valid": True, "usage_valid": True}
    assert evidence_gate(True, True, **metered)["valid"] is True
    incomplete = evidence_gate(None, True, **metered)
    assert incomplete["valid"] is False and incomplete["reasons"]
    unpriced = evidence_gate(True, False, **metered)
    assert unpriced["valid"] is False
    subscription = {**metered, "requires_usd": False}
    valid = evidence_gate(True, False, **subscription)
    assert valid["valid"] is True and valid["cost_comparison_valid"] is False
    for missing in ("telemetry_valid", "usage_valid"):
        assert evidence_gate(True, False, **{**subscription, missing: False})["valid"] is False

    task = {
        "error_message": "omp turn failed: bootstrap exited 1",
        "error_details": {
            "error_category": "agent_crash",
            "component": "orchestrator.iteration_1",
            "agent_name": "omp",
            "attempt_number": 1,
            "agent_stderr": "x" * 1500 + "\nlast line\n",
        },
    }
    error = attempt_error(task, None)
    assert error is not None
    assert error["message"].startswith("omp turn failed")
    assert error["category"] == "agent_crash"
    assert error["component"] == "orchestrator.iteration_1"
    assert error["agent"] == "omp"
    assert error["attempt"] == 1
    assert len(error["stderr_tail"]) == MAX_ERROR_TEXT_CHARS
    assert error["stderr_tail"].endswith("last line")
    assert attempt_error({}, None) is None

    row = {"error_message": "row message", "error_details": {"error_category": "timeout"}}
    row_error = attempt_error({}, row)
    assert row_error is not None
    assert row_error["message"] == "row message"
    assert row_error["category"] == "timeout"
    assert bounded_error_text("open /tmp/secret/file failed") == "open <path> failed"
    assert bounded_error_text("GET https://ai-gateway.vercel.sh/v1/models") == (
        "GET https://ai-gateway.vercel.sh/v1/models"
    )

    base = {
        "repeat": 0,
        "status": "harness_error",
        "reviewer_status": "harness_error",
        "reviewer_telemetry_status": "missing",
        "reviewer_cost_usd": "unavailable",
        "reviewer_usage": "unavailable",
        "latency_reviewer_seconds": "unavailable",
        "judge_classifications": [],
        "reviewer_verdict": "unreported",
        "score": "unavailable",
        "provider_error": False,
        "harness_error": True,
        "judge_status": "unavailable",
        "attempt_seconds": None,
    }
    entries = [
        dict(base, case_id=case, error=error)
        for case in CASE_IDS[:2]
    ] + [
        dict(
            base,
            case_id=CASE_IDS[2],
            error=attempt_error({}, {"error_message": "other", "error_details": {"error_category": "timeout"}}),
        )
    ]
    summary = summarize(entries, CASE_IDS[:3])
    top = summary["error_causes"][0]
    assert top["category"] == "agent_crash"
    assert top["component"] == "orchestrator.iteration_1"
    assert top["count"] == 2
    assert top["example"].startswith("omp turn failed")


def _run_self_tests() -> None:
    _test_direct_reviewer_evidence()
    _test_reviewer_telemetry()
    _test_identity_mismatch()
    _test_delivery_and_cost_summary()
    _test_evidence_gate_and_error_causes()


def parser() -> argparse.ArgumentParser:
    """Build the reviewer evidence collector's command-line parser."""
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--arm", required=True, help="explicit measured arm label")
    p.add_argument("--experiment", type=Path, required=True, help="frozen experiment YAML")
    p.add_argument("--run-dir", type=Path, action="append", required=True, help="one coder_eval run directory; repeat for distinct run attempts")
    p.add_argument("--record", type=Path, action="append", help="record path for each --run-dir, in matching order")
    p.add_argument("--repeats", type=int, required=True, help="planned repeats per case per run")
    p.add_argument("--case", action="append", help="planned case id; default is the frozen eight-case suite")
    p.add_argument(
        "--replace-smoke-case", choices=SMOKE_CASE_IDS,
        help="use two --run-dir arguments: the original smoke, then the one-case replacement",
    )
    p.add_argument("--variant", default="reviewer")
    p.add_argument("--provenance", type=Path, default=Path("evals/provenance"), help="directory containing evals-record outputs")
    p.add_argument("--output", type=Path, required=True, help="supplementary JSON output path")
    p.add_argument(
        "--allow-invalid",
        action="store_true",
        help="write an invalid record and exit 0; only for regenerating historical evidence",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    """Collect bounded evidence and write the supplementary JSON artifact."""
    args = parser().parse_args(argv)
    if args.repeats < 1:
        raise SystemExit("--repeats must be positive")
    if args.record is not None and len(args.record) != len(args.run_dir):
        raise SystemExit("pass exactly one --record per --run-dir")
    try:
        _run_self_tests()
    except AssertionError as exc:
        print(f"error: collector self-test failed: {exc}", file=sys.stderr)
        return 2
    try:
        result = build(args)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(args.output)
    gate = result["gate"]
    if gate["valid"]:
        return 0
    for reason in gate["reasons"]:
        print(f"gate: {reason}", file=sys.stderr)
    if args.allow_invalid:
        print(
            f"warning: {args.output} written with gate.valid=false (--allow-invalid)",
            file=sys.stderr,
        )
        return 0
    print(
        f"error: evidence gate failed; {args.output} is not a valid record "
        "(use --allow-invalid only to regenerate history)",
        file=sys.stderr,
    )
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
