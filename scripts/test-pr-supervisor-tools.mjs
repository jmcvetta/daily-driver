#!/usr/bin/env node
/** Exercise opt-in runtime PR registration and owner controls without GitHub. */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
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
	const fenceOutcomes = [];
	let admitPush, permitCheck;
	const atFence = new Promise(resolve => { permitCheck = resolve; });
	const prConflict = installPrConflictTool({...pi,on() {},registerTool(t) {conflictTools.set(t.name,t);}}, {
		ownerFor: async () => conflictOwner,
		fence: {
			async acquire() { return "fixture-reservation"; },
			async check() { return true; },
			async release(_ctx, _identity, _token, outcome) { fenceOutcomes.push(outcome); },
		},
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
	assert.deepEqual(fenceOutcomes, [], "cancellation before admission needs no reservation");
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
	// The integrated extension now exposes the Rust Remembrancer route only.
	// Keep generic reminders independent and reject retired PR-specific actions.
	const runtimeTools = new Map(), timers = new Map();
	const entries = [1,2,3].map(id => ({type:"message",id:String(id),timestamp:`2026-01-01T00:00:0${id}Z`,data:{}}));
	let nextTimer = 0, nativeCalls = 0, registrationCalls = 0;
	const runtime = {zod:pi.zod,on() {},
		registerTool:tool=>runtimeTools.set(tool.name,tool),registerCommand() {},
		getActiveTools:()=>["read","write"],getAllTools:()=>[...runtimeTools.values()],
		sendUserMessage() {},sendMessage() {},
		appendEntry(customType,data) {entries.push({type:"custom",customType,data});}};
	const rmbDependencies = {
		connectRmb: () => async () => {},
		invokeRmb: async (_ctx, params) => {
			nativeCalls++;
			return {action:params.action,key:params.key,request:params.request};
		},
		invokeRmbNative: async () => ({}),
		inspectLegacyRmb: async () => ({ready:false,error:"Legacy fixture requires reconciliation"}),
		registerOwnedRmb: async (_ctx, _pi, request) => {
			registrationCalls++;
			return {registered:true,key:request.key};
		},
	};
	delete process.env.DAILY_DRIVER_PR_SUPERVISOR;
	dailyDriverExtension(runtime,{rmbDependencies,notificationDependencies:{lookup:()=>({override(){}})}});
	const timerContext = {...ctx,cwd:worktree,model:{id:"fixture-model"},
		models:{current:()=>({id:"fixture-model",provider:"fixture-provider"})},agent:{kind:"main",id:"Main"},
		sessionManager:{...ctx.sessionManager,getSessionName:()=>"#7 Fixture",getBranch:()=>entries,getEntries:()=>entries},
		setTimeout(fn,delay) {timers.set(++nextTimer,{fn,delay});return nextTimer;},
		clearTimer:id=>timers.delete(id),abort:async()=>{}};
	const schedule = runtimeTools.get("daily_driver_schedule");
	assert.ok(schedule);
	const ordinary = await schedule.execute("timer",{delaySeconds:60,message:"Ordinary reminder"},undefined,undefined,timerContext);
	assert.equal(timers.size,1,"ordinary reminders continue to use the generic timer");
	assert.equal(typeof ordinary.details.triggerId,"string");
	await assert.rejects(schedule.execute("timer",{delaySeconds:60,message:"PR reminder",prUrl:url},undefined,undefined,timerContext),
		/PR reminders are retired; register the obligation with Remembrancer instead/u);
	assert.equal(timers.size,1,"a rejected PR-tagged reminder does not install a timer");
	const watch = runtimeTools.get("daily_driver_watch");
	assert.ok(watch);
	assert.equal(runtimeTools.get("daily_driver_pr_supervise"),undefined,"the integrated extension does not install legacy supervision");
	for (const action of ["register","inspect","transfer","rollback","hold","stop"]) {
		const retired = await watch.execute("watch",{action,key:"pr:isolated.example/fixture/project#7"},undefined,undefined,timerContext);
		assert.equal(retired.isError,true,`${action} is not a supported legacy watch action`);
		assert.match(retired.details.error,/Legacy watch actions are retired/);
	}
	const migration = await watch.execute("status",{action:"migration-status",key:""},undefined,undefined,timerContext);
	assert.deepEqual(migration.details,{ready:true},"clean native session reports migration readiness");
	const routed = await watch.execute("rmb",{action:"rmb",key:"fixture-owner",
		request:JSON.stringify({responsibility:"currency",command:{op:"inspect"}})},undefined,undefined,timerContext);
	assert.equal(routed.isError,undefined);
	assert.equal(nativeCalls,1,"Remembrancer requests reach the injected Rust boundary");
	assert.equal(routed.details.action,"rmb");
	assert.equal(registrationCalls,0);
	const legacyEntries = [...entries,{type:"custom",customType:"daily-driver-watch",data:{key:"retired"}}];
	const legacyContext = {...timerContext,sessionManager:{...timerContext.sessionManager,getEntries:()=>legacyEntries}};
	const legacyStatus = await watch.execute("legacy-status",{action:"migration-status",key:""},undefined,undefined,legacyContext);
	assert.deepEqual(legacyStatus.details,{ready:false,error:"Legacy fixture requires reconciliation"},
		"legacy entries stay visible as a reconciliation boundary, not active supervision");
	assert.equal(registrationCalls,0);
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
