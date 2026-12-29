#!/usr/bin/env python3
"""Exercise conflict previews and publication against disposable Git repositories."""

from contextlib import nullcontext
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parent / "pr_conflict_git.py"
SPEC = importlib.util.spec_from_file_location("pr_conflict_git", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
MODULE_SPEC = importlib.util.spec_from_file_location("pr_conflict_publisher", SCRIPT.with_name("pr-conflict-publisher.py"))
PUBLISHER = importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(PUBLISHER)


class ConflictGitTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="conflict-git-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.root / "gitconfig"
        self.config.write_text('[user]\n\tname = Test Author\n\temail = test@example.invalid\n', encoding="utf-8")
        self.env = os.environ.copy()
        # Do not inherit checkout, user, system, credential, or transport settings.
        for key in list(self.env):
            if key.startswith("GIT_") or key in ("HOME", "XDG_CONFIG_HOME"):
                self.env.pop(key)
        self.env.update({"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home),
                         "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(self.config),
                         "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
        self.environment = patch.dict(os.environ, self.env, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.remote = self.root / "remote.git"
        self.checkout = self.root / "checkout"
        self.git(self.root, "init", "--bare", str(self.remote))
        self.git(self.root, "init", str(self.checkout))
        self.git(self.checkout, "checkout", "-b", "head")
        self.write("conflict.txt", "one\ntwo\nthree\nfour\nfive\n")
        self.write("tracked.txt", "original\n")
        self.git(self.checkout, "add", "conflict.txt", "tracked.txt")
        self.git(self.checkout, "commit", "-m", "common ancestor")
        self.git(self.checkout, "checkout", "-b", "base")
        self.write("conflict.txt", "one\ntwo\nBASE\nfour\nfive\n")
        self.write("incoming.txt", "clean incoming change\n")
        self.git(self.checkout, "add", "conflict.txt", "incoming.txt")
        self.git(self.checkout, "commit", "-m", "base change")
        self.base = self.git(self.checkout, "rev-parse", "HEAD")
        self.git(self.checkout, "checkout", "head")
        self.write("conflict.txt", "one\nHEAD\nthree\nfour\nfive\n")
        self.git(self.checkout, "add", "conflict.txt")
        self.git(self.checkout, "commit", "-m", "head change")
        self.head = self.git(self.checkout, "rev-parse", "HEAD")
        self.git(self.checkout, "push", str(self.remote), "head:head", "base:base")
        self.scope = {"head_url": str(self.remote), "head_ref": "refs/heads/head", "head_sha": self.head,
                      "base_url": str(self.remote), "base_ref": "refs/heads/base", "base_sha": self.base}
        self.resolved = "one\nHEAD\nBASE\nfour\nfive\n"
        # Capture both staged and unstaged edits to one file, plus an untracked file.
        self.write("tracked.txt", "staged\n")
        self.git(self.checkout, "add", "tracked.txt")
        self.write("tracked.txt", "staged\nunstaged\n")
        self.write("untracked.txt", "untracked\n")
        self.before = self.checkout_state()
        self.counter = 0

    def git(self, cwd, *args, input=None):
        result = subprocess.run(["git", *args], cwd=cwd, env=self.env, input=input,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return result.stdout.decode("utf-8").strip()

    def write(self, name, content):
        (self.checkout / name).write_text(content, encoding="utf-8")

    def checkout_state(self):
        return (self.git(self.checkout, "status", "--porcelain=v1", "-uall"),
                self.git(self.checkout, "diff", "--binary"),
                self.git(self.checkout, "diff", "--cached", "--binary"),
                (self.checkout / "tracked.txt").read_bytes(),
                (self.checkout / "untracked.txt").read_bytes())

    def preview(self, config=None):
        self.counter += 1
        root = self.root / f"preview-{self.counter}"
        root.mkdir(mode=0o700)
        return MODULE.ConflictGit(root, config=self.config if config is None else config)

    def refs(self):
        return self.git(self.remote, "for-each-ref", "--format=%(refname) %(objectname)")

    def test_inventory_has_real_conflict_stages(self):
        inventory = self.preview().prepare(self.scope, None)
        self.assertEqual(inventory["parents"], [self.head, self.base])
        self.assertEqual(len(inventory["conflicts"]), 1)
        entry = str(inventory["conflicts"][0])
        for value in ("conflict.txt", "one", "HEAD", "BASE"):
            self.assertIn(value, entry)
        self.assertEqual(self.checkout_state(), self.before)

    def test_preview_commit_and_publish_only_expected_ref(self):
        before_refs = self.refs()
        preview = self.preview()
        result = preview.prepare(self.scope, {"conflict.txt": self.resolved})
        self.assertEqual(result["parents"], [self.head, self.base])
        patch_bytes = result["diff"]
        if isinstance(patch_bytes, str):
            patch_bytes = patch_bytes.encode("utf-8")
        self.assertIn(b"diff --git a/conflict.txt b/conflict.txt", patch_bytes)
        self.assertIn(b"diff --git a/incoming.txt b/incoming.txt", patch_bytes)
        # Applying the full patch to an independent clean checkout must reproduce the tree.
        verify = self.root / "verify"
        self.git(self.root, "clone", "--no-checkout", str(self.remote), str(verify))
        self.git(verify, "checkout", "--detach", self.head)
        self.git(verify, "apply", "--index", "--binary", "-", input=patch_bytes)
        self.assertEqual((verify / "conflict.txt").read_text(encoding="utf-8"), self.resolved)
        self.assertEqual((verify / "incoming.txt").read_text(encoding="utf-8"), "clean incoming change\n")
        self.assertEqual(self.git(verify, "write-tree"), result["tree"])
        self.assertEqual(self.refs(), before_refs)
        message = "Merge base into head\n\nReviewed-by: Example <reviewer@example.invalid>\n"
        commit = preview.commit(result["parents"], result["tree"], message)
        self.assertEqual(preview.push(self.scope, commit), "accepted")
        self.assertEqual(preview.tip(str(self.remote), "refs/heads/head"), commit)
        self.assertIsNone(preview.tip(str(self.remote), "refs/heads/missing"))
        self.assertEqual(self.git(self.remote, "show", "-s", "--format=%P", commit), f"{self.head} {self.base}")
        self.assertEqual(self.git(self.remote, "show", "-s", "--format=%T", commit), result["tree"])
        self.assertEqual(self.git(self.remote, "show", "-s", "--format=%B", commit), message.strip())
        self.assertEqual(self.refs().splitlines(), [f"refs/heads/base {self.base}", f"refs/heads/head {commit}"])
        self.assertEqual(self.checkout_state(), self.before)

    def test_invalid_resolutions_are_refused(self):
        cases = [
            {},
            {"conflict.txt": "one\nHEAD\nthree\nfour\nfive\n"},
            {"conflict.txt": "one\ntwo\nBASE\nfour\nfive\n"},
            {"conflict.txt": "one\nHEAD\nBASE\nfour\nchanged\n"},
            {"conflict.txt": self.resolved, "incoming.txt": "changed\n"},
            {"../escape": self.resolved},
            {"/absolute": self.resolved},
        ]
        for resolutions in cases:
            with self.subTest(resolutions=resolutions):
                with self.assertRaises(ValueError):
                    self.preview().prepare(self.scope, resolutions)
        self.assertEqual(self.checkout_state(), self.before)
        self.assertFalse((self.root / "escape").exists())

    def test_changed_tips_and_clean_candidate_are_refused(self):
        for field, ref, replacement in (("head_sha", "refs/heads/head", self.base),
                                        ("base_sha", "refs/heads/base", self.head)):
            with self.subTest(field=field):
                self.git(self.remote, "update-ref", ref, replacement)
                try:
                    with self.assertRaises(ValueError):
                        self.preview().prepare(self.scope, None)
                finally:
                    self.git(self.remote, "update-ref", ref, self.scope[field])
        clean = dict(self.scope, base_ref=self.scope["head_ref"], base_sha=self.head)
        with self.assertRaises(ValueError):
            self.preview().prepare(clean, None)
        self.assertEqual(self.checkout_state(), self.before)

    def test_known_expected_head_refusal_does_not_update_ref(self):
        preview = self.preview()
        result = preview.prepare(self.scope, {"conflict.txt": self.resolved})
        commit = preview.commit(result["parents"], result["tree"], "Merge base\n")
        self.git(self.remote, "update-ref", self.scope["head_ref"], self.base)
        before = self.refs()
        self.assertEqual(preview.push(self.scope, commit), "refused")
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.checkout_state(), self.before)

    def test_hook_and_signing_failures_do_not_publish(self):
        hook_dir = self.root / "hooks"
        hook_dir.mkdir()
        hook = hook_dir / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        signer = self.root / "failing-signer"
        signer.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        signer.chmod(0o755)
        for name, settings in (("hook", f"[core]\n\thooksPath = {hook_dir}\n"),
                               ("signing", f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {signer}\n")):
            with self.subTest(name=name):
                config = self.root / f"{name}.gitconfig"
                config.write_text(self.config.read_text(encoding="utf-8") + settings, encoding="utf-8")
                preview = self.preview(config)
                result = preview.prepare(self.scope, {"conflict.txt": self.resolved})
                before = self.refs()
                with self.assertRaises(ValueError):
                    preview.commit(result["parents"], result["tree"], "Merge base\n")
                self.assertEqual(self.refs(), before)
        self.assertEqual(self.checkout_state(), self.before)


    def test_publisher_fences_changed_authority_draft_and_refs(self):
        for failure in ("revoked", "wrong owner", "hold", "stop", "closed", "base", "head", "draft"):
            with self.subTest(failure=failure):
                publisher, fixture = self.publisher()
                preview = publisher.execute("preview", {"conflict.txt": self.resolved})
                fixture.failure = failure
                before = self.refs()
                with self.assertRaises(ValueError):
                    publisher.execute("complete", preview_id=preview["previewId"], message="Merge with authority")
                self.assertEqual(self.refs(), before)
        self.assertEqual(self.checkout_state(), self.before)

    def test_publisher_accounts_for_lost_reply_without_repeating_push(self):
        pushes = []
        lost_reply = False
        class LostReply(MODULE.ConflictGit):
            def push(self, scope, commit):
                nonlocal lost_reply
                pushes.append(commit)
                result = super().push(scope, commit)
                if result != "accepted":
                    raise AssertionError(result)
                lost_reply = True
                return "unknown"

            def tip(self, url, ref):
                nonlocal lost_reply
                if lost_reply:
                    lost_reply = False
                    raise ValueError("remote read was lost with response")
                return super().tip(url, ref)
        publisher, fixture = self.publisher(git=LostReply)
        preview = publisher.execute("preview", {"conflict.txt": self.resolved})
        args = dict(preview_id=preview["previewId"], message="Merge with authority\n\nOmp-Session: fixture-owner\n")
        with self.assertRaises(PUBLISHER.Unresolved):
            publisher.execute("complete", **args)
        self.assertEqual(len(pushes), 1)
        for field in ("session", "registrationId", "issue", "worktree", "branch"):
            with self.subTest(field=field):
                original = fixture.owner[field]
                fixture.owner[field] = "another"
                with self.assertRaisesRegex(PUBLISHER.Refusal, "another PR owner"):
                    publisher.execute("complete", **args)
                fixture.owner[field] = original
        subsequent = self.git(self.remote, "commit-tree", preview["tree"], "-p", pushes[0], input=b"Later base work\n")
        self.git(self.remote, "update-ref", self.scope["head_ref"], subsequent, pushes[0])
        published = publisher.execute("complete", **args)
        self.assertEqual(publisher.execute("complete", **args), published)
        self.assertEqual(pushes, [published["head"]])
        self.assertEqual(self.git(self.remote, "show", "-s", "--format=%P", published["head"]), f"{self.head} {self.base}")
        self.assertEqual(self.git(self.remote, "show", "-s", "--format=%T", published["head"]), preview["tree"])
        self.assertIn("Omp-Session: fixture-owner", self.git(self.remote, "show", "-s", "--format=%B", published["head"]))
        self.assertEqual(self.refs().splitlines(), [f"refs/heads/base {self.base}", f"refs/heads/head {subsequent}"])
        self.assertTrue(fixture.is_draft)
        self.assertEqual(self.checkout_state(), self.before)

    def test_transient_read_after_commit_keeps_exact_candidate(self):
        class InterruptAfterCommit(MODULE.ConflictGit):
            def commit(inner, *args):
                commit = super().commit(*args)
                if fixture.failure is None:
                    fixture.failure = "closed"
                return commit

        publisher, fixture = self.publisher(git=InterruptAfterCommit)
        preview = publisher.execute("preview", {"conflict.txt": self.resolved})
        args = dict(preview_id=preview["previewId"], message="Merge with authority")
        before = self.refs()
        with self.assertRaises(PUBLISHER.Refusal):
            publisher.execute("complete", **args)
        self.assertEqual(self.refs(), before)
        fixture.failure = "resolved read"
        published = publisher.execute("complete", **args)
        self.assertEqual(self.git(self.remote, "show", "-s", "--format=%T", published["head"]), preview["tree"])

    def publisher(self, git=MODULE.ConflictGit):
        self.counter += 1
        state = self.root / f"publisher-{self.counter}"
        state.mkdir(mode=0o700)
        test = self
        class Fixture:
            host, repo, session = "github.com", "fixture/project", "fixture-owner"
            owner = {"session": session, "registrationId": "fixture-run", "issue": 42,
                     "worktree": str(test.root), "branch": "head"}
            failure = None
            is_draft = False

            def login(self):
                return "fixture-login"

            def observe(self):
                if self.failure == "closed":
                    raise PUBLISHER.Refusal("closed")
                scope = dict(test.scope, base_repo="github.com/fixture/project", head_repo="github.com/fixture/project")
                if self.failure in ("base","head"):
                    scope[self.failure + "_sha"] = "0" * 40
                return scope, self.is_draft, "fixture-node", self.login()

            def draft(self, node):
                if self.failure == "draft":
                    raise PUBLISHER.Refusal("draft transition denied")
                self.is_draft = True

            def grant(self, identity, login, head=None):
                if self.failure == "revoked":
                    raise PUBLISHER.Refusal("policy revoked")
                return test.config, "fixture-policy"

            def verify(self, scope, login, creator):
                if self.failure in ("wrong owner", "hold", "stop"):
                    raise PUBLISHER.Refusal(self.failure)
                return dict(self.owner)

            def guard(self):
                return nullcontext()

            def admission(self, *_):
                return nullcontext()

            def account(self, record):
                pass
        fixture = Fixture()
        return PUBLISHER.Publisher(fixture, state, fixture, lambda *_: None, fixture.grant, git), fixture


if __name__ == "__main__":
    unittest.main()
