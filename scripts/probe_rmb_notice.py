"""Observe Omp's native notify frames separately from every local provider input."""
import json
import os
import select
import sqlite3
import threading
import time
import uuid
from pathlib import Path


def isolation(base, env, extension, provider, rpc_class):
    marker = uuid.uuid4().hex
    adapter = extension.with_name('rmb.mjs')
    fixture = base / 'notice.mjs'
    fixture.write_text(f'''import {{displayOperatorNotice}} from {json.dumps(str(adapter))};
export default pi => {{
    let first = true;
    pi.on('agent_end', (_, ctx) => {{
        if (!first) return;
        first = false;
        ctx.setTimeout(() => displayOperatorNotice(ctx, '{marker}-idle'), 50);
    }});
    pi.on('agent_start', (_, ctx) => {{
        if (!first) return displayOperatorNotice(ctx, '{marker}-busy');
    }});
}};''')
    provider.inputs = []

    def call(kind):
        rpc.send({'type': kind, 'id': kind})
        reply = rpc.until(lambda f: f.get('id') == kind and f.get('type') == 'response')
        assert reply['success'], reply
        return reply.get('data')

    def notice(mode):
        rpc.until(lambda f: f.get('method') == 'notify' and marker + '-' + mode in str(f))

    def prompt(text, busy=False):
        before = len(provider.inputs)
        rpc.send({'type': 'prompt', 'message': text})
        if busy:
            notice('busy')
        end = rpc.terminal()
        assert len(provider.inputs) == before + 1, (provider.counts, str(end)[-300:])

    # First use of a disposable model includes Omp's capability probes.
    rpc = rpc_class(base, env, extensions=[])
    try:
        rpc.send({'type': 'prompt', 'message': 'Initialize local provider.'})
        rpc.terminal()
    finally:
        rpc.close()
    baseline = len(provider.inputs)
    rpc = rpc_class(base, env, extensions=[fixture])
    try:
        prompt('Start the proof.')
        notice('idle')
        state = call('get_state')
        assert not state['isStreaming'] and len(provider.inputs) == baseline + 1
        original = state['sessionFile']
        # Retain enough real history to cross Omp's recent-token boundary.
        for i in range(8):
            prompt(f'During live turn {i}. ' + 'sample ' * 4000, True)
        prompt('Next request.', True)
    finally:
        rpc.close()
    for mode in ('--session', '--fork'):
        rpc = rpc_class(base, env, extensions=[extension], extra_args=[mode, original])
        try:
            session = call('get_state')['sessionFile']
            assert (session == original) == (mode == '--session')
            prompt('After ' + mode)
            if mode == '--session':
                before = len(provider.inputs)
                call('compact')
                assert len(provider.inputs) > before
                prompt('After compaction.')
        finally:
            rpc.close()
        assert marker not in Path(session).read_text()
    assert all(marker.encode() not in body for body in provider.inputs)
    print('Native idle and busy notify frames; no extra turn, marker absent from journals and',
          len(provider.inputs), 'provider requests including resume, compaction and fork')


