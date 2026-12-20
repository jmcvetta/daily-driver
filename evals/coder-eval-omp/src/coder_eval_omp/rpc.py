"""The Omp RPC stream, reduced — with no `coder_eval` and no `omp` in sight.

Most of this module is pure: frames in, small dataclasses out. The model
command builder is pure too. `agent.py` cannot be exercised without a
`coder_eval` install and an `omp` binary, so load-bearing protocol behavior
that can be exercised without them lives here. It uses recorded frames and
model selectors.

Three things it owns, and each one is a silent zero if it is wrong:

**Skill engagement.** `coder_eval`'s `skill_triggered` criterion detects a skill
by the substring `skills/<name>/` in any tool parameter, or by a canonical
`Skill` tool call. Omp engages a skill by reading the URL `skill://<name>`,
which contains neither. Left alone, every positive row in the Omp arm scores 0
— indistinguishable from a plugin that never loaded. `canonical_tool_call`
maps that read to a `Skill` call, exactly as `coder_eval`'s own OpenCode agent
maps OpenCode's skill tool.

**Tool names.** `command_executed` criteria are written against Claude's
vocabulary. `TOOL_NAME_MAP` renames Omp's to it. An unmapped name passes
through unchanged rather than being dropped, so a new Omp tool shows up in the
report under its own name instead of vanishing.

**The reply the judge reads.** Every `llm_judge` rubric in `evals/tasks/`
anchors on the `[RESULT - …]` tag that `coder_eval`'s `format_messages` emits,
and scores 0.0 where the tag is missing — by design, so a drifted harness
cannot report a plausible number. `coder_eval` builds that transcript only for
its Claude Code agent; its OpenCode and Codex agents hand the judge bare text.
An Omp arm that did the same would score every judged row 0.0 in both arms.
`render_agent_output` emits the tagged shape instead, so one rubric reads the
same on both harnesses.

**Token usage.** A live Omp 18.4.3 RPC capture, committed redacted at
`evals/coder-eval-omp/fixtures/agent_end_usage.json`, shows the terminal
`agent_end.messages` array holding the assistant message and its required
`usage` field. The same assistant message also arrives on `message_end`, so
`TurnReducer._accumulate_usage` de-duplicates its `responseId`, or the
captured message's `timestamp` when `responseId` is absent, before summing the
captured `input`/`output`/`cacheRead`/`cacheWrite` counts. A missing required
bucket is protocol drift, not a zero.

**Tool call keys.** Omp's `docs/rpc.md` shows `toolName` on a
`tool_execution_start` frame and does not settle its arguments or correlation
id. The reducer keeps the plausible spellings and records the one a run sees.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


# The URL scheme Omp exposes a skill under. A `read` of it is the engagement
# that `skill_triggered` must be able to see.
SKILL_URL_PREFIX = "skill://"

# THINKING_LEVELS contains the levels accepted by Omp's set_thinking_level RPC.
THINKING_LEVELS = frozenset({"off", "minimal", "low", "medium", "high", "xhigh", "max", "auto"})


def model_commands(model: str) -> tuple[dict[str, str], ...]:
    """Build Omp RPC commands for a provider/model selector and optional thinking level."""
    provider, separator, model_id = model.partition("/")
    if not separator:
        model_id = provider
        provider = ""

    base_model_id, separator, suffix = model_id.rpartition(":")
    thinking_level = suffix if separator and suffix in THINKING_LEVELS else None
    if thinking_level is not None:
        model_id = base_model_id

    set_model: dict[str, str] = {"type": "set_model", "modelId": model_id}
    if provider:
        set_model["provider"] = provider
    commands = [set_model]
    if thinking_level is not None:
        commands.append({"type": "set_thinking_level", "level": thinking_level})
    return tuple(commands)

# Omp's tool names -> the canonical (Claude) vocabulary every criterion here is
# written against. Provisional: read from Omp's `get_state` tool registry and
# its docs rather than from a full run, which is why an unmapped name passes
# through unchanged instead of being renamed to a guess.
TOOL_NAME_MAP: dict[str, str] = {
    "read": "Read",
    "write": "Write",
    "edit": "Edit",
    "bash": "Bash",
    "task": "Agent",
    "glob": "Glob",
    "grep": "Grep",
    "list": "LS",
    "fetch": "WebFetch",
    "webfetch": "WebFetch",
    "todo": "TodoWrite",
    "todowrite": "TodoWrite",
}

# Per-canonical-tool argument key renames, Omp's spelling -> Claude's. Without
# these a `command_executed` criterion on a non-Bash tool matches against a
# differently-keyed JSON blob and scores differently per harness: the criterion
# falls back to `json.dumps(parameters)` for every tool but `Bash`. Keys not
# listed pass through.
ARG_RENAME: dict[str, dict[str, str]] = {
    # `url` is deliberately NOT renamed to `file_path`. Omp's `read` takes a
    # file path or a URL, and a URL is Claude's `WebFetch`, not its `Read` — a
    # rename here would make a fetched page read as a file in every report.
    "Read": {"path": "file_path", "filePath": "file_path"},
    "Write": {"path": "file_path", "filePath": "file_path", "content": "content"},
    "Edit": {
        "path": "file_path",
        "filePath": "file_path",
        "oldString": "old_string",
        "newString": "new_string",
        "replaceAll": "replace_all",
    },
    # `bash` already names its argument `command`, which is the key
    # `command_executed`'s shell-aware extraction reads.
}

# Where a tool call's input arguments might sit on a `tool_execution_*` frame.
# Omp's `docs/rpc.md` shows `toolName` on that frame and does not show the
# arguments; the observed spelling is recorded rather than guessed here.
ARGUMENT_KEYS = ("arguments", "input", "args", "params", "parameters", "toolInput")

# Where a tool call's own name might sit, same reasoning.
TOOL_NAME_KEYS = ("toolName", "tool", "name")

# Where a tool call's correlation id might sit.
CALL_ID_KEYS = ("toolCallId", "callId", "toolCallID", "id")

# The captured terminal frame's assistant messages sit under `messages`, and
# each one uses these exact `usage` spellings for coder_eval's TokenUsage
# buckets. `cacheRead` and `cacheWrite` are zero when unused.
USAGE_CONTAINERS = ("messages",)
USAGE_KEYS: dict[str, str] = {
    "uncached_input_tokens": "input",
    "output_tokens": "output",
    "cache_read_input_tokens": "cacheRead",
    "cache_creation_input_tokens": "cacheWrite",
}


# The frame types this module knows what to do with. A turn that recognized
# NONE of them captured no telemetry, and the agent crashes it rather than
# reporting a clean empty success — `coder_eval`'s OpenCode agent learned that
# the expensive way, scoring SUCCESS 1.0 on zero turns and zero tokens when it
# parsed the wrong vocabulary.
RECOGNIZED_FRAMES = frozenset(
    {
        "agent_start",
        "agent_end",
        "turn_start",
        "turn_end",
        "message_start",
        "message_update",
        "message_end",
        "tool_execution_start",
        "tool_execution_update",
        "tool_execution_end",
    }
)


@dataclass
class Text:
    """Assistant text, as it arrived — a streamed delta or a whole message."""

    text: str


@dataclass
class TurnStarted:
    """One inner turn of the agent's loop opened."""

    turn_id: str


