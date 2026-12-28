import { execFile } from "node:child_process";
import { access, link, lstat, mkdir, mkdtemp, rm } from "node:fs/promises";
import { constants } from "node:fs";
import { promisify } from "node:util";
import { dirname, join } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const crate = fileURLToPath(new URL("../rmb/", import.meta.url));
const installations = new Map();
const warnedPaths = new Set();

async function executable(path) {
	try {
		await lstat(path);
	} catch (error) {
		if (error.code === "ENOENT") return false;
		throw new Error("the managed rmb path could not be inspected");
	}
	try {
		await access(path, constants.X_OK);
		return true;
	} catch {
		throw new Error("the managed rmb path exists but is not executable");
	}
}

async function install(path) {
	let stage;
	try {
		await mkdir(dirname(path), { recursive: true });
		stage = await mkdtemp(join(dirname(path), ".daily-driver-rmb-"));
		await run("cargo", ["install", "--locked", "--path", crate, "--root", stage], { cwd: crate, timeout: 600000, maxBuffer: 1024 * 1024 });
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

async function resolve(path) {
	try {
		if (await executable(path)) return path;
		if (process.env.DAILY_DRIVER_RMB !== undefined) throw new Error("DAILY_DRIVER_RMB does not name an executable");
		return await install(path);
	} catch (error) {
		throw new Error(`Remembrancer unavailable: ${error.message}`);
	}
}

/** Start the single load-scoped managed Remembrancer installation attempt. */
export function startRmbInstallation(path = process.env.DAILY_DRIVER_RMB ?? join(homedir(), ".cargo/bin/rmb")) {
	if (!installations.has(path)) installations.set(path, resolve(path));
	return installations.get(path);
}

/** Return the shared load-scoped executable path, cancelling only this caller's wait. */
export function availableRmb(path, signal) {
	const pending = startRmbInstallation(path);
	if (!signal) return pending;
	if (signal.aborted) return Promise.reject(new Error("Omp agent changed or cancelled rmb request"));
	return new Promise((resolveResult, reject) => {
		const cancel = () => reject(new Error("Omp agent changed or cancelled rmb request"));
		signal.addEventListener("abort", cancel, { once: true });
		pending.then(resolveResult, reject).finally(() => signal.removeEventListener("abort", cancel));
	});
}

/** Report the shared installation failure once in the active Omp context. */
export function reportRmbUnavailable(ctx, error, path = process.env.DAILY_DRIVER_RMB ?? join(homedir(), ".cargo/bin/rmb")) {
	if (warnedPaths.has(path) || /changed or cancelled/u.test(error.message) || !error.message.startsWith("Remembrancer unavailable:")) return;
	warnedPaths.add(path);
	ctx.ui?.notify?.(error.message, "error");
}
