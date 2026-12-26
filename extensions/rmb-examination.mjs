import { createHash } from "node:crypto";
import { open } from "node:fs/promises";
import { serviceInventory } from "./omp-service-inventory.mjs";

const variants = new Set(["pr-status", "branch-currency", "ci-status", "pr-feedback", "issue-status", "epic-graph", "worker-status", "service-status"]);
const kinds = new Set(["task", "bug", "research", "proposal", "specification", "human", "epic", "discovery"]);
const sha = value => typeof value === "string" && /^(?:[a-f\d]{40}|[a-f\d]{64})$/i.test(value);
const text = value => typeof value === "string" && value.length > 0;
const digest = value => createHash("sha256").update(JSON.stringify(value)).digest("hex");
class Gap extends Error {
	constructor(reason, retryAt) { super(reason); this.reason = reason; this.retryAt = retryAt; }
}
function requireEvidence(condition) { if (!condition) throw new Gap("insufficient"); }
function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
function subjectKey(pr) {
	requireEvidence(pr && Number.isSafeInteger(pr.id) && pr.id > 0 && Number.isSafeInteger(pr.number) && pr.number > 0 && sha(pr.head?.sha) &&
		text(pr.head?.ref) && text(pr.head?.repo?.full_name) && text(pr.base?.ref) &&
		text(pr.base?.repo?.full_name) && ["open", "closed"].includes(pr.state) &&
		typeof pr.merged === "boolean" && typeof pr.draft === "boolean");
	return [pr.id, pr.number, pr.state, pr.merged, pr.draft, pr.head.sha, pr.head.ref,
		pr.head.repo.full_name, pr.base.ref, pr.base.repo.full_name];
}
function ids(items) {
	requireEvidence(Array.isArray(items) && items.every(item => item && (text(item.id) || Number.isSafeInteger(item.id))));
	requireEvidence(new Set(items.map(item => item.id)).size === items.length);
	return items;
}

function commentFacts(items) {
	ids(items);
	requireEvidence(items.every(item => Number.isSafeInteger(item.id) && item.id > 0 && typeof item.body === "string" &&
		typeof item.updated_at === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(item.updated_at) &&
		Number.isFinite(Date.parse(item.updated_at)) &&
		new Date(item.updated_at).toISOString() === item.updated_at.replace(/Z$/, ".000Z")));
	return items.map(({ id, updated_at, body }) => ({ id, updatedAt: updated_at, bodyDigest: digest(body) }));
}

let ompPackage;
async function loadOmpPackage() {
	if (ompPackage === undefined) ompPackage = await import("@mariozechner/pi-coding-agent").catch(() => null);
	return ompPackage ?? undefined;
}

function normalizeAssignments(value) {
	const list = typeof value === "function" ? value() : value;
	if (Array.isArray(list)) return list.filter(item => item && text(item.jobId) && Number.isSafeInteger(item.child) && item.child > 0)
		.map(item => ({ jobId: item.jobId, child: item.child, ...(text(item.agentId) ? { agentId: item.agentId } : {}) }));
	if (list && typeof list === "object") {
		return Object.entries(list).flatMap(([child, item]) => {
			const number = Number(child);
			if (!Number.isSafeInteger(number) || number < 1) return [];
			if (text(item)) return [{ jobId: item, child: number }];
			return item && text(item.jobId) ? [{ jobId: item.jobId, child: number, ...(text(item.agentId) ? { agentId: item.agentId } : {}) }] : [];
		});
	}
	return [];
}

