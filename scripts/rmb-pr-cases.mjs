import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { join } from "node:path";
import { rmSync } from "node:fs";
import { createConsiderance } from "../extensions/rmb-dispatch.mjs";
import { createGitHubClient } from "../extensions/rmb-github.mjs";

const key = "pr:github.com/team/project#7:run:12345678-1234-4234-8234-123456789abc";
const review = key.replace("pr:", "review-cycle:");
const repo = { full_name: "team/project" };

async function scenario(create, root, run, work = key) {
	const cacheDirectory = join(root, "reads");
	const source = { head: "a".repeat(40), base: "b".repeat(40), ci: "pending", state: "open", reviews: [], calls: [], passes: 0 };
	const server = createServer(async (request, response) => {
		const path = request.url.split("?")[0].replace("/repos/team/project/", "");
		source.calls.push(path);
		const send = value => response.end(JSON.stringify(value));
		response.setHeader("ETag", '"proof"');
		if (source.denied) { response.statusCode = 403; return send({}); }
		if (path === "pulls/7") return send({ id: 1, number: 7, state: source.state, merged: Boolean(source.merged), draft: false,
			labels: [], comments: 0, review_comments: 0, updated_at: "now", requested_reviewers: [], requested_teams: [],
			head: { sha: source.head, ref: "work", repo }, base: { ref: "main", repo }, mergeable: true });
		if (path === "branches/main") return send({ commit: { sha: source.base } });
		if (path.startsWith("compare/")) {
			const sha = source.base;
			if (source.move) source.base = "c".repeat(40);
			return send({ base_commit: { sha }, merge_base_commit: { sha }, status: "ahead" });
		}
		if (path.endsWith("/statuses")) {
			await source.onRead?.();
			return send([{ id: 1, state: source.ci, context: "test" }]);
		}
		if (path.endsWith("check-runs")) return send({ total_count: 0, check_runs: [] });
		if (path.endsWith("check-suites")) return send({ total_count: 0, check_suites: [] });
		if (path === "actions/runs") return send({ total_count: source.missing ? 1 : 0, workflow_runs: [] });
		if (path === "pulls/7/requested_reviewers") return send({ users: [], teams: [] });
		if (path === "pulls/7/reviews") return send(source.reviews);
		if (path.endsWith("/comments")) return send([]);
		if (path === "/graphql") return send({ data: { repository: { pullRequest: { id: "pr", updatedAt: "now",
			reviewThreads: { totalCount: 0, nodes: [], pageInfo: { hasNextPage: false } } } } } });
		response.statusCode = 404;
		send({});
	});
	server.listen(0, "127.0.0.1");
	await once(server, "listening");
	try {
		let client;
		const session = await create({ root, begin(input) {
			source.passes++;
			client ??= createConsiderance({ host: "github.com", client: createGitHubClient({
				root: `http://127.0.0.1:${server.address().port}/`, now: input.now, cacheDirectory,
			}), authenticate: async () => ({ token: "proof", principal: "proof", scope: "read" }) });
			return client(input);
		} });
		async function call(action, responsibility, fields = {}) {
			const result = await session.call({ key: work, action, obligation: { responsibility, ...fields } });
			assert.notEqual(result.isError, true, result.details.error);
			return result.details.record;
		}
		const register = responsibility => call("register", responsibility, { kind: "wait", condition: responsibility,
			due: 0, authority: ["observe", "notify"], limits: ["read-only"] });
		const inspect = scope => call("inspect", scope);
		await run({ ...session, source, register, inspect, change: call, cacheDirectory });
	} finally { server.close(); }
}

