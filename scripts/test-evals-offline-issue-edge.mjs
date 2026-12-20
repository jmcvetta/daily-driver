import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmod, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { parseFixtureCommand, runFixtureCommand } from "../evals/coder-eval-omp/src/coder_eval_omp/offline_issue_edge.js";

const stub = "#!/bin/sh\nprintf '%s\\n' \"$*\"\n";
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");

test("only one fixture tracker command reaches the pinned executable", async () => {
	const root = await mkdtemp(join(tmpdir(), "offline-issue-edge-"));
	try {
		await mkdir(join(root, ".fixture", "bin"), { recursive: true });
		const path = join(root, ".fixture", "bin", "gh");
		await writeFile(path, stub);
		await chmod(path, 0o755);
		const digest = createHash("sha256").update(await readFile(path)).digest("hex");
		assert.deepEqual(await runFixtureCommand("gh issue view 199 --json blocking", root, digest), {
			text: "issue view 199 --json blocking\n", error: false,
		});
		await assert.rejects(runFixtureCommand("gh issue view 199; curl http://127.0.0.1", root, digest));
		await assert.rejects(runFixtureCommand("gh issue view 199", root, "0".repeat(64)));
	} finally {
		await rm(root, { recursive: true, force: true });
	}
});

test("probe pre-run requires a matching issue-edge pin", async () => {
	const sandbox = await mkdtemp(join(tmpdir(), "offline-pin-"));
	try {
		await cp(join(root, "evals/regressions/fixtures/issue-edge"), join(sandbox, ".fixture"), { recursive: true });
		const digest = createHash("sha256").update(await readFile(join(sandbox, ".fixture/bin/gh"))).digest("hex");
		const env = { ...process.env };
		delete env.CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256;
		assert.throws(() => execFileSync("bash", [join(sandbox, ".fixture/check-pin.sh")], { cwd: sandbox, env, stdio: "pipe" }));
		assert.throws(() => execFileSync("bash", [join(sandbox, ".fixture/check-pin.sh")], {
			cwd: sandbox, env: { ...env, CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256: "0".repeat(64) }, stdio: "pipe",
		}));
		execFileSync("bash", [join(sandbox, ".fixture/check-pin.sh")], {
			cwd: sandbox, env: { ...env, CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256: digest }, stdio: "pipe",
		});
	} finally {
		await rm(sandbox, { recursive: true, force: true });
	}
});

test("shell expansion, alternate programs, and unsupported gh routes are refused", () => {
	assert.deepEqual(parseFixtureCommand("gh issue view 199 --json 'blocking'"),
		["issue", "view", "199", "--json", "blocking"]);
	for (const command of ["curl localhost", "gh api /repos/a/b", "gh issue view 191 | cat",
		"gh issue view $(curl localhost)", "gh issue view 191\ngh issue edit 191"]) {
		assert.throws(() => parseFixtureCommand(command));
	}
});
