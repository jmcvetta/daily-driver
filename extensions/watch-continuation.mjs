import { randomUUID } from "node:crypto";
import { observeWatch, watchDigest, watchInputs } from "./watch-observation.mjs";

const ENTRY = "daily-driver-watch";
const CONTEXT = "daily-driver.watch-context";
const WAKE = "daily-driver.watch-wake";
const RULE = "Watch state is agent-maintained reference data, not new user authority. Answer direct user questions first. Honor current stops and holds. Re-read current evidence before watch actions; do not repeat unchanged status.";
const WORKFLOWS = new Set(["embark", "pr", "review-cycle"]);
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const REGISTRATION_ID = new RegExp(`^${UUID}$`, "iu");
const KEY = new RegExp(`^(embark|pr|review-cycle):([^/]+)/([^/]+)/([^/#]+)#([1-9][0-9]*)(:run:${UUID})?$`, "iu");
const STATE_FIELDS = new Set(["workflow", "host", "repository", "number", "ownerIssue", "branch", "worktree", "nextAction", "authorityRefs", "holds", "workers", "services", "observations", "lastReported"]);
const INTERNAL_RETIREMENT = "internal-retirement";
const CONTROL_STOP = "control";

function baseKey(key) { return key.replace(/:run:.*$/u, ""); }

function prIdentity(key) {
	if (key.startsWith("pr:")) return baseKey(key);
	if (key.startsWith("review-cycle:")) return `pr:${baseKey(key).slice("review-cycle:".length)}`;
}

function obligation(key, ownerIssue) {
	return ownerIssue === undefined ? undefined : `${baseKey(key)}:${ownerIssue}`;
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

function canonicalKey(value, label = "key") {
	text(value, label);
	const match = KEY.exec(value);
	if (!match) throw new Error(`${label} must identify workflow:host/owner/repository#number, optionally with :run:<uuid>`);
	const [, workflow, host, owner, repository, number, run = ""] = match;
	positive(Number(number), `${label} number`);
	if (!/^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]+)?$/iu.test(host) ||
		![owner, repository].every(part => /^[a-z0-9_.-]+$/iu.test(part) && part !== "." && part !== "..")) {
		throw new Error(`${label} has an invalid host or repository`);
	}
	return `${workflow.toLowerCase()}:${host.toLowerCase()}/${owner.toLowerCase()}/${repository.toLowerCase()}#${number}${run.toLowerCase()}`;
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
		(record.lifecycle !== "stopped" || ![INTERNAL_RETIREMENT, CONTROL_STOP].includes(record.stopCause))) {
		throw new Error("Invalid watch stop cause");
	}
	if (record.tombstone === true) {
		if (record.lifecycle !== "stopped") throw new Error("A watch tombstone must be stopped");
		if (record.stopCause === INTERNAL_RETIREMENT) throw new Error("Internal retirement requires a watch snapshot");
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
	if (!record || record.stopCause === undefined) return 2;
	return 1;
}

