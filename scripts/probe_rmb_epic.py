#!/usr/bin/env python3
"""Disposable Omp coordinator coverage proof against a local model and controlled GitHub.

Reuses the shared Rpc driver, probe_rmb_pr.GitHub PR fixture and live timer
instrument pattern. Rust rmb owns every coverage, capacity, hold and delivery
decision; this script supplies disposable scenarios and verifies observations.
"""
import json
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_rmb_pr
from probe_rpc import Rpc

ROOT = Path(__file__).resolve().parents[1]

RUN_UUID = "fa6a4974-da61-44b9-95e3-7a50f93198ac"
PR_RUN_UUID = "11111111-2222-4333-8444-555555555555"
EPIC, A, B, C, D, E_CHILD = 20, 21, 22, 23, 24, 25
F_CHILD = 26
TITLE = ("daily_driver_set_session_title", {"title": "Epic coverage proof"})


def node(number, state="OPEN", labels=("task",), reason=None):
    return {
        "id": f"node-{number}", "number": number, "state": state,
        "stateReason": reason or ("COMPLETED" if state == "CLOSED" else None),
        "repository": {"nameWithOwner": "team/repo"},
        "parent": {"number": EPIC, "repository": {"nameWithOwner": "team/repo"}},
        "labels": {"nodes": [{"name": label} for label in labels], "pageInfo": {"hasNextPage": False}},
    }


def pr_ref(number, state):
    return {
        "number": number, "state": state, "merged": state == "MERGED",
        "headRefName": f"issue-{number}", "repository": {"nameWithOwner": "team/repo"},
    }


def page_info(more, cursor):
    return {"hasNextPage": more, "endCursor": cursor if more else None}


class EpicGitHub(probe_rmb_pr.GitHub):
    """Shared PR fixture extended with read-only epic graph and batched connections."""

    def do_GET(self):
        route = urlsplit(self.path).path.removeprefix("/repos/team/repo/")
        parts = route.split("/")
        if parts[0] == "issues" and len(parts) == 2 and parts[1].isdigit():
            number = int(parts[1])
            state = self.server.issue_open.get(number, True)
            labels = self.server.issue_labels.get(number, ["epic" if number == EPIC else "task"])
            return self.reply({
                "number": number, "state": "open" if state else "closed",
                "state_reason": None if state else "completed",
                "labels": [{"name": label} for label in labels],
                "body": "Disposable epic fixture issue", "updated_at": "2026-12-26T00:00:00Z",
            })
        if parts[0] == "issues" and len(parts) == 3 and parts[2] == "comments":
            return self.reply([])
        return super().do_GET()

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        op = payload.get("operationName")
        self.server.graphql.append((op, payload.get("variables", {}), self.headers.get("Authorization")))
        if self.path != "/graphql" or not payload.get("query", "").lstrip().startswith("query "):
            return self.reply({}, 405)
        if op == "RmbEpicChildren":
            after = payload.get("variables", {}).get("after")
            index = int(after.split("-")[1]) if after else 0
            all_nodes = self.server.child_nodes
            size = 100
            pages = [all_nodes[i:i + size] for i in range(0, len(all_nodes), size)] or [[]]
            nodes = pages[index] if index < len(pages) else []
            more = index + 1 < len(pages)
            sub = {"nodes": nodes, "pageInfo": page_info(more, f"sub-{index + 1}")}
            return self.reply({"data": {"repository": {"issue": {"subIssues": sub}}}})
        if op == "RmbBatch":
            return self.batch(payload)
        return super().do_POST()

    def batch(self, payload):
        closing = "closedByPullRequestsReferences" in payload["query"]
        variables = payload["variables"]
        data, errors = {}, []
        for pos in range(50):
            node_id = variables.get(f"id{pos}")
            if not node_id:
                continue
            child = int(node_id.split("-")[1])
            after = variables.get(f"after{pos}")
            if closing:
                result, err = self.closing_page(child, after)
            else:
                result, err = self.blocker_page(child, after, pos)
            if result is not None:
                data[f"s{pos}"] = result
            if err is not None:
                errors.append(err)
        body = {"data": data}
        if errors:
            body["errors"] = errors
        return self.reply(body)

    def blocker_page(self, child, after, pos):
        prefix = "bpg-"
        index = int(after[len(prefix):]) if after and after.startswith(prefix) else 0
        pages = self.server.blocker_pages.get(child, [[]])
        if self.server.omit_b_blocker and child == B and index == 1:
            return None, None
        if self.server.deny_b_blocker and child == B:
            return {"id": f"node-{child}"}, {"message": "denied", "path": [f"s{pos}"]}
        nodes = pages[index] if index < len(pages) else []
        return {"id": f"node-{child}", "blockedBy": {
            "nodes": nodes, "pageInfo": page_info(index + 1 < len(pages), f"{prefix}{index + 1}"),
        }}, None

    def closing_page(self, child, after):
        index = int(after.split("-")[1]) if after else 0
        pages = self.server.closing_pages.get(child, [[]])
        if self.server.omit_current_pr and child == C and index == 1:
            return None, None
        nodes = pages[index] if index < len(pages) else []
        return {"id": f"node-{child}", "closedByPullRequestsReferences": {
            "nodes": nodes, "pageInfo": page_info(index + 1 < len(pages), f"cls-{index + 1}"),
        }}, None


