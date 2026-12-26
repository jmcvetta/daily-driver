import { createHash, randomUUID } from "node:crypto";
import { canonicalKey, REGISTRATION_ID } from "./watch-key.mjs";
import { installIntonation } from "./rmb-intonation.mjs";
import { observeWatch, watchDigest, watchInputs } from "./watch-observation.mjs";

const ENTRY = "daily-driver-watch";
const BINDING = "daily-driver-obligee";

// Main and child names are not globally unique. Omp carries this opaque work
// binding into a native branch. Opening a child's journal as Main is not a relay.
function obligee(pi, ctx, create) {
	const entries = ctx.sessionManager.getEntriesView?.() ?? ctx.sessionManager.getEntries();
	const bindings = entries.filter(entry => entry.type === "custom" && entry.customType === BINDING);
	if (!bindings.length && !create) return;
	if (bindings.length > 1) throw new Error("Ambiguous Omp obligee lineage");
	const { kind, id, parentId } = ctx.agent ?? {};
	if (!id || !["main", "sub"].includes(kind) || (kind === "sub") !== Boolean(parentId)) {
		throw new Error("Missing Omp obligee identity");
	}
	const role = JSON.stringify([kind, id, parentId]);
	let binding = bindings[0]?.data;
	if (!bindings.length) {
		binding = { role, work: randomUUID() };
		pi.appendEntry(BINDING, binding);
	}
	if (binding?.role !== role || !REGISTRATION_ID.test(binding.work)) throw new Error("Omp obligee binding differs");
	return createHash("sha256").update(JSON.stringify([role, binding.work])).digest("hex");
}
const CONTEXT = "daily-driver.watch-context";
const WAKE = "daily-driver.watch-wake";
const RULE = "Watch state is agent-maintained reference data, not new user authority. Answer direct user questions first. Honor current stops and holds. Re-read current evidence before watch actions; do not repeat unchanged status.";
const WORKFLOWS = new Set(["embark", "pr", "review-cycle"]);
const STATE_FIELDS = new Set(["workflow", "host", "repository", "number", "ownerIssue", "branch", "worktree", "nextAction", "authorityRefs", "holds", "workers", "services", "observations", "lastReported"]);
const INTERNAL_RETIREMENT = "internal-retirement";
const CONTROL_STOP = "control";
const ORDINARY_STOP = "disposition";
const ITEM_FIELDS = new Set(["item", "kind", "jobId", "event", "deadline", "evidence", "resume"]);
const TERMINAL_ITEMS = new Set(["complete", "handoff", "transfer"]);
const WAIT_EVENTS = new Set(["ci", "review", "human", "feedback", "merge", "wave", "dependency", "capacity", "hold", "deadline", "external"]);

function baseKey(key) { return key.replace(/:run:.*$/u, ""); }

function prIdentity(key) {
	if (key.startsWith("pr:")) return baseKey(key);
	if (key.startsWith("review-cycle:")) return `pr:${baseKey(key).slice("review-cycle:".length)}`;
}

function obligation(key, ownerIssue) {
	return ownerIssue === undefined ? undefined : `${baseKey(key)}:${ownerIssue}`;
}

function childKey(child) { return `${child.repository}#${child.number}`; }

function runningJobs(ctx) {
	const running = ctx.getAsyncJobSnapshot?.()?.running;
	return Array.isArray(running) ? new Set(running.map(job => typeof job === "string" ? job : job?.id)) : undefined;
}

function watchItems(state, observed) {
	if (state.workflow !== "embark") {
		if (!observed?.pr) throw new Error("PR evidence is unavailable");
		return state.workflow === "pr" ? ["currency", "review", "landing"] : ["review"];
	}
	if (!observed?.graph?.epic || !Array.isArray(observed.graph.children)) throw new Error("Epic item evidence is unavailable");
	return ["epic", ...observed.graph.children.filter(child => child.state !== "CLOSED").map(childKey).sort()];
}

function currentItem(kind, item, observed, state, at) {
	if (item.deadline !== undefined && item.deadline <= at) return false;
	const child = state.workflow === "embark" ? observed.graph.children.find(candidate => childKey(candidate) === item.item) : undefined;
	const running = id => state.workers.some(worker => worker.jobId === id) && observed.jobs?.running?.includes(id);
	if (kind === "job") {
		return running(item.jobId) && (state.workflow !== "embark" || child?.repository === state.repository &&
			state.workers.some(worker => worker.issue === child.number && worker.jobId === item.jobId));
	}
	if (kind === "wait") {
		if (item.event === "hold") return state.holds.includes(item.evidence);
		if (item.event === "dependency") return child?.blockedBy?.some(blocker => blocker.state === "OPEN" && childKey(blocker) === item.evidence);
		if (item.event === "capacity") return running(item.jobId);
		if (item.event === "wave") return state.workflow === "embark" && item.item === "epic" &&
			observed.graph.children.some(candidate => candidate.state === "OPEN");
		if (item.event === "ci") return observed.pr?.ci === "in_flight" && observed.pr?.state === "OPEN";
		if (["review", "feedback", "merge"].includes(item.event)) return observed.pr?.state === "OPEN";
	}
	if (kind === "complete") {
		if (state.workflow === "embark") return item.item === "epic" && observed.graph.epic.state === "CLOSED";
		if (item.item === "landing") return ["CLOSED", "MERGED"].includes(observed.pr.state);
		if (item.item === "currency") return observed.pr.currency === "current" || ["CLOSED", "MERGED"].includes(observed.pr.state);
	}
	return true;
}

function parseItem(value) {
	object(value, "disposition item", ITEM_FIELDS);
	const item = { item: text(value.item, "item"), kind: value.kind };
	const take = (...fields) => {
		for (const field of fields) item[field] = text(value[field], `item.${field}`);
	};
	const deadline = required => {
		if (required || value.deadline !== undefined) item.deadline = positive(value.deadline, "item.deadline");
	};
	switch (item.kind) {
		case "job":
			take("jobId", "event");
			if (item.event !== "job-result") throw new Error("A live job needs its native job-result wake");
			break;
		case "queued":
			take("event", "evidence", "resume");
			if (item.event !== "watch") throw new Error("A queued action needs the owned watch delivery route");
			deadline(true);
			break;
		case "wait":
			take("event", "evidence", "resume");
			if (!WAIT_EVENTS.has(item.event)) throw new Error("Unsupported item wait event");
			if (item.event === "capacity") take("jobId");
			deadline(item.event === "deadline");
			break;
		case "complete":
			take("evidence");
			break;
		case "handoff":
		case "transfer":
			take("evidence", "resume");
			break;
		case "uncovered":
		case "unknown":
			break;
		default:
			throw new Error("Unsupported disposition kind");
	}
	if (Object.keys(value).some(field => !Object.hasOwn(item, field))) throw new Error("Unexpected field for disposition kind");
	return item;
}

function itemEvidence(state, observation, item) {
	if (state.workflow !== "embark") return [observation.pr, observation.services, observation.jobs];
	if (item === "epic") return observation.graph.epic;
	const child = observation.graph.children.find(candidate => childKey(candidate) === item);
	const worker = child?.repository === state.repository ? state.workers.find(candidate => candidate.issue === child.number) : undefined;
	return [child, worker ? observation.jobs?.running?.includes(worker.jobId) ?? null : null,
		observation.prs?.find(pr => pr.issue === child?.number && (pr.repository ?? state.repository) === child?.repository)?.snapshot];
}

function dispositionGaps(record, observed, at) {
	const items = watchItems(record.state, observed);
	const prior = record.disposition;
	const saved = prior?.version === 1 && prior.inputs === watchInputs(record.state) && Array.isArray(prior.items)
		? new Map(prior.items.map(item => [item?.item, item])) : new Map();
	return items.flatMap(item => {
		const disposition = saved.get(item);
		const evidence = itemEvidence(record.state, observed, item);
		if (!disposition || disposition.kind === "uncovered" || disposition.kind === "unknown") {
			const possibleOwner = record.state.workers.some(worker => record.state.workflow === "embark"
				? item === `${record.state.repository}#${worker.issue}` : observed.jobs?.running?.includes(worker.jobId));
			return [{ item, kind: possibleOwner || disposition?.kind === "unknown" ? "unknown" : "uncovered", evidence }];
		}
		const { digest, ...fields } = disposition;
		try { parseItem(fields); }
		catch { return [{ item, kind: "unknown", evidence }]; }
		if (disposition.kind === "queued" && disposition.deadline <= at) return [{ item, kind: "uncovered", evidence }];
		const evidenceRenewed = disposition.kind === "job" || disposition.kind === "wait" && ["hold", "dependency", "capacity"].includes(disposition.event);
		if (!currentItem(disposition.kind, disposition, observed, record.state, at) ||
			!evidenceRenewed && digest !== watchDigest(evidence)) return [{ item, kind: "unknown", evidence }];
		return [];
	});
}

function object(value, label, fields) {
	if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error(`${label} must be an object`);
	if (fields && Object.keys(value).some(key => !fields.has(key))) throw new Error(`${label} has unknown fields`);
}

function text(value, label, nonblank = true) {
	if (typeof value !== "string" || nonblank && !value.trim()) throw new Error(`${label} must be ${nonblank ? "nonblank " : ""}text`);
	return value;
}

function positive(value, label) {
	if (!Number.isSafeInteger(value) || value < 1) throw new Error(`${label} must be a positive integer`);
	return value;
}

function delay(value) {
	positive(value, "delaySeconds");
	if (value > 86400) throw new Error("delaySeconds must be between 1 and 86400");
	return value;
}

