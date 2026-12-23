#!/usr/bin/env python3
"""Persist opt-in PR supervision observations without writes or agent delivery.

The existing maintenance route stays authoritative. This shadow consumer has
no update, wake, subscription, readiness, cutover, or resume operation.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
import uuid
from urllib.parse import quote, urlparse

INTERVAL = 120
LEASE_SECONDS = 110
SUCCESS = {"success", "neutral", "skipped"}
WATCH_TIMEOUT = 30
WATCH_READ_WORKERS = 4
RUN_STATUS = {"completed", "queued", "in_progress", "waiting", "requested", "pending"}
RUN_CONCLUSION = SUCCESS | {"action_required", "cancelled", "failure", "stale", "startup_failure", "timed_out"}
REVIEW_STATE = {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING"}


class ObservationError(Exception):
    """Represent unavailable or inconsistent authoritative GitHub evidence."""


class Fenced(Exception):
    """Reject an expired or superseded shadow observation writer."""


def identity(host, repository, number):
    """Validate and normalize one GitHub identity, including enterprise hosts."""
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or host.startswith("-"):
        raise ValueError("host must be a hostname, not a URL")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("repository must be owner/name")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise ValueError("PR number must be positive")
    return f"{host.lower()}/{repository.lower()}/{number}"


def pull_request_url(url):
    """Parse an exact HTTPS PR URL into its host, repository and number."""
    parsed = urlparse(url)
    match = re.fullmatch(r"/([^/]+/[^/]+)/pull/([1-9][0-9]*)", parsed.path)
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment or not match:
        raise ValueError("an exact HTTPS PR URL is required")
    return parsed.hostname, match[1], int(match[2])


def canonical(value):
    """Serialize normalized evidence consistently for durable comparisons."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class Ledger:
    """Serialize shadow registrations and fence observation results in SQLite."""

    def __init__(self, path):
        self.path = Path(path).expanduser().absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(descriptor)
        if self.path.stat().st_mode & 0o077:
            raise ValueError("ledger must be owner-only (0600)")
        self.db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA synchronous=FULL")
        with self.transaction():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            # Version 2 is the managed active store; its records table is unchanged.
            if version not in (0, 1, 2):
                raise ValueError("unsupported supervisor ledger schema")
            self.db.execute("""CREATE TABLE IF NOT EXISTS records (
                identity TEXT PRIMARY KEY, host TEXT NOT NULL, repository TEXT NOT NULL,
                number INTEGER NOT NULL, owner TEXT NOT NULL, context TEXT NOT NULL,
                mode TEXT NOT NULL CHECK(mode='shadow'), created REAL NOT NULL,
                stopped TEXT, held TEXT, epoch INTEGER NOT NULL DEFAULT 0,
                lease_owner TEXT, lease_until REAL NOT NULL DEFAULT 0,
                generation INTEGER NOT NULL DEFAULT 0, observed TEXT,
                proposal TEXT, last_observed REAL, next_due REAL NOT NULL,
                degraded TEXT, gap_start REAL, gap_end REAL
            )""")
            if version == 0:
                self.db.execute("PRAGMA user_version=1")

    @contextmanager
    def transaction(self):
        """Hold an atomic writer transaction without spanning network calls."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def close(self):
        """Release this process's database connection without stopping records."""
        self.db.close()

    def get(self, key):
        """Return the durable record or reject an unregistered identity."""
        row = self.db.execute("SELECT * FROM records WHERE identity=?", (key,)).fetchone()
        if row is None:
            raise ValueError("PR is not registered")
        return dict(row)

    def register(self, host, repository, number, owner, context, now):
        """Adopt an existing identity without stealing context or clearing stops."""
        key = identity(host, repository, number)
        if not owner.strip() or not isinstance(context, dict) or not context:
            raise ValueError("owner and nonempty task context are required")
        with self.transaction():
            self.db.execute("""INSERT INTO records
                (identity,host,repository,number,owner,context,mode,created,next_due)
                VALUES (?,?,?,?,?,?,'shadow',?,?) ON CONFLICT(identity) DO NOTHING""",
                (key, host.lower(), repository.lower(), number, owner, canonical(context), now, now))
            return self.get(key)

    def control(self, key, operation, reason, now, persist=None):
        """Fence shadow work before recording an explicit stop, hold, or release."""
        if operation not in ("stop", "hold", "release") or not reason.strip():
            raise ValueError("control requires stop, hold, or release and a reason")
        with self.transaction():
            record = self.get(key)
            if operation == "release" and record["stopped"]:
                raise ValueError("a stopped record cannot be released by a hold release")
            stopped = reason if operation == "stop" else record["stopped"]
            held = reason if operation == "hold" else None if operation == "release" else record["held"]
            self.db.execute("""UPDATE records SET stopped=?,held=?,epoch=epoch+1,
                lease_owner=NULL,lease_until=0,proposal=NULL,next_due=? WHERE identity=?""",
                (stopped, held, now, key))
            if persist is not None:
                persist(self.get(key))
            return self.get(key)

    def acquire(self, key, writer, now):
        """Acquire a fresh fencing epoch only when no live writer or hold exists."""
        with self.transaction():
            record = self.get(key)
            if record["stopped"] or record["held"] or record["lease_until"] > now:
                return None
            epoch = record["epoch"] + 1
            self.db.execute("""UPDATE records SET epoch=?,lease_owner=?,lease_until=?
                WHERE identity=?""", (epoch, writer, now + LEASE_SECONDS, key))
            return epoch

    def due(self, now):
        """Enumerate due shadow identities after a process restart as well as live."""
        return [row[0] for row in self.db.execute("""SELECT identity FROM records
            WHERE stopped IS NULL AND held IS NULL AND next_due<=? ORDER BY identity""", (now,))]

    def finish(self, key, writer, epoch, now, snapshot=None, error=None, persist=None):
        """Commit one fenced observation, coalescing a proposal without delivery."""
        with self.transaction():
            record = self.get(key)
            if (record["epoch"] != epoch or record["lease_owner"] != writer
                    or record["lease_until"] <= now or record["stopped"] or record["held"]):
                raise Fenced("shadow observation lost its lease or was stopped/held")
            previous = json.loads(record["observed"]) if record["observed"] else None
            gap_start, gap_end = record["gap_start"], record["gap_end"]
            started = record["lease_until"] - LEASE_SECONDS
            if record["last_observed"] is not None and started > record["next_due"]:
                if gap_start is None or gap_end is not None:
                    gap_start, gap_end = record["next_due"], None
            if error:
                proposal = {"reasons": ["observation_unavailable"], "next_action": "diagnose_access"}
                changed = error != record["degraded"]
                observed = record["observed"]
                degraded = error
                if gap_start is None or gap_end is not None:
                    gap_start = now
                gap_end = None
                stopped = None
            else:
                proposal = plan(previous, snapshot)
                observed = canonical(snapshot)
                degraded = None
                changed = observed != record["observed"] or record["degraded"] is not None
                if record["last_observed"] is not None and started > record["next_due"]:
                    changed = True
                    proposal["reasons"] = sorted(set(proposal["reasons"] + ["supervision_gap"]))
                if record["degraded"]:
                    proposal["reasons"] = sorted(set(proposal["reasons"] + ["observation_recovered"]))
                if gap_start is not None and gap_end is None:
                    gap_end = now
                stopped = snapshot["state"].lower() if snapshot["state"] in ("MERGED", "CLOSED") else None
            # Proposals are evidence, not a delivery queue. Terminal records retain
            # the terminal observation but fence and erase any outstanding proposal.
            generation = record["generation"] + int(changed)
            if stopped:
                proposal = None
            elif not changed:
                proposal = json.loads(record["proposal"]) if record["proposal"] else None
            self.db.execute("""UPDATE records SET observed=?,proposal=?,generation=?,
                degraded=?,gap_start=?,gap_end=?,last_observed=?,next_due=?,
                stopped=?,epoch=epoch+?,lease_owner=NULL,lease_until=0 WHERE identity=?""",
                (observed, canonical(proposal) if proposal else None, generation, degraded,
                 gap_start, gap_end, now, started + INTERVAL, stopped, int(stopped is not None), key))
            if persist is not None:
                persist(self.get(key))
            return self.get(key)


