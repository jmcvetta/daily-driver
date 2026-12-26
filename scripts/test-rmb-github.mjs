import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { once } from "node:events";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import { createGitHubClient } from "../extensions/rmb-github.mjs";

const access = { token: "synthetic-read-token", principal: "installation-7", scope: "contents:read" };
const repository = "sample/project";
const tip = { repository, access, path: "branches/main", projection: "tip" };
const query = { repository, access, graphql: { query: "query Head($id: ID!) { node(id:$id) { id } }",
	operationName: "Head", variables: { id: "1" } } };
const first = "a".repeat(40), second = "b".repeat(40);
const branch = sha => ({ commit: { sha }, description: "private-description", diff: "private-diff", log: "private-ci-log" });
const ok = value => ({ known: true, value });

async function fixture(t) {
	const home = mkdtempSync(join(tmpdir(), "rmb-github-"));
	const cacheDirectory = join(home, "cache");
	const calls = [];
	const state = { value: branch(first), etag: '"one"', calls, home, cacheDirectory, db: join(cacheDirectory, "reads.sqlite") };
	const server = createServer(async (req, res) => {
		let body = "";
		for await (const chunk of req) body += chunk;
		const call = { path: req.url, headers: req.headers, method: req.method, body: body && JSON.parse(body),
			validator: req.headers["if-none-match"] };
		calls.push(call);
		const response = state.handle?.(call) ?? state;
		const { value, status, etag, headers, gate } = response;
		if (gate) {
			gate.arrived.resolve();
			await gate.release.promise;
		}
		if (etag) res.setHeader("etag", etag);
		res.writeHead(status ?? (etag && call.validator === etag ? 304 : 200), headers);
		res.end(JSON.stringify(value));
	});
	server.listen(0, "127.0.0.1");
	await once(server, "listening");
	t.after(() => {
		server.closeAllConnections();
		server.close();
		rmSync(home, { recursive: true, force: true });
	});
	const root = `http://127.0.0.1:${server.address().port}/`;
	state.client = options => createGitHubClient({ root, cacheDirectory, ...options });
	return state;
}

function delay() {
	return { arrived: Promise.withResolvers(), release: Promise.withResolvers() };
}

async function observe(client, question = tip) {
	const pass = client.considerance();
	try { return await pass.read(question); } finally { pass.close(); }
}

test("sessions revalidate the submitted pair, including a racing replacement and interrupted transaction", async t => {
	const endpoint = await fixture(t);
	const a = endpoint.client(), b = endpoint.client();
	assert.deepEqual(await observe(a), ok(first));
	assert.deepEqual(await observe(b), ok(first));
	const gate = endpoint.gate = delay();
	const racing = observe(a);
	await gate.arrived.promise;
	Object.assign(endpoint, { gate: null, value: branch(second), etag: '"two"' });
	assert.deepEqual(await observe(b), ok(second));
	gate.release.resolve();
	assert.deepEqual(await racing, ok(first));
	const interrupted = spawnSync(process.execPath, ["--input-type=module", "-e", `
		import { DatabaseSync } from 'node:sqlite';
		const db = new DatabaseSync(process.argv[1]);
		db.exec("BEGIN IMMEDIATE; UPDATE reads SET entry='interrupted'");
		process.exit(23);`, endpoint.db]);
	assert.equal(interrupted.status, 23);
	assert.deepEqual(await observe(b), ok(second));
	assert.deepEqual(endpoint.calls.map(c => c.validator), [undefined, '"one"', '"one"', '"one"', '"two"']);
	assert.equal(endpoint.calls[0].headers.authorization, `Bearer ${access.token}`);
});

test("GraphQL has exactly one query per Considerance and no disk result", async t => {
	const endpoint = await fixture(t);
	endpoint.value = { data: { node: { id: "private-node" } } };
	const a = endpoint.client();
	for (const session of [a, a, endpoint.client()]) {
		const pass = session.considerance();
		const result = await Promise.all([pass.read(query), pass.read(query)]);
		assert.deepEqual(result, [ok(endpoint.value.data), ok(endpoint.value.data)]);
		assert.deepEqual(await pass.read(query), result[0]);
		pass.close();
		assert.equal((await pass.read(query)).known, false);
	}
	assert.equal(endpoint.calls.length, 3);
	for (const call of endpoint.calls) {
		assert.equal(call.method, "POST");
		assert.equal(call.path, "/graphql");
		assert.deepEqual(call.body, query.graphql);
	}
	assert.throws(() => statSync(endpoint.db), { code: "ENOENT" });
});

