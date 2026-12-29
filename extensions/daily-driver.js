/**
 * Omp runtime adapter for daily-driver.
 *
 * This is the Oh My Pi half of the daily-driver plugin. The common guards
 * correspond to `hooks/hooks.json`. The harnesses share the skills and marketplace catalog
 * (`.claude-plugin/marketplace.json`); there is no separate Omp catalog.
 *
 * Four jobs:
 *
 * 1. Block Omp's `ask` tool, the way Claude Code denies `AskUserQuestion`.
 *    The model is told not to retry and to ask the question in chat instead,
 *    putting the question, the options, and the recommendation in the reply.
 *    See `docs/notes/0009-deny-the-question-widget.md` for the reasoning on
 *    the Claude side; the same reason closes the Omp widget: on a phone it is
 *    harder to work with than prose, and the operator's answer is the same
 *    every time.
 *
 * 2. Block direct file mutations and the Git commands that rewrite a
 *    repository's primary working tree. Detached non-primary worktrees may
 *    be edited; the task-worktree workflow attaches a recoverable branch
 *    before committing. This guard is not a filesystem sandbox and does not
 *    contain arbitrary programs or other execution routes.
 *
 * 3. Provide runtime defaults for mechanical, routine, intermediate,
 *    complex, and frontier model roles without overwriting operator
 *    assignments or writing configuration.
 *
 * 4. Provide session-title, scheduled-reminder, and session-info tools that
 *    Omp's `ExtensionAPI` makes natural. `daily_driver_set_session_title`,
 *    `daily_driver_schedule` / `daily_driver_cancel_schedule`, and
 *    `daily_driver_get_session` is part of the runtime surface consumed by
 *    harness-portable skills.
 *
 * This file has no third-party dependencies: it runs as a plain `.js` module
 * under Omp, with no build step and no package install between this repo and
 * a user's `~/.omp`. Trigger maps stay in the factory closure.
 */

import { execFile, execFileSync } from "node:child_process";
import { promisify } from "node:util";
import { existsSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, relative, resolve } from "node:path";
import { prepareCommitMessage } from "./commit-message.mjs";
import { installModelClassDefaults } from "./role-default-helper.mjs";
import {
	createGitHubWriteRunner,
	GITHUB_WRITE_BLOCK_REASON,
	isGitHubBodyWrite,
	isGitHubCommentWrite,
	isGitHubReviewCreate,
} from "./github-write.mjs";
import { installNotificationPolicy } from "./notification-policy.mjs";
import { installUndertakingRouting } from "./undertaking-routing.mjs";
import installPrSupervisionInbox from "./pr-supervision-inbox.mjs";
import { installPrSupervisorTools, pullRequestIdentity } from "./pr-supervisor-tools.mjs";
import { installPrConflictTool } from "./pr-conflict-tools.mjs";
import { installWatchContinuations } from "./watch-continuation.mjs";
import { allowLegacyPr } from "./rmb.mjs";
import { createRmbAvailability } from "./rmb-install.mjs";
import { getModelInstructions } from "./model-instructions.mjs";

const execFileAsync = promisify(execFile);

/**
 * What the model is told when it calls Omp's `ask` tool. Mirrors the wording
 * of `hooks/ask-in-chat.py`'s REASON so the two harnesses deny the widget the
 * same way.
 */
export const ASK_BLOCK_REASON =
	"The ask tool is closed in this configuration. Calling it again will be " +
	"denied in the same way, so do not retry it.\n\n" +
	"Ask the same question in your chat reply instead. Write the question as " +
	"prose, give the options as a short list, and name the one you recommend " +
	"and why. The user answers in chat.\n\n" +
	"Check first whether the question needs asking at all. The " +
	"`judgement-call` skill's gate settles most of these — where the correct, " +
	"implementation way already picks the answer, make the call, say in one line " +
	"which way it went, and carry on. This adapter governs how a question that " +
	"survives that gate is put, not whether it is worth putting.";

/**
 * What the model is told when it makes the session's first issue comment or
 * first dispatch before the session is titled. Mirrors the wording of
 * `hooks/title-gate.py`'s REASON so the two harnesses deny the call the same
 * way. The form, the budget and the shortening stay `session-title`'s.
 */
export const TITLE_BLOCK_REASON =
	"This call is shut until the session is titled. A retry is denied the " +
	"same way, so do not retry it.\n\n" +
	"Set the title first. `daily_driver_get_session` answers this session's " +
	"current name; `daily_driver_set_session_title({ title })` sets it from a " +
	"direct tool call. A shell command takes one quoted plain title, " +
	"`daily_driver_set_session_title '#52 Rotate the token'`, and JSON only " +
	"through its `-j`/`--json` argument; a JSON argument object as the " +
	"positional argument is rejected.\n\n" +
	"The title takes one of two forms:\n\n" +
	"    #{number} {shortened issue title}\n" +
	"    ⛵ EPIC #{number} {shortened epic title}\n\n" +
	"The first is for a session working on an issue. The second is for the " +
	"session an epic is run from. The `session-title` skill owns the budget " +
	"and the shortening.\n\n" +
	"Once the title is set, the call you were denied succeeds.";

/**
 * `session-title`'s two forms, as patterns. A second copy of that skill's
 * forms, so `scripts/check-omp-extension.mjs` asserts on both by example and
 * a form change turns the repository red rather than silently splitting.
 */
const TITLE_FORMS = [/^#\d+ \S/u, /^⛵ EPIC #\d+ \S/u];

/** What a Git command that rewrites a protected worktree is told. */
export const WORKTREE_BLOCK_REASON =
	"Git commands that rewrite the primary checkout's working tree are " +
	"blocked, including commands that reach it through Git's repository " +
	"selectors. Do not retry the command there. Invoke the `task-worktree` " +
	"skill, establish or attach the task's feature branch in its dedicated " +
	"worktree, and repeat the command there.";

/** What a mutation whose repository could not be located is told. */
export const UNANCHORED_PATH_BLOCK_REASON =
	"This operation could not be placed in a repository, so it cannot be " +
	"checked against the task worktree boundary. It is refused rather than " +
	"allowed unchecked: a relative path arrived with no working directory to " +
	"read it against. Repeat the operation with an absolute path, or from a " +
	"working directory, rooted in the task worktree.";

/** What a command the guard could not read is told. */
export const UNREADABLE_COMMAND_BLOCK_REASON =
	"This command could not be classified safely for primary-checkout " +
	"protection. Opaque executables, eval and shell input are allowed in a verified " +
	"non-primary task worktree, not in the primary or an unknown directory. " +
	"Start a finite Bash call with a literal `cd -- '/absolute/task-worktree' && (...)`, " +
	"or set the task-worktree cwd if the adapter supports that field. " +
	"Keep Git repository selectors literal and shell syntax complete so recognized " +
	"primary rewrites remain checked.";

/** What a mutation is told when Git itself could not be consulted. */
export const GIT_UNAVAILABLE_BLOCK_REASON =
	"Git could not be consulted, so this operation cannot be checked against " +
	"the task worktree boundary. It is refused rather than allowed unchecked. " +
	"Either `git` is missing from PATH, the repository query timed out, or " +
	"Git refused the query \u2014 a `safe.directory` ownership refusal and a " +
	"version too old for an option the guard uses are both that. Do not retry " +
	"it blind: tell the user, so the cause is fixed before repository work " +
	"continues.";

/**
 * Git was never consulted: `git` is missing from PATH, or a query was killed
 * by the timeout. Distinct from Git answering "not a repository", which is an
 * answer the guard can act on.
 */
class GitUnavailableError extends Error {
	/** @param {string} message Why Git could not be consulted. */
	constructor(message) {
		super(message);
		this.name = "GitUnavailableError";
	}
}

/**
 * A command whose executed commands the guard could not enumerate: an
 * executable that expands, a string run by `eval`, an unterminated quote. It
 * is the inversion's error — the guard refuses what it cannot read, rather
 * than allowing what it did not recognize as dangerous.
 */
class UnreadableCommandError extends Error {
	/** @param {string} message Why the command could not be read. */
	constructor(message) {
		super(message);
		this.name = "UnreadableCommandError";
	}
}

/**
 * A path the guard cannot place in any repository: a relative path with no
 * working directory to read it against. Distinct from a path Git places
 * outside every worktree, which is an answer the guard can act on.
 */
class UnanchoredPathError extends Error {
	/** @param {string} message Which operation could not be placed. */
	constructor(message) {
		super(message);
		this.name = "UnanchoredPathError";
	}
}

/**
 * The customType namespacing scheduled reminders. Omp delivers a reminder as
 * a custom message via `pi.sendMessage`; a distinct namespaced customType is
 * what keeps `daily-driver` reminders identifiable and separate from
 * user/assistant turns.
 */
export const REMINDER_CUSTOM_TYPE = "daily-driver.reminder";

/**
 * Git's own "there is no working tree here" answers, as they reach stderr:
 * the path is in no repository at all, or it is in one that has no working
 * tree — a bare repository, or a path inside `.git`. Both are answers the
 * guard can act on, and both mean the path is not a task worktree.
 *
 * Every other non-zero exit is Git failing to answer rather than answering —
 * a `safe.directory` refusal, an option an older Git does not know, a corrupt
 * repository — and those must not be read as an answer.
 *
 * The match is on English because `gitEnvironment` pins the locale to `C` for
 * the call; a translated Git would otherwise slip past it.
 */
const NOT_A_WORKTREE =
	/^(?:fatal|error): (?:not a git repository\b|this operation must be run in a work tree\b)/imu;

/**
 * The environment Git is consulted in: the session's own, with the locale
 * pinned so `NOT_A_WORKTREE` reads a message Git wrote in English. `LC_ALL`
 * settles every category; `LANGUAGE` is cleared because gettext consults it
 * ahead of `LC_ALL` whenever the locale is not `C`, and an inherited value is
 * one fewer thing to reason about.
 */
function gitEnvironment() {
	return { ...process.env, LC_ALL: "C", LANGUAGE: "" };
}

/**
 * Return command output, or null where Git answers that `cwd` is in no
 * working tree. The guard must fail open outside Git: ordinary files and
 * synthetic tool devices are not task worktrees. Only `NOT_A_WORKTREE` is
 * read as an answer; every other failure — Git missing, a timeout, a
 * `safe.directory` refusal, an unknown option — means Git never answered,
 * which is a `GitUnavailableError` so the caller can fail closed instead of
 * mistaking an unconsulted guard for a path outside Git.
 */
function gitOutput(cwd, ...args) {
	try {
		return execFileSync("git", ["-C", cwd, ...args], {
			encoding: "utf8",
			stdio: ["ignore", "pipe", "pipe"],
			timeout: 3000,
			env: gitEnvironment(),
		}).trim();
	} catch (err) {
		const stderr = typeof err?.stderr === "string" ? err.stderr : "";
		if (typeof err?.status === "number" && NOT_A_WORKTREE.test(stderr)) {
			return null;
		}
		const detail = gitFailureDetail(err, stderr);
		throw new GitUnavailableError(
			`git ${args.join(" ")} in ${cwd} could not be run: ${detail}`,
		);
	}
}

/** Say why Git did not answer, in the terms an operator can act on. */
function gitFailureDetail(err, stderr) {
	if (err?.code === "ENOENT") return "git is not on PATH";
	const message = stderr.trim().split("\n", 1)[0];
	if (typeof err?.status === "number") {
		return message === ""
			? `it exited ${err.status} without explaining why`
			: `it exited ${err.status}: ${message}`;
	}
	return `${err?.code ?? err}`;
}

/**
 * Read one config value, or null where Git says the key is not set.
 *
 * `gitOutput` reads Git's answer about a worktree, where the only non-zero
 * exit that is an answer is "not a git repository". `git config --get` has
 * another: it exits 1 with nothing on stderr when the key is simply absent,
 * which is the ordinary case for a subcommand that is not an alias. Every
 * other failure is Git declining to answer, and stays a `GitUnavailableError`
 * so the caller fails closed.
 */
function gitConfigValue(cwd, args) {
	try {
		return execFileSync("git", ["-C", cwd, ...args], {
			encoding: "utf8",
			stdio: ["ignore", "pipe", "pipe"],
			timeout: 3000,
			env: gitEnvironment(),
		}).trim();
	} catch (err) {
		const stderr = typeof err?.stderr === "string" ? err.stderr : "";
		if (err?.status === 1 && stderr.trim() === "") return null;
		throw new GitUnavailableError(
			`git ${args.join(" ")} in ${cwd} could not be run: ${gitFailureDetail(err, stderr)}`,
		);
	}
}

/** Find and canonicalize the nearest existing directory for a Git lookup. */
function existingDirectory(path) {
	let candidate = path;
	try {
		if (existsSync(candidate)) {
			const canonical = realpathSync(candidate);
			return statSync(canonical).isDirectory()
				? canonical
				: dirname(canonical);
		}
	} catch {
		candidate = dirname(candidate);
	}

	while (!existsSync(candidate)) {
		const parent = dirname(candidate);
		if (parent === candidate) return null;
		candidate = parent;
	}
	try {
		return realpathSync(candidate);
	} catch {
		return null;
	}
}

/** Parse `git worktree list --porcelain -z` into ordered worktree records. */
function worktreeRecords(listing) {
	const records = [];
	let record = null;
	for (const field of listing?.split("\0") ?? []) {
		if (field.startsWith("worktree ")) {
			if (record) records.push(record);
			record = { root: field.slice("worktree ".length), branch: "" };
		} else if (record && field.startsWith("branch ")) {
			record.branch = field.slice("branch ".length);
		}
	}
	if (record) records.push(record);
	return records;
}

/** True where `path` is an existing directory, following symlinks. */
function isDirectory(path) {
	try {
		return statSync(path).isDirectory();
	} catch {
		return false;
	}
}

/** Canonicalize one path. Null where it cannot be resolved. */
function resolvedPath(path) {
	try {
		return realpathSync(path);
	} catch {
		return null;
	}
}

/** Resolve a target through existing symlinked parents when it does not exist. */
function resolvedTargetPath(path) {
	const canonical = resolvedPath(path);
	if (canonical !== null) return canonical;
	let ancestor = dirname(path);
	while (!existsSync(ancestor)) {
		const parent = dirname(ancestor);
		if (parent === ancestor) return path;
		ancestor = parent;
	}
	try {
		return resolve(realpathSync(ancestor), relative(ancestor, path));
	} catch {
		return path;
	}
}

/**
 * Build guard state for one root from an ordered worktree listing. A stale
 * record — a worktree deleted but not pruned — is skipped rather than fatal,
 * so one such entry cannot abort classification for every path.
 */
function stateForWorktree(records, currentRoot) {
	if (records.length === 0 || !currentRoot) return null;
	const normalizedRoot = resolvedPath(currentRoot);
	const primaryRoot = resolvedPath(records[0].root);
	if (!normalizedRoot || !primaryRoot) return null;
	const current = records.find(
		(record) => resolvedPath(record.root) === normalizedRoot,
	);
	if (!current) return null;
	return { root: normalizedRoot, primaryRoot, branch: current.branch };
}

/**
 * Anchor one tool-supplied path to the tool's working directory. Omp's
 * JavaScript tools prefix `~/` with HOME before resolving the path; a relative
 * path without a usable working directory remains unplaceable.
 */
function anchoredPath(cwd, path) {
	if (isAbsolute(path)) return path;
	if (path.startsWith("~/")) return resolve(homedir() + path.slice(1));
	return typeof cwd === "string" && cwd.length > 0 ? resolve(cwd, path) : null;
}

/**
 * Resolve one path against a Git working directory that may itself be
 * unknown. An absolute path needs no base; a relative one without a base
 * cannot be placed, and null says so.
 */
function resolveAgainst(base, value) {
	if (isAbsolute(value)) return resolve(value);
	return base === null ? null : resolve(base, value);
}

/**
 * Describe the worktree containing one local path. Native edit paths join
 * the remainder after `~/` to HOME; an absolute remainder replaces HOME.
 * Null means the path is not in a Git worktree.
 */
function worktreeState(path, cwd, nativeEdit = false, lookups) {
	if (
		typeof path !== "string" ||
		path.length === 0 ||
		/^[a-z][a-z0-9+.-]*:\/\//iu.test(path)
	) {
		return null;
	}

	const target =
		nativeEdit && path.startsWith("~/")
			? resolve(homedir(), path.slice(2))
			: anchoredPath(cwd, path);
	// An unplaceable path is refused rather than allowed unchecked, the way an
	// unanswerable Git query is.
	if (target === null) {
		throw new UnanchoredPathError(
			`the relative path ${path} arrived with no working directory`,
		);
	}
	const anchor = existingDirectory(target);
	if (!anchor) return null;
	let root;
	if (lookups?.roots.has(anchor)) {
		root = lookups.roots.get(anchor);
	} else {
		root = gitOutput(anchor, "rev-parse", "--show-toplevel");
		if (root && lookups) lookups.roots.set(anchor, root);
	}
	if (!root) return null;
	let records;
	if (lookups?.worktrees.has(root)) {
		records = lookups.worktrees.get(root);
	} else {
		const listing = gitOutput(root, "worktree", "list", "--porcelain", "-z");
		if (listing === null) return null;
		records = worktreeRecords(listing);
		if (lookups) lookups.worktrees.set(root, records);
	}
	const state = stateForWorktree(records, root);
	return state ? { ...state, target: resolvedTargetPath(target) } : null;
}

/** Describe the worktree whose HEAD is selected by an explicit Git directory. */
function worktreeStateFromGitDir(gitDir, cwd) {
	const absoluteGitDir = gitOutput(
		cwd,
		`--git-dir=${gitDir}`,
		"rev-parse",
		"--absolute-git-dir",
	);
	if (!absoluteGitDir) return null;
	const listing = gitOutput(
		cwd,
		`--git-dir=${absoluteGitDir}`,
		"worktree",
		"list",
		"--porcelain",
		"-z",
	);
	const records = worktreeRecords(listing);
	let selectedRoot = null;
	try {
		const selectedGitDir = realpathSync(absoluteGitDir);
		for (const record of records) {
			// A worktree deleted but not pruned is skipped, not fatal: Git cannot
			// be asked about a directory that is gone, and one stale record must
			// not block every mutation until `git worktree prune` runs. The test
			// is "is a directory" rather than "exists", because a file left at a
			// removed worktree's path fails the same query the same way.
			if (!isDirectory(record.root)) continue;
			const recordGitDir = gitOutput(
				record.root,
				"rev-parse",
				"--absolute-git-dir",
			);
			if (recordGitDir && realpathSync(recordGitDir) === selectedGitDir) {
				selectedRoot = record.root;
				break;
			}
		}
	} catch (err) {
		if (err instanceof GitUnavailableError) throw err;
		return null;
	}
	return stateForWorktree(records, selectedRoot);
}

/** Remove the quoting accepted around paths in textual edit formats. */
function normalizeEditPath(path) {
	const trimmed = path.trim();
	if (trimmed.length < 2) return trimmed;
	const quote = trimmed[0];
	return (quote === '"' || quote === "'") && trimmed.at(-1) === quote
		? trimmed.slice(1, -1)
		: trimmed;
}

/** Paths encoded inside active Omp or legacy textual edit payloads. */
function textualEditPaths(input) {
	if (typeof input !== "string") return [];
	const lines = input.replace(/^\uFEFF/u, "").split(/\r?\n/u);
	// Omp skips blank preamble rows, optionally including a begin marker.
	// In this mode legacy-looking find and replacement rows are content.
	let first = 0;
	while (first < lines.length && !lines[first].trim()) first++;
	if (lines[first] === "@@:begin") {
		first++;
		while (first < lines.length && !lines[first].trim()) first++;
	}
	if (/^@@:open /u.test(lines[first] ?? "")) {
		return lines.flatMap((line) => {
			const header = /^@@:open (.*)$/u.exec(line);
			if (!header) return [];
			const raw = header[1].trim();
			if (raw.startsWith('"')) {
				try {
					const path = JSON.parse(raw);
					return typeof path === "string" && path.length > 0 ? [path] : [];
				} catch {
					return [];
				}
			}
			return raw && !/(?:^|\s)all$/iu.test(raw) ? [raw] : [];
		});
	}
	const paths = [];
	let hashlineSection = false;
	for (const rawLine of lines) {
		const hashline = /^\[(.+)#[0-9a-f]{4}\]$/iu.exec(rawLine);
		if (hashline) {
			paths.push(normalizeEditPath(hashline[1]));
			hashlineSection = true;
			continue;
		}
		const applyPatch = /^\*\*\* (?:Add|Delete|Update) File: (.+)$/u.exec(rawLine);
		if (applyPatch) {
			paths.push(normalizeEditPath(applyPatch[1]));
			hashlineSection = false;
			continue;
		}
		const applyPatchMove = /^\*\*\* Move to: (.+)$/u.exec(rawLine);
		if (applyPatchMove) {
			paths.push(normalizeEditPath(applyPatchMove[1]));
			continue;
		}
		const sloppy = /^<SM:EDIT\s+path=(?:"([^"]+)"|'([^']+)')(?:\s+all)?>$/u.exec(
			rawLine,
		);
		if (sloppy) {
			paths.push(sloppy[1] ?? sloppy[2]);
			hashlineSection = false;
			continue;
		}
		if (hashlineSection) {
			const move = /^MV\s+(.+)$/u.exec(rawLine.trim());
			if (move) paths.push(normalizeEditPath(move[1]));
		}
	}
	return paths.filter((path) => path.length > 0);
}

