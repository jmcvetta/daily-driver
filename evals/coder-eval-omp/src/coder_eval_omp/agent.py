"""The `omp` agent kind: one long-lived `omp --mode rpc` process per task.

`coder_eval`'s OpenCode agent is the template — a CLI driven as a subprocess
over a newline-delimited JSON stream — and the one structural difference is
session continuity. OpenCode invokes its CLI once per turn and replays a
session id; Omp's RPC mode holds the session open, so this agent starts one
process in `start()` and writes a `prompt` command per turn into it. There is
no session id to replay, and a turn ends on the `agent_end` frame rather than
on process exit.

**Loading the plugin is not a skills mapping.** `0011` puts this repository's
constitution in `rules/*.md` behind Omp's rule provider and the session-title
and timer tools in `extensions/daily-driver.js`. Omp reads both from an
*installed* plugin's manifest, so `--plugin-dir` — which finds skills and
nothing else — would leave the constitution out of the treated arm and score
`tasks/constitution/*` zero for the wrong reason. This agent installs each
`plugins:` root with `omp plugin link` instead, which is the route
`scripts/check-omp-plugin.py` measures as loading the skills, the extension and
the manifest together.

**It installs into a throwaway Omp home**, built beside the task and discarded
with it. The laptop's own installed plugins therefore cannot reach the bare
arm, which is the isolation `coder_eval`'s Claude agent gets from
`setting_sources: []`. Provider configuration is the one thing that must come
from the real home, because a run needs a model: every file in the real
`~/.omp/agent/` is symlinked into the throwaway one, except the config this
agent writes itself.

What the frames mean is `rpc.py`'s, and it is pure so that it can be tested.
What is here is process lifecycle, the event protocol, and the recording of
what Omp actually loaded — which is the difference between a red arm and an
arm whose plugin never arrived.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, Literal, NoReturn

from pydantic import model_validator

from coder_eval.agent import Agent
from coder_eval.errors import AgentConfigError, AgentCrashError, TurnTimeoutError
from coder_eval.errors.categories import ErrorCategory, RETRY_CONFIG, RetryConfig
from coder_eval.models import (
    AgentState,
    ApiRoute,
    BaseAgentConfig,
    CommandTelemetry,
    ResultSummary,
    SystemPromptSemantics,
    TokenUsage,
    TurnRecord,
)
from coder_eval.streaming.callbacks import StreamCallback, safe_emit
from coder_eval.streaming.collector import EventCollector
from coder_eval.streaming.events import (
    AgentEndEvent,
    AgentEndStatus,
    AgentStartEvent,
    StreamEvent,
    TextChunkEvent,
    ToolEndEvent,
    ToolEndStatus,
    ToolStartEvent,
    TurnEndEvent,
    TurnEndStatus,
    TurnStartEvent,
)

from .direct_reviewer import (
    DIRECT_COMMAND,
    DIRECT_EVIDENCE_FILENAME,
    DIRECT_RESULT_ENV,
    DirectReviewer,
    is_direct_reviewer,
)
from .dispatch import EVIDENCE_FILENAME as DISPATCH_EVIDENCE_FILENAME
from .dispatch import EvidenceTooLarge, error_document, evidence_document, task_call_records
from .home import inherited_files, restrict_model_routes
from .pricing import UNREPORTED, cost_usd, price_key as price_selector
from .telemetry import EVIDENCE_FILENAME as REVIEWER_EVIDENCE_FILENAME
from .telemetry import ReviewerTelemetry, artifact_document
from .rpc import (
    AgentFinished,
    ExtensionFailed,
    Text,
    ToolFinished,
    ToolStarted,
    TurnFinished,
    TurnReducer,
    TurnStarted,
    model_commands,
)
from .launch import OMP_CONFIG, child_env, reject_tool_flags, rpc_argv
from .tools import ToolSelection, UnenforceableToolList, select_tools


if os.environ.get("CODER_EVAL_STOP_ON_PROVIDER_PUSHBACK") == "1":
    # The cohort runner checks each isolated attempt before dispatching another.
    for category in (ErrorCategory.AGENT_RATE_LIMIT, ErrorCategory.AGENT_API_ERROR):
        RETRY_CONFIG[category] = RetryConfig()

logger = logging.getLogger(__name__)

#: The kind string this agent registers under, and the value a task's
#: `agent: {type: omp}` carries.
AGENT_KIND = "omp"

# Grace between SIGTERM and SIGKILL when tearing the RPC process down.
_TERM_GRACE_SECONDS = 5.0

# SIGKILL is absent on Windows; SIGTERM is the honest fallback there.
_SIGKILL: signal.Signals = getattr(signal, "SIGKILL", signal.SIGTERM)

# How long to wait for the `ready` frame and for each startup command. Generous:
# it covers a cold start that walks the filesystem for skills, and a timeout
# that is too short is a red run nobody can reproduce.
_STARTUP_TIMEOUT_SECONDS = 180.0

# Bounds the whole post-settle subagent cancel, so a silent Omp cannot stretch a row past its budget.
_CANCEL_TIMEOUT_SECONDS = 30.0

# A single frame can carry a whole tool result, which blows past asyncio's
# default 64 KiB line cap and raises mid-stream, killing the read loop.
_STDOUT_LINE_LIMIT = 16 * 1024 * 1024

_RESULT_STATUS: dict[ToolEndStatus, str] = {
    ToolEndStatus.OK: "success",
    ToolEndStatus.ERROR: "error",
    ToolEndStatus.PERMISSION_DENIED: "error",
    ToolEndStatus.UNRESOLVED: "unknown",
}

#: File in each task sandbox that persists post-turn Omp protocol observations.
PROTOCOL_EVIDENCE_FILENAME = "omp-protocol-observations.json"

#: Version of the `omp_settlement_evidence` block in that file.
SETTLEMENT_EVIDENCE_VERSION = 1

#: Most `agent_end` observations kept per attempt; the rest only count as overflow.
MAX_AGENT_END_OBSERVATIONS = 16

#: Most attempt records kept per agent session; the rest only count as overflow.
MAX_ATTEMPT_RECORDS = 32

#: The fixed vocabulary of an attempt's `exit_reason`.
EXIT_REASONS = (
    "completed",
    "async_handoff",
    "stopped_early",
    "max_turns",
    "timeout",
    "eof",
    "no_recognized_frames",
    "provider_error",
    "no_usage",
    "exception",
    "cancelled",
    "evidence_write_failed",
)


#: Omp's chat model roles: the `section: "chat"` entries of `MODEL_ROLES` in
#: Omp's `src/config/model-roles.ts` (18.4.9). Each one left unset falls to
#: whatever the provider catalog offers, so helper calls and subagents would run
#: on a model the arm does not measure. The `kind` roles (image, web, speech,
#: dictation, judge) take other model kinds and are left alone.
OMP_CHAT_ROLES = ("default", "smol", "slow", "vision", "plan", "commit", "tiny", "memory", "task", "advisor")

#: The Omp provider id whose requests carry `providerOptions.gateway`.
VERCEL_GATEWAY_PROVIDER = "vercel-ai-gateway"

#: The shape of a Vercel upstream provider slug, the values its `only` accepts.
_UPSTREAM_SLUG = re.compile(r"[a-z0-9][a-z0-9._-]*")


def omp_config_text(model: str | None) -> str:
    """The throwaway home's `config.yml`: `OMP_CONFIG`, plus every chat role in
    `modelRoles` pinned to `model` when the arm names one. JSON flow style is
    valid YAML, so no YAML writer is needed."""
    if not model:
        return OMP_CONFIG
    roles = {role: model for role in OMP_CHAT_ROLES}
    return OMP_CONFIG + f"modelRoles: {json.dumps(roles, sort_keys=True)}\n"


class OmpAgentConfig(BaseAgentConfig):
    """Configuration for the `omp` agent kind.

    `model` is Omp's `provider/modelId` form (for example
    `anthropic/claude-sonnet-5`) and is applied with a `set_model` command once
    the session is up. Omitted, the session keeps whatever model the resolved
    Omp home defaults to.
    """

    type: Literal["omp"]  # type: ignore[assignment]

    binary: str = "omp"
    """The Omp executable, resolved on PATH unless an absolute path is given."""

    inherit_omp_home: bool = True
    """Symlink the real `~/.omp/agent/`'s provider files into the throwaway home.

    Only `models.yml`, `agent.db` (with its `-wal` and `-shm` siblings) and
    `secrets.yml` — the files `home.PROVIDER_FILES` lists. `mcp.json` and the
    instruction files (`AGENTS.md`, `SYSTEM.md`, `SYSTEM_TEMPLATE.md`,
    `PERSONALITY.md`, `RULES.md`) are left out on purpose: an inherited MCP
    server escapes `--tools`, and inherited instructions make the bare arm
    stop being bare in both arms.

    On by default, because a run needs a model and the provider configuration
    lives there. Off, the session starts from Omp's own defaults — useful only
    where the environment configures providers some other way, since Omp
    refuses to start a session with no model available at all.
    """

    require_token_telemetry: bool = True
    """Fail a turn that captured no token counts.

    The redacted Omp 18.4.3 capture shows a complete `usage` object on the
    assistant message repeated by both `message_end` and `agent_end`. A turn
    that produced an assistant reply without that usage has drifted from the
    captured protocol, so it fails instead of reporting zero tokens.
    """

    settle_on_async_handoff: bool = False
    """Settle the turn when Omp hands it to background workers, and cancel them.

    Omp ends the orchestrator's reply with a non-terminal `agent_end` carrying
    `awaitingAsyncWork: true` when only a background-job result can resume the
    session. Off, the turn keeps waiting for a terminal end, which a row that
    depends on a dispatched subagent's result needs. On, that frame settles the
    turn as COMPLETED after `cancel_subagent` stops every running subagent, so a
    row that grades only the orchestrator is not left to hit `turn_timeout`.
    """

    record_task_dispatches: bool = False
    """Write `omp-task-dispatches.json`, the evidence a dispatch grader reads.

    Off by default. On, every attempted `task` call is kept whole — arguments
    after their final update, outcome and raw result, retries included — and
    persisted atomically after the subject stops on every exit path. The normal
    telemetry is untouched.
    """

    record_reviewer_telemetry: bool = False
    """Write `omp-reviewer-telemetry.json` from Omp subagent event frames.

    Off by default. On, the adapter subscribes to subagent events, keeps each
    child's requested role route, resolved model and thinking level, per-
    assistant-message usage and duration, and the child's elapsed wall time,
    then prices the child's own messages. The artifact is written on every exit
    path; a missing artifact and a `.pending` guard both mean unavailable
    evidence, never zero.
    """

    vercel_gateway_only: list[str] | dict[str, list[str]] | None = None
    """Allowed upstream provider slugs for Vercel AI Gateway models.

    A list applies the same allowed upstreams to every named selector. A
    mapping names each selector it covers, which is how a reviewer arm pins
    the model behind `modelRoles.review`. A mapping requires a
    provider-qualified parent model. When that parent is itself a Vercel
    Gateway model, its selector must also be in the mapping; a non-Gateway
    parent is left alone while the mapped Gateway routes stay restricted.

    The adapter writes each allowlist into the throwaway home's `models.yml` as
    `providers.vercel-ai-gateway.modelOverrides.<model>.compat.
    vercelGatewayRouting.only`, which Omp sends as the request's
    `providerOptions.gateway.only`. An unavailable allowed upstream therefore
    fails instead of falling back to another provider, and a model id that
    begins with `deepseek/` is not evidence of which upstream served it.

    `None` leaves routing as the caller configured it. Every supplied mapping
    route must be a `vercel-ai-gateway/<model>` selector and every allowlist
    must be non-empty and hold provider slugs; anything else is refused rather
    than silently running unrestricted.
    """

    @model_validator(mode="after")
    def _check_vercel_gateway_only(self) -> "OmpAgentConfig":
        """Refuse a route restriction the adapter could not enforce exactly."""
        restriction = self.vercel_gateway_only
        if restriction is None:
            return self
        if isinstance(restriction, dict):
            if not restriction:
                raise ValueError(
                    "vercel_gateway_only must name at least one model route; omit it to leave routing unrestricted"
                )
            routes = list(restriction.items())
            parent_model = self.model
            if (
                not isinstance(parent_model, str)
                or any(not part for part in parent_model.split("/"))
                or "/" not in parent_model
            ):
                raise ValueError(
                    "vercel_gateway_only mapping requires a provider-qualified parent model"
                )
            parent = model_commands(parent_model)[0]
            if parent.get("provider") == VERCEL_GATEWAY_PROVIDER:
                if not parent.get("modelId"):
                    raise ValueError(
                        f"vercel_gateway_only requires model to be a "
                        f"{VERCEL_GATEWAY_PROVIDER}/<model> selector"
                    )
                parent_key = f"{parent['provider']}/{parent['modelId']}"
                selected = {price_selector(key) for key, _ in routes}
                if price_selector(parent_model) not in selected:
                    raise ValueError(
                        "vercel_gateway_only mapping must restrict the parent model "
                        f"{parent_key!r} as well as every role route"
                    )
        else:
            if not restriction:
                raise ValueError(
                    "vercel_gateway_only must name at least one upstream provider; "
                    "omit it to leave routing unrestricted"
                )
            routes = [(self.model or "", restriction)]
            parent = model_commands(self.model or "")[0]
            if parent.get("provider") != VERCEL_GATEWAY_PROVIDER or not parent.get("modelId"):
                raise ValueError(
                    "vercel_gateway_only requires model to be a "
                    f"{VERCEL_GATEWAY_PROVIDER}/<model> selector"
                )
        for selector, upstreams in routes:
            selection = model_commands(selector)[0] if selector else {}
            if selection.get("provider") != VERCEL_GATEWAY_PROVIDER or not selection.get("modelId"):
                raise ValueError(
                    f"vercel_gateway_only route {selector!r} is not a "
                    f"{VERCEL_GATEWAY_PROVIDER}/<model> selector"
                )
            if not isinstance(upstreams, list) or not upstreams:
                raise ValueError(
                    f"vercel_gateway_only route {selector!r} must name at least one upstream provider"
                )
            for slug in upstreams:
                if not isinstance(slug, str) or not _UPSTREAM_SLUG.fullmatch(slug):
                    raise ValueError(f"vercel_gateway_only entry {slug!r} is not a provider slug")
        return self

    extra_args: list[str] = []
    """Arguments appended to the `omp --mode rpc` command line, verbatim.

    A tool flag here fails the task: tools are granted through the row's
    `allowed_tools`, which the eval guard reads as well.
    """


class OmpAgent(Agent[OmpAgentConfig]):
    """Runs `omp --mode rpc` as one subprocess per task, one prompt per turn."""

    # The turn loop polls `should_stop` at every frame boundary and honors it by
    # aborting the in-flight prompt.
    supports_cooperative_stop: ClassVar[bool] = True

    # Omp takes no system-prompt argument in RPC mode, so `system_prompt` is not
    # honored and the honest regime is the base's "unknown". Declared rather
    # than left unset, so the run marker is a decision.
    system_prompt_semantics: ClassVar[SystemPromptSemantics] = "unknown"

    def __init__(
        self,
        config: OmpAgentConfig,
        route: ApiRoute | None = None,
        *,
        task_id: str = "unknown",
    ) -> None:
        """Every parameter the factory can pass is declared, never absorbed.

        `create_agent` calls `agent_class(config, route=route, **kwargs)` through
        a cast, so nothing checks the call site; a `**_` sink would mean nothing
        checked it at runtime either. `route` is accepted for factory parity and
        is unused — Omp owns its own provider configuration.
        """
        self.config = config
        self.route = route
        self.task_id = task_id
        self.working_directory: str | None = None
        self._env_path_prepend: list[str] = []
        self._process: asyncio.subprocess.Process | None = None
        self._home: tempfile.TemporaryDirectory[str] | None = None
        self._request_id = 0
        self._session_id: str | None = None
        self._effective_model: str | None = None
        self._effective_thinking: str | None = None
        self._loaded_commands: list[str] = []
        self._loaded_skills: list[str] = []
        self._linked_plugins: list[str] = []
        self._extension_errors: list[str] = []
        self._argument_keys_seen: set[str] = set()
        self._cancelled_subagents: list[str] = []
        self._dispatch_calls: list[dict[str, Any]] = []
        self._dispatch_guard: Path | None = None
        self._reviewer: ReviewerTelemetry | None = None
        self._reviewer_attempts: list[dict[str, Any]] = []
        self._reviewer_guard: Path | None = None
        self._direct_reviewer: DirectReviewer | None = None
        self._direct_result: Path | None = None
        self._parent_thinking_level: str | None = None
        self._attempts: list[dict[str, Any]] = []
        self._attempt_overflow = 0
        self._attempt: dict[str, Any] | None = None
        self._attempt_started_at = 0.0
        self._v2_subject_started_at: float | None = None
        self._v2_turn_starts = 0
        self._usage_keys_seen: set[str] = set()
        self._tools = ToolSelection(tools=(), read_for_skill=False, webfetch_via_read=False)
        self._state = AgentState.WORKING

    # --- lifecycle ---------------------------------------------------------

    async def start(
        self,
        working_directory: str,
        *,
        env_path_prepend: list[str] | None = None,
        plugin_tools_dir: str | None = None,
    ) -> None:
        """Build the Omp home, install the plugins, and open the RPC session.

        `plugin_tools_dir` is UiPath's CLI pin and has no Omp equivalent; it is
        accepted and ignored.
        """
        if is_direct_reviewer(self.task_id):
            try:
                self._direct_reviewer = DirectReviewer(Path(working_directory))
            except FileExistsError as error:
                raise AgentConfigError("This slot already has direct reviewer evidence; refusing to relaunch") from error

        binary = shutil.which(self.config.binary) or (
            self.config.binary if Path(self.config.binary).is_absolute() else None
        )
        if binary is None:
            message = (
                f"The {self.config.binary!r} binary was not found on PATH. "
                "Install Omp with `curl -fsSL https://omp.sh/install | sh`."
            )
            self._fail_direct_reviewer(message)
            raise RuntimeError(message)

        # Before anything is built: a list this arm cannot enforce fails the
        # task here, rather than after a run with every tool on.
        try:
            self._tools = select_tools(self.config.allowed_tools, self.config.disallowed_tools)
            reject_tool_flags(self.config.extra_args)
        except UnenforceableToolList as error:
            # Not retryable: the same row fails the same way every attempt.
            self._fail_direct_reviewer(str(error))
            raise AgentConfigError(str(error)) from error
        if self._tools.read_for_skill:
            # The one place a row's list is not met exactly. Omp engages a
            # skill by reading `skill://<name>`, so `Skill` needs `read`.
            logger.warning(
                "omp: `read` is on for Skill although the row does not allow Read; "
                "a Read of skills/<name>/SKILL.md can still happen on this arm."
            )

        unenforced = [field for field in ("system_prompt", "system_prompt_file") if getattr(self.config, field, None)]
        if unenforced:
            # Said out loud once per task rather than left to be discovered
            # from a report: Omp's RPC mode takes no system-prompt argument.
            logger.warning(
                "omp: %s set but NOT enforced — Omp's RPC mode has no equivalent knob, so the run is "
                "unconstrained by them; do not read them as a boundary.",
                ", ".join(unenforced),
            )

        self.working_directory = working_directory
        self._env_path_prepend = list(env_path_prepend or [])
        self._home = tempfile.TemporaryDirectory(prefix="coder-eval-omp-")
        home = Path(self._home.name)
        try:
            self._prepare_home(home)
            await self._link_plugins(binary, home)
            await self._spawn(binary, home)
            if self._direct_reviewer is None:
                await self._apply_model()
            await self._record_what_loaded()
            await self._subscribe_reviewer_events()
        except Exception as error:
            self._fail_direct_reviewer(str(error))
            # A half-built session must not survive the failure. `coder_eval`
            # retries a start that raises, so an RPC process left running here
            # is one orphan per attempt — each holding a session, a model
            # connection and a throwaway home.
            await self.kill()
            if self._home is not None:
                with contextlib.suppress(OSError):
                    self._home.cleanup()
                self._home = None
            self._state = AgentState.ERROR
            raise
        self._state = AgentState.WORKING

    async def stop(self) -> None:
        """Close stdin — Omp's documented shutdown — then kill whatever is left."""
        proc = self._process
        if proc is not None and proc.returncode is None and proc.stdin is not None:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError, ValueError):
                proc.stdin.close()
            with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=_TERM_GRACE_SECONDS)
        await self.kill()
        if self._home is not None:
            with contextlib.suppress(OSError):
                self._home.cleanup()
            self._home = None
        self._mark_stopped()

    async def kill(self) -> None:
        proc = self._process
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
            with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=_TERM_GRACE_SECONDS)
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()

    def kill_sync(self) -> None:
        """SIGKILL the RPC process from the watchdog thread, which cannot await."""
        proc = self._process
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(proc.pid, _SIGKILL)

    def get_environment_info(self) -> dict[str, Any]:
        """What the arm loaded, recorded per task so a report can be audited.

        Issue #173's third acceptance criterion: a red arm must be
        distinguishable from an arm whose plugin never loaded. These fields are
        how. `omp_skills_loaded` is read back from the running session's own
        command registry, not from the directory that was handed to it.
        """
        info: dict[str, Any] = {
            **super().get_environment_info(),
            "omp_model": self.config.model,
            "omp_effective_model": self._effective_model or "unreported",
            "omp_effective_thinking": self._effective_thinking or "unreported",
            "omp_linked_plugins": list(self._linked_plugins),
            "omp_skills_loaded": list(self._loaded_skills),
            "omp_extension_errors": list(self._extension_errors),
            "omp_tools": list(self._tools.tools),
        }
        if self._direct_reviewer is not None:
            info["omp_direct_reviewer"] = True
        if self._session_id:
            info["omp_session_id"] = self._session_id
        if self._parent_thinking_level:
            info["omp_thinking_level"] = self._parent_thinking_level
        return info

    def _write_protocol_evidence(self) -> None:
        """Atomically persist the observed RPC keys and settlement summaries."""
        if self.working_directory is None:
            raise RuntimeError("OmpAgent.start() must be called before recording protocol evidence")

        evidence: dict[str, Any] = {
            "omp_argument_keys_seen": sorted(self._argument_keys_seen),
            "omp_usage_keys_seen": sorted(self._usage_keys_seen),
            "omp_settlement_evidence": {
                "version": SETTLEMENT_EVIDENCE_VERSION,
                "attempts": [dict(attempt) for attempt in self._attempts],
                "attempts_overflow": self._attempt_overflow,
            },
        }
        if self._cancelled_subagents:
            evidence["omp_cancelled_subagents"] = list(self._cancelled_subagents)
        destination = Path(self.working_directory) / PROTOCOL_EVIDENCE_FILENAME
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(
                json.dumps(evidence, separators=(",", ":"), sort_keys=True) + "\n",
                encoding="utf-8",
            )
            temporary.replace(destination)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()

    def _open_attempt(self, started_at: float) -> dict[str, Any]:
        """Start this attempt's settlement summary; earlier attempts stay as they were."""
        attempt: dict[str, Any] = {
            "attempt": len(self._attempts) + self._attempt_overflow + 1,
            "iteration": self._iteration,
            "exit_reason": None,
            "elapsed_seconds": None,
            "recognized_frames": 0,
            "last_recognized_frame": None,
            "pending_tools_at_exit": None,
            "agent_end": {
                "total": 0,
                "terminal": 0,
                "nonterminal": 0,
                "awaiting_async_work": 0,
                "overflow": 0,
                "recent": [],
            },
            "async_settlement": {"enabled": self.config.settle_on_async_handoff, "taken": False},
            "cancellation": {"succeeded": 0, "failed": 0, "timed_out": 0},
        }
        if len(self._attempts) >= MAX_ATTEMPT_RECORDS:
            self._attempts.pop(0)
            self._attempt_overflow += 1
        self._attempts.append(attempt)
        self._attempt = attempt
        self._attempt_started_at = started_at
        return attempt

    def _persist_attempt(self, attempt: dict[str, Any], reducer: TurnReducer) -> None:
        """Fold the reducer's state into the attempt and the session unions, then write."""
        self._argument_keys_seen.update(reducer.argument_keys_seen)
        self._usage_keys_seen.update(reducer.usage_keys_seen)
        attempt["recognized_frames"] = reducer.recognized
        attempt["last_recognized_frame"] = reducer.last_recognized_kind
        attempt["elapsed_seconds"] = round(time.monotonic() - self._attempt_started_at, 3)
        if attempt["exit_reason"] is None:
            attempt["exit_reason"] = "exception"
        self._write_protocol_evidence()

    def _note_agent_end(self, attempt: dict[str, Any], action: AgentFinished) -> None:
        """Count one `agent_end`, keeping only the most recent observations."""
        ends = attempt["agent_end"]
        ends["total"] += 1
        ends["terminal" if action.terminal else "nonterminal"] += 1
        if action.awaiting_async_work:
            ends["awaiting_async_work"] += 1
        if len(ends["recent"]) >= MAX_AGENT_END_OBSERVATIONS:
            ends["recent"].pop(0)
            ends["overflow"] += 1
        ends["recent"].append(
            {
                "offset_seconds": round(time.monotonic() - self._attempt_started_at, 3),
                "is_terminal": action.is_terminal_field,
                "awaiting_async_work": action.awaiting_async_work_field,
            }
        )

    def _set_exit_reason(self, reason: str) -> None:
        """Record why the current attempt ended; the first reason given wins."""
        if reason not in EXIT_REASONS:
            raise ValueError(f"unknown exit reason {reason!r}")
        if self._attempt is not None and self._attempt["exit_reason"] is None:
            self._attempt["exit_reason"] = reason

    def _begin_dispatch_evidence(self) -> None:
        """Block grading before the subject can produce unrecorded task calls."""
        if not self.config.record_task_dispatches or self.working_directory is None:
            return
        if self._dispatch_guard is not None:
            raise RuntimeError("a previous task-dispatch evidence update did not finish")
        guard = Path(self.working_directory) / f"{DISPATCH_EVIDENCE_FILENAME}.pending"
        # Exclusive creation also rejects an interrupted prior adapter. Its
        # calls may be lost, so a fresh adapter must not seal over that gap.
        guard.mkdir()
        self._dispatch_guard = guard

    def _record_task_dispatches(self, reducer: TurnReducer, attempt: int, iteration: int) -> None:
        """Publish all attempted calls atomically, then allow grading.

        The guard was created before the prompt. Any failure or interruption
        leaves it in place, even if writing a diagnostic is impossible.
        """
        if not self.config.record_task_dispatches or self.working_directory is None:
            return
        if self._dispatch_guard is None:
            raise RuntimeError("task-dispatch evidence was not guarded before the prompt")
        reducer.close_open_tools()
        self._dispatch_calls.extend(
            task_call_records(reducer.tool_calls, attempt=attempt, iteration=iteration)
        )
        try:
            text = evidence_document(self._dispatch_calls)
        except EvidenceTooLarge as error:
            logger.error("omp: %s", error)
            text = error_document(str(error))
        destination = Path(self.working_directory) / DISPATCH_EVIDENCE_FILENAME
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(destination)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()
        # This is the commit point. Failure keeps even a complete artifact
        # non-passing; no fallback write is needed.
        self._dispatch_guard.rmdir()
        self._dispatch_guard = None

    def _begin_reviewer_evidence(self) -> None:
        """Open this attempt's child-telemetry guard before the prompt."""
        if not (self.config.record_reviewer_telemetry or self._direct_reviewer) or self.working_directory is None:
            return
        if self._reviewer_guard is not None:
            raise RuntimeError("a previous reviewer-telemetry update did not finish")
        guard = Path(self.working_directory) / f"{REVIEWER_EVIDENCE_FILENAME}.pending"
        # Exclusive creation rejects an interrupted prior adapter: its child
        # frames may be lost, and a fresh adapter must not seal over that gap.
        guard.mkdir()
        self._reviewer_guard = guard
        self._reviewer = ReviewerTelemetry()

    def _record_reviewer_telemetry(self, attempt: int, iteration: int) -> None:
        """Append this attempt's subagent evidence, publish it, then clear the guard.

        A failure leaves the guard in place and is logged by the caller. The
        collector treats the guard and a missing file alike: usage and cost are
        unavailable, never the parent's aggregate and never zero.
        """
        if not (self.config.record_reviewer_telemetry or self._direct_reviewer) or self.working_directory is None:
            return
        if self._reviewer_guard is None or self._reviewer is None:
            raise RuntimeError("reviewer telemetry was not guarded before the prompt")
        destination = Path(self.working_directory) / REVIEWER_EVIDENCE_FILENAME
        self._reviewer_attempts.append(
            self._reviewer.document(attempt, iteration, None if self._direct_reviewer else self.config.model)
        )
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(
                artifact_document(self._reviewer_attempts, complete=True), encoding="utf-8"
            )
            temporary.replace(destination)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()
        self._reviewer_guard.rmdir()
        self._reviewer_guard = None
        self._reviewer = None

    def _fail_direct_reviewer(self, error: str, *, timeout: bool = False) -> None:
        if self._direct_reviewer is not None:
            try:
                self._direct_reviewer.fail(error, timeout=timeout)
            except OSError as failure:
                logger.error("omp: could not write %s: %s", DIRECT_EVIDENCE_FILENAME, failure)

    # --- the turn ----------------------------------------------------------

    async def communicate(
        self,
        user_input: str,
        *,
        stream_callback: StreamCallback | None = None,
        timeout: float | None = None,
        max_turns: int | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> TurnRecord:
        proc = self._process
        if proc is None or self.working_directory is None:
            raise RuntimeError("OmpAgent.start() must be called before communicate()")

        direct = self._direct_reviewer
        prompt = user_input
        if direct is not None:
            try:
                prompt = direct.command(self.task_id)
            except (OSError, UnicodeError) as error:
                self._fail_direct_reviewer(str(error))
                raise AgentConfigError(str(error)) from error
            except RuntimeError as error:
                raise AgentConfigError(str(error)) from error
        model = None if direct is not None else self.config.model
        self._begin_dispatch_evidence()
        self._begin_reviewer_evidence()
        self._begin_turn()
        collector = EventCollector()
        reducer = TurnReducer()
        started_at = time.monotonic()
        v2_limits = os.environ.get("CODER_EVAL_BENCHMARK_V2") == "1"
        if v2_limits and self._v2_subject_started_at is None:
            self._v2_subject_started_at = started_at
        attempt = self._open_attempt(started_at)
        open_tools: dict[str, CommandTelemetry] = {}
        sequence = 0
        current_turn_id = ""
        finalized = [False]
        evidence_written = [False]
        max_turns_exhausted = False
        stopped_early = False
        async_handoff = False

        def emit(event: StreamEvent) -> None:
            collector.on_event(event)
            if stream_callback is not None:
                safe_emit(stream_callback, event)

        def finalize(
            status: AgentEndStatus,
            *,
            crashed: bool = False,
            crash_reason: str | None = None,
        ) -> None:
            """Close the orphans and emit the one terminal event.

            Idempotent: the protocol allows exactly one `AgentEndEvent` per
            `communicate()`, and a late failure must not emit a second.
            """
            if finalized[0]:
                return
            finalized[0] = True
            attempt["pending_tools_at_exit"] = len(reducer.open_tools)
            for closed in reducer.close_open_tools():
                _emit_tool_end(emit, self.task_id, current_turn_id, open_tools, closed)
            if current_turn_id:
                emit(
                    TurnEndEvent(
                        task_id=self.task_id,
                        turn_id=current_turn_id,
                        status=TurnEndStatus(status.value),
                        tokens=None,
                    )
                )
            if model:
                # Per-message, because prompt tiers and peak-hour windows are
                # properties of each request; the aggregate token counts in the
                # record cannot recover them.
                cost = cost_usd(model, reducer.price_messages)
            else:
                cost = UNREPORTED
            emit(
                AgentEndEvent(
                    task_id=self.task_id,
                    status=status,
                    usage=TokenUsage(**reducer.usage, total_cost_usd=cost if isinstance(cost, float) else None),
                    iteration=self._iteration,
                    user_input=user_input,
                    agent_output=(direct.response or "") if direct is not None else reducer.agent_output(is_error=crashed),
                    model_used=model,
                    assistant_turn_count=reducer.turn_count,
                    num_turns=reducer.turn_count,
                    max_turns_exhausted=max_turns_exhausted,
                    result_summary=ResultSummary(
                        is_error=crashed,
                        subtype=status.value,
                        result=crash_reason or reducer.error_message,
                    ),
                    crashed=crashed,
                    crash_reason=crash_reason,
                    duration_seconds=time.monotonic() - started_at,
                )
            )

        emit(
            AgentStartEvent(
                task_id=self.task_id,
                prompt=prompt,
                iteration=self._iteration,
                model=model,
            )
        )

        if v2_limits and timeout is not None:
            assert self._v2_subject_started_at is not None
            deadline = self._v2_subject_started_at + timeout
        else:
            deadline = None if timeout is None else time.monotonic() + timeout
        try:
            request_id = self._next_request_id()
            command = {"id": request_id, "type": "prompt", "message": prompt}
            if direct is None:
                await self._send(command)
            else:
                try:
                    remaining = None if deadline is None else deadline - time.monotonic()
                    await asyncio.wait_for(self._send(command), timeout=remaining)
                except TimeoutError:
                    await self._timeout_turn(finalize, collector, timeout or 0.0)

            def dispatch(action: Any) -> bool:
                """Emit one reducer action as a stream event.

                Shared by the live loop and the abort settle, so a frame that
                lands after a stop is recorded exactly as one that lands before
                it. Returns True only for a terminal `AgentFinished`.
                """
                nonlocal sequence, current_turn_id, async_handoff
                if isinstance(action, AgentFinished):
                    self._note_agent_end(attempt, action)
                if isinstance(action, Text):
                    emit(
                        TextChunkEvent(
                            task_id=self.task_id,
                            turn_id=current_turn_id,
                            text=action.text,
                        )
                    )
                elif isinstance(action, TurnStarted):
                    if v2_limits:
                        self._v2_turn_starts += 1
                    current_turn_id = action.turn_id
                    emit(
                        TurnStartEvent(
                            task_id=self.task_id,
                            turn_id=current_turn_id,
                            model=model,
                        )
                    )
                elif isinstance(action, TurnFinished):
                    emit(
                        TurnEndEvent(
                            task_id=self.task_id,
                            turn_id=action.turn_id,
                            status=TurnEndStatus.COMPLETED,
                            tokens=None,
                        )
                    )
                    current_turn_id = ""
                elif isinstance(action, ToolStarted):
                    sequence += 1
                    telemetry = CommandTelemetry(
                        tool_name=action.tool_name,
                        tool_id=action.call_id,
                        assistant_turn_index=reducer.turn_count,
                        timestamp=datetime.now(),
                        execution_started_at=datetime.now(),
                        parameters=dict(action.parameters),
                        sequence_number=sequence,
                    )
                    open_tools[action.call_id] = telemetry
                    emit(
                        ToolStartEvent(
                            task_id=self.task_id,
                            turn_id=current_turn_id,
                            tool=telemetry,
                        )
                    )
                elif isinstance(action, ToolFinished):
                    _emit_tool_end(emit, self.task_id, current_turn_id, open_tools, action)
                elif isinstance(action, ExtensionFailed):
                    # The constitution and the session tools ride on the
                    # extension, so this is a defect in the arm rather than
                    # in the skill under test. Recorded, not swallowed.
                    self._extension_errors.append(
                        f"{action.extension_path} on {action.event}: {action.error}"
                    )
                    logger.error("omp: extension error: %s", self._extension_errors[-1])
                elif (
                    isinstance(action, AgentFinished)
                    and not action.terminal
                    and action.awaiting_async_work
                    and self.config.settle_on_async_handoff
                ):
                    # Opted in: the orchestrator's reply is over and only
                    # background workers remain, so the turn settles here.
                    async_handoff = True
                    attempt["async_settlement"]["taken"] = True
                    return True
                elif isinstance(action, AgentFinished) and action.terminal:
                    # `isTerminal: false` means maintenance has scheduled
                    # more work and the session will resume, so only a
                    # terminal end settles the turn.
                    return True
                return False

            assert proc.stdout is not None
            settled = False
            while not settled:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    await self._timeout_turn(finalize, collector, timeout or 0.0)

                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
                except (TimeoutError, asyncio.TimeoutError):
                    await self._timeout_turn(finalize, collector, timeout or 0.0)
                if not line:
                    # EOF with no terminal `agent_end`: the process died under
                    # the turn. Crash rather than report an empty success.
                    self._crash(
                        finalize,
                        collector,
                        f"omp closed its stream after {reducer.recognized} recognized frame(s) "
                        "without a "
                        + ("direct reviewer result" if direct is not None else "terminal agent_end"),
                        kind="eof",
                    )

                frame = _parse(line)
                if frame is None:
                    continue

                if self._reviewer is not None:
                    self._reviewer.ingest(frame)
                if direct is not None:
                    kind = frame.get("type")
                    if kind == "agent_start":
                        raise RuntimeError("Omp started an unexpected parent model turn")
                    if frame.get("id") == request_id:
                        if kind == "response" and frame.get("success") is not True:
                            raise RuntimeError(f"Omp refused the direct reviewer command: {frame.get('error')}")
                        data = frame.get("data") if kind == "response" else frame
                        if kind == "prompt_result" or (isinstance(data, dict) and data.get("agentInvoked") is False):
                            if data.get("agentInvoked") is not False or (
                                kind == "prompt_result" and data.get("status") != "completed"
                            ):
                                raise RuntimeError(f"Omp did not complete the local reviewer command: {data.get('error')}")
                            assert self._direct_result is not None
                            direct.deliver(self._direct_result)
                            break
                    nested = direct.observe(frame)
                    if nested is None:
                        continue
                    frame = nested
                for action in reducer.feed(frame):
                    if dispatch(action) and direct is None:
                        settled = True

                if settled:
                    break
                limit_reached = (self._v2_turn_starts >= max_turns if v2_limits and max_turns is not None
                                 else max_turns is not None and reducer.turn_count > max_turns)
                if limit_reached:
                    max_turns_exhausted = True
                elif should_stop is not None and should_stop():
                    stopped_early = True
                if max_turns_exhausted or stopped_early:
                    if direct is None:
                        await self._abort_and_settle(reducer, dispatch)
                    else:
                        reason = "Reviewer reached the turn limit" if max_turns_exhausted else "Reviewer was stopped before delivery"
                        self._fail_direct_reviewer(reason)
                        await self.kill()
                    break

            if async_handoff:
                try:
                    await asyncio.wait_for(
                        self._cancel_background_subagents(attempt["cancellation"]), _CANCEL_TIMEOUT_SECONDS
                    )
                except (TimeoutError, asyncio.TimeoutError):
                    attempt["cancellation"]["timed_out"] += 1
                    logger.warning("omp: cancelling background subagents timed out after %.0fs", _CANCEL_TIMEOUT_SECONDS)

            if reducer.recognized == 0:
                # The vocabulary moved. A turn that recognized nothing captured
                # no telemetry, and reporting it as a clean empty success is
                # indistinguishable from a real pass in every aggregate.
                self._crash(
                    finalize,
                    collector,
                    "omp emitted no recognized event frames; the RPC vocabulary has moved "
                    f"(saw: {sorted(reducer.unrecognized_types)})",
                    kind="no_recognized_frames",
                )
            if reducer.error_message:
                # The provider refused the turn (a 402 from an over-budget
                # key, say). Omp still sends a terminal `agent_end`, so
                # without this the attempt grades as a subject failure.
                self._crash(finalize, collector, f"omp provider error: {reducer.error_message}", kind="provider_error")
            if self.config.require_token_telemetry and not reducer.usage and not (v2_limits and max_turns_exhausted):
                self._crash(
                    finalize,
                    collector,
                    "omp reported no usage on any assistant message this turn; "
                    "the AssistantMessage usage field has moved",
                    kind="no_usage",
                )

            status = AgentEndStatus.MAX_TURNS_EXHAUSTED if max_turns_exhausted else AgentEndStatus.COMPLETED
            exit_reason = "max_turns" if max_turns_exhausted else "async_handoff" if async_handoff else "completed"
            if stopped_early:
                # Its own status, not COMPLETED: a run cut by `stop_early` read
                # a truncated trajectory, and reporting it as a full one would
                # make the same event read differently per harness.
                status = AgentEndStatus.STOPPED_EARLY
                exit_reason = "stopped_early"
            self._set_exit_reason(exit_reason)
            attempt["pending_tools_at_exit"] = len(reducer.open_tools)
            try:
                self._persist_attempt(attempt, reducer)
            except Exception as error:
                # Nothing else is failing here, so the missing evidence is the
                # failure: a turn that claims evidence it did not write is the
                # silence this artifact exists to rule out.
                attempt["exit_reason"] = "evidence_write_failed"
                evidence_written[0] = True  # the write was tried; the finally block does not repeat it
                self._crash(finalize, collector, f"omp protocol evidence could not be written: {error!s}", cause=error)
            evidence_written[0] = True
            finalize(status)
            # Built before the turn is marked clean: a failure in the reduction
            # is a failed turn, and `_end_turn_ok` would clear the rollback flag
            # `discard_pending_turn` needs.
            record = collector.build_turn_record()
            self._end_turn_ok()
            return record

        except (AgentCrashError, TurnTimeoutError):
            if direct is not None:
                await self.kill()
            raise
        except asyncio.CancelledError:
            if direct is not None:
                self._fail_direct_reviewer("Direct reviewer turn was cancelled")
                await self.kill()
            self._set_exit_reason("cancelled")
            self._finalize_external_cancel(finalize)
            self._capture_partial_turn(collector)
            raise
        except Exception as error:
            if direct is not None:
                await self.kill()
            self._crash(finalize, collector, f"Omp turn failed: {error!s}", cause=error)
            raise  # unreachable: _crash is NoReturn. Kept so the flow is explicit.
        finally:
            if not evidence_written[0]:
                # Every exit that did not write on the normal path writes here.
                # A failure is logged and swallowed: the timeout, crash or
                # cancellation already in flight is the truth of the attempt.
                try:
                    self._persist_attempt(attempt, reducer)
                except Exception as error:
                    logger.error("omp: could not write %s: %s", PROTOCOL_EVIDENCE_FILENAME, error)
            try:
                self._record_task_dispatches(reducer, attempt["attempt"], attempt["iteration"])
            except Exception as error:
                logger.error("omp: could not write %s: %s", DISPATCH_EVIDENCE_FILENAME, error)
                raise
            if self._reviewer is not None:
                # Child telemetry is evidence, not a grading gate: a failed
                # write leaves the guard in place so the collector reports
                # unavailable usage instead of pricing an unverified attempt.
                try:
                    self._record_reviewer_telemetry(attempt["attempt"], attempt["iteration"])
                except Exception as error:
                    logger.error("omp: could not write %s: %s", REVIEWER_EVIDENCE_FILENAME, error)

    async def _cancel_background_subagents(self, counts: dict[str, int]) -> list[str]:
        """Cancel every running background subagent; return the ids cancelled.

        Each id is recorded in `_cancelled_subagents` as it is cancelled, so a
        timeout partway through keeps the ones already stopped.

        A failure is logged, not raised: the orchestrator's turn is already
        complete and graded on its own output.
        """
        cancelled: list[str] = []
        try:
            data = await self._request("get_subagents")
        except Exception as error:
            counts["failed"] += 1
            logger.warning("omp: get_subagents failed: %s", error)
            return cancelled
        for subagent in data.get("subagents") or []:
            if not isinstance(subagent, dict):
                continue
            subagent_id = subagent.get("id") or subagent.get("subagentId")
            if not subagent_id or subagent.get("status", "running") != "running":
                continue
            try:
                result = await self._request("cancel_subagent", subagentId=subagent_id)
            except Exception as error:
                counts["failed"] += 1
                logger.warning("omp: cancel_subagent %s failed: %s", subagent_id, error)
                continue
            if result.get("cancelled") is not False:
                counts["succeeded"] += 1
                cancelled.append(str(subagent_id))
                self._cancelled_subagents.append(str(subagent_id))
            else:
                counts["failed"] += 1
        return cancelled

    # --- startup -----------------------------------------------------------

    def _prepare_home(self, home: Path) -> None:
        """A throwaway Omp home that borrows the real one's providers.

        The provider files of the real `~/.omp/agent/` are symlinked in
        (`home.PROVIDER_FILES`), so the run finds the models and credentials a
        person configured and nothing else of theirs. `config.yml` is written
        here instead of symlinked: the arm runs on Omp's defaults plus skill
        commands, rather than on whatever a laptop happens to have set, which is
        the same isolation `coder_eval`'s Claude agent gets from
        `setting_sources: []`.

        Nothing is written into the real home. `omp plugin link` writes into
        this one. Where the row restricts the route, the borrowed `models.yml`
        is read and replaced by a private merge, so the operator's file keeps
        its content and its symlink target.
        """
        agent_dir = home / ".omp" / "agent"
        agent_dir.mkdir(parents=True, exist_ok=True)

        if self.config.inherit_omp_home:
            real = Path(os.path.expanduser("~")) / ".omp" / "agent"
            if real.is_dir():
                for entry in inherited_files(real):
                    with contextlib.suppress(OSError):
                        (agent_dir / entry.name).symlink_to(entry)
            else:
                logger.warning(
                    "omp: %s does not exist, so the session inherits no provider configuration; "
                    "Omp refuses to start a session with no model available.",
                    real,
                )

        if self.config.vercel_gateway_only is not None:
            restrict_model_routes(agent_dir, self._restriction_routes())

        (agent_dir / "config.yml").write_text(omp_config_text(self.config.model), encoding="utf-8")

    def _restriction_routes(self) -> list[tuple[str, str, list[str]]]:
        """The `(provider, model_id, upstreams)` triples this arm pins.

        The list form restricts the parent only. The mapping form restricts
        each named Gateway selector, which lets a mixed reviewer arm keep a
        non-Gateway parent while pinning its reviewer route.
        """
        restriction = self.config.vercel_gateway_only
        if restriction is None:
            return []
        if isinstance(restriction, dict):
            selectors = list(restriction.items())
        else:
            selectors = [(self.config.model or "", restriction)]
        routes: list[tuple[str, str, list[str]]] = []
        for selector, upstreams in selectors:
            selection = model_commands(selector)[0]
            routes.append(
                (str(selection["provider"]), str(selection["modelId"]), list(upstreams))
            )
        return routes

    async def _link_plugins(self, binary: str, home: Path) -> None:
        """Install every `plugins:` root into the throwaway home.

        `omp plugin link` is the offline half of the install route, and the
        install route is the only one that loads a plugin's extension and rules
        as well as its skills — measured in `scripts/check-omp-plugin.py`.

        A declared plugin that does not install is fatal. The alternative is an
        arm that runs without the skills under test and reports zeros, which
        reads exactly like a skill that never fires.
        """
        env = self._child_env(home)
        for plugin in self.config.plugins or []:
            if not isinstance(plugin, Mapping) or plugin.get("type") != "local":
                raise RuntimeError(f"omp: only `type: local` plugin entries are supported; got {plugin!r}")
            path = plugin.get("path")
            if not path:
                continue
            root = Path(os.path.expandvars(str(path))).resolve()
            if not root.is_dir():
                raise RuntimeError(f"omp: plugin path {path!r} resolved to {root}, which is not a directory")
            # Awaited rather than run with `subprocess.run`: `start()` runs on
            # the orchestrator's event loop, which every other task in a
            # parallel run shares, and a blocking call here would stall all of
            # them for as long as an install takes.
            linked = await asyncio.create_subprocess_exec(
                binary,
                "plugin",
                "link",
                str(root),
                cwd=str(root),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    linked.communicate(), timeout=_STARTUP_TIMEOUT_SECONDS
                )
            except (TimeoutError, asyncio.TimeoutError):
                with contextlib.suppress(ProcessLookupError):
                    linked.kill()
                raise RuntimeError(
                    f"omp plugin link {root} did not finish within {_STARTUP_TIMEOUT_SECONDS:.0f}s"
                ) from None
            if linked.returncode != 0:
                raise RuntimeError(
                    f"omp plugin link {root} failed ({linked.returncode}): "
                    f"{stdout.decode('utf-8', 'replace').strip()} "
                    f"{stderr.decode('utf-8', 'replace').strip()}"
                )
            self._linked_plugins.append(str(root))
        if self.config.plugins and not self._linked_plugins:
            raise RuntimeError("omp: plugins were declared but none installed; the arm would run untreated")

    async def _spawn(self, binary: str, home: Path) -> None:
        """Start `omp --mode rpc` and wait for its `ready` frame.

        `launch.rpc_argv` builds the command line, the eval guard included.
        Omp exits on a tool name it does not know, which fails the task in
        `_await_frame` with Omp's own error.
        The default session directory stays in the private home instead of
        encoding an arbitrarily long task path as one directory component.
        """
        extra_args = self.config.extra_args
        if not any(arg.split("=", 1)[0] == "--session-dir" for arg in extra_args):
            extra_args = ["--session-dir", str(home / ".omp" / "agent" / "sessions"), *extra_args]
        env = self._child_env(home)
        env.pop(DIRECT_RESULT_ENV, None)
        if self._direct_reviewer is not None:
            self._direct_result = home / "direct-reviewer-result.json"
            env[DIRECT_RESULT_ENV] = str(self._direct_result)
            # Set before Omp starts any worker; RPC enables this later, on the main thread.
            env["PI_NO_TITLE"] = "1"
            extra_args = ["-e", str(Path(__file__).with_name("direct_reviewer.js")), *extra_args]
        argv = rpc_argv(binary, self._tools, extra_args)
        self._process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.working_directory,
            env=env,
            limit=_STDOUT_LINE_LIMIT,
        )
        await self._await_frame(lambda frame: frame.get("type") == "ready", "the ready frame")

    async def _record_what_loaded(self) -> None:
        """Ask the running session what it got, and keep the answer.

        `get_available_commands` is answered from the session's own registry and
        calls no model, so this costs nothing. The `skill:<name>` commands it
        reports are the skills Omp actually discovered — the evidence that
        separates a red arm from an arm whose plugin never arrived.
        """
        commands = await self._request("get_available_commands")
        names = [str(entry.get("name") or "") for entry in commands.get("commands", [])]
        if self._direct_reviewer is not None and (DIRECT_COMMAND not in names or self._extension_errors):
            raise AgentConfigError(
                "Omp did not load the native direct reviewer command"
                + (f": {'; '.join(self._extension_errors)}" if self._extension_errors else "")
            )
        self._loaded_commands = sorted(name for name in names if name)
        self._loaded_skills = sorted(
            name.split(":", 1)[1] for name in self._loaded_commands if name.startswith("skill:")
        )
        if self.config.plugins and not self._loaded_skills:
            raise RuntimeError(
                "omp: the session offers no skill commands, so the plugin's skills did not load; "
                "the arm would measure an untreated session and report zeros"
            )

        state = await self._request("get_state")
        offline_edge_hash = os.environ.get("CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256")
        if offline_edge_hash is not None:
            tools = state.get("dumpTools")
            bash = [entry for entry in tools or [] if isinstance(entry, dict) and entry.get("name") == "bash"]
            if (self._extension_errors or len(bash) != 1 or bash[0].get("description") !=
                    "Run one offline issue-edge fixture gh command; no shell or network access."):
                raise AgentConfigError("omp: offline issue-edge bash override is not active")
            if not re.fullmatch(r"[0-9a-f]{64}", offline_edge_hash):
                raise AgentConfigError("omp: offline issue-edge fixture digest is missing")
            if not all(shutil.which(name, path="/usr/bin:/bin") for name in ("env", "python3")):
                raise AgentConfigError("omp: offline issue-edge fixture interpreter is unavailable")
            fixture = Path(self.working_directory or "") / ".fixture/bin/gh"
            if (fixture.is_symlink() or not fixture.is_file() or
                    hashlib.sha256(fixture.read_bytes()).hexdigest() != offline_edge_hash):
                raise AgentConfigError("omp: offline issue-edge fixture executable does not match its pin")
        session_id = state.get("sessionId")
        if isinstance(session_id, str):
            self._session_id = session_id
        model = state.get("model")
        if isinstance(model, dict):
            provider, model_id = model.get("provider"), model.get("id")
            if isinstance(provider, str) and isinstance(model_id, str):
                self._effective_model = f"{provider}/{model_id}"
        thinking = state.get("thinkingLevel")
        if isinstance(thinking, str):
            self._effective_thinking = thinking

    async def _subscribe_reviewer_events(self) -> None:
        """Turn on child frames and record the parent's applied route.

        `set_subagent_subscription` is off by default in Omp's RPC mode, so a
        reviewer arm that skipped it would see no child `message_end` frames and
        could only report the parent's aggregate. The state read after
        `set_model`/`set_thinking_level` is the parent's evidence that the arm's
        effort was applied; the child's own resolved level rides on its progress
        frames.
        """
        if not (self.config.record_reviewer_telemetry or self._direct_reviewer):
            return
        await self._request("set_subagent_subscription", level="events")
        state = await self._request("get_state")
        level = state.get("thinkingLevel")
        if isinstance(level, str):
            self._parent_thinking_level = level

    async def _apply_model(self) -> None:
        """Pin the task's model and thinking level, where the task named one.

        Omp's RPC represents a thinking level with a separate command, not as
        part of the model id.
        """
        if not self.config.model:
            return
        for command in model_commands(self.config.model):
            await self._request_command(command)

    # --- rpc plumbing ------------------------------------------------------

    def _child_env(self, home: Path) -> dict[str, str]:
        """The child's environment: the caller's, as `launch.child_env` builds it."""
        if self.working_directory is None:
            raise RuntimeError("A task directory is required for the read boundary")
        return child_env(
            os.environ, home, self._env_path_prepend, self._tools,
            task_root=Path(self.working_directory),
            plugin_roots=[Path(root) for root in self._linked_plugins],
        )

    def _next_request_id(self) -> str:
        self._request_id += 1
        return f"coder-eval-omp-{self._request_id}"

    async def _send(self, command: dict[str, Any]) -> None:
        proc = self._process
        if proc is None or proc.stdin is None:
            raise RuntimeError("omp: the RPC process is not running")
        proc.stdin.write((json.dumps(command) + "\n").encode("utf-8"))
        await proc.stdin.drain()

    async def _request(self, command_type: str, **fields: Any) -> dict[str, Any]:
        """Send one command and return its `data`, raising on a failed response."""
        return await self._request_command({"type": command_type, **fields})

    async def _request_command(self, command: dict[str, Any]) -> dict[str, Any]:
        request_id = self._next_request_id()
        await self._send({**command, "id": request_id})
        frame = await self._await_frame(
            lambda candidate: candidate.get("type") == "response" and candidate.get("id") == request_id,
            f"the {command['type']} response",
        )
        if not frame.get("success"):
            raise RuntimeError(f"omp: {command['type']} failed: {frame.get('error')}")
        data = frame.get("data")
        return data if isinstance(data, dict) else {}

    async def _await_frame(self, matches: Callable[[dict[str, Any]], bool], what: str) -> dict[str, Any]:
        """Read frames until one matches, with a startup deadline on the whole wait."""
        proc = self._process
        if proc is None or proc.stdout is None:
            raise RuntimeError("omp: the RPC process is not running")
        deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"omp: timed out after {_STARTUP_TIMEOUT_SECONDS:.0f}s waiting for {what}")
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
            except (TimeoutError, asyncio.TimeoutError):
                raise RuntimeError(f"omp: timed out after {_STARTUP_TIMEOUT_SECONDS:.0f}s waiting for {what}") from None
            if not line:
                stderr = await _drain(proc.stderr)
                raise RuntimeError(f"omp: exited before {what}. stderr: {stderr.strip()}")
            frame = _parse(line)
            if frame is None:
                continue
            if frame.get("type") == "extension_error":
                self._extension_errors.append(
                    f"{frame.get('extensionPath')} on {frame.get('event')}: {frame.get('error')}"
                )
            if matches(frame):
                return frame

    async def _timeout_turn(self, finalize: Any, collector: EventCollector, timeout: float) -> NoReturn:
        """Abort the prompt, park the crashed partial record, raise the timeout.

        The capture is the load-bearing half. `discard_pending_turn` is the
        only route a failed turn's telemetry takes to the report, and it reads
        `pending_turn` — so a timeout that finalizes without capturing drops
        every tool call the turn made, and a row whose skill fired scores 0.0
        for want of the record rather than for want of the engagement.
        """
        self._set_exit_reason("timeout")
        if self._direct_reviewer is not None:
            self._fail_direct_reviewer(f"Direct reviewer exceeded the {timeout:g}s turn limit", timeout=True)
        else:
            with contextlib.suppress(Exception):
                await self._send({"id": self._next_request_id(), "type": "abort"})
        try:
            self._finalize_and_raise_timeout(finalize, timeout)
        finally:
            self._capture_partial_turn(collector)

    async def _abort_and_settle(self, reducer: TurnReducer, dispatch: Callable[[Any], bool]) -> None:
        """Stop the in-flight prompt, then read the stream back to a settled state.

        The session outlives the turn, so an `agent_end` still in flight would
        be read at the top of the NEXT turn and settle it before the model had
        said anything. The frames are fed to the reducer AND emitted, because
        the turn's record is built from emitted events, not from reducer state:
        a tool call that started before the stop and finished during the settle
        must still land in the frozen trajectory. Dropping it here is how an
        early-stopped replicate loses the very command its early-stop latched
        on — the live verdict saw the in-flight call, the final check saw an
        empty record, and every positive row scored 0 with the plugin provably
        loaded. Measured live, 2026-09-16, and the reason this emits.
        """
        with contextlib.suppress(Exception):
            await self._send({"id": self._next_request_id(), "type": "abort"})

        proc = self._process
        if proc is None or proc.stdout is None:
            return
        deadline = time.monotonic() + _TERM_GRACE_SECONDS
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning("omp: the session did not settle within %.0fs of an abort", _TERM_GRACE_SECONDS)
                return
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
            except (TimeoutError, asyncio.TimeoutError):
                logger.warning("omp: the session did not settle within %.0fs of an abort", _TERM_GRACE_SECONDS)
                return
            if not line:
                return
            frame = _parse(line)
            if frame is None:
                continue
            if self._reviewer is not None:
                self._reviewer.ingest(frame)
            for action in reducer.feed(frame):
                if dispatch(action):
                    return

    def _crash(
        self,
        finalize: Any,
        collector: EventCollector,
        message: str,
        *,
        cause: BaseException | None = None,
        kind: str = "exception",
    ) -> NoReturn:
        """Finalize the turn as crashed, park its telemetry, and raise."""
        self._set_exit_reason(kind)
        self._fail_direct_reviewer(message)
        self._capture_partial_turn(collector)
        self._finalize_and_raise_crash(finalize, message, cause=cause)


