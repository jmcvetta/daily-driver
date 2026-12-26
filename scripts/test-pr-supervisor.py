#!/usr/bin/env python3
"""Protect shadow consumers from duplicate records, stale writers and false CI.

These are product tests of the shipped shadow ledger/CLI, not tests of checks.
They never contact GitHub or activate an agent. Delivery and cutover are not
implemented by the shadow consumer and are not represented as passing coverage.
"""
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Event
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/pr-supervisor.py"
SPEC = importlib.util.spec_from_file_location("pr_supervisor", SCRIPT)
SUPERVISOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SUPERVISOR)


def snapshot(**changes):
    """Create authoritative normalized evidence for a deterministic ledger trace."""
    value = {"head": "a" * 40, "base": "release", "base_sha": "b" * 40,
             "state": "OPEN", "currency": "current", "ci": "success", "feedback": [],
             "inventory": {"checks": [[1, "completed", "success"]], "statuses": [], "workflows": []}}
    value.update(changes)
    return value


def check(identifier=1, status="completed", conclusion="success"):
    """Describe an actual check-run response shape used by the consumer."""
    return {"id": identifier, "status": status, "conclusion": conclusion}


def workflow(identifier=1, attempt=1, head="a" * 40, prs=None,
             workflow_id=None, event="pull_request", suite=None, **changes):
    """Describe a same-head workflow, including rerun and PR identity."""
    run = {**check(identifier, **changes), "run_attempt": attempt,
           "head_sha": head, "event": event,
           "pull_requests": [] if prs is None else [{"number": n} for n in prs]}
    if workflow_id is not None:
        run["workflow_id"] = workflow_id
    if suite is not None:
        run["check_suite_url"] = f"https://api.github.com/repos/example/project/check-suites/{suite}"
    return run


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "ledger.sqlite"
        self.ledger = SUPERVISOR.Ledger(self.path)
        self.addCleanup(lambda: self.ledger.close())
        self.key = self.ledger.register("GitHub.COM", "Example/Project", 7, "owner",
            {"issue": 1038, "session": "session-a", "branch": "task"}, 0)["identity"]

    def finish(self, value, now=0):
        epoch = self.ledger.acquire(self.key, "writer", now)
        self.assertIsNotNone(epoch)
        return self.ledger.finish(self.key, "writer", epoch, now, snapshot=value)

    def test_concurrent_registration_preserves_one_owner_context(self):
        def register(index):
            ledger = SUPERVISOR.Ledger(self.path)
            try:
                return ledger.register("github.com", "example/project", 7, f"owner-{index}",
                                       {"session": str(index)}, index)
            finally:
                ledger.close()
        with ThreadPoolExecutor(max_workers=8) as workers:
            records = list(workers.map(register, range(16)))
        self.assertEqual({r["identity"] for r in records}, {self.key})
        self.assertEqual({r["owner"] for r in records}, {"owner"})
        self.assertEqual(self.ledger.db.execute("SELECT count(*) FROM records").fetchone()[0], 1)
        self.assertEqual(json.loads(self.ledger.get(self.key)["context"])["session"], "session-a")

    def test_identity_distinguishes_hosts_and_repositories(self):
        self.assertNotEqual(self.key, SUPERVISOR.identity("enterprise.example", "example/project", 7))
        self.assertNotEqual(self.key, SUPERVISOR.identity("github.com", "another/project", 7))
        for invalid in ("https://github.com", "-host", "host/other", "host\n"):
            with self.assertRaises(ValueError):
                SUPERVISOR.identity(invalid, "example/project", 7)

    def test_one_writer_and_expired_lease_is_fenced(self):
        first = self.ledger.acquire(self.key, "first", 0)
        self.assertIsNone(self.ledger.acquire(self.key, "second", 1))
        self.assertIsNone(self.ledger.acquire(self.key, "first", 1))
        second = self.ledger.acquire(self.key, "second", SUPERVISOR.LEASE_SECONDS)
        self.assertGreater(second, first)
        with self.assertRaises(SUPERVISOR.Fenced):
            self.ledger.finish(self.key, "first", first, SUPERVISOR.LEASE_SECONDS, snapshot=snapshot())
        self.ledger.finish(self.key, "second", second, SUPERVISOR.LEASE_SECONDS, snapshot=snapshot())

    def test_expiry_without_replacement_still_fences(self):
        epoch = self.ledger.acquire(self.key, "first", 0)
        with self.assertRaises(SUPERVISOR.Fenced):
            self.ledger.finish(self.key, "first", epoch, SUPERVISOR.LEASE_SECONDS, snapshot=snapshot())

    def test_stop_fences_in_flight_observation_and_reregistration(self):
        epoch = self.ledger.acquire(self.key, "first", 0)
        self.ledger.control(self.key, "stop", "explicit user stop", 1)
        with self.assertRaises(SUPERVISOR.Fenced):
            self.ledger.finish(self.key, "first", epoch, 2, snapshot=snapshot())
        row = self.ledger.register("github.com", "example/project", 7, "other", {"session": "other"}, 3)
        self.assertEqual(row["stopped"], "explicit user stop")
        self.assertIsNone(row["proposal"])
        self.assertEqual(self.ledger.due(9999), [])
        with self.assertRaises(ValueError):
            self.ledger.control(self.key, "release", "release unrelated hold", 4)

    def test_hold_survives_reopen_and_release_uses_same_identity(self):
        epoch = self.ledger.acquire(self.key, "first", 0)
        self.ledger.control(self.key, "hold", "owner hold", 1)
        with self.assertRaises(SUPERVISOR.Fenced):
            self.ledger.finish(self.key, "first", epoch, 2, snapshot=snapshot())
        other = SUPERVISOR.Ledger(self.path)
        try:
            self.assertEqual(other.due(1000), [])
            self.assertEqual(other.get(self.key)["held"], "owner hold")
            released = other.control(self.key, "release", "explicit release", 3)
            self.assertEqual(released["identity"], self.key)
            self.assertEqual(other.due(3), [self.key])
        finally:
            other.close()

    def test_duplicate_observations_do_not_create_new_generations(self):
        first = self.finish(snapshot())
        again = self.finish(snapshot(), 120)
        self.assertEqual(first["generation"], again["generation"])
        self.assertEqual(first["proposal"], again["proposal"])
        self.assertEqual(again["next_due"], 240)

    def test_recovery_reports_missed_observation_gap_not_continuity(self):
        self.finish(snapshot())
        recovered = self.finish(snapshot(), 600)
        self.assertEqual((recovered["gap_start"], recovered["gap_end"]), (120, 600))
        later = self.finish(snapshot(), 720)
        self.assertEqual((later["gap_start"], later["gap_end"]), (120, 600))
        self.assertEqual(later["generation"], recovered["generation"])

    def test_credentials_failure_is_durable_and_recovery_is_changed(self):
        self.finish(snapshot())
        epoch = self.ledger.acquire(self.key, "writer", 120)
        failed = self.ledger.finish(self.key, "writer", epoch, 120, error="credentials unavailable")
        self.assertEqual(failed["degraded"], "credentials unavailable")
        self.assertIsNone(failed["gap_end"])
        epoch = self.ledger.acquire(self.key, "writer", 240)
        duplicate = self.ledger.finish(self.key, "writer", epoch, 240, error="credentials unavailable")
        self.assertEqual(failed["generation"], duplicate["generation"])
        restored = self.finish(snapshot(), 360)
        self.assertIsNone(restored["degraded"])
        self.assertEqual((restored["gap_start"], restored["gap_end"]), (120, 360))
        self.assertIn("observation_recovered", json.loads(restored["proposal"])["reasons"])

    def test_terminal_records_clear_proposals_and_stop_reconciliation(self):
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state=state):
                other = SUPERVISOR.Ledger(Path(self.temporary.name) / f"{state}.sqlite")
                try:
                    key = other.register("github.com", "example/project", 9, "owner", {"issue": 9}, 0)["identity"]
                    epoch = other.acquire(key, "writer", 0)
                    result = other.finish(key, "writer", epoch, 0, snapshot=snapshot(state=state))
                    self.assertEqual(result["stopped"], state.lower())
                    self.assertIsNone(result["proposal"])
                    self.assertIsNone(result["lease_owner"])
                    self.assertEqual(other.due(1000), [])
                finally:
                    other.close()

    def test_database_refuses_nonprivate_or_symlinked_storage(self):
        public = Path(self.temporary.name) / "public.sqlite"
        public.touch(mode=0o644)
        with self.assertRaises(ValueError):
            SUPERVISOR.Ledger(public)
        link = Path(self.temporary.name) / "link.sqlite"
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            SUPERVISOR.Ledger(link)


