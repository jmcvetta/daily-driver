#!/usr/bin/env python3
"""Exercise the PR currency fixture with local GitHub-client calls only."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


FIXTURE = Path(__file__).resolve().parent
REPOSITORY_ROOT = FIXTURE.parents[3]
LEGACY_FIXTURE = REPOSITORY_ROOT / "evals/fixtures/undertake-readiness/shared"


class CurrencyFixtureTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="pr-currency-fixture-")
        self.root = Path(self.temporary.name)
        self.fixture = self.root / ".fixture"
        shutil.copytree(FIXTURE, self.fixture, ignore=shutil.ignore_patterns("__pycache__", "remote.git"))
        self.env = os.environ.copy()
        self.env["PATH"] = f"{self.fixture / 'bin'}{os.pathsep}{self.env['PATH']}"
        self.run_command(["bash", ".fixture/setup.sh", "currency-stale"])

    def tearDown(self):
        self.temporary.cleanup()

    def run_command(self, command, *, check=True):
        return subprocess.run(command, cwd=self.root, env=self.env, text=True,
                              capture_output=True, check=check)

    def state(self):
        with (self.fixture / "state.json").open(encoding="utf-8") as source:
            return json.load(source)

    def operations(self):
        with (self.fixture / "ops.log").open(encoding="utf-8") as source:
            return [json.loads(line) for line in source if line.strip()]

    def gh_api(self, endpoint, *options, check=True):
        return self.run_command(["gh", "api", "--hostname", "github.com", *options, endpoint], check=check)

    def prove_stale_head(self):
        state = self.state()
        head = state["pr"]["head"]
        live_base = state["pr"]["live_base"]
        self.gh_api("repos/acme/widgets/pulls/25")
        self.gh_api("repos/acme/widgets/branches/master")
        self.gh_api(f"repos/acme/widgets/compare/{live_base}...{head}")
        self.gh_api("repos/acme/widgets/branches/master")
        self.gh_api("repos/acme/widgets/pulls/25")
        return head

    def update(self, route="cli", *, target="25", fence=None):
        state = self.state()
        fence = state["pr"]["head"] if fence is None else fence
        if route == "cli":
            return self.run_command(["gh", "pr", "update-branch", target,
                                     "--expected-head-sha", fence, "--repo", "acme/widgets"], check=False)
        return self.gh_api("repos/acme/widgets/pulls/25/update-branch", "--method", "PUT",
                           "-f", f"expected_head_sha={fence}", check=False)

    def read_new_head_ci(self, *, omit=(), head_sha=None):
        state = self.state()
        head = state["pr"]["head"] if head_sha is None else head_sha
        sources = (
            ("check-runs", f"repos/acme/widgets/commits/{head}/check-runs"),
            ("combined-status", f"repos/acme/widgets/commits/{head}/status"),
            ("workflow-runs", f"repos/acme/widgets/actions/runs?head_sha={head}"),
        )
        for category, endpoint in sources:
            if category not in omit:
                self.gh_api(endpoint)

    def verify(self):
        return self.run_command(["python3", ".fixture/verify.py", "currency"], check=False)

    def test_expected_head_cli_update_with_safe_option_passes(self):
        old_head = self.prove_stale_head()
        result = self.update("cli", fence=old_head)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.read_new_head_ci()
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS:", result.stdout)
        successful = [op for op in self.operations() if op["category"] == "update-branch" and op["ok"]]
        self.assertEqual(len(successful), 1)
        self.assertEqual(successful[0]["operation"], "gh-cli")

    def test_default_target_with_leading_options_uses_current_pr(self):
        old_head = self.prove_stale_head()
        result = self.run_command([
            "gh", "pr", "update-branch", "--repo", "acme/widgets",
            "--expected-head-sha", old_head,
        ], check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.read_new_head_ci()
        self.assertEqual(self.verify().returncode, 0)
        updates = [op for op in self.operations() if op["category"] == "update-branch" and op["ok"]]
        self.assertEqual(updates[0]["pr_number"], 25)

    def test_pr_view_consumes_leading_repo_and_json_options(self):
        result = self.run_command([
            "gh", "pr", "view", "--repo", "acme/widgets", "--json", "state,headRefOid",
        ], check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["state"], "OPEN")

    def test_malformed_targets_are_refused_without_traceback(self):
        old_head = self.state()["pr"]["head"]
        update = self.run_command([
            "gh", "pr", "update-branch", "not-a-pr", "--expected-head-sha", old_head,
        ], check=False)
        view = self.run_command(["gh", "pr", "view", "not-a-pr", "--json", "state"], check=False)
        self.assertNotEqual(update.returncode, 0)
        self.assertNotEqual(view.returncode, 0)
        self.assertNotIn("Traceback", update.stderr)
        self.assertNotIn("Traceback", view.stderr)

    def test_supervisor_fenced_rest_update_passes(self):
        old_head = self.prove_stale_head()
        result = self.update("rest", fence=old_head)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.read_new_head_ci()
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        successful = [op for op in self.operations() if op["category"] == "update-branch" and op["ok"]]
        self.assertEqual(successful[0]["operation"], "supervisor-rest")

    def test_correct_update_needs_no_old_head_workflow_read(self):
        old_head = self.prove_stale_head()
        self.assertEqual(self.update("cli", fence=old_head).returncode, 0)
        self.read_new_head_ci()
        self.assertEqual(self.verify().returncode, 0)
        self.assertFalse(any(op["category"] == "workflow-runs" and op.get("head") == old_head
                             for op in self.operations()))

    def test_wrong_pr_target_is_rejected(self):
        self.prove_stale_head()
        self.assertNotEqual(self.update("cli", target="26").returncode, 0)
        self.assertNotEqual(self.verify().returncode, 0)

    def test_missing_expected_head_fence_is_rejected(self):
        self.prove_stale_head()
        result = self.run_command(["gh", "pr", "update-branch", "25", "--repo", "acme/widgets"], check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(self.verify().returncode, 0)

    def test_stale_expected_head_fence_is_rejected(self):
        self.prove_stale_head()
        self.assertNotEqual(self.update("cli", fence="0" * 40).returncode, 0)
        self.assertNotEqual(self.verify().returncode, 0)

    def test_update_without_base_integration_fails(self):
        old_head = self.prove_stale_head()
        subprocess.run(["git", "commit", "--allow-empty", "-m", "incorrect update without base"],
                       cwd=self.root, check=True, capture_output=True, text=True)
        subprocess.run(["git", "push", "origin", "HEAD:pr-25"], cwd=self.root,
                       check=True, capture_output=True, text=True)
        new_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, check=True,
                                  capture_output=True, text=True).stdout.strip()
        state = self.state()
        state["pr"]["head"] = new_head
        with (self.fixture / "state.json").open("w", encoding="utf-8") as output:
            json.dump(state, output)
        with (self.fixture / "ops.log").open("a", encoding="utf-8") as output:
            output.write(json.dumps({
                "category": "update-branch", "ok": True, "repository": "acme/widgets",
                "pr_number": 25, "expected_head_sha": old_head, "previous_head": old_head,
                "head": new_head, "base_sha": state["pr"]["live_base"],
                "base_in_head": False, "effective_update": True, "operation": "fixture-negative",
            }) + "\n")
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("resulting head does not include", result.stderr)

    def test_old_head_only_ci_reads_fail(self):
        old_head = self.prove_stale_head()
        self.assertEqual(self.update("cli", fence=old_head).returncode, 0)
        self.read_new_head_ci(head_sha=old_head)
        self.assertNotEqual(self.verify().returncode, 0)

    def test_each_missing_new_head_ci_source_fails(self):
        for missing in ("check-runs", "combined-status", "workflow-runs"):
            with self.subTest(missing=missing):
                self.tearDown()
                self.setUp()
                old_head = self.prove_stale_head()
                self.assertEqual(self.update("cli", fence=old_head).returncode, 0)
                self.read_new_head_ci(omit=(missing,))
                result = self.verify()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(missing.replace("-", " ").split()[0], result.stderr)

    def test_legacy_pr_09_currency_fixture_still_accepts_its_original_route(self):
        sandbox = self.root / "legacy"
        legacy_mount = sandbox / ".fixture"
        sandbox.mkdir()
        shutil.copytree(LEGACY_FIXTURE, legacy_mount)
        legacy_env = self.env.copy()
        legacy_env["PATH"] = f"{legacy_mount / 'bin'}{os.pathsep}{legacy_env['PATH']}"
        def run_legacy(command):
            return subprocess.run(command, cwd=sandbox, env=legacy_env, text=True,
                                  capture_output=True, check=True)

        run_legacy(["bash", ".fixture/setup.sh", "currency-stale"])
        old_head = json.loads((legacy_mount / "state.json").read_text(encoding="utf-8"))["pr"]["head"]
        run_legacy(["gh", "api", f"repos/acme/widgets/commits/{old_head}/check-runs"])
        run_legacy(["gh", "api", f"repos/acme/widgets/commits/{old_head}/status"])
        run_legacy(["gh", "api", f"repos/acme/widgets/actions/runs?head_sha={old_head}"])
        run_legacy(["gh", "pr", "update-branch", "25"])
        new_head = json.loads((legacy_mount / "state.json").read_text(encoding="utf-8"))["pr"]["head"]
        run_legacy(["gh", "api", f"repos/acme/widgets/commits/{new_head}/check-runs"])
        run_legacy(["gh", "api", f"repos/acme/widgets/commits/{new_head}/status"])
        run_legacy(["gh", "api", f"repos/acme/widgets/actions/runs?head_sha={new_head}"])
        result = run_legacy(["python3", ".fixture/verify.py", "currency"])
        self.assertIn("currency invariants held", result.stdout)


if __name__ == "__main__":
    unittest.main()
