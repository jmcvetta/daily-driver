#!/usr/bin/env python3
"""Exercise Worktrunk sync against disposable Git repositories, never this checkout.

Sync pulls master and prunes remote references, then removes only branches with
matching GitHub merge evidence and no protected local work.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def run(
    cwd: Path, *args: str, env: dict[str, str] | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, check=check)


def branch_exists(repo: Path, branch: str = "stale") -> bool:
    return (
        run(repo, "git", "show-ref", "--verify", f"refs/heads/{branch}", check=False).returncode
        == 0
    )


def remote_ref_exists(repo: Path, branch: str) -> bool:
    return (
        run(
            repo,
            "git",
            "show-ref",
            "--verify",
            f"refs/remotes/origin/{branch}",
            check=False,
        ).returncode
        == 0
    )


class SyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="wt-sync-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.primary = self.root / "master worktree"
        self.remote = self.root / "remote.git"
        self.linked = self.root / "stale worktree"
        self.env = os.environ.copy()
        config = self.root / "user.toml"
        config.write_text("skip-shell-integration-prompt = true\n", encoding="utf-8")
        system = self.root / "system.toml"
        system.touch()
        self.env.update(WORKTRUNK_CONFIG_PATH=str(config), WORKTRUNK_SYSTEM_CONFIG_PATH=str(system))
        self.records = self.root / "merged.json"
        self.records.write_text("[]", encoding="utf-8")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text('#!/bin/sh\n[ "$GH_FIXTURE_FAIL" != 1 ] || exit 1\ncat "$GH_FIXTURE"\n', encoding="utf-8")
        gh.chmod(0o755)
        self.env.update(PATH=f"{bin_dir}:{self.env['PATH']}", GH_FIXTURE=str(self.records))
        self.env.pop("WORKTRUNK_PROJECT_CONFIG_PATH", None)
        self.env.pop("WORKTRUNK_WORKTREE_PATH", None)

        run(self.root, "git", "init", "--bare", "--initial-branch=master", str(self.remote))
        run(self.root, "git", "init", "--initial-branch=master", str(self.primary))
        (self.primary / ".config").mkdir()
        shutil.copy2(ROOT / ".config/wt.toml", self.primary / ".config/wt.toml")
        shutil.copy2(ROOT / "Makefile", self.primary / "Makefile")
        (self.primary / "scripts").mkdir()
        shutil.copy2(ROOT / "scripts/git-sync-cleanup.py", self.primary / "scripts/git-sync-cleanup.py")
        (self.primary / "tracked.txt").write_text("master\n", encoding="utf-8")
        run(self.primary, "git", "config", "user.name", "Sync Test")
        run(self.primary, "git", "config", "user.email", "sync@example.invalid")
        run(self.primary, "git", "add", "Makefile", ".config/wt.toml", "scripts/git-sync-cleanup.py", "tracked.txt")
        run(self.primary, "git", "commit", "-m", "seed")
        run(self.primary, "git", "config", f"url.{self.remote}.insteadOf", "https://github.com/example/repo.git")
        run(self.primary, "git", "remote", "add", "origin", "https://github.com/example/repo.git")
        run(self.primary, "git", "push", "-u", "origin", "master")
        run(self.primary, "git", "worktree", "add", "-b", "stale", str(self.linked), "master")
        (self.linked / "tracked.txt").write_text("integrated\n", encoding="utf-8")
        run(self.linked, "git", "add", "tracked.txt")
        run(self.linked, "git", "commit", "-m", "integrated change")
        run(self.linked, "git", "push", "-u", "origin", "stale")
        run(self.primary, "git", "push", "origin", "--delete", "stale")

    def sync(self, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        command = 'set -e; eval "$(command wt config shell init bash)"; wt -y sync; pwd'
        return run(cwd or self.primary, "bash", "--noprofile", "--norc", "-c", command, env=self.env)

    def publish_upstream(self, branch: str = "stale") -> None:
        run(self.primary, "git", "push", "-u", "origin", branch)

    def integrate_fast_forward(self) -> None:
        run(self.primary, "git", "merge", "--ff-only", "stale")
        run(self.primary, "git", "push", "origin", "master")

    def integrate_squash(self) -> None:
        run(self.primary, "git", "merge", "--squash", "stale")
        run(self.primary, "git", "commit", "-m", "integrate stale by squash")
        run(self.primary, "git", "push", "origin", "master")

    def record_merge(self, branch: str = "stale", **overrides: object) -> None:
        record = {
            "headRefName": branch,
            "headRefOid": run(self.primary, "git", "rev-parse", branch).stdout.strip(),
            "isCrossRepository": False,
            "mergeCommit": {"oid": run(self.primary, "git", "rev-parse", "master").stdout.strip()},
            "baseRefName": "master",
        }
        record.update(overrides)
        self.records.write_text(json.dumps([record]), encoding="utf-8")

    def add_caller(self) -> Path:
        caller = self.root / "caller worktree"
        run(self.primary, "git", "worktree", "add", "-b", "caller", str(caller), "master")
        return caller

    def test_linked_caller_returns_to_master_without_pruning_worktrees(self) -> None:
        """Shell integration returns to master while routine sync keeps worktrees."""
        caller = self.add_caller()
        self.integrate_fast_forward()
        result = self.sync(caller)
        self.assertEqual(result.stdout.splitlines()[-1], str(self.primary))
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))
        self.assertTrue(caller.exists())
        self.assertTrue(branch_exists(self.primary, "caller"))

    def test_fast_forward_verified_branch_is_removed(self) -> None:
        self.integrate_fast_forward()
        self.record_merge()
        self.sync()
        self.assertFalse(self.linked.exists())
        self.assertFalse(branch_exists(self.primary))

    def test_squash_verified_branch_is_removed(self) -> None:
        """A verified squash merge removes the clean local worktree."""
        self.publish_upstream()
        self.integrate_squash()
        self.record_merge()
        self.sync()
        self.assertFalse(self.linked.exists())
        self.assertFalse(branch_exists(self.primary))
        self.assertTrue(remote_ref_exists(self.primary, "stale"))

    def test_verified_direct_branch_with_live_upstream_is_removed(self) -> None:
        """A verified branch-only ref is removed without deleting its upstream."""
        tip = run(self.primary, "git", "rev-parse", "master").stdout.strip()
        run(self.primary, "git", "branch", "direct", tip)
        self.publish_upstream("direct")
        self.record_merge("direct")
        self.sync()
        self.assertFalse(branch_exists(self.primary, "direct"))
        self.assertTrue(remote_ref_exists(self.primary, "direct"))

    def test_merged_linked_branch_with_live_upstream_is_kept(self) -> None:
        """Routine sync keeps integrated linked worktrees with live upstreams."""
        self.publish_upstream()
        self.integrate_fast_forward()
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))
        self.assertTrue(remote_ref_exists(self.primary, "stale"))

    def test_merged_branch_without_upstream_metadata_is_kept(self) -> None:
        """Routine sync keeps integrated branches without upstream metadata."""
        self.integrate_fast_forward()
        run(self.primary, "git", "branch", "--unset-upstream", "stale")
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_unmerged_branch_with_live_upstream_is_kept(self) -> None:
        """Cleanup must not remove a worktree that still adds commits."""
        (self.linked / "new.txt").write_text("unpublished\n", encoding="utf-8")
        run(self.linked, "git", "add", "new.txt")
        run(self.linked, "git", "commit", "-m", "unpublished change")
        self.publish_upstream()
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_unmerged_branch_without_upstream_is_kept(self) -> None:
        """An unintegrated branch needs no tracking metadata to be worth keeping."""
        run(self.primary, "git", "branch", "--unset-upstream", "stale")
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_gone_upstream_does_not_delete_unmerged_branch(self) -> None:
        """A gone remote ref alone must not destroy an unpublished linked worktree."""
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_dirty_stale_worktree_is_kept(self) -> None:
        """Cleanup must not delete user files or the branch that owns them."""
        (self.linked / "user-data.txt").write_text("keep\n", encoding="utf-8")
        self.integrate_fast_forward()
        self.record_merge()
        result = self.sync()
        self.assertEqual(result.stdout.splitlines()[-1], str(self.primary))
        self.assertNotIn("could not be removed", result.stderr)
        self.assertTrue(self.linked.exists())
        self.assertEqual((self.linked / "user-data.txt").read_text(encoding="utf-8"), "keep\n")
        self.assertTrue(branch_exists(self.primary))

    def test_locked_stale_worktree_is_kept(self) -> None:
        """Routine sync also leaves locked worktrees intact."""
        self.integrate_fast_forward()
        run(self.primary, "git", "worktree", "lock", str(self.linked))
        self.record_merge()
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_advanced_stale_worktree_is_kept(self) -> None:
        """A commit made after integration must keep the worktree alive."""
        self.integrate_fast_forward()
        self.record_merge()
        (self.linked / "later.txt").write_text("later work\n", encoding="utf-8")
        run(self.linked, "git", "add", "later.txt")
        run(self.linked, "git", "commit", "-m", "later work")
        self.sync()
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_sync_pulls_remote_update_and_prunes_stale_ref_from_fresh_caller(self) -> None:
        caller = self.add_caller()
        upstream = self.root / "upstream"
        run(self.root, "git", "clone", str(self.remote), str(upstream))
        run(upstream, "git", "config", "user.name", "Sync Test")
        run(upstream, "git", "config", "user.email", "sync@example.invalid")
        (upstream / "update.txt").write_text("updated\n", encoding="utf-8")
        run(upstream, "git", "add", "update.txt")
        run(upstream, "git", "commit", "-m", "upstream update")
        run(upstream, "git", "push", "origin", "master")
        stale_tip = run(self.primary, "git", "rev-parse", "stale").stdout.strip()
        run(self.primary, "git", "update-ref", "refs/remotes/origin/stale", stale_tip)
        self.assertTrue(remote_ref_exists(self.primary, "stale"))
        result = self.sync(caller)
        self.assertEqual(result.stdout.splitlines()[-1], str(self.primary))
        self.assertEqual((self.primary / "update.txt").read_text(encoding="utf-8"), "updated\n")
        self.assertFalse(remote_ref_exists(self.primary, "stale"))
        self.assertTrue(caller.exists())
        self.assertTrue(branch_exists(self.primary, "caller"))

    def test_branch_tip_change_at_deletion_preserves_ref(self) -> None:
        self.integrate_fast_forward()
        self.record_merge()
        run(self.primary, "git", "worktree", "remove", str(self.linked))
        original = run(self.primary, "git", "rev-parse", "stale").stdout.strip()
        changed = run(self.primary, "git", "rev-parse", "stale^").stdout.strip()
        real_git = shutil.which("git")
        git_shim = self.root / "bin" / "git"
        git_shim.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = update-ref ] && [ "$2" = -d ] && [ "$3" = refs/heads/stale ]; then\n'
            '  "$REAL_GIT" update-ref "$3" "$NEW_TIP" "$4" || exit 1\n'
            'fi\n'
            'exec "$REAL_GIT" "$@"\n', encoding="utf-8"
        )
        git_shim.chmod(0o755)
        self.env.update(REAL_GIT=real_git, NEW_TIP=changed)
        result = self.sync()
        self.assertNotEqual(original, changed)
        self.assertEqual(run(self.primary, "git", "rev-parse", "stale").stdout.strip(), changed)
        self.assertIn("could not remove branch stale", result.stderr)

    def test_wrong_base_and_fork_records_are_ignored(self) -> None:
        self.integrate_fast_forward()
        for overrides in ({"baseRefName": "other"}, {"isCrossRepository": True}):
            with self.subTest(overrides=overrides):
                self.record_merge(**overrides)
                self.sync()
                self.assertTrue(self.linked.exists())
                self.assertTrue(branch_exists(self.primary))

    def test_failed_lookup_preserves_branch(self) -> None:
        self.integrate_fast_forward()
        self.record_merge()
        self.env["GH_FIXTURE_FAIL"] = "1"
        result = self.sync()
        self.assertIn("cleanup skipped", result.stderr)
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))

    def test_tracked_change_survives_matching_record(self) -> None:
        self.integrate_fast_forward()
        self.record_merge()
        (self.linked / "tracked.txt").write_text("local change\n", encoding="utf-8")
        self.sync()
        self.assertEqual((self.linked / "tracked.txt").read_text(encoding="utf-8"), "local change\n")
        self.assertTrue(branch_exists(self.primary))

    def test_ignored_artifact_survives_routine_sync(self) -> None:
        """Ignored-only local artifacts survive when sync keeps an integrated worktree."""
        exclude = Path(run(self.linked, "git", "rev-parse", "--git-path", "info/exclude").stdout.strip())
        exclude.write_text("irreplaceable.txt\n", encoding="utf-8")
        artifact = self.linked / "irreplaceable.txt"
        run(self.linked, "git", "check-ignore", "irreplaceable.txt")
        artifact.write_text("raw run data\n", encoding="utf-8")
        self.integrate_fast_forward()
        self.record_merge()
        self.assertEqual(run(self.linked, "git", "status", "--porcelain").stdout, "")
        self.sync()
        self.assertTrue(artifact.exists())
        self.assertEqual(artifact.read_text(encoding="utf-8"), "raw run data\n")
        self.assertTrue(self.linked.exists())
        self.assertTrue(branch_exists(self.primary))


if __name__ == "__main__":
    unittest.main()
