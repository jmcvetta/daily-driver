import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { createExaminations } from "../extensions/rmb-examination.mjs";

const head = "a".repeat(40), base = "b".repeat(40), moved = "c".repeat(40);
const repository = "sample/project";
const subject = { repository, number: 7 };
const access = { token: "test", principal: "test", scope: "read" };
function fixture() {
	const pr = { id: 723, number: 7, state: "open", merged: false, draft: false, labels: [], comments: 0, review_comments: 0,
		updated_at: "2026-01-01T00:00:00Z", requested_reviewers: [], requested_teams: [],
		head: { sha: head, ref: "feature", repo: { full_name: repository } }, base: { ref: "main", repo: { full_name: repository } }, mergeable: true, mergeable_state: "clean" };
	const state = { pr, tip: base, calls: [], graphChildren: [], blocked: [], closing: [], services: [],
		running: [{ id: "job", type: "task", status: "running", agentId: "agent", ownerId: "Main", startTime: 100 }], recent: [], assignments: [{ jobId: "job", child: 8, agentId: "agent" }],
		results: {}, maxConcurrency: 4, refs: {}, issue: { number: 7, state: "open", state_reason: null, body: "first", updated_at: "2026-01-01T00:00:00Z", comments: 0, labels: [{ name: "task" }] },
		checks: [], suites: [], statuses: [], runs: [], reviews: [], comments: [], replies: [], threads: [], requests: { users: [], teams: [] } };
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
		if (path.startsWith("actions/runs/")) return { known: true, value: structuredClone(state.attempts[path]) };
		if (path.endsWith("requested_reviewers")) return { known: true, value: structuredClone(state.requests) };
		if (path.includes("/reviews?")) return { known: true, value: structuredClone(state.reviews) };
		if (path.includes("/comments?")) return { known: true, value: structuredClone(path.startsWith("issues/") ? state.comments : state.replies) };
		if (path === "issues/7") return { known: true, value: structuredClone(state.issue) };
		throw Error(`Unexpected read ${path}`);
	}
	const pass = { async read(request) { const key = JSON.stringify(request); if (!request.fresh && cache.has(key)) return cache.get(key); state.calls.push(request); const result = answer(request); if (!request.fresh) cache.set(key, result); return result; } };
	const adapter = createExaminations({ pass, access, now: () => 123, maxConcurrency: () => state.maxConcurrency,
		assignments: () => state.assignments, registry: { get: id => state.refs[id] }, readResult: async job => state.results[job.id] ?? null,
		context: { agent: { id: "Main", kind: "main" }, getAsyncJobSnapshot: () => ({ running: state.running, recent: state.recent, delivery: { queued: 0, delivering: false, pendingJobIds: [] } }) }, listServices: async () => state.services });
	return { state, adapter, pass };
}
const ask = (adapter, variant, target = subject) => adapter.examine({ variant, subject: target });

