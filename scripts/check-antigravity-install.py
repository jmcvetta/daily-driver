#!/usr/bin/env python3
"""The isolated-HOME Antigravity conversion and validator-report check.

`agy plugin install` converts the Claude Code plugin; there is no native
Antigravity manifest in this repository (issue #1121). This check installs
the checkout into a disposable HOME, asserts the converted package the
acceptance contract names — every skill discovered, the SessionStart and
`ask_question` PreTool hooks, zero loadable custom agents — and runs the
converted hooks on their documented event shapes. It then reads the
validator report and admits only the explicit compatibility allowlist:
the measured Omp-only agent and rule diagnostics, the measured contributor
file warning, and informational notes. Any other diagnostic fails, and a
skill-truncation warning always fails.

The install smoke, not a clean native-validator claim, is the packaging
gate: `agy plugin validate` exits nonzero on the expected Omp-only errors,
and that exit is read as data here, not as a failure of this check.

`agy` is resolved from PATH, or from the `AGY` environment variable when a
specific binary is intended. A missing `agy` fails this check loudly; CI
must provide the binary or gate this target on its presence. Nothing here
touches the user's real Antigravity configuration: every `agy` call runs
with HOME pointed at a temporary directory that is removed afterwards.

No model is called and no credentials are read. No third-party imports.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_NAME = "daily-driver"

# The Omp model-tier agents the converter copies and the Antigravity loader
# skips: their `@<tier>` model values are not Antigravity tiers. These are
# the measured diagnostics (issue #1121, agy 1.5.15/1.5.17), not a category:
# a new agent file or a different message is a new diagnostic and fails.
OMP_AGENT_TIERS = ("complex", "frontier", "intermediate", "mechanical", "routine")

# The Omp-owned rule files keep their `alwaysApply` frontmatter; Antigravity
# wants a `trigger` instead, so the loader reports them as never applying.
# The constitution reaches Antigravity through the SessionStart hook, not
# through these files; the diagnostics are expected and admitted.
OMP_RULE_FILES = (
    "rules/constitution.md",
    "rules/omp-runtime.md",
    "rules/omp-background-progress.md",
)

# Contributor documentation the Antigravity loader ignores by design: plugin
# rules load only from rules/. Measured warning; any other warned file is a
# new diagnostic and fails.
CONTRIBUTOR_WARNING_FILES = ("AGENTS.md",)

# Antigravity loads only the first 24,000 bytes of a skill body. A truncation
# warning is never admitted, on any file: the shared workflows must fit.
TRUNCATION_MARKER = "only the first 24000 are loaded"

# Tools the converted ask_question matcher must leave alone, beside the
# suffixed variants an unanchored matcher would catch.
NOT_QUESTION_TOOLS = (
    "run_command",
    "view_file",
    "write_to_file",
    "invoke_subagent",
    "schedule",
    "ask_permission",
    "ask_question_v2",
    "my_ask_question",
)


class Failed(Exception):
    """A check that did not hold. The message is the report."""


def find_agy() -> str:
    """The agy binary this check drives: $AGY when set, else PATH."""
    override = os.environ.get("AGY")
    if override:
        if not os.access(override, os.X_OK):
            raise Failed(f"AGY={override!r} is not an executable file")
        return override
    found = shutil.which("agy")
    if found is None:
        raise Failed(
            "agy was not found on PATH and AGY is not set; this check needs "
            "the Antigravity CLI. Provide it on PATH (or point AGY at it), "
            "or gate this check on the tool's presence in CI"
        )
    return found


def run_agy(agy: str, home: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    """One agy call inside the disposable HOME, never the user's own."""
    env = dict(os.environ)
    env["HOME"] = str(home)
    try:
        return subprocess.run(
            [agy, *args],
            capture_output=True,
            text=True,
            cwd=ROOT,
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise Failed(f"agy {' '.join(args)} did not finish within {timeout}s") from None
    except OSError as error:
        raise Failed(f"agy {' '.join(args)} could not run: {error}") from None


def expected_skills() -> list[str]:
    """The skill names the shared tree ships, from the tree itself."""
    names = sorted(
        path.parent.name
        for path in (ROOT / "skills").glob("*/SKILL.md")
    )
    if not names:
        raise Failed("no skills/*/SKILL.md found in the checkout")
    return names


def check_install(agy: str, home: Path, errors: list[str]) -> Path:
    """Install into the disposable HOME and assert the converted package."""
    result = run_agy(agy, home, "plugin", "install", str(ROOT))
    if result.returncode != 0:
        raise Failed(
            f"agy plugin install exited {result.returncode}\n"
            f"  stdout: {result.stdout.strip()[-2000:]}\n"
            f"  stderr: {result.stderr.strip()[-2000:]}"
        )
    plugin_root = home / ".gemini" / "config" / "plugins" / PLUGIN_NAME
    if not plugin_root.is_dir():
        raise Failed(f"the converted plugin is not at {plugin_root}")

    listing = run_agy(agy, home, "plugin", "list", "--json")
    if listing.returncode != 0:
        raise Failed(f"agy plugin list --json exited {listing.returncode}: {listing.stderr.strip()}")
    try:
        plugins = json.loads(listing.stdout)
    except json.JSONDecodeError as error:
        raise Failed(f"agy plugin list --json is not JSON: {error}") from None
    ours = [p for p in plugins if p.get("name") == PLUGIN_NAME]
    if len(ours) != 1:
        raise Failed(f"expected exactly one {PLUGIN_NAME} install, found {len(ours)}")
    plugin = ours[0]

    want = expected_skills()
    got = sorted(plugin.get("skills") or [])
    if got != want:
        errors.append(
            f"converted skills differ from the shared tree: "
            f"missing {sorted(set(want) - set(got))}, extra {sorted(set(got) - set(want))}"
        )

    hooks_path = plugin_root / "hooks.json"
    try:
        groups = json.loads(hooks_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise Failed(f"converted hooks.json: {error}") from None

    session_commands: list[str] = []
    question_entries: list[dict] = []
    for group_name, events in groups.items():
        if not isinstance(events, dict):
            errors.append(f"converted hooks.json: group {group_name!r} is not an object")
            continue
        for event, entries in events.items():
            if event == "SubagentStart":
                errors.append(
                    "converted hooks.json wires SubagentStart; Antigravity has "
                    "no such event and the converter must skip it"
                )
            for entry in entries or []:
                handlers = entry.get("hooks") if isinstance(entry, dict) else None
                if handlers is None and isinstance(entry, dict) and "command" in entry:
                    handlers = [entry]  # flat handler array (SessionStart)
                for handler in handlers or []:
                    command = handler.get("command", "")
                    if "title-gate.py" in command:
                        errors.append(
                            f"converted hooks.json wires title-gate.py on {event}; "
                            f"the title gate is not ported to Antigravity"
                        )
                    if event == "SessionStart" and "inject-constitution.py" in command:
                        session_commands.append(command)
                    if event == "PreToolUse" and "ask-in-chat.py" in command:
                        question_entries.append(entry)

    if len(session_commands) != 1:
        errors.append(
            f"converted hooks.json has {len(session_commands)} SessionStart "
            f"constitution handlers, expected exactly 1"
        )
    elif not session_commands[0].endswith(" session-start"):
        errors.append(
            f"converted SessionStart command does not end in 'session-start': "
            f"{session_commands[0]!r}"
        )

    if len(question_entries) != 1:
        errors.append(
            f"converted hooks.json has {len(question_entries)} ask-in-chat "
            f"PreToolUse entries, expected exactly 1 (the ask_question widget)"
        )
    else:
        matcher = question_entries[0].get("matcher", "")
        try:
            pattern = re.compile(matcher)
        except re.error as error:
            raise Failed(f"converted ask_question matcher {matcher!r}: {error}") from None
        if not pattern.search("ask_question"):
            errors.append(
                f"converted matcher {matcher!r} does not match ask_question; "
                f"the widget would open"
            )
        for tool in NOT_QUESTION_TOOLS:
            if pattern.search(tool):
                errors.append(
                    f"converted matcher {matcher!r} also matches {tool!r}, "
                    f"which the question hook must not decide for"
                )
    return plugin_root


def run_converted_hook(
    plugin_root: Path, command: str, event: dict, where: str, path_dir: Path
) -> dict:
    """Run a converted hook command as Antigravity runs it: cwd plugin root.

    `path_dir` is prepended to PATH and holds a symlink named `agy` to the
    binary this check drives, so the hook's observed `agy --version` is the
    same version the check records, whatever else the host PATH carries.
    """
    env = dict(os.environ)
    env["PATH"] = f"{path_dir}{os.pathsep}{env.get('PATH', '')}"
    try:
        result = subprocess.run(
            command,
            shell=True,
            input=json.dumps(event),
            capture_output=True,
            text=True,
            cwd=plugin_root,
            env=env,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise Failed(f"{where}: the converted command did not finish within 30s") from None
    if result.returncode != 0:
        raise Failed(
            f"{where}: exited {result.returncode}; Antigravity ignores a "
            f"nonzero hook's stdout\n  stderr: {result.stderr.strip() or '(empty)'}"
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise Failed(f"{where}: stdout is not JSON: {error}") from None
    if not isinstance(payload, dict):
        raise Failed(f"{where}: emitted {type(payload).__name__}, not an object")
    return payload


def check_converted_hooks(
    plugin_root: Path, agy: str, version: str, errors: list[str]
) -> None:
    """The converted commands deliver the constitution and deny the widget."""
    groups = json.loads((plugin_root / "hooks.json").read_text(encoding="utf-8"))
    session_command = None
    question_command = None
    for events in groups.values():
        for entry in events.get("SessionStart") or []:
            handlers = entry.get("hooks") if isinstance(entry, dict) else None
            if handlers is None and isinstance(entry, dict) and "command" in entry:
                handlers = [entry]  # flat handler array (SessionStart)
            for handler in handlers or []:
                if "inject-constitution.py" in handler.get("command", ""):
                    session_command = handler["command"]
        for entry in events.get("PreToolUse") or []:
            for handler in entry.get("hooks") or []:
                if "ask-in-chat.py" in handler.get("command", ""):
                    question_command = handler["command"]
    if session_command is None or question_command is None:
        raise Failed("converted hooks.json lost a command between assertions")

    with tempfile.TemporaryDirectory(prefix="daily-driver-agy-bin.") as tmp:
        path_dir = Path(tmp)
        (path_dir / "agy").symlink_to(Path(agy).resolve())
        _converted_hook_assertions(
            plugin_root, session_command, question_command, path_dir, version, errors
        )


def _converted_hook_assertions(
    plugin_root: Path,
    session_command: str,
    question_command: str,
    path_dir: Path,
    version: str,
    errors: list[str],
) -> None:
    """The wire assertions on the two converted commands."""

    event = {
        "conversationId": "check-antigravity-install",
        "workspacePaths": [str(plugin_root)],
        "transcriptPath": str(plugin_root / "transcript-check.jsonl"),
        "artifactDirectoryPath": str(plugin_root),
        "modelName": "stub-model",
        "lastUserInput": "State the production safety rule.",
    }
    payload = run_converted_hook(
        plugin_root, session_command, event, "converted SessionStart", path_dir
    )
    steps = payload.get("injectSteps")
    if not isinstance(steps, list) or len(steps) != 1:
        raise Failed(f"converted SessionStart: injectSteps is not a one-step list: {steps!r}")
    inner = steps[0].get("systemMessage") if isinstance(steps[0], dict) else None
    message = inner.get("systemMessage") if isinstance(inner, dict) else None
    if not isinstance(message, str):
        raise Failed("converted SessionStart: no systemMessage string in the inject step")
    body = constitution_body(plugin_root)
    if message.count(body) != 1:
        errors.append("converted SessionStart: the constitution body must appear exactly once")
    for phrase in (
        "references/antigravity.md",
        "Model: stub-model",
        "Provider: n/a",
        f"Harness: Antigravity CLI {version}",
        "Session: check-antigravity-install",
    ):
        if phrase not in message:
            errors.append(f"converted SessionStart: the injection never says {phrase!r}")

    payload = run_converted_hook(
        plugin_root,
        question_command,
        {
            "conversationId": "check-antigravity-install",
            "modelName": "stub-model",
            "stepIdx": 1,
            "toolCall": {
                "name": "ask_question",
                "args": {
                    "questions": [
                        {
                            "question": "Which retry backoff should the client use?",
                            "options": ["Exponential", "Fixed"],
                            "is_multi_select": False,
                        }
                    ]
                },
            },
        },
        "converted ask_question PreToolUse",
        path_dir,
    )
    if payload.get("decision") != "deny":
        errors.append(
            f"converted ask_question hook: decision is {payload.get('decision')!r}, "
            f"not 'deny'"
        )
    reason = payload.get("reason")
    if not isinstance(reason, str) or "chat" not in reason.lower() or "retry" not in reason.lower():
        errors.append(
            "converted ask_question hook: the denial reason must send the "
            "question to chat and stop a retry"
        )


def constitution_body(plugin_root: Path) -> str:
    """The installed constitution without its Omp frontmatter."""
    text = (plugin_root / "rules" / "constitution.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    if lines and lines[0] == "---":
        for i in range(1, len(lines)):
            if lines[i] == "---":
                return "\n".join(lines[i + 1 :]).strip()
    return text.strip()


def finding_allowed(finding: dict) -> bool:
    """Whether one validator finding is on the explicit compatibility allowlist.

    Errors: only the measured Omp model-tier agent skips and Omp rule
    frontmatter diagnostics. Warnings: only the measured contributor file,
    and never a skill truncation. Notes: informational, always admitted.
    Anything else is a new diagnostic and fails the check.
    """
    severity = finding.get("severity")
    file = finding.get("file", "")
    message = finding.get("message", "")

    if severity == "note":
        return True
    if TRUNCATION_MARKER in message:
        return False
    if severity == "error":
        for tier in OMP_AGENT_TIERS:
            if file == f"agents/{tier}.md" and f"Invalid model tier @{tier}" in message:
                return True
        if file in OMP_RULE_FILES and "no valid trigger in the frontmatter" in message:
            return True
        return False
    if severity == "warning":
        return file in CONTRIBUTOR_WARNING_FILES
    return False


def check_validator(agy: str, home: Path, plugin_root: Path, errors: list[str]) -> None:
    """The validator report carries only the allowlisted diagnostics."""
    result = run_agy(agy, home, "plugin", "validate", "--json", str(plugin_root))
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise Failed(
            f"agy plugin validate --json is not JSON: {error}\n"
            f"  stdout: {result.stdout[:500]!r}\n  stderr: {result.stderr.strip()[:500]!r}"
        ) from None

    components = report.get("components") or {}
    want = expected_skills()
    if components.get("skills") != len(want):
        errors.append(
            f"validator discovered {components.get('skills')} skills, expected {len(want)}"
        )
    if components.get("agents") != 0:
        errors.append(
            f"validator loaded {components.get('agents')} custom agents, expected 0; "
            f"the Omp model-tier agents must all be skipped"
        )

    for finding in report.get("findings") or []:
        if not finding_allowed(finding):
            errors.append(
                f"validator diagnostic outside the compatibility allowlist: "
                f"[{finding.get('severity')}] {finding.get('file')}: {finding.get('message')}"
            )

    # The expected Omp-only diagnostics must actually be present: their
    # absence means the converter or loader changed, and the allowlist is
    # then describing a package this check no longer measured.
    seen = {
        (f.get("severity"), f.get("file")) for f in report.get("findings") or []
    }
    for tier in OMP_AGENT_TIERS:
        if ("error", f"agents/{tier}.md") not in seen:
            errors.append(
                f"expected the Omp-only agents/{tier}.md skip diagnostic; its "
                f"absence is a converter change to review"
            )
    for rule in OMP_RULE_FILES:
        if ("error", rule) not in seen:
            errors.append(
                f"expected the Omp-only {rule} frontmatter diagnostic; its "
                f"absence is a converter change to review"
            )


def main() -> int:
    errors: list[str] = []
    try:
        agy = find_agy()
        version_result = subprocess.run(
            [agy, "--version"], capture_output=True, text=True, timeout=30
        )
        version = version_result.stdout.strip()
        if version_result.returncode != 0 or not version:
            raise Failed(f"{agy} --version did not report a version")
        with tempfile.TemporaryDirectory(prefix="daily-driver-agy-check.") as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            plugin_root = check_install(agy, home, errors)
            check_converted_hooks(plugin_root, agy, version, errors)
            check_validator(agy, home, plugin_root, errors)
    except Failed as failure:
        errors.append(str(failure))

    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    if errors:
        return 1
    print(
        f"antigravity conversion holds (agy {version}): "
        f"{len(expected_skills())} skills, SessionStart and ask_question hooks, "
        "zero custom agents, and only allowlisted validator diagnostics"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())