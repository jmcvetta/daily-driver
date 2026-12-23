import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire, syncBuiltinESMExports } from "node:module";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { pathToFileURL, fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";
import { performance } from "node:perf_hooks";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const baseline = "52e5e00360ee5ceb0b17ed99953ebbdbd65ad5cb^";
const current = process.argv[2] ?? "HEAD";
const temp = mkdtempSync(join(tmpdir(), "daily-driver-omp-startup-"));
const reads = new Map();
const fs = createRequire(import.meta.url)("node:fs");
const originalReadFileSync = fs.readFileSync;
fs.readFileSync = function (path, ...args) {
	const name = path instanceof URL ? path.href : String(path);
	reads.set(name, (reads.get(name) ?? 0) + 1);
	return originalReadFileSync.call(fs, path, ...args);
};
syncBuiltinESMExports();

function source(revision, file) {
	return execFileSync("git", ["-C", root, "show", `${revision}:${file}`], { encoding: "utf8" });
}
function put(revision, file, destination) {
	mkdirSync(dirname(destination), { recursive: true });
	writeFileSync(destination, source(revision, file));
}
function countFor(needle) {
	return [...reads].filter(([path]) => path.includes(needle)).reduce((total, [, count]) => total + count, 0);
}
function zod() {
	const chain = new Proxy(() => chain, { get: (_target, key) => key === "optional" ? () => chain : chain });
	return new Proxy({}, { get: (_target, key) => key === "object" ? value => value : () => chain });
}
function pi(events = new Map()) {
	return { zod: zod(), on: (name, callback) => events.set(name, callback), registerTool() {}, registerCommand() {}, appendEntry() {}, getThinkingLevel: () => "high" };
}
async function modelCase(revision, label) {
	const file = join(temp, label, "extensions/model-instructions.mjs");
	put(revision, "extensions/model-instructions.mjs", file);
	put(revision, "rules/model-families/gpt.md", join(temp, label, "rules/model-families/gpt.md"));
	reads.clear();
	const started = performance.now();
	const module = await import(`${pathToFileURL(file)}?${label}`);
	const importMs = performance.now() - started;
	const afterImport = countFor("gpt.md");
	module.getModelInstructions("anthropic/claude-test");
	const afterNonmatch = countFor("gpt.md");
	module.getModelInstructions("openai/gpt-test");
	const afterFirstMatch = countFor("gpt.md");
	module.getModelInstructions("openai/gpt-test");
	return { importMs: Number(importMs.toFixed(3)), afterImport, afterNonmatch, afterFirstMatch, afterRepeatMatch: countFor("gpt.md") };
}
async function inboxCase(revision, label, enabled) {
	const dir = join(temp, label);
	const file = join(dir, "extensions/pr-supervision-inbox.mjs");
	put(revision, "extensions/pr-supervision-inbox.mjs", file);
	mkdirSync(dirname(join(dir, "extensions/pr-supervisor-tools.mjs")), { recursive: true });
	writeFileSync(join(dir, "extensions/pr-supervisor-tools.mjs"), "export function installPrSupervisorTools() { throw new Error('unexpected tool installer'); }\n");
	put(revision, "extensions/pr-inbox-statements.json", join(dir, "extensions/pr-inbox-statements.json"));
	reads.clear();
	const started = performance.now();
	const module = await import(`${pathToFileURL(file)}?${label}`);
	module.default(pi(), { databasePath: enabled ? "/tmp/daily-driver-omp-startup-fixture.sqlite" : "", recovery: {} });
	return { coldStartMs: Number((performance.now() - started).toFixed(3)), sqlReads: countFor("pr-inbox-statements.json") };
}
async function branchCase(revision, label) {
	const file = join(temp, label, "extensions/undertaking-routing.mjs");
	put(revision, "extensions/undertaking-routing.mjs", file);
	const events = new Map();
	const module = await import(`${pathToFileURL(file)}?${label}`);
	module.installUndertakingRouting(pi(events), async () => ({}));
	let branchLookups = 0;
	const context = {
		agent: { kind: "main", id: "fixture" }, modelRegistry: { authStorage: {} },
		sessionManager: { getSessionId: () => "fixture-session", getBranch: () => { branchLookups++; return []; } },
	};
	await events.get("session_start")({}, context);
	return branchLookups;
}
async function notificationCase(revision, label) {
	const file = join(temp, label, "extensions/notification-policy.mjs");
	put(revision, "extensions/notification-policy.mjs", file);
	const events = new Map();
	const module = await import(`${pathToFileURL(file)}?${label}`);
	let lookups = 0;
	let overrides = 0;
	const lookup = async () => { lookups++; return { override() { overrides++; } }; };
	const fake = pi(events);
	fake.settingsManagerFactory = {};
	module.installNotificationPolicy(fake, async () => ({}), { lookup });
	for (const event of ["session_start", "session_switch", "session_branch", "session_tree", "before_agent_start"]) {
		await events.get(event)({}, { settings: {} });
	}
	return { descriptorLookups: lookups, overrides };
}

try {
	const result = { baselineRevision: baseline, currentRevision: current,
		baseline: { model: await modelCase(baseline, "baseline-model"), inboxOff: await inboxCase(baseline, "baseline-inbox-off", false), inboxOn: await inboxCase(baseline, "baseline-inbox-on", true), branchLookups: await branchCase(baseline, "baseline-routing"), notification: await notificationCase(baseline, "baseline-notification") },
		current: { model: await modelCase(current, "current-model"), inboxOff: await inboxCase(current, "current-inbox-off", false), inboxOn: await inboxCase(current, "current-inbox-on", true), branchLookups: await branchCase(current, "current-routing"), notification: await notificationCase(current, "current-notification") } };
	console.log(JSON.stringify(result, null, 2));
} finally {
	rmSync(temp, { recursive: true, force: true });
}
