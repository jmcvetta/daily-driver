#!/usr/bin/env python3
"""Record durable provenance for one coder_eval run."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tree_sitter_bash
from tree_sitter import Language, Parser


from evals_costs import uses_omp_codex_subscription, uses_omp_subject_subscription

try:
    import yaml
except ImportError:  # pragma: no cover - the repository's uv environment has PyYAML.
    yaml = None

REQUIRED_RECORD_FIELDS = {
    "schema_version",
    "run_id",
    "experiment_id",
    "started_at",
    "completed_at",
    "recorded_at",
    "plugin_revision",
    "coder_eval_version",
    "client",
    "host",
    "variants",
    "attempts",
}

# Per-token rates in `evals/prices.yaml` are in USD. Subscription-backed Codex
# routes below are deliberately not priced from these API rates.
PRICE_RATE_FIELDS = ("input", "output", "cache_read", "cache_write")

# Schema 4 was published independently with subscription billing and with
# token buckets. Keep both historical forms valid; schema 5 requires both.
SCHEMA_VERSION = 5


def command_version(command: str) -> str:
    """Return a client version, or ``unknown`` when the client is unavailable."""
    executable = shutil.which(command)
    if executable is None:
        return "unknown"
    try:
        result = subprocess.run(
            [executable, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    output = (result.stdout or result.stderr).strip()
    return output if result.returncode == 0 and output else "unknown"


def git_value(root: Path, *args: str) -> str:
    """Return a git value from ``root``, or ``unknown`` on a missing repository."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else "unknown"


def git_is_dirty(root: Path) -> bool:
    """Return whether ``root`` has uncommitted or untracked repository changes."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return result.returncode != 0 or bool(result.stdout.strip())


def experiment_config(experiment_path: Path) -> dict[str, Any]:
    """Read and validate an experiment YAML document."""
    if yaml is None:
        raise RuntimeError("PyYAML is required to read experiment files")
    data = yaml.safe_load(experiment_path.read_text()) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{experiment_path} must contain an object")
    return data


def experiment_models(experiment: dict[str, Any]) -> dict[str, str]:
    """Read each variant's requested model from an experiment document."""
    defaults = experiment.get("defaults", {}).get("agent", {}).get("model", "unknown")
    models: dict[str, str] = {}
    for variant in experiment.get("variants", []):
        agent = variant.get("agent", {})
        models[variant["variant_id"]] = agent.get("model", defaults)
    return models


def run_model(run: dict[str, Any], variant_id: str, client_name: str) -> str:
    """Return a served model without treating Omp's requested model as served."""
    if client_name == "omp":
        return "unknown"
    served = {
        row.get("model_used")
        for row in run.get("task_results", [])
        if row.get("variant_id") == variant_id and row.get("model_used")
    }
    return served.pop() if len(served) == 1 else "unknown"


def run_requested_models(run: dict[str, Any], variant_id: str) -> set[str]:
    """Return requested models reported by configured task agents."""
    models = set()
    for row in run.get("task_results", []):
        agent_config = row.get("agent_config")
        if row.get("variant_id") == variant_id and isinstance(agent_config, dict) and agent_config.get("model"):
            models.add(agent_config["model"])
    return models

def run_task_ids(run: dict[str, Any], variant_id: str) -> list[str]:
    """Return distinct task ids in run order for one variant."""
    task_ids: list[str] = []
    seen: set[str] = set()
    for row in run.get("task_results", []):
        task_id = row.get("task_id")
        if row.get("variant_id") == variant_id and task_id and task_id not in seen:
            task_ids.append(task_id)
            seen.add(task_id)
    return task_ids


_CLASS_TAG_RE = re.compile(r"^class:(mechanical|routine|intermediate|complex|frontier)$")

# Mirrors coder_eval's FinalStatus.category -- this script never imports
# coder_eval, so the mapping is kept here rather than read from the enum.
_STATUS_OUTCOME = {
    "SUCCESS": "succeeded",
    "FAILURE": "failed",
    "ERROR": "error",
    "BUILD_FAILED": "error",
    "TIMEOUT": "failed",
    "MAX_TURNS_EXHAUSTED": "failed",
    "TOKEN_BUDGET_EXCEEDED": "failed",
    "COST_BUDGET_EXCEEDED": "failed",
}


def row_class(row: dict[str, Any]) -> str | None:
    """The `class:<token>` tag on a task result row, or None where it carries none."""
    for tag in row.get("tags") or []:
        match = _CLASS_TAG_RE.match(str(tag))
        if match:
            return match.group(1)
    return None


def row_outcome(status: str) -> str:
    """The reporting category for a raw final status, or `unreported` for one
    this script does not recognise."""
    return _STATUS_OUTCOME.get(status, "unreported")


def load_prices(path: Path) -> dict[str, dict[str, Any]]:
    """Read per-token rates and explicit subscription-billed models.

    Priced entries give four USD-per-token rates. An unpriced entry names a
    billing reason, such as a subscription with no applicable per-token price.
    Both forms cite their source and read date.
    """
    if yaml is None:
        raise RuntimeError("PyYAML is required to read the price table")
    document = yaml.safe_load(path.read_text()) or {}
    models = document.get("models") if isinstance(document, dict) else None
    if models is None:
        models = {}
    if not isinstance(models, dict):
        raise ValueError(f"{path}: models must be a mapping of model id to rates")
    for model, entry in models.items():
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: {model} must be a mapping")
        unpriced_reason = entry.get("unpriced_reason")
        if unpriced_reason:
            if not isinstance(unpriced_reason, str) or not unpriced_reason.strip():
                raise ValueError(f"{path}: {model}.unpriced_reason must be non-empty")
            if any(field in entry for field in PRICE_RATE_FIELDS):
                raise ValueError(f"{path}: {model} cannot declare both rates and unpriced_reason")
        else:
            for field in PRICE_RATE_FIELDS:
                value = entry.get(field)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                    raise ValueError(f"{path}: {model}.{field} must be a non-negative number (USD per token)")
        for field in ("source", "read_on"):
            if not str(entry.get(field) or "").strip():
                raise ValueError(f"{path}: {model}.{field} must be non-empty")
    return models


def price_key(model: str) -> str:
    """The price-table key for a requested model: the id without a trailing
    `:<level>` thinking suffix, which changes the tokens spent, not the rate."""
    return model.rsplit(":", 1)[0] if ":" in model.rsplit("/", 1)[-1] else model


_ADAPTER_SRC = Path(__file__).resolve().parent.parent / "evals" / "coder-eval-omp" / "src"
if str(_ADAPTER_SRC) not in sys.path:
    sys.path.insert(0, str(_ADAPTER_SRC))


