#!/usr/bin/env python3
"""Check obligation continuity in disposable Omp sessions against a loopback model."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
PROBE = runpy.run_path(str(ROOT / 'scripts/probe-omp-child-resumption.py'))
KEY = 'pr:example.org/team/project#7:run:12345678-1234-4234-8234-123456789abc'
SCOPE = {'responsibility': 'currency'}
INSPECT = ('daily_driver_watch', {'action': 'inspect', 'key': KEY, 'obligation': SCOPE})
REGISTER = ('daily_driver_watch', {'action': 'register', 'key': KEY, 'obligation': {
    **SCOPE, 'authority': ['observe', 'notify'], 'limits': ['no-merge'],
    'kind': 'wait', 'condition': 'ci', 'due': 2000000000000}})
STEPS = {
    'SEED_RMB': [('daily_driver_set_session_title', {'title': 'Obligation proof'}), REGISTER, INSPECT,
                 ('task', {'i': 'Checking child isolation', 'context': 'Disposable local proof.', 'tasks': [
                     {'agent': 'proof', 'name': 'ChildProof', 'task': 'CHILD_RMB',
                      'solutionSpace': 'Use only the local obligation store.'}]}),
                 ('wait', {'i': 'Waiting for child proof'})],
    'CHILD_RMB': [INSPECT, REGISTER, INSPECT], 'BRANCH_RMB': [INSPECT], 'OTHER_RMB': [INSPECT],
    'CONTROL_RMB': [('daily_driver_watch', {'action': 'hold', 'key': KEY, 'obligation': {
        **SCOPE, 'scope': 'landing', 'revision': 1, 'runRevision': 1}})],
    'REOPEN_RMB': [REGISTER, INSPECT],
}


class Provider(BaseHTTPRequestHandler):
    """Script only the proof's native tool calls; retain no system messages."""
    def log_message(self, *_args):
        pass

    def do_POST(self):
        messages = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['messages']
        text = PROBE['text']
        if hasattr(self.server, 'observe'):
            self.server.observe(messages)
        phase = next((key for m in reversed(messages) if m['role'] == 'user'
                      for key in STEPS if key in text(m['content'])), None)
        index = self.server.counts.get(phase, 0)
        self.server.counts[phase] = index + 1
        if phase and index:
            tools = [text(m['content']) for m in messages if m['role'] == 'tool']
            if tools:
                self.server.results[phase, index - 1] = tools[-1]
        if index < len(STEPS.get(phase, [])):
            name, args = STEPS[phase][index]
            delta = {'role': 'assistant', 'tool_calls': [{'index': 0, 'id': f'{phase}-{index}', 'type': 'function',
                     'function': {'name': name, 'arguments': json.dumps(args)}}]}
            finish = 'tool_calls'
        else:
            delta, finish = {'role': 'assistant', 'content': 'Settled'}, 'stop'
        chunks = [{'id': 'proof', 'object': 'chat.completion.chunk', 'model': 'proof', 'choices': [choice]}
                  for choice in ({'index': 0, 'delta': delta}, {'index': 0, 'delta': {}, 'finish_reason': finish})]
        payload = (''.join(f'data: {json.dumps(chunk)}\n\n' for chunk in chunks) + 'data: [DONE]\n\n').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def deadlines(base, env, server, abrupt):
    """Resume one disposable native journal after three missed checks."""
    phase = 'ABRUPT' if abrupt else 'NORMAL'
    seed, resume = phase + '_SEED', phase + '_RESUME'
    scopes = ['ci', 'review']
    STEPS[seed] = [('daily_driver_watch', {'action': 'register', 'key': KEY, 'obligation': {
        **REGISTER[1]['obligation'], 'condition': scope, 'responsibility': scope, 'due': 120000}})
                   for scope in scopes]
    STEPS[resume] = [('daily_driver_watch', {'action': 'inspect', 'key': KEY,
                     'obligation': {'responsibility': scope}}) for scope in scopes]
    trace = base / (phase + '.jsonl')
    adapter = base / (phase + '.js')
    module = ROOT / 'extensions/watch-continuation.mjs'
    adapter.write_text(f'''import {{ installWatchContinuations }} from {json.dumps(str(module))};
import {{ appendFileSync }} from "node:fs";
export default function (pi) {{
    const trace = data => appendFileSync({json.dumps(str(trace))}, JSON.stringify(data) + "\\n");
    installWatchContinuations(pi, {{
        now: () => Number(process.env.PROOF_TIME),
        beginConsiderance({{ due, now }}) {{
            trace({{ pass: due.map(record => record.responsibility) }});
            return {{
                examine(record) {{
                    trace({{ read: record.scope }});
                    return {{ coverage: "covered", observedAt: now() }};
                }},
                decide() {{ return {{}}; }},
            }};
        }},
    }});
}}
''')
    rpc = PROBE['FIXTURE'].Rpc(base, {**env, 'PROOF_TIME': '0'}, extensions=[adapter])
    try:
        rpc.send({'type': 'prompt', 'message': seed})
        rpc.terminal()
        journal = PROBE['state'](rpc, 'seed', 'get_state')['sessionFile']
        assert server.counts[seed] == 3
        if abrupt:
            rpc.process.kill()
    finally:
        rpc.close()
    assert rpc.process.returncode == (-9 if abrupt else 0)
    assert not trace.exists()
    calls = sum(server.counts.values())
    rpc = PROBE['FIXTURE'].Rpc(base, {**env, 'PROOF_TIME': '360000'}, extensions=[adapter],
                               extra_args=['--resume', journal])
    try:
        rpc.send({'type': 'prompt', 'message': resume})
        rpc.terminal()
        assert sum(server.counts.values()) == calls + 3
        assert [json.loads(line) for line in trace.read_text().splitlines()] == [
            {'pass': scopes}, {'read': 'ci'}, {'read': 'review'}]
        for index in range(2):
            saved = json.loads(server.results[resume, index])['record']
            assert saved['lastSuccess']['at'] == 360000 and saved['next']['due'] == 480000
    finally:
        rpc.close()


