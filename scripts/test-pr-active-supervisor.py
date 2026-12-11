#!/usr/bin/env python3
"""Exercise active PR authority, fresh work acknowledgment and migration offline."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import copy
import fcntl
import importlib.util
import json
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("pr_active_supervisor", ROOT / "scripts/pr-active-supervisor.py")
ACTIVE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ACTIVE)
SERVICE_CONTROL = ACTIVE.service_control


def snapshot(**changes):
    """Provide an exact current-head authoritative inventory for fixture traces."""
    result = {"head": "a" * 40, "base": "release", "base_sha": "b" * 40,
              "state": "OPEN", "ci": "success", "currency": "current", "feedback": [],
              "inventory": {"checks": [[1, "completed", "success"]], "statuses": [], "workflows": []}}
    result.update(changes)
    return result


class Source:
    """Record consumer operations and advance a deterministic authoritative trace."""

    def __init__(self, *states, currency_states=None):
        self.states = list(states or [snapshot()])
        self.currency_states = list(currency_states if currency_states is not None else self.states)
        self.reads = 0
        self.updates = []

    @staticmethod
    def next_state(states):
        value = states.pop(0) if len(states) > 1 else states[0]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)

    def observe_currency(self):
        return self.next_state(self.currency_states)

    def observe(self):
        self.reads += 1
        return self.next_state(self.states)

    def update(self, head):
        self.updates.append(head)


class ActiveFixture(unittest.TestCase):
    """Provide an isolated store, registered task worktree and held controller lease."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "supervisor.sqlite"
        self.now = 0
        self.actor = ACTIVE.ActiveSupervisor(self.path, clock=lambda: self.now)
        self.addCleanup(self.actor.close)
        primary = Path(self.temporary.name) / "repository"
        self.worktree = Path(self.temporary.name) / "task"
        subprocess.run(["git", "init", "--initial-branch=master", str(primary)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(primary), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "--allow-empty", "-m", "Fixture"],
                       check=True, capture_output=True)
        subprocess.run(["git", "-C", str(primary), "worktree", "add", "-b", "task", str(self.worktree)],
                       check=True, capture_output=True)
        self.context = {"session": "owner", "worktree": str(self.worktree), "branch": "task", "task": "issue://7"}
        self.key = self.actor.register("github.com", "example/project", 7, "author", self.context)["identity"]
        self.host_lock = open(str(self.path) + ".actor-lock", "r+")
        fcntl.flock(self.host_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(self.host_lock.close)
        control = patch.object(ACTIVE, "service_control", return_value=None)
        control.start()
        self.addCleanup(control.stop)

    def authorized(self, direction):
        """Record the operator handoff authorization a route change requires; keep an in-progress one."""
        try:
            self.actor.authorize_handoff(self.key, direction, f"fixture {direction} handoff")
        except ValueError:
            pass
        return self.actor

    def activate(self, source=None):
        source = source or Source()
        with patch.object(self.actor, "source", return_value=source):
            return self.authorized("active").transfer(self.key, ["keep-current-7"], [], process_control=lambda *_args: None)

    def admit(self, running=True):
        # The owner's turn start records the running admission before any tool runs.
        self.actor.db.execute("UPDATE deliveries SET status='admitted',admission='delivery-token',running=?",
                              ("delivery-token" if running else None,))
        return self.actor.inbox.get(self.key)

    def owner_request(self, session="owner", parent=None):
        """Persist real session headers so rebind cannot pass with a substituted owner."""
        agent = {"kind": "sub", "id": "Child", "name": "Child", "parentId": "Main"} if parent else {
            "kind": "main", "id": "Main", "name": "Main"}
        session_file = Path(self.temporary.name) / f"{session}.jsonl"
        session_file.write_text(json.dumps({"type": "session", "id": session,
                                           **({"parentSession": parent} if parent else {})}) + "\n")
        values = (session, str(session_file), str(self.worktree), "old-provider", "old-model", "low",
                  f"process-{session}", 0, "oauth", json.dumps(agent))
        self.actor.db.execute("INSERT INTO owners VALUES (?,?,?,?,?,?,?,?,?,?)", values)
        return {"session": session, "target": "owner", "file": str(session_file), "agent": agent,
                "process": f"process-{session}", "cwd": str(self.worktree), "provider": "new-provider",
                "model": "new-model", "effort": "high", "authentication": "api-key"}


class ActiveTests(ActiveFixture):
    def test_rebind_updates_only_execution_metadata_and_preserves_hold(self):
        request = self.owner_request()
        self.actor.control(self.key, "hold", "owner hold")
        before = self.actor.status(self.key)
        result = self.actor.rebind(self.key, request, "deliberate route change")
        self.assertEqual(result["held"], "owner hold")
        self.assertEqual(result["authority"], before["authority"])
        self.assertEqual(result["delivery"], before["delivery"])
        context = json.loads(result["context"])
        self.assertEqual(context["session"], "owner")
        self.assertEqual(context["task"], "issue://7")
        owner = dict(self.actor.db.execute("SELECT * FROM owners").fetchone())
        for field in ("provider", "model", "effort", "authentication", "cwd"):
            self.assertEqual(owner[field], request[field])
        self.assertEqual(self.actor.db.execute("SELECT reason FROM owner_rebindings").fetchone()[0],
                         "deliberate route change")

    def test_rebind_rejects_owner_agent_process_session_and_worktree_substitution(self):
        request = self.owner_request()
        other = Path(self.temporary.name) / "other-task"
        subprocess.run(["git", "-C", str(self.worktree), "worktree", "add", "-b", "other", str(other)],
                       check=True, capture_output=True)
        original = self.actor.status(self.key)
        for changes in ({"target": "other"}, {"session": "other"}, {"process": "another-process"},
                        {"agent": {**request["agent"], "id": "Other"}}, {"cwd": str(other)},
                        {"authentication": ""}, {"file": str(other / "session.jsonl")}):
            with self.subTest(changes=changes), self.assertRaises((ValueError, subprocess.CalledProcessError)):
                self.actor.rebind(self.key, {**request, **changes}, "invalid replacement")
            self.assertEqual(self.actor.status(self.key), original)
        Path(request["file"]).write_text('{"type":"session","id":"substituted"}\n')
        with self.assertRaisesRegex(ValueError, "persisted session identity"):
            self.actor.rebind(self.key, request, "invalid header")

    def test_rebind_accepts_only_the_same_explicitly_moved_registered_worktree(self):
        request = self.owner_request()
        moved = self.worktree.with_name("moved task")
        subprocess.run(["git", "-C", str(self.worktree), "worktree", "move", str(self.worktree), str(moved)],
                       check=True, capture_output=True)
        result = self.actor.rebind(self.key, {**request, "cwd": str(moved)}, "task worktree moved")
        self.assertEqual(json.loads(result["context"])["worktree"], str(moved))
        self.assertEqual(self.actor.db.execute("SELECT cwd FROM owners").fetchone()[0], str(moved))

    def test_parent_carrier_rebind_verifies_chain_without_changing_child_route(self):
        parent = self.owner_request("parent")
        child = self.owner_request(parent=parent["file"])
        before_child = dict(self.actor.db.execute("SELECT * FROM owners WHERE session='owner'").fetchone())
        self.actor.rebind(self.key, parent, "parent route changed")
        self.assertEqual(dict(self.actor.db.execute("SELECT * FROM owners WHERE session='owner'").fetchone()), before_child)
        wrong = {**child["agent"], "parentId": "Other"}
        self.actor.db.execute("UPDATE owners SET agent=? WHERE session='owner'", (json.dumps(wrong),))
        with self.assertRaisesRegex(ValueError, "parent/child binding"):
            self.actor.rebind(self.key, parent, "wrong parent")

    def test_rebind_cannot_clear_a_stop_and_requires_a_reason(self):
        request = self.owner_request()
        with self.assertRaisesRegex(ValueError, "nonempty rebind reason"):
            self.actor.rebind(self.key, request, " ")
        self.actor.control(self.key, "stop", "owner stop")
        before = self.actor.status(self.key)
        with self.assertRaisesRegex(ValueError, "stopped PR"):
            self.actor.rebind(self.key, request, "route changed after stop")
        self.assertEqual(self.actor.status(self.key), before)

    def test_rebind_collects_evidence_before_the_short_write_transaction(self):
        request = self.owner_request()
        original = self.actor.worktree_evidence
        def evidence(path, branch):
            other = sqlite3.connect(self.path, timeout=0, isolation_level=None)
            try:
                other.execute("BEGIN IMMEDIATE")
                other.execute("UPDATE records SET next_due=next_due WHERE identity=?", (self.key,))
                other.execute("COMMIT")
            finally:
                other.close()
            return original(path, branch)
        with patch.object(self.actor, "worktree_evidence", side_effect=evidence):
            self.actor.rebind(self.key, request, "short write transaction")
        self.assertEqual(self.actor.db.execute("SELECT provider FROM owners").fetchone()[0], "new-provider")

    def test_rebind_fails_when_a_stop_changes_before_the_final_write(self):
        request = self.owner_request()
        original = self.actor.worktree_evidence
        def evidence(path, branch):
            other = sqlite3.connect(self.path, timeout=0, isolation_level=None)
            try:
                other.execute("BEGIN IMMEDIATE")
                other.execute("UPDATE records SET stopped='concurrent stop' WHERE identity=?", (self.key,))
                other.execute("COMMIT")
            finally:
                other.close()
            return original(path, branch)
        before = self.actor.status(self.key)
        with patch.object(self.actor, "worktree_evidence", side_effect=evidence):
            with self.assertRaisesRegex(ValueError, "changed before commit"):
                self.actor.rebind(self.key, request, "fenced commit")
        self.assertEqual(self.actor.status(self.key)["context"], before["context"])
        self.assertEqual(self.actor.db.execute("SELECT provider FROM owners").fetchone()[0], "old-provider")

    def test_transfer_without_a_running_lifecycle_host_keeps_old_authority(self):
        fcntl.flock(self.host_lock, fcntl.LOCK_UN)
        with self.assertRaisesRegex(RuntimeError, "controller is unavailable"):
            self.authorized("active").transfer(self.key, ["old-service"], [], lambda *_args: self.fail("must not stop old service"))
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "shadow")

    def test_shadow_is_read_only_and_never_delivers(self):
        source = Source(snapshot(currency="update_candidate"))
        result = self.actor.reconcile(self.key, source)
        self.assertEqual(source.updates, [])
        self.assertIsNone(result["delivery"])
        self.assertEqual(result["authority"]["state"], "shadow")

    def test_stale_branch_updates_even_when_ci_is_in_flight_or_unregistered(self):
        self.activate()
        for ci in ("in_flight", "unregistered"):
            with self.subTest(ci=ci):
                old = snapshot(currency="update_candidate", ci=ci)
                new = snapshot(head="c" * 40, ci=ci)
                source = Source(new, currency_states=[old, old, new])
                self.actor.db.execute("UPDATE authorities SET update_head=NULL,update_started=NULL")
                result = self.actor.reconcile(self.key, source)
                self.assertEqual(source.updates, [old["head"]])
                self.assertEqual(json.loads(result["observed"])["ci"], ci)

    def test_update_proceeds_when_inventory_is_denied(self):
        self.activate()
        old = snapshot(currency="update_candidate")
        new = snapshot(head="c" * 40, ci="unregistered")
        source = Source(ACTIVE.SHADOW.ObservationError("CI inventory denied"),
                        currency_states=[old, old, new])
        result = self.actor.reconcile(self.key, source)
        self.assertEqual(source.updates, [old["head"]])
        self.assertIn("CI inventory denied", result["degraded"])

    def test_reread_before_and_after_server_update_discards_old_head(self):
        self.activate()
        old = snapshot(currency="update_candidate")
        new = snapshot(head="c" * 40, ci="unregistered")
        source = Source(new, currency_states=[old, old, new])
        result = self.actor.reconcile(self.key, source)
        self.assertEqual(source.reads, 1)
        self.assertEqual(source.updates, [old["head"]])
        self.assertEqual(json.loads(result["observed"])["head"], new["head"])
        self.assertEqual(json.loads(result["delivery"]["payload"])["observed"]["ci"], "unregistered")

    def test_moved_head_base_or_conflict_prevents_update(self):
        self.activate()
        for latest in (snapshot(head="d" * 40), snapshot(base_sha="d" * 40, currency="update_candidate"),
                       snapshot(currency="conflict")):
            with self.subTest(latest=latest):
                source = Source(latest, currency_states=[snapshot(currency="update_candidate"), latest])
                self.actor.db.execute("UPDATE authorities SET update_head=NULL,update_started=NULL")
                self.actor.reconcile(self.key, source)
                self.assertEqual(source.updates, [])

    def test_accepted_asynchronous_update_is_not_submitted_twice(self):
        self.activate()
        old = snapshot(currency="update_candidate")
        source = Source(old)
        self.actor.reconcile(self.key, source)
        self.now = 120
        self.actor.reconcile(self.key, source)
        self.assertEqual(source.updates, [old["head"]])
        self.now = 241
        result = self.actor.reconcile(self.key, source)
        self.assertIn("has not settled", result["degraded"])
        self.assertEqual(source.updates, [old["head"]])

    def test_unchanged_observations_and_duplicate_hints_never_replay_received_work(self):
        self.activate()
        source = Source()
        self.actor.reconcile(self.key, source)
        delivery = self.admit()
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", source)
        self.assertTrue(result["acknowledged"])
        for _ in range(20):
            self.actor.hint(self.key)
        self.now = 120
        result = self.actor.reconcile(self.key, source)
        self.assertEqual(result["generation"], delivery["generation"])
        self.assertEqual(result["delivery"]["status"], "received")
        self.assertEqual(source.reads, 3)

    def test_hint_deadline_is_separate_and_real_periodic_outage_is_retained(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.now = 10
        self.actor.hint(self.key)
        self.assertEqual(self.actor.status(self.key)["next_due"], 120)
        self.assertEqual(self.actor.due(), [self.key])
        self.actor.reconcile(self.key, Source())
        self.assertEqual(self.actor.due(), [])
        self.now = 131
        record = self.actor.reconcile(self.key, Source())
        self.assertIn("supervision_gap", json.loads(record["proposal"])["reasons"])
        self.assertEqual(record["gap_start"], 130)

    def test_rollback_then_retransfer_reactivates_fenced_delivery(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        stale = self.admit(running=False)
        with patch.object(self.actor, "source", return_value=Source()):
            self.authorized("shadow").rollback(self.key, lambda *_args: None)
            self.authorized("active").transfer(self.key, ["keep-current-7"], [], lambda *_args: None)
        self.actor.reconcile(self.key, Source())
        renewed = self.actor.inbox.get(self.key)
        self.assertEqual(renewed["status"], "pending")
        self.assertGreater(renewed["fence"], stale["fence"])
        self.assertFalse(self.actor.acknowledge(self.key, stale["generation"], stale["fence"],
                                              stale["admission"], Source())["acknowledged"])

    def test_acknowledgment_performs_a_fresh_read_and_persists_evidence(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        source = Source()
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", source)
        self.assertEqual(source.reads, 1)
        self.assertTrue(result["acknowledged"])
        self.assertEqual(self.actor.status(self.key)["authority"]["acknowledged"], delivery["generation"])
        self.assertEqual(json.loads(self.actor.status(self.key)["authority"]["ack_evidence"])["head"], result["head"])
        pinned = self.actor.accepted_observation(self.key, result["observationId"])
        self.assertEqual(pinned["observed"], result["observed"])
        self.assertEqual(pinned["generation"], delivery["generation"])

    def test_changed_head_or_failed_read_cannot_acknowledge_old_work(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        changed = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                         Source(snapshot(head="c" * 40)))
        self.assertFalse(changed["acknowledged"])
        with self.assertRaises(ACTIVE.SHADOW.ObservationError):
            self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                   Source(ACTIVE.SHADOW.ObservationError("credentials unavailable")))
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "admitted")

    def timed(self, source):
        """Advance the clock during each fresh read so start and acceptance times differ."""
        observe = source.observe
        def read():
            self.now += 1
            return observe()
        source.observe = read
        return source

    def accepted_count(self):
        return self.actor.db.execute("SELECT COUNT(*) FROM accepted_observations").fetchone()[0]

    def test_accepted_observations_stay_pinned_after_polling_reacceptance_and_restart(self):
        self.activate()
        first_state = snapshot()
        second_state = snapshot(head="c" * 40, ci="pending",
                                inventory={"checks": [[2, "in_progress", None]], "statuses": [], "workflows": []})
        self.now = 10
        self.actor.reconcile(self.key, Source(first_state))
        delivery = self.admit()
        first = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                       self.timed(Source(first_state)))
        self.assertTrue(first["acknowledged"])
        self.now = 130
        self.actor.reconcile(self.key, Source(second_state))
        delivery = self.admit()
        self.assertGreater(delivery["generation"], first["generation"])
        second = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                        self.timed(Source(second_state)))
        self.assertTrue(second["acknowledged"])
        self.assertNotEqual(first["observationId"], second["observationId"])
        self.now = 260
        self.actor.reconcile(self.key, Source(second_state))
        self.actor.close()
        self.actor = ACTIVE.ActiveSupervisor(self.path, clock=lambda: self.now)
        self.addCleanup(self.actor.close)
        older = self.actor.accepted_observation(self.key, first["observationId"])
        self.assertEqual(older["observed"], first_state)
        self.assertEqual(older["generation"], first["generation"])
        self.assertEqual((older["observation_started"], older["accepted"]), (10, 11))
        newer = self.actor.accepted_observation(self.key, second["observationId"])
        self.assertEqual(newer["observed"], second_state)
        self.assertEqual((newer["observation_started"], newer["accepted"]), (130, 131))
        self.assertEqual(json.loads(self.actor.status(self.key)["authority"]["ack_evidence"]), second_state)

    def test_store_keeps_distinct_snapshots_of_one_generation_separately(self):
        self.activate()
        pending = snapshot(ci="pending")
        with self.actor.ledger.transaction():
            one = self.actor._accept_observation(self.key, 1, 4, 0, pending)
            two = self.actor._accept_observation(self.key, 1, 4, 0, snapshot())
        self.assertNotEqual(one, two)
        self.assertEqual(self.actor.accepted_observation(self.key, one)["observed"], pending)
        self.assertEqual(self.actor.accepted_observation(self.key, two)["observed"], snapshot())

    def test_observation_reference_cannot_resolve_under_another_pr_or_when_missing(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", Source())
        other = self.actor.register("github.com", "example/project", 8, "author", self.context)["identity"]
        self.assertIsNone(self.actor.accepted_observation(other, result["observationId"]))
        self.assertIsNone(self.actor.accepted_observation(self.key, result["observationId"] + 1))
        self.assertIsNotNone(self.actor.accepted_observation(self.key, result["observationId"]))

    def test_rejected_or_failed_fresh_reads_store_no_accepted_observation(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        arguments = (self.key, delivery["generation"], delivery["fence"], "delivery-token")
        self.assertFalse(self.actor.acknowledge(*arguments, Source(snapshot(head="c" * 40)))["acknowledged"])
        with self.assertRaises(ACTIVE.SHADOW.ObservationError):
            self.actor.acknowledge(*arguments, Source(ACTIVE.SHADOW.ObservationError("credentials unavailable")))
        source = Source()
        observe = source.observe
        def held_read():
            self.actor.control(self.key, "hold", "hold", timeout=0)
            return observe()
        source.observe = held_read
        self.assertFalse(self.actor.acknowledge(*arguments, source)["acknowledged"])
        self.assertEqual(self.accepted_count(), 0)
        self.assertIsNone(self.actor.inbox.get(self.key)["receipt"])

    def test_stop_atomically_fences_delivery_and_all_future_actions(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit(running=False)
        self.actor.control(self.key, "stop", "explicit user stop")
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "stopped")
        self.assertIsNone(self.actor.inbox.get(self.key)["admission"])
        source = Source(snapshot(currency="update_candidate"))
        self.actor.reconcile(self.key, source)
        self.assertEqual(source.reads, 0)
        self.assertFalse(self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", source)["acknowledged"])
        self.assertEqual(source.updates, [])

    def test_terminal_cleanup_is_atomic_with_observation(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        result = self.actor.reconcile(self.key, Source(snapshot(state="MERGED")))
        self.assertEqual(result["stopped"], "merged")
        self.assertEqual(result["delivery"]["status"], "stopped")
        self.assertEqual(self.actor.ledger.due(1000), [])

    def test_hold_survives_restart_and_explicit_release_keeps_same_actor(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.actor.control(self.key, "hold", "owner hold")
        other = ACTIVE.ActiveSupervisor(self.path, clock=lambda: 120)
        try:
            self.assertEqual(other.status(self.key)["held"], "owner hold")
            self.assertEqual(other.inbox.get(self.key)["held"], "owner hold")
            other.control(self.key, "release", "explicit release")
            self.assertEqual(other.status(self.key)["authority"]["state"], "active")
            self.assertIsNone(other.inbox.get(self.key)["held"])
        finally:
            other.close()

    def test_conflict_resolution_resumes_same_authority(self):
        self.activate()
        result = self.actor.reconcile(self.key, Source(snapshot(currency="conflict")))
        self.assertEqual(json.loads(result["delivery"]["payload"])["proposal"]["next_action"], "resolve_conflict")
        epoch = result["authority"]["epoch"]
        head = "c" * 40
        evidence = json.dumps({"expected_head": "a" * 40, "expected_commit": head, "outcome": "admitted",
                               "head_repo": "github.com/example/project", "head_ref": "refs/heads/task"})
        self.actor.db.execute("UPDATE authorities SET update_head=?,update_started=?,update_evidence=? WHERE identity=?",
                              ("a" * 40, self.now, evidence, self.key))
        # A different observed head is not proof that a publisher's lost reply succeeded.
        self.actor._account_update(self.key, snapshot(head="d" * 40), Source())
        self.assertEqual(self.actor.status(self.key)["authority"]["update_head"], "a" * 40)
        descendant = "e" * 40
        reader = Source(snapshot(head=descendant, ci="in_flight"))
        reader.contains_conflict_commit = lambda entry, observed: entry["expected_commit"] == head and observed == descendant
        resolved = self.actor.reconcile(self.key, reader)
        self.assertEqual(resolved["authority"]["state"], "active")
        self.assertEqual(resolved["authority"]["epoch"], epoch)
        self.assertIsNone(resolved["authority"]["update_head"])
        self.assertEqual(json.loads(resolved["context"])["session"], "owner")
        self.assertIn("conflict_resolved", json.loads(resolved["delivery"]["payload"])["proposal"]["reasons"])
        self.assertEqual(json.loads(resolved["observed"])["ci"], "in_flight")

    def test_transfer_stops_old_actor_before_new_authority_is_active(self):
        sequence = []
        def control(operation, service, context):
            sequence.append((operation, service, self.actor.status(self.key)["authority"]["state"]))
        with patch.object(self.actor, "source", return_value=Source()):
            result = self.authorized("active").transfer(self.key, ["old-currency", "old-ci"], [{"id": "old-timer"}], control)
        self.assertEqual(sequence, [("stop", "old-currency", "transferring"), ("stop", "old-ci", "transferring")])
        self.assertEqual(result["authority"]["state"], "active")

    def test_failed_transfer_never_enables_new_writer(self):
        def fail(*_args):
            raise RuntimeError("old service stop unavailable")
        with self.assertRaises(RuntimeError):
            self.authorized("active").transfer(self.key, ["old-service"], [], fail)
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "transferring")
        source = Source(snapshot(currency="update_candidate"))
        self.actor.reconcile(self.key, source)
        self.assertEqual(source.updates, [])
        self.assertIsNone(self.actor.status(self.key)["delivery"])

    def test_transfer_retry_keeps_the_first_rollback_inventory_across_restart(self):
        services, timers, watches = ["old-a", "old-b"], [{"id": "t1", "x": 1}], [{"id": "w1"}]
        first = self.authorized("active").prepare_transfer(self.key, services, timers, watches)
        before = self.actor.db.execute("SELECT * FROM authorities WHERE identity=?", (self.key,)).fetchone()
        self.actor.close()
        self.actor = ACTIVE.ActiveSupervisor(self.path, clock=lambda: self.now)
        self.addCleanup(self.actor.close)
        second = self.authorized("active").prepare_transfer(self.key, services, [{"x": 1, "id": "t1"}], watches)
        after = self.actor.db.execute("SELECT * FROM authorities WHERE identity=?", (self.key,)).fetchone()
        self.assertEqual(first["authority"]["epoch"], second["authority"]["epoch"])
        self.assertEqual(tuple(before), tuple(after))
        self.assertEqual(json.loads(after["legacy"]), {"services": services, "timers": timers, "watches": watches})

    def test_transfer_retry_with_a_different_inventory_is_refused_unchanged(self):
        services, timers, watches = ["old-a", "old-b"], [{"id": "t1"}], [{"id": "w1"}]
        self.authorized("active").prepare_transfer(self.key, services, timers, watches)
        before = self.actor.db.execute("SELECT * FROM authorities WHERE identity=?", (self.key,)).fetchone()
        record = tuple(self.actor.ledger.get(self.key))
        for changed in ((["old-a", "x"], timers, watches), ([], [], None), (services, timers, []),
                        (services, [{"id": "t2"}], watches), (["old-b", "old-a"], timers, watches)):
            self.assertIn("refused", self.authorized("active").prepare_transfer(self.key, *changed))
        self.assertEqual(tuple(before), tuple(self.actor.db.execute(
            "SELECT * FROM authorities WHERE identity=?", (self.key,)).fetchone()))
        calls = []
        self.assertIn("refused", self.authorized("active").transfer(self.key, ["other"], timers,
                                                     lambda *args: calls.append(args), watches))
        self.assertEqual(calls, [])
        def fail(*_args):
            raise RuntimeError("stop unavailable")
        with self.assertRaises(RuntimeError):
            self.authorized("active").transfer(self.key, services, timers, fail, watches)
        after = self.actor.db.execute("SELECT * FROM authorities WHERE identity=?", (self.key,)).fetchone()
        self.assertEqual((before["legacy"], before["epoch"]), (after["legacy"], after["epoch"]))
        self.assertEqual(record, tuple(self.actor.ledger.get(self.key)))
        with patch.object(self.actor, "source", return_value=Source()):
            # The failed stop left an intent; the retry verifies the actor before acting.
            result = self.authorized("active").transfer(
                self.key, services, timers, lambda operation, *_args: "stopped" if operation == "inspect" else None,
                watches)
        self.assertEqual(result["authority"]["state"], "active")
        self.assertEqual(json.loads(self.actor.db.execute(
            "SELECT legacy FROM authorities WHERE identity=?", (self.key,)).fetchone()[0])["services"], services)

    def test_transfer_retry_with_an_unreadable_saved_inventory_is_refused_distinctly(self):
        self.authorized("active").prepare_transfer(self.key, ["old-a"], [], [])
        self.actor.db.execute("UPDATE authorities SET legacy='not json' WHERE identity=?", (self.key,))
        result = self.authorized("active").prepare_transfer(self.key, ["old-a"], [], [])
        self.assertIn("missing or unreadable", result["refused"])

    def test_rollback_fences_delivery_before_restoring_old_route(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        operations = []
        def restore(operation, service, _context):
            operations.append((operation, service, self.actor.inbox.get(self.key)["status"],
                               self.actor.status(self.key)["authority"]["state"]))
        with patch.object(self.actor, "source", return_value=Source()):
            result = self.authorized("shadow").rollback(self.key, restore)
        # Saved actors restart only after the shadow authority is committed.
        self.assertEqual(operations, [("restart", "keep-current-7", "stopped", "shadow")])
        self.assertTrue(result["restored"])
        self.assertIn("cannot cold-resume", result["limitation"])
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "shadow")

    def test_rollback_never_clears_a_stop_or_hold(self):
        for operation in ("stop", "hold"):
            with self.subTest(operation=operation):
                # One retained record is enough: stop is intentionally permanent.
                if operation == "stop":
                    self.actor.control(self.key, "stop", "owner stop")
                else:
                    self.actor.control(self.key, "hold", "owner hold")
                with patch.object(self.actor, "source", side_effect=AssertionError("must not read")):
                    result = self.authorized("shadow").rollback(self.key, lambda *_args: self.fail("must not restart"))
                self.assertFalse(result["restored"])

    def test_concurrent_registration_retains_one_authoritative_owner(self):
        def register(index):
            actor = ACTIVE.ActiveSupervisor(self.path)
            try:
                return actor.register("github.com", "example/project", 7, f"author-{index}",
                                      {**self.context, "session": f"other-{index}"})
            finally:
                actor.close()
        with ThreadPoolExecutor(max_workers=8) as workers:
            records = list(workers.map(register, range(8)))
        self.assertTrue(all(json.loads(record["context"])["session"] == "owner" for record in records))
        self.assertEqual(self.actor.db.execute("SELECT count(*) FROM authorities").fetchone()[0], 1)

    def test_stop_drains_remote_mutation_without_locking_heartbeats(self):
        self.activate()
        # Seed existing admitted work; fencing before the first observation
        # completes now correctly prevents creation of a delivery altogether.
        self.actor.reconcile(self.key, Source())
        self.admit(running=False)
        entered, fenced, stopped = threading.Event(), threading.Event(), threading.Event()
        results, errors = [], []
        def stop():
            other = ACTIVE.ActiveSupervisor(self.path, clock=lambda: 0)
            try:
                commit = other.ledger.control
                def publish(*args, **kwargs):
                    result = commit(*args, **kwargs)
                    fenced.set()
                    return result
                other.ledger.control = publish
                results.append(other.control(self.key, "stop", "stop before push"))
                stopped.set()
            except BaseException as error:
                errors.append(error)
            finally:
                other.close()
        source = Source(snapshot(currency="update_candidate"), snapshot(currency="update_candidate"),
                        snapshot(head="c" * 40, ci="unregistered"))
        def update(head):
            source.updates.append(head)
            entered.set()
            worker.start()
            self.assertTrue(fenced.wait(5), "the fence must commit while the PUT is blocked")
            visible = self.actor.status(self.key)
            self.assertEqual(visible["stopped"], "stop before push")
            self.assertEqual(visible["control"]["drain"], "pending")
            self.assertEqual(visible["authority"]["update_head"], head)
            self.assertIsNone(self.actor.ledger.acquire(self.key, "late-writer", 0))
            heartbeat = ACTIVE.ActiveSupervisor(self.path, clock=lambda: 0)
            try:
                heartbeat.db.execute("PRAGMA busy_timeout=0")
                heartbeat.db.execute("UPDATE owners SET heartbeat=1")
                self.assertFalse(stopped.is_set())
            finally:
                heartbeat.close()
        worker = threading.Thread(target=stop)
        source.update = update
        self.actor.reconcile(self.key, source)
        worker.join(5)
        self.assertTrue(entered.is_set())
        self.assertEqual(errors, [])
        self.assertEqual(results[0]["control"]["drain"], "complete")
        self.assertIsNone(results[0]["authority"]["update_head"])
        self.assertTrue(json.loads(results[0]["authority"]["update_evidence"])["settled"])
        self.assertTrue(stopped.is_set())
        later = Source(snapshot(currency="update_candidate"))
        self.actor.reconcile(self.key, later)
        self.assertEqual(later.reads, 0)
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "stopped")

    def test_stop_and_hold_publish_before_blocked_pre_update_observation(self):
        """A drain lock must not hide intent or allow a PUT after a late read."""
        self.activate()
        for operation in ("hold", "stop"):
            with self.subTest(operation=operation):
                fenced, finished = threading.Event(), threading.Event()
                results, errors = [], []
                def control():
                    other = ACTIVE.ActiveSupervisor(self.path, clock=lambda: 0)
                    try:
                        commit = other.ledger.control
                        def publish(*args, **kwargs):
                            result = commit(*args, **kwargs)
                            fenced.set()
                            return result
                        other.ledger.control = publish
                        results.append(other.control(self.key, operation, "explicit control"))
                    except BaseException as error:
                        errors.append(error)
                    finally:
                        finished.set()
                        other.close()
                worker = threading.Thread(target=control)
                source = Source(snapshot(currency="update_candidate"))
                observe = source.observe_currency
                currency_reads = 0
                def blocked_read():
                    nonlocal currency_reads
                    currency_reads += 1
                    if currency_reads == 2:
                        worker.start()
                        self.assertTrue(fenced.wait(5))
                        state = self.actor.status(self.key)
                        self.assertEqual(state["control"]["drain"], "pending")
                        self.assertFalse(finished.is_set())
                        # An unrelated PR and heartbeat remain writable.
                        key = self.actor.register("github.com", "example/project", 8, "author", self.context)["identity"]
                        self.actor.reconcile(key, Source())
                        self.actor.db.execute("UPDATE owners SET heartbeat=1")
                    return observe()
                source.observe_currency = blocked_read
                result = self.actor.reconcile(self.key, source)
                self.assertTrue(fenced.is_set(), "pre-update currency read did not publish the fence")
                worker.join(5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(errors, [])
                self.assertEqual(source.updates, [])
                self.assertEqual(results[0]["control"]["drain"], "complete")
                self.assertIsNone(result["authority"]["update_head"])
                repeated = self.actor.control(self.key, operation, "explicit control")
                self.assertEqual(repeated["control"], results[0]["control"])
                if operation == "hold":
                    self.actor.control(self.key, "release", "authorized release")

    def test_restart_accounts_for_uncertain_request_without_replaying_it(self):
        """An interrupted PUT must remain identifiable after the fence and reopen."""
        self.activate()
        old = snapshot(currency="update_candidate")
        class ControllerCrash(BaseException):
            pass
        source = Source(old)
        def interrupted(head):
            source.updates.append(head)
            raise ControllerCrash()
        source.update = interrupted
        with self.assertRaises(ControllerCrash):
            self.actor.reconcile(self.key, source)
        pending = self.actor.control(self.key, "hold", "owner hold", source=Source(old))
        self.assertEqual(pending["control"]["drain"], "pending")
        self.assertEqual(pending["authority"]["update_head"], old["head"])
        self.assertEqual(json.loads(pending["authority"]["update_evidence"])["outcome"], "unknown")
        released = self.actor.control(self.key, "release", "release", source=Source(old))
        self.assertEqual(released["held"], "owner hold")
        self.assertEqual(released["control"]["drain"], "pending")
        with closing(ACTIVE.ActiveSupervisor(self.path, clock=lambda: 0)) as restarted:
            unchanged = Source(old)
            self.assertEqual(restarted.reconcile(self.key, unchanged)["held"], "owner hold")
            self.assertEqual(unchanged.reads, 0)
            new = Source(snapshot(head="c" * 40))
            result = restarted.control(self.key, "hold", "owner hold", source=new)
            self.assertEqual(result["control"]["fence"], pending["control"]["fence"])
            self.assertEqual(result["control"]["drain"], "complete")
            self.assertIsNone(result["authority"]["update_head"])
            self.assertEqual(new.updates, [])
            restarted.control(self.key, "release", "authorized release")
        self.assertEqual(source.updates, [old["head"]])

    def test_accepted_async_request_is_not_quiescent_until_observed_settled(self):
        self.activate()
        old = snapshot(currency="update_candidate")
        source = Source(old)
        self.actor.reconcile(self.key, source)
        result = self.actor.control(self.key, "stop", "stop", source=Source(old))
        self.assertEqual(result["control"]["drain"], "pending")
        self.assertEqual(json.loads(result["authority"]["update_evidence"])["outcome"], "accepted")
        self.actor.register("github.com", "example/project", 7, "other", self.context)
        with self.assertRaises(ValueError):
            self.actor.control(self.key, "release", "release")
        with patch.object(self.actor, "source", return_value=Source()):
            self.assertFalse(self.authorized("shadow").rollback(self.key)["restored"])
        result = self.actor.control(self.key, "stop", "stop", source=Source(snapshot(head="c" * 40)))
        self.assertEqual(result["control"]["drain"], "complete")
        self.assertEqual(source.updates, [old["head"]])

    def test_failed_drain_keeps_fence_and_sanitized_diagnostic(self):
        self.activate()
        with self.actor.mutation_guard(self.key):
            with closing(ACTIVE.ActiveSupervisor(self.path, clock=lambda: 0)) as other:
                result = other.control(self.key, "stop", "stop", timeout=0)
        self.assertEqual(result["stopped"], "stop")
        self.assertEqual(result["control"]["drain"], "failed")
        self.assertIn("remote mutation", result["control"]["diagnostic"])
        retry = self.actor.control(self.key, "stop", "stop")
        self.assertEqual(retry["control"]["fence"], result["control"]["fence"])
        self.assertEqual(retry["control"]["drain"], "complete")

    def test_late_ack_and_legacy_completion_cannot_restore_stopped_authority(self):
        wake = self.actor.legacy_wake(self.key, "admit", context={"message":"PR work","delaySeconds":120})
        self.assertTrue(self.actor.legacy_wake(self.key, "start", wake["token"], wake["epoch"])["authorized"])
        result = self.actor.control(self.key, "stop", "stop", timeout=0)
        self.assertEqual(result["control"]["drain"], "failed")
        self.actor.legacy_wake(self.key, "finish", wake["token"], wake["epoch"])
        self.assertFalse(self.actor.legacy_wake(self.key, "start", wake["token"], wake["epoch"])["authorized"])
        self.assertEqual(self.actor.control(self.key, "stop", "stop")["control"]["drain"], "complete")

    def test_late_fresh_ack_cannot_clear_the_control_fence(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        source = Source()
        observe = source.observe
        def late_read():
            self.actor.control(self.key, "stop", "stop", timeout=0)
            return observe()
        source.observe = late_read
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", source)
        self.assertFalse(result["acknowledged"])
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "stopped")
        self.assertEqual(self.accepted_count(), 0)

    def test_owned_activation_drains_after_fence_without_replacement(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        entered, fenced = threading.Event(), threading.Event()
        def activate(inbox, _owner, _omp):
            inbox.db.execute("INSERT INTO activations VALUES (?,?,?)", ("owner", "owned-rpc", json.dumps([self.key])))
            entered.set()
            self.assertTrue(fenced.wait(5))
            self.assertEqual(inbox.get(self.key)["status"], "stopped")
            inbox.db.execute("DELETE FROM activations WHERE session='owner'")
            return "stopped-or-idle"
        def deliver():
            with closing(ACTIVE.INBOX.Inbox(self.path)) as inbox:
                return ACTIVE.HOST.deliver(inbox, {"session":"owner"}, "unused")
        commit = self.actor.ledger.control
        def publish(*args, **kwargs):
            result = commit(*args, **kwargs)
            fenced.set()
            return result
        with patch.object(ACTIVE.HOST, "activate", side_effect=activate), \
                patch.object(self.actor.ledger, "control", side_effect=publish), ThreadPoolExecutor(max_workers=1) as workers:
            future = workers.submit(deliver)
            self.assertTrue(entered.wait(5))
            result = self.actor.control(self.key, "stop", "stop")
            self.assertEqual(result["control"]["drain"], "complete")
            self.assertEqual(future.result(timeout=5), "stopped-or-idle")

    def test_orphan_activation_is_not_missing_process_success(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.actor.db.execute("INSERT INTO activations VALUES (?,?,?)", ("owner", "orphan", json.dumps([self.key])))
        result = self.actor.control(self.key, "stop", "stop", timeout=0)
        self.assertEqual(result["control"]["drain"], "failed")
        self.assertIn("termination evidence", result["control"]["diagnostic"])
        with closing(ACTIVE.ActiveSupervisor(self.path)) as restarted:
            result = restarted.control(self.key, "stop", "stop", timeout=0)
            self.assertEqual(result["control"]["drain"], "failed")
            self.assertIsNotNone(restarted.db.execute("SELECT 1 FROM activations").fetchone())

    def test_live_turn_must_end_and_unrelated_activation_is_not_cancelled(self):
        """Fencing cannot clear a running turn or abort another PR's activation."""
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.actor.db.execute("UPDATE deliveries SET running='old-turn'")
        self.actor.db.execute("INSERT INTO activations VALUES (?,?,?)", ("owner", "other-pr", json.dumps(["other/pr/8"])))
        result = self.actor.control(self.key, "hold", "hold", timeout=0)
        self.assertEqual(result["control"]["drain"], "failed")
        self.assertEqual(self.actor.inbox.get(self.key)["running"], "old-turn")
        self.assertIsNotNone(self.actor.db.execute("SELECT 1 FROM activations").fetchone())
        self.actor.db.execute("UPDATE deliveries SET running=NULL WHERE running='old-turn'")
        result = self.actor.control(self.key, "release", "release", timeout=0)
        self.assertEqual(result["control"]["drain"], "complete")
        self.assertIsNone(result["held"])
        self.assertIsNotNone(self.actor.db.execute("SELECT 1 FROM activations").fetchone())

    def test_update_client_uses_only_expected_head_server_merge(self):
        source = ACTIVE.GitHub("github.com", "example/project", 7, "author")
        with patch.object(ACTIVE.subprocess, "run") as run:
            source.update("a" * 40)
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--method") + 1], "PUT")
        self.assertIn("/repos/example/project/pulls/7/update-branch", command)
        self.assertIn("expected_head_sha=" + "a" * 40, command)
        self.assertNotIn("--rebase", command)
        self.assertNotIn("merge", command)

    def test_live_rpc_work_does_not_block_reconciliation_or_launch_twice(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.actor.db.execute("""INSERT INTO owners
            (session,file,cwd,provider,model,effort,process,heartbeat,authentication)
            VALUES ('owner','fixture.jsonl',?,'fixture','model','high','old-process',-20,'config')""", (self.temporary.name,))
        started, release = threading.Event(), threading.Event()
        def activate(inbox, _owner, _omp):
            started.set()
            self.assertTrue(release.wait(5))
            inbox.db.execute("UPDATE deliveries SET status='received'")
            return "received"
        pool = ACTIVE.DeliveryHost(self.actor)
        try:
            with patch.object(ACTIVE.HOST, "activate", side_effect=activate) as launch:
                pool.poll()
                self.assertTrue(started.wait(5))
                self.assertEqual(pool.poll(), [])
                self.actor.reconcile(self.key, Source())
                self.assertEqual(len(pool.running), 1)
                self.assertEqual(launch.call_count, 1)
                release.set()
                pool.close()
                self.assertEqual(pool.poll(), [{"session":"owner","outcome":"received"}])
        finally:
            release.set()
            pool.close()

    def test_service_control_rejects_another_owner_before_any_stop(self):
        import subprocess
        metadata = {"owner":"another-owner","cwd":self.temporary.name,"key":"old-service",
                    "proc":{"env":{"fixture-only":"DO_NOT_FORWARD"}}}
        with patch.object(ACTIVE.subprocess, "run", return_value=subprocess.CompletedProcess([],0,json.dumps(metadata),"")) as run:
            with self.assertRaisesRegex(ValueError, "not owned"):
                SERVICE_CONTROL("stop", "old-service", self.context)
        self.assertEqual(run.call_count, 1)

    def test_stale_ack_after_a_new_head_does_not_even_read_github(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        stale = self.admit()
        self.actor.reconcile(self.key, Source(snapshot(head="c" * 40)))
        fresh = Source()
        result = self.actor.acknowledge(self.key, stale["generation"], stale["fence"], "delivery-token", fresh)
        self.assertFalse(result["acknowledged"])
        self.assertEqual(fresh.reads, 0)

    def test_shadow_only_controls_refuse_without_remote_work(self):
        self.actor.db.execute("DELETE FROM authorities WHERE identity=?", (self.key,))
        with patch.object(self.actor,"source",side_effect=AssertionError("must not read")), \
                patch.object(self.actor,"host_running",side_effect=AssertionError("must not probe")):
            self.assertFalse(self.actor.acknowledge(self.key,1,1,"missing")["acknowledged"])
            self.assertIn("refused",self.authorized("active").transfer(self.key,[],[]))
            self.assertFalse(self.authorized("shadow").rollback(self.key)["restored"])

    def test_shadow_only_cli_requests_return_structured_refusals(self):
        self.actor.db.execute("DELETE FROM authorities WHERE identity=?", (self.key,))
        before = self.actor.ledger.get(self.key)
        prefix = [sys.executable,str(ROOT / "scripts/pr-active-supervisor.py"),"--database",str(self.path)]
        for key in (self.key,"isolated.example/missing/project/999"):
            result = subprocess.run(prefix+["acknowledge",key,"--generation","1","--fence","1","--admission","missing"],
                                    capture_output=True,text=True,check=True)
            self.assertFalse(json.loads(result.stdout)["acknowledged"])
            self.assertEqual(result.stderr,"")
            result = subprocess.run(prefix+["transfer",key,"--request","-"],
                                    input=json.dumps({"services":[],"cancelled_timers":[]}),
                                    capture_output=True,text=True,check=True)
            self.assertIn("refused",json.loads(result.stdout))
            self.assertEqual(result.stderr,"")
        self.assertEqual(self.actor.ledger.get(self.key),before)

    def test_identical_trace_compares_wakes_reconciliation_and_action_latency(self):
        self.activate()
        # The baseline is explicitly the former configured 120-second owner
        # reminder plus currency poll, not invented production fleet telemetry.
        transitions = [(0,snapshot(ci="in_flight")),(121,snapshot()),
                       (251,snapshot(feedback=[["comments",1]])),(480,snapshot(state="MERGED"))]
        def evidence(now):
            return next(value for at,value in reversed(transitions) if at<=now)
        active = {"reconciliations":0,"agent_wakes":0,"event_to_action_seconds":[]}
        baseline = {"reconciliations":0,"agent_wakes":0,"event_to_action_seconds":[]}
        active_actions, baseline_actions = {}, {}
        for now in range(601):
            self.now = now
            if now in (10,122,252,481):
                for _ in range(20):
                    self.actor.hint(self.key)
            if self.key in self.actor.due():
                active["reconciliations"] += 1
                source = Source(evidence(now))
                record = self.actor.reconcile(self.key,source)
                if record["delivery"] and record["delivery"]["status"] == "pending":
                    active["agent_wakes"] += 1
                    delivery = self.admit()
                    self.assertTrue(self.actor.acknowledge(self.key,delivery["generation"],
                        delivery["fence"],"delivery-token",source)["acknowledged"])
                    for event in (121,251):
                        if now>=event:
                            active_actions.setdefault(event,now)
            if now%120 == 0 and now<=480:
                baseline["reconciliations"] += 1
                baseline["agent_wakes"] += 1
                for event in (121,251):
                    if now>=event:
                        baseline_actions.setdefault(event,now)
        active["event_to_action_seconds"] = [active_actions[event]-event for event in (121,251)]
        baseline["event_to_action_seconds"] = [baseline_actions[event]-event for event in (121,251)]
        self.assertEqual(active,{"reconciliations":7,"agent_wakes":3,"event_to_action_seconds":[1,1]})
        self.assertEqual(baseline,{"reconciliations":5,"agent_wakes":5,"event_to_action_seconds":[119,109]})
        print("Identical fixture trace (configured legacy timer model): " +
              json.dumps({"active":active,"legacy":baseline},sort_keys=True))

    def test_queued_legacy_wake_is_fenced_and_running_work_must_drain(self):
        wake = self.actor.legacy_wake(self.key,"admit",context={"message":"Read current PR state","delaySeconds":120})
        self.assertTrue(wake["authorized"])
        self.activate()
        self.assertFalse(self.actor.legacy_wake(self.key,"start",wake["token"],wake["epoch"])["authorized"])
        with patch.object(self.actor,"source",return_value=Source()):
            self.authorized("shadow").rollback(self.key,lambda *_args:None)
        wake = self.actor.legacy_wake(self.key,"admit",context={"message":"Read current PR state","delaySeconds":120})
        self.assertTrue(self.actor.legacy_wake(self.key,"start",wake["token"],wake["epoch"])["authorized"])
        with self.assertRaisesRegex(ValueError,"drain"):
            self.activate()
        self.actor.legacy_wake(self.key,"finish",wake["token"],wake["epoch"])
        self.activate()
        self.assertFalse(self.actor.legacy_wake(self.key,"check",wake["token"],wake["epoch"])["authorized"])

    def test_lost_legacy_admission_recovers_after_restart_and_fences_old_tokens(self):
        context = {"message":"Retain the original owner continuation","delaySeconds":120}
        lost = self.actor.legacy_wake(self.key,"admit",context=context)
        self.now = 60
        restarted = ACTIVE.ActiveSupervisor(self.path,clock=lambda:self.now)
        try:
            recovered = restarted.recover_legacy("owner")
            self.assertEqual(len(recovered),1)
            self.assertEqual(recovered[0]["context"],context)
            self.assertEqual(restarted.recover_legacy("another-owner"),[])
            early = restarted.legacy_wake(self.key,"retry",lost["token"],lost["epoch"])
            self.assertFalse(early["authorized"])
            self.assertTrue(early["pending"])
            self.now = 120
            renewed = restarted.legacy_wake(self.key,"retry",lost["token"],lost["epoch"])
            self.assertTrue(renewed["authorized"])
            self.assertNotEqual(renewed["token"],lost["token"])
            self.assertEqual(renewed["context"],context)
            self.assertFalse(restarted.legacy_wake(self.key,"start",lost["token"],lost["epoch"])["authorized"])
            restarted.legacy_wake(self.key,"finish",lost["token"],lost["epoch"])
            self.assertTrue(restarted.legacy_wake(self.key,"start",renewed["token"],renewed["epoch"])["authorized"])
            # A queued lease can expire. A running owner cannot be reclaimed
            # merely because its timestamp is old or this process restarted.
            self.now = 10000
            self.assertFalse(restarted.legacy_wake(self.key,"retry",renewed["token"],renewed["epoch"])["authorized"])
            self.assertFalse(restarted.legacy_wake(self.key,"admit",context=context)["authorized"])
            self.assertEqual(restarted.recover_legacy("owner"),[])
            self.assertTrue(restarted.legacy_wake(self.key,"check",renewed["token"],renewed["epoch"])["authorized"])
            result = restarted.control(self.key,"stop","explicit owner stop",timeout=0)
            self.assertEqual(result["control"]["drain"], "failed")
            restarted.legacy_wake(self.key,"finish",renewed["token"],renewed["epoch"])
            self.assertEqual(restarted.control(self.key,"stop","explicit owner stop")["control"]["drain"], "complete")
            self.assertFalse(restarted.legacy_wake(self.key,"check",renewed["token"],renewed["epoch"])["authorized"])
        finally:
            restarted.close()

    def test_legacy_retry_budget_and_hold_transfer_fences_survive_restart(self):
        context = {"message":"Read current PR state","delaySeconds":120}
        wake = self.actor.legacy_wake(self.key,"admit",context=context)
        for attempt in range(2,6):
            self.now += 120
            wake = self.actor.legacy_wake(self.key,"retry",wake["token"],wake["epoch"])
            self.assertTrue(wake["authorized"])
        self.now += 120
        self.assertFalse(self.actor.legacy_wake(self.key,"retry",wake["token"],wake["epoch"])["authorized"])
        self.assertEqual(self.actor.status(self.key)["authority"]["legacy_attempts"],5)
        self.assertIn("retry limit",self.actor.status(self.key)["authority"]["error"])
        self.actor.control(self.key,"hold","explicit hold")
        self.assertEqual(self.actor.recover_legacy("owner"),[])
        self.actor.control(self.key,"release","explicit release")
        fresh = self.actor.legacy_wake(self.key,"admit",context=context)
        self.assertTrue(fresh["authorized"])
        self.assertFalse(self.actor.legacy_wake(self.key,"start",wake["token"],wake["epoch"])["authorized"])
        self.activate()
        self.assertFalse(self.actor.legacy_wake(self.key,"retry",fresh["token"],fresh["epoch"])["authorized"])
        self.assertEqual(self.actor.recover_legacy("owner"),[])

    def bind(self, actor=None):
        return (actor or self.actor).legacy_bind("https://github.com/example/project/pull/7", self.worktree)

    def test_legacy_bind_verifies_registration_worktree_and_shadow_authority(self):
        """Only the registered task worktree under shadow authority receives an epoch."""
        binding = self.bind()
        self.assertEqual(binding, {"identity": self.key, "epoch": self.actor.status(self.key)["authority"]["epoch"]})
        with self.assertRaises(ValueError):
            self.actor.legacy_bind("https://github.com/example/project/pull/8", self.worktree)
        with self.assertRaises(ValueError):
            self.actor.legacy_bind("https://github.com/example/project/pull/7?x=1", self.worktree)
        with self.assertRaises(ValueError):
            self.actor.legacy_bind("https://github.com/example/project/pull/7", Path(self.temporary.name) / "repository")
        self.actor.control(self.key, "hold", "owner hold")
        with self.assertRaises(ValueError):
            self.bind()
        self.actor.control(self.key, "release", "owner release")
        self.activate()
        with self.assertRaises(ValueError):
            self.bind()

    def test_legacy_request_is_retained_across_restart_until_settled(self):
        """Unchanged, unavailable and aged evidence never settle or replay a request."""
        epoch = self.bind()["epoch"]
        stale = snapshot(currency="update_candidate")
        source = Source(stale)
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "accepted")
        with closing(ACTIVE.ActiveSupervisor(self.path, clock=lambda: 10_000)) as restarted:
            for evidence in (stale, SHADOW_ERROR, stale):
                result = restarted.legacy_currency(self.key, restarted.legacy_bind(
                    "https://github.com/example/project/pull/7", self.worktree)["epoch"], Source(evidence))
                self.assertIn(result["result"], ("pending", "unavailable"))
            self.assertEqual(restarted.status(self.key)["authority"]["update_head"], stale["head"])
            newer = Source(snapshot(head="c" * 40, currency="update_candidate"))
            self.assertEqual(restarted.legacy_currency(self.key, epoch, newer)["result"], "accepted")
            self.assertEqual(newer.updates, ["c" * 40])
        self.assertEqual(source.updates, [stale["head"]])

    def test_legacy_interrupted_admission_or_failure_is_not_replayed(self):
        """A crash before issue or a failed response stays unknown and non-authorizing."""
        epoch = self.bind()["epoch"]
        stale = snapshot(currency="update_candidate")
        class Crash(BaseException):
            pass
        crashing = Source(stale)
        crashing.update = lambda _head: (_ for _ in ()).throw(Crash())
        with self.assertRaises(Crash):
            self.actor.legacy_currency(self.key, epoch, crashing)
        evidence = json.loads(self.actor.status(self.key)["authority"]["update_evidence"])
        self.assertEqual(evidence["outcome"], "unknown")
        retry = Source(stale)
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, retry)["result"], "pending")
        self.assertEqual(retry.updates, [])
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, Source(snapshot()))["result"], "current")
        self.assertIsNone(self.actor.status(self.key)["authority"]["update_head"])

    def test_legacy_conflict_response_is_retained_and_managed_label_is_unchanged(self):
        """A server conflict ends the watch without proving the request had no effect."""
        epoch = self.bind()["epoch"]
        source = Source(snapshot(currency="update_candidate"))
        def conflict(head):
            source.updates.append(head)
            raise ACTIVE.UpdateConflict("server update-branch reported a base conflict")
        source.update = conflict
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "conflict")
        evidence = json.loads(self.actor.status(self.key)["authority"]["update_evidence"])
        self.assertEqual((evidence["outcome"], evidence["response"]), ("unknown", "conflict"))

    def test_legacy_epoch_hold_stop_and_transfer_fence_admission(self):
        """Stop, hold or any authority epoch change before admission prevents the PUT."""
        epoch = self.bind()["epoch"]
        stale = snapshot(currency="update_candidate")
        self.actor.control(self.key, "hold", "owner hold")
        source = Source(stale)
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "fenced")
        self.actor.control(self.key, "release", "owner release")
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "fenced")
        epoch = self.bind()["epoch"]
        self.authorized("active").prepare_transfer(self.key, [], [])
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "fenced")
        self.actor.control(self.key, "stop", "owner stop")
        current = self.actor.status(self.key)["authority"]["epoch"]
        self.assertEqual(self.actor.legacy_currency(self.key, current, source)["result"], "fenced")
        self.assertEqual(source.updates, [])

    def test_legacy_relaunch_after_conflict_response_still_reports_conflict(self):
        """A retained request on a conflicting head never hides the conflict stop."""
        epoch = self.bind()["epoch"]
        source = Source(snapshot(currency="update_candidate"))
        source.update = lambda _head: (_ for _ in ()).throw(ACTIVE.UpdateConflict("conflict"))
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "conflict")
        dirty = Source(snapshot(currency="conflict"))
        self.assertEqual(self.actor.legacy_currency(self.key, self.bind()["epoch"], dirty)["result"], "conflict")
        self.assertEqual(self.actor.status(self.key)["authority"]["update_head"], "a" * 40)

    def test_legacy_accounting_observation_is_taken_under_the_mutation_guard(self):
        """Evidence read before another writer's admission cannot settle its request."""
        epoch = self.bind()["epoch"]
        guarded = threading.local()
        original = self.actor.mutation_guard
        @contextmanager
        def guard(key, timeout=None):
            with original(key, timeout):
                guarded.held = True
                try:
                    yield
                finally:
                    guarded.held = False
        stale = snapshot(currency="update_candidate")
        source = Source(stale)
        def observe():
            self.assertTrue(getattr(guarded, "held", False), "currency observed outside the mutation guard")
            return copy.deepcopy(stale)
        source.observe_currency = observe
        with patch.object(self.actor, "mutation_guard", guard):
            self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "accepted")
            self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "pending")
        self.assertEqual(source.updates, [stale["head"]])

    def test_legacy_fence_during_pre_update_observation_prevents_put(self):
        """A hold committed while the revalidating read runs blocks admission."""
        epoch = self.bind()["epoch"]
        stale = snapshot(currency="update_candidate")
        source = Source(stale)
        reads = []
        def observe():
            reads.append(1)
            if len(reads) == 2:
                # The control fence commits through another connection; the
                # mutation guard is held here, so the full control drain cannot run.
                with closing(ACTIVE.SHADOW.Ledger(self.path)) as other:
                    other.control(self.key, "hold", "late hold", 0)
            return copy.deepcopy(stale)
        source.observe_currency = observe
        self.assertEqual(self.actor.legacy_currency(self.key, epoch, source)["result"], "fenced")
        self.assertEqual(source.updates, [])

    def test_update_client_classifies_only_the_conflict_response(self):
        source = ACTIVE.GitHub("github.com", "example/project", 7, "author")
        failure = subprocess.CalledProcessError(1, ["gh"], output="", stderr="Cannot update PR branch due to conflicts")
        with patch.object(ACTIVE.subprocess, "run", side_effect=failure):
            with self.assertRaises(ACTIVE.UpdateConflict):
                source.update("a" * 40)
        failure = subprocess.CalledProcessError(1, ["gh"], output="", stderr="server error")
        with patch.object(ACTIVE.subprocess, "run", side_effect=failure):
            with self.assertRaises(ACTIVE.SHADOW.ObservationError) as raised:
                source.update("a" * 40)
            self.assertNotIsInstance(raised.exception, ACTIVE.UpdateConflict)


