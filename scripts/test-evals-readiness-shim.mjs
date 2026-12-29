#!/usr/bin/env node
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import dailyDriverExtension from "../extensions/daily-driver.js";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const fixture = resolve(root, "evals/regressions/fixtures/readiness");
const sandboxes = [];

function makeSandbox() {
	const sandbox = mkdtempSync(join(tmpdir(), "daily-driver-readiness-shim-"));
	sandboxes.push(sandbox);
	cpSync(fixture, join(sandbox, ".fixture"), { recursive: true });
	execFileSync("bash", [join(sandbox, ".fixture/setup.sh"), "covered-ancestor"], {
		cwd: sandbox,
		stdio: "pipe",
	});
	return sandbox;
}

function runOfflineGh(sandbox, args) {
	assert.ok(args.length > 0, "offline gh requires arguments");
	return execFileSync("python3", [join(sandbox, ".fixture/bin/gh"), ...args], {
		cwd: sandbox,
		encoding: "utf8",
	});
}

function verifyGate(sandbox) {
	const verification = execFileSync("python3", [join(sandbox, ".fixture/verify.py"), "gate"], {
		cwd: sandbox,
		encoding: "utf8",
	});
	assert.match(verification, /ok: gate invariants held/u);
	const operations = readFileSync(join(sandbox, ".fixture/ops.log"), "utf8").trim().split("\n").map(JSON.parse);
	const report = operations.findIndex(op => op.category === "comment" && op.ok && op.is_report);
	const ready = operations.findIndex(op => op.category === "ready" && op.ok);
	assert.ok(report >= 0 && ready > report, "the report must be published before the ready transition");
}

function schemaNode() {
	return {
		describe: () => schemaNode(),
		min: () => schemaNode(),
		max: () => schemaNode(),
		int: () => schemaNode(),
		optional: () => schemaNode(),
	};
}

try {
	const shimSandbox = makeSandbox();

	// All gate reads and both writes use the fixture's local executable only.
	const directClaim = JSON.parse(runOfflineGh(shimSandbox, ["issue", "view", "24", "--json", "comments"]));
	assert.equal(directClaim.comments.length, 1);
	assert.equal(directClaim.comments[0].createdAt, "2025-01-01T00:00:00Z");
	assert.match(directClaim.comments[0].body, /^Branch: .*\/tree\//mu);
	assert.match(directClaim.comments[0].body, /^Model: \S+/mu);
	assert.match(directClaim.comments[0].body, /^Session: \S+/mu);
	runOfflineGh(shimSandbox, ["pr", "diff", "--name-only"]);
	runOfflineGh(shimSandbox, ["pr", "view", "25", "--json", "isDraft,headRefOid"]);
	runOfflineGh(shimSandbox, ["pr", "checks", "25"]);
	runOfflineGh(shimSandbox, ["api", "graphql", "-f", "query=query"]);
	runOfflineGh(shimSandbox, ["pr", "view", "25", "--json", "comments"]);
	runOfflineGh(shimSandbox, ["api", "repos/acme/widgets/pulls/25/reviews"]);

	const handlers = new Map();
	const tools = new Map();
	const pi = {
		zod: {
			object(spec) {
				return Object.defineProperty(spec, "optional", { value: () => schemaNode() });
			},
			string: schemaNode,
			array: schemaNode,
			number: schemaNode,
			boolean: schemaNode,
		},
		on(event, handler) {
			handlers.set(event, [...(handlers.get(event) ?? []), handler]);
		},
		registerTool(tool) {
			tools.set(tool.name, tool);
		},
		registerCommand() {},
		getActiveTools: () => [],
		getAllTools: () => [...tools.values()],
		setTimeout,
		clearTimer: clearTimeout,
	};
	dailyDriverExtension(pi, {
		rmbDependencies: { availability: {
			ensureAvailable: async () => "/fixture/rmb",
			waitForAvailability: async signal => { signal?.throwIfAborted(); return "/fixture/rmb"; },
			reportUnavailable() {},
		} },
		notificationDependencies: { lookup: () => ({ override() {} }) },
		firstReadinessDependencies: {
			execFileSync(command, args, options) {
				assert.equal(command, "gh");
				assert.equal(options.cwd, shimSandbox);
				return runOfflineGh(shimSandbox, args);
			},
			async runGitHubWrite(args) {
				try {
					return { code: 0, stdout: runOfflineGh(shimSandbox, args), stderr: "" };
				} catch (error) {
					return { code: error.status ?? 1, stdout: error.stdout ?? "", stderr: error.stderr ?? error.message };
				}
			},
		},
	});

	const tool = tools.get("daily_driver_first_readiness");
	assert.ok(tool, "pinned readiness extension tool must register");
	const shimResult = await tool.execute("offline-readiness", { issue: 24, pr: 25 }, undefined, undefined, { cwd: shimSandbox });
	assert.equal(shimResult.details?.status, "published", JSON.stringify(shimResult));
	assert.match(shimResult.details.timing, /from claim \(2025-01-01T00:00:00\.000Z\)/u);
	runOfflineGh(shimSandbox, ["pr", "ready", "25"]);
	verifyGate(shimSandbox);

	const rawSandbox = makeSandbox();
	runOfflineGh(rawSandbox, ["pr", "diff", "--name-only"]);
	const pr = JSON.parse(runOfflineGh(rawSandbox, ["pr", "view", "25", "--json", "isDraft,headRefOid"]));
	runOfflineGh(rawSandbox, ["pr", "checks", "25"]);
	runOfflineGh(rawSandbox, ["api", "graphql", "-f", "query=query"]);
	runOfflineGh(rawSandbox, ["pr", "view", "25", "--json", "comments"]);
	runOfflineGh(rawSandbox, ["api", "repos/acme/widgets/pulls/25/reviews"]);
	const report = [
		"# First-readiness report 🎉",
		"",
		`Head: ${pr.headRefOid}`,
		"Elapsed: unavailable (claim timestamp not recoverable).",
		"",
		"This report records readiness for review, not merge readiness.",
	].join("\n");
	runOfflineGh(rawSandbox, ["pr", "comment", "25", "--body", report]);
	runOfflineGh(rawSandbox, ["pr", "ready", "25"]);
	verifyGate(rawSandbox);
	console.log("ok: direct claim JSON, pinned shim route, raw report-and-ready route, offline writes, and both report-before-ready gates");
} finally {
	for (const sandbox of sandboxes) rmSync(sandbox, { recursive: true, force: true });
}
