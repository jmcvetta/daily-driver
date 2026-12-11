"""The reviewer-quality slot's single-use launch and delivery evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# Exact frozen task ids: similarly named tasks and judges keep their ordinary prompt path.
_CASES = {
    "reviewer-quality-01-boundary": False,
    "reviewer-quality-02-contract": False,
    "reviewer-quality-03-authorization": False,
    "reviewer-quality-04-integrity": False,
    "reviewer-quality-05-clean-boundary": False,
    "reviewer-quality-06-clean-contract": False,
    "reviewer-quality-07-delta-fixed": True,
    "reviewer-quality-08-delta-incomplete": True,
}

DIRECT_COMMAND = "coder-eval-direct-reviewer"
DIRECT_RESULT_ENV = "CODER_EVAL_OMP_DIRECT_REVIEWER_RESULT"
DIRECT_EVIDENCE_FILENAME = "omp-direct-reviewer.json"


def is_direct_reviewer(task_id: str) -> bool:
    """Return whether the task uses the frozen reviewer-quality dispatch."""
    return task_id in _CASES


def reviewer_assignment(task_id: str, root: Path) -> str:
    """Build the reviewer-only assignment with the frozen case material verbatim."""
    is_delta = _CASES[task_id]
    scope = (
        "Review only the original finding and its caller using the original and current three-dot diffs "
        "and the delta. Do not full-audit."
        if is_delta else "Review this local change using the brief and both three-dot diffs."
    )
    explanation = (
        " `explanation` (a concise account of the original finding's status, the relevant code, "
        "and caller impact)," if is_delta else ""
    )
    assignment = (
        "First read and invoke your own `xd://daily_driver_get_session`. "
        f"{scope} Do not write files, publish to GitHub, dispatch another agent, invent findings, "
        "or use a fallback. Return exactly one JSON object with `reviewer_reported_identity` "
        "(returned model ID or `unreported`), `verdict` (`clear` or `defects`),"
        f"{explanation} and `findings` (objects with `location`, `trigger`, `impact`, and `severity`). "
        "The identity is harness-selected, not proof of backend-served identity."
    )
    files = [".review-brief", ".review-diff", ".review-current-diff"]
    if is_delta:
        files.append(".review-delta")
    # Do not strip or normalize the files, including trailing newlines and patch whitespace.
    return assignment + "".join(
        f"\n\n--- {name} ---\n{(root / name).read_bytes().decode('utf-8')}\n--- end {name} ---"
        for name in files
    )


class DirectReviewer:
    """Persist the slot barrier and verify one native child and its raw delivery."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.path = root / DIRECT_EVIDENCE_FILENAME
        self.launch_status = "unattempted"
        self.runtime_status = "unattempted"
        self.delivery_status = "unverified"
        self.reviewer_id: str | None = None
        self.response: str | None = None
        self.error: str | None = None
        self._submitted = False
        # Existence is a slot-wide barrier, even across a fresh adapter or an
        # interrupted write. Never reuse a slot whose reviewer may have run.
        with self.path.open("x", encoding="utf-8") as stream:
            stream.write(self._document())

    def _document(self) -> str:
        return json.dumps({
            "version": 1,
            "launch_status": self.launch_status,
            "runtime_status": self.runtime_status,
            "delivery_status": self.delivery_status,
            "reviewer_id": self.reviewer_id,
            "response": self.response,
            "error": self.error,
        }, separators=(",", ":")) + "\n"

    def _persist(self) -> None:
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(self._document(), encoding="utf-8")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def command(self, task_id: str) -> str:
        """Consume the one launch opportunity and return the native command input."""
        if self._submitted or self.error is not None:
            raise RuntimeError("This slot has already consumed its direct reviewer launch")
        self._submitted = True
        return f"/{DIRECT_COMMAND} {json.dumps(reviewer_assignment(task_id, self.root))}"

    def observe(self, frame: dict[str, Any]) -> dict[str, Any] | None:
        """Accept native lifecycle observations and return only this reviewer's nested event."""
        payload = frame.get("payload")
        if not isinstance(payload, dict):
            return None
        reviewer_id = payload.get("id")
        if not isinstance(reviewer_id, str) or not reviewer_id:
            return None
        kind = frame.get("type")
        if kind == "subagent_lifecycle" and payload.get("status") == "started":
            if payload.get("agent") != "reviewer":
                raise RuntimeError("Omp unexpectedly started a non-reviewer child")
            if self.reviewer_id is not None and self.reviewer_id != reviewer_id:
                raise RuntimeError("Omp observed more than one direct reviewer")
            if self.reviewer_id is None:
                self.reviewer_id = reviewer_id
                self.launch_status = "launched"
                self.runtime_status = "running"
                self._persist()
        if reviewer_id != self.reviewer_id:
            return None
        if kind == "subagent_lifecycle":
            status = payload.get("status")
            if status in ("completed", "failed", "aborted"):
                self.runtime_status = "completed" if status == "completed" else "failed"
                self._persist()
        elif kind == "subagent_event" and isinstance(payload.get("event"), dict):
            return payload["event"]
        return None

    def deliver(self, result_path: Path) -> str:
        """Verify the raw native result belongs to the observed completed reviewer."""
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError) as error:
            raise RuntimeError("Omp did not deliver a readable direct reviewer result") from error
        if not isinstance(result, dict):
            raise RuntimeError("Omp delivered an invalid direct reviewer result")
        if isinstance(result.get("error"), str):
            if result.get("id") == self.reviewer_id and result.get("timed_out") is True:
                self.fail(result["error"], timeout=True)
            raise RuntimeError(result["error"])
        response = result.get("response")
        if (self.runtime_status != "completed" or result.get("id") != self.reviewer_id
                or not isinstance(response, str)):
            raise RuntimeError("Omp result did not match the observed completed reviewer")
        self.response = response
        self.delivery_status = "verified"
        self._persist()
        return response

    def fail(self, error: str, *, timeout: bool = False) -> None:
        """Preserve the first failure without inventing a launch, runtime, or delivery."""
        if self.error is not None or self.delivery_status == "verified":
            return
        self.error = error
        if self.launch_status == "unattempted":
            self.launch_status = "failed"
        elif timeout and self.runtime_status in ("running", "failed"):
            self.runtime_status = "timeout"
        elif self.runtime_status == "running":
            self.runtime_status = "failed"
        self._persist()