TOOL_RESULT = {"type": "toolResult", "session": "owner", "toolCallId": "call-1", "toolName": "bash",
               "digest": "d" * 64, "verifiedBy": "native-branch"}


class ObligationTests(ActiveFixture):
    """Owner obligations, pinned acceptance, turn settlement, waits, reclaim and handoff effects."""

    def accepted(self, source=None, changes=None):
        """Activate, observe and accept one delivery; return the acknowledgment and delivery."""
        self.activate()
        self.actor.reconcile(self.key, Source(snapshot(**(changes or {}))))
        delivery = self.admit()
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                        source or Source(snapshot(**(changes or {}))))
        self.assertTrue(result["acknowledged"], result)
        return result, delivery

    def binding(self, delivery, revision):
        return {"generation": delivery["generation"], "fence": delivery["fence"],
                "admission": "delivery-token", "revision": revision}

    def tool_result(self, call="call-1"):
        return {**TOOL_RESULT, "identity": self.key, "toolCallId": call}

    def test_acknowledgment_needs_the_running_admission_of_this_turn(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit(running=False)
        source = Source()
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", source)
        self.assertFalse(result["acknowledged"])
        self.assertEqual(source.reads, 0)

    def test_identical_in_flight_poll_is_accepted_and_a_conflicting_one_is_rejected(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        source = Source()
        observe = source.observe
        def identical():
            self.now += 10
            self.actor.reconcile(self.key, Source())
            return observe()
        source.observe = identical
        self.assertTrue(self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"],
                                               "delivery-token", source)["acknowledged"])
        self.actor.db.execute("UPDATE deliveries SET status='admitted',running='delivery-token'")
        source = Source()
        observe = source.observe
        def conflicting():
            changed = snapshot(feedback=[["issues/7/comments", 9, "t", None, "x"]])
            self.actor.db.execute("UPDATE records SET observed=? WHERE identity=?",
                                  (ACTIVE.SHADOW.canonical(changed), self.key))
            return observe()
        source.observe = conflicting
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token", source)
        self.assertFalse(result["acknowledged"])
        self.assertIn("conflicting observation", result["reason"])

    def test_moved_pinned_scope_requests_reconciliation_instead_of_running_old_work(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        result = self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                        Source(snapshot(base_sha="d" * 40)))
        self.assertFalse(result["acknowledged"])
        self.assertIn("pinned scope", result["reason"])
        self.assertIsNotNone(self.actor.status(self.key)["authority"]["hint_due"])
        self.assertIsNone(self.actor.obligation(self.key))

    def test_acceptance_seeds_one_obligation_and_same_turn_progress_uses_the_pinned_read(self):
        result, delivery = self.accepted()
        obligation = result["obligation"]
        self.assertEqual((obligation["revision"], obligation["state"], obligation["nextAction"]),
                         (1, "actionable", "owner_gate"))
        self.assertEqual(obligation["evidenceRefs"], [{"type": "observation", "id": result["observationId"]}])
        source = Source(ACTIVE.SHADOW.ObservationError("a second read must not run"))
        binding = self.binding(delivery, 1)
        with patch.object(self.actor, "source", return_value=source):
            continued = self.actor.continue_obligation(self.key, "owner", {
                "nextAction": "answer the review thread", "evidenceRefs": [self.tool_result()]}, delivery=binding)
        self.assertTrue(continued["changed"])
        self.assertEqual(continued["obligation"]["revision"], 2)
        self.assertEqual(source.reads, 0)
        # Repeating the identical action is not progress.
        repeated = self.actor.continue_obligation(self.key, "owner", {
            "nextAction": "answer the review thread", "evidenceRefs": [self.tool_result("call-2")]},
            delivery={**binding, "revision": 2})
        self.assertFalse(repeated["changed"])
        self.assertEqual(self.actor.obligation(self.key)["revision"], 2)
        # A stale revision or a replayed token is refused.
        stale = self.actor.continue_obligation(self.key, "owner", {
            "nextAction": "other work", "evidenceRefs": [self.tool_result("call-3")]}, delivery=binding)
        self.assertFalse(stale["continued"])
        replay = self.actor.continue_obligation(self.key, "owner", {
            "nextAction": "other work", "evidenceRefs": [self.tool_result("call-3")]},
            delivery={**binding, "revision": 2, "admission": "old-token"})
        self.assertFalse(replay["continued"])

    def test_receipts_bare_ids_and_unverified_results_are_not_progress(self):
        result, delivery = self.accepted()
        binding = self.binding(delivery, 1)
        for reference in ({"type": "toolResult", "toolCallId": "call-1"},
                          {**self.tool_result(), "verifiedBy": "caller"},
                          {**self.tool_result(), "session": "other"},
                          {"type": "receipt", "id": 1}, "call-1",
                          {"type": "observation", "id": result["observationId"] + 99}):
            with self.subTest(reference=reference), self.assertRaises(ValueError):
                self.actor.continue_obligation(self.key, "owner", {
                    "nextAction": "claimed progress", "evidenceRefs": [reference]}, delivery=binding)
        known = self.actor.continue_obligation(self.key, "owner", {
            "nextAction": "claimed progress",
            "evidenceRefs": [{"type": "observation", "id": result["observationId"]}]}, delivery=binding)
        self.assertFalse(known["continued"], "an already recorded reference is not new progress")
        for continuation in ({"nextAction": "a", "waitFor": {"kind": "ci", "ref": "x"}, "evidenceRefs": [1]},
                             {"nextAction": " ", "evidenceRefs": [self.tool_result()]},
                             {"waitFor": {"kind": "deploy", "ref": "x"}, "evidenceRefs": [self.tool_result()]},
                             {"nextAction": "a", "evidenceRefs": []}):
            with self.subTest(continuation=continuation), self.assertRaises(ValueError):
                self.actor.continue_obligation(self.key, "owner", continuation, delivery=binding)
        self.assertEqual(self.actor.obligation(self.key)["revision"], 1)

    def test_only_the_bound_owner_may_continue_outside_a_delivery(self):
        self.accepted()
        self.actor.inbox.settle_turn(self.key, "delivery-token")
        self.owner_request()
        continuation = {"waitFor": {"kind": "human", "ref": "operator approval"}, "evidenceRefs": [self.tool_result()]}
        self.assertFalse(self.actor.continue_obligation(self.key, "other", continuation,
                                                        process="process-owner")["continued"])
        self.assertFalse(self.actor.continue_obligation(self.key, "owner", continuation,
                                                        process="another-process")["continued"])
        self.actor.db.execute("UPDATE deliveries SET running='competing'")
        self.assertIn("running admission", self.actor.continue_obligation(
            self.key, "owner", continuation, process="process-owner", source=Source())["reason"])
        self.actor.db.execute("UPDATE deliveries SET running=NULL")
        source = Source()
        result = self.actor.continue_obligation(self.key, "owner", continuation, process="process-owner",
                                                source=source)
        self.assertTrue(result["changed"])
        self.assertEqual(source.reads, 1)
        self.assertEqual(result["obligation"]["waitFor"], {"kind": "human", "ref": "operator approval"})

    def test_terminal_turn_requeues_unfinished_work_with_its_budget(self):
        self.accepted()
        self.actor.db.execute("UPDATE deliveries SET attempts=3,next_attempt=40")
        before = self.actor.inbox.get(self.key)
        self.assertTrue(self.actor.inbox.settle_turn(self.key, "delivery-token"))
        after = self.actor.inbox.get(self.key)
        self.assertEqual((after["status"], after["running"], after["admission"]), ("pending", None, None))
        self.assertEqual(after["fence"], before["fence"] + 1)
        self.assertEqual((after["attempts"], after["next_attempt"], after["generation"]), (3, 40, before["generation"]))
        self.assertEqual(self.actor.obligation(self.key)["revision"], 1)

    def test_late_end_never_clears_a_replacement_and_fenced_work_is_never_rescheduled(self):
        self.accepted()
        self.actor.db.execute("UPDATE deliveries SET running='replacement'")
        self.assertFalse(self.actor.inbox.settle_turn(self.key, "delivery-token"))
        self.assertEqual(self.actor.inbox.get(self.key)["running"], "replacement")
        self.actor.db.execute("UPDATE deliveries SET running='delivery-token'")
        self.actor.control(self.key, "stop", "operator stop", timeout=0)
        self.assertTrue(self.actor.inbox.settle_turn(self.key, "delivery-token"))
        row = self.actor.inbox.get(self.key)
        self.assertEqual((row["status"], row["running"]), ("stopped", None))

    def test_waiting_obligation_does_not_retry_on_turn_end(self):
        result, delivery = self.accepted()
        self.actor.continue_obligation(self.key, "owner", {"waitFor": {"kind": "ci", "ref": "current head"},
                                                          "evidenceRefs": [self.tool_result()]},
                                       delivery=self.binding(delivery, 1))
        self.actor.inbox.settle_turn(self.key, "delivery-token")
        row = self.actor.inbox.get(self.key)
        self.assertEqual((row["status"], row["running"]), ("received", None))

    def wait(self, kind, pending=None):
        pending = pending or snapshot(ci="in_flight", inventory={"checks": [[1, "in_progress", None]],
                                                                  "statuses": [], "workflows": []})
        result, delivery = self.accepted(changes={key: pending[key] for key in ("ci", "inventory")})
        self.actor.continue_obligation(self.key, "owner", {"waitFor": {"kind": kind, "ref": "current head"},
                                                          "evidenceRefs": [self.tool_result()]},
                                       delivery=self.binding(delivery, 1))
        self.actor.inbox.settle_turn(self.key, "delivery-token")
        return pending

    def test_unchanged_pending_ci_is_quiet_and_terminal_ci_wakes_once(self):
        pending = self.wait("ci")
        before = self.actor.inbox.get(self.key)
        for minute in range(1, 4):
            self.now = minute * 130
            self.actor.reconcile(self.key, Source(pending))
        self.assertEqual(self.actor.inbox.get(self.key), before)
        self.now = 600
        self.actor.reconcile(self.key, Source(snapshot()))
        woken = self.actor.inbox.get(self.key)
        self.assertEqual((woken["status"], woken["attempts"]), ("pending", 0))
        obligation = self.actor.obligation(self.key)
        self.assertEqual((obligation["state"], obligation["revision"]), ("actionable", 3))
        self.assertEqual(json.loads(woken["payload"])["version"], 2)
        self.now = 650
        self.actor.reconcile(self.key, Source(snapshot()))
        self.assertEqual(self.actor.inbox.get(self.key)["generation"], woken["generation"])
        self.assertEqual(self.actor.obligation(self.key)["revision"], 3)

    def test_same_head_rerun_invalidates_formerly_green_evidence_for_a_ci_wait(self):
        self.wait("ci", pending=snapshot())
        self.now = 200
        rerun = snapshot(ci="in_flight", inventory={"checks": [[2, "queued", None]], "statuses": [], "workflows": []})
        self.actor.reconcile(self.key, Source(rerun))
        self.assertEqual(self.actor.obligation(self.key)["state"], "actionable")
        self.assertIn("invalidated", self.actor.obligation(self.key)["action"])

    def test_human_wait_ignores_observations_and_feedback_wait_wakes_on_feedback(self):
        self.wait("human")
        self.now = 200
        self.actor.reconcile(self.key, Source(snapshot(ci="in_flight", feedback=[["issues/7/comments", 1, "t", None, "h"]],
                                                       inventory={"checks": [[1, "in_progress", None]],
                                                                  "statuses": [], "workflows": []})))
        self.assertEqual(self.actor.obligation(self.key)["state"], "waiting")
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "received")

    def test_feedback_wait_wakes_on_relevant_feedback_change(self):
        pending = self.wait("feedback")
        self.now = 200
        self.actor.reconcile(self.key, Source({**pending, "feedback": [["pulls/7/reviews", 3, "t", "CHANGES_REQUESTED", "h"]]}))
        self.assertEqual(self.actor.obligation(self.key)["state"], "actionable")
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "pending")

    def test_ready_is_not_terminal_and_merge_ends_supervision(self):
        pending = self.wait("merge", pending=snapshot())
        self.now = 200
        self.actor.reconcile(self.key, Source({**pending, "metadata": {"draft": False, "labels": [], "reviewers": []}}))
        self.assertEqual(self.actor.obligation(self.key)["state"], "waiting")
        self.now = 400
        self.actor.reconcile(self.key, Source(snapshot(state="MERGED")))
        self.assertEqual(self.actor.obligation(self.key)["state"], "terminal")
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "stopped")

    def test_unavailable_read_never_satisfies_a_wait(self):
        self.wait("ci")
        before = self.actor.inbox.get(self.key)
        self.now = 200
        self.actor.reconcile(self.key, Source(ACTIVE.SHADOW.ObservationError("denied")))
        self.assertEqual(self.actor.obligation(self.key)["state"], "waiting")
        self.assertEqual(self.actor.inbox.get(self.key)["status"], before["status"])

    def test_changed_observation_keeps_the_budget_of_the_same_obligation(self):
        self.accepted()
        self.actor.inbox.settle_turn(self.key, "delivery-token")
        self.actor.db.execute("UPDATE deliveries SET attempts=3")
        self.now = 200
        self.actor.reconcile(self.key, Source(snapshot(feedback=[["issues/7/comments", 2, "t", None, "x"]])))
        row = self.actor.inbox.get(self.key)
        self.assertEqual(row["attempts"], 3)
        self.assertEqual(json.loads(row["payload"])["obligation"]["revision"], 1)

    def test_shared_eligibility_filters_before_choosing_a_row(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.assertEqual(self.actor.inbox.due_sessions(0), ["owner"])
        for change, value in (("running", "'turn'"), ("held", "'hold'"), ("attempts", "5"), ("next_attempt", "99")):
            with self.subTest(change=change):
                original = self.actor.inbox.get(self.key)[change]
                self.actor.db.execute(f"UPDATE deliveries SET {change}={value}")
                self.assertEqual(self.actor.inbox.due_sessions(0), [])
                self.actor.db.execute(f"UPDATE deliveries SET {change}=?", (original,))
        payload = json.loads(self.actor.inbox.get(self.key)["payload"])
        self.actor.db.execute("UPDATE deliveries SET payload=?", (json.dumps({**payload, "version": 1}),))
        self.assertEqual(self.actor.inbox.due_sessions(0), [], "an unknown payload version is never admitted")
        self.actor.db.execute("UPDATE deliveries SET payload=?", (json.dumps(payload),))
        self.actor.db.execute("UPDATE authorities SET state='rollback'")
        self.assertEqual(self.actor.inbox.due_sessions(0), [])

    def owner_session(self, heartbeat=0):
        request = self.owner_request()
        self.actor.db.execute("UPDATE owners SET heartbeat=?", (heartbeat,))
        return request

    def test_reclaim_needs_free_leases_and_no_unresolved_activation(self):
        self.accepted()
        self.owner_session()
        self.now = 100
        held = ACTIVE.HOST.reclaim(self.actor.inbox, lambda _session: {"held": ["owner"], "unknown": []}, lambda: 100)
        self.assertEqual(held[0]["outcome"], "reclaim refused: owner or parent lease is held or unknown")
        self.assertEqual(self.actor.inbox.get(self.key)["running"], "delivery-token")
        def failing(_session):
            raise subprocess.CalledProcessError(1, ["omp"])
        self.assertIn("refused", ACTIVE.HOST.reclaim(self.actor.inbox, failing, lambda: 100)[0]["outcome"])
        self.actor.db.execute("INSERT INTO activations VALUES ('owner','orphan','[]')")
        orphan = ACTIVE.HOST.reclaim(self.actor.inbox, lambda _session: {"held": [], "unknown": []}, lambda: 100)
        self.assertIn("activation termination is unresolved", orphan[0]["outcome"])
        self.assertEqual(self.actor.inbox.get(self.key)["running"], "delivery-token")
        self.actor.db.execute("DELETE FROM activations")
        free = ACTIVE.HOST.reclaim(self.actor.inbox, lambda _session: {"held": [], "unknown": []}, lambda: 100)
        self.assertEqual(free[0]["outcome"], "reclaimed")
        row = self.actor.inbox.get(self.key)
        self.assertEqual((row["status"], row["running"]), ("pending", None))

    def test_live_owner_keeps_its_running_work(self):
        self.accepted()
        self.owner_session(heartbeat=95)
        self.assertEqual(ACTIVE.HOST.reclaim(self.actor.inbox, lambda _session: self.fail("must not probe"),
                                             lambda: 100), [])
        self.assertEqual(self.actor.inbox.get(self.key)["running"], "delivery-token")

    def test_new_admission_after_reclaim_uses_a_new_token_and_spends_one_attempt(self):
        self.accepted()
        self.owner_session()
        before = self.actor.inbox.get(self.key)
        ACTIVE.HOST.reclaim(self.actor.inbox, lambda _session: {"held": [], "unknown": []}, lambda: 100)
        self.actor.db.execute("UPDATE deliveries SET next_attempt=0")
        due = self.actor.db.execute(ACTIVE.INBOX.SELECT_DUE, {"session": "owner", "now": 100}).fetchone()
        self.assertEqual(due["identity"], self.key)
        self.assertEqual(due["attempts"], before["attempts"])
        stale = self.actor.acknowledge(self.key, before["generation"], before["fence"], "delivery-token", Source())
        self.assertFalse(stale["acknowledged"], "the pre-reclaim token cannot resume work")

    def test_unknown_or_held_store_actor_refuses_the_upgrade(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.admit()
        self.actor.db.execute("PRAGMA user_version=1")
        # A version-1 store predates the handoff tables.
        self.actor.db.execute("DROP TABLE handoffs")
        self.actor.close()
        with self.assertRaises(ACTIVE.UpgradeRequired):
            ACTIVE.ActiveSupervisor(self.path)
        with self.assertRaisesRegex(ValueError, "explicit offline upgrade"):
            ACTIVE.INBOX.Inbox(self.path)
        self.actor = ACTIVE.ActiveSupervisor(self.path, clock=lambda: self.now, upgrade=True)
        with self.assertRaisesRegex(RuntimeError, "holds its lock"):
            self.actor.upgrade(lambda _session: {"held": [], "unknown": []})
        fcntl.flock(self.host_lock, fcntl.LOCK_UN)
        self.owner_session()
        with self.assertRaisesRegex(RuntimeError, "held or its lease is unknown"):
            self.actor.upgrade(lambda _session: {"held": [], "unknown": ["owner"]})
        self.assertEqual(self.actor.db.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertIsNone(self.actor.db.execute("SELECT 1 FROM sqlite_master WHERE name='handoffs'").fetchone(),
                          "a refused upgrade changes no schema")
        before = dict(self.actor.db.execute("SELECT * FROM deliveries WHERE identity=?", (self.key,)).fetchone())
        self.assertEqual(self.actor.upgrade(lambda _session: {"held": [], "unknown": []})["upgraded"], True)
        after = self.actor.inbox.get(self.key)
        self.assertEqual(self.actor.db.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual((after["admission"], after["running"], after["status"]), (None, None, "pending"))
        self.assertEqual(after["fence"], before["fence"] + 1)
        self.assertEqual((after["generation"], after["attempts"]), (before["generation"], before["attempts"]))
        self.assertEqual(json.loads(after["payload"])["version"], 2)
        self.assertFalse(self.actor.acknowledge(self.key, before["generation"], before["fence"], "delivery-token",
                                                Source())["acknowledged"], "an old queued admission regains nothing")

    def test_route_change_needs_an_authorized_handoff(self):
        with self.assertRaises(PermissionError):
            self.actor.prepare_transfer(self.key, [], [], [])
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "shadow")
        self.activate()
        with self.assertRaises(PermissionError):
            self.actor.rollback(self.key, lambda *_args: None)
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "active")

    def test_ambiguous_actor_effect_is_never_repeated(self):
        calls = []
        def interrupted(operation, service, _context):
            calls.append(operation)
            if operation == "stop":
                raise RuntimeError("process died after the stop request")
            raise subprocess.CalledProcessError(1, ["omp"])
        with self.assertRaises(RuntimeError):
            self.authorized("active").transfer(self.key, ["old"], [], interrupted)
        with self.assertRaisesRegex(RuntimeError, "never repeated blindly"):
            self.authorized("active").transfer(self.key, ["old"], [], interrupted)
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            self.authorized("active").transfer(self.key, ["old"], [], interrupted)
        self.assertEqual(calls, ["stop", "inspect"])
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "transferring")

    def test_terminal_evidence_during_transfer_fences_instead_of_activating(self):
        with patch.object(self.actor, "source", return_value=Source(snapshot(state="CLOSED"))):
            result = self.authorized("active").transfer(self.key, [], [], lambda *_args: None)
        self.assertEqual(result["authority"]["state"], "transferring")
        self.assertEqual(result["stopped"], "closed")

    def test_control_fence_change_after_save_prevents_publication(self):
        self.authorized("active").prepare_transfer(self.key, [], [], [])
        self.actor.db.execute("UPDATE authorities SET control_epoch=99")
        with patch.object(self.actor, "source", return_value=Source()), self.assertRaises(ACTIVE.SHADOW.Fenced):
            self.actor.transfer(self.key, [], [], lambda *_args: None)
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "transferring")

    def test_rollback_is_restored_only_after_owner_side_effects_are_verified(self):
        with patch.object(self.actor, "source", return_value=Source()):
            self.authorized("active").transfer(self.key, ["svc"], [{"id": "t1", "message": "m", "delaySeconds": 60}],
                                               lambda *_args: None, [{"key": "w"}])
            first = self.authorized("shadow").rollback(self.key, lambda *_args: None)
            self.assertFalse(first["restored"])
            self.assertEqual(first["phase"], "restoring")
            self.assertEqual(len(first["timers"]), 1)
            self.assertEqual(self.actor.status(self.key)["authority"]["state"], "shadow")
            restarts = []
            again = self.actor.rollback(self.key, lambda *args: restarts.append(args))
        self.assertEqual(restarts, [], "a verified service restart is not repeated")
        self.assertEqual(again["phase"], "restoring")
        self.assertEqual(self.actor.complete_rollback(self.key, ["timer"], ["watch"]), {"restored": True})
        self.assertEqual(self.actor.handoff(self.key)["phase"], "complete")

    def test_owner_effect_intent_is_admitted_only_under_the_current_fence(self):
        self.authorized("active").prepare_transfer(self.key, [], [{"id": "t"}], [])
        transition = self.actor.handoff(self.key)["transition"]
        self.assertEqual(self.actor.record_effect(self.key, transition, "timer:t", "cancel", "intent"), "intent")
        with self.assertRaises(ACTIVE.SHADOW.Fenced):
            self.actor.record_effect(self.key, transition + 1, "timer:u", "cancel", "intent")
        self.actor.control(self.key, "hold", "operator hold")
        with self.assertRaises(ACTIVE.SHADOW.Fenced):
            self.actor.record_effect(self.key, transition, "timer:v", "cancel", "intent")
        self.assertEqual(self.actor.record_effect(self.key, transition, "timer:t", "cancel", "complete"), "complete")

    def test_moved_base_tip_replaces_an_unacceptable_pinned_delivery(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        stale = self.admit(running=False)
        self.now = 10
        moved = snapshot(base_sha="d" * 40)
        self.actor.reconcile(self.key, Source(moved))
        replaced = self.actor.inbox.get(self.key)
        self.assertGreater(replaced["generation"], stale["generation"])
        self.assertEqual(replaced["status"], "pending")
        self.assertEqual(json.loads(replaced["payload"])["observed"]["base_sha"], "d" * 40)
        self.assertIn("pinned_scope_moved", json.loads(replaced["payload"])["proposal"]["reasons"])
        delivery = self.admit()
        self.assertTrue(self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"],
                                               "delivery-token", Source(moved))["acknowledged"])

    def test_spent_budget_recovers_before_an_obligation_and_on_a_new_head(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        self.actor.db.execute("UPDATE deliveries SET attempts=5")
        self.now = 10
        self.actor.reconcile(self.key, Source(snapshot(feedback=[["issues/7/comments", 2, "t", None, "x"]])))
        self.assertEqual(self.actor.inbox.get(self.key)["attempts"], 0)
        self.actor.db.execute("UPDATE deliveries SET status='admitted',admission='delivery-token',running='delivery-token'")
        delivery = self.actor.inbox.get(self.key)
        self.assertTrue(self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                               Source(snapshot(feedback=[["issues/7/comments", 2, "t", None, "x"]])))
                        ["acknowledged"])
        self.actor.inbox.settle_turn(self.key, "delivery-token")
        self.actor.db.execute("UPDATE deliveries SET attempts=5")
        self.now = 20
        self.actor.reconcile(self.key, Source(snapshot(head="c" * 40)))
        obligation = self.actor.obligation(self.key)
        self.assertEqual((obligation["revision"], obligation["action"]), (2, "reassess after head or base change"))
        self.assertEqual(self.actor.inbox.get(self.key)["attempts"], 0)

    def test_a_moved_head_bumps_the_revision_once(self):
        self.accepted()
        self.actor.inbox.settle_turn(self.key, "delivery-token")
        moved = snapshot(head="c" * 40)
        revisions = []
        for minute in range(1, 5):
            self.now = minute * 10
            self.actor.reconcile(self.key, Source(moved))
            revisions.append(self.actor.obligation(self.key)["revision"])
        self.assertEqual(revisions, [2, 2, 2, 2])
        delivery = self.actor.inbox.get(self.key)
        self.actor.db.execute("UPDATE deliveries SET status='admitted',admission='delivery-token',running='delivery-token'")
        self.assertTrue(self.actor.acknowledge(self.key, delivery["generation"], delivery["fence"], "delivery-token",
                                               Source(moved))["acknowledged"])

    def test_rollback_authorized_during_a_transfer_supersedes_its_publication(self):
        source = Source()
        observe = source.observe
        def authorize_rollback():
            self.actor.authorize_handoff(self.key, "shadow", "operator rollback during transfer")
            return observe()
        source.observe = authorize_rollback
        with patch.object(self.actor, "source", return_value=source), self.assertRaises(ACTIVE.SHADOW.Fenced):
            self.authorized("active").transfer(self.key, [], [], lambda *_args: None)
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "transferring")
        self.assertEqual((self.actor.handoff(self.key)["direction"], self.actor.handoff(self.key)["phase"]),
                         ("shadow", "authorized"))

    def test_a_wait_woken_by_a_moved_head_bumps_its_revision_once(self):
        self.wait("ci")
        moved = snapshot(head="c" * 40, ci="in_flight",
                         inventory={"checks": [[1, "in_progress", None]], "statuses": [], "workflows": []})
        revisions = []
        for minute in range(1, 4):
            self.now = minute * 10
            self.actor.reconcile(self.key, Source(moved))
            revisions.append(self.actor.obligation(self.key)["revision"])
        self.assertEqual(revisions, [3, 3, 3])
        self.assertEqual(self.actor.obligation(self.key)["scope"], {"head": "c" * 40, "base": "release"})

    def test_stop_fences_a_record_with_damaged_evidence(self):
        self.accepted()
        self.actor.db.execute("UPDATE records SET observed='{damaged' WHERE identity=?", (self.key,))
        self.actor.db.execute("UPDATE obligations SET evidence='{damaged' WHERE identity=?", (self.key,))
        self.actor.db.execute("UPDATE deliveries SET running=NULL")
        result = self.actor.control(self.key, "stop", "stop damaged record")
        self.assertEqual(result["stopped"], "stop damaged record")
        self.assertEqual(self.actor.inbox.get(self.key)["status"], "stopped")
        self.assertEqual(self.actor.db.execute("SELECT state FROM obligations").fetchone()[0], "stopped")

    def test_a_failed_fenced_transfer_can_be_rolled_back(self):
        def fail(*_args):
            raise RuntimeError("old service stop unavailable")
        with self.assertRaises(RuntimeError):
            self.authorized("active").transfer(self.key, ["old"], [{"id": "t1"}], fail, [{"key": "w"}])
        self.assertEqual(self.actor.handoff(self.key)["phase"], "fenced")
        with self.assertRaises(ValueError):
            self.actor.authorize_handoff(self.key, "active", "a second active handoff")
        self.actor.authorize_handoff(self.key, "shadow", "roll back the failed transfer")
        with patch.object(self.actor, "source", return_value=Source()):
            result = self.actor.rollback(self.key, lambda *_args: None)
        self.assertEqual(self.actor.status(self.key)["authority"]["state"], "shadow")
        self.assertEqual((result["timers"], result["watches"]), ([{"id": "t1"}], [{"key": "w"}]))

    def test_supervise_lets_another_session_observe_but_not_control(self):
        self.activate()
        result = ACTIVE.supervise_request(self.actor, {"identity": self.key, "session": "intruder"})
        self.assertEqual(result["outcome"], "unknown")
        with patch.object(self.actor, "source", return_value=Source()):
            result = ACTIVE.supervise_request(self.actor, {"identity": self.key, "session": "intruder"})
        self.assertEqual(result["outcome"], "observed")
        self.assertIn("fresh", result)
        self.assertIn("observation only", result["diagnostics"][-1])
        self.assertIsNone(self.actor.obligation(self.key))
        with self.assertRaises(PermissionError):
            ACTIVE.supervise_request(self.actor, {"identity": self.key, "session": "intruder",
                                                  "operation": "hold", "reason": "takeover"})
        with self.assertRaises(ValueError):
            ACTIVE.supervise_request(self.actor, {"identity": self.key, "session": "owner", "operation": "stop"})

    def test_damaged_record_supports_inspect_and_stop_without_github(self):
        self.actor.db.execute("UPDATE records SET context='{damaged' WHERE identity=?", (self.key,))
        with patch.object(self.actor, "source", side_effect=AssertionError("must not read")):
            inspected = ACTIVE.supervise_request(self.actor, {"identity": self.key, "operation": "inspect"})
            self.assertIn("recorded task context is damaged", inspected["diagnostics"])
            self.assertEqual(inspected["identity"], self.key)
            stopped = ACTIVE.supervise_request(self.actor, {"identity": self.key, "operation": "stop",
                                                            "reason": "stop damaged record"})
        self.assertEqual(stopped["stopped"], "stop damaged record")
        self.assertEqual(stopped["coverage"]["kind"], "gap")

    def test_supervise_acknowledges_a_bound_delivery_and_returns_fresh_evidence(self):
        self.activate()
        self.actor.reconcile(self.key, Source())
        delivery = self.admit()
        with patch.object(self.actor, "source", return_value=Source()):
            result = ACTIVE.supervise_request(self.actor, {
                "identity": self.key, "session": "owner",
                "delivery": {"generation": delivery["generation"], "fence": delivery["fence"],
                             "admission": "delivery-token"},
                "continuation": {"waitFor": {"kind": "ci", "ref": "head"}, "evidenceRefs": [self.tool_result()]}})
        self.assertEqual(result["outcome"], "observed")
        self.assertEqual(result["coverage"], {"kind": "managed-active"})
        self.assertEqual(result["fresh"]["head"], "a" * 40)
        self.assertEqual(result["next"], {"kind": "wait", "waitFor": {"kind": "ci", "ref": "head"}})
        self.assertEqual(result["obligation"]["waitFor"], {"kind": "ci", "ref": "head"})


SHADOW_ERROR = ACTIVE.SHADOW.ObservationError("fixture read unavailable")


if __name__ == "__main__":
    unittest.main()