FIXTURE_JS = r"""export default pi => {
  const z = pi.zod;
  const fillers = [];
  let lastJob = null;
  const managerFor = ctx => {
    const sessionId = ctx.sessionManager?.getSessionId?.();
    if (typeof sessionId !== "string" || !sessionId) throw new Error("originating session unavailable");
    const session = pi.pi.AgentRegistry.global().list().map(r => r.session).find(s =>
      s && typeof s.inspectAsyncJob === "function" &&
      (s.getSessionId?.() === sessionId || s.sessionManager?.getSessionId?.() === sessionId));
    if (!session?.asyncJobManager) throw new Error("originating native AsyncJobManager unavailable");
    return { session, manager: session.asyncJobManager, sessionId,
      ownerId: session.getAgentId?.() ?? session.agentId ?? ctx.agent?.id };
  };
  const readMember = (manager, name) => {
    const value = manager[name];
    return typeof value === "function" ? value.call(manager) : value;
  };
  const capacityOf = manager => {
    const slots = readMember(manager, "availableSlots");
    const full = readMember(manager, "atCapacity");
    return {
      availableSlotsType: typeof manager.availableSlots,
      atCapacityType: typeof manager.atCapacity,
      slots: Number.isSafeInteger(slots) && slots >= 0 ? slots : null,
      atCapacity: typeof full === "boolean" ? full : null,
    };
  };
  const isFull = capacity => capacity.slots !== null ? capacity.slots === 0 : capacity.atCapacity;
  const requireCapacity = manager => {
    const capacity = capacityOf(manager);
    if (isFull(capacity) === null) throw new Error("native full/free capacity unavailable");
    return capacity;
  };
  pi.registerTool({
    name: "rmb_fixture_job", label: "fixture", description: "disposable native worker job control",
    parameters: z.object({ action: z.string(), label: z.string().optional() }),
    execute: async (_id, args, _sig, _up, ctx) => {
      const { session, manager, ownerId, sessionId } = managerFor(ctx);
      let out;
      if (args.action === "start") {
        const entry = { done: false };
        const label = args.label || "worker-A";
        const jobId = manager.register("task", label, async () => {
          while (!entry.done) await new Promise(r => setTimeout(r, 50));
          return "WORKER_A_RESULT_1531_OK";
        }, { ownerId });
        entry.jobId = jobId;
        if (!session.inspectAsyncJob(jobId)) throw new Error("fixture job not visible to originating session");
        lastJob = entry;
        out = { jobId, label, sessionId, ownerId, ownerVisible: true, capacity: capacityOf(manager) };
      } else if (args.action === "finish") {
        const entry = lastJob;
        entry.done = true;
        const deadline = Date.now() + 3000;
        while (manager.getJob(entry.jobId)?.status === "running" && Date.now() < deadline) {
          await new Promise(r => setTimeout(r, 20));
        }
        const job = manager.getJob(entry.jobId);
        out = { jobId: entry.jobId, status: job?.status, hasResult: Boolean(job?.resultText) };
      } else if (args.action === "fill") {
        let capacity = requireCapacity(manager);
        let started = 0;
        for (; started < 200 && !isFull(capacity); started++) {
          const entry = { done: false };
          entry.jobId = manager.register("task", "slot-filler", async () => {
            while (!entry.done) await new Promise(r => setTimeout(r, 50));
            return "filler done";
          }, { ownerId });
          fillers.push(entry);
          capacity = requireCapacity(manager);
        }
        if (!isFull(capacity)) throw new Error("native capacity did not fill within fixture bound");
        out = { action: "fill", capacity, started };
      } else if (args.action === "release_fill") {
        for (const entry of fillers) entry.done = true;
        const deadline = Date.now() + 3000;
        while (fillers.some(entry => manager.getJob(entry.jobId)?.status === "running") && Date.now() < deadline) {
          await new Promise(r => setTimeout(r, 20));
        }
        if (fillers.some(entry => manager.getJob(entry.jobId)?.status === "running"))
          throw new Error("fixture jobs did not finish within deadline");
        const capacity = requireCapacity(manager);
        if (isFull(capacity)) throw new Error("native capacity did not release within fixture deadline");
        fillers.length = 0;
        out = { action: "release_fill", capacity };
      } else {
        out = { error: "unknown action" };
      }
      return { content: [{ type: "text", text: JSON.stringify(out) }], details: out };
    },
  });
};
"""