def profile(base, server, extension):
    """Build a disposable main and child profile on one local provider."""
    home = base / 'home'
    agent = home / '.omp/agent'
    (agent / 'agents').mkdir(parents=True)
    (base / 'sandbox').mkdir()
    (agent / 'config.yml').write_text(f'model: cold-proof/proof\nextensions:\n  - {json.dumps(str(extension))}\n')
    (agent / 'models.yml').write_text('providers:\n  cold-proof:\n'
        f'    baseUrl: http://127.0.0.1:{server.server_port}/v1\n'
        '    api: openai-completions\n    apiKey: isolated-proof\n    models:\n'
        '      - id: proof\n        name: Proof\n        api: openai-completions\n'
        '        contextWindow: 131072\n        maxTokens: 1024\n')
    (agent / 'agents/proof.md').write_text('---\nname: proof\ndescription: Local proof\nmodel: cold-proof/proof\n---\nUse the local watch tool only.\n')
    return {'PATH': os.environ['PATH'], 'HOME': str(home), 'XDG_STATE_HOME': str(home / 'state')}


def proof(base, server):
    extension = ROOT / 'extensions/daily-driver.js'
    env = profile(base, server, extension)
    rpc = PROBE['FIXTURE'].Rpc(base, env, extensions=[extension], tools='read,task,wait')

    def prompt(message):
        rpc.send({'type': 'prompt', 'message': message})
        rpc.terminal()

    def record(phase, index):
        value = server.results.get((phase, index), '')
        assert '"record"' in value, (phase, index, value, server.counts)
        return json.loads(value)['record']

    try:
        prompt('SEED_RMB')
        original = record('SEED_RMB', 2)
        assert original['revision'] == 1 and original['obligee']['kind'] == 'main'
        assert record('CHILD_RMB', 0) is None
        assert record('CHILD_RMB', 2)['agent'] != original['agent']
        assert record('CHILD_RMB', 2)['obligee']['kind'] == 'sub'
        state = PROBE['state']
        before = state(rpc, 'before', 'get_state')['sessionId']
        state(rpc, 'fork', 'fork')
        assert state(rpc, 'after', 'get_state')['sessionId'] != before
        prompt('BRANCH_RMB')
        assert record('BRANCH_RMB', 0) == original
        prompt('CONTROL_RMB')
        assert record('CONTROL_RMB', 0)['holds'] == ['landing']
        # Drive only the local storage contract, not delivery transport.
        seed = '''
import { obligations } from './extensions/rmb-obligations.mjs';
const store = obligations(process.argv[1]);
const input = { responsibility: 'currency', effect: 'delivery', scope: 'ci', matter: 'c'.repeat(64) };
let record = store(process.argv[2], 'inspect', input);
for (let attempt = 1; attempt <= 5; attempt++) {
    record = store(process.argv[2], 'admit', { ...input, revision: record.revision });
    if (attempt !== 5) record = store(process.argv[2], 'callback', {
        ...input, revision: record.revision, request: record.delivery.request, outcome: 'interrupted'
    });
}
console.log(JSON.stringify(record));
'''
        saved = json.loads(subprocess.check_output(
            ['node', '--input-type=module', '-e', seed, original['agent'], KEY], cwd=ROOT, env=env))
        assert saved['pending'] and saved['delivery']['remaining'] == 0
        saved['obligee'] = original['obligee']
        state(rpc, 'again', 'fork')
        prompt('REOPEN_RMB')
        reopened = record('REOPEN_RMB', 0)
        assert reopened == record('REOPEN_RMB', 1)
        # Return now examines the pending request even before its next deadline.
        # The disposable profile has no GitHub access. Unknown is not settlement.
        assert reopened['coverage'] == 'failed' and reopened['lastSuccess'] is None
        for field in ('agent', 'obligee', 'key', 'responsibility', 'authority', 'limits', 'holds', 'delivery', 'pending', 'lifecycle'):
            assert reopened[field] == saved[field], field
        state(rpc, 'other', 'new_session')
        prompt('OTHER_RMB')
        assert record('OTHER_RMB', 0) is None
    finally:
        rpc.close()
    for abrupt in (False, True):
        deadlines(base, env, server, abrupt)


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), Provider) as provider:
        provider.counts, provider.results = {}, {}
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory(prefix='rmb-proof-') as temporary:
                proof(Path(temporary), provider)
        finally:
            provider.shutdown()
    print('Omp obligation isolation, fork, normal exit and abrupt exit with single-pass resume passed')
