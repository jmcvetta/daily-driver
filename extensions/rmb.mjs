import { execFile, spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { realpath } from "node:fs/promises";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";
import { promisify } from "node:util";
import { serviceInventory } from "./omp-service-inventory.mjs";
import { RmbAvailabilityError, createRmbAvailability } from "./rmb-install.mjs"

const MAX_REQUEST = 65536;
const MAX_EXAMINE_REQUEST = 512 * 1024;
const MAX_RMB_OUTPUT = 8 * 1024 * 1024;
const execFileAsync = promisify(execFile);
const POSIX = process.platform !== "win32";
const RMB_CANCELLED = "Omp agent changed or cancelled rmb request";
const RMB_MISSING = "Install rmb or upgrade it with the documented Daily Driver Omp setup entry point";
const RMB_FAILED = "rmb process failed";

// Omp gives unrelated main agents the same id. A native fork preserves the
// original journal entries, not the session id. Use metadata only: no text,
// session path, prompt, model-supplied owner or mutable session title.
function binding(ctx) {
	const manager = ctx.sessionManager;
	const { kind, id, parentId } = ctx.agent ?? {};
	if (!manager?.getSessionId?.() || !manager.getSessionFile?.() || !id ||
		!(kind === "main" && !parentId || kind === "sub" && parentId)) {
		throw new Error("Missing native Omp agent binding");
	}
	const entries = manager.getEntriesView?.() ?? manager.getEntries();
	const origin = [];
	for (let i = 0; i < 3; i++) {
		const entry = entries[i];
		if (!entry?.id || !entry.timestamp) throw new Error("Incomplete native Omp journal binding");
		origin.push([entry.id, entry.timestamp]);
	}
	const lineage = createHash("sha256").update(JSON.stringify([kind, id, parentId, origin])).digest("hex");
	return { role: kind, lineage };
}

function childEnv() {
	const names = [
		"GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN", "GITHUB_API_URL", "RMB_GITHUB_ENDPOINT",
		"RMB_GITHUB_TIMEOUT_MS", "RMB_GITHUB_SCOPE",
		"GITHUB_ORG_CREDENTIAL_URL", "GITHUB_PERSONAL_CREDENTIAL_URL",
	];
	const extra = {};
	for (const name of names) if (process.env[name] !== undefined) extra[name] = process.env[name];
	return {
		HOME: homedir(), PATH: process.env.PATH, XDG_STATE_HOME: process.env.XDG_STATE_HOME,
		XDG_CACHE_HOME: process.env.XDG_CACHE_HOME, XDG_CONFIG_HOME: process.env.XDG_CONFIG_HOME,
		GH_CONFIG_DIR: process.env.GH_CONFIG_DIR, RMB_OMP_PID: String(process.pid), ...extra,
	};
}

async function readyRmb(ctx, signal, availability = createRmbAvailability()) {
	try {
		return await availability.waitForAvailability(signal);
	} catch (error) {
		availability.reportUnavailable(ctx, error);
		throw error;
	}
}

function reportExchangeFailure(availability, ctx, error) {
	if (error instanceof RmbAvailabilityError) availability.reportUnavailable(ctx, error);
	else ctx.ui?.notify?.(`Remembrancer: ${error.message}`, "error");
}

// Kill the exchange's whole process group so a blocked native or broker
// child cannot outlive navigation, timeout or a completed exchange.
function killRmbGroup(pid) {
	if (!pid) return;
	if (POSIX) {
		try {
			process.kill(-pid, "SIGKILL");
			return;
		} catch (error) {
			if (error?.code === "ESRCH") return;
		}
	}
	try { process.kill(pid, "SIGKILL"); } catch { /* Already exited. */ }
}

function spawnRmb(executable, input, timeout, signal) {
	return new Promise((resolve, reject) => {
		if (signal?.aborted) {
			reject(new Error(RMB_CANCELLED));
			return;
		}
		let child;
		try {
			child = spawn(executable, [], {
				// POSIX starts rmb as the leader of its own process group so
				// abort and timeout can terminate the broker and its children.
				detached: POSIX, env: childEnv(), stdio: ["pipe", "pipe", "ignore"],
			});
		} catch {
			reject(new Error(RMB_FAILED));
			return;
		}
		const chunks = [];
		let bytes = 0, settled = false, overflow = false, timedOut = false, timer;
		const cancel = () => killRmbGroup(child.pid);
		const finish = error => {
			if (settled) return;
			settled = true;
			if (timer !== undefined) { clearTimeout(timer); timer = undefined; }
			signal?.removeEventListener("abort", cancel);
			killRmbGroup(child.pid);
			if (error) reject(error);
			else resolve(Buffer.concat(chunks).toString("utf8"));
		};
		signal?.addEventListener("abort", cancel, { once: true });
		if (signal?.aborted) cancel();
		if (Number.isFinite(timeout) && timeout > 0) {
			timer = setTimeout(() => {
				timedOut = true;
				killRmbGroup(child.pid);
			}, timeout);
		}
		child.stdout.on("data", chunk => {
			if (settled || overflow) return;
			bytes += chunk.length;
			if (bytes > MAX_RMB_OUTPUT) {
				overflow = true;
				killRmbGroup(child.pid);
				return;
			}
			chunks.push(chunk);
		});
		child.stdout.on("error", cancel);
		child.stdin.on("error", cancel);
		child.stdin.end(input);
		child.on("exit", () => {
			if (timer !== undefined) { clearTimeout(timer); timer = undefined; }
			// A completed exchange leaves no descendant in its process group.
			killRmbGroup(child.pid);
		});
		child.on("error", error => {
			if (signal?.aborted) finish(new Error(RMB_CANCELLED));
			else if (error?.code === "ENOENT") finish(new Error(RMB_MISSING));
			else finish(new Error(RMB_FAILED));
		});
		child.on("close", (code, exitSignal) => {
			if (settled) return;
			if (signal?.aborted) return finish(new Error(RMB_CANCELLED));
			if (overflow || timedOut || code !== 0 || exitSignal) return finish(new Error(RMB_FAILED));
			finish();
		});
	});
}

async function exchange(ctx, operation, signal, executable, timeout = 5000, maxBytes = MAX_REQUEST, availability = createRmbAvailability()) {
	executable ??= await readyRmb(ctx, signal, availability);
	const session = ctx.sessionManager?.getSessionId?.();
	const agent = binding(ctx);
	if (!isAbsolute(executable)) throw new Error("DAILY_DRIVER_RMB must be an absolute executable path");
	const input = JSON.stringify({ version: 1, agent, ...operation });
	if (Buffer.byteLength(input) > maxBytes) throw new Error("Oversized rmb request");
	signal?.throwIfAborted();
	const raw = await spawnRmb(executable, input, timeout, signal);
	if (signal?.aborted || ctx.sessionManager.getSessionId() !== session || binding(ctx).lineage !== agent.lineage) {
		throw new Error("Omp agent changed during rmb request");
	}
	let reply;
	try { reply = JSON.parse(raw); }
	catch { throw new Error("Invalid rmb response JSON"); }
	if (reply?.version !== 1) throw new Error("Invalid rmb protocol response");
	return reply;
}

// Fixed native Omp service inventory CLI. Rust validates completeness and matches names.
function readNativeServices(ctx, signal) {
	return new Promise(resolve => {
		const child = execFile("omp", ["ps", "list", "--json", "--dir", ctx.cwd], {
			timeout: 15000, killSignal: "SIGKILL", maxBuffer: 4 * 1024 * 1024,
		}, (error, stdout) => {
			signal?.removeEventListener("abort", cancel);
			if (signal?.aborted || error) { resolve(null); return; }
			try { resolve(JSON.parse(stdout)); } catch { resolve(null); }
		});
		const cancel = () => child.kill("SIGKILL");
		signal?.addEventListener("abort", cancel, { once: true });
	});
}

/** Read the native Omp service inventory, rejecting an unavailable listing. */
export async function collectRmbServices(ctx, signal) {
	const result = await readNativeServices(ctx, signal);
	if (signal?.aborted) throw new Error("Omp service inventory was cancelled");
	if (result === null) throw new Error("Native Omp service inventory is unavailable");
	return serviceInventory(result);
}

// Native AsyncJobManager via bundled AgentRegistry: only owner-visible jobs and
// native capacity evidence, never reconstructed from job lists.
function nativeJobBundle(api, ctx, jobIds) {
	const sid = ctx.sessionManager?.getSessionId?.();
	if (typeof sid !== "string" || !sid) return null;
	const refs = api?.pi?.AgentRegistry?.global?.()?.list?.() ?? [];
	const session = refs.map(ref => ref.session).find(s =>
		s && typeof s.inspectAsyncJob === "function" &&
		(s.getSessionId?.() === sid || s.sessionManager?.getSessionId?.() === sid));
	if (!session || !session.asyncJobManager) return null;
	const manager = session.asyncJobManager;
	const managerJobs = jobIds.map(id => {
		// Native owner/session check first: an invisible job never touches getJob or resultText.
		if (!session.inspectAsyncJob(id)) return { id, found: false };
		const job = manager.getJob(id);
		if (!job) return { id, found: false };
		// Only the registry heartbeat and owned work count, not time since dispatch.
		// A revived agent may have a different job ID from its registry ID.
		const agentId = job.agentId ?? id;
		const ref = job.type === "task" && job.status === "running" && refs.find(r =>
			r.id === agentId && r.status === "running" &&
			(r.history?.rootSessionId === sid || (session.instanceKey && r.ownerKey === session.instanceKey)));
		const owned = ref && manager.getRunningJobs?.({ ownerId: agentId });
		return {
			id, found: true, status: job.status, startTime: job.startTime,
			lastActivity: ref && Number.isSafeInteger(ref.lastActivity) ? ref.lastActivity : null,
			hasRunningJobs: Array.isArray(owned) ? owned.length > 0 : null,
			endTime: job.endTime ?? null, agentId: job.agentId ?? null, ownerId: job.ownerId ?? null,
			type: job.type ?? null, label: job.label ?? null,
			resultText: typeof job.resultText === "string" ? job.resultText : null,
			errorText: typeof job.errorText === "string" ? job.errorText : null,
		};
	});
	const slots = manager.availableSlots;
	const value = typeof slots === "function" ? slots.call(manager) : slots;
	if (Number.isSafeInteger(value) && value >= 0) {
		return { manager_jobs: managerJobs, available_slots: value };
	}
	if (value == null) {
		const capacity = manager.atCapacity;
		const atCapacity = typeof capacity === "function" ? capacity.call(manager) : capacity;
		if (typeof atCapacity === "boolean") return { manager_jobs: managerJobs, at_capacity: atCapacity };
	}
	return { manager_jobs: managerJobs, available_slots: null };
}

// This native routing marker carries no obligation, subject or decision. Write
// before registration: a lost response must not reopen the legacy route.
const ROUTE = "daily-driver:rmb-route";
const registrations = new WeakMap();

function beginRegistration(ctx) {
	const manager = ctx.sessionManager;
	let pending = registrations.get(manager);
	if (!pending) {
		pending = new Set();
		registrations.set(manager, pending);
	}
	let finish;
	const done = new Promise(resolve => { finish = resolve; });
	pending.add(done);
	return () => { pending.delete(done); finish(); };
}

async function waitForRegistrations(ctx) {
	const pending = registrations.get(ctx.sessionManager);
	while (pending?.size) await Promise.all([...pending]);
}
function usesRmb(ctx) {
	const manager = ctx.sessionManager;
	const entries = manager?.getEntriesView?.() ?? manager?.getEntries?.();
	if (!entries) throw new Error("Missing native Omp journal");
	return entries.some(entry => entry.type === "custom" && entry.customType === ROUTE);
}

/**
 * Forward a native cutover snapshot under the caller's retirement fence.
 * Not a tool action or a startup hook. The host must retain the fence through
 * this call and provide the original binding, not the requesting agent's claim.
 */
export async function migrateRmb(ctx, api, snapshot, signal, availability = createRmbAvailability()) {
	const executable = await readyRmb(ctx, signal, availability);
	const manager = ctx.sessionManager;
	const session = manager.getSessionId();
	const agent = binding(ctx);
	const { key, common, owner, phase } = snapshot;
	if (phase?.activate && (manager.isOwnedElsewhere?.() !== false || !ctx.isIdle() || ctx.hasPendingMessages())) {
		throw new Error("Exclusive native Omp admission is unavailable");
	}
	if (phase?.activate || phase?.["import-stopped"]) {
		if (!usesRmb(ctx)) await api.appendEntry(ROUTE, { version: 1 });
		if (signal?.aborted || manager.getSessionId() !== session || binding(ctx).lineage !== agent.lineage || !usesRmb(ctx)) {
			throw new Error("Native Omp route changed during handoff");
		}
	}
	const entries = manager.getEntriesView?.() ?? manager.getEntries();
	const branch = new Set(manager.getBranch().map(entry => entry.id));
	const journal = [];
	const off_branch = [];
	for (const entry of entries) {
		if (entry.type !== "custom" || entry.customType !== "daily-driver-watch") continue;
		(branch.has(entry.id) ? journal : off_branch).push(entry.data);
	}
	const source = {
		key, common, owner, session, journal, off_branch,
		native_id: ctx.agent.id, parent: ctx.agent.parentId,
		supervisor: process.env.DAILY_DRIVER_PR_SUPERVISOR || null,
	};
	return exchange(ctx, { migration: { source, phase } }, signal, executable, 5000, MAX_EXAMINE_REQUEST, availability);
}

async function legacyServiceEvidence(ctx, key, registration, common, signal, readServices) {
	const branch = ctx.sessionManager.getBranch?.();
	if (!Array.isArray(branch)) throw new Error("The native journal branch is unavailable");
	const rows = branch.filter(entry => entry.type === "custom" && entry.customType === "daily-driver-watch" &&
		entry.data?.key === key && entry.data?.registrationId === registration).map(entry => entry.data);
	const worktree = [...rows].reverse().find(row => typeof row.state?.worktree === "string")?.state.worktree;
	if (!worktree) throw new Error("The legacy worktree is unavailable");
	const { stdout } = await execFileAsync("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], {
		cwd: worktree, signal, timeout: 5000,
	});
	if (await realpath(stdout.trim()) !== common) throw new Error("The legacy worktree belongs to a different Git repository");
	const inventory = await readServices({ ...ctx, cwd: worktree }, signal);
	signal.throwIfAborted();
	return serviceInventory(inventory).map(actor => ({
		name: actor?.key ?? actor?.name ?? actor?.unit ?? null,
		cwd: actor?.cwd ?? null,
		owner: actor?.owner ?? null,
		state: actor?.status ?? actor?.state ?? null,
	}));
}

