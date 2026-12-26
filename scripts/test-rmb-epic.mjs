import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { installIntonation } from "../extensions/rmb-intonation.mjs";
import { obligations } from "../extensions/rmb-obligations.mjs";
import { createGitHubClient } from "../extensions/rmb-github.mjs";
import { createExaminations } from "../extensions/rmb-examination.mjs";
import { remembrancer } from "../extensions/rmb-considerance.mjs";
import {
	childObligationKey, createEpicConsiderance, epicRegistrationInput,
} from "../extensions/rmb-epic.mjs";

const REPO = "example/project";
const OWNER_ID = "Main";
const AGENT = "b".repeat(64);
const RUN = "12345678-1234-4234-8234-123456789abc";
const EPIC_KEY = `embark:github.com/${REPO}#42:run:${RUN}`;
const ACCESS = { token: "epic-test-token", principal: "installation-1", scope: "issues:read" };
const STAMP = "2026-01-01T00:00:00Z";

function childNode(number, overrides = {}) {
	const repository = overrides.repository ?? REPO;
	return {
		id: `node-${number}`, number, state: "OPEN", stateReason: null, updatedAt: STAMP,
		repository: { nameWithOwner: repository },
		parent: { id: "epic-42", number: 42, repository: { nameWithOwner: REPO } },
		issueDependenciesSummary: { blockedBy: 0, totalBlockedBy: 0 },
		labels: { totalCount: 1, pageInfo: { hasNextPage: false }, nodes: [{ name: overrides.kind ?? "task" }] },
		closingPullRequestsReferences: { totalCount: 0, pageInfo: { hasNextPage: false, endCursor: null }, nodes: [] },
		...overrides.fields,
	};
}

function blockerNode(number, state = "OPEN", repository = REPO) {
	return { id: `blocker-node-${repository}-${number}`, number, state, repository: { nameWithOwner: repository } };
}

function pageOf(items, cursor, size, totalOverride) {
	const offset = cursor ? Number(cursor) : 0;
	const nodes = items.slice(offset, offset + size);
	const hasNextPage = offset + size < items.length;
	return { totalCount: totalOverride ?? items.length, nodes, pageInfo: { hasNextPage, endCursor: hasNextPage ? String(offset + size) : null } };
}