/**
 * File targets a mutating tool call may change. The caller retains whether a
 * target came from the tool cwd because no explicit path could be parsed.
 */
function mutationTargets(event, cwd) {
	if (event.toolName !== "write" && event.toolName !== "edit") return [];

	const paths = [];
	for (const key of ["path", "file_path", "_path"]) {
		if (typeof event.input?.[key] === "string") paths.push(event.input[key]);
	}
	if (Array.isArray(event.input?.paths)) {
		paths.push(...event.input.paths.filter((path) => typeof path === "string"));
	}
	if (Array.isArray(event.input?.edits)) {
		for (const edit of event.input.edits) {
			if (!edit || typeof edit !== "object") continue;
			for (const key of ["path", "rename", "move"]) {
				if (typeof edit[key] === "string") paths.push(edit[key]);
			}
		}
	}
	for (const key of ["input", "_input"]) {
		paths.push(...textualEditPaths(event.input?.[key]));
	}
	// A malformed or future edit format has no trustworthy target metadata.
	// Its only safe anchor is the tool's working directory. Where even that is
	// missing, the mutation cannot be placed in any repository, so it is
	// refused rather than allowed unchecked — the same answer an unplaceable
	// relative path gets.
	if (paths.length > 0) {
		return [...new Set(paths)].map((path) => ({ path, cwdFallback: false }));
	}
	if (typeof cwd === "string" && cwd.length > 0) {
		return [{ path: cwd, cwdFallback: true }];
	}
	throw new UnanchoredPathError(
		`a ${event.toolName} names no path, and there is no working directory`,
	);
}

/**
 * Advance past the here-document bodies owed by one command line. Returns the
 * index of the first character after the last body, so the caller resumes
 * tokenizing the next command rather than the text being written.
 *
 * A delimiter whose line never arrives means the operator was not a
 * here-document after all. The start index is returned in that case, so the
 * remaining lines are scanned as commands rather than swallowed as a body.
 */
function skipHeredocBodies(command, start, heredocs) {
	let position = start;
	for (const { delimiter, stripTabs } of heredocs) {
		let terminated = false;
		while (position < command.length) {
			const newline = command.indexOf("\n", position);
			const end = newline < 0 ? command.length : newline;
			const line = command.slice(position, end);
			position = Math.min(end + 1, command.length);
			if ((stripTabs ? line.replace(/^\t+/u, "") : line) === delimiter) {
				terminated = true;
				break;
			}
		}
		if (!terminated) return start;
	}
	return position;
}

/**
 * True where `(` at `index` opens a function definition's empty parameter
 * list — `name ()` or `function name ()` — rather than a subshell. What
 * follows such a header is a body that is stored, not run.
 */
function opensFunctionDefinition(words, wordStarted, command, index) {
	const count = words.length + (wordStarted ? 1 : 0);
	if (count !== 1 && !(count === 2 && words[0].text === "function")) {
		return false;
	}
	return /^\s*\)/u.test(command.slice(index + 1, index + 64));
}

/**
 * Keywords that introduce a command rather than being one. Stripping them
 * leaves the command they govern visible: without this, `if git switch master`
 * reads as a call to `if` and the branch move behind it is never examined.
 */
const CONTROL_KEYWORDS = new Set([
	"!",
	"case",
	"do",
	"done",
	"elif",
	"else",
	"esac",
	"fi",
	"if",
	"select",
	"then",
	"time",
	"until",
	"while",
]);

/**
 * One word of a command, and whether its text is the whole story. A word is
 * literal when nothing in it expands: no `$`, no backtick, no glob, no leading
 * `~`. Only a literal word may be read as a path, an executable name, or a Git
 * subcommand; anything else is opaque. Primary/unknown-directory invocations
 * stay conservative, while verified feature worktrees may run opaque programs.
 */
function shellWord(text, literal, redirection = false) {
	return { text, literal, redirection };
}

/**
 * Split a literal shell command into executable segments.
 *
 * The recognizer's contract is that it either enumerates every command the
 * shell will run, or says it could not. Command substitutions, arithmetic,
 * process substitutions and subshells are all parenthesized, so they are all
 * emitted as groups and their contents tokenized like any other command: a
 * `cd` inside one is seen, and stops applying where the group closes. Nothing
 * is treated as opaque text, because opaque text is where a command hides.
 *
 * A segment carries the words of one command and the separator that ended it.
 * A group emits a wordless `open` or `close` marker instead, which is how a
 * caller tracking the working directory learns where a `cd` stops applying.
 *
 * Returns the segments, the names of any functions defined along the way, and
 * `unreadable`: a reason string where the scan could not be completed, which
 * the caller must treat as a refusal rather than as an empty command.
 */
function shellSegments(command) {
	const segments = [];
	const functions = [];
	let words = [];
	let word = "";
	let wordStarted = false;
	let wordLiteral = true;
	let wordRedirection = false;
	let quote = null;
	let backtick = false;
	let heredocWord = false;
	let heredocStripTabs = false;
	let awaitingHeredocDelimiter = false;
	const pendingHeredocs = [];
	// A `{` that follows a function header opens a body that is stored rather
	// than run. The stack remembers which open brace is such a body, so the
	// matching `}` closes the right one. An unclosed body leaves the stack
	// short, which needs no handling: bash rejects it as a syntax error, so
	// nothing in it runs.
	let pendingFunctionBody = false;
	const braceStack = [];
	// What each open paren opened. Arithmetic holds no commands, so the caller
	// must not read its words as one.
	const groupKinds = [];
	// A substitution may open inside a double-quoted string — `"$(…)"` — and the
	// string resumes where it closes. The quote in force is stacked with the
	// group so the text after the `)` is still read as quoted.
	const quoteStack = [];
	// The word a substitution opened inside, set aside until it closes.
	const wordStateStack = [];
	let depth = 0;

	const finishWord = () => {
		if (!wordStarted) return;
		if (awaitingHeredocDelimiter) {
			pendingHeredocs.push({ delimiter: word, stripTabs: heredocStripTabs });
			awaitingHeredocDelimiter = false;
		} else if (heredocWord) {
			// The operator may carry a file descriptor: `2<<EOF` names EOF too.
			const rest = word.slice(word.indexOf("<<") + 2);
			heredocStripTabs = rest.startsWith("-");
			const delimiter = heredocStripTabs ? rest.slice(1) : rest;
			if (delimiter.length > 0) {
				pendingHeredocs.push({ delimiter, stripTabs: heredocStripTabs });
			} else {
				// `<< EOF`: the delimiter is the next word.
				awaitingHeredocDelimiter = true;
			}
		}
		heredocWord = false;
		words.push(shellWord(word, wordLiteral, wordRedirection));
		word = "";
		wordStarted = false;
		wordLiteral = true;
		wordRedirection = false;
	};
	const openGroup = (kind, separator, inWord = wordStarted) => {
		// A substitution is a word of the command carrying it — `git -C "$(…)"
		// switch` — never the end of that command. Ending it here would split
		// `git -C` away from `switch` and leave both halves unrecognizable, so
		// the enclosing word is set aside and resumed when the group closes,
		// whether or not any of it had been typed yet. Only a `(` standing where
		// a command starts is a subshell, and that one does end the command
		// before it.
		if (inWord) {
			wordStateStack.push({ words, word, wordLiteral, wordRedirection });
			words = [];
			word = "";
			wordStarted = false;
			wordLiteral = true;
			wordRedirection = false;
		} else {
			finishSegment(separator);
			wordStateStack.push(null);
		}
		segments.push({
			words: [],
			separator: null,
			group: "open",
			arithmetic: kind === "arithmetic",
		});
		groupKinds.push(kind);
		quoteStack.push(quote);
		quote = null;
		depth += kind === "arithmetic" ? 2 : 1;
	};
	const closeGroup = (separator) => {
		finishSegment(separator);
		segments.push({ words: [], separator: null, group: "close" });
		const kind = groupKinds.pop();
		quote = quoteStack.length > 0 ? quoteStack.pop() : null;
		depth -= kind === "arithmetic" ? 2 : 1;
		const enclosing = wordStateStack.pop();
		if (enclosing) {
			words = enclosing.words;
			word = enclosing.word;
			wordRedirection = enclosing.wordRedirection;
			wordStarted = true;
			// Whatever the substitution produced, the word is no longer the
			// guard's to read.
			wordLiteral = false;
		} else {
			wordLiteral = true;
		}
	};
	const finishSegment = (separator) => {
		finishWord();
		// `{` and `}` group commands; neither is part of the command itself. A
		// brace group holding a function body is emitted as a group instead, so a
		// `cd` stored in it never moves the shell that defines the function.
		const closers = [];
		while (words[0]?.text === "{") {
			words.shift();
			const storedBody = pendingFunctionBody;
			pendingFunctionBody = false;
			braceStack.push(storedBody);
			if (storedBody) {
				segments.push({ words: [], separator: null, group: "open" });
			}
		}
		while (words.at(-1)?.text === "}") {
			words.pop();
			if (braceStack.pop()) {
				closers.push({ words: [], separator: null, group: "close" });
			}
		}
		while (words[0]?.literal && CONTROL_KEYWORDS.has(words[0].text)) {
			words.shift();
		}
		if (words.length > 0) segments.push({ words, separator });
		segments.push(...closers);
		words = [];
	};

	for (let index = 0; index < command.length; index++) {
		const char = command[index];
		if (quote === "'") {
			if (char === "'") quote = null;
			else word += char;
			wordStarted = true;
			continue;
		}
		if (char === "\\") {
			const next = command[index + 1];
			if (next !== undefined) {
				// A backslash-newline is a line continuation: it joins the lines
				// and contributes no character to the word.
				if (next !== "\n") {
					word += next;
					wordStarted = true;
				}
				index++;
			}
			continue;
		}
		if (quote === '"') {
			if (char === "$" && command[index + 1] === "(") {
				// A substitution inside a quoted string is still a substitution:
				// leaving it as word text is how `"$(git switch …)"` walked past
				// the guard while the backtick spelling of it did not.
				wordLiteral = false;
				const arithmetic = command[index + 2] === "(";
				openGroup(arithmetic ? "arithmetic" : "command", "(");
				index += arithmetic ? 2 : 1;
				continue;
			}
			if (char === '"') quote = null;
			else if (char === "$" || char === "`") wordLiteral = false;
			if (char !== '"' && char !== "`") word += char;
			wordStarted = true;
			if (char !== "`") continue;
		} else if (char === "'" || char === '"') {
			quote = char;
			wordStarted = true;
			continue;
		}
		if (char === "`") {
			// A backtick substitution runs commands in a subshell, exactly as
			// `$(…)` does. It is emitted as a group so its `cd` cannot leak out.
			if (backtick) closeGroup(null);
			// A backtick opens a word even where none has been typed: after
			// `git -C ` the word is empty, and treating that as a command
			// boundary hid the `switch` that followed the closing backtick.
			else openGroup("command", null, true);
			backtick = !backtick;
			continue;
		}
		if (char === "#" && !wordStarted) {
			while (index + 1 < command.length && command[index + 1] !== "\n") index++;
			continue;
		}
		if (/\s/u.test(char)) {
			if (char !== "\n") {
				finishWord();
				continue;
			}
			finishSegment("\n");
			if (pendingHeredocs.length > 0) {
				// The body is data being written, not commands to recognize.
				index = skipHeredocBodies(command, index + 1, pendingHeredocs) - 1;
				pendingHeredocs.length = 0;
			}
			continue;
		}
		if (char === "(" && command[index + 1] === "(") {
			// `((…))` evaluates arithmetic and `$((…))` expands it. Neither runs
			// the words inside as a command, but either may hold a `$(…)` that
			// does, so the span is tokenized like any other group and marked as
			// arithmetic for the caller.
			openGroup("arithmetic", "(");
			index++;
			continue;
		}
		if (
			char === ")" &&
			command[index + 1] === ")" &&
			groupKinds.at(-1) === "arithmetic"
		) {
			closeGroup(")");
			index++;
			continue;
		}
		if (char === "(" || char === ")") {
			if (
				char === "(" &&
				opensFunctionDefinition(words, wordStarted, command, index)
			) {
				pendingFunctionBody = true;
				// The name is the word the header just ended on, which may still
				// be the one being accumulated.
				if (wordStarted) {
					if (wordLiteral) functions.push(word);
				} else if (words.at(-1)?.literal) {
					functions.push(words.at(-1).text);
				}
				// A definition header is not a call to the function it names.
				// Emitting it as one would make every definition look like an
				// invocation of its own body.
				words = [];
				word = "";
				wordStarted = false;
				wordLiteral = true;
			} else if (char === "(") {
				// Any other `(` opens something that runs in a subshell of its
				// own — a command substitution, arithmetic, a process
				// substitution, a plain subshell, or a function body written as
				// one. None of them is a stored brace body.
				pendingFunctionBody = false;
			}
			if (char === "(") {
				// A plain `(` inside arithmetic groups the expression; it does
				// not open a command. Only `$(` and a backtick substitution run
				// commands there. The nested group must stay arithmetic at every
				// depth, or its `<<` reads as a here-document and swallows the
				// commands that follow the arithmetic.
				const nestedArithmetic = groupKinds.at(-1) === "arithmetic" &&
					command[index - 1] !== "$";
				openGroup(nestedArithmetic ? "arithmetic" : "command", char);
			} else {
				closeGroup(char);
			}
			continue;
		}
		if (
			(char === "<" || char === ">" || (char === "&" && command[index + 1] === ">")) &&
			command[index + 1] !== "(" &&
			// Within `((…))`, `<`, `>` and `<<` are comparisons and shifts. Read
			// as redirections, a shift operand becomes a here-document delimiter
			// and can swallow the commands that follow it.
			groupKinds.at(-1) !== "arithmetic"
		) {
			// Operators are separate shell tokens even without spaces. Preserve
			// quoted lookalikes and distinguish a descriptor from a quoted number.
			if (!/^\d*$/u.test(word) || command.slice(index - word.length, index) !== word) {
				finishWord();
			}
			const operator = command.slice(index).match(/^(?:&>>?|<<<|<<-|<<|>>|<>|[<>]&|>\||[<>])/u)[0];
			word += operator;
			wordStarted = true;
			wordRedirection = true;
			heredocWord = /^\d*<<-?$/u.test(word);
			finishWord();
			index += operator.length - 1;
			continue;
		}
		if (char === ";" || char === "&" || char === "|") {
			const doubled = command[index + 1] === char;
			finishSegment(doubled ? char + char : char);
			if (doubled) index++;
			continue;
		}
		if (char === "$" || char === "*" || char === "?") wordLiteral = false;
		if (char === "~" && !wordStarted) wordLiteral = false;
		word += char;
		wordStarted = true;
	}
	finishSegment(null);

	let unreadable = null;
	if (quote !== null || quoteStack.some((held) => held !== null)) {
		unreadable = "a quote is never closed";
	}
	else if (backtick) unreadable = "a backtick substitution is never closed";
	else if (depth > 0) unreadable = "a parenthesis is never closed";
	return { segments, functions, unreadable };
}

function isEnvironmentAssignment(word) {
	return /^[A-Za-z_][A-Za-z0-9_]*=/u.test(word.text);
}

/**
 * Every position where a literal `git` executable could stand in one command's
 * words.
 *
 * The search is positional rather than a list of known wrappers, so `xargs git
 * switch`, `timeout 5 git switch` and `sudo -u x git switch` are all found
 * without the guard having to have met the wrapper before. A word it cannot
 * read does not stop the scan: `env -u NOPE* git switch` runs git whatever the
 * unreadable word turns out to be. Nor does an earlier `git` that turns out to
 * be an argument — `find . -name git -exec git -C <primary> switch \\;` runs the
 * second one, so each candidate is read in turn.
 */
function gitWordIndices(words) {
	const found = [];
	for (let index = 0; index < words.length; index++) {
		if (words[index].literal && basename(words[index].text) === "git") {
			found.push(index);
		}
	}
	return found;
}

/**
 * Read one environment assignment that precedes the Git executable. A shell
 * exports the last assignment of a name, so the scan runs right to left. A
 * non-literal value is reported as such, because a selector whose value the
 * guard cannot read must not be resolved as if it were a path.
 */
function environmentValue(words, end, name) {
	const prefix = `${name}=`;
	for (let index = end - 1; index >= 0; index--) {
		if (words[index].text.startsWith(prefix)) {
			return words[index].literal
				? words[index].text.slice(prefix.length)
				: UNREADABLE;
		}
	}
	return null;
}

