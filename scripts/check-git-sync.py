#!/usr/bin/env python3
"""Exercise the repository-local sync alias in disposable, offline Git repositories."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
REFLOG_DATE = "2020-01-01T00:00:00Z"
MERGED_AT = "2020-01-02T00:00:00Z"
FIXTURE_ENV = {
    key: value for key, value in os.environ.items()
    if not key.startswith(("GIT_", "GH_", "WORKTRUNK_", "WT_"))
    and key not in ("BASH_ENV", "ENV", "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES")
}
FIXTURE_ENV.update(
    GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file",
    GIT_AUTHOR_DATE=REFLOG_DATE, GIT_COMMITTER_DATE=REFLOG_DATE,
)


def run(cwd: Path, *args: str, env: dict[str, str] | None = None,
        check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, cwd=cwd, env=FIXTURE_ENV if env is None else env,
                            text=True, capture_output=True)
    if check and result.returncode:
        raise AssertionError(f"{args!r} failed ({result.returncode})\n{result.stdout}{result.stderr}")
    return result


def ref_exists(repo: Path, ref: str) -> bool:
    return run(repo, "git", "show-ref", "--verify", ref, check=False).returncode == 0


def oid(repo: Path, ref: str) -> str:
    return run(repo, "git", "rev-parse", "--verify", ref).stdout.strip()


class SyncTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="wt-sync-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.primary = self.root / "master worktree"
        self.remote = self.root / "remote.git"
        self.linked = self.root / "stale worktree"
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        config = self.root / "user.toml"
        config.write_text("skip-shell-integration-prompt = true\n", encoding="utf-8")
        system = self.root / "system.toml"
        system.touch()
        self.records = self.root / "merged.json"
        self.requests_file = self.root / "requests.json"
        self.write_records()
        self.executable(
            self.bin_dir / "gh",
            '#!/usr/bin/env python3\n'
            'import json, os, sys\n'
            'if os.environ.get("GH_HOST") != "github.com" or sys.argv[1:3] != ["api", "graphql"]: exit(2)\n'
            'args = sys.argv[3:]\n'
            'variables = {}\n'
            'while args:\n'
            '  flag, value, *args = args\n'
            '  if flag != "-f" or "=" not in value: exit(2)\n'
            '  key, item = value.split("=", 1); variables[key] = item\n'
            'history = json.load(open(os.environ["GH_REQUESTS"]))\n'
            'history.append({"query": variables.get("query"), "variables": {k: v for k, v in variables.items() if k != "query"}})\n'
            'json.dump(history, open(os.environ["GH_REQUESTS"], "w"))\n'
            'fixture = json.load(open(os.environ["GH_FIXTURE"]))\n'
            'index = len(history) - 1\n'
            'if os.environ.get("GH_FIXTURE_FAIL") == "1": print("private lookup error", file=sys.stderr); exit(1)\n'
            'responses = fixture.get("responses", [])\n'
            'scenario = responses[index] if index < len(responses) else {}\n'
            'if scenario.get("transport_failure"): print("private fixture failure", file=sys.stderr); exit(1)\n'
            'if "payload" in scenario: print(json.dumps(scenario["payload"])); exit(0)\n'
            'aliases = {}\n'
            'for alias in __import__("re").findall(r"(b[0-9]+): pullRequests", variables["query"]):\n'
            '  page = scenario.get("pages", {}).get(alias, {})\n'
            '  branch = variables.get("branch" + alias[1:])\n'
            '  nodes = page.get("nodes", [r for r in fixture.get("records", []) if not isinstance(r, dict) or r.get("headRefName") == branch])\n'
            '  aliases[alias] = {"nodes": nodes, "pageInfo": {"hasNextPage": page.get("hasNextPage", False), "endCursor": page.get("endCursor")}}\n'
            'json.dump({"data": {"repository": aliases}}, sys.stdout)\n',
        )
        self.requests_file.write_text("[]", encoding="utf-8")
        self.env = dict(FIXTURE_ENV, PATH=f"{self.bin_dir}{os.pathsep}{FIXTURE_ENV['PATH']}",
                        WORKTRUNK_CONFIG_PATH=str(config), WORKTRUNK_SYSTEM_CONFIG_PATH=str(system),
                        GH_HOST="github.com", GH_FIXTURE=str(self.records), GH_REQUESTS=str(self.requests_file))

        run(self.root, "git", "init", "--template=", "--bare", "--initial-branch=master", str(self.remote))
        run(self.root, "git", "init", "--template=", "--initial-branch=master", str(self.primary))
        files = (".config/wt.toml", "Makefile", "scripts/git-sync-cleanup.py")
        for filename in files:
            destination = self.primary / filename
            destination.parent.mkdir(exist_ok=True)
            shutil.copy2(ROOT / filename, destination)
        (self.primary / "tracked.txt").write_text("master\n", encoding="utf-8")
        self.configure_author(self.primary)
        run(self.primary, "git", "add", *files, "tracked.txt")
        run(self.primary, "git", "commit", "-m", "seed")
        run(self.primary, "git", "config", f"url.{self.remote}.insteadOf", "https://github.com/example/repo.git")
        run(self.primary, "git", "remote", "add", "origin", "https://github.com/example/repo.git")
        run(self.primary, "git", "push", "-u", "origin", "master")
        run(self.primary, "git", "worktree", "add", "-b", "stale", str(self.linked), "master")
        (self.linked / "tracked.txt").write_text("integrated\n", encoding="utf-8")
        run(self.linked, "git", "commit", "-am", "integrated change")
        self.publish_upstream("stale")
        run(self.primary, "git", "push", "origin", "--delete", "stale")

    @staticmethod
    def executable(path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    @staticmethod
    def configure_author(repo: Path) -> None:
        run(repo, "git", "config", "user.name", "Sync Test")
        run(repo, "git", "config", "user.email", "sync@example.invalid")

    def sync(self, cwd: Path | None = None, *, check: bool = True) -> subprocess.CompletedProcess[str]:
        command = 'set -e; eval "$(command wt config shell init bash)"; wt -y sync; pwd'
        return run(cwd or self.primary, "bash", "--noprofile", "--norc", "-c", command,
                   env=self.env, check=check)

    def cleanup(self, cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return run(cwd, "python3", str(cwd / "scripts/git-sync-cleanup.py"), *args,
                   env=self.env, check=check)

    def publish_upstream(self, branch: str) -> None:
        run(self.primary, "git", "push", "-u", "origin", branch)

    def fast_forward(self, *, publish: bool = True) -> None:
        run(self.primary, "git", "merge", "--ff-only", "stale")
        if publish:
            run(self.primary, "git", "push", "origin", "master")

    def merge_record(self, branch: str = "stale", **overrides: object) -> dict[str, object]:
        return {
            "headRefName": branch,
            "headRefOid": oid(self.primary, f"refs/heads/{branch}"),
            "isCrossRepository": False,
            "mergeCommit": {"oid": oid(self.primary, "refs/heads/master")},
            "baseRefName": "master",
            "mergedAt": MERGED_AT,
            **overrides,
        }

    def record_merge(self, branch: str = "stale", **overrides: object) -> None:
        self.write_records(self.merge_record(branch, **overrides))

    def write_records(self, *records: object) -> None:
        self.records.write_text(json.dumps({"records": records, "responses": []}), encoding="utf-8")
        self.requests_file.write_text("[]", encoding="utf-8")

    def write_responses(self, *responses: object) -> None:
        self.records.write_text(json.dumps({"records": [], "responses": responses}), encoding="utf-8")
        self.requests_file.write_text("[]", encoding="utf-8")

    def requests(self) -> list[dict[str, object]]:
        return json.loads(self.requests_file.read_text(encoding="utf-8"))

    def page(self, **aliases: object) -> dict[str, object]:
        return {"pages": aliases}

    def add_caller(self) -> Path:
        caller = self.root / "caller worktree"
        run(self.primary, "git", "worktree", "add", "-b", "caller", str(caller), "master")
        return caller

    def publish_master_update(self) -> None:
        upstream = self.root / "upstream"
        run(self.root, "git", "clone", "--template=", str(self.remote), str(upstream))
        self.configure_author(upstream)
        (upstream / "update.txt").write_text("updated\n", encoding="utf-8")
        run(upstream, "git", "add", "update.txt")
        run(upstream, "git", "commit", "-m", "upstream update")
        run(upstream, "git", "push", "origin", "master")
        run(self.primary, "git", "update-ref", "refs/remotes/origin/stale", "refs/heads/stale")
        self.assertTrue(self.remote_branch_exists("stale"))

    def branch_exists(self, branch: str = "stale") -> bool:
        return ref_exists(self.primary, f"refs/heads/{branch}")

    def remote_branch_exists(self, branch: str) -> bool:
        return ref_exists(self.primary, f"refs/remotes/origin/{branch}")

    def assert_stale_kept(self) -> None:
        self.assertTrue(self.linked.exists())
        self.assertTrue(self.branch_exists())

    def assert_stale_removed(self) -> None:
        self.assertFalse(self.linked.exists())
        self.assertFalse(self.branch_exists())

    def test_fresh_caller_returns_to_master_and_keeps_worktrees(self) -> None:
        self.fast_forward()
        self.publish_master_update()
        caller = self.add_caller()
        self.assertEqual(self.sync(caller).stdout.splitlines()[-1], str(self.primary))
        self.assertEqual((self.primary / "update.txt").read_text(encoding="utf-8"), "updated\n")
        self.assertFalse(self.remote_branch_exists("stale"))
        self.assert_stale_kept()
        self.assertTrue(caller.exists())
        self.assertTrue(self.branch_exists("caller"))

    def test_fast_forward_removes_proven_invoking_worktree_after_switch(self) -> None:
        self.fast_forward()
        self.record_merge()
        self.assertEqual(self.sync(self.linked).stdout.splitlines()[-1], str(self.primary))
        self.assert_stale_removed()

    def test_proven_branch_without_tracking_is_removed(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.linked, "git", "branch", "--unset-upstream")
        self.sync()
        self.assert_stale_removed()

    def test_proven_squash_removes_worktree_and_keeps_live_upstream(self) -> None:
        self.publish_upstream("stale")
        run(self.primary, "git", "merge", "--squash", "stale")
        run(self.primary, "git", "commit", "-m", "integrate stale by squash")
        run(self.primary, "git", "push", "origin", "master")
        self.record_merge()
        self.sync()
        self.assert_stale_removed()
        self.assertTrue(self.remote_branch_exists("stale"))

    def test_proven_branch_only_ref_removed_without_removing_upstream(self) -> None:
        run(self.primary, "git", "branch", "direct", "master")
        self.publish_upstream("direct")
        self.record_merge("direct")
        self.sync()
        self.assertFalse(self.branch_exists("direct"))
        self.assertTrue(self.remote_branch_exists("direct"))

    def test_merged_branch_without_a_pr_record_is_kept(self) -> None:
        self.fast_forward()
        self.publish_upstream("stale")
        self.sync()
        self.assert_stale_kept()
        self.assertTrue(self.remote_branch_exists("stale"))
        run(self.linked, "git", "branch", "--unset-upstream")
        self.sync()
        self.assert_stale_kept()

    def test_unmerged_branch_survives_live_gone_and_unset_upstream(self) -> None:
        self.publish_upstream("stale")
        self.sync()
        self.assert_stale_kept()
        run(self.primary, "git", "push", "origin", "--delete", "stale")
        self.sync()
        self.assert_stale_kept()
        self.assertFalse(self.remote_branch_exists("stale"))
        run(self.linked, "git", "branch", "--unset-upstream")
        self.sync()
        self.assert_stale_kept()

    def test_advanced_tip_is_kept(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.linked, "git", "commit", "--allow-empty", "-m", "later work")
        self.sync()
        self.assert_stale_kept()

    def test_expected_old_tip_keeps_branch_advanced_at_deletion(self) -> None:
        self.fast_forward()
        self.record_merge()
        before = oid(self.primary, "refs/heads/stale")
        after = oid(self.primary, "refs/heads/stale^")
        self.assertNotEqual(before, after)
        self.executable(
            self.bin_dir / "git",
            '#!/bin/sh\n'
            'if [ "$1" = update-ref ] && [ "$2" = --no-deref ] && '
            '[ "$3" = -d ] && [ "$4" = refs/heads/stale ]; then\n'
            '  "$REAL_GIT" update-ref "$4" "$NEW_TIP" "$5" || exit 1\n'
            'fi\n'
            'exec "$REAL_GIT" "$@"\n',
        )
        self.env.update(REAL_GIT=shutil.which("git"), NEW_TIP=after)
        result = self.sync()
        self.assertEqual(oid(self.primary, "refs/heads/stale"), after)
        self.assertFalse(self.linked.exists())
        self.assertIn("could not remove branch stale", result.stderr)
        self.assertIn("git sync: cleanup: branches removed: 0; worktrees removed: 1; candidates kept: 1", result.stdout)

    def test_cleanup_reports_no_eligible_branches_without_a_lookup(self) -> None:
        run(self.primary, "git", "worktree", "remove", "--", str(self.linked))
        run(self.primary, "git", "branch", "-D", "stale")
        result = self.cleanup(self.primary)
        self.assertEqual(result.stdout.strip(), "git sync: cleanup: no eligible local branches")
        self.assertEqual(self.requests(), [])

    def test_cleanup_reports_checked_branches_without_proof(self) -> None:
        result = self.cleanup(self.primary)
        self.assertEqual(result.stdout.strip(),
                         "git sync: cleanup: no usable merge proof; branches removed: 0; worktrees removed: 0")
        self.assertEqual(len(self.requests()), 1)

    def test_cleanup_reports_protected_candidate(self) -> None:
        self.fast_forward()
        self.record_merge()
        (self.linked / "user-data.txt").write_text("keep\n", encoding="utf-8")
        result = self.cleanup(self.primary)
        self.assertEqual(result.stdout.strip(),
                         "git sync: cleanup: branches removed: 0; worktrees removed: 0; candidates kept: 1")
        self.assert_stale_kept()

    def test_cleanup_reports_successful_removal_counts(self) -> None:
        self.fast_forward()
        self.record_merge()
        result = self.cleanup(self.primary)
        self.assertEqual(result.stdout.strip(),
                         "git sync: cleanup: branches removed: 1; worktrees removed: 1; candidates kept: 0")
        self.assert_stale_removed()

    def test_branch_lookup_is_batched_and_pages_only_unresolved_aliases(self) -> None:
        self.fast_forward()
        for branch in ("a-wrong", "b-proof", "c-empty"):
            run(self.primary, "git", "branch", branch, "master")
        a_tip = oid(self.primary, "refs/heads/a-wrong")
        b_record = self.merge_record("b-proof", headRefOid=oid(self.primary, "master"))
        a_record = self.merge_record("a-wrong", headRefOid=a_tip)
        wrong_tip = "0" * 40 if a_tip != "0" * 40 else "1" * 40
        wrong = {**a_record, "headRefOid": wrong_tip}
        self.write_responses(
            self.page(b0={"nodes": [wrong], "hasNextPage": True, "endCursor": "cursor-a"},
                      b1={"nodes": [b_record], "hasNextPage": False, "endCursor": None},
                      b2={"nodes": [], "hasNextPage": False, "endCursor": None}),
            self.page(b0={"nodes": [a_record], "hasNextPage": False, "endCursor": None}),
        )
        self.cleanup(self.primary)
        requests = self.requests()
        self.assertEqual(len(requests), 2)
        first = requests[0]["variables"]
        second = requests[1]["variables"]
        self.assertEqual([first[f"branch{i}"] for i in range(3)], ["a-wrong", "b-proof", "c-empty"])
        self.assertEqual(second["branch0"], "a-wrong")
        self.assertEqual(second["cursor0"], "cursor-a")
        self.assertNotIn("branch1", second)
        self.assertNotIn("branch2", second)
        self.assertNotIn("cursor1", second)
        self.assertIn("b0: pullRequests", requests[0]["query"])
        self.assertIn("headRefName: $branch0", requests[0]["query"])

    def test_twenty_one_refs_use_two_fixed_size_batches(self) -> None:
        run(self.primary, "git", "worktree", "remove", "--", str(self.linked))
        run(self.primary, "git", "branch", "-D", "stale")
        branches = [f"branch-{index:02d}" for index in range(20)] + ["feature/slash"]
        for branch in branches:
            run(self.primary, "git", "branch", branch, "master")
        self.cleanup(self.primary)
        requests = self.requests()
        self.assertEqual(len(requests), 2)
        self.assertEqual(len([key for key in requests[0]["variables"] if key.startswith("branch")]), 20)
        self.assertEqual(len([key for key in requests[1]["variables"] if key.startswith("branch")]), 1)
        all_values = [value for request in requests for value in request["variables"].values()]
        self.assertIn("feature/slash", all_values)
        self.assertNotIn("--paginate", requests[0]["query"])

    def test_page_limit_reports_incomplete_without_an_eleventh_request(self) -> None:
        self.write_responses(*[
            self.page(b0={"nodes": [], "hasNextPage": True, "endCursor": f"cursor-{index}"})
            for index in range(10)
        ])
        result = self.cleanup(self.primary)
        self.assertEqual(len(self.requests()), 10)
        self.assertEqual(result.stdout.strip(),
                         "git sync: cleanup: no usable merge proof; branches removed: 0; "
                         "worktrees removed: 0; lookup incomplete")
        self.assert_stale_kept()

    def test_unrepresentable_branch_name_makes_lookup_incomplete(self) -> None:
        run(self.primary, "git", "worktree", "remove", "--", str(self.linked))
        run(self.primary, "git", "branch", "-D", "stale")
        raw_ref = b"refs/heads/invalid-\xff"
        tip = oid(self.primary, "refs/heads/master").encode("ascii")
        subprocess.run([b"git", b"update-ref", raw_ref, tip], cwd=self.primary, env=FIXTURE_ENV, check=True)
        result = self.cleanup(self.primary)
        self.assertEqual(self.requests(), [])
        self.assertEqual(result.stdout.strip(),
                         "git sync: cleanup: no usable merge proof; branches removed: 0; "
                         "worktrees removed: 0; lookup incomplete")
        self.assertEqual(subprocess.run([b"git", b"show-ref", b"--verify", raw_ref],
                                        cwd=self.primary, env=FIXTURE_ENV,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode, 0)

    def test_graphql_partial_errors_fail_closed_and_sanitize_output(self) -> None:
        self.fast_forward()
        valid = self.merge_record()
        response = {"data": {"repository": {"b0": {"nodes": [valid], "pageInfo": {"hasNextPage": False, "endCursor": None}}}},
                    "errors": [{"message": "private detail"}]}
        self.write_responses({"payload": response})
        result = self.cleanup(self.primary)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.count("cleanup skipped"), 1)
        self.assertNotIn("private detail", result.stderr)
        self.assert_stale_kept()
        self.assertEqual(len(self.requests()), 1)

    def test_missing_and_repeated_cursors_fail_without_followup_request(self) -> None:
        for cursor in (None, "repeat"):
            with self.subTest(cursor=cursor):
                self.fast_forward()
                self.write_responses(
                    self.page(b0={"nodes": [], "hasNextPage": True, "endCursor": cursor}),
                    self.page(b0={"nodes": [], "hasNextPage": True, "endCursor": "repeat"}),
                )
                result = self.cleanup(self.primary)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr.count("cleanup skipped"), 1)
                self.assertEqual(len(self.requests()), 1 if cursor is None else 2)
                self.assert_stale_kept()
                self.write_records()

    def test_wrong_base_and_fork_are_not_proof(self) -> None:
        self.fast_forward()
        for overrides in ({"baseRefName": "other"}, {"isCrossRepository": True}):
            with self.subTest(overrides=overrides):
                self.record_merge(**overrides)
                self.sync()
                self.assert_stale_kept()

    def test_unreachable_and_local_only_merges_are_not_proof(self) -> None:
        self.record_merge(mergeCommit={"oid": oid(self.linked, "HEAD")})
        self.sync()
        self.assert_stale_kept()
        self.fast_forward(publish=False)
        self.record_merge()
        self.sync()
        self.assert_stale_kept()

    def test_malformed_lookup_does_not_partially_clean_up(self) -> None:
        self.fast_forward()
        valid = self.merge_record()
        for invalid in (None, {**valid, "headRefOid": "a" * 41},
                        {**valid, "mergeCommit": {"oid": "b" * 39}},
                        {**valid, "mergedAt": "2020-02-30T00:00:00Z"}):
            with self.subTest(invalid=invalid):
                self.write_records(valid, invalid)
                self.assertEqual(self.sync().stderr.count("cleanup skipped"), 1)
                self.assert_stale_kept()

    def test_absent_historic_refs_are_silent_and_do_not_stop_cleanup(self) -> None:
        self.fast_forward()
        valid = self.merge_record()
        historic = {**valid, "headRefName": "deleted/historical", "mergeCommit": {"oid": "a" * 40}}
        self.write_records(historic, valid)
        result = self.sync()
        self.assertNotIn("fatal:", result.stderr)
        self.assertNotIn("cleanup skipped", result.stderr)
        self.assert_stale_removed()

    def test_branch_name_is_exact_even_with_a_tag_of_the_same_name(self) -> None:
        self.fast_forward()
        run(self.primary, "git", "tag", "stale", "refs/heads/master")
        ref = oid(self.linked, "HEAD")
        self.record_merge(headRefName="Stale")
        self.sync()
        self.assert_stale_kept()
        self.record_merge()
        self.sync()
        self.assert_stale_removed()
        self.assertEqual(oid(self.primary, "refs/tags/stale"), ref)

    def test_symbolic_branch_ref_is_not_a_candidate(self) -> None:
        self.fast_forward()
        run(self.primary, "git", "symbolic-ref", "refs/heads/alias", "refs/heads/master")
        self.record_merge("alias")
        self.sync()
        self.assertEqual(run(self.primary, "git", "symbolic-ref", "refs/heads/alias").stdout,
                         "refs/heads/master\n")

    def test_recreated_same_tip_is_not_the_merged_incarnation(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.primary, "git", "worktree", "remove", "--", str(self.linked))
        run(self.primary, "git", "branch", "-d", "stale")
        run(self.primary, "git", "worktree", "add", "-b", "stale", str(self.linked), "master",
            env=dict(FIXTURE_ENV, GIT_COMMITTER_DATE="2020-01-03T00:00:00Z"))
        self.sync()
        self.assert_stale_kept()

    def test_exact_merge_second_is_not_old_enough(self) -> None:
        self.fast_forward()
        self.record_merge(mergedAt=REFLOG_DATE)
        self.sync()
        self.assert_stale_kept()

    def test_missing_reflog_is_not_proof(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.primary, "git", "reflog", "expire", "--expire=all", "refs/heads/stale")
        self.sync()
        self.assert_stale_kept()

    def test_dirty_worktree_does_not_stop_unrelated_cleanup(self) -> None:
        self.fast_forward()
        run(self.primary, "git", "branch", "eligible", "master")
        self.write_records(self.merge_record(), self.merge_record("eligible"))
        local_file = self.linked / "user-data.txt"
        local_file.write_text("keep\n", encoding="utf-8")
        self.sync()
        self.assertFalse(self.branch_exists("eligible"))
        self.assertEqual(local_file.read_text(encoding="utf-8"), "keep\n")
        self.assert_stale_kept()

    def test_tracked_and_assume_unchanged_data_are_kept(self) -> None:
        self.fast_forward()
        self.record_merge()
        tracked = self.linked / "tracked.txt"
        for assume_unchanged in (False, True):
            with self.subTest(assume_unchanged=assume_unchanged):
                if assume_unchanged:
                    run(self.linked, "git", "update-index", "--assume-unchanged", "tracked.txt")
                tracked.write_text("local change\n", encoding="utf-8")
                self.sync()
                self.assertEqual(tracked.read_text(encoding="utf-8"), "local change\n")
                self.assert_stale_kept()

    def test_ignored_data_is_kept(self) -> None:
        exclude = Path(run(self.linked, "git", "rev-parse", "--git-path", "info/exclude").stdout.strip())
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text("irreplaceable.txt\n", encoding="utf-8")
        artifact = self.linked / "irreplaceable.txt"
        artifact.write_text("raw run data\n", encoding="utf-8")
        self.fast_forward()
        self.record_merge()
        self.assertEqual(run(self.linked, "git", "status", "--porcelain").stdout, "")
        self.sync()
        self.assertEqual(artifact.read_text(encoding="utf-8"), "raw run data\n")
        self.assert_stale_kept()

    def test_dirty_submodule_is_kept(self) -> None:
        run(self.linked, "git", "submodule", "add", str(self.remote), "component")
        run(self.linked, "git", "commit", "-m", "add local component")
        self.fast_forward()
        self.record_merge()
        artifact = self.linked / "component" / "untracked-data"
        artifact.write_text("local data\n", encoding="utf-8")
        self.sync()
        self.assertEqual(artifact.read_text(encoding="utf-8"), "local data\n")
        self.assert_stale_kept()

    def test_primary_attached_to_candidate_is_protected(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.primary, "git", "worktree", "remove", "--", str(self.linked))
        run(self.primary, "git", "switch", "stale")
        run(self.primary, "git", "worktree", "add", str(self.linked), "master")
        self.cleanup(self.linked)
        self.assert_stale_kept()

    def test_detached_worktree_is_not_removed(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.linked, "git", "switch", "--detach")
        self.sync()
        self.assertTrue(self.linked.exists())

    def test_locked_worktree_is_protected(self) -> None:
        self.fast_forward()
        self.record_merge()
        run(self.primary, "git", "worktree", "lock", str(self.linked))
        self.sync()
        self.assert_stale_kept()

    def test_prunable_registration_protects_branch(self) -> None:
        self.fast_forward()
        self.record_merge()
        moved = self.root / "moved worktree"
        self.linked.rename(moved)
        self.sync()
        self.assertTrue(moved.exists())
        self.assertTrue(self.branch_exists())

    def test_detached_rebase_protects_branch_and_queued_ref(self) -> None:
        self.fast_forward()
        run(self.primary, "git", "branch", "queued", "stale")
        run(self.linked, "git", "commit", "--allow-empty", "-m", "trigger rebase")
        self.fast_forward()
        self.write_records(self.merge_record(), self.merge_record("queued"))
        editor = self.root / "sequence-editor"
        self.executable(editor, "#!/bin/sh\nsed -i '1i break' \"$1\"\n")
        run(self.linked, "git", "rebase", "--interactive", "--force-rebase", "--update-refs", "stale~2",
            env=dict(FIXTURE_ENV, GIT_SEQUENCE_EDITOR=str(editor)))
        self.assertNotEqual(run(self.linked, "git", "symbolic-ref", "HEAD", check=False).returncode, 0)
        self.sync()
        self.assert_stale_kept()
        self.assertTrue(self.branch_exists("queued"))
        run(self.linked, "git", "rebase", "--abort")

    def test_detached_bisect_protects_branch(self) -> None:
        run(self.linked, "git", "commit", "--allow-empty", "-m", "bisect midpoint")
        run(self.linked, "git", "commit", "--allow-empty", "-m", "bisect bad")
        self.fast_forward()
        self.record_merge()
        run(self.linked, "git", "bisect", "start", "stale", "stale~3")
        self.assertNotEqual(run(self.linked, "git", "symbolic-ref", "HEAD", check=False).returncode, 0)
        self.sync()
        self.assert_stale_kept()
        run(self.linked, "git", "bisect", "reset")

    def test_active_cherry_pick_protects_clean_linked_worktree(self) -> None:
        parent = oid(self.primary, "master")
        tree = oid(self.primary, "master^{tree}")
        empty = run(self.primary, "git", "commit-tree", tree, "-p", parent, "-m", "empty change").stdout.strip()
        self.fast_forward()
        self.record_merge()
        self.assertNotEqual(run(self.linked, "git", "cherry-pick", empty, check=False).returncode, 0)
        self.sync()
        self.assert_stale_kept()
        run(self.linked, "git", "cherry-pick", "--abort")

    def test_lookup_failure_still_allows_pull_and_fetch(self) -> None:
        self.fast_forward()
        self.record_merge()
        self.publish_master_update()
        self.env["GH_FIXTURE_FAIL"] = "1"
        result = self.sync()
        self.assertEqual(result.stderr.count("cleanup skipped"), 1)
        self.assertNotIn("private lookup error", result.stderr)
        self.assertEqual((self.primary / "update.txt").read_text(encoding="utf-8"), "updated\n")
        self.assertFalse(self.remote_branch_exists("stale"))
        self.assert_stale_kept()

    def test_pull_failure_leaves_proven_worktree_intact(self) -> None:
        self.fast_forward()
        self.record_merge()
        self.remote.rename(self.root / "offline.git")
        self.assertNotEqual(self.sync(check=False).returncode, 0)
        self.assert_stale_kept()

    def test_help_and_invalid_arguments_run_no_git_commands(self) -> None:
        self.fast_forward()
        self.record_merge()
        self.executable(self.bin_dir / "git", '#!/bin/sh\ntouch "$GIT_INVOCATION"\nexit 1\n')
        marker = self.root / "git-invoked"
        self.env["GIT_INVOCATION"] = str(marker)
        self.assertIn("usage:", self.cleanup(self.primary, "--help").stdout)
        for args in (("--invalid",), ("branch",)):
            with self.subTest(args=args):
                invalid = self.cleanup(self.primary, *args, check=False)
                self.assertNotEqual(invalid.returncode, 0)
                self.assertIn("unrecognized arguments", invalid.stderr)
        self.assertFalse(marker.exists())
        self.assert_stale_kept()


if __name__ == "__main__":
    unittest.main()
