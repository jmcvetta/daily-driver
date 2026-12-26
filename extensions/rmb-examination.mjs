import { createHash } from "node:crypto";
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
	requireEvidence(pr && Number.isSafeInteger(pr.number) && pr.number > 0 && sha(pr.head?.sha) &&
		text(pr.head?.ref) && text(pr.head?.repo?.full_name) && text(pr.base?.ref) &&
		text(pr.base?.repo?.full_name) && ["open", "closed"].includes(pr.state) &&
		typeof pr.merged === "boolean" && typeof pr.draft === "boolean");
	return [pr.number, pr.state, pr.merged, pr.draft, pr.head.sha, pr.head.ref,
		pr.head.repo.full_name, pr.base.ref, pr.base.repo.full_name];
}
function ids(items) {
	requireEvidence(Array.isArray(items) && items.every(item => item && (text(item.id) || Number.isSafeInteger(item.id))));
	requireEvidence(new Set(items.map(item => item.id)).size === items.length);
	return items;
}

/** Create a read-only examination dispatcher for one Considerance and its live Omp inventories. */
export function createExaminations({ pass, access, context, listServices, now = Date.now }) {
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
			const query = `query ExaminationConnection($owner:String!,$name:String!,$number:Int!,$after:String) { repository(owner:$owner,name:$name) { ${nodeType}(number:$number) { id updatedAt ${field}(first:100,after:$after) { totalCount pageInfo { hasNextPage endCursor } nodes { ${fields} } } } } }`;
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
		const workflows = runs.filter(run => Array.isArray(run.pull_requests) && (!run.pull_requests.length || run.pull_requests.some(item => item.number === subject.number)));
		requireEvidence(runs.every(run => Array.isArray(run.pull_requests) && Number.isSafeInteger(run.run_attempt) && run.run_attempt > 0));
		const attempts = await Promise.all(workflows.flatMap(run => Array.from({ length: run.run_attempt - 1 }, (_, index) => read(subject.repository, `actions/runs/${run.id}/attempts/${index + 1}`).then(past => {
			requireEvidence(validRun(past) && past.id === run.id && past.run_attempt === index + 1 && past.status === "completed"); return past;
		}))));
		const suiteIds = new Set(suites.map(suite => suite.id));
		requireEvidence(workflows.every(run => Number.isSafeInteger(run.check_suite_id) && suiteIds.has(run.check_suite_id)) &&
			suites.filter(suite => suite.app?.slug === "github-actions").every(suite => workflows.some(run => run.check_suite_id === suite.id)));
		const currentRuns = new Map();
		for (const run of workflows) { const key = `${run.workflow_id}:${run.event}`; const old = currentRuns.get(key); if (!old || run.id > old.id || (run.id === old.id && run.run_attempt > old.run_attempt)) currentRuns.set(key, run); }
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
			read(subject.repository, `issues/${subject.number}/comments?per_page=100`, { projection: "comments" }),
			read(subject.repository, `pulls/${subject.number}/comments?per_page=100`, { projection: "comments" }),
			connection(subject.repository, "pullRequest", subject.number, "reviewThreads", "id isResolved isOutdated"),
		]);
		ids(reviews); ids(comments); ids(replies);
		requireEvidence(Array.isArray(requests?.users) && Array.isArray(requests?.teams) && reviews.every(review => text(review.state) && (review.commit_id === null || sha(review.commit_id))) && threads.every(thread => typeof thread.isResolved === "boolean" && typeof thread.isOutdated === "boolean") && comments.length === first.comments && replies.length === first.review_comments);
		const final = await stablePr(subject.repository, first);
		requireEvidence(final.comments === first.comments && final.review_comments === first.review_comments && final.updated_at === first.updated_at &&
			requests.users.every(user => text(user.login)) && requests.teams.every(team => text(team.slug)));
		return { revision: first.head.sha, facts: { requestedReviewers: requests.users.map(user => user.login), requestedTeams: requests.teams.map(team => team.slug), reviews: reviews.map(({ id, state, commit_id, submitted_at }) => ({ id, state, commit: commit_id, submittedAt: submitted_at })), comments, replies, threads } };
	}
	async function issue(subject) {
		const first = await read(subject.repository, `issues/${subject.number}`);
		requireEvidence(first && !first.pull_request && first.number === subject.number && ["open", "closed"].includes(first.state) && typeof first.body === "string" && text(first.updated_at) && Array.isArray(first.labels) && Number.isSafeInteger(first.comments));
		const issueKinds = first.labels.map(label => label.name?.toLowerCase()).filter(label => kinds.has(label));
		requireEvidence(issueKinds.length === 1);
		const comments = await read(subject.repository, `issues/${subject.number}/comments?per_page=100`, { projection: "comments" });
		ids(comments); requireEvidence(comments.length === first.comments);
		const last = await read(subject.repository, `issues/${subject.number}`, { fresh: true });
		requireEvidence(first.updated_at === last?.updated_at && first.state === last.state && first.body === last.body && first.comments === last.comments);
		return { revision: first.updated_at, facts: { state: first.state, reason: first.state_reason ?? null, kind: issueKinds[0], descriptionDigest: digest(first.body), comments } };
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
			requireEvidence(node.issueDependenciesSummary?.totalBlockedBy === blockedBy.length && node.issueDependenciesSummary?.blockedBy === blockedBy.filter(item => item.state === "OPEN").length);
			const finalNode = (await graph(repository, query, { owner, name, number: child.number }, true))?.repository?.issue;
			requireEvidence(same(node, finalNode));
			return { ...child, parent: node.parent, blockedBy, closingPullRequests };
		}));
		const final = await connection(subject.repository, "issue", subject.number, "subIssues", fields, true);
		requireEvidence(same(children, final));
		return { revision: digest(children), facts: { children: childFacts } };
	}
	async function worker(subject) {
		const snapshot = context?.getAsyncJobSnapshot?.();
		requireEvidence(Array.isArray(snapshot?.running));
		const running = snapshot.running.find(job => (typeof job === "string" ? job : job?.id) === subject.jobId);
		if (running) return { revision: subject.jobId, facts: { identity: subject.worker, job: subject.jobId, child: subject.child, state: "running", result: null, capacity: snapshot.capacity ?? null } };
		const terminated = Array.isArray(snapshot.terminated) && snapshot.terminated.find(job => job?.id === subject.jobId && job.terminated === true);
		requireEvidence(terminated);
		return { revision: subject.jobId, facts: { identity: subject.worker, job: subject.jobId, child: subject.child, state: "terminated", result: terminated.result ?? null, capacity: snapshot.capacity ?? null } };
	}
	async function service(subject) {
		requireEvidence(typeof listServices === "function");
		let inventory;
		try { inventory = serviceInventory(await listServices()); } catch { throw new Gap("failed"); }
		const matches = inventory.filter(item => (item?.key ?? item?.name ?? item?.unit) === subject.name && item.cwd === subject.worktree && item.owner === subject.owner);
		requireEvidence(matches.length === 1);
		const item = matches[0], state = item.status ?? item.state;
		requireEvidence(["running", "ready", "exited"].includes(state));
		return { revision: subject.name, facts: { name: subject.name, state, result: state === "exited" ? item.result ?? item.exitCode ?? null : null } };
	}
	const handlers = { "pr-status": prStatus, "branch-currency": currency, "ci-status": ci, "pr-feedback": feedback, "issue-status": issue, "epic-graph": epic, "worker-status": worker, "service-status": service };
	const inflight = new Map();
	return {
		async examine(request) {
			if (!request || !variants.has(request.variant) || Object.hasOwn(request, "command") || !request.subject || typeof request.subject !== "object" || Object.hasOwn(request.subject, "command")) throw new TypeError("Unsupported examination");
			const subject = request.subject;
			if (request.variant.endsWith("status") && request.variant === "worker-status") {
				if (!text(subject.jobId) || !text(subject.worker) || !Number.isSafeInteger(subject.child)) throw new TypeError("Invalid worker subject");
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
