import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";

const MAX_REQUEST = 65536;
const MAX_EXAMINE_REQUEST = 512 * 1024;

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

function executablePath() {
	const executable = process.env.DAILY_DRIVER_RMB ?? join(homedir(), ".cargo/bin/rmb");
	if (!isAbsolute(executable)) throw new Error("DAILY_DRIVER_RMB must be an absolute executable path");
	return executable;
}

function childEnv() {
	const names = [
		"GH_TOKEN", "GITHUB_TOKEN", "RMB_GITHUB_TOKEN", "GITHUB_API_URL", "RMB_GITHUB_ENDPOINT",
		"RMB_GITHUB_TIMEOUT_MS", "RMB_GITHUB_SCOPE",
	];
	const extra = {};
	for (const name of names) if (process.env[name] !== undefined) extra[name] = process.env[name];
	return {
		HOME: homedir(), PATH: process.env.PATH, XDG_STATE_HOME: process.env.XDG_STATE_HOME,
		XDG_CACHE_HOME: process.env.XDG_CACHE_HOME, RMB_OMP_PID: String(process.pid), ...extra,
	};
}

function spawnRmb(executable, input, timeout, signal) {
	return new Promise((resolve, reject) => {
		const child = execFile(executable, [], {
			timeout, killSignal: "SIGKILL", maxBuffer: 8 * 1024 * 1024,
			env: childEnv(),
		}, (error, stdout) => {
			signal?.removeEventListener("abort", cancel);
			if (signal?.aborted) reject(new Error("Omp agent changed or cancelled rmb request"));
			else if (error) reject(new Error(error.code === "ENOENT" ? "Install rmb with cargo install --locked --path rmb" : "rmb process failed"));
			else resolve(stdout);
		});
		// Terminate a blocked child synchronously on navigation. Wait
		// for process exit, not just an AbortError from the host.
		const cancel = () => child.kill("SIGKILL");
		signal?.addEventListener("abort", cancel, { once: true });
		child.stdin.on("error", cancel);
		child.stdin.end(input);
	});
}

async function exchange(ctx, operation, signal, executable = executablePath(), timeout = 5000, maxBytes = MAX_REQUEST) {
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

// Read-only native CLI for the effective async.maxJobs setting; Rust validates the value.
function readMaxJobs(ctx, signal) {
	return new Promise(resolve => {
		const child = execFile("omp", ["config", "get", "async.maxJobs", "--json"], {
			cwd: ctx.cwd, timeout: 10000, killSignal: "SIGKILL", maxBuffer: 64 * 1024,
		}, (error, stdout) => {
			signal?.removeEventListener("abort", cancel);
			if (signal?.aborted || error) { resolve(null); return; }
			try {
				const value = JSON.parse(stdout)?.value;
				resolve(typeof value === "number" ? value : null);
			} catch { resolve(null); }
		});
		const cancel = () => child.kill("SIGKILL");
		signal?.addEventListener("abort", cancel, { once: true });
	});
}

// Raw native async-result journal details for Rust to match to job ids.
function nativeJobResults(ctx) {
	const manager = ctx.sessionManager;
	const entries = manager.getEntriesView?.() ?? manager.getEntries?.() ?? [];
	if (!Array.isArray(entries)) return [];
	return entries
		.filter(entry => entry?.type === "custom_message" && entry.customType === "async-result" &&
			entry.details !== null && typeof entry.details === "object")
		.map(entry => entry.details)
		.slice(-128);
}

/** Forward one bounded request, returning only to the originating live Omp agent. */
export async function invokeRmb(ctx, params, signal) {
	if (Object.keys(params).some(key => !["action", "key", "request"].includes(key)) || typeof params.request !== "string") {
		throw new Error("Expected only action, key and request");
	}
	let request;
	try { request = JSON.parse(params.request); }
	catch { throw new Error("Invalid rmb request JSON"); }
	const isExamine = request !== null && typeof request === "object" && !Array.isArray(request) && Object.hasOwn(request, "examine");
	if (!isExamine) {
		const reply = await exchange(ctx, { key: params.key, request }, signal);
		if (!(reply.inspection || reply.error)) throw new Error("Invalid rmb protocol response");
		return reply;
	}
	// Caller-supplied native facts are discarded; only adapter-gathered facts are forwarded.
	const clean = { ...request };
	delete clean.native;
	let reply = await exchange(ctx, { key: params.key, request: clean }, signal, executablePath(), 30000, MAX_EXAMINE_REQUEST);
	if (Array.isArray(reply.native_sources) && reply.native_sources.length > 0) {
		signal?.throwIfAborted();
		const native = {};
		if (reply.native_sources.includes("jobs")) {
			native.jobs = ctx.getAsyncJobSnapshot?.() ?? null;
			native.job_results = nativeJobResults(ctx);
			native.max_running = await readMaxJobs(ctx, signal);
		}
		if (reply.native_sources.includes("services")) {
			native.services = await readNativeServices(ctx, signal);
			native.session_id = ctx.sessionManager.getSessionId();
		}
		signal?.throwIfAborted();
		reply = await exchange(ctx, { key: params.key, request: { ...clean, native } }, signal, executablePath(), 30000, MAX_EXAMINE_REQUEST);
	}
	if (!(Array.isArray(reply.evidence) || reply.native_sources || reply.error)) throw new Error("Invalid rmb protocol response");
	return reply;
}

/** Forward native triggers and replace the one live timer with Rust's deadline. */
export function connectRmb(ctx, signal) {
	let timer;
	const executable = executablePath();
	let active;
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
					const reply = await exchange(ctx, { triggers }, signal, executable);
					if (signal.aborted) return;
					if (reply.error) throw new Error(reply.error);
					if (reply.notice) ctx.ui?.notify?.(reply.notice, "warning");
					if (pending.length || reply.deadline === null) continue;
					if (!Number.isFinite(reply.deadline)) throw new Error("Invalid rmb deadline");
					// Native timers use a signed 32-bit millisecond delay.
					const delay = Math.min(2_147_483_647, Math.max(0, reply.deadline - Date.now()));
					const id = ctx.setTimeout(() => {
						if (timer === id) return trigger();
					}, delay);
					timer = id;
				} catch (error) {
					if (!signal.aborted) ctx.ui?.notify?.(`Remembrancer unavailable: ${error.message}`, "error");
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
