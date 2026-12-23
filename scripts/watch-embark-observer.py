#!/usr/bin/env python3
"""Read an embark graph without changing GitHub or harness state.

Stdin supplies host, repository, epic number, workers and services as JSON.
Stdout contains only the epic and its direct children's normalized evidence.
Jobs, services, PR delivery gates, and the interpretation of issue text belong
to the caller. Errors yield no snapshot and never forward GitHub diagnostics.
"""

from datetime import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time


HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", re.ASCII | re.IGNORECASE)
REPOSITORY = re.compile(r"[a-z0-9_.-]+/[a-z0-9_.-]+", re.ASCII | re.IGNORECASE)
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z")
KINDS = {"epic", "discovery", "task", "bug", "proposal", "specification", "research", "human"}
ISSUE_STATES = ("OPEN", "CLOSED")
ISSUE_REASONS = ("COMPLETED", "DUPLICATE", "NOT_PLANNED", "REOPENED")
PR_STATES = (*ISSUE_STATES, "MERGED")
PAGE_SIZE = 25
CHILD_BATCH_SIZE = 4
MAX_CHILDREN = 64
MAX_NODES = 250
MAX_REQUESTS = 96
MAX_INPUT = 64 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
READ_SECONDS = 30

REPO_FIELDS = "nameWithOwner"
ISSUE_FIELDS = f"__typename id number state repository {{ {REPO_FIELDS} }}"
PR_FIELDS = ISSUE_FIELDS
ISSUE_STAMP = f"{ISSUE_FIELDS} updatedAt"
ISSUE_CONTENT = f"{ISSUE_STAMP} title body stateReason"
ISSUE_CONNECTIONS = {
    "labels": ("", "name"),
    "comments": ("", "id body author { login } createdAt updatedAt isMinimized"),
    "subIssues": ("", ISSUE_FIELDS),
    "blockedBy": ("", ISSUE_FIELDS),
    "closedByPullRequestsReferences": (", includeClosedPrs: true", PR_FIELDS),
}


class ObservationError(Exception):
    """Indicate incomplete or inconsistent evidence without exposing its contents."""


def _require(condition, reason):
    if not condition:
        raise ObservationError(reason)


def _object(value):
    _require(isinstance(value, dict), "GitHub returned an invalid object")
    return value


def _text(value, *, nonempty=False, limit=None):
    _require(isinstance(value, str) and (not nonempty or bool(value.strip())) and
             (limit is None or len(value) <= limit), "invalid text field")
    return value


def _number(value):
    _require(type(value) is int and 0 < value <= 2**31 - 1, "invalid GitHub number")
    return value


def _count(value, limit):
    _require(type(value) is int and 0 <= value <= limit, "invalid or excessive GitHub count")
    return value


def _enum(value, choices):
    _require(isinstance(value, str) and value in choices, "invalid GitHub enum")
    return value


def _timestamp(value):
    _require(isinstance(value, str) and TIMESTAMP.fullmatch(value), "invalid GitHub timestamp")
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise ObservationError("invalid GitHub timestamp") from None
    return value


def _repository(value):
    _require(isinstance(value, str) and len(value) <= 256 and REPOSITORY.fullmatch(value) and
             all(part not in (".", "..") for part in value.split("/")), "invalid repository identity")
    return value.lower()


def _branch(value):
    value = _text(value, nonempty=True, limit=1024)
    _require(value != "@" and not value.startswith(("-", "refs/heads/")) and ".." not in value and
             "@{" not in value and not value.endswith(".") and
             not re.search(r"[\x00-\x20\x7f~^:?*\[\\]", value) and
             all(part and not part.startswith(".") and not part.endswith(".lock") for part in value.split("/")),
             "invalid recorded head branch")
    return value


def _inputs(value):
    _require(isinstance(value, dict) and set(value) == {"host", "repository", "number", "workers", "services"},
             "invalid embark observer input")
    host = value["host"]
    _require(isinstance(host, str) and len(host) <= 253 and HOST.fullmatch(host) and ".." not in host,
             "invalid GitHub host")
    repository = _repository(value["repository"])
    number = _number(value["number"])
    source = value["workers"]
    _require(isinstance(source, list) and len(source) <= MAX_CHILDREN and isinstance(value["services"], list),
             "invalid workers or services")
    workers, jobs, branches = {}, set(), set()
    for worker in source:
        _require(isinstance(worker, dict) and worker.keys() <= {"issue", "jobId", "branch", "pullRequest"},
                 "invalid worker record")
        issue = _number(worker.get("issue"))
        job = _text(worker.get("jobId"), nonempty=True, limit=1024)
        branch = _branch(worker["branch"]) if "branch" in worker else None
        pr = _number(worker["pullRequest"]) if "pullRequest" in worker else None
        _require(issue != number and issue not in workers and job not in jobs and branch not in branches,
                 "duplicate or invalid worker identity")
        workers[issue] = (branch, pr)
        jobs.add(job)
        if branch is not None:
            branches.add(branch)
    return host.lower(), repository, number, workers


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        _require(key not in value, "duplicate JSON field")
        value[key] = item
    return value


