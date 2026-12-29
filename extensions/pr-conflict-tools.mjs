import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { prepareCommitMessage } from "./commit-message.mjs";
import { pullRequestIdentity } from "./pr-identity.mjs";

const publisher = fileURLToPath(new URL("../scripts/pr-conflict-publisher.py", import.meta.url));

/** Bind the one publisher to the runtime owner and recheck its controls at admission. */
export function installPrConflictTool(pi, { ownerFor, fence, run = publish } = {}) {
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
		record.done = new Promise(resolve => { record.finish = resolve; });
		mutations.set(identity, record);
		let reservation, pushAdmitted = false, draftAdmitted = false, denied = false, outcome = "no-write", releaseFailure;
		const deny = () => { denied = true; return false; };
		try {
			if (params.operation === "complete" && !fence) throw new Error("Rust conflict publication fence is unavailable");
			const response = await run(request, async (binding, phase = "push") => {
				if (start !== lifecycle || signal?.aborted || record.stopped || ctx.hasPendingMessages?.()) return deny();
				const current = await ownerFor(ctx, identity, signal);
				if (signal?.aborted || record.stopped || ctx.hasPendingMessages?.() || start !== lifecycle ||
					current == null || !Object.entries(owner).every(([key,value]) => current[key] === value && binding[key] === value)) return deny();
				if (params.operation === "complete") {
					reservation ??= await fence.acquire(ctx, identity, owner, signal, params.previewId);
					if (!reservation || record.stopped || signal?.aborted || start !== lifecycle) return deny();
					if (!await fence.check(ctx, identity, reservation, signal)) return deny();
					if (record.stopped || signal?.aborted || start !== lifecycle || ctx.hasPendingMessages?.()) return deny();
					if (phase === "push") pushAdmitted = true;
					else if (phase === "draft") draftAdmitted = true;
					else return deny();
				}
				return true;
			});
			outcome = pushAdmitted ? response.result?.status === "published" ? "completed" : "unknown"
				: denied ? "no-write" : draftAdmitted ? "unknown" : "no-write";
			if (response.unresolved) uncertain.set(identity, owner.issue);
			if (response.result?.status === "published") {
				// A receipt lookup under the publisher lock never requests write admission.
				if (!pushAdmitted && !draftAdmitted) {
					uncertain.set(identity, owner.issue);
					if (params.operation !== "complete" || reservation || start !== lifecycle || signal?.aborted ||
						!await fence.reconcile(ctx, identity, owner, signal, params.previewId)) {
						throw new Error("Published receipt could not be reconciled with the existing PR reservation");
					}
				}
				uncertain.delete(identity);
			}
			if (response.refused) throw new Error(response.refused);
			const result = response.result;
			const content = result.status === "published"
				? `Published ${result.head} to ${params.url}. Resume the same maintenance authority. Review the changed content and check CI on this head.`
				: JSON.stringify(result);
			return {content:[{type:"text",text:content}],details:{...result,url:params.url}};
		} finally {
			if (pushAdmitted && outcome === "no-write" || draftAdmitted && outcome === "no-write" && !denied) outcome = "unknown";
			if (outcome === "unknown") uncertain.set(identity, owner.issue);
			if (reservation) {
				try {
					await fence.release(ctx, identity, reservation, outcome);
				} catch (error) {
					uncertain.set(identity, owner.issue);
					releaseFailure = error;
				}
			}
			mutations.delete(identity);
			record.finish({ unresolved: uncertain.has(identity) || outcome === "unknown" });
			if (releaseFailure) throw new Error("The publisher fence outcome could not be recorded. The push may have succeeded; inspect it before any retry.", { cause: releaseFailure });
		}
	}
	pi.registerTool({
		name:"daily_driver_pr_conflict", label:"Resolve mechanical PR conflict", approval:"exec",
		description:"Opted-in mechanical conflict publisher for the PR owner. Preview stages, then preview all resolutions and inspect tree, parents and patch before completing that preview ID. Stop for behavior choices. Does not grant authority, replace clean updates, mark ready or land.",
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
					const admit = await authorize(event.admission, event.phase).catch(() => false);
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