@dataclass
class TurnFinished:
    """The inner turn named by `turn_id` closed."""

    turn_id: str


@dataclass
class ToolStarted:
    """A tool call began, named and keyed in the canonical vocabulary.

    `raw_tool_name` keeps Omp's own name so a report can say what was renamed.
    """

    call_id: str
    tool_name: str
    parameters: dict[str, Any]
    raw_tool_name: str
    finished: ToolFinished | None = None
    """The call's end, once seen. Set on the call itself, so a reused call id
    cannot attach one call's result to another."""


@dataclass
class ToolFinished:
    """A tool call ended. `status` is one of `ok`, `error` or `unresolved`."""

    call_id: str
    status: str
    summary: str | None = None
    error: str | None = None
    result: Any = None
    """The frame's `result` exactly as it arrived, structured details included."""


@dataclass
class AgentFinished:
    """The agent settled. `terminal` is false while more work is scheduled.

    Omp sets `isTerminal: false` when maintenance or async delivery will resume
    the session, so a turn is complete only where this is true.
    """

    terminal: bool
    usage: dict[str, int]
    awaiting_async_work: bool = False
    """Omp's `awaitingAsyncWork`: the only possible resume is a background-job result."""
    is_terminal_field: bool | None = None
    """The frame's own `isTerminal`, or None where it was absent or not a boolean."""
    awaiting_async_work_field: bool | None = None
    """The frame's own `awaitingAsyncWork`, or None where it was absent or not a boolean."""


