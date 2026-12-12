import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { serviceInventory } from "./omp-service-inventory.mjs";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../scripts");

function run(stage, command, args, input, protocol = false) {
	return new Promise((resolveResult, reject) => {
		const child = spawn(command, args, { stdio: ["pipe", "pipe", "pipe"] });
		let output = "";
		let timedOut = false, oversized = false;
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
		child.stdin.end(input === undefined ? undefined : JSON.stringify(input));
	});
}

function digest(value) { return createHash("sha256").update(JSON.stringify(value)).digest("hex"); }

async function pullRequest(host, repository, number) {
	const snapshot = await run("PR snapshot invocation", "python3", [resolve(root, "pr-supervisor.py"), "watch-observe", "--host", host,
		"--repository", repository, "--number", String(number)], undefined, true);
	if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot) ||
		!["identity", "head", "base", "base_sha", "state", "ci"].every(key => typeof snapshot[key] === "string") ||
		!["currency", "ancestry", "inventory", "metadata"].every(key => Object.hasOwn(snapshot, key)) ||
		!Array.isArray(snapshot.failures) || !Array.isArray(snapshot.feedback)) {
		throw new Error("PR snapshot invocation: malformed response");
	}
	return snapshot;
}

async function services(state, ctx) {
	if (!state.services.length) return [];
	if (!state.worktree) throw new Error("Service worktree is unavailable");
	const result = await run("Omp service inventory invocation", "omp", ["ps", "list", "--json", "--dir", ctx.cwd]);
	const actors = serviceInventory(result);
	return state.services.map(key => {
		const matches = actors.filter(actor => (actor?.key ?? actor?.name ?? actor?.unit) === key &&
			actor.cwd === state.worktree && actor.owner === ctx.sessionManager.getSessionId());
		const status = matches[0]?.status ?? matches[0]?.state;
		if (matches.length !== 1 || typeof status !== "string" || !status.trim()) throw new Error("Service lifecycle is unavailable");
		return { key, status };
	}).sort((a, b) => a.key.localeCompare(b.key));
}

/** Collect only bounded, read-only evidence for a watch; missing facts are errors. */
export async function observeWatch(record, ctx) {
	const state = record.state;
	const serviceStates = await services(state, ctx);
	if (state.workflow !== "embark") {
		const pr = await pullRequest(state.host, state.repository, state.number);
		return { workflow: state.workflow, pr, services: serviceStates };
	}
	const jobs = ctx.getAsyncJobSnapshot?.();
	if (!Array.isArray(jobs?.running)) throw new Error("Owned job inventory is unavailable");
	const running = new Set(jobs.running.map(job => typeof job === "string" ? job : job?.id));
	if (state.workers.some(worker => !running.has(worker.jobId))) throw new Error("An owned worker is not running");
	const graph = await run("Epic graph observation", "python3", [resolve(root, "watch-embark-observer.py")], {
		host: state.host, repository: state.repository, number: state.number,
		workers: state.workers, services: state.services,
	});
	if (!graph || typeof graph !== "object" || !graph.epic || !Array.isArray(graph.children)) throw new Error("Epic graph observation: malformed response");
	const prs = [];
	for (const worker of state.workers) {
		const child = graph.children.find(item => item.repository === state.repository && item.number === worker.issue);
		if (!child) throw new Error("Active worker is missing from the epic graph");
		if (child.pullRequest) prs.push({ issue: worker.issue, snapshot: await pullRequest(state.host, child.pullRequest.repository, child.pullRequest.number) });
	}
	return { workflow: "embark", graph, prs: prs.sort((a, b) => a.issue - b.issue), services: serviceStates };
}

/** Hash normalized observation inputs without retaining model-authored free text. */
export function watchInputs(state) {
	return digest({ workflow: state.workflow, host: state.host, repository: state.repository, number: state.number,
		ownerIssue: state.ownerIssue ?? null, branch: state.branch ?? null, worktree: state.worktree ?? null,
		workers: state.workers.map(({ issue, jobId, branch, pullRequest }) => ({
			issue, jobId, branch: branch ?? null, pullRequest: pullRequest ?? null,
		})).sort((a, b) => a.issue - b.issue), services: [...state.services].sort() });
}

/** Digest a typed observation before it is persisted in watch metadata. */
export function watchDigest(observation) { return digest(observation); }