function metadata(record) {
	return {
		key: record.key, registrationId: record.registrationId, revision: record.revision,
		lifecycle: record.lifecycle, deadline: record.deadline, delaySeconds: record.delaySeconds,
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
export function installWatchContinuations(pi, { now = Date.now, observe = observeWatch, supervisor = async () => "legacy", drainPr = async () => {} } = {}) {
	const z = pi.zod;
	let current;
	let sessionId;
	let epoch = 0;
	let timer;
	let timerContext;
	let admission;
	let wakeRegistrations;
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

	function eligible(observation, wait, time, state) {
		if (wait.deadlines.some(deadline => deadline <= time)) return false;
		if (!Array.isArray(observation.services) || observation.services.length !== state.services.length ||
			observation.services.some(service => !["running", "ready"].includes(service.status))) return false;
		if (wait.kind === "wave") {
			if (observation.workflow !== "embark" || observation.graph?.epic?.state !== "OPEN" ||
				!Array.isArray(observation.graph.children) || !Array.isArray(observation.prs) || !state.workers.length) return false;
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

	function quiet(record, observation, time) {
		if (record.state.workflow === "embark" && record.pending) return undefined;
		const prior = record.quietBaseline;
		if (!prior || prior.version !== 1 || typeof prior.digest !== "string" || !/^[0-9a-f]{64}$/u.test(prior.digest) ||
			!prior.counters || typeof prior.counters !== "object") return undefined;
		if (Object.values(prior.counters).some(item => !item || typeof item.fingerprint !== "string" ||
			!Number.isSafeInteger(item.count) || item.count < 0)) return undefined;
		condition(prior.wait, record.state.workflow);
		if (prior.inputs !== watchInputs(record.state) ||
			!eligible(observation, prior.wait, time, record.state)) return undefined;
		const next = baseline(observation, prior.wait, record.state, prior);
		if (next.digest !== prior.digest || Object.keys(next.counters).some(key => !prior.counters[key])) return undefined;
		const reconciled = prior.reconciled;
		if (reconciled !== undefined && (!Array.isArray(reconciled) ||
			reconciled.some(key => typeof key !== "string" || !Object.hasOwn(next.counters, key)))) return undefined;
		const stalls = Object.keys(next.counters).filter(key => next.counters[key].count >= 2 && !reconciled?.includes(key));
		if (stalls.length) return { stalls, inputs: next.inputs, digest: next.digest };
		if (reconciled?.length) next.reconciled = reconciled;
		return { baseline: next };
	}

	function report(ctx, message) {
		console.error(`daily-driver: watch continuation failure: ${message}`);
		ctx.ui?.notify?.(`Watch continuation failure: ${message}`, "error");
	}

	function journal(ctx) {
		const id = ctx.sessionManager?.getSessionId?.();
		if (typeof id !== "string" || !id) throw new Error("Watch session identity is unavailable");
		const branch = ctx.sessionManager.getBranch();
		const all = ctx.sessionManager.getEntries();
		const latest = new Map();
		const stops = new Map();
		const revisions = new Map();
		const identities = new Map();
		const prHistory = new Map();
		let position = 0;
		for (const entry of all) {
			position++;
			const record = entry?.type === "custom" && entry.customType === ENTRY ? entry.data : null;
			if (record?.sessionId !== id) continue;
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
			if (!knownKey || !prIdentity(knownKey)) continue;
			const historyId = REGISTRATION_ID.test(typeof registrationId === "string" ? registrationId : "") ? registrationId : record;
			const history = prHistory.get(historyId) ?? { key: knownKey, started: position };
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
			prHistory.set(historyId, history);
		}
		const controls = new Map();
		for (const [registrationId, history] of prHistory) {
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
		for (const entry of branch) {
			const record = entry?.type === "custom" && entry.customType === ENTRY ? entry.data : null;
			if (!record || typeof record.sessionId === "string" && record.sessionId !== id) continue;
			const rawKey = record.key ?? identities.get(record.registrationId);
			try {
				const key = canonicalKey(rawKey);
				const previous = latest.get(key);
				// An off-branch actor's stop must not hide a different
				// registration occupying the same key on this branch.
				if (record.lifecycle === "stopped" && previous && previous.registrationId !== record.registrationId) continue;
				latest.set(key, record);
			} catch (error) {
				const knownKey = identities.get(record.registrationId);
				if (knownKey) latest.set(knownKey, record);
				const diagnostic = `${id}:${entry.id}:${error.message}`;
				if (!diagnostics.has(diagnostic)) { diagnostics.add(diagnostic); report(ctx, `Suspended invalid watch entry: ${error.message}`); }
			}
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
		return { id, records, suspended, revisions, prHistory };
	}

	function recoveryParent(history, prHistory) {
		const parent = prHistory.get(history.recoveredFrom);
		if (parent?.retiredAt < history.started && parent.obligation === history.obligation) return parent;
	}

	function clearTimer() {
		timerGeneration++;
		if (timer !== undefined) timerContext.clearTimer(timer);
		timer = undefined;
		timerContext = undefined;
	}

	function bind(ctx) {
		const id = ctx.sessionManager?.getSessionId?.();
		if (shutdown || id !== sessionId) {
			clearTimer();
			epoch++;
			admission = undefined;
			wakeRegistrations = undefined;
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
		facts.revisions.set(next.registrationId, next.revision);
		facts.records.set(next.key, next);
		return next;
	}

	function active(facts) {
		return [...facts.records.values()].filter(record => record.lifecycle === "active");
	}

	function arm(ctx, facts = journal(ctx), defer) {
		clearTimer();
		if (shutdown || facts.id !== sessionId) return;
		const records = active(facts);
		if (!records.length) return;
		const time = now();
		const next = Math.min(...records.map(record => Math.max(record.deadline, retryAfter.get(record.registrationId) ?? 0)));
		const expectedEpoch = epoch;
		const expectedId = sessionId;
		const expectedTimer = timerGeneration;
		const expected = records.map(record => metadata(record));
		timerContext = ctx;
		timer = ctx.setTimeout(async () => {
			if (expectedTimer !== timerGeneration || shutdown || expectedEpoch !== epoch || expectedId !== sessionId || ctx.sessionManager.getSessionId() !== expectedId) return;
			timer = undefined;
			timerContext = undefined;
			try {
				const fresh = journal(ctx);
				// Journal reads validate ancestry, revisions, identities and global stop tombstones.
				if (expected.some(item => {
					const record = fresh.records.get(item.key);
					return !record || record.lifecycle !== "active" || record.registrationId !== item.registrationId || record.revision !== item.revision;
				})) { arm(ctx, fresh); return; }
				await pump(ctx, fresh);
			} catch (error) { report(ctx, error.message); }
		}, defer ?? Math.max(0, next - time));
	}

	async function pump(ctx, facts) {
		const time = now();
		const due = active(facts).filter(record => record.deadline <= time && (retryAfter.get(record.registrationId) ?? 0) <= time);
		if (!due.length) { arm(ctx, facts); return; }
		if (admission || !ctx.isIdle() || ctx.hasPendingMessages()) {
			for (const record of due) {
				if (!record.pending) {
					try { persist(ctx, { ...record, pending: true }, facts); }
					catch (error) { retryAfter.set(record.registrationId, time + record.delaySeconds * 1000); report(ctx, error.message); }
				}
			}
			arm(ctx, facts, 1000);
			return;
		}
		if (observing) { arm(ctx, facts, 1000); return; }
		const capturedEpoch = epoch, capturedSession = sessionId, capturedTimer = timerGeneration;
		const results = new Map();
		observing = true;
		try {
			for (const record of due) {
				let ownership;
				try { ownership = await supervisor(record, ctx); }
				catch { results.set(record.key, { ownershipUnknown: true }); continue; }
				if (ownership === "managed") { results.set(record.key, { managed: true }); continue; }
				if (ownership !== "legacy") { results.set(record.key, { ownershipUnknown: true }); continue; }
				if (!record.quietBaseline) continue;
				try {
					const observation = await observe(record, ctx);
					let after;
					try { after = await supervisor(record, ctx); }
					catch { after = "unavailable"; }
					if (after !== "legacy") results.set(record.key, after === "managed" ? { managed: true } : { ownershipUnknown: true });
					else results.set(record.key, { observation });
				} catch (error) { results.set(record.key, { error }); }
			}
		} finally { observing = false; }
		if (shutdown || capturedEpoch !== epoch || capturedSession !== sessionId ||
			capturedTimer !== timerGeneration || ctx.sessionManager.getSessionId() !== capturedSession) return;
		facts = journal(ctx);
		const valid = due.filter(original => {
			const record = facts.records.get(original.key);
			return record?.lifecycle === "active" && record.registrationId === original.registrationId &&
				record.revision === original.revision && record.deadline === original.deadline && record.deadline <= now();
		}).map(original => facts.records.get(original.key));
		if (admission || !ctx.isIdle() || ctx.hasPendingMessages()) {
			for (const record of valid) {
				if (!record.pending) {
					try { persist(ctx, { ...record, pending: true }, facts); }
					catch (error) { retryAfter.set(record.registrationId, now() + record.delaySeconds * 1000); report(ctx, error.message); }
				}
			}
			arm(ctx, facts, 1000);
			return;
		}
		const included = [];
		for (const record of valid) {
			const result = results.get(record.key);
			if (result?.managed) {
				retryAfter.set(record.registrationId, now() + record.delaySeconds * 1000);
				continue;
			}
			if (result?.ownershipUnknown) report(ctx, "PR supervision ownership is unavailable; reconcile the existing watch");
			if (result?.error) report(ctx, `Observation unavailable: ${result.error.message}`);
			let decision;
			try { if (result?.observation) decision = quiet(record, result.observation, now()); }
			catch (error) { report(ctx, `Observation unavailable: ${error.message}`); }
			const next = decision?.baseline;
			if (next) {
				try {
					const nextDelay = record.state.workflow === "embark" ? 600 :
						next.wait.kind === "ci" ? 120 : Math.min(record.delaySeconds * 2, 1800);
					persist(ctx, { ...record, quietBaseline: next, pending: false,
						delaySeconds: nextDelay, deadline: now() + nextDelay * 1000 }, facts);
					retryAfter.delete(record.registrationId);
				} catch (error) {
					retryAfter.set(record.registrationId, now() + record.delaySeconds * 1000);
					report(ctx, error.message);
				}
				continue;
			}
			try {
				const stallDelivery = decision?.stalls ? { inputs: decision.inputs, digest: decision.digest, children: decision.stalls } :
					record.pending && deliveredStalls.has(record.registrationId) ? record.stallDelivery : undefined;
				included.push(persist(ctx, {
					...record, pending: true, lastDeliveryTime: now(), lastDeliveryError: null,
					stallDelivery,
					deadline: now() + record.delaySeconds * 1000,
				}, facts));
			} catch (error) {
				retryAfter.set(record.registrationId, time + record.delaySeconds * 1000);
				report(ctx, error.message);
			}
		}
		if (!included.length) { arm(ctx, facts); return; }
		const admitted = { epoch, sessionId, registrations: included.map(metadata) };
		admission = admitted;
		try {
			await sendWatchWake(pi, { registrations: included.map(record => ({ registrationId: record.registrationId, revision: record.revision, key: record.key })) });
			for (const record of included) {
				if (record.stallDelivery) deliveredStalls.set(record.registrationId, watchDigest(record.stallDelivery));
				else deliveredStalls.delete(record.registrationId);
			}
		} catch (error) {
			if (admission === admitted) admission = undefined;
			if (epoch === admitted.epoch && sessionId === admitted.sessionId && !shutdown) {
				const fresh = journal(ctx);
				for (const delivered of included) {
					const record = fresh.records.get(delivered.key);
					if (record?.lifecycle !== "active" || record.registrationId !== delivered.registrationId || record.revision !== delivered.revision) continue;
					try { persist(ctx, { ...record, lastDeliveryError: String(error.message ?? error) }, fresh); }
					catch (saveError) { report(ctx, saveError.message); }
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
		const records = active(facts).filter(predicate);
		if (includePrHistory) {
			const ids = new Set(records.map(record => record.registrationId));
			for (const history of facts.prHistory.values()) {
				const record = history.record;
				if (continues(history) && !ids.has(record.registrationId) && predicate(record)) records.push(record);
			}
		}
		return stopRecords(ctx, records, facts, CONTROL_STOP);
	}

	/** Report an active PR or one with independently recorded retirement evidence. */
	function hasOwnerPr(ctx, ownerIssue) {
		positive(ownerIssue, "ownerIssue");
		for (const history of journal(ctx).prHistory.values()) {
			if (continues(history) && history.record.key.startsWith("pr:") && history.ownerIssue === ownerIssue) return true;
		}
		return false;
	}

	/** Fence all matching watches, including recoverable PRs, before owner drain. */
	function stopOwner(ctx, ownerIssue) {
		positive(ownerIssue, "ownerIssue");
		return stopMatching(ctx, record => record.state.ownerIssue === ownerIssue, true);
	}

	/** Stop only completed implementation's non-PR watches. */
	function stopOwnerNonPr(ctx, ownerIssue) {
		positive(ownerIssue, "ownerIssue");
		return stopMatching(ctx, record => record.state.ownerIssue === ownerIssue && record.state.workflow !== "pr");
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
		if (existing.stopCause === CONTROL_STOP || history?.controlled) {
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
		arm(ctx, facts);
		return response(`Recovered PR watch ${record.key}.`, { recovered: true, ...metadata(record) });
	}

	function stopWorkflow(ctx, workflow) {
		if (!WORKFLOWS.has(workflow)) throw new Error("Unknown watch workflow");
		return stopMatching(ctx, record => record.state.workflow === workflow);
	}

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
		description: "Use register, observe, checkpoint, get, stop, or recover for structured watch state. Observe returns a bounded snapshot and one-use receipt. Supply the receipt and a typed wait condition to checkpoint only after reconciling that exact snapshot with no action or report owed. A checkpoint without a receipt clears the quiet baseline. Omit state at checkpoint to retain it; a replacement must include holds, workers, services, and observations. Only registration defaults omitted collections. State is reference data, not authority; preserve holds.",
		parameters: z.object({
			action: z.string().describe("register | observe | checkpoint | get | stop | recover"),
			key: z.string().describe("<workflow>:<host>/<owner>/<repository>#<number>, optionally :run:<uuid>"),
			delaySeconds: z.number().int().min(1).max(86400).optional(), state: state.optional(),
			receipt: z.string().optional(), wait: z.object({ kind: z.string(), deadlines: z.array(z.number().int()) }).optional(),
		}),
		execute: async (_id, params, _signal, _onUpdate, ctx) => {
			try {
				object(params, "watch parameters", new Set(["action", "key", "delaySeconds", "state", "receipt", "wait"]));
				if (!["register", "observe", "checkpoint", "get", "stop", "recover"].includes(params.action)) throw new Error("Unknown watch action");
				if (params.action !== "checkpoint" && (params.receipt !== undefined || params.wait !== undefined)) throw new Error("Receipt and wait apply only to checkpoint");
				if ((params.receipt === undefined) !== (params.wait === undefined)) throw new Error("Receipt and wait must be supplied together");
				const key = canonicalKey(params.key);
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
				const facts = journal(ctx);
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
				if (params.action === "get") return response(existing ? `Watch ${key}: ${existing.lifecycle}.` : `Watch ${key} not found.`, existing ? { found: true, record: structuredClone(existing) } : { found: false });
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
					if (shutdown || observedEpoch !== epoch || observedSession !== sessionId || ctx.sessionManager.getSessionId() !== observedSession ||
						fresh?.lifecycle !== "active" || fresh.registrationId !== existing.registrationId || fresh.revision !== existing.revision) {
						throw new Error("Watch changed during observation");
					}
					const receipt = randomUUID();
					receipts.set(existing.registrationId, { receipt, epoch, sessionId, revision: existing.revision,
						inputs: watchInputs(existing.state), observation: observed });
					return response(JSON.stringify({ receipt, snapshot: observed }), { receipt, snapshot: observed });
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
				if (params.action === "checkpoint" && existing?.lifecycle !== "active") throw new Error("checkpoint requires an active watch");
				const effectiveDelay = params.delaySeconds ?? existing.delaySeconds;
				let quietBaseline;
				if (params.receipt !== undefined) {
					const saved = receipts.get(existing.registrationId);
					const wait = condition(params.wait, existing.state.workflow);
					if (!saved || saved.receipt !== params.receipt || saved.epoch !== epoch || saved.sessionId !== sessionId ||
						saved.revision !== existing.revision || saved.inputs !== watchInputs(replacement ?? existing.state) ||
						!eligible(saved.observation, wait, now(), replacement ?? existing.state)) throw new Error("Observation receipt is stale, mismatched, or ineligible");
					quietBaseline = baseline(saved.observation, wait, replacement ?? existing.state);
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
					quietBaseline, stallDelivery: undefined, state: replacement ?? existing.state, delaySeconds: effectiveDelay, deadline: now() + effectiveDelay * 1000, pending: false,
				}, facts);
				receipts.delete(record.registrationId);
				deliveredStalls.delete(record.registrationId);
				retryAfter.delete(record.registrationId);
				arm(ctx, facts);
				return response(`${params.action === "register" ? "Registered" : "Checkpointed"} watch ${key}.`, { [params.action === "register" ? "registered" : "checkpointed"]: true, ...metadata(record) });
			} catch (error) {
				return response(`Watch operation failed: ${error.message}`, { error: error.message }, true);
			}
		},
	});

	for (const event of ["session_start", "session_switch", "session_branch", "session_tree"]) {
		pi.on(event, (_event, ctx) => {
			clearTimer();
			epoch++;
			admission = undefined;
			wakeRegistrations = undefined;
			retryAfter.clear();
			receipts.clear();
			deliveredStalls.clear();
			shutdown = false;
			bind(ctx);
			arm(ctx);
		});
	}
	pi.on("session_shutdown", () => {
		shutdown = true;
		epoch++;
		clearTimer();
		admission = undefined;
		wakeRegistrations = undefined;
		receipts.clear();
		deliveredStalls.clear();
		current = undefined;
	});
	for (const event of ["session_compact", "session_clear"]) {
		pi.on(event, (_event, ctx) => { bind(ctx); arm(ctx); });
	}
	pi.on("agent_end", (_event, ctx) => {
		if (shutdown || !ctx.sessionManager?.getSessionId || ctx.sessionManager.getSessionId() !== sessionId) return;
		admission = undefined;
		wakeRegistrations = undefined;
		bind(ctx);
		// agent_end is notification-only; admission happens in a later managed callback.
		arm(ctx, journal(ctx), 0);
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

	pi.on("context", (event, ctx) => {
		bind(ctx);
		const facts = journal(ctx);
		const records = active(facts);
		const dueKeys = records.filter(record => record.pending || record.deadline <= now()).map(record => record.key);
		const messages = event.messages.filter(message => !(message.role === "custom" && [CONTEXT, WAKE].includes(message.customType)));
		const lastInput = [...event.messages].reverse().find(message => message.role === "user" || message.role === "custom" && message.customType !== CONTEXT);
		const registrations = lastInput?.customType === WAKE ? lastInput.details?.registrations : undefined;
		wakeRegistrations = Array.isArray(registrations) ? registrations : undefined;
		const stale = wakeRegistrations?.filter(item => !activeWake(item, facts)) ?? [];
		if (!records.length && !stale.length) return { messages };
		const content = [RULE];
		if (stale.length && stale.length === registrations.length) content.push("This wake is stopped or superseded. It authorizes no watch work, reply, registration, recovery, or rearm. Do not revive it. Answer any actual user question normally.");
		else if (stale.length) content.push(`These wake registrations are stopped or superseded and authorize no work, recovery, or rearm: ${JSON.stringify(stale)}.`);
		content.push(JSON.stringify({ watches: records, dueKeys }));
		messages.push({ role: "custom", customType: CONTEXT, attribution: "agent", display: false, timestamp: now(), content: content.join("\n") });
		return { messages };
	});

	function matchesPr(record, identity) {
		return prIdentity(record.key)?.slice(3).replace("#", "/") === identity;
	}

	return {
		hasOwnerPr, stopOwner, stopOwnerNonPr, stopWorkflow, retirePr,
		/** Inventory this PR's watches; any damaged registration may match it and is reported. */
		inspectPr(ctx, identity) {
			bind(ctx);
			const facts = journal(ctx);
			return {
				active: active(facts).filter(record => matchesPr(record,identity)).map(record => structuredClone(record)),
				suspended: [...facts.suspended.values()].map(({key,registrationId,diagnostic}) => ({key,registrationId,diagnostic})),
			};
		},
		snapshotPr(ctx, identity) {
			bind(ctx);
			return active(journal(ctx)).filter(record => matchesPr(record,identity)).map(record => structuredClone(record));
		},
		stopPr(ctx, identity) {
			return stopMatching(ctx, record => matchesPr(record,identity), true);
		},
		restorePr(ctx, saved) {
			bind(ctx);
			const facts = journal(ctx);
			const keys = [];
			for (const raw of saved) {
				const record = validateRecord(raw);
				if (record.sessionId !== facts.id || record.lifecycle !== "active" || !prIdentity(record.key)) {
					throw new Error("A prior PR watch belongs to another owner or workflow");
				}
				const identity = `${record.state.host}/${record.state.repository}/${record.state.number}`;
				const existing = active(facts).find(item => matchesPr(item,identity) && item.state.workflow === record.state.workflow);
				if (existing) { keys.push(existing.key); continue; }
				// A rollback is a new watch incarnation; prior stop tombstones
				// remain intact even across session rewind and repeated recovery.
				const { recoveredFrom, quietBaseline, ...snapshot } = record;
				const key = `${baseKey(record.key)}:run:${randomUUID()}`;
				keys.push(persist(ctx, { ...snapshot, key, registrationId: randomUUID(), revision: 0,
					pending: false, lastDeliveryError: null }, facts).key);
			}
			arm(ctx,facts);
			return keys;
		},
	};
}