// Durable coordinator worker assignments live in validated embark watch entries,
// never in model-authored job labels or bare native job IDs.
function journalAssignments(context) {
	try {
		const manager = context?.sessionManager;
		const entries = manager?.getBranch?.() ?? manager?.getEntries?.() ?? [];
		const byKey = new Map();
		for (const entry of entries) {
			if (entry?.type === "custom" && entry.customType === "daily-driver-watch" && entry.data?.key) byKey.set(entry.data.key, entry.data);
		}
		const result = [];
		for (const record of byKey.values()) {
			if (record.lifecycle !== "active" || record.state?.workflow !== "embark" || !Array.isArray(record.state.workers)) continue;
			for (const worker of record.state.workers) {
				if (worker && text(worker.jobId) && Number.isSafeInteger(worker.issue) && worker.issue > 0) {
					result.push({ jobId: worker.jobId, child: worker.issue, ...(text(worker.agentId) ? { agentId: worker.agentId } : {}) });
				}
			}
		}
		return result;
	} catch { return []; }
}

async function readTailAssistant(file) {
	const handle = await open(file, "r");
	try {
		const { size } = await handle.stat();
		if (!size) return { text: null, stopReason: null };
		const length = Math.min(size, 262144);
		const buffer = Buffer.allocUnsafe(length);
		await handle.read(buffer, 0, length, size - length);
		const lines = buffer.toString("utf8").split("\n");
		if (size > length) lines.shift();
		for (let index = lines.length - 1; index >= 0; index--) {
			if (!lines[index].trim()) continue;
			let entry;
			try { entry = JSON.parse(lines[index]); } catch { continue; }
			const message = entry?.type === "message" ? entry.message : entry?.message?.role ? entry.message : undefined;
			if (message?.role !== "assistant" || !Array.isArray(message.content)) continue;
			const result = message.content.filter(block => block?.type === "text" && typeof block.text === "string")
				.map(block => block.text).join("\n").trim();
			if (result || message.stopReason) return { text: result || null, stopReason: message.stopReason ?? null };
		}
		return { text: null, stopReason: null };
	} finally { await handle.close(); }
}

async function readWorkerResult(job, { context, registry, readResult }) {
	if (typeof readResult === "function") {
		try {
			const value = await readResult(job);
			if (value && typeof value === "object") return { text: typeof value.text === "string" && value.text.trim() ? value.text.slice(0, 8192) : null, stopReason: value.stopReason ?? null };
			return { text: typeof value === "string" && value.trim() ? value.slice(0, 8192) : null, stopReason: null };
		} catch { return { text: null, stopReason: null }; }
	}
	let file = registry?.get?.(job.agentId)?.sessionFile;
	if (typeof file !== "string" || !file) {
		try {
			const sessionFile = context?.sessionManager?.getSessionFile?.();
			if (typeof sessionFile === "string" && sessionFile.endsWith(".jsonl") && /^[\w.-]+$/u.test(job.agentId)) {
				file = `${sessionFile.slice(0, -6)}/${job.agentId}.jsonl`;
			}
		} catch { /* Transcript path unavailable. */ }
	}
	if (!file) return { text: null, stopReason: null };
	try {
		const answer = await readTailAssistant(file);
		return { text: answer.text?.slice(0, 8192) ?? null, stopReason: answer.stopReason };
	} catch { return { text: null, stopReason: null }; }
}

/** Compute task-worker capacity from Omp's job snapshot and task.maxConcurrency without mutating jobs. */
export async function readWorkerCapacity(context, snapshot, options = {}) {
	if (snapshot === undefined) {
		try { snapshot = context?.getAsyncJobSnapshot?.(); } catch { snapshot = null; }
	}
	if (!snapshot || !Array.isArray(snapshot.running)) return { known: false, limit: null, active: null, available: null, unlimited: false };
	// Queued spawns hold a running row before acquiring a slot, so counting every
	// running task row is conservative and never overstates free capacity.
	const active = snapshot.running.filter(job => job && job.status === "running" && (job.type === undefined || job.type === "task")).length;
	let limit;
	try { limit = typeof options.maxConcurrency === "function" ? await options.maxConcurrency() : options.maxConcurrency; }
	catch { limit = undefined; }
	if (!Number.isSafeInteger(limit) || limit < 0) limit = context?.taskMaxConcurrency;
	if (!Number.isSafeInteger(limit) || limit < 0) {
		const pkg = await loadOmpPackage();
		try {
			if (!pkg?.SettingsManager || typeof context?.cwd !== "string") throw new Error("Settings unavailable");
			const settings = await pkg.SettingsManager.create(context.cwd);
			limit = settings.rawValue({ segments: ["task", "maxConcurrency"], definition: {} }) ?? 32;
		} catch { limit = undefined; }
	}
	if (!Number.isSafeInteger(limit) || limit < 0) return { known: false, limit: null, active, available: null, unlimited: false };
	if (limit === 0) return { known: true, limit: 0, active, available: null, unlimited: true };
	return { known: true, limit, active, available: Math.max(0, limit - active), unlimited: false };
}

