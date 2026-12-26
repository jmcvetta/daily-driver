import { createHash } from "node:crypto";
import { createExaminations, examineWorker, readWorkerCapacity } from "./rmb-examination.mjs";
import { createGitHubClient } from "./rmb-github.mjs";

const MANAGED_KINDS = new Set(["task", "bug", "research", "proposal", "specification", "human", "epic", "discovery"]);
const RUN_KEY = /^embark:([^/]+)\/([^/]+)\/([^/#]+)#([1-9]\d*):run:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/u;
const digest = value => createHash("sha256").update(JSON.stringify(value)).digest("hex");
const text = value => typeof value === "string" && value.trim().length > 0;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const sortedNumbers = values => [...new Set(values)].sort((a, b) => a - b);

class ReadGap extends Error {
	constructor(reason = "insufficient") { super(reason); this.reason = reason; }
}

/** True for Remembrancer epic and child coverage obligations. */
export function isEpicObligation(record) {
	return (record?.responsibility === "epic" || record?.responsibility === "child") &&
		typeof record.key === "string" && record.key.startsWith("embark:");
}

function parseKey(key) {
	const match = RUN_KEY.exec(key ?? "");
	if (!match) throw new ReadGap("insufficient");
	return { host: match[1].toLowerCase(), repository: `${match[2].toLowerCase()}/${match[3].toLowerCase()}`, number: Number(match[4]), run: match[5].toLowerCase() };
}

/** Child obligation key sharing the coordinator epic's run UUID. */
export function childObligationKey(epicKey, childNumber, childRepository) {
	const parsed = parseKey(epicKey);
	const repository = (childRepository ?? parsed.repository).toLowerCase();
	return `embark:${parsed.host}/${repository}#${childNumber}:run:${parsed.run}`;
}

/** Standard coverage-only obligation registration fields (observe/notify authority, read-only limits). */
export function epicRegistrationInput(responsibility, due) {
	if (responsibility !== "epic" && responsibility !== "child") throw new TypeError("Invalid epic responsibility");
	return { responsibility, authority: ["observe", "notify"], limits: ["read-only"], kind: "wait", condition: responsibility, due };
}

const SUBISSUES_QUERY = `query RmbEpicChildren($owner:String!,$name:String!,$number:Int!,$after:String) {
  repository(owner:$owner,name:$name) {
    issue(number:$number) {
      id number state stateReason updatedAt
      issueDependenciesSummary { blockedBy totalBlockedBy }
      subIssues(first:50,after:$after) {
        totalCount pageInfo { hasNextPage endCursor }
        nodes {
          id number state stateReason updatedAt
          repository { nameWithOwner }
          parent { id number repository { nameWithOwner } }
          issueDependenciesSummary { blockedBy totalBlockedBy }
          labels(first:50) { totalCount pageInfo { hasNextPage } nodes { name } }
          closingPullRequestsReferences(first:50,includeClosedPrs:true) {
            totalCount pageInfo { hasNextPage endCursor }
            nodes { id number state updatedAt repository { nameWithOwner } }
          }
        }
      }
    }
  }
}`;

const CHILD_PARENT_QUERY = `query RmbChildParent($owner:String!,$name:String!,$number:Int!) {
  repository(owner:$owner,name:$name) {
    issue(number:$number) { id number updatedAt parent { id number repository { nameWithOwner } } }
  }
}`;

const CLOSING_PRS_QUERY = `query RmbChildPrs($owner:String!,$name:String!,$number:Int!,$after:String) {
  repository(owner:$owner,name:$name) {
    issue(number:$number) {
      id updatedAt
      closedByPullRequestsReferences(first:50,after:$after,includeClosedPrs:true) {
        totalCount pageInfo { hasNextPage endCursor }
        nodes { id number state updatedAt repository { nameWithOwner } }
      }
    }
  }
}`;

function childKeyOf(repository, number) {
	return `${repository.toLowerCase()}#${number}`;
}

function validNode(node) {
	return node && text(node.id) && Number.isSafeInteger(node.number) && node.number > 0 &&
		["OPEN", "CLOSED"].includes(node.state) && text(node.updatedAt) && text(node.repository?.nameWithOwner);
}

function validSummary(summary) {
	return summary && Number.isSafeInteger(summary.totalBlockedBy) && summary.totalBlockedBy >= 0 &&
		Number.isSafeInteger(summary.blockedBy) && summary.blockedBy >= 0 && summary.blockedBy <= summary.totalBlockedBy;
}

function validConnection(connection) {
	return connection && Number.isSafeInteger(connection.totalCount) && connection.totalCount >= 0 &&
		Array.isArray(connection.nodes) && typeof connection.pageInfo?.hasNextPage === "boolean";
}

function normalizePrs(nodes) {
	return nodes.map(item => {
		if (!item || !text(item.id) || !Number.isSafeInteger(item.number) || item.number < 1 ||
			!["OPEN", "CLOSED", "MERGED"].includes(item.state) || !text(item.repository?.nameWithOwner)) throw new ReadGap("insufficient");
		return { number: item.number, state: item.state, repository: item.repository.nameWithOwner.toLowerCase() };
	}).sort((a, b) => a.number - b.number || a.state.localeCompare(b.state));
}

function normalizeBlockers(items, repositoryFallback) {
	if (!Array.isArray(items)) throw new ReadGap("insufficient");
	return items.map(item => {
		const repository = typeof item.repository === "string" ? item.repository : item.repository?.nameWithOwner;
		const repo = repository ?? repositoryFallback;
		if (!text(item.id) || !Number.isSafeInteger(item.number) || item.number < 1 ||
			!["OPEN", "CLOSED"].includes(item.state) || !text(repo)) throw new ReadGap("insufficient");
		return { number: item.number, state: item.state, repository: repo.toLowerCase() };
	}).sort((a, b) => a.number - b.number || a.state.localeCompare(b.state));
}

function issueKind(labels) {
	if (!validConnection(labels) || labels.pageInfo.hasNextPage || labels.totalCount !== labels.nodes.length) return null;
	const kinds = labels.nodes.map(label => String(label?.name ?? "").toLowerCase()).filter(kind => MANAGED_KINDS.has(kind));
	return kinds.length === 1 ? kinds[0] : null;
}

// Scoped holds only constrain the scope they name. A landing hold cannot mute child coverage.
function dispatchHolds(record, watchHolds, epicRepository, childNumber) {
	const result = new Set();
	if (record.responsibility === "epic" && record.holds.includes("epic")) result.add("obligation");
	if (record.responsibility === "child" && record.holds.includes("child")) result.add("obligation");
	for (const hold of Array.isArray(watchHolds) ? watchHolds : []) {
		if (typeof hold !== "string") continue;
		if (hold === "dispatch" || hold === "workers" || (childNumber === null && hold === "epic") ||
			(childNumber !== null && (hold === `child:${childNumber}` || hold === `${epicRepository.toLowerCase()}#${childNumber}`))) {
			result.add(hold);
		}
	}
	return [...result].sort();
}

/**
 * Build per-child coverage actions for one shared Considerance pass.
 * All callers in the pass share one graph cache, one worker snapshot and one
 * `pass` (GitHub client Considerance). Never dispatches, mutates PRs or closes issues.
 */
export function epicActions({ ctx, signal, store, now = Date.now, pass, access, assignments, registry, maxConcurrency, readResult } = {}) {
	const clock = typeof now === "function" ? now : Date.now;
	const graphs = new Map();
	const parentReads = new Map();
	const workerReads = new Map();
	let allBindingsCache, snapshotRead = false, snapshot, capacityRead;

	function liveSnapshot() {
		if (!snapshotRead) {
			snapshotRead = true;
			try { snapshot = ctx?.getAsyncJobSnapshot?.(); } catch { snapshot = null; }
		}
		return snapshot;
	}

	function passCapacity() {
		capacityRead ??= readWorkerCapacity(ctx, liveSnapshot(), { maxConcurrency });
		return capacityRead;
	}

	async function graphQuery(repository, query, variables, fresh = false) {
		const answer = await pass.read({ repository, access, graphql: { query, variables }, fresh });
		if (!answer?.known) throw new ReadGap(answer?.reason === "failed" ? "unavailable" : "incomplete");
		return answer.value;
	}

	async function readSubIssues(repository, epicNumber, fresh) {
		const [owner, name] = repository.split("/");
		let after = null, total, epic, nodes = [];
		const cursors = new Set(), ids = new Set();
		for (let page = 0; page < 100; page++) {
			signal?.throwIfAborted?.();
			const data = await graphQuery(repository, SUBISSUES_QUERY, { owner, name, number: epicNumber, after }, fresh);
			const issue = data?.repository?.issue;
			if (!issue || !text(issue.id) || issue.number !== epicNumber || !["OPEN", "CLOSED"].includes(issue.state) ||
				!text(issue.updatedAt) || !validConnection(issue.subIssues) || !validSummary(issue.issueDependenciesSummary)) throw new ReadGap("insufficient");
			const list = issue.subIssues;
			if (total !== undefined && (total !== list.totalCount || epic.id !== issue.id || epic.updatedAt !== issue.updatedAt)) throw new ReadGap("insufficient");
			if (epic === undefined) { total = list.totalCount; epic = { id: issue.id, number: issue.number, state: issue.state, stateReason: issue.stateReason ?? null, updatedAt: issue.updatedAt, summary: issue.issueDependenciesSummary }; }
			for (const node of list.nodes) {
				if (!validNode(node) || ids.has(node.id)) throw new ReadGap("insufficient");
				ids.add(node.id);
				nodes.push(node);
			}
			if (!list.pageInfo.hasNextPage) {
				if (nodes.length !== total) throw new ReadGap("insufficient");
				return { epic, nodes };
			}
			const cursor = list.pageInfo.endCursor;
			if (!text(cursor) || cursors.has(cursor) || list.nodes.length === 0 || nodes.length >= total) throw new ReadGap("insufficient");
			cursors.add(cursor);
			after = cursor;
		}
		throw new ReadGap("insufficient");
	}

	async function readRemainingPrs(repository, childNode, prs) {
		const all = [...prs.nodes];
		if (!prs.pageInfo.hasNextPage) {
			if (all.length !== prs.totalCount) throw new ReadGap("insufficient");
			return normalizePrs(all);
		}
		const [owner, name] = repository.split("/");
		let after = prs.pageInfo.endCursor;
		const cursors = new Set([after]);
		const stamp = [childNode.id, childNode.updatedAt];
		for (let page = 1; page < 100 && after; page++) {
			const data = await graphQuery(repository, CLOSING_PRS_QUERY, { owner, name, number: childNode.number, after }, false);
			const issue = data?.repository?.issue;
			if (!issue || !text(issue.id) || issue.id !== childNode.id || !same(stamp, [issue.id, issue.updatedAt]) || !validConnection(issue.closedByPullRequestsReferences)) {
				throw new ReadGap("insufficient");
			}
			const connection = issue.closedByPullRequestsReferences;
			if (connection.totalCount !== prs.totalCount) throw new ReadGap("insufficient");
			all.push(...connection.nodes);
			if (!connection.pageInfo.hasNextPage) {
				if (all.length !== prs.totalCount) throw new ReadGap("insufficient");
				return normalizePrs(all);
			}
			const cursor = connection.pageInfo.endCursor;
			if (!text(cursor) || cursors.has(cursor) || connection.nodes.length === 0 || all.length >= connection.totalCount) throw new ReadGap("insufficient");
			cursors.add(cursor);
			after = cursor;
		}
		throw new ReadGap("insufficient");
	}

	function loadGraph(host, repository, epicNumber) {
		const graphKey = `${host}:${repository.toLowerCase()}#${epicNumber}`;
		if (graphs.has(graphKey)) return graphs.get(graphKey);
		const pending = (async () => {
			if (!pass?.read || !pass?.readBlockers || !access?.token) throw new ReadGap("unavailable");
			const first = await readSubIssues(repository, epicNumber, false);
			// Ask for every child's blockers plus the epic's own blockers in one
			// synchronous batch so readBlockers groups them by permission and size.
			const epicBlockerPromise = pass.readBlockers({ repository: repository.toLowerCase(), access, number: epicNumber });
			const blockerPromises = new Map();
			for (const node of first.nodes) {
				const childRepo = node.repository.nameWithOwner.toLowerCase();
				blockerPromises.set(childKeyOf(childRepo, node.number), pass.readBlockers({ repository: childRepo, access, number: node.number }));
			}
			const [epicBlockerAnswer, finalRead] = await Promise.all([
				epicBlockerPromise,
				readSubIssues(repository, epicNumber, true).catch(() => null),
			]);
			let epicOpenBlockers = null;
			try {
				if (epicBlockerAnswer?.known) {
					const blockers = normalizeBlockers(epicBlockerAnswer.value, repository);
					if (blockers.length === first.epic.summary.totalBlockedBy &&
						blockers.filter(item => item.state === "OPEN").length === first.epic.summary.blockedBy) {
						epicOpenBlockers = sortedNumbers(blockers.filter(item => item.state === "OPEN").map(item => item.number));
					}
				}
			} catch { epicOpenBlockers = null; }

			const finalMap = new Map();
			if (finalRead) for (const node of finalRead.nodes) finalMap.set(childKeyOf(node.repository.nameWithOwner, node.number), node);
			const firstKeys = first.nodes.map(node => childKeyOf(node.repository.nameWithOwner, node.number)).sort();
			const finalKeys = [...finalMap.keys()].sort();
			const membershipStable = Boolean(finalRead) && same(firstKeys, finalKeys) &&
				first.epic.id === finalRead.epic.id && first.epic.updatedAt === finalRead.epic.updatedAt && first.epic.state === finalRead.epic.state;

			const facts = new Map();
			await Promise.all(first.nodes.map(async node => {
				const childRepo = node.repository.nameWithOwner.toLowerCase();
				const key = childKeyOf(childRepo, node.number);
				const summary = node.issueDependenciesSummary;
				const parentOk = Boolean(node.parent && node.parent.number === epicNumber && node.parent.id === first.epic.id &&
					node.parent.repository?.nameWithOwner?.toLowerCase() === repository.toLowerCase());
				const base = {
					id: node.id, number: node.number, repository: childRepo, state: node.state, stateReason: node.stateReason ?? null,
					updatedAt: node.updatedAt, kind: issueKind(node.labels), parentOk, blockersKnown: false,
					openBlockers: null, prsComplete: false, prs: null, stable: false, complete: false,
				};
				facts.set(key, base);
				const [blockerSettled, prsSettled] = await Promise.allSettled([
					blockerPromises.get(key),
					validConnection(node.closingPullRequestsReferences) ? readRemainingPrs(childRepo, node, node.closingPullRequestsReferences) : Promise.reject(new ReadGap("insufficient")),
				]);
				if (blockerSettled.status === "fulfilled" && blockerSettled.value?.known) {
					try {
						const blockers = normalizeBlockers(blockerSettled.value.value, childRepo);
						if (validSummary(summary) && blockers.length === summary.totalBlockedBy &&
							blockers.filter(item => item.state === "OPEN").length === summary.blockedBy) {
							base.blockersKnown = true;
							base.openBlockers = sortedNumbers(blockers.filter(item => item.state === "OPEN").map(item => item.number));
						}
					} catch { /* Unknown blockers stay unknown. */ }
				}
				if (prsSettled.status === "fulfilled") { base.prs = prsSettled.value; base.prsComplete = true; }
				const finalNode = finalMap.get(key);
				base.stable = Boolean(finalNode && same(node, finalNode));
				base.complete = base.parentOk && base.blockersKnown && base.prsComplete && base.stable;
			}));

			const graphComplete = membershipStable && epicOpenBlockers !== null && [...facts.values()].every(child => child.complete);
			return {
				repository: repository.toLowerCase(), epicNumber, epicId: first.epic.id, epicState: first.epic.state,
				epicStateReason: first.epic.stateReason, epicBlockers: epicOpenBlockers, graphComplete,
				membershipStable, children: facts,
			};
		})();
		graphs.set(graphKey, pending);
		return pending;
	}

	function readChildParent(repository, childNumber) {
		const key = childKeyOf(repository, childNumber);
		if (parentReads.has(key)) return parentReads.get(key);
		const [owner, name] = repository.split("/");
		const pending = graphQuery(repository, CHILD_PARENT_QUERY, { owner, name, number: childNumber }, false).then(data => {
			const issue = data?.repository?.issue;
			if (!issue || !text(issue.id) || issue.number !== childNumber || !text(issue.updatedAt) || !issue.parent ||
				!text(issue.parent.id) || !Number.isSafeInteger(issue.parent.number) || issue.parent.number < 1 ||
				!text(issue.parent.repository?.nameWithOwner)) throw new ReadGap("insufficient");
			return { id: issue.id, updatedAt: issue.updatedAt, parentId: issue.parent.id, parentNumber: issue.parent.number,
				parentRepository: issue.parent.repository.nameWithOwner.toLowerCase() };
		});
		parentReads.set(key, pending);
		return pending;
	}

	function journalWatchFor(epicRepository, epicNumber) {
		try {
			const manager = ctx?.sessionManager;
			const entries = manager?.getBranch?.() ?? manager?.getEntries?.() ?? [];
			const byKey = new Map();
			for (const entry of entries) {
				if (entry?.type === "custom" && entry.customType === "daily-driver-watch" && entry.data?.key) byKey.set(entry.data.key, entry.data);
			}
			for (const record of byKey.values()) {
				if (record.lifecycle !== "active" || record.state?.workflow !== "embark" ||
					record.state.repository?.toLowerCase() !== epicRepository.toLowerCase() || record.state.number !== epicNumber) continue;
				return record.state;
			}
		} catch { /* Journal optional on pure obligation route. */ }
		return null;
	}

	function normalizeOptionAssignments() {
		if (typeof assignments === "function") return normalizeOptionList(assignments());
		return normalizeOptionList(assignments);
	}

	function normalizeOptionList(list) {
		if (Array.isArray(list)) return list.filter(item => item && text(item.jobId) && Number.isSafeInteger(item.child) && item.child > 0)
			.map(item => ({ jobId: item.jobId, child: item.child, ...(text(item.agentId) ? { agentId: item.agentId } : {}), ...(text(item.epicRepository) ? { epicRepository: item.epicRepository.toLowerCase() } : {}) }));
		if (list && typeof list === "object") {
			return Object.entries(list).flatMap(([child, item]) => {
				const number = Number(child);
				if (!Number.isSafeInteger(number) || number < 1) return [];
				if (text(item)) return [{ jobId: item, child: number }];
				return item && text(item.jobId) ? [{ jobId: item.jobId, child: number, ...(text(item.agentId) ? { agentId: item.agentId } : {}), ...(text(item.epicRepository) ? { epicRepository: item.epicRepository.toLowerCase() } : {}) }] : [];
			});
		}
		return [];
	}

	// All local job bindings visible to this pass, used to reject one job bound to two children.
	function allBindings(epicKey, epicRepository, epicNumber) {
		if (!allBindingsCache) {
			const list = normalizeOptionAssignments();
			try {
				for (const active of store.active()) {
					if (active.responsibility === "child" && active.worker && text(active.worker.jobId)) {
						list.push({ jobId: active.worker.jobId, child: Number(active.key.split("#")[1].split(":")[0]), ...(text(active.worker.agentId) ? { agentId: active.worker.agentId } : {}) });
					}
				}
			} catch { /* Store.active is available on the live store. */ }
			allBindingsCache = list;
		}
		const watch = journalWatchFor(epicRepository, epicNumber);
		const fromWatch = (watch?.workers ?? []).filter(item => item && text(item.jobId) && Number.isSafeInteger(item.issue))
			.map(item => ({ jobId: item.jobId, child: item.issue, ...(text(item.agentId) ? { agentId: item.agentId } : {}) }));
		return [...allBindingsCache, ...fromWatch].filter(item => !item.epicRepository || item.epicRepository === epicRepository.toLowerCase());
	}

	function candidateFor(record, epicKey, epicRepository, epicNumber, childNumber) {
		if (record.worker && text(record.worker.jobId)) {
			return { candidate: { jobId: record.worker.jobId, child: childNumber, ...(text(record.worker.agentId) ? { agentId: record.worker.agentId } : {}) }, conflict: false };
		}
		const candidates = allBindings(epicKey, epicRepository, epicNumber).filter(item => item.child === childNumber);
		const distinct = [...new Set(candidates.map(item => item.jobId))];
		const first = distinct.length === 1 ? candidates.find(item => item.jobId === distinct[0]) : undefined;
		return { candidate: first ? { jobId: first.jobId, child: childNumber, ...(text(first.agentId) ? { agentId: first.agentId } : {}) } : undefined, conflict: distinct.length > 1 };
	}

	async function workerFor(childNumber, candidate, all) {
		if (!candidate) return null;
		const key = `${childNumber}:${candidate.jobId}:${candidate.agentId ?? ""}`;
		if (!workerReads.has(key)) {
			workerReads.set(key, examineWorker({
				context: ctx, subject: { jobId: candidate.jobId, ...(candidate.agentId ? { worker: candidate.agentId } : {}), child: childNumber },
				snapshot: liveSnapshot(), assignments: all, registry, maxConcurrency, readResult, now: clock,
			}));
		}
		return workerReads.get(key);
	}

	function gapResult(reason, now) {
		const failed = reason === "unavailable" || reason === "failed";
		return { coverage: failed ? "failed" : "incomplete", failure: failed ? "unavailable" : "incomplete", observedAt: now };
	}

	function registerOpenChildren(record, graph) {
		let added = 0, failed = 0;
		for (const child of graph.children.values()) {
			if (child.state !== "OPEN") continue;
			const key = childObligationKey(record.key, child.number, child.repository);
			try {
				const existing = store(key, "inspect", { responsibility: "child" });
				if (!existing) {
					store(key, "register", epicRegistrationInput("child", clock()));
					added++;
				}
			} catch { failed++; }
		}
		return { added, failed };
	}

	async function examineChild(record, parsed, now) {
		const parent = await readChildParent(parsed.repository, parsed.number);
		const graph = await loadGraph(parsed.host, parent.parentRepository, parent.parentNumber);
		const child = graph.children.get(childKeyOf(parsed.repository, parsed.number));
		const watch = journalWatchFor(parent.parentRepository, parent.parentNumber);
		const holds = dispatchHolds(record, watch?.holds, parent.parentRepository, parsed.number);
		if (!child || !child.parentOk || child.id !== parent.id || parent.parentNumber !== graph.epicNumber ||
			child.repository !== parsed.repository.toLowerCase()) {
			return { ...gapResult("incomplete", now), attention: "coverage" };
		}
		const { candidate, conflict } = candidateFor(record, record.key, parent.parentRepository, graph.epicNumber, child.number);
		const all = allBindings(record.key, parent.parentRepository, graph.epicNumber);
		const workerResult = conflict ? null : await workerFor(child.number, candidate, all);
		const capacity = await passCapacity();
		const material = {
			epic: `${graph.repository}#${graph.epicNumber}`, child: child.number, state: child.state, stateReason: child.stateReason,
			kind: child.kind, graphComplete: graph.graphComplete, memberStable: child.stable,
			blockersKnown: child.blockersKnown, openBlockers: child.blockersKnown ? child.openBlockers : null,
			prsComplete: child.prsComplete, prs: child.prsComplete ? child.prs : null,
			worker: workerResult?.status === "success" ? {
				jobId: workerResult.facts.job, agentId: workerResult.facts.identity, state: workerResult.facts.state,
				termination: workerResult.facts.termination, resultDigest: workerResult.facts.resultDigest,
				deliveryPending: workerResult.facts.deliveryPending,
			} : candidate && !conflict ? { jobId: candidate.jobId, agentId: candidate.agentId ?? null, state: "unknown" } : null,
			workerConflict: Boolean(conflict), holds,
			capacity: { known: capacity.known, limit: capacity.limit, active: capacity.active, available: capacity.available, unlimited: capacity.unlimited },
			reason: null, matterPending: null,
		};

		if (child.state === "CLOSED") {
			if (!child.blockersKnown || !child.prsComplete || !child.stable) return { ...gapResult("incomplete", now), attention: "coverage" };
			material.reason = "closed";
			return { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: child.updatedAt,
				material, blockers: child.openBlockers };
		}
		// Incomplete blockers, unstable membership or unconfirmed parent never prove runnable work.
		if (!child.blockersKnown || !child.stable) {
			return { ...gapResult("incomplete", now), attention: "coverage" };
		}
		if (conflict || candidate && (!workerResult || workerResult.status !== "success")) {
			return { ...gapResult(workerResult?.status === "failed" ? "unavailable" : "incomplete", now), attention: "coverage" };
		}
		if (material.worker?.state === "running") {
			// A live job covers only its own child; other children never inherit it.
			material.reason = "running";
			return { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: child.updatedAt,
				material, blockers: child.openBlockers };
		}
		if (holds.length) {
			material.reason = "held";
			return { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: child.updatedAt,
				material, blockers: child.openBlockers };
		}
		if (child.openBlockers.length) {
			// Blocked children wait for actual verified blocker closure, even after worker exit.
			return { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: child.updatedAt,
				material, blockers: child.openBlockers };
		}
		// Unblocked, no holds: needs free and known capacity to prompt coordinator action.
		const freeCapacity = capacity.known && (capacity.unlimited || capacity.available > 0);
		if (!child.prsComplete || !freeCapacity) {
			material.reason = !child.prsComplete ? "incomplete-prs" : capacity.known ? "capacity-full" : "capacity-unknown";
			const result = { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: child.updatedAt,
				material, blockers: child.openBlockers, attention: material.reason === "capacity-unknown" ? "uncertain" : "capacity" };
			if (material.reason !== "capacity-full") result.deadline = now + 120000;
			return result;
		}
		const ended = material.worker?.state === "terminated";
		material.reason = ended ? "worker-ended" : "unassigned";
		// One durable matter per distinct condition. Retain it through busy turns and
		// retries until admission/delivery, without nagging after normal delivery.
		const proposed = ended
			? digest(["rmb-epic-child-ended", graph.repository, graph.epicNumber, child.number, material.worker.jobId, material.worker.termination])
			: digest(["rmb-epic-child-unassigned", graph.repository, graph.epicNumber, child.number]);
		const pending = record.lastSuccess?.material?.matterPending;
		const delivered = pending && record.delivery?.matter === pending && record.delivery?.outcome === "delivered";
		material.matterPending = pending && !delivered ? pending : delivered && pending === proposed ? null : proposed;
		if (!material.matterPending) material.reason = "covered";
		return { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: child.updatedAt,
			material, blockers: child.openBlockers };
	}

	async function examineEpic(record, parsed, now) {
		const graph = await loadGraph(parsed.host, parsed.repository, parsed.number);
		const registered = registerOpenChildren(record, graph);
		const watch = journalWatchFor(parsed.repository, parsed.number);
		const holds = dispatchHolds(record, watch?.holds, parsed.repository, null);
		const capacity = await passCapacity();
		const all = allBindings(record.key, graph.repository, graph.epicNumber);
		const summaries = await Promise.all([...graph.children.values()].map(async child => {
			if (child.state === "CLOSED") return { number: child.number, state: child.state, blockers: child.openBlockers, worker: "closed", complete: child.complete };
			const { candidate, conflict } = candidateFor(record, record.key, graph.repository, graph.epicNumber, child.number);
			const result = conflict ? null : await workerFor(child.number, candidate, all);
			const workerState = result?.status === "success" ? result.facts.state : candidate || conflict ? "unknown" : "unassigned";
			return { number: child.number, state: child.state, blockers: child.blockersKnown ? child.openBlockers : null, worker: workerState, complete: child.complete };
		}));
		summaries.sort((a, b) => a.number - b.number);
		const openChildren = sortedNumbers([...graph.children.values()].filter(child => child.state === "OPEN").map(child => child.number));
		const material = {
			state: graph.epicState, stateReason: graph.epicStateReason, graphComplete: graph.graphComplete,
			membershipStable: graph.membershipStable, childCount: graph.children.size, openChildren,
			epicBlockers: graph.epicBlockers, capacity: { known: capacity.known, limit: capacity.limit, active: capacity.active,
				available: capacity.available, unlimited: capacity.unlimited },
			holds, children: summaries, registeredChildren: registered.added, registrationFailures: registered.failed,
		};
		if (!graph.graphComplete || !capacity.known || registered.failed > 0) {
			return { ...gapResult("incomplete", now), attention: "coverage" };
		}
		return { key: record.key, scope: record.scope, coverage: "covered", observedAt: now, revision: graph.epicId,
			material, blockers: graph.epicBlockers ?? [] };
	}

	async function examine(record) {
		try {
			if (!record || !isEpicObligation(record) || signal?.aborted) return gapResult("incomplete", clock());
			const parsed = parseKey(record.key);
			const scope = record.scope ?? record.responsibility;
			if ((record.responsibility === "epic" && scope !== "epic") || (record.responsibility === "child" && scope !== "child")) {
				return gapResult("incomplete", clock());
			}
			return record.responsibility === "epic" ? await examineEpic(record, parsed, clock()) : await examineChild(record, parsed, clock());
		} catch (error) {
			return { ...gapResult(error instanceof ReadGap ? error.reason : "unavailable", clock()), attention: "coverage" };
		}
	}

	function decide(record, result) {
		if (!isEpicObligation(record) || result?.coverage !== "covered") return undefined;
		const material = result.material ?? {};
		if (record.responsibility === "child") {
			if (material.state === "CLOSED" && !record.pending.length && !record.delivery?.running) {
				return { discharge: "coordinated" };
			}
			if (!material.matterPending || !record.authority.includes("notify") || record.holds.includes(record.scope)) return undefined;
			const where = `${material.epic} child #${material.child}`;
			const text = material.reason === "worker-ended"
				? `Uncovered epic work: ${where} has no live worker (prior job ${material.worker?.termination ?? "ended"}) and no open blockers. Review its result and current state before coordinating next work; Remembrancer did not start a replacement.`
				: `Unassigned runnable epic work: ${where} has no live worker, no open blockers and free capacity (${material.capacity.unlimited ? "unlimited" : `${material.capacity.available} free`}). Assign or coordinate it under existing authority; Remembrancer dispatches no workers.`;
			return { remembrance: { matter: material.matterPending, text } };
		}
		if (record.responsibility === "epic" && material.graphComplete && material.state === "CLOSED" &&
			material.childCount > 0 && material.openChildren.length === 0 && record.actionEvidence?.kind === "coordinate" &&
			!record.pending.length && !record.delivery?.running) {
			return { discharge: "coordinated" };
		}
		return undefined;
	}

	return { examine, decide };
}

/**
 * Standalone `beginConsiderance` adapter for the live route's existing
 * `beginConsiderance` seam. Uses one shared client, one pass and one
 * `examinations` per Considerance. `rmb-dispatch.mjs` integrates `epicActions`
 * directly once shared dispatch lands.
 */
export function createEpicConsiderance({ host = (process.env.GH_HOST || "github.com").toLowerCase(), client, authenticate, now = Date.now, listServices, ...epicOptions } = {}) {
	const clock = typeof now === "function" ? now : Date.now;
	// Synchronous begin object works with both synchronous and awaited callers.
	return function beginConsiderance(input) {
		const { signal } = input;
		let resolved;
		const ready = (async () => {
			client ??= createGitHubClient({ root: host === "github.com" ? undefined : `https://${host}/api/v3/`, now: clock });
			let access;
			try { access = await authenticate(host, signal); } catch { access = undefined; }
			const pass = client.considerance(signal);
			const examinations = createExaminations({ pass, access, context: input.ctx, now: clock, listServices });
			const actions = epicActions({ ...input, now: clock, ...epicOptions, pass, access });
			resolved = { pass, actions, access };
			return resolved;
		})();
		return {
			async examine(record) { return (await ready).actions.examine(record); },
			decide(record, result) {
				if (!resolved || !isEpicObligation(record)) return undefined;
				const decision = resolved.actions.decide(record, result);
				if (decision?.discharge && !record.pending.length) {
					input.store(record.key, "discharge", { ...result, scope: record.responsibility, responsibility: record.responsibility,
						revision: record.revision, subjectRevision: result.revision, outcome: decision.discharge });
					return {};
				}
				return decision;
			},
			close() { void ready.then(value => value.pass.close(), () => {}); },
		};
	};
}
