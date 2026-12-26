import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import test from "node:test";
import { createGitHubClient } from "../extensions/rmb-github.mjs";
import { createExaminations } from "../extensions/rmb-examination.mjs";

const access = { token: "test-token", principal: "installation", scope: "issues:read" };
const repository = "example/project";
const blocker = number => ({ id: `id-${number}`, number, state: "OPEN", repository: { nameWithOwner: repository } });
const expected = number => ({ id: `id-${number}`, number, state: "OPEN", repository });

async function endpoint(t, handler, options = {}) {
	const calls = [];
	const server = createServer(async (req, res) => {
		let body = "";
		for await (const chunk of req) body += chunk;
		const call = { method: req.method, body: body ? JSON.parse(body) : null };
		calls.push(call);
		const response = await handler(call, calls.length);
		res.writeHead(response.status ?? 200, { "content-type": "application/json", ...response.headers });
		res.end(JSON.stringify(response.value));
	});
	server.listen(0, "127.0.0.1");
	await once(server, "listening");
	t.after(() => { server.closeAllConnections(); server.close(); });
	const root = `http://127.0.0.1:${server.address().port}/`;
	return { calls, root, client: createGitHubClient({ root, cacheDirectory: null, maxBatchSize: 2, ...options }) };
}

function response(call, overrides = {}) {
	const data = {};
	for (let index = 0; `number${index}` in call.body.variables; index++) {
		const number = call.body.variables[`number${index}`];
		const cursor = call.body.variables[`after${index}`];
		const connection = overrides[number] ? overrides[number](cursor) : { totalCount: 1,
			pageInfo: { hasNextPage: false, endCursor: null }, nodes: [blocker(number)] };
		data[`s${index}`] = { issue: { id: `subject-${number}`, number, updatedAt: "2026-01-01T00:00:00Z",
			repository: { nameWithOwner: repository }, blockedBy: connection } };
	}
	return { value: { data } };
}

const question = number => ({ repository, access, number });

test("deduplicates due children and splits bounded requests", async t => {
	const { client, calls } = await endpoint(t, call => response(call));
	const pass = client.considerance();
	const answers = await Promise.all([1, 2, 3, 1].map(number => pass.readBlockers(question(number))));
	assert.deepEqual(answers.map(answer => answer.value), [[expected(1)], [expected(2)], [expected(3)], [expected(1)]]);
	assert.deepEqual(calls.map(call => Object.values(call.body.variables).filter(value => typeof value === "number")), [[1, 2], [3]]);
	pass.close();
});

test("epic examinations classify batched authorization errors as failed", async t => {
	for (const type of ["FORBIDDEN", "UNAUTHORIZED"]) {
		for (const scoped of [false, true]) {
			const { client } = await endpoint(t, call => {
				const query = call.body.query;
				if (query.includes("query Blockers")) return { value: scoped ?
					{ data: { s0: null }, errors: [{ type, path: ["s0"] }] } : { errors: [{ type }] } };
				if (query.includes("ExaminationParent")) return { value: { data: { repository: { issue: {
					id: "child", updatedAt: "2026-01-01T00:00:00Z",
					parent: { number: 7, repository: { nameWithOwner: repository } },
					issueDependenciesSummary: { totalBlockedBy: 0, blockedBy: 0 },
				} } } } };
				const field = query.includes("subIssues(first:") ? "subIssues" : "closedByPullRequestsReferences";
				const nodes = field === "subIssues" ? [{ id: "child", number: 8, state: "OPEN", repository: { nameWithOwner: repository } }] : [];
				return { value: { data: { repository: { issue: { id: `node-${field}`, updatedAt: "2026-01-01T00:00:00Z",
					[field]: { totalCount: nodes.length, nodes, pageInfo: { hasNextPage: false, endCursor: null } } } } } } };
			});
			const pass = client.considerance();
			const examination = createExaminations({ pass, access });
			const result = await examination.examine({ variant: "epic-graph", subject: { repository, number: 7 } });
			assert.equal(result.status, "failed", `${type}, scoped=${scoped}`);
			assert.equal(result.observedAt, undefined);
			pass.close();
		}
	}
});

test("scoped denial does not classify an unrelated subject as denied when data is missing", async t => {
	for (const data of [undefined, null, [], "invalid"]) {
		const { client } = await endpoint(t, () => ({ value: { data, errors: [{ type: "FORBIDDEN", path: ["s0", "issue"] }] } }));
		const pass = client.considerance();
		const [denied, missing] = await Promise.all([1, 2].map(number => pass.readBlockers(question(number))));
		assert.equal(denied.reason, "failed");
		assert.equal(missing.reason, "insufficient");
		assert.equal((await pass.readBlockers(question(1))).reason, "failed");
		assert.equal((await pass.readBlockers(question(2))).reason, "insufficient");
		pass.close();
	}
});