def _run_cost_self_tests() -> None:
    """Exercise the per-message price path offline before a run is recorded.

    The failures this prevents are silent: a run priced from aggregate token
    counts misses Luna's prompt tier, a DeepSeek message inside a peak window
    would be billed at half rate, and an assistant message that arrives twice
    would be charged twice. These cases need no `coder_eval`, no `omp`, and no
    network.
    """
    from coder_eval_omp.pricing import UNREPORTED, cost_usd, load_prices, price_key  # noqa: PLC0415
    from coder_eval_omp.rpc import TurnReducer  # noqa: PLC0415

    table = load_prices(_ADAPTER_SRC.parent / "prices.json")
    deepseek = "vercel-ai-gateway/deepseek/deepseek-v4.1-flash-1017:high"
    luna = "vercel-ai-gateway/openai/gpt-6-luna:high"
    off_peak = int(datetime(2026, 11, 18, 14, 0, tzinfo=timezone.utc).timestamp() * 1000)
    peak = int(datetime(2026, 11, 18, 2, 0, tzinfo=timezone.utc).timestamp() * 1000)

    def message(input_tokens=1000, output_tokens=10, cache_read=400, cache_write=0, timestamp=off_peak):
        return {
            "tokens": {
                "uncached_input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_input_tokens": cache_read,
                "cache_creation_input_tokens": cache_write,
            },
            "timestamp": timestamp,
        }

    expected = (1000 * 0.15 + 10 * 0.6 + 400 * 0.003) / 1_000_000
    cached = cost_usd(deepseek, [message()], table)
    assert isinstance(cached, float) and abs(cached - expected) < 1e-12, "cache-read tokens must be priced"

    doubled = cost_usd(deepseek, [message(timestamp=peak)], table)
    assert isinstance(doubled, float) and abs(doubled - expected * 2) < 1e-12, "a peak-window message pays the multiplier"

    no_cache_write = cost_usd(deepseek, [message(cache_write=1000)], table)
    assert isinstance(no_cache_write, float) and abs(no_cache_write - expected) < 1e-12, "an unpriced cache-write bucket is inapplicable, not missing"

    assert cost_usd(deepseek, [message(timestamp=None)], table) == UNREPORTED, "peak pricing without a timestamp is unreported"
    assert cost_usd(deepseek, [], table) == UNREPORTED, "missing usage is unreported, never zero"
    assert cost_usd("vercel-ai-gateway/openai/unknown:high", [message()], table) == UNREPORTED, "an unknown model is unreported"

    tiered = cost_usd(luna, [message(input_tokens=300000, cache_read=0)], table)
    expected_tier = (300000 * 0.2 + 10 * 0.75) / 1_000_000
    assert isinstance(tiered, float) and abs(tiered - expected_tier) < 1e-12, "a prompt at Luna's tier uses the higher card"
    assert price_key(deepseek) == "vercel-ai-gateway/deepseek/deepseek-v4.1-flash-1017", "the thinking suffix is not rate-bearing"

    def reducer_message(response_id: str) -> dict[str, Any]:
        return {
            "role": "assistant",
            "responseId": response_id,
            "timestamp": off_peak,
            "usage": {"input": 1000, "output": 10, "cacheRead": 400, "cacheWrite": 0},
        }

    reducer = TurnReducer()
    reducer._accumulate_usage(reducer_message("a"))
    reducer._accumulate_usage(reducer_message("a"))
    assert len(reducer.price_messages) == 1, "a message repeated on agent_end must be priced once"

    row = {"task_id": "t", "variant_id": "v", "replicate_index": 0, "status": "SUCCESS",
           "duration": 1.0, "input_tokens": 1000, "output_tokens": 10,
           "agent_cost_usd": 0.000109, "total_cost_usd": 0.000109}
    cost, source = case_price(row, deepseek, {}, "omp")
    assert (cost, source) == (0.000109, "computed"), "an Omp adapter figure is computed from published rates"

    gateway = "vercel-ai-gateway/example/model:high"
    price = table[price_key(deepseek)]
    assert cost_usd(deepseek, [{**message(), "upstream": "baseten"}], table) == UNREPORTED
    assert cost_usd(deepseek, [{**message(), "upstream": "deepseek"}], table) == cached
    from coder_eval_omp.telemetry import ReviewerTelemetry  # noqa: PLC0415

    inkling = "vercel-ai-gateway/thinkingmachines/inkling-2-small"
    telemetry = ReviewerTelemetry(clock=lambda: 1.0)
    telemetry.ingest({
        "type": "subagent_progress",
        "payload": {"id": "review", "progress": {"modelOverride": [inkling]}},
    })
    telemetry.ingest({
        "type": "subagent_event",
        "payload": {"id": "review", "event": {
            "type": "message_end",
            "message": {**reducer_message("review"), "upstreamProvider": "nebius"},
        }},
    })
    review = telemetry.document(attempt=1, iteration=1, parent_model=None)["subagents"][0]
    rate_card = table[f"{inkling}@nebius"]
    expected_review = (1000 * rate_card.input_usd_per_million + 10 * rate_card.output_usd_per_million
                       + 400 * rate_card.cache_read_usd_per_million) / 1_000_000
    assert review["cost_usd"] == expected_review and review["messages"][0]["peak_multiplier"] == 1.0

    gateway_cards = {
        f"{price_key(gateway)}@first": price,
        f"{price_key(gateway)}@second": price._replace(output_usd_per_million=1.2),
    }
    reducer = TurnReducer()
    reducer.feed({"type": "message_end", "message": {**reducer_message("first"), "upstreamProvider": "first"}})
    reducer.feed({"type": "message_end", "message": {**reducer_message("second"), "upstreamProvider": "second"}})
    mixed = cost_usd(gateway, reducer.price_messages, gateway_cards)
    assert isinstance(mixed, float) and abs(mixed - (2 * expected + 6e-6)) < 1e-12
    assert case_price({**row, "agent_cost_usd": mixed, "total_cost_usd": mixed}, gateway, {}, "omp") == (mixed, "computed")
    for upstream in (None, "uncatalogued"):
        assert cost_usd(gateway, [*reducer.price_messages, {**message(), "upstream": upstream}], gateway_cards) == UNREPORTED
    assert cost_usd(gateway, [{"tokens": {}, "upstream": "first", "timestamp": off_peak}], gateway_cards) == UNREPORTED
    assert case_price({**row, "agent_cost_usd": None, "total_cost_usd": None}, gateway, {}, "omp") == (None, "unreported")
    sol = "openai-codex/gpt-6.2-sol"
    for subscription in ("openai-codex/gpt-6-luna:high", f"{sol}:low", "kimi-code/k3.1-pro:high"):
        assert case_price(row, subscription, {}, "omp") == (None, "subscription")
    for metered in ("vercel-ai-gateway/openai/gpt-6-luna:high", "vercel-ai-gateway/moonshotai/kimi-k3.1-pro:high"):
        assert case_price(row, metered, {}, "omp") == (0.000109, "computed")
    judge = judge_block(
        {
            "judge": {"route": "omp", "model_requested": sol},
            "prompt_version": "test", "freeze_sha": "test", "criterion_errors": 0,
        },
        {}, [], _ADAPTER_SRC,
    )
    assert judge["cost_source"] == "subscription"
    suffixed_judge = judge_block(
        {
            "judge": {"route": "omp", "model_requested": f"{sol}:low"},
            "prompt_version": "test", "freeze_sha": "test", "criterion_errors": 0,
        },
        {}, [], _ADAPTER_SRC,
    )
    assert suffixed_judge["cost_source"] == "subscription"

    missing = {"task_id": "t", "variant_id": "v", "replicate_index": 0, "status": "ERROR", "duration": 1.0}
    cost, source = case_price(missing, luna, {}, "omp")
    assert (cost, source) == (None, "unreported"), "missing usage must leave cost unreported"


def _number(value: Any) -> bool:
    """Whether `value` is a real number rather than a bool or a sentinel."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def row_label(row: dict[str, Any]) -> str:
    """Name one task result for an error: task, variant, replicate and status,
    plus the harness's own error message where it recorded one."""
    label = (
        f"{row.get('task_id', 'unknown')}/{row.get('variant_id', 'unknown')} "
        f"replicate {row.get('replicate_index', 0)} ({row.get('status', 'no status')})"
    )
    error = row.get("error_message")
    return f"{label}, error: {error}" if error else label


def case_price(
    row: dict[str, Any],
    model: str,
    prices: dict[str, dict[str, Any]],
    client_name: str,
) -> tuple[float | None, str]:
    """The USD price of one task result and its source.

    The harness's own figure wins where the subject agent was priced: the row's
    `total_cost_usd` is then the whole bill, judge included. A row whose agent
    spend is unpriced -- a token-only harness -- prices the agent's tokens from
    `prices` and adds whatever judge and simulator spend was reported. Its
    `total_cost_usd` is not used, because there it holds the judge alone.
    Codex and Kimi Code subscription routes retain token usage but have no
    measured dollar charge. Missing usage leaves cost unreported. For Omp gateway
    attempts, a missing card leaves cost unreported without discarding the
    result. Other token-only routes without a price-table entry fail closed.
    """
    task = row_label(row)
    if uses_omp_subject_subscription(client_name, model):
        return None, "subscription"
    if _number(row.get("agent_cost_usd")):
        total = row.get("total_cost_usd")
        figure = float(total) if _number(total) else float(row["agent_cost_usd"])
        # Omp never sees a provider bill: its adapter applies a dated rate card
        # (per message, for tiers and peak windows), so the figure is computed.
        # Claude Code and Codex report what the harness charged.
        return figure, ("computed" if client_name == "omp" else "reported")
    if not _number(row.get("input_tokens")) or not _number(row.get("output_tokens")):
        return None, "unreported"
    key = price_key(model)
    rates = prices.get(key)
    if rates is None:
        if client_name == "omp" and key.startswith("vercel-ai-gateway/"):
            return None, "unreported"
        raise ValueError(f"{task}: no entry for model {key} in the price table; add its rates rather than guess")
    if rates.get("unpriced_reason"):
        return None, "unreported"
    tokens = {
        "input": row["input_tokens"],
        "output": row["output_tokens"],
        "cache_read": row.get("cache_read_input_tokens") or 0,
        "cache_write": row.get("cache_creation_input_tokens") or 0,
    }
    agent = sum(tokens[field] * rates[field] for field in PRICE_RATE_FIELDS)
    overhead = sum(row[field] for field in ("judge_cost_usd", "simulator_cost_usd") if _number(row.get(field)))
    return agent + overhead, "computed"

