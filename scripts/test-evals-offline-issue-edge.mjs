import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { chmod, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { parseFixtureCommand, runFixtureCommand } from "../evals/coder-eval-omp/src/coder_eval_omp/offline_issue_edge.js";

const stub = "#!/bin/sh\nprintf '%s\\n' \"$*\"\n";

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

test("shell expansion, alternate programs, and unsupported gh routes are refused", () => {
	assert.deepEqual(parseFixtureCommand("gh issue view 199 --json 'blocking'"),
		["issue", "view", "199", "--json", "blocking"]);
	for (const command of ["curl localhost", "gh api /repos/a/b", "gh issue view 191 | cat",
		"gh issue view $(curl localhost)", "gh issue view 191\ngh issue edit 191"]) {
		assert.throws(() => parseFixtureCommand(command));
	}
});