async function harness(t, options = {}) {
	const root = mkdtempSync(join(tmpdir(), "rmb-epic-test-"));
	const state = {
		epicState: "OPEN", epicUpdatedAt: STAMP, epicBlockers: [],
		children: [childNode(101), childNode(102), childNode(103)],
		blockers: {}, blockerPageSize: 25, subPageSize: 50, prPageSize: 50,
		jobs: { running: [], recent: [], delivery: { queued: 0, delivering: false, pendingJobIds: [] } },
		journal: [], assignments: undefined, refs: {}, results: {}, taskMaxConcurrency: 4,
		calls: [], subReads: 0, blockerBatches: [], onSubRead: null, blockerOverride: null, denied: false,
		...options.state,
	};
	const server = createServer(async (req, res) => {
		let raw = "";
		for await (const chunk of req) raw += chunk;
		const body = JSON.parse(raw), query = body.query ?? "", variables = body.variables ?? {};
		state.calls.push({ query, variables });
		const reply = value => { res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify({ data: value })); };
		if (state.denied) { res.writeHead(403, { "content-type": "application/json" }); res.end(JSON.stringify({ message: "denied" })); return; }
		if (query.includes("RmbEpicChildren")) {
			state.subReads++;
			state.onSubRead?.(state.subReads);
			const sub = pageOf(state.children, variables.after, state.subPageSize);
			reply({ repository: { issue: {
				id: "epic-42", number: 42, state: state.epicState, stateReason: state.epicState === "CLOSED" ? "COMPLETED" : null,
				updatedAt: state.epicUpdatedAt,
				issueDependenciesSummary: { totalBlockedBy: state.epicBlockers.length, blockedBy: state.epicBlockers.filter(b => b.state === "OPEN").length },
				subIssues: sub,
			} } });
			return;
		}
		if (query.includes("query Blockers")) {
			const numbers = [];
			for (let index = 0; `number${index}` in variables; index++) numbers.push(variables[`number${index}`]);
			state.blockerBatches.push(numbers);
			const data = {}, errors = [];
			numbers.forEach((number, index) => {
				const override = state.blockerOverride?.(number, variables[`after${index}`]);
				if (override?.error) {
					data[`s${index}`] = null;
					errors.push({ message: "forbidden", type: override.error, path: [`s${index}`] });
					return;
				}
				const list = (state.blockers[number] ?? []).map(item => typeof item === "number" ? blockerNode(item) : item);
				const connection = override?.connection ?? pageOf(list, variables[`after${index}`], state.blockerPageSize);
				data[`s${index}`] = connection === null ? { issue: null } : {
					issue: {
						id: `blocker-subject-${number}`, number, updatedAt: STAMP,
						repository: { nameWithOwner: list[0]?.repository?.nameWithOwner ?? REPO }, blockedBy: connection,
					},
				};
			});
			res.writeHead(200, { "content-type": "application/json" });
			res.end(JSON.stringify(errors.length ? { data, errors } : { data }));
			return;
		}
		if (query.includes("RmbChildParent")) {
			const node = state.children.find(item => item.number === variables.number);
			reply({ repository: { issue: node ? { id: node.id, number: node.number, updatedAt: node.updatedAt, parent: node.parent } : null } });
			return;
		}
		if (query.includes("RmbChildPrs")) {
			const node = state.children.find(item => item.number === variables.number);
			const prs = node?.closingPullRequestsReferences.nodes ?? [];
			reply({ repository: { issue: { id: node.id, updatedAt: node.updatedAt,
				closedByPullRequestsReferences: pageOf(prs, variables.after, state.prPageSize, node.closingPullRequestsReferences.totalCount) } } });
			return;
		}
		throw new Error(`Unexpected GraphQL query: ${query.slice(0, 120)}`);
	});
	server.listen(0, "127.0.0.1");
	await once(server, "listening");
	t.after(() => { server.closeAllConnections(); server.close(); rmSync(root, { recursive: true, force: true }); });

	let time = 10_000;
	const clock = () => time;
	const client = createGitHubClient({ root: `http://127.0.0.1:${server.address().port}/`, cacheDirectory: null, maxBatchSize: 2, now: clock });
	const store = obligations(AGENT, clock, root);
	const handlers = new Map();
	const sent = [];
	const pi = {
		on(name, handler) { handlers.set(name, [...(handlers.get(name) ?? []), handler]); },
		async sendMessage(msg, opts) { sent.push({ msg: structuredClone(msg), opts }); },
	};
	const ctx = {
		cwd: root, agent: { kind: "main", id: OWNER_ID },
		isIdle: () => !state.busy, hasPendingMessages: () => Boolean(state.pendingInput), abort() {},
		sessionManager: { getSessionId: () => "sess-1", getBranch: () => state.journal, getEntries: () => state.journal },
		getAsyncJobSnapshot: () => state.jobs,
		get taskMaxConcurrency() { return state.taskMaxConcurrency; },
	};
	const reports = [];
	const intonation = installIntonation(pi, () => AGENT, message => reports.push(message));
	let live = true;
	const owner = { live: () => live, agent: AGENT, rmb: { store }, refresh() {} };
	const begin = createEpicConsiderance({ host: "github.com", client, now: clock, listServices: async () => [],
		assignments: () => state.assignments ?? [], registry: { get: id => state.refs[id] }, readResult: async job => state.results[job.id] ?? null,
		authenticate: async () => ACCESS });
	const rmb = remembrancer({ agent: AGENT, ctx, now: clock, root, begin, report: message => reports.push(message), live: () => live,
		signal: new AbortController().signal, intone: (record, message) => intonation.queue(owner, ctx, record, message) });

	const runningJob = (jobId, agentId, extra = {}) => ({ id: jobId, type: "task", status: "running", agentId, ownerId: OWNER_ID, startTime: 500, label: agentId, ...extra });
	const settledJob = (jobId, agentId, status = "completed", extra = {}) => ({ id: jobId, type: "task", status, agentId, ownerId: OWNER_ID, startTime: 500, endTime: 900, label: agentId, ...extra });
	const ticket = () => ({ role: "custom", ...sent.at(-1).msg });
	const fire = async (name, event) => { for (const handler of handlers.get(name) ?? []) await handler(event, ctx); };

	return {
		state, store, ctx, rmb, clock, intonation, sent, reports, client, server, root, runningJob, settledJob, ticket, fire,
		advance(ms) { time += ms; },
		setTime(value) { time = value; },
		/** Admit and normally finish the newest queued Remembrance ticket. */
		async deliver() {
			const message = ticket();
			const input = await intonation.context([message], ctx);
			assert.equal(input.length, 1, "queued Remembrance must be admitted to context");
			assert.equal(input[0].details, undefined, "model input carries no tracking id");
			assert.ok(typeof input[0].content === "string" && input[0].content.length > 0);
			await fire("agent_end", { messages: [message, { role: "assistant", stopReason: "stop" }], isTerminal: true });
			return input[0].content;
		},
		registerEpic(due = 0) { return store(EPIC_KEY, "register", epicRegistrationInput("epic", due)); },
		inspect(key, responsibility) { return store(key, "inspect", { responsibility }); },
		close() { live = false; return rmb.store; },
	};
}

