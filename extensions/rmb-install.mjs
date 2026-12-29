import { execFile } from "node:child_process";
import { access, link, lstat, mkdir, mkdtemp, rm, stat } from "node:fs/promises";
import { constants } from "node:fs";
import { promisify } from "node:util";
import { dirname, isAbsolute, join } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const crate = fileURLToPath(new URL("../rmb", import.meta.url));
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

async function install(path, env, homePath, runCargo) {
	const binDir = dirname(path);
	let stage;
	try {
		await mkdir(binDir, { recursive: true }).catch(error => {
			throw new Error(`could not create the managed rmb directory (${error.code ?? "error"}); check permissions and reload Omp`);
		});
		stage = await mkdtemp(join(binDir, ".daily-driver-rmb-")).catch(error => {
			throw new Error(`could not create a private rmb staging directory (${error.code ?? "error"}); check permissions and reload Omp`);
		});
		const targetDir = join(env.XDG_CACHE_HOME || join(homePath, ".cache"), "daily-driver", "rmb-target");
		await mkdir(targetDir, { recursive: true, mode: 0o700 }).catch(error => {
			throw new Error(`could not create the private rmb build cache (${error.code ?? "error"}); check permissions and reload Omp`);
		});
		const candidate = join(stage, "bin", "rmb");
		try {
			await runCargo("cargo", ["install", "--locked", "--path", crate, "--root", stage], {
				cwd: crate,
				env: { ...env, HOME: homePath, CARGO_TARGET_DIR: targetDir },
				maxBuffer: 4 * 1024 * 1024,
			});
		} catch (error) {
			if (error?.code === "ENOENT" && String(error?.syscall ?? "").startsWith("spawn")) {
				throw new Error("Cargo is unavailable; install Rust and Cargo, then reload Omp");
			}
			const detail = typeof error?.code === "number" ? ` (exit ${error.code})` : error?.code === "EACCES" ? " (Cargo is not executable)" : "";
			throw new Error(`Cargo could not build Remembrancer${detail}; check the Rust toolchain and reload Omp`);
		}
		try {
			if (await inspectEntry(candidate, "staged rmb") !== "executable") throw new Error("not executable");
		} catch {
			throw new Error("Cargo did not produce an executable rmb; check the Rust toolchain and reload Omp");
		}
		try {
			await link(candidate, path);
		} catch (error) {
			if (error.code !== "EEXIST") {
				throw new Error(`could not publish rmb at the managed path (${error.code ?? "error"}); check permissions and reload Omp`);
			}
			try {
				if (await inspectEntry(path, "the managed rmb path") === "executable") return path;
			} catch (winnerError) {
				throw new Error(`${winnerError.message}; fix or remove that entry and reload Omp`);
			}
			throw new Error("a concurrent rmb publication disappeared before validation; reload Omp to try again");
		}
		return path;
	} finally {
		if (stage) await rm(stage, { recursive: true, force: true }).catch(() => {});
	}
}

async function resolve(path, managed, env, homePath, runCargo) {
	try {
		if (await inspectEntry(path, managed ? "the managed rmb path" : "DAILY_DRIVER_RMB") === "executable") return path;
		if (!managed) throw new Error("DAILY_DRIVER_RMB does not name an executable");
		return await install(path, env, homePath, runCargo);
	} catch (error) {
		throw new RmbAvailabilityError(`Remembrancer unavailable: ${error.message}`);
	}
}

/**
 * Create one load-scoped shared availability result, cancellation-aware waiters
 * and a warn-once reporter. Session context is supplied only when reporting.
 */
export function createRmbAvailability({ path, env = process.env, home = () => homedir(), runCargo = run, managed } = {}) {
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
				? resolve(choice.path, choice.managed, env, choice.home, runCargo)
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
