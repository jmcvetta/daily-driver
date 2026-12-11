#!/usr/bin/env python3
"""Reconcile opted-in PR actors and deliver only changed actionable work.

Activation transfers existing Omp service ownership; it does not install a
lifecycle host. Shadow records cannot update GitHub or enqueue owner work.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent


def load(name, filename):
    """Load shipped Python components without adding a packaging dependency."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SHADOW = load("pr_supervisor", "pr-supervisor.py")
INBOX = load("pr_inbox", "pr-inbox.py")
HOST = load("pr_inbox_host", "pr-inbox-host.py")


MANAGED_SCHEMA = 2
PAYLOAD_VERSION = 2
WAIT_KINDS = ("ci", "feedback", "human", "merge")
EVIDENCE_LIMIT = 64


class UpgradeRequired(RuntimeError):
    """Report a managed version-1 store that only the explicit offline upgrade may open."""


class ActiveSupervisor:
    """Own one fenced authority record per PR and reuse its durable observation."""

    def __init__(self, path, clock=time.time, upgrade=False):
        self.ledger = SHADOW.Ledger(path)
        self.db = self.ledger.db
        self.clock = clock
        with self.ledger.transaction():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            managed = "authorities" in tables
            if version > MANAGED_SCHEMA:
                raise ValueError("unsupported PR supervision store schema")
            if version == 1 and managed and not upgrade:
                # A version field cannot fence an old process that already has the
                # file open, so the upgrade is never a side effect of normal use.
                raise UpgradeRequired("managed PR supervision store version 1 requires the explicit offline upgrade")
            if version == 1 and managed:
                # Upgrade mode changes nothing until upgrade() holds every lock.
                self.inbox = None
                return
            self._create_schema()
            # The managed tables and the version commit in one transaction, so no
            # opener can ever see managed tables under version 1 from this path.
            self.inbox = INBOX.Inbox(path, connection=self.db)
            self.db.execute(f"PRAGMA user_version={MANAGED_SCHEMA}")

    def _create_schema(self):
        """Create or extend the managed tables inside the caller's transaction."""
        self.db.execute("""CREATE TABLE IF NOT EXISTS authorities (
            identity TEXT PRIMARY KEY, state TEXT NOT NULL
            CHECK(state IN ('shadow','transferring','active','rollback')),
            epoch INTEGER NOT NULL DEFAULT 0, legacy TEXT NOT NULL DEFAULT '{}',
            acknowledged INTEGER NOT NULL DEFAULT 0, ack_evidence TEXT, update_head TEXT,
            update_started REAL, error TEXT)""")
        if "hint_due" not in {row[1] for row in self.db.execute("PRAGMA table_info(authorities)")}:
            self.db.execute("ALTER TABLE authorities ADD COLUMN hint_due REAL")
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(authorities)")}
        for name, declaration in (("legacy_delivery","TEXT"),("legacy_running","INTEGER NOT NULL DEFAULT 0"),
                                  ("legacy_deadline","REAL"),("legacy_context","TEXT"),
                                  ("legacy_attempts","INTEGER NOT NULL DEFAULT 0"),("legacy_active","TEXT"),
                                  ("control_operation","TEXT"),("control_epoch","INTEGER"),
                                  ("control_drain","TEXT"),("control_diagnostic","TEXT"),
                                  ("update_evidence","TEXT"),("control_next","REAL NOT NULL DEFAULT 0")):
            if name not in columns:
                self.db.execute(f"ALTER TABLE authorities ADD COLUMN {name} {declaration}")
        # Each accepted fresh read is kept immutably; ack_evidence keeps only the latest.
        self.db.execute("""CREATE TABLE IF NOT EXISTS accepted_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, identity TEXT NOT NULL,
            epoch INTEGER NOT NULL, generation INTEGER NOT NULL,
            observation_started REAL NOT NULL, accepted REAL NOT NULL, snapshot TEXT NOT NULL)""")
        # One owner obligation per PR. Attempts and admission stay on the
        # delivery row; this table holds only the semantic work state.
        self.db.execute("""CREATE TABLE IF NOT EXISTS obligations (
            identity TEXT PRIMARY KEY, session TEXT NOT NULL, revision INTEGER NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('actionable','waiting','terminal','stopped')),
            action TEXT, wait_kind TEXT, wait_ref TEXT, evidence TEXT NOT NULL DEFAULT '[]',
            scope TEXT, pinned TEXT, observation INTEGER, updated REAL NOT NULL)""")
        # A recorded, authorized route change and its per-actor effects.
        self.db.execute("""CREATE TABLE IF NOT EXISTS handoffs (
            identity TEXT PRIMARY KEY, direction TEXT NOT NULL CHECK(direction IN ('active','shadow')),
            reason TEXT NOT NULL, authorized REAL NOT NULL, transition INTEGER, control_epoch INTEGER,
            phase TEXT NOT NULL, plan TEXT, diagnostic TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS handoff_effects (
            identity TEXT NOT NULL, transition INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('intent','complete','ambiguous')), updated REAL NOT NULL,
            PRIMARY KEY(identity, transition, actor, action))""")

    def close(self):
        """Release the local database without releasing or stopping durable actors."""
        self.ledger.close()

    def host_running(self):
        """Probe the active controller's held file lease without reading its environment."""
        descriptor = os.open(str(self.ledger.path) + ".actor-lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return False
            except BlockingIOError:
                return True

    def worktree_evidence(self, path, branch):
        """Identify one registered task worktree by repository and per-worktree Git storage."""
        def git(*args):
            return subprocess.check_output(["git", "-C", str(path), *args], text=True, timeout=15).strip()
        root = Path(git("rev-parse", "--show-toplevel")).resolve()
        if root != Path(path).resolve() or git("symbolic-ref", "--short", "HEAD") != branch:
            raise ValueError("current task worktree or branch differs")
        entries = git("worktree", "list", "--porcelain", "-z").split("\0\0")
        if not any({f"worktree {root}", f"branch refs/heads/{branch}"}.issubset(entry.split("\0"))
                   for entry in entries):
            raise ValueError("task worktree is not registered")
        common = str(Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve())
        directory = str(Path(git("rev-parse", "--absolute-git-dir")).resolve())
        if common == directory:
            raise ValueError("PR recovery requires a non-primary task worktree")
        return {"repositoryGitDir": common, "worktreeGitDir": directory}

    def rebind(self, key, request, reason):
        """Rebind a live recorded owner route without changing ownership or control fences."""
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("a nonempty rebind reason is required")
        with self.mutation_guard(key):
            # Filesystem and Git evidence is collected before the writer transaction,
            # inside the per-PR guard that stop and hold also take.
            record = self.ledger.get(key)
            context = json.loads(record["context"])
            if record["stopped"]:
                raise ValueError("stopped PR cannot recover")
            target = request["target"]
            if target != context["session"]:
                raise ValueError("recorded owner session differs")
            live = self.db.execute("SELECT * FROM owners WHERE session=?", (request["session"],)).fetchone()
            child = self.db.execute("SELECT * FROM owners WHERE session=?", (target,)).fetchone()
            if not live or not child or live["process"] != request["process"]:
                raise ValueError("recorded live owner process differs")
            if live["agent"] != json.dumps(request["agent"], separators=(",", ":")):
                # JSON whitespace is not agent identity.
                if json.loads(live["agent"]) != request["agent"]:
                    raise ValueError("recorded agent binding differs")
            if Path(live["file"]).resolve() != Path(request["file"]).resolve():
                raise ValueError("persisted session file differs")
            if context.get("sessionFile") and Path(context["sessionFile"]).resolve() != Path(child["file"]).resolve():
                raise ValueError("recorded task session file differs")
            def header(owner):
                with open(owner["file"]) as saved:
                    value = next((entry for _ in range(3) if (line := saved.readline())
                                  and (entry := json.loads(line)).get("type") == "session"), None)
                if not value or value.get("id") != owner["session"]:
                    raise ValueError("persisted session identity differs")
                return value
            header(live)
            current = child
            visited = set()
            while current["session"] != live["session"]:
                if current["session"] in visited:
                    raise ValueError("parent recovery cycle")
                visited.add(current["session"])
                binding = json.loads(current["agent"])
                parent_file = header(current).get("parentSession")
                if binding.get("kind") != "sub" or not parent_file:
                    raise ValueError("recorded parent/child identity differs")
                parent = self.db.execute("SELECT * FROM owners WHERE file=?", (parent_file,)).fetchone()
                if not parent or binding.get("parentId") != json.loads(parent["agent"]).get("id"):
                    raise ValueError("recorded parent/child binding differs")
                current = parent
            if request["session"] != target and request["agent"].get("kind") != "main":
                raise ValueError("recovery carrier must be the recorded main parent")
            if not all(isinstance(request.get(field), str) and request[field].strip()
                       for field in ("cwd", "provider", "model", "effort", "authentication")):
                raise ValueError("complete execution route is required")
            worktree = context["worktree"]
            if Path(request["cwd"]).resolve() != Path(live["cwd"]).resolve():
                worktree = request["cwd"]
            evidence = self.worktree_evidence(worktree, context["branch"])
            recorded = {field: context.get(field) for field in evidence}
            if worktree != context["worktree"] and (recorded != evidence or
                    Path(request["cwd"]).resolve() != Path(worktree).resolve()):
                raise ValueError("changed directory is not the same registered task worktree")
            if all(recorded.values()) and recorded != evidence:
                raise ValueError("repository or task worktree was substituted")
            context.update(evidence, worktree=str(Path(worktree).resolve()))
            with self.ledger.transaction():
                # Re-read the fence fields after evidence collection and keep the
                # writer transaction free of filesystem and Git work.
                current = self.ledger.get(key)
                live_now = self.db.execute("SELECT * FROM owners WHERE session=?", (request["session"],)).fetchone()
                child_now = self.db.execute("SELECT * FROM owners WHERE session=?", (target,)).fetchone()
                if (current["stopped"] != record["stopped"] or current["held"] != record["held"]
                        or live_now is None or live_now["process"] != live["process"]
                        or live_now["session"] != request["session"]
                        or json.loads(current["context"]).get("session") != target
                        or child_now is None or child_now["session"] != target):
                    raise ValueError("rebind evidence changed before commit")
                self.db.execute("UPDATE records SET context=? WHERE identity=?", (json.dumps(context), key))
                self.db.execute("""UPDATE owners SET cwd=?,provider=?,model=?,effort=?,authentication=?
                    WHERE session=? AND process=?""",
                    tuple(request[field] for field in ("cwd", "provider", "model", "effort", "authentication"))
                    + (request["session"], request["process"]))
                self.db.execute("""CREATE TABLE IF NOT EXISTS owner_rebindings (
                    identity TEXT NOT NULL, session TEXT NOT NULL, reason TEXT NOT NULL, recorded REAL NOT NULL)""")
                self.db.execute("INSERT INTO owner_rebindings VALUES (?,?,?,?)",
                                (key, request["session"], reason.strip(), self.clock()))
        return self.status(key)

    def register(self, host, repository, number, login, context):
        """Register created/adopted PRs in shadow without stealing another owner."""
        if not all(context.get(field) for field in ("session", "worktree", "branch", "task")):
            raise ValueError("persisted session, worktree, branch and task context are required")
        context = dict(context)
        context.update(self.worktree_evidence(context["worktree"], context["branch"]))
        record = self.ledger.register(host, repository, number, login, context, self.clock())
        with self.ledger.transaction():
            self.db.execute("INSERT OR IGNORE INTO authorities(identity,state) VALUES (?,'shadow')", (record["identity"],))
        return self.status(record["identity"])

    def status(self, key):
        """Read current authority, observation and pending delivery without secrets."""
        record = self.ledger.get(key)
        row = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
        record["authority"] = dict(row) if row else {"state": "shadow"}
        delivery = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (key,)).fetchone()
        record["delivery"] = dict(delivery) if delivery else None
        record["host_running"] = self.host_running()
        record["control"] = ({"operation": row["control_operation"], "fence": row["control_epoch"],
                              "drain": row["control_drain"],
                              **({"diagnostic": row["control_diagnostic"]} if row["control_diagnostic"] else {})}
                             if row and row["control_operation"] else None)
        return record

    def source(self, key):
        """Construct the authoritative GitHub reader for the stored identity."""
        record = self.ledger.get(key)
        return GitHub(record["host"], record["repository"], record["number"], record["owner"],
                      json.loads(record["context"])["session"])

    def obligation(self, key):
        """Return the PR's owner obligation with decoded fields, or None."""
        row = self.db.execute("SELECT * FROM obligations WHERE identity=?", (key,)).fetchone()
        if row is None:
            return None
        value = dict(row)
        for field, empty in (("evidence", []), ("scope", None), ("pinned", None)):
            value[field] = json.loads(value[field]) if value[field] else empty
        return value

    @staticmethod
    def public_obligation(obligation):
        """Project the obligation as nonsecret reference data, never authorization."""
        if obligation is None:
            return None
        result = {"revision": obligation["revision"], "state": obligation["state"],
                  "evidenceRefs": obligation["evidence"], "observationId": obligation["observation"]}
        if obligation["state"] == "actionable":
            result["nextAction"] = obligation["action"]
        if obligation["state"] == "waiting":
            result["waitFor"] = {"kind": obligation["wait_kind"], "ref": obligation["wait_ref"]}
        return result

    @staticmethod
    def scope(snapshot):
        """Identify the evidence scope whose change makes recorded work obsolete."""
        return {"head": snapshot["head"], "base": snapshot["base"]}

    @staticmethod
    def pin(snapshot):
        """Keep the normalized evidence a wait is measured against."""
        return {field: snapshot.get(field) for field in
                ("head", "base", "base_sha", "state", "currency", "ci", "inventory", "failures", "feedback")}

    def _write_obligation(self, key, session, revision, state, action=None, wait_kind=None, wait_ref=None,
                          evidence=(), scope=None, pinned=None, observation=None):
        """Replace the obligation row inside the caller's transaction."""
        self.db.execute("""INSERT INTO obligations
            (identity,session,revision,state,action,wait_kind,wait_ref,evidence,scope,pinned,observation,updated)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(identity) DO UPDATE SET session=excluded.session,
            revision=excluded.revision,state=excluded.state,action=excluded.action,wait_kind=excluded.wait_kind,
            wait_ref=excluded.wait_ref,evidence=excluded.evidence,scope=excluded.scope,pinned=excluded.pinned,
            observation=excluded.observation,updated=excluded.updated""",
            (key, session, revision, state, action, wait_kind, wait_ref,
             SHADOW.canonical(list(evidence)[-EVIDENCE_LIMIT:]),
             SHADOW.canonical(scope) if scope else None, SHADOW.canonical(pinned) if pinned else None,
             observation, self.clock()))

    def wake_reason(self, obligation, snapshot):
        """Decide whether a fresh observation satisfies one waiting obligation.

        Returns a semantic reason or None. An unchanged pending poll, a human
        prerequisite and an unavailable read never wake the owner.
        """
        if snapshot is None or snapshot.get("state") != "OPEN":
            return None
        if obligation["scope"] and self.scope(snapshot) != obligation["scope"]:
            return "scope_moved"
        pinned = obligation["pinned"] or {}
        kind = obligation["wait_kind"]
        ci_changed = (snapshot.get("inventory") != pinned.get("inventory")
                      or snapshot.get("failures") != pinned.get("failures"))
        if kind == "ci":
            if not ci_changed:
                return None
            if snapshot.get("ci") in ("success", "failure") or snapshot.get("failures"):
                return "ci_changed"
            # A same-head rerun invalidated formerly usable terminal evidence.
            return "ci_evidence_invalidated" if pinned.get("ci") in ("success", "failure") else None
        if kind == "feedback":
            return "feedback_changed" if snapshot.get("feedback") != pinned.get("feedback") else None
        if kind == "merge":
            if snapshot.get("failures") and snapshot.get("failures") != pinned.get("failures"):
                return "ci_failure"
            if snapshot.get("currency") == "conflict" and pinned.get("currency") != "conflict":
                return "conflict"
            if snapshot.get("feedback") != pinned.get("feedback"):
                return "feedback_changed"
            if ci_changed and pinned.get("ci") == "success" and snapshot.get("ci") != "success":
                return "ci_evidence_invalidated"
        return None

    def _payload(self, record, proposal, obligation):
        """Build the versioned managed delivery payload from nonsecret references."""
        return {"kind": "pr-supervisor-work", "version": PAYLOAD_VERSION, "identity": record["identity"],
                "context": json.loads(record["context"]), "proposal": proposal,
                "observed": json.loads(record["observed"]) if record["observed"] else None,
                "degraded": record["degraded"], "outage": {"start": record["gap_start"], "end": record["gap_end"]},
                "obligation": self.public_obligation(obligation)}

    def _persist(self, record):
        key = record["identity"]
        actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
        delivery = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (key,)).fetchone()
        if record["stopped"] or record["held"]:
            # Fence first and decode nothing that may be damaged: a stop must
            # work on a record whose stored evidence is unreadable.
            if delivery:
                if record["stopped"]:
                    self.inbox.stop(key)
                else:
                    self.inbox.hold(key, record["held"])
            self.db.execute("""UPDATE authorities SET epoch=epoch+1,
                legacy_delivery=NULL,legacy_running=0,legacy_deadline=NULL,legacy_context=NULL,legacy_attempts=0
                WHERE identity=?""", (key,))
            if record["stopped"]:
                # A hold suspends; it neither terminates nor satisfies the obligation.
                try:
                    observed = json.loads(record["observed"]) if record["observed"] else None
                    terminal = (record["stopped"] in ("merged", "closed") and isinstance(observed, dict)
                                and observed.get("state") != "OPEN")
                except ValueError:
                    terminal = False
                self.db.execute("""UPDATE obligations SET state=?,updated=? WHERE identity=?
                    AND state NOT IN ('terminal','stopped')""",
                    ("terminal" if terminal else "stopped", self.clock(), key))
            return
        if not actor or actor["state"] != "active":
            return
        obligation = self.obligation(key)
        observed = json.loads(record["observed"]) if record["observed"] else None
        if obligation and obligation["state"] in ("terminal", "stopped"):
            return
        if obligation and obligation["state"] == "waiting":
            if record["degraded"]:
                return
            reason = self.wake_reason(obligation, observed)
            if reason is None:
                return
            kind = obligation["wait_kind"]
            self._write_obligation(key, obligation["session"], obligation["revision"] + 1, "actionable",
                                   action=f"reassess {kind} wait: {reason}", evidence=obligation["evidence"],
                                   scope=self.scope(observed) if reason == "scope_moved" else obligation["scope"],
                                   pinned=obligation["pinned"], observation=obligation["observation"])
            obligation = self.obligation(key)
            # One eligible wake: a new generation even when the poll itself was unchanged.
            self.db.execute("UPDATE records SET generation=generation+1 WHERE identity=?", (key,))
            record = self.ledger.get(key)
            proposal = {"reasons": [reason], "head": observed["head"], "next_action": f"reassess_{kind}"}
        else:
            proposal = json.loads(record["proposal"]) if record["proposal"] else None
            if (obligation and observed and not record["degraded"] and obligation["scope"]
                    and self.scope(observed) != obligation["scope"]):
                # New head or base makes the recorded work obsolete: reassess under a
                # new revision, which starts a new retry budget.
                # The new scope is stored with the bump, so later polls of it do not bump again.
                self._write_obligation(key, obligation["session"], obligation["revision"] + 1, "actionable",
                                       action="reassess after head or base change", evidence=obligation["evidence"],
                                       scope=self.scope(observed), pinned=obligation["pinned"],
                                       observation=obligation["observation"])
                obligation = self.obligation(key)
            reasons = list(proposal["reasons"]) if proposal else []
            if not reasons and observed and delivery and delivery["status"] in ("pending", "admitted"):
                # An outstanding delivery pinned to moved evidence (for example the
                # live base tip) can never be accepted: replace it once.
                try:
                    pinned = json.loads(delivery["payload"]).get("observed") or {}
                except ValueError:
                    pinned = {}
                if any(pinned.get(field) != observed.get(field)
                       for field in ("head", "base", "base_sha", "currency", "state")):
                    reasons = ["pinned_scope_moved"]
                    if delivery["generation"] >= record["generation"]:
                        self.db.execute("UPDATE records SET generation=generation+1 WHERE identity=?", (key,))
                        record = self.ledger.get(key)
            if not reasons:
                return
            proposal = {**(proposal or {"head": observed["head"] if observed else None,
                                        "next_action": SHADOW.plan(None, observed)["next_action"] if observed else "diagnose_access"}),
                        "reasons": sorted(set(reasons))}
        context = json.loads(record["context"])
        # Before any obligation exists every changed generation starts a new budget.
        self.inbox.enqueue(key, context["session"], record["generation"], self._payload(record, proposal, obligation),
                           self.clock(), revision=obligation["revision"] if obligation else None)

    @contextmanager
    def mutation_guard(self, key, timeout=None):
        """Serialize admitted remote mutation and drain without a database lock."""
        suffix = hashlib.sha256(key.encode()).hexdigest()
        descriptor = os.open(str(self.ledger.path) + "." + suffix + ".mutation",
                             os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+") as lock:
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError("remote mutation is still running")
                    time.sleep(0.01)
            yield

    def control(self, key, operation, reason, source=None, timeout=30):
        """Publish control intent first, then drain only that fenced authority."""
        if operation == "release":
            state = self.status(key)
            if state["stopped"]:
                raise ValueError("a stopped record cannot be released by a hold release")
            if state["control"] and state["control"]["drain"] != "complete":
                state = self.drain_control(key, source, timeout)
                if state["control"]["drain"] != "complete":
                    return state
            # Serialize release with a concurrent new control transaction.
            def release(record):
                actor = self.db.execute("SELECT control_drain FROM authorities WHERE identity=?", (key,)).fetchone()
                if actor and actor["control_drain"] not in (None, "complete"):
                    raise SHADOW.Fenced("control drain must complete before release")
                delivery = self.db.execute("SELECT held FROM deliveries WHERE identity=?", (key,)).fetchone()
                if delivery and delivery["held"]:
                    self.inbox.release(key)
            self.ledger.control(key, operation, reason, self.clock(), persist=release)
            return self.status(key)
        if operation not in ("stop", "hold") or not reason.strip():
            raise ValueError("control requires stop, hold, or release and a reason")
        def fence(record):
            self._persist(record)
            self.db.execute("""UPDATE authorities SET control_operation=?,control_epoch=epoch,
                control_drain='pending',control_diagnostic=NULL,control_next=? WHERE identity=?""",
                ("stop" if record["stopped"] else operation, self.clock(), key))
        state = self.status(key)
        # Retry the same intent without rotating tokens or losing drain evidence.
        if not (state["control"] and state[{"stop":"stopped","hold":"held"}[operation]] == reason
                and state["control"]["operation"] == operation):
            self.ledger.control(key, operation, reason, self.clock(), persist=fence)
        return self.drain_control(key, source, timeout)

    def _account_update(self, key, snapshot, source=None):
        """Retain request evidence independently of the fenced observation writer."""
        actor = self.db.execute("SELECT update_head,update_started,update_evidence FROM authorities WHERE identity=?", (key,)).fetchone()
        if not actor["update_head"]:
            return
        evidence = json.loads(actor["update_evidence"] or "{}")
        expected_commit = evidence.get("expected_commit")
        if expected_commit:
            settled = snapshot["head"] == expected_commit
            if not settled and snapshot["head"] != actor["update_head"] and evidence.get("head_ref"):
                verifier = getattr(source or self.source(key), "contains_conflict_commit", None)
                if verifier:
                    try:
                        settled = verifier(evidence, snapshot["head"])
                    except SHADOW.ObservationError:
                        pass  # Unknown ancestry does not settle a publication.
        else:
            settled = (snapshot["state"] != "OPEN" or snapshot["head"] != actor["update_head"]
                       or snapshot["currency"] == "current")
        evidence.update(observed=snapshot, settled=settled)
        with self.ledger.transaction():
            self.db.execute("""UPDATE authorities SET update_evidence=?,update_head=?,update_started=?
                WHERE identity=? AND update_head=? AND update_evidence IS ?""", (SHADOW.canonical(evidence),
                None if settled else actor["update_head"], None if settled else actor["update_started"],
                key, actor["update_head"], actor["update_evidence"]))

    def _issue_update(self, key, snapshot, source, admissible):
        """Revalidate staleness, commit admission, then issue and record one request.

        The caller holds the per-PR mutation guard. `admissible` runs inside the
        admission transaction and raises SHADOW.Fenced when the caller's
        authority no longer permits a write. Returns the fresh pre-update
        observation and whether an expected-head request was issued.
        """
        latest = source.observe_currency()
        with self.ledger.transaction():
            admissible()
            actor = self.db.execute("SELECT update_head FROM authorities WHERE identity=?", (key,)).fetchone()
            admitted = (not actor["update_head"] and latest["state"] == "OPEN"
                and latest["head"] == snapshot["head"] and latest["base"] == snapshot["base"]
                and latest["base_sha"] == snapshot["base_sha"] and latest["currency"] == "update_candidate")
            if admitted:
                request = {"expected_head": latest["head"], "started": self.clock(), "outcome": "admitted"}
                self.db.execute("""UPDATE authorities SET update_head=?,update_started=?,update_evidence=?
                    WHERE identity=?""", (latest["head"], request["started"], SHADOW.canonical(request), key))
        if not admitted:
            return latest, False
        try:
            source.update(latest["head"])
        except BaseException as error:
            request["outcome"] = "unknown"
            if isinstance(error, UpdateConflict):
                request["response"] = "conflict"
            self.db.execute("""UPDATE authorities SET update_evidence=?
                WHERE identity=? AND update_head=?""", (SHADOW.canonical(request), key, latest["head"]))
            raise
        request["outcome"] = "accepted"
        self.db.execute("UPDATE authorities SET update_evidence=? WHERE identity=? AND update_head=?",
            (SHADOW.canonical(request), key, latest["head"]))
        return latest, True

    def legacy_bind(self, url, worktree):
        """Bind a configured legacy watcher to one registered shadow authority epoch.

        The PR identity comes from the exact URL. The watcher's directory must
        be the record's registered task worktree. Any mismatch raises ValueError
        and grants no write permission.
        """
        host, repository, number = SHADOW.pull_request_url(url)
        key = SHADOW.identity(host, repository, number)
        context = json.loads(self.ledger.get(key)["context"])
        evidence = self.worktree_evidence(context["worktree"], context["branch"])
        if any(context.get(field) != value for field, value in evidence.items()):
            raise ValueError("registered task worktree differs")
        root = subprocess.check_output(["git", "-C", str(worktree), "rev-parse", "--show-toplevel"],
                                       text=True, timeout=15).strip()
        if Path(root).resolve() != Path(context["worktree"]).resolve():
            raise ValueError("legacy watcher is not running in the registered task worktree")
        record = self.ledger.get(key)
        actor = self.db.execute("SELECT state,epoch FROM authorities WHERE identity=?", (key,)).fetchone()
        if record["stopped"] or record["held"]:
            raise ValueError("stopped or held PR cannot bind a legacy watcher")
        if actor is None or actor["state"] != "shadow":
            raise ValueError("legacy watcher requires current shadow authority")
        return {"identity": key, "epoch": actor["epoch"]}

    def legacy_currency(self, key, epoch, source=None):
        """Run one configured legacy currency tick through durable request accounting.

        A retained request is accounted on an observation taken under the
        per-PR mutation guard, so evidence older than another writer's
        admission never settles it. Only the bound shadow epoch, unstopped and
        unheld, may admit. Returns a result of terminal, fenced, pending,
        conflict, current, changed, accepted, unknown or unavailable.
        """
        source = source or self.source(key)
        def admissible():
            record = self.ledger.get(key)
            actor = self.db.execute("SELECT state,epoch FROM authorities WHERE identity=?", (key,)).fetchone()
            if (record["stopped"] or record["held"] or actor is None
                    or actor["state"] != "shadow" or actor["epoch"] != epoch):
                raise SHADOW.Fenced("legacy watcher authority was stopped, held or superseded")
        def retained():
            return self.db.execute("SELECT update_head,update_started,update_evidence FROM authorities WHERE identity=?",
                                   (key,)).fetchone()
        with self.mutation_guard(key):
            try:
                snapshot = source.observe_currency()
            except SHADOW.ObservationError as error:
                return {"result": "unavailable", "diagnostic": str(error)}
            if retained()["update_head"]:
                self._account_update(key, snapshot, source)
            pending = retained()
            if snapshot["state"] != "OPEN":
                return {"result": "terminal", "state": snapshot["state"]}
            try:
                with self.ledger.transaction():
                    admissible()
            except SHADOW.Fenced as error:
                return {"result": "fenced", "diagnostic": str(error), "pending": bool(pending["update_head"])}
            if pending["update_head"] and snapshot["currency"] == "conflict":
                # A conflict on the retained head stays a conflict stop on every launch.
                return {"result": "conflict", "head": snapshot["head"], "pending": True}
            if pending["update_head"]:
                evidence = json.loads(pending["update_evidence"] or "{}")
                return {"result": "pending", "head": pending["update_head"], "outcome": evidence.get("outcome"),
                        "age": self.clock() - pending["update_started"]}
            if snapshot["currency"] in ("conflict", "current"):
                return {"result": snapshot["currency"], "head": snapshot["head"]}
            try:
                latest, issued = self._issue_update(key, snapshot, source, admissible)
            except SHADOW.Fenced as error:
                return {"result": "fenced", "diagnostic": str(error), "pending": False}
            except UpdateConflict:
                return {"result": "conflict", "head": snapshot["head"], "pending": True}
            except SHADOW.ObservationError as error:
                if retained()["update_head"]:
                    return {"result": "unknown", "head": snapshot["head"], "diagnostic": str(error)}
                return {"result": "unavailable", "diagnostic": str(error)}
            if not issued:
                return {"result": "changed", "head": latest["head"]}
            # As in reconcile, account at once; unavailable evidence keeps it retained.
            try:
                self._account_update(key, source.observe_currency(), source)
            except SHADOW.ObservationError:
                pass
            return {"result": "accepted", "head": latest["head"]}

    def drain_work(self, key, source=None, timeout=30):
        """Account for issued requests and owned work behind an already committed fence.

        Shared by controls and both handoff directions. It waits outside
        SQLite, takes the per-PR mutation guard and the owner activation guard
        one at a time, and returns (phase, diagnostic) with phase complete,
        pending or failed. It never reactivates fenced work.
        """
        state = self.status(key)
        deadline = time.monotonic() + timeout
        diagnostic, phase, remaining = None, "complete", "remote mutation"
        try:
            with self.mutation_guard(key, timeout=max(0, deadline - time.monotonic())):
                # No old writer may publish evidence, but its issued request still
                # needs accounting. A 202 or unchanged head is not quiescence.
                actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
                remaining = "expected-head request accounting"
                if actor["update_head"]:
                    reader = source or self.source(key)
                    self._account_update(key, reader.observe(), reader)
                actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
                if actor["update_head"]:
                    phase, diagnostic = "pending", "expected-head request remains unresolved; observe before stop-time push"
            context = json.loads(state["context"])
            activation = self.db.execute("SELECT targets FROM activations WHERE session=?", (context["session"],)).fetchone()
            if activation and key in json.loads(activation["targets"]):
                remaining = "owned RPC activation"
                with self.inbox.activation_guard(context["session"], timeout=max(0, deadline - time.monotonic())):
                    if self.db.execute("SELECT 1 FROM activations WHERE session=?", (context["session"],)).fetchone():
                        phase, diagnostic = "failed", "owned RPC activation has unresolved termination evidence"
            # Started live/legacy turns retain evidence until their real end.
            remaining = "owned live or legacy turn"
            while self.db.execute("""SELECT 1 FROM deliveries WHERE identity=? AND running IS NOT NULL
                    UNION ALL SELECT 1 FROM authorities WHERE identity=? AND legacy_active IS NOT NULL""",
                    (key, key)).fetchone():
                if time.monotonic() >= deadline:
                    raise TimeoutError("owned live or legacy turn has not ended")
                time.sleep(0.01)
        except TimeoutError:
            phase, diagnostic = "failed", f"{remaining} drain timed out; stop-time push is not safe"
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, SHADOW.ObservationError):
            phase, diagnostic = "failed", f"{remaining} drain unavailable; fence retained"
        return phase, diagnostic

    def drain_control(self, key, source=None, timeout=30):
        """Account for prior requests and owned work; never reactivate fenced work."""
        state = self.status(key)
        control = state["control"]
        if not control or control["drain"] == "complete":
            return state
        fence = control["fence"]
        phase, diagnostic = self.drain_work(key, source, timeout)
        # A failed mutation drain must not skip cancellation of independent old
        # services. Stop these after the lock, since an admitted rollback may
        # have restored one before it observed the new fence.
        if control["operation"] == "stop":
            try:
                context = json.loads(state["context"])
                services = json.loads(state["authority"]["legacy"]).get("services", [])
                for service in services:
                    try:
                        service_control("stop", service, context)
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                        phase = "failed"
                        diagnostic = (diagnostic + "; " if diagnostic else "") + f"recorded legacy service {json.dumps(service)} stop failed"
            except (ValueError, TypeError, KeyError):
                phase, diagnostic = "failed", "recorded legacy actor context unavailable; fence retained"
        with self.ledger.transaction():
            self.db.execute("""UPDATE authorities SET control_drain=?,control_diagnostic=?,control_next=?
                WHERE identity=? AND control_epoch=?""", (phase, diagnostic, self.clock() + SHADOW.INTERVAL, key, fence))
        return self.status(key)

    def hint(self, key):
        """Coalesce a verified event hint into an earlier authoritative read only."""
        with self.ledger.transaction():
            record = self.ledger.get(key)
            if not record["stopped"] and not record["held"]:
                self.db.execute("UPDATE authorities SET hint_due=COALESCE(hint_due,?) WHERE identity=?", (self.clock(), key))

    def due(self):
        """Combine event hints with periodic deadlines without changing outage evidence."""
        return [row[0] for row in self.db.execute("""SELECT records.identity FROM records
            JOIN authorities USING(identity) WHERE stopped IS NULL AND held IS NULL
            AND (next_due<=? OR hint_due<=?) ORDER BY records.identity""", (self.clock(), self.clock()))]

    def reconcile(self, key, source=None):
        """Observe, recheck and conditionally update one current-head PR actor."""
        source = source or self.source(key)
        writer = str(uuid.uuid4())
        epoch = self.ledger.acquire(key, writer, self.clock())
        if epoch is None:
            return self.status(key)
        self.db.execute("UPDATE authorities SET hint_due=NULL WHERE identity=?", (key,))
        try:
            snapshot = source.observe_currency()
            # The per-PR drain lock spans bounded remote work, never a SQLite
            # transaction. Other PRs, owner heartbeats and admissions stay usable.
            # Stop/hold publishes its fence before waiting on this drain lock.
            with self.mutation_guard(key):
                with self.ledger.transaction():
                    record = self.ledger.get(key)
                    actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
                    if (record["stopped"] or record["held"] or record["epoch"] != epoch
                            or record["lease_owner"] != writer or record["lease_until"] <= self.clock()):
                        raise SHADOW.Fenced("actor was stopped, held or superseded")
                if actor and actor["update_head"] and snapshot["state"] != "OPEN":
                    self._account_update(key, snapshot, source)
                if actor and actor["state"] == "active" and snapshot["state"] == "OPEN":
                    if actor["update_head"]:
                        if actor["update_head"] != snapshot["head"] or snapshot["currency"] == "current":
                            self._account_update(key, snapshot, source)
                        elif self.clock() - actor["update_started"] > 120:
                            raise SHADOW.ObservationError("server update has not settled; diagnose before retry")
                    elif snapshot["currency"] == "update_candidate":
                        def admissible():
                            current = self.ledger.get(key)
                            if (current["epoch"] != epoch or current["lease_owner"] != writer
                                    or current["lease_until"] <= self.clock() or current["stopped"] or current["held"]):
                                raise SHADOW.Fenced("lease expired or actor superseded during pre-update observation")
                        latest, issued = self._issue_update(key, snapshot, source, admissible)
                        if issued:
                            snapshot = source.observe_currency()
                            self._account_update(key, snapshot, source)
                        else:
                            snapshot = latest
                evidence = source.observe()
                if any(evidence[field] != snapshot[field] for field in ("head", "base", "base_sha", "state")):
                    raise SHADOW.ObservationError("PR changed before resulting-head evidence")
                snapshot = evidence
                self.ledger.finish(key, writer, epoch, self.clock(), snapshot=snapshot, persist=self._persist)
        except SHADOW.ObservationError as error:
            try:
                self.ledger.finish(key, writer, epoch, self.clock(), error=str(error), persist=self._persist)
            except SHADOW.Fenced:
                pass
        except SHADOW.Fenced:
            pass
        return self.status(key)

    def _ledger_evidence(self, key):
        """Return canonical ledger evidence without timestamps for in-flight conflict checks."""
        row = self.db.execute("SELECT observed,degraded FROM records WHERE identity=?", (key,)).fetchone()
        return (row["observed"], row["degraded"]) if row else (None, None)

    def acknowledge(self, key, generation, fence, admission, source=None, session=None):
        """Accept one admitted delivery only after this owner turn makes a fresh GitHub read.

        Admission, obligation revision and ledger evidence are captured before
        the read and rechecked in one short transaction after it. The commit
        pins the snapshot, marks the delivery received and creates or updates
        the obligation. No network or lock wait runs inside SQLite.
        """
        row = self.db.execute("SELECT * FROM records WHERE identity=?", (key,)).fetchone()
        if row is None:
            return {"acknowledged":False,"reason":"no registered active PR"}
        record = dict(row)
        actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
        row = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (key,)).fetchone()
        if not actor or actor["state"] != "active" or row is None:
            return {"acknowledged":False,"reason":"no active admitted delivery"}
        delivery = dict(row)
        owner = json.loads(record["context"]).get("session")
        if (record["stopped"] or record["held"] or delivery["held"] or delivery["status"] != "admitted"
                or delivery["generation"] != generation or delivery["fence"] != fence
                or delivery["admission"] != admission or delivery["running"] != admission
                or (session is not None and session != owner)):
            return {"acknowledged": False, "reason": "stale, stopped, held or not-running delivery"}
        captured_epoch = actor["epoch"]
        obligation = self.obligation(key)
        captured_revision = obligation["revision"] if obligation else None
        captured_ledger = self._ledger_evidence(key)
        started = self.clock()
        fresh = (source or self.source(key)).observe()
        with self.ledger.transaction():
            record = self.ledger.get(key)
            actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
            delivery = self.inbox.get(key)
            obligation = self.obligation(key)
            payload = json.loads(delivery["payload"])
            pinned = payload.get("observed") or {}
            if (record["stopped"] or record["held"] or delivery["held"] or actor["state"] != "active"
                    or actor["epoch"] != captured_epoch or actor["update_head"]
                    or json.loads(record["context"]).get("session") != owner
                    or (obligation["revision"] if obligation else None) != captured_revision
                    or delivery["status"] != "admitted" or delivery["generation"] != generation
                    or delivery["fence"] != fence or delivery["admission"] != admission
                    or delivery["running"] != admission or payload.get("version") != PAYLOAD_VERSION):
                return {"acknowledged": False, "reason": "stale, stopped, held or superseded delivery"}
            if fresh["state"] != "OPEN" or any(fresh.get(field) != pinned.get(field)
                                               for field in ("head", "base", "base_sha", "currency")):
                # The pinned scope moved: the controller reconciles; the obsolete action does not run.
                self.db.execute("UPDATE authorities SET hint_due=COALESCE(hint_due,?) WHERE identity=?",
                                (self.clock(), key))
                return {"acknowledged": False, "reason": "pinned scope changed; controller reconciliation requested"}
            current_ledger = self._ledger_evidence(key)
            if current_ledger != captured_ledger and current_ledger != (SHADOW.canonical(fresh), None):
                return {"acknowledged": False, "reason": "conflicting observation committed during the fresh read"}
            self.db.execute("UPDATE deliveries SET status='received',receipt=? WHERE identity=?", (self.clock(), key))
            self.db.execute("UPDATE authorities SET acknowledged=MAX(acknowledged,?),ack_evidence=? WHERE identity=?",
                            (generation, json.dumps(fresh), key))
            observation = self._accept_observation(key, actor["epoch"], generation, started, fresh)
            reference = {"type": "observation", "id": observation}
            if obligation is None or obligation["scope"] != self.scope(fresh):
                # Seed from the plan on fresh evidence; new head/base makes old work obsolete.
                action = (payload.get("proposal") or {}).get("next_action") or "owner_gate"
                revision = (obligation["revision"] + 1) if obligation else 1
                self._write_obligation(key, owner, revision, "actionable", action=action, evidence=[reference],
                                       scope=self.scope(fresh), pinned=self.pin(fresh), observation=observation)
            else:
                self.db.execute("UPDATE obligations SET observation=?,pinned=?,updated=? WHERE identity=?",
                                (observation, SHADOW.canonical(self.pin(fresh)), self.clock(), key))
            obligation = self.obligation(key)
            self.db.execute("UPDATE deliveries SET revision=? WHERE identity=?", (obligation["revision"], key))
            return {"acknowledged": True, "generation": generation, "head": fresh["head"], "observed": fresh,
                    "observationId": observation, "obligation": self.public_obligation(obligation)}

    def _normalize_references(self, key, owner, references, scope):
        """Validate continuation evidence references against this PR and owner."""
        if not isinstance(references, list) or not references:
            raise ValueError("a continuation needs nonempty evidenceRefs")
        normalized = []
        for reference in references:
            if not isinstance(reference, dict):
                raise ValueError("an evidence reference must be an object")
            if reference.get("type") == "observation":
                identifier = reference.get("id")
                if isinstance(identifier, bool) or not isinstance(identifier, int):
                    raise ValueError("an observation reference needs an integer id")
                accepted = self.accepted_observation(key, identifier)
                if accepted is None:
                    raise ValueError("observation reference does not resolve for this PR")
                if scope and self.scope(accepted["observed"]) != scope:
                    raise ValueError("observation reference belongs to an obsolete head or base")
                normalized.append({"type": "observation", "id": identifier})
            elif reference.get("type") == "toolResult":
                fields = ("toolCallId", "toolName", "session", "digest")
                if (reference.get("identity") != key or reference.get("session") != owner
                        or reference.get("verifiedBy") != "native-branch"
                        or not all(isinstance(reference.get(field), str) and reference[field] for field in fields)):
                    raise ValueError("tool-result reference is not a verified native result of the recorded owner")
                normalized.append({"type": "toolResult", "identity": key, "verifiedBy": "native-branch",
                                   **{field: reference[field] for field in fields}})
            else:
                raise ValueError("unsupported evidence reference type")
        return normalized

    @staticmethod
    def _continuation(continuation):
        """Validate one semantic continuation: exactly one next action or wait."""
        if not isinstance(continuation, dict):
            raise ValueError("continuation must be an object")
        has_action, has_wait = "nextAction" in continuation, "waitFor" in continuation
        if has_action == has_wait:
            raise ValueError("continuation needs exactly one of nextAction or waitFor")
        if has_action:
            action = continuation["nextAction"]
            if not isinstance(action, str) or not action.strip():
                raise ValueError("nextAction must be a nonempty semantic description")
            return ("actionable", action.strip(), None, None)
        wait = continuation["waitFor"]
        if (not isinstance(wait, dict) or wait.get("kind") not in WAIT_KINDS
                or not isinstance(wait.get("ref"), str) or not wait["ref"].strip()):
            raise ValueError(f"waitFor needs kind in {WAIT_KINDS} and a nonempty ref")
        return ("waiting", None, wait["kind"], wait["ref"].strip())

    def continue_obligation(self, key, session, continuation, delivery=None, process=None, source=None):
        """Record semantic progress for the recorded owner's obligation.

        Inside a delivery the pinned accepted read is used and no second read
        runs. Outside one, only the verified bound owner with no competing
        running admission may continue, after its own fresh read. Identical
        reports, extra reads and polls do not advance the revision.
        """
        target = self._continuation(continuation)
        record = self.ledger.get(key)
        owner = json.loads(record["context"]).get("session")
        if session != owner:
            return {"continued": False, "reason": "only the recorded owner can continue its obligation"}
        observation = None
        snapshot = None
        if delivery is None:
            live = self.db.execute("SELECT process FROM owners WHERE session=?", (session,)).fetchone()
            if not process or live is None or live["process"] != process:
                return {"continued": False, "reason": "continuation outside delivery needs the bound live owner"}
            obligation = self.obligation(key)
            captured = obligation["revision"] if obligation else None
            running = self.db.execute("SELECT running FROM deliveries WHERE identity=?", (key,)).fetchone()
            if running and running["running"]:
                return {"continued": False, "reason": "a running admission owns this obligation"}
            started = self.clock()
            snapshot = (source or self.source(key)).observe()
        with self.ledger.transaction():
            record = self.ledger.get(key)
            actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
            row = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (key,)).fetchone()
            obligation = self.obligation(key)
            if record["stopped"] or record["held"] or not actor or actor["state"] != "active":
                return {"continued": False, "reason": "stopped, held or not managed-active"}
            if delivery is not None:
                if (row is None or row["status"] != "received" or row["held"]
                        or row["generation"] != delivery.get("generation") or row["fence"] != delivery.get("fence")
                        or row["admission"] != delivery.get("admission") or row["running"] != delivery.get("admission")
                        or obligation is None or obligation["revision"] != delivery.get("revision")):
                    return {"continued": False, "reason": "delivery or obligation revision is no longer current"}
                observation = obligation["observation"]
                accepted = self.accepted_observation(key, observation) if observation else None
                if accepted is None:
                    return {"continued": False, "reason": "no pinned accepted observation for this delivery"}
                snapshot = accepted["observed"]
            else:
                if actor["update_head"] or (row is not None and row["running"]):
                    return {"continued": False, "reason": "unresolved update or competing admission"}
                if (obligation["revision"] if obligation else None) != captured:
                    return {"continued": False, "reason": "obligation changed during the fresh read"}
                if snapshot["state"] != "OPEN":
                    return {"continued": False, "reason": "PR is terminal; supervision ends at the controller"}
                if obligation is not None and obligation["scope"] != self.scope(snapshot):
                    self.db.execute("UPDATE authorities SET hint_due=COALESCE(hint_due,?) WHERE identity=?",
                                    (self.clock(), key))
                    return {"continued": False, "reason": "evidence scope moved; reassess from the new head"}
                observation = self._accept_observation(key, actor["epoch"], record["generation"], started, snapshot)
                if obligation is None:
                    plan = SHADOW.plan(None, snapshot)
                    self._write_obligation(key, owner, 1, "actionable", action=plan["next_action"],
                                           evidence=[{"type": "observation", "id": observation}],
                                           scope=self.scope(snapshot), pinned=self.pin(snapshot),
                                           observation=observation)
                    obligation = self.obligation(key)
            references = self._normalize_references(key, owner, continuation.get("evidenceRefs"), obligation["scope"])
            current = (obligation["state"], obligation["action"], obligation["wait_kind"], obligation["wait_ref"])
            if current == target:
                return {"continued": True, "changed": False, "obligation": self.public_obligation(obligation)}
            prior = {SHADOW.canonical(reference) for reference in obligation["evidence"]}
            added = [reference for reference in references if SHADOW.canonical(reference) not in prior]
            if not added:
                return {"continued": False, "reason": "a changed obligation needs new supporting evidence"}
            state, action, kind, reference = target
            self._write_obligation(key, owner, obligation["revision"] + 1, state, action=action, wait_kind=kind,
                                   wait_ref=reference, evidence=obligation["evidence"] + added,
                                   scope=obligation["scope"], pinned=self.pin(snapshot), observation=observation)
            obligation = self.obligation(key)
            # A new verified revision starts a new retry budget.
            self.db.execute("UPDATE deliveries SET revision=?,attempts=0 WHERE identity=?",
                            (obligation["revision"], key))
            return {"continued": True, "changed": True, "obligation": self.public_obligation(obligation),
                    "observationId": observation}

    def upgrade(self, lease_probe=None):
        """Upgrade an offline managed version-1 store to version 2 in one transaction.

        The caller must positively exclude every actor that could hold the
        file: the controller and standalone host locks, every per-PR mutation
        guard, every owner activation guard, no recorded owned activation and
        a free native lease for every recorded owner. If exclusion cannot be
        established, nothing is migrated.
        """
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == MANAGED_SCHEMA:
            return {"upgraded": False, "schema": MANAGED_SCHEMA}
        if version != 1:
            raise ValueError("only a managed version-1 store can be upgraded")
        probe = lease_probe or native_lease
        locks = []
        try:
            for suffix in (".actor-lock", ".host-lock"):
                locks.append(exclusive_lock(str(self.ledger.path) + suffix))
            identities = [row[0] for row in self.db.execute("SELECT identity FROM records")]
            for key in identities:
                locks.append(exclusive_lock(str(self.ledger.path) + "." + hashlib.sha256(key.encode()).hexdigest()
                                            + ".mutation"))
            sessions = [row[0] for row in self.db.execute("SELECT session FROM owners")]
            for session in sessions:
                locks.append(exclusive_lock(str(self.ledger.path) + "." + hashlib.sha256(session.encode()).hexdigest()
                                            + ".activation"))
            if self.db.execute("SELECT 1 FROM activations LIMIT 1").fetchone():
                raise RuntimeError("an owned activation has unresolved termination evidence")
            for session in sessions:
                if probe(session) != {"held": [], "unknown": []}:
                    raise RuntimeError("an owner session is held or its lease is unknown")
            with self.ledger.transaction():
                self._create_schema()
                self.inbox = INBOX.Inbox(self.ledger.path, connection=self.db)
                for row in list(self.db.execute("SELECT identity,payload FROM deliveries")):
                    try:
                        payload = json.loads(row["payload"])
                    except ValueError:
                        continue
                    if not isinstance(payload, dict) or payload.get("kind") != "pr-supervisor-work":
                        continue
                    payload["version"] = PAYLOAD_VERSION
                    # Old queued prompts and tokens lose all authority; progress,
                    # retries, holds and stops are kept.
                    self.db.execute("""UPDATE deliveries SET payload=?,fence=fence+1,admission=NULL,running=NULL,
                        status=CASE WHEN status='admitted' THEN 'pending' ELSE status END WHERE identity=?""",
                        (json.dumps(payload), row["identity"]))
                self.db.execute("UPDATE authorities SET legacy_delivery=NULL,legacy_running=0,legacy_deadline=NULL,"
                                "legacy_active=NULL")
                self.db.execute(f"PRAGMA user_version={MANAGED_SCHEMA}")
            return {"upgraded": True, "schema": MANAGED_SCHEMA}
        finally:
            for lock in reversed(locks):
                lock.close()

    def inspect(self, key):
        """Read known nonsecret identity and state without GitHub or a repair write.

        A damaged record still reports its identity, stop and hold so an
        explicit stop remains available.
        """
        row = self.db.execute("SELECT * FROM records WHERE identity=?", (key,)).fetchone()
        if row is None:
            return {"identity": key, "registered": False}
        result = {"identity": key, "registered": True, "stopped": row["stopped"], "held": row["held"],
                  "generation": row["generation"], "degraded": row["degraded"],
                  "outage": {"start": row["gap_start"], "end": row["gap_end"]}, "diagnostics": []}
        try:
            context = json.loads(row["context"])
            result["owner"] = context.get("session") if isinstance(context, dict) else None
            result["worktree"] = context.get("worktree") if isinstance(context, dict) else None
        except ValueError:
            result["diagnostics"].append("recorded task context is damaged")
        try:
            result["observed"] = json.loads(row["observed"]) if row["observed"] else None
            result["observed_at"] = row["last_observed"]
        except ValueError:
            result["diagnostics"].append("recorded observation is damaged")
        actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
        result["authority"] = ({"state": actor["state"], "epoch": actor["epoch"], "error": actor["error"],
                                "update_pending": bool(actor["update_head"])} if actor else None)
        result["control"] = ({"operation": actor["control_operation"], "fence": actor["control_epoch"],
                              "drain": actor["control_drain"],
                              **({"diagnostic": actor["control_diagnostic"]} if actor["control_diagnostic"] else {})}
                             if actor and actor["control_operation"] else None)
        delivery = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (key,)).fetchone()
        result["delivery"] = ({field: delivery[field] for field in
                               ("generation", "fence", "status", "attempts", "last_error")}
                              | {"running": bool(delivery["running"])} if delivery else None)
        try:
            result["obligation"] = self.public_obligation(self.obligation(key))
        except ValueError:
            result["obligation"] = None
            result["diagnostics"].append("recorded obligation is damaged")
        handoff = self.db.execute("SELECT direction,phase,transition,diagnostic FROM handoffs WHERE identity=?", (key,)).fetchone()
        result["handoff"] = dict(handoff) if handoff else None
        result["host_running"] = self.host_running()
        return result

    def coverage(self, state):
        """Report actual coverage: managed active, a verified legacy route, or a concrete gap."""
        authority = state.get("authority") or {}
        if state.get("stopped"):
            return {"kind": "gap", "reason": "supervision stopped"}
        if state.get("held"):
            return {"kind": "gap", "reason": "supervision held"}
        if authority.get("state") == "active":
            if state.get("host_running"):
                return {"kind": "managed-active"}
            return {"kind": "gap", "reason": "managed authority without a running lifecycle controller"}
        if authority.get("state") in ("transferring", "rollback"):
            return {"kind": "gap", "reason": f"authority handoff is {authority['state']}; work stays fenced"}
        return {"kind": "legacy", "reason": "legacy route remains authoritative; verify its actors in the owner runtime"}

    def details(self, key, outcome, evidence=None, fresh=False, diagnostics=()):
        """Assemble the structured supervision result without caller-supplied fence fields."""
        state = self.inspect(key)
        observed = evidence if evidence is not None else state.get("observed")
        result = {"identity": key, "outcome": outcome, "coverage": self.coverage(state),
                  "stopped": state.get("stopped"), "held": state.get("held"),
                  "observation": {"time": state.get("observed_at"), "interval": SHADOW.INTERVAL,
                                  "outage": state.get("outage")},
                  "control": state.get("control"), "obligation": state.get("obligation"),
                  "handoff": state.get("handoff"),
                  "diagnostics": list(state.get("diagnostics", [])) + list(diagnostics)}
        # Fresh evidence and historical evidence never share a key.
        if observed is not None:
            summary = {"head": observed.get("head"), "base": observed.get("base"),
                       "baseTip": observed.get("base_sha"), "state": observed.get("state"),
                       "currency": observed.get("currency"), "ancestry": observed.get("ancestry"),
                       "ci": observed.get("ci"), "inventory": observed.get("inventory"),
                       "failures": observed.get("failures"), "feedback": observed.get("feedback"),
                       "metadata": observed.get("metadata")}
            result["fresh" if fresh else "historical"] = summary
        obligation = state.get("obligation")
        result["next"] = self.next_obligation(state, obligation)
        return result

    @staticmethod
    def next_obligation(state, obligation):
        """Name the next unmet action; readiness never ends supervision."""
        if state.get("stopped"):
            return {"kind": "none", "reason": "stopped or terminal"}
        if state.get("held"):
            return {"kind": "held", "reason": state["held"]}
        if obligation is None:
            return {"kind": "observe", "reason": "no obligation recorded"}
        if obligation["state"] == "actionable":
            return {"kind": "action", "action": obligation["nextAction"]}
        if obligation["state"] == "waiting":
            return {"kind": "wait", "waitFor": obligation["waitFor"]}
        return {"kind": "none", "reason": obligation["state"]}

    def observe_only(self, key, source=None):
        """Read current evidence for a caller without a bound delivery; commit nothing."""
        try:
            fresh = (source or self.source(key)).observe()
        except SHADOW.ObservationError as error:
            return self.details(key, "unknown", diagnostics=[str(error)])
        return self.details(key, "observed", evidence=fresh, fresh=True)

    def supervise(self, key, session, process=None, delivery=None, continuation=None, source=None):
        """Run the reconcile operation for one caller under the recorded ownership.

        A bound delivery is acknowledged with one fresh read; a continuation in
        that turn reuses the pinned result. Another session or an unbound call
        only observes. Controller currency work stays on the controller path.
        """
        state = self.inspect(key)
        if not state["registered"]:
            return self.details(key, "unknown", diagnostics=["PR is not registered"])
        if state.get("stopped"):
            return self.details(key, "fenced")
        owner = state.get("owner") == session
        authority = (state.get("authority") or {}).get("state")
        if not owner or authority != "active":
            result = self.observe_only(key, source)
            if not owner:
                result["diagnostics"].append("caller is not the recorded owner; observation only")
            return result
        diagnostics = []
        if delivery is not None and state["delivery"] and state["delivery"]["status"] == "admitted":
            acknowledged = self.acknowledge(key, delivery.get("generation"), delivery.get("fence"),
                                            delivery.get("admission"), source=source, session=session)
            if not acknowledged["acknowledged"]:
                return self.details(key, "fenced", diagnostics=[acknowledged["reason"]])
            delivery = {**delivery, "revision": acknowledged["obligation"]["revision"]}
            result = self.details(key, "observed", evidence=acknowledged["observed"], fresh=True)
            result["observationId"] = acknowledged["observationId"]
            if continuation is not None:
                continued = self.continue_obligation(key, session, continuation, delivery=delivery)
                result["continuation"] = continued
                result["obligation"] = continued.get("obligation", result["obligation"])
                result["next"] = self.next_obligation(state, result["obligation"])
            return result
        if continuation is not None:
            try:
                continued = self.continue_obligation(key, session, continuation, delivery=delivery,
                                                     process=process, source=source)
            except SHADOW.ObservationError as error:
                return self.details(key, "unknown", diagnostics=[str(error)])
            outcome = "observed" if continued.get("continued") else "fenced"
            observation = (self.accepted_observation(key, continued["observationId"])
                           if continued.get("observationId") else None)
            result = self.details(key, outcome, evidence=observation["observed"] if observation else None,
                                  fresh=observation is not None and delivery is None,
                                  diagnostics=[] if continued.get("continued") else [continued["reason"]])
            result["continuation"] = continued
            return result
        if delivery is not None:
            # The same turn after acceptance: return the pinned result, no second read.
            obligation = self.obligation(key)
            pinned = (self.accepted_observation(key, obligation["observation"])
                      if obligation and obligation["observation"] else None)
            result = self.details(key, "observed", evidence=pinned["observed"] if pinned else None,
                                  diagnostics=diagnostics)
            if pinned:
                result["observationId"] = pinned["observationId"]
            return result
        return self.observe_only(key, source)

    def _accept_observation(self, key, epoch, generation, started, snapshot):
        """Insert one immutable accepted snapshot inside the caller's transaction."""
        cursor = self.db.execute("""INSERT INTO accepted_observations
            (identity,epoch,generation,observation_started,accepted,snapshot) VALUES (?,?,?,?,?,?)""",
            (key, epoch, generation, started, self.clock(), SHADOW.canonical(snapshot)))
        return cursor.lastrowid

    def accepted_observation(self, key, observation_id):
        """Resolve an ACK's evidence reference for this PR identity, or return None.

        A reference never resolves under another PR identity and never falls
        back to the latest acknowledgment.
        """
        row = self.db.execute("SELECT * FROM accepted_observations WHERE id=? AND identity=?",
                              (observation_id, key)).fetchone()
        if row is None:
            return None
        return {"observationId": row["id"], "identity": row["identity"], "epoch": row["epoch"],
                "generation": row["generation"], "observation_started": row["observation_started"],
                "accepted": row["accepted"], "observed": json.loads(row["snapshot"])}

    def legacy_wake(self, key, operation, token=None, epoch=None, context=None):
        """Lease queued old-route wakes without expiring already-running owner work."""
        with self.ledger.transaction():
            record = self.ledger.get(key)
            actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
            if actor is None:
                return {"authorized":False}
            if operation == "finish":
                self.db.execute("UPDATE authorities SET legacy_active=NULL WHERE identity=? AND legacy_active=?", (key, token))
                self.db.execute("""UPDATE authorities SET legacy_delivery=NULL,legacy_running=0,
                    legacy_deadline=NULL,legacy_context=NULL,legacy_attempts=0,error=NULL
                    WHERE identity=? AND legacy_delivery=? AND epoch=?""", (key,token,epoch))
                return {"authorized":False}
            allowed = not record["stopped"] and not record["held"] and actor["state"] == "shadow"
            if operation in ("admit","retry"):
                if not allowed or actor["legacy_running"]:
                    return {"authorized":False}
                if operation == "retry" and (actor["legacy_delivery"] != token or actor["epoch"] != epoch):
                    return {"authorized":False}
                saved = json.loads(actor["legacy_context"]) if actor["legacy_context"] else None
                if actor["legacy_delivery"] and actor["legacy_deadline"] and actor["legacy_deadline"] > self.clock():
                    return {"authorized":False,"pending":True,"identity":key,"token":actor["legacy_delivery"],
                            "epoch":actor["epoch"],"deadline":actor["legacy_deadline"],"context":saved}
                context = saved or context
                if (not isinstance(context,dict) or set(context) != {"message","delaySeconds"}
                        or not isinstance(context["message"],str) or not context["message"].strip()
                        or type(context["delaySeconds"]) is not int or not 1 <= context["delaySeconds"] <= 86400):
                    raise ValueError("legacy wake requires its original message and bounded delay")
                attempts = actor["legacy_attempts"] + 1 if actor["legacy_delivery"] else 1
                if attempts > 5:
                    self.db.execute("UPDATE authorities SET error='legacy wake retry limit reached; owner recovery required' WHERE identity=?", (key,))
                    return {"authorized":False,"error":"legacy wake retry limit reached; owner recovery required"}
                token = str(uuid.uuid4())
                deadline = self.clock() + SHADOW.INTERVAL
                self.db.execute("""UPDATE authorities SET legacy_delivery=?,legacy_running=0,legacy_deadline=?,
                    legacy_context=?,legacy_attempts=?,error=NULL WHERE identity=?""",
                    (token,deadline,json.dumps(context),attempts,key))
                return {"authorized":True,"identity":key,"token":token,"epoch":actor["epoch"],
                        "deadline":deadline,"context":context}
            if operation not in ("start","check"):
                raise ValueError("unknown legacy-wake operation")
            allowed = (allowed and actor["legacy_delivery"] == token and actor["epoch"] == epoch
                       and (actor["legacy_running"] or (actor["legacy_deadline"] or 0) > self.clock()))
            if allowed and operation == "start":
                self.db.execute("UPDATE authorities SET legacy_running=1,legacy_active=? WHERE identity=?", (token, key))
            return {"authorized":bool(allowed)}

    def recover_legacy(self, session):
        """Return only this owner's queued, nonrunning legacy work for managed retry."""
        pending = []
        for row in self.db.execute("""SELECT records.identity,context,stopped,held,authorities.*
                FROM records JOIN authorities USING(identity) WHERE state='shadow'
                AND legacy_delivery IS NOT NULL AND legacy_running=0"""):
            if row["stopped"] or row["held"] or json.loads(row["context"]).get("session") != session:
                continue
            if row["legacy_context"] and row["legacy_deadline"]:
                pending.append({"identity":row["identity"],"token":row["legacy_delivery"],"epoch":row["epoch"],
                                "deadline":row["legacy_deadline"],"context":json.loads(row["legacy_context"])})
        return pending

    def authorize_handoff(self, key, direction, reason):
        """Record an operator-authorized route change for the recorded owner to perform.

        This is the only authorization a handoff accepts. A PR write, a
        worktree argument or the presence of a database is not one.
        """
        if direction not in ("active", "shadow") or not isinstance(reason, str) or not reason.strip():
            raise ValueError("handoff authorization needs direction active or shadow and a reason")
        with self.ledger.transaction():
            record = self.ledger.get(key)
            if record["stopped"]:
                raise ValueError("a stopped PR cannot change route")
            current = self.db.execute("SELECT * FROM handoffs WHERE identity=?", (key,)).fetchone()
            # A fenced, unfinished transfer may be rolled back; nothing else may
            # replace a handoff that is still in progress.
            recoverable = (current and direction == "shadow" and current["direction"] == "active"
                           and current["phase"] == "fenced")
            if current and current["phase"] not in ("authorized", "complete", "terminal") and not recoverable:
                raise ValueError("an earlier handoff is still in progress; finish or diagnose it first")
            self.db.execute("""INSERT INTO handoffs(identity,direction,reason,authorized,phase)
                VALUES (?,?,?,?,'authorized') ON CONFLICT(identity) DO UPDATE SET direction=excluded.direction,
                reason=excluded.reason,authorized=excluded.authorized,transition=NULL,control_epoch=NULL,
                phase='authorized',plan=NULL,diagnostic=NULL""", (key, direction, reason.strip(), self.clock()))
        return self.handoff(key)

    def handoff(self, key):
        """Return the recorded handoff row, or None."""
        row = self.db.execute("SELECT * FROM handoffs WHERE identity=?", (key,)).fetchone()
        return dict(row) if row else None

    def _require_handoff(self, key, direction):
        handoff = self.handoff(key)
        if not handoff or handoff["direction"] != direction or handoff["phase"] in ("complete", "terminal"):
            raise PermissionError(f"route change to {direction} needs an authorized handoff for the recorded owner")
        return handoff

    def _handoff_diagnostic(self, key, diagnostic, phase=None):
        with self.ledger.transaction():
            self.db.execute("UPDATE handoffs SET diagnostic=?,phase=COALESCE(?,phase) WHERE identity=?",
                            (diagnostic, phase, key))

    def record_effect(self, key, transition, actor, action, phase):
        """Persist one owner-side effect intent or verified completion for a transition.

        An intent is admitted only under the current transition and control
        fence with no stop or hold. Returns the stored state.
        """
        if phase not in ("intent", "complete", "ambiguous"):
            raise ValueError("effect phase must be intent, complete or ambiguous")
        with self.ledger.transaction():
            handoff = self.handoff(key)
            record = self.ledger.get(key)
            authority = self.db.execute("SELECT state,epoch,control_epoch FROM authorities WHERE identity=?",
                                        (key,)).fetchone()
            current = self.db.execute("""SELECT state FROM handoff_effects WHERE identity=? AND transition=?
                AND actor=? AND action=?""", (key, transition, actor, action)).fetchone()
            if current and current["state"] == "complete":
                return "complete"
            if phase == "intent":
                if (not handoff or handoff["transition"] != transition or record["stopped"] or record["held"]
                        or authority["control_epoch"] != handoff["control_epoch"]):
                    raise SHADOW.Fenced("effect is not admitted under the current transition and control fence")
            elif not current:
                raise ValueError("an effect outcome needs a recorded intent")
            self.db.execute("""INSERT INTO handoff_effects(identity,transition,actor,action,state,updated)
                VALUES (?,?,?,?,?,?) ON CONFLICT(identity,transition,actor,action)
                DO UPDATE SET state=excluded.state,updated=excluded.updated""",
                (key, transition, actor, action, phase, self.clock()))
            return phase

    def effect_state(self, key, transition, actor, action):
        """Return the stored effect state for one actor, or None."""
        row = self.db.execute("""SELECT state FROM handoff_effects WHERE identity=? AND transition=?
            AND actor=? AND action=?""", (key, transition, actor, action)).fetchone()
        return row["state"] if row else None

    def _service_effect(self, key, transition, service, action, control, context):
        """Stop or restart one exact service once, verifying first on any retry."""
        actor = f"service:{service}"
        state = self.effect_state(key, transition, actor, action)
        if state == "complete":
            return
        if state == "ambiguous":
            raise RuntimeError(f"service {json.dumps(service)} {action} outcome is ambiguous; transition stays fenced")
        wanted = "stopped" if action == "stop" else "running"
        if state == "intent":
            try:
                observed = control("inspect", service, context)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                observed = None
            if observed == wanted:
                self.record_effect(key, transition, actor, action, "complete")
                return
            if observed not in ("stopped", "running"):
                self.record_effect(key, transition, actor, action, "ambiguous")
                raise RuntimeError(f"service {json.dumps(service)} {action} outcome is unknown; never repeated blindly")
        self.record_effect(key, transition, actor, action, "intent")
        # The control call verifies its postcondition before it returns.
        control(action, service, context)
        self.record_effect(key, transition, actor, action, "complete")

    def prepare_transfer(self, key, services, cancelled_timers, watches=None):
        """Persist rollback identity and fence the source before any legacy effect."""
        if not self.db.execute("SELECT 1 FROM authorities WHERE identity=?", (key,)).fetchone():
            return {"refused":"PR has no active-controller registration"}
        if not self.host_running():
            raise RuntimeError("active lifecycle controller is unavailable; keep the prior route authoritative")
        with self.mutation_guard(key), self.ledger.transaction():
            record = self.ledger.get(key)
            actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
            if actor["state"] == "active":
                return self.status(key)
            self._require_handoff(key, "active")
            if record["stopped"] or record["held"]:
                raise ValueError("stopped or held PR cannot transfer")
            if actor["legacy_running"]:
                raise ValueError("legacy owner work is running; drain it before transfer")
            inventory = {"services": services, "timers": cancelled_timers, "watches": watches or []}
            if actor["state"] == "transferring":
                # A retry keeps the first saved inventory and fence; it is the only rollback map.
                try:
                    saved = json.loads(actor["legacy"])
                except (TypeError, ValueError):
                    saved = None
                if not isinstance(saved, dict):
                    return {"refused": "saved rollback inventory is missing or unreadable"}
                if saved != json.loads(json.dumps(inventory)):
                    return {"refused": "transfer retry does not match the saved rollback inventory"}
                return self.status(key)
            self.db.execute("""UPDATE authorities SET state='transferring',epoch=epoch+1,legacy=?,error=NULL,
                legacy_delivery=NULL,legacy_running=0,legacy_deadline=NULL,
                legacy_context=NULL,legacy_attempts=0 WHERE identity=?""",
                (json.dumps(inventory), key))
            self.db.execute("UPDATE records SET epoch=epoch+1,lease_owner=NULL,lease_until=0 WHERE identity=?", (key,))
            fenced = self.db.execute("SELECT epoch,control_epoch FROM authorities WHERE identity=?", (key,)).fetchone()
            self.db.execute("""UPDATE handoffs SET transition=?,control_epoch=?,phase='fenced',diagnostic=NULL
                WHERE identity=?""", (fenced["epoch"], fenced["control_epoch"], key))
        return self.status(key)

    def transfer(self, key, services, cancelled_timers, process_control=None, watches=None, timeout=30):
        """Fence, drain and stop verified legacy actors, then publish one authority by compare-and-set."""
        prepared = self.prepare_transfer(key, services, cancelled_timers, watches)
        if "refused" in prepared or prepared["authority"]["state"] == "active":
            return prepared
        handoff = self.handoff(key)
        transition = handoff["transition"]
        context = json.loads(prepared["context"])
        control = process_control or service_control
        try:
            phase, diagnostic = self.drain_work(key, timeout=timeout)
            if phase != "complete":
                raise RuntimeError(f"source drain {phase}: {diagnostic}")
            saved = json.loads(prepared["authority"]["legacy"])
            for service in saved.get("services", []):
                self._service_effect(key, transition, service, "stop", control, context)
            if not self.host_running():
                raise RuntimeError("active lifecycle controller is unavailable; transition stays fenced")
            # Fresh state is required before activation, not a stale transfer receipt.
            snapshot = self.source(key).observe()
            with self.ledger.transaction():
                record = self.ledger.get(key)
                if record["stopped"] or record["held"]:
                    raise ValueError("PR stopped or held during transfer")
                if snapshot["state"] != "OPEN":
                    # Terminal evidence fences instead of activating either route.
                    self.db.execute("UPDATE records SET stopped=?,epoch=epoch+1 WHERE identity=?",
                                    (snapshot["state"].lower(), key))
                    self._persist(self.ledger.get(key))
                    self.db.execute("UPDATE handoffs SET phase='terminal' WHERE identity=?", (key,))
                    return self.status(key)
                current = self.handoff(key)
                if not current or current["direction"] != "active" or current["transition"] != transition:
                    # A rollback authorized while this transfer ran supersedes it.
                    raise SHADOW.Fenced("the handoff was superseded before publication")
                published = self.db.execute("""UPDATE authorities SET state='active',epoch=epoch+1
                    WHERE identity=? AND state='transferring' AND epoch=? AND update_head IS NULL
                    AND control_epoch IS ?""", (key, transition, handoff["control_epoch"])).rowcount
                if published != 1:
                    raise SHADOW.Fenced("transfer was superseded or its control fence changed")
                # Rollback fences transport permanently; only this serialized,
                # authorized retransfer can create a new transport incarnation.
                self.db.execute("""UPDATE deliveries SET status='pending',fence=fence+1,
                    admission=NULL,attempts=0,next_attempt=?,receipt=NULL,last_error=NULL
                    WHERE identity=? AND status='stopped'""", (self.clock(), key))
                if self.db.execute("SELECT 1 FROM deliveries WHERE identity=?", (key,)).fetchone():
                    self.db.execute("""UPDATE records SET observed=?,proposal=?,generation=generation+1,
                        last_observed=? WHERE identity=?""",
                        (SHADOW.canonical(snapshot), SHADOW.canonical(SHADOW.plan(None, snapshot)), self.clock(), key))
                    self._persist(self.ledger.get(key))
                self.db.execute("UPDATE records SET next_due=? WHERE identity=?", (self.clock(), key))
                self.db.execute("UPDATE handoffs SET phase='complete',diagnostic=NULL WHERE identity=?", (key,))
            return self.status(key)
        except BaseException as error:
            with self.ledger.transaction():
                self.db.execute("UPDATE authorities SET error='transfer incomplete; legacy actors may be stopped' WHERE identity=?", (key,))
                self.db.execute("UPDATE handoffs SET diagnostic=? WHERE identity=?",
                                (f"transfer stopped: {type(error).__name__}; transition stays fenced", key))
            raise

    def rollback(self, key, process_control=None, timeout=30):
        """Fence the managed actor, drain it, publish shadow by compare-and-set, then restore saved actors."""
        control = process_control or service_control
        with self.mutation_guard(key):
            with self.ledger.transaction():
                actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
                if actor is None:
                    return {"restored":False,"reason":"PR has no active-controller registration","timers":[]}
                record = self.ledger.get(key)
                if record["stopped"] or record["held"]:
                    # Stop and hold already fence managed work; rollback never clears them.
                    return {"restored": False, "reason": "stop/hold preserved; managed work stays fenced", "timers": []}
                handoff = self.handoff(key)
                resuming = actor["state"] == "shadow" and handoff and handoff["phase"] == "restoring"
                if not resuming:
                    self._require_handoff(key, "shadow")
                    if actor["state"] == "shadow":
                        # Already on the legacy route: nothing to fence or restore twice.
                        self.db.execute("UPDATE handoffs SET phase='complete',diagnostic=NULL WHERE identity=?", (key,))
                        return {"restored": True, "phase": "complete", "reason": "legacy route already authoritative",
                                "timers": [], "watches": []}
                    if actor["state"] != "rollback":
                        self.db.execute("UPDATE authorities SET state='rollback',epoch=epoch+1 WHERE identity=?", (key,))
                        self.db.execute("UPDATE records SET epoch=epoch+1,lease_owner=NULL,lease_until=0 WHERE identity=?", (key,))
                    if self.db.execute("SELECT 1 FROM deliveries WHERE identity=?", (key,)).fetchone():
                        self.inbox.stop(key)
                    fenced = self.db.execute("SELECT epoch,control_epoch,legacy FROM authorities WHERE identity=?",
                                             (key,)).fetchone()
                    if not handoff["transition"] or handoff["phase"] == "authorized":
                        # The restoration plan is saved before the target commit.
                        self.db.execute("""UPDATE handoffs SET transition=?,control_epoch=?,phase='fenced',plan=?
                            WHERE identity=?""", (fenced["epoch"], fenced["control_epoch"], fenced["legacy"], key))
        handoff = self.handoff(key)
        record = self.ledger.get(key)
        if record["stopped"] or record["held"]:
            return {"restored": False, "reason": "stop/hold preserved; managed work stays fenced", "timers": []}
        plan = json.loads(handoff["plan"] or "{}")
        transition = handoff["transition"]
        context = json.loads(record["context"])
        if handoff["phase"] == "fenced":
            phase, diagnostic = self.drain_work(key, timeout=timeout)
            if phase != "complete":
                self._handoff_diagnostic(key, f"managed drain {phase}: {diagnostic}")
                return {"restored": False, "reason": diagnostic, "timers": []}
            snapshot = self.source(key).observe()
            if snapshot["state"] != "OPEN" or snapshot["currency"] == "conflict":
                self._handoff_diagnostic(key, "terminal PR or conflict; old actor remains stopped")
                return {"restored": False, "reason": "terminal PR or conflict; old actor remains stopped", "timers": []}
            with self.ledger.transaction():
                record = self.ledger.get(key)
                published = self.db.execute("""UPDATE authorities SET state='shadow',error=NULL
                    WHERE identity=? AND state='rollback' AND epoch=? AND control_epoch IS ?""",
                    (key, transition, handoff["control_epoch"])).rowcount
                if record["stopped"] or record["held"] or published != 1:
                    raise SHADOW.Fenced("rollback was superseded, stopped or held before publication")
                self.db.execute("UPDATE handoffs SET phase='restoring' WHERE identity=?", (key,))
        try:
            for service in plan.get("services", []):
                self._service_effect(key, transition, service, "restart", control, context)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, SHADOW.Fenced) as error:
            self._handoff_diagnostic(key, f"restoration incomplete: {error}; coverage gap reported")
            return {"restored": False, "phase": "restoring", "reason": str(error), "timers": [], "watches": [],
                    "transition": transition}
        pending = {name: plan.get(name, []) if self.effect_state(key, transition, name, "restore") != "complete" else []
                   for name in ("timers", "watches")}
        restored = not pending["timers"] and not pending["watches"]
        if restored:
            with self.ledger.transaction():
                self.db.execute("UPDATE handoffs SET phase='complete',diagnostic=NULL WHERE identity=?", (key,))
        legacy = json.loads(self.db.execute("SELECT legacy FROM authorities WHERE identity=?", (key,)).fetchone()[0])
        return {"restored": restored, "phase": "complete" if restored else "restoring", "transition": transition,
                "timers": pending["timers"], "watches": pending["watches"],
                "timerIds": legacy.get("restored_timer_ids", []), "watchKeys": legacy.get("restored_watch_keys", []),
                "limitation": "old Omp route cannot cold-resume an owner after shutdown"}

    def complete_rollback(self, key, timer_ids, watch_keys=None):
        """Persist verified owner-side timer and watch restoration for the current transition."""
        with self.ledger.transaction():
            actor = self.db.execute("SELECT * FROM authorities WHERE identity=?", (key,)).fetchone()
            handoff = self.handoff(key)
            if actor is None or actor["state"] != "shadow" or not handoff or handoff["phase"] != "restoring":
                raise SHADOW.Fenced("rollback authority changed before timer restoration")
            legacy = json.loads(actor["legacy"])
            legacy.update(timers_restored=True,restored_timer_ids=timer_ids,
                          watches_restored=True,restored_watch_keys=watch_keys or [])
            self.db.execute("UPDATE authorities SET legacy=? WHERE identity=?", (json.dumps(legacy),key))
            for name in ("timers", "watches"):
                self.db.execute("""INSERT INTO handoff_effects(identity,transition,actor,action,state,updated)
                    VALUES (?,?,?,'restore','complete',?) ON CONFLICT(identity,transition,actor,action)
                    DO UPDATE SET state='complete',updated=excluded.updated""",
                    (key, handoff["transition"], name, self.clock()))
            self.db.execute("UPDATE handoffs SET phase='complete',diagnostic=NULL WHERE identity=?", (key,))
        return {"restored":True}

