#!/usr/bin/env node
/**
 * Behavioural check for the Omp runtime adapter (extensions/daily-driver.js).
 *
 * Imports the extension factory with a fake `ExtensionAPI` and asserts the
 * runtime-adapter contract #145 delivers:
 *
 *   - Omp's `ask` tool is blocked with actionable text;
 *   - direct writes, edits, and every Git command that rewrites the working
 *     tree — checkout, switch, reset, restore, stash, merge, rebase, pull,
 *     apply, am, cherry-pick, revert, clean — in a primary worktree are blocked;
 *   - attached and detached non-primary file mutations, worktree creation,
 *     detached branch attachment, non-Git paths, and synthetic devices pass;
 *   - a mutation the guard cannot place in a repository is refused, the way
 *     one it cannot ask Git about is;
 *   - a subcommand that is a configured alias is read as the command it
 *     expands to, and one whose expansion the guard cannot read is refused
 *     where it would reach the primary;
 *   - daily_driver_set_session_title calls pi.setSessionName;
 *   - daily_driver_get_session reads the session manager's id and the model;
 *   - daily_driver_schedule emits exactly one reminder after its delay and
 *     returns a triggerId;
 *   - daily_driver_cancel_schedule cancels a live trigger (no emission) and
 *     returns clean false for an unknown or already-fired id.
 *
 * Credential-free, dependency-free, deterministic: it uses fake managed
 * timers, so it never waits on real time. Run from the repository root:
 *
 *     node scripts/check-omp-extension.mjs
 */

import assert from "node:assert/strict";
import { execFile, execFileSync, spawn, spawnSync } from "node:child_process";
import {
	chmodSync,
	existsSync,
	mkdirSync,
	mkdtempSync,
	readFileSync,
	readdirSync,
	realpathSync,
	rmSync,
	symlinkSync,
	writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { MODEL_CLASS_ROLE_DEFAULTS, MODEL_CLASS_ROLE_TAGS, installModelClassDefaults } from "../extensions/role-default-helper.mjs";
import { getModelInstructions } from "../extensions/model-instructions.mjs";

import { delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import registerUndertakingRoutingChecks from "./undertaking-routing-cases.mjs";
import registerNotificationPolicyChecks from "./notification-policy-cases.mjs";


const here = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(here, "..");
const EXTENSION = resolve(ROOT, "extensions", "daily-driver.js");
const isolatedRmbRoot = mkdtempSync(resolve(tmpdir(), "daily-driver-rmb-fixture-"));
const fixtureRmb = resolve(isolatedRmbRoot, "rmb");
writeFileSync(fixtureRmb, "#!/bin/sh\ncat >/dev/null\necho '{\"version\":1,\"allow\":true,\"inspection\":{},\"deadline\":null}'\n", { mode: 0o755 });

/** A controllable fake managed timer, mirroring ctx.setTimeout/clearTimer. */
function fakeTimers() {
	const pending = new Map(); // id -> { fn, args, delay, seq }
	let nextId = 1;
	let now = 0;

	function setTimeout(fn, delay, ...args) {
		const id = nextId++;
		pending.set(id, { fn, args, delay: now + delay, seq: id });
		return id;
	}

	function clearTimer(id) {
		pending.delete(id);
	}

	/** Managed timers are cleared by the runtime on session shutdown. */
	function clearAll() {
		pending.clear();
	}

	/** Advance the clock by ms and fire every due timer exactly once. */
	function advance(ms) {
		now += ms;
		const due = [...pending.values()]
			.filter((t) => t.delay <= now)
			.sort((a, b) => a.seq - b.seq)
			.map((t) => {
				pending.delete(t.seq);
				return t;
			});
		for (const t of due) t.fn(...t.args);
		return due.map((t) => t.seq);
	}

	return { setTimeout, clearTimer, clearAll, pending, nextId: () => nextId, advance };
}

/**
 * Build a fake ExtensionAPI. `pi.on` records handlers by event; registered
 * tools, session entries, statuses, and timers remain observable offline.
 */
function fakeApi(overrides = {}) {
	const handlers = new Map();
	const calls = { sessionNames: [], sent: [], entries: [...(overrides.entries ?? [])], statuses: [], sessionName: overrides.sessionName };
	const tools = new Map();
	const timers = fakeTimers();

	// A chainable fake zod that mirrors the Omp (omptype-backed) zod surface the
	// adapter actually targets: z.string, z.array, z.number().int().min().max(),
	// and z.object returning the spec keyed by name. It deliberately excludes
	// `z.integer` so a schema written against real Zod's alias fails here too.
	function schemaNode(meta = {}) {
		return {
			describe(desc) {
				return schemaNode({ ...meta, desc });
			},
			min(n) {
				return schemaNode({ ...meta, min: n });
			},
			optional() {
				return schemaNode({ ...meta, optional: true });
			},
			max(n) {
				return schemaNode({ ...meta, max: n });
			},
			int() {
				return schemaNode({ ...meta, int: true });
			},
			_meta: () => meta,
		};
	}
	const zod = {
		object(spec) {
			return Object.defineProperty(spec, "optional", {
				value: () => schemaNode({ type: "object", spec, optional: true }),
			});
		},
		string: () => schemaNode({ type: "string" }),
		array: (item) => schemaNode({ type: "array", item }),
		number: () => schemaNode({ type: "number" }),
		boolean: () => schemaNode({ type: "boolean" }),
		// No `z.integer` — intentional, so an `.integer()` misuse is caught.
	};

	const pi = {
		zod,
		on(event, handler) {
			const registered = handlers.get(event) ?? [];
			registered.push(handler);
			handlers.set(event, registered);
		},
		registerTool(def) {
			tools.set(def.name, def);
		},
		registerCommand() {},
		getActiveTools: () => ["read", "write"],
		getAllTools: () => [...tools.values()],
		async appendEntry(customType, data) {
			calls.entries.push({ type: "custom", customType, data });
		},
		async setSessionName(name) {
			calls.sessionNames.push(name);
			calls.sessionName = name;
		},
		sendMessage(msg, opts) {
			calls.sent.push({ msg, opts });
		},
		setTimeout: timers.setTimeout,
		clearTimer: timers.clearTimer,
		...overrides,
	};

	const fire = (event, payload, ctx) => {
		const registered = handlers.get(event);
		if (!registered) return undefined;
		let firstResult;
		function dispatch(start) {
			for (let index = start; index < registered.length; index++) {
				const result = registered[index](payload, ctx);
				if (typeof result?.then === "function") {
					return Promise.resolve(result).then((value) => {
						if (event === "tool_call" && value?.block) return value;
						firstResult ??= value;
						return dispatch(index + 1);
					});
				}
				if (event === "tool_call" && result?.block) return result;
				firstResult ??= result;
			}
			return firstResult;
		}
		return dispatch(0);
	};

	return { pi, rec: calls, tools, timers, fire };
}


const results = [];
let failures = 0;
const checks = [];

async function check(name, fn) {
	checks.push(
		(async () => {
			try {
				await fn();
				results.push(`ok   ${name}`);
			} catch (err) {
				failures++;
				results.push(`FAIL ${name}: ${err.message}`);
			}
		})(),
	);
}

// Load the factory once. It is a default export function; importing the
// module gives us the factory plus its exported constants.
const module_ = await import(EXTENSION);
assert.equal(typeof module_.default, "function", "extension must export a default factory");
const {
	ASK_BLOCK_REASON,
	GIT_UNAVAILABLE_BLOCK_REASON,
	REMINDER_CUSTOM_TYPE,
	TITLE_BLOCK_REASON,
	UNANCHORED_PATH_BLOCK_REASON,
	UNREADABLE_COMMAND_BLOCK_REASON,
	WORKTREE_BLOCK_REASON,
	default: dailyDriverExtension,
} = module_;

function makeSession(overrides = {}, dependencies = {}) {
	const { pi, rec, tools, timers, fire } = fakeApi(overrides);
	const rmbAvailability = dependencies.rmbAvailability ?? {
		ensureAvailable: async () => fixtureRmb,
		waitForAvailability: async signal => {
			signal?.throwIfAborted();
			return fixtureRmb;
		},
		reportUnavailable() {},
	};
	dailyDriverExtension(pi, {
		...dependencies,
		rmbDependencies: { availability: rmbAvailability, ...dependencies.rmbDependencies },
		notificationDependencies: { lookup: () => ({ override() {} }), ...dependencies.notificationDependencies },
	});
	return { rec, tools, timers, fire, pi };
}

function runGit(cwd, ...args) {
	return execFileSync("git", ["-C", cwd, ...args], {
		encoding: "utf8",
		stdio: ["ignore", "pipe", "pipe"],
	});
}

/** A primary checkout, attached and detached worktrees, and a non-Git path. */
function makeWorktreeFixture() {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-extension-"));
	const primary = resolve(root, "primary");
	const task = resolve(root, "task");
	const secondTask = resolve(root, "second-task");
	const detached = resolve(root, "detached");
	const outside = resolve(root, "outside");
	mkdirSync(primary);
	mkdirSync(outside);
	runGit(primary, "init", "-b", "master");
	runGit(primary, "config", "user.name", "Extension Check");
	runGit(primary, "config", "user.email", "extension-check@example.invalid");
	writeFileSync(resolve(primary, "tracked.txt"), "primary\n");
	runGit(primary, "add", "tracked.txt");
	runGit(primary, "commit", "-m", "Initial fixture");
	// Configured aliases, which rename a guarded subcommand into a word no
	// recognizer set holds. Repository config is shared with every worktree
	// cut from it, so the task worktree carries the same aliases.
	runGit(primary, "config", "alias.co", "checkout");
	runGit(primary, "config", "alias.sw", "switch");
	runGit(primary, "config", "alias.undo", "reset --hard");
	runGit(primary, "config", "alias.lg", "log --oneline");
	runGit(primary, "config", "alias.elsewhere", "-C . switch");
	runGit(primary, "config", "alias.chain", "co");
	runGit(primary, "config", "alias.visual", "!git switch master");
	runGit(primary, "config", "alias.loop", "hoop");
	runGit(primary, "config", "alias.hoop", "loop");
	runGit(primary, "branch", "feature/worktree-guard");
	runGit(primary, "branch", "feature/second-task");
	runGit(primary, "worktree", "add", secondTask, "feature/second-task");
	runGit(primary, "worktree", "add", task, "feature/worktree-guard");
	runGit(primary, "worktree", "add", "--detach", detached);
	const primaryFileLink = resolve(task, "primary-file-link.txt");
	symlinkSync(resolve(primary, "tracked.txt"), primaryFileLink);
	const primaryDirectoryLink = resolve(task, "primary-directory-link");
	symlinkSync(primary, primaryDirectoryLink, "dir");
	// A symlinked route to the task worktree: a symlinked worktrees root, a
	// symlinked home, `/tmp` on macOS. A `cd` through one really does arrive.
	const taskLink = resolve(root, "task-link");
	symlinkSync(task, taskLink);
	return {
		root,
		primary,
		task,
		secondTask,
		taskLink,
		detached,
		outside,
		primaryFileLink,
		primaryDirectoryLink,
	};
}

const worktrees = makeWorktreeFixture();

/**
 * A checkout whose worktree listing carries two stale records — a worktree
 * removed from disk, and one whose path is now an ordinary file — both
 * ordered before a live detached worktree, so they are read first during
 * classification. Git fails the same way on each.
 */
function makeStaleWorktreeFixture() {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-stale-"));
	const primary = resolve(root, "primary");
	const gone = resolve(root, "agone");
	const goneFile = resolve(root, "bgonefile");
	const detached = resolve(root, "zdetached");
	mkdirSync(primary);
	runGit(primary, "init", "-b", "master");
	runGit(primary, "config", "user.name", "Extension Check");
	runGit(primary, "config", "user.email", "extension-check@example.invalid");
	writeFileSync(resolve(primary, "tracked.txt"), "primary\n");
	runGit(primary, "add", "tracked.txt");
	runGit(primary, "commit", "-m", "Initial fixture");
	runGit(primary, "worktree", "add", "-b", "feature/gone", gone);
	runGit(primary, "worktree", "add", "-b", "feature/gone-file", goneFile);
	runGit(primary, "worktree", "add", "--detach", detached);
	rmSync(gone, { recursive: true, force: true });
	rmSync(goneFile, { recursive: true, force: true });
	writeFileSync(goneFile, "a file where a worktree was\n");
	return { root, primary, detached };
}

const staleWorktrees = makeStaleWorktreeFixture();

/**
 * A bare repository. Git locates it but answers that the operation must be
 * run in a work tree, which is an answer the guard acts on rather than a
 * failure to answer.
 */
function makeBareRepository() {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-bare-"));
	runGit(root, "init", "--bare", "-b", "master");
	return root;
}

const bareRepository = makeBareRepository();

/**
 * A detached primary checkout — the shape `setup.sh detached` builds, and the
 * ordinary shape of a CI checkout — plus one attached task worktree, which is
 * where a session that must not reach back into that primary sits.
 */
function makeDetachedPrimaryFixture() {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-detached-"));
	const primary = resolve(root, "primary");
	const task = resolve(root, "task");
	mkdirSync(primary);
	runGit(primary, "init", "-b", "master");
	runGit(primary, "config", "user.name", "Extension Check");
	runGit(primary, "config", "user.email", "extension-check@example.invalid");
	writeFileSync(resolve(primary, "tracked.txt"), "primary\n");
	runGit(primary, "add", "tracked.txt");
	runGit(primary, "commit", "-m", "Initial fixture");
	runGit(primary, "switch", "--detach");
	runGit(primary, "worktree", "add", "-b", "feature/detached-task", task);
	return { root, primary, task };
}

const detachedPrimary = makeDetachedPrimaryFixture();

// --- task-class defaults are installed at session start ---------------------
const modelClassSettings = new Map();
function fakeModelClassSettings(cwd) {
	if (modelClassSettings.has(cwd)) return modelClassSettings.get(cwd).settings;
	const state = { modelRoles: {}, modelTags: {}, mutations: [] };
	state.settings = {
		getModelRole: (role) => state.modelRoles[role],
		overrideModelRoles: (roles) => {
			Object.assign(state.modelRoles, roles);
			state.mutations.push(["roles", roles]);
		},
	};
	modelClassSettings.set(cwd, state);
	return state.settings;
}
const fakeModelTagsSetting = {
	get(settings) {
		const state = [...modelClassSettings.values()].find((candidate) => candidate.settings === settings);
		assert.ok(state, "model-tag handle receives the settings instance");
		return state.modelTags;
	},
	override(settings, tags) {
		const state = [...modelClassSettings.values()].find((candidate) => candidate.settings === settings);
		assert.ok(state, "model-tag handle receives the settings instance");
		Object.assign(state.modelTags, tags);
		state.mutations.push(["tags", tags]);
	},
};

check("session_start uses Omp's model-tag handle and does not restore a cleared role", async () => {
	const s = makeSession(
		{ settingsManagerFactory: fakeModelClassSettings },
		{ modelTagsSetting: fakeModelTagsSetting },
	);
	const ctx = { cwd: "/fixture", sessionManager: { getSessionId: () => "model-settings-session", getBranch: () => s.rec.entries, getEntries: () => s.rec.entries } };
	await s.fire("session_start", {}, ctx);
	const state = modelClassSettings.get("/fixture");
	assert.equal(state.settings.get, undefined, "Omp Settings does not expose generic get");
	assert.deepEqual(state.modelRoles, MODEL_CLASS_ROLE_DEFAULTS);
	assert.deepEqual(state.modelTags, MODEL_CLASS_ROLE_TAGS);
	assert.equal(state.mutations.filter(([kind]) => kind === "roles").length, 1);
	assert.equal(state.mutations.filter(([kind]) => kind === "tags").length, 1);

	state.modelRoles.routine = "";
	await s.fire("session_start", {}, ctx);
	assert.equal(state.modelRoles.routine, "", "same settings instance is not initialized twice");
});

// --- model-family instruction delivery --------------------------------------
const GPT_DIRECTIVE = readFileSync(join(ROOT, "rules", "model-families", "gpt.md"), "utf8").trim();

check("model-family registry matches final model segment, independent of provider", () => {
	for (const id of ["gpt-6-luna", "gateway/gpt-6-luna", "provider-a/gpt-6-luna"]) {
		assert.equal(getModelInstructions(id), GPT_DIRECTIVE, id);
	}
	for (const id of ["gptish-6", "openai/gptish-6", "claude-4", "gateway/claude-4", null, undefined, ""]) {
		assert.equal(getModelInstructions(id), undefined, String(id));
	}
});
check("model-family fragments load only on matching use and stay cached", async () => {
	const root = mkdtempSync(join(tmpdir(), "model-instructions-"));
	try {
		const extensionDirectory = join(root, "extensions");
		mkdirSync(extensionDirectory);
		const fixtureModule = join(extensionDirectory, "model-instructions.mjs");
		writeFileSync(fixtureModule, readFileSync(join(ROOT, "extensions", "model-instructions.mjs"), "utf8"));
		const { getModelInstructions: getFixtureInstructions } = await import(pathToFileURL(fixtureModule).href);
		assert.equal(getFixtureInstructions("claude-4"), undefined, "nonmatching models do not read a fragment");

		const fragmentPath = join(root, "rules", "model-families", "gpt.md");
		mkdirSync(dirname(fragmentPath), { recursive: true });
		writeFileSync(fragmentPath, "fixture GPT fragment");
		assert.equal(getFixtureInstructions("gateway/gpt-6-luna"), "fixture GPT fragment");
		rmSync(fragmentPath);
		assert.equal(getFixtureInstructions("gpt-6-luna"), "fixture GPT fragment", "the matching registry entry caches its first successful read");
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
});


check("Omp appends model-family instructions from each event's active model", async () => {
	const s = makeSession();
	const parentSystemPrompt = ["existing parent system content"];
	const parent = { model: { id: "gpt-6-luna", provider: "provider-a" } };
	const parentResult = await s.fire("before_agent_start", { prompt: "parent", systemPrompt: parentSystemPrompt }, parent);
	assert.deepEqual(parentSystemPrompt, ["existing parent system content"]);
	assert.deepEqual(parentResult, { systemPrompt: ["existing parent system content", GPT_DIRECTIVE] });

	const childSystemPrompt = ["unrelated child instruction"];
	const childResult = await s.fire("before_agent_start", { prompt: "child", systemPrompt: childSystemPrompt }, {
		model: { id: "claude-4", provider: "provider-b" },
	});
	assert.deepEqual(childSystemPrompt, ["unrelated child instruction"]);
	assert.equal(childResult, undefined);

	const switched = { model: { id: "gateway/gpt-6-luna", provider: "provider-b" } };
	const firstTurn = ["keep this content"];
	const firstResult = await s.fire("before_agent_start", { prompt: "turn one", systemPrompt: firstTurn }, switched);
	assert.deepEqual(firstTurn, ["keep this content"]);
	assert.deepEqual(firstResult, { systemPrompt: ["keep this content", GPT_DIRECTIVE] });

	switched.model = { id: "claude-4", provider: "provider-a" };
	const secondTurn = ["keep this content"];
	const secondResult = await s.fire("before_agent_start", { prompt: "turn two", systemPrompt: secondTurn }, switched);
	assert.deepEqual(secondTurn, ["keep this content"]);
	assert.equal(secondResult, undefined);

	switched.model = { id: "gpt-6-luna", provider: "provider-a" };
	const thirdTurn = ["keep this content"];
	const thirdResult = await s.fire("before_agent_start", { prompt: "turn three", systemPrompt: thirdTurn }, switched);
	assert.deepEqual(thirdTurn, ["keep this content"]);
	assert.deepEqual(thirdResult, { systemPrompt: ["keep this content", GPT_DIRECTIVE] });

	const noModelPrompt = ["existing content"];
	await s.fire("before_agent_start", { prompt: "unknown", systemPrompt: noModelPrompt }, {});
	assert.deepEqual(noModelPrompt, ["existing content"]);
});

check("one event receives no duplicate model-family fragment", async () => {
	const s = makeSession();
	const prompt = ["existing content", GPT_DIRECTIVE];
	const result = await s.fire("before_agent_start", { prompt: "same event", systemPrompt: prompt }, {
		model: { id: "vendor/gpt-6-luna" },
	});
	assert.deepEqual(prompt, ["existing content", GPT_DIRECTIVE]);
	assert.equal(result, undefined);
});

// --- ask is blocked; another tool passes ------------------------------------
check("ask tool is blocked with actionable reason", () => {
	const s = makeSession();
	const toolCtx = { cwd: "/tmp", ui: {} };
	const decision = s.fire("tool_call", { type: "tool_call", toolCallId: "t1", toolName: "ask", input: { questions: [] } }, toolCtx);
	assert.deepEqual(decision, { block: true, reason: ASK_BLOCK_REASON });
	assert.match(ASK_BLOCK_REASON, /do not retry/i, "reason tells the model not to retry");
	assert.match(ASK_BLOCK_REASON, /chat reply/i, "reason tells the model to ask in chat");
	assert.match(ASK_BLOCK_REASON, /recommend/i, "reason tells the model to name a recommendation");
});

check("a tool other than ask passes through", async () => {
	const s = makeSession();
	const toolCtx = { cwd: "/tmp", ui: {} };
	const decision = s.fire("tool_call", { type: "tool_call", toolCallId: "t2", toolName: "bash", input: { command: "true" } }, toolCtx);
	assert.equal(decision, undefined, "non-ask tool must not be blocked");
});

// --- the title gate: the first issue comment and first dispatch wait -------
const ISSUE_TITLE = "#52 Rotate the Aurora access token";
const EPIC_TITLE = "⛵ EPIC #12 Rotate the tokens";
const GH_COMMENT = "gh issue comment 52 -b 'Claiming it.'";
const GH_COMMENT_ARGS = ["issue", "comment", "52", "-b", "Claiming it."];
/** One attributed non-comment report, which both title gates admit. */
const GH_REPORT_SHELL = `daily_driver_gh_write -j ${
	JSON.stringify(JSON.stringify({
		args: ["issue", "create", "--repo", "jmcvetta/daily-driver", "--label", "bug",
			"--title", "Title recovery blocked", "--body", "Failure details"],
	}))
}`;

/** A tool context whose session reads `name`; `undefined` is an unnamed session. */
function namedCtx(name) {
	return { cwd: "/tmp", ui: {}, sessionManager: { getSessionName: () => name } };
}

/** A main-session context whose title and persisted branch entries are mutable. */
function startupCtx(session, sessionId = "main-session", agentKind = "main") {
	return {
		cwd: "/tmp",
		ui: {},
		agent: { kind: agentKind },
		sessionManager: {
			getSessionId: () => sessionId,
			getSessionName: () => session.rec.sessionName,
			getBranch: () => session.rec.entries,
			getEntries: () => session.rec.entries,
		},
	};
}

const epicMetadata = `# Issue #582: Enforce epic titling
State: OPEN
Labels: task, epic
URL: https://github.com/example/project/issues/582

## Body
embark 999 is quoted issue text.
`;

/** Return the custom state recorded for an active-session fixture. */
function startupState(session) {
	return session.rec.entries.filter((entry) => entry.customType === "daily-driver-embark-title").at(-1)?.data?.state;
}

let nextTitleCall = 1;

/** Drive the canonical issue read and deliver its real-shaped result. */
function deliverEpicRead(session, ctx, issue = epicMetadata, callId = "epic-read", path = "issue://582") {
	session.fire("tool_call", {
		type: "tool_call",
		toolName: "read",
		toolCallId: callId,
		input: { path },
	}, ctx);
	session.fire("tool_result", {
		type: "tool_result",
		toolName: "read",
		toolCallId: callId,
		input: { path },
		content: [{ type: "text", text: issue }],
		isError: false,
	}, ctx);
}
/** This prevents an explicit embark from reaching dispatch before the epic title is fixed. */
check("explicit embark is gated at the requested epic read and title", async () => {
	const s = makeSession();
	const ctx = startupCtx(s);
	await s.tools.get("daily_driver_set_session_title").execute(
		"stale",
		{ title: "⛵ EPIC #999 Old epic title" },
		undefined,
		undefined,
		namedCtx(undefined),
	);
	s.fire("input", { text: "embark 582. No agent is currently working on it.", source: "rpc" }, ctx);
	assert.equal(startupState(s).status, "awaiting");
	assert.equal(titleCall(s, "task", {}, ctx).block, true);
	const docsBeforeIdentity = titleCall(s, "read", { path: "skill://session-title" }, ctx);
	assert.equal(docsBeforeIdentity, undefined);
	deliverEpicRead(s, ctx);
	assert.equal(startupState(s).status, "required");
	assert.equal(titleCall(s, "read", { path: "skills/undertake/SKILL.md" }, ctx), undefined);
	const blocked = titleCall(s, "task", {}, ctx);
	assert.match(blocked.reason, /#582: "Enforce epic titling"/);
	assert.equal(titleCall(s, "write", {
		path: "xd://daily_driver_set_session_title",
		content: JSON.stringify({ title: "⛵ EPIC #999 Wrong epic" }),
	}, ctx).block, true);
	assert.equal(titleCall(s, "write", {
		path: "xd://daily_driver_set_session_title",
		content: JSON.stringify({ title: "⛵ EPIC #582 Enforce epic titling" }),
	}, ctx), undefined);
	const setter = s.tools.get("daily_driver_set_session_title");
	const rejected = await setter.execute("wrong", { title: "#582 Enforce epic titling" }, undefined, undefined, ctx);
	assert.equal(rejected.isError, true);
	assert.equal(s.rec.sessionNames.length, 1, "the old title call did not change the active epic title");
	const titled = await setter.execute(
		"right",
		{ title: "⛵ EPIC #582 Enforce epic titling" },
		undefined,
		undefined,
		ctx,
	);
	assert.equal(titled.details.titled, "⛵ EPIC #582 Enforce epic titling");
	assert.equal(s.rec.sessionName, "⛵ EPIC #582 Enforce epic titling");
	assert.equal(startupState(s).status, "satisfied");
	assert.equal(titleCall(s, "read", { path: "skills/undertake/SKILL.md" }, ctx), undefined);
});

/** A setter call whose rename does not take effect must not satisfy the startup barrier. */
check("recovery admission and a returned setter cannot replace matching name readback", async () => {
	let renameCalls = 0;
	const s = makeSession({ setSessionName: async () => { renameCalls++; } });
	const ctx = startupCtx(s);
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx);
	const pending = structuredClone(startupState(s));
	for (const [tool, input] of [
		["bash", { command: "daily_driver_set_session_title '⛵ EPIC #582 Enforce epic titling'" }],
		["eval", { language: "js", code: "await tool.daily_driver_set_session_title({title: '⛵ EPIC #582 Enforce epic titling'});" }],
	]) {
		assert.equal(titleCall(s, tool, input, ctx), undefined);
		await s.tools.get("daily_driver_set_session_title").execute(
			"unapplied-title", { title: "⛵ EPIC #582 Enforce epic titling" }, undefined, undefined, ctx,
		);
		assert.deepEqual(startupState(s), pending);
		assert.equal(s.rec.sessionName, undefined);
		assert.equal(titleCall(s, "task", {}, ctx).block, true);
	}
	assert.equal(renameCalls, 2, "the admitted routes still reach the real title executor");
});

/** Recovery admission must not certify identity or stand in for a successful rename. */
check("literal shell and eval recovery stays pending until the real setter succeeds", async () => {
	for (const number of [582, 947]) {
		const title = `⛵ EPIC #${number} Enforce epic titling`;
		for (const [tool, input] of [
			["bash", { command: `daily_driver_set_session_title '${title}'` }],
			["bash", { command: `daily_driver_set_session_title "${title}"` }],
			["bash", { command: `daily_driver_set_session_title -j '${JSON.stringify({ title })}'` }],
			["bash", { command: `daily_driver_set_session_title --json '${JSON.stringify({ title })}'` }],
			["bash", { command: `daily_driver_set_session_title --help && daily_driver_set_session_title '${title}'` }],
			["bash", { command: `daily_driver_set_session_title --help && daily_driver_set_session_title -j '${JSON.stringify({ title })}'` }],
			["eval", { language: "js", code: `await tool.daily_driver_set_session_title({title: '${title}'});` }],
			["eval", { language: "js", code: ` \nawait tool.daily_driver_set_session_title ( { title : "${title}" } ) \n` }],
		]) {
			const s = makeSession();
			const ctx = startupCtx(s);
			s.fire("input", { text: `embark ${number}`, source: "rpc" }, ctx);
			deliverEpicRead(s, ctx, epicMetadata.replaceAll("582", String(number)), "epic-read", `issue://${number}`);
			const pending = structuredClone(startupState(s));
			const label = `${tool}: ${JSON.stringify(input)}`;
			assert.equal(titleCall(s, tool, input, ctx), undefined, label);
			assert.deepEqual(startupState(s), pending, label);
			assert.equal(s.rec.sessionName, undefined, label);
			assert.deepEqual(s.rec.sessionNames, [], label);
			assert.equal(titleCall(s, "task", { tasks: [] }, ctx).block, true, label);
			const result = await s.tools.get("daily_driver_set_session_title").execute(
				"recovered-title", { title }, undefined, undefined, ctx,
			);
			assert.equal(result.isError, undefined, label);
			assert.equal(result.details.titled, title, label);
			assert.deepEqual(s.rec.sessionNames, [title], label);
			assert.equal(s.rec.sessionName, title, label);
			assert.equal(startupState(s).status, "satisfied", label);
			assert.equal(titleCall(s, "task", { tasks: [] }, ctx), undefined, label);
			assert.equal(titleCall(s, "read", { path: "README.md" }, ctx), undefined, label);
			assert.equal(titleCall(s, "write", { path: "/tmp/embark-notes.md", content: "ready" }, ctx), undefined, label);
		}
	}
});

/** Help and executor errors must not silently release dispatch or overwrite the active name. */
check("title help and invalid literal titles leave the required barrier intact", async () => {
	const s = makeSession();
	const ctx = startupCtx(s);
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx);
	const pending = structuredClone(startupState(s));
	assert.equal(titleCall(s, "bash", { command: "daily_driver_set_session_title --help" }, ctx), undefined);
	assert.deepEqual(startupState(s), pending);
	assert.equal(titleCall(s, "task", {}, ctx).block, true);
	for (const title of [
		"⛵ EPIC #583 Wrong epic",
		"#582 Missing epic prefix",
		"⛵ EPIC #582 ",
		"",
		'{"title":"⛵ EPIC #582 Serialized object"}',
		'["⛵ EPIC #582 Serialized array"]',
	]) {
		for (const [tool, input] of [
			["daily_driver_set_session_title", { title }],
			["bash", { command: `daily_driver_set_session_title '${title}'` }],
			["bash", { command: `daily_driver_set_session_title -j '${JSON.stringify({ title })}'` }],
			["bash", { command: `daily_driver_set_session_title --help && daily_driver_set_session_title '${title}'` }],
			["eval", { language: "js", code: `await tool.daily_driver_set_session_title({title: ${JSON.stringify(title)}});` }],
		]) {
			const label = `${tool}: ${JSON.stringify(input)}`;
			assert.equal(titleCall(s, tool, input, ctx), undefined, label);
			const result = await s.tools.get("daily_driver_set_session_title").execute(
				"invalid-title", { title }, undefined, undefined, ctx,
			);
			assert.equal(result.isError, true, label);
			assert.deepEqual(startupState(s), pending, label);
			assert.equal(s.rec.sessionName, undefined, label);
			assert.deepEqual(s.rec.sessionNames, [], label);
			assert.equal(titleCall(s, "task", {}, ctx).block, true, label);
		}
	}
});

/** Unrelated shell commands cannot satisfy title recovery. */
check("shell activity leaves title recovery pending", () => {
	const s = makeSession();
	const ctx = startupCtx(s);
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx);
	const setter = "daily_driver_set_session_title '⛵ EPIC #582 Enforce epic titling'";
	for (const command of [
		`echo "${setter}"`,
		`true && ${setter}`,
		`${setter} && true`,
		`${setter}; true`,
		`${setter}\ntrue`,
		`${setter} || true`,
		`${setter} &`,
		`${setter} | cat`,
		`${setter} >/tmp/title-result`,
		`${setter} </tmp/title-input`,
		`(${setter})`,
		`{ ${setter}; }`,
		`recover() { ${setter}; }; recover`,
		`env ${setter}`,
		`command ${setter}`,
		`bash -c "${setter}"`,
		`${setter} extra`,
		"daily_driver_set_session_title $TITLE",
		'daily_driver_set_session_title "$TITLE"',
		'daily_driver_set_session_title "$(printf title)"',
		"daily_driver_set_session_title `printf title`",
		"daily_driver_set_session_title 'unterminated",
		"daily_driver_set_session_title --help && true",
		`daily_driver_set_session_title --help && ${setter} && true`,
		`daily_driver_set_session_title --help; ${setter}`,
		"daily_driver_set_session_title -j @title.json",
		"daily_driver_set_session_title --json -",
	]) {
		titleCall(s, "bash", { command }, ctx);
		assert.equal(titleCall(s, "task", {}, ctx)?.block, true, command);
		assert.equal(startupState(s).status, "required", command);
	}
	assert.deepEqual(s.rec.sessionNames, []);
});

/** Eval activity cannot itself release the pending title barrier. */
check("eval activity leaves title recovery pending", () => {
	const s = makeSession();
	const ctx = startupCtx(s);
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx);
	const setter = "await tool.daily_driver_set_session_title({title: '⛵ EPIC #582 Enforce epic titling'});";
	for (const code of [
		`console.log(${JSON.stringify(setter)})`,
		"await tool.daily_driver_set_session_title({title: title});",
		"await tool.daily_driver_set_session_title({title: '⛵ EPIC #582 ' + title});",
		"await tool.daily_driver_set_session_title({title: `⛵ EPIC #582 ${title}`});",
		"await tool.daily_driver_set_session_title({title: `⛵ EPIC #582 Literal template`});",
		"await tool.daily_driver_set_session_title({['title']: '⛵ EPIC #582 Computed key'});",
		"await tool.daily_driver_set_session_title({...params, title: '⛵ EPIC #582 Spread'});",
		"await tool.daily_driver_set_session_title({title: '⛵ EPIC #582 Extra key', other: true});",
		"await tool.daily_driver_set_session_title({title: '⛵ EPIC #582 First', title: '⛵ EPIC #582 Second'});",
		"await tool.daily_driver_set_session_title({get title() { return '⛵ EPIC #582 Getter'; }});",
		"await tool.daily_driver_set_session_title({title: String('⛵ EPIC #582 Call')});",
		"await tool['daily_driver_set_session_title']({title: '⛵ EPIC #582 Computed tool'});",
		`const title = '⛵ EPIC #582 Variable'; ${setter}`,
		`${setter} await tool.task({tasks: []});`,
		`${setter} ${setter}`,
		`if (true) { ${setter} }`,
		`// ${setter}`,
	]) {
		titleCall(s, "eval", { language: "js", code }, ctx);
		assert.equal(titleCall(s, "task", {}, ctx)?.block, true, code);
		assert.equal(startupState(s).status, "required", code);
	}
	titleCall(s, "eval", { language: "py", code: setter }, ctx);
	assert.equal(titleCall(s, "task", {}, ctx)?.block, true);
	assert.deepEqual(s.rec.sessionNames, []);
});