/** Exercise the shipping PR dispatcher with the managed timer fixture and real loopback HTTP. */
export default function registerPrRecoveryChecks(check, withStore) {
	const test = (name, run, work) => check(`PR recovery: ${name}`, create => withStore((_, root) => scenario(create, root, run, work)));
	test("quiet CI, shared reads, narrow landing hold, late hints and stop", async s => {
		for (const scope of ["ci", "review", "landing"]) await s.register(scope);
		assert.equal(s.timers.size, 1);
		await s.advance(0);
		await s.advance(120000);
		assert.equal(s.source.calls.filter(path => path === "actions/runs").length, 2);
		assert.equal(s.sent.length, 0);
		assert.equal((await s.inspect("review")).next.due, 360000);
		const { revision, runRevision } = await s.inspect("landing");
		await s.change("hold", "landing", { revision, runRevision, scope: "landing" });
		s.source.ci = "failure";
		const hint = await s.inspect("ci");
		s.service.hint(s.ctx, hint);
		s.service.hint(s.ctx, hint);
		await s.advance(0);
		assert.equal(s.sent.length, 1);
		assert.equal((await s.inspect("ci")).attention, "ci");
		assert.equal((await s.inspect("landing")).lastSuccess.at, 120000);
		const before = s.source.calls.length;
		s.service.hint(s.ctx, hint);
		await s.advance(0);
		const current = await s.inspect("ci");
		assert.equal(s.source.calls.length, before);
		await s.change("stop", "ci", { revision: current.revision, runRevision: current.runRevision });
		assert.equal(s.timers.size, 0);
		assert.equal((await s.context([{ role: "custom", ...s.sent[0].msg }])).messages.length, 0);
		assert.equal((await s.inspect("ci")).delivery.conversationAt, null);
	});
	test("standalone review resets backoff on fresh feedback without storing the review body", async s => {
		await s.register("review");
		await s.advance(0);
		await s.advance(120000);
		assert.equal((await s.inspect("review")).next.due, 360000);
		s.source.reviews.push({ id: 2, body: "private discussion", state: "COMMENTED", commit_id: s.source.head });
		await s.advance(240000);
		const record = await s.inspect("review");
		assert.equal(record.next.due, 480000);
		assert.equal(record.attention, "feedback");
		assert.equal(s.sent.length, 1);
		assert.ok(!JSON.stringify(record).includes("private discussion"));
		assert.ok(!s.source.calls.includes("actions/runs"));
	}, review);
	test("moving base, denial, incomplete CI and cache loss preserve last success", async s => {
		await s.register("ci");
		await s.advance(0);
		const first = await s.inspect("ci");
		assert.equal(first.lifecycle, "active");
		rmSync(s.cacheDirectory, { recursive: true });
		s.source.move = true;
		await s.advance(120000);
		assert.equal((await s.inspect("ci")).coverage, "incomplete");
		s.source.denied = true;
		await s.advance(120000);
		assert.equal((await s.inspect("ci")).coverage, "failed");
		s.source.denied = false;
		s.source.missing = true;
		await s.advance(240000);
		const gap = await s.inspect("ci");
		assert.equal(gap.coverage, "incomplete");
		assert.deepEqual(gap.lastSuccess, first.lastSuccess);
		assert.equal(s.diagnostics.length, 1);
		assert.equal(s.sent.length, 0);
		s.source.missing = false;
		await s.advance(480000);
		assert.equal((await s.inspect("ci")).lastSuccess.revision.base, s.source.base);
	});
	test("a borrowed review cannot create a competing wake and a new head expires slower evidence", async s => {
		await s.register("ci");
		await s.register("review");
		const duplicate = await s.call({ action: "register", key: review, obligation: { responsibility: "review",
			condition: "review", kind: "wait", due: 0, authority: ["observe"], limits: ["read-only"] } });
		assert.match(duplicate.details.error, /existing PR responsibility/);
		await s.advance(0);
		await s.advance(120000);
		assert.equal((await s.inspect("review")).next.due, 360000);
		s.source.head = "d".repeat(40);
		await s.advance(120000);
		const fresh = await s.inspect("review");
		assert.equal(fresh.lastSuccess.revision.head, s.source.head);
		assert.equal(fresh.lastSuccess.at, 240000);
		assert.equal(fresh.attention, "feedback");
	});
	for (const field of ["base", "head"]) test(`a moving ${field} during CI expires a backed-off review`, async s => {
		await s.register("ci");
		await s.register("review");
		await s.advance(0);
		await s.advance(120000);
		const prior = await s.inspect("review");
		assert.equal(prior.next.due, 360000);
		s.source.onRead = () => { s.source[field] = "e".repeat(40); };
		await s.advance(120000);
		const ci = await s.inspect("ci");
		assert.equal(ci.coverage, "incomplete");
		assert.equal(ci.lastSuccess.at, 120000);
		const review = await s.inspect("review");
		assert.equal(review.lastSuccess.at, 240000);
		assert.equal(review.lastSuccess.revision[field], s.source[field]);
	});
	test("mixed native results and user input survive a bound hint", async s => {
		const job = { id: "ci", type: "extension", ownerId: s.ctx.agent.id, startTime: 0 };
		s.ctx.getAsyncJobSnapshot = () => ({ running: [job] });
		await s.register("ci");
		await s.change("bind", "ci", { revision: 1, jobId: job.id });
		const result = { role: "custom", customType: "async-result", timestamp: 1, details: {
			jobs: [{ type: "extension", jobId: "ci" }, { type: "task", jobId: "other" }] } };
		const user = { role: "user", content: "A separate question" };
		await s.fire("agent_start");
		assert.deepEqual((await s.context([user, result])).messages, [user, result]);
		assert.ok(!s.ctx.aborted);
		await s.fire("before_agent_start");
		await s.fire("agent_start");
		assert.deepEqual((await s.context([user, { ...result, details: { jobs: result.details.jobs.slice(0, 1) } }])).messages, [user]);
		assert.ok(!s.ctx.aborted);
	});
	test("a revision change during a shared read fences only that consumer", async s => {
		await s.register("ci");
		await s.register("landing");
		s.source.onRead = async () => s.change("checkpoint", "ci", { revision: 1, kind: "wait", condition: "ci", due: 300000 });
		s.source.ci = "failure";
		await s.advance(0);
		assert.equal((await s.inspect("ci")).lastSuccess, null);
		assert.equal((await s.inspect("landing")).lastSuccess.material.ci.state, "failure");
		assert.equal(s.sent.length, 0);
		assert.equal(s.source.calls.filter(path => path === "actions/runs").length, 1);
	});
	for (const outcome of ["closed", "merged"]) test(`open ready PR stays active until ${outcome}`, async s => {
		await s.register("ci");
		await s.register("currency");
		await s.register("review");
		await s.advance(0);
		await s.advance(120000);
		assert.equal((await s.inspect("currency")).lifecycle, "active");
		assert.equal((await s.inspect("review")).next.due, 360000);
		s.source.state = "closed";
		s.source.merged = outcome === "merged";
		await s.advance(120000);
		for (const scope of ["ci", "currency", "review"]) {
			const saved = await s.inspect(scope);
			assert.equal(saved.lifecycle, "discharged");
			assert.equal(saved.completion.outcome, outcome);
		}
		assert.equal(s.timers.size, 0);
	});
}