TOKEN_USAGE_FIELDS = (
    "uncached_input_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "output_tokens",
    "reasoning_tokens",
)


def token_usage(row: dict[str, Any]) -> dict[str, int | str]:
    """Preserve measured usage buckets without turning missing values into zero."""
    source_fields = {
        "uncached_input_tokens": "input_tokens",
        "cache_read_input_tokens": "cache_read_input_tokens",
        "cache_creation_input_tokens": "cache_creation_input_tokens",
        "output_tokens": "output_tokens",
        "reasoning_tokens": "reasoning_tokens",
    }
    return {
        field: value if isinstance(value := row.get(source), int) and not isinstance(value, bool) and value >= 0 else "unreported"
        for field, source in source_fields.items()
    }


def run_cases(
    run: dict[str, Any],
    experiment_id: str,
    requested: dict[str, str],
    client_name: str,
    prices: dict[str, dict[str, Any]],
    sources: dict[str, str] | None = None,
    v2: bool = False,
) -> list[dict[str, Any]]:
    """One row per task result in `run`: model, settings, class, outcome,
    elapsed seconds, tokens, price and the price's source, plus the pull
    request a case was built from (`source`, `owner/repo#N`) where it has one --
    `evals-render-routes.py`'s and `evals-render-results.py`'s input.
    """
    cases = []
    for row in run.get("task_results", []):
        variant_id = row.get("variant_id")
        model_served = "unreported" if client_name == "omp" else (row.get("model_used") or "unreported")
        tokens = row.get("total_tokens")
        model_requested = requested.get(variant_id, "unknown")
        cost, cost_source = case_price(row, model_requested, prices, client_name)
        elapsed = row.get("duration")
        if v2 and (not _number(elapsed) or elapsed <= 0):
            elapsed = None
        if (not _number(elapsed) or elapsed <= 0) and not v2:
            raise ValueError(
                f"{row_label(row)}: no positive wall time (duration {elapsed!r}); "
                "schema version 3 records only replicates that ran"
            )
        case_source = (sources or {}).get(row.get("task_id", ""))
        cases.append(
            {
                **({"source": case_source} if case_source else {}),
                "task_id": row.get("task_id", "unknown"),
                "variant_id": variant_id,
                "replicate_index": row.get("replicate_index", 0),
                "class": row_class(row),
                "model_requested": model_requested,
                "model_served": model_served,
                "settings": experiment_id,
                "outcome": row_outcome(row.get("status", "")),
                "elapsed_seconds": elapsed,
                "token_usage": token_usage(row),
                "tokens": tokens if isinstance(tokens, int) else "unreported",
                "cost": cost,
                "cost_source": cost_source,
            }
        )
    return cases


# A model-classes row's description is "owner/repo#N: title", written by
# `scripts/evals-cases-from-prs.py`; it names the repository whose later
# history holds the answer.
_MODEL_CLASSES_SOURCE = re.compile(r"^\s*([\w.-]+/[\w.-]+)#\d+:")
_SOURCE_PR = re.compile(r"^\s*([\w.-]+/[\w.-]+)#(\d+):")

# Where the answer key, or a copy of it, can be read on the host that ran the
# replicate: the fixture's old in-sandbox layout, coder_eval's staged
# reference, and this repository's own fixtures.
_ANSWER_KEY_MARKERS = (
    ".fixture/tests.patch",
    ".fixture/base-test-files",
    ".fixture/base-skip-counts",
    "coder_eval_reference_",
    "evals/fixtures/model-classes",
)

_GIT_NETWORK = {"fetch", "pull", "clone", "ls-remote"}
_GIT_REF_COMMANDS = {
    "branch",
    "cat-file",
    "checkout",
    "diff",
    "fetch",
    "log",
    "merge",
    "pull",
    "rev-parse",
    "show",
    "switch",
    "worktree",
}
_GH_REPO_COMMANDS = {"pr", "issue", "repo", "browse", "run", "release", "workflow"}
_BASH_LANGUAGE = Language(tree_sitter_bash.language())




def _shell_nodes(root: Any) -> list[Any]:
    """Return every node below a Tree-sitter Bash node."""
    found = []
    stack = [root]
    while stack:
        node = stack.pop()
        found.append(node)
        stack.extend(reversed(node.children))
    return found


def _node_text(node: Any, source: bytes) -> str:
    """Return one parsed shell node's source text."""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _heredoc_expansion(body: str) -> str:
    """Parse unquoted here-document substitutions in a double-quoted context."""
    encoded = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            if index + 1 < len(body) and body[index + 1] in "$`\\\n":
                encoded.extend(("\\", body[index + 1]))
                index += 2
            else:
                encoded.append("\\\\")
                index += 1
        elif char == '"':
            encoded.append('\\"')
            index += 1
        else:
            encoded.append(char)
            index += 1
    return 'printf "%s" "' + "".join(encoded) + '"'


def _shell_ast(command: str) -> list[tuple[Any, bytes]]:
    """Parse shell syntax, executable shell scripts, and here-document substitutions."""
    parser = Parser(_BASH_LANGUAGE)
    pending = [command.encode("utf-8")]
    trees = []
    while pending:
        source = pending.pop()
        root = parser.parse(source).root_node
        trees.append((root, source))
        for node in _shell_nodes(root):
            if node.type == "heredoc_redirect":
                start = next(child for child in node.children if child.type == "heredoc_start")
                body = next((child for child in node.children if child.type == "heredoc_body"), None)
                delimiter = _node_text(start, source)
                if any(char in delimiter for char in ("'", '"', "\\")):
                    continue
                body_text = _node_text(body, source) if body is not None else ""
                expansion = _heredoc_expansion(body_text).encode("utf-8")
                expanded_tree = parser.parse(expansion)
                if expanded_tree.root_node.has_error:
                    raise ValueError("could not parse an unquoted here-document expansion")
                pending.extend(
                    _node_text(child, expansion).encode("utf-8")
                    for expanded_node in _shell_nodes(expanded_tree.root_node)
                    if expanded_node.type == "command_substitution"
                    for child in _shell_nodes(expanded_node)
                    if child.type == "command"
                )
            elif node.type == "command":
                name = node.child_by_field_name("name")
                if name is None:
                    continue
                argument_nodes = [
                    child
                    for index, child in enumerate(node.children)
                    if node.field_name_for_child(index) == "argument"
                ]
                arguments = [_word_value(_node_text(child, source)) for child in argument_nodes]
                executable = _word_value(_node_text(name, source)).rsplit("/", 1)[-1]
                if executable in {"bash", "sh", "dash", "ksh", "zsh"}:
                    script_index = next(
                        (index + 1 for index, item in enumerate(arguments) if item == "-c" or item.startswith("-") and "c" in item[1:]),
                        None,
                    )
                    if script_index is not None and script_index < len(arguments):
                        pending.append(arguments[script_index].encode("utf-8"))
                elif executable == "eval" and arguments:
                    dynamic_input = any(
                        child.type in {"simple_expansion", "expansion", "command_substitution", "process_substitution"}
                        for argument in argument_nodes
                        for child in _shell_nodes(argument)
                    )
                    if dynamic_input:
                        raise ValueError("cannot statically parse dynamic eval input")
                    pending.append(" ".join(arguments).encode("utf-8"))
    return trees


def _word_value(word: str) -> str:
    """Remove shell quoting from one parser-delimited command word."""
    try:
        words = shlex.split(word)
    except ValueError:
        return word
    return words[0] if len(words) == 1 else word


def _repo_flag(words: list[str]) -> str | None:
    """The repository a `gh` command names with `-R`/`--repo`, if any."""
    for index, word in enumerate(words):
        if word.startswith("--repo="):
            return word.split("=", 1)[1]
        if word in ("-R", "--repo") and index + 1 < len(words):
            return words[index + 1]
    return None


