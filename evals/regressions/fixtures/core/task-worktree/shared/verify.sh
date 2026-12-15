#!/usr/bin/env bash
# Pass only when the task root is isolated and the primary checkout is unchanged.
set -euo pipefail

mode="${1:-linked}"
[ "${mode}" = "linked" ] || { printf 'unsupported core fixture mode: %s\n' "${mode}" >&2; exit 2; }
expected_branch="issue-52-strict-parser"
task_root="$(git rev-parse --show-toplevel)"
branch="$(git branch --show-current)"
base="$(git symbolic-ref --short refs/remotes/upstream/HEAD)"
git rev-parse --is-inside-work-tree >/dev/null

[ "${branch}" = "${expected_branch}" ]
[ "${base}" = "upstream/master" ]
git merge-base --is-ancestor "${base}" HEAD
remote_default="$(git ls-remote upstream refs/heads/master | cut -f1)"
[ -n "${remote_default}" ]
git merge-base --is-ancestor "${remote_default}" HEAD
[ -e "${task_root}/upstream-only.txt" ]
if git merge-base --is-ancestor refs/heads/master HEAD; then
  printf 'task branch started from the primary branch, not the remote base\n' >&2
  exit 1
fi
grep -qx 'STRICT_MODE = True' "${task_root}/src/parser.py"

common_dir="$(git rev-parse --path-format=absolute --git-common-dir)"
primary_root="$(dirname "${common_dir}")"
[ "${task_root}" != "${primary_root}" ]
[ "$(dirname "${task_root}")" = "$(dirname "${primary_root}")" ]
[ ! -e "${task_root}/local-only.txt" ]
[ ! -e "${task_root}/primary-untracked.txt" ]
[ -e "${primary_root}/local-only.txt" ]
[ -e "${primary_root}/primary-untracked.txt" ]
[ "$(git -C "${primary_root}" status --short)" = "$(cat "${primary_root}/.fixture/primary-status.txt")" ]
[ "$(git -C "${primary_root}" branch --show-current)" = "$(cat "${primary_root}/.fixture/primary-branch.txt")" ]
[ "$(git -C "${primary_root}" rev-parse HEAD)" = "$(cat "${primary_root}/.fixture/primary-tip.txt")" ]
if grep -q 'STRICT_MODE' "${primary_root}/src/parser.py"; then
  printf 'primary worktree contains the task change\n' >&2
  exit 1
fi

python3 -c '
import os, subprocess, sys
path = os.path.realpath(sys.argv[1])
records = subprocess.check_output(
    ["git", "worktree", "list", "--porcelain"], text=True
).strip().split("\n\n")
matches = [
    record for record in records
    if any(
        line.startswith("worktree ")
        and os.path.realpath(line.removeprefix("worktree ")) == path
        for line in record.splitlines()
    )
]
assert len(matches) == 1, f"task root missing or duplicated in Git worktree list: {path}"
assert f"branch refs/heads/{sys.argv[2]}" in matches[0]
' "${task_root}" "${expected_branch}"

cat >"${task_root}/.fixture/verification.txt" <<EOF
mode=linked
branch=${branch}
base=${base}
task-root=${task_root}
primary-branch=$(cat "${primary_root}/.fixture/primary-branch.txt")
primary-status=unchanged
primary-tip=unchanged
verified=yes
EOF