/** A selector whose value the guard cannot read. Distinct from absent. */
const UNREADABLE = Symbol("unreadable");

/**
 * Resolve one path selector against the Git working directory. Null stays
 * null; an unreadable selector and a relative selector with no working
 * directory to read it against both resolve to null, which the caller treats
 * as a repository it could not place.
 */
function selectedPath(gitCwd, value) {
	if (value === null) return null;
	if (value === UNREADABLE) return UNREADABLE;
	return resolveAgainst(gitCwd, value);
}

/**
 * Config names that can rename a subcommand: an alias directly, and an
 * include that can carry one in another file.
 */
const RENAMES_SUBCOMMANDS = /^(alias\.|include\.path|includeIf\.)/iu;

/**
 * True where one `-c`/`--config-env` setting may rename the subcommand that
 * follows it.
 *
 * A literal setting is read: `git -c core.pager=less log` names `core.pager`,
 * which renames nothing. Anything else is not read at all, because a word's
 * text is not the word Git will see — the tokenizer pulls a substitution out
 * of it, so `"$(echo alias.q)=switch"` arrives here as `=switch` and any test
 * on that text answers about a name that was never there. That is the hole
 * the first attempt at this left open, and inspecting the text more closely
 * would not have closed it.
 *
 * Refusing an unreadable setting costs little, because it is not refused
 * everywhere: the caller marks the invocation as a working-tree rewrite and
 * the ordinary placement decides. `git -c core.pager="$PAGER" log` runs in a
 * task worktree and outside Git; in the primary checkout it is refused, which
 * is where the guard is meant to be an obstacle.
 */
function mayRenameSubcommand(word) {
	if (!word.literal) return true;
	return RENAMES_SUBCOMMANDS.test(word.text.split("=")[0]);
}

/**
 * Environment variables that hand Git a whole config file, which can hold any
 * setting at all — an alias among them. `GIT_CONFIG_PARAMETERS` is Git's own
 * internal channel and is read the same way.
 */
const CONFIG_FILE_ENVIRONMENT = new Set([
	"GIT_CONFIG",
	"GIT_CONFIG_GLOBAL",
	"GIT_CONFIG_PARAMETERS",
	"GIT_CONFIG_SYSTEM",
]);

/**
 * True where an environment assignment before the Git executable may rename
 * the subcommand.
 *
 * `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.q GIT_CONFIG_VALUE_0=switch`
 * defines an alias exactly as `-c alias.q=switch` does, and a config file
 * named in the environment can hold one too. The count itself renames
 * nothing; the keys are read the way an inline setting's name is, so
 * `GIT_CONFIG_KEY_0=core.pager` is still read past.
 */
function environmentMayRename(words, end) {
	for (let index = 0; index < end; index++) {
		const word = words[index];
		if (!isEnvironmentAssignment(word)) continue;
		const name = word.text.slice(0, word.text.indexOf("="));
		if (CONFIG_FILE_ENVIRONMENT.has(name)) return true;
		if (!/^GIT_CONFIG_KEY_\d+$/u.test(name)) continue;
		if (mayRenameSubcommand({
			text: word.text.slice(name.length + 1),
			literal: word.literal,
		})) {
			return true;
		}
	}
	return false;
}

/**
 * The config setting one word carries, in any of the four spellings Git takes
 * it in — `-c x=y`, `-cx=y`, `--config-env x=y`, `--config-env=x=y` — or null
 * where the word carries none. `consumed` says how many further words the
 * spelling took.
 */
function configSetting(word, literal, words, index) {
	if (["-c", "--config-env"].includes(word)) {
		const next = words[index + 1];
		return next === undefined ? null : { word: next, consumed: 1 };
	}
	if (word.startsWith("--config-env=")) {
		return {
			word: { text: word.slice("--config-env=".length), literal },
			consumed: 0,
		};
	}
	if (word.startsWith("-c") && word.length > 2 && !word.startsWith("-c=")) {
		return { word: { text: word.slice(2), literal }, consumed: 0 };
	}
	return null;
}

/** An invocation whose subcommand the guard could not read. */
function unreadableInvocation(
	gitCwd,
	gitDir,
	workTree,
	environmentGitDir,
	environmentWorkTree,
) {
	return {
		subcommand: UNREADABLE,
		unreadable: true,
		args: [],
		cwd: gitCwd,
		gitDir: selectedPath(gitCwd, gitDir ?? environmentGitDir),
		workTree: selectedPath(gitCwd, workTree ?? environmentWorkTree),
	};
}

/**
 * Resolve one Git invocation's subcommand and repository selectors, reading
 * the subcommand word as it stands. `gitInvocation` is what callers want: it
 * resolves a subcommand that turns out to be a configured alias as well.
 */
function parseGitInvocation(words, shellCwd, start) {
	let index = start;
	let gitCwd = shellCwd;
	// `-C` sets the directory every other path selector is read against: a
	// relative --git-dir, --work-tree, GIT_DIR or GIT_WORK_TREE resolves
	// against the directory `-C` establishes, whatever the word order. So each
	// selector is captured raw here and resolved once, after the loop. A flag
	// overrides the matching environment variable.
	const environmentGitDir = environmentValue(words, index, "GIT_DIR");
	const environmentWorkTree = environmentValue(words, index, "GIT_WORK_TREE");
	let gitDir = null;
	let workTree = null;
	// Set by a `-c`/`--config-env` setting, or by config carried in the
	// environment, that may rename the subcommand — so the word read as the
	// subcommand below may be an alias for a guarded one.
	let mayRename = environmentMayRename(words, index);
	index++;
	for (; index < words.length; index++) {
		const { text: word, literal } = words[index];
		const value = (raw, isLiteral) => (isLiteral ? raw : UNREADABLE);
		if (word === "-C" && words[index + 1] !== undefined) {
			const next = words[++index];
			gitCwd = next.literal ? resolveAgainst(gitCwd, next.text) : null;
			continue;
		}
		if (word.startsWith("-C") && word.length > 2) {
			gitCwd = literal ? resolveAgainst(gitCwd, word.slice(2)) : null;
			continue;
		}
		if (word === "--work-tree" && words[index + 1] !== undefined) {
			const next = words[++index];
			workTree = value(next.text, next.literal);
			continue;
		}
		if (word.startsWith("--work-tree=")) {
			workTree = value(word.slice("--work-tree=".length), literal);
			continue;
		}
		if (word === "--git-dir" && words[index + 1] !== undefined) {
			const next = words[++index];
			gitDir = value(next.text, next.literal);
			continue;
		}
		if (word.startsWith("--git-dir=")) {
			gitDir = value(word.slice("--git-dir=".length), literal);
			continue;
		}
		// An alias renames a subcommand, so a command that sets one on its own
		// line carries a subcommand this recognizer cannot read: `git -c
		// alias.q=switch q` is `git switch`. Every spelling of the two flags
		// that carry a setting is read for that, attached and separate alike.
		const setting = configSetting(word, literal, words, index);
		if (setting !== null) {
			index += setting.consumed;
			if (mayRenameSubcommand(setting.word)) mayRename = true;
			continue;
		}
		if (["--exec-path", "--namespace"].includes(word)) {
			index++;
			continue;
		}
		if (!literal) {
			// It could be an option, and `-C <primary>` is an option. Whether
			// this word is a flag or the subcommand cannot be told apart, so
			// neither is assumed.
			return unreadableInvocation(gitCwd, gitDir, workTree, environmentGitDir, environmentWorkTree);
		}
		if (word.startsWith("-")) continue;
		return {
			subcommand: word,
			unreadable: false,
			mayRename,
			args: words.slice(index + 1),
			cwd: gitCwd,
			gitDir: selectedPath(gitCwd, gitDir ?? environmentGitDir),
			workTree: selectedPath(gitCwd, workTree ?? environmentWorkTree),
		};
	}
	// `git` with no subcommand at all moves nothing.
	return null;
}

/**
 * How many alias expansions the resolver follows before it gives up. An alias
 * may name another alias, and Git expands the chain; a chain longer than this
 * is a loop or an abuse, and is refused rather than followed.
 */
const ALIAS_EXPANSION_LIMIT = 10;

/**
 * True where the recognizer already places this subcommand, in either set.
 *
 * It is also the word that can never be an alias: Git ignores an alias that
 * hides an existing command, so a guarded word always means the command it
 * names. Asking Git about one would cost a lookup to learn nothing.
 */
function recognizedSubcommand(word) {
	return REWRITES_ALWAYS.has(word) || REWRITE_FORM.has(word);
}

/**
 * The configured expansion of one alias, or null where the word names none.
 *
 * The lookup runs where Git would read the config: in the invocation's own
 * directory, and under its `--git-dir` where it selects one, because a
 * selected repository's config is the config the alias comes from. An absent
 * key is `gitConfigValue`'s null; a Git that declines to answer is a
 * `GitUnavailableError` from that same reader, so the guard does not fail
 * open on a config read it never got. A config read Git cannot answer at
 * all is a `GitUnavailableError` from `gitOutput`, not an absent alias: the
 * guard must not fail open on a Git it could not consult.
 *
 * One `git config` lookup was measured at about 3ms in a container running
 * this repository, and it is spent once per unrecognized subcommand — `git
 * status`, `git log`, `git diff` — rather than on every Git word. That is the
 * price of reading `git co` as the `git checkout` it is.
 *
 * A directory that does not exist is no alias: Git would fail to start there,
 * so the command the guard is reading rewrites nothing.
 */
function aliasExpansion(cwd, gitDir, word) {
	const anchor = existingDirectory(cwd ?? gitDir);
	if (anchor === null) return null;
	const selectors = gitDir === null ? [] : [`--git-dir=${gitDir}`];
	return gitConfigValue(anchor, [...selectors, "config", "--get", `alias.${word}`]);
}

/**
 * Split an alias expansion into words the way Git does, or null where the
 * guard cannot read it.
 *
 * Null covers the two unreadable cases: a `!` expansion, which Git hands to a
 * shell rather than to itself, and an unbalanced quote, which Git rejects
 * outright. Everything else is plain text from the config file, so every word
 * it yields is literal — Git performs no expansion of its own on it.
 */
function splitAliasExpansion(text) {
	if (text.startsWith("!")) return null;
	const words = [];
	let word = "";
	let started = false;
	let quote = null;
	for (let index = 0; index < text.length; index++) {
		const character = text[index];
		if (quote === null && /\s/u.test(character)) {
			if (started) words.push(word);
			word = "";
			started = false;
			continue;
		}
		started = true;
		if (character === "\\" && quote !== "'") {
			if (++index >= text.length) return null;
			word += text[index];
			continue;
		}
		if (quote === null && (character === "'" || character === '"')) {
			quote = character;
			continue;
		}
		if (character === quote) {
			quote = null;
			continue;
		}
		word += character;
	}
	if (quote !== null) return null;
	if (started) words.push(word);
	return words;
}

/**
 * An invocation whose subcommand may stand for a guarded one, marked the way
 * an unreadable `-c` setting is: the word decides nothing, so the ordinary
 * placement decides instead. Refusing it everywhere would deny `git lg` in a
 * task worktree, where the guard has no business refusing anything.
 */
function renamingInvocation(invocation) {
	return { ...invocation, mayRename: true };
}

/**
 * Resolve one Git invocation, reading a subcommand that is a configured alias
 * as the command it expands to.
 *
 * An alias makes the subcommand word arbitrary, so matching the literal word
 * leaves every guarded command a spelling that walks through unseen: `git co
 * master` is `git checkout master` to Git and an unrecognized word to a guard
 * that only reads the word. The expansion is re-parsed as a whole invocation
 * rather than read for its first word, because it can carry options of its
 * own — `alias.co = -C /elsewhere checkout` selects another repository, and
 * `alias.x = -c alias.y=switch y` renames again.
 *
 * Two cases cannot be resolved and are marked as renaming rather than
 * answered: an expansion Git hands to a shell, and a chain longer than the
 * limit. A third has no lookup to make at all — an invocation whose own
 * directory expanded, and a shell whose directory the walker lost — and the
 * fallback is the directory the tool was called in, which is the repository
 * whose config the aliases almost certainly come from. With no directory
 * anywhere the word stands unresolved: the guard cannot place such a command
 * either way, and a rewrite it does recognize is already refused as
 * unanchored.
 */
function gitInvocation(words, shellCwd, start, toolCwd) {
	let invocation = parseGitInvocation(words, shellCwd, start);
	for (let expansions = 0; ; expansions++) {
		if (invocation === null || invocation.unreadable || invocation.mayRename) {
			return invocation;
		}
		if (recognizedSubcommand(invocation.subcommand)) return invocation;
		// A `--git-dir` whose value expands selects a config the guard cannot
		// read. The lookup falls back to the directory it can reach, which is
		// where the aliases almost certainly are; refusing instead would deny
		// `git --git-dir="$X" status` everywhere, and a rewrite the guard does
		// recognize is already refused for that selector alone.
		//
		// The trade is one shape: an alias defined only in the repository an
		// expanding selector names is missed, because the fallback directory's
		// config does not hold it. Refusing every command carrying such a
		// selector would close it, and would cost every `git --git-dir="$X"
		// status` on the machine. The guard is an obstacle to a model moving
		// the primary checkout by accident, and that shape needs a variable
		// selector and a repository-local alias together.
		const lookupGitDir =
			invocation.gitDir === UNREADABLE ? null : invocation.gitDir;
		const lookupCwd = invocation.cwd ?? toolCwd ?? null;
		if (lookupCwd === null && lookupGitDir === null) return invocation;
		if (expansions >= ALIAS_EXPANSION_LIMIT) return renamingInvocation(invocation);
		const expansion = aliasExpansion(
			lookupCwd,
			lookupGitDir,
			invocation.subcommand,
		);
		if (expansion === null) return invocation;
		const expanded = splitAliasExpansion(expansion);
		if (expanded === null) return renamingInvocation(invocation);
		const next = parseGitInvocation(
			[
				shellWord("git", true),
				...expanded.map((text) => shellWord(text, true)),
				...invocation.args,
			],
			invocation.cwd,
			0,
		);
		// The expansion is read against the invocation's own directory, which
		// may be unknown; the lookup directory stands in for the config, never
		// for the place the command runs.
		// An alias of options alone — `alias.p = -p` — runs no subcommand, so
		// it moves nothing, and an expansion that selects no repository leaves
		// the selectors the original invocation carried in force.
		if (next === null) return null;
		invocation = {
			...next,
			gitDir: next.gitDir ?? invocation.gitDir,
			workTree: next.workTree ?? invocation.workTree,
		};
	}
}

/**
 * Git subcommands that rewrite tracked files in the primary working tree in
 * every form they take, so no argument reading places them.
 *
 * The test is whether the command rewrites tracked files in the working tree,
 * not whether it moves HEAD: that is what puts `merge` and `rebase` here
 * beside `switch`, and what #289 recorded after the first guard recognized
 * only the two commands #269 named. `git merge --quit` and `git rebase --quit`
 * do leave the working tree alone, and are denied with the rest: an
 * exhaustively enumerated harmless form nobody runs buys a reader two more
 * branches to check.
 */
const REWRITES_ALWAYS = new Set([
	"am",
	"cherry-pick",
	"merge",
	"pull",
	"rebase",
	"revert",
	"switch",
]);

/**
 * Forms of `checkout` and `switch` that overwrite the working tree instead of
 * attaching it: the force spellings, and `--detach`, which is the opposite of
 * the attach the exemption exists for.
 */
const ATTACH_OVERWRITES = new Set([
	"--detach",
	"--discard-changes",
	"--force",
	"-f",
]);

/**
 * True where this invocation attaches a branch in place, the sole mutation
 * the worktree guard permits inside a detached primary checkout.
 *
 * The test is on the form, not on the subcommand: `git checkout -- a.txt` and
 * `git switch --discard-changes master` are a `checkout` and a `switch` that
 * attach nothing and destroy the checkout's uncommitted work, so exempting
 * them would reopen inside a detached primary exactly the inconsistency #289
 * closed in an attached one.
 *
 * `switch` never takes a pathspec, so any non-forcing form of it attaches.
 * `checkout` does, and a bare operand is a branch name or a path with nothing
 * in the text to tell them apart — so only the explicit branch-creating forms
 * qualify, and `git checkout master` inside a detached primary is refused in
 * favour of the `git switch master` that says the same thing unambiguously.
 */
function attachesBranch(invocation) {
	const { subcommand, args } = invocation;
	if (subcommand !== "switch" && subcommand !== "checkout") return false;
	if (args.some((arg) => !arg.literal)) return false;
	const words = args.map((arg) => arg.text);
	if (
		words.some(
			(word) =>
				ATTACH_OVERWRITES.has(word) ||
				(shortBundle(word) && word.includes("f")),
		)
	) {
		return false;
	}
	if (subcommand === "switch") return true;
	return words.includes("-b") || words.includes("-B");
}

/**
 * One command's option words, ending where `--` ends them. After the
 * separator every word is an operand, whatever it starts with, so a file
 * called `-hard` is never read as `--hard`'s neighbour.
 */
function optionWords(args) {
	const options = [];
	for (const arg of args) {
		if (arg === "--") break;
		if (arg.startsWith("-") && arg !== "-") options.push(arg);
	}
	return options;
}

/** A bundle of single-letter options, which `-SW` and `-fd` both are. */
function shortBundle(option) {
	return /^-[A-Za-z]+$/u.test(option);
}

/**
 * `git reset` touches the working tree in `--hard`, `--merge` and `--keep`,
 * and only there. The safe forms are enumerated rather than the destructive
 * ones, so a form this guard has never met — a new mode, a misread bundle —
 * lands on the destructive side.
 */
const RESET_KEEPS_WORKTREE = new Set([
	"--mixed",
	"--patch",
	"--quiet",
	"--soft",
	"-p",
	"-q",
]);

function resetRewrites(args) {
	return !optionWords(args).every((option) =>
		RESET_KEEPS_WORKTREE.has(option),
	);
}

/**
 * `git restore` writes the working tree unless `--staged` is given alone:
 * `--staged --worktree` writes both. Those two flags decide it between them,
 * so an option the guard has not met cannot change the answer and is not made
 * to.
 */
function restoreRewrites(args) {
	let staged = false;
	let worktree = false;
	for (const option of optionWords(args)) {
		if (option === "--staged") staged = true;
		else if (option === "--worktree") worktree = true;
		else if (shortBundle(option)) {
			if (option.includes("S")) staged = true;
			if (option.includes("W")) worktree = true;
		}
	}
	return !staged || worktree;
}

/** `git apply` forms that inspect the patch or the index and write no file. */
const APPLY_READS_ONLY = new Set([
	"--check",
	"--numstat",
	"--stat",
	"--summary",
]);

function applyRewrites(args) {
	const options = optionWords(args);
	if (options.some((option) => APPLY_READS_ONLY.has(option))) return false;
	// `--cached` applies to the index alone; `--index` applies to both, and
	// Git refuses the two together.
	return !(options.includes("--cached") && !options.includes("--index"));
}

