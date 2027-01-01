import { execFile } from "node:child_process";
import { access, lstat, stat } from "node:fs/promises";
import { constants } from "node:fs";
import { promisify } from "node:util";
import { isAbsolute, join } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const plugin = fileURLToPath(new URL("..", import.meta.url));
const installer = fileURLToPath(new URL("../scripts/rmb_release.py", import.meta.url));
const CANCELLED = "Omp agent changed or cancelled rmb request";

/** Marks a load-time availability failure, distinct from post-start rmb runtime errors. */
export class RmbAvailabilityError extends Error {
	constructor(message) {
		super(message);
		this.name = "RmbAvailabilityError";
	}
}

// Only a missing directory entry is "absent". A broken symlink has an lstat entry
// and is rejected in place rather than treated as permission to install.
async function inspectEntry(path, label) {
	try {
		await lstat(path);
	} catch (error) {
		if (error.code === "ENOENT") return "absent";
		throw new Error(`${label} could not be inspected (${error.code ?? "error"})`);
	}
	let info;
	try {
		info = await stat(path);
	} catch (error) {
		if (error.code === "ENOENT") throw new Error(`${label} is a broken symlink`);
		throw new Error(`${label} could not be inspected (${error.code ?? "error"})`);
	}
	if (!info.isFile()) throw new Error(`${label} is not a regular file`);
	try {
		await access(path, constants.X_OK);
	} catch {
		throw new Error(`${label} exists but is not executable`);
	}
	return "executable";
}

async function install(path, env, homePath, runInstaller) {
	try {
		await runInstaller("python3", [installer, plugin, path], {
			cwd: plugin,
			env: { HOME: homePath, PATH: env.PATH, LANG: env.LANG || "C", PYTHONNOUSERSITE: "1" },
			maxBuffer: 1024 * 1024,
		});
		if (await inspectEntry(path, "the managed rmb path") !== "executable") throw new Error("missing executable");
		return path;
	} catch (error) {
		const message = typeof error.stderr === "string" ? error.stderr.trim() : "";
		throw new Error(message && !message.includes("\n") && message.length < 300
			? message : "verified release installation failed; check release availability and reload Omp");
	}
}

async function resolve(path, managed, env, homePath, runInstaller) {
	try {
		const state = await inspectEntry(path, managed ? "the managed rmb path" : "DAILY_DRIVER_RMB");
		if (!managed) {
			if (state === "executable") return path;
			throw new Error("DAILY_DRIVER_RMB does not name an executable");
		}
		return await install(path, env, homePath, runInstaller);
	} catch (error) {
		throw new RmbAvailabilityError(`Remembrancer unavailable: ${error.message}`);
	}
}

/**
 * Create one load-scoped shared availability result, cancellation-aware waiters
 * and a warn-once reporter. Session context is supplied only when reporting.
 */
export function createRmbAvailability({ path, env = process.env, home = () => homedir(), runInstaller = run, managed } = {}) {
	let result;
	let warningSent = false;
	let selected;

	function location() {
		if (!selected) {
			const selectedPath = path ?? env.DAILY_DRIVER_RMB ?? join(home(), ".cargo/bin/rmb");
			selected = {
				path: selectedPath,
				home: home(),
				managed: managed ?? (path !== undefined || env.DAILY_DRIVER_RMB === undefined),
			};
		}
		return selected;
	}

	function ensureAvailable() {
		if (!result) {
			const choice = location();
			result = isAbsolute(choice.path)
				? resolve(choice.path, choice.managed, env, choice.home, runInstaller)
				: Promise.reject(new RmbAvailabilityError("Remembrancer unavailable: selected rmb path (DAILY_DRIVER_RMB) must be an absolute executable path"));
			// The shared result outlives cancelled waiters and lifecycle shutdowns.
			result.catch(() => {});
		}
		return result;
	}

	function waitForAvailability(signal) {
		const pending = ensureAvailable();
		if (!signal) return pending;
		if (signal.aborted) return Promise.reject(new Error(CANCELLED));
		return new Promise((resolveResult, reject) => {
			const cancel = () => {
				signal.removeEventListener("abort", cancel);
				reject(new Error(CANCELLED));
			};
			signal.addEventListener("abort", cancel, { once: true });
			pending.then(value => {
				signal.removeEventListener("abort", cancel);
				resolveResult(value);
			}, error => {
				signal.removeEventListener("abort", cancel);
				reject(error);
			});
		});
	}

	function reportUnavailable(ctx, error) {
		if (warningSent || !ctx || !error?.message || error.message === CANCELLED || !error.message.startsWith("Remembrancer unavailable:")) return;
		warningSent = true;
		try { ctx.ui?.notify?.(error.message, "error"); } catch { /* A UI failure must not break lifecycle handling. */ }
	}

	return { ensureAvailable, waitForAvailability, reportUnavailable };
}
