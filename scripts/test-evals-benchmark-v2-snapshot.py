"""Offline tests for independently frozen benchmark batches."""

from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("evals-benchmark-v2-snapshot.py")
SPEC = importlib.util.spec_from_file_location("benchmark_v2_snapshot", SCRIPT)
assert SPEC and SPEC.loader
snapshot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(snapshot)


class BatchSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.root_patch = patch.object(snapshot, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.pin_patch = patch.object(snapshot, "PINNED", {
            name: hashlib.sha256(b"common\n").hexdigest() for name in snapshot.PINNED
        })
        self.pin_patch.start()
        self.addCleanup(self.pin_patch.stop)
        self.run_git("init", "-q")
        for name in snapshot.COMMON:
            self.put(name, "common\n")
        self.put("evals/coder-eval-omp/src/agent.py", "adapter\n")
        for batch, cases in snapshot.BATCHES.items():
            self.put(f"evals/benchmark-v2/fixtures/{batch}/setup.sh", "fixture\n")
            for case in cases:
                self.put(f"evals/benchmark-v2/tasks/{case}.yaml", "sandbox: {}\n")
        self.put("evals/benchmark-v2/smoke/tasks/task-worktree/01-isolate-new-task-omp.yaml",
                 "sandbox:\n  template_sources:\n    - type: template_dir\n      path: ../../fixtures\n")
        self.put("evals/benchmark-v2/smoke/fixtures/setup.sh", "smoke\n")
        files = [p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                 if p.is_file() and ".git" not in p.relative_to(self.root).parts]
        self.run_git("add", "--", *files)
        self.run_git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "inputs")
        self.revision = self.run_git("rev-parse", "HEAD").strip()

    def run_git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def put(self, name, contents):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")

    def test_other_batch_does_not_invalidate_selected_batch(self):
        frozen = snapshot.freeze(self.revision, "pr-currency", "cohort")
        self.put("evals/benchmark-v2/fixtures/readiness/setup.sh", "changed\n")
        snapshot.verify(frozen, "pr-currency", "cohort")
        self.put("evals/benchmark-v2/fixtures/pr-currency/setup.sh", "changed\n")
        with self.assertRaisesRegex(ValueError, "digest changed"):
            snapshot.verify(frozen, "pr-currency", "cohort")

    def test_smoke_is_independent_and_detects_new_fixture(self):
        frozen = snapshot.freeze(self.revision, "core", "smoke")
        self.put("evals/benchmark-v2/fixtures/core/setup.sh", "changed\n")
        snapshot.verify(frozen, "core", "smoke")
        self.put("evals/benchmark-v2/smoke/fixtures/untracked.sh", "unexpected\n")
        with self.assertRaisesRegex(ValueError, "untracked or missing"):
            snapshot.verify(frozen, "core", "smoke")

    def test_unknown_snapshot_fields_and_abbreviated_revision_are_refused(self):
        frozen = snapshot.freeze(self.revision, "core", "smoke")
        frozen["extra"] = True
        with self.assertRaisesRegex(ValueError, "unknown or missing"):
            snapshot.verify(frozen, "core", "smoke")
        with self.assertRaisesRegex(ValueError, "full commit SHA"):
            snapshot.freeze(self.revision[:12], "core", "smoke")

    def test_audited_source_cannot_change_a_fixed_protocol_input(self):
        path = "evals/experiments/omp-gpt-6.1-sol-ablation.yaml"
        self.put(path, "different model\n")
        self.run_git("add", "--", path)
        self.run_git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "changed route")
        revision = self.run_git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "fixed protocol input changed"):
            snapshot.freeze(revision, "core", "smoke")

    def test_shared_price_updates_do_not_change_frozen_rates(self):
        frozen = snapshot.freeze(self.revision, "core", "smoke")
        self.put("evals/coder-eval-omp/prices.json", "new reviewer price")
        self.put("evals/prices.yaml", "new reviewer price")
        snapshot.verify(frozen, "core", "smoke")
        self.put("evals/benchmark-v2/pricing/omp.json", "changed campaign price")
        with self.assertRaisesRegex(ValueError, "selected input digest changed"):
            snapshot.verify(frozen, "core", "smoke")

    def test_selected_task_cannot_use_another_batch_fixture(self):
        case = snapshot.BATCHES["pr-currency"][0]
        self.put(f"evals/benchmark-v2/tasks/{case}.yaml",
                 "sandbox:\n  template_sources:\n    - type: template_dir\n      path: ../../fixtures/readiness\n")
        self.run_git("add", "--", f"evals/benchmark-v2/tasks/{case}.yaml")
        self.run_git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "contamination")
        revision = self.run_git("rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "escapes selected input root"):
            snapshot.freeze(revision, "pr-currency", "cohort")


if __name__ == "__main__":
    unittest.main()
