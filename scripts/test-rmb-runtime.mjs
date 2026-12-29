import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { installRmbRuntime } from "../extensions/rmb-runtime.mjs";

const schema = { optional() { return this; }, describe() { return this; } };
function fixture({ legacy = false, cwd = "/fixture", services = [] } = {}) {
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
		async collectRmbServices() { return services; },
		async registerOwnedRmb(_ctx, _pi, request) {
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
	installRmbRuntime(pi, () => ({ describe: () => ({}) }), () => null, deps);
	const fire = async (name, event = {}) => {
		let result;
		for (const fn of handlers.get(name) ?? []) result = await fn(event, ctx) ?? result;
		return result;
	};
	const call = () => tools.get("daily_driver_watch").execute("inspect", { action: "rmb", key: "fixture",
		request: JSON.stringify({ responsibility: "ci", command: { op: "inspect" } }) }, undefined, undefined, ctx);
	const register = () => tools.get("daily_driver_watch").execute("register", {
		action: "rmb", key: "pr:github.com/example/project#42:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b9",
		request: JSON.stringify({ responsibility: "ci", command: { op: "register", authority: "observe",
			plan: { next: "wait-ci", due: 2000000000000 } } }),
	}, undefined, undefined, ctx);
	return { fire, call, register, connections, notices, nativeEvents, registrations, switchSession(value) { session = value; } };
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
	} finally { rmSync(root, { recursive: true, force: true }); }
}

console.log("Remembrancer lifecycle fences shutdown, navigation and unverified legacy work.");