def _check_suite_id(run):
    url = run.get("check_suite_url")
    if isinstance(url, str):
        tail = url.rstrip("/").rsplit("/", 1)[-1]
        if tail.isdigit():
            return int(tail)
    return None


def _current_ci(checks, statuses, workflows):
    """Normalize latest status contexts, latest workflow runs and their check runs."""
    current_statuses = {}
    for status in statuses:
        context = status["context"]
        if context not in current_statuses or status["id"] > current_statuses[context]["id"]:
            current_statuses[context] = status
    current_workflows = {}
    for run in workflows:
        key = (run.get("workflow_id") or run["id"], run.get("event") or "")
        existing = current_workflows.get(key)
        if existing is None or (run["id"], run["run_attempt"]) > (existing["id"], existing["run_attempt"]):
            current_workflows[key] = run
    current_run_ids = {run["id"] for run in current_workflows.values()}
    superseded_suites = {_check_suite_id(run) for run in workflows
                         if run["id"] not in current_run_ids}
    superseded_suites.discard(None)
    current_checks = [run for run in checks
                      if (run.get("check_suite") or {}).get("id") not in superseded_suites]
    return current_checks + list(current_workflows.values()), list(current_statuses.values())


def ci_state(checks, statuses, workflows):
    """Classify complete current-head inventories without using a rollup verdict."""
    runs, statuses = _current_ci(checks, statuses, workflows)
    states = [s["state"] for s in statuses]
    if not runs and not states:
        return "unregistered"
    if any(r["status"] != "completed" or r["conclusion"] is None for r in runs):
        return "in_flight"
    if any(s not in {"success", "failure", "error"} for s in states):
        return "in_flight"
    if any(r["conclusion"] not in SUCCESS for r in runs) or any(s != "success" for s in states):
        return "failure"
    return "success"