/** Reserve and migrate only legacy registrations with verified native retirement evidence. */
export async function inspectLegacyRmb(ctx, api, entries, signal, {
	readServices = readNativeServices,
	availability = createRmbAvailability(),
} = {}) {
	try {
		const keys = new Map();
		for (const entry of entries) {
			const { key, registrationId } = entry.data ?? {};
			if (typeof key !== "string" || typeof registrationId !== "string") throw new Error("A legacy journal entry has no identifiable registration");
			const run = key.includes(":run:") ? key : `${key}:run:${registrationId}`;
			keys.set(run, { key, registrationId });
		}
		const { stdout } = await execFileAsync("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], {
			cwd: ctx.cwd, signal, timeout: 5000,
		});
		const common = await realpath(stdout.trim());
		const owner = binding(ctx);
		const migrations = [];
		for (const [run, source] of keys) {
			const snapshot = { common, owner, key: source.key };
			const reserved = await migrateRmb(ctx, api, { ...snapshot, key: run, phase: "reserved" }, signal, availability);
			if (reserved.error) throw new Error(reserved.error);
			if (["imported", "stopped"].includes(reserved.migration?.status)) {
				migrations.push({ key: run, status: reserved.migration.status });
				continue;
			}
			const inspected = await migrateRmb(ctx, api, { ...snapshot, phase: "inspect" }, signal, availability);
			if (inspected.error) throw new Error(inspected.error);
			let result = inspected.migration;
			if (result?.status === "source" || result?.status === "changed") {
				const phase = result.status === "source" ? "prepare" : { refresh: { receipt: result.reserved_receipt } };
				const prepared = await migrateRmb(ctx, api, { ...snapshot, phase }, signal, availability);
				if (prepared.error) throw new Error(prepared.error);
				result = prepared.migration;
			}
			if (["imported", "stopped"].includes(result?.status)) {
				migrations.push({ key: run, status: result.status });
				continue;
			}
			if (result?.status !== "prepared" || !result.receipt) {
				migrations.push({ key: run, status: result?.status ?? "blocked", recovery: result?.recovery });
				continue;
			}
			try {
				const services = await legacyServiceEvidence(ctx, source.key, source.registrationId, common, signal, readServices);
				const pending = ctx.hasPendingMessages?.();
				const queue = pending === false ? "empty" : pending === true ? "pending" : "unknown";
				const phase = { "import-stopped": { receipt: result.receipt, services, queue } };
				const imported = await migrateRmb(ctx, api, { ...snapshot, phase }, signal, availability);
				if (imported.error) throw new Error(imported.error);
				const state = imported.migration;
				migrations.push(["imported", "stopped"].includes(state?.status)
					? { key: run, status: state.status }
					: { key: run, status: "prepared", recovery: state?.recovery ?? result.recovery ??
						"Native stopped-import evidence is incomplete; retain the reservation." });
			} catch (error) {
				if (signal.aborted) throw error;
				migrations.push({ key: run, status: "prepared", recovery: error.message });
			}
		}
		if (migrations.every(item => ["imported", "stopped", "prepared"].includes(item.status))) {
			const pending = migrations.some(item => item.status === "prepared");
			return { ready: true, migrations, ...(pending ? {
				warning: "Legacy subjects remain fenced pending the listed recovery evidence; do not transfer a live owner.",
			} : {}) };
		}
		return { ready: false, migrations, error: "Legacy migration could not reserve every subject. Inspect the listed recovery evidence; never transfer a live owner." };
	} catch (error) {
		if (signal?.aborted) throw error;
		return { ready: false, error: `Cannot verify legacy migration: ${error.message}. Keep the old scheduler retired and inspect its source state before resuming.` };
	}
}

