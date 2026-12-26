#!/usr/bin/env python3
"""Enforce Daily Driver's eight Rust complexity and size limits.

The gate runs three tools on every Rust source tree under ROOT:
  * cargo clippy (locked, all targets) with six named lints denied;
  * rust-code-analysis-cli for per-function cognitive complexity from its
    metrics JSON (never Clippy's cognitive_complexity lint or module sums);
  * tokei for per-file production code counts excluding blanks and comments.

It also checks `rust-quality-exceptions.json` (cognitive-complexity and
file-length exceptions only; Clippy exceptions belong in local
`#[expect(clippy::..., reason = "...")]` attributes) and fails on missing
tools, tool errors, malformed output, incomplete source coverage, unused
exceptions, or an exception that matches more than one violation.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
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
        (["rustc", "--version"], f"rustc {RUST_VERSION} ", True),
        (["cargo", "--version"], "cargo ", True),
        (["cargo", "clippy", "--version"], f"clippy {CLIPPY_VERSION} ", True),
        (["tokei", "--version"], f"tokei {TOKEI_VERSION} ", True),
        (["rust-code-analysis-cli", "--version"], f"rust-code-analysis-cli {RCA_VERSION}", True),
    ]
    for cmd, expected_prefix, _ in checks:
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


def strip_rust_comments(text: str) -> str:
    """Remove block and line comments for source-level lint attribute inspection."""
    without_block = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", without_block)


def check_lint_attributes(rust_files: list[str], root: Path) -> list[str]:
    """Reject blanket `allow` of governed lints and crate-wide or reasonless `expect`."""
    errors: list[str] = []
    lint_names = {name.removeprefix("clippy::") for name in CLIPPY_LIMITS}
    for rel in rust_files:
        code = strip_rust_comments((root / rel).read_text(encoding="utf-8", errors="replace"))
        for match in re.finditer(r"#\s*(!?)\s*\[\s*allow\s*\(([^\]]*)\)\s*\]", code):
            body = match.group(2)
            used = sorted(lint for lint in lint_names if lint in body or lint.replace("_", "-") in body)
            if used:
                errors.append(f"{rel}: blanket #[allow] of {', '.join(used)} is forbidden; use item #[expect(..., reason = \"...\")]")
        for match in re.finditer(r"#\s*(!?)\s*\[\s*expect\s*\(([^\]]*)\)\s*\]", code):
            inner, body = match.group(1), match.group(2)
            used = sorted(lint for lint in lint_names if lint in body or lint.replace("_", "-") in body)
            if not used:
                continue
            if inner == "!":
                errors.append(f"{rel}: crate-level #[expect] of {', '.join(used)} is too broad; annotate the specific item")
            elif not re.search(r"\breason\s*=", body):
                errors.append(f"{rel}: #[expect] of {', '.join(used)} requires reason = \"...\"")
    return errors


def run_clippy(manifests: list[str], env: dict[str, str], root: Path) -> list[str]:
    """Run locked Clippy over all targets of every manifest and report failures."""
    failures: list[str] = []
    deny_args = [arg for lint in CLIPPY_LIMITS for arg in ("-D", lint)]
    for manifest in manifests:
        cmd = [
            "cargo", "clippy", "--locked", "--all-targets", "--manifest-path", manifest,
            "--message-format=json", "--", *deny_args, "-D", "unfulfilled_lint_expectations",
        ]
        proc = run_tool(cmd, root, env)
        if proc.returncode == 0:
            continue
        seen: set[tuple[str, int, str, str]] = set()
        reported = 0
        for line in proc.stdout.splitlines():
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                failures.append(f"{manifest}: malformed cargo/clippy JSON line: {exc}")
                continue
            if not isinstance(event, dict) or event.get("reason") != "compiler-message":
                continue
            message = event.get("message") or {}
            code_info = message.get("code") or {}
            code = code_info.get("code") or ""
            if message.get("level") != "error":
                continue
            primary = next((s for s in message.get("spans", []) if s.get("is_primary")), {})
            key = (str(primary.get("file_name", manifest)), int(primary.get("line_start") or 0), code, message.get("message", ""))
            if key in seen:
                continue
            seen.add(key)
            reported += 1
            path_name = str(primary.get("file_name", manifest))
            limit_note = f" (limit {CLIPPY_LIMITS[code]})" if code in CLIPPY_LIMITS else ""
            failures.append(
                f"{path_name}:{key[1]}: {code}{limit_note}: {key[3]}\n{(message.get('rendered') or '').strip()}"
            )
        failures.append(f"{manifest}: `cargo clippy --locked --all-targets --manifest-path {manifest}` failed with exit {proc.returncode} ({reported} error diagnostics)")
        if reported == 0 and proc.stderr.strip():
            failures.append(f"{manifest} cargo stderr:\n{proc.stderr.strip()[-4000:]}")
    return failures


def cognitive_node_score(node: dict, start_line: int) -> float | None:
    """Return a function node's own cognitive score, excluding nested function sums."""
    metrics = node.get("metrics")
    if not isinstance(metrics, dict) or not isinstance(metrics.get("cognitive"), dict):
        return None
    cog_sum = metrics["cognitive"].get("sum")
    if not isinstance(cog_sum, (int, float)) or isinstance(cog_sum, bool) or not math.isfinite(cog_sum):
        return None
    total = float(cog_sum)
    children = node.get("spaces", [])
    for child in children:
        if not isinstance(child, dict):
            return None
        if child.get("kind") in ("function", "closure"):
            child_metrics = child.get("metrics") or {}
            child_cog = (child_metrics.get("cognitive") or {}).get("sum")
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
            score = cognitive_node_score(child, start_line)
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
            # Also check already-matched violations so duplicate exceptions are reported as unused/ambiguous.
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
    env["RUSTUP_TOOLCHAIN"] = RUST_VERSION

    failures: list[str] = []
    failures.extend(check_tool_versions(env))
    failures.extend(check_clippy_config(root))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    manifests = walk_repo_files(root, names={"Cargo.toml"})
    rust_files = walk_repo_files(root, suffix=".rs")
    failures.extend(check_lint_attributes(rust_files, root))

    if rust_files and not manifests:
        failures.append(f"Cargo.toml manifest is missing while Rust sources exist: {', '.join(rust_files[:10])}")
    elif rust_files and manifests:
        manifest_dirs = {PurePosixPath(m).parent for m in manifests}
        for rel in rust_files:
            pure = PurePosixPath(rel)
            if not any(d == PurePosixPath(".") or d in pure.parents for d in manifest_dirs):
                failures.append(f"{rel}: Rust source is not under any Cargo.toml manifest directory")

    failures.extend(run_clippy(manifests, env, root) if manifests else [])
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
    for violation, reason in excepted:
        print(f"EXCEPTED: {violation.label()} — {reason}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        print(f"check-rust-quality: FAILED ({len(unexcepted)} unexcepted limit violation(s), {len(failures) - len(unexcepted)} tool/config/coverage/exception error(s))", file=sys.stderr)
        return 1

    print(
        f"check-rust-quality: OK ({len(manifests)} manifest(s), {len(rust_files)} Rust source file(s) analyzed, "
        f"{len(prod_files)} production file(s) size-checked, {len(excepted)} exception(s))"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