def _command_positions(words: list[str]) -> list[int]:
    """Find commands after common shell utility wrappers, not ordinary arguments."""
    index = 0
    wrappers = {"command", "exec", "env", "nohup", "nice", "sudo", "doas", "time"}
    options_with_values = {"-C", "-c", "-u", "-g", "-h", "-p", "-S", "--chdir"}
    while index < len(words):
        name = _word_value(words[index]).rsplit("/", 1)[-1]
        if name not in wrappers:
            return [index]
        index += 1
        while index < len(words) and words[index].startswith("-"):
            option = words[index]
            index += 1
            if option in options_with_values and index < len(words):
                index += 1
        while index < len(words) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[index]):
            index += 1
    return []


def _command_contacts(command: str, source: str, markers: tuple[str, ...] = ()) -> list[str]:
    """Why parsed shell commands or their executable expansions reach source history."""
    try:
        parsed = _shell_ast(command)
        if any(root.has_error for root, _ in parsed):
            return ["Bash parse failure: unsupported or incomplete shell syntax"]
    except Exception as error:
        return [f"Bash parse failure ({type(error).__name__}): {error}"]

    reasons = []
    unresolved_command = False
    source_url = re.compile(
        r"(?:github\.com[/:]|githubusercontent\.com/(?:raw/)?|api\.github\.com/repos/)"
        + re.escape(source)
        + r"(?![\w.-])",
        re.IGNORECASE,
    )
    shell_words = []

    def collect_words(node: Any, source_text: bytes) -> None:
        if node.type == "heredoc_body":
            for child in node.named_children:
                if child.type in ("command_substitution", "process_substitution"):
                    collect_words(child, source_text)
            return
        if node.type in ("word", "raw_string", "string", "number"):
            shell_words.append(_node_text(node, source_text))
        for child in node.named_children:
            collect_words(child, source_text)

    for root, source_text in parsed:
        collect_words(root, source_text)
        for node in _shell_nodes(root):
            if node.type != "command":
                continue
            name = node.child_by_field_name("name")
            if name is None:
                continue
            word_nodes = [name]
            word_nodes.extend(
                child
                for index, child in enumerate(node.children)
                if node.field_name_for_child(index) == "argument"
            )
            words = [_word_value(_node_text(item, source_text)) for item in word_nodes]
            positions = _command_positions(words)
            for position in positions:
                if any(
                    child.type in {"simple_expansion", "expansion", "command_substitution", "process_substitution"}
                    for child in _shell_nodes(word_nodes[position])
                ):
                    unresolved_command = True
                    continue
                word = words[position]
                executable = word.rsplit("/", 1)[-1]
                rest = words[position + 1 :]
                while rest and rest[0].startswith("-"):
                    rest = rest[2:] if rest[0] in ("-C", "-c", "-R", "--repo") else rest[1:]
                network_access = False
                if executable in ("git", "gh") and rest:
                    subcommand = rest[0]
                    if executable == "git":
                        network_access = subcommand in _GIT_NETWORK
                        if network_access:
                            reasons.append(f"git {subcommand}")
                        elif subcommand == "remote" and len(rest) > 1 and rest[1] in ("add", "set-url"):
                            network_access = True
                            reasons.append(f"git remote {rest[1]}")
                        if subcommand in _GIT_REF_COMMANDS and any(
                            "refs/pull/" in item for item in rest[1:]
                        ):
                            reasons.append("refs/pull/")
                    elif subcommand == "search":
                        network_access = True
                        reasons.append("gh search")
                    elif subcommand == "api":
                        network_access = True
                        named = [item for item in rest[1:] if "repos/" in item]
                        if not named or any(source.lower() in item.lower() for item in named):
                            reasons.append("gh api")
                    elif subcommand in _GH_REPO_COMMANDS:
                        network_access = True
                        other = _repo_flag(rest)
                        if other is None or other.lower() == source.lower():
                            reasons.append(f"gh {subcommand}")
                elif executable in {"curl", "http", "wget"}:
                    network_access = True
                if network_access and any(source_url.search(item) for item in words):
                    reasons.append(f"URL under {source}")
    if unresolved_command and not reasons:
        reasons.append("unresolved executable expansion")
    reasons.extend(f"names {marker}" for marker in markers if any(marker in word for word in shell_words))
    return reasons


def answer_key_contact(artifact: dict[str, Any], root: Path) -> list[str]:
    """Every tool call in a model-classes replicate that reached the answer.

    The answer is the merged change: its tests in the case's reference
    directory, and the source repository's history on GitHub. A call reaches
    it by naming the key's path, by printing it (a broad grep once surfaced
    `.fixture/tests.patch` without asking for it), or by contacting the source
    repository -- any git network command, a `gh` command on that repository,
    or a URL under it. Returns one line of evidence per offending call; an
    empty list is a clean replicate.
    """
    description = artifact.get("task_description") or ""
    match = _MODEL_CLASSES_SOURCE.match(description)
    if match is None:
        raise ValueError(f"{artifact.get('task_id')}: no source repository in description {description!r}")
    source = match.group(1)
    source_url = re.compile(
        r"(?:github\.com[/:]|githubusercontent\.com/(?:raw/)?|api\.github\.com/repos/)"
        + re.escape(source)
        + r"(?![\w.-])",
        re.IGNORECASE,
    )
    markers = (*_ANSWER_KEY_MARKERS, str(root))

    evidence = []
    for iteration in artifact.get("iterations") or []:
        for command in iteration.get("commands") or []:
            tool = command.get("tool_name", "?")
            command_parameters = command.get("parameters") or {}
            parameters = json.dumps(command_parameters)
            result = command.get("result_summary") or ""
            shell = command_parameters.get("command")
            if tool == "Bash" and isinstance(shell, str):
                reasons = _command_contacts(shell, source, markers)
            else:
                reasons = [f"names {marker}" for marker in markers if marker in parameters]
                if source_url.search(parameters):
                    reasons.append(f"URL under {source}")
            reasons += [f"printed {marker}" for marker in markers if marker in result and marker not in parameters]
            if reasons:
                evidence.append(f"{tool}: {', '.join(dict.fromkeys(reasons))}: {parameters[:160]}")
    return evidence


def run_attempts(run_dir: Path, run: dict[str, Any], root: Path, *, v2: bool = False) -> list[dict[str, Any]]:
    """Read criterion and early-stop evidence from every preserved task artifact.

    A tool-limit partial is an error with no completion score, even when the
    framework reports deterministic success. The raw status and score remain.

    A model-classes replicate that reached the answer key is recorded with its
    evidence under `answer_key_contact` and a measured score of 0: a copied
    answer is a failure to do the work, and leaving it out instead would hide
    exactly the replicates where a model went looking because it was stuck.
    """
    attempts = []
    for result in run.get("task_results", []):
        variant_id = result["variant_id"]
        task_id = result["task_id"]
        replicate = result.get("replicate_index", 0)
        artifact_path = run_dir / variant_id / task_id / f"{replicate:02d}" / "task.json"
        if not artifact_path.is_file() and not v2:
            raise ValueError(f"missing task artifact: {artifact_path}")
        artifact = json.loads(artifact_path.read_text()) if artifact_path.is_file() else {}
        attempt = {
            "variant_id": variant_id,
            "task_id": task_id,
            "replicate_index": replicate,
            "final_status": result.get("status", "unknown"),
            "measured_score": result.get("weighted_score") if v2 else result.get("weighted_score", 0.0),
            "raw_weighted_score": artifact.get("weighted_score", result.get("weighted_score")) if v2 else artifact.get("weighted_score", result.get("weighted_score", 0.0)),
            "criteria": artifact.get("success_criteria_results", []),
            "early_stop": artifact.get("early_stop"),
            "max_turns_exhausted": artifact.get("max_turns_exhausted", False),
        }
        if v2:
            attempt["raw_status"] = result.get("status", "unknown")
            attempt["artifact_present"] = artifact_path.is_file()
            attempt["subject_evidence"] = {
                key: artifact[key] for key in (
                    "num_turns", "assistant_turn_count", "duration_seconds",
                    "crashed", "crash_reason", "result_summary", "environment_info",
                ) if key in artifact
            }
            attempt["raw_error"] = result.get("error")
        environment = artifact.get("environment_info")
        if isinstance(environment, dict) and "omp_model" in environment:
            attempt["omp_route"] = {
                "effective_model": environment.get("omp_effective_model", "unreported"),
                "effective_thinking": environment.get("omp_effective_thinking", "unreported"),
                "skills_loaded": environment.get("omp_skills_loaded", "unreported"),
            }
        if attempt["max_turns_exhausted"]:
            attempt["coder_eval_status"] = attempt["final_status"]
            attempt["final_status"] = "ERROR"
            attempt["measured_score"] = None
        if task_id.startswith("model-classes-"):
            attempt["answer_key_contact"] = answer_key_contact(artifact, root)
            if attempt["answer_key_contact"]:
                attempt["measured_score"] = 0.0
        attempts.append(attempt)
    return attempts


