import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";

function writeRmbAdapterFixtures(root) {
	const binDir = join(root, "bin");
	mkdirSync(binDir);
	const ompLog = join(root, "omp-calls.jsonl");
	const ompScript = join(binDir, "omp");
	writeFileSync(ompScript, [
		`#!${process.execPath}`,
		`import { appendFileSync } from "node:fs";`,
		`appendFileSync(${JSON.stringify(ompLog)}, JSON.stringify(process.argv.slice(2)) + "\\n");`,
		`process.stdout.write(JSON.stringify({ reports: [{ units: [{ key: "svc-1", state: "exited", exitCode: 4 }] }] }));`,
	].join("\n"), { mode: 0o755 });
	chmodSync(ompScript, 0o755);
	const rmbLog = join(root, "rmb-calls.jsonl");
	const fakeRmb = join(root, "fake-rmb.mjs");
	writeFileSync(fakeRmb, [
		`#!${process.execPath}`,
		`import { appendFileSync } from "node:fs";`,
		`let text = "";`,
		`for await (const chunk of process.stdin) text += chunk;`,
		`const body = JSON.parse(text);`,
		`appendFileSync(${JSON.stringify(rmbLog)}, JSON.stringify(body) + "\\n");`,
		`let reply;`,
		`if (body.triggers && !body.native) reply = { version: 1, native_sources: ["jobs"], worker_job_ids: ["bound-job", "foreign-job"] };`,
		`else if (body.triggers) reply = { version: 1, deadline: Date.now() + 600000, notice: null, tickets: [] };`,
		`else if (body.request?.examine?.subjects?.[0]?.variant === "unknown") reply = { version: 1, error: "Invalid examination request" };`,
		`else if (body.request?.examine?.subjects?.[0]?.variant === "pr-status") reply = { version: 1, evidence: [{ variant: "pr-status", outcome: "complete" }] };`,
		`else if (!body.request?.native) reply = { version: 1, native_sources: ["jobs", "services"], worker_job_ids: ["real-job", "foreign-job"] };`,
		`else reply = { version: 1, evidence: [{ jobs: body.request.native.jobs, services: body.request.native.services, session: body.request.native.session_id }] };`,
		`process.stdout.write(JSON.stringify(reply));`,
	].join("\n"), { mode: 0o755 });
	chmodSync(fakeRmb, 0o755);
	return { binDir, ompLog, rmbLog, fakeRmb };
}

