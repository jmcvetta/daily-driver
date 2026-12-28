#!/usr/bin/env python3
"""Install or upgrade the Omp plugin and its matching rmb executable.

Usage:
    setup-omp-daily-driver.py install
    setup-omp-daily-driver.py upgrade

The documented marketplace commands remain the source of plugin files. This
entry point runs them, resolves the installed revision with `omp plugin list
--json`, and builds that revision's locked Rust crate with `cargo install
--locked --path` into a private staging directory. Only after the staged
binary passes a local register/inspect exchange does it replace the managed
executable at `~/.cargo/bin/rmb`.

An absolute DAILY_DRIVER_RMB override is verified and left untouched; setup
never replaces it and never falls back to the managed path when an override is
missing or incompatible. Plugin update, Cargo, build and smoke-test failures
exit non-zero and leave any prior managed executable intact. Obligation state
under `$XDG_STATE_HOME/daily-driver/rmb` is never modified here.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN_ID = "daily-driver@daily-driver"
MARKETPLACE = "daily-driver"
MARKETPLACE_SOURCE = "jmcvetta/daily-driver"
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
    result = subprocess.run(
        [omp, "plugin", "list", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SetupError(f"`omp plugin list --json` exited {result.returncode}")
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


def update_plugin(omp: str, action: str) -> None:
    """Run the documented marketplace install or upgrade sequence."""
    if action == "install":
        entries = plugin_entries(omp)
        if entries:
            run_omp(omp, ["plugin", "marketplace", "update", MARKETPLACE])
            run_omp(omp, ["plugin", "upgrade", PLUGIN_ID])
            return
        added = subprocess.run(
            [omp, "plugin", "marketplace", "add", MARKETPLACE_SOURCE],
            capture_output=True,
            text=True,
            check=False,
        )
        if added.stdout:
            print(added.stdout, end="", file=sys.stdout)
        if added.stderr:
            print(added.stderr, end="", file=sys.stderr)
        if added.returncode != 0:
            combined = f"{added.stdout}\n{added.stderr}"
            if "already exists" not in combined:
                raise SetupError(
                    f"`omp plugin marketplace add {MARKETPLACE_SOURCE}` exited {added.returncode}"
                )
            run_omp(omp, ["plugin", "marketplace", "update", MARKETPLACE])
        run_omp(omp, ["plugin", "install", PLUGIN_ID])
        return
    if action == "upgrade":
        run_omp(omp, ["plugin", "marketplace", "update", MARKETPLACE])
        run_omp(omp, ["plugin", "upgrade", PLUGIN_ID])
        return
    raise SetupError(f"unknown action: {action}")


def source_fingerprint(install_path: Path) -> str:
    """Hash the installed plugin revision's locked Rust build inputs.

    The crate version can remain unchanged across plugin revisions, so install
    freshness compares source bytes rather than Cargo's package version.
    """
    digest = hashlib.sha256()

    def add_bytes(label: str, data: bytes) -> None:
        digest.update(label.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)

    rmb_dir = install_path / "rmb"
    for root, directories, files in os.walk(rmb_dir, followlinks=False):
        directories[:] = sorted(name for name in directories if name not in {"target", ".git"})
        for name in sorted(files):
            path = Path(root) / name
            relative = path.relative_to(install_path).as_posix()
            if path.is_symlink():
                add_bytes(relative, b"symlink:" + os.readlink(path).encode("utf-8"))
            elif path.is_file():
                add_bytes(relative, path.read_bytes())
    for extra in (install_path / "rust-toolchain.toml", install_path / "clippy.toml"):
        if extra.is_file():
            add_bytes(extra.relative_to(install_path).as_posix(), extra.read_bytes())
    cargo_config = install_path / ".cargo"
    if cargo_config.is_dir():
        for path in sorted(cargo_config.rglob("*")):
            if path.is_file() and not path.is_symlink():
                add_bytes(path.relative_to(install_path).as_posix(), path.read_bytes())
    return digest.hexdigest()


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
    if target.is_symlink() or not target.is_file():
        return False
    try:
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(stamp, dict) or stamp.get("version") != 1:
        return False
    if stamp.get("source_sha256") != fingerprint:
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
) -> None:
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
                os.replace(stamp_temp, stamp_path)
            except OSError as error:
                raise SetupError(
                    f"could not write the install stamp: {error}; existing rmb was not replaced"
                ) from None
            stamp_temp = None
            try:
                os.replace(binary_temp, target)
            except OSError as error:
                try:
                    restore_stamp(stamp_path, prior_stamp)
                except OSError as rollback_error:
                    try:
                        stamp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise SetupError(
                        f"could not replace the managed executable: {error}; prior rmb was preserved "
                        f"but the install stamp could not be restored ({rollback_error}); "
                        f"remove {stamp_path} before rerunning"
                    ) from None
                raise SetupError(
                    f"could not replace the managed executable: {error}; prior rmb was preserved"
                ) from None
            binary_temp = None
        finally:
            remove_staged(stamp_temp)
    finally:
        remove_staged(binary_temp)


def build_and_install(
    cargo: str,
    install_path: Path,
    target: Path,
    stamp_path: Path,
    fingerprint: str,
) -> None:
    """Build the installed revision privately and replace only after success."""
    rmb_dir = install_path / "rmb"
    cache_home = os.environ.get("XDG_CACHE_HOME") or str(Path(os.environ["HOME"]) / ".cache")
    target_cache = Path(cache_home) / "daily-driver" / "rmb-target"
    target_cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rmb-build-") as temporary:
        stage = Path(temporary)
        root = stage / "root"
        environment = os.environ.copy()
        environment["CARGO_TARGET_DIR"] = str(target_cache)
        built = subprocess.run(
            [cargo, "install", "--locked", "--path", str(rmb_dir), "--root", str(root)],
            cwd=str(install_path),
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        if built.returncode != 0:
            detail = "\n".join(part for part in (built.stdout, built.stderr) if part).strip()
            message = f"cargo install failed (exit {built.returncode}); existing rmb was not replaced"
            raise SetupError(f"{message}\n{detail}" if detail else message)
        staged = root / "bin/rmb"
        if staged.is_symlink() or not staged.is_file() or not os.access(staged, os.X_OK):
            raise SetupError("cargo install produced no runnable rmb binary; existing rmb was not replaced")
        try:
            verify_rmb(staged)
        except SetupError as error:
            raise SetupError(f"{error}; existing rmb was not replaced") from None
        data = staged.read_bytes()
        binary_digest = hashlib.sha256(data).hexdigest()
        if (target.exists() or target.is_symlink()) and (target.is_symlink() or not target.is_file()):
            raise SetupError(f"managed rmb path is not a regular file: {target}")
        stamp = {
            "version": 1,
            "source_sha256": fingerprint,
            "binary_sha256": binary_digest,
        }
        stamp_data = (json.dumps(stamp, sort_keys=True) + "\n").encode("utf-8")
        commit_managed_install(target, stamp_path, data, stamp_data)


def require_prerequisites() -> tuple[str, str | None, Path | None]:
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
    cargo: str | None = None
    if override is None:
        cargo = shutil.which("cargo")
        if cargo is None:
            errors.append("cargo is not on PATH; install the Rust toolchain pinned in rust-toolchain.toml")
        target = home / MANAGED_EXECUTABLE
        if (target.exists() or target.is_symlink()) and (target.is_symlink() or not target.is_file()):
            errors.append(f"managed rmb path is not a regular file: {target}")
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
    return omp, cargo, override


def run(action: str) -> None:
    """Perform one install or upgrade."""
    omp, cargo, override = require_prerequisites()
    update_plugin(omp, action)
    if override is not None:
        print(f"rmb: using explicit DAILY_DRIVER_RMB={override}; managed executable unchanged")
        return
    entries = plugin_entries(omp)
    install_path = resolve_install_path(entries)
    rmb_dir = install_path / "rmb"
    if not (rmb_dir / "Cargo.toml").is_file() or not (rmb_dir / "Cargo.lock").is_file():
        raise SetupError(
            f"installed plugin revision {install_path} has no locked rmb crate; "
            "this revision is incompatible with the Omp setup entry point"
        )
    fingerprint = source_fingerprint(install_path)
    home = Path(os.environ["HOME"])
    target = home / MANAGED_EXECUTABLE
    stamp_path = home / INSTALL_STAMP
    if current_install_is_matching(target, stamp_path, fingerprint):
        print(f"rmb: {target} is already current for the installed plugin revision")
        return
    assert cargo is not None
    build_and_install(cargo, install_path, target, stamp_path, fingerprint)
    print(f"rmb: installed {target} from {rmb_dir}")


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
