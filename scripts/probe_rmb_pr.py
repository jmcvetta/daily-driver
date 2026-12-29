"""Disposable GitHub and live PR recovery scenario for the loaded Omp extension."""
import json
import os
import select
import shutil
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class GitHub(BaseHTTPRequestHandler):
    """Serve only PR status, currency, CI and review evidence on loopback."""

    def log_message(self, *_args):
        pass

    def reply(self, value, status=200):
        self.server.calls.append((self.command, self.path))
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = urlsplit(self.path).path.removeprefix('/repos/team/repo/')
        parts = route.split('/')
        if parts[0] == 'pulls' and len(parts) == 2:
            number = int(parts[1])
            return self.reply(dict(number=number, state='open', draft=False, labels=[], mergeable=True,
                                   head={'sha': str(number) * 20, 'ref': 'feature'},
                                   base={'ref': 'master', 'repo': {'full_name': 'team/repo'}}))
        if route == 'branches/master':
            return self.reply({'commit': {'sha': 'a' * 40}})
        if route.startswith('compare/'):
            return self.reply({'status': 'ahead', 'behind_by': 0})
        if route == 'actions/runs':
            return self.reply({'total_count': 0, 'workflow_runs': []})
        if route.endswith('/check-runs'):
            sha = parts[1]
            result = self.server.checks[int(sha[:2])]
            return self.reply({'total_count': 1, 'check_runs': [dict(id=1, name='suite', head_sha=sha,
                               status='completed' if result else 'in_progress', conclusion=result)]})
        if route.endswith('/status'):
            return self.reply({'sha': parts[1], 'statuses': [], 'total_count': 0})
        if route.endswith('/requested_reviewers'):
            return self.reply({'users': [], 'teams': []})
        if route.endswith(('/reviews', '/comments')):
            return self.reply([])
        self.reply({}, 404)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path != '/graphql' or not payload['query'].lstrip().startswith('query '):
            return self.reply({}, 405)
        threads = {'nodes': [], 'pageInfo': {'hasNextPage': False, 'endCursor': None}}
        self.reply({'data': {'repository': {'pullRequest': {'reviewThreads': threads}}}})

    def do_PUT(self):
        self.reply({}, 405)


class UpdateGitHub(GitHub):
    """Only the expected-head PUT may change the synthetic PR."""
    def do_GET(self):
        source = self.server
        if self.path.endswith('/pulls/42'):
            return self.reply(dict(number=42, state='open', draft=False, labels=[], mergeable=not source.conflict,
                                   head={'sha': source.head, 'ref': 'feature', 'repo': {'full_name': 'team/repo'}},
                                   base={'ref': 'master', 'repo': {'full_name': 'team/repo'}}))
        if '/compare/' in self.path:
            includes = source.current and not (source.unrelated and '/compare/' + '42' * 20 in self.path)
            return self.reply({'status': 'ahead' if includes else 'diverged', 'behind_by': int(not includes)})
        super().do_GET()

    def do_PUT(self):
        assert self.path == '/repos/team/repo/pulls/42/update-branch'
        source = self.server
        source.writes.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
        if source.disconnect:
            source.received.set()
            assert source.release.wait(20)
            self.close_connection = True
            return
        source.head, source.current = '42' + 'b' * 38, True
        self.reply({}, 202)


def proof(base, env, extension, provider, rpc_class, scenarios, title, key, updates=False):
    """Run one installed executable for all exits, recoveries, controls and deliveries."""
    with ThreadingHTTPServer(('127.0.0.1', 0), UpdateGitHub if updates else GitHub) as source:
        source.calls, source.checks = [], {42: None, 43: None}
        threading.Thread(target=source.serve_forever, daemon=True).start()
        try:
            env = {**env, 'RMB_GITHUB_ENDPOINT': f'http://127.0.0.1:{source.server_port}/',
                   'RMB_GITHUB_TOKEN': 'local-only'}
            key = key.replace('fixture.example', f'127.0.0.1:{source.server_port}')
            provider.expected = f'127.0.0.1:{source.server_port}/team/repo#42: CI failed.'
            recovery(base, env, extension, provider, rpc_class, scenarios, title, key, source, updates)
        finally:
            source.shutdown()