function runRmbNativeAdapterProbe() {
	const root = mkdtempSync(join(tmpdir(), "rmb-native-adapter-"));
	try {
		const source = `
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { invokeRmb } from ${JSON.stringify(new URL("../extensions/rmb.mjs", import.meta.url).href)};
let jobReads = 0;
const ctx = { cwd: ${JSON.stringify(root)}, agent: { kind: "main", id: "Main" },
  sessionManager: { getSessionId: () => "sess-1", getSessionFile: () => "/isolated/s.jsonl",
    getEntries: () => [{id:"1",timestamp:1},{id:"2",timestamp:2},{id:"3",timestamp:3}] },
  getAsyncJobSnapshot: () => { jobReads++; return { running: [] }; } };
const jobs = {"real-job":{id:"real-job",status:"running",agentId:"Child"},
  "foreign-job":{id:"foreign-job",status:"completed",resultText:"FOREIGN_RESULT_MUST_NOT_LEAK"}};
const getIds=[], inspectIds=[];
const session = {asyncJobManager:{availableSlots:1,getJob:id=>{getIds.push(id);return jobs[id];}},
  getSessionId:()=> "sess-1", inspectAsyncJob:id=>{inspectIds.push(id);return id==="foreign-job" ? undefined : jobs[id]}};
const api = {pi:{AgentRegistry:{global:()=>({list:()=>[{session}]})}}};
const call = request => invokeRmb(ctx,{action:"rmb",key:"k",request:JSON.stringify(request)},undefined,api);
const got = await call({examine:{subjects:[{variant:"worker-status",jobs:["real-job"]}]},native:{forged:true}});
assert.equal(jobReads,0);
assert.equal(got.evidence[0].services.reports[0].units[0].key,"svc-1");
assert.equal(got.evidence[0].session,"sess-1");
assert.equal(got.evidence[0].jobs.available_slots,1);
assert.equal("global_jobs" in got.evidence[0].jobs,false);
assert.equal(got.evidence[0].jobs.manager_jobs.length,2);
assert.equal(got.evidence[0].jobs.manager_jobs[0].id,"real-job");
assert.equal(got.evidence[0].jobs.manager_jobs[1].found,false);
assert.equal(JSON.stringify(got.evidence[0].jobs).includes("FOREIGN_RESULT_MUST_NOT_LEAK"),false);
assert.deepEqual(getIds,["real-job"]);
assert.deepEqual(inspectIds,["real-job","foreign-job"]);
const calls=readFileSync(${JSON.stringify(join(root,"rmb-calls.jsonl"))},"utf8").trim().split("\\n").map(JSON.parse);
assert.equal(calls.length,2);
assert.equal("native" in calls[0].request,false);
session.asyncJobManager = {availableSlots() { assert.equal(this, session.asyncJobManager); return 3; },
  get atCapacity() { throw new Error("numeric evidence must not sample boolean"); }, getJob:id=>jobs[id]};
assert.equal((await call({examine:{subjects:[{variant:"worker-status"}]}})).evidence[0].jobs.available_slots,3);
session.asyncJobManager = {atCapacity:false,getJob:id=>jobs[id]};
assert.equal((await call({examine:{subjects:[{variant:"worker-status"}]}})).evidence[0].jobs.at_capacity,false);
session.asyncJobManager.atCapacity = true;
assert.equal((await call({examine:{subjects:[{variant:"worker-status"}]}})).evidence[0].jobs.at_capacity,true);
session.asyncJobManager.availableSlots = -1;
assert.deepEqual((await call({examine:{subjects:[{variant:"worker-status"}]}})).evidence[0].jobs.available_slots,null);
session.asyncJobManager.availableSlots = null;
session.asyncJobManager.atCapacity = "false";
assert.equal((await call({examine:{subjects:[{variant:"worker-status"}]}})).evidence[0].jobs.available_slots,null);
ctx.sessionManager.getSessionId = () => undefined;
assert.equal((await call({examine:{subjects:[{variant:"worker-status"}]}})).evidence[0].jobs,null);
ctx.sessionManager.getSessionId = () => "sess-1";
jobReads=0;
const bad=await call({examine:{subjects:[{variant:"unknown",command:"touch ${root}/pwned"}]}});
assert.ok(bad.error);
assert.equal(jobReads,0);
assert.equal(existsSync(${JSON.stringify(join(root,"pwned"))}),false);
const ghOnly=await call({examine:{subjects:[{variant:"pr-status"}]}});
assert.equal(ghOnly.evidence[0].variant,"pr-status");
assert.equal(jobReads,0);
`;
		const fx = writeRmbAdapterFixtures(root);
		execFileSync(process.execPath, ["--input-type=module", "-e", source], {
			encoding: "utf8", timeout: 30000,
			env: { ...process.env, PATH: `${fx.binDir}${delimiter}${process.env.PATH}`, DAILY_DRIVER_RMB: fx.fakeRmb },
		});
	} finally { rmSync(root, { recursive: true, force: true }); }
}