test("scoped denial preserves an independent complete answer and global denial fails both", async t => {
	const scoped = await endpoint(t, call => {
		const value = response(call).value;
		value.data.s0 = null;
		value.errors = [{ type: "UNAUTHORIZED", path: ["s0"] }];
		return { value };
	});
	const pass = scoped.client.considerance();
	const [denied, complete] = await Promise.all([1, 2].map(number => pass.readBlockers(question(number))));
	assert.equal(denied.reason, "failed");
	assert.deepEqual(complete.value, [expected(2)]);
	pass.close();
	const global = await endpoint(t, () => ({ value: { data: null, errors: [{ type: "FORBIDDEN" }] } }));
	const globalPass = global.client.considerance();
	const results = await Promise.all([1, 2].map(number => globalPass.readBlockers(question(number))));
	assert.deepEqual(results.map(result => result.reason), ["failed", "failed"]);
	globalPass.close();
});

test("isolates incomplete pagination and whole-request failure", async t => {
	const { client } = await endpoint(t, call => response(call, { 2: cursor => cursor ? null : {
		totalCount: 2, pageInfo: { hasNextPage: true, endCursor: "next" }, nodes: [blocker(2)],
	} }));
	const pass = client.considerance();
	const [a, b] = await Promise.all([1, 2].map(number => pass.readBlockers(question(number))));
	assert.deepEqual(a.value, [expected(1)]);
	assert.equal(b.known, false);
	assert.equal([a, b].every(result => result.known), false);
	pass.close();
	const failedEndpoint = await endpoint(t, () => ({ status: 503, value: {} }));
	const failedPass = failedEndpoint.client.considerance();
	const failed = await Promise.all([1, 2].map(number => failedPass.readBlockers(question(number))));
	assert.deepEqual(failed.map(result => result.reason), ["failed", "failed"]);
	failedPass.close();
});

test("fresh answers replace reusable results and retry deadlines preserve prior evidence", async t => {
	let time = 100000;
	const { client, calls } = await endpoint(t, (call, count) => count === 3 ?
		{ status: 429, headers: { "retry-after": "60" }, value: {} } : response(call), { now: () => time });
	const pass = client.considerance();
	assert.equal((await pass.readBlockers(question(1))).known, true);
	assert.equal((await pass.readBlockers({ ...question(1), fresh: true })).known, true);
	assert.equal((await pass.readBlockers(question(1))).known, true);
	assert.equal(calls.length, 2);
	assert.equal((await pass.readBlockers(question(2))).known, false);
	assert.equal((await pass.readBlockers({ ...question(1), fresh: true })).known, false);
	assert.equal((await pass.readBlockers(question(1))).known, true);
	assert.equal(calls.length, 3);
	time += 60001;
	pass.close();
});

test("case variants share one subject answer", async t => {
	const { client, calls } = await endpoint(t, call => response(call));
	const pass = client.considerance();
	const [a, b] = await Promise.all([
		pass.readBlockers(question(1)),
		pass.readBlockers({ ...question(1), repository: "Example/Project" }),
	]);
	assert.deepEqual(a.value, [expected(1)]);
	assert.deepEqual(b.value, a.value);
	assert.equal(calls.length, 1);
	assert.equal(calls[0].body.variables.number1, undefined);
	pass.close();
});

test("restricted first pages cannot be reused while pagination is pending", async t => {
	const arrived = Promise.withResolvers();
	const release = Promise.withResolvers();
	let pageTwo = 0;
	const { client, calls } = await endpoint(t, async call => {
		const cursor = call.body.variables.after0;
		if (cursor && ++pageTwo === 1) {
			arrived.resolve();
			await release.promise;
		}
		const result = response(call, { 1: () => cursor ?
			{ totalCount: 2, pageInfo: { hasNextPage: false, endCursor: null }, nodes: [blocker(2)] } :
			{ totalCount: 2, pageInfo: { hasNextPage: true, endCursor: "next" }, nodes: [blocker(1)] } });
		if (!cursor) result.headers = { "cache-control": "no-store" };
		return result;
	});
	const pass = client.considerance();
	const first = pass.readBlockers(question(1));
	await arrived.promise;
	const second = await pass.readBlockers(question(1));
	assert.deepEqual(second.value, [expected(1), expected(2)]);
	assert.equal(calls.length, 4);
	release.resolve();
	assert.equal((await first).known, false);
	pass.close();
});