test("identity includes access, repository, query, representation and GraphQL variables", async t => {
	const endpoint = await fixture(t);
	endpoint.handle = call => call.body ? { value: { data: call.body.variables } } : endpoint;
	const questions = [tip, ...["scope", "principal", "token"].map(field => ({ ...tip, access: { ...access, [field]: "other" } })),
		{ ...tip, repository: "sample/other" }, { ...tip, version: "2026-03-10" }, { ...tip, accept: "application/json" },
		{ ...tip, path: "branches/main?filter=open" }, { ...tip, path: "branches/main?page=2" }, query,
		{ ...query, graphql: { ...query.graphql, variables: { id: "2" } } }];
	const pass = endpoint.client().considerance();
	for (let i = 0; i < 2; i++) {
		const answers = await Promise.all(questions.map(q => pass.read(q)));
		assert.deepEqual(answers.slice(-2), [ok({ id: "1" }), ok({ id: "2" })]);
		assert.equal(endpoint.calls.length, questions.length);
	}
	assert.ok(endpoint.calls.every(c => !c.validator));
	const uncertain = { ...tip, access: { ...access, scope: "" } };
	await Promise.all([pass.read(uncertain), pass.read(uncertain)]);
	assert.equal(endpoint.calls.length, questions.length + 2);
	assert.equal((await pass.read({ ...query, graphql: { query: "mutation Write { update }" } })).known, false);
	assert.equal(endpoint.calls.length, questions.length + 2);
});

test("tip and comparison normalize full Git IDs and reject mixed widths", async t => {
	const endpoint = await fixture(t);
	const client = endpoint.client();
	const compare = { ...tip, path: "compare/main...head", projection: "comparison" };
	for (const width of [40, 64]) {
		const base = "A".repeat(width), mergeBase = "B".repeat(width);
		endpoint.handle = call => ({ etag: `"${width}"`, value: call.path.includes("compare") ?
			{ base_commit: { sha: base }, merge_base_commit: { sha: mergeBase }, status: "ahead" } : branch(base) });
		assert.deepEqual(await observe(client), ok(base.toLowerCase()));
		assert.deepEqual(await observe(client, compare), ok({ base: base.toLowerCase(), mergeBase: mergeBase.toLowerCase(), status: "ahead" }));
	}
	endpoint.handle = () => ({ value: { base_commit: { sha: first }, merge_base_commit: { sha: "B".repeat(64) }, status: "ahead" } });
	assert.equal((await observe(client, compare)).known, false);
});

test("ten consumers share a tip, not revision decisions or comparisons across a moved base", async t => {
	const endpoint = await fixture(t);
	const pass = endpoint.client().considerance();
	const revisions = Array(10).fill(1);
	const gate = endpoint.gate = delay();
	const readers = revisions.map(async (revision, index) => {
		const result = await pass.read(tip);
		return revisions[index] === revision ? result.value : undefined;
	});
	await gate.arrived.promise;
	revisions[3]++;
	gate.release.resolve();
	const expected = Array(10).fill(first);
	expected[3] = undefined;
	assert.deepEqual(await Promise.all(readers), expected);
	assert.deepEqual(await pass.read(tip), ok(first));
	assert.equal(endpoint.calls.length, 1);
	endpoint.handle = call => call.path.includes("/compare/") ? { value: { status: "ahead", base_commit: { sha: first },
		merge_base_commit: { sha: first } } } : endpoint;
	const comparisons = await Promise.all(revisions.map((_, index) => pass.read({ ...tip,
		path: `compare/${first}...head-${index}`, projection: "comparison" })));
	assert.ok(comparisons.every(result => result.known));
	assert.equal(new Set(endpoint.calls.slice(1).map(c => c.path)).size, 10);
	Object.assign(endpoint, { value: branch(second), etag: '"two"' });
	const final = await pass.read({ ...tip, fresh: true });
	assert.deepEqual(final, ok(second));
	assert.ok(comparisons.every(result => result.value.base !== final.value));
	assert.equal(endpoint.calls.length, 12);
});

