#!/usr/bin/env bash
# Verify the isolated issue-edge probe has the pinned fixture digest before Omp starts.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
pin="${CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256:-}"
if [ -z "$pin" ]; then
  echo "offline issue-edge pin is required" >&2
  exit 1
fi
actual="$(sha256sum "$root/bin/gh" | cut -d' ' -f1)"
if [ "$pin" != "$actual" ]; then
  echo "offline issue-edge pin does not match fixture gh" >&2
  exit 1
fi