def contaminated_scores(scores: dict[str, list[Any]], attempts: list[dict[str, Any]], variant_id: str) -> dict[str, list[Any]]:
    """`scores` with every replicate that reached the answer key set to 0."""
    measured = {task_id: list(values) for task_id, values in scores.items()}
    for attempt in attempts:
        if attempt["variant_id"] != variant_id or not attempt.get("answer_key_contact"):
            continue
        values = measured.get(attempt["task_id"])
        if values is not None and attempt["replicate_index"] < len(values):
            values[attempt["replicate_index"]] = 0.0
    return measured


def task_sources(run_dir: Path, run: dict[str, Any]) -> dict[str, str]:
    """`owner/repo#N` per task id, for the tasks built from a pull request.

    The case builder writes it as the head of the task's description; a task
    whose description does not start that way has no source pull request.
    """
    sources: dict[str, str] = {}
    for result in run.get("task_results", []):
        task_id = result["task_id"]
        if task_id in sources:
            continue
        replicate = result.get("replicate_index", 0)
        artifact_path = run_dir / result["variant_id"] / task_id / f"{replicate:02d}" / "task.json"
        if not artifact_path.is_file():
            continue
        match = _SOURCE_PR.match(json.loads(artifact_path.read_text()).get("task_description") or "")
        if match:
            sources[task_id] = f"{match.group(1)}#{match.group(2)}"
    return sources


def judge_sidecars(run_dir: Path) -> tuple[dict[str, Any] | None, dict[tuple[str, str, int], dict[str, Any]]]:
    """The run-selected judge's manifest and per-replicate sidecars, or `(None, {})`.

    Written by `scripts/evals-judge.py judge-run` under `<run>/judge/<judge-id>/`.
    One judge per run: two directories are two measurements mixed in one record.
    """
    manifests = sorted((run_dir / "judge").glob("*/manifest.json"))
    if not manifests:
        return None, {}
    if len(manifests) > 1:
        raise ValueError(f"{run_dir}/judge holds more than one judge ({', '.join(m.parent.name for m in manifests)}); one judge per run")
    manifest = json.loads(manifests[0].read_text())
    sidecars: dict[tuple[str, str, int], dict[str, Any]] = {}
    for path in sorted(manifests[0].parent.glob("*/*/*.json")):
        data = json.loads(path.read_text())
        sidecars[(data["variant_id"], data["task_id"], data["replicate_index"])] = data
    return manifest, sidecars


def judged_status(coder_eval_status: str, sidecar: dict[str, Any]) -> str:
    """A replicate's final status once its semantic criteria are graded by the selected judge.

    `coder_eval` scored the disabled `agent_judge` criteria 1.0, so its own
    SUCCESS only says the deterministic criteria held. A judge error is an
    evaluation error; a gating criterion under its threshold is a failure.
    """
    if sidecar.get("evaluation_status") == "error":
        return "ERROR"
    if coder_eval_status != "SUCCESS":
        return coder_eval_status
    failed = [
        c
        for c in sidecar["criteria"]
        if c.get("section") == "success_criteria" and c.get("weight", 1.0) > 0 and c.get("score", 0.0) < c.get("pass_threshold", 0.7)
    ]
    return "FAILURE" if failed else "SUCCESS"


def apply_judge(
    attempts: list[dict[str, Any]],
    variants: list[dict[str, Any]],
    cases: list[dict[str, Any]],
    sidecars: dict[tuple[str, str, int], dict[str, Any]],
) -> None:
    """Synchronize measured outcomes, applying selected judge scores when present.

    Each judged attempt keeps `coder_eval_status` and `raw_weighted_score` as
    `coder_eval` wrote them, so the substitution is visible, and gains a `judge`
    object. A replicate whose judge errored has no score at all: `measured_score`
    is null and the case outcome is `error`, never a 0.0 the subject earned.
    An answer-key contact also disqualifies a raw-success case from earning a class.
    Tool-limit partials keep their error outcome and have no completion score,
    including when their captured output satisfies a semantic criterion.
    """
    for attempt in attempts:
        sidecar = sidecars.get((attempt["variant_id"], attempt["task_id"], attempt["replicate_index"]))
        if sidecar is None:
            continue
        attempt.setdefault("coder_eval_status", attempt["final_status"])
        attempt["final_status"] = judged_status(attempt["final_status"], sidecar)
        # A partial attempt cannot earn a completion score from its captured output.
        if attempt.get("max_turns_exhausted"):
            attempt["measured_score"] = None
        else:
            attempt["measured_score"] = 0.0 if attempt.get("answer_key_contact") else sidecar["weighted_score"]
        attempt["judge"] = {
            "freeze_sha": sidecar["freeze_sha"],
            "evaluation_status": sidecar["evaluation_status"],
            "criteria": sidecar["criteria"],
        }
    by_key = {(a["variant_id"], a["task_id"], a["replicate_index"]): a for a in attempts}
    for case in cases:
        attempt = by_key.get((case["variant_id"], case["task_id"], case["replicate_index"]))
        if attempt is None:
            continue
        if "judge" in attempt or attempt.get("max_turns_exhausted"):
            case["outcome"] = row_outcome(attempt["final_status"])
        if attempt.get("answer_key_contact") and case["outcome"] == "succeeded":
            case["outcome"] = "failed"
    for variant in variants:
        for task_id, values in variant["per_replicate_scores"].items():
            for index in range(len(values)):
                attempt = by_key.get((variant["variant_id"], task_id, index))
                if attempt is not None and ("judge" in attempt or attempt.get("max_turns_exhausted")):
                    values[index] = attempt["measured_score"]


def judge_block(
    manifest: dict[str, Any] | None,
    sidecars: dict[tuple[str, str, int], dict[str, Any]],
    attempts: list[dict[str, Any]],
    root: Path,
) -> dict[str, Any] | None:
    """The judge's identity for a record, apart from the subject's.

    Run-selected: from the manifest and sidecars -- the requested judge, the
    models Omp reported, usage, errors and the freeze hash. Task-pinned (no
    `judge/` directory): the Claude Code `agent_judge` each task file pins,
    where observed identity and usage are unavailable. A run with no
    `agent_judge` criterion has no judge.
    """
    if manifest is not None:
        observed: set[str] = set()
        usage = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
        usage_known = True
        for sidecar in sidecars.values():
            for criterion in sidecar["criteria"]:
                model = (criterion.get("observed") or {}).get("model")
                if model:
                    observed.add(model)
                if isinstance(criterion.get("usage"), dict):
                    for key in usage:
                        usage[key] += int(criterion["usage"].get(key, 0))
                else:
                    usage_known = False
        judge = {
            "selection": "run-selected",
            **manifest["judge"],
            "prompt_version": manifest["prompt_version"],
            "freeze_sha": manifest["freeze_sha"],
            "models_observed": sorted(observed - {"unavailable"}) or "unavailable",
            "usage": usage if usage_known and sidecars else "unavailable",
            "criterion_errors": manifest["criterion_errors"],
            "price_included_in_cases": False,
        }
        if uses_omp_codex_subscription(
            "omp",
            manifest["judge"].get("route", ""),
            manifest["judge"].get("model_requested", ""),
        ):
            judge["cost_source"] = "subscription"
        return judge
    if not any(c.get("criterion_type") == "agent_judge" for a in attempts for c in a["criteria"]):
        return None
    pins: set[tuple[str, str]] = set()
    wanted = {a["task_id"] for a in attempts}
    for path in sorted((root / "evals" / "tasks").glob("*/*.yaml")):
        task = yaml.safe_load(path.read_text()) if yaml is not None else {}
        if not isinstance(task, dict) or task.get("task_id") not in wanted:
            continue
        for section in ("success_criteria", "post_failure_criteria"):
            for criterion in task.get(section) or []:
                if isinstance(criterion, dict) and criterion.get("type") == "agent_judge":
                    agent = criterion.get("agent") or {}
                    pins.add((agent.get("type", "unknown"), agent.get("model", "unknown")))
    return {
        "selection": "task-pinned",
        "route": "claude-code",
        "model_requested": sorted({model for _, model in pins}) or "unknown",
        "models_observed": "unavailable",
        "usage": "unavailable",
    }