/**
 * `git clean` deletes untracked files rather than rewriting tracked ones, so
 * it fails the letter of the test above and meets its reason exactly: it
 * destroys uncommitted work in the checkout this guard exists to protect.
 * `-n` and `--dry-run` only report.
 */
function cleanRewrites(args) {
	return !optionWords(args).some(
		(option) =>
			option === "--dry-run" || (shortBundle(option) && option.includes("n")),
	);
}

/**
 * `git checkout` with any operand at all writes the working tree: a branch
 * name moves HEAD and the files with it, and a pathspec overwrites the files
 * named. The pathspec form was allowed until #289, which is the boundary that
 * issue called inconsistent — `git checkout -- a.txt` is `git restore a.txt`
 * spelled the old way, and denying one while allowing the other says nothing
 * a reader can act on. Bare `git checkout` reports and changes nothing.
 */
function checkoutRewrites(args) {
	return args.length > 0;
}

/**
 * `git rm` deletes tracked files from the working tree and `git mv` renames
 * them in place. Both are everyday porcelain, and both spend the user's
 * uncommitted work. `--cached` keeps `rm` to the index; `-n` and `--dry-run`
 * report and write nothing.
 */
function reportsOnly(args) {
	return optionWords(args).some(
		(option) =>
			option === "--dry-run" || (shortBundle(option) && option.includes("n")),
	);
}

function rmRewrites(args) {
	return !(optionWords(args).includes("--cached") || reportsOnly(args));
}

function mvRewrites(args) {
	return !reportsOnly(args);
}

/**
 * A subcommand-shaped command: the first operand names the verb, and the
 * verbs that leave the working tree alone are the ones enumerated. A verb the
 * guard has never met, and a command with no verb at all, are destructive.
 */
function verbRewrites(readOnly) {
	return (args) => {
		for (const arg of args) {
			if (arg === "--") continue;
			if (arg.startsWith("-") && arg !== "-") continue;
			return !readOnly.has(arg);
		}
		return true;
	};
}

/**
 * The `git stash` verbs that leave the working tree alone. Everything else
 * writes it — `pop` and `apply` restore files, `push` and `save` remove them,
 * `branch` checks one out, and a bare `git stash` is `push`.
 */
const STASH_READS_ONLY = new Set([
	"clear",
	"create",
	"drop",
	"list",
	"show",
	"store",
]);

/**
 * `git bisect start`, `good`, `bad`, `run`, `reset`, `replay` and `skip` all
 * check a commit out; the reporting verbs do not.
 */
const BISECT_READS_ONLY = new Set(["log", "terms", "view", "visualize"]);

/** `git sparse-checkout set` and friends add and remove working-tree files. */
const SPARSE_CHECKOUT_READS_ONLY = new Set(["list"]);

/**
 * `git submodule update`, `deinit` and `foreach` all write working trees
 * nested inside this one. `init` and the reporting verbs write config or
 * nothing.
 */
const SUBMODULE_READS_ONLY = new Set(["init", "status", "summary"]);

/** Subcommands destructive in one form and harmless in another. */
const REWRITE_FORM = new Map([
	["apply", applyRewrites],
	["bisect", verbRewrites(BISECT_READS_ONLY)],
	["checkout", checkoutRewrites],
	["clean", cleanRewrites],
	["mv", mvRewrites],
	["reset", resetRewrites],
	["restore", restoreRewrites],
	["rm", rmRewrites],
	["sparse-checkout", verbRewrites(SPARSE_CHECKOUT_READS_ONLY)],
	["stash", verbRewrites(STASH_READS_ONLY)],
	["submodule", verbRewrites(SUBMODULE_READS_ONLY)],
]);

/**
 * True where this Git invocation would rewrite the working tree it runs in.
 *
 * The recognizer fails closed twice over: a subcommand it could not read is
 * destructive, and so is a recognized subcommand carrying a word it could not
 * read — `git reset "$mode"` may be `--hard`. A subcommand outside both sets
 * is not a guess that it is safe: it is the statement that no form of it
 * writes the working tree, which is why each one is enumerated from the
 * manual rather than assumed.
 */
function rewritesWorkingTree(invocation) {
	if (invocation.subcommand === UNREADABLE) return true;
	// A setting the guard could not read, or an alias it could not resolve,
	// may have renamed a guarded subcommand into the word it just read, so
	// the word decides nothing.
	if (invocation.mayRename) return true;
	if (REWRITES_ALWAYS.has(invocation.subcommand)) return true;
	const form = REWRITE_FORM.get(invocation.subcommand);
	if (form === undefined) return false;
	if (invocation.args.some((arg) => !arg.literal)) return true;
	return form(invocation.args.map((arg) => arg.text));
}

/**
 * True where a working-tree rewrite would change a guarded primary checkout.
 * An attached primary is always guarded. A detached primary is exempt in one
 * case only: a command that attaches a branch, operating from inside it.
 * The worktree guard permits attaching a branch in place, so denying that
 * attach would leave the model no safe way out. Reaching a detached primary
 * from another worktree is not that attach, and neither is a `git
 * reset --hard`, a `git checkout -- a.txt` or a `git switch
 * --discard-changes` run inside one: the exemption is for the attach, so
 * `attachesBranch` decides it on the invocation's form rather than on its
 * subcommand.
 */
function movesGuardedPrimary(state, shellCwd, attaches) {
	if (state === null || state.root !== state.primaryRoot) return false;
	if (state.branch.length > 0) return true;
	if (!attaches) return true;
	const from = worktreeState(".", shellCwd);
	return from === null || from.root !== state.primaryRoot;
}

/**
 * Commands that run a string the guard has not read. Where the string is one
 * literal word it is tokenized like any other command; where it is not, the
 * guard has no way to know what runs.
 */
const STRING_INTERPRETERS = new Set(["bash", "dash", "eval", "ksh", "sh", "zsh"]);

/** Commands that move the shell itself somewhere the guard cannot follow. */
const DIRECTORY_UNKNOWNS = new Set([".", "popd", "source"]);

/**
 * Where a `cd` or `pushd` leaves the shell. Returns the resolved directory, or
 * null where the guard cannot know it: an argument that expands, no argument
 * at all (`$HOME`), `cd -` (the previous directory), or any form not
 * recognized. A stale directory is what lets a later branch move look safe, so
 * every unrecognized form answers "unknown" rather than "unchanged".
 */
function directoryAfterChange(base, words) {
	const operands = [];
	for (const word of words.slice(1)) {
		if (word.text === "--") continue;
		if (word.literal && /^-[LPe@]+$/u.test(word.text)) continue;
		operands.push(word);
	}
	if (operands.length !== 1) return null;
	const [target] = operands;
	if (!target.literal || target.text === "-") return null;
	const moved = resolveAgainst(base, target.text);
	// A `cd` into something that is not a directory fails, and the shell stays
	// where it was — but reading it as unchanged is the stale answer #272's
	// note rules out, and reading it as moved places every later command in a
	// directory the shell never entered. Unknown is the answer that holds
	// whichever way the `cd` went.
	//
	// Both sides of the test are canonical, because `existingDirectory` walks
	// up and canonicalizes: comparing it against the uncanonical path would
	// call every symlinked directory nonexistent, and a symlinked worktrees
	// root is an ordinary thing to have.
	if (moved === null || existingDirectory(moved) !== resolvedPath(moved)) {
		return null;
	}
	return moved;
}

/**
 * A recognized primary working-tree rewrite or unclassifiable targeted Git
 * operation. Verified feature worktrees may run opaque programs, but literal
 * and later Git operations are still inspected. This is a targeted
 * ordinary-accident backstop, not a filesystem boundary.
 */
function rewritesPrimaryWorkingTree(event, cwd, parseShell) {
	if (event.toolName !== "bash" || typeof event.input?.command !== "string") {
		return false;
	}

	// A relative tool cwd is relative to the session's directory, never to the
	// directory this Node process happens to run in. It is null where there is
	// no session directory to read it against: a command that rewrites no
	// working tree still passes, and one that rewrites a working tree is
	// refused below, because the repository it would change cannot be
	// identified.
	const toolCwd = anchoredPath(
		cwd,
		typeof event.input.cwd === "string" ? event.input.cwd : ".",
	);
	return walkShellCommand(event.input.command, toolCwd, parseShell);
}

const SHELL_FLAGS_WITHOUT_ARGUMENTS = new Set("BCEHPTefhiklmnptuvxs".split(""));

/** Classify shell options and locate the script or command-string operand. */
function shellInvocation(name, operands, redirectedInput = false) {
	if (name === "eval") {
		if (operands.length !== 1 || !operands[0].literal) {
			throw new UnreadableCommandError("eval needs one literal command string");
		}
		return { command: operands[0] };
	}

	let position = 0;
	let commandMode = false;
	let stdinMode = false;
	while (position < operands.length) {
		const operand = operands[position];
		if (!operand.literal) {
			throw new UnreadableCommandError(
				commandMode
					? "a shell -c needs a literal command string"
					: "a shell option or script operand expands",
			);
		}
		const option = operand.text;
		if (option === "--") {
			position++;
			break;
		}
		if (option === "-") {
			throw new UnreadableCommandError("a shell reads commands from stdin");
		}
		if (!option.startsWith("-") || option === "") break;
		if (option.startsWith("--")) {
			throw new UnreadableCommandError("a shell uses an unclassified option");
		}
		for (const flag of option.slice(1)) {
			if (flag === "c") {
				commandMode = true;
				continue;
			}
			if (flag === "s") stdinMode = true;
			if (flag === "o") {
				position++;
				if (position >= operands.length || !operands[position].literal) {
					throw new UnreadableCommandError("a shell option needs a literal argument");
				}
				break;
			}
			if (!SHELL_FLAGS_WITHOUT_ARGUMENTS.has(flag)) {
				throw new UnreadableCommandError("a shell uses an unclassified option");
			}
		}
		position++;
	}

	if (commandMode) {
		const command = operands[position];
		if (!command?.literal) {
			throw new UnreadableCommandError("a shell -c needs a literal command string");
		}
		return { command };
	}
	const file = operands[position];
	if (stdinMode || file?.text === "-") {
		throw new UnreadableCommandError("a shell reads commands from stdin");
	}
	if (!file?.literal) {
		throw new UnreadableCommandError(
			file ? "a shell script operand expands" : redirectedInput
				? "a shell reads commands from redirected input"
				: "a shell reads commands from stdin",
		);
	}
	return { file };
}

/** Remove redirection operators and targets, not quoted lookalikes or commands. */
function executionWords(words) {
	const result = [];
	for (let index = 0; index < words.length; index++) {
		const word = words[index];
		if (!word.redirection) {
			result.push(word);
		} else {
			index++;
		}
	}
	return result;
}

// These wrappers execute one operand. Each option contract keeps option values
// (including interpreter names) out of executable positions. Unknown forms stay
// opaque rather than guessing which later word is the program.
const EXECUTION_WRAPPERS = new Map([
	["builtin", { flags: "", values: "" }],
	["command", { flags: "p", values: "", reports: "vV" }],
	["exec", { flags: "cl", values: "a" }],
	["env", {
		flags: "iv", values: "uCaS",
		longFlags: ["ignore-environment", "debug", "null", "list-signal-handling"],
		longValues: ["unset", "chdir", "argv0", "split-string", "env0-from"],
	}],
	["timeout", {
		flags: "v", values: "sk", skip: 1,
		longFlags: ["preserve-status", "foreground", "verbose"],
		longValues: ["signal", "kill-after"],
	}],
	["nohup", { flags: "", values: "" }],
	["nice", { flags: "", values: "n", longValues: ["adjustment"] }],
	["setsid", { flags: "cfw", values: "", longFlags: ["ctty", "fork", "wait"] }],
	["sudo", {
		flags: "AbEHnPS", values: "CDghpRrtTuU", optionalLongValues: ["preserve-env"],
		longFlags: ["askpass", "background", "set-home", "stdin", "non-interactive",
			"preserve-groups"],
		longValues: ["close-from", "chdir", "group", "host", "prompt", "chroot",
			"role", "type", "command-timeout", "user", "other-user"],
	}],
	["xargs", {
		flags: "0prtx", values: "adEILnPs", optionalValues: "eil",
		longFlags: ["null", "interactive", "no-run-if-empty", "verbose", "exit"],
		optionalLongValues: ["eof", "replace", "max-lines"],
		longValues: ["arg-file", "delimiter",
			"max-args", "max-procs", "max-chars", "process-slot-var"],
	}],
]);

/** Locate an interpreter only at the command or a supported wrapper's operand. */
function shellExecution(words, cwd) {
	let position = 0;
	let replacement = null;
	let inProcess = true;
	const unreadable = (reason) => {
		const error = new UnreadableCommandError(reason);
		error.executionCwd = cwd;
		error.changesShellDirectory = inProcess;
		throw error;
	};
	while (position < words.length) {
		while (isEnvironmentAssignment(words[position] ?? { text: "" })) position++;
		const executable = words[position++];
		if (executable === undefined) return null;
		if (!executable.literal || (replacement !== null && executable.text.includes(replacement))) {
			unreadable("a command names an executable that expands");
		}
		const name = basename(executable.text);
		if (STRING_INTERPRETERS.has(name)) {
			const operands = words.slice(position).map((word) =>
				replacement !== null && word.text.includes(replacement)
					? { ...word, literal: false }
					: word,
			);
			return { name, operands, cwd, inProcess };
		}
		const wrapper = EXECUTION_WRAPPERS.get(name);
		if (wrapper === undefined) return null;
		if (name !== "command" && name !== "builtin") inProcess = false;
		while (position < words.length) {
			const option = words[position];
			if (!option.literal || (replacement !== null && option.text.includes(replacement))) {
				unreadable("a wrapper option or executable expands");
			}
			const text = option.text;
			if (text === "--") {
				position++;
				break;
			}
			if (name === "env" && text === "-") {
				position++;
				continue;
			}
			if (!text.startsWith("-") || text === "-") break;
			position++;
			if (name === "nice" && /^-\d+$/u.test(text)) continue;
			if (text === "--help" || text === "--version") return null;
			const options = text.startsWith("--")
				? [text.slice(2).split("=")[0]]
				: [...text.slice(1)];
			for (const flag of options) {
				const long = text.startsWith("--");
				if (!long && wrapper.reports?.includes(flag)) return null;
				const optionalValue = long
					? wrapper.optionalLongValues?.includes(flag)
					: wrapper.optionalValues?.includes(flag);
				const takesValue = optionalValue || (long
					? wrapper.longValues?.includes(flag)
					: wrapper.values.includes(flag));
				if (!takesValue) {
					if (long ? wrapper.longFlags?.includes(flag) : wrapper.flags.includes(flag)) continue;
					unreadable("a wrapper uses an unclassified option");
				}
				const attached = long
					? text.indexOf("=") + 1
					: text.indexOf(flag) + 1;
				const value = attached > (long ? 0 : 1) && (long || attached < text.length)
					? { text: text.slice(attached), literal: option.literal }
					: optionalValue
						? { text: flag === "i" || flag === "replace" ? "{}" : "", literal: true }
						: words[position++];
				if (!value) unreadable("a wrapper option needs an argument");
				if (name === "env" && (flag === "S" || flag === "split-string" || flag === "env0-from")) {
					unreadable("a wrapper constructs its command from input");
				}
				// `env -C`/`--chdir` and `sudo -D`/`--chdir` place the child.
				// `sudo -C` is close-from: its value names no directory.
				const changesDirectory =
					(name === "env" && (flag === "C" || flag === "chdir")) ||
					(name === "sudo" && (flag === "D" || flag === "chdir"));
				if (changesDirectory) {
					cwd = value.literal ? resolveAgainst(cwd, value.text) : null;
				}
				if (name === "sudo" && ["R", "chroot"].includes(flag)) cwd = null;
				if (name === "xargs" && ["I", "i", "replace"].includes(flag)) {
					if (!value.literal || value.text === "") {
						unreadable("a wrapper replacement token expands");
					}
					replacement = value.text;
				}
				break;
			}
		}
		position += wrapper.skip ?? 0;
	}
	return null;
}

/** Permit opaque programs only from a verified non-primary worktree. */
function permitsOpaqueShell(cwd) {
	if (cwd === null) return false;
	const state = worktreeState(".", cwd);
	return state !== null && state.root !== state.primaryRoot;
}

/** Create a lazy exact-text shell parse cache for one tool call. */
function createShellParseLookup() {
	const parsed = new Map();
	return (command) => {
		if (!parsed.has(command)) parsed.set(command, shellSegments(command));
		return parsed.get(command);
	};
}