def ministration(env, provider, scenarios, title, register, start, session,
                 events, reader, state, key, source, timer_reader):
    """Use the same installed PR adapter with controlled reads, writes and clock."""
    provider.inputs = []
    provider.expected = key.split(':run:')[0][3:] + ': The branch has a conflict.'
    notice = key.split(':run:')[0][3:] + ': branch includes the examined tip of master.'
    source.received, source.release = threading.Event(), threading.Event()

    def ended(rpc):
        rpc.terminal()
        assert select.select([reader], [], [], 8)[0] and os.read(reader, 32) == b'stop'

    def seed(mode):
        source.writes, source.head = [], '42' * 20
        source.current, source.conflict, source.disconnect, source.unrelated = True, False, False, False
        env.pop('FIXTURE_UI', None)
        phase = 'UPDATE_' + mode.upper()
        tool, args = register('currency')
        request = json.loads(args['request'])
        request['command']['authority'] = 'clean-branch-update'
        args['request'] = json.dumps(request)
        scenarios[phase] = [title, (tool, args), register('review'), register('ci')]
        prior = set(state.glob('main-*.sqlite'))
        rpc = start()
        try:
            rpc.send({'type': 'prompt', 'message': phase})
            ended(rpc)
            original = session(rpc)
        finally:
            rpc.close()
        database, = set(state.glob('main-*.sqlite')) - prior
        assert not source.writes
        return original, sqlite3.connect(database)

    def record():
        raw, = db.execute("SELECT record FROM obligations WHERE responsibility='\"currency\"'").fetchone()
        return json.loads(raw)

    def due(delay=0):
        with db:
            value = record()
            value['plan']['due'] = time.time_ns() // 1_000_000 + delay
            if value['ministration'] and value['ministration']['retry_at']:
                value['ministration']['retry_at'] = 1
            db.execute("UPDATE obligations SET record=? WHERE responsibility='\"currency\"'", (json.dumps(value),))

    def resume(conflict=False):
        if select.select([timer_reader], [], [], 0)[0]:
            os.read(timer_reader, 4096)
        rpc = start('--session', original)
        try:
            if conflict:
                ended(rpc)
            assert session(rpc) == original
            assert select.select([timer_reader], [], [], 15)[0], "resumed scheduler did not arm a deadline"
            os.read(timer_reader, 4096)
        finally:
            rpc.close()

    for mode in ('submitted', 'missing', 'failed', 'lost', 'conflict'):
        original, db = seed(mode)
        source.current = False
        env['FIXTURE_UI'] = mode
        count, index = len(provider.inputs), len(events())
        source.calls.clear()
        try:
            if mode == 'conflict':
                source.conflict = True
                due()
                resume(True)
                assert not source.writes and record()['delivery']['state'] == 'finished'
                assert len(provider.inputs) == count + 1 and len(provider.deliveries) == 1
                assert notice not in str(events()[index:])
                print('Conflict: one provider Remembrance, zero writes and Operator Notices')
                continue
            if mode == 'lost':
                source.disconnect = True
                due(3000)
                rpc = start('--session', original)
                try:
                    assert source.received.wait(10)
                    assert record()['ministration']['outcome'] == 'pending'
                    rpc.process.kill()
                finally:
                    rpc.close()
                    source.release.set()
                source.disconnect = False
                resume()
                assert record()['ministration']['checks'] == 1
                source.head, source.current, source.unrelated = '42' + 'c' * 38, True, True
                due()
                resume()
                assert record()['ministration']['checks'] == 2
                assert not record()['ministration']['verified_head']
                assert notice not in str(events()[index:])
                source.unrelated = False
                source.head = '42' + 'b' * 38
            due()
            resume()
            if mode == 'submitted':
                put = source.calls.index(('PUT', '/repos/team/repo/pulls/42/update-branch'))
                for path in ('/pulls/42', '/branches/master', '/compare/' + '42' * 20 + '...' + source.head):
                    assert any(p.endswith(path) for method, p in source.calls[put+1:] if method == 'GET')
            attempt = record()['ministration']
            assert attempt['outcome'] == 'verified' and attempt['verified_head'] == source.head, attempt
            assert attempt['display'] == ('submitted' if mode == 'lost' else 'unavailable' if mode == 'missing' else mode), attempt
            due()
            resume()
            assert record()['ministration'] == attempt
            assert source.writes == [{'expected_head_sha': '42' * 20}], source.writes
            assert len(provider.inputs) == count, provider.counts
            assert sum(e['event'] == 'notice' and e['extra'] == notice for e in events()[index:]) == int(mode != 'missing')
            assert notice not in Path(original).read_text()
            print(mode, 'one expected-head PUT,', attempt['checks'], 'verification(s), UI:', attempt['display'],
                  'zero provider calls or replay')
        finally:
            db.close()
    assert not any(notice.encode() in body for body in provider.inputs)
