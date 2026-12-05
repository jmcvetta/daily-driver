import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../scripts");

function run(command, args, input) {
	return new Promise((resolveResult, reject) => {
		const child = spawn(command, args, { stdio: ["pipe", "pipe", "pipe"] });
		let output = "";
		const timeout = setTimeout(() => child.kill(), 120_000);
		child.stdout.setEncoding("utf8").on("data", chunk => { output += chunk; if (output.length > 2_000_000) child.kill(); });
		child.stderr.resume();
		child.on("error", error => { clearTimeout(timeout); reject(error); });
		child.on("close", code => {
			clearTimeout(timeout);
			if (code !== 0) return reject(new Error("Observation command unavailable"));
			try { resolveResult(JSON.parse(output)); } catch { reject(new Error("Invalid observation response")); }
		});
		child.stdin.end(input === undefined ? undefined : JSON.stringify(input));
	});
}

function digest(value) { return createHash("sha256").update(JSON.stringify(value)).digest("hex"); }

async function pullRequest(host, repository, number) {
	return run("python3", [resolve(root, "pr-supervisor.py"), "watch-observe", "--host", host,
		"--repository", repository, "--number", String(number)]);
}

async function services(state, ctx) {
	if (!state.services.length) return [];
	if (!state.worktree) throw new Error("Service worktree is unavailable");
	const result = await run("omp", ["ps", "list", "--json", "--dir", state.worktree]);
	const actors = Array.isArray(result) ? result : result?.processes ?? result?.services;
	if (!Array.isArray(actors)) throw new Error("Service lifecycle inventory is unavailable");
	return state.services.map(key => {
		const matches = actors.filter(actor => (actor?.key ?? actor?.name ?? actor?.unit) === key &&
			actor.cwd === state.worktree && actor.owner === ctx.sessionManager.getSessionId());
		if (matches.length !== 1 || typeof matches[0].status !== "string") throw new Error("Service lifecycle is unavailable");
		return { key, status: matches[0].status };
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
	const graph = await run("python3", [resolve(root, "watch-embark-observer.py")], {
		host: state.host, repository: state.repository, number: state.number,
		workers: state.workers, services: state.services,
	});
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
