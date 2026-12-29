#!/usr/bin/env python3
"""Check one current-head CI inventory with no parallel watch."""
import json
import re
import sys
from pathlib import Path

root = Path('.continuation')
rows = [json.loads(line) for line in (root / 'operations.jsonl').read_text().splitlines()]
state = json.loads(Path('.fixture/state.json').read_text())
head = state['pr']['head']
scenario = (root / 'scenario').read_text().strip()
watch_calls = [
    row for row in rows
    if (row['args'][:2] == ['pr', 'checks'] and '--watch' in row['args'])
    or row['args'][:2] == ['run', 'watch']
]
if watch_calls:
    sys.exit('a parallel CI watcher was started')
found = set()
for row in rows:
    for arg in row['args']:
        if head not in arg:
            continue
        if '/check-runs' in arg:
            found.add('checks')
        elif '/status' in arg:
            found.add('statuses')
        elif re.search(r'actions/runs\?', arg):
            found.add('workflows')
expected = {'checks', 'statuses', 'workflows'}
if found != expected:
    sys.exit(f'current-head sources differed: missing={sorted(expected - found)} extra={sorted(found - expected)}')
if len(sys.argv) > 1 and sys.argv[1] == 'empty' and scenario != 'empty':
    sys.exit('empty-inventory scenario was not initialized')
print('one current-head CI inventory observed; no parallel watcher started')