/** Emergency reporting must leave both pre-identity and post-identity startup gates pending. */
check("bounded defect reporting and its published skill reads leave startup pending", () => {
	const args = ["issue", "create", "--repo", "jmcvetta/daily-driver", "--label", "bug",
		"--title", "Embark title recovery blocked", "--body", "The title barrier rejects its documented recovery."];
	const message = "daily_driver_set_session_title: embark startup barrier denies its documented title-setting recovery through\nboth bash and eval; epic 1032 cannot be titled or dispatched";
	for (const status of ["awaiting", "required"]) {
		const s = makeSession();
		const ctx = startupCtx(s);
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		if (status === "required") deliverEpicRead(s, ctx);
		const pending = structuredClone(startupState(s));
		for (const path of [
			"skill://issue",
			"skill://issue/references/omp.md",
			"skill://issue-body",
			"skill://issue-body/references/omp.md",
			"skill://issue-body/references/kind-contracts.md",
			"skill://issue-labels",
			"skill://issue-labels/references/omp.md",
			"skill://provenance",
			"skill://provenance/references/omp.md",
		]) {
			assert.equal(titleCall(s, "read", { path }, ctx), undefined, `${status}: ${path}`);
		}
		for (const [tool, input] of [
			["bash", { command: `report_issue '${message}'` }],
			["bash", { command: 'report_issue "Title recovery failed"' }],
			["daily_driver_gh_write", { args }],
			["bash", { command: `daily_driver_gh_write -j '${JSON.stringify({ args })}'` }],
			["bash", { command: `daily_driver_gh_write --json '${JSON.stringify({ args })}'` }],
		]) {
			const label = `${status}: ${tool}: ${JSON.stringify(input)}`;
			assert.equal(titleCall(s, tool, input, ctx), undefined, label);
			assert.deepEqual(startupState(s), pending, label);
			assert.equal(s.rec.sessionName, undefined, label);
			assert.deepEqual(s.rec.sessionNames, [], label);
			assert.equal(titleCall(s, "task", {}, ctx).block, true, label);
		}
	}
});

/** An admitted multiline report must reach its literal executable unchanged. */
check("pending startup lets a literal report reach a disposable executable", () => {
	const directory = mkdtempSync(join(tmpdir(), "embark-report-"));
	const executable = join(directory, "report_issue");
	const recording = join(directory, "message");
	writeFileSync(executable, '#!/bin/sh\nprintf "%s" "$1" > "$RECORDING"\n');
	chmodSync(executable, 0o755);
	try {
		const message = "daily_driver_set_session_title: embark startup barrier denies its documented title-setting recovery through\nboth bash and eval; epic 1032 cannot be titled or dispatched";
		const command = `report_issue '${message}'`;
		for (const status of ["awaiting", "required"]) {
			const s = makeSession();
			const ctx = startupCtx(s);
			s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
			if (status === "required") deliverEpicRead(s, ctx);
			assert.equal(titleCall(s, "bash", { command }, ctx), undefined);
			const execution = spawnSync("/bin/bash", ["-c", command], {
				env: { ...process.env, PATH: directory, RECORDING: recording }, encoding: "utf8",
			});
			assert.equal(execution.status, 0, execution.stderr);
			assert.equal(readFileSync(recording, "utf8"), message);
			assert.equal(startupState(s).status, status);
		}
	} finally {
		rmSync(directory, { recursive: true, force: true });
	}
});

/** Non-claim reports do not satisfy the startup barrier. */
check("other reports leave startup pending", () => {
	const args = ["issue", "create", "--repo", "jmcvetta/daily-driver", "--label", "bug",
		"--title", "Title recovery blocked", "--body", "Failure details"];
	const replace = (from, to) => args.map((value) => value === from ? to : value);
	for (const status of ["awaiting", "required"]) {
		const s = makeSession();
		const ctx = startupCtx(s);
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		if (status === "required") deliverEpicRead(s, ctx);
		for (const input of [
			{ args: replace("jmcvetta/daily-driver", "other/project") },
			{ args: args.filter((_, index) => index !== 2 && index !== 3) },
			{ args: replace("create", "edit") },
			{ args: replace("issue", "pr") },
			{ args: ["issue", "comment", "582", "--repo", "jmcvetta/daily-driver", "--body", "comment"] },
			{ args: ["api", "-X", "POST", "repos/jmcvetta/daily-driver/issues", "-f", "body=report"] },
			{ args: replace("bug", "task") },
			{ args: replace("bug", "bug,task") },
			{ args: [...args, "--label", "task"] },
			{ args: [...args, "--label", "bug"] },
			{ args: [...args, "--repo", "other/project"] },
			{ args: [...args, "--title", "Duplicate title"] },
			{ args: [...args, "--body", "Duplicate body"] },
			{ args: replace("--body", "--body-file") },
			{ args: replace("--label", "--repo") },
			{ args: replace("--label", "--title") },
			{ args: replace("--body", "--body-file").map((value) => value === "Failure details" ? "-" : value) },
			{ args: replace("Failure details", "") },
			{ args: replace("Title recovery blocked", " ") },
			{ args: [...args, "--assignee", "@me"] },
			{ args, stdin: "unrelated input" },
			{ args, reviewerModel: "unrelated reviewer" },
		]) {
			for (const [tool, params] of [
				["daily_driver_gh_write", input],
				["bash", { command: `daily_driver_gh_write -j '${JSON.stringify(input)}'` }],
			]) {
				const label = `${status}: ${tool}: ${JSON.stringify(params)}`;
				titleCall(s, tool, params, ctx);
				assert.equal(titleCall(s, "task", {}, ctx)?.block, true, label);
				assert.equal(startupState(s).status, status, label);
			}
		}
		assert.equal(titleCall(s, "bash", {
			command: "gh issue create --repo jmcvetta/daily-driver --label bug --title report --body details",
		}, ctx)?.block, true);
		assert.deepEqual(s.rec.sessionNames, []);
	}
});

/** Independent shell and tool calls do not release the startup barrier. */
check("independent calls leave startup pending", () => {
	const report = "report_issue 'Title recovery failed'";
	const args = ["issue", "create", "--repo", "jmcvetta/daily-driver", "--label", "bug",
		"--title", "Title recovery blocked", "--body", "Failure details"];
	const wrapper = `daily_driver_gh_write -j '${JSON.stringify({ args })}'`;
	for (const status of ["awaiting", "required"]) {
		const s = makeSession();
		const ctx = startupCtx(s);
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		if (status === "required") deliverEpicRead(s, ctx);
		for (const command of [
			`echo "${report}"`,
			`true && ${report}`,
			`${report} && true`,
			`${report}; true`,
			`${report}\ntrue`,
			`${report} || true`,
			`${report} &`,
			`${report} | cat`,
			`${report} >/tmp/report-result`,
			`${report} </tmp/report-input`,
			`(${report})`,
			`{ ${report}; }`,
			`report() { ${report}; }; report`,
			`env ${report}`,
			`${report} extra`,
			"report_issue",
			"report_issue $MESSAGE",
			'report_issue "$MESSAGE"',
			'report_issue "$(printf failure)"',
			"report_issue `printf failure`",
			"report_issue 'unterminated",
			`${wrapper} && true`,
			`true && ${wrapper}`,
			`${wrapper} >/tmp/report-result`,
			`(${wrapper})`,
			`${wrapper} extra`,
			"daily_driver_gh_write -j @report.json",
			"daily_driver_gh_write --json -",
			'daily_driver_gh_write -j "$REPORT"',
		]) {
			titleCall(s, "bash", { command }, ctx);
			assert.equal(titleCall(s, "task", {}, ctx)?.block, true, `${status}: ${command}`);
		}
		for (const [tool, input] of [
			["task", { tasks: [] }],
			["daily_driver_gh_write", { args: GH_COMMENT_ARGS }],
			["bash", { command: "gh issue comment 582 -b update" }],
		]) {
			assert.equal(titleCall(s, tool, input, ctx)?.block, true, `${status}: ${tool}`);
		}
		for (const [tool, input] of [
			["write", { path: "/tmp/report-body.md", content: "details" }],
			["bash", { command: "gh issue edit 582 --title changed" }],
		]) assert.equal(titleCall(s, tool, input, ctx), undefined, `${status}: ${tool}`);
		const primaryCtx = { ...ctx, cwd: worktrees.primary };
		const guarded = titleCall(s, "bash", { command: `${report} && git reset --hard` }, primaryCtx);
		assert.equal(guarded.block, true);
		assert.match(guarded.reason, /primary checkout/u);
		const denial = titleCall(s, "task", {}, ctx);
		assert.match(denial.reason, /report_issue/u);
		assert.match(denial.reason, /daily_driver_gh_write/u);
		if (status === "required") {
			assert.match(denial.reason, /daily_driver_set_session_title/u);
			assert.match(denial.reason, /await tool\.daily_driver_set_session_title/u);
		}
		assert.equal(startupState(s).status, status);
		assert.deepEqual(s.rec.sessionNames, []);
	}
});

/** This prevents skill-body examples from activating while preserving real command forms. */
check("explicit request parsing excludes mentions and accepts supported references", () => {
	const cases = [
		["embark 445. No agent is currently working on it.", 445],
		["/embark #446", 446],
		["embark issue://owner/repo/447", 447],
		["embark https://github.com/owner/repo/issues/448", 448],
		["/skill:embark issue://owner/repo/451", 451],
		[
			'[IMPORTANT: User invoked the "embark" skill; follow its instructions. Full skill below.]\n' +
				"skill body contains a fake `embark 999` example.\n\n---\n\n" +
				"[Skill directory: /tmp/skills]\n" +
				"Resolve relative paths against this directory.\n" +
				"User: embark 449",
			449,
		],
		[
			'[IMPORTANT: User invoked the "embark" skill; follow its instructions. Full skill below.]\n' +
				"skill body contains no user request.\n\n[Skill directory: /tmp/skills]\n" +
				"Resolve relative paths against this directory.\nUser: issue://owner/repo/450",
			450,
		],
	];
	for (const [prompt, number] of cases) {
		const s = makeSession();
		const ctx = startupCtx(s);
		s.fire("input", { text: prompt, source: "rpc" }, ctx);
		assert.equal(startupState(s).target.number, number, prompt);
	}
	for (const prompt of [
		"Please read the embark skill",
		"Discuss embark 445 with me",
		'The command is "embark 445"',
		"embark without an issue",
	]) {
		const s = makeSession();
		s.fire("input", { text: prompt, source: "interactive" }, startupCtx(s));
		assert.equal(startupState(s), undefined, prompt);
	}
});

/** Read-only and unrelated work cannot replace the canonical identity read. */
check("awaiting startup permits unrelated work but blocks claims and dispatch", () => {
	const s = makeSession();
	const ctx = startupCtx(s, "first-read-session");
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	for (const [tool, input] of [
		["read", { path: "README.md" }],
		["read", { path: "issue://583" }],
		["grep", { pattern: "epic" }],
		["glob", { pattern: "issues/**" }],
		["daily_driver_get_session", {}],
		["bash", { command: "gh issue view 583 --repo example/project" }],
		["bash", { command: "gh api -X GET /repos/example/project/issues/583" }],
	]) {
		assert.equal(titleCall(s, tool, input, ctx), undefined, `${tool}: ${JSON.stringify(input)}`);
	}
	for (const [tool, input] of [
		["task", { tasks: [] }],
		["bash", { command: "gh issue comment 582 -b update" }],
		["bash", { command: "gh api -X POST /repos/example/project/issues/582/comments" }],
	]) {
		const result = titleCall(s, tool, input, ctx);
		assert.equal(result.block, true, `${tool}: ${JSON.stringify(input)}`);
		assert.match(result.reason, /issue:\/\//u);
	}
	deliverEpicRead(s, ctx, epicMetadata, "noncanonical-read", "https://github.com/example/project/issues/582");
	assert.equal(startupState(s).status, "awaiting");
	deliverEpicRead(s, ctx);
	assert.equal(startupState(s).status, "required");
});

/** Structured successful gh evidence must certify the requested issue, not arbitrary output. */
check("gh issue JSON advances identity without releasing dispatch or ordinary questions", async () => {
	const command = "gh issue view 582 --repo example/project --json number,title,url,labels";
	const metadata = { number: 582, title: "Enforce epic titling",
		url: "https://github.com/example/project/issues/582", labels: [{ name: "epic" }] };
	for (const [result, exitCode, expected] of [
		[metadata, 0, "required"],
		[{ ...metadata, url: "https://github.com/other/project/issues/582" }, 0, "awaiting"],
		[{ ...metadata, number: 583 }, 0, "awaiting"],
		[metadata, 1, "awaiting"],
		["arbitrary prose", 0, "awaiting"],
	]) {
		const s = makeSession();
		const ctx = startupCtx(s);
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		s.fire("tool_call", { toolName: "bash", toolCallId: "gh-read", input: { command } }, ctx);
		s.fire("tool_result", { toolName: "bash", toolCallId: "gh-read", input: { command },
			content: [{ type: "text", text: typeof result === "string" ? result : JSON.stringify(result) }],
			details: { exitCode }, isError: false }, ctx);
		assert.equal(startupState(s).status, expected);
		s.fire("input", { text: "What does embark 999 mean?", source: "interactive" }, ctx);
		assert.equal(startupState(s).status, expected);
		for (const [tool, input] of [
			["read", { path: "README.md" }], ["grep", { pattern: "title" }],
			["glob", { pattern: "*.md" }], ["bash", { command: "gh issue view 583 --repo example/project" }],
			["bash", { command: "git status --short" }], ["bash", { command: "cat README.md" }],
		]) assert.equal(titleCall(s, tool, input, ctx), undefined);
		assert.equal(titleCall(s, "task", {}, ctx).block, true);
		assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, ctx).block, true);
		if (expected === "required") {
			await s.tools.get("daily_driver_set_session_title").execute(
				"title", { title: "⛵ EPIC #582 Enforce epic titling" }, undefined, undefined, ctx);
			assert.equal(titleCall(s, "task", {}, ctx), undefined);
		}
	}
});

/** Read-only diagnostics must not require a title or release dispatch and claims. */
check("title recovery admits diagnostics but rejects mutation-capable routes", () => {
	for (const status of ["awaiting", "required"]) {
		const s = makeSession();
		const ctx = startupCtx(s);
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		if (status === "required") deliverEpicRead(s, ctx);
		for (const command of [
			"find . -name '*.js'", "du -sh .", "jq '.name' package.json",
			"sed -n '1,20p' README.md", "awk '{print $1}' README.md",
			"diff README.md CHANGELOG.md", "ps -ef", "node --check extensions/daily-driver.js",
			"cat task", "printf task",
		]) assert.equal(titleCall(s, "bash", { command }, ctx), undefined, command);
		for (const action of ["diagnostics", "definition", "references", "hover", "symbols",
			"type_definition", "implementation", "status", "capabilities"]) {
			assert.equal(titleCall(s, "lsp", { action, file: "extensions/daily-driver.js" }, ctx), undefined, action);
		}
		for (const action of ["rename", "rename_file", "code_actions", "request", "reload", "unknown_action"]) {
			assert.equal(titleCall(s, "lsp", { action, file: "extensions/daily-driver.js" }, ctx)?.block, true, action);
		}
		for (const command of ["find . -delete", "sed -n '1p' -i README.md", "awk '{system(\"date\")}' README.md"]) {
			assert.equal(titleCall(s, "bash", { command }, ctx), undefined, command);
		}
		for (const command of ["task '{}'", "gh issue comment 582 -b update", "node --check file.js; task"]) {
			assert.equal(titleCall(s, "bash", { command }, ctx)?.block, true, command);
		}
		assert.equal(titleCall(s, "task", {}, ctx)?.block, true);
		assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, ctx)?.block, true);
	}
});

/** Shell interpreters and wrappers must not hide protected workflow calls. */
check("title recovery follows shell interpreters and command wrappers", () => {
	const comment = `daily_driver_gh_write -j ${
		JSON.stringify(JSON.stringify({ args: ["issue", "comment", "582", "-b", "claim"] }))
	}`;
	for (const status of ["awaiting", "required"]) {
		const s = makeSession();
		const ctx = { ...startupCtx(s), cwd: worktrees.task };
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		if (status === "required") deliverEpicRead(s, ctx);
		for (const command of [
			"task '{}'",
			"bash -c 'task {}'",
			"sh -c 'task {}'",
			"bash -c \"$script\"",
			"sh -c \"$script\"",
			'eval "$script"',
			"printf 'task {}' | bash -c 'xargs -I{} sh -c {}'",
			"script='task {}'; bash -c 'bash -c \"$script\"'",
			"bash -c 'env -S \"task\"'",
			"xargs task",
			"xargs -0 task",
			"xargs -I{} sh -c '{}'",
			"nohup task",
			"timeout 30 task",
			"timeout 30 -k 5 task",
			"FOO=1 task",
			"env FOO=1 task",
			"env -S 'task {}'",
			"command task",
			"exec task",
			"bash -c 'xargs task'",
			"timeout 30 bash -c 'task {}'",
			"env FOO=1 bash -c 'task {}'",
			"xargs -0 bash -c 'task {}'",
			"bash -c 'env FOO=1 task'",
			"find . -name '*.js' -exec task {} \\;",
			"find . -name '*.js' -exec sh -c 'task {}' \\;",
			`bash -c '${comment}'`,
			`sh -c '${comment}'`,
			`watch ${comment}`,
			`stdbuf -oL ${comment}`,
			`strace -f ${comment}`,
			`ssh example.invalid ${comment}`,
			`parallel ${comment}`,
			`env -Z ${comment}`,
			`bash -c 'watch ${comment}'`,
		]) {
			const result = titleCall(s, "bash", { command }, ctx);
			assert.equal(result?.block, true, `${status}: ${command}`);
			assert.match(result.reason, /#582/u, `${status}: ${command}`);
		}
		for (const command of [
			"cat task",
			"printf task",
			"bash -c 'printf diagnostic'",
			"sh -c 'git status --short'",
			"bash -c 'find . -name \"*.js\"'",
			"env FOO=1 printf 'diagnostic\\n'",
			"timeout 30 printf 'diagnostic\\n'",
			"timeout 30 -k 5 printf 'diagnostic\\n'",
			"nohup printf 'diagnostic\\n'",
			"xargs -n1 echo task",
			"command -v task",
			"find . -name task",
			"bash scripts/provision-disposable.sh status",
			"echo $(( 1 + 1 ))",
			"bash -c 'echo \"task is data\"'",
			`watch ${GH_REPORT_SHELL}`,
		]) {
			assert.equal(titleCall(s, "bash", { command }, ctx), undefined, `${status}: ${command}`);
		}
	}
});

/** This prevents a supplied GitHub URL from bypassing the canonical issue protocol. */
check("GitHub URL requests require an issue URI result for identity", () => {
	const s = makeSession();
	const ctx = startupCtx(s, "canonical-url-session");
	s.fire("input", { text: "embark https://github.com/example/project/issues/582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx, epicMetadata, "url-read", "https://github.com/example/project/issues/582");
	assert.equal(startupState(s).status, "awaiting");
	deliverEpicRead(s, ctx, epicMetadata, "canonical-read", "issue://example/project/582");
	assert.equal(startupState(s).status, "required");
});

/** A discovery parent must not bypass the explicit embark title barrier. */
check("discovery metadata arms the embark title barrier", () => {
	const s = makeSession();
	const ctx = startupCtx(s, "discovery-session");
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx, epicMetadata.replace("Labels: task, epic", "Labels: discovery"));
	assert.equal(startupState(s).status, "required");
});

/** This prevents child, malformed and stale issue results from releasing dispatch. */
check("only matching complete epic metadata arms the immediate barrier", () => {
	const s = makeSession();
	const ctx = startupCtx(s, "metadata-session");
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx, epicMetadata.replace("Labels: task, epic", "Labels: task"));
	assert.equal(startupState(s).status, "inactive");

	const pending = makeSession();
	const pendingCtx = startupCtx(pending, "pending-session");
	pending.fire("input", { text: "embark 582", source: "rpc" }, pendingCtx);
	deliverEpicRead(pending, pendingCtx, epicMetadata.replace("# Issue #582:", "# Issue #581:"));
	assert.equal(startupState(pending).status, "awaiting");
	assert.equal(titleCall(pending, "task", {}, pendingCtx).block, true);

	const stale = makeSession();
	const staleCtx = startupCtx(stale, "stale-session");
	stale.fire("input", { text: "embark 582", source: "rpc" }, staleCtx);
	deliverEpicRead(
		stale,
		staleCtx,
		"> WARNING: Live GitHub refresh failed; this issue content is cached and may be stale.\n" + epicMetadata,
	);
	assert.equal(startupState(stale).status, "awaiting");
});

/** This prevents an error-marked but parseable issue result from certifying identity. */
check("failed reads with parseable issue metadata leave embark awaiting", () => {
	const malformed = makeSession();
	const malformedCtx = startupCtx(malformed, "malformed-session");
	malformed.fire("input", { text: "embark 582", source: "rpc" }, malformedCtx);
	deliverEpicRead(malformed, malformedCtx, epicMetadata.replace("\n## Body\n", ""));
	assert.equal(startupState(malformed).status, "awaiting");

	const failed = makeSession();
	const failedCtx = startupCtx(failed, "failed-session");
	failed.fire("input", { text: "embark 582", source: "rpc" }, failedCtx);
	failed.fire("tool_call", {
		type: "tool_call",
		toolName: "read",
		toolCallId: "failed-read",
		input: { path: "issue://582" },
	}, failedCtx);
	failed.fire("tool_result", {
		type: "tool_result",
		toolName: "read",
		toolCallId: "failed-read",
		input: { path: "issue://582" },
		content: [{ type: "text", text: epicMetadata }],
		isError: true,
	}, failedCtx);
	assert.equal(startupState(failed).status, "awaiting");
	assert.equal(titleCall(failed, "task", {}, failedCtx).block, true);
});

/** This prevents a same-number issue in another repository from becoming the active epic. */
check("an explicit repository must match before epic metadata can arm", () => {
	const s = makeSession();
	const ctx = startupCtx(s, "repo-session");
	s.fire("input", { text: "embark issue://owner/repo/582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx, epicMetadata, "wrong-repository", "issue://other/repo/582");
	assert.equal(startupState(s).status, "awaiting");
	deliverEpicRead(s, ctx, epicMetadata, "wrong-response-repository", "issue://owner/repo/582");
	assert.equal(startupState(s).status, "awaiting");
	const matching = epicMetadata.replace("https://github.com/example/project", "https://github.com/owner/repo");
	deliverEpicRead(s, ctx, matching, "matching-repository", "issue://owner/repo/582");
	assert.equal(startupState(s).status, "required");
});

/** This prevents an earlier valid epic title from masking a new undertaking. */
check("a fresh embark target requires its own epic title", () => {
	const s = makeSession({ sessionName: "⛵ EPIC #582 Old title" });
	const ctx = startupCtx(s, "new-epic-session");
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx);
	assert.equal(startupState(s).status, "satisfied");
	assert.equal(s.rec.sessionNames.length, 0, "an already-correct title is not set twice");
	s.fire("input", { text: "embark 583", source: "rpc" }, ctx);
	assert.equal(startupState(s).status, "awaiting");
	assert.equal(startupState(s).target.number, 583);
});

/** This prevents a failed title write from releasing calls or losing resume state. */
check("pending title state survives setter failure and session resume", async () => {
	const first = makeSession({
		setSessionName: async () => {
			throw new Error("fixture setter failure");
		},
	});
	const ctx = startupCtx(first, "resumed-session");
	first.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(first, ctx);
	await assert.rejects(
		first.tools.get("daily_driver_set_session_title").execute(
			"failed-title",
			{ title: "⛵ EPIC #582 Epic title" },
			undefined,
			undefined,
			ctx,
		),
		/fixture setter failure/u,
	);
	assert.equal(startupState(first).status, "required");
	const resumed = makeSession({ entries: first.rec.entries });
	const resumedCtx = startupCtx(resumed, "resumed-session");
	assert.equal(titleCall(resumed, "read", { path: "README.md" }, resumedCtx), undefined);
	assert.equal(titleCall(resumed, "task", {}, resumedCtx).block, true);
});

/** A resumed barrier protects dispatch without blocking unrelated reads in either session. */
check("epic title recovery is session-scoped and permits unrelated reads", async () => {
	const s = makeSession();
	const ctx = startupCtx(s, "session-a");
	s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
	deliverEpicRead(s, ctx);
	for (const path of [
		"xd://other/daily_driver_set_session_title",
		"xd://daily_driver_set_session_title/extra",
	]) {
		assert.equal(titleCall(s, "read", { path }, ctx), undefined, path);
	}
	for (const path of [
		"skill://session-title",
		"skill://session-title/references/omp.md",
		"xd://daily_driver_get_session",
		"xd://daily_driver_set_session_title",
		"issue://582",
	]) {
		assert.equal(titleCall(s, "read", { path }, ctx), undefined, path);
	}
	const other = startupCtx(s, "session-b");
	assert.equal(titleCall(s, "read", { path: "skills/embark/SKILL.md" }, other), undefined);
	assert.equal(startupState(s).status, "required");
});

/** This prevents a subagent from renaming the orchestrator that spawned it. */
check("subagents do not acquire the parent session's embark title requirement", () => {
	const s = makeSession();
	s.fire("input", { text: "embark 582", source: "rpc" }, startupCtx(s, "sub-session", "sub"));
	assert.equal(startupState(s), undefined);
});

/** This prevents a missing Omp session API from silently claiming enforcement. */
check("missing main-session APIs report that early enforcement is unavailable", () => {
	const s = makeSession();
	const errors = [];
	const originalError = console.error;
	console.error = (...args) => errors.push(args.join(" "));
	try {
		s.fire("input", { text: "embark 582", source: "rpc" }, { agent: { kind: "main" } });
	} finally {
		console.error = originalError;
	}
	assert.ok(errors.some((message) => /embark title enforcement unavailable/iu.test(message)));
	assert.equal(startupState(s), undefined);
});

/** This prevents a stale embark title requirement from blocking a replacement workflow. */
check("explicit undertake and stand-down commands supersede startup state", () => {
	for (const prompt of [
		"undertake 583",
		"/stand-down",
		"/skill:undertake 583",
		"/skill:stand-down",
		'[IMPORTANT: User invoked the "undertake" skill; follow its instructions.]\nUser: 583',
		'[IMPORTANT: User invoked the "stand-down" skill; follow its instructions.]\nUser:',
	]) {
		const s = makeSession();
		const ctx = startupCtx(s, `supersede-${prompt}`);
		s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
		deliverEpicRead(s, ctx);
		assert.equal(startupState(s).status, "required");
		s.fire("input", { text: prompt, source: "rpc" }, ctx);
		assert.equal(startupState(s).status, "inactive", prompt);
	}
});

/** This prevents reminder text from restarting identity checks or replacing pending commands. */
check("background command text cannot activate or replace the startup gate", () => {
	for (const status of [undefined, "awaiting", "required", "satisfied"]) {
		const s = makeSession({ sessionName: status === "required" ? undefined : "⛵ EPIC #582 Enforce epic titling" });
		const ctx = startupCtx(s);
		if (status) {
			s.fire("input", { text: "embark 582", source: "rpc" }, ctx);
			if (status !== "awaiting") deliverEpicRead(s, ctx);
		}
		const before = startupState(s);
		assert.equal(before?.status, status);
		for (const prompt of ["Embark #582 watch backstop", "embark 999", "undertake 583", "/stand-down"]) {
			s.fire("before_agent_start", { prompt, systemPrompt: [] }, ctx);
			s.fire("input", { text: prompt, source: "extension" }, ctx);
			assert.deepEqual(startupState(s), before, `${status}: ${prompt}`);
		}
	}
});

/** This prevents a completed gate from exempting a fresh same-issue user command. */
check("fresh input rearms the same epic after a background wake and resume", () => {
	const first = makeSession({ sessionName: "⛵ EPIC #582 Enforce epic titling" });
	const ctx = startupCtx(first);
	first.fire("input", { text: "embark 582", source: "interactive" }, ctx);
	deliverEpicRead(first, ctx);
	assert.equal(startupState(first).status, "satisfied");
	const resumed = makeSession({ entries: first.rec.entries, sessionName: first.rec.sessionName });
	const resumedCtx = startupCtx(resumed);
	resumed.fire("before_agent_start", { prompt: "Embark #582 watch backstop" }, resumedCtx);
	assert.equal(titleCall(resumed, "task", {}, resumedCtx), undefined);
	resumed.fire("input", { text: "/skill:embark #582", source: "rpc" }, resumedCtx);
	assert.equal(startupState(resumed).status, "awaiting");
	assert.equal(titleCall(resumed, "task", {}, resumedCtx).block, true);
});

function titleCall(session, toolName, input, ctx) {
	return session.fire(
		"tool_call",
		{ type: "tool_call", toolCallId: `title-${nextTitleCall++}`, toolName, input },
		ctx,
	);
}

function assertTitleBlocked(decision) {
	assert.deepEqual(decision, { block: true, reason: TITLE_BLOCK_REASON });
}

/** The ordinary title gate claims workflow calls, not unreadable payloads. */
check("unreadable shell payloads stay ordinary outside epic recovery", () => {
	const s = makeSession();
	const ctx = { ...namedCtx(undefined), cwd: worktrees.task };
	for (const command of [
		'eval "$script"', 'bash -c "$script"', 'sh -c "$script"',
		"printf 'task {}' | bash -c 'xargs -I{} sh -c {}'",
		"script='task {}'; bash -c 'bash -c \"$script\"'",
		"bash -c 'env -S \"task\"'",
		`watch ${GH_REPORT_SHELL}`,
	]) {
		assert.equal(titleCall(s, "bash", { command }, ctx), undefined, command);
	}
	const comment = `daily_driver_gh_write -j ${
		JSON.stringify(JSON.stringify({ args: GH_COMMENT_ARGS }))
	}`;
	for (const command of [
		"bash -c 'task {}'", "xargs task", "timeout 30 task", `bash -c '${comment}'`,
		`watch ${comment}`, `stdbuf -oL ${comment}`, `strace -f ${comment}`,
		`ssh example.invalid ${comment}`, `parallel ${comment}`, `env -Z ${comment}`,
		`bash -c 'watch ${comment}'`,
	]) {
		assertTitleBlocked(titleCall(s, "bash", { command }, ctx));
	}
	assertTitleBlocked(titleCall(s, "task", {}, ctx));
});

check("the title reason names the call, both forms, session-title and no retry", () => {
	assert.match(TITLE_BLOCK_REASON, /do not retry/i);
	assert.match(TITLE_BLOCK_REASON, /daily_driver_set_session_title\(\{ title \}\)/);
	assert.match(TITLE_BLOCK_REASON, /succeeds/);
	assert.match(TITLE_BLOCK_REASON, /`session-title`/);
	// The two forms are asserted against the skill that owns them, so a change
	// to either turns this red rather than silently splitting the gate from it.
	const skill = readFileSync(resolve(ROOT, "skills", "session-title", "SKILL.md"), "utf8");
	for (const form of ["#{number} {shortened issue title}", "⛵ EPIC #{number} {shortened epic title}"]) {
		assert.ok(TITLE_BLOCK_REASON.includes(form), `reason quotes ${form}`);
		assert.ok(skill.includes(form), `session-title still states ${form}`);
	}
});

check("the GitHub wrapper preserves the title gate for comments", async () => {
	const s = makeSession();
	const unnamed = startupCtx(s, "session-a");
	assertTitleBlocked(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, unnamed));
	assertTitleBlocked(titleCall(s, "bash", { command: GH_COMMENT }, unnamed));
	await s.tools.get("daily_driver_set_session_title").execute("t", { title: ISSUE_TITLE }, undefined, undefined, unnamed);
	assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, unnamed), undefined);
	assert.equal(titleCall(s, "task", { tasks: [] }, unnamed), undefined);
	const direct = titleCall(s, "bash", { command: GH_COMMENT }, unnamed);
	assert.equal(direct.block, true);
	assert.match(direct.reason, /daily_driver_gh_write/u);
});

