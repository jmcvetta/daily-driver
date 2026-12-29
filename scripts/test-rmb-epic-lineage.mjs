import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { installRmbRuntime } from "../extensions/rmb-runtime.mjs";

const executable = process.env.DAILY_DRIVER_RMB ?? resolve("rmb/target/debug/rmb");
const root = mkdtempSync(join(tmpdir(), "rmb-epic-lineage-"));
const savedEnv = { XDG_STATE_HOME: process.env.XDG_STATE_HOME, DAILY_DRIVER_RMB: process.env.DAILY_DRIVER_RMB };
process.env.XDG_STATE_HOME = join(root, "state");
process.env.DAILY_DRIVER_RMB = executable;

function harness(name, epicNumber) {
	const handlers = new Map(), tools = new Map(), triggers = [], entries = [1, 2, 3].map(id => ({
		id: `${name}-origin-${id}`, timestamp: `2026-01-01T00:00:0${id}Z`, type: "message",
	}));
	const schema = { optional() { return this; }, describe() { return this; } };
	const pi = {
		zod: { object: () => schema, string: () => schema },
		on(event, fn) { handlers.set(event, [...(handlers.get(event) ?? []), fn]); },
		registerTool(tool) { tools.set(tool.name, tool); },
		appendEntry(type, data) { entries.push({ type: "custom", customType: type, data }); },
		sendMessage() {},
		events: { on() {} },
	};
	const sessionId = `session-${name}`;
	const ctx = {
		cwd: root, agent: { kind: "main", id: `agent-${name}` },
		sessionManager: {
			getSessionId: () => sessionId, getSessionFile: () => join(root, `${name}.jsonl`),
			getEntries: () => entries, getBranch: () => entries, isOwnedElsewhere: () => false,
		},
		isIdle: () => true, hasPendingMessages: () => false,
		ui: { notify() {} }, setTimeout() { return 1; }, clearTimer() {},
	};
	const epicState = { status: "satisfied", target: { number: epicNumber } };
	const deps = {
		availability: {
			ensureAvailable: async () => executable,
			waitForAvailability: async () => executable,
			reportUnavailable() {},
		},
		connectRmb() {
			const trigger = event => { triggers.push(event ?? {}); };
			return trigger;
		},
	};
	installRmbRuntime(pi, () => ({ describe: () => ({}) }), () => epicState, deps);
	const fire = async event => {
		for (const fn of handlers.get(event) ?? []) await fn({}, ctx);
		await new Promise(resolve => setImmediate(resolve));
	};
	const watch = (key, command, extra = {}) => {
		const request = JSON.stringify({ responsibility: "epic", command, ...extra });
		return tools.get("daily_driver_watch").execute("watch", { action: "rmb", key, request }, undefined, undefined, ctx);
	};
	return { fire, watch, triggers, epicState };
}

const subjectKey = number => `embark:github.com/example/project#${number}`;

try {
	const a = harness("A", 1068);
	await a.fire("session_start");
	const key1068 = `${subjectKey(1068)}:run:1200ac18-9317-40ec-8912-3cf7d9164fa4`;
	const regA = await a.watch(key1068, { op: "register", authority: "observe", plan: { next: "examine", due: 1 } });
	assert.equal(regA.isError, undefined, JSON.stringify(regA.details));
	assert.equal(regA.details.inspection.record.revision, 1);

	// Fresh replacement session B has a different lineage and does not know the run UUID.
	const b = harness("B", 1068);
	await b.fire("session_start");
	const found = await b.watch(subjectKey(1068), { op: "find" });
	assert.equal(found.isError, undefined, JSON.stringify(found.details));
	assert.equal(found.details.epic_runs.length, 1);
	assert.equal(found.details.epic_runs[0].key, key1068);
	assert.equal(found.details.epic_runs[0].current_lineage, false);
	assert.equal(found.details.epic_runs[0].stopped, false);

	// A second registration with a new UUID from B is refused with an actionable message.
	const duplicateKey = `${subjectKey(1068)}:run:eea526f2-beec-4149-82db-2a73a9741308`;
	const duplicate = await b.watch(duplicateKey, { op: "register", authority: "observe", plan: { next: "examine", due: 1 } });
	assert.equal(duplicate.isError, true);
	assert.match(duplicate.content[0].text, /another active epic run covers this subject/u);

	// B adopts A's active run under the exact key; B's timer trigger refreshes.
	const triggersBeforeAdoption = b.triggers.length;
	const adopted = await b.watch(key1068, { op: "adopt", revision: 1 });
	assert.equal(adopted.isError, undefined, JSON.stringify(adopted.details));
	assert.equal(adopted.details.inspection.stopped, false);
	assert.notEqual(adopted.details.inspection.agent.lineage, found.details.epic_runs[0].lineage);
	assert.equal(b.triggers.length, triggersBeforeAdoption + 1, "adopt refreshes session B's native timer");

	// B stops the adopted run with its current revision, freeing the epic for a later run.
	const stoppedAdopted = await b.watch(key1068, { op: "stop", revision: adopted.details.inspection.record.revision });
	assert.equal(stoppedAdopted.isError, undefined, JSON.stringify(stoppedAdopted.details));
	assert.equal(stoppedAdopted.details.inspection.stopped, true);

	// Stand-down flow on a second epic without adopting: find, inspect, stop across sessions.
	a.epicState.target.number = 1069;
	const key1069 = `${subjectKey(1069)}:run:af31fa13-b172-4296-b327-006147783936`;
	const reg1069 = await a.watch(key1069, { op: "register", authority: "observe", plan: { next: "examine", due: 1 } });
	assert.equal(reg1069.isError, undefined, JSON.stringify(reg1069.details));
	const bStandDown = harness("C", 1069);
	await bStandDown.fire("session_start");
	const found1069 = await bStandDown.watch(subjectKey(1069), { op: "find" });
	assert.equal(found1069.details.epic_runs.length, 1);
	const inspected1069 = await bStandDown.watch(found1069.details.epic_runs[0].key, { op: "inspect" });
	assert.equal(inspected1069.isError, undefined, JSON.stringify(inspected1069.details));
	const triggersBeforeStop = bStandDown.triggers.length;
	const stopped1069 = await bStandDown.watch(found1069.details.epic_runs[0].key, {
		op: "stop", revision: inspected1069.details.inspection.record.revision,
	});
	assert.equal(stopped1069.isError, undefined, JSON.stringify(stopped1069.details));
	assert.equal(stopped1069.details.inspection.stopped, true);
	assert.equal(bStandDown.triggers.length, triggersBeforeStop, "remote stop does not refresh the replacement session's timer");

	console.log("Remembrancer cross-session epic find, adopt and stop work through daily_driver_watch.");
} finally {
	for (const [name, value] of Object.entries(savedEnv)) {
		if (value === undefined) delete process.env[name]; else process.env[name] = value;
	}
	rmSync(root, { recursive: true, force: true });
}
