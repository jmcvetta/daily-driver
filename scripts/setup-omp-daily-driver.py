#!/usr/bin/env python3
"""Install or upgrade the Omp plugin and its matching rmb executable.

Usage:
    setup-omp-daily-driver.py install
    setup-omp-daily-driver.py upgrade

The documented marketplace commands remain the source of plugin files. This
entry point runs them, resolves the installed revision with `omp plugin list
--json`, and downloads its exact versioned release executable. Only after the
digest and an isolated register/inspect exchange pass does it publish the
managed executable at `~/.cargo/bin/rmb`.

An absolute DAILY_DRIVER_RMB override is verified and left untouched; setup
never replaces it and never falls back to the managed path when an override is
missing or incompatible. Plugin update, download, digest and smoke-test failures
exit non-zero and leave any prior managed executable intact. Obligation state
under `$XDG_STATE_HOME/daily-driver/rmb` is never modified here.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

PLUGIN_ID = "daily-driver@daily-driver"
MARKETPLACE = "daily-driver"
MARKETPLACE_REPO = "jmcvetta/daily-driver"
MARKETPLACE_SOURCE = f"https://github.com/{MARKETPLACE_REPO}/releases/latest/download/marketplace.json"
LEGACY_MARKETPLACE_SOURCES = frozenset({
    MARKETPLACE_REPO,
    f"https://github.com/{MARKETPLACE_REPO}",
    f"https://github.com/{MARKETPLACE_REPO}.git",
})
MAX_CATALOG = 1024 * 1024
MANAGED_EXECUTABLE = Path(".cargo/bin/rmb")
INSTALL_STAMP = Path(".cargo/.rmb-install.json")
SMOKE_KEY = "pr:smoke.example/team/repo#1:run:11111111-1111-4111-8111-111111111111"
SMOKE_AGENT = {
    "role": "main",
    "lineage": hashlib.sha256(b"daily-driver-rmb-install-smoke").hexdigest(),
}


class SetupError(Exception):
    """One actionable setup failure, reported without a stack trace."""


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of one regular file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_omp(omp: str, arguments: list[str], *, echo: bool = True) -> subprocess.CompletedProcess[str]:
    """Run one Omp CLI command, optionally echoing its captured output."""
    result = subprocess.run(
        [omp, *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    if echo:
        if result.stdout:
            print(result.stdout, end="", file=sys.stdout)
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
    if result.returncode != 0:
        raise SetupError(f"`omp {' '.join(arguments)}` exited {result.returncode}")
    return result


def plugin_entries(omp: str) -> list[dict]:
    """Return the recorded installation entries for the Daily Driver Omp plugin."""
    result = run_omp(omp, ["plugin", "list", "--json"], echo=False)
    try:
        listing = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise SetupError(f"`omp plugin list --json` did not return valid JSON: {error}") from None
    if not isinstance(listing, dict) or not isinstance(listing.get("marketplace"), list):
        raise SetupError("`omp plugin list --json` returned an unexpected shape")
    entries: list[dict] = []
    for item in listing["marketplace"]:
        if not isinstance(item, dict) or item.get("id") != PLUGIN_ID:
            continue
        installed = item.get("entries")
        if isinstance(installed, list):
            entries.extend(entry for entry in installed if isinstance(entry, dict))
    return entries


def resolve_install_path(entries: list[dict]) -> Path:
    """Choose one installed plugin revision path without guessing ambiguities."""
    valid = [
        entry
        for entry in entries
        if isinstance(entry.get("installPath"), str) and Path(entry["installPath"]).is_absolute()
    ]
    if not valid:
        raise SetupError(f"{PLUGIN_ID} is not installed for Omp")

    def distinct(candidates: list[dict]) -> list[Path]:
        paths: list[Path] = []
        for entry in candidates:
            path = Path(entry["installPath"])
            if path not in paths:
                paths.append(path)
        return paths

    paths = distinct(valid)
    if len(paths) > 1:
        paths = distinct([entry for entry in valid if entry.get("scope") == "user"])
    if len(paths) != 1:
        shown = ", ".join(str(path) for path in paths) or "none"
        raise SetupError(f"cannot choose one installed {PLUGIN_ID} path: {shown}")
    return paths[0]


def marketplace_source(omp: str) -> str | None:
    """Read the Daily Driver registration without modifying Omp state."""
    listing = run_omp(omp, ["plugin", "marketplace", "list"], echo=False).stdout
    lines = [line for line in listing.splitlines() if line.strip()]
    if lines and lines[0] == "No marketplaces configured":
        return None
    if not lines or lines[0] != "Configured Marketplaces:":
        raise SetupError("`omp plugin marketplace list` returned an unexpected format")
    sources = []
    for line in lines[1:]:
        row = re.fullmatch(r"[ \t]+([A-Za-z0-9.-]+)[ \t]{2,}(.+)", line.rstrip())
        if not row:
            raise SetupError("`omp plugin marketplace list` returned an unexpected registration")
        if row[1].lower() == MARKETPLACE:
            sources.append(row[2])
    if len(sources) > 1:
        raise SetupError(f"multiple registrations named {MARKETPLACE}")
    return sources[0] if sources else None


class CatalogRedirect(urllib.request.HTTPRedirectHandler):
    """Follow release asset redirects without accepting a downgrade to HTTP."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise SetupError("release catalog redirected to an insecure endpoint")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_release_catalog() -> None:
    """Verify the replacement catalog and its pinned Daily Driver entry."""
    try:
        opener = urllib.request.build_opener(CatalogRedirect())
        with opener.open(MARKETPLACE_SOURCE, timeout=15) as response:
            data = response.read(MAX_CATALOG + 1)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise SetupError("release catalog not available (HTTP 404); retry after the first complete catalog release") from None
        raise SetupError(f"release catalog unavailable (HTTP {error.code})") from None
    except OSError:
        raise SetupError("release catalog download failed (network or TLS error)") from None
    if len(data) > MAX_CATALOG:
        raise SetupError("release catalog exceeds the size limit")
    try:
        catalog = json.loads(data)
        if catalog["name"] != MARKETPLACE or not catalog["owner"]["name"]:
            raise ValueError
        entries = [item for item in catalog["plugins"] if item["name"].lower() == MARKETPLACE]
        plugin, = entries
        source = plugin["source"]
        if (
            plugin["name"] != MARKETPLACE
            or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", plugin["version"])
            or source["source"] != "github"
            or source["repo"] != MARKETPLACE_REPO
            or not re.fullmatch(r"[0-9a-f]{40}", source["sha"])
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise SetupError("release catalog does not describe the expected SHA-pinned Daily Driver plugin") from None


GITHUB_URL_SOURCE = re.compile(
    r"^(?:https://github\.com/|(?:ssh://)?git@github\.com[:/])([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
GITHUB_SHORTHAND_SOURCE = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


def canonical_github_repo(source: str) -> str | None:
    """Return lowercase owner/repo for a GitHub shorthand, HTTPS or SSH source, else None."""
    match = GITHUB_URL_SOURCE.match(source.strip()) or GITHUB_SHORTHAND_SOURCE.match(source.strip())
    if not match:
        return None
    return f"{match[1]}/{match[2]}".lower()


def is_legacy_marketplace_source(source: str) -> bool:
    """Return whether a source names one of the known legacy Daily Driver repositories."""
    canonical = canonical_github_repo(source)
    allowed = {canonical_github_repo(entry) or entry for entry in LEGACY_MARKETPLACE_SOURCES}
    return source in LEGACY_MARKETPLACE_SOURCES or (canonical is not None and canonical in allowed)


def select_marketplace(omp: str) -> bool:
    """Register the release catalog, returning whether it was newly added."""
    previous = marketplace_source(omp)
    if previous == MARKETPLACE_SOURCE:
        return False
    if previous is not None and not is_legacy_marketplace_source(previous):
        raise SetupError(
            f"{MARKETPLACE} uses a custom marketplace source ({previous}); setup left it unchanged.\n"
            f"To keep the custom source, refresh it directly with `omp plugin marketplace update {MARKETPLACE}` "
            f"and `omp plugin upgrade {PLUGIN_ID}` (those commands do not update setup's managed rmb).\n"
            f"To switch to the release catalog, run `omp plugin marketplace remove {MARKETPLACE}`, "
            f"`omp plugin marketplace add {MARKETPLACE_SOURCE}`, then rerun setup."
        )
    validate_release_catalog()
    if marketplace_source(omp) != previous:
        raise SetupError(f"{MARKETPLACE} registration changed during validation; retry setup")
    commands = ["plugin", "marketplace"]
    added = False
    try:
        if previous is not None:
            run_omp(omp, [*commands, "remove", MARKETPLACE])
        run_omp(omp, [*commands, "add", MARKETPLACE_SOURCE])
        added = True
        if marketplace_source(omp) != MARKETPLACE_SOURCE:
            raise SetupError("Omp did not register the Daily Driver release catalog")
    except (SetupError, KeyboardInterrupt):
        if previous is not None or added:
            try:
                current = marketplace_source(omp)
                if added and current == MARKETPLACE_SOURCE:
                    run_omp(omp, [*commands, "remove", MARKETPLACE])
                    current = None
                # Never remove a custom source installed by another Omp process.
                if previous is not None and current is None:
                    run_omp(omp, [*commands, "add", previous])
                    current = marketplace_source(omp)
                if current != previous:
                    raise SetupError("unexpected registration after rollback")
            except SetupError:
                recovery = "retry setup after fixing the Omp CLI error"
                if previous is not None:
                    recovery += f" or, if {MARKETPLACE} is absent, run `omp plugin marketplace add {previous}`"
                raise SetupError(
                    f"could not restore the prior registration; inspect `omp plugin marketplace list` and {recovery}"
                ) from None
        raise
    return True


def update_plugin(omp: str, action: str) -> None:
    """Serialize setup registration changes and install or upgrade the plugin."""
    home = os.open(os.environ["HOME"], os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(home, fcntl.LOCK_EX)
        added = select_marketplace(omp)
        if not added:
            run_omp(omp, ["plugin", "marketplace", "update", MARKETPLACE])
        operation = "install" if action == "install" and not plugin_entries(omp) else "upgrade"
        run_omp(omp, ["plugin", operation, PLUGIN_ID])
    finally:
        os.close(home)


def rmb_envelope(command: dict) -> bytes:
    """Serialize one version 1 rmb obligation request for the smoke exchange."""
    request = {"responsibility": "ci", "command": command}
    return json.dumps(
        {"version": 1, "agent": SMOKE_AGENT, "key": SMOKE_KEY, "request": request},
        separators=(",", ":"),
    ).encode("utf-8")


def invoke_rmb(executable: Path, command: dict, env: dict[str, str]) -> dict:
    """Run one request against an rmb executable and return its parsed reply."""
    try:
        result = subprocess.run(
            [str(executable)],
            input=rmb_envelope(command),
            capture_output=True,
            env=env,
            timeout=15,
            check=False,
        )
    except FileNotFoundError:
        raise SetupError(f"rmb executable not found: {executable}") from None
    except PermissionError:
        raise SetupError(f"rmb executable is not runnable: {executable}") from None
    except subprocess.TimeoutExpired:
        raise SetupError(f"rmb smoke request timed out: {executable}") from None
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise SetupError(f"rmb exited {result.returncode}" + (f": {detail}" if detail else ""))
    try:
        reply = json.loads(result.stdout)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise SetupError("rmb returned invalid JSON") from None
    if not isinstance(reply, dict) or reply.get("version") != 1:
        raise SetupError("rmb returned an incompatible protocol response")
    if reply.get("error"):
        raise SetupError(f"rmb refused the check: {reply['error']}")
    return reply


def verify_rmb(executable: Path) -> None:
    """Prove an executable supports a tracked register/inspect exchange.

    The exchange runs against a private XDG state directory so it cannot see or
    alter the operator's obligations.
    """
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise SetupError(f"rmb executable is missing or not executable: {executable}")
    with tempfile.TemporaryDirectory(prefix="rmb-smoke-") as temporary:
        smoke = Path(temporary)
        env = {
            "HOME": str(smoke / "home"),
            "PATH": os.environ.get("PATH", ""),
            "XDG_STATE_HOME": str(smoke / "state"),
            "XDG_CACHE_HOME": str(smoke / "cache"),
            "LANG": os.environ.get("LANG", "C"),
        }
        (smoke / "home").mkdir()
        registered = invoke_rmb(
            executable,
            {"op": "register", "authority": "observe", "plan": {"next": "wait-ci", "due": 4102444800000}},
            env,
        )
        inspected = invoke_rmb(executable, {"op": "inspect"}, env)
    first = registered.get("inspection")
    second = inspected.get("inspection")
    if not isinstance(first, dict) or not isinstance(second, dict):
        raise SetupError("rmb did not return an obligation inspection")
    if not isinstance(first.get("record"), dict) or first != second:
        raise SetupError("rmb register and inspect disagree")
    if first["record"].get("revision") != 1:
        raise SetupError("rmb returned an unexpected obligation revision")


def current_install_is_matching(target: Path, stamp_path: Path, fingerprint: str) -> bool:
    """Return whether the managed binary and its recorded source are current."""
    if target.is_symlink() or not target.is_file() or not os.access(target, os.X_OK):
        return False
    try:
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(stamp, dict) or stamp.get("version") != 1:
        return False
    if stamp.get("release") != fingerprint:
        return False
    return stamp.get("binary_sha256") == sha256_file(target)


def remove_staged(path: Path | None) -> None:
    """Remove one staged temporary file if it has not been moved into place."""
    if path is None:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def stage_file(directory: Path, name: str, data: bytes, mode: int) -> Path:
    """Write one finished file privately inside its destination directory."""
    descriptor, temporary = tempfile.mkstemp(prefix=f".{name}.", dir=str(directory))
    path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, mode)
        return path
    except BaseException:
        remove_staged(path)
        raise


def restore_stamp(stamp_path: Path, prior_stamp: bytes | None) -> None:
    """Restore the previous stamp, or remove the new one when none existed."""
    if prior_stamp is None:
        stamp_path.unlink(missing_ok=True)
        return
    temporary = stage_file(stamp_path.parent, stamp_path.name, prior_stamp, 0o600)
    try:
        os.replace(temporary, stamp_path)
    except BaseException:
        remove_staged(temporary)
        raise


def commit_managed_install(
    target: Path,
    stamp_path: Path,
    binary_data: bytes,
    stamp_data: bytes,
    replace: bool = True,
) -> bool:
    """Serialize setup publications in the managed stamp directory."""
    try:
        stamp_path.parent.mkdir(parents=True, exist_ok=True)
        directory = os.open(stamp_path.parent, os.O_RDONLY)
    except OSError as error:
        raise SetupError(f"could not access the managed executable directory: {error}") from None
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        return _commit_managed_install_locked(target, stamp_path, binary_data, stamp_data, replace)
    finally:
        os.close(directory)


def _commit_managed_install_locked(
    target: Path,
    stamp_path: Path,
    binary_data: bytes,
    stamp_data: bytes,
    replace: bool,
) -> bool:
    """Replace the executable and its stamp without losing the prior binary.

    The stamp is written before the executable so a stamp-write failure leaves
    the target untouched. If executable replacement then fails, the prior
    stamp is restored (or a new stamp removed) so a later run cannot see a
    false stamp hit against the preserved binary.
    """
    if stamp_path.is_symlink():
        raise SetupError(f"install stamp path must not be a symlink: {stamp_path}")
    binary_temp: Path | None = None
    stamp_temp: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        stamp_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            prior_stamp = stamp_path.read_bytes() if stamp_path.is_file() else None
            binary_temp = stage_file(target.parent, target.name, binary_data, 0o755)
        except OSError as error:
            raise SetupError(
                f"could not stage the managed executable: {error}; existing rmb was not replaced"
            ) from None
        try:
            stamp_temp = stage_file(stamp_path.parent, stamp_path.name, stamp_data, 0o600)
        except OSError as error:
            raise SetupError(
                f"could not write the install stamp: {error}; existing rmb was not replaced"
            ) from None
        try:
            try:
                stamp_identity = stamp_temp.stat()
                os.replace(stamp_temp, stamp_path)
            except OSError as error:
                raise SetupError(
                    f"could not write the install stamp: {error}; existing rmb was not replaced"
                ) from None
            stamp_temp = None
            try:
                if replace:
                    os.replace(binary_temp, target)
                else:
                    os.link(binary_temp, target)
            except OSError as error:
                try:
                    try:
                        current = stamp_path.lstat()
                    except FileNotFoundError:
                        current = None
                    if current is not None and (current.st_dev, current.st_ino) == (stamp_identity.st_dev, stamp_identity.st_ino):
                        restore_stamp(stamp_path, prior_stamp)
                except OSError as rollback_error:
                    try:
                        current = stamp_path.lstat()
                        if (current.st_dev, current.st_ino) == (stamp_identity.st_dev, stamp_identity.st_ino):
                            stamp_path.unlink()
                    except OSError:
                        pass
                    raise SetupError(
                        f"could not replace the managed executable: {error}; prior rmb was preserved "
                        f"but the install stamp could not be restored ({rollback_error}); "
                        f"remove {stamp_path} before rerunning"
                    ) from None
                if not replace and isinstance(error, FileExistsError):
                    if target.is_symlink() or not target.is_file():
                        raise SetupError("concurrent managed rmb is not a regular file") from None
                    try:
                        verify_rmb(target)
                    except SetupError as winner_error:
                        raise SetupError(f"concurrent managed rmb is incompatible: {winner_error}") from None
                    return False
                raise SetupError(
                    f"could not replace the managed executable: {error}; prior rmb was preserved"
                ) from None
            if replace:
                binary_temp = None
        finally:
            remove_staged(stamp_temp)
    finally:
        remove_staged(binary_temp)
    return True


def download_and_install(
    release: dict,
    install_path: Path,
    target: Path,
    stamp_path: Path,
    fingerprint: str,
    replace: bool,
) -> bool:
    """Verify a release before replacing an explicitly upgraded executable."""
    try:
        data, _, _ = release["acquire"](install_path)
    except release["ReleaseError"] as error:
        raise SetupError(f"{error}; existing rmb was not replaced") from None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise SetupError(f"could not create the managed executable directory: {error}") from None
    with tempfile.TemporaryDirectory(prefix=".rmb-release-", dir=target.parent) as temporary:
        staged = Path(temporary) / "rmb"
        staged.write_bytes(data)
        staged.chmod(0o700)
        verify_rmb(staged)
    if (target.exists() or target.is_symlink()) and (target.is_symlink() or not target.is_file()):
        raise SetupError(f"managed rmb path is not a regular file: {target}")
    stamp = {
        "version": 1,
        "release": fingerprint,
        "binary_sha256": hashlib.sha256(data).hexdigest(),
    }
    stamp_data = (json.dumps(stamp, sort_keys=True) + "\n").encode("utf-8")
    return commit_managed_install(target, stamp_path, data, stamp_data, replace=replace)


def require_prerequisites() -> tuple[str, Path | None]:
    """Resolve executables and the managed or overridden executable path."""
    home_value = os.environ.get("HOME")
    if not home_value or not Path(home_value).is_absolute():
        raise SetupError("HOME must name an absolute directory")
    home = Path(home_value)
    errors: list[str] = []
    omp = shutil.which("omp")
    if omp is None:
        errors.append("omp is not on PATH; install Omp first")
    override_value = os.environ.get("DAILY_DRIVER_RMB")
    override: Path | None = None
    if override_value is not None:
        override = Path(override_value)
        if not override.is_absolute():
            errors.append("DAILY_DRIVER_RMB must be an absolute executable path")
        elif not override.is_file() or not os.access(override, os.X_OK):
            errors.append(f"DAILY_DRIVER_RMB points to a missing or non-executable file: {override}")
    if override is None:
        target = home / MANAGED_EXECUTABLE
        if (target.exists() or target.is_symlink()) and (target.is_symlink() or not target.is_file()):
            errors.append(f"managed rmb path is not a regular file: {target}")
        elif target.exists() and not os.access(target, os.X_OK):
            errors.append(f"managed rmb path is not executable: {target}")
    if errors:
        raise SetupError("\n".join(errors))
    assert omp is not None
    if override is not None and override.is_absolute() and override.is_file() and os.access(override, os.X_OK):
        try:
            verify_rmb(override)
        except SetupError as error:
            raise SetupError(
                f"DAILY_DRIVER_RMB {override} is incompatible: {error}. "
                "Fix or unset the override; no fallback to the managed executable was attempted."
            ) from None
    return omp, override


def run(action: str) -> None:
    """Perform one install or upgrade."""
    omp, override = require_prerequisites()
    update_plugin(omp, action)
    if override is not None:
        print(f"rmb: using explicit DAILY_DRIVER_RMB={override}; managed executable unchanged")
        return
    entries = plugin_entries(omp)
    install_path = resolve_install_path(entries)
    try:
        release = runpy.run_path(str(install_path / "scripts/rmb_release.py"))
        version, native_target = release["release_identity"](install_path)
    except (OSError, KeyError) as error:
        raise SetupError("installed plugin has no release acquisition helper") from error
    except release["ReleaseError"] as error:
        raise SetupError(str(error)) from None
    fingerprint = f"{version}:{native_target}"
    home = Path(os.environ["HOME"])
    target = home / MANAGED_EXECUTABLE
    stamp_path = home / INSTALL_STAMP
    if current_install_is_matching(target, stamp_path, fingerprint):
        print(f"rmb: {target} is already current for the installed plugin revision")
        return
    if action == "install" and target.exists():
        verify_rmb(target)
        print(f"rmb: preserving existing managed executable {target}")
        return
    installed = download_and_install(release, install_path, target, stamp_path, fingerprint, replace=action == "upgrade")
    if installed:
        print(f"rmb: installed {target} from release v{version} ({native_target})")
    else:
        print(f"rmb: using validated concurrent executable {target}")


def main(argv: list[str]) -> int:
    """Parse the action and map setup errors to a non-zero status."""
    if len(argv) > 2:
        print("usage: setup-omp-daily-driver.py [install|upgrade]", file=sys.stderr)
        return 2
    action = argv[1] if len(argv) == 2 else "install"
    if action not in {"install", "upgrade"}:
        print("usage: setup-omp-daily-driver.py [install|upgrade]", file=sys.stderr)
        return 2
    try:
        run(action)
    except SetupError as error:
        for line in str(error).splitlines():
            print(f"setup-omp-daily-driver: {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