/**
 * Examine one worker's live job using native job, worker, assignment and owner identity.
 * Absence from the running list is never evidence of termination: only a settled row
 * in `recent` with a terminal status confirms termination.
 */
export async function examineWorker({ context, subject, snapshot, assignments, registry, maxConcurrency, readResult, now = Date.now }) {
	if (!text(subject?.jobId) || !Number.isSafeInteger(subject.child) || subject.child < 1 ||
		(subject.worker !== undefined && !text(subject.worker))) return { status: "insufficient", reason: "insufficient" };
	if (snapshot === undefined) {
		try { snapshot = context?.getAsyncJobSnapshot?.(); } catch { snapshot = null; }
	}
	if (!snapshot || !Array.isArray(snapshot.running)) return { status: "failed", reason: "failed" };
	const recent = Array.isArray(snapshot.recent) ? snapshot.recent : [];
	const ownerId = context?.agent?.id;
	const bound = normalizeAssignments(assignments === undefined ? journalAssignments(context) : assignments)
		.filter(item => item.jobId === subject.jobId);
	const children = [...new Set(bound.map(item => item.child))];
	if (children.length !== 1 || children[0] !== subject.child) return { status: "insufficient", reason: "insufficient" };
	const binding = bound.find(item => subject.worker === undefined || item.agentId === undefined || item.agentId === subject.worker);
	if (subject.worker !== undefined && bound.some(item => item.agentId !== undefined && item.agentId !== subject.worker)) {
		return { status: "insufficient", reason: "insufficient" };
	}
	const runningJob = snapshot.running.find(job => job?.id === subject.jobId);
	const recentJob = recent.find(job => job?.id === subject.jobId);
	const job = runningJob?.status === "running" ? runningJob : recentJob ?? runningJob;
	if (!job || job.type !== "task" || (ownerId !== undefined && job.ownerId !== ownerId)) return { status: "insufficient", reason: "insufficient" };
	if (!text(job.agentId)) return { status: "insufficient", reason: "insufficient" };
	const expectedAgent = subject.worker ?? binding?.agentId;
	if ((expectedAgent !== undefined && job.agentId !== expectedAgent) || (binding?.agentId !== undefined && binding.agentId !== job.agentId)) {
		return { status: "insufficient", reason: "insufficient" };
	}
	const reg = registry !== undefined ? registry : (await loadOmpPackage())?.AgentRegistry?.global?.();
	const ref = reg?.get?.(job.agentId);
	if (ref && ownerId !== undefined && ref.kind === "sub" && ref.parentId !== undefined && ref.parentId !== ownerId) {
		return { status: "insufficient", reason: "insufficient" };
	}
	const capacity = await readWorkerCapacity(context, snapshot, { maxConcurrency });
	const deliveryPending = Array.isArray(snapshot.delivery?.pendingJobIds) ? snapshot.delivery.pendingJobIds.includes(job.id) : null;
	if (runningJob?.status === "running" && job === runningJob) {
		if (ref?.status === "aborted") return { status: "insufficient", reason: "insufficient" };
		return { status: "success", observedAt: now(), revision: digest([job.id, job.agentId, job.startTime, "running"]), facts: {
			identity: job.agentId, job: job.id, child: subject.child, state: "running", termination: null,
			result: null, resultDigest: null, deliveryPending, capacity,
		} };
	}
	if (!["completed", "failed", "cancelled"].includes(job.status) || !Number.isSafeInteger(job.endTime)) {
		return { status: "insufficient", reason: "insufficient" };
	}
	const result = await readWorkerResult(job, { context, registry: reg, readResult });
	return { status: "success", observedAt: now(), revision: digest([job.id, job.agentId, job.endTime, job.status, result.text]), facts: {
		identity: job.agentId, job: job.id, child: subject.child, state: "terminated", termination: job.status,
		result: result.text, resultDigest: result.text ? digest(result.text) : null, stopReason: result.stopReason, deliveryPending, capacity,
	} };
}

