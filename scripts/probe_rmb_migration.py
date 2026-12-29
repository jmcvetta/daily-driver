"""Exercise native handoff without opening any existing owner state."""
import json
import threading
from http.server import ThreadingHTTPServer

from probe_rmb_pr import GitHub


def proof(base, env, extension, provider, rpc_class):
    """Use a stopped synthetic registration; a missing response cannot wake a turn."""
    with ThreadingHTTPServer(('127.0.0.1', 0), GitHub) as source:
        source.calls, source.checks = [], {42: None}
        threading.Thread(target=source.serve_forever, daemon=True).start()
        try:
            host = f'127.0.0.1:{source.server_port}'
            env = {**env, 'RMB_GITHUB_ENDPOINT': f'http://{host}/', 'RMB_GITHUB_TOKEN': 'local-only'}
            fixture = base / 'migration.mjs'
            fixture.write_text(f'''import {{ migrateRmb, invokeRmb }} from {json.dumps(str(extension.with_name("rmb.mjs")))};
import {{createHash, randomUUID}} from 'node:crypto';
export default pi => {{
  pi.on('agent_end', (_,ctx) => ctx.setTimeout(async () => {{
    try {{
      const manager = ctx.sessionManager;
      const {{kind, id, parentId}} = ctx.agent;
      const origin = manager.getEntries().slice(0,3).map(e => [e.id,e.timestamp]);
      const lineage = createHash('sha256').update(JSON.stringify([kind,id,parentId,origin])).digest('hex');
      const key = 'pr:{host}/team/repo#42';
      const registrationId = randomUUID();
      await pi.appendEntry('daily-driver-watch', {{schema:1,key,sessionId:manager.getSessionId(),
        registrationId,revision:1,lifecycle:'stopped',tombstone:true,stopCause:'control'}});
      const snapshot = {{key,common:ctx.cwd,owner:{{role:kind,lineage}}}};
      const send = async phase => (await migrateRmb(ctx,pi,{{...snapshot,phase}})).migration;
      const before = await send('inspect');
      const prepared = await send('prepare');
      const proof = {{receipt:prepared.receipt,legacy:'retired',services:'drained',queue:'empty',lease:'exclusive'}};
      const refused = await send({{activate:{{...proof,turn:'unknown'}}}});
      const done = await send({{activate:{{...proof,turn:'ended'}}}});
      const result = await invokeRmb(ctx,{{key:key+':run:'+registrationId,
        request:JSON.stringify({{responsibility:'currency',command:{{op:'inspect'}}}})}},undefined,pi);
      ctx.ui.notify('migration:'+JSON.stringify([before.status,prepared.status,refused.status,done.status,result.inspection?.stopped]));
    }} catch (e) {{ctx.ui.notify('migration:'+e.message,'error')}}
  }},50));
}};''')
            rpc = rpc_class(base, env, extensions=[fixture])
            try:
                rpc.send({'type': 'prompt', 'message': 'Initialize synthetic upgrade.'})
                rpc.terminal()
                calls = provider.counts.copy()
                frame = rpc.until(lambda f: f.get('method') == 'notify' and 'migration:' in str(f))
                assert 'migration:["source","prepared","blocked","imported",true]' in str(frame), frame
                assert not source.calls and provider.counts == calls, (source.calls, provider.counts)
                print('Native retirement proof fenced uncertain execution; stopped import made no calls or turns.')
            finally:
                rpc.close()
            source.checks[43] = 'failure'
            provider.expected = f'{host}/team/repo#43: CI failed.'
            failing_ci(base, env, extension, provider, rpc_class, source, host)
        finally:
            source.shutdown()