test("submission and resolution fence late replies, CI lists, comparisons and pending verifications", async t => {
	const endpoint = await fixture(t);
	const client = endpoint.client(), pass = client.considerance();
	const list = { ...tip, path: "actions/runs", projection: "json" };
	const compare = { ...list, path: "compare/main...head" };
	await Promise.all([pass.read(list), pass.read(compare)]);
	const before = endpoint.gate = delay();
	const late = pass.read(tip);
	await before.arrived.promise;
	const resolve = client.beginWrite();
	const during = endpoint.gate = delay();
	const pending = pass.read(tip);
	await during.arrived.promise;
	endpoint.gate = null;
	await Promise.all([pass.read(tip), pass.read(tip), pass.read(list), pass.read(compare)]);
	assert.equal(endpoint.calls.length, 8);
	resolve();
	Object.assign(endpoint, { value: branch(second), etag: '"two"' });
	before.release.resolve();
	during.release.resolve();
	assert.deepEqual(await Promise.all([late, pending]), [{ known: false }, { known: false }]);
	assert.deepEqual(await pass.read(tip), ok(second));
	for (const q of [list, compare]) assert.deepEqual(await pass.read(q), ok(branch(second)));
	assert.equal(endpoint.calls.length, 11);
	assert.equal(endpoint.calls[8].validator, undefined);
});

test("page one cannot establish page two; only projected facts survive", async t => {
	const endpoint = await fixture(t);
	const comments = { ...tip, path: "issues/1/comments", projection: "comments" };
	const fact = id => ({ id, updated_at: "2026-01-01T00:00:00Z" });
	const page = id => ({ etag: `"page-${id}"`, value: [{ ...fact(id), body: "private-comment" }] });
	const client = endpoint.client({ now: () => 1000 });
	await observe(client);
	let last = page(2);
	endpoint.handle = call => call.path.endsWith("page=2") ? last : { ...page(1), headers: { link: `<?page=2>; rel="next"` } };
	assert.deepEqual(await observe(client, comments), ok([fact(1), fact(2)]));
	last = page(3);
	assert.deepEqual(await observe(client, comments), ok([fact(1), fact(3)]));
	last = { status: 404 };
	assert.deepEqual(await observe(client, comments), { known: false, reason: "failed", retryAt: 11000 });
	assert.deepEqual(endpoint.calls.slice(1).map(c => c.validator), [undefined, undefined, '"page-1"', '"page-2"', '"page-1"', '"page-3"']);
	const bytes = readFileSync(endpoint.db);
	for (const secret of [access.token, "private-comment", "private-description", "private-ci-log", "private-diff"]) {
		assert.ok(!bytes.includes(secret));
	}
});

test("GraphQL authorization and rate errors are failed reads, partial responses are insufficient", async t => {
	const endpoint = await fixture(t);
	let now = 1000;
	const client = endpoint.client({ now: () => now });
	endpoint.handle = () => ({ value: { errors: [{ type: "FORBIDDEN" }] } });
	assert.deepEqual(await observe(client, query), { known: false, reason: "failed", retryAt: 11000 });
	now = 11000;
	endpoint.handle = () => ({ value: { errors: [{ type: "RATE_LIMITED" }] } });
	assert.deepEqual(await observe(client, query), { known: false, reason: "failed", retryAt: 71000 });
	now = 71000;
	endpoint.handle = () => ({ value: { data: {}, errors: [{ type: "OTHER" }] } });
	assert.deepEqual(await observe(client, query), { known: false, reason: "insufficient", retryAt: 91000 });
});

test("wrapped inventories require all pages and matching total counts", async t => {
	const endpoint = await fixture(t);
	const client = endpoint.client({ now: () => 1000 });
	const question = { ...tip, path: "actions/runs?per_page=1", projection: "collection:workflow_runs" };
	endpoint.handle = call => call.path.includes("page=2")
		? { value: { total_count: 2, workflow_runs: [{ id: 2 }] } }
		: { value: { total_count: 2, workflow_runs: [{ id: 1 }] }, headers: { link: "<?per_page=1&page=2>; rel=\"next\"" } };
	assert.deepEqual(await observe(client, question), ok([{ id: 1 }, { id: 2 }]));
	endpoint.handle = () => ({ value: { total_count: 2, workflow_runs: [] } });
	assert.deepEqual(await observe(client, question), { known: false, reason: "insufficient", retryAt: 11000 });
});

