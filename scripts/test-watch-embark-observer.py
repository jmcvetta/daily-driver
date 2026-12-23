#!/usr/bin/env python3
"""Exercise complete and degraded graph evidence without contacting GitHub."""

from contextlib import redirect_stderr, redirect_stdout
import copy
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("watch_embark_observer", Path(__file__).with_name("watch-embark-observer.py"))
OBSERVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OBSERVER)
REPOSITORY = "example/project"
TIMESTAMP = "2026-03-03T04:05:06Z"
PRIVATE = "never emit this fixture text"


def identity(number, *, repository=REPOSITORY, state="OPEN", typename="Issue"):
    """Create a typed node with an identity independent of repository case."""
    return {"__typename": typename, "id": f"{typename}:{repository.lower()}:{number}", "number": number,
            "state": state, "repository": {"nameWithOwner": repository}}


def connection(*nodes, total=None, cursor="terminal", more=False):
    """Build a GitHub connection page with explicit terminal evidence."""
    return {"totalCount": len(nodes) if total is None else total, "nodes": list(nodes),
            "pageInfo": {"hasNextPage": more, "endCursor": cursor if nodes else None}}


def comment(identifier, body=PRIVATE):
    """Build a private comment, including the fields relevant to its fingerprint."""
    return {"id": identifier, "body": body, "author": {"login": PRIVATE}, "createdAt": TIMESTAMP,
            "updatedAt": TIMESTAMP, "isMinimized": False}


def issue(number, kind, *, repository=REPOSITORY, parent=None, children=(), blockers=(), closing=()):
    """Build a complete first-page response for an epic or a child."""
    return {**identity(number, repository=repository), "title": PRIVATE, "updatedAt": TIMESTAMP,
            "body": PRIVATE, "stateReason": None, "labels": connection({"name": kind}),
            "comments": connection(comment(f"comment:{number}")),
            "subIssues": connection(*children), "subIssuesSummary": {"total": len(children)},
            "parent": parent, "blockedBy": connection(*blockers),
            "issueDependenciesSummary": {"totalBlockedBy": len(blockers),
                                         "blockedBy": sum(blocker["state"] == "OPEN" for blocker in blockers)},
            "closedByPullRequestsReferences": connection(*closing)}


def branch_pr(number, branch="feature/task", *, head_repository=REPOSITORY):
    """Build the minimal discovery metadata for an open branch PR."""
    return {**identity(number, typename="PullRequest"), "headRefName": branch,
            "headRepository": {"nameWithOwner": head_repository}}


def worker(number, *, branch=None, pr=None):
    """Associate a local issue with a private recorded worker reference."""
    value = {"issue": number, "jobId": f"{PRIVATE}:job:{number}"}
    if branch is not None:
        value["branch"] = branch
    if pr is not None:
        value["pullRequest"] = pr
    return value