function runRmbTriggerAdapterProbe() {
	const root = mkdtempSync(join(tmpdir(), "rmb-trigger-adapter-"));
	try {
		const fakeRmb = join(root, "fake-rmb.mjs");
		writeFileSync(fakeRmb, [
			`#!${process.execPath}`,
			`import { appendFileSync, existsSync, readFileSync } from "node:fs";`,
			`const file = ${JSON.stringify(join(root, "calls.jsonl"))};`,
			`let text = ""; for await (const chunk of process.stdin) text += chunk;`,
			`const body = JSON.parse(text);`,
			`const prior = existsSync(file) ? readFileSync(file, "utf8").trim().split("\\n").filter(Boolean).map(JSON.parse) : [];`,
			`appendFileSync(file, JSON.stringify(body) + "\\n");`,
			`const reply = body.triggers ? (!body.native ? {version:1,native_sources:["jobs"],worker_job_ids:["bound-job","foreign-job"]} : {version:1,deadline:Date.now()+600000,notice:null,tickets:prior.filter(e=>e.triggers&&e.native).length===0?[{id:"t1",run:"r",scope:"epic",remembrance:"u",revision:2}]:[]}) : body.ticket ? {version:1,text:body.observation.event==="dispatch"?"fixture.example/team/repo#20: uncovered child(ren) #23 needs coordinator attention (no automatic dispatch).":null} : {version:1};`,
			`process.stdout.write(JSON.stringify(reply));`,
		].join("\n"), { mode: 0o755 });
		chmodSync(fakeRmb, 0o755);
		const source = `
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { connectRmb } from ${JSON.stringify(new URL("../extensions/rmb.mjs", import.meta.url).href)};
const controller=new AbortController(), timers=[],cleared=[],delivered=[];
const ctx={cwd:${JSON.stringify(root)},agent:{kind:"main",id:"Main"},hasPendingMessages:()=>false,
  sessionManager:{getSessionId:()=>"sess-1",getSessionFile:()=>"/iso/s.jsonl",
    getEntries:()=>[1,2,3].map(id=>({id:String(id),timestamp:id})),isOwnedElsewhere:()=>false},
  ui:{notify(){}},setTimeout:(cb,delay)=>{const id=timers.length+1;timers.push({id,delay,cb});return id;},
  clearTimer:id=>cleared.push(id)};
const jobStore={"bound-job":{id:"bound-job",status:"running",startTime:10,agentId:"AgentC",label:"AgentC"},
  "foreign-job":{id:"foreign-job",status:"completed",resultText:"FOREIGN_SECRET_NEVER_LEAK"}};
const session={asyncJobManager:{atCapacity:false,getJob:id=>jobStore[id]},getSessionId:()=>"sess-1",
  inspectAsyncJob:id=>id==="foreign-job"?undefined:jobStore[id]};
const api={pi:{AgentRegistry:{global:()=>({list:()=>[{session}]})}}};
const trigger=connectRmb(ctx,controller.signal,(_s,_t,content)=>delivered.push(content),api);
await trigger({hints:[{key:"k",scope:"epic",sequence:1}]});
assert.equal(delivered.length,1,"exactly one Rust-decided coordinator delivery");
assert.ok(delivered[0].includes("#23"));
assert.equal(timers.length,1,"one native timer armed");
assert.ok(timers[0].delay>590000&&timers[0].delay<=600000);
await trigger({hints:[{key:"k",scope:"epic",sequence:2},{key:"k",scope:"epic",sequence:2}]});
assert.equal(delivered.length,1);
assert.deepEqual(cleared,[1]);
assert.equal(timers.filter(t=>!cleared.includes(t.id)).length,1,"still one live timer");
const calls=readFileSync(${JSON.stringify(join(root,"calls.jsonl"))},"utf8").trim().split("\\n").map(JSON.parse);
const triggers=calls.filter(c=>c.triggers);
assert.equal(triggers.length,4,"two passes per trigger drain");
assert.equal("native" in triggers[0],false,"pass 1 omits native jobs");
assert.equal(triggers[1].native.jobs.at_capacity,false);
assert.equal("available_slots" in triggers[1].native.jobs,false);
assert.equal(triggers[1].native.jobs.manager_jobs[0].label,"AgentC");
assert.equal("child_issue" in triggers[1].native.jobs.manager_jobs[0],false);
assert.equal("issue" in triggers[1].native.jobs.manager_jobs[0],false);
assert.equal(triggers[1].native.jobs.manager_jobs[1].found,false);
assert.ok(!JSON.stringify(triggers[1].native).includes("FOREIGN_SECRET_NEVER_LEAK"));
controller.abort();
assert.equal(timers.filter(t=>!cleared.includes(t.id)).length,0);
`;
		execFileSync(process.execPath, ["--input-type=module", "-e", source], {
			encoding: "utf8", timeout: 30000, env: { ...process.env, DAILY_DRIVER_RMB: fakeRmb },
		});
	} finally { rmSync(root, { recursive: true, force: true }); }
}

