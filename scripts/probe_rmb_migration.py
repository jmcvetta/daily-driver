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
        finally:
            source.shutdown()