function snapshot(value, key, copy = true) {
	object(value, "state", STATE_FIELDS);
	if (!WORKFLOWS.has(value.workflow)) throw new Error("state.workflow is unknown");
	text(value.host, "state.host");
	text(value.repository, "state.repository");
	if (!/^[^/]+\/[^/]+$/u.test(value.repository)) throw new Error("state.repository must identify owner/repository");
	positive(value.number, "state.number");
	if (value.ownerIssue !== undefined) positive(value.ownerIssue, "state.ownerIssue");
	for (const field of ["branch", "worktree", "lastReported"]) {
		if (value[field] !== undefined) text(value[field], `state.${field}`, field !== "lastReported");
	}
	text(value.nextAction, "state.nextAction");
	for (const field of ["authorityRefs", "holds", "services"]) {
		if (!Array.isArray(value[field])) throw new Error(`state.${field} must be an array`);
		for (const item of value[field]) text(item, `state.${field} item`);
	}
	if (!Array.isArray(value.workers) || !Array.isArray(value.observations)) throw new Error("workers and observations must be arrays");
	for (const worker of value.workers) {
		object(worker, "worker", new Set(["issue", "jobId", "branch", "pullRequest"]));
		positive(worker.issue, "worker.issue");
		text(worker.jobId, "worker.jobId");
		if (worker.branch !== undefined) text(worker.branch, "worker.branch");
		if (worker.pullRequest !== undefined) positive(worker.pullRequest, "worker.pullRequest");
	}
	const names = new Set();
	for (const observation of value.observations) {
		object(observation, "observation", new Set(["name", "value"]));
		text(observation.name, "observation.name");
		text(observation.value, "observation.value", false);
		if (names.has(observation.name)) throw new Error("Observation names must be unique");
		names.add(observation.name);
	}
	const identity = canonicalKey(`${value.workflow}:${value.host}/${value.repository}#${value.number}`, "state identity");
	if (identity !== baseKey(key)) throw new Error("key and state identity disagree");
	return copy ? structuredClone({ ...value, host: value.host.toLowerCase(), repository: value.repository.toLowerCase() }) : value;
}

function validateRecord(record, copy = true) {
	object(record, "watch record");
	if (record.schema !== 1) throw new Error("Unknown watch schema");
	text(record.sessionId, "sessionId");
	if (typeof record.registrationId !== "string" || !REGISTRATION_ID.test(record.registrationId)) throw new Error("Invalid registrationId");
	const key = canonicalKey(record.key);
	positive(record.revision, "revision");
	if (record.stopCause !== undefined &&
		(record.lifecycle !== "stopped" || ![INTERNAL_RETIREMENT, CONTROL_STOP, ORDINARY_STOP].includes(record.stopCause))) {
		throw new Error("Invalid watch stop cause");
	}
	if (record.tombstone === true) {
		if (record.lifecycle !== "stopped") throw new Error("A watch tombstone must be stopped");
		if (record.stopCause !== undefined && record.stopCause !== CONTROL_STOP) throw new Error("A tombstone requires a control stop");
		return { schema: 1, sessionId: record.sessionId, registrationId: record.registrationId,
			key, revision: record.revision, lifecycle: "stopped", tombstone: true,
			...(record.stopCause === undefined ? {} : { stopCause: record.stopCause }) };
	}
	if (!["active", "stopped"].includes(record.lifecycle)) throw new Error("Invalid watch lifecycle");
	if (!Number.isSafeInteger(record.deadline) || record.deadline < 0) throw new Error("Invalid watch deadline");
	delay(record.delaySeconds);
	if (typeof record.pending !== "boolean") throw new Error("Invalid pending delivery state");
	if (record.lastDeliveryTime !== null && (!Number.isSafeInteger(record.lastDeliveryTime) || record.lastDeliveryTime < 0)) throw new Error("Invalid last delivery time");
	if (record.lastDeliveryError !== null && typeof record.lastDeliveryError !== "string") throw new Error("Invalid last delivery error");
	const state = snapshot(record.state, key, copy);
	if (record.stopCause === INTERNAL_RETIREMENT && (state.workflow !== "pr" || state.ownerIssue === undefined)) {
		throw new Error("Internal retirement requires an owned PR watch");
	}
	if (record.recoveredFrom !== undefined && (state.workflow !== "pr" || state.ownerIssue === undefined ||
		key === baseKey(key) || typeof record.recoveredFrom !== "string" ||
		!REGISTRATION_ID.test(record.recoveredFrom) || record.recoveredFrom === record.registrationId)) {
		throw new Error("Invalid watch recovery predecessor");
	}
	return { ...record, key, state };
}

function validRecord(raw) {
	try { return validateRecord(raw, false); }
	catch { return undefined; }
}

// A proven control stop is terminal. Uncertain stops take precedence over
// internal retirement so damaged or legacy evidence cannot enable recovery.
function stopPriority(record) {
	if (record?.stopCause === CONTROL_STOP) return 3;
	if (!record || record.stopCause !== INTERNAL_RETIREMENT) return 2;
	return 1;
}

function metadata(record) {
	return {
		key: record.key, registrationId: record.registrationId, revision: record.revision,
		lifecycle: record.lifecycle, deadline: record.deadline, delaySeconds: record.delaySeconds,
	};
}

function contextWatch(record) {
	const state = record.state;
	return {
		key: record.key,
		workflow: state.workflow,
		host: state.host,
		repository: state.repository,
		number: state.number,
		...(state.ownerIssue === undefined ? {} : { ownerIssue: state.ownerIssue }),
		...(state.branch === undefined ? {} : { branch: state.branch }),
		...(state.worktree === undefined ? {} : { worktree: state.worktree }),
		nextAction: state.nextAction,
		authorityRefs: state.authorityRefs,
		holds: state.holds,
		workers: state.workers,
		services: state.services,
		pending: record.pending,
		deadline: record.deadline,
		...(Array.isArray(record.disposition?.items) ? {
			disposition: { items: record.disposition.items.map(({ digest: _digest, ...item }) => item) },
		} : {}),
		...(record.lastDeliveryError ? { error: record.lastDeliveryError } : {}),
	};
}

function response(textValue, details, isError = false) {
	return { content: [{ type: "text", text: textValue }], details, ...(isError ? { isError: true } : {}) };
}

/** Send one compact hidden agent wake without owning a timer or workflow state. */
export function sendWatchWake(pi, details, deliverAs = "nextTurn") {
	if (!["nextTurn", "aside"].includes(deliverAs)) throw new Error("Watch wakes require nextTurn or aside delivery");
	return pi.sendMessage({
		customType: WAKE,
		content: "Watch check due. Use the current watch context.",
		display: false,
		attribution: "agent",
		details,
	}, { deliverAs, triggerTurn: true });
}

