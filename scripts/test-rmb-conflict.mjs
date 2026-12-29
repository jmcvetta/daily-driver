import assert from "node:assert/strict";
import { installPrConflictTool } from "../extensions/pr-conflict-tools.mjs";

const node = { optional() { return this; }, describe() { return this; } };
const url = "https://github.com/example/repo/pull/42";
const owner = { session: "owner", registrationId: "run", issue: 42, worktree: "/task", branch: "task", revision: 7 };

function fixture(run, hooks = {}) {
	const tools = new Map();
	const outcomes = [];
	const pi = { zod: { object: () => node, string: () => node, array: () => node },
		on() {}, registerTool(tool) { tools.set(tool.name, tool); } };
	const fence = {
		async acquire(_ctx, _identity, _owner, _signal, previewId) { hooks.acquired?.(previewId); return "reservation"; },
		async reconcile(_ctx, _identity, current, _signal, previewId) { return hooks.reconcile(current, previewId); },
		async check() { return hooks.check ? hooks.check() : true; },
		async release(_ctx, _identity, token, outcome) { assert.equal(token, "reservation"); outcomes.push(outcome); },
	};
	const control = installPrConflictTool(pi, { ownerFor: async () => owner, fence, run });
	const ctx = { sessionManager: { getSessionId: () => "owner" }, hasPendingMessages: () => hooks.pending?.() ?? false,
		model: { id: "fixture" }, models: { current: () => ({ id: "fixture", provider: "fixture" }) } };
	const complete = () => tools.get("daily_driver_pr_conflict").execute("complete", {
		url, operation: "complete", previewId: "a".repeat(32),
	}, undefined, undefined, ctx);
	return { control, complete, outcomes };
}

{
	const f = fixture(async (_request, admit) => {
		assert.equal(await admit(owner), true);
		return { result: { status: "published", head: "a".repeat(40) } };
	});
	const result = await f.complete();
	assert.equal(result.details.status, "published");
	assert.deepEqual(f.outcomes, ["completed"]);
}

{
	const f = fixture(async (_request, admit) => {
		assert.equal(await admit(owner), true);
		throw new Error("publisher connection lost");
	});
	await assert.rejects(f.complete(), /publisher connection lost/u);
	assert.deepEqual(f.outcomes, ["unknown"]);
	await assert.rejects(f.control.drainIssue(42), /unresolved/u);
}

{
	const attempts = [];
	let published = false;
	const f = fixture(async (_request, admit) => {
		if (published) return { result: { status: "published", head: "c".repeat(40) } };
		assert.equal(await admit(owner, "draft"), true, "draft transition");
		assert.equal(await admit(owner, "push"), true, "push");
		published = true;
		return { refused: "lost reply", unresolved: true };
	}, {
		acquired(previewId) { attempts.push(previewId); },
		reconcile(current, previewId) { return current === owner && previewId === attempts[0]; },
	});
	await assert.rejects(f.complete(), /lost reply/u);
	await assert.rejects(f.control.drainIssue(42), /unresolved/u);
	assert.equal((await f.complete()).details.head, "c".repeat(40));
	assert.deepEqual(attempts, ["a".repeat(32)], "receipt settlement must not obtain write authority");
	assert.deepEqual(f.outcomes, ["unknown"]);
	await f.control.drainIssue(42);
}

{
	const f = fixture(async () => ({ result: { status: "published", head: "d".repeat(40) } }),
		{ reconcile: () => false });
	await assert.rejects(f.complete(), /could not be reconciled/u);
	await assert.rejects(f.control.drainIssue(42), /unresolved/u);
	assert.deepEqual(f.outcomes, []);
}

{
	let release;
	let reached;
	const atAdmission = new Promise(resolve => { reached = resolve; });
	const f = fixture(async (_request, admit) => {
		reached();
		await new Promise(resolve => { release = resolve; });
		return await admit(owner) ? { result: { status: "published", head: "b".repeat(40) } } : { refused: "fenced" };
	});
	const pending = assert.rejects(f.complete(), /fenced/u);
	await atAdmission;
	await assert.rejects(f.complete(), /already running/u);
	const draining = f.control.drainIssue(42);
	release();
	await Promise.all([pending, draining]);
	assert.deepEqual(f.outcomes, [], "cancellation before admission needs no reservation");
}

{
	const f = fixture(async (_request, admit) => {
		assert.equal(await admit(owner), false);
		return { refused: "fenced" };
	}, { check: () => false });
	await assert.rejects(f.complete(), /fenced/u);
	assert.deepEqual(f.outcomes, ["no-write"]);
}

for (const denyAt of [1, 2]) {
	let checks = 0;
	let pending = false;
	const f = fixture(async (_request, admit) => {
		if (denyAt === 2) assert.equal(await admit(owner, "draft"), true);
		assert.equal(await admit(owner, "push"), false);
		return { refused: "fenced" };
	}, {
		check() { if (++checks === denyAt) pending = true; return true; },
		pending() { return pending; },
	});
	await assert.rejects(f.complete(), /fenced/u);
	assert.deepEqual(f.outcomes, ["no-write"], "a denied callback never admitted the push");
	await f.control.drainIssue(42);
}

{
	const f = fixture(async (_request, admit) => {
		assert.equal(await admit(owner, "draft"), true);
		throw new Error("draft delivery lost");
	});
	await assert.rejects(f.complete(), /draft delivery lost/u);
	assert.deepEqual(f.outcomes, ["unknown"], "an interrupted draft request remains fenced");
}

console.log("Conflict publication fences admission, interruption and cancellation.");
