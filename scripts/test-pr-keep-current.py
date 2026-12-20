#!/usr/bin/env python3
"""Exercise the real keep-current loop against a stateful offline `gh` client."""

from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "pr-keep-current.sh"
SPEC = importlib.util.spec_from_file_location("pr_active_supervisor", ROOT / "scripts" / "pr-active-supervisor.py")
ACTIVE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ACTIVE)
IDENTITY = "github.com/example/project/25"
OBSERVATION_TIMEOUT = 15
FIXTURE_SLEEP = '''#!/bin/sh
printf 'tick\\n' >> "$FAKE_GH_LOG"
exec "$FIXTURE_REAL_SLEEP" "$@"
'''
FAKE_GH = '''#!/usr/bin/env python3
import json
import os
import sys
import time

state_path = os.environ["FAKE_GH_STATE"]
log_path = os.environ["FAKE_GH_LOG"]
args = sys.argv[1:]
def load():
    with open(state_path, encoding="utf-8") as source:
        return json.load(source)
def save(state):
    temporary = state_path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as target:
        json.dump(state, target)
    os.replace(temporary, state_path)
def log(value):
    with open(log_path, "a", encoding="utf-8") as target:
        target.write(value + "\\n")

if args[:2] == ["pr", "view"]:
    log("view:url")
    print("https://github.com/example/project/pull/25")
elif args[:3] == ["api", "--hostname", "github.com"]:
    state = load()
    endpoint = args[-1]
    if "--method" in args and args[args.index("--method") + 1] == "PUT":
        state["updates"] += 1
        state["expected_head_sha"] = args[args.index("-f") + 1].split("=", 1)[1]
        log("update")
        if state["conflict_update"]:
            save(state)
            print("Cannot update PR branch due to conflicts", file=sys.stderr)
            raise SystemExit(1)
        if state["fail_update"]:
            save(state)
            print("fixture update failed", file=sys.stderr)
            raise SystemExit(1)
        if state.get("update_effect", True):
            state["stale"] = False
            state["head"] = "c" * 40
        save(state)
        print("fixture update accepted")
    elif endpoint.endswith("/branches/release"):
        log("branch")
        if "branch_gate" in state:
            gate = state.pop("branch_gate")
            save(state)
            while not os.path.exists(gate):
                time.sleep(0.02)
        print(json.dumps({"commit": {"sha": state["base"]}}))
    elif "/compare/" in endpoint:
        log("compare")
        if state.get("deny_compare"):
            raise SystemExit(1)
        print(json.dumps({"merge_base_commit": {"sha": "d" * len(state["base"]) if state["stale"] else state["base"]},
                          "behind_by": 1 if state["stale"] else 0}))
    elif endpoint.endswith("/pulls/25"):
        log("pull")
        print(json.dumps({"state": "closed" if state["state"] != "OPEN" else "open",
                          "merged": state["state"] == "MERGED", "head": {"sha": state["head"]},
                          "base": {"ref": "release", "sha": state["base"]},
                          "mergeable": state["merge_state"] != "DIRTY",
                          "mergeable_state": state["merge_state"].lower()}))
    else:
        raise SystemExit("unexpected endpoint: " + endpoint)
else:
    raise SystemExit("unsupported gh command: " + " ".join(args))
'''