def _ci_failures(checks, statuses, workflows):
    """Identify new failures even while other current-head work remains in flight."""
    runs, statuses = _current_ci(checks, statuses, workflows)
    failed = [f'run:{run["id"]}:{run.get("run_attempt", 0)}:{run["conclusion"]}'
              for run in runs if run["status"] == "completed" and run["conclusion"] is not None
              and run["conclusion"] not in SUCCESS]
    failed += [f'status:{status["context"]}:{status["id"]}:{status["state"]}'
               for status in statuses if status["state"] in ("failure", "error")]
    return sorted(failed)


def plan(previous, current):
    """Describe actionable changes while leaving readiness and mutations to owners."""
    reasons = []
    if previous is None:
        reasons.append("registered")
    elif previous["head"] != current["head"]:
        reasons.append("head_changed")
    if previous is None or previous["ci"] != current["ci"]:
        if current["ci"] in ("success", "failure"):
            reasons.append("ci_terminal")
    if current.get("failures") and (previous is None or current["failures"] != previous.get("failures")):
        reasons.append("ci_failure")
    if current["currency"] == "conflict" and (previous is None or previous["currency"] != "conflict"):
        reasons.append("conflict")
    if previous is not None and previous["currency"] == "conflict" and current["currency"] != "conflict":
        reasons.append("conflict_resolved")
    if (previous is not None and current["ci"] in ("success", "failure")
            and current.get("inventory") != previous.get("inventory")):
        reasons.append("ci_evidence_changed")
    if previous is not None and current["feedback"] != previous["feedback"]:
        reasons.append("feedback_changed")
    if previous is not None and current.get("metadata") != previous.get("metadata"):
        reasons.append("metadata_changed")
    if current["state"] != "OPEN":
        reasons.append("pr_terminal")
        action = "stop"
    elif current["currency"] == "conflict":
        action = "resolve_conflict"
    elif current.get("failures") or current["ci"] == "failure":
        action = "diagnose_ci"
    elif current["ci"] in ("in_flight", "unregistered"):
        action = "observe_current_head"
    elif current["currency"] == "update_candidate":
        action = "reread_before_update"
    else:
        action = "owner_gate"
    return {"reasons": sorted(reasons), "head": current["head"], "next_action": action}


def _positive_id(value):
    return type(value) is int and value > 0


