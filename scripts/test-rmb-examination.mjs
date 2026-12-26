import assert from "node:assert/strict";
import test from "node:test";
import { createExaminations } from "../extensions/rmb-examination.mjs";

const head = "a".repeat(40), base = "b".repeat(40), moved = "c".repeat(40);
const repository = "sample/project";
const subject = { repository, number: 7 };
const access = { token: "test", principal: "test", scope: "read" };
function fixture() {
	const pr = { number: 7, state: "open", merged: false, draft: false, labels: [], comments: 0, review_comments: 0,
		head: { sha: head, ref: "feature", repo: { full_name: repository } }, base: { ref: "main", repo: { full_name: repository } }, mergeable: true, mergeable_state: "clean" };
	const state = { pr, tip: base, calls: [], graphChildren: [], blocked: [], closing: [], services: [], running: [{ id: "job" }], terminated: [], issue: { number: 7, state: "open", state_reason: null, body: "first", updated_at: "2026-01-01T00:00:00Z", comments: 0, labels: [{ name: "task" }] },
		checks: [], suites: [], statuses: [], runs: [], reviews: [], threads: [], requests: { users: [], teams: [] } };
	const cache = new Map();
	function answer(request) {
		if (state.denied) return { known: false, reason: "failed" };
		if (request.graphql) {
			const query = request.graphql.query, number = request.graphql.variables.number;
			if (query.includes("ExaminationParent")) return { known: true, value: { repository: { issue: { id: "child", updatedAt: "time", parent: { number: 7, repository: { nameWithOwner: repository } }, issueDependenciesSummary: { blockedBy: state.blocked.filter(item => item.state === "OPEN").length, totalBlockedBy: state.blocked.length } } } } };
			const field = ["subIssues", "blockedBy", "closedByPullRequestsReferences", "reviewThreads"].find(name => query.includes(`${name}(first:`));
			const nodes = field === "subIssues" ? state.graphChildren : field === "blockedBy" ? state.blocked : field === "reviewThreads" ? state.threads : state.closing;
			const parent = field === "reviewThreads" ? "pullRequest" : "issue";
			return { known: true, value: { repository: { [parent]: { id: `node${number}`, updatedAt: "time", [field]: { totalCount: nodes.length + (state.incomplete && field === "blockedBy" ? 1 : 0), nodes, pageInfo: { hasNextPage: false, endCursor: null } } } } } };
		}
		const path = request.path;
		if (path === "pulls/7") return { known: true, value: structuredClone(state.pr) };
		if (path.startsWith("branches/")) { const value = state.tip; if (request.fresh && state.moveBase) return { known: true, value: moved }; return { known: true, value }; }
		if (path.startsWith("compare/")) return { known: true, value: { base: state.tip, mergeBase: state.tip, status: "ahead" } };
		if (path.includes("check-suites")) return { known: true, value: structuredClone(state.suites) };
		if (path.includes("check-runs")) return { known: true, value: structuredClone(state.checks) };
		if (path.includes("statuses")) return { known: true, value: structuredClone(state.statuses) };
		if (path.startsWith("actions/runs?")) return { known: true, value: structuredClone(state.runs) };
		if (path.endsWith("requested_reviewers")) return { known: true, value: structuredClone(state.requests) };
		if (path.includes("/reviews?")) return { known: true, value: structuredClone(state.reviews) };
		if (path.includes("/comments?")) return { known: true, value: [] };
		if (path === "issues/7") return { known: true, value: structuredClone(state.issue) };
		throw Error(`Unexpected read ${path}`);
	}
	const pass = { async read(request) { const key = JSON.stringify(request); if (!request.fresh && cache.has(key)) return cache.get(key); state.calls.push(request); const result = answer(request); if (!request.fresh) cache.set(key, result); return result; } };
	const adapter = createExaminations({ pass, access, now: () => 123, context: { getAsyncJobSnapshot: () => ({ running: state.running, terminated: state.terminated, capacity: 2 }) }, listServices: async () => state.services });
	return { state, adapter };
}
const ask = (adapter, variant, target = subject) => adapter.examine({ variant, subject: target });

