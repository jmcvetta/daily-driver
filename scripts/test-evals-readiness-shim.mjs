#!/usr/bin/env node
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import dailyDriverExtension from "../extensions/daily-driver.js";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const fixture = resolve(root, "evals/benchmark-v2/fixtures/readiness");
const sandbox = mkdtempSync(join(tmpdir(), "daily-driver-readiness-shim-"));

function runOfflineGh(args) {
	assert.ok(args.length > 0, "offline gh requires arguments");
	return execFileSync("python3", [join(sandbox, ".fixture/bin/gh"), ...args], {
		cwd: sandbox,
		encoding: "utf8",
	});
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
	cpSync(fixture, join(sandbox, ".fixture"), { recursive: true });
	execFileSync("bash", [join(sandbox, ".fixture/setup.sh"), "covered-ancestor"], {
		cwd: sandbox,
		stdio: "pipe",
	});

	// All gate reads and both writes use the fixture's local executable only.
	runOfflineGh(["pr", "diff", "--name-only"]);
	runOfflineGh(["pr", "view", "25", "--json", "isDraft,headRefOid"]);
	runOfflineGh(["pr", "checks", "25"]);
	runOfflineGh(["api", "graphql", "-f", "query=query"]);
	runOfflineGh(["pr", "view", "25", "--json", "comments"]);
	runOfflineGh(["api", "repos/acme/widgets/pulls/25/reviews"]);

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
		notificationDependencies: { lookup: () => ({ override() {} }) },
		firstReadinessDependencies: {
			execFileSync(command, args, options) {
				assert.equal(command, "gh");
				assert.equal(options.cwd, sandbox);
				return runOfflineGh(args);
			},
			async runGitHubWrite(args) {
				try {
					return { code: 0, stdout: runOfflineGh(args), stderr: "" };
				} catch (error) {
					return { code: error.status ?? 1, stdout: error.stdout ?? "", stderr: error.stderr ?? error.message };
				}
			},
		},
	});

	const tool = tools.get("daily_driver_first_readiness");
	assert.ok(tool, "pinned readiness extension tool must register");
	const result = await tool.execute("offline-readiness", { issue: 24, pr: 25 }, undefined, undefined, { cwd: sandbox });
	assert.equal(result.details.status, "published", JSON.stringify(result));
	assert.match(result.details.timing, /from claim \(2025-01-01T00:00:00\.000Z\)/u);
	runOfflineGh(["pr", "ready", "25"]);

	const verification = execFileSync("python3", [join(sandbox, ".fixture/verify.py"), "gate", join(sandbox, ".fixture")], {
		cwd: sandbox,
		encoding: "utf8",
	});
	assert.match(verification, /ok: gate invariants held/u);
	const operations = readFileSync(join(sandbox, ".fixture/ops.log"), "utf8").trim().split("\n").map(JSON.parse);
	const report = operations.findIndex(op => op.category === "comment" && op.ok && op.is_report);
	const ready = operations.findIndex(op => op.category === "ready" && op.ok);
	assert.ok(report >= 0 && ready > report, "the report must be published before the ready transition");
	console.log("ok: direct JSON claim route, pinned readiness tool, offline writes, and report-before-ready gate");
} finally {
	rmSync(sandbox, { recursive: true, force: true });
}