class DeliveryHost:
    """Keep owned RPC work off the reconciliation loop without duplicate launches."""

    def __init__(self, actor, lease_probe=None):
        self.actor = actor
        self.executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="pr-owner")
        self.running = {}
        self.lease_probe = lease_probe or native_lease

    def _activate(self, owner):
        inbox = INBOX.Inbox(self.actor.ledger.path)
        try:
            return HOST.deliver(inbox, owner, "omp", clock=self.actor.clock)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, TimeoutError) as error:
            return f"degraded:{getattr(error, 'code', type(error).__name__)}"
        finally:
            inbox.close()

    def poll(self):
        """Dispatch one cold activation per free owner and retain live owners."""
        events = []
        for session, future in list(self.running.items()):
            if future.done():
                outcome = future.result()
                del self.running[session]
                events.append({"session":session,"outcome":outcome})
        # Reclaim a proven-dead owner's running marker before choosing due work.
        events += [event for event in HOST.reclaim(self.actor.inbox, self.lease_probe, self.actor.clock)
                   if event["session"] not in self.running]
        for session in self.actor.inbox.due_sessions(self.actor.clock()):
            if session in self.running:
                continue
            owner = self.actor.db.execute("SELECT * FROM owners WHERE session=?", (session,)).fetchone()
            if owner is None:
                self.actor.db.execute("""UPDATE deliveries SET last_error='owner-context-unavailable',attempts=attempts+1,
                    next_attempt=? WHERE session=? AND status IN ('pending','admitted') AND attempts<5""", (self.actor.clock() + 120, session))
                events.append({"session":session,"outcome":"owner-context-unavailable"})
            elif owner["heartbeat"] <= self.actor.clock() - 10:
                self.running[session] = self.executor.submit(self._activate, dict(owner))
        return events

    def close(self):
        """Retain admitted owner work until it settles, rather than timing it out."""
        self.executor.shutdown(wait=True)


