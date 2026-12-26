import { closeSync, existsSync, lstatSync, mkdirSync, openSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, isAbsolute, join } from "node:path";
import { createRequire } from "node:module";
import { canonicalKey } from "./watch-key.mjs";

const require = createRequire(import.meta.url);
const scopes = ["currency", "review", "landing", "ci", "epic", "child"];

function choice(value, options, label) {
	if (!options.includes(value)) throw new Error(`Invalid obligation ${label}`);
	return value;
}

function instant(value) {
	if (!Number.isSafeInteger(value) || value < 0) throw new Error("Expected a timestamp in milliseconds");
	return value;
}

function nextStep(input) {
	const kind = choice(input.kind, ["action", "wait"], "step kind");
	const condition = choice(input.condition, [...scopes, "merge", "feedback", "dependency", "capacity", "hold", "reconcile"], "condition");
	return { kind, condition, due: instant(input.due) };
}

function register(input, controls) {
	if (!Array.isArray(input.authority) || !Array.isArray(input.limits)) throw new Error("Specify obligation authority and limits");
	return {
		revision: 1, lifecycle: "active", next: nextStep(input),
		...(input.ownerIssue ? { ownerIssue: input.ownerIssue } : {}),
		authority: input.authority.map(value => choice(value, ["observe", "notify", "update-branch", "land"], "authority")),
		limits: input.limits.map(value => choice(value, ["read-only", "draft-only", "no-merge", "no-update", "manual"], "limit")),
		holds: controls.holds, recheck: controls.recheck, evidence: {}, failures: [],
		ministration: null, delivery: null, actionEvidence: null, pending: [], attempts: {},
	};
}

function requiredScope(record, responsibility) {
	return scopes.includes(record.next.condition) ? record.next.condition : responsibility;
}

function inspect(agent, key, responsibility, record, now, runRevision) {
	const overdue = record.lifecycle === "active" && record.next.due <= now;
	const required = requiredScope(record, responsibility);
	const current = record.evidence[required];
	const coverage = current?.coverage ?? "unknown";
	const gap = coverage === "failed" || coverage === "incomplete";
	const attention = current?.attention ?? null;
	const blockers = current?.blockers ?? null;
	const lastSuccess = current?.lastSuccess ?? null;
	const status = record.lifecycle !== "active" ? record.lifecycle :
		record.delivery?.exhausted ? "exhausted" :
		record.delivery?.running ? (record.delivery.conversationAt == null ? "queued" : "running") :
		record.delivery?.outcome === "interrupted" ? "interrupted" :
		gap ? "gap" : overdue ? "overdue" : coverage === "covered" ? record.next.kind : "unknown";
	// Keep prior matter budgets private; inspection needs only the latest attempts.
	const { attempts, ...visible } = record;
	return { agent, key, responsibility, ...visible, runRevision, coverage, attention, blockers, lastSuccess, status, overdue };
}

// A release is not evidence that the former wait or action is still valid.
function control(record, action, scope, now, responsibility) {
	if (action === "stop") {
		record.lifecycle = "stopped";
		record.stoppedAt = now;
		return;
	}
	if (action === "hold") {
		if (!record.holds.includes(scope)) record.holds.push(scope);
	} else {
		if (!record.holds.includes(scope)) throw new Error("Scope is not on hold");
		record.holds = record.holds.filter(item => item !== scope);
		record.recheck = record.recheck.filter(item => item.scope !== scope);
		record.recheck.push({ scope, releasedAt: now });
		if (record.next && requiredScope(record, responsibility) === scope) {
			record.next.due = Math.min(now, record.next.due);
		}
	}
}

function examination(record, input, now) {
	const scope = choice(input.scope, scopes, "scope");
	const at = instant(input.observedAt);
	const fact = record.evidence[scope] ??= { blockers: null, lastSuccess: null };
	if (at > now || at < (fact.at ?? 0)) throw new Error("Stale or future examination");
	const coverage = choice(input.coverage, ["covered", "failed", "incomplete"], "coverage");
	fact.at = at;
	fact.coverage = coverage;
	fact.attention = input.attention == null ? null :
		choice(input.attention, ["ci", "conflict", "feedback", "coverage", "capacity", "dependency", "uncertain"], "attention");
	if (input.blockers !== undefined || coverage !== "covered") {
		if (coverage === "covered" && Array.isArray(input.blockers) &&
			input.blockers.every(number => Number.isSafeInteger(number) && number > 0)) {
			fact.blockers = input.blockers;
		} else fact.blockers = null;
	}
	if (coverage !== "covered") {
		fact.attention ??= "coverage";
		const failure = choice(input.failure, ["unavailable", "incomplete", "timeout", "denied", "invalid"], "failure");
		record.failures = [...record.failures.slice(-7), { scope, at, failure }];
		return;
	}
	fact.lastSuccess = { scope, at };
	if (input.subjectRevision !== undefined) fact.lastSuccess.revision = input.subjectRevision;
	if (input.material !== undefined) fact.lastSuccess.material = input.material;
	record.recheck = record.recheck.filter(item => item.scope !== scope || at < item.releasedAt);
}