def key_for(authority, subject, run_uuid=RUN_UUID, workflow="embark"):
    return f"{workflow}:{authority}/team/repo#{subject}:run:{run_uuid}"


def tool(key, scope, command):
    return ("daily_driver_watch", {
        "action": "rmb", "key": key,
        "request": json.dumps({"responsibility": scope, "command": command}),
    })


def register_cmd(due):
    return {"op": "register", "authority": "observe", "plan": {"next": "examine", "due": due}}


def examine_worker(authority):
    return ("daily_driver_watch", {
        "action": "rmb", "key": key_for(authority, 42, PR_RUN_UUID, "pr"),
        "request": json.dumps({"examine": {"subjects": [{"variant": "worker-status", "jobs": ["__JOB_ID__"]}]}}),
    })


def build_scenarios(authority):
    epic_key = key_for(authority, EPIC)
    child_a_key = key_for(authority, A)
    pr_key = key_for(authority, 42, PR_RUN_UUID, workflow="pr")
    future_due = 99999999999999
    epic_inspect_change = [
        tool(epic_key, "epic", {"op": "inspect"}),
        tool(epic_key, "epic", {"op": "change", "revision": "__E_REV__", "plan": {"next": "examine", "due": "__DUE_SOON__"}}),
    ]
    child_c_key = key_for(authority, C)
    return {
        "E_THREE": [
            TITLE,
            tool(epic_key, "epic", register_cmd(future_due)),
            ("rmb_fixture_job", {"action": "start", "label": "worker-A"}),
            tool(child_a_key, "child", register_cmd(future_due)),
            tool(child_a_key, "child", {"op": "assign", "revision": 1, "job_id": "__JOB_ID__"}),
            tool(child_c_key, "child", register_cmd(future_due)),
            tool(child_c_key, "child", {"op": "hold", "revision": 1, "scope": "child"}),
            tool(child_c_key, "child", {"op": "release", "revision": "__C_REV__", "scope": "child"}),
            tool(epic_key, "epic", {"op": "change", "revision": "__E_REV__", "plan": {"next": "examine", "due": "__DUE_SOON__"}}),
        ],
        "E_LOST": [
            ("rmb_fixture_job", {"action": "finish"}),
            examine_worker(authority),
            *epic_inspect_change,
        ],
        "E_UNBLOCK": epic_inspect_change,
        "E_CAP_ZERO": [("rmb_fixture_job", {"action": "fill"})] + epic_inspect_change,
        "E_CAP_FREE": [("rmb_fixture_job", {"action": "release_fill"})] + epic_inspect_change,
        "E_UNKNOWN": epic_inspect_change,
        "E_NEW_SIBLING": epic_inspect_change,
        "E_SIBLING_SETTLED": epic_inspect_change,
        "E_INSPECT": [
            tool(key_for(authority, B), "child", {"op": "inspect"}),
            tool(key_for(authority, C), "child", {"op": "inspect"}),
        ],
        "E_ABSENT": [
            tool(key_for(authority, D), "child", {"op": "inspect"}),
            tool(key_for(authority, D), "child", {"op": "assign", "revision": "__D_REV__", "job_id": "absent-native-job-1531"}),
        ],
        "E_HOLD_DELIVERY": [
            tool(epic_key, "epic", {"op": "inspect"}),
            tool(epic_key, "epic", {"op": "hold", "revision": "__E_REV__", "scope": "delivery"}),
            *epic_inspect_change,
        ],
        "E_RELEASE_DELIVERY": [
            tool(epic_key, "epic", {"op": "inspect"}),
            tool(epic_key, "epic", {"op": "release", "revision": "__E_REV__", "scope": "delivery"}),
            *epic_inspect_change,
        ],
        "E_PR_REG": [
            tool(pr_key, "ci", {"op": "register", "authority": "observe", "plan": {"next": "wait-ci", "due": future_due}}),
            tool(epic_key, "epic", {"op": "inspect"}),
        ],
    }


def tool_json_outputs(model):
    out = []
    for text in model.tool_outputs:
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            out.append(parsed)
    return out


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(item.get("text", "") for item in content if isinstance(item, dict))
    return str(content)