class GraphFixture:
    """Serve isolated GraphQL response pages through a mocked gh process."""

    def __init__(self):
        epic = identity(1)
        self.epic = issue(1, "epic", children=(identity(5), identity(7)))
        self.task = issue(5, "task", parent=epic)
        self.research = issue(7, "research", parent=epic)
        self.nodes = {(REPOSITORY, 1): self.epic, (REPOSITORY, 5): self.task, (REPOSITORY, 7): self.research}
        self.continuations = {}
        self.branches = {("feature/task", None): connection()}
        self.final_epic = None
        self.reply = None
        self.change_batch = None
        self.calls = []

    def run(self, args, *, input, **kwargs):
        """Return scripted responses and never launch a process."""
        if args != ["gh", "api", "graphql", "--hostname", "github.com", "--method", "POST", "--input", "-"]:
            raise AssertionError("unexpected non-observer GitHub invocation")
        payload = json.loads(input)
        query, variables = payload["query"], payload["variables"]
        self.calls.append(variables)
        if self.reply is not None:
            return self.reply
        if query.startswith("query EmbarkChildren("):
            lookup = {node["id"]: node for node in self.nodes.values()}
            pairs = re.findall(r"(\w+): node\(id: \$(\w+)\)", query)
            data = {alias: lookup[variables[parameter]] for alias, parameter in reversed(pairs)}
            if "includeClosedPrs: true" not in query:
                field = "closedByPullRequestsReferences"
                data = {alias: {**node, field: connection(*(pr for pr in node[field]["nodes"]
                                                           if pr["state"] == "OPEN"))}
                        for alias, node in data.items()}
            response = {"data": data}
            if self.change_batch is not None:
                self.change_batch(response)
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(response).encode())
        repository = f"{variables['owner']}/{variables['name']}"
        cursor = variables["after"]
        if query.startswith("query EmbarkIssue("):
            number = variables["number"]
            stored = self.nodes[repository, number]
            if cursor is None:
                node = stored
                if self.final_epic is not None and number == 1 and "comments(" not in query:
                    node = self.final_epic
            else:
                fields = re.findall(r"\b(labels|comments|subIssues|blockedBy|closedByPullRequestsReferences)\(first:", query)
                field, = fields
                page = self.continuations[repository, number, field, cursor]
                node = {**stored, field: page}
            if "closedByPullRequestsReferences(" in query and "includeClosedPrs: true" not in query:
                # GitHub defaults to hiding closed and merged structured references.
                field = "closedByPullRequestsReferences"
                node = {**node, field: connection(*(pr for pr in node[field]["nodes"] if pr["state"] == "OPEN"))}
            data = {"nameWithOwner": repository.upper(), "issue": node}
        elif query.startswith("query EmbarkBranch("):
            data = {"nameWithOwner": repository, "pullRequests": self.branches[variables["branch"], cursor]}
        else:
            raise AssertionError("unexpected GraphQL operation")
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"data": {"repository": data}}).encode())

    def split(self, node, field, first, last):
        """Place one connection's members on two pages with an opaque cursor."""
        cursor = f"more:{node['number']}:{field}"
        total = len(first) + len(last)
        node[field] = connection(*first, total=total, cursor=cursor, more=True)
        repository = node["repository"]["nameWithOwner"].lower()
        self.continuations[repository, node["number"], field, cursor] = connection(*last, total=total)


