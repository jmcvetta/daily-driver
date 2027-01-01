#!/usr/bin/env python3
"""Exercise exact release selection and verification without network access."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import rmb_release


class ReleaseTests(unittest.TestCase):
    setup_script = Path(__file__).resolve().parent / "setup-omp-daily-driver.py"

    def make_plugin(self, root: Path, version: str = "1.2.3") -> Path:
        plugin = root / "plugin"
        (plugin / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({"version": version}))
        (plugin / "scripts").mkdir(parents=True, exist_ok=True)
        (plugin / "scripts/setup-omp-daily-driver.py").symlink_to(self.setup_script)
        return plugin

    @staticmethod
    def managed_paths(plugin: Path) -> tuple[Path, Path]:
        target = plugin / "home/.cargo/bin/rmb"
        return target, plugin / "home/.cargo/.rmb-install.json"

    @staticmethod
    def fake_executable(marker: str) -> bytes:
        return (
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "json.load(sys.stdin)\n"
            "print(json.dumps({'version': 1, 'inspection': {'record': {'revision': 1}}}))\n"
            f"# {marker}\n"
        ).encode()

    @staticmethod
    def expected_stamp(binary: bytes, version: str = "1.2.3") -> dict:
        return {
            "version": 1,
            "release": f"{version}:x86_64-unknown-linux-musl",
            "binary_sha256": hashlib.sha256(binary).hexdigest(),
        }

    def install_initial(self, plugin: Path, target: Path, binary: bytes, version: str = "1.2.3") -> None:
        with patch("platform.system", return_value="Linux"), \
             patch("platform.machine", return_value="x86_64"), \
             patch.object(
                 rmb_release,
                 "acquire",
                 return_value=(binary, version, "x86_64-unknown-linux-musl"),
             ):
            rmb_release.ensure_current(plugin, target)

    def test_exact_release_and_digest_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin = Path(directory)
            (plugin / '.claude-plugin').mkdir()
            (plugin / '.claude-plugin/plugin.json').write_text(json.dumps({'version': '1.2.3'}))
            binary = b'controlled executable'
            asset = 'rmb-x86_64-unknown-linux-musl'
            base = 'https://github.com/jmcvetta/daily-driver/releases/download/v1.2.3/' + asset
            urls = []

            def download(url, limit):
                urls.append(url)
                if url.endswith('.sha256'):
                    return f'{hashlib.sha256(binary).hexdigest()}  {asset}\n'.encode()
                return binary

            with patch('platform.system', return_value='Linux'), patch('platform.machine', return_value='amd64'):
                result = rmb_release.acquire(plugin, download)
                self.assertEqual(result, (binary, '1.2.3', 'x86_64-unknown-linux-musl'))
                self.assertEqual(urls, [base + '.sha256', base])
                with self.assertRaises(rmb_release.ReleaseError):
                    rmb_release.acquire(plugin, lambda url, limit: b'not a canonical digest')
                with self.assertRaises(rmb_release.ReleaseError):
                    rmb_release.acquire(plugin, lambda url, limit: download(url, limit) if url.endswith('.sha256') else b'corrupt')

    def test_truncated_or_offline_download_fails_closed(self):
        class Response(io.BytesIO):
            headers = {"Content-Length": "8"}
            def __enter__(self):
                return self
            def __exit__(self, *_):
                self.close()

        class Opener:
            def open(self, *_args, **_kwargs):
                return Response(b"short")

        with patch.object(rmb_release.urllib.request, "build_opener", return_value=Opener()):
            with self.assertRaisesRegex(rmb_release.ReleaseError, "truncated"):
                rmb_release._fetch("https://github.com/fixture", 100)
        with patch.object(rmb_release.subprocess, "run", side_effect=subprocess.TimeoutExpired("fixture", 1)):
            with self.assertRaisesRegex(rmb_release.ReleaseError, "timed out"):
                rmb_release.fetch("https://github.com/fixture", 100)

    def test_child_failure_reason_is_preserved_without_untrusted_stderr(self):
        for message in ("release redirected to an insecure endpoint",
                        "release asset is oversized or truncated",
                        "release asset unavailable (HTTP 404)"):
            result = subprocess.CompletedProcess([], 1, b"", (message + "\n").encode())
            with self.subTest(message=message), patch.object(rmb_release.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(rmb_release.ReleaseError, re.escape(message)):
                    rmb_release.fetch("https://github.com/fixture", 100)
        result = subprocess.CompletedProcess([], 1, b"", b"untrusted diagnostic")
        with patch.object(rmb_release.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(rmb_release.ReleaseError, "^release download failed$"):
                rmb_release.fetch("https://github.com/fixture", 100)

    def test_header_wait_is_bounded_by_child_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = Path(directory) / "blocked-python"
            worker.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(5)\n")
            worker.chmod(0o700)
            with patch.object(rmb_release.sys, "executable", str(worker)), patch.object(rmb_release, "TIMEOUT", 0.2):
                with self.assertRaisesRegex(rmb_release.ReleaseError, "timed out"):
                    rmb_release.fetch("https://github.com/fixture", 100)

    def test_absent_install_writes_matching_stamp_and_second_check_is_local(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = self.make_plugin(root)
            target, stamp = self.managed_paths(plugin)
            binary = self.fake_executable("fresh")
            with patch("platform.system", return_value="Linux"), \
                 patch("platform.machine", return_value="x86_64"), \
                 patch.object(
                     rmb_release,
                     "acquire",
                     return_value=(binary, "1.2.3", "x86_64-unknown-linux-musl"),
                 ) as acquire:
                rmb_release.ensure_current(plugin, target)
                acquire.assert_called_once()
                self.assertEqual(target.read_bytes(), binary)
                self.assertEqual(json.loads(stamp.read_text()), self.expected_stamp(binary))
                before = target.stat()
                rmb_release.ensure_current(plugin, target)
                after = target.stat()
                acquire.assert_called_once()
                self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
                self.assertEqual([path.name for path in target.parent.iterdir()], ["rmb"])

    def test_stale_or_tampered_managed_install_is_replaced(self):
        conditions = ("missing-stamp", "corrupt-stamp", "invalid-utf8-stamp", "stale-release", "changed-version", "tampered-binary")
        for condition in conditions:
            with self.subTest(condition=condition), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                plugin = self.make_plugin(root)
                target, stamp = self.managed_paths(plugin)
                old = self.fake_executable("old")
                new = self.fake_executable("new")
                self.install_initial(plugin, target, old)
                version = "1.2.3"
                if condition == "missing-stamp":
                    stamp.unlink()
                elif condition == "corrupt-stamp":
                    stamp.write_text("{")
                elif condition == "invalid-utf8-stamp":
                    stamp.write_bytes(b"\xff\xfe")
                elif condition == "stale-release":
                    data = json.loads(stamp.read_text())
                    data["release"] = "1.0.0:x86_64-unknown-linux-musl"
                    stamp.write_text(json.dumps(data) + "\n")
                elif condition == "changed-version":
                    version = "1.2.4"
                    (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({"version": version}))
                else:
                    target.write_bytes(self.fake_executable("tampered"))
                with patch("platform.system", return_value="Linux"), \
                     patch("platform.machine", return_value="x86_64"), \
                     patch.object(
                         rmb_release,
                         "acquire",
                         return_value=(new, version, "x86_64-unknown-linux-musl"),
                     ) as acquire:
                    rmb_release.ensure_current(plugin, target)
                    acquire.assert_called_once()
                self.assertEqual(target.read_bytes(), new)
                self.assertEqual(json.loads(stamp.read_text()), self.expected_stamp(new, version))

    def test_refresh_failures_preserve_prior_install(self):
        real_replace = os.replace
        for condition in ("acquire-failure", "digest-mismatch", "smoke-failure", "commit-failure"):
            with self.subTest(condition=condition), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                plugin = self.make_plugin(root)
                target, stamp = self.managed_paths(plugin)
                old = self.fake_executable("old")
                self.install_initial(plugin, target, old)
                old_stamp = stamp.read_bytes()
                old_inode = target.stat().st_ino
                (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({"version": "1.2.4"}))
                new = self.fake_executable("new")
                with patch("platform.system", return_value="Linux"), \
                     patch("platform.machine", return_value="x86_64"):
                    if condition == "acquire-failure":
                        with patch.object(
                            rmb_release,
                            "acquire",
                            side_effect=rmb_release.ReleaseError("release asset unavailable (HTTP 404)"),
                        ):
                            with self.assertRaises(rmb_release.ReleaseError):
                                rmb_release.ensure_current(plugin, target)
                    elif condition == "digest-mismatch":
                        with patch.object(
                            rmb_release,
                            "acquire",
                            side_effect=rmb_release.ReleaseError("release executable digest does not match"),
                        ):
                            with self.assertRaises(rmb_release.ReleaseError):
                                rmb_release.ensure_current(plugin, target)
                    elif condition == "smoke-failure":
                        with patch.object(
                            rmb_release,
                            "acquire",
                            return_value=(b"#!/bin/sh\nexit 1\n", "1.2.3", "x86_64-unknown-linux-musl"),
                        ):
                            with self.assertRaises(rmb_release.ReleaseError):
                                rmb_release.ensure_current(plugin, target)
                    else:
                        def replace(source, destination):
                            if Path(destination) == target:
                                raise OSError("simulated replacement failure")
                            return real_replace(source, destination)

                        with patch.object(
                            rmb_release,
                            "acquire",
                            return_value=(new, "1.2.3", "x86_64-unknown-linux-musl"),
                        ), patch.object(rmb_release.os, "replace", side_effect=replace):
                            with self.assertRaises(rmb_release.ReleaseError):
                                rmb_release.ensure_current(plugin, target)
                self.assertEqual(target.read_bytes(), old)
                self.assertEqual(target.stat().st_ino, old_inode)
                self.assertEqual(stamp.read_bytes(), old_stamp)
                self.assertEqual([path.name for path in target.parent.iterdir()], ["rmb"])
                self.assertEqual(
                    sorted(path.name for path in stamp.parent.iterdir()),
                    [".rmb-install.json", "bin"],
                )

    def test_failed_initial_commit_leaves_no_target_or_stamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = self.make_plugin(root)
            target, stamp = self.managed_paths(plugin)
            new = self.fake_executable("new")
            real_replace = os.replace

            def replace(source, destination):
                if Path(destination) == target:
                    raise OSError("simulated replacement failure")
                return real_replace(source, destination)

            with patch("platform.system", return_value="Linux"), \
                 patch("platform.machine", return_value="x86_64"), \
                 patch.object(
                     rmb_release,
                     "acquire",
                     return_value=(new, "1.2.3", "x86_64-unknown-linux-musl"),
                 ), patch.object(rmb_release.os, "replace", side_effect=replace):
                with self.assertRaises(rmb_release.ReleaseError):
                    rmb_release.ensure_current(plugin, target)
            self.assertFalse(target.exists())
            self.assertFalse(stamp.exists())
            self.assertEqual([path.name for path in target.parent.iterdir()], [])
            self.assertEqual([path.name for path in stamp.parent.iterdir()], ["bin"])

    def test_concurrent_refresh_settles_with_valid_stamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = self.make_plugin(root)
            target, stamp = self.managed_paths(plugin)
            binary = self.fake_executable("concurrent")
            barrier = threading.Barrier(2)

            def acquire(*_args, **_kwargs):
                barrier.wait(timeout=5)
                return binary, "1.2.3", "x86_64-unknown-linux-musl"

            errors = []

            def install():
                try:
                    rmb_release.ensure_current(plugin, target)
                except Exception as error:
                    errors.append(error)

            with patch("platform.system", return_value="Linux"), \
                 patch("platform.machine", return_value="x86_64"), \
                 patch.object(rmb_release, "acquire", side_effect=acquire):
                workers = [threading.Thread(target=install) for _ in range(2)]
                for worker in workers:
                    worker.start()
                for worker in workers:
                    worker.join(10)
            self.assertEqual(errors, [])
            self.assertTrue(all(not worker.is_alive() for worker in workers))
            self.assertEqual(target.read_bytes(), binary)
            self.assertEqual(json.loads(stamp.read_text()), self.expected_stamp(binary))
            self.assertEqual([path.name for path in target.parent.iterdir()], ["rmb"])
            self.assertEqual(
                sorted(path.name for path in stamp.parent.iterdir()),
                [".rmb-install.json", "bin"],
            )

    def test_wrong_target_metadata_is_rejected_before_binary_download(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin = Path(directory)
            (plugin / '.claude-plugin').mkdir()
            (plugin / '.claude-plugin/plugin.json').write_text('{"version":"1.2.3"}')
            urls = []

            def download(url, _limit):
                urls.append(url)
                return b"0" * 64 + b"  rmb-aarch64-unknown-linux-musl\n"

            with patch("platform.system", return_value="Linux"), patch("platform.machine", return_value="x86_64"):
                with self.assertRaises(rmb_release.ReleaseError):
                    rmb_release.acquire(plugin, download)
            self.assertEqual(len(urls), 1)
            self.assertTrue(urls[0].endswith("/v1.2.3/rmb-x86_64-unknown-linux-musl.sha256"))

    def test_missing_version_and_unsupported_host_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin = Path(directory)
            with self.assertRaises(rmb_release.ReleaseError):
                rmb_release.release_identity(plugin)
            (plugin / '.claude-plugin').mkdir()
            (plugin / '.claude-plugin/plugin.json').write_text('{"version":"1.2.3"}')
            for system, arch in (('Darwin', 'x86_64'), ('Darwin', 'arm64'), ('Windows', 'x86_64'), ('Linux', 'riscv64')):
                with self.subTest(system=system, arch=arch), \
                     patch('platform.system', return_value=system), patch('platform.machine', return_value=arch):
                    with self.assertRaisesRegex(rmb_release.ReleaseError, 'requires Linux'):
                        rmb_release.acquire(plugin, lambda *_: self.fail('download attempted on unsupported host'))
            with patch('platform.system', return_value='Linux'), patch('platform.machine', return_value='arm64'):
                self.assertEqual(rmb_release.release_identity(plugin), ('1.2.3', 'aarch64-unknown-linux-musl'))


if __name__ == '__main__':
    unittest.main()
