#!/usr/bin/env python3
"""Manage a durable opt-in owner inbox without GitHub mutation or takeover.

Receipt acknowledgments here are transport evidence, not CI/readiness evidence.
The consumer still needs a fresh GitHub read before acknowledging work complete.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time

STATEMENTS = json.loads((Path(__file__).resolve().parent.parent / "extensions/pr-inbox-statements.json").read_text())
ELIGIBLE = STATEMENTS["eligible"]
REQUEUE = STATEMENTS["requeue"]
SELECT_DUE = f"SELECT d.* FROM deliveries d WHERE d.session=:session AND {ELIGIBLE} ORDER BY d.next_attempt,d.identity LIMIT 1"
DUE_SESSIONS = f"SELECT DISTINCT d.session FROM deliveries d WHERE {ELIGIBLE} ORDER BY d.session"
DUE_TARGETS = f"SELECT d.identity FROM deliveries d WHERE d.session=:session AND {ELIGIBLE} ORDER BY d.identity"
SETTLE_TURN = f"""UPDATE deliveries AS d SET running=NULL,
    status=CASE WHEN {REQUEUE} THEN 'pending' ELSE d.status END,
    fence=CASE WHEN {REQUEUE} THEN d.fence+1 ELSE d.fence END,
    admission=CASE WHEN {REQUEUE} THEN NULL ELSE d.admission END
    WHERE d.identity=:identity AND d.running=:admission"""


class Inbox:
    """Serialize generation delivery and stop fences across Omp/host processes."""

    def __init__(self, path, connection=None):
        """Open or create the inbox tables; a managed store keeps its own schema version."""
        self.path = Path(path).expanduser().absolute()
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(descriptor)
        if self.path.stat().st_mode & 0o077:
            raise ValueError("inbox database must be owner-only")
        self.owns_connection = connection is None
        self.db = connection or sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        with self.transaction():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2):
                raise ValueError("unsupported inbox schema")
            present = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if connection is None and version == 1 and "authorities" in present:
                raise ValueError("managed PR supervision store version 1 requires the explicit offline upgrade")
            self.db.execute("""CREATE TABLE IF NOT EXISTS owners (
                session TEXT PRIMARY KEY, file TEXT NOT NULL, cwd TEXT NOT NULL,
                provider TEXT NOT NULL, model TEXT NOT NULL, effort TEXT NOT NULL,
                process TEXT NOT NULL, heartbeat REAL NOT NULL)""")
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(owners)")}
            if "authentication" not in columns:
                self.db.execute("ALTER TABLE owners ADD COLUMN authentication TEXT NOT NULL DEFAULT 'unknown'")
            if "agent" not in columns:
                self.db.execute("ALTER TABLE owners ADD COLUMN agent TEXT NOT NULL DEFAULT '{}'")
            self.db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
                identity TEXT PRIMARY KEY, session TEXT NOT NULL, generation INTEGER NOT NULL,
                fence INTEGER NOT NULL DEFAULT 1, payload TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending','admitted','received','stopped')),
                held TEXT, attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL,
                admission TEXT, receipt REAL, last_error TEXT)""")
            if "running" not in {row[1] for row in self.db.execute("PRAGMA table_info(deliveries)")}:
                self.db.execute("ALTER TABLE deliveries ADD COLUMN running TEXT")
            self.db.execute("""CREATE TABLE IF NOT EXISTS activations (
                session TEXT PRIMARY KEY, token TEXT NOT NULL, targets TEXT NOT NULL)""")
            if version == 0:
                self.db.execute("PRAGMA user_version=1")
            if "revision" not in {row[1] for row in self.db.execute("PRAGMA table_info(deliveries)")}:
                self.db.execute("ALTER TABLE deliveries ADD COLUMN revision INTEGER")
            # A standalone receipt inbox has no managed tables. Empty temporary
            # tables let the shared predicates run there; managed work is never
            # eligible without a real active authority row.
            for name, columns in (("records", "identity TEXT, stopped TEXT, held TEXT"),
                                  ("authorities", "identity TEXT, state TEXT"),
                                  ("obligations", "identity TEXT, state TEXT")):
                if name not in present and connection is None:
                    self.db.execute(f"CREATE TEMP TABLE IF NOT EXISTS {name} ({columns})")

    @contextmanager
    def transaction(self):
        """Acquire atomic cross-process ownership without holding network work."""
        nested = self.db.in_transaction
        self.db.execute("SAVEPOINT inbox_operation" if nested else "BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("RELEASE inbox_operation" if nested else "COMMIT")
        except BaseException:
            if nested:
                self.db.execute("ROLLBACK TO inbox_operation")
                self.db.execute("RELEASE inbox_operation")
            else:
                self.db.execute("ROLLBACK")
            raise

    def close(self):
        """Close this handle without changing durable deliveries."""
        if self.owns_connection:
            self.db.close()

    @contextmanager
    def activation_guard(self, session, timeout=None):
        """Serialize owned RPC activation and drain across host/control processes."""
        suffix = hashlib.sha256(session.encode()).hexdigest()
        descriptor = os.open(str(self.path) + "." + suffix + ".activation",
                             os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+") as lock:
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError("owned RPC activation is still draining")
                    time.sleep(0.01)
            yield

    def enqueue(self, identity, session, generation, payload, now=None, revision=None):
        """Coalesce newer generations; duplicate/older hints cannot replay receipt.

        A managed caller passes its obligation revision. A newer observation of
        the same revision keeps the retry budget; a new revision starts one.
        """
        now = time.time() if now is None else now
        if not identity or not session or not isinstance(generation, int) or generation <= 0:
            raise ValueError("identity, session and positive generation are required")
        if not isinstance(payload, dict) or not payload:
            raise ValueError("nonempty task context payload is required")
        with self.transaction():
            old = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (identity,)).fetchone()
            if old:
                if old["session"] != session:
                    raise ValueError("delivery identity already belongs to another owner")
                if old["status"] == "stopped" or old["generation"] >= generation:
                    return dict(old)
                if revision is not None and old["revision"] == revision:
                    self.db.execute("""UPDATE deliveries SET generation=?,fence=fence+1,payload=?,
                        status='pending',admission=NULL,receipt=NULL WHERE identity=?""",
                        (generation, json.dumps(payload), identity))
                else:
                    self.db.execute("""UPDATE deliveries SET generation=?,fence=fence+1,payload=?,
                        status='pending',attempts=0,next_attempt=?,admission=NULL,receipt=NULL,last_error=NULL,
                        revision=? WHERE identity=?""", (generation, json.dumps(payload), now, revision, identity))
            else:
                self.db.execute("""INSERT INTO deliveries
                    (identity,session,generation,payload,status,next_attempt,revision) VALUES (?,?,?,?,'pending',?,?)""",
                    (identity, session, generation, json.dumps(payload), now, revision))
            return self.get(identity)

    def due_sessions(self, now):
        """List sessions with at least one eligible due delivery under the shared predicate."""
        return [row[0] for row in self.db.execute(DUE_SESSIONS, {"now": now})]

    def due_targets(self, session, now):
        """List one session's eligible due deliveries under the shared predicate."""
        return [row[0] for row in self.db.execute(DUE_TARGETS, {"session": session, "now": now})]

    def settle_turn(self, identity, admission):
        """Clear one exact running marker; requeue unfinished actionable managed work.

        The clear and requeue are one conditional statement. A replacement
        marker, a fenced delivery or a waiting/terminal obligation is never
        rescheduled. Attempts and the next-attempt time are kept.
        """
        with self.transaction():
            return self.db.execute(SETTLE_TURN, {"identity": identity, "admission": admission}).rowcount == 1

    def get(self, identity):
        """Read one durable delivery for tooling and isolated evidence."""
        row = self.db.execute("SELECT * FROM deliveries WHERE identity=?", (identity,)).fetchone()
        if row is None:
            raise ValueError("delivery is not registered")
        return dict(row)

    def stop(self, identity):
        """Fence pending/queued receipt work before the caller's stop-time push."""
        with self.transaction():
            self.get(identity)
            self.db.execute("""UPDATE deliveries SET status='stopped',fence=fence+1,
                admission=NULL,next_attempt=0 WHERE identity=?""", (identity,))
            return self.get(identity)

    def hold(self, identity, reason):
        """Fence delivery admission and retain an explicit hold across generations."""
        if not reason.strip():
            raise ValueError("hold reason must be nonempty")
        with self.transaction():
            self.get(identity)
            self.db.execute("""UPDATE deliveries SET held=?,fence=fence+1,admission=NULL,
                status=CASE WHEN status='stopped' THEN status ELSE 'pending' END WHERE identity=?""",
                (reason, identity))
            return self.get(identity)

    def release(self, identity):
        """Release a hold only; never clear a stopped delivery or restart its owner."""
        with self.transaction():
            row = self.get(identity)
            if row["status"] == "stopped":
                raise ValueError("hold release cannot clear a stop")
            self.db.execute("""UPDATE deliveries SET held=NULL,fence=fence+1,attempts=0,
                next_attempt=?,admission=NULL WHERE identity=?""", (time.time(), identity))
            return self.get(identity)


def main():
    """Expose opt-in durable transport controls without a live-watch installer."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    subcommands = parser.add_subparsers(dest="command", required=True)
    enqueue = subcommands.add_parser("enqueue")
    enqueue.add_argument("identity")
    enqueue.add_argument("--session", required=True)
    enqueue.add_argument("--generation", type=int, required=True)
    enqueue.add_argument("--context", type=Path, required=True)
    for command in ("get", "stop", "release"):
        subcommands.add_parser(command).add_argument("identity")
    hold = subcommands.add_parser("hold")
    hold.add_argument("identity")
    hold.add_argument("--reason", required=True)
    args = parser.parse_args()
    inbox = Inbox(args.database)
    try:
        if args.command == "enqueue":
            result = inbox.enqueue(args.identity, args.session, args.generation, json.loads(args.context.read_text()))
        elif args.command == "stop":
            result = inbox.stop(args.identity)
        elif args.command == "hold":
            result = inbox.hold(args.identity, args.reason)
        elif args.command == "release":
            result = inbox.release(args.identity)
        else:
            result = inbox.get(args.identity)
        print(json.dumps(result, sort_keys=True))
    finally:
        inbox.close()


if __name__ == "__main__":
    main()
