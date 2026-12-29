#!/usr/bin/env python3
"""Exercise exact release selection and verification without network access."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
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
                rmb_release.fetch("https://github.com/fixture", 100)
        with patch.object(rmb_release.urllib.request, "build_opener", side_effect=TimeoutError):
            with self.assertRaisesRegex(rmb_release.ReleaseError, "download failed"):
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

    def test_missing_version_and_unsupported_host_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin = Path(directory)
            with self.assertRaises(rmb_release.ReleaseError):
                rmb_release.release_identity(plugin)
            (plugin / '.claude-plugin').mkdir()
            (plugin / '.claude-plugin/plugin.json').write_text('{"version":"1.2.3"}')
            with patch('platform.system', return_value='Windows'):
                with self.assertRaises(rmb_release.ReleaseError):
                    rmb_release.release_identity(plugin)


if __name__ == '__main__':
    unittest.main()