function admit(record, input, now) {
	const kind = choice(input.effect, ["delivery", "ministration"], "effect");
	const scope = choice(input.scope, scopes, "scope");
	if (record.holds.includes(scope) || record.recheck.some(item => item.scope === scope)) {
		throw new Error("Scope is held or requires fresh evidence");
	}
	if (kind === "ministration") {
		if (scope !== "currency" || input.responsibility !== "currency" ||
			!record.authority.includes("update-branch") || record.limits.some(limit => ["read-only", "manual", "no-update"].includes(limit))) {
			throw new Error("Branch update is outside scope");
		}
	} else if (!record.authority.includes("notify")) throw new Error("Delivery is outside scope");
	if (record.pending.some(item => item.kind === kind)) throw new Error("Request outcome remains unresolved");
	if (typeof input.matter !== "string" || !/^[a-f0-9]{64}$/u.test(input.matter)) throw new Error("Expected an evidence digest");
	const identifier = `${kind}:${input.matter}`;
	const previous = record.attempts[identifier];
	if (previous && !["failed", "interrupted"].includes(previous.outcome)) throw new Error("Request already completed");
	const budget = kind === "delivery" ? 5 : 3;
	const attempts = (previous?.count ?? 0) + 1;
	if (attempts > budget) throw new Error("Request retry budget exhausted");
	const request = { kind, scope, matter: input.matter, admittedAt: now, request: record.revision + 1 };
	record.pending.push(request);
	record.attempts[identifier] = { count: attempts, outcome: "pending" };
	record[kind] = { ...request, attempts, remaining: budget - attempts, outcome: "pending" };
}

function account(record, input, now) {
	const request = record.pending.find(item => item.request === input.request);
	if (!request) throw new Error("No matching unresolved request");
	const delivery = request.kind === "delivery";
	const outcome = choice(input.outcome, delivery ? ["delivered", "failed", "interrupted"] : ["verified", "failed"], "outcome");
	if (request.kind === "tool") {
		record.delivery.effect = { outcome, resolvedAt: now };
	} else {
		record[request.kind].outcome = outcome;
		record.attempts[`${request.kind}:${request.matter}`].outcome = outcome;
		record[request.kind].resolvedAt = now;
	}
	record.pending = record.pending.filter(item => item !== request);
}

// BEGIN IMMEDIATE serializes the reservation across all Omp sessions for this
// agent. Neither a stop nor a terminal turn settles an outstanding tool effect.
function reserve(db, record, input, now) {
	const previous = record.attempts[`delivery:${input.matter}`];
	if (record.lifecycle !== "active" || !record.authority.includes("notify") ||
		previous && (previous.count >= 5 || !["failed", "interrupted"].includes(previous.outcome))) return false;
	let due = previous?.retryAt ?? 0;
	if (record.pending.length || input.busy || db.prepare(`SELECT 1 FROM obligations
		WHERE json_extract(record, '$.delivery.running') = 1
		   OR json_extract(record, '$.delivery.effect.outcome') = 'unknown' LIMIT 1`).get()) {
		due = Math.max(due, now + 5000);
	}
	if (due > now) {
		if (due >= record.next.due) return false;
		record.next.due = due;
	} else {
		admit(record, { ...input, effect: "delivery" }, now);
		Object.assign(record.delivery, { running: true, queuedAt: now, conversationAt: null });
	}
	return true;
}

function endDelivery(record, input, now) {
	const delivery = record.delivery;
	if (!delivery?.running || delivery.request !== input.request) throw new Error("Stale delivery");
	account(record, input, now);
	delivery.running = false;
	if (input.outcome !== "failed") delivery.endedAt = now;
	if (input.outcome === "delivered") return;
	if (input.uncertain) {
		// Do not persist tool arguments, results or native tracking IDs. Only a
		// trusted examination of this attempt can account for its effects.
		delivery.effect = { outcome: "unknown" };
		record.pending.push({ kind: "tool", request: record.revision + 1, scope: delivery.scope,
			matter: delivery.matter, admittedAt: now });
	}
	if (!delivery.remaining) {
		delivery.exhausted = true;
		return;
	}
	if (record.lifecycle !== "active") return;
	const retryAt = now + 5000 * 2 ** (delivery.attempts - 1);
	record.attempts[`delivery:${delivery.matter}`].retryAt = retryAt;
	delivery.retryAt = retryAt;
	record.next.due = Math.min(record.next.due, retryAt);
}