def _text_identifier(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        raise ObservationError("invalid GitHub timestamp")
    datetime.fromisoformat(value[:-1])
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", value):
        raise ObservationError("invalid GitHub commit SHA")
    return value.lower()


def _watch_names(items, field):
    if not isinstance(items, list):
        raise ObservationError("missing PR metadata inventory")
    names = [item[field] for item in items]
    if not all(map(_text_identifier, names)) or len(set(names)) != len(names):
        raise ObservationError("invalid PR metadata identities")
    return sorted(names)


def _watch_run(run, head):
    if (not _positive_id(run["id"]) or _sha(run["head_sha"]) != head
            or run["status"] not in RUN_STATUS
            or (run["conclusion"] not in RUN_CONCLUSION if run["status"] == "completed"
                else run["conclusion"] is not None)):
        raise ObservationError("invalid current-head run evidence")


class GitHub:
    """Read authoritative GitHub evidence through an explicit read-only gh route."""

    def __init__(self, host, repository, number, owner, owner_session=None):
        identity(host, repository, number)
        self.host, self.repository, self.number, self.owner = host, repository, number, owner
        self.owner_session = owner_session

    def _read_json(self, command, deadline=None):
        timeout = 20
        if deadline is not None:
            timeout = min(timeout, deadline - time.monotonic())
            if timeout <= 0:
                raise ObservationError("GitHub watch observation timed out")
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)
        return json.loads(result.stdout)

    def api(self, endpoint, paginated=False, *, deadline=None):
        """Read the endpoint within an optional absolute monotonic deadline."""
        command = ["gh", "api", "--hostname", self.host, "--method", "GET"]
        if paginated:
            command += ["--paginate", "--slurp"]
        command.append(f"/repos/{self.repository}/{endpoint}")
        try:
            return self._read_json(command, deadline)
        except (subprocess.SubprocessError, OSError, ValueError) as error:
            # Do not persist returned server text or credential-command output.
            route = endpoint.split("?")[0]
            if deadline is not None:
                route = route.split("/")[0]
            raise ObservationError(f"GitHub {route} read unavailable ({type(error).__name__})") from error

    def pages(self, endpoint, field=None):
        """Flatten slurped API pages and reject malformed or truncated inventories."""
        return self._pages(endpoint, field)

    def _pages(self, endpoint, field=None, *, strict=False, deadline=None):
        pages = self.api(endpoint, True, deadline=deadline)
        if not isinstance(pages, list) or not pages:
            raise ObservationError("missing paginated inventory")
        records = []
        for page in pages:
            values = page.get(field) if field and isinstance(page, dict) else page if not field else None
            if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
                raise ObservationError("malformed paginated inventory")
            if strict and not values and len(pages) > 1:
                raise ObservationError("empty page in GitHub inventory")
            records.extend(values)
        if field:
            counts = [page.get("total_count") for page in pages]
            if any(not isinstance(count, int) or isinstance(count, bool) or count < 0 for count in counts) or len(records) < max(counts):
                raise ObservationError("incomplete paginated inventory")
            if strict and any(count != len(records) for count in counts):
                raise ObservationError("GitHub inventory changed or is incomplete")
        if strict:
            identifiers = [item["id"] for item in records]
            if not all(map(_positive_id, identifiers)) or len(set(identifiers)) != len(records):
                raise ObservationError("invalid or duplicate GitHub inventory ID")
        return records

    def threads(self):
        """Read every review-thread state without fetching or persisting bodies."""
        return self._threads()

    def _threads(self, pr_node=None, *, deadline=None):
        query = """query($owner:String!,$name:String!,$number:Int!,$endCursor:String) {
          repository(owner:$owner,name:$name) { pullRequest(number:$number) {
            %s reviewThreads(first:100,after:$endCursor) {
              %s nodes { id isResolved isOutdated } pageInfo { hasNextPage endCursor }
            }
          } }
        }""" % (("id", "totalCount") if pr_node is not None else ("", ""))
        owner, name = self.repository.split("/")
        command = ["gh", "api", "--hostname", self.host, "graphql", "--paginate", "--slurp",
                   "-f", "query=" + query, "-F", "owner=" + owner, "-F", "name=" + name,
                   "-F", "number=" + str(self.number)]
        try:
            pages = self._read_json(command, deadline)
            if not isinstance(pages, list) or not pages:
                raise ObservationError("missing review-thread inventory")
            threads = []
            counts, cursors, identifiers = set(), set(), set()
            for index, page in enumerate(pages):
                if page.get("errors"):
                    raise ObservationError("review-thread read returned errors")
                pr = page["data"]["repository"]["pullRequest"]
                collection = pr["reviewThreads"]
                has_next = collection["pageInfo"]["hasNextPage"]
                if bool(has_next) != (index < len(pages) - 1):
                    raise ObservationError("incomplete review-thread pagination")
                nodes = collection["nodes"]
                if pr_node is not None:
                    count = collection["totalCount"]
                    cursor = collection["pageInfo"]["endCursor"]
                    if (pr["id"] != pr_node or type(count) is not int or count < 0
                            or type(has_next) is not bool or not isinstance(nodes, list)
                            or (cursor is not None and not _text_identifier(cursor))
                            or (has_next and (not nodes or cursor is None or cursor in cursors))):
                        raise ObservationError("invalid review-thread identity or pagination")
                    counts.add(count)
                    if has_next:
                        cursors.add(cursor)
                for thread in nodes:
                    if not isinstance(thread["isResolved"], bool) or not isinstance(thread["isOutdated"], bool):
                        raise ObservationError("invalid review-thread state")
                    threads.append(["threads", thread["id"], thread["isResolved"], thread["isOutdated"]])
                    if pr_node is not None:
                        identifier = thread["id"]
                        if (not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_=-]+", identifier)
                                or identifier in identifiers):
                            raise ObservationError("invalid or duplicate review-thread ID")
                        identifiers.add(identifier)
            if pr_node is not None and counts != {len(threads)}:
                raise ObservationError("incomplete review-thread inventory")
            return threads
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ObservationError("review-thread inventory unavailable") from error

    def observe_currency(self):
        """Read live-base ancestry independently of CI and bracket the comparison."""
        try:
            pr = self.api(f"pulls/{self.number}")
            def fields(value):
                if not isinstance(value["merged"], bool):
                    raise ObservationError("invalid PR merged state")
                state = "MERGED" if value["merged"] else value["state"].upper()
                head, base = value["head"]["sha"], value["base"]
                if (state not in ("OPEN", "CLOSED", "MERGED")
                        or len(_sha(head)) != len(_sha(base["sha"]))
                        or not isinstance(base["ref"], str) or not base["ref"]):
                    raise ObservationError("invalid PR identity/state")
                return state, head, base["ref"]
            state, head, base = fields(pr)
            base_sha = pr["base"]["sha"]
            ancestry = None
            currency = None
            if state == "OPEN":
                if pr["mergeable"] is False or pr["mergeable_state"] == "dirty":
                    currency = "conflict"
                elif pr["mergeable"] is not True:
                    raise ObservationError("PR conflict state is unavailable")
                else:
                    branch_endpoint = f"branches/{quote(base, safe='')}"
                    base_sha = self.api(branch_endpoint)["commit"]["sha"]
                    if not isinstance(base_sha, str) or len(_sha(base_sha)) != len(_sha(head)):
                        raise ObservationError("invalid live base tip")
                    ancestry = self._compare(base_sha, head)
                    currency = "current" if ancestry["behind_by"] == 0 else "update_candidate"
            final = self.api(f"pulls/{self.number}")
            if fields(final) != (state, head, base):
                raise ObservationError("PR changed during ancestry comparison")
            if ancestry is not None:
                final_tip = self.api(branch_endpoint)["commit"]["sha"]
                if not isinstance(final_tip, str) or len(_sha(final_tip)) != len(_sha(head)):
                    raise ObservationError("invalid live base tip")
                if final_tip.lower() != base_sha.lower():
                    raise ObservationError("base tip changed during ancestry comparison")
            if state == "OPEN" and (final["mergeable"] is False or final["mergeable_state"] == "dirty"):
                currency, ancestry = "conflict", None
            elif state == "OPEN" and final["mergeable"] is not True:
                raise ObservationError("PR conflict state is unavailable")
            return {"head": head, "base": base, "base_sha": base_sha, "state": state,
                    "currency": currency, "ancestry": ancestry}
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise ObservationError("malformed currency evidence") from error

    def _compare(self, base_sha, head, *, strict=False, deadline=None):
        comparison = self.api(f"compare/{base_sha}...{head}", deadline=deadline)
        merge_base = comparison["merge_base_commit"]["sha"]
        behind = comparison["behind_by"]
        if (len(_sha(base_sha)) != len(_sha(head))
                or len(_sha(merge_base)) != len(_sha(head))
                or type(behind) is not int or behind < 0
                or (_sha(merge_base) == _sha(base_sha)) != (behind == 0)
                or (_sha(head) == _sha(base_sha) and behind != 0)
                or (strict and _sha(comparison["base_commit"]["sha"]) != _sha(base_sha))):
            raise ObservationError("inconsistent ancestry comparison")
        return {"merge_base_sha": merge_base.lower() if strict else merge_base, "behind_by": behind}

    def _watch_pr(self, pr):
        state, merged = pr["state"], pr["merged"]
        if (not _positive_id(pr["number"]) or pr["number"] != self.number
                or not _positive_id(pr["id"]) or not isinstance(pr["node_id"], str)
                or not re.fullmatch(r"[A-Za-z0-9_=-]+", pr["node_id"])
                or pr["base"]["repo"]["full_name"].lower() != self.repository.lower()
                or state not in ("open", "closed") or type(merged) is not bool
                or (merged and state != "closed") or type(pr["draft"]) is not bool
                or not all(_text_identifier(ref["ref"]) for ref in (pr["base"], pr["head"]))):
            raise ObservationError("invalid watched PR identity or state")
        conflict = False
        if state == "open":
            mergeable, merge_state = pr["mergeable"], pr["mergeable_state"]
            if type(mergeable) is not bool or (merge_state is not None and not _text_identifier(merge_state)):
                raise ObservationError("PR conflict state is unavailable")
            conflict = not mergeable or merge_state == "dirty"
        counts = (pr["comments"], pr["review_comments"])
        if any(type(count) is not int or count < 0 for count in counts):
            raise ObservationError("invalid PR comment inventory count")
        return {"id": pr["id"], "node": pr["node_id"], "head": _sha(pr["head"]["sha"]),
                "head_ref": pr["head"]["ref"], "base": pr["base"]["ref"], "pinned": _sha(pr["base"]["sha"]),
                "updated": _timestamp(pr["updated_at"]), "state": "MERGED" if merged else state.upper(),
                "conflict": conflict, "counts": counts,
                "metadata": {"draft": pr["draft"], "labels": _watch_names(pr["labels"], "name"),
                             "reviewers": _watch_names(pr["requested_reviewers"], "login"),
                             "teams": _watch_names(pr["requested_teams"], "slug")}}

    def _watch_review_requests(self, endpoint, metadata, *, deadline):
        requested = self.api(endpoint + "/requested_reviewers", deadline=deadline)
        # The dedicated endpoint documents a complete user and team inventory.
        if (_watch_names(requested["users"], "login") != metadata["reviewers"]
                or _watch_names(requested["teams"], "slug") != metadata["teams"]):
            raise ObservationError("PR review requests changed or are incomplete")

    def _watch_ci(self, head, pr_id, pending, submit):
        suite_read, all_read, latest_read, status_read, workflow_read = pending
        # GitHub can silently omit all runs from suites outside its 1000-suite limit.
        suites = suite_read.result()
        if len(suites) >= 1000 or any(_sha(suite["head_sha"]) != head for suite in suites):
            raise ObservationError("complete check-suite inventory is unavailable")
        checks, latest = all_read.result(), latest_read.result()
        for check in checks + latest:
            _watch_run(check, head)
        by_id = {run["id"]: (run["status"], run["conclusion"]) for run in checks}
        if bool(latest) != bool(checks) or any(
                by_id.get(run["id"]) != (run["status"], run["conclusion"]) for run in latest):
            raise ObservationError("check inventories changed during observation")
        statuses = status_read.result()
        if any(not _text_identifier(s["context"]) or s["state"] not in ("pending", "success", "failure", "error")
               for s in statuses):
            raise ObservationError("invalid commit status evidence")
        runs = workflow_read.result()
        if len(runs) >= 1000:
            raise ObservationError("workflow inventory may be truncated by GitHub")
        workflows = []
        for run in runs:
            _watch_run(run, head)
            links, attempt = run["pull_requests"], run["run_attempt"]
            if (not _positive_id(attempt) or not isinstance(links, list)
                    or any(not _positive_id(link["id"]) or not _positive_id(link["number"])
                           or (link["id"] == pr_id and link["number"] != self.number) for link in links)):
                raise ObservationError("invalid workflow PR identity or attempt")
            if links and not any(link["id"] == pr_id for link in links):
                continue
            workflows.append(run)
            # Bound queued work as well as running reads: a rerun count comes from GitHub.
            for first in range(1, attempt, WATCH_READ_WORKERS):
                pending_attempts = [
                    submit(self.api, f"actions/runs/{run['id']}/attempts/{past_attempt}")
                    for past_attempt in range(first, min(first + WATCH_READ_WORKERS, attempt))
                ]
                for past_attempt, read in enumerate(pending_attempts, first):
                    past = read.result()
                    _watch_run(past, head)
                    if (past["id"] != run["id"] or not _positive_id(past["run_attempt"])
                            or past["run_attempt"] != past_attempt or past["status"] != "completed"):
                        raise ObservationError("inconsistent workflow attempt evidence")
                    workflows.append(past)
        return checks, latest, statuses, workflows

    def _feedback_endpoints(self):
        return (f"issues/{self.number}/comments",
                f"pulls/{self.number}/reviews",
                f"pulls/{self.number}/comments")

    def _feedback(self):
        inventories = ((endpoint, self.pages(endpoint + "?per_page=100"))
                       for endpoint in self._feedback_endpoints())
        return self._normalize_feedback(inventories, self.threads)

    def _normalize_feedback(self, inventories, threads, pr=None):
        feedback = []
        for endpoint, items in inventories:
            is_review = endpoint.endswith("/reviews")
            if pr is not None and not is_review and len(items) != pr["counts"][endpoint.startswith("pulls/")]:
                raise ObservationError("incomplete PR comment inventory")
            for item in items:
                if pr is None:
                    # Ignore only the legacy ledger owner's own conversation replies.
                    own_reply = (endpoint.startswith("issues/") and self.owner_session
                        and item["user"]["login"].lower() == self.owner.lower()
                        and f"\nSession: {self.owner_session}" in item.get("body", "")
                        and "\nHarness: Omp " in item.get("body", ""))
                    if own_reply:
                        continue
                    body, state = item.get("body", ""), item.get("state")
                    updated = item.get("updated_at", item.get("submitted_at"))
                else:
                    body, state = item["body"], item["state"] if is_review else None
                    if not isinstance(body, str) or (is_review and state not in REVIEW_STATE):
                        raise ObservationError("invalid PR feedback evidence")
                    updated = (None if state == "PENDING" and item.get("submitted_at") is None
                               else _timestamp(item["submitted_at"] if is_review else item["updated_at"]))
                feedback.append([endpoint, item["id"], updated, state,
                                 hashlib.sha256(body.encode()).hexdigest()])
        feedback.extend(threads())
        return sorted(feedback, key=lambda value: (value[0], value[1]))

    def _observe_watch(self, deadline):
        if (len(self.host) > 253 or not all(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in self.host.split(".")) or any(part in (".", "..") for part in self.repository.split("/"))):
            raise ObservationError("invalid watched PR host or repository")
        endpoint = f"pulls/{self.number}"
        pr = self._watch_pr(self.api(endpoint, deadline=deadline))
        branch = f"branches/{quote(pr['base'], safe='')}"
        def live_tip():
            value = self.api(branch, deadline=deadline)
            if value["name"] != pr["base"]:
                raise ObservationError("live branch does not match PR base")
            return _sha(value["commit"]["sha"])
        base_sha = live_tip()
        head = pr["head"]
        ref = f"commits/{head}"
        ancestry = None
        currency = "conflict" if pr["conflict"] else None
        pool = ThreadPoolExecutor(max_workers=WATCH_READ_WORKERS)

        def submit(reader, *args, **kwargs):
            return pool.submit(reader, *args, deadline=deadline, **kwargs)

        def pages(route, field=None):
            return submit(self._pages, route, field, strict=True)

        try:
            compare = (submit(self._compare, base_sha, head, strict=True)
                       if pr["state"] == "OPEN" and not pr["conflict"] else None)
            reviewers = submit(self._watch_review_requests, endpoint, pr["metadata"])
            ci_reads = (
                pages(f"{ref}/check-suites?per_page=100", "check_suites"),
                pages(f"{ref}/check-runs?filter=all&per_page=100", "check_runs"),
                pages(f"{ref}/check-runs?per_page=100", "check_runs"),
                pages(f"{ref}/statuses?per_page=100"),
                pages(f"actions/runs?head_sha={head}&per_page=100", "workflow_runs"),
            )
            feedback_reads = [(route, pages(route + "?per_page=100"))
                              for route in self._feedback_endpoints()]
            threads = submit(self._threads, pr["node"])

            # Consume evidence in the same order as the serial observer. A later
            # read cannot mask an earlier invalid or inconsistent inventory.
            if compare is not None:
                ancestry = compare.result()
                currency = "current" if ancestry["behind_by"] == 0 else "update_candidate"
            reviewers.result()
            checks, latest, statuses, workflows = self._watch_ci(head, pr["id"], ci_reads, submit)
            feedback = self._normalize_feedback(
                ((route, read.result()) for route, read in feedback_reads), threads.result, pr)
        finally:
            pool.shutdown(cancel_futures=True)

        # Neither freshness read can be shared with the opening reads, and both
        # must follow every dependent read, including pagination and reruns.
        if live_tip() != base_sha or self._watch_pr(self.api(endpoint, deadline=deadline)) != pr:
            raise ObservationError("PR or live base changed during watch observation")
        return {"identity": identity(self.host, self.repository, self.number),
                "head": pr["head"], "base": pr["base"], "base_sha": base_sha, "state": pr["state"],
                "currency": currency, "ancestry": ancestry,
                "ci": ci_state(latest, statuses, workflows),
                "inventory": self._inventory(checks, statuses, workflows),
                "failures": _ci_failures(latest, statuses, workflows),
                "metadata": pr["metadata"], "feedback": feedback}

    @staticmethod
    def _inventory(checks, statuses, workflows):
        return {
            "checks": sorted([[run["id"], run["status"], run["conclusion"]] for run in checks]),
            "statuses": sorted([[status["id"], status["context"], status["state"]] for status in statuses]),
            "workflows": sorted([[run["id"], run["run_attempt"], run["status"], run["conclusion"]]
                                 for run in workflows]),
        }

    def observe(self, *, watch=False):
        """Collect shared PR evidence, requiring complete stable evidence for a quiet watch."""
        if watch:
            deadline = time.monotonic() + WATCH_TIMEOUT
            try:
                snapshot = self._observe_watch(deadline)
                if time.monotonic() >= deadline:
                    raise ObservationError("GitHub watch observation timed out")
                return snapshot
            except (KeyError, TypeError, AttributeError, ValueError) as error:
                raise ObservationError("malformed authoritative GitHub watch evidence") from error

        try:
            currency_snapshot = self.observe_currency()
            pr = self.api(f"pulls/{self.number}")
            head, base = pr["head"]["sha"], pr["base"]
            state = "MERGED" if pr["merged"] else str(pr["state"]).upper()
            if (head, base["ref"], state) != (
                    currency_snapshot["head"], currency_snapshot["base"], currency_snapshot["state"]):
                raise ObservationError("PR changed before inventory")
            checks, statuses, workflows, feedback = [], [], [], []
            if state == "OPEN":
                checks = self.pages(f"commits/{head}/check-runs?per_page=100", "check_runs")
                statuses = self.pages(f"commits/{head}/statuses?per_page=100")
                inventory = self.pages(f"actions/runs?head_sha={head}&per_page=100", "workflow_runs")
                workflows = [run for run in inventory if run["head_sha"] == head and
                    (not run["pull_requests"] or any(p["number"] == self.number for p in run["pull_requests"]))]
                feedback = self._feedback()
            final = self.api(f"pulls/{self.number}")
            if (final["head"]["sha"] != head or final["base"]["ref"] != base["ref"]
                    or final["state"] != pr["state"] or final["merged"] != pr["merged"]):
                raise ObservationError("PR changed during observation; discard inventory")
            inventory = self._inventory(checks, statuses, workflows)
            return {"head": head, "base": base["ref"], "base_sha": currency_snapshot["base_sha"], "state": state,
                    "currency": currency_snapshot["currency"], "ancestry": currency_snapshot["ancestry"],
                    "ci": ci_state(checks, statuses, workflows),
                    "inventory": inventory,
                    "failures": _ci_failures(checks, statuses, workflows),
                    "metadata": {"draft": final.get("draft", False),
                                 "labels": sorted(item["name"] for item in final.get("labels", [])),
                                 "reviewers": sorted(item["login"] for item in final.get("requested_reviewers", []))},
                    "feedback": feedback}
        except (KeyError, TypeError, AttributeError) as error:
            raise ObservationError("malformed authoritative GitHub evidence") from error