test("all eight examinations read current facts without mutations or model calls", async () => {
	const { state, adapter } = fixture();
	const child = { id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } };
	state.graphChildren = [child];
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

test("each examination reports independently changed source facts without changing the source", async () => {
	const worker = { worker: "agent", jobId: "job", child: 8 };
	const service = { name: "builder", worktree: "/work", owner: "owner" };
	const cases = [
		["pr-status", subject, state => { state.pr.draft = true; }, facts => assert.equal(facts.draft, true)],
		["branch-currency", subject, state => { state.tip = moved; }, facts => assert.equal(facts.base, moved)],
		["ci-status", subject, state => { state.statuses = [{ id: 1, context: "check", state: "failure" }]; }, facts => assert.equal(facts.state, "failure")],
		["pr-feedback", subject, state => { state.pr.requested_reviewers = [{ login: "reviewer" }]; state.requests.users = [{ login: "reviewer" }]; }, facts => assert.deepEqual(facts.requestedReviewers, ["reviewer"])],
		["issue-status", subject, state => { state.issue.body = "changed outcome"; }, facts => assert.equal(facts.descriptionDigest, createHash("sha256").update(JSON.stringify("changed outcome")).digest("hex"))],
		["epic-graph", subject, state => { state.graphChildren = [{ id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } }]; }, facts => assert.equal(facts.children[0].number, 8)],
		["worker-status", worker, state => { state.running = []; state.recent = [{ id: "job", type: "task", status: "completed", agentId: "agent", ownerId: "Main", startTime: 100, endTime: 200 }]; state.results = { job: "done" }; }, facts => assert.deepEqual([facts.state, facts.termination, facts.result], ["terminated", "completed", "done"])],
		["service-status", service, state => { state.services[0].state = "exited"; state.services[0].exitCode = 1; }, facts => assert.deepEqual([facts.state, facts.result], ["exited", 1])],
	];
	for (const [variant, target, change, verify] of cases) {
		const before = fixture(), after = fixture();
		before.state.services = [{ name: "builder", cwd: "/work", owner: "owner", state: "running" }];
		after.state.services = structuredClone(before.state.services);
		change(after.state);
		const source = JSON.stringify(Object.fromEntries(Object.entries(after.state).filter(([key]) => key !== "calls")));
		const first = await ask(before.adapter, variant, target);
		const second = await ask(after.adapter, variant, target);
		assert.equal(first.status, "success", variant);
		assert.equal(second.status, "success", variant);
		verify(second.facts);
		assert.equal(JSON.stringify(Object.fromEntries(Object.entries(after.state).filter(([key]) => key !== "calls"))), source, variant);
	}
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
	recovered.state.recent = [{ id: "job", type: "task", status: "completed", agentId: "agent", ownerId: "Main", startTime: 100, endTime: 200 }];
	assert.equal((await ask(recovered.adapter, "worker-status", worker)).facts.state, "terminated");
});

test("workflow identity excludes another PR and keeps distinct workflows without metadata", async () => {
	const { state, adapter } = fixture();
	state.suites = [1, 2, 3].map(id => ({ id, head_sha: head }));
	const run = (id, suite, conclusion, links = []) => ({ id, head_sha: head, status: "completed", conclusion, run_attempt: 1, check_suite_id: suite, pull_requests: links });
	state.runs = [run(10, 1, "failure"), run(11, 2, "success"), run(12, 3, "failure", [{ id: 930, number: 7 }])];
	const result = await ask(adapter, "ci-status");
	assert.equal(result.status, "success");
	assert.equal(result.facts.state, "failure");
	assert.deepEqual(result.facts.workflows.map(item => item.id), [10, 11]);
});

test("an unrelated workflow attempt count does not erase current PR evidence", async () => {
	const { state, adapter } = fixture();
	state.suites = [{ id: 1, head_sha: head }, { id: 2, head_sha: head }];
	const run = (id, suite, attempt, links) => ({ id, head_sha: head, status: "completed", conclusion: "success", run_attempt: attempt, check_suite_id: suite, pull_requests: links });
	state.runs = [run(10, 1, 1, [{ id: 723, number: 7 }]), run(11, 2, 101, [{ id: 930, number: 7 }])];
	const result = await ask(adapter, "ci-status");
	assert.equal(result.status, "success");
	assert.equal(result.facts.state, "success");
	assert.deepEqual(result.facts.workflows.map(item => item.id), [10]);
	assert.equal(state.calls.filter(call => call.path?.includes("/attempts/")).length, 0);
});

test("an excessive workflow attempt count is an evidence gap", async () => {
	const { state, adapter } = fixture();
	state.suites = [{ id: 1, head_sha: head }];
	state.runs = [{ id: 2, head_sha: head, status: "completed", conclusion: "success", run_attempt: 101, check_suite_id: 1, pull_requests: [] }];
	assert.equal((await ask(adapter, "ci-status")).status, "insufficient");
	assert.equal(state.calls.filter(call => call.path?.includes("/attempts/")).length, 0);
});

