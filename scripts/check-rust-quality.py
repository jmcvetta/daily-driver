#!/usr/bin/env python3
"""Enforce Daily Driver's eight Rust complexity and size limits.

The gate runs three tools on every Rust source tree under ROOT:
  * cargo clippy (locked, all targets) for six governed lints;
  * rust-code-analysis-cli for per-function cognitive complexity from its
    metrics JSON (never Clippy's cognitive_complexity lint or module sums);
  * tokei for per-file production code counts excluding blanks and comments.

Clippy runs the six governed lints with `--force-warn` so neither `#[allow]` nor
an over-broad `#[expect]` can suppress a diagnostic from the gate's view. The
script then fails on every diagnostic that is not matched one-to-one by a
local item-level `#[expect(clippy::<lint>, reason = "...")]` on a specific `fn`,
and fails on any unmatched expectation. Cognitive and file-length exceptions
come only from `rust-quality-exceptions.json` with the same one-to-one rule.

Missing tools, tool errors, malformed output, incomplete source coverage,
unused or broad exceptions, or configuration drift all fail the gate.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

RUST_VERSION = "1.101.0"
CLIPPY_VERSION = "0.1.101"
TOKEI_VERSION = "12.1.2"
RCA_VERSION = "0.0.25"

COGNITIVE_LIMIT = 15
FILE_CODE_LIMIT = 500

CLIPPY_LIMITS = {
    "clippy::too_many_lines": 100,
    "clippy::excessive_nesting": 5,
    "clippy::too_many_arguments": 7,
    "clippy::type_complexity": 250,
    "clippy::struct_excessive_bools": 3,
    "clippy::fn_params_excessive_bools": 3,
}

CLIPPY_CONFIG_KEYS = {
    "too-many-lines-threshold": 100,
    "excessive-nesting-threshold": 5,
    "too-many-arguments-threshold": 7,
    "type-complexity-threshold": 250,
    "max-struct-bools": 3,
    "max-fn-params-bools": 3,
}

EXCEPTION_RULES = frozenset({"cognitive-complexity", "file-length"})
IGNORED_DIRS = frozenset({".git", "target", "node_modules"})
TEST_ONLY_DIRS = frozenset({"tests", "benches", "fixtures", "generated"})
TEST_ONLY_NAMES = ("test.rs", "tests.rs")
GENERATED_MARKERS = ("@generated", "DO NOT EDIT")


@dataclass(frozen=True)
class Violation:
    """One measured limit excess before exception matching."""

    rule: str
    path: str
    item: str
    observed: int
    limit: int
    start_line: int | None = None

    def label(self) -> str:
        where = f"{self.path}:{self.start_line}" if self.start_line else self.path
        return f"{where}: {self.item}: {self.rule} observed={self.observed} limit={self.limit}"


def run_tool(cmd: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a tool to completion, capturing output without raising on exit status."""
    try:
        return subprocess.run(
            cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(cmd, returncode=127, stdout="", stderr=str(exc))


def rel_posix(path: str) -> str:
    """Normalize a path string to a repository-relative POSIX path."""
    normalized = PurePosixPath(os.path.normpath(path)).as_posix()
    return normalized[2:] if normalized.startswith("./") else normalized


def is_test_only_path(rel: str) -> bool:
    """is_test_only_path reports whether a relative Rust path is test-only or fixture code."""
    pure = PurePosixPath(rel)
    parts = pure.parts[:-1]
    if any(part in TEST_ONLY_DIRS for part in parts):
        return True
    name = pure.name
    if name in TEST_ONLY_NAMES:
        return True
    stem = name[:-3]  # strip .rs
    return stem.startswith("test_") or stem.endswith("_test") or stem.endswith("_tests")


def is_generated_source(path: Path) -> bool:
    """is_generated_source checks the file header for a conventional generated-code marker."""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            header = "".join(line for _, line in zip(range(5), handle) if line.strip())
    except OSError:
        return False
    return any(marker in header for marker in GENERATED_MARKERS)


def is_production_source(root: Path, rel: str) -> bool:
    """is_production_source applies the documented production file-length scope."""
    if is_test_only_path(rel):
        return False
    return not is_generated_source(root / rel)


def walk_repo_files(root: Path, names: set[str] | None = None, suffix: str | None = None) -> list[str]:
    """Collect sorted repository-relative file paths, pruning build and VCS directories."""
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        for filename in sorted(filenames):
            if (names and filename in names) or (suffix and filename.endswith(suffix)):
                rel = (Path(dirpath) / filename).relative_to(root).as_posix()
                found.append(rel)
    return sorted(found)


def check_tool_versions(env: dict[str, str]) -> list[str]:
    """Verify every required tool is installed at the pinned version."""
    errors: list[str] = []
    checks = [
        (["rustc", "--version"], f"rustc {RUST_VERSION} "),
        (["cargo", "--version"], "cargo "),
        (["cargo", "clippy", "--version"], f"clippy {CLIPPY_VERSION} "),
        (["tokei", "--version"], f"tokei {TOKEI_VERSION} "),
        (["rust-code-analysis-cli", "--version"], f"rust-code-analysis-cli {RCA_VERSION}"),
    ]
    for cmd, expected_prefix in checks:
        proc = run_tool(cmd, ROOT, env)
        output = (proc.stdout + proc.stderr).strip()
        if proc.returncode != 0 or not output.startswith(expected_prefix):
            label = " ".join(cmd)
            errors.append(
                f"missing or wrong version for `{label}`: expected `{expected_prefix}`; "
                f"got exit {proc.returncode}: {output or '(no output)'} "
                "(run `bash scripts/install-rust-quality-tools.sh`)"
            )
    return errors


def check_toolchain_file(root: Path) -> list[str]:
    """Verify rust-toolchain.toml matches the governed channel and includes Clippy."""
    path = root / "rust-toolchain.toml"
    if not path.is_file():
        return ["rust-toolchain.toml is missing at the repository root"]
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        return [f"rust-toolchain.toml is not valid TOML: {exc}"]
    toolchain = data.get("toolchain") if isinstance(data, dict) else None
    if not isinstance(toolchain, dict):
        return ["rust-toolchain.toml must define [toolchain]"]
    errors: list[str] = []
    if toolchain.get("channel") != RUST_VERSION:
        errors.append(f"rust-toolchain.toml: channel must be {RUST_VERSION!r}, got {toolchain.get('channel')!r}")
    components = toolchain.get("components") or []
    if "clippy" not in components:
        errors.append("rust-toolchain.toml: components must include 'clippy'")
    return errors


def check_clippy_config(root: Path) -> list[str]:
    """Verify root clippy.toml pins the six thresholds and no nested config overrides them."""
    errors: list[str] = []
    config_path = root / "clippy.toml"

    def parse_keys(text: str) -> dict[str, str]:
        values: dict[str, str] = {}
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
        return values

    if not config_path.is_file():
        errors.append("clippy.toml is missing at the repository root")
    else:
        values = parse_keys(config_path.read_text(encoding="utf-8"))
        for key, expected in CLIPPY_CONFIG_KEYS.items():
            if values.get(key) != str(expected):
                errors.append(f"clippy.toml: {key} must be {expected}, got {values.get(key)!r}")

    for rel in walk_repo_files(root, names={"clippy.toml", ".clippy.toml"}):
        if rel == "clippy.toml":
            continue
        values = parse_keys((root / rel).read_text(encoding="utf-8"))
        overridden = sorted(set(values) & set(CLIPPY_CONFIG_KEYS))
        if overridden:
            errors.append(f"{rel}: overrides governed thresholds {', '.join(overridden)}; edit root clippy.toml instead")
    return errors


def mask_rust_source(text: str) -> str:
    """Blank comments, strings and char literals while preserving length and newlines."""
    out = list(text)
    n = len(text)
    i = 0

    def blank(start: int, end: int) -> None:
        for k in range(start, end):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i + 2)
            j = n if j == -1 else j
            blank(i, j)
            i = j
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            depth = 1
            j = i + 2
            while j < n and depth:
                if text.startswith("/*", j):
                    depth += 1
                    j += 2
                elif text.startswith("*/", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            blank(i, j)
            i = j
            continue
        # Raw strings r"...", r#"..."#, br"...", with optional prefix b
        raw_start = i + 1 if (ch == "b" and i + 1 < n and text[i + 1] == "r") else i
        if text[raw_start] == "r":
            j = raw_start + 1
            while j < n and text[j] == "#":
                j += 1
            hashes = j - (raw_start + 1)
            if j < n and text[j] == '"':
                closing = '"' + "#" * hashes
                end = text.find(closing, j + 1)
                end = n if end == -1 else end + len(closing)
                blank(i, end)
                i = end
                continue
        if ch == "b" and i + 1 < n and text[i + 1] == '"':
            i += 1
            continue
        if ch == '"':
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    j += 1
                    break
                j += 1
            blank(i, min(j, n))
            i = min(j, n)
            continue
        if ch == "'":
            # Char literal ('x' or '\n' or '\u{...}'), never a lifetime like 'a.
            m = re.match(r"'(?:\\(?:.|u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2})|[^'\\])'", text[i:])
            if m:
                end = i + m.end()
                blank(i, end)
                i = end
                continue
        i += 1
    return "".join(out)


def skip_attributes_and_space(masked: str, pos: int) -> tuple[int, list[tuple[int, int]]]:
    """Advance past whitespace and further outer attributes, returning bracket spans."""
    spans: list[tuple[int, int]] = []
    n = len(masked)
    while True:
        while pos < n and masked[pos].isspace():
            pos += 1
        m = re.compile(r"#\s*\[").match(masked, pos)
        if not m:
            return pos, spans
        depth = 0
        j = pos + m.end() - 1
        while j < n:
            if masked[j] == "[":
                depth += 1
            elif masked[j] == "]":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        spans.append((pos, j))
        pos = j


def fn_item_span(masked: str, after_attrs: int) -> tuple[int, int] | None:
    """Return (line_start, line_end) of a fn item following attributes, or None."""
    prefix_re = re.compile(
        r'(?:pub\s*(?:\([^)]*\)\s*)?)?(?:const\s+|async\s+|unsafe\s+|extern\s*(?:b?"(?:[^"\\]|\\.)*"\s*)?)*fn\b'
    )
    m = prefix_re.match(masked, after_attrs)
    if not m:
        return None
    # Find the body `{ ... }` or declaration `;` outside parentheses/brackets.
    n = len(masked)
    j = m.end()
    paren = bracket = 0
    body_start = -1
    while j < n:
        c = masked[j]
        if c == "(":
            paren += 1
        elif c == ")":
            paren = max(0, paren - 1)
        elif c == "[":
            bracket += 1
        elif c == "]":
            bracket = max(0, bracket - 1)
        elif paren == 0 and bracket == 0 and c == "{":
            body_start = j
            break
        elif paren == 0 and bracket == 0 and c == ";":
            line_end = masked.count("\n", 0, j + 1) + 1
            return (masked.count("\n", 0, after_attrs) + 1, line_end)
        j += 1
    if body_start == -1:
        return None
    depth = 0
    j = body_start
    while j < n:
        if masked[j] == "{":
            depth += 1
        elif masked[j] == "}":
            depth -= 1
            if depth == 0:
                return (masked.count("\n", 0, after_attrs) + 1, masked.count("\n", 0, j + 1) + 1)
        j += 1
    return None


def governed_rules_in(text: str) -> set[str]:
    """Return canonical clippy:: rule ids mentioned in an attribute body."""
    found: set[str] = set()
    for rule in CLIPPY_LIMITS:
        bare = rule.removeprefix("clippy::")
        for candidate in (bare, bare.replace("_", "-")):
            if re.search(rf"(?<![a-zA-Z0-9_]){re.escape(candidate)}(?![a-zA-Z0-9_])", text):
                found.add(rule)
    return found


def find_clippy_expectations(rust_files: list[str], root: Path) -> tuple[list[dict], list[str]]:
    """Collect narrow fn-level Clippy expectations and reject broad or reasonless ones."""
    expectations: list[dict] = []
    errors: list[str] = []
    attr_open_re = re.compile(r"#\s*(!?)\s*\[")
    next_id = 0

    for rel in rust_files:
        original = (root / rel).read_text(encoding="utf-8", errors="replace")
        masked = mask_rust_source(original)
        for match in attr_open_re.finditer(masked):
            inner = match.group(1) == "!"
            bracket_start = masked.find("[", match.start())
            depth = 0
            j = bracket_start
            while j < len(masked):
                if masked[j] == "[":
                    depth += 1
                elif masked[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            body_masked = masked[bracket_start + 1:j]
            body_original = original[bracket_start + 1:j]
            if re.search(r"\ballow\s*\(", body_masked):
                allow_rules = governed_rules_in(body_masked)
                if allow_rules:
                    errors.append(f"{rel}: blanket #[allow] of {', '.join(sorted(allow_rules))} is forbidden; use fn-level #[expect(..., reason = \"...\")]")
            if not re.search(r"\bexpect\b", body_masked):
                continue
            rules = governed_rules_in(body_masked)
            if not rules:
                continue
            label = f"{rel} #[expect] of {', '.join(sorted(rules))}"
            if inner:
                errors.append(f"{label}: inner crate/module attribute is too broad; annotate a specific fn item")
                continue
            reason_match = re.search(r'\breason\s*=\s*"((?:[^"\\]|\\.)*)"', body_original)
            if not reason_match or not reason_match.group(1).strip():
                errors.append(f"{label}: requires a non-empty reason = \"...\" literal")
                continue
            after_pos, _ = skip_attributes_and_space(masked, j + 1)
            span = fn_item_span(masked, after_pos)
            if span is None:
                errors.append(f"{label}: must directly annotate a specific fn item (not a module, impl, struct or statement)")
                continue
            for rule in sorted(rules):
                next_id += 1
                expectations.append({
                    "id": next_id,
                    "rule": rule,
                    "path": rel,
                    "fn_start_line": span[0],
                    "fn_end_line": span[1],
                    "reason": reason_match.group(1).strip(),
                })
    return expectations, errors


def run_clippy(manifests: list[str], env: dict[str, str], root: Path) -> tuple[list[dict], list[str]]:
    """Run locked Clippy with force-warn on the six lints so attributes cannot hide diagnostics.

    Returns (lint_diagnostics, hard_failures). Unmatched lint_diagnostics fail
    after expectation matching; hard_failures (compile errors, lock/manifest
    errors, non-zero cargo exits) fail unconditionally.
    """
    lint_diags: list[dict] = []
    hard_failures: list[str] = []
    force_args = [arg for lint in CLIPPY_LIMITS for arg in ("--force-warn", lint)]
    for manifest in manifests:
        cmd = [
            "cargo", "clippy", "--locked", "--all-targets", "--manifest-path", manifest,
            "--message-format=json", "--", *force_args,
        ]
        proc = run_tool(cmd, root, env)
        seen_lint: set[tuple[str, str, int, str]] = set()
        seen_err: set[tuple[str, int, str]] = set()
        manifest_dir = os.path.dirname(manifest)

        for line in proc.stdout.splitlines():
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                hard_failures.append(f"{manifest}: malformed cargo/clippy JSON line: {exc}")
                continue
            if not isinstance(event, dict) or event.get("reason") != "compiler-message":
                continue
            message = event.get("message") or {}
            level = message.get("level")
            code = (message.get("code") or {}).get("code") or ""
            primary = next((s for s in message.get("spans", []) if s.get("is_primary")), None)
            raw_file = str(primary.get("file_name")) if primary and primary.get("file_name") else ""
            if raw_file and (root / raw_file).is_file():
                rel_file = rel_posix(raw_file)
            else:
                rel_file = rel_posix(os.path.join(manifest_dir, raw_file)) if raw_file else rel_posix(manifest)
            line_no = int(primary.get("line_start") or 0) if primary else 0
            text_msg = str(message.get("message") or "")

            if code in CLIPPY_LIMITS:
                key = (code, rel_file, line_no, text_msg)
                if key not in seen_lint:
                    seen_lint.add(key)
                    lint_diags.append({
                        "rule": code, "path": rel_file, "line": line_no,
                        "message": text_msg, "rendered": (message.get("rendered") or "").strip(),
                    })
            elif level == "error":
                key = (rel_file, line_no, text_msg)
                if key not in seen_err:
                    seen_err.add(key)
                    hard_failures.append(
                        f"{rel_file}:{line_no}: {code}: {text_msg}\n{(message.get('rendered') or '').strip()}"
                    )

        if proc.returncode != 0:
            hard_failures.append(f"{manifest}: `cargo clippy --locked --all-targets --manifest-path {manifest}` failed with exit {proc.returncode}")
            if proc.stderr.strip():
                hard_failures.append(f"{manifest} cargo stderr:\n{proc.stderr.strip()[-3000:]}")
    return lint_diags, hard_failures


def match_clippy_expectations(diags: list[dict], expectations: list[dict]) -> tuple[list[dict], list[str], list[tuple[dict, str]]]:
    """Match one-to-one Clippy diagnostics to fn-level expectations; unmatched items fail."""
    failures: list[str] = []
    unexcepted: list[dict] = []
    excepted: list[tuple[dict, str]] = []
    claimed_by: dict[int, int] = {}  # diag index -> expectation id

    for exc in expectations:
        matches = [
            (idx, d) for idx, d in enumerate(diags)
            if d["rule"] == exc["rule"] and d["path"] == exc["path"]
            and exc["fn_start_line"] <= d["line"] <= exc["fn_end_line"]
        ]
        desc = f"{exc['rule']} on {exc['path']} fn at lines {exc['fn_start_line']}-{exc['fn_end_line']}"
        if not matches:
            failures.append(f"unused or unfulfilled #[expect] for {desc} (suppresses no current diagnostic)")
        elif len(matches) > 1:
            lines = ", ".join(str(d["line"]) for _, d in matches[:10])
            failures.append(f"one #[expect] for {desc} covers {len(matches)} diagnostics (lines {lines}); use a narrower item")
        else:
            idx, diag = matches[0]
            if idx in claimed_by and claimed_by[idx] != exc["id"]:
                failures.append(f"diagnostic at {diag['path']}:{diag['line']} is claimed by multiple #[expect] attributes")
            else:
                claimed_by[idx] = exc["id"]
                excepted.append((diag, exc["reason"]))

    excepted_indices = set(claimed_by)
    for idx, d in enumerate(diags):
        if idx not in excepted_indices:
            unexcepted.append(d)
            limit = CLIPPY_LIMITS[d["rule"]]
            failures.append(f"{d['path']}:{d['line']}: {d['rule']} limit={limit}: {d['message']}\n{d['rendered']}")
    return unexcepted, failures, excepted


def cognitive_node_score(node: dict) -> float | None:
    """Return a function node's own cognitive score, excluding all direct child spaces."""
    metrics = node.get("metrics")
    if not isinstance(metrics, dict) or not isinstance(metrics.get("cognitive"), dict):
        return None
    cog_sum = metrics["cognitive"].get("sum")
    if not isinstance(cog_sum, (int, float)) or isinstance(cog_sum, bool) or not math.isfinite(cog_sum):
        return None
    total = float(cog_sum)
    children = node.get("spaces", [])
    if not isinstance(children, list):
        return None
    for child in children:
        if not isinstance(child, dict):
            return None
        child_metrics = child.get("metrics") or {}
        child_cog = (child_metrics.get("cognitive") or {}).get("sum", 0.0)
        if not isinstance(child_cog, (int, float)) or isinstance(child_cog, bool) or not math.isfinite(child_cog):
            return None
        total -= float(child_cog)
    return total


def walk_cognitive_spaces(node: dict, rel: str, qualifier: str, violations: list[Violation], errors: list[str]) -> None:
    """Traverse nested analyzer spaces and check each function or method individually."""
    spaces = node.get("spaces")
    if not isinstance(spaces, list):
        errors.append(f"{rel}: analyzer JSON space at {node.get('name')!r} has no spaces list")
        return
    for child in spaces:
        if not isinstance(child, dict) or not isinstance(child.get("name"), str):
            errors.append(f"{rel}: malformed analyzer space entry")
            continue
        kind = child.get("kind")
        name = child["name"]
        start_line = child.get("start_line")
        if not isinstance(start_line, int):
            errors.append(f"{rel}: analyzer space {name} is missing integer start_line")
            continue
        full_name = f"{qualifier}::{name}" if qualifier else name
        if kind in ("function", "closure"):
            score = cognitive_node_score(child)
            if score is None:
                errors.append(f"{rel}:{start_line}: malformed cognitive metrics for {full_name}")
            elif abs(score - round(score)) < 1e-9 and round(score) > COGNITIVE_LIMIT:
                label = "function" if name != "<anonymous>" else "closure"
                violations.append(Violation(
                    rule="cognitive-complexity", path=rel, item=f"{label} {full_name}",
                    observed=int(round(score)), limit=COGNITIVE_LIMIT, start_line=start_line,
                ))
        if kind != "function" and kind != "closure":
            next_qualifier = full_name if kind in ("impl", "trait", "mod", "struct") else qualifier
        else:
            next_qualifier = qualifier
        walk_cognitive_spaces(child, rel, next_qualifier, violations, errors)


def run_cognitive(rust_files: list[str], env: dict[str, str], root: Path) -> tuple[list[Violation], list[str]]:
    """Run rust-code-analysis-cli metrics and check per-function cognitive scores and coverage."""
    violations: list[Violation] = []
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="rust-cognitive-") as out_dir:
        cmd = ["rust-code-analysis-cli", "-m", "-O", "json", "-o", out_dir]
        for rel in rust_files:
            cmd.extend(["-p", rel])
        proc = run_tool(cmd, root, env)
        if proc.returncode != 0:
            return [], [f"rust-code-analysis-cli failed with exit {proc.returncode}: {proc.stderr.strip()[-2000:]}"]
        units: dict[str, dict] = {}
        for json_path in sorted(Path(out_dir).rglob("*.json")):
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                errors.append(f"malformed rust-code-analysis JSON {json_path.name}: {exc}")
                continue
            if not isinstance(data, dict) or data.get("kind") != "unit" or not isinstance(data.get("name"), str):
                errors.append(f"malformed rust-code-analysis unit in {json_path.name}")
                continue
            rel_name = rel_posix(data["name"])
            if rel_name in units:
                errors.append(f"duplicate analyzer unit for {rel_name}")
            units[rel_name] = data

        expected = set(rust_files)
        missing = sorted(expected - set(units))
        extra = sorted(set(units) - expected)
        if missing:
            errors.append(f"incomplete analyzer coverage: no metrics JSON for {len(missing)} Rust source(s): {', '.join(missing[:10])}")
        if extra:
            errors.append(f"unexpected analyzer output for non-source units: {', '.join(extra[:10])}")

        for rel in rust_files:
            unit = units.get(rel)
            if unit is None:
                continue
            if unit.get("name") != rel or not isinstance(unit.get("spaces"), list):
                errors.append(f"{rel}: analyzer unit metadata does not match expected relative source path")
                continue
            walk_cognitive_spaces(unit, rel, "", violations, errors)
    return violations, errors


def run_tokei(prod_files: list[str], env: dict[str, str], root: Path) -> tuple[list[Violation], list[str]]:
    """Run Tokei on production sources and check per-file code counts and coverage."""
    violations: list[Violation] = []
    errors: list[str] = []
    if not prod_files:
        return violations, errors
    proc = run_tool(["tokei", "--output", "json", "--no-ignore", "-t", "Rust", *prod_files], root, env)
    if proc.returncode != 0:
        return [], [f"tokei failed with exit {proc.returncode}: {proc.stderr.strip()[-2000:]}"]
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return [], [f"tokei produced malformed JSON: {exc}"]
    rust_entry = data.get("Rust") if isinstance(data, dict) else None
    reports = rust_entry.get("reports") if isinstance(rust_entry, dict) else None
    if not isinstance(reports, list):
        return [], ["tokei JSON has no Rust.reports list"]
    if rust_entry.get("inaccurate"):
        return [], ["tokei reported inaccurate line statistics for Rust"]

    counts: dict[str, int] = {}
    for report in reports:
        if not isinstance(report, dict) or not isinstance(report.get("name"), str):
            errors.append("tokei JSON report entry is malformed")
            continue
        stats = report.get("stats")
        code = stats.get("code") if isinstance(stats, dict) else None
        if not isinstance(code, int) or isinstance(code, bool):
            errors.append(f"tokei report for {report['name']} lacks integer code count")
            continue
        rel = rel_posix(report["name"])
        if rel in counts:
            errors.append(f"tokei reported duplicate file {rel}")
        counts[rel] = code

    missing = sorted(set(prod_files) - set(counts))
    extra = sorted(set(counts) - set(prod_files))
    if missing or extra or len(reports) != len(counts):
        errors.append(f"incomplete Tokei file coverage: missing={missing[:10]} unexpected={extra[:10]} reports={len(reports)}")

    for rel in prod_files:
        code = counts.get(rel)
        if code is not None and code > FILE_CODE_LIMIT:
            violations.append(Violation(
                rule="file-length", path=rel, item=rel, observed=code, limit=FILE_CODE_LIMIT,
            ))
    return violations, errors


def load_exceptions(root: Path) -> tuple[list[dict], list[str]]:
    """Load and validate rust-quality-exceptions.json entries."""
    path = root / "rust-quality-exceptions.json"
    if not path.exists():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [], [f"rust-quality-exceptions.json is not valid JSON: {exc}"]
    if not isinstance(data, list):
        return [], ["rust-quality-exceptions.json must be a JSON array"]

    errors: list[str] = []
    valid: list[dict] = []
    for index, entry in enumerate(data):
        label = f"rust-quality-exceptions.json[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{label}: entry must be an object")
            continue
        required = {"rule", "path", "item", "reason"}
        allowed = required | {"start_line"}
        missing_keys = required - set(entry)
        extra_keys = set(entry) - allowed
        if missing_keys or extra_keys:
            errors.append(f"{label}: missing keys {sorted(missing_keys)} or unknown keys {sorted(extra_keys)}")
            continue
        if entry["rule"] not in EXCEPTION_RULES:
            errors.append(f"{label}: rule must be one of {sorted(EXCEPTION_RULES)} (use #[expect] for Clippy)")
            continue
        before = len(errors)
        for key in required:
            value = entry[key]
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{label}: {key} must be a non-empty string")
        if any(not isinstance(entry[key], str) for key in required):
            continue
        for key in ("path", "item"):
            if any(ch in entry[key] for ch in "*?["):
                errors.append(f"{label}: {key} must be literal, never a glob")
        pure = PurePosixPath(entry["path"])
        if pure.is_absolute() or ".." in pure.parts or rel_posix(entry["path"]) != entry["path"]:
            errors.append(f"{label}: path must be a normalized repository-relative path")
        if "start_line" in entry and (not isinstance(entry["start_line"], int) or isinstance(entry["start_line"], bool) or entry["start_line"] < 1):
            errors.append(f"{label}: start_line must be a positive integer")
        if entry["rule"] == "file-length" and "start_line" in entry:
            errors.append(f"{label}: start_line is not valid for file-length exceptions")
        if entry["rule"] == "file-length" and entry["item"] != entry["path"]:
            errors.append(f"{label}: file-length item must equal path ({entry['path']!r})")
        if len(errors) == before:
            valid.append(entry)
    return valid, errors


