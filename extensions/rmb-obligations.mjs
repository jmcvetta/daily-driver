import { closeSync, existsSync, lstatSync, mkdirSync, openSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { createRequire } from "node:module";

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

function register(input) {
	if (!Array.isArray(input.authority) || !Array.isArray(input.limits)) throw new Error("Specify obligation authority and limits");
	return {
		revision: 1, lifecycle: "active", next: nextStep(input),
		authority: input.authority.map(value => choice(value, ["observe", "notify", "update-branch", "land"], "authority")),
		limits: input.limits.map(value => choice(value, ["read-only", "draft-only", "no-merge", "no-update", "manual"], "limit")),
		holds: [], recheck: [], coverage: "unknown", blockers: null, lastSuccess: null, failures: [], attention: null,
		ministration: null, delivery: null, actionEvidence: null, pending: [],
	};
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
	return (key, action, input) => {
		const responsibility = choice(input.responsibility, scopes, "responsibility");
		const readOnly = action === "inspect";
		const db = database(directory, readOnly);
		if (!db) return null;
		try {
			db.exec("PRAGMA busy_timeout=2000");
			if (!readOnly) {
				db.exec("BEGIN IMMEDIATE");
				db.exec(`CREATE TABLE IF NOT EXISTS obligations (
					work TEXT NOT NULL, responsibility TEXT NOT NULL, record TEXT NOT NULL,
					PRIMARY KEY(work, responsibility))`);
			}
			const row = db.prepare("SELECT record FROM obligations WHERE work=? AND responsibility=?").get(key, responsibility);
			const record = row ? JSON.parse(row.record) : null;
			const time = now();
			if (readOnly) return record && { agent, key, responsibility, ...record,
				overdue: record.lifecycle === "active" && record.next.due <= time };
			if (action !== "register") throw new Error("Unknown obligation operation");
			const result = record ?? register(input);
			if (!record) db.prepare("INSERT INTO obligations VALUES (?, ?, ?)").run(key, responsibility, JSON.stringify(result));
			db.exec("COMMIT");
			return result;
		} finally { db.close(); }
	};
}