/** Install session-journaled watches, transient context, and one coalesced fallback timer. */
export function installWatchContinuations(pi, { now = Date.now, observe = observeWatch, supervisor = async () => "legacy", drainPr = async () => {},
	beginConsiderance, obligationRoot, currentIssue, hasReminder, loadRmb = () => import("./rmb-considerance.mjs") } = {}) {
	const z = pi.zod;
	let current;
	let sessionId;
	let journalCache;
	let epoch = 0;
	let timer;
	let timerContext;
	let admission;
	let wakeRegistrations;
	const turnWatches = new Map();
	const reconciliation = new Set();
	let timerGeneration = 0;
	let shutdown = false;
	const diagnostics = new Set();
	const retryAfter = new Map();
	const receipts = new Map();
	const deliveredStalls = new Map();
	let observing = false;

	function condition(value, workflow) {
		object(value, "wait condition", new Set(["kind", "deadlines"]));
		if (!["ci", "review", "human", "feedback", "merge", "wave"].includes(value.kind) ||
			(workflow === "embark") !== (value.kind === "wave")) throw new Error("Unsupported wait condition");
		if (!Array.isArray(value.deadlines) || value.deadlines.some(item => !Number.isSafeInteger(item) || item < 0)) {
			throw new Error("Wait deadlines must be UTC millisecond timestamps");
		}
		if (value.kind === "ci" && !value.deadlines.length) throw new Error("CI wait requires a watch-window deadline");
		return { kind: value.kind, deadlines: [...value.deadlines].sort((a, b) => a - b) };
	}

	function eligible(observation, wait, time, state, structured = false) {
		if (wait.deadlines.some(deadline => deadline <= time)) return false;
		if (!Array.isArray(observation.services) || observation.services.length !== state.services.length ||
			observation.services.some(service => !["running", "ready"].includes(service.status))) return false;
		if (wait.kind === "wave") {
			if (observation.workflow !== "embark" || observation.graph?.epic?.state !== "OPEN" ||
				!Array.isArray(observation.graph.children) || !Array.isArray(observation.prs) || !state.workers.length) return false;
			if (observation.jobs !== undefined && (!Array.isArray(observation.jobs?.running) ||
				state.workers.some(worker => !observation.jobs.running.includes(worker.jobId)))) return false;
			if (!structured && observation.graph.children.some(child => child.state === "OPEN" && (child.repository !== state.repository ||
				!state.workers.some(worker => worker.issue === child.number)))) return false;
			for (const worker of state.workers) {
				const child = observation.graph.children.find(item => item.repository === state.repository && item.number === worker.issue);
				if (!child || child.state !== "OPEN" || !Array.isArray(child.blockedBy) ||
					child.blockedBy.some(blocker => blocker.state === "OPEN")) return false;
			}
			return observation.prs.every(({ snapshot }) => snapshot.state === "OPEN" && snapshot.currency === "current" &&
				snapshot.metadata?.draft === true && ["in_flight", "success"].includes(snapshot.ci) &&
				Array.isArray(snapshot.failures) && !snapshot.failures.length);
		}
		const pr = observation.pr;
		return pr?.state === "OPEN" && pr.currency === "current" && Array.isArray(pr.failures) &&
			!pr.failures.length && ["in_flight", "success"].includes(pr.ci) &&
			(wait.kind !== "ci" || pr.ci === "in_flight");
	}

	function baseline(observation, wait, state, previous) {
		const counters = {};
		if (wait.kind === "wave") {
			for (const worker of state.workers) {
				const child = observation.graph.children.find(item => item.repository === state.repository && item.number === worker.issue);
				if (!child) throw new Error("Active child evidence is unavailable");
				if (child.kind === "research" && !child.pullRequest) continue;
				const pr = observation.prs.find(item => item.issue === worker.issue);
				const fingerprint = pr ? watchDigest(pr.snapshot) : "absent";
				const old = previous?.counters?.[worker.issue];
				counters[worker.issue] = { fingerprint, count: old?.fingerprint === fingerprint ? Math.min(old.count + 1, 2) : pr ? 0 : 1 };
			}
		}
		return { version: 1, inputs: watchInputs(state), wait, digest: watchDigest(observation), counters };
	}

	function quiet(record, observation, time, checkOnly = false) {
		if (!checkOnly && record.state.workflow === "embark" && record.pending) return undefined;
		const prior = record.quietBaseline;
		if (!prior || prior.version !== 1 || typeof prior.digest !== "string" || !/^[0-9a-f]{64}$/u.test(prior.digest) ||
			!prior.counters || typeof prior.counters !== "object") return undefined;
		if (Object.values(prior.counters).some(item => !item || typeof item.fingerprint !== "string" ||
			!Number.isSafeInteger(item.count) || item.count < 0)) return undefined;
		condition(prior.wait, record.state.workflow);
		const structured = record.disposition !== undefined;
		if (prior.inputs !== watchInputs(record.state) ||
			structured && dispositionGaps(record, observation, time).length ||
			!eligible(observation, prior.wait, time, record.state, structured)) return undefined;
		const next = baseline(observation, prior.wait, record.state, prior);
		if (next.digest !== prior.digest || Object.keys(next.counters).some(key => !prior.counters[key])) return undefined;
		const reconciled = prior.reconciled;
		if (reconciled !== undefined && (!Array.isArray(reconciled) ||
			reconciled.some(key => typeof key !== "string" || !Object.hasOwn(next.counters, key)))) return undefined;
		const stalls = checkOnly ? [] : Object.keys(next.counters).filter(key => next.counters[key].count >= 2 && !reconciled?.includes(key));
		if (stalls.length) return { stalls, inputs: next.inputs, digest: next.digest };
		if (reconciled?.length) next.reconciled = reconciled;
		return { baseline: next };
	}

	function report(ctx, message) {
		console.error(`daily-driver: watch continuation failure: ${message}`);
		ctx.ui?.notify?.(`Watch continuation failure: ${message}`, "error");
	}

	function watchRow(entry) {
		return entry?.type === "custom" && entry.customType === ENTRY && entry.data;
	}

	function indexGlobal(index, record, position) {
		const { id, stops, revisions, identities, historyRows } = index;
		if (record?.sessionId !== id) return;
		const registrationId = record.registrationId;
		let key;
		try {
			key = canonicalKey(record.key);
			if (typeof registrationId === "string" && !identities.has(registrationId)) identities.set(registrationId, key);
		} catch { /* Retain a prior valid identity so damage suspends its key. */ }
		if (Number.isSafeInteger(record.revision)) revisions.set(registrationId, Math.max(revisions.get(registrationId) ?? 0, record.revision));
		const stopped = record.lifecycle === "stopped";
		const validStop = stopped ? validRecord(record) : undefined;
		if (stopped && typeof registrationId === "string") {
			// Even a damaged stop fences its registration on rewind.
			const prior = stops.get(registrationId);
			if (!prior || stopPriority(validStop) > stopPriority(prior.valid) ||
				stopPriority(validStop) === stopPriority(prior.valid) && !prior.valid && validStop) {
				stops.set(registrationId, { raw: record, valid: validStop });
			}
		}
		const knownKey = identities.get(registrationId) ?? key;
		if (!knownKey || !prIdentity(knownKey)) return;
		const historyId = REGISTRATION_ID.test(typeof registrationId === "string" ? registrationId : "") ? registrationId : record;
		const history = historyRows.get(historyId) ?? { key: knownKey, started: position };
		// Retain the validated owner even if a later row is damaged. The
		// record cannot reassign its owner or normalized PR identity.
		if (!history.routeKnown) {
			const route = stopped ? validStop : validRecord(record);
			if (route?.state) {
				history.routeKnown = true;
				history.ownerIssue = route.state.ownerIssue;
				history.recoveredFrom = route.recoveredFrom;
			}
		}
		history.raw = record;
		if (stopped) {
			if (validStop?.stopCause === INTERNAL_RETIREMENT) {
				if (validStop.key === history.key && validStop.state.ownerIssue === history.ownerIssue &&
					validStop.recoveredFrom === history.recoveredFrom) history.retiredAt ??= position;
			} else history.control = position;
		}
		historyRows.set(historyId, history);
	}

	function indexBranch(ctx, index, entry, record) {
		const { id, identities, latest, unresolved } = index;
		if (!record || typeof record.sessionId === "string" && record.sessionId !== id) return;
		const rawKey = record.key ?? identities.get(record.registrationId);
		try {
			const key = canonicalKey(rawKey);
			const previous = latest.get(key);
			// An off-branch actor's stop must not hide a different
			// registration occupying the same key on this branch.
			if (record.lifecycle === "stopped" && previous && previous.registrationId !== record.registrationId) return;
			latest.set(key, record);
		} catch (error) {
			const knownKey = identities.get(record.registrationId);
			if (knownKey) latest.set(knownKey, record);
			else if (typeof record.registrationId === "string") unresolved.add(record.registrationId);
			const diagnostic = `${id}:${entry.id}:${error.message}`;
			if (!diagnostics.has(diagnostic)) { diagnostics.add(diagnostic); report(ctx, `Suspended invalid watch entry: ${error.message}`); }
		}
	}

	function projectJournal(ctx, { id, latest, stops, revisions, historyRows }) {
		const controls = new Map();
		const prHistory = new Map();
		for (const [registrationId, raw] of historyRows) {
			const history = { ...raw };
			prHistory.set(registrationId, history);
			const stopped = stops.get(registrationId);
			const record = stopped ? stopped.valid : validRecord(history.raw);
			if (record?.key === history.key && (!record.state ||
				record.state.ownerIssue === history.ownerIssue && record.recoveredFrom === history.recoveredFrom)) history.record = record;
			history.obligation = obligation(history.key, history.ownerIssue);
			if (history.control !== undefined && history.obligation !== undefined &&
				(controls.get(history.obligation)?.control ?? 0) < history.control) {
				controls.set(history.obligation, history);
			}
		}
		for (const history of prHistory.values()) {
			const fence = controls.get(history.obligation);
			history.controlled = fence !== undefined && fence !== history && fence.control >= history.started;
			if (history.record?.state && history.recoveredFrom && !recoveryParent(history, prHistory)) history.record = undefined;
		}
		const records = new Map();
		const suspended = new Map();
		for (const [key, raw] of latest) {
			try {
				const stopped = stops.get(raw.registrationId)?.raw;
				const record = validateRecord(stopped ?? raw);
				if (record.key !== key) throw new Error("Watch registration key changed");
				const history = prHistory.get(raw.registrationId);
				if (history && (!history.record || record.state &&
					(record.state.ownerIssue !== history.ownerIssue || record.recoveredFrom !== history.recoveredFrom))) {
					throw new Error("Damaged PR watch history");
				}
				records.set(key, record.lifecycle === "active" && history?.controlled
					? { ...record, lifecycle: "stopped", pending: false, stopCause: CONTROL_STOP }
					: record);
			} catch (error) {
				const registrationId = typeof raw.registrationId === "string" && REGISTRATION_ID.test(raw.registrationId) ? raw.registrationId : undefined;
				suspended.set(key, { key, registrationId, sessionId: id, diagnostic: error.message });
				const diagnostic = `${id}:${key}:${raw.revision}:${error.message}`;
				if (!diagnostics.has(diagnostic)) { diagnostics.add(diagnostic); report(ctx, `Suspended ${key}: ${error.message}`); }
			}
		}
		// Only a recovery incarnation follows its exact predecessor through
		// rewind. Other off-branch registrations remain off-branch.
		const activePrs = new Set();
		for (const record of records.values()) {
			if (record.lifecycle === "active" && prIdentity(record.key)) activePrs.add(prIdentity(record.key));
		}
		for (const history of prHistory.values()) {
			const record = history.record;
			if (!record?.recoveredFrom || history.controlled || records.has(record.key) || suspended.has(record.key)) continue;
			const parent = recoveryParent(history, prHistory);
			if (!parent || parent.record?.stopCause !== INTERNAL_RETIREMENT ||
				records.get(parent.key)?.registrationId !== record.recoveredFrom) continue;
			const identity = prIdentity(record.key);
			if (record.lifecycle === "active") {
				if (activePrs.has(identity)) continue;
				activePrs.add(identity);
			}
			records.set(record.key, record);
		}
		const active = [];
		for (const record of records.values()) {
			if (record.lifecycle === "active") active.push(record);
		}
		return { id, records, suspended, revisions, prHistory, active };
	}

	function recoveryParent(history, prHistory) {
		const parent = prHistory.get(history.recoveredFrom);
		if (parent?.retiredAt < history.started && parent.obligation === history.obligation) return parent;
	}

	function advanceJournal(ctx, index, count, leaf) {
		const previous = index.cursor;
		const { entries } = previous;
		if (previous.count && entries[previous.count - 1] !== previous.tail) return false;

		// Prove that the new leaf extends the old branch using only appended
		// rows. Rows on other branches still contribute global stop evidence.
		let parent = leaf;
		let watches;
		for (let i = count - 1; i >= previous.count; i--) {
			const entry = entries[i];
			if (typeof entry?.id !== "string" || entry.type === "compaction" || entry.type === "reset_boundary") return false;
			const onBranch = entry.id === parent;
			if (onBranch) parent = entry.parentId;
			const record = watchRow(entry);
			if (record) (watches ??= []).push({ entry, record, position: i + 1, onBranch });
		}
		if (parent !== previous.leaf) return false;
		if (!watches) return true;

		for (let i = watches.length - 1; i >= 0; i--) {
			const { record, position } = watches[i];
			indexGlobal(index, record, position);
			// A new global identity can reclassify earlier damaged branch rows.
			if (index.unresolved.has(record.registrationId) && index.identities.has(record.registrationId)) return false;
		}
		for (let i = watches.length - 1; i >= 0; i--) {
			const { entry, record, onBranch } = watches[i];
			if (onBranch) indexBranch(ctx, index, entry, record);
		}
		index.facts = projectJournal(ctx, index);
		return true;
	}

	function journal(ctx) {
		const manager = ctx.sessionManager;
		const id = manager?.getSessionId?.();
		if (typeof id !== "string" || !id) throw new Error("Watch session identity is unavailable");
		const { bodyRevision, branchNavigationRevision } = manager;
		const entries = manager.getEntriesView?.();
		const leaf = manager.getLeafId?.();
		const count = entries?.length;
		const cacheable = Number.isSafeInteger(bodyRevision) && Number.isSafeInteger(branchNavigationRevision) &&
			Array.isArray(entries) && (leaf === null || typeof leaf === "string");
		const previous = journalCache?.cursor;
		if (cacheable && previous && journalCache.id === id && manager === previous.manager &&
			entries === previous.entries && bodyRevision === previous.bodyRevision &&
			branchNavigationRevision === previous.branchNavigationRevision) {
			if (count === previous.count && leaf === previous.leaf) return journalCache.facts;
			if (count > previous.count && advanceJournal(ctx, journalCache, count, leaf)) {
				previous.count = count;
				previous.leaf = leaf;
				previous.tail = entries[count - 1];
				return journalCache.facts;
			}
		}

		// Older or uncertain hosts use authoritative full replay. Never infer
		// freshness from an array length or a session ID alone.
		journalCache = undefined;
		const index = {
			id, latest: new Map(), unresolved: new Set(), stops: new Map(),
			revisions: new Map(), identities: new Map(), historyRows: new Map(),
		};
		let position = 0;
		for (const entry of cacheable ? entries : manager.getEntries()) indexGlobal(index, watchRow(entry), ++position);
		for (const entry of manager.getBranch()) indexBranch(ctx, index, entry, watchRow(entry));
		index.facts = projectJournal(ctx, index);
		if (cacheable) {
			index.cursor = { manager, entries, bodyRevision, branchNavigationRevision, count, leaf, tail: entries[count - 1] };
			journalCache = index;
		}
		return index.facts;
	}

	let journalTimer;
	let owner;
	let rmbDeadline = Infinity;
	const intonation = installIntonation(pi, ctx => obligee(pi, ctx, false), report);
	const nativeJobs = new Map();
	let firstContext = false;
	let userTurn = false;
	let gap;

	function disconnect() {
		intonation.disconnect();
		nativeJobs.clear();
		firstContext = userTurn = false;
		owner?.controller.abort();
		owner = undefined;
		rmbDeadline = Infinity;
		gap = undefined;
	}

	function unavailable(ctx, message) {
		rmbDeadline = Infinity;
		if (gap !== message) report(ctx, message);
		gap = message;
	}

	async function connect(ctx, agent) {
		if (owner?.agent === agent) return owner.ready;
		disconnect();
		const id = ctx.sessionManager.getSessionId();
		const controller = new AbortController();
		const live = () => !controller.signal.aborted && !shutdown && ctx.sessionManager.getSessionId() === id;
		const binding = { agent, controller, live, refresh: () => refresh(ctx, binding) };
		owner = binding;
		binding.ready = loadRmb().then(({ remembrancer }) => {
			if (!live()) throw new Error("Inactive obligation owner");
			binding.rmb = remembrancer({ agent, ctx, now, root: obligationRoot, begin: beginConsiderance,
				intone: (record, message) => intonation.queue(binding, ctx, record, message),
				report: message => report(ctx, message), live, signal: controller.signal });
			return binding;
		}).catch(error => {
			if (live()) {
				owner = undefined;
				unavailable(ctx, "Remembrancer unavailable");
			}
			throw error;
		});
		return binding.ready;
	}

	function refresh(ctx, binding) {
		if (!binding.live() || binding.running) return;
		try {
			rmbDeadline = binding.rmb.deadline();
			if (gap === "Remembrancer storage unavailable") gap = undefined;
		} catch { unavailable(ctx, "Remembrancer storage unavailable"); }
		scheduleTimer(ctx);
	}

	async function consider(ctx, binding) {
		if (!binding.live() || binding.running) return;
		binding.running = true;
		rmbDeadline = Infinity;
		scheduleTimer(ctx);
		try {
			await binding.rmb.consider();
			binding.running = false;
			refresh(ctx, binding);
		} catch {
			binding.running = false;
			if (binding.live()) unavailable(ctx, "Remembrancer unavailable");
		}
	}

	function clearTimer() {
		timerGeneration++;
		journalTimer = undefined;
		if (timer !== undefined) timerContext.clearTimer(timer);
		timer = undefined;
		timerContext = undefined;
	}

	// Multiplex the legacy journal and the independent obligation deadline.
	// Rearming one does not invalidate an in-flight observation of the other.
	function scheduleTimer(ctx) {
		if (timer !== undefined) timerContext.clearTimer(timer);
		timer = undefined;
		const due = Math.min(journalTimer?.due ?? Infinity, rmbDeadline);
		if (shutdown || due === Infinity) return;
		timerContext = ctx;
		const handle = ctx.setTimeout(async () => {
			if (timer !== handle || shutdown || ctx.sessionManager.getSessionId() !== sessionId) return;
			timer = undefined;
			if (rmbDeadline <= now()) return consider(ctx, owner);
			if (!journalTimer || journalTimer.due > now()) return scheduleTimer(ctx);
			const { run } = journalTimer;
			journalTimer = undefined;
			scheduleTimer(ctx);
			await run();
		}, Math.min(2_147_483_647, Math.max(0, due - now())));
		timer = handle;
	}

	function bind(ctx) {
		const id = ctx.sessionManager?.getSessionId?.();
		if (shutdown || id !== sessionId) {
			disconnect();
			journalCache = undefined;
			clearTimer();
			epoch++;
			admission = undefined;
			wakeRegistrations = undefined;
			turnWatches.clear();
			reconciliation.clear();
			retryAfter.clear();
			receipts.clear();
			deliveredStalls.clear();
		}
		current = ctx;
		sessionId = id;
	}

	function persist(ctx, record, facts) {
		if (facts.id !== sessionId || ctx.sessionManager.getSessionId() !== facts.id || shutdown) throw new Error("Watch session changed before persistence");
		const next = { ...record, revision: (facts.revisions.get(record.registrationId) ?? record.revision ?? 0) + 1 };
		pi.appendEntry(ENTRY, structuredClone(next));
		// Preserve revision ordering for multiple writes in one batch. Reads
		// and timer rearming still use the authoritative appended rows.
		facts.revisions.set(next.registrationId, next.revision);
		return next;
	}

	function watchTurn(record) {
		turnWatches.set(record.registrationId, record.key);
	}

	function nextDeadline(record, time, cadence) {
		let deadline = time + cadence * 1000;
		if (Array.isArray(record.disposition?.items)) {
			for (const item of record.disposition.items) {
				if (Number.isSafeInteger(item?.deadline) && item.deadline > time) deadline = Math.min(deadline, item.deadline);
			}
		}
		return deadline;
	}

	function arm(ctx, facts = journal(ctx), defer) {
		clearTimer();
		if (shutdown || facts.id !== sessionId) return;
		const records = facts.active;
		if (!records.length) return scheduleTimer(ctx);
		const time = now();
		const next = Math.min(...records.map(record => Math.max(
			reconciliation.has(record.registrationId) ? time : record.deadline, retryAfter.get(record.registrationId) ?? 0)));
		const expectedEpoch = epoch;
		const expectedId = sessionId;
		const expectedTimer = timerGeneration;
		const expected = records.map(record => metadata(record));
		const run = async () => {
			if (expectedTimer !== timerGeneration || shutdown || expectedEpoch !== epoch || expectedId !== sessionId || ctx.sessionManager.getSessionId() !== expectedId) return;
			try {
				const fresh = journal(ctx);
				// Journal reads validate ancestry, revisions, identities and global stop tombstones.
				if (expected.some(item => {
					const record = fresh.records.get(item.key);
					return !record || record.lifecycle !== "active" || record.registrationId !== item.registrationId || record.revision !== item.revision;
				})) { arm(ctx, fresh); return; }
				await pump(ctx, fresh);
			} catch (error) { report(ctx, error.message); }
		};
		journalTimer = { run, due: defer === undefined ? next : time + defer };
		scheduleTimer(ctx);
	}

	function deferBusy(ctx, records, facts) {
		for (const record of records) {
			if (record.deadline <= now() && !record.pending) {
				try { persist(ctx, { ...record, pending: true }, facts); }
				catch (error) { retryAfter.set(record.registrationId, now() + record.delaySeconds * 1000); report(ctx, error.message); }
			}
		}
		arm(ctx, journal(ctx), 1000);
	}

	async function pump(ctx, facts) {
		const time = now();
		const candidates = facts.active.filter(record => (record.deadline <= time || reconciliation.has(record.registrationId)) &&
			(retryAfter.get(record.registrationId) ?? 0) <= time);
		if (!candidates.length) { arm(ctx, facts); return; }
		if (admission || !ctx.isIdle() || ctx.hasPendingMessages()) {
			deferBusy(ctx, candidates, facts);
			return;
		}
		if (observing) { arm(ctx, facts, 1000); return; }
		const capturedEpoch = epoch, capturedSession = sessionId, capturedTimer = timerGeneration;
		const currentCallback = () => !shutdown && capturedEpoch === epoch && capturedSession === sessionId &&
			capturedTimer === timerGeneration && ctx.sessionManager.getSessionId() === capturedSession;
		const results = new Map();
		const ownership = async record => {
			try { return await supervisor(record, ctx); }
			catch { return "unavailable"; }
		};
		observing = true;
		try {
			for (const record of candidates) {
				const before = await ownership(record);
				if (!currentCallback()) return;
				if (before !== "legacy") { results.set(record.key, { ownership: before }); continue; }
				if (!record.quietBaseline && !record.disposition && !reconciliation.has(record.registrationId)) continue;
				let result;
				try { result = { observation: await observe(record, ctx) }; }
				catch (error) { result = { error }; }
				if (!currentCallback()) return;
				const after = await ownership(record);
				if (!currentCallback()) return;
				results.set(record.key, after === "legacy" ? result : { ownership: after });
			}
		} finally { observing = false; }
		if (!currentCallback()) return;
		facts = journal(ctx);
		const valid = candidates.flatMap(original => {
			const record = facts.records.get(original.key);
			return record?.lifecycle === "active" && record.registrationId === original.registrationId &&
				record.revision === original.revision && record.deadline === original.deadline ? [record] : [];
		});
		if (admission || !ctx.isIdle() || ctx.hasPendingMessages()) {
			deferBusy(ctx, valid, facts);
			return;
		}
		const included = [];
		for (const record of valid) {
			const id = record.registrationId;
			const at = now();
			const regular = record.deadline <= at;
			const targeted = reconciliation.has(id);
			const result = results.get(record.key);
			if (result?.ownership === "managed") {
				reconciliation.delete(id);
				retryAfter.set(id, at + record.delaySeconds * 1000);
				continue;
			}
			let decision, gaps, diagnostic;
			if (result?.ownership) {
				diagnostic = "PR supervision ownership is unavailable; reconcile the existing watch without starting another owner";
				gaps = [{ item: "ownership", kind: "unknown" }];
			} else if (result?.error) {
				diagnostic = `Observation unavailable: ${result.error.message}`;
				gaps = [{ item: "observation", kind: "unknown" }];
			} else if (result?.observation) {
				try {
					decision = quiet(record, result.observation, at, !regular);
					gaps = decision ? [] : dispositionGaps(record, result.observation, at);
				} catch (error) {
					diagnostic = `Observation unavailable: ${error.message}`;
					gaps = [{ item: "observation", kind: "unknown" }];
				}
			}
			const fingerprint = gaps?.length ? watchDigest([watchInputs(record.state), gaps]) : undefined;
			const promptGap = targeted && fingerprint && fingerprint !== record.reconciliationDigest;
			if (diagnostic && (regular || promptGap)) report(ctx, diagnostic);
			const next = decision?.baseline;
			const covered = next || gaps?.length === 0 && record.disposition && !record.quietBaseline;
			if (covered || !regular && !promptGap) {
				try {
					if (regular || covered && record.reconciliationDigest) {
						const nextDelay = regular && next ? record.state.workflow === "embark" ? 600 :
							next.wait.kind === "ci" ? 120 : Math.min(record.delaySeconds * 2, 1800) : record.delaySeconds;
						persist(ctx, { ...record, quietBaseline: regular ? next : record.quietBaseline,
							reconciliationDigest: undefined, pending: regular ? false : record.pending,
							delaySeconds: nextDelay, deadline: regular ? nextDeadline(record, at, nextDelay) : record.deadline }, facts);
					}
					reconciliation.delete(id);
					retryAfter.delete(id);
				} catch (error) {
					retryAfter.set(id, at + record.delaySeconds * 1000);
					report(ctx, error.message);
				}
				continue;
			}
			try {
				const stallDelivery = decision?.stalls ? { inputs: decision.inputs, digest: decision.digest, children: decision.stalls } :
					record.pending ? record.stallDelivery : undefined;
				const saved = persist(ctx, {
					...record, pending: regular || record.pending, lastDeliveryTime: at, lastDeliveryError: null,
					stallDelivery, reconciliationDigest: promptGap ? fingerprint : record.reconciliationDigest,
					deadline: regular ? nextDeadline(record, at, record.delaySeconds) : record.deadline,
				}, facts);
				const identifiedGaps = (promptGap || record.disposition || result?.ownership) && gaps?.length;
				included.push({ record: saved, previousDigest: record.reconciliationDigest, promptGap,
					gaps: identifiedGaps ? gaps.map(({ item, kind }) => ({ item, kind })) : undefined });
				reconciliation.delete(id);
				retryAfter.delete(id);
			} catch (error) {
				retryAfter.set(id, at + record.delaySeconds * 1000);
				report(ctx, error.message);
			}
		}
		if (!included.length) { arm(ctx); return; }
		const registrations = included.map(({ record, gaps }) => ({ registrationId: record.registrationId, revision: record.revision,
			key: record.key, ...(gaps ? { gaps } : {}) }));
		const admitted = { epoch, sessionId, registrations };
		admission = admitted;
		try {
			await sendWatchWake(pi, { registrations });
			for (const { record } of included) {
				if (record.stallDelivery) deliveredStalls.set(record.registrationId, watchDigest(record.stallDelivery));
				else deliveredStalls.delete(record.registrationId);
			}
		} catch (error) {
			if (admission === admitted) admission = undefined;
			if (epoch === admitted.epoch && sessionId === admitted.sessionId && !shutdown) {
				const fresh = journal(ctx);
				for (const { record: delivered, previousDigest, promptGap } of included) {
					const record = fresh.records.get(delivered.key);
					if (record?.lifecycle !== "active" || record.registrationId !== delivered.registrationId || record.revision !== delivered.revision) continue;
					try {
						persist(ctx, { ...record, reconciliationDigest: previousDigest, lastDeliveryError: String(error.message ?? error) }, fresh);
						if (promptGap) reconciliation.add(record.registrationId);
						retryAfter.set(record.registrationId, now() + record.delaySeconds * 1000);
					} catch (saveError) { report(ctx, saveError.message); }
				}
				report(ctx, `Wake was not delivered: ${error.message ?? error}`);
			}
		}
		if (epoch === admitted.epoch && sessionId === admitted.sessionId && !shutdown) arm(current);
	}

	function stopRecords(ctx, records, facts, stopCause) {
		// Invalidate callbacks before writing stops, including a callback already captured by the host.
		epoch++;
		clearTimer();
		let stopped = 0;
		const failures = [];
		for (const record of records) {
			try {
				persist(ctx, { ...record, lifecycle: "stopped", pending: false, stopCause }, facts);
				stopped++;
			} catch (error) { failures.push(`${record.key}: ${error.message}`); }
		}
		arm(ctx);
		if (failures.length) {
			const message = `Could not stop all watch continuations: ${failures.join("; ")}`;
			report(ctx, message);
			throw new Error(message);
		}
		return { stopped };
	}

	function retired(record) {
		return record?.stopCause === INTERNAL_RETIREMENT;
	}

	function continues({ record, controlled }) {
		return !controlled && record?.state && (record.lifecycle === "active" || retired(record));
	}

	function stopMatching(ctx, predicate, includePrHistory = false) {
		bind(ctx);
		const facts = journal(ctx);
		const records = facts.active.filter(predicate);
		if (includePrHistory) {
			const ids = new Set(records.map(record => record.registrationId));
			for (const history of facts.prHistory.values()) {
				const record = history.record;
				if (continues(history) && !ids.has(record.registrationId) && predicate(record)) records.push(record);
			}
		}
		return stopRecords(ctx, records, facts, CONTROL_STOP);
	}

	function activeObligations(ctx) {
		return owner?.rmb && owner.live() && ctx.sessionManager.getSessionId() === sessionId ? owner.rmb.store.active() : [];
	}

	function hasObligation(ctx, identity) {
		return activeObligations(ctx).some(record => matchesPr(record, identity));
	}

	function stopObligations(ctx, matches) {
		const stopped = new Set();
		for (const record of activeObligations(ctx)) {
			if (stopped.has(record.key) || !matches(record)) continue;
			owner.rmb.store(record.key, "stop", record);
			stopped.add(record.key);
		}
		if (stopped.size) {
			intonation.cancel(ctx);
			refresh(ctx, owner);
		}
	}

	/** Report an active PR or one with independently recorded retirement evidence. */
	function hasOwnerPr(ctx, ownerIssue) {
		positive(ownerIssue, "ownerIssue");
		if (activeObligations(ctx).some(record => record.key.startsWith("pr:") && record.ownerIssue === ownerIssue)) return true;
		for (const history of journal(ctx).prHistory.values()) {
			if (continues(history) && history.record.key.startsWith("pr:") && history.ownerIssue === ownerIssue) return true;
		}
		return false;
	}

	/** Fence all matching watches, including recoverable PRs, before owner drain. */
	function stopOwner(ctx, ownerIssue) {
		positive(ownerIssue, "ownerIssue");
		stopObligations(ctx, record => record.ownerIssue === ownerIssue);
		return stopMatching(ctx, record => record.state.ownerIssue === ownerIssue, true);
	}

	/** Refuse ordinary undertaking completion while an owned non-PR watch still needs disposition. */
	function stopOwnerNonPr(ctx, ownerIssue) {
		positive(ownerIssue, "ownerIssue");
		bind(ctx);
		const records = journal(ctx).active.filter(record => record.state.ownerIssue === ownerIssue && record.state.workflow !== "pr");
		if (!records.length) return { stopped: 0 };
		for (const record of records) watchTurn(record);
		throw new Error(`Reconcile active non-PR watches before completion: ${records.map(record => record.key).join(", ")}`);
	}

	/** Record exact internal retirement from trusted runtime code, never agent state. */
	function retirePr(ctx, priorKey) {
		const key = canonicalKey(priorKey);
		bind(ctx);
		const facts = journal(ctx);
		const record = facts.records.get(key);
		if (record?.lifecycle !== "active" || record.state.workflow !== "pr" || record.state.ownerIssue === undefined) {
			throw new Error("Internal retirement requires an active owned PR watch");
		}
		return stopRecords(ctx, [record], facts, INTERNAL_RETIREMENT);
	}

	function recover(ctx, facts, key, existing) {
		if (!key.startsWith("pr:")) throw new Error("recover requires a prior PR watch key");
		if (!existing || existing.lifecycle !== "stopped") throw new Error("recover requires an exact stopped PR watch in this session");
		const identity = prIdentity(key);
		if (wakeRegistrations?.length && (wakeRegistrations.every(item => !activeWake(item, facts)) ||
			wakeRegistrations.some(item => typeof item?.key === "string" && prIdentity(item.key) === identity && !activeWake(item, facts)))) {
			throw new Error("A stale watch delivery cannot recover its predecessor");
		}
		const history = facts.prHistory.get(existing.registrationId);
		if ([CONTROL_STOP, ORDINARY_STOP].includes(existing.stopCause) || history?.controlled) {
			throw new Error("PR watch recovery is fenced by a controlling stop");
		}
		if (!existing.state?.ownerIssue || !history) throw new Error("No proven internal retirement for this PR watch");
		for (const [damagedKey] of facts.suspended) {
			if (prIdentity(damagedKey) === identity) throw new Error(`Damaged PR watch evidence at ${damagedKey}`);
		}
		let current;
		let newerRetired;
		for (const candidate of facts.prHistory.values()) {
			if (prIdentity(candidate.key) !== identity) continue;
			const record = candidate.record;
			if (!record) throw new Error(`Damaged PR watch evidence at ${candidate.key}`);
			if (candidate.controlled) continue;
			if (retired(record) && candidate.obligation === history.obligation &&
				candidate.started > (newerRetired?.started ?? history.started)) newerRetired = candidate;
			if (record.lifecycle !== "active") continue;
			if (candidate.obligation !== history.obligation ||
				record.state.branch !== existing.state.branch || record.state.worktree !== existing.state.worktree || current) {
				throw new Error("Conflicting PR watch owner or route");
			}
			current = record;
		}
		if (current) {
			const visible = facts.records.get(current.key);
			if (visible?.lifecycle !== "active" || visible.registrationId !== current.registrationId) {
				throw new Error("Existing PR incarnation is outside the current journal ancestry");
			}
			return response(`PR watch ${current.key} is already active.`, { recovered: false, existing: true, ...metadata(visible) });
		}
		if (!retired(existing)) throw new Error("No proven internal retirement for this PR watch");
		if (newerRetired) throw new Error(`A newer retired PR incarnation exists: recover ${newerRetired.key} instead`);
		// The journal read, fence checks and append have no asynchronous boundary.
		// Keep the original tombstone as evidence.
		const record = persist(ctx, {
			schema: 1, sessionId: facts.id, registrationId: randomUUID(), revision: 0,
			key: `${identity}:run:${randomUUID()}`, recoveredFrom: existing.registrationId,
			lifecycle: "active", state: existing.state, delaySeconds: existing.delaySeconds,
			deadline: now() + existing.delaySeconds * 1000, pending: false,
			lastDeliveryTime: null, lastDeliveryError: null,
		}, facts);
		arm(ctx);
		return response(`Recovered PR watch ${record.key}.`, { recovered: true, ...metadata(record) });
	}

	function stopWorkflow(ctx, workflow) {
		if (!WORKFLOWS.has(workflow)) throw new Error("Unknown watch workflow");
		return stopMatching(ctx, record => record.state.workflow === workflow);
	}

	const item = z.object({
		item: z.string(), kind: z.string(), jobId: z.string().optional(), event: z.string().optional(),
		deadline: z.number().int().optional(), evidence: z.string().optional(), resume: z.string().optional(),
	});

	const worker = z.object({ issue: z.number().int().min(1), jobId: z.string(), branch: z.string().optional(), pullRequest: z.number().int().min(1).optional() });
	const state = z.object({
		workflow: z.string().describe("embark, pr, or review-cycle; an existing PR owner keeps its pr workflow"),
		host: z.string(), repository: z.string().describe("owner/repository"), number: z.number().int().min(1),
		ownerIssue: z.number().int().min(1).optional(), branch: z.string().optional(), worktree: z.string().optional(),
		nextAction: z.string(), authorityRefs: z.array(z.string()), holds: z.array(z.string()).optional(), workers: z.array(worker).optional(),
		services: z.array(z.string()).optional(), observations: z.array(z.object({ name: z.string(), value: z.string() })).optional(), lastReported: z.string().optional(),
	});
	pi.registerTool({
		name: "daily_driver_watch",
		label: "Maintain watch continuation",
		description: "Maintain watches without granting authority. Observe returns exact item IDs, snapshot and one-use receipt; disposition requires the receipt and every item before ordinary pause or finish. Reconcile unknown ownership; do not start a second writer. Checkpoint only updates state. Stop is immediate for explicit stop, cancellation, stand-down or safety. See `pr`, `embark` or `review-cycle` Omp routes for item and quiet-wait contracts.",
		parameters: z.object({
			action: z.string().describe("register | observe | disposition | checkpoint | get | stop | recover; with obligation: register | inspect | bind | checkpoint | hold | release | stop | terminate"),
			obligation: z.object({
				responsibility: z.string().describe("currency | review | landing | ci | epic | child"),
				jobId: z.string().optional(),
				revision: z.number().int().optional(), runRevision: z.number().int().optional(), scope: z.string().optional(),
				authority: z.array(z.string()).optional(), limits: z.array(z.string()).optional(),
				kind: z.string().optional(), condition: z.string().optional(), due: z.number().int().optional(),
			}).optional(),
			key: z.string().describe("<workflow>:<host>/<owner>/<repository>#<number>, optionally :run:<uuid>"),
			delaySeconds: z.number().int().min(1).max(86400).optional(), state: state.optional(),
			receipt: z.string().optional(), wait: z.object({ kind: z.string(), deadlines: z.array(z.number().int()) }).optional(),
			items: z.array(item).optional(), finish: z.string().optional(),
		}),
		execute: async (_id, params, signal, _onUpdate, ctx) => {
			try {
				if (params.obligation !== undefined) {
					object(params, "obligation operation", new Set(["action", "key", "obligation"]));
					object(params.obligation, "obligation", new Set(params.action === "bind" ?
						["responsibility", "revision", "jobId"] : ["responsibility", "revision", "runRevision", "scope", "authority", "limits", "kind", "condition", "due"]));
					const key = canonicalKey(params.key, "key", true);
					if (!["register", "inspect", "bind", "checkpoint", "hold", "release", "stop", "terminate"].includes(params.action)) {
						throw new Error("Unsupported obligation operation");
					}
					if (shutdown || signal?.aborted) throw new Error("Inactive obligation owner");
					const agent = obligee(pi, ctx, params.action === "register");
					if (!agent && params.action !== "inspect") throw new Error("No obligation binding");
					if (agent) bind(ctx);
					const binding = agent && await connect(ctx, agent);
					if (binding && (!binding.live() || signal?.aborted)) throw new Error("Inactive obligation owner");
					let input = params.obligation;
					const identity = prIdentity(key);
					if (params.action === "register" && identity) {
						const [host, ownerName, repo, number] = identity.slice(3).replace("#", "/").split("/");
						const state = { workflow: key.split(":")[0], host, repository: `${ownerName}/${repo}`, number: Number(number) };
						if (await supervisor({ key, state }, ctx) !== "legacy") throw new Error("PR supervision ownership is unavailable or managed elsewhere");
						if (!binding.live() || signal?.aborted) throw new Error("Inactive obligation owner");
						if (journal(ctx).active.some(item => prIdentity(item.key) === identity) || hasReminder?.(identity.slice(3).replace("#", "/"))) {
							throw new Error("A journal watch or reminder already covers this PR");
						}
						const other = activeObligations(ctx).find(item => prIdentity(item.key) === identity && item.key !== key);
						if (other) throw new Error(`Use the existing PR responsibility on ${other.key}`);
						input = { ...input, ownerIssue: currentIssue?.(ctx) };
					}
					if (params.action === "bind") {
						const { jobId, responsibility, revision } = input;
						const record = binding.rmb.store(key, "inspect", input);
						const job = ctx.getAsyncJobSnapshot?.()?.running?.find(item => item.id === jobId);
						if (!identity || !["ci", "review"].includes(responsibility) || record?.lifecycle !== "active" ||
							record.revision !== revision || !job || job.ownerId !== ctx.agent.id ||
							!["bash", "extension"].includes(job.type) || nativeJobs.has(jobId)) {
							throw new Error("Expected an unbound live job and current PR responsibility");
						}
						nativeJobs.set(jobId, { key, responsibility, revision, type: job.type, start: job.startTime });
						return response(JSON.stringify({ jobId, revision }), { jobId, revision });
					}
					const record = binding ? binding.rmb.store(key, params.action, input) : null;
					if (binding && params.action !== "inspect") {
						intonation.cancel(ctx);
						refresh(ctx, binding);
					}
					if (record) {
						const { kind, id, parentId } = ctx.agent;
						record.obligee = { kind, id, parentId };
					}
					return response(JSON.stringify({ record }), { record });
				}
				object(params, "watch parameters", new Set(["action", "key", "delaySeconds", "state", "receipt", "wait", "items", "finish"]));
				if (!["register", "observe", "disposition", "checkpoint", "get", "stop", "recover"].includes(params.action)) throw new Error("Unknown watch action");
				if (!["checkpoint", "disposition"].includes(params.action) && (params.receipt !== undefined || params.wait !== undefined)) {
					throw new Error("Receipt and wait apply only to checkpoint or disposition");
				}
				if (params.action === "disposition") {
					if (typeof params.receipt !== "string" || !Array.isArray(params.items)) throw new Error("Disposition requires a receipt and exact watch items");
					if (params.finish !== undefined && (!TERMINAL_ITEMS.has(params.finish) || params.wait !== undefined || params.delaySeconds !== undefined)) {
						throw new Error("Terminal disposition requires complete, handoff or transfer without a wait or delay");
					}
				} else {
					if (params.items !== undefined || params.finish !== undefined) throw new Error("Items and finish apply only to disposition");
					if ((params.receipt === undefined) !== (params.wait === undefined)) throw new Error("Receipt and wait must be supplied together");
				}
				const key = canonicalKey(params.key);
				if (params.action === "register" && prIdentity(key) && hasObligation(ctx, prIdentity(key).slice(3).replace("#", "/"))) {
					throw new Error("Remembrancer already covers this PR");
				}
				if (params.action === "recover" && (params.state !== undefined || params.delaySeconds !== undefined)) {
					throw new Error("recover takes only the prior PR watch key");
				}
				if (params.delaySeconds !== undefined) delay(params.delaySeconds);
				const registrationState = params.action === "register" && params.state !== null &&
					typeof params.state === "object" && !Array.isArray(params.state)
					? {
						...params.state,
						holds: params.state.holds === undefined ? [] : params.state.holds,
						workers: params.state.workers === undefined ? [] : params.state.workers,
						services: params.state.services === undefined ? [] : params.state.services,
						observations: params.state.observations === undefined ? [] : params.state.observations,
					}
					: params.state;
				const replacement = registrationState === undefined ? undefined : snapshot(registrationState, key);
				if (params.action === "register" && (!replacement || params.delaySeconds === undefined)) throw new Error("register requires state and delaySeconds");
				bind(ctx);
				let facts = journal(ctx);
				const suspension = facts.suspended.get(key);
				if (suspension) {
					if (params.action === "get") return response(`Watch ${key} is suspended: ${suspension.diagnostic}`,
						{ found: true, suspended: true, ...suspension });
					if (params.action !== "stop") throw new Error(`Watch ${key} is suspended: ${suspension.diagnostic}`);
					if (!suspension.registrationId) throw new Error("Cannot stop a damaged watch without a known registration identity");
					epoch++;
					clearTimer();
					let stopped;
					try {
						stopped = persist(ctx, { schema: 1, key, sessionId: facts.id,
							registrationId: suspension.registrationId, lifecycle: "stopped", tombstone: true, stopCause: CONTROL_STOP }, facts);
					} finally { arm(ctx); }
					if (prIdentity(key)) await drainPr(prIdentity(key).slice(3).replace("#", "/"));
					return response(`Stopped suspended watch ${key}.`, { stopped: true, ...metadata(stopped) });
				}
				const existing = facts.records.get(key);
				if (params.action === "get") return response(existing ? `Watch ${key}: ${existing.lifecycle}.` : `Watch ${key} not found.`,
					existing ? { found: true, record: structuredClone(existing) } : { found: false });
				if (["register", "checkpoint", "observe", "disposition"].includes(params.action) && wakeRegistrations?.length &&
					(wakeRegistrations.every(item => !activeWake(item, facts)) ||
						wakeRegistrations.some(item => item?.key === key && !activeWake(item, facts)))) {
					// A current wake's own checkpoint advances the revision; keep
					// the normal owner turn valid but not an initially stale wake.
					if (existing?.lifecycle !== "active" || !turnWatches.has(existing.registrationId)) throw new Error("A stale watch delivery cannot act on this registration");
				}
				if (existing?.lifecycle === "active" && ["register", "checkpoint", "observe", "disposition"].includes(params.action)) watchTurn(existing);
				if (params.action === "observe") {
					if (existing?.lifecycle !== "active" || params.state !== undefined || params.delaySeconds !== undefined) throw new Error("observe requires only an active watch key");
					const observedEpoch = epoch, observedSession = sessionId;
					receipts.delete(existing.registrationId);
					if (observing) throw new Error("A watch observation is already in progress");
					let observed;
					observing = true;
					try {
						if (await supervisor(existing, ctx) !== "legacy") throw new Error("PR supervision ownership is unavailable or managed elsewhere");
						observed = await observe(existing, ctx);
						if (await supervisor(existing, ctx) !== "legacy") throw new Error("PR supervision ownership changed");
					} finally { observing = false; }
					const fresh = journal(ctx).records.get(key);
					if (signal?.aborted || shutdown || observedEpoch !== epoch || observedSession !== sessionId || ctx.sessionManager.getSessionId() !== observedSession ||
						fresh?.lifecycle !== "active" || fresh.registrationId !== existing.registrationId || fresh.revision !== existing.revision) {
						throw new Error("Watch changed during observation");
					}
					const receipt = randomUUID();
					const items = watchItems(existing.state, observed);
					receipts.set(existing.registrationId, { receipt, epoch, sessionId, revision: existing.revision,
						inputs: watchInputs(existing.state), observation: structuredClone(observed) });
					const details = { receipt, snapshot: observed, items };
					return response(JSON.stringify(details), details);
				}
				if (params.action === "recover") return recover(ctx, facts, key, existing);
				if (replacement && existing?.state && replacement.ownerIssue !== existing.state.ownerIssue) throw new Error("Watch owner identity cannot change");
				if (params.action === "stop") {
					if (!existing || existing.lifecycle === "stopped" && (!retired(existing) || facts.prHistory.get(existing.registrationId)?.controlled)) {
						return response("No active watch to stop.", { stopped: false, found: !!existing });
					}
					epoch++;
					clearTimer();
					let stopped;
					try { stopped = persist(ctx, { ...existing, lifecycle: "stopped", pending: false, stopCause: CONTROL_STOP }, facts); }
					finally { arm(ctx); }
					if (prIdentity(key)) await drainPr(prIdentity(key).slice(3).replace("#", "/"));
					return response(`Stopped watch ${key}.`, { stopped: true, ...metadata(stopped) });
				}
				if (params.action === "register" && existing) return response(`Watch ${key} is already ${existing.lifecycle}.`, { registered: false, existing: true, ...metadata(existing) });
				if (params.action !== "register" && existing?.lifecycle !== "active") throw new Error(`${params.action} requires an active watch`);
				const effectiveDelay = params.delaySeconds ?? existing.delaySeconds;
				const currentState = replacement ?? existing.state;
				let quietBaseline, disposition, gaps = [];
				const saved = params.receipt === undefined ? undefined : receipts.get(existing.registrationId);
				if (params.receipt !== undefined && (!saved || saved.receipt !== params.receipt || saved.epoch !== epoch || saved.sessionId !== sessionId ||
					saved.revision !== existing.revision || saved.inputs !== watchInputs(currentState))) {
					throw new Error("Observation receipt is stale, mismatched, or ineligible");
				}
				if (params.action === "disposition") {
					const expected = new Set(watchItems(currentState, saved.observation));
					const items = params.items.map(parseItem);
					for (const item of items) {
						if (!expected.delete(item.item)) throw new Error(`Unexpected or duplicate disposition item: ${item.item}`);
						if (!currentItem(item.kind, item, saved.observation, currentState, now())) {
							throw new Error(`Disposition evidence is ineligible for ${item.item}`);
						}
						item.digest = watchDigest(itemEvidence(currentState, saved.observation, item.item));
					}
					if (expected.size) throw new Error(`Missing disposition items: ${[...expected].join(", ")}`);
					gaps = items.filter(item => ["uncovered", "unknown"].includes(item.kind)).map(({ item, kind }) => ({ item, kind }));
					disposition = { version: 1, inputs: saved.inputs, items };
					if (params.finish && (items.some(item => !TERMINAL_ITEMS.has(item.kind) || params.finish === "complete" && item.kind !== "complete") ||
						!items.some(item => item.kind === params.finish))) throw new Error("Ordinary finish requires terminal disposition for every item");
					if (await supervisor(existing, ctx) !== "legacy") throw new Error("PR supervision ownership is unavailable or managed elsewhere");
					if (params.finish) {
						if (observing) throw new Error("A watch observation is already in progress");
						let fresh;
						observing = true;
						try { fresh = await observe(existing, ctx); }
						finally { observing = false; }
						if (watchDigest(fresh) !== watchDigest(saved.observation) || await supervisor(existing, ctx) !== "legacy") {
							throw new Error("Watch evidence or ownership changed before ordinary finish");
						}
					}
					facts = journal(ctx);
					const fresh = facts.records.get(key);
					if (signal?.aborted || shutdown || saved.epoch !== epoch || saved.sessionId !== sessionId ||
						ctx.sessionManager.getSessionId() !== saved.sessionId || fresh?.lifecycle !== "active" ||
						fresh.registrationId !== existing.registrationId || fresh.revision !== existing.revision || receipts.get(existing.registrationId) !== saved) {
						throw new Error("Watch changed before disposition");
					}
					const running = runningJobs(ctx);
					if (items.some(item => item.deadline !== undefined && item.deadline <= now() ||
						running && item.jobId !== undefined && !running.has(item.jobId))) {
						throw new Error("A disposition deadline or native job changed before persistence");
					}
					if (params.finish) {
						epoch++;
						clearTimer();
						let stopped;
						try { stopped = persist(ctx, { ...existing, state: currentState, disposition, lifecycle: "stopped",
							pending: false, stopCause: ORDINARY_STOP, finish: params.finish }, facts); }
						finally { arm(ctx); }
						receipts.delete(existing.registrationId);
						if (prIdentity(key)) await drainPr(prIdentity(key).slice(3).replace("#", "/"));
						return response(`Finished watch ${key}.`, { stopped: true, finish: params.finish, ...metadata(stopped) });
					}
				}
				if (params.wait !== undefined) {
					const wait = condition(params.wait, existing.state.workflow);
					if (gaps.length || !eligible(saved.observation, wait, now(), currentState, !!disposition)) {
						throw new Error("Observation receipt is stale, mismatched, or ineligible");
					}
					quietBaseline = baseline(saved.observation, wait, currentState);
					const prior = existing.quietBaseline;
					const matching = prior?.version === 1 && prior.inputs === quietBaseline.inputs && prior.digest === quietBaseline.digest;
					const reconciled = matching && Array.isArray(prior.reconciled) &&
						prior.reconciled.every(key => typeof key === "string" && Object.hasOwn(quietBaseline.counters, key))
						? prior.reconciled : [];
					const delivered = existing.stallDelivery;
					const children = delivered && deliveredStalls.get(existing.registrationId) === watchDigest(delivered) &&
						matching && delivered.inputs === quietBaseline.inputs && delivered.digest === quietBaseline.digest &&
						Array.isArray(delivered.children) && delivered.children.every(key =>
							typeof key === "string" && Object.hasOwn(quietBaseline.counters, key)) ? delivered.children : [];
					const combined = [...new Set([...reconciled, ...children])];
					if (combined.length) quietBaseline.reconciled = combined;
				}
				const record = persist(ctx, {
					...(existing ?? { schema: 1, sessionId: facts.id, registrationId: randomUUID(), key, revision: 0, lifecycle: "active", lastDeliveryTime: null, lastDeliveryError: null }),
					quietBaseline, disposition, stallDelivery: undefined, state: currentState, delaySeconds: effectiveDelay,
					deadline: nextDeadline({ disposition }, now(), effectiveDelay), pending: false,
					reconciliationDigest: saved && !gaps.length ? undefined : existing?.reconciliationDigest,
				}, facts);
				watchTurn(record);
				receipts.delete(record.registrationId);
				deliveredStalls.delete(record.registrationId);
				retryAfter.delete(record.registrationId);
				arm(ctx);
				if (params.action === "disposition") return response(gaps.length ? "Reconcile the listed watch items before pausing." :
					`Recorded disposition for ${key}.`, { disposed: true, gaps, ...metadata(record) });
				return response(`${params.action === "register" ? "Registered" : "Checkpointed"} watch ${key}.`, { [params.action === "register" ? "registered" : "checkpointed"]: true, ...metadata(record) });
			} catch (error) {
				return response(`Watch operation failed: ${error.message}`, { error: error.message }, true);
			}
		},
	});

	for (const event of ["session_start", "session_switch", "session_branch", "session_tree"]) {
		pi.on(event, async (_event, ctx) => {
			disconnect();
			journalCache = undefined;
			clearTimer();
			epoch++;
			admission = undefined;
			wakeRegistrations = undefined;
			turnWatches.clear();
			reconciliation.clear();
			retryAfter.clear();
			receipts.clear();
			deliveredStalls.clear();
			shutdown = false;
			bind(ctx);
			arm(ctx);
			let agent;
			try { agent = obligee(pi, ctx, false); }
			catch { unavailable(ctx, "Remembrancer binding unavailable"); return; }
			if (agent) {
				const binding = await connect(ctx, agent).catch(() => undefined);
				if (binding) refresh(ctx, binding);
			}
		});
	}
	pi.on("session_shutdown", () => {
		shutdown = true;
		disconnect();
		journalCache = undefined;
		epoch++;
		clearTimer();
		admission = undefined;
		wakeRegistrations = undefined;
		turnWatches.clear();
		reconciliation.clear();
		receipts.clear();
		deliveredStalls.clear();
		current = undefined;
	});
	for (const event of ["session_compact", "session_clear"]) {
		pi.on(event, (_event, ctx) => {
			journalCache = undefined;
			bind(ctx);
			arm(ctx);
		});
	}
	pi.on("agent_end", (_event, ctx) => {
		if (shutdown || !ctx.sessionManager?.getSessionId || ctx.sessionManager.getSessionId() !== sessionId) return;
		bind(ctx);
		const facts = journal(ctx);
		for (const item of admission?.registrations ?? []) {
			if (activeWake(item, facts)) turnWatches.set(item.registrationId, item.key);
		}
		let running, checkedJobs = false;
		for (const record of facts.active) {
			const tracked = Array.isArray(record.disposition?.items) ? record.disposition.items
				: record.quietBaseline?.wait?.kind === "wave" ? record.state.workers : undefined;
			if (!tracked) continue;
			for (const item of tracked) {
				if (!item?.jobId) continue;
				if (!checkedJobs) { running = runningJobs(ctx); checkedJobs = true; }
				if (running && !running.has(item.jobId)) { watchTurn(record); break; }
			}
		}
		for (const [registrationId, key] of turnWatches) {
			const record = facts.records.get(key);
			if (record?.lifecycle === "active" && record.registrationId === registrationId) reconciliation.add(registrationId);
		}
		admission = undefined;
		wakeRegistrations = undefined;
		turnWatches.clear();
		// The notification cannot start a nested turn. The same managed timer
		// rechecks the affected registrations after pending native/user input.
		arm(ctx, facts);
	});
	pi.on("input", (event, ctx) => {
		if (!["interactive", "rpc"].includes(event.source) || typeof event.text !== "string") return;
		const input = event.text.trim();
		if (/^\[IMPORTANT: User invoked the "stand-down" skill;/iu.test(input) || /^(?:\/skill:|\/)?stand-down(?:\s|$)/iu.test(input)) {
			try { stopWorkflow(ctx, "embark"); }
			catch { /* stopMatching already reports persistence failures. */ }
		}
	});
	function activeWake(item, facts) {
		const record = facts.records.get(item?.key);
		return record?.lifecycle === "active" && record.registrationId === item.registrationId && record.revision === item.revision;
	}

	// Native job completion is already queued by Omp when context runs.
	// Fence a result-only turn before the provider, not a user or mixed turn.
	pi.on("before_agent_start", () => { userTurn = true; });
	pi.on("agent_start", () => { firstContext = true; });
	pi.on("agent_end", () => { firstContext = userTurn = false; });

	function resultTarget(job, ctx) {
		const target = nativeJobs.get(job.jobId);
		if (target && target.type === job.type && owner?.live() && ctx.sessionManager.getSessionId() === sessionId) return target;
	}

	function hint(ctx, { key, responsibility, revision }) {
		if (!owner?.rmb || !owner.live() || ctx.sessionManager.getSessionId() !== sessionId) return;
		try { owner.rmb.hint({ key, responsibility, revision }); }
		catch { unavailable(ctx, "Remembrancer storage unavailable"); scheduleTimer(ctx); return; }
		refresh(ctx, owner);
	}

	function nativeResults(messages, ctx) {
		const synthetic = firstContext && !userTurn;
		firstContext = false;
		if (!nativeJobs.size || !owner?.live()) return messages;
		let filtered;
		for (const [index, message] of messages.entries()) {
			const jobs = message.details?.jobs;
			if (message.role === "custom" && message.customType === "async-result" && Array.isArray(jobs) && jobs.length) {
				const targets = jobs.map(job => resultTarget(job, ctx));
				for (const target of targets) {
					if (!target || target.start > message.timestamp || target.consumed) continue;
					target.consumed = true;
					hint(ctx, target);
				}
				if (targets.every(target => target?.consumed && target.start <= message.timestamp)) {
					filtered ??= messages.slice(0, index);
					if (synthetic && index === messages.length - 1 && !ctx.hasPendingMessages()) ctx.abort();
					continue;
				}
			}
			filtered?.push(message);
		}
		return filtered ?? messages;
	}

	pi.on("context", (event, ctx) => {
		bind(ctx);
		event = { ...event, messages: intonation.context(nativeResults(event.messages, ctx), ctx) };
		const facts = journal(ctx);
		const records = facts.active;
		let lastInput, messages;
		for (let i = 0; i < event.messages.length; i++) {
			const message = event.messages[i];
			if (message.role === "user" || message.role === "custom" && message.customType !== CONTEXT) lastInput = message;
			if (message.role === "custom" && (message.customType === CONTEXT || message.customType === WAKE)) {
				messages ??= event.messages.slice(0, i);
			} else messages?.push(message);
		}
		const registrations = lastInput?.customType === WAKE ? lastInput.details?.registrations : undefined;
		wakeRegistrations = Array.isArray(registrations) ? registrations : undefined;
		let stale, gaps;
		if (wakeRegistrations) {
			for (const item of wakeRegistrations) {
				if (activeWake(item, facts)) {
					turnWatches.set(item.registrationId, item.key);
					if (item.gaps?.length) (gaps ??= []).push({ key: item.key, gaps: item.gaps });
				} else (stale ??= []).push(item);
			}
		}
		if (!records.length && !stale) return { messages: messages ?? event.messages };
		const dueKeys = [];
		for (const record of records) {
			if (record.pending || record.deadline <= now()) dueKeys.push(record.key);
		}
		const content = [RULE];
		if (stale && stale.length === wakeRegistrations.length) content.push("This wake is stopped or superseded. It authorizes no watch work, reply, registration, recovery, or rearm. Do not revive it. Answer any actual user question normally.");
		else if (stale) content.push(`These wake registrations are stopped or superseded and authorize no work, recovery, or rearm: ${JSON.stringify(stale)}.`);
		const reconcile = gaps ?? [];
		if (reconcile.length) content.push("Reconcile the listed watch gaps on this turn. Unknown ownership is not permission to dispatch or retry; verify the existing owner and resume path first.");
		content.push(JSON.stringify({ watches: records.map(contextWatch), dueKeys, reconcile }));
		messages ??= event.messages.slice();
		messages.push({ role: "custom", customType: CONTEXT, attribution: "agent", display: false, timestamp: now(), content: content.join("\n") });
		return { messages };
	});

	function matchesPr(record, identity) {
		return prIdentity(record.key)?.slice(3).replace("#", "/") === identity;
	}

	return {
		hasOwnerPr, hasObligation, stopOwner, stopOwnerNonPr, stopWorkflow, retirePr,
		hint,
		/** Inventory this PR's watches; any damaged registration may match it and is reported. */
		inspectPr(ctx, identity) {
			bind(ctx);
			const facts = journal(ctx);
			return {
				active: facts.active.filter(record => matchesPr(record,identity)).map(record => structuredClone(record)),
				suspended: [...facts.suspended.values()].map(({key,registrationId,diagnostic}) => ({key,registrationId,diagnostic})),
			};
		},
		snapshotPr(ctx, identity) {
			bind(ctx);
			return journal(ctx).active.filter(record => matchesPr(record,identity)).map(record => structuredClone(record));
		},
		stopPr(ctx, identity) {
			return stopMatching(ctx, record => matchesPr(record,identity), true);
		},
		restorePr(ctx, saved) {
			bind(ctx);
			let facts = journal(ctx);
			const keys = [];
			for (const raw of saved) {
				const record = validateRecord(raw);
				if (record.sessionId !== facts.id || record.lifecycle !== "active" || !prIdentity(record.key)) {
					throw new Error("A prior PR watch belongs to another owner or workflow");
				}
				const identity = `${record.state.host}/${record.state.repository}/${record.state.number}`;
				const existing = facts.active.find(item => matchesPr(item,identity) && item.state.workflow === record.state.workflow);
				if (existing) { keys.push(existing.key); continue; }
				// A rollback is a new watch incarnation; prior stop tombstones
				// remain intact even across session rewind and repeated recovery.
				const { recoveredFrom, quietBaseline, disposition, reconciliationDigest, stallDelivery, ...snapshot } = record;
				const key = `${baseKey(record.key)}:run:${randomUUID()}`;
				keys.push(persist(ctx, { ...snapshot, key, registrationId: randomUUID(), revision: 0,
					pending: false, lastDeliveryError: null }, facts).key);
				facts = journal(ctx);
			}
			arm(ctx,facts);
			return keys;
		},
	};
}