def exclusive_lock(path):
    """Take one nonblocking exclusive file lock or fail; the caller closes it."""
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    handle = os.fdopen(descriptor, "r+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise RuntimeError("a store actor still holds its lock; upgrade refused")
    return handle


def native_lease(session):
    """Return Omp's native lease result for one session; failure is not a free lease."""
    result = subprocess.run(["omp", "session", "lease", "--json", "--", session],
                            capture_output=True, text=True, check=True, timeout=15)
    return json.loads(result.stdout)


def service_control(operation, service, context):
    """Stop, restart or inspect only an exact owned Omp actor; never retain its environment.

    `inspect` returns "running" or "stopped" without changing the actor.
    """
    info = subprocess.run(["omp", "ps", "info", service, "--dir", context["worktree"], "--json"],
                          capture_output=True, text=True, check=True, timeout=15)
    metadata = json.loads(info.stdout)
    if (metadata.get("owner") != context["session"] or metadata.get("cwd") != context["worktree"]
            or metadata.get("key") != service):
        raise ValueError("legacy service is not owned by this PR context")
    # Raw info includes inherited environment. Never publish or persist it.
    if operation == "inspect":
        return "running" if metadata.get("pids") else "stopped"
    del info, metadata
    subprocess.run(["omp", "ps", operation, service, "--dir", context["worktree"]],
                   check=True, capture_output=True, text=True, timeout=30)
    checked = subprocess.run(["omp", "ps", "info", service, "--dir", context["worktree"], "--json"],
                             check=True, capture_output=True, text=True, timeout=15)
    running = bool(json.loads(checked.stdout).get("pids"))
    if (operation == "stop" and running) or (operation == "restart" and not running):
        raise RuntimeError("legacy actor did not reach the requested stopped/running state")


class UpdateConflict(SHADOW.ObservationError):
    """Report a server update-branch refusal because the PR conflicts with its base."""


class GitHub(SHADOW.GitHub):
    """Extend authoritative reads with only the server update-branch mutation."""

    def contains_conflict_commit(self, evidence, observed):
        """Prove the admitted commit is an ancestor of the exact live head ref."""
        try:
            host, repository = evidence["head_repo"].split("/", 1)
            ref = evidence["head_ref"]
            ancestor = SHADOW._sha(evidence["expected_commit"])
            observed = SHADOW._sha(observed)
            if host != self.host or not ref.startswith("refs/heads/"):
                raise ValueError
            reader = SHADOW.GitHub(host, repository, self.number, self.owner)
            route = f"branches/{quote(ref.removeprefix('refs/heads/'), safe='')}"
            if reader.api(route)["commit"]["sha"] != observed:
                return False
            comparison = reader.api(f"compare/{ancestor}...{observed}")
            return (comparison["merge_base_commit"]["sha"] == ancestor and
                    reader.api(route)["commit"]["sha"] == observed)
        except (KeyError, TypeError, ValueError, AttributeError):
            raise SHADOW.ObservationError("conflict publication ancestry unavailable") from None

    def update(self, head):
        """Fence server-side update-branch against a changed head."""
        command = ["gh", "api", "--hostname", self.host, "--method", "PUT",
                   f"/repos/{self.repository}/pulls/{self.number}/update-branch",
                   "-f", f"expected_head_sha={head}"]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=20)
        except subprocess.CalledProcessError as error:
            # Only the conflict classification is kept; server text is not persisted.
            if "Cannot update PR branch due to conflicts" in (error.stderr or "") + (error.stdout or ""):
                raise UpdateConflict("server update-branch reported a base conflict") from error
            raise SHADOW.ObservationError("server update-branch unavailable; reread before retry") from error
        except (OSError, subprocess.SubprocessError) as error:
            raise SHADOW.ObservationError("server update-branch unavailable; reread before retry") from error