def recovery(base, env, extension, provider, rpc_class, scenarios, title, key, source, updates):
    binary = Path(env['HOME']) / '.cargo/bin/rmb'
    binary.parent.mkdir(parents=True)
    shutil.copy2(env.pop('DAILY_DRIVER_RMB'), binary)
    state = Path(env['XDG_STATE_HOME']) / 'daily-driver/rmb'
    log = base / 'requests'
    wrapper = base / 'capture'
    wrapper.write_text(f'''#!/usr/bin/python3
import json, os, sys
raw = sys.stdin.buffer.read()
with open({str(log)!r}, 'a') as out:
    print(json.dumps([os.getpid(), json.loads(raw)]), file=out)
fd = os.memfd_create('request')
os.write(fd, raw)
os.lseek(fd, 0, 0)
os.dup2(fd, 0)
os.execl({str(binary)!r}, 'rmb')
''')
    wrapper.chmod(0o700)
    env['DAILY_DRIVER_RMB'] = str(wrapper)
    done = base / 'terminal'
    os.mkfifo(done)
    barrier = base / 'terminal.mjs'
    barrier.write_text(f'''import {{ writeFileSync }} from 'node:fs';
export default pi => pi.on('agent_end', event => {{
    if (event.isTerminal !== false && !event.willContinue)
        writeFileSync({json.dumps(str(done))}, event.messages.at(-1).stopReason);
}});
''')
    reader = os.open(done, os.O_RDWR | os.O_NONBLOCK)
    timer_ready = base / 'timer-ready'
    os.mkfifo(timer_ready)
    timer_reader = os.open(timer_ready, os.O_RDWR | os.O_NONBLOCK)
    trace = base / 'native.jsonl'
    instrument = base / 'watch-native.mjs'
    instrument.write_text(f'''import dailyDriver from {json.dumps(str(extension))};
import {{ appendFileSync, writeFileSync as requireTimerReadyFile }} from 'node:fs';
export default pi => {{
    const timers = new Set();
    function requireTimerReady() {{
        requireTimerReadyFile({json.dumps(str(timer_ready))}, 't');
    }}
    function track(event, extra) {{
        appendFileSync({json.dumps(str(trace))}, JSON.stringify({{ event, extra, timers:timers.size }})+'\\n');
    }}
    const observe = ctx => ctx && new Proxy(ctx, {{
        get(target, name) {{
            if (name === 'setTimeout') return (fn, ms) => {{
                const id = target.setTimeout((...args) => {{
                    timers.delete(id); track('expiry'); return fn(...args);
                }}, ms);
                timers.add(id); track('timer', ms);
                requireTimerReady();
                return id;
            }};
            if (name === 'clearTimer') return id => {{
                timers.delete(id); track('cancel'); return target.clearTimer(id);
            }};
            if (name === 'ui' && process.env.FIXTURE_UI === 'missing') return undefined;
            if (name === 'ui') return new Proxy(target.ui, {{
                get(ui, k) {{
                    if (k === 'notify') return (...args) => {{
                        track('notice', args[0]);
                        if (process.env.FIXTURE_UI === 'failed') throw Error('fixture display interruption');
                        return ui.notify(...args);
                    }};
                    return ui[k];
                }}
            }});
            return target[name];
        }}
    }});
    dailyDriver(new Proxy(pi, {{
        get(target, name) {{
            if (name === 'on') return (type, cb) => target.on(type, (event, ctx) => cb(event, observe(ctx)));
            if (name === 'registerTool') return tool => target.registerTool({{...tool,
                execute: (id, args, signal, update, ctx) => tool.execute(id,args,signal,update,observe(ctx)) }});
            return target[name];
        }}
    }}));
    pi.on('session_start', () => track('start'));
    pi.on('message_start', ({{message}}) => {{
        if (message.customType === 'daily-driver:rmb') track('admission');
    }});
}};
''')

    def events():
        return [json.loads(line) for line in trace.read_text().splitlines()]

    def register(scope, subject=42, workflow='pr'):
        request = {'responsibility': scope, 'command': {'op': 'register', 'authority': 'observe',
                   'plan': {'next': 'wait-ci' if scope == 'ci' else 'wait-review', 'due': 1}}}
        return 'daily_driver_watch', {'action': 'rmb', 'request': json.dumps(request),
            'key': key.replace('#42', f'#{subject}').replace('pr:', f'{workflow}:')}

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()]

    def start(*args):
        return rpc_class(base, env, extensions=[instrument, barrier], extra_args=args)

    def session(rpc):
        rpc.send({'type': 'get_state', 'id': 'state'})
        return rpc.until(lambda f: f.get('id') == 'state')['data']['sessionFile']

    def register_pending(abrupt):
        phase = 'ABRUPT_PR' if abrupt else 'NORMAL_PR'
        scenarios[phase] = [title, register('ci'), register('review'), register('landing'),
                            register('currency'), register('review', 43, 'review-cycle'), register('ci')]
        prior = set(state.glob('main-*.sqlite'))
        source.checks = {42: None, 43: None}
        rpc = start()
        try:
            rpc.send({'type': 'prompt', 'message': phase})
            rpc.terminal()
            # RPC publishes agent_end before the extension finishes draining
            # its terminal callbacks. Disconnect only after that native fence.
            assert select.select([reader], [], [], 6)[0] and os.read(reader, 32) == b'stop'
            original = session(rpc)
            database, = set(state.glob('main-*.sqlite')) - prior
            deadlines = scale_plan(database)
            before_exit = counters()
            if abrupt:
                rpc.process.kill()
        finally:
            rpc.close()
        assert rpc.process.returncode == (-9 if abrupt else 0), rpc.process.returncode
        return original, database, deadlines, before_exit

    def scale_plan(path):
        # Only while Omp is attached, after its turn has finished. The native
        # timer remains armed at the original deadline until disconnect.
        connection = sqlite3.connect(path)
        try:
            now = time.time_ns() // 1_000_000
            with connection:
                rows = connection.execute('SELECT rowid, record FROM obligations').fetchall()
                assert len(rows) == 5
                for rowid, raw in rows:
                    record = json.loads(raw)
                    interval = record['cadence']['interval']
                    remaining = record['plan']['due'] - now
                    assert 0 < remaining <= interval and interval >= 120_000
                    # Scale remaining time and cadence by 500. Allow an extra
                    # second for graceful shutdown before the first deadline.
                    record['cadence']['interval'] = interval // 500
                    record['plan']['due'] = now + 1000 + remaining // 500
                    connection.execute('UPDATE obligations SET record=? WHERE rowid=?',
                                       (json.dumps(record), rowid))
            return {rowid: json.loads(raw) for rowid, raw in connection.execute(
                'SELECT rowid, record FROM obligations')}
        finally:
            connection.close()

    def counters():
        return len(calls()), len(source.calls), dict(provider.counts), len(events())

    def miss_deadlines(saved, before_exit):
        # The absent owner cannot advance the record. Project each next
        # instant from the stored due and cadence, and check that no writer did.
        instants = {row: [record['plan']['due'] + n * record['cadence']['interval'] for n in range(3)]
                    for row, record in saved.items()}
        assert all(len(set(times)) == 3 for times in instants.values())
        assert time.time_ns() // 1_000_000 < min(times[0] for times in instants.values())
        before = counters()
        # Include shutdown itself. Only cancellation of the live native
        # timer is expected between the last attached sample and exit.
        assert before[:3] == before_exit[:3], (before_exit, before)
        shutdown = events()[before_exit[3]:]
        assert all(event['event'] == 'cancel' for event in shutdown), shutdown
        source.checks = {42: 'failure', 43: 'failure'}
        for due in sorted({t for times in instants.values() for t in times}):
            remaining = max(0, (due * 1_000_000 - time.time_ns()) / 1_000_000_000)
            assert not select.select([reader], [], [], remaining)[0]
            assert time.time_ns() // 1_000_000 >= due
            assert before == counters(), (before, counters(), calls()[before[0]:], events()[before[3]:])
            assert not any(Path(f'/proc/{pid}/exe').resolve() == binary for pid, _ in calls())
            assert saved == {rowid: json.loads(raw) for rowid, raw in db.execute(
                'SELECT rowid, record FROM obligations')}
            if due >= max(times[1] for times in instants.values()):
                source.checks[43] = 'success'
        print('Elapsed durable deadlines (ms):', instants)
        return before

    if updates:
        from probe_rmb_notice import ministration
        try:
            return ministration(env, provider, scenarios, title, register, start, session,
                                events, reader, state, key, source, timer_reader)
        finally:
            os.close(reader)
            os.close(timer_reader)

    db = None

    def records():
        return {(json.loads(run)['subject'], json.loads(scope)): json.loads(record)
                for run, scope, record in db.execute('SELECT * FROM obligations')}

    try:
        for abrupt in (False, True):
            if db is not None:
                db.close()
            delivered = len(provider.deliveries)
            original, database, deadlines, before_exit = register_pending(abrupt)
            db = sqlite3.connect(database)
            initial = records()
            assert len(initial) == 5 and all(r['last_success'] for r in initial.values()), (initial, source.calls)
            assert initial[42, 'ci']['last_pr']['ci'] == initial[43, 'review']['last_pr']['ci'] == 'pending'
            assert all(r['delivery'] is None for r in initial.values())
            assert len(provider.deliveries) == delivered
            before = miss_deadlines(deadlines, before_exit)
            rpc = start('--fork' if abrupt else '--session', original)
            try:
                rpc.terminal()
                assert select.select([reader], [], [], 6)[0] and os.read(reader, 32) == b'stop'
                resumed = session(rpc)
                assert (resumed != original) == abrupt
                deadlines = scale_plan(database)
                before_exit = counters()
            finally:
                rpc.close()
            requests = [r for _, r in calls()[before[0]:]]
            assert sum(any(t.get('resume') for t in r.get('triggers', [])) for r in requests) == 1
            assert len(provider.deliveries) == delivered + 1, (provider.counts, provider.deliveries)
            assert provider.deliveries[-1] in (provider.expected, [{'type': 'text', 'text': provider.expected}])
            assert sum(e['event'] == 'admission' for e in events()[before[3]:]) == 1
            assert max(e['timers'] for e in events()) == 1, events()
            assert sum(provider.counts.values()) - sum(before[2].values()) == 1
            assert len([r for r in requests if 'ticket' in r and r['observation']['event'] == 'admission']) == 1
            assert sum('/check-runs' in path for _, path in source.calls[before[1]:]) == 2, source.calls[before[1]:]
            current = records()
            assert current[42, 'ci']['delivery']['state'] == 'finished', current
            assert current[43, 'review']['delivery'] is None
            assert current[43, 'review']['last_pr']['ci'] == 'passing'
            assert all(r['plan']['due'] > time.time_ns() // 1_000_000 for r in current.values())
            assert all(method == 'GET' or (method, path) == ('POST', '/graphql') for method, path in source.calls)
            print('Abrupt' if abrupt else 'Normal', 'exit: 3 missed deadlines, 0 absent calls, 1 resume,',
                  len(current), 'responsibilities,', len(source.calls) - before[1], 'source reads,',
                  '1 new admission and provider delivery; resolved review quiet')
            # A separate overdue resume for the same failure must not redeliver.
            before = miss_deadlines(deadlines, before_exit)
            if select.select([timer_reader], [], [], 0)[0]:
                os.read(timer_reader, 4096)
            rpc = start('--session', resumed)
            try:
                session(rpc)
                assert select.select([timer_reader], [], [], 15)[0], "resumed scheduler did not arm a deadline"
                os.read(timer_reader, 4096)
            finally:
                rpc.close()
            assert sum('/check-runs' in path for _, path in source.calls[before[1]:]) == 2, source.calls[before[1]:]
            assert provider.counts == before[2] and len(provider.deliveries) == delivered + 1
            assert not any(e['event'] == 'admission' for e in events()[before[3]:])
            assert records()[42, 'ci']['delivery']['attempts'] == 1
            print('Duplicate overdue resume: no admission or model turn')
        # Replay two identical native hints under the original binding. A second
        # read is due only for the first sequence; neither is a new model turn.
        hints = base / 'hints.mjs'
        hints.write_text(f'''export default pi => pi.on('session_start', (_, ctx) => {{
            const event = {{sessionId:ctx.sessionManager.getSessionId(),
                hints:[{{key:{json.dumps(key)},scope:"ci",sequence:9}}]}};
            pi.events.emit("daily-driver:rmb-result", event);
            pi.events.emit("daily-driver:rmb-result", event);
        }});''')
        before = (len(source.calls), dict(provider.counts), len(calls()))
        rpc = rpc_class(base, env, extensions=[instrument, hints], extra_args=['--session', original])
        try:
            session(rpc)
            # A registration is idempotent and waits for the native event drain.
            scenarios['DUPLICATE_HINT'] = [register('ci')]
            rpc.send({'type': 'prompt', 'message': 'DUPLICATE_HINT'})
            rpc.terminal()
        finally:
            rpc.close()
        assert len(provider.deliveries) == 2 and records()[42, 'ci']['delivery']['attempts'] == 1
        assert sum(len(t.get('hints', [])) for _, r in calls()[before[2]:] for t in r.get('triggers', [])) == 2
        assert sum('/check-runs' in path for _, path in source.calls[before[0]:]) == 1
        assert provider.counts['DUPLICATE_HINT'] == 2
        before = (len(source.calls), dict(provider.counts), len(events()))
        database.chmod(0o644)
        try:
            rpc = start('--session', original)
            try:
                session(rpc)
            finally:
                rpc.close()
        finally:
            database.chmod(0o600)
        lost = events()[before[2]:]
        assert any(e['event'] == 'notice' and 'unavailable' in e['extra'] for e in lost), lost
        assert all(e['timers'] == 0 for e in lost), lost
        assert before[:2] == (len(source.calls), provider.counts)
        print('One live timer, one native admission, one exact model input; lost storage reported with no timer')
        print('Final live inspection:', json.dumps({
            'role': 'main', 'changed_session': resumed != original,
            'last_pr': records()[42, 'ci']['last_pr'],
            'provider': provider.deliveries, 'notices': lost,
            'records': {f'{subject}/{scope}': [r['revision'], r['plan']['due'], r['last_success']]
                        for (subject, scope), r in records().items()},
        }, sort_keys=True))
        # Bind a pending obligation to a real child. Reopen its exact session
        # as a main agent after dropping the event and passing its deadline.
        child_info = base / 'child-binding'
        capture = base / 'child-binding.mjs'
        capture.write_text(f'''import {{ writeFileSync }} from 'node:fs';
export default pi => pi.on('session_start', (_, ctx) => {{
    if (ctx.agent.kind === 'sub') writeFileSync({json.dumps(str(child_info))},
        JSON.stringify([ctx.sessionManager.getSessionId(), ctx.sessionManager.getSessionFile()]));
}});''')
        scenarios['PR_ROLE_PARENT'] = [title, ('task', {'i': 'Binding child watch', 'context': 'Isolated proof only.',
            'tasks': [{'agent': 'proof', 'name': 'BoundChild', 'task': 'PR_ROLE_CHILD',
                       'solutionSpace': 'Only the listed extension tools.'}]}), ('wait', {'i': 'Waiting for child watch'})]
        scenarios['PR_ROLE_CHILD'] = [title, register('ci')]
        source.checks[42] = None
        rpc = rpc_class(base, env, extensions=[extension, capture], tools='read,task,wait')
        try:
            rpc.send({'type': 'prompt', 'message': 'PR_ROLE_PARENT'})
            rpc.terminal()
        finally:
            rpc.close()
        child_id, child_file = json.loads(child_info.read_text())
        child_db, = state.glob('sub-*.sqlite')
        child = sqlite3.connect(child_db)
        try:
            with child:
                child.execute("UPDATE obligations SET record=json_set(record,'$.plan.due',1)")
            saved, = child.execute('SELECT record FROM obligations').fetchone()
            assert json.loads(saved)['last_pr']['ci'] == 'pending'
            source.checks[42] = 'failure'
            before = (len(source.calls), dict(provider.counts), len(calls()))
            rpc = start('--session', child_file)
            try:
                rpc.send({'type': 'get_state', 'id': 'wrong-role'})
                assert rpc.until(lambda f: f.get('id') == 'wrong-role')['data']['sessionId'] == child_id
            finally:
                rpc.close()
            wrong = calls()[before[2]:]
            assert wrong and all(req['agent']['role'] == 'main' and 'ticket' not in req for _, req in wrong)
            assert before[:2] == (len(source.calls), provider.counts)
            assert child.execute('SELECT record FROM obligations').fetchone() == (saved,)
            print('Child session reopened as main: 0 reads, admissions or model calls; child record unchanged')
        finally:
            child.close()
    finally:
        if db is not None:
            db.close()
        os.close(reader)
        os.close(timer_reader)