test("eviction, cache loss and insecure directories leave separate durable state intact", async t => {
	const endpoint = await fixture(t);
	const durable = join(endpoint.home, "obligations.sqlite");
	writeFileSync(durable, "pending", { mode: 0o600 });
	const session = endpoint.client();
	await observe(session);
	for (const path of [endpoint.cacheDirectory, endpoint.db, durable]) assert.equal(statSync(path).mode & 0o077, 0);
	const db = new DatabaseSync(endpoint.db);
	db.exec(`WITH RECURSIVE keys(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM keys WHERE i<512)
		INSERT INTO reads SELECT i, '{}' FROM keys`);
	db.close();
	await observe(session, { ...tip, path: "branches/other" });
	assert.deepEqual(await observe(session), ok(first));
	rmSync(endpoint.cacheDirectory, { recursive: true });
	assert.deepEqual(await observe(session), ok(first));
	chmodSync(endpoint.cacheDirectory, 0o755);
	assert.deepEqual(await observe(session), ok(first));
	chmodSync(endpoint.cacheDirectory, 0o700);
	mkdirSync(join(endpoint.home, ".git"));
	assert.deepEqual(await observe(session), ok(first));
	assert.deepEqual(endpoint.calls.map(c => c.validator), Array(6).fill(undefined));
	assert.equal(readFileSync(durable, "utf8"), "pending");
});

test("no-store, missing validators and failed observations never supply stale evidence", async t => {
	const endpoint = await fixture(t);
	let now = 1000;
	const client = endpoint.client({ now: () => now });
	endpoint.headers = { "cache-control": "no-store" };
	const pass = client.considerance();
	await pass.read(tip);
	await pass.read(tip);
	endpoint.headers = {};
	endpoint.handle = () => endpoint.calls.length === 3 ? { status: 304 } : endpoint;
	assert.deepEqual(await observe(client), ok(first));
	assert.deepEqual(endpoint.calls.map(c => c.validator), Array(4).fill(undefined));
	for (const [failure, delayMs] of [[{ status: 401 }, 10000], [{ value: {} }, 20000], [{ status: 500 }, 40000],
		[{ status: 502 }, 80000], [{ status: 503 }, 120000]]) {
		endpoint.handle = () => failure;
		const expected = { known: false, reason: failure.value ? "insufficient" : "failed", retryAt: now + delayMs };
		assert.deepEqual(await observe(client), expected);
		assert.equal(endpoint.calls.at(-1).validator, '"one"');
		now = expected.retryAt - 1;
		const count = endpoint.calls.length;
		assert.deepEqual(await observe(client), expected);
		assert.equal(endpoint.calls.length, count);
		now++;
	}
	endpoint.handle = null;
	assert.deepEqual(await observe(client), ok(first));
	const gate = delay();
	endpoint.handle = () => ({ gate });
	assert.deepEqual(await observe(endpoint.client({ timeout: 100, now: () => now })), { known: false, reason: "failed", retryAt: now + 10000 });
	gate.release.resolve();
	assert.equal(endpoint.calls.length, 11);
});

test("a rate limit blocks new requests but not completed or in-flight reads in the pass", async t => {
	const endpoint = await fixture(t);
	const pass = endpoint.client({ now: () => 1000 }).considerance();
	assert.deepEqual(await pass.read(tip), ok(first));
	const gate = endpoint.gate = delay();
	const other = { ...tip, path: "branches/other" };
	const pending = pass.read(other);
	await gate.arrived.promise;
	endpoint.handle = () => ({ status: 429, headers: { "retry-after": "30" } });
	const limited = { known: false, reason: "failed", retryAt: 31000 };
	assert.deepEqual(await pass.read(query), limited);
	assert.deepEqual(await pass.read(tip), ok(first));
	const shared = pass.read(other);
	gate.release.resolve();
	assert.deepEqual(await Promise.all([pending, shared]), [ok(first), ok(first)]);
	assert.deepEqual(await pass.read({ ...tip, fresh: true }), limited);
	assert.equal(endpoint.calls.length, 3);
});

test("rate deadlines apply across passes, even to fresh verification", async t => {
	const endpoint = await fixture(t);
	let now = 100000;
	const client = endpoint.client({ now: () => now });
	await observe(client);
	endpoint.status = 429;
	endpoint.headers = { "retry-after": "5", "x-ratelimit-remaining": "0", "x-ratelimit-reset": "110" };
	assert.deepEqual(await observe(client), { known: false, reason: "failed", retryAt: 110000 });
	now = 109999;
	assert.deepEqual(await observe(client, { ...tip, fresh: true }), { known: false, reason: "failed", retryAt: 110000 });
	assert.equal(endpoint.calls.length, 2);
	now++;
	Object.assign(endpoint, { status: 200, headers: {}, value: branch(second), etag: '"two"' });
	assert.deepEqual(await observe(client), ok(second));
	assert.equal(endpoint.calls.length, 3);
});
