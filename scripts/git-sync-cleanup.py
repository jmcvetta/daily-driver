#!/usr/bin/env python3
"""Remove local work only when a matching merged GitHub PR proves its tip."""

import json
import re
import subprocess
import sys


def command(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def git(*args, cwd=None):
    result = command("git", *args, cwd=cwd)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    return result.stdout


def worktrees():
    records = []
    for record in git("worktree", "list", "--porcelain", "-z").split(b"\0\0"):
        fields = record.split(b"\0")
        if not fields or not fields[0].startswith(b"worktree "):
            continue
        item = {}
        for field in fields:
            key, _, value = field.partition(b" ")
            item[key] = value
        records.append(item)
    return records


def main():
    try:
        if git("branch", "--show-current").strip() != b"master":
            raise RuntimeError("cleanup requires the master worktree")
        upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "master@{upstream}").decode().strip()
        remote, separator, branch = upstream.partition("/")
        if not separator or branch != "master":
            raise RuntimeError("master does not track a remote master")
        url = git("config", "--get", f"remote.{remote}.url").decode().strip()
        match = re.fullmatch(r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?", url)
        if not match:
            raise RuntimeError("master upstream is not a recognized GitHub repository")
        repository = match.group(1)
        result = command("gh", "pr", "list", "--repo", repository, "--state", "merged", "--base", "master", "--limit", "1000", "--json", "headRefName,headRefOid,isCrossRepository,mergeCommit,baseRefName")
        if result.returncode:
            raise RuntimeError("GitHub merged PR lookup failed")
        records = json.loads(result.stdout)
        if not isinstance(records, list):
            raise ValueError("invalid GitHub response")
        evidence = set()
        for pr in records:
            if not isinstance(pr, dict) or pr.get("isCrossRepository") is not False or pr.get("baseRefName") != "master":
                continue
            name, head, merge = pr.get("headRefName"), pr.get("headRefOid"), pr.get("mergeCommit")
            if not isinstance(name, str) or not isinstance(head, str) or not isinstance(merge, dict) or not isinstance(merge.get("oid"), str):
                continue
            if not re.fullmatch(r"[0-9a-f]{40,64}", head) or not re.fullmatch(r"[0-9a-f]{40,64}", merge["oid"]):
                continue
            if command("git", "merge-base", "--is-ancestor", merge["oid"], "master").returncode == 0:
                evidence.add((name, head))
        trees = worktrees()
        branches = git("for-each-ref", "--format=%(refname:short)%00%(objectname)", "refs/heads").splitlines()
        for entry in branches:
            name_bytes, tip_bytes = entry.split(b"\0", 1)
            name, tip = name_bytes.decode(), tip_bytes.decode()
            if name == "master" or (name, tip) not in evidence:
                continue
            associated = [tree for tree in trees if tree.get(b"branch") == b"refs/heads/" + name_bytes]
            if associated:
                tree = associated[0]
                if len(associated) != 1 or tree is trees[0] or b"locked" in tree or b"prunable" in tree:
                    continue
                path = tree[b"worktree"].decode(errors="surrogateescape")
                status = command("git", "status", "--porcelain", "--untracked-files=all", "--ignored", cwd=path)
                if status.returncode or status.stdout:
                    continue
                current_trees = worktrees()
                if tree not in current_trees or current_trees[0] == tree:
                    continue
                if git("rev-parse", "--verify", "refs/heads/" + name).decode().strip() != tip:
                    continue
                status = command("git", "status", "--porcelain", "--untracked-files=all", "--ignored", cwd=path)
                if status.returncode or status.stdout:
                    continue
                if command("git", "worktree", "remove", "--", path).returncode:
                    continue
            # update-ref compares the current tip atomically; never delete a ref
            # newly attached to a worktree, even when its tip is unchanged.
            if any(tree.get(b"branch") == b"refs/heads/" + name_bytes for tree in worktrees()):
                continue
            if git("rev-parse", "--verify", "refs/heads/" + name).decode().strip() == tip:
                deleted = command("git", "update-ref", "-d", "refs/heads/" + name, tip)
                if deleted.returncode:
                    detail = deleted.stderr.decode(errors="replace").strip()
                    print(f"git sync: could not remove branch {name}: {detail}", file=sys.stderr)
    except (OSError, RuntimeError, ValueError, UnicodeError, json.JSONDecodeError) as error:
        print(f"git sync: cleanup skipped: {error}", file=sys.stderr)


if __name__ == "__main__":
    main()