// Called only by the trusted local adapters, never with model-supplied facts.
function change(record, key, action, input, now) {
	if (action === "endDelivery") return endDelivery(record, input, now);
	if (record.delivery?.running && record.delivery.request === input.request &&
		["callback", "account"].includes(action)) throw new Error("Awaiting Omp turn termination");
	if (action === "account") return account(record, input, now);
	if (record.lifecycle !== "active") throw new Error("Obligation is terminal");
	switch (action) {
		case "conversation":
			if (!record.delivery?.running || record.delivery.request !== input.request ||
				record.delivery.conversationAt !== null) throw new Error("Stale conversation admission");
			record.delivery.conversationAt = now;
			break;
		case "checkpoint": record.next = nextStep(input); delete record.poll; break;
		case "consider":
			examination(record, input, now);
			record.next = nextStep(input.next);
			record.poll = input.poll;
			break;
		case "examine": examination(record, input, now); break;
		case "admit": admit(record, input, now); break;
		case "callback": account(record, input, now); break;
		case "action": {
			const kind = choice(input.kind, ["review", "repair", "update", "coordinate", "land"], "action evidence");
			record.actionEvidence = { at: now, kind };
			break;
		}
		case "discharge": {
			if (record.pending.length) throw new Error("Resolve pending requests before discharge");
			const outcomes = key.startsWith("embark:") ? ["coordinated"] : ["merged", "closed"];
			const outcome = choice(input.outcome, outcomes, "completion evidence");
			examination(record, input, now);
			if (input.coverage !== "covered" || input.scope !== input.responsibility) throw new Error("Incomplete completion evidence");
			record.completion = { outcome, at: input.observedAt };
			record.lifecycle = "discharged";
			break;
		}
		case "terminate":
			record.completion = { outcome: "terminated", at: now };
			record.lifecycle = "discharged";
			break;
		default: throw new Error("Unknown obligation operation");
	}
}

function privatePath(path, directory = false) {
	const stat = lstatSync(path, { throwIfNoEntry: false });
	if (!stat) return false;
	if (stat.uid !== process.getuid() || (stat.mode & 0o077) ||
		!(directory ? stat.isDirectory() : stat.isFile() && stat.nlink === 1)) {
		throw new Error("Obligation state must be owner-only");
	}
	return true;
}

function database(directory, readOnly) {
	if (!isAbsolute(directory)) throw new Error("Obligation state needs an absolute path");
	for (let path = directory; ; path = dirname(path)) {
		if (existsSync(join(path, ".git")) || /\/(?:plugins\/cache|\.cache)(?:\/|$)/u.test(path)) {
			throw new Error("Obligation state cannot be inside Git or a cache");
		}
		if (existsSync(path) && realpathSync(path) !== path) throw new Error("Obligation path cannot use links");
		if (path === dirname(path)) break;
	}
	if (!readOnly) mkdirSync(directory, { mode: 0o700, recursive: true });
	if (!privatePath(directory, true)) return;
	const file = join(directory, "obligations.sqlite");
	for (const suffix of ["-journal", "-wal", "-shm"]) privatePath(file + suffix);
	if (!privatePath(file)) {
		if (readOnly) return;
		try { closeSync(openSync(file, "wx", 0o600)); }
		catch (error) {
			if (error.code !== "EEXIST" || !privatePath(file)) throw error;
		}
	}
	const { DatabaseSync } = require("node:sqlite");
	return new DatabaseSync(file, { readOnly });
}

