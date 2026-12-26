import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { stat } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { serviceInventory } from "./omp-service-inventory.mjs";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../scripts");
const PR_READ_CONCURRENCY = 3;

// A plugin upgrade can remove this version while its adapter is still loaded.
// Keep the matching standalone helper, never a replacement from another install.
let supervisorSource;
try {
	supervisorSource = readFileSync(resolve(root, "pr-supervisor.py"));
} catch {
	// Only PR observations depend on the helper. Fail closed when requested.
}

function run(stage, command, args, input, protocol = false) {
	return new Promise((resolveResult, reject) => {
		const child = spawn(command, args, { stdio: ["pipe", "pipe", "pipe"] });
		let output = "";
		let timedOut = false, oversized = false, inputError = false;
		child.stdin.on("error", () => { inputError = true; });
		const timeout = setTimeout(() => { timedOut = true; child.kill(); }, 120_000);
		child.stdout.setEncoding("utf8").on("data", chunk => {
			if (!oversized) output += chunk;
			if (output.length > 2_000_000) { oversized = true; output = ""; child.kill(); }
		});
		child.stderr.resume();
		child.on("error", () => { clearTimeout(timeout); reject(new Error(`${stage}: launch failed`)); });
		child.on("close", code => {
			clearTimeout(timeout);
			if (timedOut) return reject(new Error(`${stage}: timed out`));
			if (oversized) return reject(new Error(`${stage}: malformed response`));
			if (inputError && code === 0) return reject(new Error(`${stage}: command failed`));
			if (code !== 0) {
				if (protocol && code === 2) {
					try {
						const result = JSON.parse(output);
						const reasons = new Set(["evidence unavailable", "evidence changed", "invalid evidence"]);
						if (result?.protocol === "daily-driver-pr-watch-error-v1" && reasons.has(result.reason) &&
							Object.keys(result).length === 2) return reject(new Error(`${stage}: ${result.reason}`));
					} catch { /* Never forward unrecognized child output. */ }
				}
				return reject(new Error(`${stage}: command failed`));
			}
			try { resolveResult(JSON.parse(output)); } catch { reject(new Error(`${stage}: malformed response`)); }
		});
		child.stdin.end(Buffer.isBuffer(input) ? input : JSON.stringify(input));
	});
}

function digest(value) { return createHash("sha256").update(JSON.stringify(value)).digest("hex"); }

async function pullRequest(host, repository, number, invoke) {
	if (!supervisorSource) throw new Error("PR snapshot invocation: helper unavailable");
	const snapshot = await invoke("PR snapshot invocation", "python3", ["-I", "-", "watch-observe", "--host", host,
		"--repository", repository, "--number", String(number)], supervisorSource, true);
	if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot) ||
		!["identity", "head", "base", "base_sha", "state", "ci"].every(key => typeof snapshot[key] === "string") ||
		!["currency", "ancestry", "inventory", "metadata"].every(key => Object.hasOwn(snapshot, key)) ||
		!Array.isArray(snapshot.failures) || !Array.isArray(snapshot.feedback)) {
		throw new Error("PR snapshot invocation: malformed response");
	}
	return snapshot;
}

async function services(state, ctx, invoke) {
	if (!state.services.length) return [];
	if (!state.worktree) throw new Error("Service worktree is unavailable");
	const result = await invoke("Omp service inventory invocation", "omp", ["ps", "list", "--json", "--dir", ctx.cwd]);
	const actors = serviceInventory(result);
	return state.services.map(key => {
		const named = actors.filter(actor => (actor?.key ?? actor?.name ?? actor?.unit) === key);
		const matches = named.filter(actor => actor.cwd === state.worktree && actor.owner === ctx.sessionManager.getSessionId());
		const status = matches[0]?.status ?? matches[0]?.state;
		if (matches.length !== 1 || typeof status !== "string" || !status.trim()) {
			if (named.length === 1 && named[0].owner === ctx.sessionManager.getSessionId() &&
				named[0].cwd === ctx.cwd && ctx.cwd !== state.worktree) {
				throw new Error("Service worktree does not match its recorded directory; inspect the owned service and, if safe, relaunch it with the documented literal cd <worktree> form (without --)");
			}
			throw new Error("Service lifecycle is unavailable");
		}
		return { key, status };
	}).sort((a, b) => a.key.localeCompare(b.key));
}

