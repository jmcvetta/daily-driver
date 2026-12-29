import { execFile } from "node:child_process";
import { access, link, mkdir, mkdtemp, rm, stat } from "node:fs/promises";
import { constants } from "node:fs";
import { promisify } from "node:util";
import { dirname, isAbsolute, join } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const crate = fileURLToPath(new URL("../rmb/", import.meta.url));
const CANCELLED = "Omp agent changed or cancelled rmb request";

async function executable(path) {
	let info;
	try {
		info = await stat(path);
	} catch (error) {
		if (error.code === "ENOENT") return false;
		throw new Error("the managed rmb path could not be inspected");
	}
	if (!info.isFile()) throw new Error("the managed rmb path is not a regular file");
	try {
		await access(path, constants.X_OK);
		return true;
	} catch {
		throw new Error("the managed rmb path exists but is not executable");
	}
}

async function install(path, runCargo) {
	let stage;
	try {
		await mkdir(dirname(path), { recursive: true });
		stage = await mkdtemp(join(dirname(path), ".daily-driver-rmb-"));
		await runCargo("cargo", ["install", "--locked", "--path", crate, "--root", stage], {
			cwd: crate, env: { ...process.env, CARGO_TARGET_DIR: join(stage, "target") },
			maxBuffer: 1024 * 1024,
		});
		const candidate = join(stage, "bin", "rmb");
		if (!await executable(candidate)) throw new Error("Cargo did not produce an executable rmb");
		try {
			await link(candidate, path);
		} catch (error) {
			if (error.code !== "EEXIST" || !await executable(path)) throw error;
		}
		if (!await executable(path)) throw new Error("the published rmb is not executable");
		return path;
	} catch (error) {
		if (error.code === "ENOENT" && error.syscall === "spawn cargo") {
			throw new Error("Cargo is unavailable; install Rust and Cargo, then reload Omp");
		}
		throw new Error(error.message?.includes("Cargo did not produce") ? error.message : "Cargo could not build Remembrancer; check the Rust toolchain and reload Omp");
	} finally {
		if (stage) await rm(stage, { recursive: true, force: true }).catch(() => {});
	}
}

async function resolve(path, managed, runCargo) {
	try {
		if (await executable(path)) return path;
		if (!managed) throw new Error("DAILY_DRIVER_RMB does not name an executable");
		return await install(path, runCargo);
	} catch (error) {
		throw new Error(`Remembrancer unavailable: ${error.message}`);
	}
}

/** Create one load-scoped shared installation result and cancellation-aware waiters. */
export function createRmbAvailability({ path, env = process.env, home = () => homedir(), runCargo = run, managed } = {}) {
	let result;
	let warningSent = false;
	let selectedPath;

	function location() {
		if (selectedPath !== undefined) return selectedPath;
		selectedPath = path ?? env.DAILY_DRIVER_RMB ?? join(home(), ".cargo/bin/rmb");
		return selectedPath;
	}

	function ensureAvailable() {
		if (!result) {
			const selected = location();
			result = isAbsolute(selected)
				? resolve(selected, managed ?? (path !== undefined || env.DAILY_DRIVER_RMB === undefined), runCargo)
				: Promise.reject(new Error("Remembrancer unavailable: DAILY_DRIVER_RMB must be an absolute executable path"));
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
		if (warningSent || error.message === CANCELLED || !error.message.startsWith("Remembrancer unavailable:")) return;
		warningSent = true;
		ctx.ui?.notify?.(error.message, "error");
	}

	return { ensureAvailable, waitForAvailability, reportUnavailable };
}

/** Load-scoped availability shared by the current Omp adapter callers. */
export const defaultRmbAvailability = createRmbAvailability();