def fill(value, server):
    if isinstance(value, str):
        out = value.replace("__JOB_ID__", server.job_id or "")
        soon = str(time.time_ns() // 1_000_000 + 2000)
        out = out.replace('"__DUE_SOON__"', soon).replace("__DUE_SOON__", soon)
        for placeholder, subject in (("__E_REV__", EPIC), ("__C_REV__", C), ("__B_REV__", B), ("__A_REV__", A), ("__D_REV__", D)):
            rev = str(server.revs.get(subject, 1))
            out = out.replace(f'"{placeholder}"', rev).replace(placeholder, rev)
        return out
    if isinstance(value, dict):
        return {k: fill(v, server) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, server) for v in value]
    if isinstance(value, tuple):
        return tuple(fill(v, server) for v in value)
    return value


class EpicProvider(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        messages = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
        server = self.server
        for message in messages:
            if message.get("role") != "tool":
                continue
            text = text_of(message.get("content"))
            server.tool_outputs.append(text)
            match = re.search(r'"jobId"\s*:\s*"([^"]+)"', text)
            if match:
                server.job_id = match.group(1)
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict) and isinstance(parsed.get("inspection"), dict):
                view = parsed["inspection"]
                subj = view["run"]["subject"]
                server.revs[subj] = view["record"]["revision"]
                server.views[subj] = view
        last = messages[-1]
        last_text = text_of(last.get("content"))
        phase = next((p for m in reversed(messages) if m.get("role") == "user"
                      for p in server.scenarios if p in str(m.get("content"))), None)
        if last.get("role") in ("user", "custom") and (
            "epic coverage needs coordinator attention" in last_text or "CI failed." in last_text
        ):
            server.deliveries.append(last_text)
            server.delivery_phases.append(phase)
            phase = "DELIVERY"
        index = server.counts.get(phase, 0)
        server.counts[phase] = index + 1
        server.last_req_mono = time.monotonic()
        steps = server.scenarios.get(phase, [])
        if index < len(steps):
            tool_name, arguments = fill(steps[index], server)
            delta = {"role": "assistant", "tool_calls": [{
                "index": 0, "type": "function", "id": f"{phase}-{index}",
                "function": {"name": tool_name, "arguments": json.dumps(arguments)},
            }]}
            finish = "tool_calls"
        else:
            server.phase_stops[phase] = server.phase_stops.get(phase, 0) + 1
            server.stop_time[phase] = time.time()
            delta, finish = {"role": "assistant", "content": "Coordinator proof step complete."}, "stop"
        chunks = [
            {"id": "proof", "object": "chat.completion.chunk", "model": "proof", "choices": [choice]}
            for choice in ({"index": 0, "delta": delta}, {"index": 0, "delta": {}, "finish_reason": finish})
        ]
        payload = ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def write_instrument(base, extension, trace, done):
    script = base / "watch-native.mjs"
    script.write_text(f'''import dailyDriver from {json.dumps(str(extension))};
import {{ appendFileSync, writeFileSync }} from 'node:fs';
export default pi => {{
    const timers = new Set();
    function track(event, extra) {{
        appendFileSync({json.dumps(str(trace))}, JSON.stringify({{ event, extra, timers: timers.size }})+'\\n');
    }}
    const observe = ctx => ctx && new Proxy(ctx, {{
        get(target, name) {{
            if (name === 'setTimeout') return (fn, ms) => {{
                const id = target.setTimeout((...args) => {{
                    timers.delete(id); track('expiry'); return fn(...args);
                }}, ms);
                timers.add(id); track('timer', ms); return id;
            }};
            if (name === 'clearTimer') return id => {{
                timers.delete(id); track('cancel'); return target.clearTimer(id);
            }};
            if (name === 'ui') return new Proxy(target.ui, {{
                get(ui, k) {{
                    if (k === 'notify') return (...args) => {{ track('notice', args[0]); return ui.notify(...args); }};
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
    pi.on('agent_end', event => {{
        if (event.messages.some(m => m.customType === 'daily-driver:rmb')) {{
            writeFileSync({json.dumps(str(done))}, (event.messages.at(-1).stopReason ?? 'unknown') + '\\n');
        }}
    }});
}};
''')
    return script


class FixtureServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.errors = []

    def handle_error(self, request, client_address):
        import traceback
        self.errors.append(traceback.format_exc())


