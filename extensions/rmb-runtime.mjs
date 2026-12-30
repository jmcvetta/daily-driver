import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { realpath } from "node:fs/promises";
import { promisify } from "node:util";
import { collectRmbServices, connectRmb, installIntonation, invokeRmb, invokeRmbNative, inspectLegacyRmb, registerOwnedRmb } from "./rmb.mjs";
import { pullRequestIdentity } from "./pr-identity.mjs";
import { parseWorktreeRecords } from "./git-worktrees.mjs";
import { createRmbAvailability, RmbAvailabilityError } from "./rmb-install.mjs";

const LEGACY_CONFIGURATION = ["DAILY_DRIVER_PR_SUPERVISOR", "DAILY_DRIVER_PR_INBOX"];
const LEGACY_ENTRY = "daily-driver-watch";
const LEGACY_CONTEXT = new Set(["daily-driver.watch-context", "daily-driver.watch-wake"]);
const git = promisify(execFile);

function messageText(content) {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content.map(block => block?.type === "text" && typeof block.text === "string" ? block.text : "").join("");
}

function isLegacyWake(message) {
	return message.role === "custom" && LEGACY_CONTEXT.has(message.customType) ||
		message.role === "user" && message.attribution === "agent" &&
		/^DAILY_DRIVER_PR_LEGACY \S+ \d+ \S+\n/u.test(messageText(message.content));
}

function remoteIdentity(value) {
	const match = /^(?:https:\/\/([^/@]+)\/|ssh:\/\/(?:[^@/]+@)?([^/]+)\/|(?:[^@/:]+@)?([^/:]+):)([^/]+)\/([^/]+?)\/?$/iu.exec(value.trim());
	if (!match) return undefined;
	return `${match[1] ?? match[2] ?? match[3]}/${match[4]}/${match[5].replace(/\.git$/iu, "")}`.toLowerCase();
}

async function readPrHead(host, repository, number, cwd, signal) {
	try {
		const { stdout } = await git("gh", ["api", "--hostname", host, `repos/${repository}/pulls/${number}`,
			"--jq", "{ref: .head.ref, repository: .head.repo.full_name, base: .base.repo.full_name, number: .number}"],
			{ cwd, signal, timeout: 15000 });
		return JSON.parse(stdout);
	} catch {
		signal.throwIfAborted();
		throw new Error("Cannot verify the current PR head with gh; check repository access before registering");
	}
}

