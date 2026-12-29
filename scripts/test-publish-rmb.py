#!/usr/bin/env python3
"""Exercise immutable release publication against a disposable GitHub fixture."""
import hashlib
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

publisher = runpy.run_path(str(Path(__file__).with_name("publish-rmb.py")))
assets = publisher["assets"]
inventory = publisher["inventory"]
verify_existing = publisher["verify_existing"]
TARGETS = publisher["TARGETS"]


class PublicationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        for target in TARGETS:
            path = self.directory / ("rmb-" + target)
            data = target.encode()
            path.write_bytes(data)
            path.with_name(path.name + ".sha256").write_text(
                f"{hashlib.sha256(data).hexdigest()}  {path.name}\n"
            )

    def test_complete_checksum_contract(self):
        result = assets(self.directory)
        self.assertEqual(set(result), {
            "rmb-x86_64-unknown-linux-musl",
            "rmb-x86_64-unknown-linux-musl.sha256",
            "rmb-aarch64-unknown-linux-musl",
            "rmb-aarch64-unknown-linux-musl.sha256",
        })

    def test_missing_or_corrupted_files_fail(self):
        path = self.directory / ("rmb-" + TARGETS[0])
        path.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            assets(self.directory)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            assets(self.directory)

    def test_existing_assets_must_match_and_be_uploaded(self):
        expected = assets(self.directory)
        name = next(iter(expected))
        found = {name: {"id": 1, "state": "uploaded"}}
        namespace = verify_existing.__globals__
        with patch.dict(namespace, {"run": lambda *args: expected[name]}):
            verify_existing(found, expected)
        with patch.dict(namespace, {"run": lambda *args: b"different"}):
            with self.assertRaises(ValueError):
                verify_existing(found, expected)
        found[name]["state"] = "new"
        with self.assertRaises(ValueError):
            verify_existing(found, expected)

    def test_partial_retry_and_conflict_never_overwrite(self):
        expected = assets(self.directory)
        remote = {}
        writes = []
        names = list(expected)
        remote[names[0]] = expected[names[0]]

        def fake_inventory(tag):
            return {name: {"id": name, "state": "uploaded"} for name in remote}

        def fake_run(*args):
            if args[:2] == ("gh", "release"):
                name = Path(args[4]).name
                self.assertNotIn(name, remote)
                writes.append(name)
                remote[name] = (self.directory / name).read_bytes()
                return b""
            return remote[args[-1].rsplit("/", 1)[-1]]

        main = publisher["main"]
        namespace = main.__globals__
        argv = ["publish-rmb", "--tag", "v1.2.3", "--sha", "abc", "--directory", str(self.directory), "--publish"]
        replacements = {"validate_identity": lambda *args: None, "inventory": fake_inventory, "run": fake_run}
        with patch.dict(namespace, replacements), patch.object(sys, "argv", argv):
            main()
            self.assertCountEqual(writes, names[1:])
            main()
            self.assertCountEqual(writes, names[1:])
            remote[names[0]] = b"different"
            with self.assertRaises(ValueError):
                main()
            self.assertCountEqual(writes, names[1:])

    def test_identity_requires_exact_tag_version_and_commit(self):
        identity = publisher["validate_identity"]
        def git(*args):
            return b"abc\n"
        with patch.object(Path, "read_text", return_value='{"version":"1.2.3"}'), patch.dict(identity.__globals__, {"run": git}):
            identity("v1.2.3", "abc")
            for tag, sha in (("v1", "abc"), ("v1.2.4", "abc"), ("v1.2.3", "def")):
                with self.assertRaises(ValueError):
                    identity(tag, sha)

    def test_incomplete_remote_inventory_is_failure(self):
        main = publisher["main"]
        namespace = main.__globals__
        expected = assets(self.directory)
        calls = []
        def fake_inventory(tag):
            calls.append(tag)
            return {}
        argv = ["publish-rmb", "--tag", "v1.2.3", "--sha", "abc", "--directory", str(self.directory), "--publish"]
        with patch.dict(namespace, {"validate_identity": lambda *args: None, "inventory": fake_inventory, "run": lambda *args: b""}), patch.object(sys, "argv", argv):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                main()
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(expected), 4)

    def test_dry_run_and_wrong_identity_do_not_write(self):
        main = publisher["main"]
        namespace = main.__globals__
        argv = ["publish-rmb", "--tag", "v1.2.3", "--sha", "abc", "--directory", str(self.directory)]
        def reject(*args):
            raise ValueError("wrong tag")
        def forbidden(*args):
            self.fail("release access on dry run")
        with patch.dict(namespace, {"validate_identity": lambda *args: None, "inventory": forbidden}), patch.object(sys, "argv", argv):
            main()
        with patch.dict(namespace, {"validate_identity": reject, "inventory": forbidden}), patch.object(sys, "argv", argv + ["--publish"]):
            with self.assertRaises(ValueError):
                main()

    def test_release_metadata_and_paginated_inventory(self):
        def fixture(*args):
            if "--paginate" in args:
                return json.dumps([[{"name": "one", "id": 1}], [{"name": "two", "id": 2}]]).encode()
            return json.dumps({"id": 4, "tag_name": "v1.2.3", "draft": False, "prerelease": False}).encode()
        with patch.dict(inventory.__globals__, {"run": fixture}):
            self.assertEqual(set(inventory("v1.2.3")), {"one", "two"})
            with self.assertRaises(ValueError):
                inventory("v1.2.4")


if __name__ == "__main__":
    unittest.main()