def supervise_request(actor, request):
    """Dispatch one runtime supervise request; the runtime supplies binding evidence.

    The request carries the normalized identity, operation, the caller's
    session and process, its current delivery binding if any, and an optional
    continuation or control reason. Callers never supply generation,
    admission or fence values of their own; the runtime reads them from its
    bound delivery.
    """
    key = request["identity"]
    operation = request.get("operation", "reconcile")
    session = request.get("session")
    if operation == "inspect":
        return actor.details(key, "unknown")
    if operation in ("hold", "release", "stop"):
        reason = request.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("a nonempty reason is required for this control")
        state = actor.inspect(key)
        if not state["registered"]:
            raise ValueError("PR is not registered")
        # A damaged record whose owner is unknown can still be stopped: a stop
        # only fences work and never grants any.
        damaged = state.get("owner") is None and operation == "stop"
        if state.get("owner") != session and not damaged:
            raise PermissionError("only the recorded owner can control its PR")
        actor.control(key, operation, reason)
        return actor.details(key, "fenced" if operation != "release" else "unknown")
    if operation == "reconcile":
        return actor.supervise(key, session, process=request.get("process"), delivery=request.get("delivery"),
                               continuation=request.get("continuation"))
    raise ValueError("unknown supervise operation")


def main():
    """Expose scoped supervisor operations; run only under an authorized host."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    register = sub.add_parser("register")
    register.add_argument("--request", type=Path, required=True)
    for name in ("status", "hint", "reconcile", "rollback"):
        sub.add_parser(name).add_argument("identity")
    for name in ("stop", "hold", "release"):
        control = sub.add_parser(name)
        control.add_argument("identity")
        control.add_argument("--reason", required=True)
    rebind = sub.add_parser("rebind")
    rebind.add_argument("identity")
    rebind.add_argument("--reason", required=True)
    rebind.add_argument("--request", type=Path, required=True)
    for name in ("prepare-transfer", "transfer"):
        transfer = sub.add_parser(name)
        transfer.add_argument("identity")
        transfer.add_argument("--request", type=Path, required=True)
    legacy = sub.add_parser("legacy-wake")
    legacy.add_argument("identity")
    legacy.add_argument("--request", type=Path, required=True)
    sub.add_parser("recover-legacy").add_argument("session")
    complete = sub.add_parser("complete-rollback")
    complete.add_argument("identity")
    complete.add_argument("--request", type=Path, required=True)
    acknowledge = sub.add_parser("acknowledge")
    acknowledge.add_argument("identity")
    acknowledge.add_argument("--generation", type=int, required=True)
    acknowledge.add_argument("--fence", type=int, required=True)
    acknowledge.add_argument("--admission", required=True)
    bind = sub.add_parser("legacy-bind", help="private: bind a configured legacy currency watcher")
    bind.add_argument("--url", required=True)
    bind.add_argument("--worktree", required=True, type=Path)
    currency = sub.add_parser("legacy-currency", help="private: one configured legacy currency tick")
    currency.add_argument("identity")
    currency.add_argument("--epoch", required=True, type=int)
    supervise = sub.add_parser("supervise", help="private: the owner runtime's one supervision operation")
    supervise.add_argument("--request", type=Path, required=True)
    handoff = sub.add_parser("authorize-handoff", help="operator: authorize one route change for the recorded owner")
    handoff.add_argument("identity")
    handoff.add_argument("--direction", required=True, choices=("active", "shadow"))
    handoff.add_argument("--reason", required=True)
    effect = sub.add_parser("effect", help="private: record owner-side handoff effects")
    effect.add_argument("identity")
    effect.add_argument("--request", type=Path, required=True)
    sub.add_parser("run")
    sub.add_parser("initialize")
    sub.add_parser("upgrade", help="private: offline managed version-1 to version-2 store upgrade")
    args = parser.parse_args()
    actor = ActiveSupervisor(args.database, upgrade=args.command == "upgrade")
    try:
        if args.command == "register":
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            output = actor.register(request["host"], request["repository"], request["number"], request["login"], request["context"])
        elif args.command == "initialize":
            output = {"initialized": True, "schema": MANAGED_SCHEMA}
        elif args.command == "upgrade":
            output = actor.upgrade()
        elif args.command == "supervise":
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            try:
                output = supervise_request(actor, request)
            except (ValueError, PermissionError, SHADOW.Fenced, SHADOW.ObservationError) as error:
                # Refusals are this program's own fixed text, never server or credential output.
                output = {"refused": str(error)}
        elif args.command == "authorize-handoff":
            output = actor.authorize_handoff(args.identity, args.direction, args.reason)
        elif args.command == "effect":
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            output = {"effects": [actor.record_effect(args.identity, request["transition"], item["actor"],
                                                       item["action"], item["phase"])
                                  for item in request["effects"]]}
        elif args.command == "run":
            descriptor = os.open(str(actor.ledger.path) + ".actor-lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "w") as lock, closing(DeliveryHost(actor)) as deliveries:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                previous = None
                while True:
                    states = []
                    for row in list(actor.db.execute("""SELECT identity FROM authorities
                            WHERE control_drain IN ('pending','failed') AND control_next<=?""", (actor.clock(),))):
                        record = actor.drain_control(row["identity"], timeout=0)
                        states.append({"identity": row["identity"], "control": record["control"]})
                    for key in actor.due():
                        try:
                            record = actor.reconcile(key)
                            states.append({"identity": key, "generation": record["generation"], "degraded": record["degraded"]})
                        except SHADOW.Fenced:
                            states.append({"identity": key, "fenced": True})
                    states += deliveries.poll()
                    if states and states != previous:
                        print(json.dumps(states), flush=True)
                        previous = states
                    threading.Event().wait(1)
        elif args.command == "legacy-bind":
            output = actor.legacy_bind(args.url, args.worktree)
        elif args.command == "legacy-currency":
            output = actor.legacy_currency(args.identity, args.epoch)
        elif args.command == "acknowledge":
            output = actor.acknowledge(args.identity, args.generation, args.fence, args.admission)
        elif args.command == "rebind":
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            output = actor.rebind(args.identity, request, args.reason)
        elif args.command in ("prepare-transfer", "transfer"):
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            operation = actor.prepare_transfer if args.command == "prepare-transfer" else actor.transfer
            output = operation(args.identity, request["services"], request["cancelled_timers"], watches=request.get("watches",[]))
        elif args.command == "legacy-wake":
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            output = actor.legacy_wake(args.identity, **request)
        elif args.command == "recover-legacy":
            output = actor.recover_legacy(args.session)
        elif args.command == "complete-rollback":
            request = json.loads(sys.stdin.read() if str(args.request) == "-" else args.request.read_text())
            output = actor.complete_rollback(args.identity, request["timer_ids"], request.get("watch_keys",[]))
        elif args.command == "rollback":
            output = actor.rollback(args.identity)
        elif args.command == "reconcile":
            output = actor.reconcile(args.identity)
        elif args.command == "status":
            output = actor.status(args.identity)
        elif args.command == "hint":
            actor.hint(args.identity)
            output = actor.status(args.identity)
        else:
            output = actor.control(args.identity, args.command, args.reason)
        if args.command != "run":
            print(json.dumps(output, sort_keys=True))
    finally:
        actor.close()


if __name__ == "__main__":
    main()
