#!/usr/bin/env python3
"""Exercise exact release selection and verification without network access."""
import hashlib
import io
import json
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

    def test_failed_integrity_never_stages_or_executes(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin = Path(directory)
            (plugin / ".claude-plugin").mkdir()
            (plugin / ".claude-plugin/plugin.json").write_text('{"version":"1.2.3"}')
            target = plugin / "home/.cargo/bin/rmb"
            with patch.object(rmb_release, "acquire", side_effect=rmb_release.ReleaseError("bad digest")):
                with self.assertRaises(rmb_release.ReleaseError):
                    rmb_release.install_missing(plugin, target)
            self.assertFalse(target.exists())
            self.assertFalse(target.parent.exists())

    def test_competing_publication_preserves_and_validates_winner(self):
        class SetupError(Exception):
            pass

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "home/.cargo/bin/rmb"
            staged = threading.Event()
            proceed = threading.Event()
            checks = []
            errors = []

            def verify(path):
                checks.append(path.read_bytes())
                if path != target:
                    staged.set()
                    if not proceed.wait(5):
                        raise AssertionError("publication barrier expired")

            def install():
                try:
                    rmb_release.install_missing(root, target)
                except Exception as error:
                    errors.append(error)

            with patch.object(rmb_release, "acquire", return_value=(b"candidate", "1.2.3", "target")), \
                 patch.object(rmb_release.runpy, "run_path", return_value={"verify_rmb": verify, "SetupError": SetupError}):
                worker = threading.Thread(target=install)
                worker.start()
                try:
                    self.assertTrue(staged.wait(5))
                    target.write_bytes(b"winner")
                    target.chmod(0o700)
                finally:
                    proceed.set()
                    worker.join(5)
                self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(checks, [b"candidate", b"winner"])
            self.assertEqual(target.read_bytes(), b"winner")
            self.assertEqual([path.name for path in target.parent.iterdir()], ["rmb"])

    def test_incompatible_competing_winner_is_rejected(self):
        class SetupError(Exception):
            pass

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "home/.cargo/bin/rmb"

            def verify(path):
                if path != target:
                    target.write_bytes(b"invalid")
                    target.chmod(0o700)
                else:
                    raise SetupError("incompatible")

            with patch.object(rmb_release, "acquire", return_value=(b"candidate", "1.2.3", "target")), \
                 patch.object(rmb_release.runpy, "run_path", return_value={"verify_rmb": verify, "SetupError": SetupError}):
                with self.assertRaisesRegex(rmb_release.ReleaseError, "concurrent.*incompatible"):
                    rmb_release.install_missing(root, target)
            self.assertEqual(target.read_bytes(), b"invalid")
            self.assertEqual([path.name for path in target.parent.iterdir()], ["rmb"])

    def test_wrong_target_metadata_is_rejected_before_binary_download(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin = Path(directory)
            (plugin / ".claude-plugin").mkdir()
            (plugin / ".claude-plugin/plugin.json").write_text('{"version":"1.2.3"}')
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
