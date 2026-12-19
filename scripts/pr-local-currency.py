#!/usr/bin/env python3
"""Run one default legacy PR watcher tick with restart-safe update admission.

The pending expected head belongs to the checkout's Git common directory, not
to a process or installed plugin version. A per-PR process lock covers the
GitHub observation, settlement, pre-PUT revalidation, admission record and
server-side update so overlapping watcher launches cannot submit the same
expected head twice. GitHub evidence and ancestry use pr-supervisor.py's
shared currency observer.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess

STATE_DIRECTORY = "daily-driver-pr-currency"
STATE_VERSION = 1
MAX_STATE_BYTES = 4096


class LocalStateError(Exception):
    """The checkout-local pending update state is unsafe or unavailable."""


def _load_supervisor():
    """Load the installed currency helper beside this script."""
    path = Path(__file__).resolve().with_name("pr-supervisor.py")
    spec = importlib.util.spec_from_file_location("pr_supervisor", path)
    if spec is None or spec.loader is None:
        raise ImportError("pr-supervisor.py is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SHADOW = _load_supervisor()


def _git_common_dir(worktree):
    """Resolve the checkout's Git common directory, failing closed."""
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree), "rev-parse", "--git-common-dir"],
            check=True, capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise LocalStateError("the checkout Git common directory is unavailable") from error
    raw = result.stdout.rstrip("\n")
    if not raw or "\n" in raw or "\r" in raw:
        raise LocalStateError("the checkout Git common directory is malformed")
    path = Path(raw)
    if not path.is_absolute():
        path = Path(worktree) / path
    try:
        resolved = path.resolve(strict=True)
    except OSError as error:
        raise LocalStateError("the checkout Git common directory is unavailable") from error
    if not resolved.is_dir():
        raise LocalStateError("the checkout Git common directory is not a directory")
    return resolved