function ownedJobs(state, ctx) {
	const running = ctx.getAsyncJobSnapshot?.()?.running;
	if (!Array.isArray(running)) return null;
	const ids = new Set(running.map(job => typeof job === "string" ? job : job?.id));
	return { running: [...new Set(state.workers.map(worker => worker.jobId).filter(id => ids.has(id)))].sort() };
}

async function workerPullRequests(graph, state, invoke) {
	// Keep undispatched children in the graph, but only probe tracked workers.
	const workers = new Set(state.workers.map(worker => worker.issue));
	const reads = graph.children.filter(child => child.repository === state.repository &&
		workers.has(child.number) && child.pullRequest);
	const prs = new Array(reads.length);
	let next = 0;
	async function collect() {
		try {
			while (next < reads.length) {
				const index = next++;
				const { number: issue, pullRequest: { repository, number } } = reads[index];
				prs[index] = { issue, snapshot: await pullRequest(state.host, repository, number, invoke) };
			}
		} catch (error) {
			next = reads.length;
			throw error;
		}
	}
	const pending = Array.from({ length: Math.min(PR_READ_CONCURRENCY, reads.length) }, collect);
	try {
		await Promise.all(pending);
	} catch (error) {
		// A failed observation must not leave probes running into the next one.
		await Promise.allSettled(pending);
		throw error;
	}
	return prs.sort((a, b) => a.issue - b.issue);
}

/** Collect bounded read-only evidence, including graph items without a running job. */
export async function observeWatch(record, ctx, invoke = run) {
	const state = record.state;
	const serviceStates = await services(state, ctx, invoke);
	if (state.workflow !== "embark") {
		const pr = await pullRequest(state.host, state.repository, state.number, invoke);
		return { workflow: state.workflow, pr, services: serviceStates, jobs: ownedJobs(state, ctx) };
	}
	const helper = resolve(root, "watch-embark-observer.py");
	let graph;
	try {
		graph = await invoke("Epic graph observation", "python3", [helper], {
			host: state.host, repository: state.repository, number: state.number,
			workers: state.workers, services: state.services,
		});
	} catch (error) {
		try {
			await stat(helper);
		} catch (failure) {
			if (failure.code === "ENOENT") {
				throw new Error("Epic graph observation: watch-embark-observer.py is missing from the loaded plugin. " +
					"Resume the same Omp session with the installed plugin, check the watch registration, then observe again. " +
					"Use only the fresh receipt for reconciliation. Native results and direct reads are evidence only.");
			}
		}
		throw error;
	}
	if (!graph || typeof graph !== "object" || !graph.epic || !Array.isArray(graph.children)) throw new Error("Epic graph observation: malformed response");
	const prs = await workerPullRequests(graph, state, invoke);
	return { workflow: "embark", graph, prs, services: serviceStates, jobs: ownedJobs(state, ctx) };
}

/** Hash normalized observation inputs without retaining model-authored free text. */
export function watchInputs(state) {
	return digest({ workflow: state.workflow, host: state.host, repository: state.repository, number: state.number,
		ownerIssue: state.ownerIssue ?? null, branch: state.branch ?? null, worktree: state.worktree ?? null,
		authorityRefs: [...state.authorityRefs].sort(), holds: [...state.holds].sort(),
		workers: state.workers.map(({ issue, jobId, branch, pullRequest }) => ({
			issue, jobId, branch: branch ?? null, pullRequest: pullRequest ?? null,
		})).sort((a, b) => a.issue - b.issue), services: [...state.services].sort() });
}

/** Digest a typed observation before it is persisted in watch metadata. */
export function watchDigest(observation) { return digest(observation); }