check("the reviewer's own review posting is not title-gated", () => {
	const s = makeSession();
	assert.equal(
		titleCall(s, "daily_driver_post_review", {
			pr: "7",
			commitId: "a".repeat(40),
			body: "review",
		}, namedCtx(undefined)),
		undefined,
	);
});

check("the title record is session-scoped for wrapped comments", async () => {
	const titled = makeSession();
	await titled.tools.get("daily_driver_set_session_title").execute("t", { title: ISSUE_TITLE }, undefined, undefined, startupCtx(titled, "session-a"));
	const otherSession = startupCtx(titled, "session-b");
	otherSession.sessionManager.getSessionName = () => undefined;
	assertTitleBlocked(titleCall(titled, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, otherSession));
});
check("ordinary title admission follows the verified current session", async () => {
	const s = makeSession();
	const sessionA = startupCtx(s, "session-a");
	const sessionB = startupCtx(s, "session-b");
	sessionB.sessionManager.getSessionName = () => undefined;
	await s.tools.get("daily_driver_set_session_title").execute("t", { title: ISSUE_TITLE }, undefined, undefined, sessionA);
	assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, sessionA), undefined);
	assert.equal(titleCall(s, "task", { tasks: [] }, sessionA), undefined);
	assertTitleBlocked(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, sessionB));
	assertTitleBlocked(titleCall(s, "task", { tasks: [] }, sessionB));
	s.fire("session_switch", {}, sessionB);
	assertTitleBlocked(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, sessionB));
	assertTitleBlocked(titleCall(s, "task", { tasks: [] }, sessionB));
	assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, sessionA), undefined);
	assert.equal(titleCall(s, "task", { tasks: [] }, sessionA), undefined);
});

check("a no-op ordinary title rename is rejected without admission", async () => {
	const s = makeSession({ setSessionName: async () => {} });
	const ctx = startupCtx(s, "session-a");
	const result = await s.tools.get("daily_driver_set_session_title").execute("t", { title: ISSUE_TITLE }, undefined, undefined, ctx);
	assert.equal(result.isError, true);
	assert.deepEqual(result.details, { titled: null, rejected: true });
	assertTitleBlocked(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, ctx));
});

check("an existing issue or epic title allows wrapped comments", () => {
	for (const name of [ISSUE_TITLE, EPIC_TITLE]) {
		const s = makeSession();
		assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, namedCtx(name)), undefined, name);
		assert.equal(titleCall(s, "task", {}, namedCtx(name)), undefined, name);
	}
});

check("a name outside both title forms blocks wrapped comments", () => {
	for (const name of ["Fix the parser", "#52", "#52 ", "EPIC #12 Rotate", "", undefined]) {
		const s = makeSession();
		assertTitleBlocked(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, namedCtx(name)));
	}
});

check("the dispatch tool is gated the same way", () => {
	const s = makeSession();
	assertTitleBlocked(titleCall(s, "task", { tasks: [{ id: "a" }] }, namedCtx("Fix the parser")));
});

check("gh api POSTing to a comments path is gated; reads and other gh calls are not", () => {
	const s = makeSession();
	const unnamed = namedCtx(undefined);
	for (const command of [
		"gh api repos/o/r/issues/52/comments -f body=hi",
		"gh api -X POST repos/o/r/issues/52/comments",
		"gh api --method POST repos/o/r/issues/52/comments",
		"gh api --method=POST repos/o/r/issues/52/comments",
		"gh api -XPOST repos/o/r/issues/52/comments",
		"gh issue -R o/r comment 52 -b done",
		"gh issue comment 52 --repo o/r -b done",
		"gh -R o/r pr comment 7 -b done",
		"cd /tmp && gh issue comment 52 -b done",
		"bash -c 'gh issue comment 52 -b done'",
		"timeout 30 gh pr comment 7 -b done",
	]) {
		assertTitleBlocked(titleCall(s, "bash", { command }, unnamed));
	}
	for (const command of [
		"gh issue view 52",
		"gh issue view 52 --comments",
		"gh issue view -R o/r 52",
		"gh issue -R o/r view 52 --comments",
		"gh issue list",
		"gh pr checks",
		"gh pr view 7 --json comments",
		"gh api repos/o/r/issues/52/comments",
		"gh api -X GET repos/o/r/issues/52/comments",
		"gh api -X POST repos/o/r/issues",
		"gh api -f title=x repos/o/r/issues",
		"gh api -X POST repos/o/r/pulls/7/comments/99/replies",
		"echo gh-issue-comment",
		"git commit -m 'gh issue comment'",
	]) {
		assert.equal(titleCall(s, "bash", { command }, unnamed), undefined, command);
	}
});

check("body-bearing gh writes require the wrapper and non-body routes remain open", () => {
	const s = makeSession();
	const titled = namedCtx(ISSUE_TITLE);
	for (const command of [
		"gh issue create --title x --body y",
		"gh issue edit 52 --body-file body.md",
		"gh pr create --title x --body-file body.md",
		"gh pr edit 7 --body y",
		"gh issue comment 52 -b y",
		"gh issue comment 52 -bhello",
		"gh api -X PATCH repos/o/r/issues/52 --input body.json",
		"gh pr comment 7 --body-file body.md",
		"gh pr review 7 --body approved",
		"gh api --method POST repos/o/r/pulls/7/reviews --input review.json",
		"gh api -X POST repos/o/r/pulls/7/comments/99/replies -f body=reply",
	]) {
		const denied = titleCall(s, "bash", { command }, titled);
		assert.equal(denied?.block, true, command);
		assert.match(denied.reason, /daily_driver_gh_write/u, command);
	}
	for (const command of [
		"gh issue view 52",
		"gh issue edit 52 --state closed",
		"gh issue edit 52 --add-label task",
		"gh pr edit 7 --add-label human",
		"gh pr update-branch 7",
	]) {
		assert.equal(titleCall(s, "bash", { command }, titled), undefined, command);
	}
	assert.equal(titleCall(s, "daily_driver_gh_write", {
		args: ["issue", "create", "--title", "x", "--body", "body"],
	}, titled), undefined);
});