def _open_state_directory(common):
    """Create and open the private local state directory without symlink following."""
    directory = common / STATE_DIRECTORY
    try:
        os.mkdir(directory, 0o700)
    except FileExistsError:
        pass
    except OSError as error:
        raise LocalStateError("the local state directory cannot be created") from error
    try:
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise LocalStateError("the local state directory is unsafe or unavailable") from error
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise LocalStateError("the local state directory must be owner-only")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _acquire_lock(directory_fd, name):
    """Take the nonblocking per-PR process lock; return None when it is busy."""
    try:
        descriptor = os.open(
            name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd
        )
    except OSError as error:
        raise LocalStateError("the local watcher lock is unsafe or unavailable") from error
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise LocalStateError("the local watcher lock must be an owner-only regular file")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return None
        except OSError as error:
            raise LocalStateError("the local watcher lock is unavailable") from error
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _read_pending(directory_fd, name, identity):
    """Read the retained expected head, rejecting malformed or unsafe state."""
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise LocalStateError("the local pending update state is unreadable") from error
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise LocalStateError("the local pending update state must be an owner-only regular file")
        if info.st_size > MAX_STATE_BYTES:
            raise LocalStateError("the local pending update state is too large")
        chunks = []
        total = 0
        while True:
            chunk = os.read(descriptor, 4096)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_STATE_BYTES:
                raise LocalStateError("the local pending update state is too large")
            chunks.append(chunk)
    except OSError as error:
        raise LocalStateError("the local pending update state is unreadable") from error
    finally:
        os.close(descriptor)
    try:
        data = json.loads(b"".join(chunks).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise LocalStateError("the local pending update state is malformed") from error
    if (not isinstance(data, dict) or set(data) != {"version", "identity", "pending_head"}
            or type(data["version"]) is not int or data["version"] != STATE_VERSION
            or data["identity"] != identity
            or not isinstance(data["pending_head"], str)
            or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", data["pending_head"])):
        raise LocalStateError("the local pending update state is malformed")
    return data["pending_head"]


def _write_pending(directory_fd, name, identity, head):
    """Durably record the admitted expected head before its remote request."""
    payload = (json.dumps(
        {"version": STATE_VERSION, "identity": identity, "pending_head": head},
        sort_keys=True, separators=(",", ":"),
    ) + "\n").encode("utf-8")
    temporary = f".{name}.{secrets.token_hex(8)}.tmp"
    try:
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
            dir_fd=directory_fd,
        )
    except OSError as error:
        raise LocalStateError("the local pending update state cannot be written") from error
    try:
        view = memoryview(payload)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise OSError("short write")
            view = view[written:]
        os.fsync(descriptor)
    except OSError as error:
        os.close(descriptor)
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except OSError:
            pass
        raise LocalStateError("the local pending update state cannot be written") from error
    else:
        os.close(descriptor)
    try:
        os.replace(temporary, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    except OSError as error:
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except OSError:
            pass
        raise LocalStateError("the local pending update state cannot be recorded") from error


def _clear_pending(directory_fd, name):
    """Remove settled pending state and persist the removal."""
    try:
        os.unlink(name, dir_fd=directory_fd)
    except FileNotFoundError:
        return
    except OSError as error:
        raise LocalStateError("the local pending update state cannot be cleared") from error
    try:
        os.fsync(directory_fd)
    except OSError as error:
        raise LocalStateError("the local pending update state cannot be cleared") from error


def _submit_update(host, repository, number, head):
    """Request one expected-head update and classify its observed response."""
    command = [
        "gh", "api", "--hostname", host, "--method", "PUT",
        f"repos/{repository}/pulls/{number}/update-branch",
        "-f", f"expected_head_sha={head}",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        return "unknown", f"{type(error).__name__}"
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode == 0:
        return "accepted", output
    if "Cannot update PR branch due to conflicts" in output:
        return "conflict", output
    return "unknown", output


def _tick_locked(directory_fd, names, host, repository, number, identity):
    """Settle retained state and issue at most one expected-head request."""
    pending = _read_pending(directory_fd, names[0], identity)
    source = SHADOW.GitHub(host, repository, number, "")
    try:
        snapshot = source.observe_currency()
    except SHADOW.ObservationError as error:
        return {"result": "unavailable", "diagnostic": str(error)}
    if snapshot["state"] != "OPEN":
        if pending is not None:
            _clear_pending(directory_fd, names[0])
        return {"result": "terminal", "state": snapshot["state"]}
    if pending is not None and (snapshot["head"] != pending or snapshot["currency"] == "current"):
        _clear_pending(directory_fd, names[0])
        pending = None
    if snapshot["currency"] == "conflict":
        return {"result": "conflict", "head": snapshot["head"], "pending": pending is not None}
    if pending is not None:
        return {"result": "pending", "head": pending}
    if snapshot["currency"] == "current":
        return {"result": "current", "head": snapshot["head"]}
    try:
        latest = source.observe_currency()
    except SHADOW.ObservationError as error:
        return {"result": "precheck_failed", "diagnostic": str(error)}
    if latest != snapshot:
        return {"result": "changed", "head": latest.get("head", "")}
    head = snapshot["head"]
    _write_pending(directory_fd, names[0], identity, head)
    outcome, output = _submit_update(host, repository, number, head)
    response = {"result": outcome, "head": head}
    if output:
        response["output"] = output
    return response


def tick(url, worktree):
    """Run one locked watcher tick for an exact PR URL in a Git checkout."""
    try:
        host, repository, number = SHADOW.pull_request_url(url)
    except ValueError as error:
        return {"result": "unavailable", "diagnostic": str(error)}
    identity = SHADOW.identity(host, repository, number)
    common = _git_common_dir(worktree)
    directory_fd = _open_state_directory(common)
    try:
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        names = (f"pending-{digest}.json", f"lock-{digest}")
        lock_fd = _acquire_lock(directory_fd, names[1])
        if lock_fd is None:
            return {"result": "busy"}
        try:
            return _tick_locked(directory_fd, names, host, repository, number, identity)
        finally:
            os.close(lock_fd)
    finally:
        os.close(directory_fd)


def main():
    """Expose one private default watcher tick to pr-keep-current.sh."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--worktree", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = tick(args.url, args.worktree)
    except LocalStateError as error:
        parser.exit(
            4,
            "pr-keep-current: local update state is unavailable or unsafe; "
            f"no update is permitted: {error}\n",
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
