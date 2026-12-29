import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { createHash } from "node:crypto";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { inspectLegacyRmb, invokeRmb } from "../extensions/rmb.mjs";
import { installRmbRuntime } from "../extensions/rmb-runtime.mjs";

const root = mkdtempSync(join(tmpdir(), "rmb-cutover-"));
const executable = process.env.DAILY_DRIVER_RMB ?? resolve("rmb/target/debug/rmb");
const variables = ["HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "DAILY_DRIVER_RMB",
	"DAILY_DRIVER_PR_SUPERVISOR", "DAILY_DRIVER_PR_INBOX", "GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN"];
const previous = Object.fromEntries(variables.map(name => [name, process.env[name]]));
for (const name of ["DAILY_DRIVER_PR_SUPERVISOR", "DAILY_DRIVER_PR_INBOX", "GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN"]) delete process.env[name];
const registrationId = "10f71fe6-5a67-4dca-8c9a-fc23d238e6b9";
const key = "pr:fixture.example/team/repo#42";

async function scenario(name, { stopped = true, services = [], serviceResult = [], pending = false } = {}) {
	const home = join(root, name);
	const repo = join(home, "repo");
	mkdirSync(repo, { recursive: true });
	execFileSync("git", ["init", "--quiet", repo]);
	process.env.HOME = home;
	process.env.XDG_STATE_HOME = join(home, "state");
	process.env.XDG_CACHE_HOME = join(home, "cache");
	process.env.DAILY_DRIVER_RMB = executable;
	const sessionId = `session-${name}`;
	const origin = [1, 2, 3].map(id => ({ id: `origin-${id}`, timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" }));
	const state = { workflow: "pr", host: "fixture.example", repository: "team/repo", number: 42,
		ownerIssue: 42, branch: "task", worktree: repo, nextAction: "Read current evidence",
		authorityRefs: [], holds: [], workers: [], services, observations: [] };
	const base = { schema: 1, key, sessionId, registrationId, revision: 1, lifecycle: "active",
		deadline: 1, delaySeconds: 120, pending: false, lastDeliveryTime: null, lastDeliveryError: null, state };
	const watch = data => ({ type: "custom", customType: "daily-driver-watch", id: `entry-${data.revision}`,
		timestamp: `2026-01-01T00:00:0${data.revision + 3}Z`, data });
	const entries = [...origin, watch(base)];
	if (stopped) entries.push(watch({ ...base, revision: 2, lifecycle: "stopped", stopCause: "control" }));
	const manager = { getSessionId: () => sessionId, getSessionFile: () => join(home, "session.jsonl"),
		getEntries: () => entries, getBranch: () => entries, isOwnedElsewhere: () => false };
	const ctx = { cwd: repo, agent: { kind: "main", id: `agent-${name}` }, sessionManager: manager,
		isIdle: () => true, hasPendingMessages: () => pending };
	const api = { appendEntry(customType, data) { entries.push({ type: "custom", customType, data,
		id: `entry-${entries.length}`, timestamp: "2026-01-01T00:00:10Z" }); } };
	const signal = new AbortController().signal;
	const legacy = entries.filter(entry => entry.customType === "daily-driver-watch");
	const result = await inspectLegacyRmb(ctx, api, legacy, signal, { readServices: async () => serviceResult });
	return { result, ctx, api, signal, sessionId, repo };
}

try {
	const success = await scenario("stopped");
	assert.equal(success.result.ready, true, JSON.stringify(success.result));
	assert.equal(success.result.migrations[0].status, "stopped");
	const inspected = await invokeRmb(success.ctx, { action: "rmb", key: `${key}:run:${registrationId}`,
		request: JSON.stringify({ responsibility: "currency", command: { op: "inspect" } }) }, success.signal, success.api);
	assert.equal(inspected.inspection.stopped, true, "migration never revives the explicit stop");

	const active = await scenario("active", { stopped: false });
	assert.equal(active.result.ready, true, "an exact reservation leaves unrelated work eligible");
	assert.equal(active.result.migrations[0].status, "prepared");
	assert.match(active.result.migrations[0].recovery, /explicit control action/iu);
	const register = async (ctx, api, signal, run) => invokeRmb(ctx, { action: "rmb", key: run,
		request: JSON.stringify({ responsibility: "ci", command: { op: "register", authority: "observe",
			plan: { next: "wait-ci", due: 2000000000000 } } }) }, signal, api);
	const same = await register(active.ctx, active.api, active.signal,
		`${key}:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b8`);
	assert.ok(same.error, "a reserved subject cannot acquire a competing Rust run");
	const other = await register(active.ctx, active.api, active.signal,
		"pr:fixture.example/team/repo#43:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b7");
	assert.ok(other.inspection, "an independent PR remains eligible");

	// Exercise the actual Omp tool, native adapter and Rust process against
	// isolated state. The first refusal is injected by changing a fixture file.
	const tools = new Map();
	const schema = { optional() { return this; }, describe() { return this; } };
	const pi = { zod: { object: () => schema, string: () => schema }, registerTool(tool) { tools.set(tool.name, tool); },
		on() {}, events: { on() {} }, appendEntry: active.api.appendEntry, sendMessage() {} };
	const availability = { ensureAvailable: async () => executable, waitForAvailability: async () => executable, reportUnavailable() {} };
	installRmbRuntime(pi, () => ({ describe: () => ({}) }), () => null, {
		availability, inspectLegacyRmb: async () => ({ ready: true }),
		collectRmbServices: async () => [], connectRmb: () => async () => {},
	});
	const origin = active.ctx.sessionManager.getEntries().slice(0, 3).map(entry => [entry.id, entry.timestamp]);
	const lineage = createHash("sha256").update(JSON.stringify(["main", active.ctx.agent.id, null, origin])).digest("hex");
	const database = join(process.env.XDG_STATE_HOME, "daily-driver", "rmb", `main-${lineage}.sqlite`);
	const watch = tools.get("daily_driver_watch");
	const callWatch = run => watch.execute("register", { action: "rmb", key: run,
		request: JSON.stringify({ responsibility: "ci", command: { op: "register", authority: "observe",
			plan: { next: "wait-ci", due: 2000000000000 } } }) }, undefined, undefined, active.ctx);
	const fresh = "pr:fixture.example/team/repo#44:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b7";
	chmodSync(database, 0o644);
	const fileDenied = await callWatch(fresh);
	assert.equal(fileDenied.isError, true);
	assert.match(fileDenied.details.error, /database file check was denied/u);
	for (const secret of [root, lineage, fresh]) assert.ok(!JSON.stringify(fileDenied).includes(secret));
	chmodSync(database, 0o600);
	const fenced = await callWatch(`${key}:run:10f71fe6-5a67-4dca-8c9a-fc23d238e6b8`);
	assert.equal(fenced.isError, true);
	assert.match(fenced.details.error, /controls, authority and required evidence/u);
	for (const secret of [root, lineage, key]) assert.ok(!JSON.stringify(fenced).includes(secret));
	const retried = await callWatch(fresh);
	assert.equal(retried.isError, undefined);
	assert.ok(retried.details.inspection);
	const repeated = await callWatch(fresh);
	assert.equal(repeated.details.inspection.record.revision, retried.details.inspection.record.revision);

	const pending = await scenario("pending", { pending: true });
	assert.equal(pending.result.ready, true);
	assert.equal(pending.result.migrations[0].status, "prepared");
	assert.match(pending.result.migrations[0].recovery, /queue/iu);

	const missingService = await scenario("service", { services: ["keep-current-42"] });
	assert.equal(missingService.result.ready, true);
	assert.equal(missingService.result.migrations[0].status, "prepared");
	assert.match(missingService.result.migrations[0].recovery, /service/iu);

	console.log("Remembrancer cutover preserves stopped work and fences active, queued and unproven service owners.");
} finally {
	for (const [key, value] of Object.entries(previous)) {
		if (value === undefined) delete process.env[key]; else process.env[key] = value;
	}
	rmSync(root, { recursive: true, force: true });
}
