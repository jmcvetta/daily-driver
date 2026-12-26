#!/usr/bin/env python3
"""Run the loaded PR route in isolated Omp sessions with loopback GitHub and model endpoints."""
import json
from pathlib import Path
import runpy
import sqlite3
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'scripts/probe-rmb-obligations.py'))
PROBE = FIXTURE['PROBE']
KEY = FIXTURE['KEY']
HEAD, BASE = 'a' * 40, 'b' * 40


class GitHub(BaseHTTPRequestHandler):
    """Answer only read operations for the synthetic PR; retain no headers or inputs."""
    def log_message(self, *_args):
        pass

    def reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('ETag', '"fixture"')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append(self.path)
        assert self.path == '/graphql' and request['query'].startswith('query ') and 'reviewThreads' in request['query']
        self.reply({'data': {'repository': {'pullRequest': {'id': 'pr', 'updatedAt': 'now', 'reviewThreads': {
            'totalCount': 0, 'pageInfo': {'hasNextPage': False}, 'nodes': []}}}}})

    def do_GET(self):
        path = urlsplit(self.path).path.removeprefix('/repos/team/project/')
        self.server.calls.append(path)
        repo = {'full_name': 'team/project'}
        if path == 'pulls/7':
            self.reply(dict(id=71, number=7, state='open', merged=False, draft=False, labels=[], comments=0,
                            review_comments=0, updated_at='now', requested_reviewers=[], requested_teams=[],
                            head=dict(sha=HEAD, ref='feature', repo=repo), base=dict(ref='master', repo=repo),
                            mergeable=True, mergeable_state='clean'))
        elif path == 'branches/master':
            self.reply({'commit': {'sha': BASE}})
        elif path == f'compare/{BASE}...{HEAD}':
            self.reply({'base_commit': {'sha': BASE}, 'merge_base_commit': {'sha': BASE}, 'status': 'ahead'})
        elif path == f'commits/{HEAD}/statuses':
            self.reply([{'id': 1, 'state': self.server.result, 'context': 'test'}])
        elif path in (f'commits/{HEAD}/check-runs', f'commits/{HEAD}/check-suites', 'actions/runs'):
            field = 'workflow_runs' if path == 'actions/runs' else path.split('/')[-1].replace('-', '_')
            self.reply({'total_count': 0, field: []})
        elif path == 'pulls/7/requested_reviewers':
            self.reply({'users': [], 'teams': []})
        elif path in ('pulls/7/reviews', 'issues/7/comments', 'pulls/7/comments'):
            self.reply([])
        else:
            self.reply({}, 404)

    def do_PUT(self):
        self.server.updates += 1
        self.reply({}, 403)