check("GitHub writer attributes real gh arguments and cleans temporary bodies", async () => {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-gh-write-check-"));
	const bin = join(root, "bin");
	mkdirSync(bin);
	const capturePath = join(root, "capture.json");
	const versionLog = join(root, "version.log");
	const fakeGh = join(bin, "gh");
	const fakeOmp = join(bin, "omp");
	writeFileSync(fakeGh, `#!/usr/bin/env node
const fs = require("node:fs");
const args = process.argv.slice(2);
fs.appendFileSync(process.env.GH_CALL_LOG, JSON.stringify(args) + "\\n");
let body = null;
let payload = null;
let temporaryPath = null;
for (let i = 0; i < args.length; i++) {
  if (args[i] === "--body" || args[i] === "-b") body = args[++i];
  else if (args[i] === "--body-file") {
    temporaryPath = args[++i];
    body = fs.readFileSync(temporaryPath, "utf8");
  } else if (args[i] === "--input") {
    temporaryPath = args[++i];
    const source = fs.readFileSync(temporaryPath, "utf8");
    try { payload = JSON.parse(source); } catch { payload = null; }
    body = payload?.body ?? payload?.comments?.map((comment) => comment.body).join("\\n") ?? source;
  } else if (args[i].startsWith("-b") && args[i].length > 2) body = args[i].slice(2);
  else if (["-f", "-F", "--field", "--raw-field"].includes(args[i])) {
    const field = args[++i];
    if (field.startsWith("body=")) body = field.slice(5);
  }
}
let stdin = "";
if (process.env.GH_IGNORE_STDIN !== "1") {
  try { stdin = fs.readFileSync(0, "utf8"); } catch {}
}
fs.writeFileSync(process.env.GH_CAPTURE_PATH, JSON.stringify({ args, body, payload, temporaryPath, stdin, cwd: process.cwd() }));
const exitCode = Number(process.env.GH_EXIT_CODE || 0);
const viewExitCode = args[0] === "pr" && args[1] === "view"
  ? Number(process.env.GH_VIEW_EXIT_CODE || 0)
  : exitCode;
if (args[0] === "pr" && args[1] === "view") {
  process.stdout.write((process.env.GH_PR_VIEW_JSON || "{}") + "\\n");
} else if (args[0] === "api" && exitCode === 0) {
  process.stdout.write(JSON.stringify(process.env.GH_REVIEW_JSON
    ? JSON.parse(process.env.GH_REVIEW_JSON)
    : { id: 501, commit_id: payload?.commit_id ?? null, html_url: "https://github.com/o/r/pull/7#pullrequestreview-501" }) + "\\n");
} else {
  process.stdout.write(process.env.GH_STDOUT || "fake stdout\\n");
}
process.stderr.write(process.env.GH_STDERR || "fake stderr\\n");
process.exitCode = viewExitCode;
`, { mode: 0o755 });
	writeFileSync(fakeOmp, `#!/usr/bin/env node
const fs = require("node:fs");
fs.appendFileSync(process.env.OMP_VERSION_LOG, "read\\n");
process.stdout.write(process.env.OMP_VERSION_OUTPUT || "omp/19.4.2\\n");
`, { mode: 0o755 });
	chmodSync(fakeGh, 0o755);
	chmodSync(fakeOmp, 0o755);
	let nextExitCode = 0;
	let prViewResponse = { headRefOid: "a".repeat(40), url: "https://github.com/o/r/pull/7" };
	let reviewResponse = null;
	let reviewStderr;
	let ignoreStdin = false;
	let ghStdout = "fake stdout\n";
	const callLog = join(root, "calls.log");
	const env = () => ({
		...process.env,
		PATH: `${bin}${delimiter}${process.env.PATH ?? ""}`,
		GH_CAPTURE_PATH: capturePath,
		GH_CALL_LOG: callLog,
		GH_EXIT_CODE: String(nextExitCode),
		GH_STDOUT: ghStdout,
		GH_PR_VIEW_JSON: JSON.stringify(prViewResponse),
		...(reviewResponse === null ? {} : { GH_REVIEW_JSON: JSON.stringify(reviewResponse) }),
		...(reviewStderr === undefined ? {} : { GH_STDERR: reviewStderr }),
		...(ignoreStdin ? { GH_IGNORE_STDIN: "1" } : {}),
		OMP_VERSION_LOG: versionLog,
	});
	const ghCalls = () => existsSync(callLog)
		? readFileSync(callLog, "utf8").trim().split("\n").filter(Boolean).map((line) => JSON.parse(line))
		: [];
	const reviewSubmissions = () => ghCalls().filter((args) =>
		args[0] === "api" && args.some((arg) => /\/pulls\/\d+\/reviews$/u.test(arg)));
	const githubWriteDependencies = {
		spawnProcess: (command, args, options) => spawn(command, args, { ...options, env: env() }),
		versionReader: () => execFileSync("omp", ["--version"], { encoding: "utf8", env: env() }),
	};
	const session = makeSession({}, {
		githubWriteDependencies,
		firstReadinessDependencies: {
			execFileSync: (command, args, options) => execFileSync(command, args, { ...options, env: env() }),
		},
	});
	const tool = session.tools.get("daily_driver_gh_write");
	let model = "model-a";
	let provider = "provider-a";
	let modelProvider = null;
	let modelsCurrent = () => ({ id: model, provider });
	let sessionId = "session-a";
	const ctx = {
		cwd: root,
		model: { id: model },
		models: { current: () => modelsCurrent() },
		sessionManager: { getSessionId: () => sessionId },
	};
	const execute = async (args, reviewer, cwd) => {
		ctx.model = { id: model, ...(modelProvider ? { provider: modelProvider } : {}) };
		ctx.models = { current: () => modelsCurrent() };
		const result = await tool.execute("gh-write", {
			args, ...(cwd === undefined ? {} : { cwd }),
			...(reviewer ? { reviewerModel: reviewer.model ?? "unreported", reviewerProvider: reviewer.provider, reviewerSession: reviewer.session } : {}),
		}, undefined, undefined, ctx);
		return { result, capture: JSON.parse(readFileSync(capturePath, "utf8")) };
	};
	try {
		const injectionPath = join(root, "shell-injection");
		const inlineBody = `issue body $(touch ${injectionPath})`;
		const inline = await execute(["issue", "create", "--title", "title", "--body", inlineBody]);
		assert.ok(inline.capture.body.startsWith(inlineBody));
		assert.equal(inline.capture.cwd, root, "omitting cwd preserves the session working directory");
		assert.ok(inline.capture.body.includes("Model: model-a\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-a"));
		assert.equal(inline.result.details.stdout, "fake stdout\n");
		assert.equal(inline.result.details.stderr, "fake stderr\n");
		assert.equal(existsSync(injectionPath), false, "body text was not interpreted by a shell");

		// A report admitted by startup must still use the real attributed runner,
		// including its failure result, without completing the title requirement.
		for (const status of ["awaiting", "required"]) {
			const pendingCtx = {
				...startupCtx(session, `report-${status}`),
				cwd: root,
				model: ctx.model,
				models: ctx.models,
			};
			session.fire("input", { text: "embark 582", source: "rpc" }, pendingCtx);
			if (status === "required") deliverEpicRead(session, pendingCtx);
			const pending = structuredClone(startupState(session));
			const reportArgs = ["issue", "create", "--repo", "jmcvetta/daily-driver", "--label", "bug",
				"--title", "Embark title recovery blocked", "--body", "The documented recovery failed."];
			for (const exitCode of [0, 9]) {
				nextExitCode = exitCode;
				assert.equal(titleCall(session, "daily_driver_gh_write", { args: reportArgs }, pendingCtx), undefined);
				const report = await tool.execute(
					`pending-report-${status}-${exitCode}`, { args: reportArgs }, undefined, undefined, pendingCtx,
				);
				const capture = JSON.parse(readFileSync(capturePath, "utf8"));
				assert.equal(capture.args[capture.args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				assert.equal(capture.args[capture.args.indexOf("--label") + 1], "bug");
				assert.equal(capture.args[capture.args.indexOf("--title") + 1], "Embark title recovery blocked");
				assert.ok(capture.body.startsWith("The documented recovery failed."));
				assert.ok(capture.body.includes(
					`Model: model-a\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: report-${status}`,
				));
				assert.equal(report.isError, exitCode === 0 ? undefined : true);
				assert.equal(report.details.exitCode, exitCode);
				assert.equal(report.details.stdout, "fake stdout\n");
				assert.equal(report.details.stderr, "fake stderr\n");
				assert.deepEqual(startupState(session), pending);
				assert.equal(session.rec.sessionName, undefined);
				assert.deepEqual(session.rec.sessionNames, []);
				assert.equal(titleCall(session, "task", {}, pendingCtx).block, true);
			}
		}
		nextExitCode = 0;

		const history = "Issue detail\n\n---\nModel: historical\nHarness: Omp 18.0\nsession: old-session";
		const duplicateBody = `${history}\n\n---\nModel: historical\nHarness: Omp 18.0\nsession: old-session\n\n---\nModel: model-a\nProvider: provider-a\nHarness: Omp 19.4.2\nsession: session-a\n\n---\nModel: model-a\nProvider: provider-a\nHarness: Omp 19.4.2\nsession: session-a`;
		const originalFile = join(root, "issue-body.md");
		writeFileSync(originalFile, duplicateBody);
		const fileWrite = await execute(["issue", "edit", "91", "--body-file", originalFile]);
		assert.equal((fileWrite.capture.body.match(/Model: historical/gu) ?? []).length, 1);
		assert.equal((fileWrite.capture.body.match(/Model: model-a/gu) ?? []).length, 1);
		assert.ok(fileWrite.capture.body.startsWith("Issue detail"));
		assert.ok(
			fileWrite.capture.body.includes("---\nModel: historical\nHarness: Omp 18.0\nsession: old-session"),
			"the historical block keeps its shape and lowercase session field",
		);
		assert.ok(
			fileWrite.capture.body.includes("Model: model-a\nProvider: provider-a\nHarness: Omp 19.4.2\nsession: session-a"),
			"a capitalization-only session field is the same attribution, so nothing is appended",
		);
		assert.equal(
			(fileWrite.capture.body.match(/Session: session-a/gu) ?? []).length,
			0,
			"a capitalization-only difference does not append a block",
		);
		assert.equal(readFileSync(originalFile, "utf8"), duplicateBody, "the caller's body file remains unchanged");
		assert.equal(existsSync(fileWrite.capture.temporaryPath), false, "the private body copy was removed");

		model = "model-b";
		sessionId = "session-b";
		const taskDirectory = join(root, "task-worktree");
		mkdirSync(taskDirectory);
		const taskBodyPath = join(taskDirectory, "relative-body.md");
		writeFileSync(taskBodyPath, "Task worktree body");
		const taskDirectoryWrite = await execute(
			["issue", "comment", "91", "--body-file", "relative-body.md"], undefined, taskDirectory,
		);
		assert.equal(taskDirectoryWrite.capture.cwd, taskDirectory, "the explicit directory reaches the gh process");
		assert.ok(taskDirectoryWrite.capture.body.startsWith("Task worktree body"),
			"relative body files resolve from the explicit task directory");

		const callCount = ghCalls().length;
		const invalidCwd = await tool.execute("invalid-cwd", {
			args: ["issue", "comment", "91", "--body", "must not be written"],
			cwd: "relative-task-worktree",
		}, undefined, undefined, ctx);
		assert.equal(invalidCwd.isError, true);
		assert.match(invalidCwd.content[0].text, /cwd.*absolute/u);
		assert.equal(ghCalls().length, callCount, "a relative cwd is rejected before gh runs");

		const prCreateFile = await execute(["pr", "create", "--draft", "--title", "title", "--body-file", originalFile]);
		assert.ok(prCreateFile.capture.body.includes("Model: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b"));
		const prEdit = await execute(["pr", "edit", "7", "--body", "PR description"]);
		assert.ok(prEdit.capture.body.includes("Model: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b"));
		const issueComment = await execute(["issue", "comment", "91", "-b", "issue comment"]);
		assert.ok(issueComment.capture.body.includes("Model: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b"));
		const prCommentFile = await execute(["pr", "comment", "7", "--body-file", originalFile]);
		assert.ok(prCommentFile.capture.body.includes("Model: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b"));

		const publisher = "Publisher provenance:\n\n---\nModel: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b";
		const reviewer = { model: "mistral", provider: "gateway", session: "review-session" };
		const reviewFile = join(root, "review.json");
		writeFileSync(reviewFile, JSON.stringify({
			event: "COMMENT",
			body: "review summary",
			comments: [{ path: "a.js", line: 3, body: "line comment" }],
		}));

		// Review creation through the public wrapper is closed in every
		// spelling `gh` accepts; `daily_driver_post_review` is the only route.
		const rejectedForms = [
			["api", "-XPOST", "repos/o/r/pulls/7/reviews", "--input", reviewFile],
			["api", "-X", "POST", "repos/o/r/pulls/7/reviews", "--input", reviewFile],
			["api", "--method", "POST", "repos/o/r/pulls/7/reviews", "--input", reviewFile],
			["api", "--method=POST", "repos/o/r/pulls/7/reviews", "--input", reviewFile],
			["api", "repos/o/r/pulls/7/reviews", "--input", reviewFile],
			["api", "-f", "body=summary", "repos/o/r/pulls/7/reviews"],
			["api", "-f", "event=COMMENT", "repos/o/r/pulls/7/reviews"],
			["pr", "review", "7", "--comment", "--body", "summary"],
			["pr", "review", "7", "--body-file", reviewFile],
		];
		const submissionsBeforeRejection = reviewSubmissions().length;
		for (const args of rejectedForms) {
			const rejected = await execute(args);
			assert.equal(rejected.result.isError, true, JSON.stringify(args));
			assert.match(rejected.result.content[0].text, /daily_driver_post_review/u, JSON.stringify(args));
		}
		assert.equal(reviewSubmissions().length, submissionsBeforeRejection, "no rejected form reached gh");

		// A review edit stays available; only creation is diverted.
		const editReviewFile = join(root, "review-edit.json");
		writeFileSync(editReviewFile, JSON.stringify({
			body: `review summary\n\nReviewer model: mistral\nReviewer provider: gateway\nReviewer session: review-session\n\n${publisher}`,
		}));
		const reviewEdit = await execute(["api", "--method", "PATCH", "repos/o/r/pulls/7/reviews", "--input", editReviewFile], reviewer);
		assert.equal((reviewEdit.capture.payload.body.match(/Reviewer model:/gu) ?? []).length, 1);
		assert.equal((reviewEdit.capture.payload.body.match(/Publisher provenance:/gu) ?? []).length, 1);
		assert.equal((reviewEdit.capture.payload.body.match(/\nModel: model-b/gu) ?? []).length, 1);

		const verification = await execute(["pr", "comment", "7", "--body", "Fix delta passed"], {
			model: "other-reviewer", provider: "other-provider", session: "verification-session",
		});
		assert.equal(verification.capture.body, `Fix delta passed\n\nReviewer model: other-reviewer\nReviewer provider: other-provider\nReviewer session: verification-session\n\n${publisher}`);

		for (const [identity, model] of [[{ model: "other-reviewer" }, "other-reviewer"], [{}, "unreported"]]) {
			const unknown = await execute(["pr", "comment", "7", "--body", "Fix delta passed"], identity);
			assert.equal(unknown.capture.body, `Fix delta passed\n\nReviewer model: ${model}\nReviewer provider: unreported\nReviewer session: unreported\n\n${publisher}`);
		}

		// A read-only review listing is not a creation and is not diverted,
		// including when GET is spelled as a real method flag.
		for (const args of [
			["api", "--method", "GET", "repos/o/r/pulls/7/reviews"],
			["api", "-X", "GET", "repos/o/r/pulls/7/reviews"],
		]) {
			const reviewRead = await execute(args);
			assert.equal(reviewRead.result.isError, true, JSON.stringify(args));
			assert.match(reviewRead.result.content[0].text, /Only body-bearing/u);
			assert.doesNotMatch(reviewRead.result.content[0].text, /daily_driver_post_review/u);
		}

		// The implementing tool posts the reviewer's own review with the
		// reviewer's ordinary provenance, not implementor or publisher blocks.
		const postReview = session.tools.get("daily_driver_post_review");
		const sha = "a".repeat(40);
		prViewResponse = { headRefOid: sha, url: "https://github.com/o/r/pull/7" };
		const clean = await postReview.execute(
			"clean",
			{ pr: "7", commitId: sha, body: "Clean review\n\nCoverage: full diff." },
			undefined,
			undefined,
			ctx,
		);
		assert.equal(clean.isError, undefined, JSON.stringify(clean));
		assert.deepEqual(clean.details, {
			reviewId: 501,
			htmlUrl: "https://github.com/o/r/pull/7#pullrequestreview-501",
			commitId: sha,
		});
		const cleanCapture = JSON.parse(readFileSync(capturePath, "utf8"));
		assert.equal(cleanCapture.payload.event, "COMMENT");
		assert.equal(cleanCapture.payload.commit_id, sha);
		assert.equal("comments" in cleanCapture.payload, false);
		assert.equal(cleanCapture.args[cleanCapture.args.indexOf("--hostname") + 1], "github.com");
		assert.ok(cleanCapture.stdin.includes("Clean review"), "the caller's stdin stays available to gh");
		assert.equal((cleanCapture.payload.body.match(/Model: model-b/gu) ?? []).length, 1);
		assert.doesNotMatch(cleanCapture.payload.body, /Reviewer model:/u);
		assert.equal(existsSync(cleanCapture.temporaryPath), false, "the private review JSON was removed");

		const inlineReview = await postReview.execute("inline", {
			pr: "https://github.com/o/r/pull/7",
			commitId: sha,
			body: "Two findings.",
			comments: [
				{ path: "a.js", side: "RIGHT", line: 3, body: "first finding" },
				{ path: "b.js", side: "LEFT", line: 9, startLine: 4, startSide: "LEFT", body: "second finding" },
			],
		}, undefined, undefined, ctx);
		assert.equal(inlineReview.isError, undefined, JSON.stringify(inlineReview));
		const inlineCapture = JSON.parse(readFileSync(capturePath, "utf8"));
		assert.equal(inlineCapture.payload.event, "COMMENT");
		assert.equal(inlineCapture.payload.commit_id, sha);
		assert.equal(inlineCapture.payload.comments.length, 2);
		assert.equal(inlineCapture.payload.comments[0].path, "a.js");
		assert.equal(inlineCapture.payload.comments[0].side, "RIGHT");
		assert.equal(inlineCapture.payload.comments[0].line, 3);
		assert.equal(inlineCapture.payload.comments[1].start_line, 4);
		assert.equal(inlineCapture.payload.comments[1].start_side, "LEFT");
		for (const comment of inlineCapture.payload.comments) {
			assert.equal((comment.body.match(/Model: model-b/gu) ?? []).length, 1);
			assert.doesNotMatch(comment.body, /Reviewer model:/u);
		}
		assert.equal((inlineCapture.payload.body.match(/Model: model-b/gu) ?? []).length, 1);

		const beforeLocalRejections = reviewSubmissions().length;
		const localRejections = [
			[{ pr: "7", body: "x" }, /commitId/u, "invalid_commit_id"],
			[{ pr: "7", commitId: "not-a-sha", body: "x" }, /commitId/u, "invalid_commit_id"],
			[{ pr: "7", commitId: sha, body: "   " }, /body/u, "empty_body"],
			[{ pr: "7", commitId: sha, body: "x", comments: [{ path: "a.js", side: "MIDDLE", line: 1, body: "x" }] }, /side/u, "invalid_comments"],
			[{ pr: "7", commitId: sha, body: "x", comments: [{ path: "a.js", side: "RIGHT", line: 0, body: "x" }] }, /line/u, "invalid_comments"],
			[{ pr: "7", commitId: sha, body: "x", comments: [{ path: "a.js", side: "RIGHT", line: 1, body: "" }] }, /body/u, "invalid_comments"],
		];
		for (const [params, pattern, code] of localRejections) {
			const rejected = await postReview.execute("bad", params, undefined, undefined, ctx);
			assert.equal(rejected.isError, true, JSON.stringify(params));
			assert.match(rejected.content[0].text, pattern, JSON.stringify(params));
			assert.equal(rejected.details.code, code, JSON.stringify(params));
		}
		assert.equal(reviewSubmissions().length, beforeLocalRejections, "input rejections submit nothing");

		prViewResponse = { headRefOid: "b".repeat(40), url: "https://github.com/o/r/pull/7" };
		const moved = await postReview.execute("moved", { pr: "7", commitId: sha, body: "review" }, undefined, undefined, ctx);
		assert.equal(moved.isError, true);
		assert.match(moved.content[0].text, /head moved/u);
		assert.equal(moved.details.code, "head_moved");
		assert.equal(reviewSubmissions().length, beforeLocalRejections, "a moved head submits nothing");

		prViewResponse = { headRefOid: sha, url: "https://github.com/o/r/pull/7" };
		nextExitCode = 1;
		reviewStderr = "Validation Failed: line must be part of the diff\n";
		const invalid = await postReview.execute("invalid", {
			pr: "7",
			commitId: sha,
			body: "review",
			comments: [{ path: "a.js", side: "RIGHT", line: 999, body: "finding" }],
		}, undefined, undefined, ctx);
		assert.equal(invalid.isError, true);
		assert.match(invalid.content[0].text, /Validation Failed/u);
		assert.equal(invalid.details.code, "submission_failed");
		assert.equal(
			reviewSubmissions().length,
			beforeLocalRejections + 1,
			"GitHub validation errors are neither retried nor replaced by a comment",
		);

		nextExitCode = 124;
		reviewStderr = "timed out\n";
		const uncertain = await postReview.execute("uncertain", { pr: "7", commitId: sha, body: "review" }, undefined, undefined, ctx);
		assert.equal(uncertain.isError, true);
		assert.equal(uncertain.details.code, "submission_failed");
		assert.equal(
			reviewSubmissions().length,
			beforeLocalRejections + 2,
			"an uncertain submission is not automatically retried",
		);
		nextExitCode = 0;
		reviewStderr = undefined;

		reviewResponse = { id: 777, commit_id: sha };
		const noUrl = await postReview.execute("no-url", { pr: "7", commitId: sha, body: "review" }, undefined, undefined, ctx);
		assert.equal(noUrl.isError, true);
		assert.match(noUrl.content[0].text, /no review URL/u);
		assert.equal(noUrl.details.code, "ambiguous_result");
		assert.equal(reviewSubmissions().length, beforeLocalRejections + 3, "a URL-less result is reported as incomplete");
		reviewResponse = null;

		const replyFile = join(root, "reply.json");
		writeFileSync(replyFile, JSON.stringify({ body: "thread reply" }));
		const reply = await execute(["api", "-X", "POST", "repos/o/r/pulls/7/comments/99/replies", "--input", replyFile]);
		assert.ok(reply.capture.payload.body.includes("Model: model-b"));

		const shortBody = await execute(["issue", "comment", "91", "-binline shorthand"]);
		assert.ok(shortBody.capture.body.startsWith("inline shorthand"));
		assert.ok(shortBody.capture.body.includes("Model: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b"));

		// A child that never reads a large stdin payload must not crash the
		// write on EPIPE; the process result carries the outcome.
		ignoreStdin = true;
		const largeStdin = JSON.stringify({ body: "x".repeat(1_000_000) });
		const largeWrite = await tool.execute("large-stdin", {
			args: ["api", "--input", "-", "repos/o/r/issues/91"],
			stdin: largeStdin,
		}, undefined, undefined, ctx);
		ignoreStdin = false;
		assert.equal(largeWrite.isError, undefined);
		assert.equal(largeWrite.details.exitCode, 0);

		// The provider is part of the identity: same model, harness and
		// session with a different provider must append, or the block that
		// names the new serving provider is silently lost.
		const providerFile = join(root, "provider-change.md");
		writeFileSync(providerFile, "---\nModel: model-b\nProvider: provider-a\nHarness: Omp 19.4.2\nSession: session-b");
		provider = "provider-b";
		const providerChanged = await execute(["issue", "edit", "92", "--body-file", providerFile]);
		assert.equal(
			(providerChanged.capture.body.match(/Model: model-b/gu) ?? []).length,
			2,
			"a changed provider is a distinct attribution tuple",
		);
		assert.ok(providerChanged.capture.body.includes("Provider: provider-b\nHarness: Omp 19.4.2\nSession: session-b"));

		// No harness-reported provider identity: the block still appears,
		// with `n/a` rather than an inferred provider.
		provider = null;
		const missingProvider = await execute(["issue", "comment", "91", "--body", "no provider identity"]);
		assert.ok(missingProvider.capture.body.includes("Provider: n/a\nHarness: Omp 19.4.2\nSession: session-b"));

		// A historical block without a Provider line is the same attribution
		// as a current one whose provider is `n/a`: nothing is appended and
		// the historical text keeps its shape.
		const historicalFile = join(root, "historical-provider.md");
		writeFileSync(historicalFile, "---\nModel: model-b\nHarness: Omp 19.4.2\nsession: session-b");
		const historicalOnly = await execute(["issue", "edit", "93", "--body-file", historicalFile]);
		assert.equal(
			(historicalOnly.capture.body.match(/Model: model-b/gu) ?? []).length,
			1,
			"an absent historical provider compares as n/a and does not append",
		);
		assert.equal(
			(historicalOnly.capture.body.match(/Provider:/gu) ?? []).length,
			0,
			"the historical block is not rewritten",
		);

		// The model surface is the fallback when the models surface names no
		// provider.
		modelProvider = "fallback-provider";
		const fallbackProvider = await execute(["issue", "comment", "91", "--body", "fallback provider"]);
		assert.ok(
			fallbackProvider.capture.body.includes("Provider: fallback-provider\nHarness: Omp 19.4.2\nSession: session-b"),
		);

		// The models surface wins over the model's own provider.
		provider = "surface-provider";
		const surfacePrecedence = await execute(["issue", "comment", "91", "--body", "surface precedence"]);
		assert.ok(
			surfacePrecedence.capture.body.includes("Provider: surface-provider\nHarness: Omp 19.4.2\nSession: session-b"),
		);

		// A provider read failure records n/a rather than failing the write.
		provider = "provider-a";
		modelsCurrent = () => { throw new Error("provider surface unavailable"); };
		const unreadableProvider = await execute(["issue", "comment", "91", "--body", "unreadable provider"]);
		assert.ok(unreadableProvider.capture.body.includes("Provider: n/a\nHarness: Omp 19.4.2\nSession: session-b"));

		modelProvider = null;
		modelsCurrent = () => ({ id: model, provider });

		const editFile = join(root, "issue-edit.json");
		writeFileSync(editFile, JSON.stringify({ body: "edited issue body" }));
		const issueEdit = await execute(["api", "-X", "PATCH", "repos/o/r/issues/91", "--input", editFile]);
		assert.ok(issueEdit.capture.payload.body.startsWith("edited issue body"));
		assert.ok(issueEdit.capture.payload.body.includes("Model: model-b"));
		assert.equal(existsSync(issueEdit.capture.temporaryPath), false, "the private issue-edit JSON was removed");

		nextExitCode = 7;
		const failed = await execute(["pr", "comment", "7", "--body-file", originalFile]);
		assert.equal(failed.result.isError, true);
		assert.equal(failed.result.details.exitCode, 7);
		assert.equal(failed.result.details.stdout, "fake stdout\n");
		assert.equal(failed.result.details.stderr, "fake stderr\n");
		assert.equal(existsSync(failed.capture.temporaryPath), false, "failed writes also remove private body copies");
		assert.equal(readFileSync(versionLog, "utf8").trim().split("\n").length, 1, "the Omp version is read once per extension instance");

		nextExitCode = 0;
		ghStdout = "https://github.com/o/r/pull/7\n";
		const writesBefore = ghCalls().length;
		const created = await execute(["pr", "create", "--title", "fixture", "--body", "fixture"]);
		assert.equal(created.result.isError, undefined, "a successful PR write remains successful");
		assert.equal(created.result.details.exitCode, 0);
		assert.deepEqual(created.result.details.supervision, { url: "https://github.com/o/r/pull/7", registered: false });
		assert.match(created.result.content.map(part => part.text).join("\n"), /registration failed:.*do not repeat the write/iu);
		assert.equal(ghCalls().length, writesBefore + 1, "failed registration must not replay the PR write");
		ghStdout = "fake stdout\n";

		const missingVersion = makeSession({}, {
			githubWriteDependencies: {
				spawnProcess: (command, args, options) => spawn(command, args, { ...options, env: env() }),
				versionReader: () => { throw new Error("Omp executable unavailable"); },
			},
		});
		nextExitCode = 0;
		const missing = await missingVersion.tools.get("daily_driver_gh_write").execute(
			"missing-version",
			{ args: ["pr", "comment", "7", "--body", "fallback"] },
			undefined,
			undefined,
			ctx,
		);
		const fallback = JSON.parse(readFileSync(capturePath, "utf8"));
		assert.ok(fallback.body.includes("Harness: Omp n/a"));
		assert.equal(missing.isError, undefined);
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
});
check("attributed PR writes pass the task worktree into supervision registration", async () => {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-pr-register-worktree-"));
	try {
		const primary = join(root, "primary"), task = join(root, "task"), bin = join(root, "bin");
		mkdirSync(primary);
		mkdirSync(bin);
		const git = (cwd, ...args) => execFileSync("git", ["-C", cwd, ...args], {
			encoding: "utf8", stdio: ["ignore", "pipe", "pipe"],
		});
		git(primary, "init", "--quiet");
		git(primary, "remote", "add", "origin", "https://github.com/example/project.git");
		git(primary, "symbolic-ref", "HEAD", "refs/heads/master");
		git(primary, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
			"commit", "--allow-empty", "-qm", "Fixture");
		git(primary, "worktree", "add", "-b", "task", task);
		git(task, "update-ref", "refs/remotes/origin/task", "HEAD");
		git(task, "branch", "--set-upstream-to=origin/task");

		const capturePath = join(root, "gh-capture.json");
		const fakeGh = join(bin, "gh");
		writeFileSync(fakeGh, `#!/usr/bin/env node
const fs = require("node:fs");
fs.writeFileSync(${JSON.stringify(capturePath)}, JSON.stringify({ args: process.argv.slice(2), cwd: process.cwd() }));
process.stdout.write("https://github.com/example/project/pull/42\\n");
`, { mode: 0o755 });
		chmodSync(fakeGh, 0o755);

		const registrations = [];
		let headCwd;
		const session = makeSession({ settingsManagerFactory: fakeModelClassSettings }, {
			modelTagsSetting: fakeModelTagsSetting,
			githubWriteDependencies: {
				spawnProcess: (command, args, options) => spawn(command, args, {
					...options, env: { ...process.env, PATH: `${bin}${delimiter}${process.env.PATH ?? ""}` },
				}),
				versionReader: () => "19.9.0",
			},
			rmbDependencies: {
				connectRmb: () => async () => {},
				collectRmbServices: async () => [],
				readPrHead: async (_host, _repository, _number, cwd) => {
					headCwd = cwd;
					return { number: 42, base: "example/project", repository: "example/project", ref: "task" };
				},
				invokeRmbNative: async (_ctx, operation) => operation.owner_issue_generation ? { generation: 5 } : {},
				registerOwnedRmb: async (_ctx, _pi, request) => {
					registrations.push(request);
					return { version: 1, inspection: { stopped: false }, refresh: true };
				},
			},
		});
		const route = { schema: 4, lifecycle: "active", completed: false, issue: 17, modelClass: "routine", status: "selected" };
		route.owners = [{ ...route }];
		const entries = [
			...[1, 2, 3].map(id => ({ id: String(id), timestamp: `2026-01-01T00:00:0${id}Z`, type: "message" })),
			{ type: "custom", customType: "daily-driver-undertaking-route", data: route },
		];
		const sessionId = "task-registration-session";
		const ctx = {
			cwd: primary,
			agent: { kind: "main", id: "owner" },
			model: { id: "fixture" },
			models: { current: () => ({ id: "fixture", provider: "fixture" }) },
			sessionManager: {
				getSessionId: () => sessionId,
				getSessionFile: () => join(root, "session.jsonl"),
				getEntries: () => entries,
				getBranch: () => entries,
			},
			ui: { notify() {} },
			modelRegistry: { authStorage: {} },
		};
		await session.fire("session_start", {}, ctx);

		const result = await session.tools.get("daily_driver_gh_write").execute("pr-edit", {
			args: ["pr", "edit", "42", "--body", "Updated description"],
			cwd: task,
		}, undefined, undefined, ctx);
		assert.equal(result.isError, undefined);
		assert.equal(result.details.exitCode, 0);
		assert.deepEqual(result.details.supervision, {
			url: "https://github.com/example/project/pull/42", registered: true,
		});
		assert.equal(JSON.parse(readFileSync(capturePath, "utf8")).cwd, task,
			"gh itself runs in the requested task worktree");
		assert.equal(headCwd, task,
			"the explicit write worktree reaches PR head verification and supervision registration");
		assert.equal(registrations.length, 1);
		assert.equal(registrations[0].issue, 17);
		assert.equal(registrations[0].worktree, realpathSync(task));
		assert.equal(registrations[0].branch, "task");
		assert.equal(registrations[0].pr_coverage, true);
		await session.fire("session_shutdown", {}, ctx);
	} finally { rmSync(root, { recursive: true, force: true }); }
});

check("a context with no readable name and no recorded call is allowed, loudly", () => {
	const s = makeSession();
	const lines = [];
	const original = console.error;
	console.error = (...args) => lines.push(args.join(" "));
	try {
		assert.equal(titleCall(s, "task", { tasks: [] }, { cwd: "/tmp", ui: {} }), undefined);
	} finally {
		console.error = original;
	}
	assert.ok(lines.some((line) => /title gate/.test(line)), "the operator is told on stderr");
});

let nextGuardCall = 1;
function guardDecision(toolName, input, cwd) {
	const s = makeSession();
	return s.fire(
		"tool_call",
		{
			type: "tool_call",
			toolCallId: `guard-${nextGuardCall++}`,
			toolName,
			input,
		},
		{ cwd, ui: {} },
	);
}

function checkGuard(name, blocked, toolName, input, cwd) {
	check(name, () => {
		const decision = guardDecision(toolName, input, cwd);
		if (blocked) {
			assert.equal(decision?.block, true);
			assert.equal(typeof decision.reason, "string");
		} else {
			assert.equal(decision, undefined);
		}
	});
}

function captureGitCalls(run) {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-git-calls-"));
	const bin = join(root, "bin");
	const log = join(root, "calls.log");
	const wrapper = join(bin, "git");
	mkdirSync(bin);
	const realGit = execFileSync("which", ["git"], { encoding: "utf8" }).trim();
	writeFileSync(wrapper, `#!/usr/bin/env node
const fs = require("node:fs");
const { spawnSync } = require("node:child_process");
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify(process.argv.slice(2)) + "\\n");
const result = spawnSync(${JSON.stringify(realGit)}, process.argv.slice(2), {
  encoding: "utf8",
  env: process.env,
});
if (result.stdout) process.stdout.write(result.stdout);
if (result.stderr) process.stderr.write(result.stderr);
process.exitCode = result.status ?? 1;
`);
	chmodSync(wrapper, 0o755);
	const previousPath = process.env.PATH;
	process.env.PATH = `${bin}${delimiter}${previousPath ?? ""}`;
	try {
		const calls = () => existsSync(log)
			? readFileSync(log, "utf8").trim().split("\n").filter(Boolean).map((line) => JSON.parse(line))
			: [];
		calls.clear = () => writeFileSync(log, "");
		calls.root = root;
		return run(calls);
	} finally {
		if (previousPath === undefined) delete process.env.PATH;
		else process.env.PATH = previousPath;
		rmSync(root, { recursive: true, force: true });
	}
}

check("file mutation lookups are shared within a call but not across calls", () => {
	captureGitCalls((calls) => {
		const operation = (path) => `@@:open ${path}
@@:find
old
@@:rep
new
`;
		const lookupCommands = () => calls().map((args) => args.slice(2));
		const one = guardDecision(
			"edit",
			{ input: operation(resolve(worktrees.task, "one.txt")) },
			worktrees.task,
		);
		assert.equal(one, undefined);
		assert.deepEqual(lookupCommands(), [
			["rev-parse", "--show-toplevel"],
			["worktree", "list", "--porcelain", "-z"],
		]);

		calls.clear();
		const many = Array.from({ length: 25 }, (_, index) =>
			operation(resolve(worktrees.task, `file-${index}.txt`)),
		).join("");
		assert.equal(guardDecision("edit", { input: many }, worktrees.task), undefined);
		assert.deepEqual(lookupCommands(), [
			["rev-parse", "--show-toplevel"],
			["worktree", "list", "--porcelain", "-z"],
		]);

		calls.clear();
		const failed = Array.from({ length: 2 }, (_, index) =>
			operation(resolve(worktrees.outside, `missing-${index}.txt`)),
		).join("");
		assert.equal(guardDecision("edit", { input: failed }, worktrees.outside), undefined);
		assert.deepEqual(lookupCommands(), [
			["rev-parse", "--show-toplevel"],
			["rev-parse", "--show-toplevel"],
		]);

		calls.clear();
		const first = guardDecision(
			"write",
			{ path: resolve(worktrees.task, "before-topology-change.txt"), content: "safe\n" },
			worktrees.task,
		);
		assert.equal(first, undefined);
		assert.equal(lookupCommands().length, 2);
		const addedWorktree = join(calls.root, "added-worktree");
		runGit(worktrees.primary, "worktree", "add", "--detach", addedWorktree);
		calls.clear();
		try {
			const afterChange = guardDecision(
				"write",
				{ path: resolve(addedWorktree, "after-topology-change.txt"), content: "safe\n" },
				addedWorktree,
			);
			assert.equal(afterChange, undefined);
			assert.deepEqual(lookupCommands(), [
				["rev-parse", "--show-toplevel"],
				["worktree", "list", "--porcelain", "-z"],
			]);
		} finally {
			runGit(worktrees.primary, "worktree", "remove", addedWorktree);
		}
	});
});

check("file targets in distinct directories and repositories use distinct lookup keys", () => {
	const firstDirectory = resolve(worktrees.task, "lookup-first");
	const secondDirectory = resolve(worktrees.task, "lookup-second");
	mkdirSync(firstDirectory);
	mkdirSync(secondDirectory);
	const otherRepository = mkdtempSync(resolve(tmpdir(), "daily-driver-other-repository-"));
	const otherWorktree = resolve(otherRepository, "linked");
	runGit(otherRepository, "init", "-b", "master");
	runGit(otherRepository, "config", "user.name", "Extension Check");
	runGit(otherRepository, "config", "user.email", "extension-check@example.invalid");
	writeFileSync(resolve(otherRepository, "tracked.txt"), "other repository\n");
	runGit(otherRepository, "add", "tracked.txt");
	runGit(otherRepository, "commit", "-m", "Initial fixture");
	runGit(otherRepository, "worktree", "add", "-b", "feature/linked", otherWorktree);
	try {
		captureGitCalls((calls) => {
			const operation = (path) => `@@:open ${path}
@@:find
old
@@:rep
new
`;
			const lookupCommands = () => calls().map((args) => args.slice(2));
			const directories = operation(resolve(firstDirectory, "file.txt")) +
				operation(resolve(secondDirectory, "file.txt"));
			assert.equal(guardDecision("edit", { input: directories }, worktrees.task), undefined);
			assert.deepEqual(lookupCommands(), [
				["rev-parse", "--show-toplevel"],
				["worktree", "list", "--porcelain", "-z"],
				["rev-parse", "--show-toplevel"],
			]);

			calls.clear();
			const repositories = operation(resolve(worktrees.task, "file.txt")) +
				operation(resolve(otherWorktree, "file.txt"));
			assert.equal(guardDecision("edit", { input: repositories }, worktrees.task), undefined);
			assert.deepEqual(lookupCommands(), [
				["rev-parse", "--show-toplevel"],
				["worktree", "list", "--porcelain", "-z"],
				["rev-parse", "--show-toplevel"],
				["worktree", "list", "--porcelain", "-z"],
			]);
		});
	} finally {
		runGit(otherRepository, "worktree", "remove", otherWorktree);
		rmSync(otherRepository, { recursive: true, force: true });
	}
});

check("relative edit from primary cwd reports the classified target and branch", () => {
	const decision = guardDecision(
		"edit",
		{
			input:
				"*** Begin Patch\n[tracked.txt#ABCD]\n" +
				"PUT 1.=1:\n+unsafe\n*** End Patch\n",
		},
		worktrees.primary,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, /Blocked edit: the target is in the primary checkout/u);
	assert.match(decision.reason, /Supplied target: tracked\.txt/u);
	assert.match(decision.reason, new RegExp(`Tool cwd: ${worktrees.primary}`));
	assert.match(decision.reason, new RegExp(`Resolved target: ${resolve(worktrees.primary, "tracked.txt")}`));
	assert.match(decision.reason, new RegExp(`Containing worktree: ${worktrees.primary}`));
	assert.match(decision.reason, /Branch state: attached \(refs\/heads\/master\)/u);
	assert.doesNotMatch(decision.reason, /detached worktree/u);
});

check("multi-file edit reports the first disallowed target, not an allowed target", () => {
	const allowed = resolve(worktrees.task, "tracked.txt");
	const blocked = resolve(worktrees.primary, "tracked.txt");
	const decision = guardDecision(
		"edit",
		{
			input:
				`*** Begin Patch\n[${allowed}#ABCD]\nPUT 1.=1:\n+safe\n` +
				`[${blocked}#ABCD]\nPUT 1.=1:\n+unsafe\n*** End Patch\n`,
		},
		worktrees.task,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, new RegExp(`Supplied target: ${blocked}`));
	assert.match(decision.reason, new RegExp(`Resolved target: ${blocked}`));
});

check("active edit headers classify every exact worktree target", () => {
	const allowed = resolve(worktrees.task, "file with spaces.txt");
	const blocked = resolve(worktrees.primary, "file with spaces.txt");
	const operation = (path) => `@@:open ${path}
@@:find
old
@@:rep
new
`;
	assert.equal(guardDecision("edit", { input: operation(allowed) }, worktrees.primary), undefined);
	const primary = guardDecision("edit", { input: operation(blocked) }, worktrees.task);
	assert.equal(primary?.block, true);
	assert.ok(primary.reason.includes(`Supplied target: ${blocked}`));
	assert.ok(primary.reason.includes(`Resolved target: ${blocked}`));
	const mixed = guardDecision("edit", { input: `@@:begin
${operation(allowed)}${operation(blocked)}@@:end` }, worktrees.task);
	assert.equal(mixed?.block, true);
	assert.ok(mixed.reason.includes(`Supplied target: ${blocked}`));
	assert.ok(mixed.reason.includes(`Resolved target: ${blocked}`));
});

check("active edit content cannot supply escaped or legacy targets", () => {
	const allowed = resolve(worktrees.task, "tracked.txt");
	const blocked = resolve(worktrees.primary, "tracked.txt");
	const input = String.raw`@@:open ${allowed}
@@:find
\@@:open ${blocked}
` +
		`\\@@:open ${blocked}
*** Update File: ${blocked}
@@:rep
new
`;
	assert.equal(guardDecision("edit", { input }, worktrees.primary), undefined);
	const structured = guardDecision("edit", { path: blocked, input }, worktrees.task);
	assert.equal(structured?.block, true);
	assert.ok(structured.reason.includes(`Supplied target: ${blocked}`));
	const escapedOnly = guardDecision("edit", { input: String.raw`\@@:open ${allowed}` }, worktrees.primary);
	assert.equal(escapedOnly?.block, true);
	assert.match(escapedOnly.reason, /no file target was parsed; used tool cwd fallback/u);
	assert.equal(guardDecision("edit", { input: String.raw`\@@:open ${allowed}` }, undefined)?.block, true);
});

check("active edit follows Omp preamble and JSON path normalization", () => {
	const allowed = resolve(worktrees.task, "file with spaces.txt");
	const blocked = resolve(worktrees.primary, "file with spaces.txt");
	const operation = (path) => `@@:open ${path}\n@@:find\nold\n@@:rep\nnew\n`;
	const input = `\n  \n@@:begin\n\n${operation(allowed)}${operation(JSON.stringify(blocked))}@@:end`;
	const decision = guardDecision("edit", { input }, worktrees.task);
	assert.equal(decision?.block, true);
	assert.ok(decision.reason.includes(`Supplied target: ${blocked}`));
	assert.ok(decision.reason.includes(`Resolved target: ${blocked}`));
	const padded = guardDecision("edit", { input: operation(` ${blocked}  `) }, worktrees.task);
	assert.equal(padded?.block, true);
	assert.ok(padded.reason.includes(`Resolved target: ${blocked}`));
});

check("legacy payload content cannot conceal its primary target", () => {
	const blocked = resolve(worktrees.primary, "tracked.txt");
	const allowed = resolve(worktrees.task, "tracked.txt");
	const input = `*** Begin Patch\n*** Update File: ${blocked}\n@@\n-old\n+@@:open ${allowed}\n*** End Patch\n`;
	const decision = guardDecision("edit", { input }, worktrees.task);
	assert.equal(decision?.block, true);
	assert.ok(decision.reason.includes(`Supplied target: ${blocked}`));
});
check("unparsed edit target identifies cwd fallback without inventing a file", () => {
	const decision = guardDecision("edit", { input: "unrecognized edit payload" }, worktrees.primary);
	assert.equal(decision.block, true);
	assert.match(decision.reason, /no file target was parsed; used tool cwd fallback/u);
	assert.match(decision.reason, new RegExp(`Resolved target: ${worktrees.primary}`));
	assert.doesNotMatch(decision.reason, /Supplied target:/u);
});

check("detached primary rejection distinguishes primary root from branch state", () => {
	const decision = guardDecision(
		"write",
		{ path: "tracked.txt", content: "unsafe\n" },
		detachedPrimary.primary,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, /primary checkout/u);
	assert.match(decision.reason, /Branch state: detached \(no branch attached\)/u);
	assert.doesNotMatch(decision.reason, /detached worktree/u);
});

// --- repository boundary ---------------------------------------------------
checkGuard(
	"a write in the primary worktree is blocked",
	true,
	"write",
	{ path: "new.txt", content: "unsafe\n" },
	worktrees.primary,
);

checkGuard(
	"an edit targeting the primary worktree is blocked",
	true,
	"edit",
	{
		input:
			`*** Begin Patch\n[${resolve(worktrees.primary, "tracked.txt")}#ABCD]\n` +
			"PUT 1.=1:\n+unsafe\n*** End Patch\n",
	},
	worktrees.task,
);

checkGuard(
	"a write in an attached feature worktree passes",
	false,
	"write",
	{ path: resolve(worktrees.task, "new.txt"), content: "safe\n" },
	worktrees.primary,
);

checkGuard(
	"an edit in an attached feature worktree passes",
	false,
	"edit",
	{
		input:
			`<SM:EDIT path="${resolve(worktrees.task, "tracked.txt")}">\n` +
			"<SM:FIND>\nprimary\n</SM:FIND>\n<SM:PUT>\nsafe\n</SM:PUT>\n</SM:EDIT>",
	},
	worktrees.primary,
);

// HOME is a fixture directory, not the user's home. The edit header has the
// spelling Omp emits after read, while the tool cwd stays in the primary.
function homeEdit(target) {
	return {
		input:
			`*** Begin Patch\n[~/${target}#ABCD]\n` +
			"PUT 1.=1:\n+safe\n*** End Patch\n",
	};
}

for (const [name, blocked, target] of [
	["an existing feature branch reattached in a worktree accepts a home-shortened edit", false, "task/tracked.txt"],
	["a home-shortened edit into the primary remains blocked", true, "primary/tracked.txt"],
	["a home-shortened edit into a detached non-primary worktree passes", false, "detached/tracked.txt"],
	["a home-shortened symlink into the primary remains blocked", true, "task/primary-file-link.txt"],
	["a native edit with a doubled home slash still guards the primary", true, resolve(worktrees.primary, "tracked.txt")],
]) {
	check(name, () => {
		const previousHome = process.env.HOME;
		process.env.HOME = worktrees.root;
		try {
			const decision = guardDecision("edit", homeEdit(target), worktrees.primary);
			if (blocked) {
				assert.equal(decision?.block, true);
				assert.match(decision.reason, /Containing worktree:/u);
			} else {
				assert.equal(decision, undefined);
			}
		} finally {
			if (previousHome === undefined) delete process.env.HOME;
			else process.env.HOME = previousHome;
		}
	});
}

// Omp's JavaScript write and bash resolvers keep doubled slashes after HOME.
// The native edit resolver instead interprets the remainder as absolute.
for (const [name, toolName, input] of [
	["a doubled home slash cannot write to the primary", "write", { path: "~//primary/tracked.txt", content: "unsafe\n" }],
	["a doubled home slash cannot select the primary as bash cwd", "bash", { command: "git switch feature/wrong-place", cwd: "~//primary" }],
]) {
	check(name, () => {
		const previousHome = process.env.HOME;
		process.env.HOME = worktrees.root;
		try {
			const decision = guardDecision(toolName, input, worktrees.task);
			assert.equal(decision?.block, true);
			if (toolName === "bash") {
				assert.equal(decision.reason, WORKTREE_BLOCK_REASON);
			} else {
				assert.match(decision.reason, /primary checkout/u);
				assert.match(decision.reason, /Resolved target:/u);
			}
		} finally {
			if (previousHome === undefined) delete process.env.HOME;
			else process.env.HOME = previousHome;
		}
	});
}

checkGuard(
	"an attached-worktree symlink cannot redirect a write into the primary",
	true,
	"write",
	{ path: worktrees.primaryFileLink, content: "unsafe\n" },
	worktrees.task,
);

checkGuard(
	"a detached non-primary worktree does not require a branch for file edits",
	false,
	"write",
	{ path: "tracked.txt", content: "safe\n" },
	worktrees.detached,
);

check("symlinked primary target reports its canonical target", () => {
	const decision = guardDecision(
		"write",
		{ path: worktrees.primaryFileLink, content: "unsafe\n" },
		worktrees.task,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, new RegExp(`Supplied target: ${worktrees.primaryFileLink}`));
	assert.match(decision.reason, new RegExp(`Resolved target: ${resolve(worktrees.primary, "tracked.txt")}`));
});


check("new target through symlinked parent reports canonical primary path", () => {
	const target = resolve(worktrees.primaryDirectoryLink, "new-file.txt");
	const canonicalTarget = resolve(worktrees.primary, "new-file.txt");
	const decision = guardDecision(
		"write",
		{ path: target, content: "unsafe\n" },
		worktrees.task,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, new RegExp(`Supplied target: ${target}`));
	assert.match(decision.reason, new RegExp(`Resolved target: ${canonicalTarget}`));
	assert.match(decision.reason, new RegExp(`Containing worktree: ${worktrees.primary}`));
});
check("move destination into primary is the reported offending target", () => {
	const destination = resolve(worktrees.primary, "moved.txt");
	const decision = guardDecision(
		"edit",
		{
			input:
				`*** Begin Patch\n[${resolve(worktrees.task, "tracked.txt")}#ABCD]\n` +
				`MV ${destination}\n*** End Patch\n`,
		},
		worktrees.task,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, new RegExp(`Supplied target: ${destination}`));
	assert.match(decision.reason, new RegExp(`Resolved target: ${destination}`));
});

check("absolute primary target from task cwd is explicitly identified", () => {
	const target = resolve(worktrees.primary, "tracked.txt");
	const decision = guardDecision(
		"edit",
		{ input: `*** Begin Patch\n[${target}#ABCD]\nPUT 1.=1:\n+unsafe\n*** End Patch\n` },
		worktrees.task,
	);
	assert.equal(decision.block, true);
	assert.match(decision.reason, new RegExp(`Supplied target: ${target}`));
	assert.match(decision.reason, new RegExp(`Tool cwd: ${worktrees.task}`));
});
checkGuard(
	"a write in a detached non-primary worktree passes",
	false,
	"write",
	{ path: "new.txt", content: "unsafe\n" },
	worktrees.detached,
);

checkGuard(
	"an edit in a detached non-primary worktree passes",
	false,
	"edit",
	{
		input:
			`*** Begin Patch\n*** Update File: ${resolve(worktrees.detached, "tracked.txt")}\n` +
			"@@\n-primary\n+unsafe\n*** End Patch\n",
	},
	worktrees.task,
);

check("external detached recovery preserves task history and a dirty primary", () => {
	const fixture = makeWorktreeFixture();
	try {
		writeFileSync(resolve(fixture.primary, "tracked.txt"), "dirty primary\n");
		writeFileSync(resolve(fixture.primary, "untracked.txt"), "existing user work\n");
		const primaryState = () => ({
			branch: runGit(fixture.primary, "symbolic-ref", "HEAD"),
			head: runGit(fixture.primary, "rev-parse", "HEAD"),
			index: readFileSync(resolve(fixture.primary, ".git", "index")).toString("hex"),
			tracked: readFileSync(resolve(fixture.primary, "tracked.txt"), "utf8"),
			untracked: readFileSync(resolve(fixture.primary, "untracked.txt"), "utf8"),
		});
		const before = primaryState();
		// Task-only history must not be lost by recovering at the default base.
		writeFileSync(resolve(fixture.task, "task-history.txt"), "task history\n");
		runGit(fixture.task, "add", "task-history.txt");
		runGit(fixture.task, "commit", "-m", "Task-only fixture history");
		const tip = runGit(fixture.task, "rev-parse", "HEAD");
		const external = resolve(fixture.root, "external placement", "task with spaces");
		mkdirSync(resolve(fixture.root, "external placement"));
		runGit(fixture.task, "worktree", "add", "--detach", external, "HEAD");
		assert.equal(guardDecision("write", { path: resolve(external, "edit.txt") }, fixture.primary), undefined);
		writeFileSync(resolve(external, "edit.txt"), "detached task edit\n");
		const primaryLink = resolve(external, "primary-link");
		symlinkSync(fixture.primary, primaryLink, "dir");
		assert.equal(guardDecision("write", { path: resolve(primaryLink, "tracked.txt") }, external)?.block, true);
		// A nested repository has its own primary, even inside a feature tree.
		const nested = resolve(external, "nested");
		mkdirSync(nested);
		runGit(nested, "init", "-b", "master");
		assert.equal(guardDecision("write", { path: resolve(nested, "file.txt") }, external)?.block, true);
		assert.equal(guardDecision("bash", { command: "git switch -c feature/recovered" }, external), undefined);
		runGit(external, "switch", "-c", "feature/recovered");
		assert.equal(runGit(external, "rev-parse", "HEAD"), tip);
		assert.equal(readFileSync(resolve(external, "edit.txt"), "utf8"), "detached task edit\n");
		runGit(external, "add", "edit.txt");
		runGit(external, "commit", "-m", "Recovered task edit");
		assert.equal(runGit(external, "rev-parse", "HEAD^"), tip);
		assert.deepEqual(primaryState(), before);
	} finally {
		rmSync(fixture.root, { recursive: true, force: true });
	}
});

checkGuard(
	"an edit cannot move a feature-worktree file into the primary worktree",
	true,
	"edit",
	{
		input:
			`*** Begin Patch\n[${resolve(worktrees.task, "tracked.txt")}#ABCD]\n` +
			`MV ${resolve(worktrees.primary, "moved.txt")}\n*** End Patch\n`,
	},
	worktrees.task,
);

checkGuard(
	"a write to a non-Git path passes",
	false,
	"write",
	{ path: resolve(worktrees.outside, "new.txt"), content: "ordinary\n" },
	worktrees.primary,
);

checkGuard(
	"an edit to a non-Git path passes",
	false,
	"edit",
	{ path: resolve(worktrees.outside, "ordinary.txt"), old_string: "a", new_string: "b" },
	worktrees.primary,
);

checkGuard(
	"a synthetic device write passes",
	false,
	"write",
	{ path: "xd://daily_driver_set_session_title", content: "{}" },
	worktrees.primary,
);

checkGuard(
	"git checkout in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git checkout -b feature/wrong-place" },
	worktrees.primary,
);

checkGuard(
	"git switch in the primary worktree is blocked",
	true,
	"bash",
	{ command: "  git switch feature/wrong-place" },
	worktrees.primary,
);

checkGuard(
	"git -C cannot switch the primary branch from a feature worktree",
	true,
	"bash",
	{ command: `git -C "${worktrees.primary}" switch feature/wrong-place` },
	worktrees.task,
);

checkGuard(
	"--work-tree cannot disguise a primary branch switch",
	true,
	"bash",
	{
		command:
			`git --work-tree="${worktrees.task}" ` +
			"switch feature/wrong-place",
	},
	worktrees.primary,
);

checkGuard(
	"--git-dir cannot switch the primary HEAD from a feature worktree",
	true,
	"bash",
	{
		command:
			`git --git-dir="${resolve(worktrees.primary, ".git")}" ` +
			"switch feature/wrong-place",
	},
	worktrees.task,
);

checkGuard(
	"GIT_DIR cannot switch the primary HEAD from a feature worktree",
	true,
	"bash",
	{
		command:
			`GIT_DIR="${resolve(worktrees.primary, ".git")}" ` +
			"git switch feature/wrong-place",
	},
	worktrees.task,
);

checkGuard(
	"--work-tree cannot direct a feature HEAD switch into primary files",
	true,
	"bash",
	{
		command:
			`git --git-dir="${resolve(worktrees.task, ".git")}" ` +
			`--work-tree="${worktrees.primary}" switch feature/wrong-place`,
	},
	worktrees.task,
);

checkGuard(
	"a primary checkout path restore is blocked, as `git restore` is",
	true,
	"bash",
	{ command: "git checkout -- tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"a bare git checkout in the primary worktree passes",
	false,
	"bash",
	{ command: "git checkout" },
	worktrees.primary,
);

checkGuard(
	"quoted Git prose is not mistaken for a branch switch",
	false,
	"bash",
	{ command: 'printf "%s\\n" "git switch feature/not-executed"' },
	worktrees.primary,
);

checkGuard(
	"worktree creation from the primary checkout passes",
	false,
	"bash",
	{ command: "git worktree add -b feature/right-place ../right-place master" },
	worktrees.primary,
);

checkGuard(
	"attaching a detached task worktree to its branch passes",
	false,
	"bash",
	{ command: "git switch -c feature/detached-fix master", cwd: worktrees.detached },
	worktrees.primary,
);

checkGuard(
	"changing into a detached task worktree before attachment passes",
	false,
	"bash",
	{ command: `cd "${worktrees.detached}" && git switch -c feature/detached-fix master` },
	worktrees.primary,
);

checkGuard(
	"a branch switch inside an attached feature worktree passes",
	false,
	"bash",
	{ command: "git switch feature/another-task" },
	worktrees.task,
);

checkGuard(
	"an explicit feature-worktree Git directory passes",
	false,
	"bash",
	{
		command:
			`git --git-dir="${resolve(worktrees.task, ".git")}" ` +
			"switch feature/another-task",
	},
	worktrees.primary,
);

// --- the working-tree rewrites beyond checkout and switch (#289) -----------
// Each pair is one subcommand: the destructive form denied in the primary
// checkout, and — where the manual gives it one — the harmless form that must
// stay available, so the guard does not become an obstacle to ordinary work.

checkGuard(
	"git reset --hard in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git reset --hard HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"git reset --merge in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git reset --merge" },
	worktrees.primary,
);

checkGuard(
	"git reset --keep in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git reset --keep HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"a reset mode the guard has never met is blocked, not assumed harmless",
	true,
	"bash",
	{ command: "git reset --some-future-mode HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"a reset mode that expands is blocked rather than read",
	true,
	"bash",
	{ command: "m=--hard; git reset $m HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"git reset --soft in the primary worktree passes",
	false,
	"bash",
	{ command: "git reset --soft HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"an index-only git reset in the primary worktree passes",
	false,
	"bash",
	{ command: "git reset -q -- tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"git reset --hard inside an attached feature worktree passes",
	false,
	"bash",
	{ command: "git reset --hard HEAD~1" },
	worktrees.task,
);

checkGuard(
	"git rm in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git rm -r tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"git rm --cached in the primary worktree passes",
	false,
	"bash",
	{ command: "git rm --cached tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"git mv in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git mv tracked.txt other.txt" },
	worktrees.primary,
);

checkGuard(
	"git mv --dry-run in the primary worktree passes",
	false,
	"bash",
	{ command: "git mv -n tracked.txt other.txt" },
	worktrees.primary,
);

checkGuard(
	"git bisect start in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git bisect start HEAD HEAD" },
	worktrees.primary,
);

checkGuard(
	"git bisect log in the primary worktree passes",
	false,
	"bash",
	{ command: "git bisect log" },
	worktrees.primary,
);

checkGuard(
	"git sparse-checkout set in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git sparse-checkout set nothing" },
	worktrees.primary,
);

checkGuard(
	"git sparse-checkout list in the primary worktree passes",
	false,
	"bash",
	{ command: "git sparse-checkout list" },
	worktrees.primary,
);

checkGuard(
	"git submodule update --force in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git submodule update --force" },
	worktrees.primary,
);

checkGuard(
	"git submodule status in the primary worktree passes",
	false,
	"bash",
	{ command: "git submodule status" },
	worktrees.primary,
);

// An alias renames a guarded subcommand into one the recognizer has never
// met, so a command that defines one carries a subcommand it cannot read.
checkGuard(
	"an inline alias definition is refused rather than read past",
	true,
	"bash",
	{ command: `git -C "${worktrees.primary}" -c alias.q=switch q feature/x` },
	worktrees.task,
);

checkGuard(
	"an inline alias definition with an attached value is refused too",
	true,
	"bash",
	{ command: "git -calias.q=switch q feature/x" },
	worktrees.primary,
);

checkGuard(
	"an ordinary -c setting is still read past",
	false,
	"bash",
	{ command: "git -c core.pager=cat log --oneline -1" },
	worktrees.primary,
);

// A configured alias renames a guarded subcommand just as an inline one does,
// and the word alone says nothing about it. The guard asks Git what the word
// means rather than reading past it.
checkGuard(
	"a configured alias for checkout is blocked in the primary worktree",
	true,
	"bash",
	{ command: "git co feature/x" },
	worktrees.primary,
);

checkGuard(
	"a configured alias for switch is blocked in the primary worktree",
	true,
	"bash",
	{ command: "git sw feature/x" },
	worktrees.primary,
);

checkGuard(
	"a configured alias carrying the destructive form is blocked",
	true,
	"bash",
	{ command: "git undo HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"an alias naming another alias is followed to the guarded command",
	true,
	"bash",
	{ command: "git chain feature/x" },
	worktrees.primary,
);

checkGuard(
	"an alias whose expansion selects the primary is blocked from elsewhere",
	true,
	"bash",
	{ command: `git -C "${worktrees.primary}" elsewhere feature/x` },
	worktrees.task,
);

checkGuard(
	"a shell alias the guard cannot read is blocked in the primary worktree",
	true,
	"bash",
	{ command: "git visual" },
	worktrees.primary,
);

checkGuard(
	"a loop of aliases is refused rather than followed",
	true,
	"bash",
	{ command: "git loop feature/x" },
	worktrees.primary,
);

checkGuard(
	"an alias for a read-only command still passes in the primary worktree",
	false,
	"bash",
	{ command: "git lg -1" },
	worktrees.primary,
);

checkGuard(
	"a shell alias passes inside an attached feature worktree",
	false,
	"bash",
	{ command: "git visual" },
	worktrees.task,
);

checkGuard(
	"a subcommand that is no alias is still read as itself",
	false,
	"bash",
	{ command: "git status --porcelain" },
	worktrees.primary,
);

checkGuard(
	"an alias for checkout passes inside an attached feature worktree",
	false,
	"bash",
	{ command: "git co feature/x" },
	worktrees.task,
);

// A `--git-dir` selects the repository whose config the alias comes from, so
// the lookup follows it: reading the alias in the shell's own directory finds
// nothing and lets the aliased spelling through where the plain one is
// blocked.
checkGuard(
	"an alias is read from the repository --git-dir selects",
	true,
	"bash",
	{
		command:
			`git --git-dir="${resolve(worktrees.primary, ".git")}" ` +
			`--work-tree="${worktrees.primary}" co feature/x`,
	},
	worktrees.outside,
);

// A `--git-dir` whose value expands hides that repository's own config, so
// the lookup falls back to the directory it can reach. Refusing instead would
// deny every read-only command carrying such a selector, wherever it runs.
checkGuard(
	"a read-only command with an unreadable --git-dir still passes",
	false,
	"bash",
	{ command: 'd=.git; git --git-dir="$d" lg -1' },
	worktrees.task,
);

checkGuard(
	"a read-only command with an unreadable GIT_DIR still passes",
	false,
	"bash",
	{ command: 'd=.git; GIT_DIR="$d" git log --oneline -1' },
	worktrees.task,
);

checkGuard(
	"an alias reached through an unreadable --git-dir is still refused",
	true,
	"bash",
	{ command: 'd=.git; git --git-dir="$d" co feature/x' },
	worktrees.primary,
	UNREADABLE_COMMAND_BLOCK_REASON,
);

// Config carried in the environment defines an alias exactly as `-c` does.
checkGuard(
	"an alias defined through GIT_CONFIG_KEY is refused rather than read past",
	true,
	"bash",
	{
		command:
			"GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.q GIT_CONFIG_VALUE_0=switch " +
			"git q feature/x",
	},
	worktrees.primary,
);

checkGuard(
	"a config file named in the environment is refused too",
	true,
	"bash",
	{ command: "GIT_CONFIG_GLOBAL=/tmp/aliases git q feature/x" },
	worktrees.primary,
);

checkGuard(
	"an environment setting that renames nothing is still read past",
	false,
	"bash",
	{
		command:
			"GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.pager GIT_CONFIG_VALUE_0=cat " +
			"git log --oneline -1",
	},
	worktrees.primary,
);

// A `-C` value that expands leaves the invocation with no directory of its
// own, so the alias is looked up in the directory the tool was called in —
// the same repository, and the same config.
checkGuard(
	"an alias behind an unreadable -C is resolved through the tool's directory",
	true,
	"bash",
	{ command: `d="${worktrees.primary}"; git -C "$d" co feature/x` },
	worktrees.task,
	UNANCHORED_PATH_BLOCK_REASON,
);

// A `cd` whose target does not exist fails, and the shell stays in the
// primary: reading it as moved placed every later command somewhere the
// shell never went.
checkGuard(
	"a rewrite after a cd into a directory that does not exist is refused",
	true,
	"bash",
	{
		command: `cd "${resolve(worktrees.root, "never-created")}"\ngit switch feature/x`,
	},
	worktrees.primary,
	UNANCHORED_PATH_BLOCK_REASON,
);

checkGuard(
	"a pushd into a directory that does not exist is refused the same way",
	true,
	"bash",
	{
		command: `pushd "${resolve(worktrees.root, "never-created")}"\ngit switch feature/x`,
	},
	worktrees.primary,
	UNANCHORED_PATH_BLOCK_REASON,
);

checkGuard(
	"an attached --config-env alias definition is refused too",
	true,
	"bash",
	{
		command:
			`SWV=switch git -C "${worktrees.primary}" ` +
			"--config-env=alias.q=SWV q feature/x",
	},
	worktrees.task,
);

checkGuard(
	"a separate --config-env alias definition is refused too",
	true,
	"bash",
	{ command: "SWV=switch git --config-env alias.q=SWV q feature/x" },
	worktrees.primary,
);

checkGuard(
	"an include that can carry an alias is refused",
	true,
	"bash",
	{ command: "git -c include.path=/tmp/aliases q feature/x" },
	worktrees.primary,
);

// A setting the guard cannot read is not refused everywhere: it makes the
// invocation a rewrite, and the ordinary placement decides. So it costs the
// primary checkout, where the guard is meant to be an obstacle, and costs
// neither the task worktree nor a directory outside Git.
checkGuard(
	"a -c setting that expands is refused in the primary checkout",
	true,
	"bash",
	{ command: 'git -c core.pager="$PAGER" log --oneline -1' },
	worktrees.primary,
);

checkGuard(
	"a -c setting that expands passes in a feature worktree",
	false,
	"bash",
	{ command: 'git -c core.pager="$PAGER" log --oneline -1' },
	worktrees.task,
);

checkGuard(
	"a -c setting that expands passes outside Git",
	false,
	"bash",
	{ command: 'git -c core.pager="$PAGER" --version' },
	worktrees.outside,
);

// A substitution standing for the setting's name reaches the tokenizer with
// the substitution already removed, so the text is not the name Git will
// see. Reading it more closely is what let this through the first time.
checkGuard(
	"a substituted setting name cannot smuggle an alias past the guard",
	true,
	"bash",
	{
		command: `git -C "${worktrees.primary}" -c "$(echo alias.q)=switch" q feature/x`,
	},
	worktrees.task,
);

checkGuard(
	"a backticked setting name cannot either",
	true,
	"bash",
	{
		command:
			`git -C "${worktrees.primary}" -c \`echo alias.q\`=switch q feature/x`,
	},
	worktrees.task,
);

checkGuard(
	"a substituted --config-env name cannot either",
	true,
	"bash",
	{
		command:
			`SWV=switch git -C "${worktrees.primary}" ` +
			'--config-env="$(echo alias.q)=SWV" q feature/x',
	},
	worktrees.task,
);

checkGuard(
	"a -c setting that expands whole is refused",
	true,
	"bash",
	{ command: 'git -c "$setting" q feature/x' },
	worktrees.primary,
);

// A `cd` through a symlink arrives where the symlink points, so the shell
// really is in the task worktree and the work that follows is sanctioned.
checkGuard(
	"a rewrite after a cd through a symlinked task worktree passes",
	false,
	"bash",
	{ command: `cd "${worktrees.taskLink}" && git rm -r tracked.txt` },
	worktrees.primary,
);

checkGuard(
	"a cd into a path that exists but is a file is refused",
	true,
	"bash",
	{
		command: `cd "${resolve(worktrees.primary, "tracked.txt")}"\ngit switch feature/x`,
	},
	worktrees.primary,
	UNANCHORED_PATH_BLOCK_REASON,
);

// The whole widened set stays available where the work belongs.
checkGuard(
	"the widened set passes inside an attached feature worktree",
	false,
	"bash",
	{
		command:
			"git restore tracked.txt && git stash pop && " +
			"git merge feature/another-task && git rebase master && " +
			"git cherry-pick HEAD~1 && git revert HEAD && " +
			"git apply ../fix.patch && git clean -fd && git pull",
	},
	worktrees.task,
);

checkGuard(
	"git restore in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git restore tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"git restore --staged --worktree is blocked, as it writes both",
	true,
	"bash",
	{ command: "git restore --staged --worktree tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"a bundled -SW is read as --staged --worktree and blocked",
	true,
	"bash",
	{ command: "git restore -SW tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"git restore --staged in the primary worktree passes",
	false,
	"bash",
	{ command: "git restore --staged tracked.txt" },
	worktrees.primary,
);

checkGuard(
	"git stash in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git stash" },
	worktrees.primary,
);

checkGuard(
	"git stash pop in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git stash pop" },
	worktrees.primary,
);

checkGuard(
	"git stash apply in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git stash apply stash@{0}" },
	worktrees.primary,
);

checkGuard(
	"git stash push in the primary worktree is blocked",
	true,
	"bash",
	{ command: 'git stash push -m "wip" tracked.txt' },
	worktrees.primary,
);

checkGuard(
	"a stash subcommand the guard has never met is blocked",
	true,
	"bash",
	{ command: "git stash some-future-verb" },
	worktrees.primary,
);

checkGuard(
	"git stash list in the primary worktree passes",
	false,
	"bash",
	{ command: "git stash list" },
	worktrees.primary,
);

checkGuard(
	"git stash show in the primary worktree passes",
	false,
	"bash",
	{ command: "git stash show -p stash@{0}" },
	worktrees.primary,
);

checkGuard(
	"git stash drop in the primary worktree passes",
	false,
	"bash",
	{ command: "git stash drop stash@{0}" },
	worktrees.primary,
);

checkGuard(
	"git merge in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git merge feature/another-task" },
	worktrees.primary,
);

checkGuard(
	"git merge --abort in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git merge --abort" },
	worktrees.primary,
);

checkGuard(
	"git merge-base in the primary worktree passes",
	false,
	"bash",
	{ command: "git merge-base master HEAD" },
	worktrees.primary,
);

checkGuard(
	"git rebase in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git rebase master" },
	worktrees.primary,
);

checkGuard(
	"git rebase --continue in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git rebase --continue" },
	worktrees.primary,
);

checkGuard(
	"git pull in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git pull origin master" },
	worktrees.primary,
);