def _json(value):
    try:
        return json.loads(value, object_pairs_hook=_pairs)
    except (UnicodeError, ValueError, RecursionError):
        raise ObservationError("invalid JSON response or input") from None


class GhGraphQL:
    """Run only read-only GraphQL queries within one request and time budget."""

    def __init__(self, host):
        self.host = host
        self.remaining = MAX_REQUESTS
        self.deadline = time.monotonic() + READ_SECONDS

    def __call__(self, query, variables):
        remaining_time = self.deadline - time.monotonic()
        _require(self.remaining > 0 and remaining_time > 0, "GitHub graph read exceeded its budget")
        self.remaining -= 1
        try:
            result = subprocess.run(
                ["gh", "api", "graphql", "--hostname", self.host, "--method", "POST", "--input", "-"],
                input=json.dumps({"query": query, "variables": variables}).encode(),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=min(8, remaining_time), check=False,
                env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ObservationError("GitHub graph transport unavailable") from None
        _require(result.returncode == 0 and len(result.stdout) <= MAX_RESPONSE, "GitHub graph request failed")
        value = _object(_json(result.stdout))
        _require("errors" not in value or value["errors"] == [], "GitHub returned incomplete graph data")
        return _object(value.get("data"))


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def _identity(node, typename, states):
    node = _object(node)
    _require(node.get("__typename") == typename, "GitHub returned an unexpected node type")
    repo = _repository(_object(node.get("repository")).get("nameWithOwner"))
    ident = _text(node.get("id"), nonempty=True, limit=256)
    return repo, _number(node.get("number")), _enum(node.get("state"), states), ident


def _reference(ident, *, state=True):
    value = {"repository": ident[0], "number": ident[1]}
    if state:
        value["state"] = ident[2]
    return value


def _stamp(node):
    return _identity(node, "Issue", ISSUE_STATES), _timestamp(node.get("updatedAt"))


def _connection(field, args, fields):
    return f"{field}(first: {PAGE_SIZE}, after: $after{args}) {{ totalCount pageInfo {{ hasNextPage endCursor }} nodes {{ {fields} }} }}"


def _collect(first, following, convert, *, limit=MAX_NODES, unique=None):
    """Traverse an exact connection, refusing inconsistent counts, nodes or cursors."""
    items, cursors = {}, set()
    seen = set() if unique is not None else None
    current = _object(first)
    total = _count(current.get("totalCount"), limit)
    while True:
        _require(_count(current.get("totalCount"), limit) == total, "GitHub connection changed during pagination")
        nodes = current.get("nodes")
        _require(isinstance(nodes, list) and len(nodes) <= PAGE_SIZE, "invalid GitHub page")
        for node in nodes:
            key, item = convert(_object(node))
            _require(key not in items, "duplicate GitHub connection node")
            if seen is not None:
                duplicate_key = unique(item)
                _require(duplicate_key not in seen, "duplicate GitHub connection identity")
                seen.add(duplicate_key)
            items[key] = item
        page = _object(current.get("pageInfo"))
        more, cursor = page.get("hasNextPage"), page.get("endCursor")
        _require(type(more) is bool and "endCursor" in page, "invalid GitHub page information")
        if nodes:
            _text(cursor, nonempty=True, limit=2048)
            _require(cursor not in cursors, "GitHub connection cursor repeated")
        else:
            _require(cursor is None and not more and not items, "empty or incomplete GitHub page")
        if not more:
            _require(len(items) == total, "incomplete GitHub connection")
            return items
        _require(len(items) < total, "GitHub pagination exceeds its count")
        cursors.add(cursor)
        current = _object(following(cursor))


def _issue_node(query, repository, number, selections, after=None):
    owner, name = repository.split("/")
    data = query(
        "query EmbarkIssue($owner: String!, $name: String!, $number: Int!, $after: String) { "
        f"repository(owner: $owner, name: $name) {{ {REPO_FIELDS} issue(number: $number) {{ {selections} }} }} }}",
        {"owner": owner, "name": name, "number": number, "after": after},
    )
    repo = _object(data.get("repository"))
    _require(_repository(repo.get("nameWithOwner")) == repository, "GitHub repository identity disagrees")
    return _object(repo.get("issue"))


def _label(node):
    name = _text(node.get("name"), nonempty=True, limit=256)
    return name.casefold(), name


def _comment(node):
    author = node.get("author")
    _require("author" in node and type(node.get("isMinimized")) is bool, "incomplete GitHub comment")
    login = None if author is None else _text(_object(author).get("login"), nonempty=True, limit=256)
    ident = _text(node.get("id"), nonempty=True, limit=256)
    return ident, _digest([ident, login, _timestamp(node.get("createdAt")), _timestamp(node.get("updatedAt")),
                           node["isMinimized"], _text(node.get("body"))])


def _issue_link(node):
    ident = _identity(node, "Issue", ISSUE_STATES)
    return ident[3], ident


def _pr_link(node):
    ident = _identity(node, "PullRequest", PR_STATES)
    return ident[3], ident


def _issue_connection(query, stamp, node, field, convert, **options):
    ident, _ = stamp

    def following(cursor):
        selection = _connection(field, *ISSUE_CONNECTIONS[field])
        page = _issue_node(query, *ident[:2], f"{ISSUE_STAMP} {selection}", cursor)
        _require(_stamp(page) == stamp, "GitHub issue changed during pagination")
        return page.get(field)

    return _collect(node.get(field), following, convert, **options)


def _children(query, stamp, node):
    children = _issue_connection(query, stamp, node, "subIssues", _issue_link, limit=MAX_CHILDREN,
                                 unique=lambda issue: issue[:2])
    summary = _object(node.get("subIssuesSummary"))
    _require(_count(summary.get("total"), MAX_CHILDREN) == len(children), "incomplete epic membership")
    return sorted(children.values())


def _issue_selection(*, epic):
    fields = ("subIssues",) if epic else ("blockedBy", "closedByPullRequestsReferences")
    additional = ("subIssuesSummary { total }" if epic else
                  f"parent {{ {ISSUE_FIELDS} }} issueDependenciesSummary {{ blockedBy totalBlockedBy }}")
    pages = " ".join(_connection(key, *ISSUE_CONNECTIONS[key]) for key in ("labels", "comments", *fields))
    return f"{ISSUE_CONTENT} {additional} {pages}"


def _child_nodes(query, children):
    """Yield child first pages matched to their expected memberships."""
    selection = _issue_selection(epic=False)
    for start in range(0, len(children), CHILD_BATCH_SIZE):
        batch = children[start:start + CHILD_BATCH_SIZE]
        ids = {f"child{index}": member[3] for index, member in enumerate(batch)}
        variables = ", ".join(f"${alias}: ID!" for alias in ids)
        aliases = " ".join(f"{alias}: node(id: ${alias}) {{ ...EmbarkChild }}" for alias in ids)
        data = query(f"query EmbarkChildren($after: String, {variables}) {{ {aliases} }} "
                     f"fragment EmbarkChild on Issue {{ {selection} }}", {"after": None, **ids})
        _require(data.keys() == ids.keys(), "incomplete or unexpected GitHub child aliases")
        for alias, member in zip(ids, batch):
            yield member, _object(data.pop(alias))


def _read_issue(query, repository, number, node, *, epic=False):
    stamp = _stamp(node)
    ident, updated_at = stamp
    _require(ident[:2] == (repository, number), "GitHub issue identity disagrees")
    _require("stateReason" in node and node["stateReason"] in (None, *ISSUE_REASONS),
             "invalid GitHub issue state reason")

    def connection(field, convert, **options):
        return _issue_connection(query, stamp, node, field, convert, **options)

    labels = sorted(connection("labels", _label).values())
    kinds = {label.casefold() for label in labels} & KINDS
    _require(len(kinds) == 1, "GitHub issue kind is missing or ambiguous")
    kind = next(iter(kinds))
    _require(not epic or kind == "epic", "GitHub watch parent is not an epic")
    comments = connection("comments", _comment)
    evidence = {
        **_reference(ident), "kind": kind,
        "bodyDigest": _digest(_text(node.get("body"))),
        "commentsDigest": _digest(sorted(comments.values())),
        "issueDigest": _digest([ident[3], _text(node.get("title"), nonempty=True), updated_at,
                                node["stateReason"], labels]),
    }
    if epic:
        return stamp, evidence, _children(query, stamp, node)

    parent = _identity(node.get("parent"), "Issue", ISSUE_STATES)
    blocked = sorted(connection("blockedBy", _issue_link, unique=lambda issue: issue[:2]).values())
    stats = _object(node.get("issueDependenciesSummary"))
    _require(_count(stats.get("totalBlockedBy"), MAX_NODES) == len(blocked) and
             _count(stats.get("blockedBy"), MAX_NODES) == sum(blocker[2] == "OPEN" for blocker in blocked),
             "incomplete or inconsistent blocked-by graph")
    closing = sorted(connection("closedByPullRequestsReferences", _pr_link, unique=lambda pr: pr[:2]).values())
    evidence.update(parent=_reference(parent, state=False), blockedBy=[_reference(item) for item in blocked],
                    closingPullRequests=[_reference(item) for item in closing])
    return ident, evidence, parent, blocked, closing


def _branch_pr(query, repository, branch):
    owner, name = repository.split("/")
    selection = _connection("pullRequests", ", states: [OPEN], headRefName: $branch",
                            f"{PR_FIELDS} headRefName headRepository {{ {REPO_FIELDS} }}")

    def page(cursor):
        data = query(
            "query EmbarkBranch($owner: String!, $name: String!, $branch: String!, $after: String) { "
            f"repository(owner: $owner, name: $name) {{ {REPO_FIELDS} {selection} }} }}",
            {"owner": owner, "name": name, "branch": branch, "after": cursor},
        )
        repo = _object(data.get("repository"))
        _require(_repository(repo.get("nameWithOwner")) == repository, "branch lookup repository disagrees")
        return repo.get("pullRequests")

    def candidate(node):
        key, ident = _pr_link(node)
        _require(ident[0] == repository and ident[2] == "OPEN" and node.get("headRefName") == branch,
                 "branch lookup returned an unexpected pull request")
        head_repo = _repository(_object(node.get("headRepository")).get("nameWithOwner"))
        return key, (ident, head_repo)

    matches = _collect(page(None), page, candidate, unique=lambda match: match[0][:2])
    exact = [ident for ident, head in matches.values() if head == repository]
    _require(len(exact) <= 1, "recorded branch has multiple open pull requests")
    return exact[0] if exact else None


def _resolve_pr(query, repository, worker, kind, closing):
    branch, recorded = worker
    _require(len(closing) <= 1, "active child has multiple structured closing pull requests")
    linked = closing[0] if closing else None
    discovered = None
    if (linked is None or linked[2] != "OPEN") and branch is not None:
        discovered = _branch_pr(query, repository, branch)
    _require(linked is None or discovered is None or linked == discovered,
             "structured closing and branch pull requests disagree")
    selected = linked or discovered
    if recorded is not None:
        _require(selected is not None and selected[:2] == (repository, recorded), "recorded pull request is not verified")
    _require(selected is not None or branch is not None or kind not in ("task", "bug"),
             "missing recorded branch for pull request absence")
    return selected


def _remember(known, ident):
    _require(known.setdefault(ident[:2], ident) == ident and known.setdefault(ident[3], ident) == ident,
             "GitHub graph identities or states disagree")


def observe(value, *, transport=GhGraphQL):
    """Collect allowlisted embark evidence using authenticated read-only GraphQL."""
    host, repository, number, workers = _inputs(value)
    query = transport(host)
    first = _issue_node(query, repository, number, _issue_selection(epic=True))
    epic_stamp, root, children = _read_issue(query, repository, number, first, epic=True)
    epic, _ = epic_stamp
    known_issues, known_prs = {}, {}
    _remember(known_issues, epic)
    for member in children:
        _require(member[:2] != epic[:2], "epic cannot be its own child")
        _remember(known_issues, member)
    _require(all((repository, num) in known_issues for num in workers), "active child is not a direct member of the epic")
    evidence, resolved = [], set()
    for member, node in _child_nodes(query, children):
        ident, child, parent, blocked, closing = _read_issue(query, *member[:2], node)
        _require(ident == member and parent == epic, "epic membership changed or disagrees")
        for blocker in blocked:
            _require(blocker[:2] != ident[:2], "issue cannot block itself")
            _remember(known_issues, blocker)
        for link in closing:
            _remember(known_prs, link)
        worker = workers.get(ident[1]) if ident[0] == repository else None
        pr = _resolve_pr(query, repository, worker, child["kind"], closing) if worker is not None else None
        if pr is not None:
            _remember(known_prs, pr)
            _require(pr[:2] not in resolved, "multiple active children resolve to the same pull request")
            resolved.add(pr[:2])
        evidence.append({**child, "pullRequest": _reference(pr) if pr is not None else None})
    # Check the root and membership again after collecting the child views.
    selection = _connection("subIssues", *ISSUE_CONNECTIONS["subIssues"])
    current = _issue_node(query, repository, number, f"{ISSUE_STAMP} subIssuesSummary {{ total }} {selection}")
    _require(_stamp(current) == epic_stamp and _children(query, epic_stamp, current) == children,
             "epic or its membership changed during observation")
    return {"epic": root, "children": evidence}


def main():
    """Read one request and emit either a complete snapshot or a safe diagnostic."""
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        _require(len(raw) <= MAX_INPUT, "embark observer input exceeded its size limit")
        snapshot = observe(_json(raw))
    except ObservationError as error:
        print(f"embark observation unavailable: {error}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError):
        print("embark observation unavailable: invalid stream", file=sys.stderr)
        return 1
    print(json.dumps(snapshot, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