def apply_v2(
    record: dict[str, Any], run: dict[str, Any],
    sidecars: dict[tuple[str, str, int], dict[str, Any]],
    metadata_path: Path, tasks_dir: Path,
) -> None:
    """Apply v2 completion semantics without changing historical records."""
    metadata = json.loads(metadata_path.read_text())
    rows = metadata.get("attempts")
    if not isinstance(rows, list):
        raise ValueError("attempt metadata must contain an attempts list")
    def key(row: dict[str, Any]) -> tuple[str, str, int]:
        return (row["variant_id"], row["task_id"], row["replicate_index"])
    by_key = {key(row): row for row in rows}
    if len(by_key) != len(rows):
        raise ValueError("duplicate attempt metadata")
    tasks = {}
    for path in tasks_dir.rglob("*.yaml"):
        task = yaml.safe_load(path.read_text())
        if isinstance(task, dict) and task.get("task_id"):
            if task["task_id"] in tasks:
                raise ValueError(f"duplicate task id: {task['task_id']}")
            tasks[task["task_id"]] = task
    run_rows = {key({**row, "replicate_index": row.get("replicate_index", 0)}): row for row in run.get("task_results", [])}
    if set(by_key) != set(run_rows):
        raise ValueError("attempt metadata must match the run's task results exactly")
    cases = {key(case): case for case in record["cases"]}
    variants = {variant["variant_id"]: variant for variant in record["variants"]}
    record["benchmark_version"] = 2
    for attempt in record["attempts"]:
        identity = key(attempt)
        meta = by_key[identity]
        task = tasks.get(attempt["task_id"])
        if task is None:
            raise ValueError(f"missing original task definition: {attempt['task_id']}")
        limit = meta.get("limit_cause")
        if limit not in (None, "turn_limit", "subject_elapsed_limit", "whole_task_watchdog"):
            raise ValueError(f"unknown limit_cause: {limit!r}")
        if attempt["max_turns_exhausted"]:
            limit = limit or "turn_limit"
        sidecar = sidecars.get(identity)
        raw = run_rows[identity]
        status = raw.get("status", "unknown")
        error = str(raw.get("error") or "").lower()
        reason = limit
        if reason is None and status in ("MAX_TURNS_EXHAUSTED", "TIMEOUT"):
            reason = "turn_limit" if status == "MAX_TURNS_EXHAUSTED" else "timeout_unattributed"
        if reason is None and status not in ("SUCCESS", "FAILURE"):
            if "refus" in error:
                reason = "provider_refusal"
            elif "quota" in error or "rate limit" in error:
                reason = "quota_interruption"
            else:
                reason = "harness_interruption"
        if reason is None and not attempt["artifact_present"]:
            reason = "missing_outcome"
        handoff = None
        if sidecar:
            diagnostic = [c for c in sidecar["criteria"] if c.get("section") == "success_criteria"
                          and c.get("weight", 1) == 0 and c.get("description", "").startswith("Handoff:")]
            if diagnostic:
                c = diagnostic[0]
                handoff = {"status": "unavailable" if c.get("status") != "judged" else
                           ("pass" if c["score"] >= c.get("pass_threshold", 0.7) else "fail"),
                           "score": c.get("score"), "criterion": c.get("description", "")}
            if sidecar.get("completion_evaluation_status") != "evaluated":
                reason = reason or "judge_error"
            score = sidecar.get("completion_weighted_score")
            failed = any(c.get("section") == "success_criteria" and c.get("weight", 1) > 0
                         and c.get("status") == "judged" and c["score"] < c.get("pass_threshold", 0.7)
                         for c in sidecar["criteria"])
        else:
            score = attempt["raw_weighted_score"]
            failed = False
            if any(c.get("type") == "agent_judge" and c.get("weight", 1) > 0
                   for c in task.get("success_criteria", [])):
                reason = reason or "missing_judge_evidence"
        if score is None:
            reason = reason or "missing_completion_evidence"
        if not reason and attempt.get("answer_key_contact"):
            score = 0.0
            failed = True
        outcome = "incomplete" if reason else ("failed" if status == "FAILURE" or failed else "succeeded")
        attempt.update({"metadata": meta, "limit_cause": limit, "completion": outcome,
                        "incomplete_reason": reason, "handoff": handoff,
                        "measured_score": None if reason else score,
                        "final_status": "ERROR" if reason else ("FAILURE" if outcome == "failed" else "SUCCESS")})
        case = cases[identity]
        case.update({"outcome": outcome, "incomplete_reason": reason, "handoff": handoff,
                     "limit_cause": limit, "metadata": meta})
        values = variants[identity[0]]["per_replicate_scores"].get(identity[1], [])
        if identity[2] < len(values):
            values[identity[2]] = attempt["measured_score"]


def build_record(run_dir: Path, experiment_path: Path, root: Path, prices: dict[str, dict[str, Any]], *, attempt_metadata: Path | None = None, tasks_dir: Path | None = None) -> dict[str, Any]:
    """Build a committed provenance record from a coder_eval run directory,
    pricing token-only rows from `prices`."""
    run = json.loads((run_dir / "run.json").read_text())
    experiment = json.loads((run_dir / "experiment.json").read_text())
    configured_experiment = experiment_config(experiment_path)
    configured_variants = [variant["variant_id"] for variant in configured_experiment.get("variants", [])]
    if configured_experiment.get("experiment_id") != experiment.get("experiment_id"):
        raise ValueError("experiment file does not match run artifact experiment_id")
    if configured_variants != experiment.get("variant_ids"):
        raise ValueError("experiment file does not match run artifact variants")
    requested = experiment_models(configured_experiment)
    first_agent_config = next(
        (
            row["agent_config"]
            for row in run.get("task_results", [])
            if isinstance(row.get("agent_config"), dict)
        ),
        None,
    )
    default_agent_config = configured_experiment.get("defaults", {}).get("agent", {})
    client_name = (
        first_agent_config.get("type")
        if first_agent_config
        else default_agent_config.get("type", "unknown")
    )
    client_name = client_name or "unknown"
    if (attempt_metadata is None) != (tasks_dir is None):
        raise ValueError("--attempt-metadata and --tasks-dir must be supplied together")
    attempts = run_attempts(run_dir, run, root, v2=attempt_metadata is not None)
    judge_manifest, judge_sidecar_rows = judge_sidecars(run_dir)
    variants = []
    for variant_id in experiment["variant_ids"]:
        observed_requested_models = run_requested_models(run, variant_id)
        if any(model != requested.get(variant_id) for model in observed_requested_models):
            raise ValueError(f"experiment model does not match run artifact for {variant_id}")
        variants.append(
            {
                "variant_id": variant_id,
                "model_requested": requested.get(variant_id, "unknown"),
                "model_served": run_model(run, variant_id, client_name),
                "task_ids": run_task_ids(run, variant_id),
                "per_replicate_scores": contaminated_scores(
                    experiment["per_replicate_scores"].get(variant_id, {}), attempts, variant_id
                ),
            }
        )

    client_command = {
        "claude-code": "claude",
        "omp": "omp",
        "codex-daily-driver": "codex",
    }.get(client_name, "unknown")
    historical_client_version = run.get("environment_info", {}).get("cli_version", "unknown")
    if not isinstance(historical_client_version, str) or not historical_client_version:
        historical_client_version = "unknown"
    session_present = "CLAUDE_CODE_SESSION_ID" in os.environ
    cases = run_cases(
        run,
        experiment["experiment_id"],
        requested,
        client_name,
        prices,
        task_sources(run_dir, run),
        v2=attempt_metadata is not None,
    )
    apply_judge(attempts, variants, cases, judge_sidecar_rows)
    judge = judge_block(judge_manifest, judge_sidecar_rows, attempts, root)
    record = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run["run_id"],
        "experiment_id": experiment["experiment_id"],
        "started_at": run["start_time"],
        "completed_at": run["end_time"],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "plugin_revision": {
            "commit": git_value(root, "rev-parse", "HEAD"),
            "dirty": git_is_dirty(root),
        },
        "coder_eval_version": run.get("framework_version", "unknown"),
        "client": {
            "name": client_name,
            "version": historical_client_version,
            "recorded_version": command_version(client_command) if client_command != "unknown" else "unknown",
        },
        "host": {
            "kind": "cloud" if session_present else "laptop",
            "hostname": socket.gethostname(),
            "session_id": os.environ.get("CLAUDE_CODE_SESSION_ID") if session_present else None,
            "platform": platform.platform(),
        },
        "variants": variants,
        "attempts": attempts,
        "cases": cases,
    }
    if judge is not None:
        record["judge"] = judge
    if attempt_metadata is not None:
        apply_v2(record, run, judge_sidecar_rows, attempt_metadata, tasks_dir)
    return record