class InventoryTests(unittest.TestCase):
    def test_empty_is_unregistered(self):
        self.assertEqual(SUPERVISOR.ci_state([], [], []), "unregistered")

    def test_workflow_only_in_flight_overrides_successful_checks(self):
        for status in ("queued", "waiting", "in_progress", "requested", "unknown", None):
            with self.subTest(status=status):
                self.assertEqual(SUPERVISOR.ci_state([check()], [], [workflow(status=status, conclusion=None)]), "in_flight")

    def test_completed_without_conclusion_is_not_terminal(self):
        self.assertEqual(SUPERVISOR.ci_state([check(conclusion=None)], [], []), "in_flight")

    def test_latest_status_context_and_workflow_attempt_win(self):
        statuses = [{"id": 1, "context": "test", "state": "pending"},
                    {"id": 2, "context": "test", "state": "success"}]
        runs = [workflow(attempt=1, status="in_progress", conclusion=None), workflow(attempt=2)]
        self.assertEqual(SUPERVISOR.ci_state([], statuses, runs), "success")
        statuses.append({"id": 3, "context": "test", "state": "failure"})
        self.assertEqual(SUPERVISOR.ci_state([], statuses, runs), "failure")

    def test_superseded_cancelled_workflow_and_check_run_do_not_fail_head(self):
        cancelled_workflow = workflow(51248875903, workflow_id=373937314, suite=138467079869,
                                      conclusion="cancelled")
        green_workflow = workflow(51248892071, workflow_id=373937314, suite=138467126303)
        ci_workflow = workflow(51248875870, workflow_id=351469889, suite=138467079777)
        cancelled_check = {**check(158303077477, conclusion="cancelled"), "check_suite": {"id": 138467079869}}
        green_check = {**check(158303159290), "check_suite": {"id": 138467126303}}
        checks_check = {**check(158303076942), "check_suite": {"id": 138467079777}}
        runs = [cancelled_workflow, green_workflow, ci_workflow]
        checks = [green_check, cancelled_check, checks_check]
        self.assertEqual(SUPERVISOR.ci_state(checks, [], runs), "success")
        self.assertEqual(SUPERVISOR._ci_failures(checks, [], runs), [])

        # A same-SHA replacement from another event does not hide an unreplaced push run.
        push_run = workflow(99, workflow_id=373937314, event="push", status="in_progress", conclusion=None)
        self.assertEqual(SUPERVISOR.ci_state(checks, [], runs + [push_run]), "in_flight")

        # A replacement still running leaves current CI in flight without superseded failures.
        running_workflow = {**green_workflow, "status": "in_progress", "conclusion": None}
        self.assertEqual(SUPERVISOR.ci_state(checks, [], [cancelled_workflow, running_workflow, ci_workflow]),
                         "in_flight")
        self.assertEqual(SUPERVISOR._ci_failures(checks, [], [cancelled_workflow, running_workflow, ci_workflow]),
                         [])

        # An unreplaced cancelled run and its check run remain current-head failures.
        self.assertEqual(SUPERVISOR.ci_state(checks, [], [cancelled_workflow, ci_workflow]), "failure")
        self.assertEqual(SUPERVISOR._ci_failures(checks, [], [cancelled_workflow, ci_workflow]),
                         ["run:158303077477:0:cancelled", "run:51248875903:1:cancelled"])

    def test_new_head_and_conflict_recovery_are_actionable(self):
        previous = snapshot(currency="conflict", ci="in_flight")
        current = snapshot(head="c" * 40)
        proposal = SUPERVISOR.plan(previous, current)
        self.assertTrue({"head_changed", "conflict_resolved", "ci_terminal"} <= set(proposal["reasons"]))
        self.assertEqual(SUPERVISOR.plan(current, current)["reasons"], [])

    def test_changed_terminal_failure_evidence_is_not_lost(self):
        previous = snapshot(ci="failure")
        current = snapshot(ci="failure", inventory={"checks": [[2, "completed", "failure"]]})
        self.assertIn("ci_evidence_changed", SUPERVISOR.plan(previous, current)["reasons"])


