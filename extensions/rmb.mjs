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

/** Forward one bounded request, returning only to the originating live Omp agent. */
export async function invokeRmb(ctx, params, signal) {
	if (Object.keys(params).some(key => !["action", "key", "request"].includes(key)) || typeof params.request !== "string") {
		throw new Error("Expected only action, key and request");
	}
	const session = ctx.sessionManager?.getSessionId?.();
	const agent = binding(ctx);
	const executable = process.env.DAILY_DRIVER_RMB ?? join(homedir(), ".cargo/bin/rmb");
	if (!isAbsolute(executable)) throw new Error("DAILY_DRIVER_RMB must be an absolute executable path");
	let request;
	try { request = JSON.parse(params.request); }
	catch { throw new Error("Invalid rmb request JSON"); }
	const input = JSON.stringify({ version: 1, agent, key: params.key, request });
	if (Buffer.byteLength(input) > 65536) throw new Error("Oversized rmb request");
	signal?.throwIfAborted();
	const raw = await new Promise((resolve, reject) => {
		const child = execFile(executable, [], {
			timeout: 5000, killSignal: "SIGKILL", maxBuffer: 256 * 1024,
			env: { HOME: homedir(), XDG_STATE_HOME: process.env.XDG_STATE_HOME, XDG_CACHE_HOME: process.env.XDG_CACHE_HOME },
		}, (error, stdout) => {
			signal?.removeEventListener("abort", cancel);
			if (signal?.aborted) reject(new Error("Omp agent changed or cancelled rmb request"));
			else if (error) reject(new Error(error.code === "ENOENT" ? "Install rmb with cargo install --locked --path rmb" : "rmb process failed"));
			else resolve(stdout);
		});
		// Terminate a blocked SQLite writer synchronously on navigation. Wait
		// for process exit, not just an AbortError from the host.
		const cancel = () => child.kill("SIGKILL");
		signal?.addEventListener("abort", cancel, { once: true });
		child.stdin.on("error", cancel);
		child.stdin.end(input);
	});
	if (signal?.aborted || ctx.sessionManager.getSessionId() !== session || binding(ctx).lineage !== agent.lineage) {
		throw new Error("Omp agent changed during rmb request");
	}
	let reply;
	try { reply = JSON.parse(raw); }
	catch { throw new Error("Invalid rmb response JSON"); }
	if (reply?.version !== 1 || !(reply.inspection || reply.error)) throw new Error("Invalid rmb protocol response");
	return reply;
}