def main():
    binary = Path(os.environ.get("DAILY_DRIVER_RMB", str(ROOT / "rmb/target/debug/rmb"))).resolve()
    assert binary.is_file(), f"build rmb first: {binary} missing"
    with FixtureServer(("127.0.0.1", 0), EpicProvider) as model, \
         FixtureServer(("127.0.0.1", 0), EpicGitHub) as source:
        model.tool_outputs, model.counts, model.deliveries, model.delivery_phases = [], {}, [], []
        model.phase_stops, model.last_req_mono, model.stop_time = {}, time.monotonic(), {}
        model.scenarios, model.revs, model.views = {}, {}, {}
        model.job_id = None
        source.calls, source.checks, source.graphql = [], {42: None, 43: None}, []
        source.issue_open, source.issue_labels = {EPIC: True, A: True, B: True, C: True}, {}
        source.child_nodes = [node(A), node(B), node(C)]
        source.blocker_pages = {B: [[{"number": A, "state": "OPEN"}]]}
        source.closing_pages = {C: [[pr_ref(1537, "MERGED"), pr_ref(1536, "CLOSED")], [pr_ref(1555, "OPEN")]]}
        source.omit_b_blocker, source.deny_b_blocker, source.omit_current_pr = False, False, False
        for server in (model, source):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        base = Path(tempfile.mkdtemp(prefix="rmb-epic-proof-"))
        try:
            run(base, binary, model, source)
        except BaseException:
            print("PROBE FAILED base:", base, "model errors:", model.errors[-2:], "source errors:", source.errors[-2:])
            raise
        else:
            shutil.rmtree(base, ignore_errors=True)
        finally:
            model.shutdown()
            source.shutdown()


