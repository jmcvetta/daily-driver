import { spawn, execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { dirname, resolve, isAbsolute } from "node:path";
import { fileURLToPath } from "node:url";
import { serviceInventory } from "./omp-service-inventory.mjs";

const script = resolve(dirname(fileURLToPath(import.meta.url)), "../scripts/pr-active-supervisor.py");
const OPERATIONS = ["reconcile", "inspect", "hold", "release", "stop", "rebind"];
const MUTATING = new Set(["hold", "release", "stop", "rebind"]);
// A supervision or receipt result restates the PR; it never establishes progress.
const NON_EVIDENCE_TOOLS = new Set(["daily_driver_pr_supervise", "daily_driver_pr_inbox_receipt"]);

/** Parse an exact GitHub PR URL into its normalized identity without contacting GitHub. */
export function pullRequestIdentity(url) {
	const match = typeof url === "string" && /^https:\/\/([A-Za-z0-9.-]+)\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)\/pull\/([1-9][0-9]*)\/?$/.exec(url.trim());
	if (!match) throw new Error("Supervision requires an exact GitHub PR URL");
	const [, host, repository, numberText] = match;
	return {host, repository, number: Number(numberText),
		identity: `${host.toLowerCase()}/${repository.toLowerCase()}/${Number(numberText)}`};
}

