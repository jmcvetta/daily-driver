#!/usr/bin/env python3
"""Exercise manifest boundaries using isolated skill fixtures."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location("check_manifests", Path(__file__).with_name("check-manifests.py"))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class ReferenceChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.skill = self.root / "skills" / "sample" / "SKILL.md"
        self.skill.parent.mkdir(parents=True)

    def errors(self, body):
        self.skill.write_text("---\nname: sample\ndescription: example\n---\n" + body, encoding="utf-8")
        return checker.reference_errors([self.skill], self.root)

    def test_body_limit_counts_utf8_bytes_not_characters(self):
        self.assertEqual(self.errors("é" * 12000), [])
        self.assertTrue(any("24002 bytes" in error for error in self.errors("é" * 12001)))

    def test_unlinked_reference_is_rejected(self):
        references = self.skill.parent / "references"
        references.mkdir()
        (references / "antigravity.md").write_text("Route", encoding="utf-8")
        self.assertTrue(self.errors("Read the active route.\n"))
        self.assertEqual(self.errors("Read [the route](references/antigravity.md).\n"), [])

    def test_antigravity_tool_calls_are_rejected_in_shared_body(self):
        for call in ("ask_question", "invoke_subagent", "`schedule`"):
            with self.subTest(call=call):
                self.assertTrue(self.errors(f"Call {call}.\n"))


if __name__ == "__main__":
    unittest.main()