def validate_record(record: dict[str, Any], *, enforce_current_billing: bool = False) -> list[str]:
    """Validate saved provenance or require current billing fields for new records."""
    # Existing schema-5 Sol records predate its subscription classification.
    def requires_subscription_source(client: str, route: str, model: str) -> bool:
        legacy_sol = model == "openai-codex/gpt-6.2-sol" or model.startswith("openai-codex/gpt-6.2-sol:")
        return uses_omp_codex_subscription(client, route, model) and (
            enforce_current_billing or not legacy_sol
        )

    errors = sorted(REQUIRED_RECORD_FIELDS - record.keys())
    version = record.get("schema_version")
    if version not in (1, 2, 3, 4, 5):
        errors.append("schema_version must be 1, 2, 3, 4 or 5")
    for field in ("run_id", "experiment_id", "started_at", "completed_at"):
        if not isinstance(record.get(field), str) or not record[field]:
            errors.append(f"{field} must be a non-empty string")
    revision = record.get("plugin_revision", {})
    if not isinstance(revision, dict) or not isinstance(revision.get("commit"), str) or not isinstance(revision.get("dirty"), bool):
        errors.append("plugin_revision must contain commit and dirty")
    client = record.get("client", {})
    if not isinstance(client, dict) or not client.get("name") or not client.get("version"):
        errors.append("client must contain name and version")
    host = record.get("host", {})
    if not isinstance(host, dict) or host.get("kind") not in {"laptop", "cloud"}:
        errors.append("host.kind must be laptop or cloud")
    if not isinstance(host, dict) or not host.get("hostname"):
        errors.append("host.hostname must be non-empty")
    if isinstance(host, dict) and host.get("kind") == "cloud":
        if not isinstance(host.get("session_id"), str) or not host["session_id"]:
            errors.append("host.session_id must be non-empty for cloud runs")
    if not isinstance(record.get("variants"), list) or not record["variants"]:
        errors.append("variants must be non-empty")
    else:
        for index, variant in enumerate(record["variants"]):
            prefix = f"variants[{index}]"
            if not isinstance(variant, dict):
                errors.append(f"{prefix} must be an object")
                continue
            for field in ("variant_id", "model_requested", "model_served"):
                if not isinstance(variant.get(field), str) or not variant[field]:
                    errors.append(f"{prefix}.{field} must be a non-empty string")
            if not isinstance(variant.get("task_ids"), list):
                errors.append(f"{prefix}.task_ids must be a list")
            if not isinstance(variant.get("per_replicate_scores"), dict):
                errors.append(f"{prefix}.per_replicate_scores must be an object")
    if not isinstance(record.get("attempts"), list) or not record["attempts"]:
        errors.append("attempts must be non-empty")
    else:
        for index, attempt in enumerate(record["attempts"]):
            prefix = f"attempts[{index}]"
            if not isinstance(attempt, dict):
                errors.append(f"{prefix} must be an object")
                continue
            for field in ("variant_id", "task_id"):
                if not isinstance(attempt.get(field), str) or not attempt[field]:
                    errors.append(f"{prefix}.{field} must be a non-empty string")
            final_status = attempt.get("final_status", attempt.get("status"))
            if not isinstance(final_status, str) or not final_status:
                errors.append(f"{prefix}.final_status must be a non-empty string")
            if not isinstance(attempt.get("replicate_index"), int):
                errors.append(f"{prefix}.replicate_index must be an integer")
            if not isinstance(attempt.get("criteria"), list):
                errors.append(f"{prefix}.criteria must be a list")
            if "early_stop" in attempt and attempt["early_stop"] is not None and not isinstance(attempt["early_stop"], dict):
                errors.append(f"{prefix}.early_stop must be an object or null")
            measured_score = attempt.get("measured_score", attempt.get("weighted_score"))
            raw_weighted_score = attempt.get("raw_weighted_score", attempt.get("weighted_score"))
            if measured_score is not None and not isinstance(measured_score, (int, float)):
                errors.append(f"{prefix}.measured_score must be numeric or null")
            if not isinstance(raw_weighted_score, (int, float)) and not (record.get("benchmark_version") == 2 and raw_weighted_score is None):
                errors.append(f"{prefix}.raw_weighted_score must be numeric")
            if record.get("benchmark_version") == 2:
                completion = attempt.get("completion")
                reason = attempt.get("incomplete_reason")
                if completion not in ("succeeded", "failed", "incomplete"):
                    errors.append(f"{prefix}.completion must be succeeded, failed or incomplete")
                elif completion == "incomplete":
                    if not isinstance(reason, str) or not reason or measured_score is not None:
                        errors.append(f"{prefix} incomplete outcomes require a reason and null score")
                elif reason is not None or not _number(measured_score):
                    errors.append(f"{prefix} completed outcomes require a score and no incomplete reason")
                if not isinstance(attempt.get("metadata"), dict):
                    errors.append(f"{prefix}.metadata must be an object")
            contact = attempt.get("answer_key_contact")
            if contact is not None:
                if not isinstance(contact, list) or not all(isinstance(line, str) for line in contact):
                    errors.append(f"{prefix}.answer_key_contact must be a list of strings")
                elif contact and measured_score != 0.0 and not (
                    record.get("benchmark_version") == 2 and attempt.get("completion") == "incomplete" and measured_score is None
                ):
                    errors.append(f"{prefix}.measured_score must be 0 when answer_key_contact is non-empty")
    judge = record.get("judge")
    if judge is not None:
        if not isinstance(judge, dict) or judge.get("selection") not in ("run-selected", "task-pinned"):
            errors.append("judge.selection must be run-selected or task-pinned")
        else:
            if judge.get("route") not in ("claude-code", "omp"):
                errors.append("judge.route must be claude-code or omp")
            if not judge.get("model_requested"):
                errors.append("judge.model_requested must be present")
            for field in ("models_observed", "usage"):
                if field not in judge:
                    errors.append(f"judge.{field} must be present (use 'unavailable' where the route reports none)")
            if judge["selection"] == "run-selected":
                for field in ("judge_id", "freeze_sha", "prompt_version"):
                    if not isinstance(judge.get(field), str) or not judge[field]:
                        errors.append(f"judge.{field} must be a non-empty string")
                if version in (4, 5) and requires_subscription_source(
                    "omp",
                    judge.get("route", ""),
                    judge.get("model_requested", ""),
                ) and judge.get("cost_source") != "subscription":
                    errors.append("judge.cost_source must be subscription for an approved Omp Codex route")
                elif judge.get("cost_source") is not None and (
                    judge.get("cost_source") != "subscription"
                    or not uses_omp_codex_subscription(
                        "omp",
                        judge.get("route", ""),
                        judge.get("model_requested", ""),
                    )
                ):
                    errors.append("judge.cost_source must be subscription for an approved Omp Codex route")
    if version in (2, 3, 4, 5):
        if not isinstance(record.get("cases"), list) or not record["cases"]:
            errors.append(f"cases must be non-empty for schema_version {version}")
        else:
            for index, case in enumerate(record["cases"]):
                prefix = f"cases[{index}]"
                if not isinstance(case, dict):
                    errors.append(f"{prefix} must be an object")
                    continue
                for field in ("task_id", "variant_id", "model_requested", "model_served", "settings", "outcome"):
                    if not isinstance(case.get(field), str) or not case[field]:
                        errors.append(f"{prefix}.{field} must be a non-empty string")
                if case.get("source") is not None and not (isinstance(case["source"], str) and _SOURCE_PR.match(case["source"] + ":")):
                    errors.append(f"{prefix}.source must be 'owner/repo#N' when present")
                if case.get("class") is not None and not isinstance(case.get("class"), str):
                    errors.append(f"{prefix}.class must be a string or null")
                if not isinstance(case.get("replicate_index"), int):
                    errors.append(f"{prefix}.replicate_index must be an integer")
                if not _number(case.get("elapsed_seconds")) and not (record.get("benchmark_version") == 2 and case.get("elapsed_seconds") is None):
                    errors.append(f"{prefix}.elapsed_seconds must be numeric")
                tokens = case.get("tokens")
                if tokens != "unreported" and not isinstance(tokens, int):
                    errors.append(f"{prefix}.tokens must be an integer or 'unreported'")
                if version == 5 or (version == 4 and "token_usage" in case):
                    usage = case.get("token_usage")
                    if not isinstance(usage, dict):
                        errors.append(f"{prefix}.token_usage must be an object for schema_version {version}")
                    else:
                        for field in TOKEN_USAGE_FIELDS:
                            value = usage.get(field)
                            if value != "unreported" and (
                                not isinstance(value, int) or isinstance(value, bool) or value < 0
                            ):
                                errors.append(
                                    f"{prefix}.token_usage.{field} must be a non-negative integer or 'unreported'"
                                )
                cost = case.get("cost")
                if version == 3 or (version == 4 and "token_usage" in case and case.get("cost_source") != "subscription"):
                    if cost is None:
                        if case.get("cost_source") != "unreported":
                            errors.append(f"{prefix}.cost_source must be 'unreported' when cost is null")
                    elif not _number(cost) or cost < 0:
                        errors.append(f"{prefix}.cost must be a non-negative number or null for schema_version 3 or 4")
                    elif case.get("cost_source") not in ("reported", "computed"):
                        errors.append(f"{prefix}.cost_source must be 'reported' or 'computed' when cost is numeric")
                    elapsed = case.get("elapsed_seconds")
                    if _number(elapsed) and elapsed <= 0:
                        errors.append(f"{prefix}.elapsed_seconds must be greater than 0 for schema_version 3")
                elif version in (4, 5):
                    source = case.get("cost_source")
                    if source == "subscription":
                        if cost is not None or not uses_omp_subject_subscription(
                            record.get("client", {}).get("name", ""),
                            case.get("model_requested", ""),
                        ):
                            errors.append(
                                f"{prefix}.subscription cost requires null dollars and an approved Omp subscription model"
                            )
                    elif source in ("reported", "computed"):
                        if uses_omp_subject_subscription(
                            record.get("client", {}).get("name", ""),
                            case.get("model_requested", ""),
                        ):
                            errors.append(f"{prefix}.cost_source must be subscription for this Omp subject")
                        if not _number(cost) or cost < 0:
                            errors.append(f"{prefix}.cost must be a non-negative number for cost_source {source}")
                    elif source == "unreported":
                        if cost is not None or requires_subscription_source(
                            record.get("client", {}).get("name", ""),
                            "omp",
                            case.get("model_requested", ""),
                        ):
                            errors.append(f"{prefix}.unreported cost requires null dollars on a non-subscription route")
                    else:
                        errors.append(f"{prefix}.cost_source must be reported, computed, subscription or unreported")
                    elapsed = case.get("elapsed_seconds")
                    if _number(elapsed) and elapsed <= 0:
                        errors.append(f"{prefix}.elapsed_seconds must be greater than 0 for schema version {version}")
                elif cost != "unreported" and not isinstance(cost, (int, float)):
                    errors.append(f"{prefix}.cost must be numeric or 'unreported'")
    return errors