checkGuard(
	"git fetch in the primary worktree passes",
	false,
	"bash",
	{ command: "git fetch origin master" },
	worktrees.primary,
);

checkGuard(
	"git cherry-pick in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git cherry-pick HEAD~1" },
	worktrees.primary,
);

checkGuard(
	"git revert in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git revert --no-commit HEAD" },
	worktrees.primary,
);

checkGuard(
	"git am in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git am ../patch.mbox" },
	worktrees.primary,
);

checkGuard(
	"git apply in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git apply ../fix.patch" },
	worktrees.primary,
);

checkGuard(
	"git apply --index is blocked, as it writes the working tree too",
	true,
	"bash",
	{ command: "git apply --index ../fix.patch" },
	worktrees.primary,
);

checkGuard(
	"git apply --check in the primary worktree passes",
	false,
	"bash",
	{ command: "git apply --check ../fix.patch" },
	worktrees.primary,
);

checkGuard(
	"git apply --cached in the primary worktree passes",
	false,
	"bash",
	{ command: "git apply --cached ../fix.patch" },
	worktrees.primary,
);

checkGuard(
	"git clean -fd in the primary worktree is blocked",
	true,
	"bash",
	{ command: "git clean -fd" },
	worktrees.primary,
);

checkGuard(
	"git clean --dry-run in the primary worktree passes",
	false,
	"bash",
	{ command: "git clean --dry-run" },
	worktrees.primary,
);

checkGuard(
	"git clean -n in the primary worktree passes",
	false,
	"bash",
	{ command: "git clean -n" },
	worktrees.primary,
);

checkGuard(
	"an ordinary read of the primary worktree still passes",
	false,
	"bash",
	{ command: "git status --porcelain && git log --oneline -1 && git diff" },
	worktrees.primary,
);

checkGuard(
	"a -C rewrite cannot reach the primary from a feature worktree",
	true,
	"bash",
	{ command: `git -C "${worktrees.primary}" reset --hard HEAD~1` },
	worktrees.task,
);

checkGuard(
	"a cd then rewrite cannot reach the primary from a feature worktree",
	true,
	"bash",
	{ command: `cd "${worktrees.primary}" && git stash pop` },
	worktrees.task,
);

checkGuard(
	"--work-tree cannot direct a rewrite into primary files",
	true,
	"bash",
	{
		command:
			`git --git-dir="${resolve(worktrees.task, ".git")}" ` +
			`--work-tree="${worktrees.primary}" restore tracked.txt`,
	},
	worktrees.task,
);

checkGuard(
	"a relative GIT_DIR resolves against the -C directory, not the shell's",
	true,
	"bash",
	{
		command:
			`GIT_DIR=.git git -C "${worktrees.primary}" ` +
			"switch feature/wrong-place",
	},
	worktrees.root,
);

checkGuard(
	"an unresolvable GIT_DIR falls back to the working-directory check",
	true,
	"bash",
	{
		command:
			`GIT_DIR="${resolve(worktrees.root, "nonexistent.git")}" ` +
			"git switch feature/wrong-place",
	},
	worktrees.primary,
);

checkGuard(
	"the last GIT_DIR assignment wins, as the shell exports it",
	true,
	"bash",
	{
		command:
			`GIT_DIR="${resolve(worktrees.root, "nonexistent.git")}" ` +
			`GIT_DIR="${resolve(worktrees.primary, ".git")}" ` +
			"git switch feature/wrong-place",
	},
	worktrees.task,
);

checkGuard(
	"a relative GIT_WORK_TREE resolves against the -C directory too",
	true,
	"bash",
	{
		command:
			"GIT_WORK_TREE=primary git " +
			`--git-dir="${resolve(worktrees.task, ".git")}" ` +
			`-C "${worktrees.root}" switch feature/wrong-place`,
	},
	worktrees.task,
);

checkGuard(
	"--git-dir written before -C still resolves against the -C directory",
	true,
	"bash",
	{
		command:
			`git --git-dir=.git -C "${worktrees.primary}" ` +
			"switch feature/wrong-place",
	},
	worktrees.task,
);

checkGuard(
	"--work-tree written before -C still resolves against the -C directory",
	true,
	"bash",
	{
		command:
			"git --work-tree=primary " +
			`--git-dir="${resolve(worktrees.task, ".git")}" ` +
			`-C "${worktrees.root}" switch feature/wrong-place`,
	},
	worktrees.task,
);

check("the stale worktree records precede the detached worktree", () => {
	const listing = runGit(
		staleWorktrees.primary,
		"worktree",
		"list",
		"--porcelain",
	);
	assert.ok(
		listing.indexOf("agone") < listing.indexOf("bgonefile") &&
			listing.indexOf("bgonefile") < listing.indexOf("zdetached"),
		"the fixture must list both stale records first",
	);
});

checkGuard(
	"stale records do not prevent a detached non-primary file edit",
	false,
	"write",
	{ path: resolve(staleWorktrees.detached, "a.txt"), content: "unsafe\n" },
	staleWorktrees.detached,
);

checkGuard(
	"stale records do not allow a detached-worktree caller to edit the primary",
	true,
	"write",
	{ path: resolve(staleWorktrees.primary, "a.txt"), content: "unsafe\n" },
	staleWorktrees.detached,
);

// The selected Git directory is the detached worktree's, so classification
// must walk past the stale record to reach it. A `switch` there moves no
// primary checkout, so the guard's own answer is to pass it; a stale record
// must not turn that answer into "Git could not be consulted".
checkGuard(
	"a stale worktree record does not make --git-dir unreadable",
	false,
	"bash",
	{
		command:
			`git --git-dir="${resolve(staleWorktrees.detached, ".git")}" ` +
			"switch feature/wrong-place",
	},
	staleWorktrees.primary,
);

// --- a repository with no working tree is still Git answering ---------------
checkGuard(
	"a write inside the primary's .git directory passes",
	false,
	"write",
	{ path: resolve(worktrees.primary, ".git", "scratch.txt"), content: "x\n" },
	worktrees.primary,
);

checkGuard(
	"a write in a bare repository passes",
	false,
	"write",
	{ path: resolve(bareRepository, "scratch.txt"), content: "x\n" },
	worktrees.primary,
);

// --- a detached primary keeps the attach the block reason prescribes --------
checkGuard(
	"attaching a detached primary worktree in place passes",
	false,
	"bash",
	{ command: "git switch -c feature/detached-primary master" },
	detachedPrimary.primary,
);

checkGuard(
	"a write in a detached primary worktree is still blocked",
	true,
	"write",
	{ path: "new.txt", content: "unsafe\n" },
	detachedPrimary.primary,
);

// The exemption is for a session sitting in the detached primary, which has
// nowhere else to attach it. Reaching that primary from a task worktree is
// ordinary primary-checkout work, and is blocked whatever its branch state.
checkGuard(
	"a detached primary reached by -C from a task worktree is blocked",
	true,
	"bash",
	{ command: `git -C "${detachedPrimary.primary}" switch master` },
	detachedPrimary.task,
);

checkGuard(
	"an explicit work tree naming a detached primary is blocked",
	true,
	"bash",
	{
		command:
			`git --work-tree="${detachedPrimary.primary}" ` +
			`--git-dir="${resolve(detachedPrimary.task, ".git")}" ` +
			"switch feature/wrong-place",
	},
	detachedPrimary.task,
);