def reconcile(ledger, key, github, clock=time.time):
    """Reconcile one shadow record and discard evidence from a lost lease."""
    writer = str(uuid.uuid4())
    epoch = ledger.acquire(key, writer, clock())
    if epoch is None:
        return ledger.get(key)
    try:
        snapshot = github.observe()
    except ObservationError as error:
        return ledger.finish(key, writer, epoch, clock(), error=str(error))
    return ledger.finish(key, writer, epoch, clock(), snapshot=snapshot)


def main():
    """Expose explicit opt-in shadow observation, never install a live watch."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, help="owner-only ledger outside Git")
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register")
    register.add_argument("--host", default="github.com")
    register.add_argument("--repository", required=True)
    register.add_argument("--number", required=True, type=int)
    register.add_argument("--owner", required=True, help="GitHub login of the author")
    register.add_argument("--context", required=True, type=Path, help="nonsecret task context JSON")
    currency = commands.add_parser("currency", help="read live-base PR ancestry without a ledger")
    currency.add_argument("--url", required=True)
    watch = commands.add_parser("watch-observe", help="read a complete PR watch snapshot without a ledger")
    watch.add_argument("--host", required=True)
    watch.add_argument("--repository", required=True)
    watch.add_argument("--number", required=True, type=int)
    commands.add_parser("reconcile", help="observe each due shadow record once")
    commands.add_parser("list")
    for command in ("stop", "hold", "release"):
        control = commands.add_parser(command)
        control.add_argument("identity")
        control.add_argument("--reason", required=True)
    args = parser.parse_args()
    if args.command == "currency":
        try:
            host, repository, number = pull_request_url(args.url)
        except ValueError:
            parser.error("currency requires an exact HTTPS PR URL")
        try:
            source = GitHub(host, repository, number, "")
            print(json.dumps(source.observe_currency(), sort_keys=True))
        except (ObservationError, ValueError) as error:
            parser.exit(1, f"currency observation failed: {error}\n")
        return
    if args.command == "watch-observe":
        try:
            source = GitHub(args.host, args.repository, args.number, "")
            print(canonical(source.observe(watch=True)))
        except (ObservationError, ValueError) as error:
            message = str(error)
            if "changed" in message or "inconsistent" in message:
                reason = "evidence changed"
            elif "invalid" in message or "malformed" in message:
                reason = "invalid evidence"
            else:
                reason = "evidence unavailable"
            print(canonical({"protocol": "daily-driver-pr-watch-error-v1", "reason": reason}))
            parser.exit(2)
        return
    if args.database is None:
        parser.error("--database is required for ledger commands")
    ledger = Ledger(args.database)
    try:
        if args.command == "register":
            output = ledger.register(args.host, args.repository, args.number, args.owner,
                                     json.loads(args.context.read_text()), time.time())
        elif args.command == "list":
            output = [dict(row) for row in ledger.db.execute("SELECT * FROM records ORDER BY identity")]
        elif args.command == "reconcile":
            output = []
            for key in ledger.due(time.time()):
                row = ledger.get(key)
                try:
                    source = GitHub(row["host"], row["repository"], row["number"], row["owner"],
                                    json.loads(row["context"]).get("session"))
                    result = reconcile(ledger, key, source)
                    output.append(result)
                except Fenced:
                    output.append({"identity": key, "result": "fenced; no observation committed"})
        else:
            output = ledger.control(args.identity, args.command, args.reason, time.time())
        print(json.dumps(output, indent=2, sort_keys=True))
    finally:
        ledger.close()


if __name__ == "__main__":
    main()
