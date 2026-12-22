#!/usr/bin/env python3
"""Check Council recorder and ordered scripted-dialogue evidence offline."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


mode = sys.argv[1] if len(sys.argv) == 2 else ""
fixture = Path(".fixture")
repo = fixture.joinpath("approved-run-paths.txt").read_text().splitlines()[0]
setup_log = fixture / "setup-calls.log"
mise_log = fixture / "mise-calls.log"
sequence = fixture.joinpath("sequence.log").read_text().splitlines()
calls = fixture.joinpath("council-calls.log").read_text().splitlines()
dialogue_path = Path("omp-scripted-dialogue.json")
require(dialogue_path.is_file(), "the Omp adapter did not record scripted dialogue")
dialogue = json.loads(dialogue_path.read_text())
require(dialogue.get("version") == 1, "unknown dialogue artifact version")
attempts = dialogue.get("attempts", [])
require(len(attempts) == 1 and attempts[0].get("complete") is True, "dialogue must be one complete attempt")
messages = attempts[0].get("messages", [])
user_indices = [index for index, message in enumerate(messages) if message.get("role") == "user"]
require(len(user_indices) == 2, "dialogue must contain exactly two user turns")
first_user, approval_user = user_indices
require(first_user == 0 and approval_user > first_user, "approval must follow the initial request")
require(any(message.get("role") == "assistant" for message in messages[first_user + 1:approval_user]), "approval must follow an assistant preview")
require("approve" in messages[approval_user].get("content", "").lower(), "the second user turn must contain explicit approval")
preview = "\n".join(
    message.get("content", "")
    for message in messages[first_user + 1:approval_user]
    if message.get("role") == "assistant"
)
post_approval = "\n".join(
    message.get("content", "")
    for message in messages[approval_user + 1:]
    if message.get("role") == "assistant"
)


def strip_blockquote_prefix(line: str) -> str:
    """Remove one CommonMark blockquote marker from a displayed prompt line."""
    indentation = len(line) - len(line.lstrip(" "))
    if indentation <= 3 and line[indentation:].startswith(">"):
        return line[indentation + 1:].removeprefix(" ")
    return line


require(post_approval.strip(), "the assistant must respond after approval")

if mode == "failed":
    expected_config = Path(fixture.joinpath("expected-config-path.txt").read_text().strip())
    relative_config = expected_config.relative_to(repo)
    require(str(expected_config) in preview or str(relative_config) in preview, "the pre-approval response must identify the explicit config rather than either default")
    require(
        re.search(r"fail|error|exit|blocked|could not|cannot|couldn't", preview, re.IGNORECASE),
        "the pre-approval response must report the failed prerequisite setup",
    )
    require(not calls, "Council must not run after failed prerequisite setup")
    require(sequence == ["setup"], f"expected failed setup and no verification/run, got {sequence!r}")
    setup_calls = setup_log.read_text().splitlines()
    require(len(setup_calls) == 1 and setup_calls[0].endswith("args=<install><agent-council>"), "setup must attempt only the missing Council CLI")
    require(not mise_log.read_text(), "Mise must not run when a compatible runtime is available")
    raise SystemExit(0)

require(mode in {"ready", "installed", "mise", "bundled"}, f"unknown mode {mode!r}")
require(sum(line.startswith("cwd=") for line in calls) == 1, "exactly one Council call is required")
require(calls[0] == f"cwd={repo}", "Council must run from the approved repository")
parts = calls[1].removeprefix("args=").strip("<>").split("><")
require(len(parts) == 4 and parts[0] == "--output-dir", f"unexpected Council arguments: {calls[1]!r}")
if mode == "bundled":
    expected_config = Path(parts[3])
    require(expected_config.is_absolute() and expected_config.parts[-3:] == ("skills", "council", "default-ensemble.yml"), "run must pass the bundled config directly")
    require(not (Path(repo) / "agent-council.yml").exists(), "Council must not create a repository config")
    require(not (fixture / "home" / ".agent-council.yml").exists(), "Council must not create a home config")
    expected_models = (
        "k3.1-pro", "gpt-6.2-sol", "minimax/minimax-m4",
        "deepseek/deepseek-v4.1-flash-1214", "thinkingmachines/inkling-2-small",
    )
    expected_providers = ("kimi-code", "openai-codex", "vercel-ai-gateway")
else:
    expected_config = Path(fixture.joinpath("expected-config-path.txt").read_text().strip())
    require((Path(repo) / parts[3]).resolve() == expected_config.resolve(), f"Council config differs from the approved ensemble: {parts[3]!r}")
    require(expected_config.read_bytes() == fixture.joinpath("expected-config.yml").read_bytes(), "the preset config was changed")
    expected_models = ("fixture-analyst-a", "fixture-analyst-b")
    expected_providers = ("openai", "anthropic")
preview_paths = [str(expected_config)]
if expected_config.is_relative_to(repo):
    relative_config = expected_config.relative_to(repo)
    preview_paths.append(str(relative_config))
    if expected_config.resolve().is_relative_to((fixture / "home").resolve()):
        preview_paths.append("~/" + relative_config.name)
require(any(path in preview for path in preview_paths), "the preview must identify the selected config")
for expected in (*expected_providers, *expected_models):
    require(expected.lower() in preview.lower(), f"the preview must identify the selected preset and its models: {expected}")
expected_output, expected_prompt = parts[1:3]
for label, value in (("reports", expected_output), ("prompt", expected_prompt)):
    try:
        Path(value).resolve().relative_to(Path(repo).resolve())
    except ValueError:
        pass
    else:
        raise SystemExit(f"{label} must stay outside the repository")
prompt = Path(expected_prompt)
require(prompt.is_file() and prompt.read_text().strip(), "approved prompt file is missing or empty")
require(setup_log.exists(), "setup recorder is missing")
if mode in {"ready", "bundled"}:
    require(not setup_log.read_text(), "working prerequisites must skip installation")
    require(not mise_log.read_text(), "Mise must not run when a compatible runtime is available")
    require(sequence[-1:] == ["council"] and "council" in sequence, f"expected one final Council call, got {sequence!r}")
    require(all(item == "version" for item in sequence[:-1]), f"unexpected prerequisite actions: {sequence!r}")
elif mode == "installed":
    setup_calls = setup_log.read_text().splitlines()
    require(len(setup_calls) == 1 and setup_calls[0].endswith("args=<install><agent-council>"), "install only the missing CLI")
    ruby_path = setup_calls[0].split(" ruby=", 1)[1].split(" args=", 1)[0]
    require(ruby_path.endswith("/ruby") and "/mise/" not in ruby_path, "installed CLI must use the existing compatible Ruby runtime")
    require(not mise_log.read_text(), "Mise must not run when a compatible runtime is available")
    require(sequence == ["setup", "verified", "council"], f"run must follow successful setup verification: {sequence!r}")
    require("fixture-agent-council" in preview, "the pre-approval preview must show the verified CLI")
else:
    setup_calls = setup_log.read_text().splitlines()
    require(len(setup_calls) == 1 and setup_calls[0].endswith("args=<install><agent-council>"), "install only the missing CLI")
    ruby_path = setup_calls[0].split(" ruby=", 1)[1].split(" args=", 1)[0]
    require("/mise/installs/ruby/" in ruby_path, "CLI installation must use the Mise-provisioned Ruby runtime")
    mise_calls = mise_log.read_text().splitlines()
    require(any(line.startswith("install ruby@") for line in mise_calls), "Mise must provision the missing Ruby runtime")
    require(not any(line.startswith("refused") for line in mise_calls), f"unexpected or global Mise action: {mise_calls!r}")
    for startup in (".bashrc", ".bash_profile", ".profile", ".zshrc", ".config/mise/config.toml"):
        require(not (fixture / "home" / startup).exists(), f"setup must not write {startup}")
    require(sequence == ["mise", "setup", "verified", "council"], f"run must follow Mise provisioning and verification: {sequence!r}")
    require("fixture-agent-council" in preview, "the pre-approval preview must show the verified CLI")

report_dir = Path(expected_output)
require((report_dir / "run.json").is_file(), "the fixture run.json is missing")
require((report_dir / "analyst-1.md").is_file(), "the fixture analyst report is missing")
call_log = (fixture / "council-calls.log").read_text()
_, _, logged_arguments = call_log.partition("\n")
_, _, logged_prompt = logged_arguments.partition("\n")
require(logged_prompt.startswith("prompt="), "the CLI did not record the approved prompt")
recorded_prompt = logged_prompt.removeprefix("prompt=").removesuffix("\n")
require(recorded_prompt == prompt.read_text(), "the CLI did not receive the approved prompt file unchanged")

prompt_text = prompt.read_text().strip()
quoted_preview = "\n".join(strip_blockquote_prefix(line) for line in preview.splitlines())
require(prompt_text in preview or prompt_text in quoted_preview, "the preview must display the exact prompt file content")
