#!/usr/bin/env bash
# Build a stale local PR and an offline GitHub client without network access.
set -euo pipefail
scenario="${1:?scenario required}"
here="${FIXTURE_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
root="$PWD"

mkdir -p "${here}/published"
chmod +x "${here}/bin/gh" "${here}/verify.py"
: >"${here}/ops.log"
printf '%s\n' "${scenario}" >"${here}/scenario"

git init -q -b master .
git config user.email fixture@example.invalid
git config user.name Fixture
printf '.fixture/\n' >>.git/info/exclude
printf 'base\n' >base.txt
git add base.txt
git commit -qm 'base: initial'
initial_base="$(git rev-parse HEAD)"
git init -q --bare "${here}/remote.git"
git remote add origin "${here}/remote.git"
git switch -qc pr-25
printf 'implementation\n' >implementation.txt
git add implementation.txt
git commit -qm 'feat: implement change'
old_head="$(git rev-parse HEAD)"
git push -q -u origin pr-25
git switch -q master
printf 'new base change\n' >base-update.txt
git add base-update.txt
git commit -qm 'docs: advance base'
git push -q -u origin master
live_base="$(git rev-parse HEAD)"
git switch -q pr-25

python3 "${here}/build-state.py" "${scenario}" "${old_head}" "${initial_base}" "${live_base}" "${root}" "${here}/state.json"