/** Install the Rust scheduler and forward only native session events. */
export function installRmbRuntime(pi, routing, embarkState, dependencies = {}) {
	const z = pi.zod;
	const availability = dependencies.availability ?? createRmbAvailability();
	availability.ensureAvailable().catch(() => {});
	const operations = {
		collectRmbServices, readPrHead, ...dependencies,
		connectRmb: dependencies.connectRmb ?? ((...args) => connectRmb(...args, availability)),
		invokeRmb: dependencies.invokeRmb ?? ((ctx, params, signal, api) =>
			invokeRmb(ctx, params, signal, api, availability)),
		invokeRmbNative: dependencies.invokeRmbNative ?? ((ctx, operation, signal) =>
			invokeRmbNative(ctx, operation, signal, availability)),
		inspectLegacyRmb: dependencies.inspectLegacyRmb ?? ((ctx, api, entries, signal) =>
			inspectLegacyRmb(ctx, api, entries, signal, { availability })),
		registerOwnedRmb: dependencies.registerOwnedRmb ?? ((ctx, api, ownerRegister, signal) =>
			registerOwnedRmb(ctx, api, ownerRegister, signal, availability)),
	};
	let lifetime = new AbortController();
	let current;
	let session;
	let trigger;
	let pendingHints = [];
	let coverage;
	let lastDiagnostic;
	let disconnected = false;
	let resumePromise;
	const send = installIntonation(pi, () => lifetime.signal, () => trigger?.(), availability);

	function reset(closed = false) {
		disconnected = closed;
		lifetime.abort();
		lifetime = new AbortController();
		current = undefined;
		session = undefined;
		trigger = undefined;
		resumePromise = undefined;
		pendingHints = [];
		coverage = undefined;
		lastDiagnostic = undefined;
	}

	function diagnostic(ctx, message) {
		if (lastDiagnostic === message) return;
		lastDiagnostic = message;
		ctx.ui?.notify?.(`Remembrancer: ${message}`, "error");
	}

	async function establish(ctx, requestSignal) {
		if (disconnected) return false;
		const id = ctx.sessionManager?.getSessionId?.();
		if (!id || !ctx.sessionManager?.getSessionFile?.()) return false;
		if (session !== id) {
			if (session !== undefined) reset();
			session = id;
		}
		const signal = requestSignal ? AbortSignal.any([lifetime.signal, requestSignal]) : lifetime.signal;
		current = ctx;
		signal.throwIfAborted();
		await availability.waitForAvailability(signal);
		signal.throwIfAborted();
		if (ctx.sessionManager.getSessionId() !== id) return false;
		const entries = ctx.sessionManager.getEntriesView?.() ?? ctx.sessionManager.getEntries?.();
		if (!Array.isArray(entries) || entries.length < 3) return false;
		const configured = LEGACY_CONFIGURATION.filter(name => process.env[name]);
		if (!coverage) {
			const legacy = entries.filter(entry => entry.type === "custom" && entry.customType === LEGACY_ENTRY);
			if (legacy.length) {
				const inspected = await operations.inspectLegacyRmb(ctx, pi, legacy, signal);
				if (signal.aborted) return false;
				coverage = inspected;
			} else coverage = { ready: true };
		}
		signal.throwIfAborted();
		if (configured.length && !coverage.configuration) {
			const recovery = `Obsolete ${configured.join(", ")} configuration. In the prior installation, stop the matching owner and confirm service termination and pending effects; then remove the setting and restart Omp. Do not transfer a live owner.`;
			coverage = { ...coverage, ready: false, configuration: configured, error: [coverage.error, recovery].filter(Boolean).join(" ") };
		}
		if (!coverage.ready) {
			if (coverage.error) diagnostic(ctx, coverage.error);
			return false;
		}
		trigger ??= operations.connectRmb(ctx, lifetime.signal, send, pi);
		if (coverage.warning) diagnostic(ctx, coverage.warning);
		else lastDiagnostic = undefined;
		return true;
	}

	function resume(ctx) {
		if (resumePromise) return resumePromise;
		const id = ctx.sessionManager?.getSessionId?.();
		const active = lifetime.signal;
		const pending = (async () => {
			try {
				if (!await establish(ctx)) return;
				const hints = pendingHints;
				pendingHints = [];
				trigger({ resume: true, hints });
			} catch (error) {
				if (!active.aborted && !disconnected && id === session && ctx.sessionManager?.getSessionId?.() === id) {
					if (error instanceof RmbAvailabilityError) availability.reportUnavailable(ctx, error);
					else diagnostic(ctx, error.message);
				}
			}
		})();
		resumePromise = pending;
		pending.finally(() => { if (resumePromise === pending) resumePromise = undefined; });
		return pending;
	}

	async function native(ctx, operation, signal) {
		if (!await establish(ctx, signal)) throw new Error(coverage?.error ?? "Native Omp session binding is unavailable");
		const active = lifetime.signal;
		const requestSignal = signal ? AbortSignal.any([active, signal]) : active;
		return operations.invokeRmbNative(ctx, operation, requestSignal);
	}

	function prIdentity(key) {
		const match = /^pr:([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]+)?)\/([a-z0-9_.-]+\/[a-z0-9_.-]+)#([1-9]\d*):run:/iu.exec(key);
		if (!match) throw new Error("Invalid PR obligation identity");
		return { host: match[1].toLowerCase(), repository: match[2].toLowerCase(), number: Number(match[3]) };
	}

	async function activeIssue(ctx, message) {
		const route = routing();
		const issue = route?.describe(ctx).undertaking?.issue;
		if (!Number.isSafeInteger(issue) || !await route.ownsIssue(ctx, issue)) throw new Error(message);
		return issue;
	}

	async function resolveWorktree(cwd, signal, label = "task worktree") {
		const options = { cwd, signal, timeout: 5000 };
		try {
			const [root, branch] = await Promise.all([
				git("git", ["rev-parse", "--show-toplevel"], options),
				git("git", ["branch", "--show-current"], options),
			]);
			return { worktree: await realpath(root.stdout.trim()), branch: branch.stdout.trim() };
		} catch (error) {
			signal?.throwIfAborted();
			const detail = String(error?.stderr ?? error?.message ?? error).trim().split("\n")[0];
			throw new Error(`Cannot resolve the ${label} from ${cwd}: ${detail}`);
		}
	}

	async function worktreeRecords(cwd, signal) {
		try {
			const { stdout } = await git("git", ["worktree", "list", "--porcelain", "-z"],
				{ cwd, signal, timeout: 5000 });
			return parseWorktreeRecords(stdout);
		} catch (error) {
			signal?.throwIfAborted();
			const detail = String(error?.stderr ?? error?.message ?? error).trim().split("\n")[0];
			throw new Error(`Cannot inspect registered task worktrees from ${cwd}: ${detail}`);
		}
	}

	async function canonicalRoot(record, signal) {
		try {
			return await realpath(record.root);
		} catch (error) {
			if (signal?.aborted) throw error;
			return null;
		}
	}

	async function requireRegisteredTaskWorktree(sessionCwd, selected, signal) {
		const records = await worktreeRecords(sessionCwd, signal);
		const primary = records.length ? await canonicalRoot(records[0], signal) : null;
		if (primary && selected.worktree === primary) {
			throw new Error(`Task worktree ${selected.worktree} is the primary checkout; use a registered non-primary task worktree`);
		}
		let match;
		for (const record of records.slice(1)) {
			if (await canonicalRoot(record, signal) === selected.worktree) {
				match = record;
				break;
			}
		}
		if (!match) {
			throw new Error(`Task worktree ${selected.worktree} is not a registered worktree of the session repository at ${sessionCwd}`);
		}
		if (selected.branch && match.branch !== `refs/heads/${selected.branch}`) {
			throw new Error(`Registered worktree ${selected.worktree} is on ${match.branch || "detached HEAD"}, ` +
				`not branch ${JSON.stringify(selected.branch)}`);
		}
		return selected;
	}

	async function findRegisteredWorktree(headRef, cwd, signal) {
		const records = await worktreeRecords(cwd, signal);
		const primary = records.length ? await canonicalRoot(records[0], signal) : null;
		const matches = records.filter(record => record.branch === `refs/heads/${headRef}`);
		const found = [];
		const unusable = [];
		for (const record of matches) {
			try {
				const candidate = await resolveWorktree(record.root, signal, "registered worktree");
				if (candidate.branch !== headRef) continue;
				if (primary && candidate.worktree === primary) {
					unusable.push({ primary: true, path: candidate.worktree });
					continue;
				}
				found.push(candidate);
			} catch (error) {
				if (signal?.aborted) throw error;
				unusable.push({ path: record.root, error: error.message });
			}
		}
		if (found.length > 1) throw new Error(`PR head branch ${JSON.stringify(headRef)} is checked out in multiple registered worktrees`);
		if (found.length === 1) return found[0];
		const broken = unusable.find(entry => !entry.primary);
		if (broken) {
			throw new Error(`Registered task worktree ${broken.path} for PR head branch ${JSON.stringify(headRef)} is unusable: ` +
				`${broken.error}. Repair or prune it before registering.`);
		}
		const primaryMatch = unusable.find(entry => entry.primary);
		if (primaryMatch) {
			throw new Error(`PR head branch ${JSON.stringify(headRef)} is checked out in the primary checkout ${primaryMatch.path}; ` +
				"use a registered non-primary task worktree");
		}
		throw new Error(`PR head does not match any registered task worktree: no registered worktree has branch ${JSON.stringify(headRef)}. ` +
			"Run the task in a registered worktree on that branch, or move the session there before registering.");
	}

	async function verifyPushDestination({ worktree, branch }, identity, signal) {
		const options = { cwd: worktree, signal, timeout: 5000 };
		let push;
		try {
			push = await git("git", ["rev-parse", "--symbolic-full-name", "@{push}"], options);
		} catch (error) {
			signal?.throwIfAborted();
			throw new Error(`Task branch ${JSON.stringify(branch)} in ${worktree} has no matching push destination`);
		}
		const destination = /^refs\/remotes\/([^/]+)\/(.+)$/u.exec(push.stdout.trim());
		if (destination?.[2] !== branch) {
			throw new Error(`Task branch ${JSON.stringify(branch)} in ${worktree} has no matching push destination`);
		}
		const remote = await git("git", ["remote", "get-url", "--push", "--all", destination[1]], options);
		if (remoteIdentity(remote.stdout) !== `${identity.host}/${identity.repository}`.toLowerCase()) {
			throw new Error(`Task push repository does not match the PR for ${worktree}`);
		}
	}

	async function prTaskOwner(ctx, issue, identity, signal, { worktree: requestedWorktree, verifyPush = true } = {}) {
		const cwd = requestedWorktree ?? ctx.cwd;
		const head = await operations.readPrHead(identity.host, identity.repository, identity.number, cwd, signal);
		if (head?.number !== identity.number || typeof head.ref !== "string" || !head.ref ||
			head.repository?.toLowerCase() !== identity.repository ||
			head.base?.toLowerCase() !== identity.repository) {
			const observed = head
				? `${head.repository ?? "unknown"}#${head.number ?? "unknown"} with head ${JSON.stringify(head.ref ?? null)} and base ${head.base ?? "unknown"}`
				: "unavailable";
			throw new Error(`PR head does not match the task branch and repository: expected ${identity.repository}#${identity.number} ` +
				`in ${identity.repository}, got ${observed}`);
		}
		let selected;
		if (requestedWorktree !== undefined) {
			selected = await resolveWorktree(requestedWorktree, signal);
			if (selected.branch !== head.ref) {
				const branch = selected.branch ? JSON.stringify(selected.branch) : "detached HEAD";
				throw new Error(`PR head does not match the task branch and repository: task worktree ${selected.worktree} ` +
					`is on ${branch}, but PR ${identity.repository}#${identity.number} head is ${JSON.stringify(head.ref)}`);
			}
			await requireRegisteredTaskWorktree(ctx.cwd, selected, signal);
		} else {
			const current = await resolveWorktree(ctx.cwd, signal);
			if (current.branch === head.ref) {
				selected = await requireRegisteredTaskWorktree(ctx.cwd, current, signal);
			} else selected = await findRegisteredWorktree(head.ref, ctx.cwd, signal);
		}
		if (!selected.branch) throw new Error("The task worktree has no attached branch");
		if (verifyPush) await verifyPushDestination(selected, identity, signal);
		return { issue, worktree: selected.worktree, branch: selected.branch };
	}

	async function taskOwner(ctx, signal, { worktree } = {}) {
		const issue = await activeIssue(ctx, "No current undertaking owns this PR");
		const selected = await requireRegisteredTaskWorktree(ctx.cwd,
			await resolveWorktree(worktree ?? ctx.cwd, signal), signal);
		if (!selected.branch) throw new Error("The task worktree has no attached branch");
		return { issue, worktree: selected.worktree, branch: selected.branch };
	}

	async function legacyPrAdmission(ctx, key, signal) {
		const match = /^pr:([^/]+)\/([^/]+)\/([^#]+)#([1-9][0-9]*):run:/iu.exec(key);
		if (!match) throw new Error("Invalid PR obligation key");
		const names = new RegExp(`^(?:keep-current-${match[4]}|ci-${match[4]}-.+)$`, "u");
		const options = { signal, timeout: 5000, env: { ...process.env, LC_ALL: "C", GIT_TERMINAL_PROMPT: "0" } };
		let common;
		try {
			const result = await git("git", ["-C", ctx.cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"], options);
			common = await realpath(result.stdout.trim());
		} catch (error) {
			if (!/not a git repository/iu.test(String(error.stderr ?? ""))) throw new Error("Cannot inspect legacy Git currency state");
			common = null;
		}
		const actors = await operations.collectRmbServices(ctx, signal);
		const services = [];
		for (const actor of actors) {
			const name = actor?.key ?? actor?.name ?? actor?.unit ?? null;
			const state = actor?.status ?? actor?.state ?? null;
			let repositories = [];
			if (typeof name === "string" && names.test(name) && !["stopped", "exited", "failed", "cancelled"].includes(state)) {
				try {
					if (typeof actor.cwd !== "string") throw new Error("No worktree");
					const listed = await git("git", ["-C", actor.cwd, "remote"], options);
					const remoteNames = listed.stdout.trim().split("\n").filter(Boolean);
					for (const remote of remoteNames) {
						const urls = await git("git", ["-C", actor.cwd, "remote", "get-url", "--all", remote], options);
						repositories.push(...urls.stdout.trim().split("\n").filter(Boolean).map(url => remoteIdentity(url) ?? null));
					}
					if (!repositories.length) repositories = [null];
				} catch {
					repositories = [null];
				}
			}
			services.push({ name, state, repositories });
		}
		return { legacy_common: common, legacy_services: services };
	}

	async function registrationOwner(ctx, key, request, signal) {
		if (key.startsWith("pr:") && ["currency", "ci", "review", "landing"].includes(request.responsibility)) {
			const identity = prIdentity(key);
			const route = routing();
			const issue = route?.describe(ctx).undertaking?.issue;
			if (Number.isSafeInteger(issue)) {
				if (!await route.ownsIssue(ctx, issue)) throw new Error("Undertaking ownership is not active");
				return prTaskOwner(ctx, issue, identity, signal, {
					verifyPush: request.command?.authority === "clean-branch-update",
				});
			}
			return { issue: null, worktree: null, branch: null };
		}
		if (key.startsWith("review-cycle:") && request.responsibility === "review") {
			const route = routing();
			const issue = route?.describe(ctx).undertaking?.issue;
			if (Number.isSafeInteger(issue) && !await route.ownsIssue(ctx, issue)) throw new Error("Undertaking ownership is not active");
			return { issue: Number.isSafeInteger(issue) ? issue : null, worktree: null, branch: null };
		}
		if (key.startsWith("embark:") && request.responsibility === "epic") {
			const state = embarkState(ctx);
			const subject = /#([1-9][0-9]*):run:/u.exec(key);
			const issue = state?.status === "satisfied" && subject && Number(subject[1]) === state.target.number
				? state.target.number : null;
			return { issue, worktree: null, branch: null };
		}
		return undefined;
	}

	async function registerOwned(ctx, registration, signal) {
		const { issue, key, request } = registration;
		let generation = null;
		if (issue !== null) {
			({ generation } = await native(ctx, { owner_issue_generation: { issue } }, signal));
			if (!Number.isSafeInteger(generation) || generation < 0) throw new Error("Cannot verify the issue stop generation");
			if (key.startsWith("embark:")) {
				const state = embarkState(ctx);
				if (state?.status !== "satisfied" || state.target.number !== issue) throw new Error("Epic ownership changed during registration");
			} else if (!await routing().ownsIssue(ctx, issue)) {
				throw new Error("Undertaking ownership changed during registration");
			}
		}
		signal.throwIfAborted();
		return operations.registerOwnedRmb(ctx, pi, { ...registration, generation }, signal);
	}

	async function registerPr(ctx, url, signal, requestedWorktree) {
		if (!await establish(ctx, signal)) throw new Error(coverage?.error ?? "Native Omp session binding is unavailable");
		const active = lifetime.signal;
		const requestSignal = signal ? AbortSignal.any([active, signal]) : active;
		const identity = pullRequestIdentity(url);
		const issue = await activeIssue(ctx, "No current undertaking owns this PR");
		const owner = await prTaskOwner(ctx, issue, {
			host: identity.host.toLowerCase(), repository: identity.repository.toLowerCase(), number: identity.number,
		}, requestSignal, { worktree: requestedWorktree, verifyPush: true });
		const existing = await native(ctx, { owner_pr_find: { identity: identity.identity } }, requestSignal);
		let key;
		if (existing.owner) {
			if (existing.owner.stopped || existing.owner.issue !== owner.issue ||
				existing.owner.worktree !== owner.worktree || existing.owner.branch !== owner.branch ||
				(existing.owner.authority !== null && existing.owner.authority !== "clean-branch-update")) {
				throw new Error("The existing PR obligation has different ownership, authority or controls");
			}
			key = existing.owner.key;
		} else {
			key = `pr:${identity.host.toLowerCase()}/${identity.repository.toLowerCase()}#${identity.number}:run:${randomUUID()}`;
		}
		const request = { responsibility: "currency", command: { op: "register", authority: "clean-branch-update",
			plan: { next: "reconcile", due: Date.now() } } };
		const legacy = await legacyPrAdmission(ctx, key, requestSignal);
		await registerOwned(ctx, { key, ...owner, request, pr_coverage: true, ...legacy }, requestSignal);
		if (active.aborted) throw new Error("Omp session changed during PR registration; inspect the existing obligation before retrying");
		await trigger?.();
		return key;
	}

	pi.registerTool({
		name: "daily_driver_watch",
		label: "Remembrancer obligations",
		description: "Forward an rmb obligation request. Use migration-status to inspect legacy cutover; legacy watch actions are retired. Epic runs: command op find with key embark:<host>/<owner>/<repo>#<number> lists run keys and revisions across sessions; inspect, stop and adopt (op adopt with revision) accept an exact prior-session epic run key.",
		parameters: z.object({ action: z.string(), key: z.string(), request: z.string().optional() }),
		execute: async (_id, params, signal, _update, ctx) => {
			try {
				if (params.action === "migration-status") {
					coverage = undefined;
					await establish(ctx, signal);
					const result = coverage ?? { ready: false, error: "Native Omp session binding is not yet available." };
					return { content: [{ type: "text", text: JSON.stringify(result) }], details: result };
				}
				if (params.action !== "rmb") throw new Error("Legacy watch actions are retired; use the Remembrancer rmb route.");
				if (!await establish(ctx, signal)) throw new Error(coverage?.error ?? "Native Omp session binding is not yet available.");
				const active = lifetime.signal;
				const requestSignal = signal ? AbortSignal.any([active, signal]) : active;
				let request;
				try { request = JSON.parse(params.request); } catch { throw new Error("Invalid rmb request JSON"); }
				let reply;
				if (request?.command?.op === "register") {
					const owner = await registrationOwner(ctx, params.key, request, requestSignal);
					if (owner) {
						const legacy = params.key.startsWith("pr:")
							? await legacyPrAdmission(ctx, params.key, requestSignal) : {};
						reply = await registerOwned(ctx, { key: params.key, ...owner, request, ...legacy }, requestSignal);
					} else {
						reply = await operations.invokeRmb(ctx, params, requestSignal, pi);
					}
				} else reply = await operations.invokeRmb(ctx, params, requestSignal, pi);
				if (reply.refresh && !active.aborted) await trigger();
				if (active.aborted) throw new Error("Omp session changed during the request.");
				return { content: [{ type: "text", text: JSON.stringify(reply) }], details: reply, ...(reply.error ? { isError: true } : {}) };
			} catch (error) {
				return { content: [{ type: "text", text: `Remembrancer operation failed: ${error.message}` }], details: { error: error.message }, isError: true };
			}
		},
	});

	for (const event of ["session_start", "session_switch", "session_branch", "session_tree", "session_compact", "session_clear"]) {
		pi.on(event, (_event, ctx) => { reset(); void resume(ctx); });
	}
	pi.on("session_shutdown", () => reset(true));
	pi.on("message_end", (_event, ctx) => {
		if (!trigger && ctx.sessionManager?.getSessionId?.() === session) void resume(ctx);
	});
	pi.on("agent_end", (event, ctx) => {
		if (!event.willContinue && !trigger && ctx.sessionManager?.getSessionId?.() === session) {
			coverage = undefined;
			return resume(ctx);
		}
	});
	pi.events?.on("daily-driver:rmb-result", event => {
		if (!current || event?.sessionId !== session) return;
		if (trigger) return trigger({ hints: event.hints });
		if (Array.isArray(event.hints)) pendingHints.push(...event.hints);
		return resume(current);
	});
	pi.on("context", ({ messages }) => {
		const filtered = messages.filter(message => !isLegacyWake(message));
		if (filtered.length !== messages.length) return { messages: filtered };
	});
	return { establish, resume, native, registerPr, taskOwner, get coverage() { return coverage; } };
}