/** Open one Omp-bound agent's obligations; never resolve session routing here. */
export function obligations(agent, now = Date.now, root = process.env.XDG_STATE_HOME || join(homedir(), ".local/state")) {
	if (!/^[a-f0-9]{64}$/u.test(agent)) throw new Error("Missing obligation binding");
	const directory = join(root, "daily-driver", "rmb", agent);
	function store(rawKey, action, input) {
		const key = canonicalKey(rawKey, "key", true);
		const responsibility = choice(input.responsibility, scopes, "responsibility");
		const readOnly = action === "inspect";
		const db = database(directory, readOnly);
		if (!db) return null;
		try {
			db.exec("PRAGMA busy_timeout=2000");
			if (!readOnly) {
				db.exec("BEGIN IMMEDIATE");
				db.exec(`CREATE TABLE IF NOT EXISTS runs (
					work TEXT PRIMARY KEY, revision INTEGER NOT NULL, controls TEXT NOT NULL);
					CREATE TABLE IF NOT EXISTS obligations (
					work TEXT NOT NULL, responsibility TEXT NOT NULL, record TEXT NOT NULL,
					PRIMARY KEY(work, responsibility))`);
			}
			// Opening the private file can precede the first successful DDL commit.
			if (readOnly && !db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='obligations'").get()) return null;
			const row = db.prepare(`SELECT record, revision FROM obligations JOIN runs USING(work)
				WHERE work=? AND responsibility=?`).get(key, responsibility);
			const record = row ? JSON.parse(row.record) : null;
			const time = now();
			if (readOnly || (action === "register" && record)) {
				return record && inspect(agent, key, responsibility, record, time, row.revision);
			}
			const run = db.prepare("SELECT revision, controls FROM runs WHERE work=?").get(key);
			const controls = run ? JSON.parse(run.controls) : { holds: [], recheck: [] };
			const runRevision = (run?.revision ?? 0) + 1;
			const save = (item, state) => {
				state.revision++;
				db.prepare("UPDATE obligations SET record=? WHERE work=? AND responsibility=?")
					.run(JSON.stringify(state), key, item);
			};
			let result = record;
			if (action === "register") {
				if (controls.stoppedAt !== undefined) throw new Error("Run is stopped");
				result = register(input, controls);
				db.prepare("INSERT INTO obligations VALUES (?, ?, ?)").run(key, responsibility, JSON.stringify(result));
			} else {
				if (!record || (action !== "endDelivery" && record.revision !== input.revision)) {
					throw Object.assign(new Error("Missing obligation or stale revision"), { code: "STALE_REVISION" });
				}
				if (["hold", "release", "stop"].includes(action)) {
					if (record.lifecycle !== "active") throw new Error("Obligation is terminal");
					if (input.runRevision !== run.revision) throw new Error("Missing or stale run revision");
					const scope = action === "stop" ? undefined : choice(input.scope, scopes, "scope");
					control(controls, action, scope, time);
					const rows = db.prepare("SELECT responsibility, record FROM obligations WHERE work=?").all(key);
					for (const item of rows) {
						const state = item.responsibility === responsibility ? record : JSON.parse(item.record);
						if (state.lifecycle !== "active") continue;
						control(state, action, scope, time, item.responsibility);
						save(item.responsibility, state);
					}
				} else {
					if (action === "queue") {
						if (!reserve(db, record, input, time)) return null;
					} else change(record, key, action, input, time);
					// A slower wait must not keep presenting old-head or old-base
					// evidence as current after another responsibility sees movement.
					if ((action === "consider" && input.invalidateDependents) || (action === "discharge" && input.siblings)) {
						const rows = db.prepare("SELECT responsibility, record FROM obligations WHERE work=? AND responsibility<>?").all(key, responsibility);
						for (const row of rows) {
							const other = JSON.parse(row.record);
							if (other.lifecycle !== "active") continue;
							if (action === "discharge") {
								const selected = input.siblings.find(item => item.responsibility === row.responsibility);
								if (other.pending.length || selected?.revision !== other.revision) continue;
								change(other, key, action, { ...input, scope: row.responsibility, responsibility: row.responsibility }, time);
								save(row.responsibility, other);
								continue;
							}
							const fact = other.evidence[requiredScope(other, row.responsibility)];
							if (fact?.coverage !== "covered" || input.coverage === "covered" &&
								JSON.stringify(fact.lastSuccess.revision) === JSON.stringify(input.subjectRevision)) continue;
							fact.coverage = "unknown";
							fact.attention = null;
							other.next.due = Math.min(time, other.next.due);
							save(row.responsibility, other);
						}
					}
					save(responsibility, record);
				}
			}
			db.prepare(`INSERT INTO runs VALUES (?, ?, ?) ON CONFLICT(work) DO UPDATE SET
				revision=excluded.revision, controls=excluded.controls`).run(key, runRevision, JSON.stringify(controls));
			db.exec("COMMIT");
			if (action === "queue" && record.delivery?.request !== record.revision) return null;
			return inspect(agent, key, responsibility, result, time, runRevision);
		} finally { db.close(); }
	}

	store.active = () => {
		const db = database(directory, true);
		if (!db) return [];
		try {
			db.exec("PRAGMA busy_timeout=2000");
			if (!db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='obligations'").get()) return [];
			const time = now();
			return db.prepare(`SELECT work, responsibility, record, revision FROM obligations JOIN runs USING(work)
				WHERE json_extract(record, '$.lifecycle') = 'active'`).all().map(row => {
				const record = JSON.parse(row.record);
				const scope = requiredScope(record, row.responsibility);
				return { ...inspect(agent, row.work, row.responsibility, record, time, row.revision), scope };
			});
		} finally { db.close(); }
	};
	return store;
}
