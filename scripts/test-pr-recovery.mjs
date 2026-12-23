#!/usr/bin/env node
/** Reject stolen recovery and keep deliberate same-owner route changes operable offline. */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import installInbox from "../extensions/pr-supervision-inbox.mjs";
import { installPrSupervisorTools } from "../extensions/pr-supervisor-tools.mjs";

// Node's built-in SQLite runs the same persisted queries in the ordinary offline
// gate. Bun runs this file unchanged against the production database API.
if (!process.versions.bun) {
	const { registerHooks } = await import("node:module");
	const source = `import { DatabaseSync } from "node:sqlite";
export class Database {
 constructor(path) { this.db = new DatabaseSync(path); }
 exec(sql) { return this.db.exec(sql); }
 query(sql) { return this.db.prepare(sql); }
 close() { this.db.close(); }
 transaction(fn) { return { immediate: () => {
  this.db.exec("BEGIN IMMEDIATE");
  try { const result = fn(); this.db.exec("COMMIT"); return result; }
  catch (error) { this.db.exec("ROLLBACK"); throw error; }
 } }; }
}`;
	registerHooks({ resolve(specifier, context, next) {
		return specifier === "bun:sqlite" ? { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true } : next(specifier, context);
	} });
}
const { Database } = await import("bun:sqlite");
const script = new URL("./pr-active-supervisor.py", import.meta.url).pathname;
const identity = "isolated.example/fixture/project/7";
const url = "https://isolated.example/fixture/project/pull/7";
const parentAgent = { kind: "main", id: "Main", name: "Main" };
const childAgent = { kind: "sub", id: "RecoveryChild", name: "RecoveryChild", parentId: "Main" };
const environmentKeys = ["DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER", "DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT",
	"DAILY_DRIVER_PR_INBOX_EXPECTED_ROUTE", "DAILY_DRIVER_PR_INBOX_EXPECTED_AUTH", "DAILY_DRIVER_PR_INBOX_PARENT",
	"DAILY_DRIVER_PR_INBOX_PARENT_ROUTE"];
const originalEnvironment = Object.fromEntries(environmentKeys.map(key => [key, process.env[key]]));

function fixture() {
	const root = mkdtempSync(join(tmpdir(), "pr-recovery-"));
	const primary = join(root, "repository");
	const worktree = join(root, "task");
	const databasePath = join(root, "private", "supervisor.sqlite");
	mkdirSync(primary);
	const git = (...args) => execFileSync("git", ["-C", primary, ...args], { encoding: "utf8", stdio: "pipe" });
	git("init", "--initial-branch=master");
	git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "--allow-empty", "-m", "Fixture");
	git("worktree", "add", "-b", "task", worktree);
	const backend = (operation, args = [], request) => JSON.parse(execFileSync("python3", [script, "--database", databasePath,
		operation, ...args, ...(request === undefined ? [] : ["--request", "-"])],
		{ encoding: "utf8", input: request === undefined ? undefined : JSON.stringify(request), stdio: ["pipe", "pipe", "pipe"] }));
	const file = session => join(root, `${session}.jsonl`);
	writeFileSync(file("owner"), JSON.stringify({ type: "session", id: "owner" }) + "\n", { mode: 0o600 });
	writeFileSync(file("parent"), JSON.stringify({ type: "session", id: "parent" }) + "\n", { mode: 0o600 });
	backend("register", [], { host: "isolated.example", repository: "fixture/project", number: 7, login: "fixture",
		context: { session: "owner", sessionFile: file("owner"), worktree, branch: "task", task: "issue://7" } });
	const database = new Database(databasePath);
	const sessions = [];
	function start(options = {}) {
		for (const key of environmentKeys) delete process.env[key];
		Object.assign(process.env, options.environment ?? {});
		const handlers = new Map();
		const tools = new Map();
		const timers = new Map();
		const messages = [];
		const notifications = [];
		const session = options.session ?? "owner";
		const model = { provider: options.provider ?? "old-provider", id: options.model ?? "old-model" };
		const schema = () => ({ optional() { return this; }, int() { return this; } });
		const pi = { zod: { object: schema, string: schema, number: schema, array: schema, enum: schema },
			on(name, handler) { const list = handlers.get(name) ?? []; list.push(handler); handlers.set(name, list); },
			registerTool(tool) { tools.set(tool.name, tool); }, getThinkingLevel: () => options.effort ?? "low",
			sendUserMessage(message) { messages.push(message); }, appendEntry() {} };
		const ctx = { cwd: options.cwd ?? worktree, agent: options.agent ?? parentAgent,
			sessionManager: { getSessionId: () => session, getSessionFile: () => options.file ?? file(session),
				getBranch: () => options.branch ?? [] },
			models: { current: () => model }, modelRegistry: { authStorage: { keys: { source: () => ({ kind: options.authentication ?? "oauth" }) } } },
			isIdle: () => true, hasPendingMessages: () => false, abort() { ctx.aborted = true; },
			setInterval(callback) { const id = timers.size + 1; timers.set(id, callback); return id; },
			clearTimer(id) { timers.delete(id); }, ui: { notify: (...args) => notifications.push(args) } };
		const controls = options.disabled ? { databasePath: "", initialize() { assert.fail("disabled inbox initialized a store"); } }
			: installPrSupervisorTools(pi, { databasePath });
		installInbox(pi, controls);
		const fire = async (name, event = {}) => {
			let result;
			for (const handler of handlers.get(name) ?? []) result = await handler(event, ctx) ?? result;
			return result;
		};
		const runtime = { controls, ctx, messages, notifications, timers, fire,
			startup: () => fire("session_start"), close: () => fire("session_shutdown"),
			tick() { for (const callback of timers.values()) callback(); },
			call: (operation, reason = "deliberate route change") => tools.get("daily_driver_pr_supervise")
				.execute("supervise", { url, operation: operation === "status" ? "inspect" : operation,
					...(operation === "status" ? {} : { reason }) }, undefined, undefined, ctx),
			tool: name => tools.get(name) };
		sessions.push(runtime);
		return runtime;
	}
	return { root, worktree, primary, backend, database, file, git, start,
		owner: (session = "owner") => database.query("SELECT * FROM owners WHERE session=?").get(session) ?? undefined,
		async close() { for (const session of sessions) await session.close(); database.close(); rmSync(root, { recursive: true, force: true }); } };
}