test("an older restricted read cannot erase a newer failure deadline", async t => {
	const arrived = Promise.withResolvers();
	const release = Promise.withResolvers();
	let time = 100000;
	const { client, calls } = await endpoint(t, async (call, count) => {
		const cursor = call.body.variables.after0;
		if (cursor) {
			arrived.resolve();
			await release.promise;
		}
		if (count === 3) return { status: 503, value: {} };
		const result = response(call, { 1: () => cursor ?
			{ totalCount: 2, pageInfo: { hasNextPage: false, endCursor: null }, nodes: [blocker(2)] } :
			{ totalCount: 2, pageInfo: { hasNextPage: true, endCursor: "next" }, nodes: [blocker(1)] } });
		if (!cursor) result.headers = { "cache-control": "no-store" };
		return result;
	}, { now: () => time });
	const pass = client.considerance();
	const older = pass.readBlockers(question(1));
	await arrived.promise;
	const newer = await pass.readBlockers({ ...question(1), fresh: true });
	assert.equal(newer.reason, "failed");
	assert.ok(newer.retryAt > time);
	release.resolve();
	assert.equal((await older).known, false);
	assert.equal((await pass.readBlockers(question(1))).retryAt, newer.retryAt);
	assert.equal(calls.length, 3);
	pass.close();
});

test("backs off failed questions without blocking independent subjects", async t => {
	let time = 100000;
	const { client, calls } = await endpoint(t, call => call.body.variables.number0 === 1 ?
		{ status: 503, value: {} } : response(call), { now: () => time });
	const pass = client.considerance();
	const first = await pass.readBlockers(question(1));
	assert.equal(first.reason, "failed");
	assert.ok(first.retryAt > time);
	assert.equal((await pass.readBlockers(question(1))).retryAt, first.retryAt);
	assert.equal((await pass.readBlockers(question(2))).known, true);
	assert.equal(calls.length, 2);
	time = first.retryAt;
	await pass.readBlockers(question(1));
	assert.equal(calls.length, 3);
	pass.close();
});

test("stops later chunks at a rate limit", async t => {
	const { client, calls } = await endpoint(t, () =>
		({ status: 429, headers: { "retry-after": "60" }, value: {} }));
	const pass = client.considerance();
	const answers = await Promise.all([1, 2, 3].map(number => pass.readBlockers(question(number))));
	assert.equal(calls.length, 1);
	assert.ok(answers.every(answer => !answer.known && answer.retryAt > Date.now()));
	pass.close();
});

test("rejects mismatched subject aliases and mixed subject revisions", async t => {
	const mismatch = await endpoint(t, call => {
		const result = response(call);
		result.value.data.s1.issue = result.value.data.s0.issue;
		return result;
	});
	const firstPass = mismatch.client.considerance();
	const answers = await Promise.all([1, 2].map(number => firstPass.readBlockers(question(number))));
	assert.ok(answers.every(answer => !answer.known));
	firstPass.close();

	const changed = await endpoint(t, call => {
		const cursor = call.body.variables.after0;
		const result = response(call, { 1: () => cursor ?
			{ totalCount: 2, pageInfo: { hasNextPage: false, endCursor: null }, nodes: [blocker(3)] } :
			{ totalCount: 2, pageInfo: { hasNextPage: true, endCursor: "next" }, nodes: [blocker(1)] } });
		if (cursor) result.value.data.s0.issue.updatedAt = "2026-01-02T00:00:00Z";
		return result;
	});
	const secondPass = changed.client.considerance();
	assert.equal((await secondPass.readBlockers(question(1))).known, false);
	secondPass.close();
});

test("separates scopes and verifies again across an accepted write", async t => {
	const { client, calls, root } = await endpoint(t, call =>
		call.method === "PUT" ? { status: 202, value: {} } : response(call));
	const pass = client.considerance();
	await Promise.all([pass.readBlockers(question(1)), pass.readBlockers({ ...question(2), access: { ...access, scope: "other" } })]);
	assert.equal(calls.length, 2);
	const resolve = client.beginWrite();
	assert.equal((await fetch(`${root}update`, { method: "PUT" })).status, 202);
	await pass.readBlockers({ ...question(1), fresh: true });
	resolve();
	await pass.readBlockers(question(1));
	assert.deepEqual(calls.map(call => call.method), ["POST", "POST", "PUT", "POST", "POST"]);
	pass.close();
});