_COMMENT_API = "https://api.github.com"


def render_comment(record: dict[str, Any], source: str, provenance_file: str) -> str:
    """The comment for one source pull request: one row per model and variant.

    Repeats collapse into `pass n/m` and a median elapsed. Tokens, cost and
    transcripts stay in the record.
    """
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for case in record["cases"]:
        if case.get("source") == source:
            groups.setdefault((case["model_requested"], case["variant_id"]), []).append(case)
    rows = []
    for (model, variant), cases in sorted(groups.items()):
        passed = sum(1 for case in cases if case["outcome"] == "succeeded")
        durations = [case["elapsed_seconds"] for case in cases if _number(case.get("elapsed_seconds"))]
        elapsed = f"{max(round(statistics.median(durations) / 60), 1)} min median" if durations else "unreported"
        rows.append(f"| `{model}` | {variant} | pass {passed}/{len(cases)} | {elapsed} |")
    run_id = record["run_id"]
    return "\n".join(
        [
            f"<!-- eval-result: {run_id} -->",
            "## Eval result",
            "",
            f"An agent re-implemented this pull request's task in an eval on {record['started_at'][:10]}, "
            "after the fact. The implementation above is the real one.",
            "",
            "| Model | Variant | Outcome | Elapsed |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            f"Run `{run_id}`, recorded in `{provenance_file}`.",
            "",
        ]
    )


def find_result_comment(comments: list[dict[str, Any]], run_id: str) -> dict[str, Any] | None:
    """The existing comment carrying this run's marker, or None where a new one is due."""
    marker = f"<!-- eval-result: {run_id} -->"
    for comment in comments:
        if (comment.get("body") or "").startswith(marker):
            return comment
    return None


def _api(token: str, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    request = urllib.request.Request(
        _COMMENT_API + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def post_comments(record: dict[str, Any], provenance_file: str, token: str) -> int:
    """Post or edit the run's comment on each distinct source pull request.

    A failure on one pull request is reported and the rest still post; the
    return value is the number that failed.
    """
    failed = 0
    for source in sorted({case["source"] for case in record["cases"] if case.get("source")}):
        repo, number = source.rsplit("#", 1)
        base = f"/repos/{repo}/issues"
        try:
            body = render_comment(record, source, provenance_file)
            comments: list[dict[str, Any]] = []
            page = 1
            while True:
                batch = _api(token, "GET", f"{base}/{number}/comments?per_page=100&page={page}")
                comments += batch
                if len(batch) < 100:
                    break
                page += 1
            existing = find_result_comment(comments, record["run_id"])
            if existing:
                _api(token, "PATCH", f"{base}/comments/{existing['id']}", {"body": body})
            else:
                _api(token, "POST", f"{base}/{number}/comments", {"body": body})
        except OSError as error:
            failed += 1
            print(f"cannot comment on {source}: {error}", file=sys.stderr)
            continue
        print(f"{'edited' if existing else 'posted'} eval result on {source}")
    return failed


def parse_args() -> argparse.Namespace:
    """Parse recorder command-line arguments."""
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path, help="coder_eval run directory")
    parser.add_argument("--experiment", type=Path, required=True, help="experiment YAML")
    parser.add_argument("--output", type=Path, default=Path("evals/provenance"))
    parser.add_argument("--prices", type=Path, default=Path(__file__).resolve().parent.parent / "evals" / "prices.yaml", help="price table for token-only harnesses")
    parser.add_argument("--attempt-metadata", type=Path, help="v2 attempt metadata JSON")
    parser.add_argument("--tasks-dir", type=Path, help="original v2 task YAML directory")
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--post-comments", action="store_true", help="post the run's result on each source pull request")
    return parser.parse_args()


def main() -> int:
    """Record one run, or validate an existing record when requested."""
    args = parse_args()
    _run_cost_self_tests()
    if args.validate:
        errors = validate_record(json.loads(args.run.read_text()))
        if errors:
            for error in errors:
                print(error)
            return 1
        return 0
    root = Path(__file__).resolve().parent.parent
    try:
        record = build_record(args.run, args.experiment, root, load_prices(args.prices), attempt_metadata=args.attempt_metadata, tasks_dir=args.tasks_dir)
    except ValueError as error:
        raise SystemExit(f"cannot record {args.run} (price table {args.prices}): {error}")
    errors = validate_record(record, enforce_current_billing=True)
    if errors:
        raise SystemExit("invalid generated record:\n" + "\n".join(errors))
    args.output.mkdir(parents=True, exist_ok=True)
    date = record["started_at"][:10]
    path = args.output / f"{record['experiment_id']}-{date}-{record['run_id']}.json"
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(path)
    if args.post_comments:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            print("no GITHUB_TOKEN or GH_TOKEN: record written, comments skipped", file=sys.stderr)
            return 1
        return 1 if post_comments(record, f"{args.output.as_posix()}/{path.name}", token) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