@dataclass
class ExtensionFailed:
    """An extension handler raised. Carries Omp's own `extension_error` frame.

    The Omp arm loads this repository's constitution and session tools as an
    extension, so this frame is the difference between a red arm and an arm
    that never had the plugin.
    """

    extension_path: str
    event: str
    error: str


#: Everything `TurnReducer.feed` can return, in one name.
Action = Text | TurnStarted | TurnFinished | ToolStarted | ToolFinished | AgentFinished | ExtensionFailed


def skill_name_from_url(url: str) -> str | None:
    """The skill named by a `skill://<name>` URL, or None for any other string.

    `skill://pr-title` and `skill://pr-title/references/omp.md` both name
    `pr-title`: Omp reads a skill's own files through the same scheme, and both
    reads are the skill being engaged.
    """
    if not isinstance(url, str) or not url.startswith(SKILL_URL_PREFIX):
        return None
    rest = url[len(SKILL_URL_PREFIX) :].strip()
    name = rest.split("/", 1)[0].strip()
    return name or None


def canonical_tool_call(raw_tool_name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Rename one Omp tool call into the vocabulary the criteria are written in.

    Returns the canonical tool name and its canonically-keyed parameters. A
    `read` of a `skill://<name>` URL becomes `Skill` with `{"skill": name}`,
    which is what `skill_triggered` looks for; every other call keeps its own
    shape with its name and argument keys renamed where a rename is known.
    """
    raw = (raw_tool_name or "unknown").strip()
    canonical = TOOL_NAME_MAP.get(raw.lower(), raw)

    if canonical == "Read":
        for key in ("url", "path", "filePath", "file_path", "target"):
            skill = skill_name_from_url(arguments.get(key, ""))
            if skill is not None:
                return "Skill", {"skill": skill}

    renames = ARG_RENAME.get(canonical, {})
    parameters = {renames.get(key, key): value for key, value in arguments.items()}
    return canonical, parameters


def extract_arguments(payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """The tool input arguments on a frame, and the key they were found under.

    Returns `({}, None)` when the frame carries none — which is not an error on
    a `tool_execution_start`, because Omp may complete the arguments in a later
    `tool_execution_update` frame.
    """
    for key in ARGUMENT_KEYS:
        value = payload.get(key)
        if isinstance(value, dict) and value:
            return dict(value), key
    return {}, None


def extract_usage(payload: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    """Token counts from assistant messages in one Omp frame.

    A terminal `agent_end` holds those messages under `messages`; a completed
    `message_end` passes its message directly. Raises ValueError when an
    assistant message lacks the complete captured `usage` shape, so protocol
    drift cannot become a reported zero.
    """
    messages = payload.get(USAGE_CONTAINERS[0])
    if messages is None:
        messages = [payload]
    if not isinstance(messages, list):
        raise ValueError("omp usage container is not a message list")

    found: dict[str, int] = {}
    seen: list[str] = []
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        usage = message.get("usage")
        if not isinstance(usage, dict):
            raise ValueError("omp assistant message has no usage")
        for bucket, spelling in USAGE_KEYS.items():
            value = usage.get(spelling)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"omp assistant usage is missing {spelling}")
            found[bucket] = found.get(bucket, 0) + int(value)
            seen.append(spelling)
    return found, seen


def render_agent_output(assistant_texts: list[str], *, is_error: bool = False) -> str:
    """The turn transcript in the shape every `llm_judge` rubric here anchors on.

    `coder_eval`'s `format_messages` renders a Claude turn as `[ASSISTANT] …`
    blocks followed by one `[RESULT - SUCCESS] …` carrying the reply. The
    rubrics under `evals/tasks/` locate the reply at the last `[RESULT - …]`
    tag and score 0.0 where there is none, deliberately and with no fallback.
    So the Omp arm emits the same shape: the blocks, then the final block
    repeated under the result tag.

    An empty turn renders `[No output]`, which is what `format_messages`
    returns for one, so a judge sees the same thing on both harnesses.
    """
    blocks = [text for text in assistant_texts if text and text.strip()]
    if not blocks:
        return "[No output]"
    status = "ERROR" if is_error else "SUCCESS"
    parts = [f"[ASSISTANT] {text}" for text in blocks]
    parts.append(f"[RESULT - {status}] {blocks[-1]}")
    return "\n".join(parts)


def _bool_or_none(value: Any) -> bool | None:
    """A frame field kept as a boolean, so absent and false stay distinguishable."""
    return value if isinstance(value, bool) else None


class TurnReducer:
    """One `prompt` command's worth of Omp frames, reduced to actions.

    Feed it every stdout frame of a turn. It returns the actions each frame
    implies and accumulates what the turn's record needs: the assistant text,
    the open tool calls, the vocabulary it recognized, and the argument and
    usage key spellings it actually saw.

    It never raises on a malformed frame. A frame it cannot read is counted in
    `unrecognized_types`, and the agent decides what an unrecognized stream
    means — which is a crash, not a zero.
    """

    def __init__(self, *, separate_turn_messages: bool = False) -> None:
        self.assistant_texts: list[str] = []
        self._separate_turn_messages = separate_turn_messages
        self.open_tools: dict[str, ToolStarted] = {}
        self.tool_calls: list[ToolStarted] = []
        self.recognized = 0
        self.last_recognized_kind: str | None = None
        self.unrecognized_types: set[str] = set()
        self.argument_keys_seen: set[str] = set()
        self.usage_keys_seen: set[str] = set()
        self.extension_errors: list[ExtensionFailed] = []
        self.error_message: str | None = None
        self.usage: dict[str, int] = {}
        # One entry per de-duplicated assistant message: the token buckets
        # and the message's own timestamp, which `pricing.cost_usd` needs to
        # apply prompt tiers and peak-hour windows per request.
        self.price_messages: list[dict[str, Any]] = []
        self.terminal_end_seen = False
        self.turn_count = 0
        self._message_texts: dict[str, list[str]] = {}
        self._prompt_index = 0
        self._open_turn_ids: list[str] = []
        self._sequence = 0
        self._usage_message_ids: set[str | int] = set()
        self.started_at = time.monotonic()

    # --- feeding -----------------------------------------------------------

    def feed(self, frame: dict[str, Any]) -> list[Action]:
        """Reduce one frame, returning the actions it implies (often none)."""
        if not isinstance(frame, dict):
            self.unrecognized_types.add("<not an object>")
            return []

        kind = str(frame.get("type") or "")
        if kind in RECOGNIZED_FRAMES:
            self.recognized += 1
            self.last_recognized_kind = kind

        handler = {
            "turn_start": self._on_turn_start,
            "turn_end": self._on_turn_end,
            "message_update": self._on_message,
            "message_end": self._on_message,
            "tool_execution_start": self._on_tool_start,
            "tool_execution_update": self._on_tool_update,
            "tool_execution_end": self._on_tool_end,
            "agent_end": self._on_agent_end,
            "extension_error": self._on_extension_error,
        }.get(kind)

        if handler is None:
            # `ready`, `response`, `agent_start`, `message_start` and the
            # maintenance frames are all legitimate and imply no action. Only a
            # type outside the whole known vocabulary is drift worth reporting.
            if kind and kind not in RECOGNIZED_FRAMES and kind not in _SILENT_FRAMES:
                self.unrecognized_types.add(kind)
            return []
        return handler(frame)

    def begin_next_prompt(self) -> None:
        """Keep message identities distinct across sequential RPC prompts."""
        self._prompt_index += 1

    # --- handlers ----------------------------------------------------------

    def _on_turn_start(self, frame: dict[str, Any]) -> list[Action]:
        self.turn_count += 1
        turn_id = str(frame.get("turnId") or frame.get("id") or f"turn_{self.turn_count}")
        self._open_turn_ids.append(turn_id)
        return [TurnStarted(turn_id=turn_id)]

    def _on_turn_end(self, frame: dict[str, Any]) -> list[Action]:
        turn_id = str(frame.get("turnId") or frame.get("id") or "")
        if not turn_id:
            turn_id = self._open_turn_ids[-1] if self._open_turn_ids else f"turn_{self.turn_count}"
        if turn_id in self._open_turn_ids:
            self._open_turn_ids.remove(turn_id)
        return [TurnFinished(turn_id=turn_id)]

    def _on_message(self, frame: dict[str, Any]) -> list[Action]:
        """Assistant text, from a streamed delta or from a completed message.

        Omp streams deltas in `assistantMessageEvent` and may repeat the whole
        message on `message_end`. Both are keyed by message id, and a completed
        message REPLACES the deltas collected for that id — otherwise the reply
        is counted twice and every length rubric reads double.

        `message_end` is also where usage is read: an assistant `AgentMessage`
        carries the complete `usage` object there. The terminal frame repeats
        that message, so `_accumulate_usage` de-duplicates its `responseId` or
        `timestamp`. `message_update` carries a streaming snapshot and is
        skipped.

        Only assistant messages count. User prompts and tool results arrive on
        the same frames, and a tool result can hold a whole `SKILL.md`; rendered
        as reply text, they push the `[RESULT - ...]` anchor past the judge's
        truncation. A frame with no role is an assistant delta.
        """
        message = frame.get("message")
        role = message.get("role") if isinstance(message, dict) else None
        if role is not None and role != "assistant":
            return []
        if frame.get("type") == "message_end" and isinstance(message, dict):
            self._accumulate_usage(message)
            self._note_error(message)
        raw_message_id = frame.get("messageId") or frame.get("messageID") or frame.get("id") or "message"
        turn_prefix = f"{self.turn_count}:" if self._separate_turn_messages else ""
        message_id = f"{self._prompt_index}:{turn_prefix}{raw_message_id}"
        complete = _text_of(message)
        if complete:
            already = "".join(self._message_texts.get(message_id, []))
            self._message_texts[message_id] = [complete]
            self._resync_texts()
            # The deltas for this message are already in the stream. Re-emitting
            # the whole message would show the reply twice to every renderer.
            if already:
                return []
            return [Text(text=complete)]

        event = frame.get("assistantMessageEvent")
        delta = _text_of(event) if isinstance(event, dict) else None
        if not delta:
            delta = _text_of(frame)
        if not delta:
            return []
        self._message_texts.setdefault(message_id, []).append(delta)
        self._resync_texts()
        return [Text(text=delta)]

    def _on_tool_start(self, frame: dict[str, Any]) -> list[Action]:
        call_id = self._call_id(frame)
        raw_name = _first_string(frame, TOOL_NAME_KEYS) or "unknown"
        arguments, key = extract_arguments(frame)
        if key:
            self.argument_keys_seen.add(key)
        tool_name, parameters = canonical_tool_call(raw_name, arguments)
        started = ToolStarted(
            call_id=call_id,
            tool_name=tool_name,
            parameters=parameters,
            raw_tool_name=raw_name,
        )
        self.open_tools[call_id] = started
        self.tool_calls.append(started)
        return [started]

    def _on_tool_update(self, frame: dict[str, Any]) -> list[Action]:
        """Later evidence wins; absent evidence never clears what is held.

        A `tool_execution_start` routinely carries no arguments — the runtime
        has not finished assembling the call. Freezing that empty view would
        leave `parameters` `{}` for the whole run and zero every
        `command_executed` row while the report looked healthy.
        """
        call_id = self._call_id(frame)
        started = self.open_tools.get(call_id)
        if started is None:
            return []
        arguments, key = extract_arguments(frame)
        if not arguments:
            return []
        self.argument_keys_seen.add(key or "")
        self.argument_keys_seen.discard("")
        raw_name = _first_string(frame, TOOL_NAME_KEYS) or started.raw_tool_name
        tool_name, parameters = canonical_tool_call(raw_name, arguments)
        started.raw_tool_name = raw_name
        started.tool_name = tool_name
        started.parameters = parameters
        return []

    def _on_tool_end(self, frame: dict[str, Any]) -> list[Action]:
        call_id = self._call_id(frame)
        self._on_tool_update(frame)
        started = self.open_tools.pop(call_id, None)
        error = frame.get("error")
        result = frame.get("result")
        summary = result if isinstance(result, str) else None
        if summary is None and isinstance(result, dict):
            summary = _text_of(result)
        is_error = bool(error) or bool(frame.get("isError"))
        finished = ToolFinished(
            call_id=call_id,
            status="error" if is_error else "ok",
            summary=summary,
            error=str(error) if error else None,
            result=result,
        )
        if started is not None:
            started.finished = finished
        return [finished]

    def _on_agent_end(self, frame: dict[str, Any]) -> list[Action]:
        """Settle the turn and account for its terminal messages.

        The recorded live frame repeats the completed assistant message here
        after its `message_end` frame. `_accumulate_usage` recognizes the same
        `responseId`, or its `timestamp` when no response id is present, so
        both frame paths remain supported without double charging a case.
        """
        for message in frame.get("messages") or []:
            if isinstance(message, dict):
                self._accumulate_usage(message)
                self._note_error(message)
        terminal = frame.get("isTerminal") is not False
        self.terminal_end_seen = self.terminal_end_seen or terminal
        return [
            AgentFinished(
                terminal=terminal,
                usage=dict(self.usage),
                awaiting_async_work=frame.get("awaitingAsyncWork") is True,
                is_terminal_field=_bool_or_none(frame.get("isTerminal")),
                awaiting_async_work_field=_bool_or_none(frame.get("awaitingAsyncWork")),
            )
        ]

    def _on_extension_error(self, frame: dict[str, Any]) -> list[Action]:
        failure = ExtensionFailed(
            extension_path=str(frame.get("extensionPath") or ""),
            event=str(frame.get("event") or ""),
            error=str(frame.get("error") or ""),
        )
        self.extension_errors.append(failure)
        return [failure]

    # --- closing -----------------------------------------------------------

    def close_open_tools(self) -> list[ToolFinished]:
        """Close every tool still awaiting a result, as `unresolved`.

        A turn that died mid-flight leaves tools open, and the event protocol
        requires every start to be closed.
        """
        closed = []
        for call_id, started in list(self.open_tools.items()):
            finished = ToolFinished(call_id=call_id, status="unresolved", error="no result observed")
            started.finished = finished
            closed.append(finished)
        self.open_tools.clear()
        return closed

    def agent_output(self, *, is_error: bool = False) -> str:
        """The turn's transcript, in the judge-readable shape."""
        return render_agent_output(self.assistant_texts, is_error=is_error)

    # --- internals ---------------------------------------------------------

    def _accumulate_usage(self, message: dict[str, Any]) -> None:
        """Add one assistant message's usage once into the run's total."""
        if message.get("role") != "assistant":
            return
        message_id = message.get("responseId")
        if not isinstance(message_id, str) or not message_id:
            timestamp = message.get("timestamp")
            message_id = (
                timestamp
                if isinstance(timestamp, (str, int)) and not isinstance(timestamp, bool)
                else None
            )
        if message_id is not None:
            if message_id in self._usage_message_ids:
                return
            self._usage_message_ids.add(message_id)
        found, seen = extract_usage(message)
        self.usage_keys_seen.update(seen)
        for bucket, count in found.items():
            self.usage[bucket] = self.usage.get(bucket, 0) + count
        self.price_messages.append({
            "tokens": dict(found),
            "timestamp": message.get("timestamp"),
            "upstream": message.get("upstreamProvider"),
        })

    def _note_error(self, message: dict[str, Any]) -> None:
        """Keep the first provider error an assistant message carries.

        Omp marks a refused provider call on the assistant message itself:
        `stopReason: "error"` with the provider's text in `errorMessage`
        (`fixtures/agent_end_provider_error.json`). The turn still ends with a
        terminal `agent_end`, so without this a refusal such as a 402 reads as
        a completed empty turn.

        An abort is the harness's own doing, not the provider's, so it records
        nothing. A later assistant message that completed without an error
        clears what was held: Omp retries a failed call, and a turn whose retry
        succeeded is a completed turn.
        """
        if message.get("role") != "assistant":
            return
        stop_reason = message.get("stopReason")
        if stop_reason == "aborted":
            return
        text = message.get("errorMessage")
        has_text = isinstance(text, str) and bool(text.strip())
        if has_text or stop_reason == "error":
            if self.error_message is None:
                self.error_message = text.strip() if has_text else "omp reported stopReason error with no errorMessage"
        else:
            self.error_message = None

    def _resync_texts(self) -> None:
        self.assistant_texts = ["".join(parts) for parts in self._message_texts.values()]

    def _call_id(self, frame: dict[str, Any]) -> str:
        call_id = _first_string(frame, CALL_ID_KEYS)
        if call_id:
            return call_id
        self._sequence += 1
        return f"omp_call_{self._sequence}"


# Frames that are part of the protocol and imply no action here. Listed so that
# a type outside BOTH this set and `RECOGNIZED_FRAMES` is real drift rather
# than routine traffic, and reads as such in a crash message.
_SILENT_FRAMES = frozenset(
    {
        "ready",
        "response",
        "agent_start",
        "message_start",
        "available_commands_update",
        "auto_compaction_start",
        "auto_compaction_end",
        "auto_retry_start",
        "auto_retry_end",
        "retry_fallback_applied",
        "retry_fallback_succeeded",
        "model_changed",
        "thinking_level_changed",
        "ttsr_triggered",
        "todo_reminder",
        "todo_auto_clear",
        "irc_message",
        "notice",
        "goal_updated",
        "prompt_result",
        "command_output",
        "session_info_update",
        "config_update",
        "subagent_lifecycle",
        "subagent_progress",
        "subagent_event",
        "rpc_chunk",
    }
)


def _text_of(value: Any) -> str | None:
    """The text carried by a message-shaped payload, whatever it is keyed as.

    Handles the three shapes a message can take: a plain string, an object with
    a `text` or `delta` key, and an object with a `content` list of blocks.
    Thinking blocks are skipped — they are not the reply.
    """
    if isinstance(value, str):
        return value or None
    if not isinstance(value, dict):
        return None
    if str(value.get("type") or "").lower().startswith("thinking"):
        return None
    for key in ("text", "delta"):
        text = value.get(key)
        if isinstance(text, str) and text:
            return text
        if isinstance(text, dict):
            nested = _text_of(text)
            if nested:
                return nested
    content = value.get("content")
    if isinstance(content, str):
        return content or None
    if isinstance(content, list):
        parts = [_text_of(block) for block in content]
        joined = "".join(part for part in parts if part)
        return joined or None
    return None


def _first_string(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    """The first of `keys` holding a non-empty string, at the top level or one
    object deep under `tool` / `toolCall`."""
    sources: list[dict[str, Any]] = [payload]
    for container in ("tool", "toolCall"):
        value = payload.get(container)
        if isinstance(value, dict):
            sources.append(value)
    for source in sources:
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None