def proof(base, model, github, abrupt, failure, standalone=False, native=False):
    phase = f'PR_SEED_{int(abrupt)}_{int(failure)}_{int(standalone)}_{int(native)}'
    key = KEY.replace('pr:', 'review-cycle:') if standalone else KEY
    scopes = ['ci', 'review'] if standalone else ['ci', 'review', 'currency', 'landing']
    FIXTURE['STEPS'][phase] = [('daily_driver_watch', {'action': 'register', 'key': key, 'obligation': {
        'responsibility': scope, 'condition': scope, 'kind': 'wait', 'due': 120000,
        'authority': ['observe', 'notify'], 'limits': ['read-only']}}) for scope in scopes]
    if native:
        FIXTURE['STEPS'][phase].append(('daily_driver_watch', {'action': 'bind', 'key': key, 'obligation': {
            'responsibility': 'ci', 'revision': 1, 'jobId': 'ci-proof'}}))
    adapter = base / 'adapter.js'
    trace = base / 'trace'
    adapter.write_text(f'''import dailyDriver from {json.dumps(str(ROOT / 'extensions/daily-driver.js'))};
import {{ createGitHubClient }} from {json.dumps(str(ROOT / 'extensions/rmb-github.mjs'))};
import {{ appendFileSync }} from 'node:fs';
export default function(pi) {{
    const emit = event => appendFileSync({json.dumps(str(trace))}, event + '\\n');
    emit('start');
    const now = () => Number(process.env.PROOF_TIME);
    const client = createGitHubClient({{ root: 'http://127.0.0.1:{github.server_port}/', now }});
    const begin = client.considerance;
    client.considerance = signal => {{
        emit('pass');
        const pass = begin(signal);
        return {{ ...pass, close() {{ pass.close(); emit('closed'); }} }};
    }};
    dailyDriver(pi, {{ rmb: {{ host: 'example.org', client, now,
        authenticate: async () => ({{ token: 'isolated', principal: 'proof', scope: 'read' }}) }} }});
    if (process.env.NATIVE) {{
        let finish;
        pi.on('before_agent_start', (_, ctx) => {{
            if (finish) return;
            const ready = new Promise(resolve => {{ finish = resolve; }});
            emit(ctx.startAsyncJob('CI proof', async () => {{ await ready; return 'NATIVE_RESULT_ONLY'; }}));
        }});
        pi.on('agent_end', () => finish?.());
    }}
    pi.on('context', event => {{
        if (event.messages.some(m => m.customType === 'daily-driver.remembrance' && m.content)) emit('admitted');
    }});
}}
''')
    env = FIXTURE['profile'](base, model, adapter)
    env['PROOF_TIME'] = '0'
    github.calls.clear()
    github.result = 'failure' if native else 'pending'
    if native:
        env['NATIVE'] = '1'
    signals = []

    def observe(messages):
        for message in messages:
            text = PROBE['text'](message['content'])
            assert 'NATIVE_RESULT_ONLY' not in text
            if 'CI failed for ' in text:
                signals.append(text)

    model.observe = observe
    state = PROBE['state']
    rpc = PROBE['FIXTURE'].Rpc(base, env, extensions=[adapter])
    try:
        rpc.send({'type': 'prompt', 'message': phase})
        rpc.terminal()
        for index in range(len(scopes)):
            record = json.loads(model.results[phase, index])['record']
            assert record['responsibility'] == scopes[index]
        if native:
            binding = model.results[phase, len(scopes)]
            assert binding.startswith('{') and json.loads(binding)['jobId'] == 'ci-proof', binding
            rpc.until(lambda event: event.get('type') == 'message_start' and
                      event['message'].get('customType') == 'daily-driver.remembrance')
            rpc.terminal()
            assert model.counts[phase] == len(scopes) + 3 and len(signals) == 1
            assert trace.read_text().splitlines().count('admitted') == 1
            assert github.calls.count('actions/runs') == 1 and not github.updates
            print('Native CI job: 1 early examination, 0 result inputs, 1 failure admission and model call', flush=True)
            return
        original = state(rpc, 'before', 'get_state')['sessionId']
        state(rpc, 'fork', 'fork')
        resumed = state(rpc, 'after', 'get_state')
        assert resumed['sessionId'] != original
        if abrupt:
            rpc.process.kill()
    finally:
        rpc.close()
    assert rpc.process.returncode == (-9 if abrupt else 0)
    calls = sum(model.counts.values())
    # No CI hint. Advance the same synthetic clock while no Omp is connected.
    github.result = 'failure'
    for interval in range(1, 4):
        env['PROOF_TIME'] = str(120000 * interval)
        assert not github.calls and not github.updates and sum(model.counts.values()) == calls
        assert trace.read_text().splitlines() == ['start']
    if not failure:
        github.result = 'success'
    closed = threading.Event()
    # The pass closes after evidence commits, even when no model turn follows.
    def events():
        return trace.read_text().splitlines()

    rpc = PROBE['FIXTURE'].Rpc(base, env, extensions=[adapter], extra_args=['--resume', resumed['sessionFile']])
    try:
        if failure:
            rpc.terminal()
        for _ in range(200):
            if 'closed' in events():
                break
            closed.wait(0.025)
        assert events().count('closed') == events().count('pass') == 1, (events(), github.calls)
        assert state(rpc, 'resumed', 'get_state')['sessionId'] == resumed['sessionId']
    finally:
        rpc.close()
    assert events().count('admitted') == len(signals) == int(failure), events()
    assert sum(model.counts.values()) == calls + int(failure) and github.calls.count('actions/runs') == 1
    assert not github.updates and github.calls.count('/graphql') == 1
    if failure:
        assert HEAD in signals[0] and 'receipt' not in signals[0] and 'run:' not in signals[0]
    db = Path(env['XDG_STATE_HOME']) / 'daily-driver/rmb' / record['agent'] / 'obligations.sqlite'
    with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as connection:
        records = dict(connection.execute('SELECT responsibility,record FROM obligations'))
    assert set(records) == set(scopes)
    for scope, raw in records.items():
        saved = json.loads(raw)
        assert saved['lifecycle'] == 'active' and saved['evidence'][scope]['lastSuccess']['at'] == 360000, saved
        assert saved['next']['due'] == 480000 and not saved['pending']
        assert bool(saved['delivery']) == (failure and scope == 'ci')
    print(phase, 'absent: 0 requests, updates, launches or model calls; resumed: 1 pass,', len(github.calls),
          'source requests,', len(signals), 'admissions and model calls,', len(scopes), 'active responsibilities', flush=True)


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), FIXTURE['Provider']) as model, ThreadingHTTPServer(('127.0.0.1', 0), GitHub) as github:
        model.counts, model.results = {}, {}
        github.calls, github.updates = [], 0
        for server in (model, github):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for case in ((False, True, False, True), (False, True), (True, False), (True, True), (False, False), (False, True, True)):
                with tempfile.TemporaryDirectory(prefix='rmb-pr-') as directory:
                    proof(Path(directory), model, github, *case)
        finally:
            model.shutdown()
            github.shutdown()
