#!/usr/bin/env bash
# Initialize the isolated issue-edge state and expose only the fixture CLI.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cp "$root/fixture-state.template.json" "$root/fixture-state.json"
: >"$root/issue-actions.jsonl"
rm -f "$root/fixture-verification.txt"
chmod +x "$root/bin/gh"
printf '%s\n' 'offline issue-edge fixture ready'
