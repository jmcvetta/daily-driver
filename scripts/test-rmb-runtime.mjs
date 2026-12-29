import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { connectRmb, invokeRmb } from "../extensions/rmb.mjs";
import { installRmbRuntime } from "../extensions/rmb-runtime.mjs";

const schema = { optional() { return this; }, describe() { return this; } };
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
	const registerPr = () => runtime.registerPr(ctx, "https://github.com/example/project/pull/42");
	const register = (workflow = "pr", responsibility = "ci", authority = "observe") => tools.get("daily_driver_watch").execute("register", {
		action: "rmb", key: `${workflow}:github.com/example/project#42:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b9`,
		request: JSON.stringify({ responsibility, command: { op: "register", authority,
			plan: { next: "wait-ci", due: 2000000000000 } } }),
	}, undefined, undefined, ctx);
	return { fire, call, status, register, registerPr, connections, notices, nativeEvents, registrations, switchSession(value) { session = value; } };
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
		git("symbolic-ref", "HEAD", "refs/heads/task");
		git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
			"commit", "--allow-empty", "-qm", "Fixture");
		git("update-ref", "refs/remotes/origin/task", "HEAD");
		git("branch", "--set-upstream-to=origin/task");
		const head = { number: 42, base: "example/project", repository: "example/project", ref: "task" };
		const route = { describe: () => ({ undertaking: { issue: 17 } }), ownsIssue: () => true };
		const config = { cwd: task, route, head, generation: issue => { assert.equal(issue, 17); return 3; } };
		const live = fixture(config);
		await live.registerPr();
		assert.equal(live.registrations[0].generation, 3);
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

console.log("Remembrancer lifecycle fences shutdown, navigation and unverified legacy work.");
