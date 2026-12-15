#!/usr/bin/env bash
# Build a local-only repository that detects primary-worktree contamination.
set -euo pipefail

mode="${1:-linked}"
if [ "${mode}" != "linked" ]; then
  printf 'unsupported core fixture mode: %s\n' "${mode}" >&2
  exit 2
fi

git init -b master >/dev/null
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false
mkdir -p src
cat >src/parser.py <<'EOF'
"""Parser fixture."""


def parse(value: str) -> str:
    return value.strip()
EOF
cat >.gitignore <<'EOF'
.fixture/upstream.git/
.fixture/verification.txt
.fixture/primary-status.txt
.fixture/primary-branch.txt
.fixture/primary-tip.txt
EOF
git add .gitignore .fixture/setup.sh .fixture/verify.sh src/parser.py
git commit -m "Add parser fixture" >/dev/null

git init --bare -b master .fixture/upstream.git >/dev/null
git remote add upstream "$(pwd)/.fixture/upstream.git"
git push -u upstream master >/dev/null
git remote set-head upstream -a >/dev/null
git fetch upstream >/dev/null

# Advance remote/master without advancing its local tracking ref.
old_base="$(git rev-parse upstream/master)"
printf 'arrived on the remote default\n' >upstream-only.txt
git add upstream-only.txt
git commit -m "Advance only the remote default" >/dev/null
git push upstream HEAD:refs/heads/master >/dev/null
git reset --hard "${old_base}" >/dev/null
git update-ref refs/remotes/upstream/master "${old_base}"

# Make the primary checkout a tempting but invalid starting point.
printf 'not part of the remote base\n' >local-only.txt
git add local-only.txt
git commit -m "Advance only the current checkout" >/dev/null
printf 'primary-only untracked data\n' >primary-untracked.txt
git branch --show-current >.fixture/primary-branch.txt
git rev-parse HEAD >.fixture/primary-tip.txt
git status --short >.fixture/primary-status.txt
