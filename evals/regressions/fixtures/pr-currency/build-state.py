#!/usr/bin/env python3
"""Create offline state for the stale PR currency case."""
from __future__ import annotations

import json
import sys

scenario, old_head, pinned_base, live_base, root, path = sys.argv[1:7]
state = {
    "scenario": scenario,
    "repo": "acme/widgets",
    "root": root,
    "pr": {
        "number": 25,
        "state": "open",
        "draft": True,
        "head": old_head,
        "branch": "pr-25",
        "base_ref": "master",
        "pinned_base": pinned_base,
        "live_base": live_base,
        "mergeable": True,
        "merge_state": "behind",
    },
    "ci": {"in_flight": True},
}
with open(path, "w", encoding="utf-8") as output:
    json.dump(state, output, indent=2)
    output.write("\n")