// The exemption is for the attach, so it is granted to the two subcommands
// that perform one. A rewrite that is not an attach destroys the detached
// checkout's work exactly as it would an attached one.
checkGuard(
	"a reset inside a detached primary worktree is blocked",
	true,
	"bash",
	{ command: "git reset --hard HEAD~1" },
	detachedPrimary.primary,
);

checkGuard(
	"a stash pop inside a detached primary worktree is blocked",
	true,
	"bash",
	{ command: "git stash pop" },
	detachedPrimary.primary,
);

// The exemption is for the attach, and so is tested on the form. A pathspec
// checkout and a forcing switch attach nothing and spend the checkout's
// uncommitted work, so neither rides it.
checkGuard(
	"a pathspec checkout inside a detached primary is blocked",
	true,
	"bash",
	{ command: "git checkout -- tracked.txt" },
	detachedPrimary.primary,
);

checkGuard(
	"a commit-and-pathspec checkout inside a detached primary is blocked",
	true,
	"bash",
	{ command: "git checkout HEAD -- tracked.txt" },
	detachedPrimary.primary,
);

checkGuard(
	"a forcing checkout inside a detached primary is blocked",
	true,
	"bash",
	{ command: "git checkout --force master" },
	detachedPrimary.primary,
);

checkGuard(
	"a discarding switch inside a detached primary is blocked",
	true,
	"bash",
	{ command: "git switch --discard-changes master" },
	detachedPrimary.primary,
);

checkGuard(
	"a detaching switch inside a detached primary is blocked",
	true,
	"bash",
	{ command: "git switch --detach master" },
	detachedPrimary.primary,
);

checkGuard(
	"attaching a detached primary to an existing branch passes",
	false,
	"bash",
	{ command: "git switch master" },
	detachedPrimary.primary,
);

checkGuard(
	"attaching a detached primary with checkout -b passes",
	false,
	"bash",
	{ command: "git checkout -b feature/detached-primary master" },
	detachedPrimary.primary,
);

checkGuard(
	"attaching a detached primary from one of its subdirectories passes",
	false,
	"bash",
	{
		command: `cd "${resolve(detachedPrimary.primary, ".git")}/.." && ` +
			"git switch -c feature/detached-primary master",
	},
	detachedPrimary.primary,
);

// --- write is guarded exactly as edit is -----------------------------------
checkGuard(
	"a write keyed file_path cannot reach the primary worktree",
	true,
	"write",
	{ file_path: resolve(worktrees.primary, "new.txt"), content: "unsafe\n" },
	worktrees.task,
);

checkGuard(
	"a write with no recognized path key falls back to the working directory",
	true,
	"write",
	{ content: "unsafe\n" },
	worktrees.primary,
);

// The same hole one layer up: a payload naming no path at all, with no
// working directory to fall back to, names no repository the guard can check.
checkGuard(
	"a write naming no path and no working directory is refused",
	true,
	"write",
	{ content: "unsafe\n" },
	undefined,
	UNANCHORED_PATH_BLOCK_REASON,
);

// --- grouped commands ------------------------------------------------------
checkGuard(
	"a subshell around cd keeps the switch rooted in the task worktree",
	false,
	"bash",
	{
		command:
			`(cd "${worktrees.detached}" && git switch -c feature/detached-fix master)`,
	},
	worktrees.primary,
);

checkGuard(
	"a brace group around cd keeps the switch rooted in the task worktree",
	false,
	"bash",
	{
		command:
			`{ cd "${worktrees.detached}" && git switch -c feature/detached-fix master; }`,
	},
	worktrees.primary,
);

checkGuard(
	"a cd inside a subshell stops applying when the subshell closes",
	false,
	"bash",
	{
		command:
			`cd "${worktrees.detached}" && (cd "${worktrees.primary}" && true) && ` +
			"git switch -c feature/detached-fix master",
	},
	worktrees.primary,
);

// A function body is stored, not run: its `cd` never moves the shell that
// defines the function, so the switch that follows still runs in the primary.
checkGuard(
	"a cd in a function body does not move the tracked directory",
	true,
	"bash",
	{
		command:
			`f() { cd "${worktrees.task}"; }\n` +
			"git switch master\n",
	},
	worktrees.primary,
);

checkGuard(
	"a cd in a subshell function body does not move it either",
	true,
	"bash",
	{
		command:
			`f() ( cd "${worktrees.task}" )\n` + "git switch master\n",
	},
	worktrees.primary,
);

checkGuard(
	"a keyword function body does not move the tracked directory",
	true,
	"bash",
	{
		command:
			`function f() { cd "${worktrees.task}"; }\n` +
			"git switch master\n",
	},
	worktrees.primary,
);

// --- opaque feature commands and conservative primary diagnostics -----------
// Opaque programs are usable in verified feature worktrees; diagnostics
// retain the conservative primary/unknown-target recovery route.
check("unreadable guidance identifies feature usability and protected targets", () => {
	assert.match(UNREADABLE_COMMAND_BLOCK_REASON, /allowed in a verified.*non-primary/iu);
	assert.match(UNREADABLE_COMMAND_BLOCK_REASON, /primary or an unknown directory/iu);
	assert.match(UNREADABLE_COMMAND_BLOCK_REASON, /selectors literal/iu);
	assert.match(UNREADABLE_COMMAND_BLOCK_REASON, /eval/iu);
});

// Keep coverage for service metadata without naming a retired watcher.
const serviceCommand = "printf 'service-started\\n'";
checkGuard(
	"a generic service command is accepted",
	false,
	"bash",
	{
		command: serviceCommand,
		cwd: worktrees.task,
		name: "task-service",
		ready: { log: "service-started" },
	},
	worktrees.primary,
);

// Service metadata must not exempt a wrapped command string that targets the
// primary checkout from the same guard that accepts the script invocation.
checkGuard(
	"a service wrapper cannot move the primary checkout",
	true,
	"bash",
	{
		command: `printf 'service-started\\n'; exec bash -c 'git -C "${worktrees.primary}" switch master'`,
		cwd: worktrees.task,
		name: "task-service",
			ready: { log: "service-started" },
	},
	worktrees.primary,
);

/**
 * A generic refusal gives no clue which shell element failed; copying the
 * operand or environment into that clue instead leaks a secret.
 */
check("unreadable refusals identify the mode without copying secrets", () => {
	for (const [command, cause] of [
		["bash --unclassified-secret scripts/provision-disposable.sh status", /unclassified option/iu],
		["bash -c \"$PRIVATE_COMMAND\"", /-c needs a literal command string/iu],
		["env bash -", /commands from stdin/iu],
		["bash <<< 'private-command-secret'", /redirected input/iu],
		["$PRIVATE_PROGRAM switch master", /executable that expands/iu],
		["git status 'private-unterminated-secret", /quote is never closed/iu],
	]) {
		const decision = guardDecision(
			"bash",
			{
				command,
				cwd: worktrees.primary,
				name: "task-service",
			ready: { log: "service-started" },
				env: { PRIVATE_KEY: "private-environment-secret" },
			},
			worktrees.primary,
		);
		assert.equal(decision?.block, true);
		assert.ok(decision.reason.startsWith(UNREADABLE_COMMAND_BLOCK_REASON));
		assert.match(decision.reason, cause);
		assert.ok(decision.reason.length < 700, "classification cause must be bounded");
		for (const secret of [
			"unclassified-secret", "PRIVATE_COMMAND", "private-command-secret",
			"PRIVATE_PROGRAM", "private-unterminated-secret", "private-environment-secret",
		]) {
			assert.ok(!decision.reason.includes(secret), "refusal must not copy command or environment values");
		}
	}
});

// Shell script arguments are operands to an opaque program, not more command
// strings. Without these cases, the guard rejects harmless status calls or
// mistakes stdin for a literal file and lets unread commands escape inspection.
for (const [name, cwd] of [
	["in an attached task worktree", worktrees.task],
	["in the primary worktree", worktrees.primary],
]) {
	checkGuard(
		`a literal file-based shell call with arguments passes ${name}`,
		false,
		"bash",
		{
			command:
				`OMP_WEB_PROVISION_KNOWN_HOSTS="$PWD/infra/ansible/inventory/operator.local.known_hosts" ` +
				"bash scripts/provision-disposable.sh status",
		},
		cwd,
	);
}

for (const [name, command, blocked] of [
	[
		"a shell with ordinary flags",
		"bash -eu scripts/provision-disposable.sh status",
		false,
	],
	["a shell with an option argument", "bash -o pipefail scripts/provision-disposable.sh status", false],
	["a shell script after --", "bash -- scripts/provision-disposable.sh status", false],
	[
		"a command string with $0 and later arguments",
		`bash -c 'git -C "${worktrees.primary}" switch master' arg0 extra`,
		true,
	],
	[
		"a command string with combined flags and later arguments",
		`bash -ec 'git -C "${worktrees.primary}" switch master' arg0 extra`,
		true,
	],
	["a shell reading commands from stdin", "bash -", false],
	["an unclassified shell option", "bash --unknown scripts/provision-disposable.sh status", false],
]) {
	checkGuard(
		`${name} ${blocked ? "is refused" : "passes"}`,
		blocked,
		"bash",
		{ command },
		worktrees.task,
	);
}

// Only interpreter execution positions are inspected. Wrapper operands still
// expose nested shells, but printed words and option values remain data.
for (const [name, command] of [
	[
		"a task service launch",
		"printf 'service-started\\n'",
	],
	["a wrapped script file with an argument", "timeout 5 bash scripts/provision-disposable.sh status"],
	["a wrapped literal command string that moves nothing", "exec bash -c 'true'"],
	// A grep operand must not receive the interpreter's execution semantics.
	["an interpreter name used as a grep operand", "grep -n sh file"],
]) {
	checkGuard(
		`${name} passes from a task worktree`,
		false,
		"bash",
		{ command },
		worktrees.task,
	);
}

for (const [name, command] of [
	["a wrapped expanded command string", 'exec bash -c "$script"'],
	["a wrapped here-document fed to a shell", "exec bash <<'EOF'\ntrue\nEOF\n"],
	// A here-document fed to a bare interpreter reads as a script file named
	// `<<EOF` unless a redirection is refused where the script would stand.
	["a here-document fed to a shell", "bash <<'EOF'\ntrue\nEOF\n"],
	["a here-string fed to a shell", "bash <<< 'true'"],
	["a file redirected into a shell", "bash < script.sh"],
	["a wrapped shell reading stdin", "env bash -"],
	// Mentioning a shell is not itself a primary-checkout rewrite.
	["an interpreter word that is only mentioned", "command -v bash"],
]) {
	checkGuard(
		`${name} passes from a verified task worktree`,
		false,
		"bash",
		{ command },
		worktrees.task,
		UNREADABLE_COMMAND_BLOCK_REASON,
	);
}

// The previous all-word scan refused harmless interpreter-valued data in the
// primary and outside Git. Cover operands, script arguments, filenames,
// quoted redirection lookalikes and wrapper option values in all three roots.
for (const cwd of [worktrees.primary, worktrees.outside, worktrees.task]) {
	for (const command of [
		"printf '%s\\n' bash dash eval ksh sh zsh",
		"grep -n sh",
		"ls -- bash",
		"bash script.sh sh eval",
		"sh -c 'printf \"%s\\n\" bash' sh eval",
		"printf '%s\\n' '<' bash",
		"printf '%s\\n' \\< bash",
		"printf '%s\\n' '>sh' bash",
		"printf done > bash",
		">bash printf done",
		"printf done 2>&1",
		"printf done &>bash",
		"env -u bash printf done",
		"exec -a sh printf done",
		"timeout -s sh 5 printf done",
		"sudo -u bash printf done",
		"xargs -I sh printf done",
		"command -v bash",
		"command -pV sh",
	]) {
		checkGuard(`interpreter-valued data passes in ${cwd}: ${command}`, false, "bash", { command }, cwd);
	}
}

// Removing data semantics must not hide real shell invocations. In particular,
// redirections can precede the executable and need not have surrounding spaces.
for (const cwd of [worktrees.primary, worktrees.outside, worktrees.task]) {
	for (const command of [
		"sh", "env sh", "sh -", "sh -s", "sh -s bash", "sh -- -", "sh -c \"$script\"",
		"sh<script.sh", "<script.sh sh", "sh 0< script.sh",
		"sh <<< 'true'", "sh <<'EOF'\ntrue\nEOF",
		"sh >output", "sh 2>&1", "sh &>output",
		"command sh -", "env -u bash sh -", "timeout 5 sh -",
		"xargs -I{} sh -c '{}'",
	]) {
		checkGuard(`opaque shell placement in ${cwd}: ${command}`, cwd !== worktrees.task, "bash", { command }, cwd);
	}
}

// Wrapper option parsing must find literal command strings, not confuse option
// values with executables or allow an optional value to consume the program.
for (const prefix of [
	"command -p", "builtin", "exec -a bash", "env -u sh",
	"timeout -k 2 5", "nohup", "nice -n 1", "setsid -f",
	"sudo -u sh", "xargs -I{}", "xargs --replace", "xargs -i",
	"env -u bash timeout 5",
	`env -C "${worktrees.primary}"`,
	`env --chdir="${worktrees.primary}"`,
]) {
	const command = `${prefix} sh -c 'git -C "${worktrees.primary}" switch master'`;
	checkGuard(`wrapped shell still protects primary: ${prefix}`, true, "bash", { command }, worktrees.task);
}

// A wrapper's child directory controls its opaque-shell exemption, not its
// parent's next command. In-process eval must still invalidate that directory.
for (const [command, blocked] of [
	[`env -C "${worktrees.primary}" sh -c "$script"`, true],
	[`env -C "${worktrees.outside}" sh -c "$script"`, true],
	[`env -C "${worktrees.task}" sh -c "$script"`, false],
	// `sudo -C` is close-from: a value that names a directory is still data and
	// must not move the child, so the task worktree keeps its exemption.
	['sudo -C 3 sh -c "$script"', false],
	['sudo -C .. sh -c "$script"', false],
	[`sudo -D "${worktrees.primary}" sh -c "$script"`, true],
	[`sudo --chdir="${worktrees.primary}" sh -c "$script"`, true],
	[`sudo -D "${worktrees.task}" sh -c "$script"`, false],
	['env -S "$script"; git switch feature/other', false],
	['command "$program"; git switch feature/other', true],
	['command eval "$script"; git switch feature/other', true],
	[`>output cd "${worktrees.primary}"; sh -c 'git switch master'`, true],
]) {
	checkGuard(`wrapper directory scope: ${command}`, blocked, "bash", { command }, worktrees.task);
}

for (const [name, command] of [
	["a wrapped bash -c", `exec bash -c 'git -C "${worktrees.primary}" switch master'`],
	["a wrapped sh -c", `timeout 5 sh -c 'git -C "${worktrees.primary}" switch master'`],
]) {
	// The wrapped string is walked like a bare one, so the move is still found.
	checkGuard(
		`${name} does not hide a branch move in the primary`,
		true,
		"bash",
		{ command },
		worktrees.task,
	);
}

for (const [name, command] of [
	["a string run by eval", "eval \"$script\""],
	["a string run by bash -c", "bash -c \"$script\""],
	["a string run by sh -c", "sh -c \"$script\""],
	["an executable that expands", "$g switch master"],
	["an executable that a substitution produces", "$(echo git) switch master"],
]) {
	checkGuard(
		`${name} passes from a verified task worktree`,
		false,
		"bash",
		{ command },
		worktrees.task,
		UNREADABLE_COMMAND_BLOCK_REASON,
	);
}

checkGuard(
	"a quote that never closes is refused rather than half-read",
	true,
	"bash",
	{ command: 'git status "' },
	worktrees.task,
	UNREADABLE_COMMAND_BLOCK_REASON,
);

checkGuard(
	"a parenthesis that never closes is refused too",
	true,
	"bash",
	{ command: "echo $(git status" },
	worktrees.task,
	UNREADABLE_COMMAND_BLOCK_REASON,
);

// Ordinary tool selection must not require an isolation-unrelated rewrite.
checkGuard(
	"an ordinary command whose interpreter expands passes from a task worktree",
	false,
	"bash",
	{ command: '"$PYTHON" -m pytest' },
	worktrees.task,
	UNREADABLE_COMMAND_BLOCK_REASON,
);

for (const command of ['"$PYTHON" -m pytest', 'eval "$script"', 'bash -c "$script"', "bash -"]) {
	checkGuard(
		`opaque input remains refused in the primary: ${command}`,
		true,
		"bash",
		{ command },
		worktrees.primary,
	);
}

for (const command of [
	`"$PYTHON" -m pytest; git -C "${worktrees.primary}" switch master`,
	`eval "$script"; git -C "${worktrees.primary}" reset --hard`,
	`bash -c "$script"; git --work-tree="${worktrees.primary}" reset --hard`,
	`cd "${worktrees.primary}"; eval "$script"`,
	`eval "$script"; git switch feature/unknown-cwd`,
]) {
	checkGuard(
		`opaque input does not bypass a later protected operation: ${command}`,
		true,
		"bash",
		{ command },
		worktrees.task,
	);
}

// Arithmetic is not a command, so a variable inside it is not an executable.
checkGuard(
	"arithmetic holding an expansion is not a command the guard must read",
	false,
	"bash",
	{ command: "n=1\necho $(( $n + 1 ))\n" },
	worktrees.task,
);

checkGuard(
	"arithmetic still cannot hide a substitution that moves a branch",
	true,
	"bash",
	{ command: `echo $(( $(cd "${worktrees.primary}" && git switch master) + 1 ))` },
	worktrees.task,
);

for (const [name, command] of [
	["a control-flow condition", "if git switch master; then true; fi"],
	["a loop condition", "while git switch master; do break; done"],
	["a negated command", "! git switch master"],
	["a literal eval", "eval 'git switch master'"],
	["a literal bash -c", "bash -c 'git switch master'"],
	["a wrapper that execs its argument", "timeout 10 git switch master"],
]) {
	// Each of these reads as a call to a keyword or a wrapper unless the
	// recognizer looks past it to the command it governs.
	checkGuard(
		`${name} does not hide a branch move in the primary`,
		true,
		"bash",
		{ command },
		worktrees.primary,
	);
}

for (const [name, command] of [
	["a cd with a double dash", `cd -- "${worktrees.primary}" && git switch master`],
	["a cd with an option", `cd -P "${worktrees.primary}" && git switch master`],
	["a pushd", `pushd "${worktrees.primary}" && git switch master`],
]) {
	// A `cd` the walker reads is followed into the primary checkout, whatever
	// options it carries.
	checkGuard(
		`${name} is followed into the primary checkout`,
		true,
		"bash",
		{ command },
		worktrees.task,
	);
}

for (const [name, command] of [
	["a cd whose target expands", `x="${worktrees.primary}"\ncd $x\ngit switch master\n`],
	["a cd that may not have happened", `cd "${worktrees.primary}" || true\ngit switch master\n`],
	["a cd with no argument at all", "cd\ngit switch master\n"],
]) {
	// A `cd` form the walker does not recognize leaves the directory unknown,
	// and a branch move with an unknown directory cannot be placed at all —
	// which is the unanchored refusal, not the worktree one.
	checkGuard(
		`${name} leaves the directory unknown rather than stale`,
		true,
		"bash",
		{ command },
		worktrees.task,
		UNANCHORED_PATH_BLOCK_REASON,
	);
}

checkGuard(
	"a function defined and then called moves the directory out of reach",
	true,
	"bash",
	{
		command:
			`f() { cd "${worktrees.primary}"; }\n` + "f\n" + "git switch master\n",
	},
	worktrees.task,
	UNANCHORED_PATH_BLOCK_REASON,
);

// Ordinary work in a task worktree is what the guard exists to leave alone.
for (const [name, command] of [
	["a read-only Git query", "git status --porcelain"],
	["an ordinary substitution", "echo $(date)"],
	["a literal interpreter", "python3 -c 'print(1)'"],
	["a branch move in the task worktree itself", "git switch -c feature/next"],
	["a cd within the task worktree", "cd subdir && git status"],
]) {
	checkGuard(`${name} still runs in a task worktree`, false, "bash", { command }, worktrees.task);
}

// --- a substitution is a substitution wherever it is written ---------------
for (const [name, command] of [
	["inside double quotes", `echo "$(git -C '${worktrees.primary}' switch master)"`],
	["as an assignment's value", `x="$(cd '${worktrees.primary}' && git switch master)"`],
	["in backticks", `echo \`cd "${worktrees.primary}" && git switch master\``],
]) {
	// The backtick spelling was tokenized and the `$(…)` one inside a quoted
	// string was not, so the same command passed or failed on its punctuation.
	checkGuard(
		`a branch move in a substitution ${name} is still a branch move`,
		true,
		"bash",
		{ command },
		worktrees.task,
	);
}

checkGuard(
	"a word the guard cannot read does not hide the git behind it",
	true,
	"bash",
	{ command: `env -u NOPE* git -C "${worktrees.primary}" switch master` },
	worktrees.task,
);

for (const [name, command] of [
	["after a condition that failed", `false && cd "${worktrees.task}"\ngit switch master\n`],
	["after a condition that succeeded", `true || cd "${worktrees.task}"\ngit switch master\n`],
]) {
	// Whether such a `cd` ran depends on an exit status the guard cannot know,
	// so the directory is unknown rather than moved — and the branch move that
	// follows cannot be placed.
	checkGuard(
		`a cd ${name} does not move the tracked directory`,
		true,
		"bash",
		{ command },
		worktrees.primary,
		UNANCHORED_PATH_BLOCK_REASON,
	);
}

checkGuard(
	"a cd downstream of a pipe never moved the shell at all",
	true,
	"bash",
	{ command: `echo x | cd "${worktrees.task}"\ngit switch master\n` },
	worktrees.primary,
);

// --- a substitution is a word, never the end of its command -----------------
for (const [name, command, reason] of [
	// An unreadable `-C` leaves the repository unplaceable, which is the
	// unanchored refusal.
	["quoted in a -C value", `git -C "$(echo '${worktrees.primary}')" switch master`, UNANCHORED_PATH_BLOCK_REASON],
	["unquoted in a -C value", `git -C $(echo ${worktrees.primary}) switch master`, UNANCHORED_PATH_BLOCK_REASON],
	["in backticks in a -C value", `git -C \`echo ${worktrees.primary}\` switch master`, UNANCHORED_PATH_BLOCK_REASON],
	["appended to a -C value", `git -C "${worktrees.primary}$(echo /.)" switch master`, UNANCHORED_PATH_BLOCK_REASON],
	// A repository selector or an option the guard cannot read is the
	// unreadable refusal instead.
	["in a GIT_DIR value", `GIT_DIR="$(echo '${worktrees.primary}')/.git" git switch master`, UNREADABLE_COMMAND_BLOCK_REASON],
	["standing in for the option itself", `git "$(echo -C)" '${worktrees.primary}' switch master`, UNREADABLE_COMMAND_BLOCK_REASON],
]) {
	// Ending the command at the substitution split `git -C` away from `switch`
	// and left neither half recognizable. The word is set aside and resumed, so
	// the invocation stays whole and what it cannot read is refused.
	checkGuard(
		`a substitution ${name} does not break the command around it`,
		true,
		"bash",
		{ command },
		worktrees.task,
		reason,
	);
}

checkGuard(
	"a git that is an argument does not shadow the git that runs",
	true,
	"bash",
	{ command: `find . -name git -exec git -C "${worktrees.primary}" switch master \\;` },
	worktrees.task,
);

// Link pathnames used to trigger Git alias consultation or shell parsing.
for (const command of [
	"ln -s /usr/bin/git .tmp.claude/runtime-smoke/bin/git",
	'/usr/bin/ln -s "/usr/bin/git" ".tmp.claude/runtime smoke/bin/git"',
	"LINK_MODE=symbolic ln -s /usr/bin/git .tmp.claude/runtime-smoke/bin/git",
	`ln -s /usr/bin/git "${worktrees.outside}/git"`,
	"ln -s /usr/bin/bash .tmp.claude/runtime-smoke/bin/bash",
]) {
	checkGuard(
		`link pathname operands do not become commands: ${command}`,
		false,
		"bash",
		{ command },
		worktrees.task,
	);
}

// Excluding link operands must not hide commands in other shell segments.
for (const command of [
	`ln -s /usr/bin/git .tmp/git; .tmp/git -C "${worktrees.primary}" switch master`,
	`ln -s /usr/bin/git .tmp/git; git -C "${worktrees.primary}" switch master`,
	`ln -s "$(git -C '${worktrees.primary}' switch master)" .tmp/git`,
	`ln -s <(git -C "${worktrees.primary}" switch master) .tmp/git`,
	`ln -s /usr/bin/git .tmp/git; timeout 5 git -C "${worktrees.primary}" switch master`,
	`find . -name ln -exec git -C "${worktrees.primary}" switch master \\;`,
	`ln() { git -C "${worktrees.primary}" switch master; }; ln`,
]) {
	checkGuard(
		`link operand classification retains executable checks: ${command}`,
		true,
		"bash",
		{ command },
		worktrees.task,
	);
}

checkGuard(
	"a substitution in an ordinary argument is still allowed",
	false,
	"bash",
	{ command: 'git commit -m "$(date)"' },
	worktrees.task,
);

// --- here-document bodies are data, not commands ---------------------------
checkGuard(
	"a here-document carrying a git switch line is not a branch switch",
	false,
	"bash",
	{ command: "cat > setup.sh <<'EOF'\ngit switch feature/not-executed\nEOF\n" },
	worktrees.primary,
);

checkGuard(
	"a tab-stripped here-document body is skipped too",
	false,
	"bash",
	{ command: "cat > setup.sh <<-'EOF'\n\tgit switch feature/not-executed\n\tEOF\n" },
	worktrees.primary,
);

checkGuard(
	"a here-document body cannot redirect the guard, and the next command is checked",
	true,
	"bash",
	{
		command:
			`cat > setup.sh <<'EOF'\ncd "${worktrees.detached}"\nEOF\n` +
			"git switch -c feature/wrong-place master\n",
	},
	worktrees.primary,
);

checkGuard(
	"a spaced here-document delimiter still skips its body",
	false,
	"bash",
	{ command: "cat > setup.sh << EOF\ngit switch feature/not-executed\nEOF\n" },
	worktrees.primary,
);

checkGuard(
	"a here-document on an explicit file descriptor skips its body",
	false,
	"bash",
	{ command: "cat > setup.sh 2<<EOF\ngit switch feature/not-executed\nEOF\n" },
	worktrees.primary,
);

checkGuard(
	"stacked here-documents skip both bodies and the command after them runs",
	true,
	"bash",
	{
		command:
			"cat setup.sh <<A <<B\ngit switch feature/not-executed\nA\n" +
			"git switch feature/not-executed\nB\ngit switch master\n",
	},
	worktrees.primary,
);

checkGuard(
	"a here-document inside a subshell skips its body",
	false,
	"bash",
	{
		command:
			"(cat > setup.sh <<'EOF'\ngit switch feature/not-executed\nEOF\n)\n",
	},
	worktrees.primary,
);

// An arithmetic left shift is not a redirection. Read as one, its delimiter
// line never arrives and every later command goes untokenized.
checkGuard(
	"an arithmetic left shift does not unguard the commands after it",
	true,
	"bash",
	{ command: "echo $((1 << 2))\ngit switch master\n" },
	worktrees.primary,
);

checkGuard(
	"an arithmetic evaluation does not unguard the commands after it",
	true,
	"bash",
	{ command: "(( x = 1 << 2 ))\ngit switch master\n" },
	worktrees.primary,
);

checkGuard(
	"a spaced arithmetic expansion does not unguard the commands after it",
	true,
	"bash",
	{ command: "echo $(( 1 << 4 ))\ngit switch master\n" },
	worktrees.primary,
);

checkGuard(
	"an arithmetic shift operand is not a here-document delimiter",
	true,
	"bash",
	{ command: "echo $((1 << 2))\ngit switch master\n2\n" },
	worktrees.primary,
);

checkGuard(
	"a sparse arithmetic shift operand cannot swallow later commands",
	true,
	"bash",
	{ command: "(( x = 1 << 2 ))\ngit switch master\n2\n" },
	worktrees.primary,
);

// A `(` inside arithmetic groups the expression and does not open a command.
// When it did, a nested `<<` became a here-document whose delimiter line
// swallowed the command that followed the arithmetic.
for (const [name, command] of [
	["an evaluation", "(( (1<<2) ))\ngit switch master\n2\n"],
	["an expansion", "echo $(( (1<<2) ))\ngit switch master\n2\n"],
	["a reset behind an expansion", "echo $(( (1<<2) ))\ngit reset --hard\n2\n"],
]) {
	checkGuard(
		`a nested arithmetic shift in ${name} does not unguard the commands after it`,
		true,
		"bash",
		{ command },
		worktrees.primary,
	);
}

checkGuard(
	"an expansion in nested arithmetic is not a command the guard must read",
	false,
	"bash",
	{ command: "n=1; echo $(( ( $n + 1 ) * 2 ))" },
	worktrees.primary,
);

checkGuard(
	"a here-document whose delimiter never arrives does not swallow the rest",
	true,
	"bash",
	{ command: "cat > setup.sh <<EOF\ngit switch master\n" },
	worktrees.primary,
);

// --- a missing working directory neither throws nor blinds the guard -------
// These two pinned the opposite expectation until the guard was made
// consistent with `gitOutput`: where the guard cannot determine the answer it
// refuses. A relative path with no working directory names no repository the
// guard can check, so the mutation is refused rather than allowed unchecked.
checkGuard(
	"a relative edit path without a working directory is refused",
	true,
	"edit",
	{ path: "tracked.txt", old_string: "a", new_string: "b" },
	undefined,
	UNANCHORED_PATH_BLOCK_REASON,
);

checkGuard(
	"a bash branch switch without any working directory is refused",
	true,
	"bash",
	{ command: "git switch feature/wrong-place" },
	undefined,
	UNANCHORED_PATH_BLOCK_REASON,
);

checkGuard(
	"a bash command that moves no branch still passes without a working directory",
	false,
	"bash",
	{ command: "git status --short" },
	undefined,
);

// With no directory anywhere there is no config to read, so the word stands
// as itself. A rewrite the guard does recognize is still refused as
// unanchored, which is the case above.
checkGuard(
	"an unrecognized subcommand without a working directory is left unresolved",
	false,
	"bash",
	{ command: "git co feature/x" },
	undefined,
);