class KeepCurrentCommonTests:
    INSTALL_NAME = "install"
    HELPERS = ("pr-supervisor.py", "pr-local-currency.py")
    HELPER = "pr-supervisor.py"

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="keep-current-test-")
        self.root = Path(self.temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.state_path = self.root / "state.json"
        self.log_path = self.root / "gh.log"
        self.output_path = self.root / "watch.log"
        for name, script in (("gh", FAKE_GH), ("sleep", FIXTURE_SLEEP)):
            executable = self.bin / name
            executable.write_text(script, encoding="utf-8")
            executable.chmod(0o755)
        self.real_sleep = shutil.which("sleep")
        self.assertIsNotNone(self.real_sleep)
        self.checkout = self.root / "checkout"
        git = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        subprocess.run([*git, "init", "--initial-branch=master", str(self.checkout)],
                       check=True, capture_output=True)
        subprocess.run([*git, "-C", str(self.checkout), "commit", "--allow-empty", "-m", "Fixture"],
                       check=True, capture_output=True)
        self.process = None
        self.output = None

    def tearDown(self):
        self.stop_watch()
        self.temporary.cleanup()

    def start_watch(self, supervisor=None, cwd=None, script=None, **overrides):
        self.write_initial_state(**overrides)
        shutil.rmtree(self.checkout / ".git" / "daily-driver-pr-currency", ignore_errors=True)
        self.launch(supervisor, cwd, script=script)

    def write_initial_state(self, **overrides):
        state = {
            "state": "OPEN",
            "merge_state": "BEHIND",
            "run_in_flight": False,
            "stale": True,
            "head": "a" * 40,
            "base": "b" * 40,
            "fail_update": False,
            "conflict_update": False,
            "updates": 0,
            "expected_head_sha": None,
            **overrides,
        }
        self.write_state(state)

    def watch_environment(self, supervisor=None, *, log_path=None):
        environment = os.environ.copy()
        environment.pop("DAILY_DRIVER_PR_SUPERVISOR", None)
        environment.update({
            "PATH": f"{self.bin}{os.pathsep}{environment['PATH']}",
            "FAKE_GH_STATE": str(self.state_path),
            "FAKE_GH_LOG": str(log_path if log_path is not None else self.log_path),
            "FIXTURE_REAL_SLEEP": self.real_sleep,
            "KEEP_CURRENT_INTERVAL": "0.05",
        })
        if supervisor is not None:
            environment["DAILY_DRIVER_PR_SUPERVISOR"] = str(supervisor)
        return environment

    def launch(self, supervisor=None, cwd=None, script=None):
        """Start the real watcher on the existing fixture state."""
        self.output = self.output_path.open("a+", encoding="utf-8")
        self.process = subprocess.Popen(
            ["bash", str(script or SCRIPT), "25"],
            cwd=cwd or self.checkout,
            env=self.watch_environment(supervisor),
            stdout=self.output,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def copy_install(self):
        """Copy the watch and this route's helpers into a disposable installation."""
        install = self.root / self.INSTALL_NAME
        install.mkdir(parents=True)
        script = install / SCRIPT.name
        shutil.copy(SCRIPT, script)
        for helper in self.HELPERS:
            shutil.copy(ROOT / "scripts" / helper, install / helper)
        self.prepare_install(install)
        return install, script

    def prepare_install(self, install):
        """Add any route-specific auxiliary files to the copied installation."""

    def write_state(self, state):
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state), encoding="utf-8")
        temporary.replace(self.state_path)

    def read_state(self):
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def read_log(self, path):
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def wait_for(self, condition, description):
        deadline = time.monotonic() + OBSERVATION_TIMEOUT
        while time.monotonic() < deadline:
            if condition():
                return
            if self.process is not None and self.process.poll() is not None:
                self.fail(f"watch exited before {description}: {self.read_log(self.output_path)}")
            time.sleep(0.02)
        self.fail(f"timed out waiting for {description}: {self.read_log(self.output_path)}")

    def stop_watch(self):
        if self.process is not None and self.process.poll() is None:
            # End the backend children too, so none outlives its scenario.
            os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=2)
        if self.output is not None:
            self.output.close()
            self.output = None

    def restart(self):
        self.stop_watch()
        self.launch()

    def ticks(self, count):
        """Wait for completed cycles that reached a currency comparison."""
        def completed():
            comparisons = 0
            compared = False
            for event in self.read_log(self.log_path).splitlines():
                if event == "view:url":
                    compared = False
                elif event == "compare":
                    compared = True
                elif event == "tick":
                    comparisons += compared
                    compared = False
            return comparisons

        first = completed()
        for target in range(first + 1, first + count + 1):
            self.wait_for(lambda: completed() >= target, f"{target - first} of {count} more comparison cycles")

    def test_behind_branch_updates_during_in_flight_ci(self):
        """A behind branch advances without waiting for its current CI run."""
        self.start_watch(run_in_flight=True)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the base update")
        state = self.read_state()
        self.assertTrue(state["run_in_flight"])
        self.assertFalse(state["stale"])
        self.assertEqual(1, self.read_log(self.log_path).splitlines().count("update"))
        calls = self.read_log(self.log_path).splitlines()
        first_pull = calls.index("pull")
        self.assertEqual(
            ["pull", "branch", "compare", "pull", "branch"] * 2 + ["update"],
            calls[first_pull:first_pull + 11],
        )
        self.assertNotIn("view:statusCheckRollup", self.read_log(self.log_path))

    def test_stale_masked_currency_updates_during_in_flight_ci(self):
        """A masked stale branch advances without waiting for CI."""
        for merge_state in ("DRAFT", "BLOCKED", "UNKNOWN"):
            with self.subTest(merge_state=merge_state):
                self.start_watch(merge_state=merge_state, run_in_flight=True)
                try:
                    self.wait_for(lambda: self.read_state()["updates"] == 1, "the masked base update")
                    state = self.read_state()
                    self.assertTrue(state["run_in_flight"])
                    self.assertFalse(state["stale"])
                    self.assertNotIn("view:statusCheckRollup", self.read_log(self.log_path))
                finally:
                    self.stop_watch()

    def test_behind_sha256_branch_sends_exact_expected_head(self):
        """The watcher sends a full SHA-256 head in its guarded update request."""
        head, base = "a" * 64, "b" * 64
        self.start_watch(head=head, base=base)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the SHA-256 base update")
        self.assertEqual(self.read_state()["expected_head_sha"], head)

    def test_current_branch_does_not_get_an_update(self):
        """Catch a watcher that performs unnecessary merges on a current branch."""
        self.start_watch(merge_state="UNKNOWN", stale=False, run_in_flight=True)
        self.ticks(1)
        self.assertEqual(0, self.read_state()["updates"])

    def test_base_advance_after_handoff_triggers_update(self):
        """Catch a detached watch that checks currency only when it starts."""
        self.start_watch(merge_state="CLEAN", stale=False, run_in_flight=True)
        self.ticks(1)
        state = self.read_state()
        state["stale"] = True
        state["base"] = "e" * 40
        self.write_state(state)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the update after the base advances")

    def test_conflict_stops_without_an_update(self):
        """Catch a watcher that attempts an automated update across a conflict."""
        self.start_watch(merge_state="DIRTY")
        self.wait_for(lambda: self.process.poll() is not None, "the conflict stop")
        self.assertEqual(3, self.process.returncode)
        self.assertEqual(0, self.read_state()["updates"])

    def test_masked_conflict_stops_instead_of_retrying(self):
        """Catch a masked conflict that retries forever instead of alerting the owner."""
        self.start_watch(merge_state="DRAFT", conflict_update=True)
        self.wait_for(lambda: self.process.poll() is not None, "the masked conflict stop")
        self.assertEqual(3, self.process.returncode)
        self.assertEqual(1, self.read_state()["updates"])
        self.assertIn("conflicts with its base", self.read_log(self.output_path))

    def test_update_failure_is_reported_without_blind_retry(self):
        """An uncertain update result is not replayed against the same head."""
        self.start_watch(fail_update=True, run_in_flight=True)
        self.wait_for(lambda: "outcome uncertain" in self.read_log(self.output_path), "the failed update report")
        self.ticks(3)
        self.assertEqual(self.read_state()["updates"], 1)

    def test_denied_comparison_never_updates(self):
        """Denied ancestry cannot authorize a speculative update."""
        self.start_watch(deny_compare=True, run_in_flight=True)
        self.wait_for(lambda: "read failed" in self.read_log(self.output_path), "the comparison failure")
        self.assertEqual(self.read_state()["updates"], 0)

    def test_vanished_installation_stops_with_exit_five(self):
        """Catch a watch that reports ready after an upgrade removed its helper."""
        install, script = self.copy_install()
        helper = install / self.HELPER
        self.start_watch(script=script, stale=False)
        self.wait_for(lambda: "compare" in self.read_log(self.log_path), "the initial comparison")
        helper.unlink()
        self.wait_for(lambda: self.process.poll() is not None, "the vanished-installation stop")
        self.assertEqual(5, self.process.returncode)
        output = self.read_log(self.output_path)
        self.assertIn(str(helper), output)
        self.assertIn("restart the watch from the active plugin", output)
        self.assertEqual(0, self.read_state()["updates"])

    def test_missing_installation_stops_on_the_first_tick(self):
        """Catch a watch that waits for read failures when its helper is gone."""
        install, script = self.copy_install()
        (install / self.HELPER).unlink()
        self.start_watch(script=script)
        self.wait_for(lambda: self.process.poll() is not None, "the first-tick stop")
        self.assertEqual(5, self.process.returncode)
        self.assertIn(self.HELPER, self.read_log(self.output_path))
        self.assertEqual(0, self.read_state()["updates"])

    def test_merged_and_closed_prs_stop(self):
        """Catch a watcher that keeps polling a PR after it has ended."""
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state=state):
                self.start_watch(state=state)
                self.wait_for(lambda: self.process.poll() is not None, f"the {state} stop")
                self.assertEqual(0, self.process.returncode)
                self.assertEqual(0, self.read_state()["updates"])
                self.stop_watch()