test("all eight examinations read current facts without mutations or model calls", async () => {
	const { state, adapter } = fixture();
	const child = { id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } };
	state.graphChildren = [child];
	state.running = [{ id: "job" }];
	state.services = [{ name: "builder", cwd: "/work", owner: "owner", state: "exited", exitCode: 3 }, { name: "other", cwd: "/work", owner: "owner", state: "exited" }];
	const worker = { worker: "agent", jobId: "job", child: 8 }, service = { name: "builder", worktree: "/work", owner: "owner" };
	const results = await Promise.all([ask(adapter, "pr-status"), ask(adapter, "branch-currency"), ask(adapter, "ci-status"), ask(adapter, "pr-feedback"), ask(adapter, "issue-status"), ask(adapter, "epic-graph"), ask(adapter, "worker-status", worker), ask(adapter, "service-status", service)]);
	assert.ok(results.every(result => result.status === "success"));
	assert.equal(results[0].facts.head, head);
	assert.equal(results[1].facts.includesBase, true);
	assert.equal(results[2].facts.state, "unregistered");
	assert.equal(results[5].facts.children[0].blockedBy.length, 0);
	assert.equal(results[6].facts.state, "running");
	assert.deepEqual(results[7].facts, { name: "builder", state: "exited", result: 3 });
	assert.ok(state.calls.every(call => !call.command && (!call.graphql || /^query /.test(call.graphql.query))));
});

test("unknown requests and commands are rejected before contacting sources", async () => {
	const { state, adapter } = fixture();
	await assert.rejects(adapter.examine({ variant: "execute", subject, command: "touch x" }), TypeError);
	await assert.rejects(adapter.examine({ variant: "pr-status", subject, command: "touch x" }), TypeError);
	assert.equal(state.calls.length, 0);
});

test("failing CI is evidence; a denied read or missing workflow is not", async () => {
	const { state, adapter } = fixture();
	state.suites = [{ id: 1, head_sha: head, app: { slug: "github-actions" } }];
	state.runs = [{ id: 2, head_sha: head, status: "completed", conclusion: "failure", run_attempt: 1, check_suite_id: 1, workflow_id: 3, event: "push", pull_requests: [] }];
	const [a, b] = await Promise.all([ask(adapter, "ci-status"), ask(adapter, "ci-status")]);
	assert.equal(a.status, "success"); assert.equal(a.facts.state, "failure"); assert.deepEqual(a, b);
	assert.equal(state.calls.filter(call => call.path?.startsWith("actions/runs?")).length, 1);
	const denied = fixture(); denied.state.denied = true;
	assert.equal((await ask(denied.adapter, "ci-status")).status, "failed");
	const missing = fixture(); missing.state.suites = state.suites;
	const gap = await ask(missing.adapter, "ci-status");
	assert.equal(gap.status, "insufficient"); assert.equal(gap.observedAt, undefined);
});

test("moving base and missing workers remain unknown and recovery reads the new base", async () => {
	const first = fixture(); first.state.moveBase = true;
	assert.equal((await ask(first.adapter, "branch-currency")).status, "insufficient");
	const denied = fixture(); denied.state.denied = true;
	assert.equal((await ask(denied.adapter, "branch-currency")).status, "failed");
	const recovered = fixture(); recovered.state.tip = moved;
	assert.equal((await ask(recovered.adapter, "branch-currency")).revision.base, moved);
	const worker = { worker: "agent", jobId: "job", child: 8 };
	recovered.state.running = [];
	assert.equal((await ask(recovered.adapter, "worker-status", worker)).status, "insufficient");
	recovered.state.terminated = [{ id: "job", terminated: true, result: "done" }];
	assert.equal((await ask(recovered.adapter, "worker-status", worker)).facts.state, "terminated");
});

test("an incomplete empty blocker list is not confirmed absence", async () => {
	const { state, adapter } = fixture();
	state.graphChildren = [{ id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } }];
	state.incomplete = true;
	const result = await ask(adapter, "epic-graph");
	assert.equal(result.status, "insufficient"); assert.equal(result.observedAt, undefined);
});