def failing_ci(base, env, extension, provider, rpc_class, source, host):
    """Import a due PR twice, deliver one failure and reconsider every scope after admission."""
    fixture = base / 'migration-ci.mjs'
    fixture.write_text(f'''import {{ migrateRmb, invokeRmb, connectRmb, installIntonation }} from {json.dumps(str(extension.with_name("rmb.mjs")))};
import {{createHash, randomUUID}} from 'node:crypto';
export default pi => {{
  const lifetime = new AbortController();
  const key = 'pr:{host}/team/repo#43';
  const registrationId = randomUUID();
  const run = key+':run:'+registrationId;
  const scopes = ['currency','ci','review','landing'];
  let trigger, sent = 0, first = true;
  pi.on('session_shutdown', () => lifetime.abort());
  const deliver = installIntonation(pi, () => lifetime.signal, () => trigger?.({{}}));
  pi.on('agent_end', (_,ctx) => ctx.setTimeout(async () => {{
    try {{
      if (!first) {{
        await trigger({{hints:scopes.map(scope => ({{key:run,scope,sequence:1}}))}});
        const records = {{}};
        for (const responsibility of scopes) {{
          const reply = await invokeRmb(ctx,{{key:run,request:JSON.stringify({{responsibility,
            command:{{op:'inspect'}}}})}}, lifetime.signal, pi);
          records[responsibility] = reply.inspection.record;
        }}
        const covered = scopes.every(scope => records[scope].last_success && records[scope].cadence?.hint === 1);
        const deliveries = scopes.filter(scope => records[scope].delivery);
        ctx.ui.notify('rechecked:'+JSON.stringify([covered,sent,deliveries,records.ci.delivery?.state,
          records.ci.delivery?.attempts,records.ci.last_pr?.ci,records.landing.last_pr?.ci,records.review.last_pr?.ci]));
        return;
      }}
      first = false;
      const manager = ctx.sessionManager;
      const {{kind,id,parentId}} = ctx.agent;
      const origin = manager.getEntries().slice(0,3).map(e => [e.id,e.timestamp]);
      const lineage = createHash('sha256').update(JSON.stringify([kind,id,parentId,origin])).digest('hex');
      await pi.appendEntry('daily-driver-watch', {{schema:1,key,sessionId:manager.getSessionId(),
        registrationId,revision:2,lifecycle:'active',deadline:1,delaySeconds:120,pending:false,
        lastDeliveryTime:null,lastDeliveryError:null,state:{{workflow:'pr',host:'{host}',repository:'team/repo',
          number:43,nextAction:'Read CI',authorityRefs:[],holds:[],workers:[],services:[],observations:[]}}}});
      const send = async phase => (await migrateRmb(ctx,pi,{{key,common:ctx.cwd,owner:{{role:kind,lineage}},phase}},lifetime.signal)).migration;
      const {{receipt}} = await send('prepare');
      const activate = {{receipt,legacy:'retired',services:'drained',queue:'empty',lease:'exclusive',turn:'ended'}};
      for (let i=0; i<2; i++) {{
        if ((await send({{activate}})).status !== 'imported') throw Error('Activation failed');
      }}
      trigger = connectRmb(ctx,lifetime.signal,(...args) => {{sent++; deliver(...args);}},pi);
      await trigger({{resume:true}});
      if (sent !== 1) throw Error('Expected exactly one initial delivery: '+sent);
    }} catch (e) {{ctx.ui.notify('rechecked:'+e.message,'error')}}
  }},50));
}};''')
    rpc = rpc_class(base, env, extensions=[fixture])
    try:
        rpc.send({'type': 'prompt', 'message': 'Start an isolated failing PR upgrade.'})
        rpc.terminal()
        baseline = sum(provider.counts.values())
        result = rpc.until(lambda f: f.get('method') == 'notify' and 'rechecked:' in str(f))
        assert 'rechecked:[true,1,["ci"],"finished",1,"failing","failing",null]' in str(result), (result, source.calls)
        assert len(provider.deliveries) == 1 and sum(provider.counts.values()) == baseline + 1, provider.counts
        assert not any(method == 'PUT' for method, _ in source.calls), source.calls
        print('Repeated PR import and all-scope recheck: one failing CI delivery, one provider turn and no writes.')
    finally:
        rpc.close()