/** Register an owned run after fencing this native journal to Rust. */
export async function registerOwnedRmb(ctx, api, ownerRegister, signal, availability = createRmbAvailability()) {
	const agent = binding(ctx);
	const session = ctx.sessionManager.getSessionId();
	const finish = beginRegistration(ctx);
	try {
		signal?.throwIfAborted();
		if (!usesRmb(ctx)) await api.appendEntry(ROUTE, { version: 1 });
		if (signal?.aborted || ctx.sessionManager.getSessionId() !== session || binding(ctx).lineage !== agent.lineage || !usesRmb(ctx)) {
			throw new Error("Native Omp route changed during registration");
		}
		return await invokeRmbNative(ctx, { owner_register: ownerRegister }, signal, availability);
	} finally {
		finish();
	}
}

/** Forward an adapter-owned native operation with the current authenticated binding. */
export async function invokeRmbNative(ctx, operation, signal, availability = createRmbAvailability()) {
	const reply = await exchange(ctx, operation, signal, undefined, 5000, MAX_REQUEST, availability);
	if (reply.error) throw new Error([reply.error, reply.guidance].filter(Boolean).join(" "));
	return reply;
}

/** Forward one bounded request, returning only to the originating live Omp agent. */
export async function invokeRmb(ctx, params, signal, api, availability = createRmbAvailability()) {
	if (Object.keys(params).some(key => !["action", "key", "request"].includes(key)) || typeof params.request !== "string") {
		throw new Error("Expected only action, key and request");
	}
	let request;
	try { request = JSON.parse(params.request); }
	catch { throw new Error("Invalid rmb request JSON"); }
	const isExamine = request !== null && typeof request === "object" && !Array.isArray(request) && Object.hasOwn(request, "examine");
	if (!isExamine) {
		const finish = request?.command?.op === "register" ? beginRegistration(ctx) : undefined;
		try {
			if (finish && !usesRmb(ctx)) {
				const agent = binding(ctx);
				signal?.throwIfAborted();
				await api.appendEntry(ROUTE, { version: 1 });
				if (binding(ctx).lineage !== agent.lineage || !usesRmb(ctx)) throw new Error("Missing native rmb route");
			}
			const executable = await readyRmb(ctx, signal, availability);
			const reply = await exchange(ctx, { key: params.key, request }, signal, executable, 5000, MAX_REQUEST, availability);
			if (!(reply.inspection || reply.error || Array.isArray(reply.epic_runs))) throw new Error("Invalid rmb protocol response");
			return reply;
		} finally {
			finish?.();
		}
	}
	const executable = await readyRmb(ctx, signal, availability);
	// Caller-supplied native facts are discarded; only adapter-gathered facts are forwarded.
	const clean = { ...request };
	delete clean.native;
	let reply = await exchange(ctx, { key: params.key, request: clean }, signal, undefined, 30000, MAX_EXAMINE_REQUEST, availability);
	if (Array.isArray(reply.native_sources) && reply.native_sources.length > 0) {
		signal?.throwIfAborted();
		const native = {};
		if (reply.native_sources.includes("jobs")) {
			native.jobs = nativeJobBundle(api, ctx, Array.isArray(reply.worker_job_ids) ? reply.worker_job_ids : []);
		}
		if (reply.native_sources.includes("services")) {
			native.services = await readNativeServices(ctx, signal);
			native.session_id = ctx.sessionManager.getSessionId();
		}
		signal?.throwIfAborted();
		reply = await exchange(ctx, { key: params.key, request: { ...clean, native } }, signal, executable, 30000, MAX_EXAMINE_REQUEST, availability);
	}
	if (!(Array.isArray(reply.evidence) || reply.native_sources || reply.error)) throw new Error("Invalid rmb protocol response");
	return reply;
}

