#!/usr/bin/env python3
"""Check the Omp setup entry point and local plugin refresh target in isolation.

No real Omp state, network, build or obligation store is touched. A fake Omp
CLI and controlled release assets exercise fresh install, repeat, upgrade,
release failures, smoke checks, overrides, rollback and Makefile refresh.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / "scripts" / "setup-omp-daily-driver.py"
TARGET = "omp-update-daily-driver"
MAKE = shutil.which("make")

FAKE_OMP = """#!@@PYTHON@@
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["OMP_CALL_LOG"], "a", encoding="utf-8") as stream:
    json.dump(args, stream)
    stream.write("\\n")

fail_on = os.environ.get("OMP_FAIL_ON")
if fail_on is not None and args == json.loads(fail_on):
    print("fixture omp failure", file=sys.stderr)
    raise SystemExit(23)

state = Path(os.environ["OMP_STATE"])
if args == ["plugin", "list", "--json"]:
    if state.exists():
        path = state.read_text(encoding="utf-8").strip()
        payload = {"npm": [], "marketplace": [{"id": "daily-driver@daily-driver", "scope": "user",
                   "entries": [{"scope": "user", "installPath": path, "version": "0.0.0"}]}]}
    else:
        payload = {"npm": [], "marketplace": []}
    print(json.dumps(payload))
    raise SystemExit(0)

if args == ["plugin", "marketplace", "list"]:
    print("Configured Marketplaces:\\n\\n  daily-driver  https://github.com/jmcvetta/daily-driver/releases/latest/download/marketplace.json")
    raise SystemExit(0)
if args in (["plugin", "install", "daily-driver@daily-driver"],
            ["plugin", "upgrade", "daily-driver@daily-driver"]):
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(os.environ["OMP_INSTALL_PATH"], encoding="utf-8")
    raise SystemExit(0)
if args == ["plugin", "marketplace", "update", "daily-driver"]:
    raise SystemExit(0)
print(f"unexpected omp command: {args}", file=sys.stderr)
raise SystemExit(24)
"""

FAKE_RMB = """#!__TEMPLATE_PYTHON__
import json
import sys

MARKER = __MARKER__
MODE = __MODE__
body = json.load(sys.stdin)
if MODE == "exit":
    raise SystemExit(9)
if MODE == "invalid":
    print("not-json")
    raise SystemExit(0)
if MODE == "version2":
    print(json.dumps({"version": 2}))
    raise SystemExit(0)
request = body["request"]
command = request["command"]
inspection = {"agent": body["agent"], "scope": request["responsibility"],
              "record": {"revision": 1, "source": MARKER}}
if MODE == "disagree" and command.get("op") == "inspect":
    inspection = {"agent": body["agent"], "scope": request["responsibility"],
                  "record": {"revision": 2, "source": MARKER}}
if command.get("op") == "register":
    reply = {"version": 1, "inspection": inspection, "refresh": True}
elif command.get("op") == "inspect":
    reply = {"version": 1, "inspection": inspection, "refresh": False}
else:
    reply = {"version": 1, "error": "Invalid obligation request"}