test("workflow history uses bounded concurrent reads", async () => {
	const { state, adapter, pass } = fixture();
	state.suites = [{ id: 1, head_sha: head }];
	const run = { id: 2, head_sha: head, status: "completed", conclusion: "success", run_attempt: 7, check_suite_id: 1, pull_requests: [] };
	state.runs = [run];
	state.attempts = Object.fromEntries(Array.from({ length: 6 }, (_, index) => [`actions/runs/2/attempts/${index + 1}`, { ...run, run_attempt: index + 1 }]));
	let active = 0, maximum = 0;
	const read = pass.read;
	pass.read = async request => {
		if (!request.path?.includes("/attempts/")) return read(request);
		active++; maximum = Math.max(maximum, active);
		try { await new Promise(resolve => setTimeout(resolve, 1)); return await read(request); } finally { active--; }
	};
	const result = await ask(adapter, "ci-status");
	assert.equal(result.status, "success");
	assert.equal(result.facts.attempts.length, 6);
	assert.equal(maximum, 4);
});

test("reviewer inventories and comment content must be complete", async () => {
	const mismatch = fixture();
	mismatch.state.pr.requested_teams = [{ slug: "reviewers" }];
	assert.equal((await ask(mismatch.adapter, "pr-feedback")).status, "insufficient");
	const discussion = fixture();
	discussion.state.pr.comments = discussion.state.issue.comments = 1;
	discussion.state.comments = [{ id: 9, body: "handoff one", updated_at: "2026-01-01T00:00:00Z" }];
	const feedback = await ask(discussion.adapter, "pr-feedback");
	const issue = await ask(discussion.adapter, "issue-status");
	assert.equal(feedback.status, "success");
	assert.equal(issue.status, "success");
	assert.equal(feedback.facts.comments[0].bodyDigest, issue.facts.comments[0].bodyDigest);
	assert.equal(JSON.stringify(feedback).includes("handoff one"), false);
	const changed = fixture();
	changed.state.pr.comments = changed.state.issue.comments = 1;
	changed.state.comments = [{ id: 9, body: "handoff two", updated_at: "2026-01-01T00:00:00Z" }];
	assert.notEqual((await ask(changed.adapter, "issue-status")).facts.comments[0].bodyDigest, issue.facts.comments[0].bodyDigest);
});

test("comment digests require numeric IDs and valid modification timestamps", async () => {
	for (const invalid of [{ id: "9", body: "text", updated_at: "2026-01-01T00:00:00Z" }, { id: 9, body: "text" }, { id: 9, body: "text", updated_at: "not-a-date" }, { id: 9, body: "text", updated_at: "2026-02-30T00:00:00Z" }]) {
		const issue = fixture(); issue.state.issue.comments = 1; issue.state.comments = [invalid];
		assert.equal((await ask(issue.adapter, "issue-status")).status, "insufficient");
		const feedback = fixture(); feedback.state.pr.comments = 1; feedback.state.comments = [invalid];
		assert.equal((await ask(feedback.adapter, "pr-feedback")).status, "insufficient");
		const reply = fixture(); reply.state.pr.review_comments = 1; reply.state.replies = [invalid];
		assert.equal((await ask(reply.adapter, "pr-feedback")).status, "insufficient");
	}
});

