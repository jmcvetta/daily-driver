#!/usr/bin/env python3
"""Validate the shared skill components without a harness CLI.

`check-skills` used to run `claude plugin validate --strict skills`. Claude
Code is best effort, and checking a shared skill must not require the Claude
CLI. This script keeps the skill-component validation and runs anywhere
Python does.

For every `skills/<name>/SKILL.md` it checks:

- the file reads as UTF-8;
- a `---` YAML frontmatter block opens the file and closes;
- `name` is a nonempty string matching the skill directory;
- `description` is a nonempty string, not a list or mapping.

A directory under `skills/` without a `SKILL.md` is not a loadable skill and
fails as well. Deeper shared-tree rules (the Codex description cap,
harness-neutral prose and reference links) stay in `check-manifests.py`.

No third-party imports: this runs from a Makefile on a laptop and from CI, and
a dependency install between the two is a place for them to differ.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Skill frontmatter here is flat `key: value` with folded or literal block
# scalars. This is not a full YAML parser: it reads that shape and reports a
# collection value as "not a string" rather than guessing at it.
KEY = re.compile(r"([A-Za-z0-9_-]+):(.*)$")
BLOCK_SCALAR = {">", ">-", ">+", "|", "|-", "|+"}


def scalar_value(parts: list[str]) -> str | None:
    """Return the field's string value, or None when it is a collection."""
    head, *rest = parts
    if head in BLOCK_SCALAR:
        return " ".join(part for part in rest if part).strip()
    if head.startswith(("[", "{")):
        return None
    if not head:
        if any(
            part.startswith(("- ", "-\t")) or KEY.match(part)
            for part in rest
            if part
        ):
            return None
        return ""
    return " ".join(part for part in [head, *rest] if part).strip().strip("\"'")


def frontmatter(
    path: Path, where: str, errors: list[str]
) -> dict[str, str | None] | None:
    """Read one skill's frontmatter fields, reporting an unreadable block."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(f"{where}: cannot read as UTF-8: {exc}")
        return None
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        errors.append(f"{where}: no `---` frontmatter block at the top of the file")
        return None
    end = next(
        (i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"),
        None,
    )
    if end is None:
        errors.append(f"{where}: frontmatter block has no closing `---`")
        return None
    fields: dict[str, list[str]] = {}
    key: str | None = None
    for lineno, line in enumerate(lines[1:end], 2):
        match = KEY.match(line)
        if match and not line[:1].isspace():
            key = match.group(1)
            fields[key] = [match.group(2).strip()]
        elif key is not None:
            fields[key].append(line.strip())
        else:
            errors.append(
                f"{where}:{lineno}: frontmatter line is not a `key: value` field"
            )
            return None
    return {name: scalar_value(parts) for name, parts in fields.items()}


def field_errors(
    fields: dict[str, str | None], directory: str, where: str
) -> list[str]:
    """Return the name and description requirements a loadable skill carries."""
    errors: list[str] = []
    name = fields.get("name")
    if "name" not in fields:
        errors.append(f"{where}: frontmatter has no `name`")
    elif name is None:
        errors.append(
            f"{where}: frontmatter `name` must be a string, not a collection"
        )
    elif not name:
        errors.append(f"{where}: frontmatter `name` is empty")
    elif name != directory:
        errors.append(
            f"{where}: frontmatter name is {name!r} but the directory is {directory!r}"
        )

    description = fields.get("description")
    if "description" not in fields:
        errors.append(f"{where}: frontmatter has no `description`")
    elif description is None:
        errors.append(
            f"{where}: frontmatter `description` must be a string, not a collection"
        )
    elif not description:
        errors.append(f"{where}: frontmatter `description` is empty")
    return errors


def main() -> int:
    errors: list[str] = []
    skills_root = ROOT / "skills"
    directories = (
        sorted(path for path in skills_root.iterdir() if path.is_dir())
        if skills_root.is_dir()
        else []
    )
    if not directories:
        errors.append("skills/: no skill directories found")
    checked = 0
    for directory in directories:
        skill = directory / "SKILL.md"
        where = skill.relative_to(ROOT)
        if not skill.is_file():
            errors.append(f"{where}: missing for skill directory {directory.name!r}")
            continue
        checked += 1
        fields = frontmatter(skill, str(where), errors)
        if fields is not None:
            errors.extend(field_errors(fields, directory.name, str(where)))

    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    if errors:
        return 1
    print(
        f"skills valid: {checked} skill(s) have readable frontmatter, "
        "matching names and string descriptions"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