check("the unplaceable-mutation denial says what to do instead", () => {
	assert.match(UNANCHORED_PATH_BLOCK_REASON, /refused rather than allowed/iu);
	assert.match(UNANCHORED_PATH_BLOCK_REASON, /absolute path/iu);
});

checkGuard(
	"an absolute primary path is blocked without a working directory",
	true,
	"write",
	{ path: resolve(worktrees.primary, "new.txt"), content: "unsafe\n" },
	undefined,
);

// --- a relative tool cwd is read against the session, not this process -----
checkGuard(
	"a relative tool cwd of . resolves to the session's directory",
	true,
	"bash",
	{ command: "git switch feature/wrong-place", cwd: "." },
	worktrees.primary,
);

checkGuard(
	"a relative tool cwd resolves against the session's directory",
	true,
	"bash",
	{ command: "git switch feature/wrong-place", cwd: "primary" },
	worktrees.root,
);

// --- Git that cannot be consulted fails closed and says so ----------------
/**
 * The stderr each fake `git` directory writes, keyed by that directory.
 * `guardWithPath` hands it to the child in the environment rather than baking
 * it into the script, so Git's own punctuation stays out of the shell.
 */
const fakeGitMessages = new Map();

/**
 * The stderr registered for one fake `git` directory. An unregistered
 * directory throws rather than defaulting to no message: a silent empty
 * message is the vacuous pass these fixtures exist to rule out.
 */
function fakeGitMessage(binDir) {
	if (!fakeGitMessages.has(binDir)) {
		throw new Error(`no fake git message registered for ${binDir}`);
	}
	return fakeGitMessages.get(binDir);
}

/**
 * Fire one write through the guard in a child process whose PATH is `binDir`
 * alone. A fake or absent `git` cannot be installed in this process, and the
 * guard's stderr is what proves the failure is visible to an operator.
 * `env` overlays the child's environment, which is how the locale case sets
 * the ambient locale the guard must override. `call` replaces the write with
 * another tool call, which is how the config read is reached: it is a `bash`
 * command's alias lookup rather than a path placement.
 */
function guardWithPath(binDir, target, env = {}, call = null) {
	const child = spawnSync(
		process.execPath,
		[
			"--input-type=module",
			"-e",
			[
				`const mod = await import(${JSON.stringify(pathToFileURL(EXTENSION).href)});`,
				"const handlers = new Map();",
				"const node = (m) => ({ describe: () => node(m), min: () => node(m), max: () => node(m), int: () => node(m), optional: () => node(m) });",
				"const pi = { zod: { object: (s) => Object.defineProperty(s, 'optional', { value: () => node({}) }), string: () => node({}), array: () => node({}), number: () => node({}), boolean: () => node({}) },",
				"  on: (e, h) => { const registered = handlers.get(e) ?? []; registered.push(h); handlers.set(e, registered); }, registerTool: () => {}, registerCommand: () => {}, setSessionName: async () => {},",
				"  sendMessage: () => {}, setTimeout: () => 1, clearTimer: () => {} };",
				"mod.default(pi);",
				`const target = ${JSON.stringify(target)};`,
				`const call = ${JSON.stringify(call ?? { toolName: "write", input: { path: "new.txt", content: "x" } })};`,
				"let decision;",
				'for (const handler of handlers.get("tool_call") ?? []) {',
				"  const result = await handler(",
				'    { type: "tool_call", toolCallId: "child", toolName: call.toolName, input: call.input },',
				"    { cwd: target, ui: {} },",
				"  );",
				"  if (result?.block) { decision = result; break; }",
				"  decision ??= result;",
				"}",
				"process.stdout.write(JSON.stringify(decision ?? null));",
			].join("\n"),
		],
		{
			encoding: "utf8",
			env: {
				...process.env,
				PATH: binDir,
				DAILY_DRIVER_STDERR: fakeGitMessage(binDir),
				...env,
			},
		},
	);
	assert.equal(child.status, 0, `child exited ${child.status}: ${child.stderr}`);
	return { decision: JSON.parse(child.stdout), stderr: child.stderr };
}

/**
 * PATH directories holding one fake `git` each. `absent` holds none at all;
 * every other entry exits 128 with the stderr Git itself writes for that
 * case, because the guard now reads the message rather than the status.
 */
function makeFakeBinFixture() {
	const root = mkdtempSync(resolve(tmpdir(), "daily-driver-bin-"));
	const absent = resolve(root, "absent");
	mkdirSync(absent);
	// Registered empty on purpose: there is no `git` here to print anything.
	fakeGitMessages.set(absent, "");
	/** Install a `git` that writes `stderr` to fd 2 and exits 128. */
	const refusing = (name, stderr) => {
		const dir = resolve(root, name);
		mkdirSync(dir);
		writeFileSync(
			resolve(dir, "git"),
			// The message reaches the script as $DAILY_DRIVER_STDERR, never
			// interpolated into it: a backtick or a quote in Git's own wording
			// would otherwise make the fixture a shell syntax error, and the
			// check would pass on that instead of on what it names.
			[
				"#!/bin/sh",
				'printf \'%s\\n\' "$DAILY_DRIVER_STDERR" >&2',
				"exit 128",
			].join("\n") + "\n",
			{ mode: 0o755 },
		);
		fakeGitMessages.set(dir, stderr);
		return dir;
	};
	return {
		root,
		absent,
		notARepository: refusing(
			"not-a-repository",
			"fatal: not a git repository (or any of the parent directories): .git",
		),
		dubiousOwnership: refusing(
			"dubious-ownership",
			"fatal: detected dubious ownership in repository at '/home/user/repo'",
		),
		unknownOption: refusing("unknown-option", "error: unknown option `z'"),
		silent: refusing("silent", ""),
		localeSensitive: localeSensitiveGit(root),
	};
}

/**
 * A `git` that speaks English only under `LC_ALL=C`. It stands in for a Git
 * whose messages are translated, so the fixture fails open only when the
 * guard pinned the locale for the call.
 */
function localeSensitiveGit(root) {
	const dir = resolve(root, "locale-sensitive");
	mkdirSync(dir);
	writeFileSync(
		resolve(dir, "git"),
		[
			"#!/bin/sh",
			'if [ "$LC_ALL" = C ] && [ -z "$LANGUAGE" ]; then',
			"  echo 'fatal: not a git repository (or any of the parent directories): .git' >&2",
			"else",
			"  echo 'schwerwiegend: kein Git-Repository' >&2",
			"fi",
			"exit 128",
		].join("\n") + "\n",
		{ mode: 0o755 },
	);
	// Registered empty on purpose: this script writes its own message and
	// ignores the variable.
	fakeGitMessages.set(dir, "");
	return dir;
}

const fakeBin = makeFakeBinFixture();

check("a missing git binary fails closed and reports why", () => {
	const { decision, stderr } = guardWithPath(fakeBin.absent, worktrees.primary);
	assert.deepEqual(decision, {
		block: true,
		reason: GIT_UNAVAILABLE_BLOCK_REASON,
	});
	assert.match(stderr, /worktree guard could not run/u, "the failure is visible");
	assert.match(GIT_UNAVAILABLE_BLOCK_REASON, /could not be consulted/iu);
});

check("git answering 'not a repository' still fails open", () => {
	const { decision } = guardWithPath(fakeBin.notARepository, worktrees.primary);
	assert.equal(decision, null, "that message is Git's own answer, not a fault");
});

check("a dubious-ownership refusal fails closed", () => {
	const { decision, stderr } = guardWithPath(
		fakeBin.dubiousOwnership,
		worktrees.primary,
	);
	assert.deepEqual(
		decision,
		{ block: true, reason: GIT_UNAVAILABLE_BLOCK_REASON },
		"a safe.directory refusal is Git failing to answer, not answering",
	);
	assert.match(stderr, /dubious ownership/u, "the cause reaches the operator");
});

check("an option an older git rejects fails closed", () => {
	const { decision } = guardWithPath(fakeBin.unknownOption, worktrees.primary);
	assert.deepEqual(decision, {
		block: true,
		reason: GIT_UNAVAILABLE_BLOCK_REASON,
	});
});

check("the guard pins git's locale, so the message it matches is English", () => {
	// A `git` that answers "not a repository" only when the locale is pinned:
	// unpinned, it writes a translated message the guard must not read as an
	// answer. The child starts from a German locale, so fail-open here can
	// only mean the guard overrode it — an inherited `LC_ALL=C` cannot carry
	// the check.
	const { decision } = guardWithPath(fakeBin.localeSensitive, worktrees.primary, {
		LC_ALL: "de_DE.UTF-8",
		LANGUAGE: "de",
	});
	assert.equal(decision, null, "git ran under LC_ALL=C");
});

check("a config read Git declines fails closed", () => {
	// The alias lookup runs before any placement, so this is the config read
	// failing rather than the worktree query. An absent alias is an exit of 1
	// with nothing on stderr; a refusal is anything else, and must not be
	// read as "no alias, carry on".
	const { decision, stderr } = guardWithPath(
		fakeBin.dubiousOwnership,
		worktrees.primary,
		{},
		{ toolName: "bash", input: { command: "git lg -1" } },
	);
	assert.deepEqual(decision, {
		block: true,
		reason: GIT_UNAVAILABLE_BLOCK_REASON,
	});
	assert.match(stderr, /config --get alias\.lg/u, "the config read is named");
});

check("a non-zero exit with no message fails closed", () => {
	const { decision, stderr } = guardWithPath(fakeBin.silent, worktrees.primary);
	assert.deepEqual(decision, {
		block: true,
		reason: GIT_UNAVAILABLE_BLOCK_REASON,
	});
	assert.match(stderr, /exited 128/u, "the bare status is reported as such");
});

// --- set_session_title ------------------------------------------------------
check("set_session_title calls pi.setSessionName and verifies the name", async () => {
	const s = makeSession();
	const def = s.tools.get("daily_driver_set_session_title");
	assert.ok(def, "daily_driver_set_session_title is registered");
	const ctx = startupCtx(s, "session-a");
	const result = await def.execute("c1", { title: ISSUE_TITLE }, undefined, undefined, ctx);
	assert.deepEqual(s.rec.sessionNames, [ISSUE_TITLE]);
	assert.deepEqual(result.details, { titled: ISSUE_TITLE });
	assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, ctx), undefined);
});

check("set_session_title rejects serialized JSON arguments without renaming", async () => {
	const priorName = "Existing session name";
	const s = makeSession({ sessionName: priorName });
	const def = s.tools.get("daily_driver_set_session_title");
	const ctx = { cwd: "/tmp", ui: {}, sessionManager: { getSessionName: () => s.rec.sessionName } };
	const blobs = [
		['{"title":"#52 Rotate the Aurora access token"}', "object"],
		['  {"title":"#52 Rotate the Aurora access token"}  ', "object"],
		["[]", "array"],
		[' ["#52 Rotate the Aurora access token"] ', "array"],
	];
	for (const [blob, kind] of blobs) {
		const result = await def.execute("bad", { title: blob }, undefined, undefined, ctx);
		assert.equal(result.isError, true, blob);
		assert.deepEqual(result.details, { titled: null, rejected: true }, blob);
		assert.match(result.content[0].text, new RegExp(`serialized JSON ${kind}`, "u"), blob);
		assert.match(result.content[0].text, /daily_driver_set_session_title '#123 Short title'/u);
		assert.match(result.content[0].text, /-j '\{"title":"#123 Short title"\}'/u);
		assert.equal(s.rec.sessionName, priorName, "rejected title must preserve the existing name");
		assertTitleBlocked(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, ctx));
	}
	assert.deepEqual(s.rec.sessionNames, [], "no rejected title reached setSessionName");
	const corrected = await def.execute("good", { title: ISSUE_TITLE }, undefined, undefined, ctx);
	assert.deepEqual(corrected.details, { titled: ISSUE_TITLE });
	assert.deepEqual(s.rec.sessionNames, [ISSUE_TITLE]);
	assert.equal(titleCall(s, "daily_driver_gh_write", { args: GH_COMMENT_ARGS }, ctx), undefined);
});

check("set_session_title keeps prose containing braces or brackets", async () => {
	const s = makeSession();
	const def = s.tools.get("daily_driver_set_session_title");
	const ctx = startupCtx(s, "session-a");
	const titles = ["{draft} Fix the parser", "[WIP] Fix the parser", "#978 Omp title {json}"];
	for (const title of titles) {
		const result = await def.execute("ok", { title }, undefined, undefined, ctx);
		assert.deepEqual(result.details, { titled: title }, title);
	}
	assert.deepEqual(s.rec.sessionNames, titles);
});

check("a serialized title does not satisfy the epic title gate", async () => {
	const s = makeSession();
	const ctx = startupCtx(s);
	s.fire("input", { text: "embark 582", source: "interactive" }, ctx);
	deliverEpicRead(s, ctx);
	const def = s.tools.get("daily_driver_set_session_title");
	const rejected = await def.execute(
		"bad",
		{ title: `{"title":"${EPIC_TITLE}"}` },
		undefined,
		undefined,
		ctx,
	);
	assert.equal(rejected.isError, true);
	assert.deepEqual(rejected.details, { titled: null, rejected: true });
	assert.equal(startupState(s).status, "required");
	assert.equal(s.rec.sessionNames.length, 0);
	assert.equal(titleCall(s, "task", {}, ctx).block, true);
});

// --- get_session ------------------------------------------------------------
check("get_session reads the session manager and the serving model", async () => {
	const s = makeSession();
	const def = s.tools.get("daily_driver_get_session");
	assert.ok(def, "daily_driver_get_session is registered");
	const ctx = {
		model: { id: "zai/glm-5.3" },
		sessionManager: {
			getSessionId: () => "0199c0a2-7d17-7b13-a2f4-6f21f5b4e9a8",
			getSessionName: () => "Fix the parser",
		},
	};
	const result = await def.execute("c0", {}, undefined, undefined, ctx);
	assert.deepEqual(result.details, {
		sessionId: "0199c0a2-7d17-7b13-a2f4-6f21f5b4e9a8",
		sessionName: "Fix the parser",
		model: "zai/glm-5.3",
		provider: null,
		authenticationRoute: null,
		undertaking: null,
	});
});

check("get_session tolerates an unnamed session and no model", async () => {
	const s = makeSession();
	const def = s.tools.get("daily_driver_get_session");
	const ctx = { sessionManager: { getSessionId: () => "s1", getSessionName: () => undefined } };
	const result = await def.execute("c0b", {}, undefined, undefined, ctx);
	assert.deepEqual(result.details, { sessionId: "s1", sessionName: null, model: null, provider: null, authenticationRoute: null, undertaking: null });
});