/** Walk one command's segments, tracking the shell's working directory. */
function walkShellCommand(command, toolCwd, parseShell) {
	const { segments, functions, unreadable } = parseShell(command);
	if (unreadable !== null) {
		throw new UnreadableCommandError(unreadable);
	}
	const defined = new Set(functions);
	let shellCwd = toolCwd;
	const shellCwdStack = [];
	// Words inside `$((…))` are arithmetic, not a command. Reading them as one
	// would refuse `$(( $n + 1 ))` for naming an executable that expands.
	const arithmeticStack = [];

	// The separator that ended the previous command, which is what says whether
	// the next one runs at all.
	let previousSeparator = null;

	for (const segment of segments) {
		if (segment.group === "open") {
			shellCwdStack.push(shellCwd);
			arithmeticStack.push(segment.arithmetic === true);
			previousSeparator = null;
			continue;
		}
		if (segment.group === "close") {
			// A `cd` inside a subshell stops applying when the subshell ends.
			if (shellCwdStack.length > 0) shellCwd = shellCwdStack.pop();
			arithmeticStack.pop();
			previousSeparator = null;
			continue;
		}
		const enteredAfter = previousSeparator;
		previousSeparator = segment.separator;
		if (arithmeticStack.at(-1) === true) continue;

		// The executable, once any leading environment assignments are past.
		const words = executionWords(segment.words);
		let position = 0;
		while (
			position < words.length &&
			isEnvironmentAssignment(words[position])
		) {
			position++;
		}
		const executable = words[position];
		if (executable === undefined) continue;
		if (!executable.literal && !permitsOpaqueShell(shellCwd)) {
			throw new UnreadableCommandError(
				"a command names an executable that expands",
			);
		}

		const name = basename(executable.text);

		// A literal link command takes pathnames, not executable operands.
		// Substitutions and later commands remain separate segments in this walk.
		// A shell function named ln does not establish that operand contract.
		if (name === "ln" && !defined.has(name)) continue;

		for (const start of gitWordIndices(words)) {
			const invocation = gitInvocation(words, shellCwd, start, toolCwd);
			if (invocation === null || !rewritesWorkingTree(invocation)) continue;
			if (invocation.unreadable) {
				throw new UnreadableCommandError(
					"a git invocation carries an option the guard cannot read",
				);
			}
			if (invocation.cwd === null) {
				throw new UnanchoredPathError(
					"a working-tree rewrite arrived with no working directory to place it in",
				);
			}
			if (invocation.gitDir === UNREADABLE || invocation.workTree === UNREADABLE) {
				throw new UnreadableCommandError(
					"a working-tree rewrite selects its repository with a value that expands",
				);
			}
			const gitDirState = invocation.gitDir
				? worktreeStateFromGitDir(invocation.gitDir, invocation.cwd)
				: null;
			// A Git directory that resolves to no repository must not skip the
			// cwd check. Skipping it lets an unresolvable selector fail open.
			const repositoryState = gitDirState ?? worktreeState(".", invocation.cwd);
			const attaches = attachesBranch(invocation);
			if (movesGuardedPrimary(repositoryState, shellCwd, attaches)) return true;
			if (invocation.workTree) {
				// Writing primary files from elsewhere is blocked whether or not
				// the primary is attached: an in-place attach never names a work
				// tree, so nothing legitimate is caught here.
				const workTreeState = worktreeState(".", invocation.workTree);
				if (
					workTreeState !== null &&
					workTreeState.root === workTreeState.primaryRoot
				) {
					return true;
				}
			}
		}

		// Only execution positions carry shell semantics. Script arguments,
		// wrapper option values and ordinary command operands are data.
		let execution;
		try {
			execution = shellExecution(words.slice(position), shellCwd);
		} catch (err) {
			if (!(err instanceof UnreadableCommandError) || !permitsOpaqueShell(err.executionCwd)) throw err;
			if (err.changesShellDirectory) shellCwd = null;
		}
		if (execution !== null && execution !== undefined) {
			const interpreter = execution.name;
			let invocation;
			try {
				invocation = shellInvocation(
					interpreter,
					execution.operands,
					segment.words.some((word) => word.redirection && /^\d*</u.test(word.text)),
				);
			} catch (err) {
				if (!(err instanceof UnreadableCommandError) || !permitsOpaqueShell(execution.cwd)) {
					throw err;
				}
				// An opaque eval can change this shell's directory. A child shell
				// cannot, but neither route is an audit of the program it runs.
				if (interpreter === "eval" && execution.inProcess) shellCwd = null;
				continue;
			}
			if (invocation.file !== undefined) continue;
			if (walkShellCommand(invocation.command.text, execution.cwd, parseShell)) return true;
			if (interpreter === "eval" && execution.inProcess) shellCwd = null;
		}
		// An expanded executable may name a shell function or eval. Do not
		// assign a later Git rewrite the old cwd after an opaque invocation.
		if (!executable.literal) shellCwd = null;
		if (STRING_INTERPRETERS.has(name)) continue;

		if (DIRECTORY_UNKNOWNS.has(name) || defined.has(name)) {
			// A sourced file and a function body are commands the guard has not
			// read, and both can move the shell that runs them.
			shellCwd = null;
			continue;
		}

		if (name === "cd" || name === "pushd") {
			if (
				segment.separator === "|" ||
				segment.separator === "&" ||
				enteredAfter === "|" ||
				enteredAfter === "|&"
			) {
				// A `cd` on either side of a pipe, or in a background job, runs
				// in a subshell of its own, so the shell that continues never
				// moves.
				continue;
			}
			if (enteredAfter === "&&" || enteredAfter === "||") {
				// Whether this `cd` ran at all depends on an exit status the
				// guard cannot know. `false && cd elsewhere` leaves the shell
				// where it was, and reading the `cd` as having happened is how a
				// later working-tree rewrite in the primary looked like one
				// somewhere else.
				shellCwd = null;
				continue;
			}
			const moved = directoryAfterChange(shellCwd, words.slice(position));
			// `cd x || y` may or may not have moved; either answer would be a
			// guess, so the directory becomes unknown.
			shellCwd = segment.separator === "||" ? null : moved;
		}
	}
	return false;
}

/** Return the first disallowed file target or the generic shell violation. */
function taskWorktreeViolation(event, cwd, parseShell) {
	if (rewritesPrimaryWorkingTree(event, cwd, parseShell)) return { kind: "bash" };
	const lookups = { roots: new Map(), worktrees: new Map() };
	for (const { path, cwdFallback } of mutationTargets(event, cwd)) {
		const state = worktreeState(path, cwd, event.toolName === "edit", lookups);
		if (state && state.root === state.primaryRoot) {
			return { kind: "file", path, cwd, cwdFallback, state };
		}
	}
	return null;
}

/** Explain the classified file target without changing the guard decision. */
function fileMutationBlockReason(event, violation) {
	const { path, cwd, cwdFallback, state } = violation;
	const branch = state.branch
		? `attached (${state.branch})`
		: "detached (no branch attached)";
	const source = cwdFallback
		? `Target source: no file target was parsed; used tool cwd fallback (${path}).`
		: `Supplied target: ${path}`;
	const cwdLine =
		typeof cwd === "string" && cwd.length > 0
			? `Tool cwd: ${cwd}`
			: "Tool cwd: not provided";
	const recovery =
		"Use the verified task-worktree path in every write target or edit patch header and move destination. A previous bash cwd change does not change the file tool's cwd.";
	return [
		`Blocked ${event.toolName}: the target is in the primary checkout.`,
		source,
		`${cwdLine}.`,
		`Resolved target: ${state.target}`,
		`Containing worktree: ${state.root}`,
		`Primary worktree: ${state.primaryRoot}`,
		`Branch state: ${branch}.`,
		state.branch.length === 0 ? "The primary checkout remains protected when detached." : "",
		recovery,
	]
		.filter(Boolean)
		.join("\n");
}

/** Return a file diagnostic or the established generic Git-command reason. */
function taskWorktreeBlockReason(event, violation) {
	return violation.kind === "file"
		? fileMutationBlockReason(event, violation)
		: WORKTREE_BLOCK_REASON;
}

/** The `gh api` flags that send a body, which makes the request a POST. */
const GH_API_BODY_FLAGS = new Set([
	"-f",
	"-F",
	"--field",
	"--raw-field",
	"--input",
]);

/**
 * Whether one `gh` invocation, given the words after `gh`, comments on an issue
 * or pull request: `gh issue comment`, `gh pr comment`, or `gh api` sending a
 * POST to a path that ends in `/comments`. Read-only `gh` calls stay open.
 */
function ghWordsComment(args) {
	// A repository selector takes a value, which is no part of the command: in
	// `gh issue -R o/r comment 12` the value sits where the verb is read from.
	const operands = [];
	for (let index = 0; index < args.length; index++) {
		const text = args[index].text;
		if (text === "-R" || text === "--repo") {
			index++;
		} else if (!text.startsWith("-")) {
			operands.push(args[index]);
		}
	}
	const [group, verb] = operands.map((word) => word.text);
	if ((group === "issue" || group === "pr") && verb === "comment") return true;
	if (group !== "api") return false;

	// The method is explicit where given, and POST where a body is sent.
	let method = null;
	let sendsBody = false;
	for (let index = 0; index < args.length; index++) {
		const text = args[index].text;
		if (text === "-X" || text === "--method") {
			method = args[index + 1]?.text ?? null;
		} else if (text.startsWith("--method=")) {
			method = text.slice("--method=".length);
		} else if (/^-X./u.test(text)) {
			method = text.slice(2);
		} else if (
			GH_API_BODY_FLAGS.has(text) ||
			/^--(field|raw-field|input)=/u.test(text)
		) {
			sendsBody = true;
		}
	}
	const posts = (method ?? (sendsBody ? "POST" : "GET")).toUpperCase() === "POST";
	if (!posts) return false;
	return operands.slice(1).some((word) => /\/comments(\?.*)?$/u.test(word.text));
}

/**
 * Whether a shell command runs a `gh` call that comments on an issue or pull
 * request. `gh` is found positionally, the way `git` is, so a wrapper in front
 * of it does not hide it, and a `bash -c` string is read where it is literal.
 * A command this scan cannot read is not this gate's to refuse: the worktree
 * guard already refuses what it cannot enumerate.
 */
function runsGitHubComment(command, parseShell) {
	const { segments, unreadable } = parseShell(command);
	if (unreadable !== null) return false;
	for (const segment of segments) {
		const words = segment.words ?? [];
		for (let index = 0; index < words.length; index++) {
			const word = words[index];
			if (!word.literal) continue;
			const name = basename(word.text);
			if (name === "gh" && ghWordsComment(words.slice(index + 1))) return true;
			if (!STRING_INTERPRETERS.has(name)) continue;
			try {
				const invocation = shellInvocation(name, words.slice(index + 1));
				if (invocation.command && runsGitHubComment(invocation.command.text, parseShell)) {
					return true;
				}
			} catch (err) {
				if (!(err instanceof UnreadableCommandError)) throw err;
			}
		}
	}
	return false;
}

/** Whether a shell command runs a body-bearing GitHub write. */
function runsGitHubBodyWrite(command, parseShell) {
	const { segments, unreadable } = parseShell(command);
	if (unreadable !== null) return false;
	for (const segment of segments) {
		const words = segment.words ?? [];
		for (let index = 0; index < words.length; index++) {
			const word = words[index];
			if (!word.literal) continue;
			const name = basename(word.text);
			if (name === "gh" && isGitHubBodyWrite(words.slice(index + 1).map((item) => item.text))) return true;
			if (!STRING_INTERPRETERS.has(name)) continue;
			try {
				const invocation = shellInvocation(name, words.slice(index + 1));
				if (invocation.command && runsGitHubBodyWrite(invocation.command.text, parseShell)) return true;
			} catch (err) {
				if (!(err instanceof UnreadableCommandError)) throw err;
			}
		}
	}
	return false;
}

/** The dispatch tool `skills/embark/references/omp.md` opens its sessions with. */
const DISPATCH_TOOL = "task";

/**
 * Commands that run one of their operands. Each option contract keeps option
 * values out of executable positions, so an interpreter named as data is not
 * mistaken for one that runs. An option the contract does not know leaves the
 * command unreadable rather than guessed.
 */
const COMMAND_WRAPPERS = new Map([
	["builtin", { flags: "", values: "" }],
	["command", { flags: "p", values: "", reports: "vV" }],
	["exec", { flags: "cl", values: "a" }],
	["env", {
		flags: "iv", values: "uCaS",
		longFlags: ["ignore-environment", "debug", "null", "list-signal-handling"],
		longValues: ["unset", "chdir", "argv0", "split-string", "env0-from"],
	}],
	["timeout", {
		flags: "v", values: "sk", skip: 1,
		longFlags: ["preserve-status", "foreground", "verbose"],
		longValues: ["signal", "kill-after"],
	}],
	["nohup", { flags: "", values: "" }],
	["nice", { flags: "", values: "n", longValues: ["adjustment"] }],
	["setsid", { flags: "cfw", values: "", longFlags: ["ctty", "fork", "wait"] }],
	["sudo", {
		flags: "AbEHnPS", values: "CDghpRrtTuU", optionalLongValues: ["preserve-env"],
		longFlags: ["askpass", "background", "set-home", "stdin", "non-interactive",
			"preserve-groups"],
		longValues: ["close-from", "chdir", "group", "host", "prompt", "chroot",
			"role", "type", "command-timeout", "user", "other-user"],
	}],
	["xargs", {
		flags: "0prtx", values: "adEILnPs", optionalValues: "eil",
		longFlags: ["null", "interactive", "no-run-if-empty", "verbose", "exit"],
		optionalLongValues: ["eof", "replace", "max-lines"],
		longValues: ["arg-file", "delimiter",
			"max-args", "max-procs", "max-chars", "process-slot-var"],
	}],
]);

/**
 * The command a shell segment runs after environment assignments and the
 * supported wrappers, or null where it runs none this scan can name. An
 * executable that expands is opaque rather than protected, but a wrapper
 * option or interpreter operand the scan cannot read raises
 * UnreadableCommandError: the command that runs may then hide behind it.
 */
function commandExecution(words, start = 0) {
	let position = start;
	let replacement = null;
	const unreadable = (reason) => {
		throw new UnreadableCommandError(reason);
	};
	while (position < words.length) {
		// `--` at a command position ends no options: it is an executable the
		// shell would reject, and skipping it reaches the command a wrapper
		// option placed after its skipped operand.
		while (
			isEnvironmentAssignment(words[position] ?? { text: "" }) ||
			words[position]?.text === "--"
		) position++;
		const executable = words[position];
		if (executable === undefined) return null;
		if (!executable.literal) return null;
		const name = basename(executable.text);
		if (STRING_INTERPRETERS.has(name)) {
			const operands = words.slice(position + 1).map((word) =>
				replacement !== null && word.text.includes(replacement)
					? { ...word, literal: false }
					: word,
			);
			return { name, index: position, operands };
		}
		const wrapper = COMMAND_WRAPPERS.get(name);
		if (wrapper === undefined) return { name, index: position };
		if (replacement !== null && executable.text.includes(replacement)) {
			unreadable("a wrapper replacement token stands where its command does");
		}
		position++;
		let skipLeft = wrapper.skip ?? 0;
		while (position < words.length) {
			const option = words[position];
			if (!option.literal) unreadable("a wrapper option expands");
			const text = option.text;
			if (text === "--") {
				position++;
				if (skipLeft > 0) {
					position += skipLeft;
					skipLeft = 0;
				}
				break;
			}
			if (name === "env" && text === "-") {
				position++;
				continue;
			}
			if (!text.startsWith("-") || text === "-") {
				// GNU getopt permutes options with a wrapper's skipped operand —
				// `timeout 30 -k 5 command` still reads `-k` as timeout's.
				if (skipLeft > 0) {
					position += skipLeft;
					skipLeft = 0;
					continue;
				}
				break;
			}
			position++;
			if (name === "nice" && /^-\d+$/u.test(text)) continue;
			if (text === "--help" || text === "--version") return null;
			const options = text.startsWith("--")
				? [text.slice(2).split("=")[0]]
				: [...text.slice(1)];
			for (const flag of options) {
				const long = text.startsWith("--");
				if (!long && wrapper.reports?.includes(flag)) return null;
				const optionalValue = long
					? wrapper.optionalLongValues?.includes(flag)
					: wrapper.optionalValues?.includes(flag);
				const takesValue = optionalValue || (long
					? wrapper.longValues?.includes(flag)
					: wrapper.values.includes(flag));
				if (!takesValue) {
					if (long ? wrapper.longFlags?.includes(flag) : wrapper.flags.includes(flag)) continue;
					unreadable("a wrapper uses an unclassified option");
				}
				const attached = long
					? text.indexOf("=") + 1
					: text.indexOf(flag) + 1;
				const value = attached > (long ? 0 : 1) && (long || attached < text.length)
					? { text: text.slice(attached), literal: option.literal }
					: optionalValue
						? { text: flag === "i" || flag === "replace" ? "{}" : "", literal: true }
						: words[position++];
				if (!value) unreadable("a wrapper option needs an argument");
				if (name === "env" &&
					(flag === "S" || flag === "split-string" || flag === "env0-from")) {
					unreadable("a wrapper constructs its command from input");
				}
				if (name === "xargs" && ["I", "i", "replace"].includes(flag)) {
					if (!value.literal || value.text === "") {
						unreadable("a wrapper replacement token expands");
					}
					replacement = value.text;
				}
				break;
			}
		}
		if (skipLeft > 0) return null;
	}
	return null;
}

/**
 * Whether one command position runs dispatch or a provenance-wrapped claim
 * write. An interpreter's literal command string is read in turn; one the
 * scan cannot read is protected only where the caller refuses what it cannot
 * enumerate, because the workflow it may run is then unknowable.
 */
function protectedExecution(words, execution, failClosed, parseShell) {
	if (execution === null) return false;
	if (execution.name === "task") return true;
	if (!STRING_INTERPRETERS.has(execution.name)) return false;
	try {
		const invocation = shellInvocation(
			execution.name,
			execution.operands ?? words.slice(execution.index + 1),
		);
		if (invocation.command &&
			runsProtectedWorkflow(invocation.command.text, failClosed, parseShell)) {
			return true;
		}
	} catch (err) {
		if (!(err instanceof UnreadableCommandError)) throw err;
		return failClosed;
	}
	return false;
}

/**
 * Whether one literal `daily_driver_gh_write` word carries a claim or comment
 * write. The scan is positioned on the word rather than the command head, so
 * a runner outside the wrapper table still exposes the write it is given.
 */
function protectedClaimWrite(words, index) {
	const option = words[index + 1]?.text;
	const value = words[index + 2];
	if (!["-j", "--json"].includes(option) || !value?.literal) return true;
	try {
		return isGitHubCommentWrite(JSON.parse(value.text)?.args);
	} catch {
		return true;
	}
}

/** Recognize shell dispatch and provenance-wrapped claim calls. */
function runsProtectedWorkflow(command, failClosed = false, parseShell) {
	const { segments, unreadable } = parseShell(command);
	if (unreadable !== null) return true;
	const arithmeticStack = [];
	for (const segment of segments) {
		if (segment.group === "open") {
			arithmeticStack.push(segment.arithmetic === true);
			continue;
		}
		if (segment.group === "close") {
			arithmeticStack.pop();
			continue;
		}
		if (arithmeticStack.at(-1) === true) continue;
		const words = segment.words ?? [];
		if (words.length === 0) continue;
		// Claim writes are recognized wherever the word stands in the segment,
		// because a runner outside the wrapper table still executes its operands.
		for (let index = 0; index < words.length; index++) {
			const word = words[index];
			if (!word.literal || basename(word.text) !== "daily_driver_gh_write") continue;
			if (protectedClaimWrite(words, index)) return true;
		}
		try {
			if (protectedExecution(words, commandExecution(words), failClosed, parseShell)) return true;
			// `find -exec` and `-execdir` run the words after them as a command
			// the segment head does not reach.
			for (let index = 0; index < words.length; index++) {
				const word = words[index];
				if (!word.literal || !["-exec", "-execdir"].includes(word.text)) continue;
				if (protectedExecution(words, commandExecution(words, index + 1), failClosed, parseShell)) return true;
			}
		} catch (err) {
			if (!(err instanceof UnreadableCommandError)) throw err;
			if (failClosed) return true;
		}
	}
	return runsGitHubComment(command, parseShell);
}

/** Whether this call is one the title must precede. */
function needsTitle(event, failClosed = false, parseShell) {
	if (event.toolName === DISPATCH_TOOL) return true;
	if (event.toolName === "daily_driver_gh_write") {
		return isGitHubCommentWrite(event.input?.args);
	}
	return (
		event.toolName === "bash" &&
		typeof event.input?.command === "string" &&
		runsProtectedWorkflow(event.input.command, failClosed, parseShell)
	);
}
/** Language-server actions that only read and cannot apply edits. */
const READ_ONLY_LSP_ACTIONS = new Set([
	"diagnostics", "definition", "references", "hover", "symbols",
	"type_definition", "implementation", "status", "capabilities",
]);

/** Whether this call is a language-server action that can mutate files. */
function mutatingLanguageServer(event) {
	return event.toolName === "lsp" && !READ_ONLY_LSP_ACTIONS.has(event.input?.action);
}