def _emit_tool_end(
    emit: Callable[[StreamEvent], None],
    task_id: str,
    turn_id: str,
    open_tools: dict[str, CommandTelemetry],
    finished: ToolFinished,
) -> None:
    """Close one tool call, inventing telemetry for a result with no call.

    A result with no matching start should not happen, and dropping it if it
    does would lose a tool call from every criterion that reads telemetry.
    """
    status = {
        "ok": ToolEndStatus.OK,
        "error": ToolEndStatus.ERROR,
        "unresolved": ToolEndStatus.UNRESOLVED,
    }.get(finished.status, ToolEndStatus.OK)
    telemetry = open_tools.pop(finished.call_id, None)
    if telemetry is None:
        telemetry = CommandTelemetry(
            tool_name="unknown",
            tool_id=finished.call_id,
            timestamp=datetime.now(),
        )
    completed = datetime.now()
    telemetry.execution_completed_at = completed
    if telemetry.execution_started_at is not None:
        telemetry.duration_ms = (completed - telemetry.execution_started_at).total_seconds() * 1000
    telemetry.result_status = _RESULT_STATUS[status]  # type: ignore[assignment]
    telemetry.result_summary = finished.summary
    telemetry.error_message = finished.error
    emit(ToolEndEvent(task_id=task_id, turn_id=turn_id, tool=telemetry, status=status))


def _parse(line: bytes) -> dict[str, Any] | None:
    """One stdout line as a frame, or None for blank and unparseable lines.

    Omp answers malformed input with a recoverable parse failure and keeps
    running, so a line this side cannot read is skipped for the same reason:
    one bad line must not end a turn that is otherwise healthy.
    """
    text = line.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    try:
        frame = json.loads(text)
    except json.JSONDecodeError:
        logger.debug("omp: unparseable stdout line: %.200s", text)
        return None
    return frame if isinstance(frame, dict) else None


async def _drain(stream: asyncio.StreamReader | None) -> str:
    """Whatever the process left on stderr, for a failure message."""
    if stream is None:
        return ""
    with contextlib.suppress(Exception):
        return (await stream.read()).decode("utf-8", errors="replace")
    return ""
