import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { prepareCommitMessage } from "./commit-message.mjs";
import { pullRequestIdentity } from "./pr-supervisor-tools.mjs";

const publisher = fileURLToPath(new URL("../scripts/pr-conflict-publisher.py", import.meta.url));

/** Bind the one publisher to the runtime owner and recheck its controls at admission. */
export function installPrConflictTool(pi, { ownerFor, run = publish } = {}) {
	const z = pi.zod;
	const mutations = new Map();
	const uncertain = new Map();
	let lifecycle = 0;
	for (const event of ["session_start", "session_switch", "session_branch", "session_tree", "session_shutdown"]) {
		pi.on(event, () => { lifecycle++; });
	}
	async function execute(params, ctx, signal) {
		const { host, repository, number, identity } = pullRequestIdentity(params.url);
		if (host !== "github.com") throw new Error("Conflict publication requires an exact github.com PR URL");
		for (const field of Object.keys(params)) {
			if (!["url", "operation", "resolutions", "previewId"].includes(field)) throw new Error("Unexpected publisher parameter");
		}
		if (params.operation === "complete") {
			if (params.resolutions !== undefined || !/^[0-9a-f]{32}$/.test(params.previewId ?? "")) throw new Error("Complete takes only the inspected preview ID");
		} else if (params.operation !== "preview" || params.previewId !== undefined) {
			throw new Error("Preview takes only the exact PR URL and optional conflict resolutions");
		}
		let resolutions;
		if (params.resolutions !== undefined) {
			resolutions = Object.create(null);
			for (const {path, text} of params.resolutions) {
				if (Object.hasOwn(resolutions, path)) throw new Error("Duplicate conflict resolution path");
				resolutions[path] = text;
			}
		}
		const start = lifecycle;
		const owner = await ownerFor(ctx, identity, signal);
		if (!owner || signal?.aborted || ctx.hasPendingMessages?.() || start !== lifecycle) throw new Error("Current PR owner authority is unavailable");
		if (mutations.has(identity)) throw new Error("A publisher is already running for this PR");
		const request = { url: `https://${host}/${repository}/pull/${number}`, owner, operation: params.operation, resolutions, previewId: params.previewId };
		if (params.operation === "complete") {
			const { body } = prepareCommitMessage({body: "Resolve the PR's verified mechanical base conflicts."}, ctx);
			request.message = `Merge the current base into the task branch\n\n${body}`;
		}
		if (Buffer.byteLength(JSON.stringify(request)) > 3 * 1024 * 1024) throw new Error("Conflict request exceeds the safe inspection limit");
		const record = {owner, stopped:false};
		mutations.set(identity, record);
		try {
			record.done = run(request, async binding => {
				if (start !== lifecycle || signal?.aborted || record.stopped || ctx.hasPendingMessages?.()) return false;
				const current = await ownerFor(ctx, identity, signal);
				return !signal?.aborted && !record.stopped && !ctx.hasPendingMessages?.() && start === lifecycle &&
					current != null && Object.entries(owner).every(([key,value]) => current[key] === value && binding[key] === value);
			});
			const response = await record.done;
			if (response.unresolved) uncertain.set(identity, owner.issue);
			if (response.result?.status === "published") uncertain.delete(identity);
			if (response.refused) throw new Error(response.refused);
			const result = response.result;
			const content = result.status === "published"
				? `Published ${result.head} to ${params.url}. Resume the same maintenance authority. Review the changed content and check CI on this head.`
				: JSON.stringify(result);
			return {content:[{type:"text",text:content}],details:{...result,url:params.url}};
		} finally {
			mutations.delete(identity);
		}
	}
	pi.registerTool({
		name:"daily_driver_pr_conflict", label:"Resolve mechanical PR conflict", approval:"exec",
		description:"Separately opted-in mechanical conflict publisher for the existing PR owner. Preview without resolutions to inspect conflict stages; preview with every conflict resolution to inspect the exact tree, parents and patch. Complete only that inspected preview ID. Conflicts needing a behavior choice must stop. Does not replace clean server-side updates, grant authority, mark ready or land a PR.",
		parameters:z.object({url:z.string(),operation:z.string().describe("preview or complete"),
			resolutions:z.array(z.object({path:z.string(),text:z.string()})).optional(),previewId:z.string().optional()}),
		execute: (_id, params, signal, _onUpdate, ctx) => execute(params, ctx, signal),
	});
	async function drain(identity) {
		const record = mutations.get(identity);
		if (record) {
			record.stopped = true;
			if ((await record.done)?.unresolved) uncertain.set(identity, record.owner.issue);
		}
		if (uncertain.has(identity)) throw new Error("Conflict push delivery remains unresolved; do not push on stop");
	}
	return {
		/** Fence this PR and await any already admitted push. */
		drain,
		/** Drain this undertaking's publisher even if its watch journal is damaged. */
		async drainIssue(issue) {
			const identities = new Set();
			for (const [identity, record] of mutations) if (record.owner.issue === issue) identities.add(identity);
			for (const [identity, ownerIssue] of uncertain) if (ownerIssue === issue) identities.add(identity);
			await Promise.all([...identities].map(drain));
		},
	};
}

function publish(request, authorize) {
	return new Promise((resolve, reject) => {
		const child = spawn("python3", [publisher], {cwd:"/",stdio:["pipe","pipe","pipe"]});
		let result;
		child.stderr.resume();
		child.stdin.on("error", () => {});
		child.on("error", reject);
		const lines = createInterface({input:child.stdout,crlfDelay:Infinity});
		lines.on("line", async line => {
			try {
				const event = JSON.parse(line);
				if (event.admission) {
					const admit = await authorize(event.admission).catch(() => false);
					child.stdin.write(admit ? "allow\n" : "deny\n");
				} else if (event.result || event.refused) {
					result = event;
					child.stdin.end();
				}
			} catch {
				child.stdin.end();
			}
		});
		child.on("close", code => {
			if (code === 0 && result) resolve(result);
			else resolve({refused:"Conflict publisher did not finish; reconcile the preview before any push",unresolved:request.operation === "complete"});
		});
		child.stdin.write(`${JSON.stringify(request)}\n`);
	});
}