const REMEMBRANCE = "daily-driver:rmb";
const OBSERVATION = "daily-driver:rmb-native";
const isRemembrance = message => message?.role === "custom" && message.customType === REMEMBRANCE;

// Use only the bound Omp instance. No address, asserted agent, or session
// selector crosses this interface. Unknown native ownership fails closed.
function unavailable(ctx) {
	return ctx.sessionManager.isOwnedElsewhere?.() !== false || ctx.hasPendingMessages();
}

async function deliver(send, ctx, signal, ticket, availability) {
	const observation = { event: "dispatch", pending: unavailable(ctx) };
	const reply = await exchange(ctx, { ticket, observation }, signal, undefined, 5000, MAX_REQUEST, availability);
	if (reply.error) throw new Error(reply.error);
	if (!reply.text) return false;
	if (signal.aborted) return false;
	if (unavailable(ctx)) {
		await exchange(ctx, { ticket, observation: { event: "refused" } }, signal, undefined, 5000, MAX_REQUEST, availability);
		return false;
	}
	// Submission returns void. Never use it as evidence of admission.
	send(signal, ticket, reply.text);
	return true;
}

/** Forward native conversation and terminal events in order, including cancellation. */
export function installIntonation(pi, lifetime, refresh, availability = createRmbAvailability()) {
	let events;
	// Omp can include historical custom messages in agent_end, even on a
	// fork. Correlate callbacks only with this live send, never a replay.
	let callback;
	function correlated(message) {
		return callback && callback.signal === lifetime() && isRemembrance(message) &&
			message.details?.callback === callback.id;
	}
	function current(message) {
		return correlated(message) && !callback.signal.aborted;
	}
	async function journal(ticket, observation) {
		await pi.appendEntry(OBSERVATION, { ticket, observation });
	}
	function forward(ctx, ticket, observation) {
		const signal = lifetime();
		// Keep native evidence if Omp shuts down before the Rust exchange
		// finishes. Custom entries never become conversation messages.
		const pending = Promise.all([events, journal(ticket, observation)]).then(async () => {
			if (signal.aborted) return;
			const reply = await exchange(ctx, { ticket, observation }, signal, undefined, 5000, MAX_REQUEST, availability);
			if (reply.error) throw new Error(reply.error);
			if (observation.event !== "admission" && !signal.aborted) await refresh();
		}).catch(error => {
			if (!signal.aborted) reportExchangeFailure(availability, ctx, error);
		}).finally(() => {
			if (events === pending) events = undefined;
		});
		events = pending;
		return pending;
	}
	pi.on("message_start", ({ message }, ctx) => {
		if (current(message)) return forward(ctx, message.details.ticket, { event: "admission" });
	});
	pi.on("agent_end", (event, ctx) => {
		if (event.willContinue || event.isTerminal === false) return;
		const reason = event.messages?.at(-1)?.stopReason;
		for (const message of event.messages ?? []) {
			// Shutdown can cancel this lifetime before its final callback.
			// Navigation replaces it, so never journal into the next session.
			if (correlated(message)) {
				callback = undefined;
				return forward(ctx, message.details.ticket, { event: "terminal", reason });
			}
		}
		if (!lifetime().aborted) return refresh();
	});
	async function includeCurrent(ctx, message, signal) {
		if (!current(message)) return false;
		const ticket = message.details.ticket;
		const reply = await exchange(ctx, { context: ticket }, signal, undefined, 5000, MAX_REQUEST, availability);
		if (reply.error) throw new Error(reply.error);
		if (reply.refuse && current(message)) {
			callback = undefined;
			await forward(ctx, ticket, { event: "refused" });
		}
		return reply.include === true;
	}
	pi.on("context", async ({ messages }, ctx) => {
		const signal = lifetime();
		let filtered;
		for (const [i, message] of messages.entries()) {
			if (isRemembrance(message)) {
				let include = false;
				try {
					include = await includeCurrent(ctx, message, signal);
				} catch (error) {
					if (!signal.aborted) reportExchangeFailure(availability, ctx, error);
				}
				if (!include) {
					filtered ??= messages.slice(0, i);
					continue;
				}
			}
			filtered?.push(message);
		}
		if (filtered) return { messages: filtered };
	});
	return (signal, ticket, content) => {
		callback = { signal, id: randomUUID() };
		pi.sendMessage({ customType: REMEMBRANCE, content, details: { ticket, callback: callback.id }, display: true },
			{ deliverAs: "followUp", triggerTurn: true });
	};
}