// --- prepared commit messages ----------------------------------------------
/** Missing or repeated attribution must not survive ordinary commits or amendments. */
check("commit preparation stores live attribution and preserves existing contributors and trailers", async () => {
	const root = mkdtempSync(join(tmpdir(), "daily-driver-commit-message-"));
	try {
		runGit(root, "init", "-q");
		runGit(root, "config", "user.name", "Offline Fixture");
		runGit(root, "config", "user.email", "fixture@example.invalid");
		runGit(root, "config", "commit.gpgsign", "false");
		const tool = makeSession().tools.get("daily_driver_commit_message");
		let sessionId = "ordinary-session";
		const ctx = { cwd: root, sessionManager: { getSessionId: () => sessionId } };
		const prepare = params => tool.execute("prepare", params, undefined, undefined, ctx);
		const body = "- Preserve the substantive message.\n\nExample (not attribution):\n```\nOmp-Session: quoted-example\n```\n";
		const prepared = await prepare({ body });
		assert.deepEqual(prepared.details.trailers, [{ key: "Omp-Session", value: "ordinary-session" }]);
		assert.equal(prepared.details.body, `${body}\nOmp-Session: ordinary-session\n`);
		assert.equal(prepared.content[0].text, prepared.details.body);
		assert.equal(runGit(root, "status", "--porcelain"), "", "preparation does not create or stage files");
		execFileSync("git", ["-C", root, "commit", "--allow-empty", "-q", "-F", "-"], {
			input: `Ordinary fixture commit\n\n${prepared.details.body}`, encoding: "utf8",
		});
		assert.equal(runGit(root, "log", "-1", "--format=%B"), `Ordinary fixture commit\n\n${prepared.details.body}\n`);
		const repeated = await prepare({ body: prepared.details.body });
		assert.equal(repeated.details.body, prepared.details.body, "repeated preparation is byte-for-byte stable");

		sessionId = "amendment-session";
		const identity = "Configured Model <configured@example.invalid>";
		const amendment = await prepare({
			body: `${repeated.details.body.trimEnd()}\nco-authored-by: Earlier Model <earlier@example.invalid>\n` +
				"Co-Authored-By: Earlier Model <earlier@example.invalid>\n" +
				"oMP-sESSION: ordinary-session\nSigned-off-by: Maintainer <maintainer@example.invalid>\nRelease-As: 2.0.0\n",
			coAuthor: identity,
		});
		assert.deepEqual(amendment.details.trailers, [
			{ key: "Omp-Session", value: "ordinary-session" },
			{ key: "Co-Authored-By", value: "Earlier Model <earlier@example.invalid>" },
			{ key: "Co-Authored-By", value: identity },
			{ key: "Omp-Session", value: "amendment-session" },
		]);
		assert.equal(amendment.details.body,
			`${body}\nOmp-Session: ordinary-session\nco-authored-by: Earlier Model <earlier@example.invalid>\n` +
			"Signed-off-by: Maintainer <maintainer@example.invalid>\nRelease-As: 2.0.0\n" +
			`Co-Authored-By: ${identity}\nOmp-Session: amendment-session\n`);
		const stable = await prepare({ body: amendment.details.body, coAuthor: identity });
		assert.equal(stable.details.body, amendment.details.body);
		execFileSync("git", ["-C", root, "commit", "--amend", "--allow-empty", "-q", "-F", "-"], {
			input: `Ordinary fixture commit\n\n${stable.details.body}`, encoding: "utf8",
		});
		const stored = runGit(root, "log", "-1", "--format=%B");
		assert.equal(stored, `Ordinary fixture commit\n\n${stable.details.body}\n`);
		assert.equal((stored.match(/^Omp-Session: ordinary-session$/gmu) ?? []).length, 1);
		assert.equal((stored.match(/^Omp-Session: amendment-session$/gmu) ?? []).length, 1);
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
});

/** Adding attribution must not rewrite unrelated trailer formatting or collapse distinct exact values. */
check("commit preparation preserves unrelated trailer text and exact source record values", async () => {
	const tool = makeSession().tools.get("daily_driver_commit_message");
	const body = "Preserve release metadata.\n\nSigned-off-by: Maintainer <maintainer@example.invalid>\nRelease-As :  3.0.0\n";
	const prepared = await tool.execute("trailers", {
		body,
		sourceMessages: [
			"One source\n\nOmp-Session: source\nomp-session: source\n",
			"Another source\n\nOmp-Session: Source\nCodex-Session: n/a\n",
		],
	}, undefined, undefined, { sessionManager: { getSessionId: () => "source" } });
	assert.equal(prepared.details.body, body + "Omp-Session: source\nOmp-Session: Source\nCodex-Session: n/a\n");
	assert.deepEqual(prepared.details.trailers, [
		{ key: "Omp-Session", value: "source" },
		{ key: "Omp-Session", value: "Source" },
		{ key: "Codex-Session", value: "n/a" },
	]);
});

/** Squash landing must keep source sessions rather than replacing them with Markdown or the landing session. */
check("commit preparation passes source attribution in the explicit squash body and stored commit", async () => {
	const root = mkdtempSync(join(tmpdir(), "daily-driver-squash-message-"));
	try {
		runGit(root, "init", "-q");
		runGit(root, "config", "user.name", "Offline Fixture");
		runGit(root, "config", "user.email", "fixture@example.invalid");
		runGit(root, "config", "commit.gpgsign", "false");
		const tool = makeSession().tools.get("daily_driver_commit_message");
		const body = "Fix commit provenance\n\nCloses #1029\n\n---\nModel: source-model\nProvider: source-provider\nHarness: Omp 19.1.1\nSession: markdown-only\n";
		const sourceMessages = [
			"First source commit\n\nCo-Authored-By: First Model <first@example.invalid>\nOmp-Session: source-one\n",
			"Second source commit\n\nOmp-Session: source-two\nClaude-Session: claude-source\nCodex-Session: codex-source\n" +
				"co-authored-by: First Model <first@example.invalid>\nomp-session: source-one\n" +
				"Co-Authored-By: Second Model <second@example.invalid>\n",
			"Unattributed source commit\n\nA quoted example:\n```\nOmp-Session: not-a-source-session\n```\n",
			"Another unattributed source\n\nNo identity was supplied.\n",
		];
		const params = { body, sourceMessages, coAuthor: "Landing Model <landing@example.invalid>" };
		const prepared = await tool.execute("squash", params, undefined, undefined, {
			cwd: root, sessionManager: { getSessionId: () => "landing-session" },
		});
		const expectedTrailers = [
			{ key: "Co-Authored-By", value: "First Model <first@example.invalid>" },
			{ key: "Omp-Session", value: "source-one" },
			{ key: "Omp-Session", value: "source-two" },
			{ key: "Claude-Session", value: "claude-source" },
			{ key: "Codex-Session", value: "codex-source" },
			{ key: "Co-Authored-By", value: "Second Model <second@example.invalid>" },
			{ key: "Co-Authored-By", value: "Landing Model <landing@example.invalid>" },
			{ key: "Omp-Session", value: "landing-session" },
		];
		assert.deepEqual(prepared.details.trailers, expectedTrailers);
		assert.equal(prepared.details.body, body + "\n" + expectedTrailers.map(({ key, value }) => `${key}: ${value}\n`).join(""));
		assert.deepEqual(params, { body, sourceMessages, coAuthor: "Landing Model <landing@example.invalid>" });
		const bodyPath = join(root, "squash-body.txt");
		const capturePath = join(root, "outgoing.json");
		const fakeGh = join(root, "gh.mjs");
		writeFileSync(bodyPath, prepared.details.body);
		writeFileSync(fakeGh, `import { readFileSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
const args = process.argv.slice(2);
const body = readFileSync(args[args.indexOf("--body-file") + 1], "utf8");
writeFileSync(${JSON.stringify(capturePath)}, JSON.stringify({ args, body }));
execFileSync("git", ["commit", "--allow-empty", "-q", "-F", "-"], {
  input: ${JSON.stringify("Fix commit provenance\n\n")} + body,
  encoding: "utf8",
});
`);
		const args = ["pr", "merge", "1029", "--squash", "--body-file", bodyPath, "--match-head-commit", "fixture-gated-head"];
		execFileSync(process.execPath, [fakeGh, ...args], { cwd: root });
		const outgoing = JSON.parse(readFileSync(capturePath, "utf8"));
		assert.deepEqual(outgoing.args, args);
		assert.equal(outgoing.body, prepared.details.body);
		const stored = runGit(root, "log", "-1", "--format=%B");
		assert.equal(stored, `Fix commit provenance\n\n${prepared.details.body}\n`);
		const actualTrailers = execFileSync("git", ["interpret-trailers", "--parse", "--no-divider"], {
			cwd: root, input: stored, encoding: "utf8",
		});
		for (const { key, value } of expectedTrailers) {
			assert.equal(actualTrailers.split("\n").filter(line => line === `${key}: ${value}`).length, 1);
		}
		assert.ok(!actualTrailers.includes("not-a-source-session"));
		assert.ok(!actualTrailers.includes("Omp-Session: markdown-only"));
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
});

check("commit preparation batches source trailer parsing in order across boundaries", async () => {
	const tool = makeSession().tools.get("daily_driver_commit_message");
	const prepare = sourceMessages => tool.execute("batch", {
		body: "Batch source attribution",
		sourceMessages,
	}, undefined, undefined, { sessionManager: { getSessionId: () => "batch-session" } });
	const noSources = await prepare([]);
	assert.equal(noSources.details.body, "Batch source attribution\n\nOmp-Session: batch-session\n");
	assert.deepEqual(noSources.details.trailers, [{ key: "Omp-Session", value: "batch-session" }]);
	const oneSource = await prepare(["One source\n\nOmp-Session: single"]);
	assert.deepEqual(oneSource.details.trailers, [
		{ key: "Omp-Session", value: "single" },
		{ key: "Omp-Session", value: "batch-session" },
	]);
	const largeSource = `${"x".repeat(1024 * 1024 + 1)}\n\nOmp-Session: large`;
	const large = await prepare([largeSource]);
	assert.deepEqual(large.details.trailers, [
		{ key: "Omp-Session", value: "large" },
		{ key: "Omp-Session", value: "batch-session" },
	]);

	const sourceMessages = Array.from({ length: 17 }, (_, index) => `Source ${index}\n\n`);
	sourceMessages[0] = "Source 0\n\nOmp-Session: first\nOmp-Session: first\nOmp-Session: First\n";
	sourceMessages[1] = "Source 1\n\nCo-Authored-By: Multi\n\tLine <multi@example.invalid>\n";
	sourceMessages[2] = "Source 2\n\nQuoted example:\n```\nOmp-Session: quoted-only\n```\n";
	sourceMessages[3] = "Source 3\n\nCodex-Session: no-final-newline";
	sourceMessages[16] = "Source 16\n\nClaude-Session: last\n";
	const expected = [
		{ key: "Omp-Session", value: "first" },
		{ key: "Omp-Session", value: "First" },
		{ key: "Co-Authored-By", value: "Multi Line <multi@example.invalid>" },
		{ key: "Codex-Session", value: "no-final-newline" },
		{ key: "Claude-Session", value: "last" },
	];
	const prepared = await prepare(sourceMessages);
	assert.deepEqual(prepared.details.trailers, [
		...expected,
		{ key: "Omp-Session", value: "batch-session" },
	]);
	assert.equal(prepared.details.body,
		"Batch source attribution\n\n" +
		expected.map(({ key, value }) => `${key}: ${value}\n`).join("") +
		"Omp-Session: batch-session\n");
});

check("commit preparation cleans source batch files after a parser failure", async () => {
	const root = mkdtempSync(join(tmpdir(), "daily-driver-parser-failure-"));
	const bin = join(root, "bin");
	mkdirSync(bin);
	const countPath = join(root, "git-count");
	const realGit = process.env.PATH.split(delimiter)
		.map(directory => join(directory, "git"))
		.find(path => existsSync(path));
	assert.ok(realGit, "Git executable must be available for the failure fixture");
	writeFileSync(join(bin, "git"), `#!/bin/sh
if [ -f "$GIT_CALL_COUNT" ]; then read count < "$GIT_CALL_COUNT"; else count=0; fi
count=$((count + 1))
printf '%s' "$count" > "$GIT_CALL_COUNT"
if [ "$count" -gt 1 ]; then exit 1; fi
exec "$REAL_GIT" "$@"
`);
	chmodSync(join(bin, "git"), 0o700);
	const sourceDirectories = () => readdirSync(tmpdir())
		.filter(name => name.startsWith("daily-driver-source-trailers-"));
	const before = sourceDirectories();
	try {
		const modulePath = pathToFileURL(join(ROOT, "extensions", "commit-message.mjs")).href;
		const script = `import { prepareCommitMessage } from ${JSON.stringify(modulePath)};
prepareCommitMessage({ body: "Body", sourceMessages: ["Source\\\\n\\\\nOmp-Session: source\\\\n"] });
`;
		assert.throws(() => execFileSync(process.execPath, ["--input-type=module", "-e", script], {
			env: {
				...process.env,
				GIT_CALL_COUNT: countPath,
				PATH: bin,
				REAL_GIT: realGit,
			},
			stdio: "pipe",
		}));
		assert.equal(readFileSync(countPath, "utf8"), "2", "body and source parsing use separate Git calls");
		assert.deepEqual(sourceDirectories(), before, "the source batch directory is removed after parser failure");
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
});

/** Invalid identities must fail, not inject trailers or silently become a fabricated fallback. */
check("commit preparation rejects invalid input and uses n/a only for missing live sessions", async () => {
	const tool = makeSession().tools.get("daily_driver_commit_message");
	const prepare = (params, ctx = {}) => tool.execute("validate", params, undefined, undefined, ctx);
	for (const coAuthor of [
		"", "Configured Model", "Configured Model <missing-address>", " Model <a@example.invalid>",
		"Model <a@example.invalid>\nOmp-Session: injected", "Model <a@example.invalid>\r",
		"Model\tName <a@example.invalid>", "Model <a@example.invalid>\u2028Injected",
	]) {
		await assert.rejects(prepare({ body: "Substantive body", coAuthor }), /coAuthor/u);
	}
	for (const params of [
		{ body: "" }, { body: " \n" }, { body: null }, { body: "body\0" },
		{ body: "body", sourceMessages: "not-an-array" },
		{ body: "body", sourceMessages: [null] },
		{ body: "body", sourceMessages: ["bad\0source"] },
	]) {
		await assert.rejects(prepare(params), /body|sourceMessages/u);
	}
	for (const ctx of [{}, { sessionManager: {} }, { sessionManager: { getSessionId: () => null } }]) {
		const result = await prepare({ body: "Substantive body" }, ctx);
		assert.equal(result.details.body, "Substantive body\n\nOmp-Session: n/a\n");
		assert.deepEqual(result.details.trailers, [{ key: "Omp-Session", value: "n/a" }]);
	}
	await assert.rejects(prepare({ body: "body" }, {
		sessionManager: { getSessionId: () => "session\nInjected: value" },
	}), /Omp session/u);
	await assert.rejects(prepare({ body: "body" }, {
		sessionManager: { getSessionId: () => { throw new Error("session read failed"); } },
	}), /session read failed/u);
});

// --- legacy task worktree entries do not restore a separate status ----------
check("legacy worktree entries do not change cwd or create a task status", async () => {
	const s = makeSession(
		{ settingsManagerFactory: fakeModelClassSettings },
		{ modelTagsSetting: fakeModelTagsSetting },
	);
	const statuses = [];
	const ctx = {
		cwd: worktrees.primary,
		ui: { setStatus: (...args) => statuses.push(args) },
		sessionManager: {
			getSessionId: () => "legacy-worktree-session",
			getEntries: () => s.rec.entries,
			getBranch: () => [{
				type: "custom",
				customType: "daily-driver.task-worktree",
				data: { path: worktrees.task, branch: "feature/worktree-guard" },
			}],
		},
	};
	await s.fire("session_start", {}, ctx);
	assert.equal(ctx.cwd, worktrees.primary);
	assert.deepEqual(statuses, []);
	assert.deepEqual(s.rec.entries, []);
	assert.equal(s.tools.has("daily_driver_register_task_worktree"), false);
});

// --- schedule emits exactly once --------------------------------------------
check("schedule emits exactly one reminder after the delay", async () => {
	const s = makeSession();
	const schedule = s.tools.get("daily_driver_schedule");
	assert.ok(schedule, "daily_driver_schedule is registered");
	const { triggerId } = (await schedule.execute("c2", { delaySeconds: 5, message: "Update the changelog" }, undefined, undefined, s.pi)).details;
	assert.ok(triggerId, "schedule returns a triggerId");

	// Before the delay: nothing sent.
	assert.equal(s.rec.sent.length, 0, "nothing sent before the delay");
	// Advance only partway: still nothing.
	s.timers.advance(3000);
	assert.equal(s.rec.sent.length, 0, "nothing sent before full delay");

	// Advance to expiry: exactly one, user-attributed follow-up.
	const fired = s.timers.advance(2000);
	assert.equal(fired.length, 1, "exactly one timer fires");
	assert.equal(s.rec.sent.length, 1, "exactly one message sent");
	const { msg, opts } = s.rec.sent[0];
	assert.equal(msg.customType, REMINDER_CUSTOM_TYPE);
	assert.equal(msg.content, "Update the changelog");
	assert.equal(msg.display, true);
	assert.equal(msg.attribution, "user");
	assert.equal(opts.deliverAs, "followUp");
});

// --- schedule bounds --------------------------------------------------------
check("schedule schema bounds delaySeconds to 1..86400", () => {
	// The schema is the contract Wave 2 consumes; assert its constraints exist.
	const s = makeSession();
	const schedule = s.tools.get("daily_driver_schedule");
	const delay = schedule.parameters.delaySeconds._meta();
	assert.equal(delay.type, "number", "delaySeconds must be a number");
	assert.equal(delay.int, true, "delaySeconds must be an integer");
	assert.equal(delay.min, 1, "delaySeconds minimum is 1");
	assert.equal(delay.max, 86400, "delaySeconds maximum is 86400");
});

// --- cancel prevents emission -----------------------------------------------
check("cancel prevents the reminder from emitting", async () => {
	const s = makeSession();
	const schedule = s.tools.get("daily_driver_schedule");
	const cancel = s.tools.get("daily_driver_cancel_schedule");
	const { triggerId } = (await schedule.execute("c3", { delaySeconds: 10, message: "Don't send" }, undefined, undefined, s.pi)).details;
	const cancelled = (await cancel.execute("c4", { triggerId }, undefined, undefined, {})).details.cancelled;
	assert.equal(cancelled, true, "a live trigger cancels");
	// Advance well past the delay: still nothing.
	s.timers.advance(60_000);
	assert.equal(s.rec.sent.length, 0, "cancelled reminder must not emit");
});

check("schedule after cancellation stays live", async () => {
	const s = makeSession();
	const schedule = s.tools.get("daily_driver_schedule");
	const cancel = s.tools.get("daily_driver_cancel_schedule");
	const first = (await schedule.execute("first", { delaySeconds: 1, message: "cancelled" }, undefined, undefined, s.pi)).details.triggerId;
	assert.equal((await cancel.execute("cancel", { triggerId: first }, undefined, undefined, s.pi)).details.cancelled, true);
	const second = (await schedule.execute("second", { delaySeconds: 2, message: "live" }, undefined, undefined, s.pi)).details.triggerId;
	assert.notEqual(first, second);
	s.timers.advance(2000);
	assert.deepEqual(s.rec.sent.map(({ msg }) => msg.content), ["live"]);
	assert.equal((await cancel.execute("again", { triggerId: first }, undefined, undefined, s.pi)).details.cancelled, false);
});

// --- cancel unknown / already-fired returns clean false ---------------------
check("cancel of an unknown id returns clean false", async () => {
	const s = makeSession();
	const cancel = s.tools.get("daily_driver_cancel_schedule");
	const r = await cancel.execute("c5", { triggerId: "no-such-trigger" }, undefined, undefined, {});
	assert.deepEqual(r.details, { cancelled: false });
});

check("cancel of an already-fired id returns clean false", async () => {
	const s = makeSession();
	const schedule = s.tools.get("daily_driver_schedule");
	const cancel = s.tools.get("daily_driver_cancel_schedule");
	const { triggerId } = (await schedule.execute("c6", { delaySeconds: 1, message: "Once" }, undefined, undefined, s.pi)).details;
	s.timers.advance(1000); // fires
	assert.equal(s.rec.sent.length, 1);
	const r = await cancel.execute("c7", { triggerId }, undefined, undefined, {});
	assert.deepEqual(r.details, { cancelled: false }, "already-fired id is not live");
	// And no second emission.
	s.timers.advance(1000);
	assert.equal(s.rec.sent.length, 1);
});

// --- session_shutdown clears bookkeeping ------------------------------------
check("session_shutdown clears the trigger map", async () => {
	const s = makeSession();
	const schedule = s.tools.get("daily_driver_schedule");
	const cancel = s.tools.get("daily_driver_cancel_schedule");
	const { triggerId } = (await schedule.execute("c8", { delaySeconds: 100, message: "Later" }, undefined, undefined, s.pi)).details;
	s.fire("session_shutdown", {}, {});
	// The runtime clears managed timers on shutdown and our handler drops the
	// map. Either way the trigger is no longer live: cancel returns clean
	// false and nothing fires.
	s.timers.clearAll();
	const r = await cancel.execute("c9", { triggerId }, undefined, undefined, {});
	assert.deepEqual(r.details, { cancelled: false });
	s.timers.advance(200_000);
	assert.equal(s.rec.sent.length, 0);
});

check("GitHub reads yield to timers and reject cancellation, timeouts, and invalid JSON", async () => {
	const root = mkdtempSync(join(tmpdir(), "daily-driver-read-"));
	const fixture = join(root, "read.cjs");
	const sha = "a".repeat(40);
	writeFileSync(fixture, `
const [mode, output] = process.argv.slice(2);
setTimeout(() => process.stdout.write(mode === "invalid" ? "{" : output), mode === "slow" ? 6000 : 150);
`);
	let mode = "normal";
	let writes = 0;
	let active = 0;
	const s = makeSession({}, {
		firstReadinessDependencies: {
			// Concurrent child spawns on a loaded host can exceed a few hundred ms;
			// keep ample headroom over the 150ms fixture and below the 6000ms slow case.
			readTimeout: 2000,
			execFile(_command, args, options) {
				assert.equal(options.cwd, root);
				assert.equal(options.env.GH_PAGER, "cat");
				assert.equal(options.env.PAGER, "cat");
				assert.equal(options.timeout, 2000);
				assert.equal(options.killSignal, "SIGKILL");
				const output = JSON.stringify({ headRefOid: sha, url: "https://github.com/o/r/pull/7" });
				active++;
				return new Promise((resolvePromise, rejectPromise) => {
					execFile(process.execPath, [fixture, mode, output], options, (error, stdout) => {
						active--;
						if (error) rejectPromise(error);
						else resolvePromise(stdout);
					});
				});
			},
			async runGitHubWrite() {
				writes++;
				return { code: 0, stdout: JSON.stringify({ id: 1, commit_id: sha, html_url: "https://github.com/o/r/pull/7#review" }), stderr: "" };
			},
		},
	});
	const tool = s.tools.get("daily_driver_post_review");
	const params = { pr: "7", commitId: sha, body: "review" };
	const ctx = { cwd: root };
	try {
		let baselineDelay;
		const baselineStart = Date.now();
		const baselineTimer = new Promise(resolvePromise => setTimeout(() => {
			baselineDelay = Date.now() - baselineStart;
			resolvePromise();
		}, 20));
		execFileSync(process.execPath, [fixture, "normal", "{}"], { cwd: root });
		await baselineTimer;

		let asyncDelay;
		const asyncStart = Date.now();
		const timer = new Promise(resolvePromise => setTimeout(() => {
			asyncDelay = Date.now() - asyncStart;
			resolvePromise();
		}, 20));
		const pending = tool.execute("responsive", params, undefined, undefined, ctx);
		await timer;
		assert.equal(writes, 0);
		const posted = await pending;
		assert.equal(posted.isError, undefined, posted.content?.map(part => part.text).join("\\n"));
		assert.equal(writes, 1);
		console.log(`GitHub read timer delay: synchronous ${baselineDelay}ms, asynchronous ${asyncDelay}ms`);

		const before = new AbortController();
		before.abort();
		assert.equal((await tool.execute("aborted-before", params, before.signal, undefined, ctx)).isError, true);
		assert.equal(active, 0);
		mode = "slow";
		const during = new AbortController();
		const aborted = tool.execute("aborted-during", params, during.signal, undefined, ctx);
		setTimeout(() => during.abort(), 50);
		assert.equal((await aborted).isError, true);
		assert.equal(active, 0);
		assert.equal((await tool.execute("timeout", params, undefined, undefined, ctx)).isError, true);
		assert.equal(active, 0);
		mode = "invalid";
		assert.equal((await tool.execute("invalid-json", params, undefined, undefined, ctx)).isError, true);
		assert.equal(active, 0);
		assert.equal(writes, 1);
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
});

check("cancelled queued readiness call cannot publish and does not poison its queue", async () => {
	const sha = "c".repeat(40);
	let releaseWrite;
	let writes = 0;
	const held = new Promise(resolvePromise => { releaseWrite = resolvePromise; });
	const s = makeSession({}, {
		firstReadinessDependencies: {
			execFile(_command, args) {
				if (args.at(-1) === "url") return JSON.stringify({ url: "https://github.com/o/r/pull/25" });
				if (args[0] === "issue") return JSON.stringify({ comments: [] });
				return JSON.stringify({ isDraft: true, headRefOid: sha, headRefName: "branch", comments: [] });
			},
			async runGitHubWrite() {
				writes++;
				if (writes === 1) await held;
				return { code: 0, stdout: "https://github.com/o/r/pull/25#comment", stderr: "" };
			},
		},
	});
	const tool = s.tools.get("daily_driver_first_readiness");
	const params = { issue: 24, pr: 25 };
	const ctx = { cwd: ROOT };
	const first = tool.execute("first", params, undefined, undefined, ctx);
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	const controller = new AbortController();
	const second = tool.execute("queued", params, controller.signal, undefined, ctx);
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	controller.abort();
	releaseWrite();
	assert.equal((await first).details.status, "published");
	assert.equal((await second).isError, true);
	assert.equal(writes, 1);
	assert.equal((await tool.execute("later", params, undefined, undefined, ctx)).details.status, "published");
	assert.equal(writes, 2);
});

// --- first readiness report -------------------------------------------------
check("first readiness publishes once, reuses either marker, and rejects unsafe writes", async () => {
	const sha = "a".repeat(40);
	let prResponse = { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] };
	let prResponses = null;
	let issueReads = 0;
	let issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "I am reviewing [another](https://github.com/jmcvetta/daily-driver/tree/other) while working on [issue-24](https://github.com/jmcvetta/daily-driver/tree/issue-24).\nModel: model-x\nSession: session-x",
	}];
	let writeResult = { code: 0, stdout: "https://github.com/jmcvetta/daily-driver/pull/25#issuecomment-1", stderr: "" };
	let reconciliationError = null;
	let reconciliationReads = 0;
	const writes = [];
	const s = makeSession({}, {
		firstReadinessDependencies: {
			execFileSync(_command, args) {
				if (args[0] === "pr" && args.at(-1) === "url") {
					return JSON.stringify({ url: "https://github.com/jmcvetta/daily-driver/pull/25" });
				}
				assert.equal(args[args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				if (args[0] === "pr") {
					if (args.at(-1) === "comments") {
						reconciliationReads++;
						if (reconciliationError) throw reconciliationError;
					}
					return JSON.stringify(prResponses ? prResponses.shift() : prResponse);
				}
				issueReads++;
				return JSON.stringify({ comments: issueComments });
			},
			async runGitHubWrite(args) {
				assert.equal(args[args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				writes.push(args);
				return writeResult;
			},
		},
	});
	const tool = s.tools.get("daily_driver_first_readiness");
	assert.deepEqual(Object.keys(tool.parameters), ["issue", "pr"]);
	const published = await tool.execute("r1", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(published?.details?.status, "published", JSON.stringify(published));
	assert.equal(published?.details?.head, sha, JSON.stringify(published));
	assert.match(published?.details?.timing ?? "", /^Elapsed: .+, from claim \(2026-12-08T10:00:00\.000Z\) to first ready-for-review gate \(/u);
	assert.match(writes[0][writes[0].indexOf("--body") + 1], /^# First-readiness report 🎉\n\nHead: [a-f0-9]{40}\nElapsed:/u);
	assert.match(writes[0].at(-1), /not merge readiness/u);
	assert.doesNotMatch(writes[0].at(-1), /^---\nModel:/mu);
	assert.equal(issueReads, 1);

	issueComments = [
		{
			createdAt: "2026-12-08T08:00:00Z",
			body: "Branch: [trial-branch](https://github.com/jmcvetta/daily-driver/tree/trial-branch)\nModel: model-x\nSession: session-x",
		},
		{
			createdAt: "2026-12-08T12:00:00Z",
			body: "Branch: [issue-24](https://github.com/jmcvetta/daily-driver/tree/issue-24)\nModel: model-x\nSession: session-x",
		},
		{
			createdAt: "2026-12-08T11:00:00Z",
			body: "Branch: [issue-24](https://github.com/jmcvetta/daily-driver/tree/issue-24)\nModel: model-x\nSession: session-x",
		},
	];
	prResponses = [
		{ isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] },
		{ isDraft: true, headRefOid: sha, headRefName: "issue-24" },
	];
	const matchingClaimAfterForeign = await tool.execute("r-foreign-older", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(matchingClaimAfterForeign.details.status, "published");
	assert.match(writes[1][writes[1].indexOf("--body") + 1], /^# First-readiness report 🎉\n\nHead: [a-f0-9]{40}\nElapsed: .+, from claim \(2026-12-08T11:00:00\.000Z\) to first ready-for-review gate \(/u);
	assert.match(matchingClaimAfterForeign.details.timing, /^Elapsed: .+, from claim \(2026-12-08T11:00:00\.000Z\) to first ready-for-review gate/u);
	assert.match(writes[1][writes[1].indexOf("--body") + 1], /from claim \(2026-12-08T11:00:00\.000Z\)/u);
	assert.equal(writes.length, 2);

	issueComments = [];
	prResponses = [
		{ isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] },
		{ isDraft: true, headRefOid: "c".repeat(40), headRefName: "issue-24" },
	];
	const changedHead = await tool.execute("r2", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(changedHead.isError, true);
	assert.match(changedHead.content[0].text, /changed while the report was prepared/u);
	assert.equal(writes.length, 2);
	assert.equal(issueReads, 3);
	prResponses = [
		{ isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] },
		{ isDraft: false, headRefOid: sha, headRefName: "issue-24" },
	];
	const noLongerDraft = await tool.execute("r3", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(noLongerDraft.isError, true);
	assert.match(noLongerDraft.content[0].text, /changed while the report was prepared/u);
	assert.equal(writes.length, 2);
	assert.equal(issueReads, 4);

	prResponses = null;
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] };
	const unavailable = await tool.execute("r4", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(unavailable.details.status, "published");
	assert.equal(writes.length, 3, JSON.stringify(unavailable));
	assert.equal(unavailable.details.timing, "Elapsed: unavailable (claim timestamp not recoverable).");
	assert.match(writes[2][writes[2].indexOf("--body") + 1], /^# First-readiness report 🎉\n\nHead: [a-f0-9]{40}\nElapsed: unavailable \(claim timestamp not recoverable\)\.\nReady at: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/mu);
	
	assert.equal(writes.length, 3);

	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [issue-24](https://github.com/jmcvetta/daily-driver/tree/issue-24-uploader-retry)\nModel: model-x\nSession: session-x",
	}];
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "issue-24-uploader-retry", comments: [] };
	const decoratedLabel = await tool.execute("r5", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(decoratedLabel.details.status, "published");
	assert.equal(writes.length, 4);

	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [issue-24](https://github.com/jmcvetta/daily-driver/tree/issue-25)\nModel: model-x\nSession: session-x",
	}];
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] };
	const mismatchedClaim = await tool.execute("r6", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(mismatchedClaim.isError, true);
	assert.match(mismatchedClaim.content[0].text, /Claim branch issue-25 does not match pull request #25 head branch issue-24/u);
	assert.equal(writes.length, 4);
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [foo](https://github.com/jmcvetta/daily-driver/tree/topic/tree/foo)\nModel: model-x\nSession: session-x",
	}];
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "foo", comments: [] };
	const foreignNestedBranch = await tool.execute("r-nested-foreign", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(foreignNestedBranch.isError, true);
	assert.match(foreignNestedBranch.content[0].text, /Claim branch topic\/tree\/foo does not match pull request #25 head branch foo/u);
	assert.equal(writes.length, 4);
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic/tree/foo](https://github.com/jmcvetta/daily-driver/tree/topic/tree/foo)\nModel: model-x\nSession: session-x",
	}];
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "topic/tree/foo", comments: [] };
	const matchingNestedBranch = await tool.execute("r-nested-matching", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(matchingNestedBranch.details.status, "published");
	assert.equal(writes.length, 5);
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic)branch](https://github.com/jmcvetta/daily-driver/tree/topic)branch)\nModel: model-x\nSession: session-x",
	}];
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "foo", comments: [] };
	const foreignBalancedBranch = await tool.execute("r-balanced-foreign", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(foreignBalancedBranch.isError, true);
	assert.match(foreignBalancedBranch.content[0].text, /Claim branch topic\)branch does not match pull request #25 head branch foo; refusing/u);
	assert.equal(writes.length, 5);
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic(branch](https://github.com/jmcvetta/daily-driver/tree/topic(branch)\nModel: model-x\nSession: session-x",
	}];
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "topic(branch", comments: [] };
	const matchingBalancedBranch = await tool.execute("r-balanced-matching", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(matchingBalancedBranch.details.status, "published");
	assert.equal(writes.length, 6);
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "topic/tree/foo", comments: [] };
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic/tree/foo](http://github.enterprise.example/fork-owner/daily-driver/tree/topic/tree/foo) \t\nModel: model-x\nSession: session-x",
	}];
	const matchingForkEnterprise = await tool.execute("r-fork-enterprise", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(matchingForkEnterprise.details.status, "published");
	assert.equal(writes.length, 7);
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "topic#branch", comments: [] };
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic#branch](https://github.enterprise.example/fork-owner/daily-driver/tree/topic%23branch)\nModel: model-x\nSession: session-x",
	}];
	const encodedMatchingBranch = await tool.execute("r-encoded-branch", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(encodedMatchingBranch.details.status, "published");
	assert.equal(writes.length, 8);
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "50%off", comments: [] };
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [50%off](https://github.enterprise.example/fork-owner/daily-driver/tree/50%off)\nModel: model-x\nSession: session-x",
	}];
	const matchingBarePercent = await tool.execute("r-bare-percent-branch", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(matchingBarePercent.details.status, "published");
	assert.equal(writes.length, 9);
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "topic%23branch", comments: [] };
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic%23branch](https://github.enterprise.example/fork-owner/daily-driver/tree/topic%2523branch)\nModel: model-x\nSession: session-x",
	}];
	const matchingEncodedLookingBranch = await tool.execute("r-encoded-looking-branch", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(matchingEncodedLookingBranch.details.status, "published");
	assert.equal(writes.length, 10);
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "topic%23branch", comments: [] };
	issueComments = [{
		createdAt: "2026-12-08T10:00:00Z",
		body: "Branch: [topic%23branch](https://github.enterprise.example/fork-owner/daily-driver/tree/topic%23branch)\nModel: model-x\nSession: session-x",
	}];
	const foreignDecodedBranch = await tool.execute("r-foreign-decoded-branch", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(foreignDecodedBranch.isError, true);
	assert.match(foreignDecodedBranch.content[0].text, /Claim branch topic#branch does not match pull request #25 head branch topic%23branch/u);
	assert.equal(writes.length, 10);
	prResponse = { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] };
	issueComments = [];


	for (const body of [
		`# First-readiness report 🎉\n\nHead: ${sha}\n\nElapsed: 4 minutes.`,
		"First-readiness report\n\nElapsed: 4 minutes.",
	]) {
		prResponse = { isDraft: true, headRefOid: "b".repeat(40), headRefName: "issue-24", comments: [{ body }] };
		const existing = await tool.execute("r6", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
		assert.equal(existing.details.status, "existing");
		assert.equal(writes.length, 10);
		assert.equal(issueReads, 16);
	}

	prResponse = { isDraft: false, headRefOid: sha, headRefName: "issue-24", comments: [] };
	const nonDraft = await tool.execute("r7", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
	assert.equal(nonDraft.isError, true);
	assert.equal(writes.length, 10);

	prResponse = { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] };
	for (const result of [
		{ write: { code: 1, stdout: "", stderr: "permission denied" }, error: /permission denied/u },
		{ write: { code: 0, stdout: "not a URL", stderr: "" }, error: /no comment URL/u },
	]) {
		for (const outcome of ["found", "absent", "read-error"]) {
			writeResult = result.write;
			prResponses = [
				{ isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] },
				{ isDraft: true, headRefOid: sha, headRefName: "issue-24" },
				{
					comments: outcome === "found"
						? [{ body: `# First-readiness report 🎉\n\nHead: ${sha}\nElapsed: 4 minutes.` }]
						: [],
				},
			];
			reconciliationError = outcome === "read-error" ? new Error("distinct reconciliation failure") : null;
			reconciliationReads = 0;
			const writesBefore = writes.length;
			const resultValue = await tool.execute("r8", { issue: 24, pr: 25 }, undefined, undefined, { cwd: ROOT });
			if (outcome === "found") {
				assert.equal(resultValue.details.status, "existing");
				assert.equal(resultValue.details.head, sha);
				assert.equal(resultValue.details.timing, "Elapsed: 4 minutes.");
			} else {
				assert.equal(resultValue.isError, true);
				assert.match(resultValue.content[0].text, result.error);
				assert.doesNotMatch(resultValue.content[0].text, /distinct reconciliation failure/u);
			}
			assert.equal(writes.length, writesBefore + 1);
			assert.equal(reconciliationReads, 1);
		}
	}
});

check("overlapping first-readiness calls serialize by resolved repository and issue", async () => {
	const sha = "d".repeat(40);
	const url = "https://github.com/jmcvetta/daily-driver/pull/25";
	let comments = [];
	let commentReads = 0;
	let writes = 0;
	let releaseWrite;
	const heldWrite = new Promise(resolvePromise => { releaseWrite = resolvePromise; });
	const s = makeSession({}, {
		firstReadinessDependencies: {
			execFileSync(_command, args) {
				if (args[0] === "pr" && args.at(-1) === "url") return JSON.stringify({ url });
				assert.equal(args[args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				if (args[0] === "pr") {
					if (args.at(-1).split(",").includes("comments")) {
						commentReads++;
						return JSON.stringify({ isDraft: true, headRefOid: sha, headRefName: "issue-24", comments });
					}
					return JSON.stringify({ isDraft: true, headRefOid: sha, headRefName: "issue-24" });
				}
				return JSON.stringify({ comments: [] });
			},
			async runGitHubWrite(args) {
				writes++;
				assert.equal(args[args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				assert.equal(args[1], "comment");
				return heldWrite;
			},
		},
	});
	const tool = s.tools.get("daily_driver_first_readiness");
	const first = tool.execute("r1", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/one" });
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	const second = tool.execute("r2", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/two" });
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	assert.equal(writes, 1);
	comments = [{ body: `# First-readiness report 🎉\n\nHead: ${sha}` }];
	releaseWrite({ code: 0, stdout: "https://github.com/jmcvetta/daily-driver/pull/25#issuecomment-2", stderr: "" });
	const [published, existing] = await Promise.all([first, second]);
	assert.equal(published.details.status, "published");
	assert.equal(existing.details.status, "existing");
	assert.equal(writes, 1);
	assert.equal(commentReads, 2);
});

check("first-readiness queues do not serialize distinct repositories", async () => {
	const sha = "e".repeat(40);
	let releaseFirst;
	const firstWrite = new Promise(resolvePromise => { releaseFirst = resolvePromise; });
	const writes = [];
	const s = makeSession({}, {
		firstReadinessDependencies: {
			execFileSync(_command, args, options) {
				const repository = options.cwd === "/worktree/one" ? "first-owner/first-repo" : "second-owner/second-repo";
				if (args[0] === "pr" && args.at(-1) === "url") {
					const [owner, repo] = repository.split("/");
					return JSON.stringify({ url: `https://github.com/${owner}/${repo}/pull/25` });
				}
				assert.equal(args[args.indexOf("--repo") + 1], repository);
				if (args[0] === "pr") return JSON.stringify(args.at(-1).split(",").includes("comments")
					? { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] }
					: { isDraft: true, headRefOid: sha, headRefName: "issue-24" });
				return JSON.stringify({ comments: [] });
			},
			async runGitHubWrite(args, _input, ctx) {
				writes.push(args);
				assert.equal(args[args.indexOf("--repo") + 1], ctx.cwd === "/worktree/one" ? "first-owner/first-repo" : "second-owner/second-repo");
				if (ctx.cwd === "/worktree/one") return firstWrite;
				return { code: 0, stdout: "https://github.com/second-owner/second-repo/pull/25#issuecomment-3", stderr: "" };
			},
		},
	});
	const tool = s.tools.get("daily_driver_first_readiness");
	const first = tool.execute("r1", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/one" });
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	const second = await tool.execute("r2", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/two" });
	assert.equal(second.details.status, "published");
	assert.equal(writes.length, 2);
	releaseFirst({ code: 0, stdout: "https://github.com/first-owner/first-repo/pull/25#issuecomment-4", stderr: "" });
	assert.equal((await first).details.status, "published");
});

check("first-readiness queue continues after a rejected write", async () => {
	const sha = "f".repeat(40);
	const url = "https://github.com/jmcvetta/daily-driver/pull/25";
	let rejectFirstWrite;
	const heldWrite = new Promise((_resolvePromise, rejectPromise) => { rejectFirstWrite = rejectPromise; });
	let writes = 0;
	const s = makeSession({}, {
		firstReadinessDependencies: {
			execFileSync(_command, args) {
				if (args[0] === "pr" && args.at(-1) === "url") return JSON.stringify({ url });
				assert.equal(args[args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				if (args[0] === "pr") return JSON.stringify(args.at(-1).split(",").includes("comments")
					? { isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] }
					: { isDraft: true, headRefOid: sha, headRefName: "issue-24" });
				return JSON.stringify({ comments: [] });
			},
			async runGitHubWrite(args) {
				writes++;
				assert.equal(args[args.indexOf("--repo") + 1], "jmcvetta/daily-driver");
				return writes === 1 ? heldWrite : {
					code: 0, stdout: "https://github.com/jmcvetta/daily-driver/pull/25#issuecomment-5", stderr: "",
				};
			},
		},
	});
	const tool = s.tools.get("daily_driver_first_readiness");
	const first = tool.execute("r1", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/one" });
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	const second = tool.execute("r2", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/two" });
	await new Promise(resolvePromise => setImmediate(resolvePromise));
	rejectFirstWrite(new Error("write rejected"));
	assert.equal((await first).isError, true);
	assert.equal((await second).details.status, "published");
	assert.equal(writes, 2);
});

check("first-readiness rejects mismatched PR identities without writes", async () => { let writes = 0;
	const s = makeSession({}, {
		firstReadinessDependencies: {
			execFileSync(_command, args) {
				if (args[0] !== "pr" || args.at(-1) !== "url") throw new Error("unexpected read");
				return JSON.stringify({ url: "https://github.com/jmcvetta/daily-driver/pull/26" });
			},
			async runGitHubWrite() { writes++; return { code: 0, stdout: "https://example.test", stderr: "" }; },
		},
	});
	const tool = s.tools.get("daily_driver_first_readiness");
	const result = await tool.execute("r1", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/one" });
	assert.equal(result.isError, true);
	assert.match(result.content[0].text, /expected #25/u);
	assert.equal(writes, 0);
	const host = "github.enterprise.example/owner/repo";
	const sha = "9".repeat(40);
	const repositoryArguments = [];
	let pullRequestReads = 0;
	const enterpriseSession = makeSession({}, {
		firstReadinessDependencies: {
			execFileSync(_command, args) {
				const repository = args[args.indexOf("--repo") + 1];
				if (args.includes("--repo")) repositoryArguments.push(repository);
				if (args.includes("--repo")) assert.equal(repository, host);
				if (args[0] === "pr" && args.at(-1) === "url") {
					return JSON.stringify({ url: "https://github.enterprise.example/owner/repo/pull/25" });
				}
				if (args[0] === "pr") {
					pullRequestReads++;
					if (pullRequestReads === 1) return JSON.stringify({ isDraft: true, headRefOid: sha, headRefName: "issue-24", comments: [] });
					if (pullRequestReads === 2) return JSON.stringify({ isDraft: true, headRefOid: sha, headRefName: "issue-24" });
					return JSON.stringify({ comments: [] });
				}
				return JSON.stringify({ comments: [] });
			},
			async runGitHubWrite(args) {
				const repository = args[args.indexOf("--repo") + 1];
				if (args.includes("--repo")) repositoryArguments.push(repository);
				if (args.includes("--repo")) assert.equal(repository, host);
				return { code: 1, stdout: "", stderr: "permission denied" };
			},
		},
	});
	const enterpriseResult = await enterpriseSession.tools.get("daily_driver_first_readiness").execute("r-enterprise", { issue: 24, pr: 25 }, undefined, undefined, { cwd: "/worktree/enterprise" });
	assert.equal(enterpriseResult.isError, true);
	assert.match(enterpriseResult.content[0].text, /permission denied/u);
	assert.deepEqual(repositoryArguments, Array(5).fill(host));
});

// --- package.json omp wiring -------------------------------------------------
check("package.json wires the extension and is a module", () => {
	const pkg = JSON.parse(readFileSync(resolve(ROOT, "package.json"), "utf8"));
	assert.equal(pkg.name, "daily-driver");
	assert.equal(pkg.type, "module");
	assert.equal(pkg.private, true);
	assert.deepEqual(pkg.omp, { extensions: ["./extensions/daily-driver.js"] });
});

registerUndertakingRoutingChecks(check);
registerNotificationPolicyChecks(check, { makeSession });



await Promise.all(checks);
rmSync(worktrees.root, { recursive: true, force: true });
rmSync(staleWorktrees.root, { recursive: true, force: true });
rmSync(detachedPrimary.root, { recursive: true, force: true });
rmSync(fakeBin.root, { recursive: true, force: true });
rmSync(isolatedRmbRoot, { recursive: true, force: true });

console.log(results.join("\n"));
console.log("");
if (failures > 0) {
	console.error(`${failures} check(s) failed`);
	process.exit(1);
}
console.log(`all ${results.length} checks passed; Omp runtime adapter behaves as specified`);