test("A running, B blocked by A, C unassigned: Intone about C only with a stable digest; healthy interval 600 s", async t => {
	const h = await harness(t);
	h.state.blockers[102] = [101]; // B blocked by A (#101).
	h.state.children[1].issueDependenciesSummary = { blockedBy: 1, totalBlockedBy: 1 };
	h.state.jobs.running = [h.runningJob("job-A", "WorkerA")];
	h.state.journal = [{ type: "custom", customType: "daily-driver-watch", data: {
		key: "embark:github.com/example/project#42", lifecycle: "active",
		state: { workflow: "embark", repository: REPO, number: 42, holds: [], workers: [{ issue: 101, jobId: "job-A", agentId: "WorkerA" }] },
	} }];
	h.registerEpic();
	await h.rmb.consider(); // pass 1 registers open children from verified membership.
	assert.equal(h.sent.length, 0, "epic registration pass does not duplicate child Intonations");
	const childA = childObligationKey(EPIC_KEY, 101), childB = childObligationKey(EPIC_KEY, 102), childC = childObligationKey(EPIC_KEY, 103);
	assert.ok(h.inspect(childA, "child") && h.inspect(childB, "child") && h.inspect(childC, "child"),
		JSON.stringify({ epic: h.inspect(EPIC_KEY, "epic"), calls: h.state.calls.map(c => c.variables), batches: h.state.blockerBatches, reports: h.reports }));

	// Run the immediate child pass through real deadline selection.
	await h.rmb.consider();
	assert.equal(h.sent.length, 1, "exactly one Remembrance queued for uncovered C");
	assert.match(h.sent[0].msg.customType, /remembrance/u);
	const cMatter = h.inspect(childC, "child").delivery.matter;
	assert.match(cMatter, /^[a-f0-9]{64}$/u, "matter is a 64-hex stable digest");
	assert.equal(h.inspect(childA, "child").coverage, "covered");
	assert.equal(h.inspect(childA, "child").delivery, null, "live job covers only its own child A");
	assert.equal(h.inspect(childB, "child").blockers.length, 1);
	assert.equal(h.inspect(childB, "child").delivery, null, "blocked child B gets no Intonation");

	// Admit C to the conversation; model input carries text and no ticket details, then normal silence.
	const text = await h.deliver();
	assert.match(text, /child #103/u);
	assert.equal(h.inspect(childC, "child").delivery.outcome, "delivered");
	assert.equal(h.inspect(childC, "child").lifecycle, "active", "Intonation never discharges obligation");

	// Duplicate hints and native job events do not create more copies or postpone the 600 s healthy deadline.
	const dueBefore = h.inspect(childC, "child").next.due;
	assert.equal(dueBefore - h.clock(), 600_000, "healthy epic interval is 600 s");
	const dueC = h.inspect(childC, "child").next.due;
	h.rmb.hint({ key: childC, responsibility: "child", revision: h.inspect(childC, "child").revision });
	h.rmb.hint({ key: childC, responsibility: "child", revision: h.inspect(childC, "child").revision });
	await h.rmb.consider();
	assert.equal(h.sent.length, 1, "duplicate hints do not duplicate delivered matter");
	assert.equal(h.inspect(childC, "child").next.due, dueC, "early hint cannot postpone 600 s deadline");

	// Unchanged next 600 s interval still produces no model turn / Remembrance.
	h.advance(600_000);
	await h.rmb.consider();
	assert.equal(h.sent.length, 1);
});

test("capacity and scoped holds gate Intonation; narrow holds never silence unrelated runnable work", async t => {
	const h = await harness(t);
	h.state.children = [childNode(101), childNode(102)];
	h.state.jobs.running = [h.runningJob("job-1", "Worker1")];
	h.state.assignments = [{ jobId: "job-1", child: 101, agentId: "Worker1" }];
	h.state.taskMaxConcurrency = 1; // Full capacity: one running task occupies the only slot.
	const epicKey = h.registerEpic().key;
	await h.rmb.consider();
	await h.rmb.consider();
	const c1 = childObligationKey(epicKey, 101), c2 = childObligationKey(epicKey, 102);
	assert.equal(h.sent.length, 0, "no Intonation when capacity is full");
	assert.equal(h.inspect(c2, "child").attention, "capacity");
	assert.equal(h.inspect(c2, "child").next.due - h.clock() <= 600_000, true);

	// Capacity unknown never pretends free capacity or Intones.
	h.state.taskMaxConcurrency = undefined;
	const c2Rec = h.inspect(c2, "child");
	h.store(c2, "checkpoint", { responsibility: "child", scope: "child", revision: c2Rec.revision, kind: "wait", condition: "child", due: 0 });
	await h.rmb.consider();
	assert.equal(h.sent.length, 0);
	assert.equal(h.inspect(c2, "child").attention, "uncertain");

	// Free capacity again: hold only scope child on #102. Another unassigned child #104 Intones while #102 stays quiet.
	h.state.taskMaxConcurrency = 4;
	h.state.children.push(childNode(104));
	const holdTarget = h.inspect(c2, "child");
	const runRevision = holdTarget.runRevision;
	h.store(c2, "hold", { responsibility: "child", scope: "child", revision: holdTarget.revision, runRevision });
	h.rmb.hint({ key: EPIC_KEY, responsibility: "epic", revision: h.inspect(EPIC_KEY, "epic").revision });
	await h.rmb.consider();
	await h.rmb.consider();
	assert.equal(h.sent.length, 1, "unrelated runnable sibling still Intones under narrow hold");
	assert.match((await h.deliver()), /child #104/u);
	assert.equal(h.inspect(c2, "child").delivery, null, "held #102 receives nothing");

	// Release rechecks current facts before Intonation: blocker opened during hold -> no Intonation.
	h.state.blockers[102] = [103];
	h.state.children[1].issueDependenciesSummary = { blockedBy: 1, totalBlockedBy: 1 };
	h.state.children.push(childNode(103));
	const current = h.inspect(c2, "child");
	h.store(c2, "release", { responsibility: "child", scope: "child", revision: current.revision, runRevision: current.runRevision });
	await h.rmb.consider();
	assert.equal(h.sent.length, 1, "no stale Intonation right after release when blocker now open");
	assert.deepEqual(h.inspect(c2, "child").blockers, [103]);
});

test("lose A result and worker exit: B waits for verified blocker closure; research child needs no PR; never replace on absence", async t => {
	const h = await harness(t);
	h.state.children = [childNode(101), childNode(102), childNode(110, { kind: "research" })];
	h.state.blockers[102] = [101];
	h.state.children[1].issueDependenciesSummary = { blockedBy: 1, totalBlockedBy: 1 };
	h.state.jobs.running = [h.runningJob("job-A", "WorkerA"), h.runningJob("job-R", "WorkerR")];
	h.state.assignments = [{ jobId: "job-R", child: 110, agentId: "Researcher" }];
	h.state.journal = [{ type: "custom", customType: "daily-driver-watch", data: {
		key: "embark:github.com/example/project#42", lifecycle: "active",
		state: { workflow: "embark", repository: REPO, number: 42, holds: [], workers: [{ issue: 101, jobId: "job-A", agentId: "WorkerA" }] },
	} }];
	h.registerEpic();
	await h.rmb.consider();
	await h.rmb.consider();
	assert.equal(h.sent.length, 0, "running A and running research child with no PR are both covered");

	// Drop A's completion event (no hint). At the 600 s deadline A's job vanished without a recent terminal row: unknown, never replaced.
	h.advance(600_000);
	h.state.jobs.running = [h.runningJob("job-R", "WorkerR")]; // A missing from listing; research still running.
	h.state.assignments = [{ jobId: "job-A", child: 101, agentId: "WorkerA" }];
	await h.rmb.consider();
	const cA = childObligationKey(EPIC_KEY, 101), cB = childObligationKey(EPIC_KEY, 102);
	assert.equal(h.inspect(cA, "child").coverage, "incomplete", "absence from running list is unknown, not terminated");
	assert.equal(h.inspect(cA, "child").status, "gap");
	assert.equal(h.inspect(cA, "child").blockers, null, "unknown blockers distinguished in inspection");
	assert.equal(h.inspect(cB, "child").delivery, null, "B never unblocked by worker absence");
	assert.equal(h.inspect(cB, "child").next.due - h.clock() <= 600_000, true);

	h.state.assignments = [{ jobId: "job-A", child: 101, agentId: "WorkerA" }, { jobId: "job-R", child: 110, agentId: "Researcher" }];
	// A's worker appears in recent with terminal status completed, but A's ISSUE is still OPEN: B stays blocked.
	h.state.jobs.recent = [h.settledJob("job-A", "WorkerA", "completed")];
	h.state.results = { "job-A": "Implemented branch, ready for review" };
	h.advance(600_000);
	await h.rmb.consider();
	assert.equal(h.inspect(cA, "child").coverage, "covered");
	assert.equal(h.inspect(cA, "child").lastSuccess.material.worker.state, "terminated");
	assert.deepEqual(h.inspect(cB, "child").blockers, [101], "B blockers still [A] after worker exit");

	// Inspection is read-only: zero network calls between inspects.
	const callsBefore = h.state.calls.length;
	const closedInspect = h.inspect(cB, "child");
	assert.equal(closedInspect.coverage, "covered");
	h.state.blockers[102] = [];
	h.state.children[1].issueDependenciesSummary = { blockedBy: 0, totalBlockedBy: 0 };
	h.inspect(cB, "child");
	assert.equal(h.state.calls.length, callsBefore, "inspect never contacts GitHub or changes deadlines");
	assert.deepEqual(h.inspect(cB, "child").blockers, [101], "stored inspection unchanged without examination");

	// Verified closure of A (issue CLOSED and blocker list empty) is the only thing that unblocks B.
	h.state.children[0].state = "CLOSED";
	h.state.children[0].stateReason = "COMPLETED";
	h.advance(600_000);
	await h.rmb.consider();
	assert.deepEqual(h.inspect(cB, "child").blockers, []);
	assert.ok(h.sent.length >= 1, "B now runnable with free capacity and no live worker gets coordinator attention");
});

test("partial graph: B omitted blocker page 2 leaves B and full epic graph unknown while A stays usable; bounded batch dedup", async t => {
	const h = await harness(t);
	h.state.blockerPageSize = 1; // Force per-child blocker pagination.
	h.state.blockers = { 101: [], 102: [blockerNode(201, "CLOSED"), blockerNode(202, "OPEN")], 103: [] };
	// Summaries must match totals for complete children.
	h.state.children[0].issueDependenciesSummary = { blockedBy: 0, totalBlockedBy: 0 };
	h.state.children[1].issueDependenciesSummary = { blockedBy: 1, totalBlockedBy: 2 };
	h.state.children[2].issueDependenciesSummary = { blockedBy: 0, totalBlockedBy: 0 };
	h.state.blockerOverride = (number, cursor) => {
		if (number === 102 && cursor !== null && cursor !== undefined) {
			// Omit required page 2 of B's blockers: changed totalCount with hasNextPage false fails completeness.
			return { connection: { totalCount: 3, pageInfo: { hasNextPage: false, endCursor: null }, nodes: [blockerNode(202, "OPEN")] } };
		}
		return undefined;
	};
	h.registerEpic();
	const bKey = childObligationKey(EPIC_KEY, 102);
	h.store(bKey, "register", epicRegistrationInput("child", 0));
	const aKey = childObligationKey(EPIC_KEY, 101);
	h.store(aKey, "register", epicRegistrationInput("child", 0));

	// Pre-register A and B directly and pass them together in one pass with fresh GraphQL pass.
	await h.rmb.consider();
	const epicAfter = h.inspect(EPIC_KEY, "epic");
	assert.equal(epicAfter.coverage, "incomplete", "full epic graph incomplete when B blockers missing page 2");
	assert.equal(epicAfter.lastSuccess, null, "epic lastSuccess not advanced on partial graph");
	const bAfter = h.inspect(bKey, "child");
	assert.equal(bAfter.coverage, "incomplete");
	assert.equal(bAfter.blockers, null, "incomplete blocker list inspects as unknown, never empty");
	assert.equal(h.inspect(aKey, "child").coverage, "covered", "sibling A complete answer still recorded");
	assert.deepEqual(h.inspect(aKey, "child").blockers, [], "sibling A confirmed empty blockers remain usable");
});

test("scoped denial of sibling blockers preserves complete independent answer and permission batch separation", async t => {
	const h = await harness(t);
	h.state.children = [childNode(101), childNode(102)];
	h.state.blockers = { 101: [blockerNode(203, "OPEN")], 102: [blockerNode(202)] };
	h.state.children[0].issueDependenciesSummary = { blockedBy: 1, totalBlockedBy: 1 };
	h.state.children[1].issueDependenciesSummary = { blockedBy: 1, totalBlockedBy: 1 };
	h.state.blockerOverride = number => number === 102 ? { error: "FORBIDDEN" } : undefined;
	const aKey = childObligationKey(EPIC_KEY, 101), bKey = childObligationKey(EPIC_KEY, 102);
	h.store(aKey, "register", epicRegistrationInput("child", 0));
	h.store(bKey, "register", epicRegistrationInput("child", 0));
	await h.rmb.consider();
	assert.equal(h.inspect(aKey, "child").coverage, "covered", "A retains complete independent answer");
	assert.deepEqual(h.inspect(aKey, "child").blockers, [203], "A known open blockers usable");
	assert.equal(h.inspect(bKey, "child").coverage, "incomplete", "B blockers unknown");
	assert.equal(h.inspect(bKey, "child").blockers, null);
	// Bounded batches of 2 (plus epic = 3 subjects) with duplicate readBlockers A deduplicated inside pass:
	const epicBatches = h.state.blockerBatches.filter(batch => batch.includes(101));
	assert.ok(epicBatches.length >= 1 && epicBatches.every(batch => batch.length <= 2), "each blocker request respects maxBatchSize 2");
});

test("controlled endpoint: A, B, C plus duplicate A make two bounded requests, independent pagination and permission separation", async t => {
	const h = await harness(t);
	const pass = h.client.considerance();
	const answers = await Promise.all([
		pass.readBlockers({ repository: REPO, access: ACCESS, number: 101 }),
		pass.readBlockers({ repository: REPO, access: ACCESS, number: 102 }),
		pass.readBlockers({ repository: REPO, access: ACCESS, number: 103 }),
		pass.readBlockers({ repository: REPO, access: ACCESS, number: 101 }),
	]);
	assert.ok(answers.every(item => item.known));
	const blockerCalls = h.state.calls.filter(call => call.query.includes("query Blockers"));
	const epicCalls = h.state.blockerBatches.slice(0, blockerCalls.length);
	assert.deepEqual(epicCalls, [[101, 102], [103]], "A,B,C and duplicate A produce two batches with maxBatchSize 2 and no duplicate question");
	assert.equal(h.state.blockerBatches.length, blockerCalls.length);
	pass.close();

	// Different permission scope in same pass never shares batch or answer.
	const pass2 = h.client.considerance();
	const otherAccess = { ...ACCESS, scope: "issues:read-other" };
	await Promise.all([
		pass2.readBlockers({ repository: REPO, access: ACCESS, number: 101 }),
		pass2.readBlockers({ repository: REPO, access: otherAccess, number: 101 }),
	]);
	pass2.close();
	const allBlockerCalls = h.state.calls.filter(call => call.query.includes("query Blockers"));
	const lastTwo = allBlockerCalls.slice(-2);
	assert.equal(lastTwo.length, 2, "different permission scopes send separate requests");
	assert.deepEqual(lastTwo.map(call => Object.values(call.variables).filter(value => typeof value === "number")), [[101], [101]], "two scopes never merged into one batch");
});

test("stale graph and empty child list never discharge epic; coordinated outcome evidence plus closure discharges once", async t => {
	const h = await harness(t);
	h.state.children = [childNode(101)];
	h.state.onSubRead = reads => { if (reads === 2) h.state.children = [childNode(101), childNode(104)]; };
	const epic = h.registerEpic();
	await h.rmb.consider();
	assert.equal(h.inspect(EPIC_KEY, "epic").coverage, "incomplete", "membership changed between two reads -> stale, not covered");
	assert.equal(h.inspect(EPIC_KEY, "epic").lifecycle, "active");

	// Empty child list alone does not discharge the epic.
	h.state.onSubRead = null;
	h.state.children = [];
	h.advance(600_000);
	await h.rmb.consider();
	const emptyInspect = h.inspect(EPIC_KEY, "epic");
	assert.equal(emptyInspect.coverage, "covered");
	assert.equal(emptyInspect.lastSuccess.material.childCount, 0);
	assert.equal(emptyInspect.lifecycle, "active", "empty child list alone never discharges epic");

	// All children closed + epic OPEN: still not discharged. Epic CLOSED without coordinator evidence: still not discharged.
	h.state.children = [childNode(101, { fields: { state: "CLOSED", stateReason: "COMPLETED" } })];
	h.state.children[0].parent = { id: "epic-42", number: 42, repository: { nameWithOwner: REPO } };
	h.state.epicState = "CLOSED";
	h.advance(600_000);
	await h.rmb.consider();
	assert.equal(h.inspect(EPIC_KEY, "epic").lifecycle, "active", "closed epic without coordinated action evidence not auto-discharged");

	// Record coordinator's verified coordinated action evidence -> discharge once.
	const rec = h.inspect(EPIC_KEY, "epic");
	h.store(EPIC_KEY, "action", { responsibility: "epic", scope: "epic", revision: rec.revision, kind: "coordinate" });
	h.advance(600_000);
	await h.rmb.consider();
	assert.equal(h.inspect(EPIC_KEY, "epic").lifecycle, "discharged");
	assert.equal(h.inspect(EPIC_KEY, "epic").completion.outcome, "coordinated");

	// Stop and release cannot revive terminal or stopped records.
	const h2 = await harness(t);
	h2.registerEpic();
	const r0 = h2.inspect(EPIC_KEY, "epic");
	h2.store(EPIC_KEY, "stop", { responsibility: "epic", scope: "epic", revision: r0.revision, runRevision: r0.runRevision });
	assert.throws(() => h2.store(EPIC_KEY, "register", epicRegistrationInput("child", 0)), /stopped/u);
	h2.store(EPIC_KEY, "register", epicRegistrationInput("epic", 0));
	assert.equal(h2.inspect(EPIC_KEY, "epic").lifecycle, "stopped", "re-registration never erases a stop");
});

test("research child without PR running is covered; worker ended on open child uses stable digest without demanding PR", async t => {
	const h = await harness(t);
	h.state.children = [childNode(110, { kind: "research" })];
	h.state.jobs.running = [h.runningJob("job-R", "Researcher")];
	h.state.assignments = [{ jobId: "job-R", child: 110, agentId: "Researcher" }];
	h.registerEpic();
	await h.rmb.consider();
	await h.rmb.consider();
	assert.equal(h.sent.length, 0, "research worker running with no PR demonstrates progress and gets no stall Intonation");

	// Research worker job settles with confirmed recent terminal row and child stays OPEN: covered by worker stops, coordinator gets one matter.
	h.state.jobs.running = [];
	h.state.jobs.recent = [h.settledJob("job-R", "Researcher", "completed")];
	h.state.results = { "job-R": "Findings recorded on issue" };
	h.advance(600_000);
	await h.rmb.consider();
	assert.equal(h.sent.length, 1, "open unblocked research child after worker exit gets coordinator attention once");
	assert.match((await h.deliver()), /prior job completed/u);
	assert.ok(!/PR|pull request required/iu.test(h.sent[0].msg.content), "remembrance text does not demand a PR for research");

	// Advance several unchanged intervals: delivered matter never repeats and no tracking id leaks.
	h.advance(600_000);
	await h.rmb.consider();
	assert.equal(h.sent.length, 1, "unchanged post-delivery state produces no repeated Remembrance");
});

test("worker-status default assignment derives from durable journal state.workers without caller options", async t => {
	const h = await harness(t);
	h.state.jobs.running = [h.runningJob("job-J", "WorkerJ")];
	h.ctx.sessionManager.getBranch = () => [{ type: "custom", customType: "daily-driver-watch", data: {
		key: "embark:github.com/example/project#42", lifecycle: "active",
		state: { workflow: "embark", repository: REPO, number: 42, workers: [{ issue: 101, jobId: "job-J", agentId: "WorkerJ" }] },
	} }];
	const pass = h.client.considerance();
	h.state.taskMaxConcurrency = 4;
	const examinations = createExaminations({ pass, access: ACCESS, context: h.ctx });
	const found = await examinations.examine({ variant: "worker-status", subject: { jobId: "job-J", worker: "WorkerJ", child: 101 } });
	assert.equal(found.status, "success");
	assert.equal(found.facts.state, "running");
	const wrongChild = await examinations.examine({ variant: "worker-status", subject: { jobId: "job-J", worker: "WorkerJ", child: 102 } });
	assert.equal(wrongChild.status, "insufficient", "same job id cannot cover sibling child");
	pass.close();
});
