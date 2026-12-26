import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";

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
	return { HOME: homedir(), PATH: process.env.PATH, XDG_STATE_HOME: process.env.XDG_STATE_HOME, XDG_CACHE_HOME: process.env.XDG_CACHE_HOME, ...extra };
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

async function exchange(ctx, operation, signal, timeout, maxBytes) {
	const session = ctx.sessionManager?.getSessionId?.();
	const agent = binding(ctx);
	const executable = executablePath();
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
		const reply = await exchange(ctx, { key: params.key, request }, signal, 5000, 65536);
		if (!(reply.inspection || reply.error)) throw new Error("Invalid rmb protocol response");
		return reply;
	}
	const clean = { ...request };
	delete clean.native;
	let reply = await exchange(ctx, { key: params.key, request: clean }, signal, 30000, 512 * 1024);
	if (Array.isArray(reply.native_sources) && reply.native_sources.length > 0) {
		signal?.throwIfAborted();
		const native = {};
		if (reply.native_sources.includes("jobs")) native.jobs = ctx.getAsyncJobSnapshot?.() ?? null;
		if (reply.native_sources.includes("services")) {
			native.services = await readNativeServices(ctx, signal);
			native.session_id = ctx.sessionManager.getSessionId();
		}
		signal?.throwIfAborted();
		reply = await exchange(ctx, { key: params.key, request: { ...clean, native } }, signal, 30000, 512 * 1024);
	}
	if (!(Array.isArray(reply.evidence) || reply.native_sources || reply.error)) throw new Error("Invalid rmb protocol response");
	return reply;
}