def match_exceptions(violations: list[Violation], exceptions: list[dict]) -> tuple[list[Violation], list[str], list[tuple[Violation, str]]]:
    """Pair narrow exceptions with unique violations; reject unused or broad exceptions."""
    remaining = list(violations)
    errors: list[str] = []
    excepted: list[tuple[Violation, str]] = []
    for exc in exceptions:
        matches = [
            v for v in remaining
            if v.rule == exc["rule"] and v.path == exc["path"] and v.item == exc["item"]
            and ("start_line" not in exc or v.start_line == exc["start_line"])
        ]
        desc = f"{exc['rule']} {exc['path']} {exc['item']}"
        if not matches:
            already = [v for v, _ in excepted if v.rule == exc["rule"] and v.path == exc["path"] and v.item == exc["item"]]
            if already:
                errors.append(f"exception for {desc} duplicates an earlier matching exception")
            else:
                errors.append(f"unused exception for {desc} (it excepts no current violation)")
        elif len(matches) > 1:
            errors.append(f"exception for {desc} matches {len(matches)} violations; narrow it with start_line")
        else:
            violation = matches[0]
            remaining.remove(violation)
            excepted.append((violation, exc["reason"].strip()))
    return remaining, errors, excepted


def main() -> int:
    """Run all eight gates and return 0 only when no failure is found."""
    root = ROOT
    env = dict(os.environ)
    env.pop("RUSTUP_TOOLCHAIN", None)  # rust-toolchain.toml governs rustc/cargo selection

    failures: list[str] = []
    failures.extend(check_tool_versions(env))
    failures.extend(check_clippy_config(root))
    failures.extend(check_toolchain_file(root))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    manifests = walk_repo_files(root, names={"Cargo.toml"})
    rust_files = walk_repo_files(root, suffix=".rs")
    expectations, attribute_errors = find_clippy_expectations(rust_files, root)
    failures.extend(attribute_errors)

    if rust_files and not manifests:
        failures.append(f"Cargo.toml manifest is missing while Rust sources exist: {', '.join(rust_files[:10])}")
    elif rust_files and manifests:
        manifest_dirs = {PurePosixPath(m).parent for m in manifests}
        for rel in rust_files:
            pure = PurePosixPath(rel)
            if not any(d == PurePosixPath(".") or d in pure.parents for d in manifest_dirs):
                failures.append(f"{rel}: Rust source is not under any Cargo.toml manifest directory")

    clippy_diags, clippy_hard_failures = run_clippy(manifests, env, root) if manifests else ([], [])
    failures.extend(clippy_hard_failures)
    _, clippy_match_errors, clippy_excepted = match_clippy_expectations(clippy_diags, expectations)
    failures.extend(clippy_match_errors)

    violations, errors = run_cognitive(rust_files, env, root) if rust_files else ([], [])
    prod_files = [rel for rel in rust_files if is_production_source(root, rel)]
    file_violations, file_errors = run_tokei(prod_files, env, root)
    violations.extend(file_violations)
    errors.extend(file_errors)
    failures.extend(errors)

    exceptions, exception_errors = load_exceptions(root)
    failures.extend(exception_errors)
    unexcepted, match_errors, excepted = match_exceptions(violations, exceptions)
    failures.extend(match_errors)

    for violation in unexcepted:
        failures.append(violation.label())
    for diag, reason in clippy_excepted:
        print(f"EXCEPTED: {diag['path']}:{diag['line']} {diag['rule']} — {reason}")
    for violation, reason in excepted:
        print(f"EXCEPTED: {violation.label()} — {reason}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        print(f"check-rust-quality: FAILED ({len(failures)} failure group(s))", file=sys.stderr)
        return 1

    print(
        f"check-rust-quality: OK ({len(manifests)} manifest(s), {len(rust_files)} Rust source file(s) analyzed, "
        f"{len(prod_files)} production file(s) size-checked, "
        f"{len(clippy_excepted) + len(excepted)} narrow exception(s))"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