def run(base, binary, model, source):
    home = base / "home"
    profile = home / ".omp/agent"
    (profile / "agents").mkdir(parents=True)
    (base / "sandbox").mkdir(parents=True)
    extension = ROOT / "extensions/daily-driver.js"
    (profile / "config.yml").write_text(f"model: cold-proof/proof\nextensions:\n  - {json.dumps(str(extension))}\n")
    (profile / "agents/proof.md").write_text("---\nname: proof\ndescription: Isolated proof\nmodel: cold-proof/proof\n---\nUse the local extension only.\n")
    (profile / "models.yml").write_text(f"""providers:
  cold-proof:
    baseUrl: http://127.0.0.1:{model.server_port}/v1
    api: openai-completions
    apiKey: isolated-fixture
    models:
      - id: proof
        name: Proof
        contextWindow: 131072
        maxTokens: 1024
""")
    dest_binary = home / ".cargo/bin/rmb"
    dest_binary.parent.mkdir(parents=True)
    shutil.copy2(binary, dest_binary)
    state_dir = home / "state"
    state_dir.mkdir(parents=True, exist_ok=True)

    authority = f"127.0.0.1:{source.server_port}"
    epic_key = key_for(authority, EPIC)
    model.scenarios = build_scenarios(authority)

    log = base / "requests"
    wrapper = base / "capture"
    wrapper.write_text(f'''#!/usr/bin/python3
import json, os, sys
raw = sys.stdin.buffer.read()
with open({str(log)!r}, 'a') as out:
    print(json.dumps([os.getpid(), json.loads(raw)]), file=out)
fd = os.memfd_create('request')
os.write(fd, raw)
os.lseek(fd, 0, 0)
os.dup2(fd, 0)
os.execl({str(dest_binary)!r}, 'rmb')
''')
    wrapper.chmod(0o700)
    env = {
        "PATH": os.environ["PATH"], "HOME": str(home), "XDG_STATE_HOME": str(state_dir),
        "DAILY_DRIVER_RMB": str(wrapper),
        "RMB_GITHUB_ENDPOINT": f"http://127.0.0.1:{source.server_port}/",
        "RMB_GITHUB_TOKEN": "local-only-epic", "RMB_GITHUB_SCOPE": "epic-scope",
    }
    done = base / "terminal.fifo"
    os.mkfifo(done)
    reader = os.open(done, os.O_RDWR | os.O_NONBLOCK)
    trace = base / "native.jsonl"
    trace.write_text("")
    instrument = write_instrument(base, extension, trace, done)
    fixture_ext = base / "native-job-fixture.mjs"
    fixture_ext.write_text(FIXTURE_JS)

    def start(*args):
        return Rpc(base, env, extensions=[fixture_ext, instrument], extra_args=args,
                   tools="read,task,wait,bash,rmb_fixture_job,daily_driver_watch")

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def events():
        return [json.loads(line) for line in trace.read_text().splitlines() if line.strip()]

    def session_file(rpc):
        rpc.send({"type": "get_state", "id": "state"})
        return rpc.until(lambda f: f.get("id") == "state" and f.get("type") == "response")["data"]["sessionFile"]

    def records():
        database, = (state_dir / "daily-driver/rmb").glob("main-*.sqlite")
        db = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        try:
            out = {}
            for run, scope, record in db.execute("SELECT run, responsibility, record FROM obligations"):
                out[(json.loads(run)["subject"], json.loads(scope))] = json.loads(record)
            return out
        finally:
            db.close()

    def drain_fifo():
        data = b""
        while select.select([reader], [], [], 0.05)[0]:
            try:
                chunk = os.read(reader, 4096)
            except BlockingIOError:
                break
            if not chunk:
                break
            data += chunk
        return data

    def children_of(rpc):
        path = Path(f"/proc/{rpc.process.pid}/task/{rpc.process.pid}/children")
        if not path.exists():
            return []
        return path.read_text().split()

    def batch_reads():
        return sum(1 for op, _, _ in source.graphql if op == "RmbBatch")

    def run_tool_phase(rpc, phase, timeout=20):
        model.phase_stops[phase] = 0
        rpc.send({"type": "prompt", "message": phase})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            quiet = time.monotonic() - model.last_req_mono
            log_age = time.time() - (os.stat(log).st_mtime if log.exists() else 0.0)
            if model.phase_stops.get(phase, 0) >= 1 and quiet > 0.6 and log_age > 0.6 and not children_of(rpc):
                break
            time.sleep(0.1)
        else:
            raise AssertionError((phase, "tool timeout", model.counts, model.phase_stops))

    def run_timer_pass(rpc, phase, want_deliveries, timeout=30):
        d_before = len(model.deliveries)
        stops_before = model.phase_stops.get("DELIVERY", 0)
        batches_before = batch_reads()
        model.phase_stops[phase] = 0
        rpc.send({"type": "prompt", "message": phase})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            script_done = model.phase_stops.get(phase, 0) >= 1
            deliveries_in = len(model.deliveries) - d_before
            delivery_turns_done = model.phase_stops.get("DELIVERY", 0) - stops_before
            model_quiet = time.monotonic() - model.last_req_mono
            log_age = time.time() - (os.stat(log).st_mtime if log.exists() else 0.0)
            fresh_read = batch_reads() > batches_before
            if (script_done and fresh_read and deliveries_in >= want_deliveries
                    and delivery_turns_done >= deliveries_in and model_quiet > 0.8 and log_age > 0.8
                    and not children_of(rpc)):
                break
            time.sleep(0.1)
        else:
            raise AssertionError((phase, "timer timeout", model.counts, len(model.deliveries) - d_before, model.phase_stops))
        drain_fifo()
        got_texts = model.deliveries[d_before:]
        assert len(got_texts) == want_deliveries, (phase, len(got_texts), want_deliveries, got_texts, model.counts)
        return got_texts

    version = subprocess.run(
        [shutil.which("omp"), "--version"], cwd=base / "sandbox", env=env,
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    assert version, "Omp version was not reported"
    summary = {"authority": authority, "omp_version": version}
    try:
        rpc = start()
        try:
            texts = run_timer_pass(rpc, "E_THREE", 1)
            assert f"#{C}" in texts[0] and f"#{A}" not in texts[0] and f"#{B}" not in texts[0], texts[0]
            original = session_file(rpc)
            with open(original) as session_stream:
                header = next(entry for line in session_stream
                              if (entry := json.loads(line)).get("type") == "session")
            fixture_start = next(d for d in tool_json_outputs(model)
                                 if d.get("label") == "worker-A" and d.get("ownerVisible") is True)
            assert fixture_start["sessionId"] == header["id"], (fixture_start, header["id"])
            r3 = records()
            assert r3[(A, "child")]["blockers"] == [] and r3[(B, "child")]["blockers"] == [A], r3
            assert r3[(C, "child")]["blockers"] == [], r3
            epic_gap = r3[(EPIC, "epic")]["plan"]["due"] - r3[(EPIC, "epic")]["last_success"]
            assert abs(epic_gap - 600_000) < 2_000, epic_gap
            summary["healthy_epic_interval_ms"] = epic_gap
            # Two-pass native worker_job_ids requested A's bound real native job id.
            passes = [r for _, r in calls() if "triggers" in r]
            native_jobs_seen = [j for r in passes if "native" in r for j in r["native"]["jobs"]["manager_jobs"]]
            assert fixture_start["jobId"] == model.job_id
            assert any(j["id"] == fixture_start["jobId"] and j.get("found") is True
                       and j.get("status") == "running" for j in native_jobs_seen), native_jobs_seen
            summary["same_session_bound_job"] = {
                "session_id": header["id"], "job_id": fixture_start["jobId"],
                "owner_visible": True, "collected_running": True,
            }
            summary["first_delivery"] = texts[0]
            summary["native_job_id"] = model.job_id
            print("Three-child live Omp: A running covered, B blocked by A, C intoned once with no A/B wake")

            lost = run_timer_pass(rpc, "E_LOST", 1)
            assert all(f"#{B}" not in t for t in lost) and any(f"#{A}" in t for t in lost), lost
            worker_ev = [d for d in tool_json_outputs(model) if "evidence" in d]
            w0 = worker_ev[-1]["evidence"][0]["facts"]["workers"][0]
            assert w0["state"] == "terminated" and "WORKER_A_RESULT_1531_OK" in (w0["result"] or ""), w0
            assert records()[(B, "child")]["blockers"] == [A]
            summary["lost_worker_result"] = {"state": w0["state"], "has_result": True, "deliveries": lost}
            print("Lost result: native job terminated with resultText, B still waits on open blocker A")

            source.blocker_pages[B] = [[{"number": A, "state": "CLOSED"}]]
            unblocked = run_timer_pass(rpc, "E_UNBLOCK", 1)
            assert any(f"#{B}" in t for t in unblocked), unblocked
            assert records()[(B, "child")]["blockers"] == []
            print("Verified blocker closure: B blockers now [] and coordinator intoned about B")

            source.child_nodes.append(node(D))
            source.issue_open[D] = True
            calls_before_fill = len(calls())
            run_timer_pass(rpc, "E_CAP_ZERO", 0)
            filler = [d for d in tool_json_outputs(model) if d.get("action") == "fill"][-1]
            full = filler["capacity"]
            full_bundles = [r["native"]["jobs"] for _, r in calls()[calls_before_fill:]
                            if r.get("triggers") and "native" in r]
            calls_before_release = len(calls())
            freed = run_timer_pass(rpc, "E_CAP_FREE", 1)
            release = [d for d in tool_json_outputs(model) if d.get("action") == "release_fill"][-1]
            free = release["capacity"]
            free_bundles = [r["native"]["jobs"] for _, r in calls()[calls_before_release:]
                            if r.get("triggers") and "native" in r]
            assert any(f"#{D}" in t for t in freed), freed
            if full["slots"] is not None:
                assert full["slots"] == 0 and free["slots"] is not None and free["slots"] > 0, (full, free)
                assert any(b.get("available_slots") == full["slots"] for b in full_bundles), full_bundles
                assert any(b.get("available_slots") == free["slots"] for b in free_bundles), free_bundles
                capacity_kind = "numeric"
            else:
                assert free["slots"] is None and full["atCapacity"] is True and free["atCapacity"] is False, (full, free)
                assert any(b.get("available_slots") is None and b.get("at_capacity") is True
                           for b in full_bundles), full_bundles
                assert any(b.get("available_slots") is None and b.get("at_capacity") is False
                           for b in free_bundles), free_bundles
                capacity_kind = "boolean-only; numeric capacity unavailable"
            summary["capacity"] = {
                "surface": capacity_kind, "full": full, "free": free,
                "fixture_jobs_started": filler["started"], "freed_delivery": freed[-1],
            }
            print("Native full capacity suppressed wake; free capacity intoned about D once:", capacity_kind)

            source.blocker_pages[B] = [[{"number": A, "state": "CLOSED"}], []]
            source.omit_b_blocker = True
            b_success_prev = records()[(B, "child")]["last_success"]
            unknown_texts = run_timer_pass(rpc, "E_UNKNOWN", 0)
            assert not unknown_texts, unknown_texts
            r_unknown = records()
            assert r_unknown[(B, "child")]["blockers"] is None and r_unknown[(B, "child")]["failure"] is not None
            assert r_unknown[(B, "child")]["last_success"] == b_success_prev
            calls_before = len(source.calls)
            run_tool_phase(rpc, "E_INSPECT")
            assert len(source.calls) == calls_before
            assert model.views[B]["record"] == records()[(B, "child")]
            assert model.views[C]["record"] == records()[(C, "child")]
            assert records()[(B, "child")]["blockers"] is None and records()[(C, "child")]["blockers"] == []
            print("Unknown vs empty blockers inspection: 0 GitHub calls, last_success unchanged, no repeat cohort wake")

            source.child_nodes.append(node(F_CHILD))
            source.issue_open[F_CHILD] = True
            sibling_texts = run_timer_pass(rpc, "E_NEW_SIBLING", 1)
            older = (A, B, C, D, E_CHILD)
            assert any(f"#{F_CHILD}" in t and all(f"#{n}" not in t for n in older) for t in sibling_texts), sibling_texts
            run_timer_pass(rpc, "E_SIBLING_SETTLED", 0)
            print("Sibling isolation: genuinely new F intones once alone beside unknown B and tracked siblings, then settled")

            run_tool_phase(rpc, "E_ABSENT")
            rows_now = [json.loads(l)[1] for l in log.read_text().splitlines()]
            jobs_in_last_p2 = [j for r in rows_now[-8:] if r.get("triggers") and "native" in r
                               for j in r["native"]["jobs"]["manager_jobs"]]
            assert any(j["id"] == "absent-native-job-1531" and j["found"] is False for j in jobs_in_last_p2), jobs_in_last_p2
            original = session_file(rpc)
            task_calls = 0
            for entry in (json.loads(line) for line in open(original) if line.strip()):
                msg = entry.get("message") or {}
                for part in msg.get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "toolCall" and part.get("name") == "task":
                        task_calls += 1
            assert task_calls == 0, f"no automatic worker dispatch/replacement permitted, saw {task_calls}"
            summary["absent_worker"] = {"forwarded_found_false": True, "task_dispatches": task_calls}
            print("Absent native job: adapter forwarded found=false without termination; 0 task dispatches")

            # Hold Delivery scope suppresses a new uncovered matter E; release after fresh recheck delivers.
            source.child_nodes.append(node(E_CHILD))
            source.issue_open[E_CHILD] = True
            run_timer_pass(rpc, "E_HOLD_DELIVERY", 0)
            released = run_timer_pass(rpc, "E_RELEASE_DELIVERY", 1)
            assert any(f"#{E_CHILD}" in t for t in released), released
            print("Delivery hold suppressed new child E wake; release rechecked and delivered once")

            run_tool_phase(rpc, "E_PR_REG")
            original = session_file(rpc)
        finally:
            rpc.close()

        database, = (state_dir / "daily-driver/rmb").glob("main-*.sqlite")
        db = sqlite3.connect(database)
        try:
            now = time.time_ns() // 1_000_000
            with db:
                db.execute("UPDATE obligations SET record=json_set(record,'$.plan.due',?)", (now - 1_800_000,))
            source.checks[42] = "failure"
            before_absent = (len(calls()), len(source.calls), sum(model.counts.values()), len(model.deliveries))
            time.sleep(1.5)
            assert before_absent == (len(calls()), len(source.calls), sum(model.counts.values()), len(model.deliveries))
            assert not any(Path(f"/proc/{pid}/exe").resolve() == dest_binary for pid, _ in calls())
        finally:
            db.close()

        trace_start = len(events())
        graphql_before = len(source.graphql)
        calls_before = len(calls())
        d_before = len(model.deliveries)
        ci_before = sum(1 for _, path in source.calls if "/check-runs" in path)
        rpc = start("--session", original)
        try:
            session_file(rpc)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if len(model.deliveries) > d_before and select.select([reader], [], [], 0.5)[0]:
                    drain_fifo()
                    break
            session_file(rpc)
        finally:
            rpc.close()
        drain_fifo()
        all_events = events()
        assert max(e["timers"] for e in all_events) <= 1, all_events
        resume_calls = calls()[calls_before:]
        # Exactly one pass-2 (native-bearing) Considerance and one resume trigger per session resume.
        assert sum(1 for _, r in resume_calls if "triggers" in r and "native" in r) == 1, len(resume_calls)
        sub_delta = sum(1 for op, _, _ in source.graphql[graphql_before:] if op == "RmbEpicChildren")
        assert sub_delta == 1, f"resume should read epic membership once, got {sub_delta}"
        ci_reads = sum(1 for _, path in source.calls if "/check-runs" in path) - ci_before
        assert ci_reads == 1, ci_reads
        admissions = sum(1 for e in all_events[trace_start:] if e["event"] == "admission")
        assert admissions == 1, f"one native admission on resume, got {admissions}"
        assert any("CI failed" in t for t in model.deliveries[d_before:]), model.deliveries[d_before:]
        summary["resume"] = {
            "native_timer_max": max(e["timers"] for e in all_events), "sub_issues_reads": sub_delta,
            "pr_check_runs_reads": ci_reads, "native_admissions": admissions,
            "resume_deliveries": model.deliveries[d_before:], "all_deliveries": model.deliveries,
        }
        summary["epic_600s_due_observed"] = records()[(EPIC, "epic")]["plan"]["due"]
        assert all(method == "GET" or (method, path) == ("POST", "/graphql") for method, path in source.calls)
        print("Combined epic+PR timer: one live timer (max=1), one resume pass, 1 graph read, 1 PR CI read, 1 admission")
        print("EPIC_PROOF_SUMMARY " + json.dumps(summary, sort_keys=True))
    finally:
        os.close(reader)


if __name__ == "__main__":
    main()