function localPrFixture(root) {
	const worktree = join(root, "checkout");
	const remote = join(root, "remote.git");
	mkdirSync(worktree);
	const run = (cwd, ...args) => execFileSync("git", ["-C", cwd, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
	const git = (...args) => run(worktree, ...args);
	const remoteGit = (...args) => run(remote, ...args);
	const write = content => writeFileSync(join(worktree, "fixture.txt"), content);
	run(root, "init", "--bare", remote);
	git("init", "-b", "main");
	git("config", "user.name", "PR Fixture");
	git("config", "user.email", "pr-fixture@example.invalid");
	write("original\n");
	git("add", "fixture.txt");
	git("commit", "-m", "Initial fixture");
	git("switch", "-c", "issue-1065");
	write("task\n");
	git("commit", "-am", "Implement fixture change");
	git("remote", "add", "fixture", remote);
	git("push", "fixture", "main", "issue-1065");
	const head = () => remoteGit("rev-parse", "refs/heads/issue-1065");
	const base = () => remoteGit("rev-parse", "refs/heads/main");
	const actions = [];
	let draft = true;
	let checked;
	let reviewed;
	return {
		worktree, git, write, head, base, actions,
		read() { return { head: head(), base: base(), draft }; },
		ready() {
			assert.equal(draft, true);
			remoteGit("merge-base", "--is-ancestor", base(), head());
			assert.equal(checked, head(), "stale CI cannot satisfy readiness");
			assert.equal(reviewed, head(), "stale review cannot satisfy readiness");
			draft = false;
			actions.push(["ready", head()]);
		},
		draft() {
			assert.equal(draft, false);
			draft = true;
			actions.push(["draft", head()]);
		},
		push() {
			assert.equal(draft, true, "conflict repair changes PR content");
			git("push", "fixture", "issue-1065");
			actions.push(["push", head()]);
		},
		check(expected) {
			assert.equal(remoteGit("show", `${head()}:fixture.txt`), expected);
			checked = head();
			actions.push(["ci", checked]);
		},
		review(expected) {
			assert.equal(remoteGit("diff", base(), head(), "--", "fixture.txt").includes(`+${expected}`), true);
			reviewed = head();
			actions.push(["review", reviewed]);
		},
	};
}

/** Register runtime Remembrancer, delivery, and ownership regressions. */
export default function registerWatchContinuationChecks(check, { makeSession, fakeModelClassSettings, fakeModelTagsSetting }) {
	check("rmb load-scoped install shares one build and cancels only waiters", () => runRmbInstallProbe());
	check("rmb session switch cancels only the stale installation waiter", () => runRmbSessionSwitchProbe());
	check("rmb adapter forwards native job and service facts without selection or caching", () => runRmbNativeAdapterProbe());
	check("rmb trigger adapter forwards native jobs only on request and arms one Rust timer", () => runRmbTriggerAdapterProbe());
	function integrated(options = {}) {
		const commands = new Map();
		const notifications = [];
		const obligations = options.obligations ?? new Map();
		const triggers = [];
		const dependencies = {
			connectRmb(_ctx, signal) {
				return event => { if (!signal.aborted) triggers.push(event); };
			},
			async invokeRmbNative(_ctx, operation) {
				if (operation.owner_issue_inspect) {
					const issue = operation.owner_issue_inspect.issue;
					return { has_pr: [...obligations.values()].some(item => item.issue === issue && item.pr && !item.stopped) };
				}
				if (operation.owner_issue_stop) {
					if (options.stopError) throw new Error("scripted stop persistence failure");
					for (const item of obligations.values()) {
						if (item.issue === operation.owner_issue_stop.issue) item.stopped = true;
					}
					return { stopped: true };
				}
				throw new Error("Unexpected native operation");
			},
		};
		const route = { type: "custom", customType: "daily-driver-undertaking-route", data: {
			schema: 2, lifecycle: "active", issue: 1065, modelClass: "intermediate", status: "selected",
		} };
		let session;
		session = makeSession({ entries: options.entries ?? [
			{ id: "first", timestamp: "2026-01-01T00:00:00Z" },
			{ id: "second", timestamp: "2026-01-01T00:00:01Z" },
			{ id: "third", timestamp: "2026-01-01T00:00:02Z" }, route,
		], registerCommand: (name, command) => commands.set(name, command), settingsManagerFactory: fakeModelClassSettings }, {
			modelTagsSetting: fakeModelTagsSetting, rmbDependencies: dependencies,
			notificationDependencies: { getTransport: () => ({ sendNotification(value) {
				if (options.onNotify) options.onNotify(session.rec.entries);
				notifications.push(value);
			} }) },
		});
		const ctx = {
			cwd: "/offline-integrated-watch", agent: { kind: options.agentKind ?? "main", id: "integrated-owner" },
			hasUI: options.hasUI ?? true, mode: "tui",
			sessionManager: { getSessionId: () => "integrated-session", getSessionFile: () => "/synthetic/session.jsonl",
				isOwnedElsewhere: () => false, getSessionName: () => "#1065 Watch continuations",
				getBranch: () => session.rec.entries, getEntries: () => session.rec.entries },
			isIdle: () => true, hasPendingMessages: () => false, waitForIdle: async () => {},
			abort() { if (options.onAbort) options.onAbort(obligations); },
			ui: { notify() {}, setStatus() {} }, setTimeout: session.timers.setTimeout, clearTimer: session.timers.clearTimer,
		};
		const call = params => session.tools.get("daily_driver_watch").execute("watch", params, undefined, undefined, ctx);
		return { ...session, ctx, commands, notifications, obligations, triggers, call,
			start: () => session.fire("session_start", {}, ctx), close: () => session.fire("session_shutdown", {}, ctx),
		};
	}

	check("Remembrancer: completion reports notification failure after durable completion and release", async () => {
		const s = integrated({ onNotify() { throw new Error("terminal unavailable"); } });
		try {
			await s.start();
			const result = await s.tools.get("daily_driver_finish_undertaking").execute("finish", { issue: 1065 }, undefined, undefined, s.ctx);
			assert.equal(result.isError, true);
			assert.match(result.content.map(part => part.text).join("\n"), /completion notification was not delivered: terminal unavailable/iu);
			assert.equal(s.rec.entries.filter(entry => entry.customType === "daily-driver-undertaking-route").at(-1).data.lifecycle, "completed");
			assert.equal(result.details.undertaking, null);
			assert.deepEqual(s.notifications, []);
		} finally { await s.close(); }
	});

	check("Remembrancer: finish accepts intentional child notification suppression", async () => {
		const s = integrated({ agentKind: "subagent" });
		try {
			await s.start();
			const result = await s.tools.get("daily_driver_finish_undertaking").execute("finish", { issue: 1065 }, undefined, undefined, s.ctx);
			assert.equal(result.isError, undefined);
			assert.match(result.content.map(part => part.text).join("\n"), /Undertaking route finished/u);
			assert.equal(s.rec.entries.filter(entry => entry.customType === "daily-driver-undertaking-route").at(-1).data.lifecycle, "completed");
			assert.equal(result.details.undertaking, null);
			assert.deepEqual(s.notifications, []);
		} finally { await s.close(); }
	});

	check("Remembrancer: cancellation stops only the owning issue before abort", async () => {
		let observedStop = false;
		const s = integrated({ onAbort(records) {
			assert.equal(records.get("epic").stopped, true);
			assert.equal(records.get("other").stopped, false);
			observedStop = true;
		} });
		s.obligations.set("epic", { issue: 1065, pr: false, stopped: false });
		s.obligations.set("other", { issue: 999, pr: true, stopped: false });
		try {
			await s.start();
			await s.commands.get("undertaking").handler("cancel 999", s.ctx);
			assert.equal(s.obligations.get("other").stopped, false);
			await s.commands.get("undertaking").handler("cancel 1065", s.ctx);
			assert.equal(observedStop, true);
			assert.equal(s.obligations.get("other").stopped, false);
		} finally { await s.close(); }
	});

	check("Remembrancer: completion preserves its PR and permits cancellation after reload", async () => {
		const s = integrated();
		s.obligations.set("pr", { issue: 1065, pr: true, stopped: false });
		let loaded;
		try {
			await s.start();
			const result = await s.tools.get("daily_driver_finish_undertaking").execute("finish", { issue: 1065 }, undefined, undefined, s.ctx);
			assert.notEqual(result.isError, true);
			assert.equal(s.obligations.get("pr").stopped, false);
			loaded = integrated({ entries: structuredClone(s.rec.entries), obligations: s.obligations,
				onAbort() { assert.fail("a completed implementation is not the invoking turn's owner"); } });
			let status;
			loaded.ctx.ui.notify = (message, type) => { if (type === "info" && message.startsWith("{")) status = JSON.parse(message); };
			await loaded.start();
			const command = loaded.commands.get("undertaking");
			await command.handler("status", loaded.ctx);
			assert.deepEqual(status.owners, [1065]);
			await command.handler("cancel 1065", loaded.ctx);
			assert.equal(loaded.obligations.get("pr").stopped, true);
			await command.handler("status", loaded.ctx);
			assert.deepEqual(status.owners, []);
		} finally {
			if (loaded) await loaded.close();
			await s.close();
		}
	});

	check("Remembrancer: completion retains scheduling through a later local PR conflict", async () => {
		const root = mkdtempSync(join(tmpdir(), "daily-driver-rmb-pr-"));
		const s = integrated();
		s.obligations.set("pr", { issue: 1065, pr: true, stopped: false });
		try {
			const pr = localPrFixture(root);
			pr.check("task");
			pr.review("task");
			pr.ready();
			const firstHead = pr.head();
			await s.start();
			const before = s.triggers.length;
			const result = await s.tools.get("daily_driver_finish_undertaking").execute("finish", { issue: 1065 }, undefined, undefined, s.ctx);
			assert.notEqual(result.isError, true);
			pr.actions.push(["finish", firstHead]);
			pr.git("switch", "main");
			pr.write("base\n");
			pr.git("commit", "-am", "Advance the fixture base");
			pr.git("push", "fixture", "main");
			pr.git("switch", "issue-1065");
			await s.fire("agent_end", { messages: [], willContinue: false }, s.ctx);
			assert.ok(s.triggers.length > before);
			const observed = pr.read();
			assert.deepEqual(observed, { head: firstHead, base: pr.base(), draft: false });
			assert.throws(() => pr.git("merge-tree", "--write-tree", observed.base, observed.head), { status: 1 });
			pr.actions.push(["conflict", observed.head]);
			pr.draft();
			assert.throws(() => pr.git("merge", "--no-edit", observed.base), { status: 1 });
			pr.write("base\ntask\n");
			pr.git("add", "fixture.txt");
			pr.git("commit", "-m", "Resolve the fixture base conflict");
			pr.push();
			const repairedHead = pr.head();
			pr.check("base\ntask");
			pr.review("task");
			pr.ready();
			assert.notEqual(repairedHead, firstHead);
			assert.deepEqual(pr.actions, [
				["ci", firstHead], ["review", firstHead], ["ready", firstHead], ["finish", firstHead],
				["conflict", firstHead], ["draft", firstHead], ["push", repairedHead],
				["ci", repairedHead], ["review", repairedHead], ["ready", repairedHead],
			]);
			assert.equal(s.obligations.get("pr").stopped, false);
		} finally {
			await s.close();
			rmSync(root, { recursive: true, force: true });
		}
	});

	check("Remembrancer: failed stop prevents cancellation and abort", async () => {
		let aborts = 0;
		const reports = [];
		const s = integrated({ stopError: true, onAbort() { aborts++; } });
		s.obligations.set("pr", { issue: 1065, pr: true, stopped: false });
		s.ctx.ui.notify = (message, type) => reports.push({ message, type });
		try {
			await s.start();
			await s.commands.get("undertaking").handler("cancel 1065", s.ctx);
			assert.equal(aborts, 0);
			assert.ok(reports.some(report => /scripted stop persistence failure/u.test(report.message)));
			assert.equal(s.obligations.get("pr").stopped, false);
		} finally { await s.close(); }
	});

	check("Remembrancer: implementation completion does not discharge outstanding obligations", async () => {
		const s = integrated();
		s.obligations.set("epic", { issue: 1065, pr: false, stopped: false });
		s.obligations.set("pr", { issue: 1065, pr: true, stopped: false });
		try {
			await s.start();
			const result = await s.tools.get("daily_driver_finish_undertaking").execute("finish", { issue: 1065 }, undefined, undefined, s.ctx);
			assert.notEqual(result.isError, true);
			assert.equal(s.obligations.get("epic").stopped, false);
			assert.equal(s.obligations.get("pr").stopped, false);
		} finally { await s.close(); }
	});

	check("Remembrancer: ordinary reminders remain visible and independently cancellable", async () => {
		const s = integrated();
		try {
			await s.start();
			const schedule = params => s.tools.get("daily_driver_schedule").execute("schedule", params, undefined, undefined, s.ctx);
			const cancelled = await schedule({ delaySeconds: 1, message: "Cancelled ordinary reminder." });
			const cancel = await s.tools.get("daily_driver_cancel_schedule").execute("cancel", { triggerId: cancelled.details.triggerId }, undefined, undefined, s.ctx);
			assert.equal(cancel.details.cancelled, true);
			await schedule({ delaySeconds: 1, message: "Requested ordinary reminder." });
			s.timers.advance(1000);
			assert.equal(s.rec.sent.length, 1);
			const { msg, opts } = s.rec.sent[0];
			assert.equal(msg.content, "Requested ordinary reminder.");
			assert.equal(msg.display, true);
			assert.equal(msg.attribution, "user");
			assert.deepEqual(opts, { deliverAs: "followUp", triggerTurn: true });
			for (const name of ["agent_end", "subagent_end", "async_result"]) await s.fire(name, {}, s.ctx);
			assert.deepEqual(s.notifications, []);
		} finally { await s.close(); }
	});
}
