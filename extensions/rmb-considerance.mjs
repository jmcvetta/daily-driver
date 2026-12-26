import { createHash } from "node:crypto";
import { obligations } from "./rmb-obligations.mjs";

function matches(record, hint) {
	return hint.key === record.key && hint.responsibility === record.responsibility && hint.revision === record.revision;
}

/** Select locally without contacting a source, advancing a clock or consuming evidence. */
export function selectDue(store, time, resume = false, hints = [], active = store.active()) {
	const due = [];
	let deadline = Infinity;
	for (const record of active) {
		if (record.holds.includes(record.scope) || !record.authority.includes("observe")) continue;
		if (record.next.due <= time || (resume && record.pending.some(item => !record.holds.includes(item.scope))) ||
			hints.some(hint => matches(record, hint))) due.push(record);
		else deadline = Math.min(deadline, record.next.due);
	}
	return { due, deadline: due.length ? time : deadline };
}

function schedule(record, result, time) {
	const gap = result.coverage !== "covered";
	const prior = record.poll;
	const digest = gap ? null : createHash("sha256").update(JSON.stringify([
		result.material, result.revision, result.attention, result.blockers,
	])).digest("hex");
	let seconds = 120;
	if (!gap && record.key.startsWith("embark:")) seconds = 600;
	else if ((gap || record.scope !== "ci") && prior?.digest === digest) seconds = Math.min(1800, prior.seconds * 2);
	// An early observation may advance coverage but cannot spend an interval.
	// Preserve the baseline for the scheduled pass, resetting on change.
	const early = record.next.due > time;
	const poll = early ? (prior?.digest === digest ? prior : undefined) : { seconds, digest };
	let due = time + seconds * 1000;
	if (early) due = Math.min(due, record.next.due);
	if (result.deadline > time) due = Math.min(due, result.deadline);
	return { poll, next: { ...record.next, due } };
}

// Admission and evidence commits use the selected revision. Never hold a
// transaction across a call to an adapter. A stale write stays pending.
async function processDue(store, selected, actions, now, live, report, intone) {
	const { key, responsibility, scope } = selected;
	let record = selected;
	function current() {
		return live() && store(key, "inspect", { responsibility })?.revision === record.revision;
	}
	function commit(action, input) {
		record = store(key, action, { ...input, scope, responsibility, revision: record.revision });
	}
	if (!current()) return;
	let result;
	try { result = await actions.examine(selected); }
	catch { result = { coverage: "failed", failure: "unavailable", observedAt: now() }; }
	if (!current()) return;
	const time = now();
	if (!result || (result.scope && result.scope !== scope) || (result.key && result.key !== key) ||
		!Number.isSafeInteger(result.observedAt) || !["covered", "failed", "incomplete"].includes(result.coverage) ||
		record.pending.some(request => result.observedAt < request.admittedAt)) {
		result = { coverage: "incomplete", failure: "invalid", observedAt: time };
	}
	if (result.observedAt > time || result.observedAt < (record.evidence[scope]?.at ?? 0)) {
		// A clock rollback cannot make older facts current or create a tight loop.
		const last = record.evidence[scope]?.at;
		if (last > time) {
			commit("checkpoint", { ...record.next, due: last });
			report(`Remembrancer clock gap: ${key} (${responsibility})`);
			return;
		}
		result = { coverage: "incomplete", failure: "invalid", observedAt: time };
	}
	commit("consider", { ...result, subjectRevision: result.revision, ...schedule(record, result, time) });
	if (result.coverage !== "covered") {
		if (!["failed", "incomplete"].includes(selected.coverage)) report(`Remembrancer coverage gap: ${key} (${responsibility})`);
		return;
	}

	// Reconcile only outcomes established by this fresh examination. An
	// unconfirmed effect is not permission to repeat it on return.
	for (const outcome of result.outcomes ?? []) {
		const pending = record.pending.find(item => item.request === outcome.request);
		if ((pending?.kind === "ministration" || (pending?.kind === "tool" && outcome.kind === "tool")) &&
			!record.holds.includes(pending.scope)) commit("callback", outcome);
	}
	let decision = actions.decide(record, result);
	if (decision?.ministration && !record.pending.length && current()) {
		commit("admit", { effect: "ministration", matter: decision.ministration });
		let outcome;
		try { outcome = await actions.ministrate(record, decision); }
		catch { outcome = { outcome: "unknown" }; }
		if (!current()) return;
		if (["verified", "failed"].includes(outcome.outcome)) {
			commit("callback", { request: record.ministration.request, outcome: outcome.outcome });
		}
		decision = actions.decide(record, outcome);
	}
	if (!decision || !current()) return;
	if (decision.discharge && !record.pending.length) {
		store(key, "discharge", { ...result, scope: responsibility, responsibility, revision: record.revision,
			subjectRevision: result.revision, outcome: decision.discharge });
		return;
	}
	if (decision.deadline > now() && decision.deadline < record.next.due) {
		commit("checkpoint", { ...record.next, due: decision.deadline });
	}
	function send(output, payload) {
		const failed = () => {
			if (live()) report(`Remembrancer ${output} unavailable: ${key} (${responsibility})`);
		};
		try { Promise.resolve(actions[output](record, payload)).catch(failed); }
		catch { failed(); }
	}
	if (decision.notice) send("notice", decision.notice);
	if (decision.remembrance && !record.pending.length && current()) {
		intone({ ...record, scope }, decision.remembrance);
	}
}

/** Bind a live Omp obligee to its store and one pass-local set of trusted adapters. */
export function remembrancer({ agent, ctx, now, root, begin, report, live, signal, intone }) {
	const store = obligations(agent, now, root);
	let resume = true;
	let hints = [];
	return {
		store,
		hint(hint) {
			if (hints.some(item => matches(item, hint))) return;
			const record = store(hint.key, "inspect", hint);
			if (record?.lifecycle === "active" && matches(record, hint)) hints.push(hint);
		},
		deadline() { return selectDue(store, now(), resume, hints).deadline; },
		async consider() {
			const active = store.active();
			const { due } = selectDue(store, now(), resume, hints, active);
			const returning = resume;
			resume = false;
			hints = [];
			if (!due.length || !live()) return;
			if (!begin) throw new Error("Remembrancer consumers unavailable");
			const actions = await begin({ ctx, signal, active, due, store, now, resume: returning });
			try {
				for (const record of due) {
					if (!live()) return;
					try { await processDue(store, record, actions, now, live, report, intone); }
					catch (error) {
						if (error.code === "STALE_REVISION") continue;
						if (store(record.key, "inspect", record)?.revision === record.revision) throw error;
						report(`Remembrancer action gap: ${record.key} (${record.responsibility})`);
					}
				}
			} finally { actions.close?.(); }
		},
	};
}