/** Install the one PR supervision operation and return the runtime's internal hooks. */
export function installPrSupervisorTools(pi, { takeTimers, restoreTimers, prTimers, inspectWatches,
	stopWatches, restoreWatches, currentIssue = () => null, authorizesIssue = () => false,
	databasePath = process.env.DAILY_DRIVER_PR_SUPERVISOR } = {}) {
	let legacyAdmissionReader;
	if (!databasePath) return undefined;
	if (!isAbsolute(databasePath)) throw new Error("PR supervisor database must be an absolute owner-only path");
	const z = pi.zod;
	const recovery = { state: "ready" };

	function run(command, args, input, signal) {
		return new Promise((resolveResult, reject) => {
			const child = spawn(command, args, {stdio: ["pipe", "pipe", "pipe"], signal});
			let stdout = "";
			child.stdout.setEncoding("utf8").on("data", chunk => { stdout += chunk; });
			// Error text can contain credential-command output. Do not forward it.
			child.stderr.resume();
			child.on("error", reject);
			child.on("close", code => code === 0 ? resolveResult(stdout) : reject(new Error(`Supervisor operation failed (exit ${code}); no success is claimed`)));
			child.stdin.end(input ?? "");
		});
	}
	async function backend(operation, args = [], request, signal) {
		try {
			const result = await run("python3", [script, "--database", databasePath, operation, ...args,
				...(request === undefined ? [] : ["--request", "-"])], request === undefined ? undefined : JSON.stringify(request), signal);
			return JSON.parse(result);
		} catch (error) {
			throw new Error(`Supervisor ${operation} failed; no success is claimed`, {cause:error});
		}
	}
	const initialize = () => backend("initialize");
	async function supervise(request, signal) {
		const result = await backend("supervise", [], request, signal);
		if (result.refused) throw new Error(`PR supervision refused: ${result.refused}`);
		return result;
	}
	const status = (identity, signal) => backend("status", [identity], undefined, signal).catch(() => undefined);

	/** Bind a conflict operation to the verified live owner, never register on request. */
	async function conflictOwner(identity, ctx, signal) {
		if (recovery.state !== "ready") return undefined;
		const row = await status(identity, signal);
		if (!row || row.stopped || row.held || !["active","shadow"].includes(row.authority?.state)) return undefined;
		const {session, worktree, branch, ownerIssue} = JSON.parse(row.context);
		if (ctx.sessionManager.getSessionId() !== session) return undefined;
		let issue = ownerIssue;
		if (row.authority.state === "active" && (!row.host_running || !recovery.process)) return undefined;
		if (row.authority.state === "shadow") {
			const watches = inspectWatches?.(ctx, identity);
			if (!watches || watches.suspended.length || watches.active.length !== 1 || watches.active[0].state.holds.length ||
				watches.active[0].state.worktree !== worktree || watches.active[0].state.branch !== branch) return undefined;
			const watchedIssue = watches.active[0].state.ownerIssue;
			if (issue != null && watchedIssue !== issue) return undefined;
			issue ??= watchedIssue ?? null;
		} else if (issue === undefined) {
			// An older active registration can recover only the exact prior watch binding.
			const candidates = JSON.parse(row.authority.legacy).watches ?? [];
			const matching = candidates.filter(watch => watch.sessionId === session && watch.state?.workflow === "pr" &&
				watch.state.worktree === worktree && watch.state.branch === branch &&
				[watch.state.host,watch.state.repository,watch.state.number].join("/") === identity);
			if (matching.length !== 1) return undefined;
			issue = matching[0].state.ownerIssue ?? null;
		}
		if (issue !== null && (!Number.isSafeInteger(issue) || !authorizesIssue(ctx, issue))) return undefined;
		return {session, worktree, branch, issue, route:row.authority.state, epoch:row.authority.epoch};
	}

	async function register(url, ctx, worktree, signal) {
		if (recovery.state !== "ready") throw new Error("PR recovery requires explicit rebind before supervisor registration");
		const {host, repository, number} = pullRequestIdentity(url);
		const pr = JSON.parse(await run("gh", ["api", "--hostname", host, "--method", "GET", `/repos/${repository}/pulls/${number}`], undefined, signal));
		const login = (await run("gh", ["api", "--hostname", host, "--method", "GET", "user", "--jq", ".login"], undefined, signal)).trim();
		const base = worktree ?? ctx.cwd;
		const records = execFileSync("git", ["-C", base, "worktree", "list", "--porcelain"], {encoding: "utf8"}).split("\n\n");
		const selected = records.find(record => record.split("\n").includes(`branch refs/heads/${pr.head.ref}`));
		if (!selected) throw new Error("No registered task worktree matches the PR head; provide its repository worktree explicitly");
		const path = selected.split("\n").find(line => line.startsWith("worktree ")).slice(9);
		const context = {
			session: ctx.sessionManager.getSessionId(), sessionFile: ctx.sessionManager.getSessionFile(),
			worktree: path, branch: pr.head.ref, task: url, ownerIssue: currentIssue(ctx),
		};
		if (!context.sessionFile) throw new Error("PR supervision needs a persisted owner session");
		return backend("register", [], {host, repository, number, login, context}, signal);
	}

	/** Resolve continuation references against this owner's persisted native branch. */
	function references(refs, ctx, target, url, worktree) {
		if (!Array.isArray(refs) || !refs.length) throw new Error("A continuation needs nonempty evidenceRefs");
		const session = ctx.sessionManager.getSessionId();
		return refs.map(ref => {
			if (Number.isSafeInteger(ref?.observationId)) return {type:"observation",id:ref.observationId};
			if (typeof ref?.toolCallId !== "string" || !ref.toolCallId) {
				throw new Error("An evidence reference is an observationId or a toolCallId of a native result");
			}
			const entry = ctx.sessionManager.getBranch().find(item => item?.type === "message" &&
				item.message?.role === "toolResult" && item.message.toolCallId === ref.toolCallId);
			if (!entry) throw new Error("The referenced tool result is not in the recorded owner's persisted branch");
			if (entry.message.isError) throw new Error("A failed tool result does not establish progress");
			if (NON_EVIDENCE_TOOLS.has(entry.message.toolName)) {
				throw new Error("A supervision or receipt result is not evidence of progress");
			}
			const body = JSON.stringify({details:entry.message.details ?? null,content:entry.message.content ?? null});
			if (![url, target, worktree].filter(Boolean).some(fact => body.includes(fact))) {
				throw new Error("The referenced tool result does not establish a fact for this PR or worktree");
			}
			// Store a normalized reference and digest, never the transcript body.
			return {type:"toolResult",identity:target,session,toolCallId:ref.toolCallId,
				toolName:String(entry.message.toolName ?? "unknown"),
				digest:createHash("sha256").update(body).digest("hex"),verifiedBy:"native-branch"};
		});
	}

	/** Enumerate this PR's legacy actors in the bound owner runtime; any doubt is incomplete. */
	function inventory(ctx, identity, worktree, recordedServices = []) {
		const gaps = [];
		const timers = prTimers ? prTimers(ctx, identity) : {tagged:[], possible:[]};
		if (timers.possible.length) gaps.push("a queued or untagged reminder may belong to this PR");
		if (ctx.hasPendingMessages?.()) gaps.push("owner messages are queued");
		const watches = inspectWatches ? inspectWatches(ctx, identity) : {active:[], suspended:[]};
		if (watches.suspended.length) gaps.push("a damaged watch registration is unresolved");
		// A fenced transfer's saved services stay known after its watches stopped.
		const known = new Set([...recordedServices, ...watches.active.flatMap(record => record.state?.services ?? [])]
			.map(service => typeof service === "string" ? service : service?.key).filter(Boolean));
		const services = [];
		try {
			const listed = JSON.parse(execFileSync("omp", ["ps", "list", "--json", "--dir", worktree], {encoding:"utf8", timeout:15000}));
			const actors = serviceInventory(listed);
			// Raw process metadata includes environment: keep only key, owner and directory.
			for (const actor of actors) {
				const key = actor?.key ?? actor?.name ?? actor?.unit;
				if (actor?.cwd !== worktree) continue;
				// Any actor in the task worktree that is not this owner's recorded
				// PR service could be a second wake owner.
				if (typeof key === "string" && actor.owner === ctx.sessionManager.getSessionId() && known.has(key)) services.push(key);
				else gaps.push(`service ${JSON.stringify(key ?? "unnamed")} in the task worktree is not a recorded PR actor of this owner`);
			}
		} catch {
			gaps.push("the owner's services cannot be enumerated");
		}
		return {complete:!gaps.length, gaps, timers:timers.tagged, watches:watches.active, services:[...new Set(services)].sort()};
	}

	async function effects(identity, transition, items, phase, signal) {
		if (!items.length) return;
		await backend("effect", [identity], {transition, effects:items.map(item => ({...item, phase}))}, signal);
	}

	/** Cancel owner-side actors with recorded intents, verify them, then publish the transfer. */
	async function finishTransfer(identity, transition, timerIds, watches, request, ctx, signal) {
		const owned = [...timerIds.map(id => ({actor:`timer:${id}`,action:"cancel"})),
			...(watches ? [{actor:"watches",action:"stop"}] : [])];
		await effects(identity, transition, owned, "intent", signal);
		// Cancelling is idempotent: a timer already gone is verified, not re-cancelled.
		const live = new Set(prTimers(ctx, identity).tagged);
		takeTimers(timerIds.filter(id => live.has(id)), ctx);
		if (watches) stopWatches(ctx, identity);
		const remaining = prTimers(ctx, identity).tagged.filter(id => timerIds.includes(id));
		if (remaining.length || inspectWatches(ctx, identity).active.length) {
			await effects(identity, transition, owned, "ambiguous", signal);
			return {refused:"a legacy timer or watch did not stop; the transition stays fenced"};
		}
		await effects(identity, transition, owned, "complete", signal);
		return backend("transfer", [identity], request, signal);
	}

	/** Resume a fenced transfer from its saved inventory; live state is no longer the source. */
	async function resumeTransfer(row, recorded, ctx, identity, signal) {
		let saved;
		try { saved = JSON.parse(recorded.authority.legacy); } catch { saved = undefined; }
		if (!saved || !Array.isArray(saved.timers) || !Array.isArray(saved.services)) {
			return {refused:"saved rollback inventory is missing or unreadable; the transition stays fenced"};
		}
		const request = {services:saved.services, cancelled_timers:saved.timers, watches:saved.watches ?? []};
		// Live state must still be within the saved inventory: an actor started
		// after the fence would become a second wake owner.
		const live = inventory(ctx, identity, JSON.parse(recorded.context).worktree, saved.services);
		const savedTimers = new Set(saved.timers.map(timer => timer.id));
		const savedWatches = new Set((saved.watches ?? []).map(watch => watch.key));
		if (!live.complete || live.timers.some(id => !savedTimers.has(id)) ||
			live.services.some(service => !saved.services.includes(service)) ||
			live.watches.some(watch => !savedWatches.has(watch.key))) {
			return {refused:`legacy actors outside the saved inventory: ${live.gaps.join("; ") || "new PR-bound actor"}; the transition stays fenced`};
		}
		return finishTransfer(identity, row.transition, saved.timers.map(timer => timer.id),
			(saved.watches ?? []).length > 0, request, ctx, signal);
	}

	/** Perform an authorized handoff for the recorded owner; legacy actors stay until the fence holds. */
	async function handoff(row, recorded, ctx, identity, signal) {
		const worktree = JSON.parse(recorded.context).worktree;
		if (row.direction === "active") {
			if (!takeTimers || !inspectWatches || !prTimers) return {refused:"handoff requires the full owner runtime"};
			if (!recorded.host_running) return {refused:"no active lifecycle controller holds this ledger; prior maintenance stays authoritative"};
			if (row.phase === "fenced") return resumeTransfer(row, recorded, ctx, identity, signal);
			const before = inventory(ctx, identity, worktree);
			if (!before.complete) return {refused:`legacy inventory is incomplete: ${before.gaps.join("; ")}`};
			const request = {services:before.services, cancelled_timers:takeTimers(before.timers, ctx, {cancel:false,identity}),
				watches:before.watches};
			const prepared = await backend("prepare-transfer", [identity], request, signal);
			if (prepared.refused) return {refused:prepared.refused};
			const transition = prepared.authority.epoch;
			const after = inventory(ctx, identity, worktree);
			const shape = value => JSON.stringify([value.timers, value.services, value.watches.map(watch => watch.key)]);
			if (!after.complete || shape(after) !== shape(before)) {
				return {refused:"legacy inventory changed after the fence; the transition stays fenced for diagnosis"};
			}
			const owned = [...before.timers.map(id => ({actor:`timer:${id}`,action:"cancel"})),
				...(before.watches.length ? [{actor:"watches",action:"stop"}] : [])];
			return finishTransfer(identity, transition, before.timers, before.watches.length > 0, request, ctx, signal);
		}
		const result = await backend("rollback", [identity], undefined, signal);
		if (result.phase === "restoring" && (result.timers.length || result.watches.length)) {
			const owned = [...(result.timers.length ? [{actor:"timers",action:"restore"}] : []),
				...(result.watches.length ? [{actor:"watches",action:"restore"}] : [])];
			await effects(identity, result.transition, owned, "intent", signal);
			// Restoration deduplicates on retry; a restored watch is a new incarnation.
			const timerIds = result.timers.length ? restoreTimers(result.timers.map(timer => ({...timer,identity})), ctx) : [];
			const watchKeys = result.watches.length ? restoreWatches(ctx, result.watches) : [];
			await backend("complete-rollback", [identity], {timer_ids:timerIds,watch_keys:watchKeys}, signal);
			return {restored:true, timerIds, watchKeys};
		}
		return result;
	}

	/** Report legacy coverage only where this runtime verifies a PR-bound actor. */
	function legacyCoverage(details, ctx, identity) {
		if (details.coverage?.kind !== "legacy") return;
		const timers = prTimers ? prTimers(ctx, identity).tagged : [];
		const watches = inspectWatches ? inspectWatches(ctx, identity).active : [];
		details.coverage = timers.length || watches.length
			? {kind:"legacy",verified:{timers:timers.length,watches:watches.length}}
			: {kind:"gap",reason:"no verified supervision actor holds this PR in the owner runtime"};
	}

	async function execute(params, ctx, signal) {
		const operation = params.operation ?? "reconcile";
		if (!OPERATIONS.includes(operation)) throw new Error("Unknown supervision operation");
		const {identity} = pullRequestIdentity(params.url);
		if (MUTATING.has(operation) && !params.reason?.trim()) throw new Error("A nonempty reason is required for this operation");
		if (params.continuation !== undefined && operation !== "reconcile") throw new Error("A continuation applies only to reconcile");
		if (params.worktree !== undefined && operation !== "reconcile") throw new Error("A worktree applies only to reconcile");
		if (params.ownerSession !== undefined && operation !== "rebind") throw new Error("ownerSession applies only to rebind");
		if (recovery.state !== "ready" && !["inspect", "rebind"].includes(operation)) {
			throw new Error("PR recovery requires explicit rebind before supervision work");
		}
		const session = ctx.sessionManager.getSessionId();
		if (operation === "rebind") {
			if (!recovery.request) throw new Error("Rebind requires the bound live inbox owner");
			const request = recovery.request(ctx);
			if (params.ownerSession !== undefined && (params.ownerSession !== request.target || request.session === request.target)) {
				throw new Error("ownerSession is accepted only for the verified parent-carrier rebind of the recorded child");
			}
			await backend("rebind", [identity, "--reason", params.reason], request, signal);
			recovery.accept(ctx);
			return supervise({identity, operation:"inspect", session}, signal);
		}
		if (operation !== "reconcile") {
			const details = await supervise({identity, operation, session, reason:params.reason}, signal);
			if (operation === "stop") stopWatches?.(ctx, identity);
			return details;
		}
		let recorded = await status(identity, signal);
		if (!recorded) {
			// Idempotently ensure the registration; repeated calls keep owner, task, hold and stop.
			await register(params.url, ctx, params.worktree, signal);
			recorded = await status(identity, signal);
		} else if (params.worktree !== undefined &&
			resolve(params.worktree) !== resolve(JSON.parse(recorded.context).worktree)) {
			throw new Error("worktree cannot replace an existing task binding");
		}
		const context = JSON.parse(recorded.context);
		const state = await supervise({identity, operation:"inspect", session}, signal);
		let handoffResult;
		if (context.session === session && state.handoff && ["authorized", "fenced", "restoring"].includes(state.handoff.phase)) {
			try {
				handoffResult = await handoff(state.handoff, recorded, ctx, identity, signal);
			} catch (error) {
				handoffResult = {refused:`handoff stopped: ${error.message}; no second authority switch is attempted`};
			}
		}
		const current = recovery.currentDelivery?.(ctx);
		const delivery = current && current.identity === identity ? current : undefined;
		const continuation = params.continuation === undefined ? undefined : {
			...("nextAction" in params.continuation ? {nextAction:params.continuation.nextAction} : {}),
			...("waitFor" in params.continuation ? {waitFor:params.continuation.waitFor} : {}),
			evidenceRefs:references(params.continuation.evidenceRefs, ctx, identity, params.url, context.worktree),
		};
		const details = await supervise({identity, operation:"reconcile", session, process:recovery.process,
			delivery, continuation}, signal);
		if (details.obligation && delivery) recovery.noteRevision?.(identity, details.obligation.revision);
		legacyCoverage(details, ctx, identity);
		if (handoffResult) details.handoffResult = handoffResult.refused ? {refused:handoffResult.refused} :
			{completed:true, ...(handoffResult.timerIds ? {timerIds:handoffResult.timerIds, watchKeys:handoffResult.watchKeys} : {})};
		return details;
	}

	pi.registerTool({
		name: "daily_driver_pr_supervise",
		label: "Supervise a PR",
		description: "The one PR supervision operation. reconcile (default) ensures registration, accepts a bound delivery with one fresh GitHub read, " +
			"and records an optional continuation: exactly one of nextAction or waitFor{kind,ref}, with evidenceRefs naming observationIds or native toolCallIds. " +
			"inspect reads stored state without GitHub. hold, release, stop and rebind need a nonempty reason; only control.drain=complete permits a stop-time push. " +
			"Results report outcome, actual coverage and the next unmet action. They are not readiness, independent review or green CI; ready is not terminal.",
		parameters: z.object({url: z.string(), operation: z.enum(OPERATIONS).optional(), worktree: z.string().optional(),
			continuation: z.object({nextAction: z.string().optional(),
				waitFor: z.object({kind: z.enum(["ci", "feedback", "human", "merge"]), ref: z.string()}).optional(),
				evidenceRefs: z.array(z.object({observationId: z.number().int().optional(), toolCallId: z.string().optional()}))}).optional(),
			reason: z.string().optional(), ownerSession: z.string().optional()}),
		execute: async (_id, params, signal, _onUpdate, ctx) => {
			const details = await execute(params, ctx, signal);
			details.recovery = recovery.state;
			const next = details.next?.kind === "action" ? `next=${details.next.action}` :
				details.next?.kind === "wait" ? `wait=${details.next.waitFor.kind}` : `next=${details.next?.kind ?? "none"}`;
			const control = details.control ? `; fence=${details.control.fence}; drain=${details.control.drain}` : "";
			return {content: [{type: "text", text: `PR supervision ${params.operation ?? "reconcile"}: outcome=${details.outcome}; ` +
				`coverage=${details.coverage?.kind}; ${next}${control}. No readiness or merge decision was made.`}], details};
		},
	});

	return {
		databasePath, initialize, recovery, conflictOwner,
		bindLegacyAdmissionReader(reader) {
			legacyAdmissionReader = typeof reader === "function" ? reader : undefined;
		},
		async legacyWake(identity, operation, token, epoch, context) {
			if (operation === "check") {
				if (!legacyAdmissionReader) return {authorized:false,reason:"Legacy admission reader is not bound"};
				try {
					return await legacyAdmissionReader(identity, token, epoch);
				} catch {
					return {authorized:false,reason:"Legacy admission reader failed; authorization denied"};
				}
			}
			return backend("legacy-wake", [identity], {operation,token,epoch,context});
		},
		recoverLegacy(session) {
			return backend("recover-legacy", [session]);
		},
		/** Read current authority without starting or transferring supervision. */
		async watchOwnership(identity) {
			const record = await backend("status", [identity]);
			if (record.stopped || record.held) return "unavailable";
			if (record.authority?.state === "active") return record.host_running ? "managed" : "unavailable";
			return record.authority?.state === "shadow" ? "legacy" : "unavailable";
		},
		async allowsLegacy(identity) {
			const state = await backend("status", [identity]);
			return !state.stopped && !state.held && state.authority.state === "shadow";
		},
		/** Ensure registration after an attributed PR write; the write itself is never replayed. */
		async afterWrite(args, stdout, ctx, signal) {
			if (args[0] !== "pr" || !["create", "edit"].includes(args[1])) return undefined;
			const url = stdout.match(/https:\/\/[^\s]+\/pull\/\d+/)?.[0];
			if (!url) throw new Error("PR write succeeded but returned no registration identity");
			try {
				const {identity} = pullRequestIdentity(url);
				if (!await status(identity, signal)) await register(url, ctx, undefined, signal);
				return url;
			} catch (error) {
				throw Object.assign(new Error("Supervision registration failed", {cause:error}), {url});
			}
		},
	};
}