/** Create a read-only examination dispatcher for one Considerance and its live Omp inventories. */
export function createExaminations({ pass, access, context, listServices, now = Date.now, assignments, registry, maxConcurrency, readResult }) {
	async function read(repository, path, options = {}) {
		const answer = await pass.read({ repository, access, path, ...options });
		if (!answer?.known) throw new Gap(answer?.reason ?? "failed", answer?.retryAt);
		return answer.value;
	}
	async function graph(repository, query, variables, fresh = false) {
		const answer = await pass.read({ repository, access, graphql: { query, variables }, fresh });
		if (!answer?.known) throw new Gap(answer?.reason ?? "failed", answer?.retryAt);
		return answer.value;
	}
	async function connection(repository, nodeType, number, field, fields, fresh = false) {
		let after = null, total, result = [], cursors = new Set(), stamp;
		for (let page = 0; page < 100; page++) {
			const [owner, name] = repository.split("/");
			const argumentsExtra = field === "closedByPullRequestsReferences" ? ",includeClosedPrs:true" : "";
			const query = `query ExaminationConnection($owner:String!,$name:String!,$number:Int!,$after:String) { repository(owner:$owner,name:$name) { ${nodeType}(number:$number) { id updatedAt ${field}(first:100,after:$after${argumentsExtra}) { totalCount pageInfo { hasNextPage endCursor } nodes { ${fields} } } } } }`;
			const data = await graph(repository, query, { owner, name, number, after }, fresh);
			const node = data?.repository?.[nodeType], list = node?.[field];
			requireEvidence(text(node?.id) && text(node?.updatedAt) && list && Number.isSafeInteger(list.totalCount) && list.totalCount >= 0 && Array.isArray(list.nodes) && typeof list.pageInfo?.hasNextPage === "boolean");
			if (stamp === undefined) { stamp = [node.id, node.updatedAt]; total = list.totalCount; }
			requireEvidence(same(stamp, [node.id, node.updatedAt]) && total === list.totalCount);
			result.push(...list.nodes);
			if (!list.pageInfo.hasNextPage) { requireEvidence(result.length === total); ids(result); return result; }
			const cursor = list.pageInfo.endCursor;
			requireEvidence(text(cursor) && !cursors.has(cursor) && list.nodes.length > 0 && result.length < total);
			cursors.add(cursor); after = cursor;
		}
		throw new Gap("insufficient");
	}
	async function pr(repository, number, fresh = false) {
		const value = await read(repository, `pulls/${number}`, { fresh });
		subjectKey(value);
		requireEvidence(value.number === number && value.base.repo.full_name.toLowerCase() === repository.toLowerCase());
		return value;
	}
	async function stablePr(repository, original) {
		const final = await pr(repository, original.number, true);
		requireEvidence(same(subjectKey(original), subjectKey(final)));
		return final;
	}
	async function prStatus(subject) {
		let value;
		if (subject.number) value = await pr(subject.repository, subject.number);
		else {
			const owner = subject.repository.split("/")[0];
			const list = await read(subject.repository, `pulls?state=all&head=${encodeURIComponent(`${owner}:${subject.branch}`)}&per_page=100`);
			requireEvidence(Array.isArray(list));
			const matches = list.filter(item => item.head?.ref === subject.branch && item.head?.repo?.full_name?.toLowerCase() === subject.repository.toLowerCase());
			requireEvidence(matches.length <= 1);
			if (!matches.length) return { revision: null, facts: { pullRequest: null } };
			value = await pr(subject.repository, matches[0].number);
		}
		requireEvidence(Array.isArray(value.labels) && value.labels.every(label => text(label.name)));
		return { revision: value.head.sha, facts: { number: value.number, state: value.merged ? "merged" : value.state, draft: value.draft, labels: value.labels.map(label => label.name), head: value.head.sha, source: { repository: value.head.repo.full_name, branch: value.head.ref }, target: { repository: value.base.repo.full_name, branch: value.base.ref } } };
	}
	async function currency(subject) {
		const first = await pr(subject.repository, subject.number);
		requireEvidence(typeof first.mergeable === "boolean");
		const branch = `branches/${encodeURIComponent(first.base.ref)}`;
		const base = await read(subject.repository, branch, { projection: "tip" });
		const comparison = await read(subject.repository, `compare/${base}...${first.head.sha}`, { projection: "comparison" });
		const second = await read(subject.repository, branch, { projection: "tip", fresh: true });
		const final = await stablePr(subject.repository, first);
		requireEvidence(sha(base) && base === second && comparison.base === base && sha(comparison.mergeBase) && typeof final.mergeable === "boolean" && final.mergeable === first.mergeable && final.mergeable_state === first.mergeable_state);
		return { revision: { head: first.head.sha, base }, facts: { base, includesBase: comparison.mergeBase === base, conflict: !final.mergeable || final.mergeable_state === "dirty" } };
	}
	async function ci(subject) {
		const first = await pr(subject.repository, subject.number);
		const head = first.head.sha, prefix = `commits/${head}`;
		const [suites, checks, latest, statuses, runs] = await Promise.all([
			read(subject.repository, `${prefix}/check-suites?per_page=100`, { projection: "collection:check_suites" }),
			read(subject.repository, `${prefix}/check-runs?filter=all&per_page=100`, { projection: "collection:check_runs" }),
			read(subject.repository, `${prefix}/check-runs?per_page=100`, { projection: "collection:check_runs" }),
			read(subject.repository, `${prefix}/statuses?per_page=100`),
			read(subject.repository, `actions/runs?head_sha=${head}&per_page=100`, { projection: "collection:workflow_runs" }),
		]);
		ids(suites); ids(checks); ids(latest); ids(statuses); ids(runs);
		requireEvidence(suites.length < 1000 && runs.length < 1000 && suites.every(item => item.head_sha === head));
		const validRun = run => run.head_sha === head && text(run.status) && (run.status === "completed" ? text(run.conclusion) : run.conclusion === null);
		requireEvidence([...checks, ...latest, ...runs].every(validRun) && statuses.every(item => text(item.context) && ["pending", "success", "failure", "error"].includes(item.state)));
		const all = new Map(checks.map(item => [item.id, item]));
		requireEvidence(Boolean(checks.length) === Boolean(latest.length) && latest.every(item => all.has(item.id) && all.get(item.id).status === item.status && all.get(item.id).conclusion === item.conclusion));
		requireEvidence(runs.every(run => Array.isArray(run.pull_requests) && run.pull_requests.every(link =>
			Number.isSafeInteger(link.id) && link.id > 0 && Number.isSafeInteger(link.number) && link.number > 0 &&
			(link.id !== first.id || link.number === first.number)) &&
			Number.isSafeInteger(run.run_attempt) && run.run_attempt > 0));
		const workflows = runs.filter(run => !run.pull_requests.length || run.pull_requests.some(item => item.id === first.id && item.number === first.number));
		requireEvidence(workflows.every(run => run.run_attempt <= 100) && workflows.reduce((sum, run) => sum + run.run_attempt - 1, 0) <= 250);
		const attempts = [];
		for (const run of workflows) {
			for (let start = 1; start < run.run_attempt; start += 4) {
				const batch = await Promise.all(Array.from({ length: Math.min(4, run.run_attempt - start) }, (_, offset) => {
					const attempt = start + offset;
					return read(subject.repository, `actions/runs/${run.id}/attempts/${attempt}`).then(past => {
						requireEvidence(validRun(past) && past.id === run.id && past.run_attempt === attempt && past.status === "completed");
						return past;
					});
				}));
				attempts.push(...batch);
			}
		}
		const suiteIds = new Set(suites.map(suite => suite.id));
		requireEvidence(workflows.every(run => Number.isSafeInteger(run.check_suite_id) && suiteIds.has(run.check_suite_id)) &&
			suites.filter(suite => suite.app?.slug === "github-actions").every(suite => workflows.some(run => run.check_suite_id === suite.id)));
		const currentRuns = new Map();
		for (const run of workflows) { const key = JSON.stringify([run.workflow_id || run.id, run.event || ""]); const old = currentRuns.get(key); if (!old || run.id > old.id || (run.id === old.id && run.run_attempt > old.run_attempt)) currentRuns.set(key, run); }
		const superseded = new Set(workflows.filter(run => ![...currentRuns.values()].includes(run)).map(run => run.check_suite_id));
		const currentChecks = latest.filter(check => !superseded.has(check.check_suite?.id));
		const contexts = new Map();
		for (const status of statuses) if (!contexts.has(status.context) || contexts.get(status.context).id < status.id) contexts.set(status.context, status);
		const relevantRuns = [...currentChecks, ...currentRuns.values()], currentStatuses = [...contexts.values()];
		const failing = relevantRuns.filter(run => run.status === "completed" && !["success", "neutral", "skipped"].includes(run.conclusion));
		const failures = [...failing.map(run => ({ id: run.id, conclusion: run.conclusion, name: run.name ?? null })), ...currentStatuses.filter(status => ["failure", "error"].includes(status.state)).map(status => ({ id: status.id, context: status.context, state: status.state }))];
		const state = !relevantRuns.length && !currentStatuses.length ? "unregistered" : relevantRuns.some(run => run.status !== "completed") || currentStatuses.some(status => status.state === "pending") ? "pending" : failures.length ? "failure" : "success";
		await stablePr(subject.repository, first);
		const runFacts = run => ({ id: run.id, name: run.name ?? null, status: run.status, conclusion: run.conclusion, attempt: run.run_attempt ?? null, checkSuite: run.check_suite_id ?? run.check_suite?.id ?? null });
		return { revision: head, facts: { state, checks: currentChecks.map(runFacts), statuses: currentStatuses.map(({ id, context, state: result }) => ({ id, context, state: result })), workflows: [...currentRuns.values()].map(runFacts), attempts: attempts.map(runFacts), failures } };
	}
	async function feedback(subject) {
		const first = await pr(subject.repository, subject.number);
		const [requests, reviews, comments, replies, threads] = await Promise.all([
			read(subject.repository, `pulls/${subject.number}/requested_reviewers`),
			read(subject.repository, `pulls/${subject.number}/reviews?per_page=100`),
			read(subject.repository, `issues/${subject.number}/comments?per_page=100`),
			read(subject.repository, `pulls/${subject.number}/comments?per_page=100`),
			connection(subject.repository, "pullRequest", subject.number, "reviewThreads", "id isResolved isOutdated"),
		]);
		ids(reviews); ids(comments); ids(replies);
		requireEvidence(Array.isArray(requests?.users) && Array.isArray(requests?.teams) && reviews.every(review => text(review.state) && (review.commit_id === null || sha(review.commit_id))) && threads.every(thread => typeof thread.isResolved === "boolean" && typeof thread.isOutdated === "boolean") && comments.length === first.comments && replies.length === first.review_comments);
		const final = await stablePr(subject.repository, first);
		const names = (list, field) => {
			requireEvidence(Array.isArray(list) && list.every(item => text(item[field])));
			const result = list.map(item => item[field]).sort();
			requireEvidence(new Set(result).size === result.length);
			return result;
		};
		const users = names(requests.users, "login"), teams = names(requests.teams, "slug");
		requireEvidence(final.comments === first.comments && final.review_comments === first.review_comments && text(first.updated_at) && final.updated_at === first.updated_at &&
			same(users, names(first.requested_reviewers, "login")) && same(users, names(final.requested_reviewers, "login")) &&
			same(teams, names(first.requested_teams, "slug")) && same(teams, names(final.requested_teams, "slug")) &&
			reviews.every(item => typeof item.body === "string"));
		return { revision: first.head.sha, facts: { requestedReviewers: users, requestedTeams: teams, reviews: reviews.map(({ id, state, commit_id, submitted_at, body }) => ({ id, state, commit: commit_id, submittedAt: submitted_at, bodyDigest: digest(body) })), comments: commentFacts(comments), replies: commentFacts(replies), threads } };
	}
	async function issue(subject) {
		const first = await read(subject.repository, `issues/${subject.number}`);
		requireEvidence(first && !first.pull_request && first.number === subject.number && ["open", "closed"].includes(first.state) && typeof first.body === "string" && text(first.updated_at) && Array.isArray(first.labels) && Number.isSafeInteger(first.comments));
		const issueKinds = first.labels.map(label => label.name?.toLowerCase()).filter(label => kinds.has(label));
		requireEvidence(issueKinds.length === 1);
		const comments = await read(subject.repository, `issues/${subject.number}/comments?per_page=100`);
		requireEvidence(Array.isArray(comments) && comments.length === first.comments);
		const last = await read(subject.repository, `issues/${subject.number}`, { fresh: true });
		requireEvidence(first.updated_at === last?.updated_at && first.state === last.state && first.body === last.body && first.comments === last.comments);
		return { revision: first.updated_at, facts: { state: first.state, reason: first.state_reason ?? null, kind: issueKinds[0], descriptionDigest: digest(first.body), comments: commentFacts(comments) } };
	}
	async function epic(subject) {
		const fields = "id number state repository { nameWithOwner }";
		const children = await connection(subject.repository, "issue", subject.number, "subIssues", fields);
		const childFacts = await Promise.all(children.map(async child => {
			requireEvidence(text(child.repository?.nameWithOwner) && Number.isSafeInteger(child.number));
			const repository = child.repository.nameWithOwner;
			const [owner, name] = repository.split("/");
			const query = `query ExaminationParent($owner:String!,$name:String!,$number:Int!) { repository(owner:$owner,name:$name) { issue(number:$number) { id updatedAt parent { ${fields} } issueDependenciesSummary { blockedBy totalBlockedBy } } } }`;
			const node = (await graph(repository, query, { owner, name, number: child.number }))?.repository?.issue;
			requireEvidence(node?.id === child.id && node.parent?.number === subject.number && node.parent?.repository?.nameWithOwner?.toLowerCase() === subject.repository.toLowerCase());
			const [blockedBy, closingPullRequests] = await Promise.all([
				pass.readBlockers ? pass.readBlockers({ repository, access, number: child.number }).then(answer => {
					if (!answer?.known) throw new Gap(answer?.reason ?? "failed", answer?.retryAt);
					return answer.value;
				}) : connection(repository, "issue", child.number, "blockedBy", fields),
				connection(repository, "issue", child.number, "closedByPullRequestsReferences", fields),
			]);
			const normalized = blockedBy.map(item => ({ id: item.id, number: item.number, state: item.state, repository: typeof item.repository === "string" ? item.repository : item.repository?.nameWithOwner }));
			requireEvidence(normalized.every(item => text(item.id) && Number.isSafeInteger(item.number) && item.number > 0 && ["OPEN", "CLOSED"].includes(item.state) && text(item.repository)) &&
				node.issueDependenciesSummary?.totalBlockedBy === normalized.length && node.issueDependenciesSummary?.blockedBy === normalized.filter(item => item.state === "OPEN").length);
			const finalNode = (await graph(repository, query, { owner, name, number: child.number }, true))?.repository?.issue;
			requireEvidence(same(node, finalNode));
			return { ...child, parent: node.parent, blockedBy: normalized, closingPullRequests };
		}));
		const final = await connection(subject.repository, "issue", subject.number, "subIssues", fields, true);
		requireEvidence(same(children, final));
		return { revision: digest(children), facts: { children: childFacts } };
	}
	async function worker(subject) {
		const result = await examineWorker({ context, subject, assignments, registry, maxConcurrency, readResult, now });
		if (result.status !== "success") throw new Gap(result.reason ?? "insufficient");
		return { revision: subject.jobId, facts: result.facts };
	}
	async function service(subject) {
		requireEvidence(typeof listServices === "function");
		let response, inventory;
		try { response = await listServices(); } catch { throw new Gap("failed"); }
		try { inventory = serviceInventory(response); } catch { throw new Gap("insufficient"); }
		const matches = inventory.filter(item => (item?.key ?? item?.name ?? item?.unit) === subject.name && item.cwd === subject.worktree && item.owner === subject.owner);
		requireEvidence(matches.length === 1);
		const item = matches[0], state = item.status ?? item.state;
		requireEvidence(["running", "ready", "exited", "failed"].includes(state));
		const normalized = state === "failed" ? "exited" : state;
		return { revision: subject.name, facts: { name: subject.name, state: normalized, result: normalized === "exited" ? item.result ?? item.exitCode ?? null : null } };
	}
	const handlers = { "pr-status": prStatus, "branch-currency": currency, "ci-status": ci, "pr-feedback": feedback, "issue-status": issue, "epic-graph": epic, "worker-status": worker, "service-status": service };
	const inflight = new Map();
	return {
		async examine(request) {
			if (!request || !variants.has(request.variant) || Object.hasOwn(request, "command") || !request.subject || typeof request.subject !== "object" || Object.hasOwn(request.subject, "command")) throw new TypeError("Unsupported examination");
			const subject = request.subject;
			if (request.variant === "worker-status") {
				if (!text(subject.jobId) || !text(subject.worker) || !Number.isSafeInteger(subject.child) || subject.child < 1) throw new TypeError("Invalid worker subject");
			} else if (request.variant === "service-status") {
				if (![subject.name, subject.owner, subject.worktree].every(text)) throw new TypeError("Invalid service subject");
			} else if (!/^[\w.-]+\/[\w.-]+$/.test(subject.repository ?? "") || (!(Number.isSafeInteger(subject.number) && subject.number > 0) && !(request.variant === "pr-status" && text(subject.branch)))) throw new TypeError("Invalid GitHub subject");
			const key = JSON.stringify([request.variant, subject]);
			if (inflight.has(key)) return inflight.get(key);
			const pending = (async () => {
				try {
					const result = await handlers[request.variant](subject);
					return { variant: request.variant, subject, status: "success", observedAt: now(), ...result };
				} catch (error) {
					if (!(error instanceof Gap)) throw error;
					return { variant: request.variant, subject, status: error.reason, ...(error.retryAt ? { retryAt: error.retryAt } : {}) };
				}
			})();
			inflight.set(key, pending);
			try { return await pending; } finally { inflight.delete(key); }
		},
	};
}