test("graph includes closed PR references and normalizes both blocker readers", async () => {
	const child = { id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } };
	const blocker = { id: "blocker", number: 9, state: "OPEN", repository: { nameWithOwner: "other/project" } };
	const fallback = fixture(); fallback.state.graphChildren = [child]; fallback.state.blocked = [blocker];
	fallback.state.closing = [{ id: "pr", number: 10, state: "MERGED", repository: { nameWithOwner: repository } }];
	const first = await ask(fallback.adapter, "epic-graph");
	assert.equal(first.status, "success");
	assert.equal(first.facts.children[0].closingPullRequests[0].state, "MERGED");
	assert.ok(fallback.state.calls.some(call => call.graphql?.query.includes("includeClosedPrs:true")));
	const batched = fixture(); batched.state.graphChildren = [child]; batched.state.blocked = [blocker];
	batched.state.closing = fallback.state.closing;
	batched.pass.readBlockers = async () => ({ known: true, value: [{ ...blocker, repository: "other/project" }] });
	const second = await ask(batched.adapter, "epic-graph");
	assert.deepEqual(second.facts.children[0].blockedBy, first.facts.children[0].blockedBy);
});

test("worker assignment binds native job, agent, owner and child and never infers termination from absence", async () => {
	const { state, adapter } = fixture();
	const worker = { worker: "agent", jobId: "job", child: 8 };
	// Bare native job id is not a binding.
	state.running = [{ id: "job", type: "task", status: "running" }];
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	state.running = [{ id: "job", type: "task", status: "running", agentId: "other", ownerId: "Main", startTime: 100 }];
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	state.running = [{ id: "job", type: "task", status: "running", agentId: "agent", ownerId: "OtherOwner", startTime: 100 }];
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	// A job assigned to a different child, or two children at once, covers neither.
	state.assignments = [{ jobId: "job", child: 9, agentId: "agent" }];
	state.running = [{ id: "job", type: "task", status: "running", agentId: "agent", ownerId: "Main", startTime: 100 }];
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	state.assignments = [{ jobId: "job", child: 8, agentId: "agent" }, { jobId: "job", child: 9, agentId: "agent" }];
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	state.assignments = [{ jobId: "job", child: 8, agentId: "agent" }];
	// Registry lineage and capacity facts come from live sources.
	state.refs.agent = { id: "agent", kind: "sub", parentId: "SomeoneElse", status: "running" };
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	state.refs.agent.parentId = "Main";
	const running = await ask(adapter, "worker-status", worker);
	assert.equal(running.facts.state, "running");
	assert.deepEqual(running.facts.capacity, { known: true, limit: 4, active: 1, available: 3, unlimited: false });
	state.maxConcurrency = 1;
	assert.equal((await ask(adapter, "worker-status", worker)).facts.capacity.available, 0);
	state.maxConcurrency = 0;
	assert.equal((await ask(adapter, "worker-status", worker)).facts.capacity.unlimited, true);
	// Eviction from running without a recent terminal row leaves the worker unknown.
	state.running = [];
	assert.equal((await ask(adapter, "worker-status", worker)).status, "insufficient");
	// Failed and cancelled jobs confirm termination of the job, not issue success.
	for (const status of ["failed", "cancelled"]) {
		state.recent = [{ id: "job", type: "task", status, agentId: "agent", ownerId: "Main", startTime: 100, endTime: 200 }];
		const answer = await ask(adapter, "worker-status", worker);
		assert.equal(answer.facts.state, "terminated");
		assert.equal(answer.facts.termination, status);
		assert.equal(answer.facts.result, null);
	}
	const service = { name: "builder", worktree: "/work", owner: "owner" };
	state.services = [{ name: "builder", cwd: "/work", owner: "owner", state: "failed", exitCode: 3 }];
	assert.deepEqual((await ask(adapter, "service-status", service)).facts, { name: "builder", state: "exited", result: 3 });
	state.services = { reports: [{ units: null }] };
	assert.equal((await ask(adapter, "service-status", service)).status, "insufficient");
});

test("an incomplete empty blocker list is not confirmed absence", async () => {
	const { state, adapter } = fixture();
	state.graphChildren = [{ id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } }];
	state.incomplete = true;
	const result = await ask(adapter, "epic-graph");
	assert.equal(result.status, "insufficient"); assert.equal(result.observedAt, undefined);
});