// Omp may restore a fork containing old native observations. Forward the
// latest admission and outcome; Rust matches them to its active reservation.
async function journalEvidence(ctx, signal, executable, availability) {
	const manager = ctx.sessionManager;
	const entries = manager.getEntriesView?.() ?? manager.getEntries();
	const native = entry => entry.type === "custom" && entry.customType === OBSERVATION;
	const admission = entries.findLast(entry => native(entry) && entry.data.observation.event === "admission");
	const outcome = entries.findLast(entry => native(entry) && entry.data.observation.event !== "admission");
	for (const entry of [admission, outcome]) {
		if (!entry) continue;
		const { ticket, observation } = entry.data;
		const reply = await exchange(ctx, { journal: ticket, observation }, signal, executable, 5000, MAX_REQUEST, availability);
		if (reply.error) throw new Error(reply.error);
	}
}

/** Display a verified update only on the native UI, never the session journal. */
export async function displayOperatorNotice(ctx, text) {
	if (!ctx.ui?.notify) return "unavailable";
	try {
		await ctx.ui.notify(text, "info");
		return "submitted";
	} catch {
		return "failed";
	}
}

/** Forward native triggers and replace the one live timer with Rust's deadline. */
export function connectRmb(ctx, signal, send, api, availability = createRmbAvailability()) {
	let timer;
	let executable;
	let active;
	let reportedGap;
	const pending = [];
	// Reserve the fixed version, native role, 64-byte lineage and array
	// delimiters. Count each frame's UTF-8 bytes including its separator.
	const capacity = MAX_REQUEST - 256;
	let remaining = 0;
	function enqueue(frame) {
		const bytes = Buffer.byteLength(JSON.stringify(frame)) + 1;
		if (bytes > capacity) throw new Error("Oversized rmb event");
		if (!pending.length || bytes > remaining) {
			pending.push([]);
			remaining = capacity;
		}
		pending.at(-1).push(frame);
		remaining -= bytes;
	}
	function clear() {
		if (timer !== undefined) ctx.clearTimer(timer);
		timer = undefined;
	}
	signal.addEventListener("abort", clear, { once: true });
	async function drain() {
		try {
			while (pending.length && !signal.aborted) {
				// Forward arrivals together. Only Rust interprets or combines them.
				const triggers = pending.shift();
				try {
					executable ??= await readyRmb(ctx, signal, availability);
					await waitForRegistrations(ctx);
					if (signal.aborted) return;
					if (triggers.some(t => t.resume)) await journalEvidence(ctx, signal, executable, availability);
					if (unavailable(ctx)) triggers[0] = { ...triggers[0], pending: true };
					let reply = await exchange(ctx, { triggers, routed: usesRmb(ctx) }, signal, executable, 120000, MAX_EXAMINE_REQUEST, availability);
					if (signal.aborted) return;
					if (Array.isArray(reply.native_sources) && reply.native_sources.length > 0) {
						// Rust requested native worker/capacity evidence for due epic work.
						// Rust still owns coverage and scheduling decisions after pass two.
						signal?.throwIfAborted();
						const native = {};
						if (reply.native_sources.includes("jobs")) {
							native.jobs = nativeJobBundle(api, ctx, Array.isArray(reply.worker_job_ids) ? reply.worker_job_ids : []);
						}
						if (reply.native_sources.includes("services")) {
							native.services = await readNativeServices(ctx, signal);
							native.session_id = ctx.sessionManager.getSessionId();
						}
						signal?.throwIfAborted();
						reply = await exchange(ctx, { triggers, routed: usesRmb(ctx), native }, signal, executable, 120000, MAX_EXAMINE_REQUEST, availability);
						if (signal.aborted) return;
					}
					if (reply.error) throw new Error(reply.error);
					reportedGap = undefined;
					for (const { text, run, request, revision } of reply.operator_notices ?? []) {
						if (signal.aborted) return;
						const display = await displayOperatorNotice(ctx, text);
						// A lost UI report has no delivery or scheduling consequence.
						await exchange(ctx, { run, request, revision, display }, signal, executable, 5000, MAX_REQUEST, availability).catch(() => {});
					}
					if (reply.notice) ctx.ui?.notify?.(reply.notice, "warning");
					for (const ticket of reply.tickets ?? []) {
						if (!await deliver(send, ctx, signal, ticket, availability)) enqueue({});
					}
					if (pending.length || reply.deadline === null) continue;
					if (!Number.isFinite(reply.deadline)) throw new Error("Invalid rmb deadline");
					// Native timers use a signed 32-bit millisecond delay.
					const delay = Math.min(2_147_483_647, Math.max(0, reply.deadline - Date.now()));
					const id = ctx.setTimeout(() => {
						if (timer === id) return trigger();
					}, delay);
					timer = id;
				} catch (error) {
					if (!signal.aborted) {
						if (error instanceof RmbAvailabilityError) availability.reportUnavailable(ctx, error);
						else if (reportedGap !== error.message) {
							reportedGap = error.message;
							ctx.ui?.notify?.(`Remembrancer unavailable: ${error.message}`, "error");
						}
					}
				}
			}
		} finally {
			active = undefined;
		}
	}
	function trigger(event = {}) {
		if (signal.aborted) return;
		if (event.hints?.length) {
			const { hints, ...header } = event;
			enqueue({ ...header, hints: [hints[0]] });
			for (let i = 1; i < hints.length; i++) enqueue({ hints: [hints[i]] });
		} else {
			enqueue(event);
		}
		clear();
		active ??= drain();
		return active;
	}
	return trigger;
}