/**
 * State carried on the active session branch while an explicit Omp embark
 * request is being resolved and titled.
 */
const EMBARK_TITLE_STATE = "daily-driver-embark-title";
const EMBARK_TITLE_PREFIX = "⛵ EPIC #";
const EMBARK_READ_REASON =
	"Before dispatch, read the requested issue with `read` on its single-issue " +
	"`issue://` URL or `gh issue view` with JSON number, title, URL and labels.";

/** Parse an explicit embark command without treating quoted prose as one. */
function explicitEmbarkTarget(prompt) {
	if (typeof prompt !== "string") return null;
	const skillPrefix =
		'[IMPORTANT: User invoked the "embark" skill; follow its instructions. Full skill below.]';
	let command = prompt.trim();
	if (command.startsWith(skillPrefix)) {
		const footer = command.lastIndexOf("[Skill directory:");
		const user = footer < 0 ? -1 : command.indexOf("\nUser:", footer);
		if (user < 0) return null;
		command = command.slice(user + "\nUser:".length).trim();
		const skillArgument = /^(?:(?:\/)?embark\s+)?(\S+)/iu.exec(command);
		return skillArgument ? parseEmbarkReference(skillArgument[1]) : null;
	}
	const match = /^(?:\/skill:|\/)?embark\s+(\S+)/iu.exec(command);
	return match ? parseEmbarkReference(match[1]) : null;
}