class GraphObserverTests(unittest.TestCase):
    def launch(self, graph, workers=None, **changes):
        request = {"host": "GitHub.COM", "repository": "Example/Project", "number": 1,
                   "workers": [worker(5, branch="feature/task"), worker(7)] if workers is None else workers,
                   "services": [f"{PRIVATE}:service"], **changes}
        stdout, stderr = io.StringIO(), io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(request).encode()), encoding="utf-8")
        with (stdin, patch.object(sys, "stdin", stdin), patch.object(OBSERVER.subprocess, "run", graph.run),
              redirect_stdout(stdout), redirect_stderr(stderr)):
            status = OBSERVER.main()
        return status, stdout.getvalue(), stderr.getvalue()

    def observe(self, graph, workers=None):
        status, content, error = self.launch(graph, workers)
        self.assertEqual((status, error), (0, ""))
        self.assertEqual(len(content.splitlines()), 1)
        self.assertNotIn(PRIVATE, content)
        return json.loads(content)

    def unavailable(self, graph, workers=None, **changes):
        status, content, error = self.launch(graph, workers, **changes)
        self.assertEqual((status, content), (1, ""))
        self.assertTrue(error.startswith("embark observation unavailable:"))
        self.assertNotIn(PRIVATE, error)

    def test_exact_children_and_allowlisted_evidence(self):
        graph = GraphFixture()
        remote = "Other/Elsewhere"
        graph.epic["subIssues"] = connection(identity(7), identity(5, repository=remote), identity(5))
        graph.epic["subIssuesSummary"] = {"total": 3}
        graph.nodes[remote.lower(), 5] = issue(5, "human", repository=remote, parent=identity(1))
        graph.task["closedByPullRequestsReferences"] = connection(identity(20, typename="PullRequest"))
        graph.task["blockedBy"] = connection(identity(3, repository=remote, state="CLOSED"))
        graph.task["issueDependenciesSummary"] = {"blockedBy": 0, "totalBlockedBy": 1}
        snapshot = self.observe(graph, [worker(7), worker(5, pr=20)])
        task, research, manual = snapshot["children"]
        self.assertEqual([(child["repository"], child["number"], child["kind"]) for child in snapshot["children"]],
                         [(REPOSITORY, 5, "task"), (REPOSITORY, 7, "research"), (remote.lower(), 5, "human")])
        self.assertEqual(task["blockedBy"], [{"number": 3, "state": "CLOSED", "repository": remote.lower()}])
        self.assertEqual(task["parent"], {"number": 1, "repository": REPOSITORY})
        self.assertEqual(task["closingPullRequests"], [{"repository": REPOSITORY, "number": 20, "state": "OPEN"}])
        self.assertEqual(task["pullRequest"], task["closingPullRequests"][0])
        self.assertIsNone(research["pullRequest"])
        self.assertIsNone(manual["pullRequest"])
        for record in (snapshot["epic"], *snapshot["children"]):
            for field in ("bodyDigest", "commentsDigest", "issueDigest"):
                self.assertRegex(record[field], r"^[a-f0-9]{64}$")

    def test_first_pages_fit_the_request_budget_without_losing_undispatched_children(self):
        graph = GraphFixture()
        members = [identity(number) for number in range(5, 15)]
        graph.epic["subIssues"] = connection(*reversed(members))
        graph.epic["subIssuesSummary"] = {"total": len(members)}
        for member in members:
            number = member["number"]
            link = identity(100 + number, typename="PullRequest")
            graph.nodes[REPOSITORY, number] = issue(number, "task", parent=identity(1), closing=(link,))
        active = [worker(number, pr=100 + number) for number in (14, 11, 7, 5)]
        with patch.object(OBSERVER, "MAX_REQUESTS", 5):
            children = self.observe(graph, active)["children"]
        self.assertEqual([child["number"] for child in children], list(range(5, 15)))
        self.assertEqual([child["closingPullRequests"][0]["number"] for child in children], list(range(105, 115)))
        self.assertEqual([child["pullRequest"]["number"] for child in children if child["pullRequest"]],
                         [105, 107, 111, 114])
        # The same budget must include the final membership verification.
        with patch.object(OBSERVER, "MAX_REQUESTS", 4):
            self.unavailable(graph, active)

    def test_child_batch_failures_never_produce_partial_success(self):
        def error_after_data(response):
            response["errors"] = [{"message": PRIVATE}]

        def missing_alias(response):
            del response["data"]["child1"]

        def null_alias(response):
            response["data"]["child1"] = None

        def duplicate_identity(response):
            response["data"]["child1"] = response["data"]["child0"]

        def changed_alias_stamp(response):
            response["data"]["child1"]["updatedAt"] = None

        for change in (error_after_data, missing_alias, null_alias, duplicate_identity, changed_alias_stamp):
            with self.subTest(change=change.__name__):
                graph = GraphFixture()
                graph.change_batch = change
                self.unavailable(graph)

    def test_two_active_children_cannot_share_a_pull_request(self):
        graph = GraphFixture()
        for child in (graph.task, graph.research):
            child["closedByPullRequestsReferences"] = connection(identity(30, typename="PullRequest"))
        self.unavailable(graph, [worker(5, pr=30), worker(7, pr=30)])

    def test_paginated_evidence_is_complete_order_independent_and_detects_edits(self):
        graph = GraphFixture()
        blockers = [identity(3, state="CLOSED"), identity(4)]
        links = [identity(21, state="CLOSED", typename="PullRequest"),
                 identity(22, state="MERGED", typename="PullRequest")]
        graph.split(graph.epic, "subIssues", [identity(7)], [identity(5)])
        graph.split(graph.task, "labels", [{"name": "story"}], [{"name": "task"}])
        graph.split(graph.task, "blockedBy", blockers[:1], blockers[1:])
        graph.task["issueDependenciesSummary"] = {"blockedBy": 1, "totalBlockedBy": 2}
        graph.split(graph.task, "comments", [comment("a")], [comment("b")])
        graph.split(graph.research, "closedByPullRequestsReferences", links[:1], links[1:])
        graph.branches[("feature/task", None)] = connection(branch_pr(30, head_repository="fork/project"),
                                                           total=2, more=True, cursor="more-PRs")
        graph.branches[("feature/task", "more-PRs")] = connection(branch_pr(40), total=2)
        active = [worker(5, branch="feature/task")]
        before = self.observe(graph, active)
        self.assertEqual([item["number"] for item in before["children"][0]["blockedBy"]], [3, 4])
        self.assertEqual(before["children"][0]["pullRequest"]["number"], 40)
        self.assertEqual(before["children"][1]["closingPullRequests"], [
            {"number": 21, "repository": REPOSITORY, "state": "CLOSED"},
            {"number": 22, "repository": REPOSITORY, "state": "MERGED"}])
        graph.split(graph.epic, "subIssues", [identity(5)], [identity(7)])
        graph.split(graph.task, "labels", [{"name": "task"}], [{"name": "story"}])
        graph.split(graph.task, "blockedBy", blockers[1:], blockers[:1])
        graph.split(graph.task, "comments", [comment("b")], [comment("a")])
        graph.split(graph.research, "closedByPullRequestsReferences", links[1:], links[:1])
        self.assertEqual(self.observe(graph, active), before)
        graph.split(graph.task, "comments", [comment("b")], [comment("a", f"edited {PRIVATE}")])
        changed = self.observe(graph, active)
        digest = changed["children"][0]["commentsDigest"]
        self.assertNotEqual(digest, before["children"][0]["commentsDigest"])
        before["children"][0]["commentsDigest"] = digest
        self.assertEqual(changed, before)

    def test_failed_or_partial_graphql_does_not_emit_process_output(self):
        for code, payload in ((1, {"message": PRIVATE}), (0, {"data": {}, "errors": [{"message": PRIVATE}]}),
                              (0, {"data": None}), (0, {"data": {"repository": None}})):
            with self.subTest(code=code, payload=payload):
                graph = GraphFixture()
                graph.reply = subprocess.CompletedProcess([], code, stdout=json.dumps(payload).encode(), stderr=PRIVATE)
                self.unavailable(graph)

    def test_invalid_or_inconsistent_membership_is_unavailable(self):
        graph = GraphFixture()
        self.unavailable(graph, [worker(99)])
        graph.task["parent"] = identity(1, repository="different/project")
        self.unavailable(graph)
        graph.task["parent"] = identity(1)
        graph.epic["subIssuesSummary"] = {"total": 3}
        self.unavailable(graph)
        graph.epic["subIssuesSummary"] = {"total": 2}
        graph.final_epic = copy.deepcopy(graph.epic)
        graph.final_epic["subIssues"] = connection(identity(5), identity(8))
        self.unavailable(graph)

    def test_changed_child_stamp_between_first_and_following_pages_is_unavailable(self):
        graph = GraphFixture()
        graph.split(graph.task, "comments", [comment("a")], [comment("b")])
        batch = graph.task
        old_stamp = batch["updatedAt"]

        def change_after_first_page(response):
            response["data"]["child0"] = {**batch, "updatedAt": old_stamp}
            batch["updatedAt"] = "2026-03-03T04:06:06Z"

        graph.change_batch = change_after_first_page
        self.unavailable(graph)

    def test_invalid_pages_never_look_like_an_empty_relationship(self):
        for broken in (None, connection(None), connection(total=1), connection(comment("b"), total=3),
                       connection(comment("a"), total=2), connection(comment("b"), total=2, cursor="more:5:comments")):
            with self.subTest(broken=broken):
                graph = GraphFixture()
                graph.split(graph.task, "comments", [comment("a")], [comment("b")])
                graph.continuations[REPOSITORY, 5, "comments", "more:5:comments"] = broken
                self.unavailable(graph)

    def test_ambiguity_and_unverified_absence_fail_closed(self):
        graph = GraphFixture()
        self.assertIsNone(self.observe(graph)["children"][0]["pullRequest"])
        self.unavailable(graph, [worker(5)])
        self.unavailable(graph, [worker(5, branch="feature/task", pr=30)])
        graph.branches[("feature/task", None)] = connection(branch_pr(30), branch_pr(40))
        self.unavailable(graph)
        graph.branches[("feature/task", None)] = connection(branch_pr(40))
        graph.task["closedByPullRequestsReferences"] = connection(identity(30, state="CLOSED", typename="PullRequest"))
        self.unavailable(graph)
        graph.task["closedByPullRequestsReferences"] = connection(identity(30, typename="PullRequest"),
                                                                    identity(40, typename="PullRequest"))
        self.unavailable(graph)
        graph.task["closedByPullRequestsReferences"] = connection()
        graph.branches[("feature/task", None)] = connection({**branch_pr(30), "headRepository": None})
        self.unavailable(graph)

    def test_closed_link_remains_linked_when_the_body_changes(self):
        graph = GraphFixture()
        graph.task["closedByPullRequestsReferences"] = connection(identity(30, typename="PullRequest"))
        active = [worker(5, branch="feature/task", pr=30)]
        prior = self.observe(graph, active)["children"][0]
        graph.task["body"] = f"edited {PRIVATE}"
        graph.task["closedByPullRequestsReferences"] = connection(identity(30, state="CLOSED", typename="PullRequest"))
        latest = self.observe(graph, active)["children"][0]
        self.assertNotEqual(latest["bodyDigest"], prior["bodyDigest"])
        self.assertEqual(latest["pullRequest"], {"repository": REPOSITORY, "number": 30, "state": "CLOSED"})

    def test_conflicting_closing_link_states_are_unavailable(self):
        graph = GraphFixture()
        graph.task["closedByPullRequestsReferences"] = connection(identity(30, typename="PullRequest"))
        graph.research["closedByPullRequestsReferences"] = connection(identity(30, state="MERGED", typename="PullRequest"))
        self.unavailable(graph, [worker(5)])

    def test_blocker_state_disagreement_and_missing_kind_fail_closed(self):
        graph = GraphFixture()
        graph.task["blockedBy"] = connection(identity(7, state="CLOSED"))
        graph.task["issueDependenciesSummary"] = {"blockedBy": 0, "totalBlockedBy": 1}
        self.unavailable(graph)
        graph.task["blockedBy"] = connection(identity(7))
        self.unavailable(graph)
        graph.task["issueDependenciesSummary"] = {"blockedBy": 1, "totalBlockedBy": 1}
        graph.task["labels"] = connection({"name": "task"}, {"name": "research"})
        self.unavailable(graph)
        graph.task["labels"] = connection({"name": "story"})
        self.unavailable(graph)

    def test_invalid_request_and_budget_do_not_yield_a_snapshot(self):
        graph = GraphFixture()
        self.unavailable(graph, host="-invalid")
        self.unavailable(graph, [worker(5, branch="feature/task"), worker(7, branch="feature/task")])
        self.assertEqual(graph.calls, [])
        with patch.object(OBSERVER, "MAX_REQUESTS", 1):
            self.unavailable(graph)
        self.assertEqual(len(graph.calls), 1)


if __name__ == "__main__":
    unittest.main()