print(json.dumps(reply))
"""


def fail(message: str) -> None:
    """Print one assertion failure and terminate with a nonzero status."""
    print(f"check-omp-cache-clean: {message}", file=sys.stderr)
    raise SystemExit(1)


def executable(path: Path, content: str) -> None:
    """Write one executable fixture script."""
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def make_rmb_text(marker: str = "fixture", mode: str = "good") -> str:
    """Render one fake rmb script for the requested marker and behavior."""
    return (
        FAKE_RMB.replace("__TEMPLATE_PYTHON__", sys.executable)
        .replace("__MARKER__", repr(marker))
        .replace("__MODE__", repr(mode))
    )


def make_bin(base: Path, *, cargo: bool = True) -> Path:
    """Create an isolated executable directory and reject any build attempt."""
    bin_dir = base / "bin"
    bin_dir.mkdir()
    executable(bin_dir / "omp", FAKE_OMP.replace("@@PYTHON@@", sys.executable))
    for tool in ("cargo", "rustc"):
        executable(bin_dir / tool, f"#!{sys.executable}\nraise SystemExit('forbidden build')\n")
    (bin_dir / "python3").symlink_to(sys.executable)
    return bin_dir


def make_plugin(base: Path, name: str, marker: str) -> Path:
    """Create an installed plugin with controlled versioned release assets."""
    plugin = base / name
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / "scripts").mkdir()
    version = "1.0.2" if marker == "source-revision-two" else "1.0.1"
    (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({"version": version}))
    helper = f'''import hashlib, os, runpy
from pathlib import Path
module = runpy.run_path({str(ROOT / "scripts/rmb_release.py")!r})
ReleaseError = module["ReleaseError"]
release_identity = module["release_identity"]
def acquire(plugin):
    binary = {FAKE_RMB!r}.replace("__TEMPLATE_PYTHON__", {sys.executable!r}).replace("__MARKER__", {marker!r}.__repr__()).replace("__MODE__", repr(os.environ.get("FAKE_RMB_BAD", "good"))).encode()
    def download(url, limit):
        with open(os.environ["RELEASE_CALL_LOG"], "a") as stream:
            stream.write(url + "\\n")
        if os.environ.get("FAKE_RELEASE_FAIL"):
            raise ReleaseError("fixture release unavailable")
        if url.endswith(".sha256"):
            name = url.rsplit("/", 1)[-1][:-7]
            digest = "0" * 64 if os.environ.get("FAKE_RELEASE_CORRUPT") else hashlib.sha256(binary).hexdigest()
            return (digest + "  " + name + "\\n").encode()
        return binary
    return module["acquire"](plugin, download)
'''
    (plugin / "scripts/rmb_release.py").write_text(helper)
    return plugin


def read_calls(path: Path) -> list[list[str]]:
    """Read logged Omp argument vectors in execution order."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def read_cargo_calls(path: Path) -> list[dict]:
    """Read logged fake Cargo invocations."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def environment(base: Path, home: Path, bin_dir: Path, plugin: Path, **extra: str) -> dict[str, str]:
    """Build an isolated environment for one setup or Make invocation."""
    values = {
        "HOME": str(home),
        "PATH": str(bin_dir),
        "LANG": "C",
        "LC_ALL": "C",
        "XDG_STATE_HOME": str(base / "user-state"),
        "OMP_CALL_LOG": str(base / "omp-calls.jsonl"),
        "CARGO_CALL_LOG": str(base / "cargo-calls.jsonl"),
        "RELEASE_CALL_LOG": str(base / "release-calls.txt"),
        "OMP_STATE": str(base / "installed-path.txt"),
        "OMP_INSTALL_PATH": str(plugin),
    }
    values.update(extra)
    return values


def run_setup(env: dict[str, str], action: str) -> subprocess.CompletedProcess[str]:
    """Run the shipped setup entry point with one action."""
    return subprocess.run(
        [sys.executable, str(SETUP), action],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_fresh_repeat_and_upgrade(base: Path) -> None:
    """Fresh setup, idempotent repeat, and upgrade preserve obligations."""
    rev1 = make_plugin(base, "rev1", "source-revision-one")
    rev2 = make_plugin(base, "rev2", "source-revision-two")
    home = base / "home"
    home.mkdir()
    env = environment(base, home, make_bin(base), rev1)
    target = home / ".cargo/bin/rmb"
    stamp = home / ".cargo/.rmb-install.json"
    release_log = Path(env["RELEASE_CALL_LOG"])
    result = run_setup(env, "install")
    if result.returncode:
        fail(f"fresh install failed: {result.stderr.strip()}")
    if "source-revision-one" not in target.read_text() or not stamp.is_file():
        fail("fresh install did not publish the matching executable and stamp")
    initial_requests = release_log.read_text().splitlines()
    if len(initial_requests) != 2 or any("/v1.0.1/" not in url for url in initial_requests):
        fail(f"fresh install requested the wrong release: {initial_requests!r}")
    sentinel = Path(env["XDG_STATE_HOME"]) / "daily-driver/rmb/main-fixture.sqlite"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"existing obligations")
    before = target.read_bytes()
    result = run_setup(env, "install")
    if result.returncode or target.read_bytes() != before or release_log.read_text().splitlines() != initial_requests:
        fail("repeat install did not preserve the working executable")
    env["OMP_INSTALL_PATH"] = str(rev2)
    result = run_setup(env, "upgrade")
    if result.returncode:
        fail(f"upgrade failed: {result.stderr.strip()}")
    requests = release_log.read_text().splitlines()
    if len(requests) != 4 or any("/v1.0.2/" not in url for url in requests[2:]):
        fail(f"upgrade requested the wrong release: {requests!r}")
    if "source-revision-two" not in target.read_text() or sentinel.read_bytes() != b"existing obligations":
        fail("upgrade lost the binary or obligation state")


def test_release_failures_preserve_prior_binary(base: Path) -> None:
    """Unavailable, corrupt and incompatible releases leave the old binary."""
    for case, extra in (
        ("unavailable", {"FAKE_RELEASE_FAIL": "1"}),
        ("digest", {"FAKE_RELEASE_CORRUPT": "1"}),
        ("smoke", {"FAKE_RMB_BAD": "version2"}),
    ):
        case_base = base / case
        case_base.mkdir()
        rev = make_plugin(case_base, "rev", "revision")
        home = case_base / "home"
        (home / ".cargo/bin").mkdir(parents=True)
        target = home / ".cargo/bin/rmb"
        executable(target, make_rmb_text("prior"))
        before = target.read_bytes()
        env = environment(case_base, home, make_bin(case_base), rev, **extra)
        result = run_setup(env, "upgrade")
        if result.returncode == 0 or target.read_bytes() != before:
            fail(f"{case} failure did not preserve the prior binary: {result.stderr.strip()}")
        if (home / ".cargo/.rmb-install.json").exists():
            fail(f"{case} failure recorded a successful install")


def load_setup_module():
    """Load the shipped setup entry point for filesystem fault injection."""
    specification = importlib.util.spec_from_file_location("setup_omp_daily_driver", SETUP)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def test_stamp_failure_and_replacement_rollback(base: Path) -> None:
    """Preserve the prior binary and avoid false stamp hits on install errors."""
    stamp_case = base / "stamp-write"
    stamp_case.mkdir()
    rev = make_plugin(stamp_case, "rev", "revision")
    home = stamp_case / "home"
    (home / ".cargo/bin").mkdir(parents=True)
    target = home / ".cargo/bin/rmb"
    executable(target, "#!/bin/sh\nexit 0\n")
    before = target.read_bytes()
    stamp_directory = home / ".cargo/.rmb-install.json"
    stamp_directory.mkdir()
    env = environment(stamp_case, home, make_bin(stamp_case), rev)
    result = run_setup(env, "upgrade")
    if result.returncode == 0:
        fail("stamp write failure reported success")
    if "could not write the install stamp" not in result.stderr or "existing rmb was not replaced" not in result.stderr:
        fail(f"stamp write failure diagnostic incomplete: {result.stderr.strip()}")
    if target.read_bytes() != before:
        fail("stamp write failure replaced the prior binary")
    if not stamp_directory.is_dir():
        fail("stamp write failure modified the unexpected stamp path")
    if list((home / ".cargo").glob(".rmb-install.json.*")) or list((home / ".cargo/bin").glob(".rmb.*")):
        fail("stamp write failure left staged files behind")

    module = load_setup_module()
    for name, prior_stamp, failing_destination, expected_error in (
        ("stamp", b'{"version":1,"source_sha256":"old","binary_sha256":"old"}\n',
         "stamp", "could not write the install stamp"),
        ("binary", b'{"version":1,"source_sha256":"old","binary_sha256":"old"}\n',
         "binary", "could not replace the managed executable"),
        ("fresh", None, "binary", "could not replace the managed executable"),
    ):
        case = base / f"replace-{name}"
        case.mkdir()
        binary = case / "rmb"
        stamp = case / ".rmb-install.json"
        binary.write_bytes(b"prior-binary")
        if prior_stamp is not None:
            stamp.write_bytes(prior_stamp)
        old_stamp = stamp.read_bytes() if prior_stamp is not None else None
        new_stamp = b'{"version":1,"source_sha256":"new","binary_sha256":"new"}\n'
        real_replace = module.os.replace

        def failing_replace(source, destination):
            destination = Path(destination)
            if (failing_destination == "stamp" and destination == stamp) or (
                failing_destination == "binary" and destination == binary
            ):
                raise OSError("fixture replacement failure")
            return real_replace(source, destination)

        module.os.replace = failing_replace
        try:
            module.commit_managed_install(binary, stamp, b"new-binary", new_stamp)
        except module.SetupError as error:
            message = str(error)
        else:
            fail(f"injected {name} replacement failure reported success")
        finally:
            module.os.replace = real_replace
        if expected_error not in message or "prior rmb" not in message and "existing rmb was not replaced" not in message:
            fail(f"injected {name} failure diagnostic incomplete: {message}")
        if binary.read_bytes() != b"prior-binary":
            fail(f"injected {name} failure lost the prior binary")
        if failing_destination == "stamp":
            if stamp.read_bytes() != old_stamp:
                fail("stamp replacement failure changed the prior stamp")
        elif prior_stamp is not None:
            if stamp.read_bytes() != old_stamp:
                fail("failed binary replacement did not restore the prior stamp")
        elif stamp.exists():
            fail("failed binary replacement left a false stamp hit")
        expected_files = {"rmb"} | ({".rmb-install.json"} if prior_stamp is not None else set())
        if {path.name for path in case.iterdir()} != expected_files:
            fail(f"injected {name} failure left staged files behind: {sorted(path.name for path in case.iterdir())}")


def test_concurrent_fresh_install(base: Path) -> None:
    """A competing executable is validated, retained, and never stamped as ours."""
    module = load_setup_module()
    binary = base / "rmb"
    stamp = base / "stamp"
    stamp.write_bytes(b"prior-stamp")
    winner = make_rmb_text("concurrent-winner").encode()
    real_link = module.os.link

    def racing_link(source, destination):
        binary.write_bytes(winner)
        binary.chmod(0o755)
        return real_link(source, destination)

    module.os.link = racing_link
    try:
        installed = module.commit_managed_install(binary, stamp, b"candidate", b"new-stamp", replace=False)
    finally:
        module.os.link = real_link
    if installed or binary.read_bytes() != winner or stamp.read_bytes() != b"prior-stamp":
        fail("fresh setup replaced or mislabeled a concurrent winner")
    if {path.name for path in base.iterdir()} != {"rmb", "stamp"}:
        fail("fresh setup left staging files behind")

    second = base / "second"
    second.mkdir()
    binary = second / "rmb"
    stamp = second / "stamp"
    stamp.write_bytes(b"prior-stamp")

    def racing_stamp_and_binary(source, destination):
        winner_stamp = second / "winner-stamp"
        winner_stamp.write_bytes(b"winner-stamp")
        os.replace(winner_stamp, stamp)
        binary.write_bytes(winner)
        binary.chmod(0o755)
        return real_link(source, destination)

    module.os.link = racing_stamp_and_binary
    try:
        installed = module.commit_managed_install(binary, stamp, b"candidate", b"new-stamp", replace=False)
    finally:
        module.os.link = real_link
    if installed or binary.read_bytes() != winner or stamp.read_bytes() != b"winner-stamp":
        fail("fresh setup changed a concurrent winner's stamp or executable")
    if {path.name for path in second.iterdir()} != {"rmb", "stamp"}:
        fail("concurrent setup left staging files behind")


def test_override_isolation(base: Path) -> None:
    """Verify an override is used untouched and invalid overrides never fall back."""
    case_base = base / "valid"
    case_base.mkdir()
    rev = make_plugin(case_base, "rev", "revision")
    home = case_base / "home"
    (home / ".cargo/bin").mkdir(parents=True)
    target = home / ".cargo/bin/rmb"
    executable(target, "#!/bin/sh\nexit 0\n")
    managed_before = target.read_bytes()
    override = case_base / "custom-rmb"
    executable(override, make_rmb_text("override-revision"))
    override_before = override.read_bytes()
    bin_dir = make_bin(case_base, cargo=False)
    env = environment(case_base, home, bin_dir, rev, DAILY_DRIVER_RMB=str(override))

    result = run_setup(env, "install")
    if result.returncode != 0:
        fail(f"valid override failed: {result.stderr.strip()}")
    if target.read_bytes() != managed_before:
        fail("override install replaced the managed executable")
    if override.read_bytes() != override_before:
        fail("override install rewrote the explicit override")
    if read_cargo_calls(Path(env["CARGO_CALL_LOG"])):
        fail("override install ran Cargo")
    if not read_calls(Path(env["OMP_CALL_LOG"])):
        fail("override install did not install the plugin")

    executable(case_base / "bad-rmb", make_rmb_text("bad", "version2"))
    for name, value, expected, incompatible in (
        ("relative", "relative/rmb", "must be an absolute executable path", False),
        ("missing", str(case_base / "missing-rmb"), "missing or non-executable", False),
        ("incompatible", str(case_base / "bad-rmb"), "incompatible", True),
    ):
        failure_base = base / name
        failure_base.mkdir()
        failure_home = failure_base / "home"
        failure_home.mkdir()
        failure_bin = make_bin(failure_base, cargo=False)
        failure_env = environment(
            failure_base, failure_home, failure_bin, rev, DAILY_DRIVER_RMB=value
        )
        result = run_setup(failure_env, "install")
        if result.returncode == 0:
            fail(f"{name} override reported success")
        if expected not in result.stderr:
            fail(f"{name} override diagnostic missing {expected!r}: {result.stderr.strip()}")
        if incompatible and "no fallback to the managed executable was attempted" not in result.stderr:
            fail(f"{name} override did not explain fallback refusal: {result.stderr.strip()}")
        if (failure_home / ".cargo/bin/rmb").exists():
            fail(f"{name} override fell back to the managed path")
        if read_calls(Path(failure_env["OMP_CALL_LOG"])):
            fail(f"{name} override mutated plugin state before failing")


def test_marketplace_and_plugin_failures(base: Path) -> None:
    """Fail fast on marketplace errors and incompatible plugin revisions."""
    case_base = base / "marketplace"
    case_base.mkdir()
    rev = make_plugin(case_base, "rev", "revision")
    home = case_base / "home"
    (home / ".cargo/bin").mkdir(parents=True)
    target = home / ".cargo/bin/rmb"
    executable(target, "#!/bin/sh\nexit 0\n")
    before = target.read_bytes()
    bin_dir = make_bin(case_base)
    env = environment(case_base, home, bin_dir, rev)

    for failed in (
        ["plugin", "marketplace", "update", "daily-driver"],
        ["plugin", "upgrade", "daily-driver@daily-driver"],
    ):
        omp_log = Path(env["OMP_CALL_LOG"])
        cargo_log = Path(env["CARGO_CALL_LOG"])
        for path in (omp_log, cargo_log):
            if path.exists():
                path.unlink()
        env["OMP_FAIL_ON"] = json.dumps(failed)
        result = run_setup(env, "upgrade")
        if result.returncode == 0:
            fail(f"failure from {failed} reported success")
        calls = read_calls(omp_log)
        expected = [["plugin", "marketplace", "list"], ["plugin", "marketplace", "update", "daily-driver"]]
        if failed[1] == "upgrade":
            expected.append(failed)
        if calls != expected:
            fail(f"failure from {failed} did not fail fast: {calls!r}")
        if read_cargo_calls(cargo_log):
            fail(f"failure from {failed} still ran Cargo")
        if target.read_bytes() != before:
            fail(f"failure from {failed} changed the prior binary")
    env.pop("OMP_FAIL_ON", None)

    broken = case_base / "broken"
    (broken / "rmb").mkdir(parents=True)
    (broken / "rmb/Cargo.toml").write_text('[package]\nname = "rmb"\nversion = "0.1.0"\n')
    env["OMP_INSTALL_PATH"] = str(broken)
    env["OMP_STATE"] = str(case_base / "broken-path.txt")
    Path(env["OMP_STATE"]).write_text(str(broken), encoding="utf-8")
    result = run_setup(env, "upgrade")
    if result.returncode == 0 or "no release acquisition helper" not in result.stderr:
        fail(f"missing release helper was not reported as incompatible: {result.stderr.strip()}")
    if target.read_bytes() != before:
        fail("incompatible plugin revision changed the prior binary")


def test_make_target(base: Path) -> None:
    """Run the Makefile refresh target through the setup entry point."""
    if MAKE is None:
        fail("make is not on PATH")
    rev = make_plugin(base, "rev", "revision")
    home = base / "home"
    home.mkdir()
    bin_dir = make_bin(base)
    env = environment(base, home, bin_dir, rev)

    result = subprocess.run(
        [MAKE, "--no-print-directory", "--silent", TARGET],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        fail(f"target failed against fakes: {result.stderr.strip()}")
    expected = [
        ["plugin", "marketplace", "list"],
        ["plugin", "marketplace", "update", "daily-driver"],
        ["plugin", "upgrade", "daily-driver@daily-driver"],
        ["plugin", "list", "--json"],
    ]
    calls = read_calls(Path(env["OMP_CALL_LOG"]))
    if calls != expected:
        fail(f"target calls {calls!r} != {expected!r}")
    if len(Path(env["RELEASE_CALL_LOG"]).read_text().splitlines()) != 2:
        fail("target did not download the matching release")
    if not (home / ".cargo/bin/rmb").is_file():
        fail("target did not install the managed executable")

    failure_base = base / "failure"
    failure_base.mkdir()
    prior_home = failure_base / "prior-home"
    (prior_home / ".cargo/bin").mkdir(parents=True)
    target = prior_home / ".cargo/bin/rmb"
    executable(target, "#!/bin/sh\nexit 0\n")
    before = target.read_bytes()
    failure_bin = make_bin(failure_base)
    failure_env = environment(failure_base, prior_home, failure_bin, rev)
    failure_env["OMP_FAIL_ON"] = json.dumps(["plugin", "marketplace", "update", "daily-driver"])
    result = subprocess.run(
        [MAKE, "--no-print-directory", "--silent", TARGET],
        cwd=ROOT,
        env=failure_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode == 0:
        fail("target ignored marketplace update failure")
    if read_calls(Path(failure_env["OMP_CALL_LOG"])) != [
        ["plugin", "marketplace", "list"],
        ["plugin", "marketplace", "update", "daily-driver"],
    ]:
        fail("target did not stop after marketplace update failure")
    if target.read_bytes() != before:
        fail("target lost the prior binary on marketplace failure")


def main() -> None:
    """Run every isolated installer and refresh scenario."""
    with tempfile.TemporaryDirectory(prefix="check-omp-cache-clean-") as temporary:
        base = Path(temporary)
        tests = (
            test_fresh_repeat_and_upgrade,
            test_release_failures_preserve_prior_binary,
            test_stamp_failure_and_replacement_rollback,
            test_concurrent_fresh_install,
            test_override_isolation,
            test_marketplace_and_plugin_failures,
            test_make_target,
        )
        for test in tests:
            case = base / test.__name__
            case.mkdir()
            test(case)
    print(
        "check-omp-cache-clean: setup installs, repeats and upgrades matching rmb "
        "releases, preserves prior binaries and overrides, and refreshes in order"
    )


if __name__ == "__main__":
    main()
