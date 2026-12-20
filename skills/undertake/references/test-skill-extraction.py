#!/usr/bin/env python3
"""The extracted skill contracts stay reachable and mandatory.

`embark`, `review-cycle` and `undertake` carry workflow outlines in their
`SKILL.md` bodies and complete contracts in shared files under `references/`.
Two failures are invisible to a reader of the outline alone: a body that
outgrows the 24,000-byte window Antigravity loads, and an extracted reference
the body no longer sends the reader to — or sends them to without the
read-before-action instruction that makes the read mandatory. This check
fails on both, structurally: it reads the link graph and the instruction
around each link, not a copy of the prose.

It lives beside the extracted files it guards. Run it directly:

    python3 skills/undertake/references/test-skill-extraction.py

No third-party imports; the Makefile may invoke it as-is.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILLS = ("undertake", "embark", "review-cycle")
HARNESS_REFERENCES = {"claude.md", "omp.md", "codex.md", "antigravity.md"}
BODY_BYTE_CAP = 24_000
LINK = re.compile(r"\]\(\s*([^)\s]+)\s*\)")


def body_of(path: Path) -> str:
    """The skill body after the frontmatter, matching check-manifests."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return "".join(lines[i + 1 :])
    return text


def shared_references(skill_dir: Path) -> list[Path]:
    return sorted(
        p
        for p in (skill_dir / "references").glob("*.md")
        if p.name not in HARNESS_REFERENCES
    )


class ExtractionContract(unittest.TestCase):
    def test_bodies_fit_the_loaded_window(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                body = body_of(ROOT / "skills" / name / "SKILL.md")
                self.assertLessEqual(len(body.encode("utf-8")), BODY_BYTE_CAP)

    def test_every_harness_route_is_linked(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                body = body_of(ROOT / "skills" / name / "SKILL.md")
                for harness in sorted(HARNESS_REFERENCES):
                    self.assertIn(f"](references/{harness})", body)

    def test_every_extraction_is_linked_with_a_mandatory_read(self):
        for name in SKILLS:
            skill_dir = ROOT / "skills" / name
            body = body_of(skill_dir / "SKILL.md")
            paragraphs = re.split(r"\n\s*\n", body)
            for reference in shared_references(skill_dir):
                target = f"references/{reference.name}"
                with self.subTest(skill=name, reference=reference.name):
                    holders = [p for p in paragraphs if f"]({target})" in p]
                    self.assertTrue(
                        holders, f"{name}: nothing links {target}"
                    )
                    self.assertTrue(
                        any(
                            re.search(r"\bread\b", p, re.IGNORECASE)
                            and re.search(r"\bbefore\b", p, re.IGNORECASE)
                            for p in holders
                        ),
                        f"{name}: {target} is linked without a "
                        "read-before-action instruction",
                    )

    def test_every_relative_link_resolves(self):
        for name in SKILLS:
            skill_dir = ROOT / "skills" / name
            files = [skill_dir / "SKILL.md", *shared_references(skill_dir)]
            for source in files:
                text = source.read_text(encoding="utf-8")
                for target in LINK.findall(text):
                    if target.startswith(("http://", "https://", "#", "mailto:")):
                        continue
                    path = (source.parent / target.split("#")[0]).resolve()
                    with self.subTest(source=str(source.relative_to(ROOT)), target=target):
                        self.assertTrue(path.exists(), f"broken link {target}")


if __name__ == "__main__":
    unittest.main()
