import assert from "node:assert/strict";
import { delimiter, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";
import {
	chmodSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync,
	readdirSync, rmSync, symlinkSync, writeFileSync,
} from "node:fs";
import { createRmbAvailability } from "../extensions/rmb-install.mjs";

const CRATE_PATH = fileURLToPath(new URL("../rmb", import.meta.url));

async function waitFor(condition, message, timeoutMs = 20000) {
	const deadline = Date.now() + timeoutMs;
	while (Date.now() < deadline) {
		if (condition()) return;
		await new Promise(resolve => setTimeout(resolve, 10));
	}
	assert.fail(message);
}

function jsonLines(path) {
	if (!existsSync(path)) return [];
	return readFileSync(path, "utf8").trim().split("\n").filter(Boolean).map(JSON.parse);
}

function fakeCargoSource({ log, started, release }) {
	return [
		`#!${process.execPath}`,
		`const fs = require("node:fs");`,
		`const path = require("node:path");`,
		`const args = process.argv.slice(2);`,
		`const root = args[args.indexOf("--root") + 1];`,
		`const configs = [];`,
		`for (let dir = process.cwd(); ; dir = path.dirname(dir)) {`,
		`  if (fs.existsSync(path.join(dir, ".cargo", "config.toml"))) configs.push(path.join(dir, ".cargo", "config.toml"));`,
		`  if (path.dirname(dir) === dir) break;`,
		`}`,
		`fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify({ args, cwd: process.cwd(), target: process.env.CARGO_TARGET_DIR, configs }) + "\\n");`,
		`fs.writeFileSync(${JSON.stringify(started)}, "started");`,
		`while (!fs.existsSync(${JSON.stringify(release)})) Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10);`,
		`if (process.cwd() !== ${JSON.stringify(CRATE_PATH)}) { process.stderr.write("unexpected cargo cwd: " + process.cwd()); process.exit(91); }`,
		`fs.mkdirSync(root + "/bin", { recursive: true });`,
		`fs.writeFileSync(root + "/bin/rmb", "#!/bin/sh\\ncat >/dev/null\\necho '{\\\"version\\\":1,\\\"deadline\\\":null}'\\n", { mode: 0o755 });`,
	].join("\n") + "\n";
}

async function run() {
	const root = mkdtempSync(join(tmpdir(), "rmb-install-probe-"));
	const home = join(root, "home");
	const bin = join(home, ".cargo", "bin");
	const managedPath = join(bin, "rmb");
	const cargoDir = join(root, "fake-cargo-bin");
	const consumer = join(root, "unrelated-project");
	const sentinelConfig = join(consumer, ".cargo", "config.toml");
	const cargo = join(cargoDir, "cargo");
	const log = join(root, "cargo-calls.jsonl");
	const started = join(root, "started");
	const release = join(root, "release");
	mkdirSync(cargoDir, { recursive: true });
	mkdirSync(join(consumer, ".cargo"), { recursive: true });
	writeFileSync(sentinelConfig, "this is not valid TOML [[[ consumer sentinel\\n");
	writeFileSync(cargo, fakeCargoSource({ log, started, release }), { mode: 0o755 });
	chmodSync(cargo, 0o755);
	const env = { PATH: `${cargoDir}${delimiter}${process.env.PATH}`, HOME: home, XDG_CACHE_HOME: join(home, "cache") };
	const availability = createRmbAvailability({ home: () => home, env });
	let first;
	try {
		first = availability.ensureAvailable();
		const controller = new AbortController();
		const cancelled = availability.waitForAvailability(controller.signal);
		const cancelledResult = assert.rejects(cancelled, /changed or cancelled/u);
		cancelledResult.catch(() => {});
		await waitFor(() => existsSync(started), "fake cargo build did not start");
		controller.abort();
		await cancelledResult;
		writeFileSync(managedPath, "#!/bin/sh\\n# concurrent winner\\nexit 0\\n", { mode: 0o755 });
		writeFileSync(release, "go");
		assert.equal(await first, managedPath);
		assert.equal(await availability.ensureAvailable(), managedPath);
		assert.equal(readFileSync(managedPath, "utf8"), "#!/bin/sh\\n# concurrent winner\\nexit 0\\n");
		const calls = jsonLines(log);
		assert.equal(calls.length, 1, "one build serves every waiter");
		const invocation = calls[0];
		assert.deepEqual(invocation.args.slice(0, 3), ["install", "--locked", "--path"]);
		assert.equal(invocation.args[3], CRATE_PATH);
		assert.equal(invocation.args.at(-2), "--root");
		assert.equal(dirname(invocation.args.at(-1)), bin, "stage is created under the managed bin directory");
		assert.equal(invocation.cwd, CRATE_PATH, "cargo runs in the plugin crate, never the consumer project");
		assert.equal(invocation.target, join(home, "cache", "daily-driver", "rmb-target"));
		assert.ok(!invocation.configs.includes(sentinelConfig), "consumer Cargo configuration is never read");
		assert.deepEqual(readdirSync(bin), ["rmb"], "private stage is removed after publication");
	} finally {
		writeFileSync(release, "go");
		await first?.catch(() => {});
		rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 });
	}

	const isolated = mkdtempSync(join(tmpdir(), "rmb-install-failures-"));
	try {
		const noCargoPath = join(isolated, "no-cargo", "bin", "rmb");
		const emptyPathDir = join(isolated, "empty-path");
		mkdirSync(emptyPathDir);
		const noCargo = createRmbAvailability({ path: noCargoPath, home: () => isolated,
			env: { PATH: emptyPathDir, HOME: isolated, XDG_CACHE_HOME: join(isolated, "cache") } });
		const noCargoNotices = [];
		let noCargoError;
		await noCargo.ensureAvailable().catch(error => { noCargoError = error; });
		assert.match(noCargoError?.message ?? "", /Cargo is unavailable; install Rust and Cargo, then reload Omp/u);
		noCargo.reportUnavailable({ ui: { notify: (...args) => noCargoNotices.push(args) } }, noCargoError);
		noCargo.reportUnavailable({ ui: { notify: (...args) => noCargoNotices.push(args) } }, noCargoError);
		assert.equal(noCargoNotices.length, 1);
		assert.ok(!existsSync(noCargoPath), "missing cargo publishes nothing");

		const invalid = join(isolated, "bad-override");
		const overrideAvailability = createRmbAvailability({ path: invalid, managed: false, home: () => isolated, env: {}, runCargo: async () => assert.fail("override must not install") });
		await assert.rejects(overrideAvailability.ensureAvailable(), /DAILY_DRIVER_RMB/u);
		const relativeOverride = createRmbAvailability({ env: { DAILY_DRIVER_RMB: "relative/rmb" }, home: () => isolated, runCargo: async () => assert.fail("relative override must not install") });
		await assert.rejects(relativeOverride.ensureAvailable(), /absolute executable path/u);
		const workingOverride = join(isolated, "working-override");
		writeFileSync(workingOverride, "#!/bin/sh\\nexit 0\\n", { mode: 0o755 });
		const workingOverrideAvailability = createRmbAvailability({ env: { DAILY_DRIVER_RMB: workingOverride }, home: () => isolated, runCargo: async () => assert.fail("working override must not install") });
		assert.equal(await workingOverrideAvailability.ensureAvailable(), workingOverride);

		const brokenLink = join(isolated, "broken-override");
		symlinkSync(join(isolated, "missing-target"), brokenLink);
		const brokenOverride = createRmbAvailability({ path: brokenLink, managed: false, home: () => isolated, env: {}, runCargo: async () => assert.fail("broken override must not install") });
		await assert.rejects(brokenOverride.ensureAvailable(), /DAILY_DRIVER_RMB.*broken symlink/u);
		const managedDir = join(isolated, "broken-managed-bin");
		const brokenManaged = join(managedDir, "rmb");
		mkdirSync(managedDir);
		symlinkSync(join(managedDir, "absent-target"), brokenManaged);
		const brokenManagedAvailability = createRmbAvailability({ path: brokenManaged, managed: true, home: () => isolated, env: {}, runCargo: async () => assert.fail("broken managed symlink must not install") });
		await assert.rejects(brokenManagedAvailability.ensureAvailable(), /broken symlink/u);
		assert.ok(lstatSync(brokenManaged).isSymbolicLink());
		assert.deepEqual(readdirSync(managedDir), ["rmb"]);

		const directory = join(isolated, "directory");
		mkdirSync(directory);
		const directoryOverride = createRmbAvailability({ path: directory, managed: false, home: () => isolated, env: {}, runCargo: async () => assert.fail("directory must not install") });
		await assert.rejects(directoryOverride.ensureAvailable(), /regular file/u);
		const nonExecutable = join(isolated, "non-executable");
		writeFileSync(nonExecutable, "not executable");
		const nonExecutableAvailability = createRmbAvailability({ path: nonExecutable, managed: true, home: () => isolated, env: {}, runCargo: async () => assert.fail("existing file must not install") });
		await assert.rejects(nonExecutableAvailability.ensureAvailable(), /not executable/u);
		assert.equal(readFileSync(nonExecutable, "utf8"), "not executable");
	} finally {
		rmSync(isolated, { recursive: true, force: true });
	}
	console.log("Managed rmb installer shares builds, isolates Cargo and rejects invalid paths.");
}

await run();