// Interleave a real competing SQLite write between the preliminary reads and
// lock acquisition without relying on how a host schedules two processes.
async function atNextWriteLock(change, action) {
	const transaction = Database.prototype.transaction;
	Database.prototype.transaction = function (...args) {
		Database.prototype.transaction = transaction;
		change();
		return transaction.apply(this, args);
	};
	try { return await action(); }
	finally { Database.prototype.transaction = transaction; }
}

function queueReceipt(f, nextAttempt = 0) {
	f.database.query(`INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt)
		VALUES (?,'owner',1,1,?,'pending',?)`).run(identity, JSON.stringify({ kind: "transport-fixture" }), nextAttempt);
}

try {
	// A seconds-based clock distinguishes lease refreshes from faster delivery polls.
	{
		const f = fixture();
		const realNow = Date.now;
		try {
			let time = realNow();
			Date.now = () => time;
			const disabled = f.start({disabled:true}); await disabled.startup(); disabled.tick();
			assert.equal(f.owner(), undefined);
			assert.equal(disabled.timers.size, 0);
			const live = f.start(); await live.startup();
			assert.equal(live.timers.size, 1);
			assert.equal(f.owner().heartbeat, time / 1000);
			const dataVersion = () => f.database.query("PRAGMA data_version").get().data_version;
			let version = dataVersion();
			let idleWrites = 0;
			for (let second = 1; second <= 20; second++) {
				time += 1000;
				live.tick();
				const nextVersion = dataVersion();
				if (nextVersion !== version) idleWrites++;
				version = nextVersion;
				assert.ok(time / 1000 - f.owner().heartbeat < 5);
			}
			assert.equal(idleWrites, 4, "four heartbeat writes in twenty idle polls");
			assert.deepEqual(live.messages, []);
			// A writer can hold the store through an empty poll between heartbeats.
			f.database.exec("BEGIN IMMEDIATE");
			try { time += 1000; live.tick(); }
			finally { f.database.exec("ROLLBACK"); }
			live.ctx.models.current().id = "changed-live-route";
			time += 1000;
			live.tick();
			assert.equal(f.owner().model, "changed-live-route");
			assert.equal(f.owner().heartbeat, time / 1000, "the next poll persists a changed route");
			queueReceipt(f, time / 1000 + 1);
			live.ctx.isIdle = () => false;
			time += 1000;
			live.tick();
			assert.deepEqual(live.messages, [], "busy owner is not queued behind user work");
			live.ctx.isIdle = () => true;
			live.ctx.hasPendingMessages = () => true;
			time += 1000;
			live.tick();
			assert.deepEqual(live.messages, []);
			live.ctx.hasPendingMessages = () => false;
			time += 1000;
			live.tick();
			assert.equal(live.messages.length, 1, "the first eligible poll delivers before the heartbeat is due");
			live.tick();
			assert.equal(live.messages.length, 1);
			await live.close();
			assert.equal(live.timers.size, 0);
			assert.equal(f.owner().heartbeat, 0);
		} finally { Date.now = realNow; await f.close(); }
	}
	// A stop after the empty-work preflight still wins before the atomic admission.
	{
		const f = fixture();
		try {
			const live = f.start(); await live.startup();
			queueReceipt(f);
			await atNextWriteLock(() => f.backend("stop", [identity, "--reason", "concurrent stop"]), () => live.tick());
			assert.deepEqual(live.messages, []);
			assert.equal(f.database.query("SELECT attempts FROM deliveries WHERE identity=?").get(identity).attempts, 0);
		} finally { await f.close(); }
	}
	// Takeover still refuses before ten seconds. At the boundary a competing new
	// process may win; the former process may not execute its old admission.
	{
		const f = fixture();
		const realNow = Date.now;
		try {
			let time = realNow();
			Date.now = () => time;
			const live = f.start(); await live.startup();
			queueReceipt(f);
			live.tick();
			time += 9999;
			await assert.rejects(f.start().startup(), /owner is live/);
			time += 1;
			const competitor = f.start();
			await atNextWriteLock(() => f.database.query("UPDATE owners SET process='winner',heartbeat=? WHERE session='owner'")
				.run(time / 1000), () => assert.rejects(competitor.startup(), /owner is live/));
			assert.equal(f.owner().process, "winner");
			await live.fire("before_agent_start", {prompt:live.messages[0]});
			assert.ok(live.ctx.aborted, "stale admission cannot execute before the next tick");
			assert.equal(f.database.query("SELECT running FROM deliveries WHERE identity=?").get(identity).running, null);
			assert.throws(() => live.tick(), /owner was fenced/);
			assert.equal(live.timers.size, 0);
			await live.close();
			assert.equal(f.owner().heartbeat, time / 1000, "old shutdown cannot retire the winner");
			time += 10000;
			const replacement = f.start(); await replacement.startup();
			assert.equal(f.owner().process, replacement.controls.recovery.process);
		} finally { Date.now = realNow; await f.close(); }
	}
	// Process fencing also applies to a running delivery between refresh writes.
	{
		const f = fixture();
		try {
			const live = f.start(); await live.startup();
			queueReceipt(f);
			live.tick();
			await live.fire("before_agent_start", {prompt:live.messages[0]});
			f.database.query("UPDATE owners SET process='replacement' WHERE session='owner'").run();
			assert.equal((await live.fire("tool_call", {toolName:"bash", input:{}})).block, true);
			assert.equal(live.controls.recovery.currentDelivery(live.ctx), undefined);
			assert.throws(() => live.tick(), /owner was fenced/);
			assert.ok(live.ctx.aborted);
		} finally { await f.close(); }
	}
	// A complete identity header is enough even with a split UTF-8 codepoint
	// at the buffer edge and an arbitrarily large, incomplete journal tail.
	{
		const f = fixture();
		try {
			const session = "fresh-é";
			const live = f.start({session}); await live.startup();
			const prefix = '{"type":"session","padding":"';
			const suffix = '","id":"fresh-';
			const header = prefix + "x".repeat(4095 - prefix.length - suffix.length) + suffix + 'é"}\n';
			writeFileSync(f.file(session), header + "{incomplete".repeat(8192), {mode:0o600});
			live.tick();
			assert.equal(live.controls.recovery.state, "ready");
			assert.equal(live.controls.recovery.request(live.ctx).session, session);
		} finally { await f.close(); }
	}
	// A route mismatch must not deliver, mutate the route, or allow normal controls.
	for (const changes of [{ model: "new-model" }, { provider: "new-provider" }, { effort: "high" }, { authentication: "api-key" }]) {
		const f = fixture();
		try {
			const first = f.start(); await first.startup(); await first.close();
			const old = f.owner();
			const resumed = f.start(changes); await resumed.startup();
			assert.equal(resumed.controls.recovery.state, "rebind-required");
			assert.equal((await resumed.call("status")).details.recovery, "rebind-required");
			assert.equal((await resumed.fire("tool_call", { toolName: "bash", input: {} })).block, true);
			assert.equal(await resumed.fire("tool_call", { toolName: "daily_driver_pr_supervise", input: { url, operation: "inspect" } }), undefined);
			assert.equal((await resumed.fire("tool_call", { toolName: "daily_driver_pr_supervise", input: { url } })).block, true);
			await assert.rejects(resumed.call("hold"), /explicit rebind/);
			await assert.rejects(resumed.call("rebind", " "), /nonempty/);
			await assert.rejects(resumed.tool("daily_driver_pr_supervise").execute("reconcile", { url }, undefined, undefined, resumed.ctx), /explicit rebind/);
			f.database.query("UPDATE owners SET heartbeat=0 WHERE session='owner'").run();
			resumed.tick();
			assert.ok(f.owner().heartbeat > 0, "degraded recovery must retain its live process lease");
			for (const field of ["cwd", "provider", "model", "effort", "authentication"]) assert.equal(f.owner()[field], old[field]);
			assert.deepEqual(resumed.messages, []);
			assert.equal(resumed.tool("daily_driver_pr_supervisor_acknowledge"), undefined, "the managed ACK tool is retired");
			assert.equal(resumed.tool("daily_driver_pr_supervisor_control"), undefined, "the managed control tool is retired");
			f.backend("hold", [identity, "--reason", "existing user hold"]);
			const rebound = await resumed.call("rebind");
			assert.equal(rebound.details.recovery, "ready");
			assert.equal(rebound.details.held, "existing user hold");
			for (const [field, value] of Object.entries(changes)) assert.equal(f.owner()[field], value);
			assert.equal(await resumed.fire("tool_call", { toolName: "bash", input: {} }), undefined);
		} finally { await f.close(); }
	}
	// Successful rebind resumes real queued delivery, not merely a status flag.
	{
		const f = fixture();
		try {
			const original = f.start(); await original.startup(); await original.close();
			f.database.query("INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt) VALUES (?,'owner',1,1,?,'pending',0)")
				.run(identity, JSON.stringify({ kind: "transport-fixture" }));
			const resumed = f.start({ model: "new-model" }); await resumed.startup(); resumed.tick();
			assert.deepEqual(resumed.messages, []);
			await resumed.call("rebind"); resumed.tick();
			assert.equal(resumed.messages.length, 1);
			assert.match(resumed.messages[0], /DAILY_DRIVER_PR_DELIVERY/);
		} finally { await f.close(); }
	}
	// A paused loop keeps the delivery's running evidence; only the run's final agent_end drains it.
	{
		const f = fixture();
		try {
			const live = f.start(); await live.startup();
			f.database.query("INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt) VALUES (?,'owner',1,1,?,'pending',0)")
				.run(identity, JSON.stringify({ kind: "transport-fixture" }));
			live.tick();
			await live.fire("before_agent_start", { prompt: live.messages[0] });
			const running = () => f.database.query("SELECT running FROM deliveries WHERE identity=?").get(identity).running;
			assert.ok(running(), "the admitted turn must record its running identity");
			await live.fire("agent_end", { willContinue: true });
			assert.ok(running(), "a paused loop must not drain the running delivery");
			await live.fire("agent_end", { willContinue: true, awaitingAsyncWork: true });
			assert.ok(running());
			await live.fire("agent_end", {});
			assert.equal(running(), null);
			// Shutdown cannot prove a turn ended: a paused, resumed or in-flight turn keeps its
			// running evidence, so a stop drain waits or times out rather than passing early.
			await live.close();
			for (const shape of ["in-flight", "paused", "resumed"]) {
				f.database.query("UPDATE deliveries SET status='pending',next_attempt=0,running=NULL WHERE identity=?").run(identity);
				const turn = f.start(); await turn.startup(); turn.tick();
				await turn.fire("before_agent_start", { prompt: turn.messages.at(-1) });
				if (shape !== "in-flight") await turn.fire("agent_end", { willContinue: true });
				if (shape === "resumed") await turn.fire("agent_start");
				await turn.close();
				assert.ok(running(), `${shape} turn must keep its running evidence at shutdown`);
			}
			const restarted = f.start(); await restarted.startup();
			f.database.query("UPDATE deliveries SET status='pending',next_attempt=0,running=NULL WHERE identity=?").run(identity);
			restarted.tick();
			await restarted.fire("before_agent_start", { prompt: restarted.messages[0] });
			const previousAdmission = running();
			assert.ok(previousAdmission);
			restarted.ctx.sessionManager.getSessionId = () => "fresh";
			restarted.ctx.sessionManager.getSessionFile = () => f.file("fresh");
			await restarted.startup();
			assert.equal(restarted.controls.recovery.state, "pending-persistence");
			assert.equal(restarted.timers.size, 1, "only the fresh session's timer remains");
			assert.equal(f.owner().heartbeat, 0, "the old owner no longer has a live binding");
			writeFileSync(f.file("fresh"), '{"type":"session","id":"different-session"}\n');
			restarted.tick();
			assert.equal(restarted.controls.recovery.state, "unavailable");
			assert.equal(restarted.timers.size, 0, "a final refusal disarms the timer");
			await restarted.fire("agent_end");
			assert.equal(running(), previousAdmission, "a new session's end cannot drain the prior binding");
		} finally { await f.close(); }
	}
	// Even a valid repository, branch name, and owner cannot substitute another worktree.
	{
		const f = fixture();
		try {
			const first = f.start(); await first.startup(); await first.close();
			const other = join(f.root, "other");
			f.git("worktree", "add", "-b", "other", other);
			const resumed = f.start({ cwd: other }); await resumed.startup();
			assert.equal(resumed.controls.recovery.state, "rebind-required");
			await assert.rejects(resumed.call("rebind"), /rebind failed/);
			assert.equal(f.owner().cwd, f.worktree);
			await resumed.close();
			const moved = join(f.root, "moved task");
			f.git("worktree", "move", f.worktree, moved);
			const relocated = f.start({ cwd: moved }); await relocated.startup();
			assert.equal((await relocated.call("rebind")).details.recovery, "ready");
			assert.equal(f.owner().cwd, moved);
			assert.equal(JSON.parse(f.backend("status", [identity]).context).worktree, moved);
		} finally { await f.close(); }
	}
	// Identity and stop failures must reject startup before process ownership changes.
	for (const invalid of ["owner", "agent", "header", "file", "stop"]) {
		const f = fixture();
		try {
			const first = f.start(); await first.startup(); await first.close();
			const before = f.owner();
			const options = invalid === "owner" ? { environment: { DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER: "another-owner" } } :
				invalid === "agent" ? { agent: { ...parentAgent, id: "Other" } } :
				invalid === "file" ? { file: f.file("other") } : {};
			if (invalid === "header") writeFileSync(f.file("owner"), '{"type":"session","id":"other"}\n');
			if (invalid === "file") writeFileSync(f.file("other"), JSON.stringify({ type: "session", id: "owner" }) + "\n");
			if (invalid === "stop") f.backend("stop", [identity, "--reason", "explicit stop"]);
			const resumed = f.start(options);
			await assert.rejects(resumed.startup(), /owner differs|binding changed|session file changed|identity changed|Stopped PR/);
			assert.equal(f.owner().process, before.process);
			await assert.rejects(resumed.call("hold"), /explicit rebind/);
			await assert.rejects(resumed.call("rebind"), /live owner differs/);
			assert.deepEqual(resumed.messages, []);
		} finally { await f.close(); }
	}
	// Omp writes a fresh session's file after session_start. The owner binds once
	// that file exists, with every identity check, and never on its absence.
	for (const trigger of ["turn_end", "agent_end", "tick", "tool_call"]) {
		const f = fixture();
		try {
			const fresh = f.start({ session: "fresh" }); await fresh.startup();
			assert.equal(f.owner("fresh"), undefined);
			assert.equal(fresh.controls.recovery.state, "pending-persistence");
			assert.equal((await fresh.call("status")).details.recovery, "pending-persistence");
			assert.throws(() => fresh.controls.recovery.request(fresh.ctx), /not yet persisted/);
			assert.equal(await fresh.fire("tool_call", { toolName: "bash", input: {} }), undefined);
			assert.equal(await fresh.fire("tool_call", { toolName: "daily_driver_pr_supervise", input: { url, operation: "inspect" } }), undefined);
			assert.match((await fresh.fire("tool_call", { toolName: "daily_driver_pr_supervise", input: { url } })).reason, /not yet persisted/);
			await fresh.fire("before_agent_start", { prompt: "DAILY_DRIVER_PR_DELIVERY x 1 1 y" });
			assert.equal(fresh.ctx.aborted, true);
			fresh.ctx.aborted = false;
			fresh.tick(); await fresh.fire("turn_end");
			assert.equal(f.owner("fresh"), undefined);
			// A file still being written, or a line that does not parse yet, keeps the owner pending.
			// A path can exist but fail to read while Omp is persisting it.
			mkdirSync(f.file("fresh"));
			fresh.tick();
			assert.equal(await fresh.fire("tool_call", { toolName: "bash", input: {} }), undefined);
			assert.equal(fresh.controls.recovery.state, "pending-persistence");
			assert.equal(f.owner("fresh"), undefined);
			rmSync(f.file("fresh"), { recursive: true });
			for (const partial of ["", '{"type":"session","id":"fresh"}', '{"type":"sess\n']) {
				writeFileSync(f.file("fresh"), partial, { mode: 0o600 });
				fresh.tick(); await fresh.fire("turn_end");
				assert.equal(fresh.controls.recovery.state, "pending-persistence", JSON.stringify(partial));
				assert.equal(f.owner("fresh"), undefined);
			}
			writeFileSync(f.file("fresh"), JSON.stringify({ type: "session", id: "fresh" }) + "\n", { mode: 0o600 });
			if (trigger === "tick") fresh.tick();
			else await fresh.fire(trigger, trigger === "tool_call" ? { toolName: "bash", input: {} } : {});
			assert.equal(fresh.controls.recovery.state, "ready", trigger);
			assert.equal(f.owner("fresh").file, f.file("fresh"));
			assert.deepEqual(JSON.parse(f.owner("fresh").agent), parentAgent);
			assert.equal(fresh.timers.size, 1);
			f.database.query("UPDATE owners SET heartbeat=0 WHERE session='fresh'").run();
			fresh.tick();
			assert.ok(f.owner("fresh").heartbeat > 0, "the bound fresh owner must hold its process lease");
		} finally { await f.close(); }
	}
	// A persisted file with another identity, or a live owner that appeared first, refuses the deferred bind.
	for (const invalid of ["header", "live"]) {
		const f = fixture();
		try {
			const fresh = f.start({ session: "fresh" }); await fresh.startup();
			if (invalid === "live") {
				f.database.query(`INSERT INTO owners (session,file,cwd,provider,model,effort,process,heartbeat,authentication,agent)
					VALUES ('fresh',?,?,'old-provider','old-model','low','another-process',?,'oauth',?)`)
					.run(f.file("fresh"), f.worktree, Date.now() / 1000, JSON.stringify(parentAgent));
			}
			writeFileSync(f.file("fresh"), JSON.stringify({ type: "session", id: invalid === "header" ? "other" : "fresh" }) + "\n");
			await fresh.fire("turn_end");
			assert.equal(fresh.controls.recovery.state, "unavailable");
			assert.equal(fresh.timers.size, 0);
			assert.match(fresh.notifications.at(-1)[0], invalid === "header" ? /identity changed/ : /owner is live/);
			if (invalid === "header") assert.equal(f.owner("fresh"), undefined);
			else assert.equal(f.owner("fresh").process, "another-process");
			fresh.tick(); await fresh.fire("agent_end");
			assert.equal(fresh.notifications.length, 1, "a refusal is final, not retried");
			assert.deepEqual(fresh.messages, []);
			assert.equal((await fresh.fire("tool_call", { toolName: "bash", input: {} })).block, true);
		} finally { await f.close(); }
	}
	// A missing file never stands in for a recorded owner's persisted identity, and a fresh fork is refused at once.
	{
		const f = fixture();
		try {
			const first = f.start(); await first.startup(); await first.close();
			const before = f.owner();
			rmSync(f.file("owner"));
			await assert.rejects(f.start().startup(), /session file is missing/);
			assert.equal(f.owner().process, before.process);
			await assert.rejects(f.start({ session: "fresh", environment: { DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER: "owner" } }).startup(), /owner differs/);
			assert.equal(f.owner("fresh"), undefined);
		} finally { await f.close(); }
	}
	// A repeated session_start keeps one interval on either path.
	{
		const f = fixture();
		try {
			const fresh = f.start({ session: "fresh" }); await fresh.startup(); await fresh.startup();
			assert.equal(fresh.timers.size, 1);
			writeFileSync(f.file("fresh"), JSON.stringify({ type: "session", id: "fresh" }) + "\n", { mode: 0o600 });
			fresh.tick();
			assert.equal(fresh.controls.recovery.state, "ready");
			const owner = f.start(); await owner.startup(); f.database.query("UPDATE owners SET heartbeat=0").run(); await owner.startup();
			assert.equal(owner.timers.size, 1);
			// A refused later session_start leaves no earlier deferred bind behind.
			const stale = f.start({ session: "stale" }); await stale.startup();
			assert.equal(stale.controls.recovery.state, "pending-persistence");
			process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER = "another-owner";
			await assert.rejects(stale.startup(), /owner differs/);
			delete process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER;
			writeFileSync(f.file("stale"), JSON.stringify({ type: "session", id: "stale" }) + "\n", { mode: 0o600 });
			stale.tick(); await stale.fire("turn_end");
			assert.equal(stale.controls.recovery.state, "unavailable");
			assert.equal(f.owner("stale"), undefined);
		} finally { await f.close(); }
	}
	// A rebind request cannot substitute another process for the recorded live owner.
	{
		const f = fixture();
		try {
			const first = f.start(); await first.startup(); await first.close();
			const resumed = f.start({ model: "new-model" }); await resumed.startup();
			const request = resumed.controls.recovery.request(resumed.ctx);
			assert.throws(() => f.backend("rebind", [identity, "--reason", "invalid process"],
				{ ...request, process: "substituted-process" }),
				error => /recorded live owner process differs/u.test(String(error.stderr)));
			assert.equal(f.owner().model, "old-model");
			assert.equal((await resumed.call("rebind")).details.recovery, "ready");
			assert.equal(f.owner().model, "new-model");
		} finally { await f.close(); }
	}
	// A parent carrier must explicitly rebind its route and retain its exact child.
	for (const invalidChain of [false, "agent", "parent-file"]) {
		const f = fixture();
		try {
			const parent = f.start({ session: "parent" }); await parent.startup(); await parent.close();
			writeFileSync(f.file("owner"), JSON.stringify({ type: "session", id: "owner", parentSession: f.file("parent") }) + "\n");
			const child = f.start({ agent: childAgent }); await child.startup(); await child.close();
			const beforeChild = f.owner();
			if (invalidChain === "agent") f.database.query("UPDATE owners SET agent=? WHERE session='owner'").run(JSON.stringify({ ...childAgent, parentId: "Other" }));
			writeFileSync(f.file("owner"), JSON.stringify({type:"session", id:"owner",
				parentSession:f.file(invalidChain === "parent-file" ? "other" : "parent")}) + "\n" + "{incomplete".repeat(8192));
			const environment = { DAILY_DRIVER_PR_INBOX_PARENT: "parent", DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER: "owner",
				DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT: JSON.stringify(invalidChain === "agent" ? { ...childAgent, parentId: "Other" } : childAgent),
				DAILY_DRIVER_PR_INBOX_PARENT_ROUTE: JSON.stringify({ agent: parentAgent, model: "old-model", provider: "old-provider", effort: "low", authentication: "oauth" }) };
			const resumed = f.start({ session: "parent", model: "new-model", environment });
			if (invalidChain) await assert.rejects(resumed.startup(), /parent\/child identity/);
			else {
				await resumed.startup();
				assert.equal((await resumed.call("status")).details.recovery, "rebind-required");
				assert.equal((await resumed.fire("tool_call", { toolName: "write", input: { path: "agent://RecoveryChild" } })).block, true);
				assert.equal((await resumed.call("rebind")).details.recovery, "ready");
				assert.equal(f.owner("parent").model, "new-model");
				assert.deepEqual(f.owner(), beforeChild);
				assert.equal((await resumed.fire("tool_call", { toolName: "write", input: { path: "agent://Other" } })).block, true);
				resumed.tick(); assert.deepEqual(resumed.messages, []);
			}
		} finally { await f.close(); }
	}
	// Selection admits the earliest eligible due row, never one hidden behind an ineligible row.
	{
		const insert = (f, id, { payload = { kind: "transport-fixture" }, running = null, next = 0, attempts = 0, held = null } = {}) =>
			f.database.query("INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt,running,attempts,held) VALUES (?,'owner',1,1,?,'pending',?,?,?,?)")
				.run(id, typeof payload === "string" ? payload : JSON.stringify(payload), next, running, attempts, held);
		const state = (f, id) => f.database.query("SELECT status,attempts,admission,running FROM deliveries WHERE identity=?").get(id);
		const blockers = [["running", { running: "busy" }], ["unauthorized", { payload: { kind: "pr-supervisor-work" } }],
			["malformed", { payload: "{not json" }], ["held", { held: "hold" }], ["exhausted", { attempts: 5 }], ["future", { next: 9e9 }]];
		const carrierWorld = async () => {
			const f = fixture();
			const parent = f.start({ session: "parent" }); await parent.startup(); await parent.close();
			writeFileSync(f.file("owner"), JSON.stringify({ type: "session", id: "owner", parentSession: f.file("parent") }) + "\n");
			const child = f.start({ agent: childAgent }); await child.startup(); await child.close();
			const environment = { DAILY_DRIVER_PR_INBOX_PARENT: "parent", DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER: "owner",
				DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT: JSON.stringify(childAgent),
				DAILY_DRIVER_PR_INBOX_PARENT_ROUTE: JSON.stringify({ agent: parentAgent, model: "old-model", provider: "old-provider", effort: "low", authentication: "oauth" }) };
			const carrier = f.start({ session: "parent", environment }); await carrier.startup();
			return { f, carrier };
		};
		for (const [name, blocker] of blockers) {
			const f = fixture();
			try {
				const live = f.start(); await live.startup();
				insert(f, "a-blocked", { ...blocker, next: blocker.next ?? -1 }); insert(f, "b-eligible", { next: 1 });
				live.tick();
				assert.match(live.messages[0] ?? "", /DAILY_DRIVER_PR_DELIVERY b-eligible/, `live ${name}`);
				assert.equal(state(f, "b-eligible").attempts, 1);
				assert.equal(state(f, "a-blocked").attempts, blocker.attempts ?? 0);
				assert.equal(state(f, "a-blocked").status, "pending");
				assert.equal(state(f, "a-blocked").admission, null);
			} finally { await f.close(); }
			const { f: g, carrier } = await carrierWorld();
			try {
				insert(g, "a-blocked", { ...blocker, next: blocker.next ?? -1 }); insert(g, "b-eligible", { next: 1 });
				const result = await carrier.fire("tool_call", { toolName: "write", input: { path: "agent://RecoveryChild" } });
				assert.match(result.input.content, /DAILY_DRIVER_PR_DELIVERY b-eligible/, `carrier ${name}`);
				assert.equal(state(g, "a-blocked").attempts, blocker.attempts ?? 0);
				assert.equal(state(g, "a-blocked").admission, null);
			} finally { await g.close(); }
		}
		// A supervisor-work row needs a record that is not stopped or held and an active authority.
		for (const [name, mutate, allowed] of [
			["shadow authority", f => f.database.query("UPDATE authorities SET state='shadow' WHERE identity=?").run(identity), false],
			["stopped record", f => f.database.query("UPDATE records SET stopped=1 WHERE identity=?").run(identity), false],
			["held record", f => f.database.query("UPDATE records SET held='hold' WHERE identity=?").run(identity), false],
			["active authority", f => f.database.query("UPDATE authorities SET state='active' WHERE identity=?").run(identity), true]]) {
			const f = fixture();
			try {
				const live = f.start(); await live.startup();
				f.database.query("UPDATE records SET stopped=NULL,held=NULL WHERE identity=?").run(identity);
				f.database.query("UPDATE authorities SET state='shadow' WHERE identity=?").run(identity);
				mutate(f);
				insert(f, identity, { payload: { kind: "pr-supervisor-work", version: 2 } }); insert(f, "b-receipt", { next: 1 });
				live.tick();
				assert.match(live.messages[0] ?? "", new RegExp(`DAILY_DRIVER_PR_DELIVERY ${allowed ? identity : "b-receipt"}`), name);
				assert.equal(state(f, allowed ? "b-receipt" : identity).attempts, 0, name);
			} finally { await f.close(); }
		}
		// Future-only work is declined by the carrier, ties follow identity, and a standalone receipt needs no PR record.
		const { f, carrier } = await carrierWorld();
		try {
			insert(f, "z-future", { next: Date.now() / 1000 + 60 });
			assert.equal((await carrier.fire("tool_call", { toolName: "write", input: { path: "agent://RecoveryChild" } })).block, true);
			assert.equal(state(f, "z-future").attempts, 0);
			f.database.query("UPDATE deliveries SET next_attempt=0").run();
			f.database.query("UPDATE deliveries SET next_attempt=1 WHERE identity='z-future'").run();
			insert(f, "b-tie"); insert(f, "a-tie");
			const first = await carrier.fire("tool_call", { toolName: "write", input: { path: "agent://RecoveryChild" } });
			assert.match(first.input.content, /DAILY_DRIVER_PR_DELIVERY a-tie/);
			f.database.query("UPDATE deliveries SET status='received' WHERE identity IN ('a-tie','b-tie')").run();
			assert.match((await carrier.fire("tool_call", { toolName: "write", input: { path: "agent://RecoveryChild" } })).input.content,
				/DAILY_DRIVER_PR_DELIVERY z-future/);
		} finally { await f.close(); }
	}
	// A terminal turn end requeues unfinished managed work with its budget; a continuing turn keeps it running.
	{
		const f = fixture();
		try {
			const live = f.start(); await live.startup();
			f.database.query("UPDATE authorities SET state='active' WHERE identity=?").run(identity);
			const payload = JSON.stringify({ kind: "pr-supervisor-work", version: 2, identity });
			f.database.query("INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt) VALUES (?,'owner',1,1,?,'pending',0)")
				.run(identity, payload);
			live.tick();
			assert.match(live.messages[0], /daily_driver_pr_supervise with url https:\/\/isolated\.example\/fixture\/project\/pull\/7/);
			const marker = live.messages[0].split("\n")[0];
			await live.fire("before_agent_start", { prompt: marker });
			const admitted = f.database.query("SELECT * FROM deliveries WHERE identity=?").get(identity);
			assert.equal(admitted.running, admitted.admission);
			assert.equal(live.controls.recovery.currentDelivery().identity, identity);
			await live.fire("agent_end", { willContinue: true });
			assert.equal(f.database.query("SELECT running FROM deliveries WHERE identity=?").get(identity).running, admitted.admission);
			await live.fire("agent_end", {});
			const settled = f.database.query("SELECT * FROM deliveries WHERE identity=?").get(identity);
			assert.deepEqual([settled.status, settled.running, settled.admission, settled.fence, settled.attempts, settled.next_attempt],
				["pending", null, null, admitted.fence + 1, admitted.attempts, admitted.next_attempt]);
			// A late end of the old turn cannot clear a replacement marker.
			f.database.query("UPDATE deliveries SET running='replacement'").run();
			await live.fire("before_agent_start", { prompt: marker });
			await live.fire("agent_end", {});
			assert.equal(f.database.query("SELECT running FROM deliveries WHERE identity=?").get(identity).running, "replacement");
			// An unknown managed payload version is never admitted.
			f.database.query("UPDATE deliveries SET running=NULL,next_attempt=0,payload=?").run(JSON.stringify({ kind: "pr-supervisor-work", version: 1 }));
			live.messages.length = 0; live.tick();
			assert.deepEqual(live.messages, []);
		} finally { await f.close(); }
	}
	// The bound delivery is accepted with one fresh read; progress cites native results of this owner only.
	{
		const f = fixture();
		const priorPath = process.env.PATH;
		try {
			const bin = join(f.root, "bin");
			mkdirSync(bin);
			writeFileSync(join(bin, "gh"), `#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if "graphql" in args:
 print(json.dumps([{"data":{"repository":{"pullRequest":{"reviewThreads":{"nodes":[],"pageInfo":{"hasNextPage":False,"endCursor":None}}}}}}]))
 raise SystemExit
endpoint = args[-1]
if endpoint == "/repos/fixture/project/pulls/7":
 print(json.dumps({"head":{"ref":"task","sha":"a"*40},"base":{"ref":"release","sha":"b"*40},"state":"open","merged":False,
  "mergeable":True,"mergeable_state":"clean","draft":True,"labels":[],"requested_reviewers":[]}))
elif endpoint == "/repos/fixture/project/branches/release":
 print(json.dumps({"commit":{"sha":"b"*40}}))
elif "/compare/" in endpoint:
 print(json.dumps({"merge_base_commit":{"sha":"b"*40},"behind_by":0}))
elif "/check-runs?" in endpoint:
 print(json.dumps([{"total_count":1,"check_runs":[{"id":1,"status":"in_progress","conclusion":None}]}]))
elif "/actions/runs?" in endpoint:
 print(json.dumps([{"total_count":0,"workflow_runs":[]}]))
else:
 print("[[]]")
`);
			chmodSync(join(bin, "gh"), 0o755);
			process.env.PATH = bin + delimiter + priorPath;
			const branch = [{ type: "message", message: { role: "toolResult", toolCallId: "ci-read", toolName: "bash",
				content: [{ type: "text", text: `${url}: checks in progress` }] } },
			{ type: "message", message: { role: "toolResult", toolCallId: "own-supervise", toolName: "daily_driver_pr_supervise",
				content: [{ type: "text", text: `${url}: outcome observed` }] } },
			{ type: "message", message: { role: "toolResult", toolCallId: "unrelated", toolName: "bash",
				content: [{ type: "text", text: "another repository" }] } }];
			const live = f.start({ branch }); await live.startup();
			f.database.query("UPDATE authorities SET state='active' WHERE identity=?").run(identity);
			f.database.query("INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt) VALUES (?,'owner',1,1,?,'pending',0)")
				.run(identity, JSON.stringify({ kind: "pr-supervisor-work", version: 2, identity,
					observed: { head: "a".repeat(40), base: "release", base_sha: "b".repeat(40), currency: "current", state: "OPEN" },
					proposal: { reasons: ["registered"], next_action: "observe_current_head" } }));
			live.tick();
			await live.fire("before_agent_start", { prompt: live.messages[0].split("\n")[0] });
			const supervise = params => live.tool("daily_driver_pr_supervise").execute("supervise", { url, ...params }, undefined, undefined, live.ctx);
			const accepted = await supervise({});
			assert.equal(accepted.details.outcome, "observed");
			assert.ok(accepted.details.observationId, "the bound delivery was accepted, not merely observed");
			assert.equal(accepted.details.obligation.nextAction, "observe_current_head");
			assert.equal(accepted.details.coverage.kind, "gap", "no running controller is a reported gap, not coverage");
			await assert.rejects(supervise({ continuation: { waitFor: { kind: "ci", ref: "head" }, evidenceRefs: [{ toolCallId: "missing" }] } }),
				/persisted branch/);
			await assert.rejects(supervise({ continuation: { waitFor: { kind: "ci", ref: "head" }, evidenceRefs: [{ toolCallId: "unrelated" }] } }),
				/does not establish a fact/);
			await assert.rejects(supervise({ continuation: { waitFor: { kind: "ci", ref: "head" }, evidenceRefs: [{ toolCallId: "own-supervise" }] } }),
				/not evidence of progress/);
			const waiting = await supervise({ continuation: { waitFor: { kind: "ci", ref: "head" }, evidenceRefs: [{ toolCallId: "ci-read" }] } });
			assert.deepEqual(waiting.details.next, { kind: "wait", waitFor: { kind: "ci", ref: "head" } });
			assert.equal(waiting.details.obligation.revision, 2);
			await live.fire("agent_end", {});
			const row = f.database.query("SELECT status,running FROM deliveries WHERE identity=?").get(identity);
			assert.deepEqual([row.status, row.running], ["received", null], "a waiting obligation does not retry on turn end");
		} finally { process.env.PATH = priorPath; await f.close(); }
	}
	// A revived subagent's turn starts with an empty "revive" prompt. Its delivery
	// is bound from its own persisted input, never from model output or tool results.
	{
		const f = fixture();
		const priorPath = process.env.PATH;
		try {
			const bin = join(f.root, "bin");
			mkdirSync(bin);
			writeFileSync(join(bin, "gh"), `#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if "graphql" in args:
 print(json.dumps([{"data":{"repository":{"pullRequest":{"reviewThreads":{"nodes":[],"pageInfo":{"hasNextPage":False,"endCursor":None}}}}}}]))
 raise SystemExit
endpoint = args[-1]
if endpoint == "/repos/fixture/project/pulls/7":
 print(json.dumps({"head":{"ref":"task","sha":"a"*40},"base":{"ref":"release","sha":"b"*40},"state":"open","merged":False,
  "mergeable":True,"mergeable_state":"clean","draft":True,"labels":[],"requested_reviewers":[]}))
elif endpoint == "/repos/fixture/project/branches/release":
 print(json.dumps({"commit":{"sha":"b"*40}}))
elif "/compare/" in endpoint:
 print(json.dumps({"merge_base_commit":{"sha":"b"*40},"behind_by":0}))
elif "/check-runs?" in endpoint:
 print(json.dumps([{"total_count":1,"check_runs":[{"id":1,"status":"completed","conclusion":"success"}]}]))
elif "/actions/runs?" in endpoint:
 print(json.dumps([{"total_count":0,"workflow_runs":[]}]))
else:
 print("[[]]")
`);
			chmodSync(join(bin, "gh"), 0o755);
			process.env.PATH = bin + delimiter + priorPath;
			const branch = [];
			const child = f.start({ branch, agent: childAgent }); await child.startup();
			f.database.query("UPDATE authorities SET state='active' WHERE identity=?").run(identity);
			f.database.query("INSERT INTO deliveries (identity,session,generation,fence,payload,status,next_attempt) VALUES (?,'owner',1,1,?,'pending',0)")
				.run(identity, JSON.stringify({ kind: "pr-supervisor-work", version: 2, identity,
					observed: { head: "a".repeat(40), base: "release", base_sha: "b".repeat(40), currency: "current", state: "OPEN" },
					proposal: { reasons: ["registered"], next_action: "owner_gate" } }));
			child.tick();
			const message = child.messages[0];
			const relay = (body, from = childAgent.parentId, fromParent = true) => ({
				type: "custom_message", customType: "irc:incoming", content: `<irc>\n${body}\n</irc>`,
				details: { from, message: body, fromParent },
			});
			await child.fire("before_agent_start", { prompt: "", reason: "revive" });
			const supervise = params => child.tool("daily_driver_pr_supervise").execute("supervise", { url, ...params }, undefined, undefined, child.ctx);
			// The marker echoed by the model or a tool binds nothing.
			branch.push({ type: "message", message: { role: "assistant", content: [{ type: "text", text: message }] } },
				{ type: "message", message: { role: "toolResult", toolCallId: "echo", content: [{ type: "text", text: message }] } });
			assert.equal((await supervise({})).details.observationId, undefined);
			assert.equal(f.database.query("SELECT status FROM deliveries WHERE identity=?").get(identity).status, "admitted");
			// A stale token in the persisted input binds nothing either.
			branch.push({ type: "message", message: { role: "user", content: message.replace(/ (\S+)\n/, " stale-token\n") } });
			assert.equal((await supervise({})).details.observationId, undefined);
			// A peer cannot bind even if it replays the exact marker.
			branch.push(relay(message, "Other", false));
			assert.equal((await supervise({})).details.observationId, undefined);
			// An admitted delivery whose turn ended unaccepted is not re-bound by a newer prompt.
			branch.push(relay(message),
				{ type: "message", message: { role: "user", content: "An unrelated newer prompt" } });
			assert.equal((await supervise({})).details.observationId, undefined);
			assert.equal(f.database.query("SELECT running FROM deliveries WHERE identity=?").get(identity).running, null);
			branch.push(relay(message),
				{ type: "message", message: { role: "user", content: [{ type: "image", data: "", mimeType: "image/png" }] } });
			assert.equal((await supervise({})).details.observationId, undefined, "an image-only prompt is a new prompt");
			// A persisted empty revive prompt after the delivery input does not hide it.
			branch.push(relay(message),
				{ type: "message", message: { role: "user", content: "" } });
			const accepted = await supervise({});
			assert.ok(accepted.details.observationId, "the persisted delivery input binds the admitted delivery");
			const row = f.database.query("SELECT status,running,admission FROM deliveries WHERE identity=?").get(identity);
			assert.deepEqual([row.status, row.running], ["received", row.admission]);
			branch.push({ type: "message", message: { role: "toolResult", toolCallId: "ci-read", toolName: "bash",
				content: [{ type: "text", text: `${url}: checks green` }] } });
			const waiting = await supervise({ continuation: { waitFor: { kind: "merge", ref: "head" }, evidenceRefs: [{ toolCallId: "ci-read" }] } });
			assert.deepEqual(waiting.details.next, { kind: "wait", waitFor: { kind: "merge", ref: "head" } });
			await child.fire("agent_end", {});
			const settled = f.database.query("SELECT status,running FROM deliveries WHERE identity=?").get(identity);
			assert.deepEqual([settled.status, settled.running], ["received", null]);
			// A later turn binds nothing from the accepted delivery's old marker,
			// whether its newest input lacks a marker or the old marker is still newest.
			assert.equal((await supervise({})).details.observationId, undefined);
			branch.push({ type: "message", message: { role: "user", content: "An unrelated later prompt" } });
			const later = await supervise({});
			assert.equal(later.details.observationId, undefined);
			assert.equal(later.details.fresh.head, "a".repeat(40), "an unbound call makes its own fresh read");
			assert.equal(f.database.query("SELECT running FROM deliveries WHERE identity=?").get(identity).running, null);
		} finally { process.env.PATH = priorPath; await f.close(); }
	}
	console.log("PR recovery: lease cadence, prompt fenced delivery, deferred persistence, route rebind, identity isolation and exact parent carriers passed");
} finally {
	for (const [key, value] of Object.entries(originalEnvironment)) {
		if (value === undefined) delete process.env[key]; else process.env[key] = value;
	}
}
