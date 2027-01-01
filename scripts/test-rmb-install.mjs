import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createRmbAvailability } from "../extensions/rmb-install.mjs";

const root = mkdtempSync(join(tmpdir(), "rmb-availability-"));
try {
	const path = join(root, ".cargo/bin/rmb");
	let release;
	const barrier = new Promise(resolve => { release = resolve; });
	let calls = 0;
	const runInstaller = async (command, args) => {
		calls++;
		assert.equal(command, "python3");
		assert.equal(args.at(-1), path);
		await barrier;
		mkdirSync(join(root, ".cargo/bin"), { recursive: true });
		writeFileSync(path, "winner", { mode: 0o755 });
	};
	const availability = createRmbAvailability({ path, home: () => root, env: {}, runInstaller });
	const pending = availability.ensureAvailable();
	const controller = new AbortController();
	const cancelled = assert.rejects(availability.waitForAvailability(controller.signal), /changed or cancelled/u);
	controller.abort();
	await cancelled;
	release();
	assert.equal(await pending, path);
	assert.equal(await availability.ensureAvailable(), path);
	assert.equal(calls, 1);
	assert.equal(readFileSync(path, "utf8"), "winner");

	let refreshCalls = 0;
	const managed = createRmbAvailability({
		path,
		home: () => root,
		env: {},
		runInstaller: async (command, args) => {
			refreshCalls++;
			assert.equal(command, "python3");
			assert.equal(args.at(-1), path);
		},
	});
	assert.equal(await managed.ensureAvailable(), path, "an existing managed executable checks its stamp through the installer");
	assert.equal(await managed.ensureAvailable(), path);
	assert.equal(refreshCalls, 1);

	const noInstall = async () => assert.fail("an overridden or invalid entry must not install");
	const override = createRmbAvailability({ path, managed: false, home: () => root, env: {}, runInstaller: noInstall });
	assert.equal(await override.ensureAvailable(), path);
	const envOverride = createRmbAvailability({ env: { DAILY_DRIVER_RMB: path }, home: () => root, runInstaller: noInstall });
	assert.equal(await envOverride.ensureAvailable(), path);
	const invalid = createRmbAvailability({ env: { DAILY_DRIVER_RMB: "relative" }, home: () => root, runInstaller: noInstall });
	await assert.rejects(invalid.ensureAvailable(), /absolute/u);
	const missingOverride = createRmbAvailability({ env: { DAILY_DRIVER_RMB: join(root, "missing-override") }, home: () => root, runInstaller: noInstall });
	await assert.rejects(missingOverride.ensureAvailable(), /DAILY_DRIVER_RMB does not name an executable/u);
	const broken = join(root, "broken");
	symlinkSync(join(root, "missing"), broken);
	await assert.rejects(createRmbAvailability({ path: broken, env: {}, home: () => root, runInstaller: noInstall }).ensureAvailable(), /broken symlink/u);
	const directory = join(root, "directory");
	mkdirSync(directory);
	await assert.rejects(createRmbAvailability({ path: directory, env: {}, home: () => root, runInstaller: noInstall }).ensureAvailable(), /regular file/u);
	const nonExecutable = join(root, "non-executable");
	writeFileSync(nonExecutable, "not executable", { mode: 0o600 });
	await assert.rejects(createRmbAvailability({ path: nonExecutable, env: {}, home: () => root, runInstaller: noInstall }).ensureAvailable(), /not executable/u);

	const failed = createRmbAvailability({ path: join(root, "absent"), home: () => root, env: {}, runInstaller: async () => { throw new Error("offline"); } });
	let failure;
	await failed.ensureAvailable().catch(error => { failure = error; });
	const notices = [];
	const ctx = { ui: { notify: (...args) => notices.push(args) } };
	failed.reportUnavailable(ctx, failure);
	failed.reportUnavailable(ctx, failure);
	assert.equal(notices.length, 1);
	const staleFailed = createRmbAvailability({ path, home: () => root, env: {}, runInstaller: async () => { throw new Error("offline"); } });
	let staleFailure;
	await staleFailed.ensureAvailable().catch(error => { staleFailure = error; });
	assert.match(staleFailure.message, /^Remembrancer unavailable:/u);
	const staleNotices = [];
	const staleCtx = { ui: { notify: (...args) => staleNotices.push(args) } };
	staleFailed.reportUnavailable(staleCtx, staleFailure);
	staleFailed.reportUnavailable(staleCtx, staleFailure);
	assert.equal(staleNotices.length, 1);
	const recovered = createRmbAvailability({ path: join(root, "recovered"), home: () => root, env: {},
		runInstaller: async (_command, args) => writeFileSync(args.at(-1), "recovered", { mode: 0o755 }) });
	assert.equal(await recovered.ensureAvailable(), join(root, "recovered"), "a later load can retry");
} finally {
	rmSync(root, { recursive: true, force: true });
}
console.log("Managed rmb availability refreshes managed entries, shares a cancellable result and rejects invalid paths.");