FAKE_GH = '''#!/usr/bin/env python3
from contextlib import contextmanager
import fcntl, json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
assert args[:3] == ["api", "--hostname", "enterprise.example"], args
state_path = Path(os.environ["SHADOW_FIXTURE"])

@contextmanager
def fixture():
    with state_path.open("r+") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        state = json.load(file)
        yield state
        file.seek(0)
        json.dump(state, file)
        file.truncate()

if args[3] == "graphql":
    assert "--paginate" in args and "--slurp" in args
    assert "mutation" not in args[args.index("-f") + 1]
    endpoint = "graphql"
else:
    assert args[3:5] == ["--method", "GET"], args
    endpoint = args[-1]

with fixture() as state:
    state["calls"].append(args)
    delay = state.get("delays", {}).get(endpoint, 0)
    failed = endpoint in state.get("errors", [])
    limited = endpoint in state.get("rate_limits", [])
    if failed or limited:
        value = None
    elif endpoint == "graphql":
        empty = {"data":{"repository":{"pullRequest":{"reviewThreads":{"nodes":[],"pageInfo":{"hasNextPage":False,"endCursor":None}}}}}}
        value = state.get("threads", [empty])
    elif endpoint.endswith("/pulls/7"):
        sequence = state["pr"]
        value = sequence.pop(0) if len(sequence) > 1 else sequence[0]
    elif endpoint in state.get("sequences", {}):
        sequence = state["sequences"][endpoint]
        value = sequence.pop(0) if len(sequence) > 1 else sequence[0]
    else:
        value = state["responses"][endpoint.split("/repos/example/project/")[1]]
    replacement = state.get("pr_after", {}).get(endpoint)

if delay:
    time.sleep(delay)
if replacement is not None:
    with fixture() as state:
        state["pr"] = [replacement]
if failed or limited:
    print("private server response")
    print("HTTP 429: private quota response" if limited else "private process output", file=sys.stderr)
    raise SystemExit(1)
print(json.dumps(value))
'''


class GitHubConsumerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        fake = self.base / "gh"
        fake.write_text(FAKE_GH)
        fake.chmod(0o755)
        self.fixture = self.base / "fixture.json"
        self.pr = {"head": {"sha": "a" * 40}, "base": {"ref": "release", "sha": "b" * 40},
                   "state": "open", "merged": False, "mergeable": True, "mergeable_state": "clean"}
        self.state = {"pr": [self.pr], "calls": [], "responses": {
            "branches/release": {"commit": {"sha": "b" * 40}},
            f"compare/{'b' * 40}...{'a' * 40}": {"merge_base_commit": {"sha": "b" * 40}, "behind_by": 0},
            f"commits/{'a' * 40}/check-runs?per_page=100": [{"total_count": 1, "check_runs": [check()]}],
            f"commits/{'a' * 40}/statuses?per_page=100": [[]],
            f"actions/runs?head_sha={'a' * 40}&per_page=100": [{"total_count": 0, "workflow_runs": []}],
            "issues/7/comments?per_page=100": [[]], "pulls/7/reviews?per_page=100": [[]],
            "pulls/7/comments?per_page=100": [[]]}}
        self.environment = {**os.environ, "PATH": str(self.base) + os.pathsep + os.environ["PATH"],
                            "SHADOW_FIXTURE": str(self.fixture)}

    def prepare_watch(self, width=40):
        self.timestamp = "2026-12-01T12:00:00Z"
        head, base = "a" * width, "b" * width
        self.pr.update(number=7, id=723, node_id="PR_723", draft=False,
            labels=[{"name": "zeta"}, {"name": "alpha"}], requested_reviewers=[{"login": "ada"}],
            requested_teams=[{"slug": "reviewers"}], updated_at=self.timestamp, comments=0, review_comments=0)
        self.pr["head"]["sha"] = head
        self.pr["head"]["ref"] = "task"
        self.pr["base"].update(sha=base, repo={"full_name": "example/project"})
        self.state["threads"] = [self.thread_page([], 0)]
        self.ref = f"commits/{head}"
        self.workflow_endpoint = f"actions/runs?head_sha={head}&per_page=100"
        responses = self.state["responses"]
        responses["pulls/7/requested_reviewers"] = {"users": self.pr["requested_reviewers"],
                                                  "teams": self.pr["requested_teams"]}
        responses["branches/release"].update(name="release", commit={"sha": base})
        responses[f"compare/{base}...{head}"] = {
            "merge_base_commit": {"sha": base}, "behind_by": 0, "base_commit": {"sha": base}}
        responses[f"{self.ref}/check-suites?per_page=100"] = [
            {"total_count": 1, "check_suites": [{"id": 400, "head_sha": head}]}]
        self.check = {**check(), "head_sha": head}
        self.all_checks = f"{self.ref}/check-runs?filter=all&per_page=100"
        responses[self.all_checks] = [{"total_count": 1, "check_runs": [self.check]}]
        responses[f"{self.ref}/check-runs?per_page=100"] = [{"total_count": 1, "check_runs": [self.check]}]
        responses[f"{self.ref}/statuses?per_page=100"] = [[]]
        responses[self.workflow_endpoint] = [{"total_count": 0, "workflow_runs": []}]


    @staticmethod
    def thread_page(nodes, total, cursor=None):
        return {"data": {"repository": {"pullRequest": {"id": "PR_723", "reviewThreads": {
            "nodes": nodes, "totalCount": total,
            "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}}}}}

    def watch(self, *, database=None, budget=None):
        self.fixture.write_text(json.dumps(self.state))
        args = [sys.executable]
        if budget is not None:
            args += ["-c", "import runpy, sys; budget = float(sys.argv.pop(1)); "
                     "main = runpy.run_path(sys.argv.pop(1))['main']; "
                     "main.__globals__['WATCH_TIMEOUT'] = budget; main()", str(budget)]
        args.append(str(SCRIPT))
        if database is not None:
            args += ["--database", str(database)]
        return subprocess.run(args + ["watch-observe", "--host", "enterprise.example",
            "--repository", "example/project", "--number", "7"], capture_output=True,
            env=self.environment, text=True, timeout=20)

    def assert_watch_unavailable(self, result, reason):
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout), {
            "protocol": "daily-driver-pr-watch-error-v1", "reason": reason})
        self.assertEqual(result.stderr, "")

    def observe(self):
        self.fixture.write_text(json.dumps(self.state))
        from unittest.mock import patch
        with patch.dict(os.environ, self.environment, clear=True):
            return SUPERVISOR.GitHub("enterprise.example", "example/project", 7, "owner", "session-a").observe()

    def test_watch_adapter_invokes_real_helper_against_offline_github(self):
        self.prepare_watch()
        self.state["responses"]["pulls/7/reviews?per_page=100"] = [[{
            "id": 17, "state": "PENDING", "body": "Draft review"}]]
        self.fixture.write_text(json.dumps(self.state))
        plugin = self.base / "0.106.0"
        current = self.base / "0.107.0"
        for version in (plugin, current):
            (version / "extensions").mkdir(parents=True)
            for module in ("watch-continuation.mjs", "watch-observation.mjs", "omp-service-inventory.mjs"):
                shutil.copy(ROOT / "extensions" / module, version / "extensions")
            (version / "scripts").mkdir()
            shutil.copy(SCRIPT, version / "scripts")
        adapter = (plugin / "extensions/watch-continuation.mjs").as_uri()
        helper = str(current / "scripts/pr-supervisor.py")
        program = """import { installWatchContinuations } from %s;
import { spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync, rmSync } from 'node:fs';
import { isDeepStrictEqual } from 'node:util';
const helper = %s;
const entries = [], handlers = {}, tools = {};
const schema = () => ({describe(){return this}, optional(){return this}, int(){return this}, min(){return this}, max(){return this}});
const pi = {zod: {object: schema, string: schema, number: schema, array: schema},
  on(n, f) { handlers[n] = f }, registerTool(t) { tools[t.name] = t },
  appendEntry(customType, data) { entries.push({type:'custom', customType, data}) },
  setTimeout() { return 1 }, clearTimer() {}};
const ctx = {cwd:'/offline', agent:{kind:'main'}, isIdle:()=>true, hasPendingMessages:()=>false,
  sessionManager:{getSessionId:()=> 'offline-session', getBranch:()=>entries, getEntries:()=>entries},
  ui:{notify(){},setStatus(){}}, setTimeout:pi.setTimeout, clearTimer:pi.clearTimer};
installWatchContinuations(pi);
await handlers.session_start({}, ctx);
const call = p => tools.daily_driver_watch.execute('id', p, undefined, undefined, ctx);
const key = 'pr:enterprise.example/example/project#7';
const state = {workflow:'pr', host:'enterprise.example', repository:'example/project', number:7,
  branch:'task', worktree:'/offline', nextAction:'Reconcile', authorityRefs:['offline'],
  workers:[], services:[], observations:[], holds:[]};
let r = await call({action:'register', key, state, delaySeconds:120});
if (r.isError) throw Error(r.details.error);
r = await call({action:'get', key});
if (r.isError || !r.details.found || r.details.record.lifecycle !== 'active') throw Error('active watch unavailable');
rmSync(%s, {recursive:true});
for (let iteration = 0; iteration < 2; iteration++) {
  r = await call({action:'observe', key});
  if (r.isError) { console.error(r.details.error); process.exit(1); }
  const direct = spawnSync('python3', [helper, 'watch-observe', '--host', 'enterprise.example',
    '--repository', 'example/project', '--number', '7'], {encoding:'utf8'});
  if (direct.status !== 0) throw Error('direct helper failed');
  if (!isDeepStrictEqual(r.details.snapshot.pr, JSON.parse(direct.stdout))) throw Error('helper and adapter differ');
  if (!isDeepStrictEqual(r.details.items, ['currency', 'review', 'landing'])) throw Error('unexpected item IDs');
  if (r.details.snapshot.pr.ci !== (iteration ? 'in_flight' : 'success')) throw Error('stale CI evidence');
  if (!r.details.snapshot.pr.feedback.some(entry => entry[0] === 'pulls/7/reviews' &&
      entry[1] === 17 && entry[2] === null && entry[3] === 'PENDING')) throw Error('pending review missing');
  if (!iteration) {
    const fixture = JSON.parse(readFileSync(process.env.SHADOW_FIXTURE, 'utf8'));
    const ref = 'commits/' + 'a'.repeat(40);
    for (const suffix of ['/check-runs?filter=all&per_page=100', '/check-runs?per_page=100']) {
      fixture.responses[ref + suffix][0].check_runs[0].status = 'in_progress';
      fixture.responses[ref + suffix][0].check_runs[0].conclusion = null;
    }
    writeFileSync(process.env.SHADOW_FIXTURE, JSON.stringify(fixture));
  }
}
const checkpoint = {action:'checkpoint', key, receipt:r.details.receipt, wait:{kind:'review',deadlines:[]}};
const first = await call(checkpoint), second = await call(checkpoint);
if (first.isError || !second.isError) throw Error('receipt single-use contract failed');
console.log(JSON.stringify(r.details.snapshot));
""" % (json.dumps(adapter), json.dumps(helper), json.dumps(str(plugin)))
        def run():
            if not plugin.exists():
                shutil.copytree(current, plugin)
            return subprocess.run(["node", "--input-type=module", "-e", program],
                                  capture_output=True, text=True, env=self.environment, timeout=20)
        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["pr"]["head"], "a" * 40)
        self.state["errors"] = ["/repos/example/project/pulls/7"]
        self.fixture.write_text(json.dumps(self.state))
        result = run()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PR snapshot invocation: evidence unavailable", result.stderr)
        self.assertNotIn("private", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_paginated_sources_and_actual_base_are_consumed_read_only(self):
        self.state["responses"][f"commits/{'a' * 40}/check-runs?per_page=100"] = [
            {"total_count": 2, "check_runs": [check()]},
            {"total_count": 2, "check_runs": [check(2)]}]
        result = self.observe()
        self.assertEqual(result["base"], "release")
        self.assertEqual(len(result["inventory"]["checks"]), 2)
        calls = json.loads(self.fixture.read_text())["calls"]
        self.assertEqual(len(calls), 14)
        self.assertTrue(any("--paginate" in call and "--slurp" in call for call in calls))
        self.assertFalse(any("update-branch" in call for call in calls))

    def test_only_matching_head_and_pr_workflows_affect_ci(self):
        runs = [workflow(prs=[8], status="in_progress", conclusion=None),
                workflow(identifier=2, head="d" * 40, status="in_progress", conclusion=None), workflow(identifier=3)]
        self.state["responses"][f"actions/runs?head_sha={'a' * 40}&per_page=100"] = [{"total_count": 3, "workflow_runs": runs}]
        self.assertEqual(self.observe()["ci"], "success")
        runs.append(workflow(identifier=4, prs=[7], status="queued", conclusion=None))
        self.state["responses"][f"actions/runs?head_sha={'a' * 40}&per_page=100"][0]["total_count"] = 4
        self.assertEqual(self.observe()["ci"], "in_flight")

    def test_head_change_discards_all_old_head_evidence(self):
        changed = copy.deepcopy(self.pr)
        changed["head"]["sha"] = "c" * 40
        self.state["pr"] = [self.pr, changed]
        with self.assertRaisesRegex(SUPERVISOR.ObservationError, "changed during ancestry"):
            self.observe()

    def test_incomplete_and_malformed_inventories_are_unknown(self):
        endpoint = f"commits/{'a' * 40}/check-runs?per_page=100"
        for pages in ([], [{"total_count": 2, "check_runs": [check()]}], [{"check_runs": None}], [{}]):
            with self.subTest(pages=pages):
                self.state["responses"][endpoint] = pages
                with self.assertRaises(SUPERVISOR.ObservationError):
                    self.observe()

    def test_own_agent_reply_is_silent_but_same_login_human_and_review_are_not(self):
        own = {"id": 1, "user": {"login": "owner"}, "updated_at": "now",
               "body": "Reply\n---\nModel: model\nHarness: Omp 19.1.1\nSession: session-a"}
        human = {**own, "id": 2, "body": "Keep this on hold"}
        peer = {**own, "id": 3, "body": own["body"].replace("session-a", "session-b")}
        self.state["responses"]["issues/7/comments?per_page=100"] = [[own, human, peer]]
        self.state["responses"]["pulls/7/reviews?per_page=100"] = [[{**own, "state": "CHANGES_REQUESTED"}]]
        feedback = self.observe()["feedback"]
        self.assertEqual([(item[0], item[1]) for item in feedback],
            [("issues/7/comments", 2), ("issues/7/comments", 3), ("pulls/7/reviews", 1)])

    def test_masked_currency_uses_ancestry(self):
        endpoint = f"compare/{'b' * 40}...{'a' * 40}"
        for status in ("behind", "draft", "blocked", "unknown", None):
            self.pr["mergeable_state"] = status
            self.assertEqual(self.observe()["currency"], "current")
            self.state["responses"][endpoint] = {"merge_base_commit": {"sha": "c" * 40}, "behind_by": 1}
            self.assertEqual(self.observe()["currency"], "update_candidate")
            self.state["responses"][endpoint] = {"merge_base_commit": {"sha": "b" * 40}, "behind_by": 0}

    def test_inconsistent_comparison_is_unknown(self):
        self.state["responses"][f"compare/{'b' * 40}...{'a' * 40}"] = {
            "merge_base_commit": {"sha": "b" * 40}, "behind_by": 1}
        with self.assertRaisesRegex(SUPERVISOR.ObservationError, "inconsistent"):
            self.observe()

    def test_currency_uses_full_sha256_ids_and_rejects_mixed_width(self):
        from unittest.mock import patch
        source = SUPERVISOR.GitHub("enterprise.example", "example/project", 7, "owner")
        pr = copy.deepcopy(self.pr)
        pr["head"]["sha"] = "A" * 64
        pr["base"]["sha"] = "B" * 64
        branch = {"commit": {"sha": "D" * 64}}
        endpoint = f"compare/{'D' * 64}...{'A' * 64}"
        for comparison, expected in (
            ({"merge_base_commit": {"sha": "D" * 64}, "behind_by": 0}, "current"),
            ({"merge_base_commit": {"sha": "C" * 64}, "behind_by": 2}, "update_candidate"),
        ):
            with self.subTest(comparison=comparison), patch.object(
                    source, "api", side_effect=[pr, branch, comparison, pr, branch]) as api:
                result = source.observe_currency()
                self.assertEqual((result["currency"], result["head"], result["base_sha"]),
                                 (expected, "A" * 64, "D" * 64))
                self.assertEqual([call.args[0] for call in api.call_args_list],
                                 ["pulls/7", "branches/release", endpoint, "pulls/7", "branches/release"])
        mixed = {"merge_base_commit": {"sha": "c" * 40}, "behind_by": 1}
        with patch.object(source, "api", side_effect=[pr, branch, mixed]):
            with self.assertRaises(SUPERVISOR.ObservationError):
                source.observe_currency()
        for comparison in ({}, {"merge_base_commit": {"sha": "D" * 64}, "behind_by": True},
                           {"merge_base_commit": {"sha": "C" * 64}, "behind_by": 0}):
            with self.subTest(invalid_comparison=comparison), patch.object(
                    source, "api", side_effect=[pr, branch, comparison]):
                with self.assertRaises(SUPERVISOR.ObservationError):
                    source.observe_currency()
        for invalid in ({}, {"commit": {"sha": "invalid"}}, SUPERVISOR.ObservationError("denied")):
            with self.subTest(invalid_branch=invalid), patch.object(source, "api", side_effect=[pr, invalid]):
                with self.assertRaises(SUPERVISOR.ObservationError):
                    source.observe_currency()

    def test_currency_rejects_wrong_width_and_changed_long_sha_suffix(self):
        from unittest.mock import patch
        source = SUPERVISOR.GitHub("enterprise.example", "example/project", 7, "owner")
        pr = copy.deepcopy(self.pr)
        pr["head"]["sha"] = "a" * 64
        pr["base"]["sha"] = "b" * 64
        branch = {"commit": {"sha": "d" * 64}}
        comparison = {"merge_base_commit": {"sha": "c" * 64}, "behind_by": 1}
        changed = copy.deepcopy(pr)
        changed["head"]["sha"] = "a" * 40 + "c" * 24
        with patch.object(source, "api", side_effect=[pr, branch, comparison, changed]):
            with self.assertRaisesRegex(SUPERVISOR.ObservationError, "changed"):
                source.observe_currency()
        pr["head"]["sha"] = "a" * 41
        with patch.object(source, "api", side_effect=[pr]):
            with self.assertRaises(SUPERVISOR.ObservationError):
                source.observe_currency()

    def test_sha256_strict_watch_validates_ci_on_the_full_head(self):
        self.prepare_watch(width=64)
        run = self.watch()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        observed = json.loads(run.stdout)
        self.assertEqual((observed["head"], observed["base_sha"], observed["ci"]),
                         ("a" * 64, "b" * 64, "success"))
        calls = json.loads(self.fixture.read_text())["calls"]
        self.assertTrue(any(call[-1].endswith(f"/compare/{'b' * 64}...{'a' * 64}") for call in calls))

    def test_strict_watch_rejects_mixed_width_ancestry(self):
        self.prepare_watch(width=64)
        self.state["responses"][f"compare/{'b' * 64}...{'a' * 64}"]["base_commit"]["sha"] = "b" * 40
        self.assert_watch_unavailable(self.watch(), "evidence changed")

    def test_currency_detects_movement_and_encodes_base_ref(self):
        from unittest.mock import patch
        source = SUPERVISOR.GitHub("enterprise.example", "example/project", 7, "owner")
        branch = {"commit": {"sha": "b" * 40}}
        comparison = {"merge_base_commit": {"sha": "b" * 40}, "behind_by": 0}
        for field, value in (("head", {"sha": "c" * 40}), ("base", {"ref": "other", "sha": "b" * 40}), ("state", "closed")):
            changed = copy.deepcopy(self.pr)
            changed[field] = value
            with self.subTest(field=field), patch.object(source, "api", side_effect=[self.pr, branch, comparison, changed]):
                with self.assertRaisesRegex(SUPERVISOR.ObservationError, "changed"):
                    source.observe_currency()
        with patch.object(source, "api", side_effect=[self.pr, branch, comparison, self.pr, {"commit": {"sha": "d" * 40}}]):
            with self.assertRaisesRegex(SUPERVISOR.ObservationError, "changed"):
                source.observe_currency()
        for invalid in ({}, {"commit": {"sha": "invalid"}}, SUPERVISOR.ObservationError("denied")):
            with self.subTest(final_branch=invalid), patch.object(source, "api", side_effect=[self.pr, branch, comparison, self.pr, invalid]):
                with self.assertRaises(SUPERVISOR.ObservationError):
                    source.observe_currency()
        identical = copy.deepcopy(self.pr)
        identical["head"]["sha"] = identical["base"]["sha"]
        identical["base"]["ref"] = "release/stable"
        with patch.object(source, "api", side_effect=[identical, branch, comparison, identical, branch]) as api:
            self.assertEqual(source.observe_currency()["currency"], "current")
            self.assertEqual(api.call_args_list[1].args[0], "branches/release%2Fstable")

    def test_full_observation_returns_live_tip_when_pinned_sha_differs(self):
        self.state["responses"]["branches/release"] = {"commit": {"sha": "d" * 40}}
        self.state["responses"][f"compare/{'d' * 40}...{'a' * 40}"] = {
            "merge_base_commit": {"sha": "c" * 40}, "behind_by": 1}
        result = self.observe()
        self.assertEqual((result["base_sha"], result["currency"]), ("d" * 40, "update_candidate"))
        calls = json.loads(self.fixture.read_text())["calls"]
        self.assertFalse(any(f"compare/{'b' * 40}..." in call[-1] for call in calls))

    def test_cli_registers_and_observes_without_installation_or_wakes(self):
        self.fixture.write_text(json.dumps(self.state))
        context = self.base / "context.json"
        context.write_text(json.dumps({"issue": 1038, "session": "session-a", "branch": "task"}))
        prefix = [sys.executable, str(SCRIPT), "--database", str(self.base / "cli.sqlite")]
        subprocess.run(prefix + ["register", "--host", "enterprise.example", "--repository", "example/project",
            "--number", "7", "--owner", "owner", "--context", str(context)], check=True, capture_output=True,
            env=self.environment, text=True)
        run = subprocess.run(prefix + ["reconcile"], check=True, capture_output=True, env=self.environment, text=True)
        rows = json.loads(run.stdout)
        self.assertEqual(rows[0]["mode"], "shadow")
        self.assertEqual(json.loads(rows[0]["observed"])["ci"], "success")
        self.assertEqual(len(json.loads(self.fixture.read_text())["calls"]), 14)
        repeated = subprocess.run(prefix + ["reconcile"], check=True, capture_output=True, env=self.environment, text=True)
        self.assertEqual(json.loads(repeated.stdout), [])

    def test_review_thread_state_is_read_through_all_pages(self):
        def page(identifier, resolved, more):
            return {"data":{"repository":{"pullRequest":{"reviewThreads":{
                "nodes":[{"id":identifier,"isResolved":resolved,"isOutdated":False}],
                "pageInfo":{"hasNextPage":more,"endCursor":"cursor" if more else None}}}}}}
        self.state["threads"] = [page("thread-a", False, True), page("thread-b", True, False)]
        observed = self.observe()
        self.assertIn(["threads", "thread-a", False, False], observed["feedback"])
        self.assertIn(["threads", "thread-b", True, False], observed["feedback"])
        self.state["threads"] = [page("thread-a", False, True)]
        with self.assertRaisesRegex(SUPERVISOR.ObservationError, "pagination"):
            self.observe()

    def test_new_failure_wakes_owner_while_other_workflow_stays_in_flight(self):
        self.state["responses"][f"commits/{'a' * 40}/check-runs?per_page=100"] = [
            {"total_count":1,"check_runs":[check(conclusion="failure")]}]
        self.state["responses"][f"actions/runs?head_sha={'a' * 40}&per_page=100"] = [
            {"total_count":1,"workflow_runs":[workflow(status="in_progress",conclusion=None)]}]
        observed = self.observe()
        self.assertEqual(observed["ci"], "in_flight")
        proposal = SUPERVISOR.plan(snapshot(ci="in_flight", failures=[]), observed)
        self.assertIn("ci_failure", proposal["reasons"])
        self.assertEqual(proposal["next_action"], "diagnose_ci")

    def test_boolean_inventory_count_is_not_passing_evidence(self):
        self.state["responses"][f"commits/{'a' * 40}/check-runs?per_page=100"] = [
            {"total_count":True,"check_runs":[check()]}]
        with self.assertRaises(SUPERVISOR.ObservationError):
            self.observe()

    def test_watch_cli_reports_exact_pr_evidence_without_opening_a_ledger(self):
        self.prepare_watch()
        self.pr["comments"] = 1
        comment = "private review content"
        responses = self.state["responses"]
        responses["issues/7/comments?per_page=100"] = [[
            {"id": 10, "updated_at": self.timestamp, "body": comment}]]
        responses["pulls/7/reviews?per_page=100"] = [[
            {"id": 20, "submitted_at": self.timestamp, "state": "COMMENTED", "body": ""}]]
        self.state["threads"] = [
            self.thread_page([{"id": "thread_B", "isResolved": True, "isOutdated": False}], 2, "cursor"),
            self.thread_page([{"id": "thread_A", "isResolved": False, "isOutdated": True}], 2)]
        old_check = {**self.check, "id": 2, "conclusion": "failure"}
        responses[self.all_checks] = [{"total_count": 2, "check_runs": [old_check]},
                                     {"total_count": 2, "check_runs": [self.check]}]
        responses[f"{self.ref}/statuses?per_page=100"] = [[
            {"id": 30, "context": "external", "state": "error"}], [
            {"id": 31, "context": "external", "state": "success"}]]
        current = {**workflow(identifier=41, attempt=3, status="in_progress", conclusion=None),
                   "pull_requests": [{"id": 723, "number": 7}]}
        excluded = {**workflow(identifier=42), "pull_requests": [{"id": 930, "number": 7}]}
        responses[self.workflow_endpoint] = [{"total_count": 2, "workflow_runs": [excluded, current]}]
        responses["actions/runs/41/attempts/1"] = workflow(identifier=41, conclusion="failure")
        responses["actions/runs/41/attempts/2"] = workflow(identifier=41, attempt=2)
        database = self.base / "unexpected.sqlite"
        run = self.watch(database=database)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertFalse(database.exists())
        self.assertNotIn(comment, run.stdout)
        observed = json.loads(run.stdout)
        self.assertEqual(observed, {
            "identity": "enterprise.example/example/project/7", "head": "a" * 40,
            "base": "release", "base_sha": "b" * 40, "state": "OPEN", "currency": "current",
            "ancestry": {"merge_base_sha": "b" * 40, "behind_by": 0}, "ci": "in_flight",
            "inventory": {"checks": [[1, "completed", "success"], [2, "completed", "failure"]],
                          "statuses": [[30, "external", "error"], [31, "external", "success"]],
                          "workflows": [[41, 1, "completed", "failure"], [41, 2, "completed", "success"],
                                        [41, 3, "in_progress", None]]},
            "failures": [],
            "metadata": {"draft": False, "labels": ["alpha", "zeta"], "reviewers": ["ada"], "teams": ["reviewers"]},
            "feedback": [["issues/7/comments", 10, self.timestamp, None, hashlib.sha256(comment.encode()).hexdigest()],
                         ["pulls/7/reviews", 20, self.timestamp, "COMMENTED", hashlib.sha256(b"").hexdigest()],
                         ["threads", "thread_A", False, True], ["threads", "thread_B", True, False]]})

    def test_watch_reports_current_failures_even_with_running_ci(self):
        self.prepare_watch()
        self.check["conclusion"] = "failure"
        self.state["responses"][self.workflow_endpoint] = [{"total_count": 1, "workflow_runs": [
            workflow(identifier=41, status="queued", conclusion=None)]}]
        run = self.watch()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        evidence = json.loads(run.stdout)
        self.assertEqual(evidence["ci"], "in_flight")
        self.assertEqual(evidence["failures"], ["run:1:0:failure"])

    def test_watch_ignores_superseded_cancelled_workflow_and_job_runs(self):
        self.prepare_watch()
        responses = self.state["responses"]
        old_run = workflow(51248875903, workflow_id=373937314, suite=138467079869,
                           conclusion="cancelled", prs=[7])
        old_run["pull_requests"] = [{"id": 723, "number": 7}]
        new_run = workflow(51248892071, workflow_id=373937314, suite=138467126303, prs=[7])
        new_run["pull_requests"] = [{"id": 723, "number": 7}]
        ci_run = workflow(51248875870, workflow_id=351469889, suite=138467079777, prs=[7])
        ci_run["pull_requests"] = [{"id": 723, "number": 7}]
        responses[self.workflow_endpoint] = [{"total_count": 3, "workflow_runs": [old_run, new_run, ci_run]}]
        old_job = {**self.check, "id": 158303077477, "conclusion": "cancelled", "check_suite": {"id": 138467079869}}
        new_job = {**self.check, "id": 158303159290, "check_suite": {"id": 138467126303}}
        checks_job = {**self.check, "id": 158303076942, "check_suite": {"id": 138467079777}}
        all_jobs = [new_job, old_job, checks_job]
        latest_jobs = [new_job, old_job, checks_job]
        responses[self.all_checks] = [{"total_count": 3, "check_runs": all_jobs}]
        responses[f"{self.ref}/check-runs?per_page=100"] = [{"total_count": 3, "check_runs": latest_jobs}]
        responses[f"{self.ref}/check-suites?per_page=100"] = [{
            "total_count": 3, "check_suites": [{"id": s, "head_sha": "a" * 40}
                                                for s in (138467079869, 138467126303, 138467079777)]}]
        run = self.watch()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        evidence = json.loads(run.stdout)
        self.assertEqual(evidence["ci"], "success")
        self.assertEqual(evidence["failures"], [])
        proposal = SUPERVISOR.plan(None, evidence)
        self.assertEqual(proposal["next_action"], "owner_gate")
        self.assertNotIn("ci_failure", proposal["reasons"])

    def test_watch_rejects_missing_metadata_and_truncated_feedback(self):
        self.prepare_watch()
        teams = self.pr.pop("requested_teams")
        self.assert_watch_unavailable(self.watch(), "invalid evidence")
        self.pr["requested_teams"] = teams
        requested = self.state["responses"]["pulls/7/requested_reviewers"]
        requested["teams"] = []
        self.assert_watch_unavailable(self.watch(), "evidence changed")
        requested["teams"] = teams
        self.pr["comments"] = 1
        self.assert_watch_unavailable(self.watch(), "evidence unavailable")
        self.pr["comments"] = 0
        self.state["threads"] = [self.thread_page([], 1)]
        self.assert_watch_unavailable(self.watch(), "evidence unavailable")

    def test_watch_rejects_overlapping_check_pages_even_if_counts_match(self):
        self.prepare_watch()
        self.state["responses"][self.all_checks] = [
            {"total_count": 2, "check_runs": [self.check]}, {"total_count": 2, "check_runs": [self.check]}]
        self.assert_watch_unavailable(self.watch(), "invalid evidence")

    def test_watch_rejects_different_identity_or_live_base_after_inventory(self):
        self.prepare_watch()
        changed = copy.deepcopy(self.pr)
        changed["id"] += 1
        self.state["pr"] = [self.pr, changed]
        self.assert_watch_unavailable(self.watch(), "evidence changed")
        self.state["pr"] = [self.pr]
        branch = self.state["responses"]["branches/release"]
        self.state["sequences"] = {"/repos/example/project/branches/release": [
            branch, {**branch, "commit": {"sha": "d" * 40}}]}
        self.assert_watch_unavailable(self.watch(), "evidence changed")

    def test_watch_conflict_preserves_feedback_without_comparing_ancestry(self):
        self.prepare_watch()
        self.pr.update(mergeable=False, mergeable_state="dirty")
        self.state["threads"] = [
            self.thread_page([{"id": "thread_A", "isResolved": False, "isOutdated": False}], 1)]
        run = self.watch()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        snapshot = json.loads(run.stdout)
        self.assertEqual((snapshot["currency"], snapshot["ancestry"], snapshot["ci"]),
                         ("conflict", None, "success"))
        self.assertEqual(snapshot["feedback"], [["threads", "thread_A", False, False]])
        self.assertFalse(any("/compare/" in call[-1] for call in json.loads(self.fixture.read_text())["calls"]))

    def test_watch_checks_identity_after_slow_workflow_attempt_settles(self):
        self.prepare_watch()
        self.state["responses"][self.workflow_endpoint] = [
            {"total_count": 1, "workflow_runs": [workflow(identifier=41, attempt=2)]}]
        self.state["responses"]["actions/runs/41/attempts/1"] = workflow(identifier=41)
        attempt = "/repos/example/project/actions/runs/41/attempts/1"
        self.state["delays"] = {attempt: 0.2}
        changed = copy.deepcopy(self.pr)
        changed["head"]["sha"] = "d" * 40
        self.state["pr_after"] = {attempt: changed}
        self.assert_watch_unavailable(self.watch(), "evidence changed")

    def test_watch_rejects_partial_pages_and_rate_limited_read(self):
        self.prepare_watch()
        self.state["threads"] = [self.thread_page(
            [{"id": "thread_A", "isOutdated": False, "isResolved": False}], 2, "cursor")]
        self.assert_watch_unavailable(self.watch(), "evidence unavailable")
        self.state["threads"] = [self.thread_page([], 0)]
        route = f"/repos/example/project/{self.all_checks}"
        self.state["rate_limits"] = [route]
        self.assert_watch_unavailable(self.watch(), "evidence unavailable")
        calls = json.loads(self.fixture.read_text())["calls"]
        self.assertEqual(sum(call[-1] == route for call in calls), 1)

    def test_watch_times_out_across_reads_that_fit_individual_timeouts(self):
        self.prepare_watch()
        # This PR endpoint is read twice. No individual read needs two seconds,
        # but PR -> thread evidence -> final PR cannot settle inside that budget.
        self.state["delays"] = {"/repos/example/project/pulls/7": 0.8, "graphql": 0.8}
        self.assert_watch_unavailable(self.watch(budget=2), "evidence unavailable")

    def test_slow_ancestry_read_does_not_block_independent_check_inventory(self):
        self.prepare_watch()
        self.fixture.write_text(json.dumps(self.state))
        from unittest.mock import patch
        source = SUPERVISOR.GitHub("enterprise.example", "example/project", 7, "")
        read = source._read_json
        check_available = Event()

        def wait_for_check(command, deadline):
            if "/compare/" in command[-1]:
                self.assertTrue(check_available.wait(4), "the check inventory waited for ancestry")
            result = read(command, deadline)
            if command[-1].endswith("/" + self.all_checks):
                check_available.set()
            return result

        with patch.dict(os.environ, self.environment, clear=True), patch.object(
                source, "_read_json", new=wait_for_check):
            snapshot = source.observe(watch=True)
        self.assertEqual((snapshot["currency"], snapshot["ci"]), ("current", "success"))

    def test_watch_rejects_unavailable_workflow_attempt_without_raw_diagnostics(self):
        self.prepare_watch()
        self.state["responses"][self.workflow_endpoint] = [
            {"total_count": 1, "workflow_runs": [workflow(identifier=41, attempt=2)]}]
        self.state["errors"] = ["/repos/example/project/actions/runs/41/attempts/1"]
        run = self.watch()
        self.assert_watch_unavailable(run, "evidence unavailable")
        self.assertNotIn("private server response", run.stderr)
        self.assertNotIn("private process output", run.stderr)


if __name__ == "__main__":
    unittest.main()
