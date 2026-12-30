#!/usr/bin/env python3
"""Exercise publication and recovery without contacting GitHub."""
import contextlib
import hashlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

publisher = runpy.run_path(str(Path(__file__).with_name("publish-rmb.py")))
TARGETS = publisher["TARGETS"]
RELEASES = "repos/jmcvetta/daily-driver/releases"
TAG = "v1.2.3"
SHA = "a" * 40
TAG_OBJECT = "b" * 40
PREVIOUS_SHA = "c" * 40
ALIAS_OBJECT = "d" * 40
NEWER_SHA = "e" * 40
RELEASE_ID = 1610


class PublicationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        self.directory = Path("dist")
        self.directory.mkdir()
        for target in TARGETS:
            name = f"rmb-{target}"
            binary = target.encode()
            (self.directory / name).write_bytes(binary)
            (self.directory / f"{name}.sha256").write_text(f"{hashlib.sha256(binary).hexdigest()}  {name}\n")

        self.catalog = {
            "name": "daily-driver",
            "description": "User’s tools",
            "owner": {"name": "Maintainer"},
            "plugins": [
                {"name": "daily-driver", "description": "Workflow", "source": "./", "version": "1.2.3"},
                {"name": "worktrunk", "description": "Worktrunk plugin", "source": {
                    "source": "git-subdir", "url": "https://github.com/max-sixty/worktrunk", "path": "plugins/worktrunk",
                }},
            ],
        }
        for directory in (".claude-plugin", ".omp-plugin"):
            Path(directory).mkdir()
        self.configure_release(TAG, SHA, RELEASE_ID)

        self.events = []
        self.prior_releases = []
        self.reject_upload = {}
        self.hidden_asset = None
        self.release_checks = 0
        self.release_change = {}
        self.latest_override = None
        self.ancestors = {PREVIOUS_SHA}
        self.local_aliases = {}
        self.push_commands = []
        self.before_push = lambda: None

        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(patch.dict(os.environ, {"GH_TOKEN": "fixture-token"}))
            stack.enter_context(patch.dict(publisher["main"].__globals__, {"run": self.command}))
            stack.enter_context(patch.object(publisher["http"].client, "HTTPSConnection", self.connection))
            self.addCleanup(stack.pop_all().close)

    def configure_release(self, tag, sha, release_id):
        self.tag = tag
        self.sha = sha
        self.release_id = release_id
        self.path = f"{RELEASES}/{release_id}"
        # GitHub may return the branch when a tag existed before draft creation.
        self.release = {"id": release_id, "tag_name": tag, "target_commitish": "master", "draft": True, "prerelease": False}
        self.head = self.local_tag = sha
        self.remote = {f"refs/tags/{tag}": TAG_OBJECT, f"refs/tags/{tag}^{{}}": sha}
        self.remote_assets = {}

        version = tag[1:]
        self.catalog["plugins"][0]["version"] = version
        for directory in (".claude-plugin", ".omp-plugin"):
            Path(directory, "plugin.json").write_text(json.dumps({"version": version}))
        Path(".claude-plugin/marketplace.json").write_text(json.dumps(self.catalog))

    def expected(self):
        return publisher["assets"](self.directory, self.tag, self.sha)

    def record_asset(self, name, data, state="uploaded"):
        self.remote_assets[name] = (100 + len(self.remote_assets), state, data)

    def seed_complete_assets(self):
        for name, data in self.expected().items():
            self.record_asset(name, data)

    def invoke(self, *, publish=True, release_id=RELEASE_ID):
        argv = ["publish-rmb", "--tag", self.tag, "--sha", self.sha, "--directory", str(self.directory)]
        if publish:
            argv.append("--publish")
        if release_id is not None:
            argv += ["--release-id", str(release_id)]
        with patch.object(sys, "argv", argv):
            publisher["main"]()

    def command(self, *args):
        if args[:2] == ("git", "rev-parse"):
            if args[2] == "HEAD^{commit}":
                return f"{self.head}\n".encode()
            self.assertEqual(args[2:], (f"refs/tags/{self.tag}^{{commit}}",))
            return f"{self.local_tag}\n".encode()
        if args[:2] == ("git", "ls-remote"):
            self.assertEqual(args[2], "origin")
            self.events.append(("remote-refs", args[3:]))
            return "".join(f"{oid}\t{ref}\n" for ref, oid in self.remote.items() if ref in args[3:]).encode()
        if args[:3] == ("git", "merge-base", "--is-ancestor"):
            self.assertEqual(args[4:], (self.sha,))
            if args[3] not in self.ancestors:
                raise subprocess.CalledProcessError(1, args)
            return b""
        if args[:6] == (
            "git", "-c", "user.name=github-actions[bot]", "-c",
            "user.email=41898282+github-actions[bot]@users.noreply.github.com", "tag",
        ):
            force, annotated, alias, message, text, sha = args[6:]
            self.assertEqual((force, annotated, message, text, sha), ("-f", "-a", "-m", f"Release {alias} ({self.tag})", self.sha))
            self.assertFalse(self.release["draft"])
            self.events.append(("tag", alias))
            self.local_aliases[f"refs/tags/{alias}"] = sha
            return b""
        if args[:8] == (
            "git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
            "push", "--atomic", "--no-follow-tags",
        ):
            self.events.append(("push", args[8:]))
            self.push_commands.append(args[8:])
            self.before_push()
            origin = args.index("origin")
            for lease in args[8:origin]:
                self.assertTrue(lease.startswith("--force-with-lease="))
                ref, oid = lease.removeprefix("--force-with-lease=").split(":")
                if self.remote.get(ref, "") != oid:
                    raise subprocess.CalledProcessError(1, args)
            for refspec in args[origin + 1:]:
                source, target = refspec.split(":")
                self.assertEqual(source, target)
                self.remote[target] = ALIAS_OBJECT
                self.remote[target + "^{}"] = self.local_aliases[source]
            return b""
        self.assertEqual(args[:4], ("gh", "api", "--hostname", "github.com"), args)
        return self.github_api(args[4:])

    def github_api(self, args):
        if args == (self.path,):
            self.release_checks += 1
            self.events.append(("release", self.release_checks))
            return json.dumps(self.release_change.get(self.release_checks, self.release)).encode()
        if args == ("--paginate", "--slurp", self.path + "/assets?per_page=100"):
            records = [
                {"name": name, "id": asset_id, "state": state}
                for name, (asset_id, state, _) in self.remote_assets.items() if name != self.hidden_asset
            ]
            self.events.append(("inventory", None))
            return json.dumps([records[:1], records[1:]]).encode()
        if args[:2] == ("-H", "Accept: application/octet-stream"):
            for name, (asset_id, _, data) in self.remote_assets.items():
                if args[2:] == (f"{RELEASES}/assets/{asset_id}",):
                    self.events.append(("read", name))
                    return data
            self.fail(f"unknown asset request: {args}")
        if args == ("--paginate", "--slurp", f"{RELEASES}?per_page=100"):
            self.events.append(("versions", None))
            return json.dumps([[self.release], self.prior_releases]).encode()
        if args == ("--method", "PATCH", "--field", "draft=false", "--raw-field", "make_latest=true", self.path):
            self.assertTrue(self.release["draft"])
            self.events.append(("promote", None))
            self.release["draft"] = False
            return json.dumps(self.release).encode()
        if args == (f"{RELEASES}/latest",):
            self.assertFalse(self.release["draft"])
            self.events.append(("latest", None))
            return json.dumps({"id": self.latest_override or self.release_id}).encode()
        self.fail(f"unexpected GitHub API request: {args}")

    def connection(self, host, *, timeout):
        self.assertEqual(host, "uploads.github.com")
        self.assertGreater(timeout, 0)
        status = None

        def request(method, url, *, body, headers):
            nonlocal status
            self.assertIsNone(status)
            self.assertTrue(self.release["draft"])
            self.assertEqual(method, "POST")
            endpoint = urlsplit(url)
            self.assertFalse(endpoint.netloc)
            self.assertEqual(endpoint.path, f"/{self.path}/assets")
            name, = parse_qs(endpoint.query)["name"]
            self.assertEqual(headers["Authorization"], "Bearer fixture-token")
            self.assertEqual(headers["Content-Type"], "application/octet-stream")
            self.assertTrue(headers["User-Agent"])
            self.assertNotIn(name, self.remote_assets)
            self.events.append(("upload", name))
            status = self.reject_upload.get(name, 201)
            if status == 201:
                self.record_asset(name, body)

        return SimpleNamespace(
            request=request, getresponse=lambda: SimpleNamespace(status=status), close=lambda: None,
        )

    def writes(self):
        return [event for event in self.events if event[0] in {"upload", "promote", "tag", "push"}]

    def test_dry_run_checks_both_binaries_and_does_not_change_source_catalog(self):
        source = Path(".claude-plugin/marketplace.json").read_bytes()
        self.invoke(publish=False, release_id=None)
        expected = self.expected()
        self.assertEqual(set(expected), {
            "rmb-x86_64-unknown-linux-musl", "rmb-x86_64-unknown-linux-musl.sha256",
            "rmb-aarch64-unknown-linux-musl", "rmb-aarch64-unknown-linux-musl.sha256", "marketplace.json",
        })
        self.assertEqual(expected, self.expected())
        self.assertEqual(Path(".claude-plugin/marketplace.json").read_bytes(), source)
        self.assertEqual(self.events, [])

    def test_publish_requires_positive_release_id(self):
        for release_id in (None, 0, -1, "not-an-id"):
            with self.subTest(release_id=release_id), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    self.invoke(release_id=release_id)
                self.assertEqual(error.exception.code, 2)
        self.assertEqual(self.events, [])

    def test_missing_or_corrupted_builds_block_publication(self):
        for target in TARGETS:
            for suffix in ("", ".sha256"):
                path = self.directory / f"rmb-{target}{suffix}"
                original = path.read_bytes()
                with self.subTest(path=path):
                    path.unlink()
                    with self.assertRaises(FileNotFoundError):
                        self.invoke()
                    path.write_bytes(b"corrupt")
                    with self.assertRaisesRegex(ValueError, "invalid checksum"):
                        self.invoke()
                    path.write_bytes(original)
        self.assertEqual(self.events, [])

    def test_local_identity_requires_exact_tag_full_sha_both_versions_and_both_commits(self):
        identity = publisher["validate_identity"]
        identity(TAG, SHA)
        for tag, sha in (("v1", SHA), ("v01.2.3", SHA), ("v1.2.3-rc.1", SHA), (TAG, SHA[:12]), (TAG, SHA.upper())):
            with self.subTest(tag=tag, sha=sha), self.assertRaises(ValueError):
                identity(tag, sha)
        for directory in (".claude-plugin", ".omp-plugin"):
            with self.subTest(directory=directory):
                manifest = Path(directory, "plugin.json")
                original = manifest.read_bytes()
                manifest.write_text('{"version":"1.2.4"}')
                with self.assertRaisesRegex(ValueError, directory):
                    identity(TAG, SHA)
                manifest.write_bytes(original)
        for ref in ("head", "local_tag"):
            with self.subTest(ref=ref), patch.object(self, ref, PREVIOUS_SHA):
                with self.assertRaisesRegex(ValueError, "commit differ"):
                    identity(TAG, SHA)
        self.assertEqual(self.events, [])

    def test_marketplace_rejects_a_version_not_matching_the_exact_tag(self):
        self.catalog["plugins"][0]["version"] = "1.2.4"
        Path(".claude-plugin/marketplace.json").write_text(json.dumps(self.catalog))
        with self.assertRaisesRegex(ValueError, "marketplace plugin version"):
            self.invoke()
        self.assertEqual(self.events, [])

    def test_first_publication_verifies_every_asset_before_single_promotion(self):
        self.record_asset("unrelated", b"untouched", state="starter")
        self.invoke()
        expected = self.expected()
        self.assertFalse(self.release["draft"])
        self.assertEqual({name: data for name, (_, _, data) in self.remote_assets.items()}, expected | {"unrelated": b"untouched"})
        promote = self.events.index(("promote", None))
        self.assertCountEqual([name for action, name in self.events[:promote] if action == "read"], expected)
        self.assertEqual(self.events[promote - 1], ("versions", None))
        self.assertLess(promote, self.events.index(("latest", None)))
        self.assertEqual(len(self.push_commands), 1)
        self.assertEqual(self.remote["refs/tags/v1^{}"], SHA)
        self.assertEqual(self.remote["refs/tags/v1.2^{}"], SHA)

    def test_failed_upload_leaves_draft_and_retry_uploads_only_missing_assets(self):
        expected = self.expected()
        names = list(expected)
        self.reject_upload[names[2]] = 500
        with self.assertRaisesRegex(ValueError, "HTTP 500"):
            self.invoke()
        self.assertTrue(self.release["draft"])
        self.assertEqual(set(self.remote_assets), set(names[:2]))
        self.assertEqual(self.writes(), [("upload", name) for name in names[:3]])
        self.events.clear()
        self.reject_upload.clear()
        self.invoke()
        self.assertEqual([name for action, name in self.writes() if action == "upload"], names[2:])
        self.assertFalse(self.release["draft"])

    def test_upload_does_not_follow_redirects(self):
        first = next(iter(self.expected()))
        self.reject_upload[first] = 307
        with self.assertRaisesRegex(ValueError, "HTTP 307") as error:
            self.invoke()
        self.assertNotIn("fixture-token", str(error.exception))
        self.assertEqual(self.writes(), [("upload", first)])
        self.assertTrue(self.release["draft"])

    def test_existing_conflicts_and_incomplete_published_inventory_never_write(self):
        name = next(iter(self.expected()))
        for state, data, error in (
            ("starter", b"", "not uploaded"), ("uploaded", b"wrong", "never overwrite"),
        ):
            with self.subTest(state=state):
                self.record_asset(name, data, state=state)
                with self.assertRaisesRegex(ValueError, error):
                    self.invoke()
        self.release["draft"] = False
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.invoke()
        self.assertEqual(self.writes(), [])

    def test_incomplete_or_corrupt_readback_keeps_draft(self):
        self.hidden_asset = "marketplace.json"
        with self.assertRaisesRegex(ValueError, "incomplete.*marketplace.json"):
            self.invoke()
        self.assertTrue(self.release["draft"])
        self.assertEqual([action for action, _ in self.writes()], ["upload"] * 5)
        self.hidden_asset = None
        asset_id, state, _ = self.remote_assets["marketplace.json"]
        self.remote_assets["marketplace.json"] = (asset_id, state, b"corrupt reply")
        self.events.clear()
        with self.assertRaisesRegex(ValueError, "released asset differs: marketplace.json"):
            self.invoke()
        self.assertEqual(self.writes(), [])

    def test_wrong_release_metadata_or_remote_tag_blocks_uploads(self):
        for field, value in (
            ("id", RELEASE_ID + 1), ("tag_name", "v1.2.4"),
            ("prerelease", True), ("draft", None),
        ):
            with self.subTest(field=field), patch.dict(self.release, {field: value}):
                with self.assertRaisesRegex(ValueError, "identity or state mismatch"):
                    self.invoke()
        self.remote[f"refs/tags/{TAG}^{{}}"] = PREVIOUS_SHA
        with self.assertRaisesRegex(ValueError, "exact remote tag"):
            self.invoke()
        self.assertEqual(self.writes(), [])

    def test_release_rechecked_after_upload_and_before_promotion(self):
        self.release_change[3] = self.release | {"tag_name": "v1.2.4"}
        with self.assertRaisesRegex(ValueError, "identity or state mismatch"):
            self.invoke()
        self.assertEqual([action for action, _ in self.writes()], ["upload"] * 5)
        self.assertTrue(self.release["draft"])

    def test_stale_draft_and_published_retry_do_not_move_aliases(self):
        self.seed_complete_assets()
        self.prior_releases = [
            {"tag_name": "v99.0.0", "prerelease": True, "draft": False},
            {"tag_name": "v98.0.0", "prerelease": False, "draft": True},
            {"tag_name": "v1.10.0", "prerelease": False, "draft": False},
        ]
        for draft in (True, False):
            with self.subTest(draft=draft):
                self.release["draft"] = draft
                self.invoke()
                self.assertEqual(self.release["draft"], draft)
                self.assertEqual(self.writes(), [])
        self.assertNotIn(("latest", None), self.events)

    def test_published_retry_checks_latest_before_aliases(self):
        self.latest_override = RELEASE_ID + 1
        self.invoke()
        self.assertFalse(self.release["draft"])
        self.assertEqual([action for action, _ in self.writes()], ["upload"] * 5 + ["promote"])
        self.events.clear()
        self.invoke()
        self.assertCountEqual([name for action, name in self.events if action == "read"], self.expected())
        self.assertEqual(self.writes(), [])

    def test_published_retry_recovers_aliases_after_atomic_lease_failure(self):
        major = "refs/tags/v1"
        minor = "refs/tags/v1.2"
        self.remote.update({major: ALIAS_OBJECT, major + "^{}": PREVIOUS_SHA})
        self.before_push = lambda: self.remote.update({major: TAG_OBJECT})
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke()
        self.assertFalse(self.release["draft"])
        self.assertEqual(self.remote[major + "^{}"], PREVIOUS_SHA)
        self.assertNotIn(minor, self.remote)
        self.assertEqual(self.push_commands[0], (
            f"--force-with-lease={major}:{ALIAS_OBJECT}", f"--force-with-lease={minor}:", "origin",
            f"{major}:{major}", f"{minor}:{minor}",
        ))

        self.before_push = lambda: None
        self.events.clear()
        self.invoke()
        self.assertEqual([action for action, _ in self.writes()], ["tag", "tag", "push"])
        self.assertEqual(self.push_commands[1][0], f"--force-with-lease={major}:{TAG_OBJECT}")
        self.assertEqual(self.remote[major + "^{}"], SHA)
        self.assertEqual(self.remote[minor + "^{}"], SHA)

        self.events.clear()
        self.invoke()
        self.assertEqual(self.writes(), [])

    def test_non_ancestor_alias_rejected_before_moving_either_alias(self):
        self.seed_complete_assets()
        self.release["draft"] = False
        self.remote["refs/tags/v1.2"] = NEWER_SHA
        with self.assertRaisesRegex(ValueError, "refusing to rewind alias: v1.2"):
            self.invoke()
        self.assertEqual(self.writes(), [])
        self.assertNotIn("refs/tags/v1", self.remote)

    def test_two_releases_keep_their_own_marketplace_pin_and_metadata(self):
        self.invoke()
        first_catalog = self.remote_assets["marketplace.json"][2]
        expected = json.loads(json.dumps(self.catalog))
        expected["plugins"][0]["source"] = {"source": "github", "repo": "jmcvetta/daily-driver", "sha": SHA}
        self.assertEqual(json.loads(first_catalog), expected)

        first_release = self.release
        first_assets = self.remote_assets
        first_refs = self.remote
        self.configure_release("v1.2.4", NEWER_SHA, RELEASE_ID + 1)
        self.prior_releases = [first_release, {
            "tag_name": "v9.0.0", "prerelease": True, "draft": False,
        }]
        self.remote.update({key: value for key, value in first_refs.items() if not key.startswith(f"refs/tags/{TAG}")})
        self.ancestors.add(SHA)
        self.invoke(release_id=RELEASE_ID + 1)

        self.assertEqual(first_assets["marketplace.json"][2], first_catalog)
        expected["plugins"][0]["source"]["sha"] = NEWER_SHA
        expected["plugins"][0]["version"] = "1.2.4"
        self.assertEqual(json.loads(self.remote_assets["marketplace.json"][2]), expected)
        self.assertEqual(self.remote["refs/tags/v1^{}"], NEWER_SHA)
        self.assertEqual(self.remote["refs/tags/v1.2^{}"], NEWER_SHA)


if __name__ == "__main__":
    unittest.main()