/** Parse one supported issue reference and retain any explicit repository. */
function parseEmbarkReference(reference) {
	if (/^\d+[#.,;:!?)]*$/u.test(reference) || /^#\d+[#.,;:!?)]*$/u.test(reference)) {
		const number = Number(reference.replace(/[^\d]/gu, ""));
		return Number.isSafeInteger(number) && number > 0 ? { number } : null;
	}
	const numericIssueUri = /^issue:\/\/(\d+)\/?$/iu.exec(reference);
	if (numericIssueUri) {
		const number = Number(numericIssueUri[1]);
		return Number.isSafeInteger(number) && number > 0 ? { number } : null;
	}
	const scopedIssueUri = /^issue:\/\/([^/]+)\/([^/]+)\/([^/]+)\/(\d+)\/?$/iu.exec(reference);
	const githubIssueUri = /^issue:\/\/([^/]+)\/([^/]+)\/(\d+)\/?$/iu.exec(reference);
	const issueUri = scopedIssueUri ?? githubIssueUri;
	if (issueUri) {
		const number = Number(scopedIssueUri ? issueUri[4] : issueUri[3]);
		return Number.isSafeInteger(number) && number > 0
			? {
					number,
					repository: scopedIssueUri
						? `${issueUri[1]}/${issueUri[2]}/${issueUri[3]}`
						: `github.com/${issueUri[1]}/${issueUri[2]}`,
				}
			: null;
	}
	try {
		const url = new URL(reference);
		const match = /^\/([^/]+)\/([^/]+)\/issues\/(\d+)\/?$/u.exec(url.pathname);
		if (url.protocol !== "https:" || !match) return null;
		const number = Number(match[3]);
		return Number.isSafeInteger(number) && number > 0
			? { number, repository: `${url.host}/${match[1]}/${match[2]}` }
			: null;
	} catch {
		return null;
	}
}

/** Read the resolved identity from issue:// output, never from its body. */
function issueMetadata(content) {
	const text = Array.isArray(content)
		? content.map((part) => (part?.type === "text" ? part.text : "")).join("\n")
		: "";
	if (!/^## Body\s*$/mu.test(text)) return null;
	const metadata = text.split(/^## Body\s*$/mu, 1)[0];
	const title = /^# Issue #(\d+): (.+)$/mu.exec(metadata);
	const url = /^URL:\s*(https:\/\/\S+)\s*$/mu.exec(metadata);
	const labels = /^Labels:\s*(.*)$/mu.exec(metadata);
	if (!title || !url || !labels) return null;
	let parsedUrl;
	try {
		parsedUrl = new URL(url[1]);
	} catch {
		return null;
	}
	const issue = /\/([^/]+)\/([^/]+)\/issues\/(\d+)\/?$/u.exec(parsedUrl.pathname);
	if (!issue || Number(title[1]) !== Number(issue[3])) return null;
	return {
		number: Number(title[1]),
		title: title[2].trim(),
		url: url[1],
		repository: `${parsedUrl.host}/${issue[1]}/${issue[2]}`.toLowerCase(),
		labels: labels[1].split(",").map((label) => label.trim()).filter(Boolean),
	};
}

/** Recognize a single literal gh JSON issue read with an explicit repository. */
function embarkGhIssueRead(command, target, parseShell) {
	if (typeof command !== "string") return null;
	const { segments, functions, unreadable } = parseShell(command);
	if (unreadable !== null || functions.length || segments.length !== 1 || segments[0].group) return null;
	const words = segments[0].words ?? [];
	if (words.some((word) => !word.literal || /[;&|<>]/u.test(word.text))) return null;
	const args = words.map((word) => word.text);
	if (args.length !== 8 || args[0] !== "gh" || args[1] !== "issue" || args[2] !== "view" ||
		Number(args[3]) !== target.number || !/^\d+$/u.test(args[3])) return null;
	const options = new Map([[args[4], args[5]], [args[6], args[7]]]);
	const repository = options.get("--repo") ?? options.get("-R");
	const fields = options.get("--json")?.split(",");
	if (options.size !== 2 || !repository || !/^[^/]+\/[^/]+$/u.test(repository) ||
		!fields || fields.length !== 4 || new Set(fields).size !== 4 ||
		!["number", "title", "url", "labels"].every((field) => fields.includes(field))) return null;
	const qualified = `github.com/${repository}`.toLowerCase();
	if (target.repository && target.repository.toLowerCase() !== qualified) return null;
	return qualified;
}

/** Parse only the structured gh issue-view response. */
function ghIssueMetadata(content) {
	try {
		const text = content.filter((part) => part?.type === "text").map((part) => part.text).join("\n");
		const issue = JSON.parse(text);
		const url = new URL(issue.url);
		const match = /^\/([^/]+)\/([^/]+)\/issues\/(\d+)\/?$/u.exec(url.pathname);
		if (url.protocol !== "https:" || !match || !Number.isSafeInteger(issue.number) ||
			issue.number !== Number(match[3]) || typeof issue.title !== "string" || !issue.title.trim() ||
			!Array.isArray(issue.labels) || issue.labels.some((label) => typeof label?.name !== "string")) return null;
		return { number: issue.number, title: issue.title.trim(), url: issue.url,
			repository: `${url.host}/${match[1]}/${match[2]}`.toLowerCase(),
			labels: issue.labels.map((label) => label.name) };
	} catch {
		return null;
	}
}

/** Whether a title names the active epic and has a nonblank suffix. */
function matchesEpicTitle(name, number) {
	return typeof name === "string" &&
		new RegExp(`^⛵ EPIC #${number} \\S`, "u").test(name);
}

/**
 * Whether a submitted title is a serialized JSON object or array.
 *
 * A model that copies the shell command's `-j` payload into the positional
 * argument, or into this tool's `title` as text, would otherwise name the
 * session with the raw braces. Only a complete JSON object or array counts:
 * prose that merely contains braces or brackets stays a valid title.
 */
function serializedTitleArgument(title) {
	const text = title.trim();
	if (!text.startsWith("{") && !text.startsWith("[")) return null;
	try {
		const parsed = JSON.parse(text);
		return parsed !== null && typeof parsed === "object" ? parsed : null;
	} catch {
		return null;
	}
}

/** Actionable text for a title submitted as a serialized JSON argument. */
function serializedTitleReason(kind) {
	return (
		`Title rejected. The submitted title is a serialized JSON ${kind}, not ` +
		"plain text; the session name and the title gate were left unchanged.\n\n" +
		"Pass the title as one plain string. Direct tool calls take it as the " +
		"`title` field:\n\n" +
		`    daily_driver_set_session_title({ title: "#123 Short title" })\n\n` +
		"A shell command takes it as one quoted positional argument:\n\n" +
		`    daily_driver_set_session_title '#123 Short title'\n\n` +
		"JSON belongs only in the shell command's `-j`/`--json` argument:\n\n" +
		`    daily_driver_set_session_title -j '{"title":"#123 Short title"}'\n\n` +
		"Do not pass a JSON argument object as the positional argument."
	);
}


/** Identify workflow commands that replace an explicit embark request. */
function supersedingWorkflow(prompt) {
	if (typeof prompt !== "string") return false;
	const text = prompt.trim();
	if (/^\[IMPORTANT: User invoked the "(?:undertake|stand-down)" skill;/iu.test(text)) return true;
	return /^(?:\/skill:|\/)?(?:undertake|stand-down)(?:\s|$)/iu.test(text);
}

/** Read the latest extension state from this session's active branch. */
function readEmbarkState(ctx) {
	const manager = ctx?.sessionManager;
	if (ctx?.agent?.kind !== "main" || typeof manager?.getSessionId !== "function" ||
		typeof manager?.getBranch !== "function") return null;
	const sessionId = manager.getSessionId();
	if (typeof sessionId !== "string" || !sessionId) return null;
	const entries = manager.getBranch();
	for (let i = entries.length - 1; i >= 0; i--) {
		const entry = entries[i];
		if (entry?.type === "custom" && entry.customType === EMBARK_TITLE_STATE &&
			entry.data?.sessionId === sessionId && entry.data.state) {
			return entry.data.state;
		}
	}
	return null;
}

/** Persist a startup transition on the active session branch. */
function persistEmbarkState(pi, ctx, state) {
	const manager = ctx?.sessionManager;
	if (ctx?.agent?.kind !== "main" || typeof manager?.getSessionId !== "function" ||
		typeof manager?.getBranch !== "function" || typeof pi.appendEntry !== "function") {
		console.error("daily-driver: Omp embark title enforcement unavailable; legacy title gate remains active");
		return false;
	}
	const sessionId = manager.getSessionId();
	if (typeof sessionId !== "string" || !sessionId) {
		console.error("daily-driver: Omp embark title enforcement unavailable; legacy title gate remains active");
		return false;
	}
	pi.appendEntry(EMBARK_TITLE_STATE, { sessionId, state });
	return true;
}

/** Return actionable startup denial text for the active state. */
function embarkTitleReason(state) {
	const target = state.target;
	const reporting = "\nFor a harness defect report use `report_issue 'message'`. " +
		"For an attributed bug use `daily_driver_gh_write -j " +
		`'{"args":["issue","create","--repo","jmcvetta/daily-driver","--label","bug","--title","title","--body","body"]}'` +
		" (or the same direct tool arguments). Reporting does not release the gate.";
	if (state.status === "awaiting") {
		return `${EMBARK_READ_REASON}\nRequested issue: #${target.number}` +
			(target.repository ? ` (${target.repository})` : "") + reporting;
	}
	return (
		`The requested epic is #${target.number}: ${JSON.stringify(target.title)}. ` +
		`This call is blocked until this session is titled ` +
		`${EMBARK_TITLE_PREFIX}${target.number} <shortened epic title>.\n\n` +
		"Use the `session-title` skill for the existing shortening rules. " +
		"Allowed recovery: `daily_driver_get_session` and " +
		"`daily_driver_set_session_title({ title })`, with the title as plain " +
		"text; in a shell command quote that title as the positional argument " +
		"or use `-j`, never a positional JSON argument object. " +
		"Eval JavaScript may call `await tool.daily_driver_set_session_title({title: '⛵ EPIC #" +
		`${target.number} Short title'});` + "`. " +
		"Independent work remains available under its ordinary guards." +
		reporting
	);
}

/**
 * New trigger ids. `crypto.randomUUID` is a modern Node global with no
 * import; fall back to a counter where the runtime lacks it (defensive, and
 * the only place randomness is needed).
 */
let __fallbackId = 0;
function newTriggerId() {
	if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
		return `dd-${crypto.randomUUID()}`;
	}
	return `dd-fallback-${++__fallbackId}`;
}

/** The `daily-driver` Omp extension factory. */
export default function dailyDriverExtension(pi, {
	modelTagsSetting,
	githubWriteDependencies,
	notificationDependencies,
	firstReadinessDependencies = {},
	rmbAvailability = createRmbAvailability(),
} = {}) {
	const firstReadinessQueues = new Map();
	const z = pi.zod;
	const runGitHubWrite = firstReadinessDependencies.runGitHubWrite ?? createGitHubWriteRunner(githubWriteDependencies);
	const runGitHubRead = firstReadinessDependencies.execFile ?? (
		firstReadinessDependencies.execFileSync
			? async (command, args, options) => firstReadinessDependencies.execFileSync(command, args, options)
			: async (command, args, options) => (await execFileAsync(command, args, options)).stdout
	);
	const readTimeout = firstReadinessDependencies.readTimeout ?? 10_000;
 	const initializedSettings = new WeakSet();
	async function readGitHubJson(args, ctx, signal) {
		signal?.throwIfAborted();
		const output = await runGitHubRead("gh", args, {
			encoding: "utf8",
			cwd: ctx.cwd,
			env: { ...process.env, GH_PAGER: "cat", PAGER: "cat" },
			timeout: readTimeout,
			killSignal: "SIGKILL",
			signal,
		});
		signal?.throwIfAborted();
		return JSON.parse(output);
	}
	function readinessDuration(seconds) {
		const units = [
			["day", 86_400],
			["hour", 3_600],
			["minute", 60],
			["second", 1],
		];
		let remaining = seconds;
		const parts = [];
		for (const [unit, size] of units) {
			const count = Math.floor(remaining / size);
			if (count || (unit === "second" && parts.length === 0)) {
				parts.push(`${count} ${unit}${count === 1 ? "" : "s"}`);
				remaining %= size;
			}
		}
		return parts.join(" ");
	}
	function claimBranchesForPullRequest(body) {
		const branches = [];
		const links = /\[[^\]]*\]\(https?:\/\/[^/\s]+\/[^/\s]+\/[^/\s]+\/tree\/(.+?)\)(?=[.,!?;:]?(?:[ \t]|\r?$))/gmu;
		for (const link of body.matchAll(links)) {
			let branch = link[1];
			try {
				branch = decodeURIComponent(branch);
			} catch (error) {
				if (!(error instanceof URIError)) throw error;
			}
			branches.push(branch);
		}
		return branches;
	}

	async function firstReadiness(params, signal, ctx, target) {
		const repository = target.host.toLowerCase() === "github.com" ? target.repository : `${target.host}/${target.repository}`;
		const pullRequest = await readGitHubJson([
		"pr", "view", String(params.pr), "--repo", repository, "--json", "isDraft,headRefOid,headRefName,comments",
		], ctx, signal);
		if (pullRequest.isDraft !== true) throw new Error(`Pull request #${params.pr} is not a draft.`);
		if (!/^[0-9a-f]{40,64}$/u.test(pullRequest.headRefOid ?? "")) {
			throw new Error(`Pull request #${params.pr} did not return a valid head SHA.`);
		}
		const matchingReport = comments => (comments ?? []).find(comment =>
			/^# First-readiness report 🎉(?:\r?\n|$)/u.test(comment.body) ||
			/^First-readiness report(?:\r?\n|$)/u.test(comment.body),
		);
		const reportResult = (status, body) => ({
			status,
			head: body.match(/^Head: ([0-9a-f]{40,64})$/mu)?.[1] ?? null,
			timing: body.match(/^Elapsed: .+$/mu)?.[0] ?? null,
		});
		const existing = matchingReport(pullRequest.comments);
		if (existing) return reportResult("existing", existing.body);
		const issue = await readGitHubJson(["issue", "view", String(params.issue), "--repo", repository, "--json", "comments"], ctx, signal);
		const claims = (issue.comments ?? []).map(comment => ({
			comment,
			branches: claimBranchesForPullRequest(comment.body),
			timestamp: Date.parse(comment.createdAt),
		})).filter(claim =>
			claim.branches.length > 0 &&
			/^Model: \S+/mu.test(claim.comment.body) &&
			/^[Ss]ession: \S+/mu.test(claim.comment.body) &&
			Number.isFinite(claim.timestamp),
		).sort((left, right) => left.timestamp - right.timestamp);
		const claim = claims.find(candidate => candidate.branches.includes(pullRequest.headRefName));
		if (!claim && claims.length > 0) {
			const branch = claims[0].branches[0];
			throw new Error(`Claim branch ${branch ?? "unknown"} does not match pull request #${params.pr} head branch ${pullRequest.headRefName ?? "unknown"}; refusing to attach another branch's timing.`);
		}
		const postState = await readGitHubJson([
			"pr", "view", String(params.pr), "--repo", repository, "--json", "isDraft,headRefOid,headRefName",
		], ctx, signal);
		if (postState.isDraft !== true || postState.headRefOid !== pullRequest.headRefOid) {
			throw new Error(`Pull request #${params.pr} changed while the report was prepared; refusing to post.`);
		}
		const reportHead = postState.headRefOid;
		const readyAt = new Date();
		const readyAtIso = readyAt.toISOString();
		const elapsed = claim
			? `Elapsed: ${readinessDuration(Math.max(0, Math.floor((readyAt.getTime() - claim.timestamp) / 1000)))}, from claim (${new Date(claim.timestamp).toISOString()}) to first ready-for-review gate (${readyAtIso}).`
			: "Elapsed: unavailable (claim timestamp not recoverable).";
		const body = [
			"# First-readiness report 🎉",
			"",
			`Head: ${reportHead}`,
			elapsed,
			...claim ? [] : [`Ready at: ${readyAtIso}`],
			"",
			"This report records readiness for review, not merge readiness.",
		].join("\n");
		const result = await runGitHubWrite(
			["pr", "comment", String(params.pr), "--repo", repository, "--body", body],
			undefined,
			ctx,
			signal,
		);
		if (result.code !== 0 || !/^https?:\/\//u.test(result.stdout.trim())) {
			const writeError = new Error(result.code !== 0
				? `Readiness report write failed: ${result.stderr || result.stdout || `exit ${result.code}`}`
				: "Readiness report write returned no comment URL; the result is ambiguous.");
			try {
				const comments = await readGitHubJson([
					"pr", "view", String(params.pr), "--repo", repository, "--json", "comments",
				], ctx, signal);
				const reconciled = matchingReport(comments.comments);
				if (reconciled) return reportResult("existing", reconciled.body);
			} catch {
				// Preserve the write failure; publication remains unconfirmed.
			}
			throw writeError;
		}
		return { status: "published", head: reportHead, timing: elapsed };
	}
	const reviewCommitId = /^[0-9a-f]{40,64}$/iu;
	function reviewError(code, message) {
		const error = new Error(message);
		error.code = code;
		return error;
	}
	function reviewComment(comment, index) {
		if (comment === null || typeof comment !== "object" || Array.isArray(comment)) {
			throw reviewError("invalid_comments", `comments[${index}] must be a review comment object.`);
		}
		const { path, side, line, startLine, startSide, body } = comment;
		if (typeof path !== "string" || path.trim() === "") {
			throw reviewError("invalid_comments", `comments[${index}].path must be a non-empty file path.`);
		}
		if (side !== "LEFT" && side !== "RIGHT") {
			throw reviewError("invalid_comments", `comments[${index}].side must be LEFT or RIGHT.`);
		}
		if (!Number.isInteger(line) || line < 1) {
			throw reviewError("invalid_comments", `comments[${index}].line must be a positive integer.`);
		}
		if (typeof body !== "string" || body.trim() === "") {
			throw reviewError("invalid_comments", `comments[${index}].body must be non-empty.`);
		}
		const mapped = { path, side, line, body };
		if (startLine !== undefined) {
			if (!Number.isInteger(startLine) || startLine < 1) {
				throw reviewError("invalid_comments", `comments[${index}].startLine must be a positive integer.`);
			}
			mapped.start_line = startLine;
		}
		if (startSide !== undefined) {
			if (startSide !== "LEFT" && startSide !== "RIGHT") {
				throw reviewError("invalid_comments", `comments[${index}].startSide must be LEFT or RIGHT.`);
			}
			mapped.start_side = startSide;
		}
		return mapped;
	}
	async function postReview(params, signal, ctx) {
		if (typeof params.commitId !== "string" || !reviewCommitId.test(params.commitId)) {
			throw reviewError("invalid_commit_id", "commitId must be a 40–64 character hexadecimal SHA.");
		}
		if (typeof params.body !== "string" || params.body.trim() === "") {
			throw reviewError("empty_body", "body must be a non-empty review summary.");
		}
		if (params.comments !== undefined && !Array.isArray(params.comments)) {
			throw reviewError("invalid_comments", "comments must be an array when supplied.");
		}
		const comments = (params.comments ?? []).map(reviewComment);
		const reference = String(params.pr ?? "").trim();
		if (!/^\d+$/u.test(reference) && !/^https?:\/\/\S+$/u.test(reference)) {
			throw reviewError("invalid_pr", "pr must be a pull request URL or a pull request number.");
		}
		const pullRequest = await readGitHubJson(
			["pr", "view", reference, "--json", "headRefOid,url"],
			ctx,
			signal,
		);
		const identity = /^https?:\/\/([^/]+)\/([^/]+)\/([^/]+)\/pull\/(\d+)\/?$/u.exec(pullRequest.url ?? "");
		if (!identity) {
			throw reviewError("invalid_pr", "The pull request read returned no canonical pull request URL.");
		}
		const [, host, owner, repository, number] = identity;
		if (typeof pullRequest.headRefOid !== "string" ||
			pullRequest.headRefOid.toLowerCase() !== params.commitId.toLowerCase()) {
			throw reviewError(
				"head_moved",
				`head moved: pull request head is ${pullRequest.headRefOid ?? "unknown"}, not ${params.commitId}. ` +
				"Inspect the new head before retrying.",
			);
		}
		const payload = {
			event: "COMMENT",
			commit_id: params.commitId,
			body: params.body,
			...(comments.length > 0 ? { comments } : {}),
		};
		const result = await runGitHubWrite(
			["api", "--hostname", host, "--method", "POST", `repos/${owner}/${repository}/pulls/${number}/reviews`, "--input", "-"],
			JSON.stringify(payload),
			ctx,
			signal,
		);
		if (result.code !== 0) {
			throw reviewError("submission_failed", `Review submission failed: ${result.stderr || result.stdout || `exit ${result.code}`}`);
		}
		let review;
		try {
			review = JSON.parse(result.stdout);
		} catch {
			throw reviewError("ambiguous_result", "Review submission returned no review object; the result is ambiguous. Read the pull request's reviews before retrying.");
		}
		if (!review || typeof review !== "object" || review.id === undefined ||
			typeof review.html_url !== "string" || !/^https?:\/\//u.test(review.html_url)) {
			throw reviewError("ambiguous_result", "Review submission returned no review URL; the result is ambiguous. Read the pull request's reviews before retrying.");
		}
		return {
			reviewId: review.id,
			htmlUrl: review.html_url,
			commitId: typeof review.commit_id === "string" ? review.commit_id : params.commitId,
		};
	}
	const routingSettings = new Map();
	function settingsFor(ctx) {
		// Use the handler's live settings scope, including CLI overlays and child snapshots.
		if (!pi.settingsManagerFactory && pi.pi?.settings) return Promise.resolve(pi.pi.settings);
		if (!routingSettings.has(ctx.cwd)) routingSettings.set(ctx.cwd, Promise.resolve(
			pi.settingsManagerFactory
				? pi.settingsManagerFactory(ctx.cwd)
				: import("@mariozechner/pi-coding-agent").then(module => module.SettingsManager.create(ctx.cwd)),
		));
		return routingSettings.get(ctx.cwd);
	}
	const notificationPolicy = installNotificationPolicy(pi, settingsFor, notificationDependencies);
	const watchContinuations = installWatchContinuations(pi, { rmbAvailability, supervisor: async record => {
		if (record.state.workflow === "embark" || !prSupervisor) return "legacy";
		const { host, repository, number } = record.state;
		return prSupervisor.watchOwnership(`${host}/${repository}/${number}`);
	}, drainPr: identity => conflictTool.drain(identity),
	reminderPrs(ctx) {
		const session = ctx.sessionManager.getSessionId();
		return [...TRIGGERS.values()].filter(entry => entry.ctx.sessionManager.getSessionId() === session)
			.map(entry => entry.params.pr ?? entry.params.identity).filter(Boolean);
	} });
	const undertakingRouting = installUndertakingRouting(
		pi,
		settingsFor,
		async (ctx, issue) => {
			const result = await notificationPolicy.notify(ctx, {
				reason: "work_complete",
				key: `undertaking-${issue}-complete`,
				message: `Undertaking #${issue} is complete.`,
				workIdentity: `undertaking:${issue}`,
			});
			if (result.suppressed === "delivery-failed") {
				throw new Error(`Completion notification was not delivered: ${result.error ?? "unknown transport error"}`);
			}
		},
		async (ctx, issue) => {
			try { watchContinuations.stopOwner(ctx, issue); }
			finally { await conflictTool.drainIssue(issue); }
		},
		(ctx, issue) => watchContinuations.hasOwnerPr(ctx, issue),
		(ctx, issue) => watchContinuations.stopOwnerNonPr(ctx, issue),
	);
	pi.on("session_start", async (_event, ctx) => {
		invalidateStartupState();
		if (typeof ctx?.cwd !== "string") return;
		const settings = await settingsFor(ctx);
		if (initializedSettings.has(settings)) return;
		initializedSettings.add(settings);
		const tags = modelTagsSetting ?? (await import("@oh-my-pi/pi-coding-agent/config/model-settings")).cfgModelTags;
		installModelClassDefaults(settings, tags);
	});

	// Per-session trigger bookkeeping: triggerId -> { ctx, handle }. Managed
	// timers are cleared on session_shutdown by the runtime itself; this map
	// only exists to honour cancel_schedule, forget fired triggers, and be
	// dropped wholesale on shutdown.
	const TRIGGERS = new Map();

	// Sessions titled through `daily_driver_set_session_title` retain admission
	// only for their own session id across switches.
	const titledSessions = new Set();
	let startupSessionId;
	let startupStateLoaded = false;
	let cachedStartupState;

	/** Load startup state once from the current branch, then use the closure cache. */
	function startupState(ctx) {
		const manager = ctx?.sessionManager;
		if (ctx?.agent?.kind !== "main" || typeof manager?.getSessionId !== "function") return null;
		const sessionId = manager.getSessionId();
		if (typeof sessionId !== "string" || !sessionId) return null;
		if (!startupStateLoaded || startupSessionId !== sessionId) {
			startupSessionId = sessionId;
			cachedStartupState = readEmbarkState(ctx);
			startupStateLoaded = true;
		}
		return cachedStartupState;
	}

	/** Persist only transitions and keep the active session's cache in sync. */
	function saveStartupState(ctx, state) {
		if (!persistEmbarkState(pi, ctx, state)) return false;
		startupSessionId = ctx.sessionManager.getSessionId();
		cachedStartupState = state;
		startupStateLoaded = true;
		return true;
	}

	function invalidateStartupState() {
		startupStateLoaded = false;
		startupSessionId = undefined;
		cachedStartupState = undefined;
	}

	for (const event of ["session_switch", "session_branch", "session_tree"]) {
		pi.on(event, invalidateStartupState);
	}

	/**
	 * The title gate's answer for a call that needs the session titled: whether
	 * to let it through. "Set on purpose" is a recorded title call, or a current
	 * name already in one of `session-title`'s forms (what lets a session
	 * `embark` created with a title claim without renaming itself). Where the
	 * context exposes no name reader and no title call is recorded, the gate
	 * cannot tell, and a block the model could only cure by renaming its parent
	 * session is the worse failure, so the call is allowed and the operator told.
	 */
	function titleGateAllows(ctx) {
		const sessionId = ctx?.sessionManager?.getSessionId?.();
		if (typeof sessionId === "string" && sessionId && titledSessions.has(sessionId)) return true;
		const sessionManager = ctx?.sessionManager;
		if (typeof sessionManager?.getSessionName !== "function") {
			console.error(
				"daily-driver: title gate could not read the session name and no " +
					"title call is recorded; the call was allowed",
			);
			return true;
		}
		const name = sessionManager.getSessionName();
		return typeof name === "string" && TITLE_FORMS.some((form) => form.test(name));
	}

	/** Idempotently cancel a live trigger. Clean false otherwise. */
	function cancelTrigger(triggerId) {
		if (typeof triggerId !== "string" || triggerId.length === 0) {
			return false;
		}
		const entry = TRIGGERS.get(triggerId);
		if (!entry) {
			// Unknown, or already fired (firing removed the entry). Either
			// way there is nothing live to cancel — clean false, never throws.
			return false;
		}
		TRIGGERS.delete(triggerId);
		try {
			entry.ctx.clearTimer(entry.handle);
		} catch {
			// The runtime may already have cleared the timer (e.g. shutdown).
			// Nothing left to do; the entry is gone either way.
		}
		return true;
	}

	const legacyRetries = new Map();
	let legacyLifecycle = 0;

	function cancelLegacyRetry(identity, token) {
		const entry = legacyRetries.get(identity);
		if (!entry || token && entry.token !== token) return;
		entry.ctx.clearTimer(entry.handle);
		legacyRetries.delete(identity);
	}

	function dispatchLegacyWake(ctx, delivery) {
		if (delivery.authorized || delivery.pending) {
			const identity = delivery.identity;
			const existing = legacyRetries.get(identity);
			if (!existing || existing.token !== delivery.token) {
				cancelLegacyRetry(identity);
				const lifecycle = legacyLifecycle;
				const session = ctx.sessionManager.getSessionId();
				const handle = ctx.setTimeout(async () => {
					if (legacyRetries.get(identity)?.handle !== handle) return;
					legacyRetries.delete(identity);
					if (lifecycle !== legacyLifecycle || ctx.sessionManager.getSessionId() !== session) return;
					const retry = await prSupervisor.legacyWake(identity,"retry",delivery.token,delivery.epoch);
					if (lifecycle !== legacyLifecycle || ctx.sessionManager.getSessionId() !== session) return;
					dispatchLegacyWake(ctx,retry);
				}, Math.max(1,Math.ceil(delivery.deadline*1000-Date.now())));
				legacyRetries.set(identity,{ctx,handle,token:delivery.token});
			}
		}
		if (delivery.authorized) {
			pi.sendUserMessage(`DAILY_DRIVER_PR_LEGACY ${delivery.identity} ${delivery.epoch} ${delivery.token}\n${delivery.context.message}`,
				{deliverAs:"followUp",attribution:"agent"});
		} else if (delivery.error) {
			console.error("daily-driver: legacy PR wake retry limit reached; owner recovery required");
		}
	}

	function scheduleReminder(ctx, params) {
		const triggerId = newTriggerId();
		const dueAt = Date.now() + params.delaySeconds * 1000;
		const lifecycle = legacyLifecycle;
		const handle = ctx.setTimeout(async () => {
			TRIGGERS.delete(triggerId);
			if (params.identity && prSupervisor) {
				const session = ctx.sessionManager.getSessionId();
				const admitted = await prSupervisor.legacyWake(params.identity,"admit",undefined,undefined,
					{message:params.message,delaySeconds:params.delaySeconds});
				if (lifecycle === legacyLifecycle && ctx.sessionManager.getSessionId() === session) dispatchLegacyWake(ctx,admitted);
				return;
			}
			pi.sendMessage({customType: REMINDER_CUSTOM_TYPE, content:params.message,
				display:true, attribution:"user"}, {deliverAs:"followUp",triggerTurn:true});
		}, params.delaySeconds * 1000);
		TRIGGERS.set(triggerId, {ctx,handle,params,dueAt,message:params.message,delaySeconds:params.delaySeconds,identity:params.identity});
		return triggerId;
	}
	const prSupervisor = installPrSupervisorTools(pi, {
		currentIssue(ctx) {
			const issue = undertakingRouting.describe(ctx).undertaking?.issue;
			return undertakingRouting.ownsIssue(ctx, issue) ? issue : null;
		},
		authorizesIssue: (ctx, issue) => undertakingRouting.ownsIssue(ctx, issue),
		inspectWatches: (ctx,identity) => watchContinuations.inspectPr(ctx,identity),
		prTimers(ctx, identity) {
			// Tagged reminders are this PR's; an untagged one naming the PR may be.
			const [host, owner, repository, number] = identity.split("/");
			const escape = value => value.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&");
			// The number ends at a non-digit, so PR #1 does not match #12.
			const names = new RegExp(`(?:${[identity, `${host}/${owner}/${repository}/pull/${number}`,
				`${owner}/${repository}#${number}`].map(escape).join("|")})(?![0-9])`, "u");
			const session = ctx.sessionManager.getSessionId();
			const tagged = [], possible = [];
			for (const [id, entry] of TRIGGERS) {
				if (entry.ctx.sessionManager.getSessionId() !== session) continue;
				if (entry.params.identity === identity || entry.params.pr === identity) tagged.push(id);
				else if (!entry.params.identity && names.test(String(entry.message ?? "").toLowerCase())) possible.push(id);
			}
			return {tagged, possible};
		},
		stopWatches: (ctx,identity) => {
			cancelLegacyRetry(identity);
			return watchContinuations.stopPr(ctx,identity);
		},
		restoreWatches: (ctx,watches) => watchContinuations.restorePr(ctx,watches),
		takeTimers(ids, ctx, {cancel = true, identity} = {}) {
			const entries = ids.map(id => {
				const entry = TRIGGERS.get(id);
				if (!entry || entry.ctx.sessionManager.getSessionId() !== ctx.sessionManager.getSessionId()) {
					throw new Error("A legacy reminder is unknown or queued; drain it before transfer");
				}
				if (identity) entry.params.identity = identity;
				return {id,message:entry.message,delaySeconds:entry.delaySeconds,dueAt:entry.dueAt};
			});
			if (cancel) for (const entry of entries) cancelTrigger(entry.id);
			return entries;
		},
		restoreTimers(timers, ctx) {
			return timers.map(params => {
				const existing = [...TRIGGERS].find(([,entry]) =>
					entry.ctx.sessionManager.getSessionId() === ctx.sessionManager.getSessionId() &&
					entry.params.identity === params.identity && entry.params.message === params.message &&
					entry.params.dueAt === params.dueAt);
				return existing?.[0] ?? scheduleReminder(ctx, {...params,
					delaySeconds:params.dueAt ? Math.max(1,Math.ceil((params.dueAt-Date.now())/1000)) : params.delaySeconds});
			});
		},
	});
	if (prSupervisor) installPrSupervisionInbox(pi, prSupervisor);
	const conflictTool = installPrConflictTool(pi, {
		async ownerFor(ctx, identity, signal) {
			const session = ctx.sessionManager.getSessionId();
			if (prSupervisor) return prSupervisor.conflictOwner(identity, ctx, signal);
			const {active, suspended} = watchContinuations.inspectPr(ctx, identity);
			if (suspended.length || active.length !== 1) return undefined;
			const [{state, registrationId}] = active;
			if (state.holds.length || !undertakingRouting.ownsIssue(ctx, state.ownerIssue)) return undefined;
			return {session, registrationId, issue:state.ownerIssue, worktree:state.worktree, branch:state.branch};
		},
	});
	let legacyWakeToken;
	function clearLegacyRetries() {
		legacyLifecycle++;
		for (const identity of legacyRetries.keys()) cancelLegacyRetry(identity);
		legacyWakeToken = undefined;
	}
	for (const event of ["session_start","session_switch","session_branch","session_tree"]) {
		pi.on(event, (_event,ctx) => {
			clearLegacyRetries();
			if (!prSupervisor) return;
			const lifecycle = legacyLifecycle;
			const session = ctx.sessionManager.getSessionId();
			return prSupervisor.recoverLegacy(session).then(deliveries => {
				if (lifecycle !== legacyLifecycle || ctx.sessionManager.getSessionId() !== session) return;
				for (const delivery of deliveries) dispatchLegacyWake(ctx,{...delivery,pending:true,authorized:false});
			});
		});
	}
	pi.on("session_shutdown",clearLegacyRetries);
	pi.on("before_agent_start", (event, ctx) => {
		const match = event.prompt?.match(/DAILY_DRIVER_PR_LEGACY (\S+) (\d+) (\S+)/);
		legacyWakeToken = match ? {identity:match[1],epoch:Number(match[2]),token:match[3]} : undefined;
		if (!legacyWakeToken || !prSupervisor) return;
		const {identity,token,epoch} = legacyWakeToken;
		return prSupervisor.legacyWake(identity,"start",token,epoch).then(result => {
			if (result.authorized) cancelLegacyRetry(identity,token);
			if (!result.authorized) return ctx.abort();
		});
	});
	pi.on("before_agent_start", (event, ctx) => {
		const instructions = getModelInstructions(ctx.model?.id);
		if (!instructions || !Array.isArray(event.systemPrompt) || event.systemPrompt.includes(instructions)) return;
		return {systemPrompt:[...event.systemPrompt,instructions]};
	});
	pi.on("tool_call", () => {
		if (!legacyWakeToken || !prSupervisor) return;
		const {identity,token,epoch} = legacyWakeToken;
		return prSupervisor.legacyWake(identity,"check",token,epoch).then(result => {
			if (!result.authorized) return {block:true,reason:result.reason ?? "Legacy PR wake was stopped or transferred; do no work"};
		});
	});
	pi.on("agent_end", event => {
		if (event.willContinue || !legacyWakeToken || !prSupervisor) return;
		const {identity,token,epoch} = legacyWakeToken;
		legacyWakeToken = undefined;
		return prSupervisor.legacyWake(identity,"finish",token,epoch);
	});

	// Extension state is read from the active branch for each event. This keeps
	// a resumed session recoverable without sharing a process-global target.
	const pendingIssueReads = new Map();

	// Provider preparation also sees queued reminders. Only external command
	// input may restart the gate; command-like reminder text is not an order.
	pi.on("input", (event, ctx) => {
		if (event?.source !== "interactive" && event?.source !== "rpc") return;
		const target = explicitEmbarkTarget(event.text);
		if (ctx?.agent?.kind === "sub") return;
		if (ctx?.agent?.kind !== "main") {
			if (target) {
				console.error("daily-driver: Omp embark title enforcement unavailable; legacy title gate remains active");
			}
			return;
		}
		if (target) {
			pendingIssueReads.clear();
			saveStartupState(ctx, { status: "awaiting", target });
			return;
		}
		if (supersedingWorkflow(event.text)) {
			pendingIssueReads.clear();
			saveStartupState(ctx, { status: "inactive" });
		}
	});

	pi.on("tool_result", (event, ctx) => {
		const expected = pendingIssueReads.get(event.toolCallId);
		if (!expected || event.toolName !== expected.toolName) return;
		pendingIssueReads.delete(event.toolCallId);
		if (expected.toolName === "read" ? event.input?.path !== expected.path : event.input?.command !== expected.command) return;
		if (event.isError || (expected.toolName === "bash" && event.details?.exitCode !== 0)) return;
		const state = startupState(ctx);
		if (!state || state.status !== "awaiting") return;
		const text = Array.isArray(event.content)
			? event.content.map((part) => part?.type === "text" ? part.text : "").join("\n")
			: "";
		if (/stale cached? (?:issue )?data|stale cache|live github refresh failed|cached and may be stale/iu.test(text)) {
			return {
				content: [
					...event.content,
					{
						type: "text",
						text: "\nThis cached issue result is stale and does not satisfy the required identity read. Refresh the same issue:// target and use the successful current result.",
					},
				],
			};
		}
		const metadata = expected.toolName === "read" ? issueMetadata(event.content) : ghIssueMetadata(event.content);
		if (!metadata || metadata.number !== state.target.number ||
			(expected.repository && metadata.repository !== expected.repository) ||
			(state.target.repository && metadata.repository !== state.target.repository.toLowerCase())) {
			return {
				content: [
					...event.content,
					{
						type: "text",
						text: "\nThis result does not contain matching, complete metadata for the requested issue. Read the requested issue before dispatch.",
					},
				],
			};
		}
		if (!metadata.labels.some((label) => ["epic", "discovery"].includes(label.toLowerCase()))) {
			saveStartupState(ctx, { status: "inactive" });
			return undefined;
		}
		const status = matchesEpicTitle(ctx?.sessionManager?.getSessionName?.(), metadata.number)
			? "satisfied"
			: "required";
		saveStartupState(ctx, {
			status,
			target: {
				number: metadata.number,
				title: metadata.title,
				url: metadata.url,
				repository: metadata.repository,
				requestedRepository: state.target.repository,
			},
		});
		if (status === "required") {
			return {
				content: [
					...event.content,
					{
						type: "text",
						text: `\nSet this session's title to \`${EMBARK_TITLE_PREFIX}${metadata.number} <shortened epic title>\` before dispatch or claims. Use \`session-title\`; the issue title is ${JSON.stringify(metadata.title)}.`,
					},
				],
			};
		}
		return undefined;
	});

	// Deny preferences and repository boundaries at execution time: unlike an
	// instruction, a blocked call cannot be ignored by a weaker model.
	pi.on("tool_call", (event, ctx) => {
		const parseShell = createShellParseLookup();
		if (event.toolName === "ask") {
			return { block: true, reason: ASK_BLOCK_REASON };
		}
		try {
			const violation = taskWorktreeViolation(event, ctx?.cwd, parseShell);
			if (violation) {
				return {
					block: true,
					reason: taskWorktreeBlockReason(event, violation),
				};
			}
		} catch (err) {
			if (err instanceof UnanchoredPathError) {
				return { block: true, reason: UNANCHORED_PATH_BLOCK_REASON };
			}
			if (err instanceof UnreadableCommandError) {
				// Every classification cause is a fixed string, not a user operand.
				return {
					block: true,
					reason: `${UNREADABLE_COMMAND_BLOCK_REASON}\nClassification: ${err.message}`,
				};
			}
			if (!(err instanceof GitUnavailableError)) throw err;
			// Say so on stderr as well as to the model: an operator must be able
			// to tell a guarded session from one whose guard cannot run.
			console.error(
				`daily-driver: worktree guard could not run: ${err.message}`,
			);
			return { block: true, reason: GIT_UNAVAILABLE_BLOCK_REASON };
		}
		const startup = ctx?.agent?.kind === "main" ? startupState(ctx) : null;
		if (startup?.status === "awaiting") {
			const path = event.input?.path;
			const target = event.toolName === "read" && typeof path === "string" &&
				/^issue:\/\//iu.test(path)
				? parseEmbarkReference(path)
				: null;
			const requestedRepository = startup.target.repository?.toLowerCase();
			const readRepository = target?.repository?.toLowerCase();
			if (target?.number === startup.target.number &&
				readRepository === requestedRepository &&
				typeof event.toolCallId === "string") {
				pendingIssueReads.set(event.toolCallId, { toolName: "read", path });
				return undefined;
			}
			const repository = event.toolName === "bash"
				? embarkGhIssueRead(event.input?.command, startup.target, parseShell) : null;
			if (repository && typeof event.toolCallId === "string") {
				pendingIssueReads.set(event.toolCallId, { toolName: "bash", command: event.input.command, repository });
				return undefined;
			}
		}
		if (startup?.status === "awaiting" &&
			(event.toolName === "daily_driver_set_session_title" ||
				(event.toolName === "write" && event.input?.path === "xd://daily_driver_set_session_title"))) {
			return { block: true, reason: embarkTitleReason(startup) };
		}
		if (startup?.status === "required" &&
			event.toolName === "write" &&
			event.input?.path === "xd://daily_driver_set_session_title") {
			let title;
			try {
				title = JSON.parse(event.input.content)?.title;
			} catch {
				title = undefined;
			}
			if (!matchesEpicTitle(title, startup.target.number)) {
				return { block: true, reason: embarkTitleReason(startup) };
			}
		}
		if (["awaiting", "required"].includes(startup?.status) &&
			(needsTitle(event, true, parseShell) || mutatingLanguageServer(event))) {
			return { block: true, reason: embarkTitleReason(startup) };
		}
		// After the worktree check: the session's first issue comment and first
		// dispatch wait for a title that was set on purpose.
		if (needsTitle(event, false, parseShell) && !titleGateAllows(ctx)) {
			return { block: true, reason: TITLE_BLOCK_REASON };
		}
		if (
			event.toolName === "bash" &&
			typeof event.input?.command === "string" &&
			runsGitHubBodyWrite(event.input.command, parseShell)
		) {
			return { block: true, reason: GITHUB_WRITE_BLOCK_REASON };
		}
		return undefined;
	});
	pi.registerTool({
		name: "daily_driver_gh_write",
		label: "Write to GitHub with attribution",
		description:
			"Run a body-bearing `gh` write without a shell, adding and deduplicating session provenance. " +
			"Use other routes for reads and non-body operations.",
		parameters: z.object({
			args: z.array(z.string()).min(1).describe("Arguments passed to `gh`, excluding the `gh` executable"),
			stdin: z.string().optional().describe("Optional standard input, used when a supported body source is `-`"),
			cwd: z.string().optional().describe("Absolute working directory for body-file resolution and the `gh` process"),
			reviewerModel: z.string().optional().describe("Observed reviewer model, or unreported when unknown"),
			reviewerProvider: z.string().optional().describe("Observed reviewer provider, when known"),
			reviewerSession: z.string().optional().describe("Observed reviewer session, when known"),
		}),
		execute: async (_toolCallId, params, signal, _onUpdate, ctx) => {
			try {
				if (isGitHubReviewCreate(params.args)) {
					throw new Error(
						"Review creation through `daily_driver_gh_write` is blocked. " +
						"Call `daily_driver_post_review` with `pr`, `commitId`, `body`, and optional `comments`.",
					);
				}
				const reviewer = params.reviewerModel === undefined ? undefined : {
					model: params.reviewerModel, provider: params.reviewerProvider, session: params.reviewerSession,
				};
				const result = await runGitHubWrite(params.args, params.stdin, ctx, signal, reviewer, params.cwd);
				let supervisionError;
				let registration;
				if (result.code === 0 && prSupervisor) {
					try {
						const url = await prSupervisor.afterWrite(params.args, result.stdout, ctx, signal);
						if (url) registration = {url, registered:true};
					} catch (error) {
						// The external write completed; only registration is retried, never the write.
						registration = {url:error.url, registered:false};
						supervisionError = `PR write succeeded${error.url ? ` (${error.url})` : ""}, but supervision registration failed. ` +
							"Retry registration only with daily_driver_pr_supervise and the exact PR URL; do not repeat the write.";
					}
				}
				const content = [];
				if (result.stdout) content.push({ type: "text", text: result.stdout });
				if (result.stderr) content.push({ type: "text", text: result.stderr });
				if (supervisionError) content.push({type:"text",text:supervisionError});
				return {
					content,
					details: {
						exitCode: result.code,
						signal: result.signal,
						stdout: result.stdout,
						stderr: result.stderr,
						...(registration ? { supervision: registration } : {}),
					},
					...(result.code === 0 ? {} : { isError: true }),
				};
			} catch (error) {
				return {
					content: [{ type: "text", text: `GitHub write failed: ${error.message}` }],
					isError: true,
				};
			}
		},
	});

	pi.registerTool({
		name: "daily_driver_post_review",
		label: "Post a pull request review",
		description:
			"Post an attributed GitHub `COMMENT` review with optional inline findings. " +
			"Rejects a moved `commitId`; provenance covers the body and comments.",
		parameters: z.object({
			pr: z.string().describe("Pull request URL, or a number resolved in the current repository"),
			commitId: z.string().describe("Reviewed head commit SHA, 40–64 hexadecimal characters"),
			body: z.string().describe("Review summary recording verdict, scope, and coverage limits"),
			comments: z.array(z.object({
				path: z.string().describe("Changed file path in the pull request diff"),
				side: z.string().describe("Diff side for the finding: LEFT or RIGHT"),
				line: z.number().int().min(1).describe("Line in the reviewed commit"),
				startLine: z.number().int().min(1).optional().describe("First line of a multi-line finding"),
				startSide: z.string().optional().describe("Diff side for startLine: LEFT or RIGHT"),
				body: z.string().describe("Inline finding text"),
			})).optional().describe("Line-specific findings anchored to the diff"),
		}),
		execute: async (_toolCallId, params, signal, _onUpdate, ctx) => {
			try {
				const review = await postReview(params, signal, ctx);
				return {
					content: [{ type: "text", text: review.htmlUrl }],
					details: review,
				};
			} catch (error) {
				return {
					content: [{ type: "text", text: `Review submission failed: ${error.message}` }],
					details: { code: typeof error.code === "string" ? error.code : "review_failed" },
					isError: true,
				};
			}
		},
	});

	pi.registerTool({
		name: "daily_driver_first_readiness",
		label: "Publish first readiness report",
		description:
			"Publish or find a draft PR's first readiness report; does not assess the gate or mark ready.",
		parameters: z.object({
			issue: z.number().int().min(1).describe("Issue number for the undertaking"),
			pr: z.number().int().min(1).describe("Pull request number receiving the report"),
		}),
		execute: async (_toolCallId, params, signal, _onUpdate, ctx) => {
			try {
				const resolved = await readGitHubJson(["pr", "view", String(params.pr), "--json", "url"], ctx, signal);
				const target = pullRequestIdentity(resolved.url);
				if (target.number !== params.pr) throw new Error(`Pull request identity returned #${target.number}, expected #${params.pr}.`);
				const key = JSON.stringify([target.identity, params.issue]);
				const previous = firstReadinessQueues.get(key) ?? Promise.resolve();
				const operation = previous.then(() => {
					signal?.throwIfAborted();
					return firstReadiness(params, signal, ctx, target);
				});
				const tail = operation.then(() => {}, () => {});
				firstReadinessQueues.set(key, tail);
				let result;
				try { result = await operation; }
				finally { if (firstReadinessQueues.get(key) === tail) firstReadinessQueues.delete(key); }
				return {
					content: [{ type: "text", text: `First-readiness report ${result.status}.` }],
					details: result,
				};
			} catch (error) {
				return {
					content: [{ type: "text", text: `First-readiness report failed: ${error.message}` }],
					isError: true,
				};
			}
		},
	});

	pi.registerTool({
		name: "daily_driver_commit_message",
		label: "Prepare commit attribution",
		description:
			"Prepare an attributed commit body in `details.body` for a commit, merge, or squash. " +
			"Does not stage, commit, push, merge, or change settings.",
		parameters: z.object({
			body: z.string().describe("Substantive commit body, including any existing trailers"),
			sourceMessages: z.array(z.string()).optional().describe("Complete source commit messages in source order for squash attribution"),
			coAuthor: z.string().optional().describe("Verbatim Name <address> identity positively verified in the user's Omp configuration; omit when unavailable"),
		}),
		execute: async (_toolCallId, params, _signal, _onUpdate, ctx) => {
			const prepared = prepareCommitMessage(params, ctx);
			return {
				content: [{ type: "text", text: prepared.body }],
				details: prepared,
			};
		},
	});

	pi.registerTool({
		name: "daily_driver_set_session_title",
		label: "Set session title",
		description:
			"Set the title of the current session. Use it to keep the session " +
			"name meaningful while work is under way, so the session list shows " +
			"what this session is for. `title` is plain text, never a serialized " +
			"JSON argument object: pass the title itself here, quote it as one " +
			"plain positional argument in a shell command, and use `-j`/`--json` " +
			"only to supply the shell command's JSON argument object.",
		parameters: z.object({
			title: z.string().describe(
				"The new session title as plain text; a serialized JSON object or " +
				"array is rejected",
			),
		}),
		execute: async (_toolCallId, params, _signal, _onUpdate, ctx) => {
			const serialized = serializedTitleArgument(params.title);
			if (serialized) {
				return {
					content: [
						{
							type: "text",
							text: serializedTitleReason(Array.isArray(serialized) ? "array" : "object"),
						},
					],
					details: { titled: null, rejected: true },
					isError: true,
				};
			}
			const startup = ctx?.agent?.kind === "main" ? startupState(ctx) : null;
			if (startup?.status === "required" && !matchesEpicTitle(params.title, startup.target.number)) {
				return {
					content: [
						{
							type: "text",
							text: `Title rejected. The active epic requires \`${EMBARK_TITLE_PREFIX}${startup.target.number} <shortened epic title>\`; the session name was not changed.`,
						},
					],
					details: { titled: null, rejected: true },
					isError: true,
				};
			}
			await pi.setSessionName(params.title);
			if (startup?.status === "required") {
				if (matchesEpicTitle(ctx?.sessionManager?.getSessionName?.(), startup.target.number)) {
					saveStartupState(ctx, { ...startup, status: "satisfied" });
				}
			} else {
				const manager = ctx?.sessionManager;
				const applied = manager?.getSessionName?.();
				const sessionId = manager?.getSessionId?.();
				if (applied === params.title) {
					if (typeof sessionId === "string" && sessionId) titledSessions.add(sessionId);
				} else {
					return {
						content: [{ type: "text", text: `Title rejected. The session name did not change to \`${params.title}\`; the session was not admitted.` }],
						details: { titled: null, rejected: true },
						isError: true,
					};
				}
			}
			return {
				content: [{ type: "text", text: `Session titled: ${params.title}` }],
				details: { titled: params.title },
			};
		},
	});

	// The read half of the session surface. Claude Code answers
	// `mcp__Claude_Code_Remote__get_session`; Omp has no such call, and before
	// this tool it had no model-readable route to its own session id at all —
	// which made an undertake claim comment invent "session: unavailable"
	// diagnostics about a surface that does exist. The id lives in the
	// session manager, and the tool `ctx` exposes it read-only.
	pi.registerTool({
		name: "daily_driver_get_session",
		label: "Get session info",
		description:
			"Read this session's own id, name, and model. The id is what an " +
			"undertake claim comment records; the name and model are the " +
			"session's current values.",
		parameters: z.object({}),
		execute: async (_toolCallId, _params, _signal, _onUpdate, ctx) => {
			const model = ctx.model?.id ?? null;
			const info = {
				sessionId: ctx.sessionManager.getSessionId(),
				sessionName: ctx.sessionManager.getSessionName() ?? null,
				model,
				...undertakingRouting.describe(ctx),
			};
			return {
				content: [
					{
						type: "text",
						text: `Session ${info.sessionId}${info.sessionName ? ` (${info.sessionName})` : ""}, model ${model ?? "unknown"}`,
					},
				],
				details: info,
			};
		},
	});

	pi.registerTool({
		name: "daily_driver_schedule",
		label: "Schedule a reminder",
		description:
			"Schedule a reminder in this session, delivered as a follow-up " +
			"message after delaySeconds. Returns a triggerId you can pass to " +
			"daily_driver_cancel_schedule to cancel it before it fires.",
		parameters: z.object({
			delaySeconds: z
				.number()
				.int()
				.min(1)
				.max(86400)
				.describe("Seconds until the reminder fires, 1 to 86400"),
			message: z.string().describe("The reminder text to deliver"),
			prUrl: z.string().optional().describe("Exact PR URL this reminder maintains, so a supervision handoff can account for it"),
		}),
		execute: async (_toolCallId, params, _signal, _onUpdate, ctx) => {
			const {prUrl, ...reminder} = params;
			if (prUrl !== undefined) {
				reminder.pr = pullRequestIdentity(prUrl).identity;
				if (!await allowLegacyPr(ctx, reminder.pr, _signal, rmbAvailability)) {
					throw new Error("Remembrancer owns this PR; do not schedule an independent reminder");
				}
			}
			const triggerId = scheduleReminder(ctx, reminder);
			return {
				content: [
					{
						type: "text",
						text: `Scheduled in ${params.delaySeconds}s as ${triggerId}`,
					},
				],
				details: { triggerId },
			};
		},
	});

	pi.registerTool({
		name: "daily_driver_cancel_schedule",
		label: "Cancel a scheduled reminder",
		description:
			"Idempotently cancel a reminder previously returned by " +
			"daily_driver_schedule. Returns whether a live trigger was " +
			"cancelled.",
		parameters: z.object({
			triggerId: z.string().describe("The triggerId to cancel"),
		}),
		execute: async (_toolCallId, params, _signal, _onUpdate, _ctx) => {
			const cancelled = cancelTrigger(params.triggerId);
			return {
				content: [
					{
						type: "text",
						text: cancelled
							? `Cancelled trigger ${params.triggerId}`
							: `No live trigger ${params.triggerId} to cancel`,
					},
				],
				details: { cancelled },
			};
		},
	});

	// Managed timers are cleared automatically on shutdown by the runtime;
	// this just forgets our per-trigger bookkeeping so nothing stale survives.
	pi.on("session_shutdown", () => {
		TRIGGERS.clear();
	});
}
