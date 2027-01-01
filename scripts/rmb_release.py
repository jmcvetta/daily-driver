#!/usr/bin/env python3
"""Acquire and verify the prebuilt RMB for an installed plugin revision."""

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import subprocess
import sys
import time
import urllib.error
import urllib.request

MAX_BINARY = 128 * 1024 * 1024
MAX_DIGEST = 512
TIMEOUT = 30


class ReleaseError(Exception):
    """A release asset could not be safely acquired."""


def release_identity(plugin: Path) -> tuple[str, str]:
    """Return the exact plugin version and supported native target."""
    try:
        version = json.loads((plugin / '.claude-plugin/plugin.json').read_text())['version']
    except (OSError, ValueError, KeyError, TypeError):
        raise ReleaseError('installed plugin version is unavailable') from None
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?', version):
        raise ReleaseError('installed plugin version is invalid')
    machine = platform.machine().lower()
    arch = {'x86_64': 'x86_64', 'amd64': 'x86_64', 'aarch64': 'aarch64', 'arm64': 'aarch64'}.get(machine)
    if not arch or platform.system() != 'Linux':
        raise ReleaseError('prebuilt Remembrancer requires Linux on x86-64 or ARM64')
    return version, f'{arch}-unknown-linux-musl'


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    """Allow only HTTPS redirects without forwarding authorization headers."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith('https://'):
            raise ReleaseError('release redirected to an insecure endpoint')
        return urllib.request.Request(newurl, headers={'User-Agent': 'daily-driver-rmb'})


def _fetch(url: str, limit: int) -> bytes:
    """Read one HTTPS asset in a subprocess with no ambient credentials."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), SecureRedirect())
        with opener.open(urllib.request.Request(url, headers={'User-Agent': 'daily-driver-rmb'}), timeout=TIMEOUT) as response:
            length = response.headers.get('Content-Length')
            if length is not None and int(length) > limit:
                raise ReleaseError('release asset exceeds the size limit')
            deadline = time.monotonic() + TIMEOUT
            chunks = []
            size = 0
            while True:
                if time.monotonic() >= deadline:
                    raise ReleaseError('release download timed out')
                chunk = response.read1(min(65536, limit + 1 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ReleaseError('release asset exceeds the size limit')
                chunks.append(chunk)
            data = b''.join(chunks)
            if length is not None and len(data) != int(length):
                raise ReleaseError('release asset is oversized or truncated')
            return data
    except ReleaseError:
        raise
    except urllib.error.HTTPError as error:
        raise ReleaseError(f'release asset unavailable (HTTP {error.code})') from None
    except TimeoutError:
        raise ReleaseError('release download timed out') from None
    except (OSError, ValueError, urllib.error.URLError):
        raise ReleaseError('release download failed (network or TLS error)') from None


def fetch(url: str, limit: int) -> bytes:
    """Download one asset with a hard deadline covering redirects and headers."""
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), "--fetch", url, str(limit)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=TIMEOUT, check=False,
            env={"PATH": os.defpath, "LANG": "C"},
        )
    except subprocess.TimeoutExpired:
        raise ReleaseError("release download timed out") from None
    except OSError:
        raise ReleaseError("release download could not start") from None
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        known = {
            "release redirected to an insecure endpoint",
            "release asset exceeds the size limit",
            "release asset is oversized or truncated",
            "release download timed out",
            "release download failed (network or TLS error)",
        }
        if detail in known or re.fullmatch(r"release asset unavailable \(HTTP [1-5][0-9]{2}\)", detail):
            raise ReleaseError(detail)
        raise ReleaseError("release download failed")
    return result.stdout


def acquire(plugin: Path, download=fetch) -> tuple[bytes, str, str]:
    """Fetch the exact release and check its canonical SHA-256 metadata."""
    version, target = release_identity(plugin)
    asset = f'rmb-{target}'
    base = f'https://github.com/jmcvetta/daily-driver/releases/download/v{version}'
    digest = download(f'{base}/{asset}.sha256', MAX_DIGEST)
    match = re.fullmatch(rb'([0-9a-f]{64})  ' + re.escape(asset.encode()) + rb'\n', digest)
    if not match:
        raise ReleaseError('release digest metadata is invalid')
    data = download(f'{base}/{asset}', MAX_BINARY)
    actual = hashlib.sha256(data).hexdigest()
    if actual != match.group(1).decode():
        raise ReleaseError('release executable digest does not match')
    return data, version, target


def ensure_current(plugin: Path, target: Path) -> None:
    """Keep the managed executable stamped for the installed plugin release."""
    version, native_target = release_identity(plugin)
    fingerprint = f'{version}:{native_target}'
    setup = runpy.run_path(str(plugin / 'scripts/setup-omp-daily-driver.py'))
    stamp_path = target.parent.parent / '.rmb-install.json'
    try:
        current = setup['current_install_is_matching'](target, stamp_path, fingerprint)
    except UnicodeError:
        current = False
    if current:
        return
    try:
        setup['download_and_install'](
            {'acquire': acquire, 'ReleaseError': ReleaseError},
            plugin, target, stamp_path, fingerprint, replace=True,
        )
    except setup['SetupError'] as error:
        raise ReleaseError(str(error)) from None


def main() -> int:
    """Refresh the managed executable for the Omp startup adapter."""
    if len(sys.argv) == 4 and sys.argv[1] == "--fetch":
        try:
            sys.stdout.buffer.write(_fetch(sys.argv[2], int(sys.argv[3])))
            return 0
        except ReleaseError as error:
            print(str(error), file=sys.stderr)
            return 1
        except (ValueError, OSError):
            return 1
    if len(sys.argv) != 3:
        return 2
    try:
        ensure_current(Path(sys.argv[1]), Path(sys.argv[2]))
    except ReleaseError as error:
        print(f'{error}; check release availability and reload Omp', file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print('release validation or publication failed; check permissions and reload Omp', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
