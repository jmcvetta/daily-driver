#!/usr/bin/env node
/** Exercise opt-in runtime PR registration and owner controls without GitHub. */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, chmodSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, delimiter } from "node:path";
import { installPrSupervisorTools } from "../extensions/pr-supervisor-tools.mjs";
import dailyDriverExtension from "../extensions/daily-driver.js";
import { installPrConflictTool } from "../extensions/pr-conflict-tools.mjs";

const root = mkdtempSync(join(tmpdir(), "pr-supervisor-tools-"));
const priorPath = process.env.PATH;
const priorPythonLog = process.env.PR_SUPERVISOR_TEST_PYTHON_LOG;
const priorDatabase = process.env.DAILY_DRIVER_PR_SUPERVISOR;
const priorRmb = process.env.DAILY_DRIVER_RMB;
try {
	const primary = join(root, "repository");
	const worktree = join(root, "task");
	const bin = join(root, "bin");
	mkdirSync(primary);
	mkdirSync(bin);
	execFileSync("git", ["init", "--initial-branch=master", primary], {stdio:"pipe"});
	execFileSync("git", ["-C", primary, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "--allow-empty", "-m", "Fixture base"], {stdio:"pipe"});
	const python = execFileSync("python3", ["-c", "import sys; print(sys.executable)"], {encoding:"utf8"}).trim();
	const pythonLog = join(root, "python-calls.jsonl");
	const pythonShim = join(bin, "python3");
	writeFileSync(pythonShim, `#!${python}
import json, os, sys
with open(os.environ["PR_SUPERVISOR_TEST_PYTHON_LOG"], "a") as log:
 log.write(json.dumps(sys.argv[1:]) + "\\n")
os.execv(${JSON.stringify(python)}, [${JSON.stringify(python)}, *sys.argv[1:]])
`);
	chmodSync(pythonShim, 0o755);
	execFileSync("git", ["-C", primary, "worktree", "add", "-b", "task", worktree], {stdio:"pipe"});
	const fake = join(bin, "gh");
	writeFileSync(fake, `#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[:4] == ["api","--hostname","isolated.example","graphql"]:
 print(json.dumps([{"data":{"repository":{"pullRequest":{"reviewThreads":{"nodes":[],"pageInfo":{"hasNextPage":False,"endCursor":None}}}}}}]))
else:
 assert args[:5] == ["api","--hostname","isolated.example","--method","GET"], args
 endpoint = "user" if args[5] == "user" else args[-1]
 if endpoint == "user":
  print("fixture-author")
 elif endpoint == "/repos/fixture/project/pulls/7":
  print(json.dumps({"head":{"ref":"task","sha":"a"*40},"base":{"ref":"release","sha":"b"*40},
   "state":"open","merged":False,"mergeable":True,"mergeable_state":"clean"}))
 elif endpoint == "/repos/fixture/project/branches/release":
  print(json.dumps({"commit":{"sha":"b"*40}}))
 elif "/compare/" in endpoint:
  print(json.dumps({"merge_base_commit":{"sha":"b"*40},"behind_by":0}))
 elif "/check-runs?" in endpoint:
  print(json.dumps([{"total_count":1,"check_runs":[{"id":1,"status":"completed","conclusion":"success"}]}]))
 elif "/actions/runs?" in endpoint:
  print(json.dumps([{"total_count":0,"workflow_runs":[]}]))
 else:
  assert any(part in endpoint for part in ("/statuses?","/comments?","/reviews?")), endpoint
  print("[[]]")
`);
	chmodSync(fake, 0o755);
	// The fixture owner runs no Omp services in its task worktree.
	writeFileSync(join(bin, "omp"), `#!/usr/bin/env python3
import os, sys
assert sys.argv[1:4] == ["ps","list","--json"], sys.argv
# Optionally fail exactly the second listing, after the handoff fence.
marker = os.environ.get("DD_OMP_FAIL_SECOND")
if marker:
 with open(marker, "a") as calls:
  calls.write("list\\n")
 with open(marker) as calls:
  if len(calls.read().split()) == 2:
   sys.exit(1)
import json
listed = []
if os.environ.get("DD_OMP_SERVICE"):
 listed.append({"key": "keep-current-7", "owner": "fixture-owner", "cwd": os.environ["DD_OMP_SERVICE"]})
print(json.dumps({"daemon": {}, "reports": [{"scope": {"kind": "project"}, "units": listed}]}))
`);
	chmodSync(join(bin, "omp"), 0o755);
	process.env.PATH = bin + delimiter + priorPath;
	process.env.PR_SUPERVISOR_TEST_PYTHON_LOG = pythonLog;
	process.env.DAILY_DRIVER_PR_SUPERVISOR = join(root, "private", "supervisor.sqlite");
	const node = {optional() { return this; },int() { return this; },min() { return this; },
		max() { return this; },describe() { return this; }};
	const tools = new Map();
	const pi = {zod:{object:value=>({...value,optional() {return this;}}),string:()=>node,number:()=>node,array:()=>node,enum:()=>node,boolean:()=>node},
		registerTool:tool=>tools.set(tool.name,tool)};
	let timersTaken = 0;
	let ownerWatches = [];
	const service = installPrSupervisorTools(pi, {currentIssue: () => 7, authorizesIssue: (_ctx, issue) => issue === 7,
		inspectWatches: () => ({active:ownerWatches,suspended:[]}),takeTimers() { timersTaken++; return []; },restoreTimers() { return []; },
		takeWatches:()=>[],stopWatches() {},restoreWatches:()=>[]});
	await service.initialize();
	const ctx = {cwd:primary,hasPendingMessages:()=>false,
		sessionManager:{getSessionId:()=>"fixture-owner",getSessionFile:()=>join(root,"owner.jsonl")}};
	const url = "https://isolated.example/fixture/project/pull/7";
	const unboundCalls = readFileSync(pythonLog, "utf8");
	assert.deepEqual(await service.legacyWake("isolated.example/fixture/7", "check", "token", 1),
		{authorized:false,reason:"Legacy admission reader is not bound"});
	assert.equal(readFileSync(pythonLog, "utf8"), unboundCalls, "an unbound check fails closed without Python");
	for (const retired of ["daily_driver_pr_supervisor_register","daily_driver_pr_supervisor_control","daily_driver_pr_supervisor_acknowledge"]) {
		assert.equal(tools.get(retired), undefined, `${retired} is retired by the one supervision operation`);
	}
	const supervise = tools.get("daily_driver_pr_supervise");
	// A stop racing the final admission cannot be cleared by the caller's prior binding.
	const conflictTools = new Map();
	const conflictOwner = {session:"fixture-owner",worktree,branch:"task",issue:7};
	let admitPush, permitCheck;
	const atFence = new Promise(resolve => { permitCheck = resolve; });
	const prConflict = installPrConflictTool({...pi,on() {},registerTool(t) {conflictTools.set(t.name,t);}}, {
		ownerFor: async () => conflictOwner,
		async run(request, admission) {
			assert.equal(request.owner.session, "fixture-owner");
			assert.ok(request.message.includes("Omp-Session: fixture-owner"));
			assert.equal(request.resolutions, undefined);
			permitCheck();
			await new Promise(resolve => { admitPush = resolve; });
			return (await admission(conflictOwner)) ? {result:{status:"published",head:"a".repeat(40)}} : {refused:"fenced"};
		},
	});
	const conflict = conflictTools.get("daily_driver_pr_conflict");
	const conflictUrl = "https://github.com/fixture/project/pull/7";
	await assert.rejects(conflict.execute("deny", {url:conflictUrl,operation:"complete",previewId:"1".repeat(32),branch:"other"}, undefined,undefined,ctx),/Unexpected publisher parameter/);
	const completion = assert.rejects(conflict.execute("complete", {url:conflictUrl,operation:"complete",previewId:"1".repeat(32)}, undefined,undefined,ctx),/fenced/);
	await atFence;
	const drained = prConflict.drainIssue(7);
	admitPush();
	await Promise.all([drained,completion]);
	const call = (params, context = ctx) => supervise.execute("supervise", {url, ...params}, undefined, undefined, context);
	const backendStatus = key => JSON.parse(execFileSync("python3", [new URL("./pr-active-supervisor.py", import.meta.url).pathname,
		"--database", process.env.DAILY_DRIVER_PR_SUPERVISOR, "status", key], {encoding:"utf8"}));
	const authorize = direction => execFileSync("python3", [new URL("./pr-active-supervisor.py", import.meta.url).pathname,
		"--database", process.env.DAILY_DRIVER_PR_SUPERVISOR, "authorize-handoff", "isolated.example/fixture/project/7",
		"--direction", direction, "--reason", `fixture ${direction} handoff`], {encoding:"utf8"});
	await assert.rejects(call({url:"https://isolated.example/fixture/project/issues/7"}), /exact GitHub PR URL/);
	await assert.rejects(call({operation:"hold"}), /nonempty reason/);
	await assert.rejects(call({operation:"inspect",continuation:{nextAction:"x",evidenceRefs:[{observationId:1}]}}), /only to reconcile/);
	await assert.rejects(call({operation:"hold",reason:"r",worktree}), /only to reconcile/);
	const result = await call({});
	assert.equal(result.details.identity, "isolated.example/fixture/project/7");
	assert.equal(result.details.outcome, "observed");
	assert.equal(result.details.fresh.head, "a".repeat(40));
	assert.equal(result.details.fresh.baseTip, "b".repeat(40));
	assert.equal(result.details.coverage.kind, "gap", "no verified legacy actor is not reported as supervision");
	assert.equal(result.details.obligation, null);
	assert.equal(backendStatus(result.details.identity).authority.state, "shadow");
	ownerWatches = [{sessionId:"fixture-owner",state:{worktree,branch:"task",ownerIssue:7,holds:[]}}];
	const registeredConflict = await service.conflictOwner(result.details.identity, ctx);
	assert.equal(registeredConflict.issue, 7, "a managed registry owner carries the undertaking cancellation scope");
	assert.equal(registeredConflict.route, "shadow");
	ownerWatches[0].state.ownerIssue = 8;
	assert.equal(await service.conflictOwner(result.details.identity, ctx), undefined, "conflicting issue bindings fail closed");
	ownerWatches = [];
	await service.afterWrite(["pr","create"], url + "\n", ctx);
	await service.afterWrite(["pr","edit","7"], url + "\n", ctx);
	const other = {...ctx,sessionManager:{...ctx.sessionManager,getSessionId:()=>"another-owner"}};
	const observed = await call({}, other);
	assert.match(observed.details.diagnostics.at(-1), /observation only/);
	assert.equal(JSON.parse(backendStatus(result.details.identity).context).session, "fixture-owner",
		"a repeated ensure by another session keeps the recorded owner");
	await assert.rejects(call({worktree:primary}), /cannot replace an existing task binding/);
	const status = await call({operation:"inspect"});
	assert.equal(status.details.outcome, "unknown");
	assert.equal(status.details.fresh, undefined, "inspect makes no GitHub read and claims no fresh evidence");
	assert.equal(status.details.historical, undefined, "an uncommitted direct read is not stored as history");
	assert.equal(status.details.authority, undefined);
	authorize("active");
	const noRuntime = await call({});
	assert.match(noRuntime.details.handoffResult.refused, /full owner runtime/);
	assert.equal(timersTaken, 0, "an unverifiable handoff must not cancel existing owner continuation");
	assert.equal(backendStatus(result.details.identity).authority.state, "shadow");
	await assert.rejects(call({operation:"hold",reason:"wrong owner"}, other), /recorded owner/);
	const held = await call({operation:"hold",reason:"explicit hold"});
	assert.equal(held.details.control.operation, "hold");
	assert.equal(held.details.control.drain, "complete");
	assert.equal(typeof held.details.control.fence, "number");
	assert.equal(held.details.control.diagnostic, undefined);
	assert.equal(await service.allowsLegacy(result.details.identity), false);
	await call({operation:"release",reason:"explicit release"});
	assert.equal(await service.allowsLegacy(result.details.identity), true);
	const identity = result.details.identity;
	const admitted = await service.legacyWake(identity, "admit", undefined, undefined,
		{message:"Fixture legacy wake",delaySeconds:30});
	assert.equal(admitted.authorized, true, "legacy admission remains a durable backend transition");
	const readerCalls = [];
	const deadline = Date.now() + 30_000;
	let running = false;
	let finished = false;
	service.bindLegacyAdmissionReader((candidateIdentity, token, epoch) => {
		readerCalls.push([candidateIdentity,token,epoch]);
		const identityMatches = candidateIdentity === identity && token === admitted.token && epoch === admitted.epoch;
		return {authorized:identityMatches && !finished && (running || Date.now() < deadline)};
	});
	const backendCallsBeforeCheck = readFileSync(pythonLog, "utf8");
	const checked = await service.legacyWake(identity, "check", admitted.token, admitted.epoch);
	assert.deepEqual(checked, {authorized:true}, "the bound admission reader supplies the guarded response");
	assert.deepEqual(readerCalls, [[identity,admitted.token,admitted.epoch]]);
	assert.equal(readFileSync(pythonLog, "utf8"), backendCallsBeforeCheck,
		"the read-only legacy boundary does not start Python");
	assert.equal((await service.legacyWake(identity, "check", "stale-token", admitted.epoch)).authorized, false,
		"a stale token is rejected by the bound reader");
	assert.equal(readFileSync(pythonLog, "utf8"), backendCallsBeforeCheck,
		"stale read-only checks also avoid Python");
	service.bindLegacyAdmissionReader(() => { throw new Error("fixture query failure"); });
	assert.deepEqual(await service.legacyWake(identity, "check", admitted.token, admitted.epoch),
		{authorized:false,reason:"Legacy admission reader failed; authorization denied"},
		"a failed admission read fails closed");
	assert.equal(readFileSync(pythonLog, "utf8"), backendCallsBeforeCheck,
		"a failed read also does not fall back to Python");
	service.bindLegacyAdmissionReader((candidateIdentity, token, epoch) => {
		readerCalls.push([candidateIdentity,token,epoch]);
		const identityMatches = candidateIdentity === identity && token === admitted.token && epoch === admitted.epoch;
		return {authorized:identityMatches && !finished && (running || Date.now() < deadline)};
	});
	const backendCallsBeforeStart = readFileSync(pythonLog, "utf8");
	const started = await service.legacyWake(identity, "start", admitted.token, admitted.epoch);
	assert.equal(started.authorized, true, "legacy start remains a durable backend transition");
	assert.notEqual(readFileSync(pythonLog, "utf8"), backendCallsBeforeStart,
		"legacy start still invokes the mutating backend");
	running = true;
	assert.deepEqual(await service.legacyWake(identity, "check", admitted.token, admitted.epoch), {authorized:true});
	const backendCallsBeforeFinish = readFileSync(pythonLog, "utf8");
	await service.legacyWake(identity, "finish", admitted.token, admitted.epoch);
	assert.notEqual(readFileSync(pythonLog, "utf8"), backendCallsBeforeFinish,
		"legacy finish still invokes the mutating backend");
	finished = true;
	assert.deepEqual(await service.legacyWake(identity, "check", admitted.token, admitted.epoch), {authorized:false},
		"the read-only response can deny finished work without another backend call");
	// Drive the real runtime reminder adapter through transfer, rollback and
	// retransfer. No custom callback stands in for cancellation/restoration.
	const supervisorScript = new URL("./pr-active-supervisor.py", import.meta.url).pathname;
	const host = spawn("python3", [supervisorScript,"--database",process.env.DAILY_DRIVER_PR_SUPERVISOR,"run"], {stdio:["ignore","pipe","pipe"]});
	try {
		await new Promise((resolveReady,reject) => {
			const deadline = setTimeout(()=>reject(new Error("fixture controller did not acquire its lease")),5000);
			host.stdout.once("data",()=>{clearTimeout(deadline);resolveReady();});
			host.once("error",reject);
			host.once("exit",code=>{clearTimeout(deadline);reject(new Error(`fixture controller exited ${code}`));});
		});
		const events = new Map(), runtimeTools = new Map(), timers = new Map(), sent = [];
		const entries = [1,2,3].map(id => ({type:"message",id:String(id),timestamp:`2026-01-01T00:00:0${id}Z`,data:{}}));
		// Keep the legacy handoff test independent of the user's installed rmb and store.
		const rmb = join(bin, "rmb");
		const covered = join(root, "covered");
		writeFileSync(rmb, `#!${process.execPath}
import { existsSync } from "node:fs";
import assert from "node:assert/strict";
let input = "";
for await (const chunk of process.stdin) input += chunk;
const request = JSON.parse(input);
assert.equal(request.agent.role, "main");
assert.equal(request.version, 1);
if (request.triggers) process.stdout.write(JSON.stringify({version:1,deadline:null}));
else {
 assert.equal(request.legacy_pr, "isolated.example/fixture/project/7");
 process.stdout.write(JSON.stringify({version:1,allow:!existsSync(${JSON.stringify(covered)})}));
}
`, {mode:0o755});
		process.env.DAILY_DRIVER_RMB = rmb;
		const rmbAvailability = {
			ensureAvailable: async () => rmb,
			waitForAvailability: async signal => { signal?.throwIfAborted(); return rmb; },
			reportUnavailable() {},
		};
		let nextTimer = 0, aborted = 0;
		const runtime = {zod:pi.zod,on(name,handler) {events.set(name,[...(events.get(name)??[]),handler]);},
			registerTool:tool=>runtimeTools.set(tool.name,tool),registerCommand() {},
			getActiveTools:()=>["read","write"],getAllTools:()=>[...runtimeTools.values()],
			sendUserMessage:(content,options)=>sent.push({content,options}),sendMessage() {},
			appendEntry(customType,data) {entries.push({type:"custom",customType,data});}};
		dailyDriverExtension(runtime,{rmbAvailability,notificationDependencies:{lookup:()=>({override(){}})}});
		const timerContext = {...ctx,cwd:worktree,model:{id:"fixture-model"},
			models:{current:()=>({id:"fixture-model",provider:"fixture-provider"})},agent:{kind:"main",id:"Main"},
			sessionManager:{...ctx.sessionManager,getSessionName:()=>"#7 Fixture",getBranch:()=>entries,getEntries:()=>entries},
			setTimeout(fn,delay) {timers.set(++nextTimer,{fn,delay});return nextTimer;},
			clearTimer:id=>timers.delete(id),abort:async()=>{aborted++;}};
		const schedule = runtimeTools.get("daily_driver_schedule");
		const fresh = {...timerContext, sessionManager:{...timerContext.sessionManager,getEntries:()=>[]}};
		const pristine = await schedule.execute("timer",{delaySeconds:60,message:"Legacy-only PR",prUrl:url},undefined,undefined,fresh);
		runtimeTools.get("daily_driver_cancel_schedule").execute("cancel",{triggerId:pristine.details.triggerId});
		runtime.appendEntry("daily-driver:rmb-route",{version:1});
		const unpersisted = {...timerContext,sessionManager:{...timerContext.sessionManager,getSessionFile:()=>undefined}};
		await assert.rejects(schedule.execute("timer",{delaySeconds:60,message:"Missing origin",prUrl:url},undefined,undefined,unpersisted),/Missing native Omp agent/);
		writeFileSync(covered,"");
		await assert.rejects(schedule.execute("timer",{delaySeconds:60,message:"Competing reminder",prUrl:url},undefined,undefined,timerContext),/Remembrancer owns this PR/);
		assert.equal(timers.size,0,"rmb coverage prevents a second timer");
		rmSync(covered);
		const original = (await schedule.execute("timer",{delaySeconds:60,message:"Original owner continuation",prUrl:url},undefined,undefined,timerContext)).details.triggerId;
		const watchState = {workflow:"pr",host:"isolated.example",repository:"fixture/project",number:7,
			ownerIssue:7,branch:"task",worktree,nextAction:"Read current fixture evidence",authorityRefs:["issue://7"],
			holds:[],workers:[],services:[],observations:[]};
		const watch = runtimeTools.get("daily_driver_watch");
		const watched = await watch.execute("watch",{action:"register",key:"pr:isolated.example/fixture/project#7",
			delaySeconds:60,state:watchState},undefined,undefined,timerContext);
		assert.equal(watched.details.registered,true);
		let runtimeSupervise = runtimeTools.get("daily_driver_pr_supervise");
		const invoke = async operation => {
			authorize(operation === "transfer" ? "active" : "shadow");
			const outcome = await runtimeSupervise.execute(operation,{url},undefined,undefined,timerContext);
			if (outcome.details.handoffResult?.refused) throw new Error(outcome.details.handoffResult.refused);
			return outcome;
		};
		// A reminder that names the PR without a binding makes the inventory incomplete.
		const unbound = (await schedule.execute("timer",{delaySeconds:60,message:`Check ${url}`},undefined,undefined,timerContext)).details.triggerId;
		await assert.rejects(invoke("transfer"),/untagged reminder/);
		assert.equal(timers.size,3,"an incomplete inventory cancels nothing");
		runtimeTools.get("daily_driver_cancel_schedule").execute("cancel",{triggerId:unbound});
		process.env.DD_OMP_SERVICE = worktree;
		await assert.rejects(invoke("transfer"), /not a recorded PR actor/);
		delete process.env.DD_OMP_SERVICE;
		assert.equal(timers.size,2,"an unexpected service cancels nothing");
		const otherPr = (await schedule.execute("timer",{delaySeconds:60,message:`Check ${url}0`},undefined,undefined,timerContext)).details.triggerId;
		// A listing that fails after the fence leaves a fenced transition, which the
		// next reconcile resumes from its saved inventory, not from live state.
		process.env.DD_OMP_FAIL_SECOND = join(root, "omp-calls");
		const fenced = await runtimeSupervise.execute("transfer",{url},undefined,undefined,timerContext);
		delete process.env.DD_OMP_FAIL_SECOND;
		assert.match(fenced.details.handoffResult.refused,/changed after the fence/);
		assert.equal(backendStatus(result.details.identity).authority.state,"transferring");
		assert.equal(timers.size,3,"a reminder for PR #70 does not block PR #7, and nothing was cancelled yet");
		// A saved service still running after the watches stopped is known on resume.
		const setLegacy = services => execFileSync("python3",["-c",`import json,sqlite3,sys
db=sqlite3.connect(sys.argv[1]);legacy=json.loads(db.execute("SELECT legacy FROM authorities").fetchone()[0])
legacy["services"]=json.loads(sys.argv[2]);db.execute("UPDATE authorities SET legacy=?",(json.dumps(legacy),));db.commit()`,
			process.env.DAILY_DRIVER_PR_SUPERVISOR,JSON.stringify(services)]);
		setLegacy(["keep-current-7"]);
		process.env.DD_OMP_SERVICE = worktree;
		const withService = await runtimeSupervise.execute("transfer",{url},undefined,undefined,timerContext);
		delete process.env.DD_OMP_SERVICE;
		assert.doesNotMatch(withService.details.handoffResult.refused ?? "",/not a recorded PR actor|outside the saved inventory/,
			"a saved service is not an unknown actor on resume");
		setLegacy([]);
		execFileSync("python3",["-c",`import sqlite3,sys
db=sqlite3.connect(sys.argv[1]);db.execute("DELETE FROM handoff_effects WHERE actor LIKE 'service:%'");db.execute("UPDATE authorities SET error=NULL");db.commit()`,
			process.env.DAILY_DRIVER_PR_SUPERVISOR]);
		const late = (await schedule.execute("timer",{delaySeconds:60,message:"Started after the fence",prUrl:url},undefined,undefined,timerContext)).details.triggerId;
		const refusedResume = await runtimeSupervise.execute("transfer",{url},undefined,undefined,timerContext);
		assert.match(refusedResume.details.handoffResult.refused,/outside the saved inventory/);
		assert.equal(backendStatus(result.details.identity).authority.state,"transferring");
		runtimeTools.get("daily_driver_cancel_schedule").execute("cancel",{triggerId:late});
		const resumed = await runtimeSupervise.execute("transfer",{url},undefined,undefined,timerContext);
		assert.equal(resumed.details.handoffResult.completed,true,JSON.stringify(resumed.details.handoffResult));
		runtimeTools.get("daily_driver_cancel_schedule").execute("cancel",{triggerId:otherPr});
		assert.equal(timers.size,0,"transfer cancels the original timer");
		assert.equal(backendStatus(result.details.identity).authority.state,"active");
		void original;
		const rollback = (await invoke("rollback")).details.handoffResult;
		assert.equal(rollback.timerIds.length,1);
		assert.equal(rollback.watchKeys.length,1);
		assert.equal(timers.size,2,"rollback restores the generic timer and structured PR watch");
		const restoredWatch = entries.find(entry=>entry.data.key===rollback.watchKeys[0]);
		assert.deepEqual(restoredWatch.data.state,watchState,"structured context survives rollback unchanged");
		await invoke("rollback");
		assert.equal(timers.size,2,"repeated rollback cannot duplicate either wake owner");
		const [restoredId,restored] = [...timers.entries()][0];
		timers.delete(restoredId);
		await restored.fn();
		assert.equal(sent.length,1);
		assert.match(sent[0].content,/Original owner continuation/);
		const lostWake = sent[0].content;
		for (const handler of events.get("session_shutdown")??[]) await handler({},timerContext);
		assert.equal(timers.size,0,"shutdown clears in-memory retry handles, not durable pending work");
		sent.length = 0; // Drop the queued transport delivery before owner admission.
		// Advance only the isolated fixture's persisted lease clock. The Python
		// consumer tests assert the actual 120-second deadline and retry budget.
		const advanceClock = join(root,"advance-legacy-clock.py");
		writeFileSync(advanceClock, `import sqlite3,sys,time
db=sqlite3.connect(sys.argv[1])
changed=db.execute("UPDATE authorities SET legacy_deadline=? WHERE identity=? AND legacy_running=0 AND legacy_delivery IS NOT NULL",
 (time.time()-1,"isolated.example/fixture/project/7")).rowcount
assert changed==1
db.commit()
`);
		execFileSync("python3",[advanceClock,process.env.DAILY_DRIVER_PR_SUPERVISOR]);
		events.clear();
		runtimeTools.clear();
		dailyDriverExtension(runtime,{rmbAvailability,notificationDependencies:{lookup:()=>({override(){}})}});
		runtimeSupervise = runtimeTools.get("daily_driver_pr_supervise");
		for (const handler of events.get("session_switch")??[]) await handler({},timerContext);
		const recoveredRetry = [...timers.entries()].find(([,entry])=>entry.delay<=1);
		assert.ok(recoveredRetry,"owner rebind recovers an expired queued admission from the database");
		timers.delete(recoveredRetry[0]);
		await recoveredRetry[1].fn();
		assert.equal(sent.length,1,"lost queued work is redelivered after owner rebind");
		assert.match(sent[0].content,/Original owner continuation/);
		assert.notEqual(sent[0].content,lostWake,"recovery must rotate the queued token");
		for (const handler of events.get("before_agent_start")??[]) await handler({prompt:lostWake},timerContext);
		assert.equal(aborted,1,"the abandoned queued token cannot start after recovery");
		// Transfer after timer admission but before native message delivery:
		// the authority epoch must reject the queued wake before owner work.
		await invoke("transfer");
		for (const handler of events.get("before_agent_start")??[]) {
			await handler({prompt:sent[0].content},timerContext);
		}
		assert.equal(aborted,2,"the recovered queued timer also cannot start work after retransfer");
		assert.equal(timers.size,0,"retransfer also fences the restored structured fallback");
		// A retry that differs from the saved rollback inventory is refused before
		// the owner's timers and watches are stopped.
		const retryState = join(root,"force-transferring.py");
		writeFileSync(retryState, `import json,sqlite3,sys
db=sqlite3.connect(sys.argv[1])
assert db.execute("UPDATE authorities SET state='transferring',legacy=? WHERE identity=?",
 (json.dumps({"services":["saved"],"timers":[],"watches":[]}),"isolated.example/fixture/project/7")).rowcount==1
db.commit()
`);
		const priorAuthority = JSON.parse(execFileSync("python3",["-c",`import json,sqlite3,sys
print(json.dumps(sqlite3.connect(sys.argv[1]).execute("SELECT state,legacy FROM authorities").fetchone()))`,
			process.env.DAILY_DRIVER_PR_SUPERVISOR],{encoding:"utf8"}));
		execFileSync("python3",[retryState,process.env.DAILY_DRIVER_PR_SUPERVISOR]);
		const timersBefore = timers.size;
		execFileSync("python3",["-c",`import sqlite3,sys
db=sqlite3.connect(sys.argv[1]);db.execute("UPDATE handoffs SET phase='authorized'");db.commit()`,process.env.DAILY_DRIVER_PR_SUPERVISOR]);
		const refusedRetry = await runtimeSupervise.execute("transfer",{url},undefined,undefined,timerContext);
		assert.match(refusedRetry.details.handoffResult.refused,/saved rollback inventory/);
		assert.equal(timers.size,timersBefore,"a refused retry stops no legacy timer or watch");
		execFileSync("python3",["-c",`import json,sqlite3,sys
db=sqlite3.connect(sys.argv[1]);db.execute("UPDATE authorities SET state=?,legacy=?",json.loads(sys.argv[2]));db.commit()`,
			process.env.DAILY_DRIVER_PR_SUPERVISOR,JSON.stringify(priorAuthority)]);
	writeFileSync(fake, `#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args[:2] == ["pr","create"]:
 with open(os.environ["DD_WRITE_COUNT"], "a") as count:
  count.write("write\\n")
 print(os.environ["DD_WRITE_URL"])
 sys.exit(int(os.environ.get("DD_WRITE_EXIT", "0")))
else:
 assert args[:5] == ["api","--hostname","isolated.example","--method","GET"], args
 endpoint = "user" if args[5] == "user" else args[-1]
 if endpoint == "user":
  print("fixture-author")
 elif endpoint.startswith("/repos/fixture/project/pulls/"):
  if os.environ.get("DD_FAIL_REGISTRATION") == "1":
   sys.exit(7)
  print(json.dumps({"head":{"ref":"task","sha":"a"*40},"base":{"ref":"release","sha":"b"*40},
   "state":"open","merged":False,"mergeable":True,"mergeable_state":"clean"}))
 elif endpoint == "/repos/fixture/project/branches/release":
  print(json.dumps({"commit":{"sha":"b"*40}}))
 else:
  raise AssertionError(endpoint)
`);
	chmodSync(fake, 0o755);
	dailyDriverExtension(runtime,{
		rmbAvailability,
		githubWriteDependencies:{versionReader:()=>"omp/fixture"},
		notificationDependencies:{lookup:()=>({override(){}})},
	});
	const ghWriteCount = join(root,"gh-write-count");
	process.env.DD_WRITE_COUNT = ghWriteCount;
	const ghWriter = runtimeTools.get("daily_driver_gh_write");
	const runPrCreate = () => ghWriter.execute("fixture-write",
		{args:["pr","create","--title","fixture","--body","fixture body"]},undefined,undefined,timerContext);

	process.env.DD_WRITE_URL = "https://isolated.example/fixture/project/pull/8";
	delete process.env.DD_WRITE_EXIT;
	delete process.env.DD_FAIL_REGISTRATION;
	const registeredWrite = await runPrCreate();
	assert.equal(registeredWrite.isError, undefined, "a successful write with successful registration remains successful");
	assert.equal(registeredWrite.details.exitCode, 0);
	assert.match(registeredWrite.details.stdout,/pull\/8/u);
	assert.doesNotMatch(registeredWrite.content.map(item=>item.text).join("\n"),/registration failed/u);
	assert.equal(readFileSync(ghWriteCount,"utf8").trim().split("\n").length,1);

	process.env.DD_WRITE_URL = "https://isolated.example/fixture/project/pull/9";
	process.env.DD_FAIL_REGISTRATION = "1";
	const unregisteredWrite = await runPrCreate();
	assert.equal(unregisteredWrite.isError, undefined, "registration failure must not turn a successful PR write into a tool error");
	assert.equal(unregisteredWrite.details.exitCode, 0);
	assert.match(unregisteredWrite.details.stdout,/pull\/9/u);
	assert.match(unregisteredWrite.content.map(item=>item.text).join("\n"),/supervision registration failed/u);
	assert.deepEqual(unregisteredWrite.details.supervision,{url:"https://isolated.example/fixture/project/pull/9",registered:false},
		"the completed write's PR URL is reported with the separate registration failure");
	assert.match(unregisteredWrite.content.map(item=>item.text).join("\n"),/pull\/9.*do not repeat the write/su);
	assert.equal(readFileSync(ghWriteCount,"utf8").trim().split("\n").length,2,"the failed registration does not retry the GitHub write");

	process.env.DD_WRITE_URL = "https://isolated.example/fixture/project/pull/10";
	process.env.DD_WRITE_EXIT = "9";
	const failedWrite = await runPrCreate();
	assert.equal(failedWrite.isError, true, "a failed GitHub write remains a tool error");
	assert.equal(failedWrite.details.exitCode, 9);
	assert.equal(readFileSync(ghWriteCount,"utf8").trim().split("\n").length,3,"a failed GitHub write is not retried automatically");
	delete process.env.DD_WRITE_EXIT;
	delete process.env.DD_FAIL_REGISTRATION;
	delete process.env.DD_WRITE_COUNT;
	delete process.env.DD_WRITE_URL;
	} finally {
		host.kill("SIGTERM");
		await new Promise(resolveExit=>host.once("exit",resolveExit));
	}
	const stopResult = await call({operation:"stop",reason:"explicit stop"});
	assert.equal(stopResult.details.control.operation, "stop");
	assert.equal(stopResult.details.control.drain, "complete");
	assert.match(stopResult.content[0].text, /drain=complete/);
	assert.equal(await service.allowsLegacy(result.details.identity), false);
	await call({}, other);
	const stopped = await call({operation:"inspect"});
	assert.equal(stopped.details.stopped, "explicit stop");
	assert.deepEqual(stopped.details.control, stopResult.details.control);
	await assert.rejects(service.afterWrite(["pr","create"], "", ctx), /no registration identity/);
	console.log("PR runtime controls: legacy read reuse, registration/adoption, owner isolation, missing host, holds/stops and safe metadata passed");
} finally {
	process.env.PATH = priorPath;
	if (priorRmb === undefined) delete process.env.DAILY_DRIVER_RMB;
	else process.env.DAILY_DRIVER_RMB = priorRmb;
	if (priorDatabase === undefined) delete process.env.DAILY_DRIVER_PR_SUPERVISOR;
	else process.env.DAILY_DRIVER_PR_SUPERVISOR = priorDatabase;
	if (priorPythonLog === undefined) delete process.env.PR_SUPERVISOR_TEST_PYTHON_LOG;
	else process.env.PR_SUPERVISOR_TEST_PYTHON_LOG = priorPythonLog;
	rmSync(root, {recursive:true,force:true});
}
