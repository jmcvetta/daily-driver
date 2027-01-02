import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, mkdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { connectRmb, invokeRmb } from "../extensions/rmb.mjs";
import { installRmbRuntime } from "../extensions/rmb-runtime.mjs";

const schema = { optional() { return this; }, describe() { return this; } };
const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const shellQuote = value => `'${value.replaceAll("'", "'\\''")}'`;
function processAlive(pid) {
	if (!Number.isInteger(pid) || pid <= 0) return false;
	try { process.kill(pid, 0); } catch (error) { return error.code === "EPERM"; }
	try {
		const stat = readFileSync(`/proc/${pid}/stat`, "utf8");
		const end = stat.lastIndexOf(")");
		const state = stat.slice(end + 2, end + 3);
		return state !== "Z" && state !== "X";
	} catch (error) {
		return error.code !== "ENOENT";
	}
}
async function waitForDeath(pids, label, timeout = 5000) {
	const deadline = Date.now() + timeout;
	while (Date.now() < deadline) {
		if (pids.every(pid => !processAlive(pid))) return;
		await sleep(20);
	}
	assert.fail(`${label}: surviving fixture process IDs ${pids.filter(processAlive).join(", ")}`);
}
async function waitForJson(path, timeout = 10000) {
	const deadline = Date.now() + timeout;
	while (Date.now() < deadline) {
		if (existsSync(path)) {
			try { return JSON.parse(readFileSync(path, "utf8")); } catch { /* Partial write; retry. */ }
		}
		await sleep(20);
	}
	assert.fail(`Fixture did not write ${path}`);
}
function fixture({ legacy = false, cwd = "/fixture", services = [], route, epic, head, generation, availability, registrationError } = {}) {
	const handlers = new Map(), tools = new Map(), connections = [], notices = [], nativeEvents = new Map(), registrations = [];
	let session = "first";
	const entries = [1, 2, 3].map(id => ({ id: String(id), timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" }));
	if (legacy) entries.push({ type: "custom", customType: "daily-driver-watch", data: { key: "legacy" } });
	const pi = { zod: { object: () => schema, string: () => schema },
		events: { on(name, fn) { nativeEvents.set(name, fn); } },
		on(name, fn) { handlers.set(name, [...(handlers.get(name) ?? []), fn]); },
		registerTool(tool) { tools.set(tool.name, tool); }, appendEntry() {}, sendMessage() {} };
	const ctx = { cwd, agent: { kind: "main", id: "owner" },
		sessionManager: { getSessionId: () => session, getSessionFile: () => "/fixture/session",
			getEntries: () => entries, getBranch: () => entries, isOwnedElsewhere: () => false },
		isIdle: () => true, hasPendingMessages: () => false,
		ui: { notify(message) { notices.push(message); } }, setTimeout() { throw new Error("unexpected timer"); }, clearTimer() {} };
	const deps = {
		availability: availability ?? {
			ensureAvailable: async () => "/fixture/rmb",
			waitForAvailability: async () => "/fixture/rmb",
			reportUnavailable() {},
		},
		async readPrHead() { return head; },
		async invokeRmbNative(_ctx, operation) {
			if (operation.owner_issue_generation) return { generation: generation(operation.owner_issue_generation.issue) };
			assert.ok(operation.owner_pr_find);
			return {};
		},
		async collectRmbServices() { return services; },
		async registerOwnedRmb(_ctx, _pi, request) {
			if (registrationError?.()) throw new Error(registrationError());
			registrations.push(request);
			return { inspection: { stopped: false }, refresh: false };
		},
		connectRmb(_ctx, signal) {
			const events = [];
			const trigger = event => { if (!signal.aborted) events.push(event); };
			connections.push({ signal, events, trigger });
			return trigger;
		},
		async inspectLegacyRmb() { return { ready: false, error: "Explicit legacy retirement is required" }; },
		async invokeRmb() { return { inspection: { stopped: false }, refresh: false }; },
	};
	const runtime = installRmbRuntime(pi, () => route ?? { describe: () => ({}) }, () => epic, deps);
	const fire = async (name, event = {}) => {
		let result;
		for (const fn of handlers.get(name) ?? []) result = await fn(event, ctx) ?? result;
		await new Promise(resolve => setImmediate(resolve));
		return result;
	};
	const call = signal => tools.get("daily_driver_watch").execute("inspect", { action: "rmb", key: "fixture",
		request: JSON.stringify({ responsibility: "ci", command: { op: "inspect" } }) }, signal, undefined, ctx);
	const status = () => tools.get("daily_driver_watch").execute("status", { action: "migration-status", key: "fixture" },
		undefined, undefined, ctx);
	const registerPr = worktree => runtime.registerPr(ctx, "https://github.com/example/project/pull/42", undefined, worktree);
	const taskOwner = worktree => runtime.taskOwner(ctx, undefined, { worktree });
	const register = (workflow = "pr", responsibility = "ci", authority = "observe",
		key = `${workflow}:github.com/example/project#42:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b9`) => tools.get("daily_driver_watch").execute("register", {
		action: "rmb", key,
		request: JSON.stringify({ responsibility, command: { op: "register", authority,
			plan: { next: "wait-ci", due: 2000000000000 } } }),
	}, undefined, undefined, ctx);
	return { fire, call, status, register, registerPr, taskOwner, connections, notices, nativeEvents, registrations,
		switchSession(value) { session = value; }, setCwd(value) { ctx.cwd = value; } };
}

{
	const f = fixture();
	await f.fire("session_start");
	assert.equal(f.connections.length, 1);
	assert.equal(f.connections[0].events.length, 1);
	assert.equal((await f.call()).isError, undefined);
	await f.fire("session_shutdown");
	assert.equal(f.connections[0].signal.aborted, true);
	const late = await f.call();
	assert.equal(late.isError, true);
	assert.equal(f.connections.length, 1, "a delayed request cannot reconnect after shutdown");
	f.switchSession("second");
	await f.fire("session_switch");
	assert.equal(f.connections.length, 2);
	assert.equal(f.connections[0].signal.aborted, true);
	const oldCount = f.connections[0].events.length;
	f.connections[0].trigger({ hints: [{ key: "stale" }] });
	await f.nativeEvents.get("daily-driver:rmb-result")({ sessionId: "first", hints: [{ key: "old" }] });
	assert.equal(f.connections[0].events.length, oldCount, "a stale callback cannot rearm the old session");
	assert.equal(f.connections[1].events.length, 1, "an old session hint cannot wake the new session");
	await f.nativeEvents.get("daily-driver:rmb-result")({ sessionId: "second", hints: [{ key: "current" }] });
	assert.deepEqual(f.connections[1].events.at(-1), { hints: [{ key: "current" }] });
}

{
	let failure = "Private obligation storage unavailable. The private database file check was denied. Inspect its ownership.";
	const f = fixture({ cwd: process.cwd(), registrationError: () => failure });
	const denied = await f.register();
	assert.equal(denied.isError, true);
	assert.match(denied.details.error, /database file check was denied/u);
	assert.equal(f.registrations.length, 0);
	failure = "Control, authority or evidence prevents this transition. Inspect controls and evidence.";
	const fenced = await f.register();
	assert.equal(fenced.isError, true);
	assert.match(fenced.details.error, /controls and evidence/u);
	assert.equal(f.registrations.length, 0);
	failure = null;
	assert.equal((await f.register()).isError, undefined);
	assert.equal(f.registrations.length, 1);
}

{
	let release;
	const shared = new Promise(resolve => { release = resolve; });
	let attempts = 0;
	const availability = {
		ensureAvailable() { attempts++; return shared; },
		waitForAvailability(signal) {
			return Promise.race([
				shared,
				new Promise((_, reject) => signal.addEventListener("abort", () => reject(new Error("cancelled")), { once: true })),
			]);
		},
		reportUnavailable() {},
	};
	const f = fixture({ availability });
	await f.fire("session_start");
	assert.equal(attempts, 1, "load starts one shared availability check");
	assert.equal(f.connections.length, 0, "startup does not await acquisition");
	const controller = new AbortController();
	const cancelled = f.call(controller.signal);
	controller.abort();
	assert.equal((await cancelled).isError, true, "request cancellation does not wait for acquisition");
	assert.equal(f.connections.length, 0);
	f.switchSession("second");
	await f.fire("session_switch");
	await f.fire("session_compact");
	await f.fire("message_end");
	release("/fixture/rmb");
	await new Promise(resolve => setImmediate(resolve));
	assert.equal(f.connections.length, 1, "stale waiters cannot create duplicate connections");
	assert.equal(f.connections[0].events.length, 1, "the current session resumes once");
	assert.deepEqual(f.notices, [], "cancelled stale waiters do not warn");
	await f.fire("session_shutdown");
	assert.equal(f.connections[0].signal.aborted, true);
}

{
	let release;
	const shared = new Promise(resolve => { release = resolve; });
	const availability = {
		ensureAvailable: () => shared,
		waitForAvailability: signal => Promise.race([
			shared,
			new Promise((_, reject) => signal.addEventListener("abort", () => reject(new Error("cancelled")), { once: true })),
		]),
		reportUnavailable() {},
	};
	const f = fixture({ availability });
	await f.fire("session_start");
	await f.fire("session_shutdown");
	release("/fixture/rmb");
	await new Promise(resolve => setImmediate(resolve));
	assert.equal(f.connections.length, 0, "shutdown cancels the waiter without reconnecting");
	assert.deepEqual(f.notices, []);
}

{
	const f = fixture({ legacy: true });
	await f.fire("session_start");
	assert.equal(f.connections.length, 0, "unverified legacy retirement cannot start a scheduler");
	assert.match(f.notices.join("\n"), /Explicit legacy retirement/u);
	assert.equal((await f.call()).isError, true);
}

{
	const f = fixture();
	const text = "DAILY_DRIVER_PR_LEGACY github.com/example/repo/42 1 token\nstale";
	const messages = [{ role: "custom", customType: "daily-driver.watch-wake", content: "stale" },
		{ role: "user", attribution: "agent", content: [{ type: "text", text }] },
		{ role: "user", attribution: "user", content: [{ type: "text", text }] },
		{ role: "user", content: "answer this" }];
	const filtered = await f.fire("context", { messages });
	assert.deepEqual(filtered.messages, [messages[2], messages[3]], "stale wakes cannot remove or impersonate user input");
}

{
	const root = mkdtempSync(join(tmpdir(), "rmb-legacy-service-"));
	try {
		const task = join(root, "task"), other = join(root, "other");
		for (const path of [task, other]) { mkdirSync(path); execFileSync("git", ["init", "--quiet", path]); }
		execFileSync("git", ["-C", task, "remote", "add", "origin", "https://github.com/example/project.git"]);
		execFileSync("git", ["-C", other, "remote", "add", "origin", "https://github.com/other/project.git"]);
		const f = fixture({ cwd: task, services: [
			{ name: "keep-current-42", status: "running", cwd: task },
			{ name: "keep-current-42", status: "running", cwd: other },
			{ name: "keep-current-99", status: "running", cwd: task },
			{ name: "ci-42-unknown", status: "running", cwd: join(root, "missing") },
		] });
		await f.fire("session_start");
		assert.equal((await f.register()).isError, undefined);
		assert.deepEqual(f.registrations[0].legacy_services, [
			{ name: "keep-current-42", state: "running", repositories: ["github.com/example/project"] },
			{ name: "keep-current-42", state: "running", repositories: ["github.com/other/project"] },
			{ name: "keep-current-99", state: "running", repositories: [] },
			{ name: "ci-42-unknown", state: "running", repositories: [null] },
		], "native service evidence retains matching and independent PR identities");
		assert.equal(f.registrations[0].legacy_common, join(task, ".git"));
		assert.equal(f.registrations[0].generation, null);

		const git = (...args) => execFileSync("git", ["-C", task, ...args]);
		git("symbolic-ref", "HEAD", "refs/heads/master");
		git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
			"commit", "--allow-empty", "-qm", "Fixture");
		const taskWorktree = join(root, "task-worktree");
		git("worktree", "add", "-b", "task", taskWorktree);
		const taskGit = (...args) => execFileSync("git", ["-C", taskWorktree, ...args]);
		taskGit("update-ref", "refs/remotes/origin/task", "HEAD");
		taskGit("branch", "--set-upstream-to=origin/task");
		const head = { number: 42, base: "example/project", repository: "example/project", ref: "task" };
		const route = { describe: () => ({ undertaking: { issue: 17 } }), ownsIssue: () => true };
		const config = { cwd: task, route, head, generation: issue => { assert.equal(issue, 17); return 3; } };
		const live = fixture(config);
		await live.registerPr();
		assert.equal(live.registrations[0].generation, 3);
		assert.equal(live.registrations[0].worktree, realpathSync(taskWorktree));
		assert.equal(live.registrations[0].branch, "task");
		for (const change of [{ ref: "unrelated" }, { repository: "other/project" }, { base: "other/project" }, { number: 43 }, null]) {
			const denied = fixture({ ...config, head: change && { ...head, ...change } });
			await assert.rejects(denied.registerPr(), /PR head does not match/u);
			assert.equal((await denied.register("pr", "currency", "clean-branch-update")).isError, true);
			assert.deepEqual(denied.registrations, []);
		}
		for (const [workflow, scope] of [["pr", "ci"], ["review-cycle", "review"], ["embark", "epic"]]) {
			let active = true;
			const epic = { status: "satisfied", target: { number: 42 } };
			const stopped = fixture({ ...config, route: { ...route, ownsIssue: () => active }, epic,
				generation() { active = false; epic.status = "stopped"; return 4; } });
			assert.match((await stopped.register(workflow, scope)).details.error, /ownership changed/u);
			assert.deepEqual(stopped.registrations, []);
		}
		git("remote", "set-url", "--push", "origin", "https://github.com/other/project.git");
		await assert.rejects(live.registerPr(), /push repository/u);
		assert.equal(live.registrations.length, 1);
	} finally { rmSync(root, { recursive: true, force: true }); }
}

{
	const root = mkdtempSync(join(tmpdir(), "rmb-task-worktree-"));
	try {
		const primary = join(root, "primary"), task = join(root, "task");
		mkdirSync(primary);
		const git = (cwd, ...args) => execFileSync("git", ["-C", cwd, ...args], { stdio: ["ignore", "pipe", "pipe"] });
		git(primary, "init", "--quiet");
		git(primary, "remote", "add", "origin", "https://github.com/example/project.git");
		git(primary, "symbolic-ref", "HEAD", "refs/heads/master");
		git(primary, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
			"commit", "--allow-empty", "-qm", "Fixture");
		git(primary, "worktree", "add", "-b", "task", task);
		git(task, "update-ref", "refs/remotes/origin/task", "HEAD");
		git(task, "branch", "--set-upstream-to=origin/task");
		const head = { number: 42, base: "example/project", repository: "example/project", ref: "task" };
		const route = { describe: () => ({ undertaking: { issue: 17 } }), ownsIssue: () => true };
		const config = { cwd: primary, route, head, generation: () => 3 };
		const canonicalTask = realpathSync(task);

		const live = fixture(config);
		await live.registerPr();
		assert.equal(live.registrations[0].worktree, canonicalTask,
			"automatic registration resolves the registered task branch while the session stays in the primary checkout");
		assert.equal(live.registrations[0].branch, "task");

		const explicit = fixture(config);
		await explicit.registerPr(task);
		assert.equal(explicit.registrations[0].worktree, canonicalTask, "an explicit task worktree selects the same owner");

		const clone = join(root, "clone"), cloneTask = join(root, "clone-task");
		mkdirSync(clone);
		git(clone, "init", "--quiet");
		git(clone, "remote", "add", "origin", "https://github.com/example/project.git");
		git(clone, "symbolic-ref", "HEAD", "refs/heads/master");
		git(clone, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
			"commit", "--allow-empty", "-qm", "Fixture");
		git(clone, "worktree", "add", "-b", "task", cloneTask);
		const foreign = fixture(config);
		await assert.rejects(foreign.registerPr(cloneTask), /is not a registered worktree of the session repository/u);
		assert.equal(foreign.registrations.length, 0, "a linked worktree from a separate clone cannot own the PR");

		const primaryHead = fixture({ ...config, head: { ...head, ref: "master" } });
		await assert.rejects(primaryHead.registerPr(primary), /is the primary checkout/u);
		await assert.rejects(primaryHead.registerPr(), /primary checkout/u);
		assert.equal(primaryHead.registrations.length, 0, "the primary checkout cannot own a task PR");

		const ownerCheck = fixture(config);
		assert.equal((await ownerCheck.taskOwner(task)).worktree, canonicalTask,
			"conflict owner verification accepts the registered task worktree while the session is in primary");
		await assert.rejects(ownerCheck.taskOwner(primary), /is the primary checkout/u);
		ownerCheck.setCwd(clone);
		await assert.rejects(ownerCheck.taskOwner(task), /not a registered worktree of the session repository/u,
			"an active route in another repository cannot authorize conflict publication");
		ownerCheck.setCwd(primary);

		const manual = fixture(config);
		const registered = await manual.register();
		assert.equal(registered.isError, undefined);
		assert.equal(manual.registrations[0].worktree, canonicalTask,
			"manual watch registration resolves the registered task branch without a session move");
		assert.equal(manual.registrations[0].branch, "task");
		const portKey = "pr:127.0.0.1:43123/example/project#42:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b9";
		const portQualified = fixture(config);
		assert.equal((await portQualified.register("pr", "ci", "observe", portKey)).isError, undefined,
			"a local or enterprise host with a port remains a valid PR obligation identity");
		assert.equal(portQualified.registrations[0].key, portKey);

		const wrong = fixture(config);
		await assert.rejects(wrong.registerPr(primary),
			/PR head does not match the task branch and repository: task worktree .* is on "master", but PR example\/project#42 head is "task"/u);
		assert.equal(wrong.registrations.length, 0, "an explicit primary worktree cannot own a task PR");

		git(task, "branch", "--unset-upstream");
		const observed = fixture(config);
		assert.equal((await observed.register()).isError, undefined,
			"observe registration needs the registered branch, not a clean-update push destination");
		assert.equal(observed.registrations[0].worktree, canonicalTask);
		const cleanUpdate = fixture(config);
		await assert.rejects(cleanUpdate.registerPr(), /has no matching push destination/u);

		rmSync(task, { recursive: true, force: true });
		const stale = fixture(config);
		await assert.rejects(stale.registerPr(), /Registered task worktree .* is unusable: Cannot resolve the registered worktree/u);
		git(primary, "worktree", "prune");
		const missing = fixture(config);
		await assert.rejects(missing.registerPr(), /no registered worktree has branch "task"/u);
		const missingManual = await missing.register();
		assert.equal(missingManual.isError, true);
		assert.match(missingManual.details.error, /no registered worktree has branch "task"/u);
		assert.deepEqual(missing.registrations, [], "a missing task worktree never falls back to the primary checkout");
	} finally { rmSync(root, { recursive: true, force: true }); }
}

for (const name of ["DAILY_DRIVER_PR_SUPERVISOR", "DAILY_DRIVER_PR_INBOX"]) {
	const previous = process.env[name];
	process.env[name] = "/disposable/legacy-supervisor.sqlite";
	try {
		const f = fixture();
		await f.fire("session_start");
		assert.equal(f.connections.length, 0, "obsolete configuration cannot start a scheduler");
		assert.match(f.notices.join("\n"), new RegExp(`Obsolete ${name}`, "u"));
		assert.match(f.notices.join("\n"), /remove the setting and restart Omp/u);
		assert.match(f.notices.join("\n"), /Do not transfer a live owner/u);
		assert.equal((await f.call()).isError, true, "obsolete configuration denies obligation requests");
		const status = await f.status();
		assert.equal(status.details.ready, false);
		assert.deepEqual(status.details.configuration, [name]);
		delete process.env[name];
		f.switchSession("after-removal");
		await f.fire("session_switch");
		assert.equal(f.connections.length, 1, "removing the setting and restarting the session restores Rust coverage");
		assert.equal((await f.call()).isError, undefined);
	} finally {
		if (previous === undefined) delete process.env[name]; else process.env[name] = previous;
	}
}

{
	const home = mkdtempSync(join(tmpdir(), "rmb-missing-binary-"));
	const variables = ["HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "DAILY_DRIVER_RMB"];
	const saved = Object.fromEntries(variables.map(name => [name, process.env[name]]));
	process.env.HOME = home;
	process.env.XDG_STATE_HOME = join(home, "state");
	process.env.XDG_CACHE_HOME = join(home, "cache");
	process.env.DAILY_DRIVER_RMB = join(home, "absent-rmb");
	try {
		const entries = [1, 2, 3].map(id => ({ id: `origin-${id}`, timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" }));
		const timers = [], notices = [], sent = [];
		const ctx = { cwd: home, agent: { kind: "main", id: "owner" },
			sessionManager: { getSessionId: () => "session", getSessionFile: () => join(home, "session.jsonl"),
				getEntries: () => entries, isOwnedElsewhere: () => false },
			isIdle: () => true, hasPendingMessages: () => false,
			setTimeout() { timers.push(true); return 1; }, clearTimer() {},
			ui: { notify(message, level) { notices.push([message, level]); } } };
		const pi = { appendEntry(type, data) { entries.push({ type: "custom", customType: type, data }); } };
		const trigger = connectRmb(ctx, new AbortController().signal, (...args) => sent.push(args), pi);
		await trigger({ resume: true });
		assert.equal(notices.length, 1);
		assert.equal(notices[0][1], "error");
		assert.match(notices[0][0], /Remembrancer unavailable: DAILY_DRIVER_RMB does not name an executable/u);
		assert.equal(timers.length, 0, "an unavailable binary must not arm a fallback timer");
		assert.equal(sent.length, 0, "an unavailable binary must not deliver a model wake");

		const key = "pr:github.com/example/project#42:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b9";
		const inspect = { action: "rmb", key, request: JSON.stringify({ responsibility: "ci", command: { op: "inspect" } }) };
		const register = { action: "rmb", key, request: JSON.stringify({ responsibility: "ci", command: {
			op: "register", authority: "observe", plan: { next: "wait-ci", due: 2000000000000 } } }) };
		await assert.rejects(invokeRmb(ctx, inspect, undefined, pi), /DAILY_DRIVER_RMB does not name an executable/u);
		await assert.rejects(invokeRmb(ctx, register, undefined, pi), /DAILY_DRIVER_RMB does not name an executable/u);
		assert.ok(entries.some(entry => entry.customType === "daily-driver:rmb-route"),
			"a failed registration still fences the legacy route");
		assert.equal(existsSync(join(home, "state", "daily-driver", "rmb")), false,
			"no scheduler process ran against durable state");
	} finally {
		for (const [name, value] of Object.entries(saved)) {
			if (value === undefined) delete process.env[name]; else process.env[name] = value;
		}
		rmSync(home, { recursive: true, force: true });
	}
}

{
	// Adapter exchange process groups clean up on completion, abort and timeout
	// without exposing child output.
	const root = mkdtempSync(join(tmpdir(), "rmb-exchange-group-"));
	const home = join(root, "home");
	mkdirSync(home);
	const node = process.execPath;
	const fakeRmb = join(root, "fake-rmb.mjs");
	const executable = join(root, "rmb");
	writeFileSync(fakeRmb, String.raw`import { readFileSync, writeFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { join } from "node:path";
let input = "";
for await (const chunk of process.stdin) input += chunk;
const mode = readFileSync(join(process.env.HOME, "mode"), "utf8").trim();
if (mode === "leak") {
  process.stderr.write("SENSITIVE_FIXTURE_SECRET\n");
  process.stdout.write("SENSITIVE_FIXTURE_SECRET\n");
  process.exit(3);
}
const child = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000000)"], {
  stdio: ["ignore", "inherit", "inherit"], env: { HOME: process.env.HOME },
});
writeFileSync(join(process.env.HOME, "pids-" + mode + ".json"), JSON.stringify({ rmb: process.pid, child: child.pid }));
if (mode === "child") {
  process.stdout.write(JSON.stringify({ version: 1, inspection: { stopped: false } }));
  process.exit(0);
}
setInterval(() => {}, 1000000);
`);
	writeFileSync(executable, `#!/bin/sh\nexec ${shellQuote(node)} ${shellQuote(fakeRmb)} "$@"\n`, { mode: 0o755 });
	const variables = ["HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "DAILY_DRIVER_RMB",
		"RMB_GITHUB_ENDPOINT", "GITHUB_API_URL", "GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN"];
	const saved = Object.fromEntries(variables.map(name => [name, process.env[name]]));
	try {
		process.env.HOME = home;
		process.env.XDG_STATE_HOME = join(home, "state");
		process.env.XDG_CACHE_HOME = join(home, "cache");
		process.env.DAILY_DRIVER_RMB = executable;
		for (const name of ["RMB_GITHUB_ENDPOINT", "GITHUB_API_URL", "GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN"]) {
			delete process.env[name];
		}
		const entries = [1, 2, 3].map(id => ({ id: `origin-${id}`,
			timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" }));
		const ctx = { cwd: home, agent: { kind: "main", id: "owner" },
			sessionManager: { getSessionId: () => "session", getSessionFile: () => join(home, "session.jsonl"),
				getEntries: () => entries, isOwnedElsewhere: () => false } };
		const params = { action: "rmb",
			key: "pr:github.com/example/project#42:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b9",
			request: JSON.stringify({ responsibility: "ci", command: { op: "inspect" } }) };

		writeFileSync(join(home, "mode"), "leak");
		await assert.rejects(invokeRmb(ctx, params, undefined, {}), error => {
			assert.equal(error.message, "rmb process failed");
			assert.ok(!error.message.includes("SENSITIVE_FIXTURE_SECRET"), "process output never reaches the error");
			return true;
		});

		writeFileSync(join(home, "mode"), "child");
		const before = Date.now();
		const reply = await invokeRmb(ctx, params, undefined, {});
		assert.deepEqual(reply, { version: 1, inspection: { stopped: false } });
		assert.ok(Date.now() - before < 4000, "a completed exchange does not wait for its lingering child");
		const completed = await waitForJson(join(home, "pids-child.json"));
		await waitForDeath([completed.rmb, completed.child], "completed exchange");

		writeFileSync(join(home, "mode"), "abort");
		const controller = new AbortController();
		const pending = invokeRmb(ctx, params, controller.signal, {});
		const aborted = await waitForJson(join(home, "pids-abort.json"));
		const rejected = assert.rejects(pending, /Omp agent changed or cancelled rmb request/u);
		controller.abort();
		await rejected;
		await waitForDeath([aborted.rmb, aborted.child], "aborted exchange");

		writeFileSync(join(home, "mode"), "timeout");
		const started = Date.now();
		await assert.rejects(invokeRmb(ctx, params, undefined, {}), /rmb process failed/u);
		assert.ok(Date.now() - started >= 4500, "timeout uses the exchange deadline");
		const timedOut = await waitForJson(join(home, "pids-timeout.json"));
		await waitForDeath([timedOut.rmb, timedOut.child], "timed-out exchange");
	} finally {
		for (const [name, value] of Object.entries(saved)) {
			if (value === undefined) delete process.env[name]; else process.env[name] = value;
		}
		rmSync(root, { recursive: true, force: true });
	}
}

{
	// Build the actual adapter peer; the fixture's GitHub endpoint is loopback only.
	const crate = fileURLToPath(new URL("../rmb/", import.meta.url));
	const target = join(crate, "target");
	execFileSync("cargo", ["build", "--locked", "--manifest-path", join(crate, "Cargo.toml"),
		"--target-dir", target, "--bin", "rmb"], { stdio: "inherit" });

	const root = mkdtempSync(join(tmpdir(), "rmb-idle-epic-"));
	const variables = ["HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "DAILY_DRIVER_RMB",
		"RMB_GITHUB_ENDPOINT", "RMB_GITHUB_TOKEN", "RMB_GITHUB_SCOPE", "GITHUB_API_URL",
		"GH_TOKEN", "GITHUB_TOKEN"];
	const saved = Object.fromEntries(variables.map(name => [name, process.env[name]]));
	const operations = [];
	let children = [];
	const page = nodes => ({ nodes, pageInfo: { hasNextPage: false, endCursor: null } });
	const server = createServer(async (req, res) => {
		let body = "";
		for await (const chunk of req) body += chunk;
		let reply;
		if (req.method === "GET" && req.url === "/repos/team/repo/issues/20") {
			reply = { number: 20, state: "open", state_reason: null,
				labels: [{ name: "epic" }], body: "Epic", updated_at: "2026-12-26T00:00:00Z" };
		} else if (req.method === "GET" && req.url.startsWith("/repos/team/repo/issues/20/comments")) {
			reply = [];
		} else if (req.method === "POST" && req.url === "/graphql") {
			const request = JSON.parse(body);
			operations.push(request.operationName);
			if (request.operationName === "RmbEpicChildren") {
				reply = { data: { repository: { issue: { subIssues: page(children) } } } };
			} else if (request.operationName === "RmbBatch") {
				const closing = request.query.includes("closedByPullRequestsReferences");
				const data = {};
				for (const [key, id] of Object.entries(request.variables)) {
					const match = /^id(\d+)$/u.exec(key);
					if (!match) continue;
					const blocked = id === "node-22" ? [{ number: 99, state: "OPEN" }] : [];
					data[`s${match[1]}`] = { id, ...(closing
						? { closedByPullRequestsReferences: page([]) }
						: { blockedBy: page(blocked) }) };
				}
				reply = { data };
			}
		}
		res.writeHead(reply ? 200 : 404, { "content-type": "application/json" });
		res.end(JSON.stringify(reply ?? { error: "unexpected fixture request" }));
	});
	await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
	const endpoint = `http://127.0.0.1:${server.address().port}/`;
	const authority = `127.0.0.1:${server.address().port}`;
	const run = "10f71fe6-5a67-4dca-8c9a-fc23d238e6b9";
	const key = number => `embark:${authority}/team/repo#${number}:run:${run}`;
	const node = (number, state) => ({ id: `node-${number}`, number, state,
		stateReason: state === "CLOSED" ? "COMPLETED" : null,
		repository: { nameWithOwner: "team/repo" },
		parent: { number: 20, repository: { nameWithOwner: "team/repo" } },
		labels: page([{ name: "task" }]) });
	try {
		delete process.env.GITHUB_API_URL;
		delete process.env.GH_TOKEN;
		delete process.env.GITHUB_TOKEN;
		process.env.DAILY_DRIVER_RMB = join(target, "debug", "rmb");
		process.env.RMB_GITHUB_ENDPOINT = endpoint;
		process.env.RMB_GITHUB_TOKEN = "local-only-token";
		process.env.RMB_GITHUB_SCOPE = "idle-epic-fixture";
		for (const graph of ["empty", "inactive", "runnable"]) {
			for (const manager of graph === "runnable" ? ["free", "full"] : ["absent", "without-capacity"]) {
				const home = join(root, `${graph}-${manager}`);
				mkdirSync(home);
				process.env.HOME = home;
				process.env.XDG_STATE_HOME = join(home, "state");
				process.env.XDG_CACHE_HOME = join(home, "cache");
				children = graph === "empty" ? [] : graph === "runnable" ? [node(23, "OPEN")]
					: [node(21, "CLOSED"), node(22, "OPEN"), node(23, "OPEN")];
				const entries = [1, 2, 3].map(id => ({ id: `origin-${id}`,
					timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" }));
				const notices = [], sent = [], timers = [];
				let collections = 0;
				const session = { getSessionId: () => "session",
					inspectAsyncJob() { throw new Error("unbound children must not inspect jobs"); } };
				if (manager !== "absent") session.asyncJobManager = {
					...(manager === "free" || manager === "full" ? { atCapacity: manager === "full" } : {}),
					getJob() { throw new Error("unbound children must not retrieve jobs"); },
				};
				const api = {
					pi: { AgentRegistry: { global: () => ({ list() { collections++; return [{ session }]; } }) } },
					appendEntry(customType, data) { entries.push({ type: "custom", customType, data }); },
				};
				const ctx = { cwd: home, agent: { kind: "main", id: "owner" },
					sessionManager: { getSessionId: () => "session", getSessionFile: () => join(home, "session.jsonl"),
						getEntries: () => entries, isOwnedElsewhere: () => false },
					isIdle: () => true, hasPendingMessages: () => false,
					setTimeout(_callback, delay) { timers.push(delay); return timers.length; }, clearTimer() {},
					ui: { notify(message, level) { notices.push([message, level]); } } };
				const controller = new AbortController();
				const command = async (number, responsibility, value) => {
					const reply = await invokeRmb(ctx, { action: "rmb", key: key(number),
						request: JSON.stringify({ responsibility, command: value }) }, controller.signal, api);
					assert.ok(!reply.error, JSON.stringify(reply));
					return reply.inspection;
				};
				await command(20, "epic", { op: "register", authority: "observe", plan: { next: "examine", due: 1 } });
				if (graph === "inactive") {
					await command(23, "child", { op: "register", authority: "observe",
						plan: { next: "wait-dependency", due: 9999999999999 } });
					const child = await command(23, "child", { op: "inspect" });
					await command(23, "child", { op: "hold", revision: child.record.revision, scope: "child" });
				}
				const before = Date.now();
				const trigger = connectRmb(ctx, controller.signal, (...args) => sent.push(args), api);
				await trigger({ resume: true });
				const view = await command(20, "epic", { op: "inspect" });
				assert.ok(collections > 0, `${graph}/${manager}: native jobs must be collected`);
				assert.ok(view.record.last_success, `${graph}/${manager}: initial examination must succeed`);
				assert.equal(view.record.failure, null, `${graph}/${manager}: no coverage failure`);
				assert.equal(view.record.discharged, null, `${graph}/${manager}: epic remains open`);
				assert.equal(timers.length, 1, `${graph}/${manager}: one native timer`);
				assert.ok(timers[0] > 0 && timers[0] <= 600000, `${graph}/${manager}: normal epic deadline`);
				assert.ok(view.record.last_success >= before, `${graph}/${manager}: fresh examination`);
				assert.deepEqual(notices, [], `${graph}/${manager}: no UI warning`);
				if (manager === "free") {
					assert.equal(sent.length, 1, "boolean free delivers one Remembrance");
					assert.match(JSON.stringify(sent), /#23/u);
				} else {
					assert.deepEqual(sent, [], `${graph}/${manager}: no Remembrance`);
				}
				if (graph === "runnable" && manager === "full") {
					const child = await command(23, "child", { op: "inspect" });
					await command(23, "child", { op: "assign", revision: child.record.revision, job_id: "run-2" });
					const worker = { id: "worker", status: "running", lastActivity: Date.now() - 610000,
						history: { rootSessionId: "other" } };
					api.pi.AgentRegistry.global = () => ({ list: () => [{ session }, worker] });
					session.inspectAsyncJob = id => id === "run-2";
					session.asyncJobManager.getJob = id => ({ id, type: "task", status: "running",
						startTime: worker.lastActivity - 1000, agentId: worker.id });
					let owned = [];
					session.asyncJobManager.getRunningJobs = ({ ownerId }) => {
						assert.equal(ownerId, worker.id);
						return owned;
					};
					await trigger({ resume: true });
					assert.deepEqual(sent, [], "unrelated registry activity cannot trigger recovery");
					worker.history.rootSessionId = "session";
					owned = [{ id: "vm-build" }];
					await trigger({ resume: true });
					assert.deepEqual(sent, [], "a long build still covers the child");
					owned = [];
					await trigger({ resume: true });
					assert.equal(sent.length, 1, "quiet worker wakes the coordinator despite full capacity");
					assert.match(JSON.stringify(sent), /#23 quiet/u);
				}
				controller.abort();
			}
		}
		assert.ok(operations.includes("RmbEpicChildren"), "the real Rust examination read the fixture graph");
		assert.ok(operations.includes("RmbBatch"), "inactive children received graph examinations");
	} finally {
		await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
		for (const [name, value] of Object.entries(saved)) {
			if (value === undefined) delete process.env[name]; else process.env[name] = value;
		}
		rmSync(root, { recursive: true, force: true });
	}
}

{
	// Real Omp adapter to Rust with delegated GitHub CLI reads: isolated HOME,
	// PATH and state; fixture gh refuses token export and uses no network.
	const crate = fileURLToPath(new URL("../rmb/", import.meta.url));
	const target = join(crate, "target");
	execFileSync("cargo", ["build", "--locked", "--manifest-path", join(crate, "Cargo.toml"),
		"--target-dir", target, "--bin", "rmb"], { stdio: "inherit" });
	const binary = join(target, "debug", "rmb");
	const root = mkdtempSync(join(tmpdir(), "rmb-delegated-"));
	const bin = join(root, "bin");
	mkdirSync(bin);
	const node = process.execPath;
	const fixtureScript = join(root, "gh-fixture.mjs");
	const executable = join(bin, "gh");
	writeFileSync(fixtureScript, String.raw`import { appendFileSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { join } from "node:path";

const home = process.env.HOME;
function refuse(reason) {
  if (home) {
    try { appendFileSync(join(home, ".gh-fixture-log.jsonl"), JSON.stringify({ refused: reason }) + "\n"); } catch {}
  }
  process.stderr.write("fixture gh refused this invocation\n");
  process.exit(4);
}
if (!home) refuse("missing-home");
const tokenNames = ["RMB_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"];
for (const name of tokenNames) {
  if (process.env[name] !== undefined) refuse("token-environment");
}
const brokerEndpoints = {
  GITHUB_ORG_CREDENTIAL_URL: "http://127.0.0.1:9/fixture-org",
  GITHUB_PERSONAL_CREDENTIAL_URL: "http://127.0.0.1:9/fixture-personal",
};
for (const [name, expected] of Object.entries(brokerEndpoints)) {
  if (process.env[name] !== expected) refuse("broker-endpoint-environment");
}
const args = process.argv.slice(2);
if (args.length === 0 || args[0] !== "api") refuse("token-export-or-unsupported-command");
let hostname = null;
let method = "GET";
let include = false;
let input = null;
const headers = [];
const positional = [];
for (let i = 1; i < args.length; i++) {
  const arg = args[i];
  if (arg === "--hostname") hostname = args[++i];
  else if (arg.indexOf("--hostname=") === 0) hostname = arg.slice("--hostname=".length);
  else if (arg === "--include" || arg === "-i") include = true;
  else if (arg === "--method" || arg === "-X") method = args[++i];
  else if (arg.indexOf("--method=") === 0) method = arg.slice("--method=".length);
  else if (arg === "--header" || arg === "-H") headers.push(args[++i] || "");
  else if (arg.indexOf("--header=") === 0) headers.push(arg.slice("--header=".length));
  else if (arg === "--input") input = args[++i];
  else if (arg.indexOf("--input=") === 0) input = arg.slice("--input=".length);
  else if (arg.charAt(0) === "-") refuse("unsupported-option");
  else positional.push(arg);
}
if (hostname !== "github.com") refuse("unsupported-host");
if (!include) refuse("missing-include");
const verb = String(method || "").toUpperCase();
if (verb !== "GET" && verb !== "POST") refuse("unsupported-method");
const headerNames = [];
for (const header of headers) {
  const name = header.split(":", 1)[0].trim().toLowerCase();
  headerNames.push(name);
  if (name === "authorization" || name === "proxy-authorization") refuse("credential-header");
}
const endpoint = positional[0];
if (!endpoint) refuse("missing-endpoint");
const graphql = endpoint.replace(/^\/+/u, "") === "graphql";
if (graphql && verb !== "POST") refuse("graphql-method");
if (!graphql && verb === "POST") refuse("post-non-graphql");
if (graphql && input !== "-") refuse("graphql-input");
let body = null;
if (graphql) {
  let text = "";
  for await (const chunk of process.stdin) text += chunk;
  try { body = JSON.parse(text); } catch { refuse("invalid-graphql-json"); }
  if (!body || typeof body !== "object" || typeof body.query !== "string" || typeof body.operationName !== "string") {
    refuse("invalid-graphql-body");
  }
}
let mode = "complete";
try { mode = JSON.parse(readFileSync(join(home, ".gh-fixture.json"), "utf8")).mode; }
catch { refuse("missing-scenario"); }
const url = new URL(graphql ? "graphql" : endpoint.replace(/^\/+/u, ""), "https://api.github.com/");
const pathName = url.pathname.replace(/^\/+/u, "");
appendFileSync(join(home, ".gh-fixture-log.jsonl"), JSON.stringify({
  method: verb, endpoint: pathName, hostname: hostname, include: include, headers: headerNames,
  operationName: body ? body.operationName : null,
  after: body && body.variables ? body.variables.after : null, mode: mode,
}) + "\n");
if (mode === "block") {
  const child = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000000)"], {
    stdio: ["ignore", "inherit", "inherit"], env: { HOME: home, PATH: process.env.PATH || "" },
  });
  const pidFile = join(home, ".gh-fixture-block.json");
  writeFileSync(pidFile + ".tmp", JSON.stringify({ rmb: process.ppid, gh: process.pid, child: child.pid }));
  renameSync(pidFile + ".tmp", pidFile);
  setInterval(() => {}, 1000000);
  await new Promise(() => {});
}
function emit(status, reason, reply) {
  const head = "HTTP/2.0 " + status + " " + reason + "\ncontent-type: application/json\r\n\r\n";
  process.stdout.write(head + JSON.stringify(reply));
  process.exit(0);
}
function page(nodes, hasNext, cursor) {
  return { nodes: nodes, pageInfo: { hasNextPage: hasNext === true, endCursor: cursor === undefined ? null : cursor } };
}
function child(number) {
  return {
    id: "node-" + number, number: number, state: "OPEN", stateReason: null,
    repository: { nameWithOwner: "team/repo" },
    parent: { number: 20, repository: { nameWithOwner: "team/repo" } },
    labels: page([{ name: "task" }], false, null),
  };
}
if (verb === "GET") {
  if (pathName === "repos/team/repo/issues/20") {
    emit(200, "OK", { number: 20, state: "open", state_reason: null,
      labels: [{ name: "epic" }], body: "Epic", updated_at: "2026-12-26T00:00:00Z" });
  }
  if (pathName === "repos/team/repo/issues/20/comments") emit(200, "OK", []);
  emit(404, "Not Found", { message: "unexpected fixture REST endpoint", endpoint: pathName });
}
if (verb === "POST" && graphql) {
  if (body.operationName === "RmbEpicChildren") {
    const after = body.variables ? body.variables.after : null;
    if (mode === "membership-failure" && after === "sub-1") {
      emit(200, "OK", { data: null, errors: [{ message: "fixture membership failed" }] });
    }
    if (after === null || after === undefined) {
      emit(200, "OK", { data: { repository: { issue: { subIssues: page([child(21), child(22)], true, "sub-1") } } } });
    }
    if (after === "sub-1") {
      emit(200, "OK", { data: { repository: { issue: { subIssues: page([child(23)], false, null) } } } });
    }
    emit(200, "OK", { errors: [{ message: "unexpected fixture membership cursor" }] });
  }
  if (body.operationName === "RmbBatch") {
    const closing = body.query.indexOf("closedByPullRequestsReferences") >= 0;
    const variables = body.variables || {};
    const data = {};
    for (const key of Object.keys(variables)) {
      const match = /^id(\d+)$/u.exec(key);
      if (!match) continue;
      const id = variables[key];
      data["s" + match[1]] = closing
        ? { id: id, closedByPullRequestsReferences: page([], false, null) }
        : { id: id, blockedBy: page([], false, null) };
    }
    emit(200, "OK", { data: data });
  }
  emit(200, "OK", { errors: [{ message: "unexpected fixture GraphQL operation" }] });
}
emit(404, "Not Found", { message: "unexpected fixture request" });
`);
	writeFileSync(executable, `#!/bin/sh\nexec ${shellQuote(node)} ${shellQuote(fixtureScript)} "$@"\n`, { mode: 0o755 });
	const variables = ["HOME", "PATH", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "GH_CONFIG_DIR",
		"DAILY_DRIVER_RMB", "RMB_GITHUB_ENDPOINT", "RMB_GITHUB_TOKEN", "RMB_GITHUB_SCOPE",
		"RMB_GITHUB_TIMEOUT_MS", "GITHUB_API_URL", "GH_TOKEN", "GITHUB_TOKEN",
		"GITHUB_ORG_CREDENTIAL_URL", "GITHUB_PERSONAL_CREDENTIAL_URL"];
	const saved = Object.fromEntries(variables.map(name => [name, process.env[name]]));
	const run = "10f71fe6-5a67-4dca-8c9a-fc23d238e6b9";
	const key = number => `embark:github.com/team/repo#${number}:run:${run}`;
	const activate = home => {
		process.env.HOME = home;
		process.env.PATH = bin;
		process.env.XDG_STATE_HOME = join(home, "state");
		process.env.XDG_CACHE_HOME = join(home, "cache");
		process.env.XDG_CONFIG_HOME = join(home, "config");
		process.env.GH_CONFIG_DIR = join(home, "gh-config");
		process.env.GITHUB_ORG_CREDENTIAL_URL = "http://127.0.0.1:9/fixture-org";
		process.env.GITHUB_PERSONAL_CREDENTIAL_URL = "http://127.0.0.1:9/fixture-personal";
		process.env.DAILY_DRIVER_RMB = binary;
		for (const name of ["RMB_GITHUB_ENDPOINT", "RMB_GITHUB_TOKEN", "RMB_GITHUB_SCOPE",
			"RMB_GITHUB_TIMEOUT_MS", "GITHUB_API_URL", "GH_TOKEN", "GITHUB_TOKEN"]) delete process.env[name];
	};
	const makeHome = name => { const home = join(root, name); mkdirSync(home); return home; };
	const writeMode = (home, mode) => writeFileSync(join(home, ".gh-fixture.json"), JSON.stringify({ mode }));
	const readLog = home => {
		const path = join(home, ".gh-fixture-log.jsonl");
		if (!existsSync(path)) return [];
		return readFileSync(path, "utf8").trim().split("\n").filter(Boolean).map(line => JSON.parse(line));
	};
	const originEntries = () => [1, 2, 3].map(id => ({ id: `origin-${id}`,
		timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" }));
	const jobRow = { id: "job-21", status: "running", startTime: 100, endTime: null,
		agentId: "worker-21", ownerId: null, type: "task", label: "worker-21", resultText: null, errorText: null };
	const makeSession = (jobs = new Map(), availableSlots) => {
		const manager = { getJob(id) { return jobs.get(id); } };
		if (availableSlots !== undefined) manager.availableSlots = availableSlots;
		return { getSessionId: () => "session", inspectAsyncJob(id) { return jobs.has(id); },
			asyncJobManager: manager };
	};
	const makeApi = (entries, session) => ({
		pi: { AgentRegistry: { global: () => ({ list() { return [{ session }]; } }) } },
		appendEntry(customType, data) { entries.push({ type: "custom", customType, data }); },
	});
	const makeCtx = (home, entries, notices, timers) => ({
		cwd: home, agent: { kind: "main", id: "owner" },
		sessionManager: { getSessionId: () => "session", getSessionFile: () => join(home, "session.jsonl"),
			getEntries: () => entries, getBranch: () => entries, isOwnedElsewhere: () => false },
		isIdle: () => true, hasPendingMessages: () => false,
		setTimeout(_callback, delay) { timers.push(delay); return timers.length; }, clearTimer() {},
		ui: { notify(message, level) { notices.push([message, level]); } },
	});
	const command = (ctx, api, signal, number, responsibility, value) => invokeRmb(ctx, {
		action: "rmb", key: key(number), request: JSON.stringify({ responsibility, command: value }),
	}, signal, api);
	const registration = { op: "register", authority: "observe", plan: { next: "examine", due: 1 } };
	try {
		activate(makeHome("complete"));
		writeMode(process.env.HOME, "complete");
		{
			const home = process.env.HOME;
			const entries = originEntries(), notices = [], sent = [], timers = [];
			const session = makeSession(new Map([["job-21", jobRow]]), 2);
			const api = makeApi(entries, session);
			const ctx = makeCtx(home, entries, notices, timers);
			const controller = new AbortController();
			const registered = await command(ctx, api, controller.signal, 20, "epic", registration);
			assert.equal(registered.error, undefined, JSON.stringify(registered));
			const trigger = connectRmb(ctx, controller.signal, (...args) => sent.push(args), api);
			await trigger({ resume: true });
			const epic = (await command(ctx, api, controller.signal, 20, "epic", { op: "inspect" })).inspection;
			assert.ok(epic.record.last_success, "delegated examination succeeds");
			assert.equal(epic.record.failure, null);
			assert.equal(epic.record.discharged, null);
			assert.deepEqual(notices, [], "complete evidence produces no coverage warning");
			assert.equal(sent.length, 1, "one coordinator Remembrance for runnable unassigned children");
			assert.equal(timers.length, 1, "one native timer");
			assert.ok(timers[0] > 0 && timers[0] <= 600000);
			const child = (await command(ctx, api, controller.signal, 21, "child", { op: "inspect" })).inspection;
			assert.equal(child.run.run, run, "child inspection stays in the original run");
			assert.equal(child.run.subject, 21);
			assert.equal(child.record.epic, 20);
			assert.ok(child.record.last_success);
			assert.equal(child.record.failure, null);
			assert.equal(child.record.worker_job, undefined, "unassigned child has no worker binding");
			const assigned = (await command(ctx, api, controller.signal, 21, "child", {
				op: "assign", revision: child.record.revision, job_id: "job-21",
			})).inspection;
			assert.equal(assigned.record.worker_job, "job-21", "assignment uses the returned revision");
			const bound = (await command(ctx, api, controller.signal, 21, "child", { op: "inspect" })).inspection;
			assert.equal(bound.record.worker_job, "job-21", "child binding persists");
			const log = readLog(home);
			assert.ok(log.length > 0 && log.every(entry => !entry.refused), JSON.stringify(log));
			assert.ok(log.every(entry => entry.hostname === "github.com" && entry.include === true));
			assert.ok(log.every(entry => entry.method === "GET" ||
				(entry.method === "POST" && entry.endpoint === "graphql")), JSON.stringify(log));
			assert.ok(log.every(entry => !entry.headers.includes("authorization")));
			const membership = log.filter(entry => entry.operationName === "RmbEpicChildren");
			assert.equal(membership.length, 2, "epic membership paginates");
			assert.deepEqual(membership.map(entry => entry.after), [null, "sub-1"]);
			assert.ok(log.filter(entry => entry.operationName === "RmbBatch").length >= 2,
				"blockers and closing PRs use batched GraphQL");
			assert.ok(log.some(entry => entry.method === "GET" && entry.endpoint === "repos/team/repo/issues/20"));
			assert.ok(log.some(entry => entry.method === "GET" && entry.endpoint === "repos/team/repo/issues/20/comments"));
			controller.abort();
		}

		activate(makeHome("missing-capacity"));
		writeMode(process.env.HOME, "complete");
		{
			const home = process.env.HOME;
			const entries = originEntries(), notices = [], sent = [], timers = [];
			const api = makeApi(entries, makeSession(new Map()));
			const ctx = makeCtx(home, entries, notices, timers);
			const controller = new AbortController();
			assert.equal((await command(ctx, api, controller.signal, 20, "epic", registration)).error, undefined);
			const trigger = connectRmb(ctx, controller.signal, (...args) => sent.push(args), api);
			await trigger({ resume: true });
			const epic = (await command(ctx, api, controller.signal, 20, "epic", { op: "inspect" })).inspection;
			assert.equal(epic.record.last_success, null, "missing capacity does not advance last success");
			assert.equal(epic.record.failure[0], "incomplete", "missing capacity retains its incomplete verdict");
			assert.equal(epic.coverage, "failed");
			assert.ok(notices.some(([message, level]) =>
				level === "warning" && /native worker capacity unavailable/u.test(message)), JSON.stringify(notices));
			assert.deepEqual(sent, [], "unknown capacity never intones dispatch");
			const child = (await command(ctx, api, controller.signal, 21, "child", { op: "inspect" })).inspection;
			assert.equal(child.record.last_success, null);
			assert.equal(child.record.failure[0], "incomplete");
			assert.ok(readLog(home).some(entry => entry.operationName === "RmbEpicChildren"));
			controller.abort();
		}

		activate(makeHome("membership-failure"));
		writeMode(process.env.HOME, "membership-failure");
		{
			const home = process.env.HOME;
			const entries = originEntries(), notices = [], sent = [], timers = [];
			const api = makeApi(entries, makeSession(new Map(), 2));
			const ctx = makeCtx(home, entries, notices, timers);
			const controller = new AbortController();
			assert.equal((await command(ctx, api, controller.signal, 20, "epic", registration)).error, undefined);
			const trigger = connectRmb(ctx, controller.signal, (...args) => sent.push(args), api);
			await trigger({ resume: true });
			const epic = (await command(ctx, api, controller.signal, 20, "epic", { op: "inspect" })).inspection;
			assert.equal(epic.record.last_success, null, "failed membership never advances last success");
			assert.equal(epic.record.failure[0], "incomplete");
			assert.ok(notices.some(([message, level]) =>
				level === "warning" && /examination coverage unavailable/u.test(message)), JSON.stringify(notices));
			assert.deepEqual(sent, []);
			const missing = await command(ctx, api, controller.signal, 21, "child", { op: "inspect" });
			assert.equal(missing.error, "Obligation not found for this agent", "failed membership fabricates no child");
			const log = readLog(home);
			const membership = log.filter(entry => entry.operationName === "RmbEpicChildren");
			assert.equal(membership.length, 2, "partial first page followed by failed second page");
			assert.deepEqual(membership.map(entry => entry.after), [null, "sub-1"]);
			assert.equal(log.filter(entry => entry.operationName === "RmbBatch").length, 0,
				"failed membership gathers no child coverage facts");
			assert.ok(log.every(entry => !entry.refused), JSON.stringify(log));
			controller.abort();
		}

		activate(makeHome("abort"));
		writeMode(process.env.HOME, "block");
		{
			const home = process.env.HOME;
			const entries = originEntries(), notices = [], timers = [];
			const api = makeApi(entries, makeSession(new Map(), 2));
			const ctx = makeCtx(home, entries, notices, timers);
			const controller = new AbortController();
			const pending = invokeRmb(ctx, { action: "rmb", key: key(20),
				request: JSON.stringify({ examine: { subjects: [
					{ variant: "issue-status", repository: "team/repo", number: 20, revision: 1 },
				] } }) }, controller.signal, api);
			const pids = await waitForJson(join(home, ".gh-fixture-block.json"));
			assert.ok(pids.rmb > 0 && pids.gh > 0 && pids.child > 0, JSON.stringify(pids));
			const rejected = assert.rejects(pending, /Omp agent changed or cancelled rmb request/u);
			controller.abort();
			await rejected;
			await waitForDeath([pids.rmb, pids.gh, pids.child], "Omp abort");
			const log = readLog(home);
			assert.ok(log.length > 0 && log.every(entry => !entry.refused), JSON.stringify(log));
		}
	} finally {
		for (const [name, value] of Object.entries(saved)) {
			if (value === undefined) delete process.env[name]; else process.env[name] = value;
		}
		rmSync(root, { recursive: true, force: true });
	}
}

console.log("Remembrancer lifecycle fences shutdown, navigation and unverified legacy work.");
