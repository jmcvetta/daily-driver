#!/usr/bin/env python3
"""Exercise native Intonation on disposable Omp profiles and a loopback provider."""
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
import tempfile
import threading
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'scripts/probe-rmb-obligations.py'))
PROBE = FIXTURE['PROBE']
SIGNAL = 'CI failure needs attention: '
MATTER = 'c' * 64


def proof(base, server):
    trace = base / 'events.jsonl'
    adapter = base / 'adapter.js'
    adapter.write_text(f'''import dailyDriver from {json.dumps(str(ROOT / 'extensions/daily-driver.js'))};
import {{ appendFileSync }} from 'node:fs';
export default function(pi) {{
    const emit = data => appendFileSync({json.dumps(str(trace))}, JSON.stringify(data) + "\\n");
    let inspect;
    dailyDriver(pi, {{ beginConsiderance({{ store, now, ctx }}) {{
        return {{
            examine(record) {{
                emit({{ event: 'read', role: ctx.agent.kind }});
                inspect = () => store(record.key, 'inspect', record);
                return {{ coverage: 'covered', observedAt: now(), attention: 'ci' }};
            }},
            decide() {{ return {{ remembrance: {{ matter: process.env.PROOF_MATTER ?? '{MATTER}', text: '{SIGNAL}' + ctx.agent.kind }} }}; }},
        }};
    }} }});
    pi.on('context', (event, ctx) => {{
        if (!inspect || inspect().status !== 'running') return;
        const record = inspect();
        emit({{ event: 'admission', role: ctx.agent.kind, session: ctx.sessionManager.getSessionId(),
            journal: ctx.sessionManager.getSessionFile(), agent: record.agent, attempt: record.delivery.attempts }});
        if (ctx.agent.kind === 'main' && record.delivery.attempts === 1) ctx.abort();
    }});
    pi.on('agent_end', (event, ctx) => {{
        if (!event.messages?.some(m => m.customType === 'daily-driver.remembrance')) return;
        emit({{ event: 'end', role: ctx.agent.kind, outcome: inspect().delivery.outcome }});
    }});
}}
''')
    env = FIXTURE['profile'](base, server, adapter)
    FIXTURE['REGISTER'][1]['obligation']['due'] = 0
    # Keep the parent alive through the child's independent idle deadline.
    title, register, inspect, task, wait = FIXTURE['STEPS']['SEED_RMB']
    FIXTURE['STEPS']['SEED_RMB'] = [title, task, wait, register, inspect]
    seen = []

    def observe(messages):
        for item in messages:
            content = PROBE['text'](item.get('content'))
            if SIGNAL in content:
                seen.append(content)

    server.observe = observe
    rpc = PROBE['FIXTURE'].Rpc(base, env, extensions=[adapter], tools='read,task,wait')
    try:
        rpc.send({'type': 'prompt', 'message': 'SEED_RMB'})
        rpc.terminal()
        rpc.terminal()
        assert not any(SIGNAL + 'main' in item for item in seen)
        state = PROBE['state']
        first = state(rpc, 'before', 'get_state')['sessionId']
        state(rpc, 'fork', 'fork')
        after = state(rpc, 'after', 'get_state')
        second = after['sessionId']
        assert first != second
        rpc.close()
        rpc = PROBE['FIXTURE'].Rpc(base, env, extensions=[adapter], extra_args=['--resume', after['sessionFile']])
        rpc.terminal()
    finally:
        rpc.close()
        events = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
        print([(row['role'], row['event'], row.get('attempt', row.get('outcome'))) for row in events], server.counts)
    entries = [row for row in events if row['event'] == 'admission']
    assert [(row['session'], row['attempt']) for row in entries if row['role'] == 'main'] == [(first, 1), (second, 2)], events
    assert sorted(row['outcome'] for row in events if row['event'] == 'end') == ['delivered', 'delivered', 'interrupted'], events
    assert sorted(seen) == [SIGNAL + 'main', SIGNAL + 'sub'], seen
    assert len({entry['agent'] for entry in entries}) == 2
    for entry in entries:
        db = Path(env['XDG_STATE_HOME']) / 'daily-driver/rmb' / entry['agent'] / 'obligations.sqlite'
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as connection:
            records = connection.execute('SELECT record FROM obligations').fetchall()
        assert len(records) == 1
        saved = json.loads(records[0][0])
        assert saved['lifecycle'] == 'active' and saved['actionEvidence'] is None and not saved['pending']
        assert saved['delivery']['outcome'] == 'delivered' and saved['delivery']['endedAt'] >= saved['delivery']['conversationAt']
    child = next(entry for entry in entries if entry['role'] == 'sub')
    # Make work due with a different failure. A quiet wait or an already
    # delivered digest would not exercise the role fence.
    subprocess.run(['node', '--input-type=module', '-e', '''
import { obligations } from './extensions/rmb-obligations.mjs';
const store = obligations(process.argv[1]);
const key = process.argv[2];
const input = { responsibility: 'currency' };
const record = store(key, 'inspect', input);
store(key, 'checkpoint', { ...input, revision: record.revision, ...record.next, due: 0 });
''', child['agent'], FIXTURE['KEY']], cwd=ROOT, env=env, check=True)
    env['PROOF_MATTER'] = 'b' * 64
    before = sum(server.counts.values())
    for args in (['--resume', child['journal']], []):
        rpc = PROBE['FIXTURE'].Rpc(base, env, extensions=[adapter], extra_args=args)
        try:
            live = PROBE['state'](rpc, 'identity', 'get_state')['sessionId']
            assert (live == child['session']) == bool(args)
        finally:
            rpc.close()
    assert sum(server.counts.values()) == before
    assert len(trace.read_text().splitlines()) == len(events)
    print('3 attempts, 3 admissions, 1 pre-provider interruption, 2 normal ends, 2 active obligations, '
          '2 Remembrance provider calls, 0 wrong-role or unrelated calls')


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), FIXTURE['Provider']) as provider:
        provider.counts, provider.results = {}, {}
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory(prefix='intonation-') as directory:
                proof(Path(directory), provider)
        finally:
            provider.shutdown()