class KeepCurrentTests(KeepCurrentCommonTests, unittest.TestCase):
    """Exercise the default checkout-local route against the offline fixture."""

    def pending_files(self):
        directory = self.checkout / ".git" / "daily-driver-pr-currency"
        return sorted(directory.glob("pending-*.json")) if directory.is_dir() else []

    def test_default_accepted_unsettled_request_survives_restart_without_replay(self):
        """An accepted request that leaves the head stale is retained across restart."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the first update")
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        self.assertEqual(1, len(self.pending_files()))
        self.restart()
        self.ticks(5)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertEqual(1, len(self.pending_files()))

    def test_default_ambiguous_failure_survives_restart_without_replay(self):
        """An uncertain response stays retained instead of authorizing a repeat request."""
        self.start_watch(fail_update=True)
        self.wait_for(lambda: "outcome uncertain" in self.read_log(self.output_path), "the uncertain outcome")
        self.restart()
        self.ticks(5)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertEqual(1, len(self.pending_files()))

    def test_default_unavailable_evidence_keeps_request_and_fresh_evidence_settles(self):
        """Unavailable reads do not settle; current ancestry permits a later stale update."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the first update")
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        state = self.read_state()
        state["deny_compare"] = True
        self.write_state(state)
        self.restart()
        self.wait_for(lambda: "read failed" in self.read_log(self.output_path), "the unavailable evidence")
        self.ticks(2)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertEqual(1, len(self.pending_files()))
        state["deny_compare"] = False
        state["stale"] = False
        self.write_state(state)
        self.wait_for(lambda: not self.pending_files(), "settlement by current ancestry")
        self.assertEqual(self.read_state()["updates"], 1)
        state["stale"] = True
        state["base"] = "f" * 40
        self.write_state(state)
        self.wait_for(lambda: self.read_state()["updates"] == 2, "the update for newly stale ancestry")
        self.ticks(2)
        self.assertEqual(self.read_state()["updates"], 2)

    def test_default_changed_head_settles_and_updates_new_head(self):
        """A changed head settles the old request and may be updated once."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the first update")
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        state = self.read_state()
        state["head"] = "e" * 40
        self.write_state(state)
        self.wait_for(lambda: self.read_state()["updates"] == 2, "the new head's update")
        self.ticks(3)
        self.assertEqual(self.read_state()["updates"], 2)
        pending = self.pending_files()
        self.assertEqual(1, len(pending))
        self.assertEqual("e" * 40, json.loads(pending[0].read_text())["pending_head"])

    def test_default_conflict_on_retained_head_stops_every_launch(self):
        """A relaunch on a conflicting retained head exits for the conflict stop again."""
        self.start_watch(merge_state="DRAFT", conflict_update=True)
        self.wait_for(lambda: self.process.poll() is not None, "the first conflict stop")
        self.assertEqual(self.process.returncode, 3)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertEqual(1, len(self.pending_files()))
        state = self.read_state()
        state["merge_state"] = "DIRTY"
        self.write_state(state)
        self.restart()
        self.wait_for(lambda: self.process.poll() is not None, "the relaunched conflict stop")
        self.assertEqual(self.process.returncode, 3)
        self.assertEqual(self.read_state()["updates"], 1)

    def test_default_malformed_state_fails_closed_without_update(self):
        """Corrupt checkout-local state is diagnosed and grants no update."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: self.read_state()["updates"] == 1, "the first update")
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        self.stop_watch()
        pending = self.pending_files()
        self.assertEqual(1, len(pending))
        pending[0].write_text("{broken", encoding="utf-8")
        self.launch()
        self.wait_for(lambda: self.process.poll() is not None, "the local-state refusal")
        self.assertEqual(self.process.returncode, 4)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertIn("local update state is unavailable or unsafe", self.read_log(self.output_path))

    def test_default_missing_state_helper_stops_with_exit_five(self):
        """Catch a watch that runs its local route without its installed helper."""
        install, script = self.copy_install()
        (install / "pr-local-currency.py").unlink()
        self.start_watch(script=script)
        self.wait_for(lambda: self.process.poll() is not None, "the missing-helper stop")
        self.assertEqual(self.process.returncode, 5)
        self.assertIn("pr-local-currency.py", self.read_log(self.output_path))

    def test_default_overlapping_watchers_issue_one_update(self):
        """Catch a second launch that observes or submits while the first holds admission."""
        gate = self.root / "release-first-branch-read"
        self.start_watch(update_effect=False, branch_gate=str(gate))
        self.wait_for(lambda: "branch_gate" not in self.read_state(), "the first watcher in the branch read")
        second_output = self.root / "second-watch.log"
        second_log = self.root / "second-gh.log"
        with second_output.open("w", encoding="utf-8") as output:
            second = subprocess.Popen(
                ["bash", str(SCRIPT), "25"],
                cwd=self.checkout,
                env=self.watch_environment(log_path=second_log),
                stdout=output,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
        try:
            self.wait_for(lambda: "another watcher holds the local update lock" in second_output.read_text(),
                          "the lock-contention report")
            gate.touch()
            self.wait_for(lambda: self.read_state()["updates"] == 1, "the single update")
            self.ticks(3)
            self.assertEqual(1, self.read_state()["updates"])
            self.wait_for(lambda: "retained update request has not settled" in second_output.read_text(),
                          "the second watcher's retained observation")
            self.assertEqual(1, self.read_state()["updates"])
            self.assertNotIn("update", self.read_log(second_log).splitlines())
        finally:
            if second.poll() is None:
                os.killpg(second.pid, signal.SIGTERM)
                second.wait(timeout=2)


class ConfiguredKeepCurrentTests(KeepCurrentCommonTests, unittest.TestCase):
    """Run the real watcher through a disposable configured supervisor store."""

    INSTALL_NAME = "plugin/scripts"
    HELPERS = ("pr-active-supervisor.py", "pr-supervisor.py", "pr-inbox.py", "pr-inbox-host.py")
    HELPER = "pr-active-supervisor.py"

    def prepare_install(self, install):
        extensions = install.parent / "extensions"
        extensions.mkdir()
        shutil.copy(ROOT / "extensions" / "pr-inbox-statements.json", extensions / "pr-inbox-statements.json")

    def setUp(self):
        super().setUp()
        primary = self.root / "repository"
        self.worktree = self.root / "task"
        git = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        subprocess.run([*git, "init", "--initial-branch=master", str(primary)], check=True, capture_output=True)
        subprocess.run([*git, "-C", str(primary), "commit", "--allow-empty", "-m", "Fixture"],
                       check=True, capture_output=True)
        subprocess.run([*git, "-C", str(primary), "worktree", "add", "-b", "task", str(self.worktree)],
                       check=True, capture_output=True)
        self.stores = 0
        self.new_store()

    def new_store(self):
        """Register the PR in a fresh disposable store for one scenario."""
        self.stores += 1
        self.store = self.root / "private" / f"supervisor-{self.stores}.sqlite"
        with closing(ACTIVE.ActiveSupervisor(self.store)) as actor:
            actor.register("github.com", "example/project", 25, "author",
                           {"session": "owner", "worktree": str(self.worktree), "branch": "task", "task": "issue://25"})

    def start_watch(self, supervisor=None, cwd=None, fresh=True, script=None, **overrides):
        """Inherited cases run the configured route from the registered worktree."""
        if fresh:
            self.new_store()
        super().start_watch(supervisor or self.store, cwd or self.worktree, script=script, **overrides)

    def restart(self):
        self.stop_watch()
        self.launch(self.store, self.worktree)

    def authority(self):
        with closing(sqlite3.connect(self.store)) as database:
            database.row_factory = sqlite3.Row
            return dict(database.execute("SELECT * FROM authorities WHERE identity=?", (IDENTITY,)).fetchone())

    def control(self, operation, reason):
        with closing(ACTIVE.ActiveSupervisor(self.store)) as actor:
            return actor.control(IDENTITY, operation, reason, timeout=1)

    def test_accepted_unsettled_request_survives_restart_without_replay(self):
        """An accepted request that leaves the head stale is never sent twice."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        self.assertEqual(json.loads(self.authority()["update_evidence"])["outcome"], "accepted")
        self.restart()
        self.ticks(5)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertEqual(self.authority()["update_head"], "a" * 40)

    def test_ambiguous_failure_survives_restart_without_replay(self):
        """A failed response is unknown, retained and never authorizes a replay."""
        self.start_watch(fail_update=True)
        self.wait_for(lambda: "outcome uncertain" in self.read_log(self.output_path), "the uncertain outcome")
        self.restart()
        self.ticks(5)
        self.assertEqual(self.read_state()["updates"], 1)
        self.assertEqual(json.loads(self.authority()["update_evidence"])["outcome"], "unknown")
        state = self.read_state()
        state["deny_compare"] = True
        self.write_state(state)
        self.wait_for(lambda: "read failed" in self.read_log(self.output_path), "unavailable evidence")
        self.assertEqual(self.authority()["update_head"], "a" * 40)
        state["deny_compare"] = False
        state["stale"] = False
        self.write_state(state)
        self.wait_for(lambda: self.authority()["update_head"] is None, "settlement by current ancestry")
        self.assertTrue(json.loads(self.authority()["update_evidence"])["settled"])
        self.assertEqual(self.read_state()["updates"], 1)

    def test_interrupted_admission_is_retained_without_issue(self):
        """A crash after admission but before any PUT stays unresolved, not replayed."""
        self.write_initial_state()
        with closing(sqlite3.connect(self.store)) as database:
            database.execute("""UPDATE authorities SET update_head=?,update_started=0,update_evidence=?
                WHERE identity=?""", ("a" * 40, json.dumps({"expected_head": "a" * 40, "outcome": "admitted"}), IDENTITY))
            database.commit()
        self.launch(self.store, self.worktree)
        self.wait_for(lambda: "(admitted) has not settled" in self.read_log(self.output_path), "the gap report")
        self.assertIn("diagnose before any retry", self.read_log(self.output_path))
        self.ticks(5)
        self.assertEqual(self.read_state()["updates"], 0)
        state = self.read_state()
        state["state"] = "MERGED"
        self.write_state(state)
        self.wait_for(lambda: self.process.poll() is not None, "the terminal stop")
        self.assertEqual(self.process.returncode, 0)
        self.assertIsNone(self.authority()["update_head"])

    def test_settled_request_permits_one_new_request_for_a_new_stale_head(self):
        """A changed head settles the old request; its own staleness may be updated once."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        self.restart()
        state = self.read_state()
        state["head"] = "e" * 40
        self.write_state(state)
        self.wait_for(lambda: self.read_state()["updates"] == 2, "the new head's update")
        self.ticks(5)
        self.assertEqual(self.read_state()["updates"], 2)
        self.assertEqual(self.authority()["update_head"], "e" * 40)

    def test_hold_or_epoch_change_prevents_the_next_update(self):
        """A hold, or a released hold's new epoch, fences the bound watcher before admission."""
        for release in (False, True):
            with self.subTest(release=release):
                self.start_watch(stale=False)
                self.ticks(1)
                self.control("hold", "owner hold")
                if release:
                    self.control("release", "owner release")
                state = self.read_state()
                state["stale"] = True
                self.write_state(state)
                self.wait_for(lambda: self.process.poll() is not None, "the fenced exit")
                self.assertEqual(self.process.returncode, 4)
                self.assertEqual(self.read_state()["updates"], 0)
                self.stop_watch()
                if not release:
                    self.control("release", "owner release")

    def test_stopped_record_cannot_bind_a_new_watcher(self):
        """A stopped actor obtains no admission, even from a fresh launch."""
        self.control("stop", "owner stop")
        self.start_watch(fresh=False)
        self.wait_for(lambda: self.process.poll() is not None, "the refused binding")
        self.assertEqual(self.process.returncode, 4)
        self.assertEqual(self.read_state()["updates"], 0)

    def test_admitted_request_remains_subject_to_drain_after_stop(self):
        """Stop during a retained request keeps the drain pending until settled."""
        self.start_watch(update_effect=False)
        self.wait_for(lambda: "not settled" in self.read_log(self.output_path), "the retained request")
        self.stop_watch()
        with patch_source(ACTIVE, self.state_path):
            stopped = self.control("stop", "owner stop")
        self.assertEqual(stopped["control"]["drain"], "pending")
        self.assertEqual(stopped["authority"]["update_head"], "a" * 40)
        self.assertEqual(self.read_state()["updates"], 1)

    def test_conflict_after_retained_request_stops_every_launch(self):
        """A relaunch on the conflicting retained head exits for the conflict stop again."""
        self.start_watch(merge_state="DRAFT", conflict_update=True)
        self.wait_for(lambda: self.process.poll() is not None, "the first conflict stop")
        self.assertEqual(self.process.returncode, 3)
        state = self.read_state()
        state["merge_state"] = "DIRTY"
        self.write_state(state)
        self.restart()
        self.wait_for(lambda: self.process.poll() is not None, "the relaunched conflict stop")
        self.assertEqual(self.process.returncode, 3)
        self.assertEqual(self.read_state()["updates"], 1)

    def test_unregistered_or_foreign_worktree_is_refused(self):
        """Unverifiable registration is a diagnostic, never write permission."""
        self.start_watch(cwd=self.root)
        self.wait_for(lambda: self.process.poll() is not None, "the worktree refusal")
        self.assertEqual(self.process.returncode, 4)
        self.stop_watch()
        missing = self.root / "other" / "supervisor.sqlite"
        self.start_watch(supervisor=missing)
        self.wait_for(lambda: self.process.poll() is not None, "the missing-store refusal")
        self.assertEqual(self.process.returncode, 4)
        self.assertFalse(missing.parent.exists())
        self.stop_watch()
        empty = self.root / "empty.sqlite"
        with closing(ACTIVE.ActiveSupervisor(empty)):
            pass
        self.start_watch(supervisor=empty)
        self.wait_for(lambda: self.process.poll() is not None, "the unregistered refusal")
        self.assertEqual(self.process.returncode, 4)
        self.assertEqual(self.read_state()["updates"], 0)


def patch_source(module, state_path):
    """Serve the drain's full observation from the same fixture head."""
    from unittest.mock import patch
    state = json.loads(state_path.read_text(encoding="utf-8"))
    class Source:
        def observe(self):
            return {"head": state["head"], "base": "release", "base_sha": state["base"], "state": state["state"],
                    "currency": "update_candidate" if state["stale"] else "current"}
    return patch.object(module.ActiveSupervisor, "source", lambda _self, _key: Source())


if __name__ == "__main__":
    unittest.main()
