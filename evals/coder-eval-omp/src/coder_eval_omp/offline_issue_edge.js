/** Restricted tracker commands for the isolated issue-edge fixture. */
import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { lstat, readFile, realpath } from "node:fs/promises";
import { join } from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
/** OFFLINE_EDGE_DESCRIPTION identifies the restricted fixture tool at startup. */
export const OFFLINE_EDGE_DESCRIPTION = "Run one offline issue-edge fixture gh command; no shell or network access.";

/** Parse a single fixture command without shell expansion or execution. */
export function parseFixtureCommand(command) {
	if (typeof command !== "string" || command.length > 4096 ||
		!/^[a-zA-Z0-9_.,=:\-/ \t'"]+$/.test(command)) {
		throw new Error("Only one fixture gh command without shell expansion is permitted");
	}
	const tokens = command.trim().split(/[ \t]+/).map((token) => {
		const quoted = /^(?:'([a-zA-Z0-9_.,=:\-/]*)'|"([a-zA-Z0-9_.,=:\-/]*)")$/.exec(token);
		if (quoted) return quoted[1] ?? quoted[2];
		if (/['"]/.test(token)) throw new Error("Malformed fixture command quoting");
		return token;
	});
	const [name, ...args] = tokens;
	if (name !== "gh" || args.length > 32) throw new Error("Only fixture gh is permitted");
	const key = args.slice(0, 2).join(" ");
	if (!(args.length === 1 && args[0] === "--version") &&
		!["auth status", "repo view", "issue view", "issue edit"].includes(key)) {
		throw new Error("Unsupported fixture gh operation");
	}
	return args;
}

/** Run the pinned sandbox tracker stub without a shell or inherited credentials. */
export async function runFixtureCommand(command, taskRoot, expectedHash) {
	const args = parseFixtureCommand(command);
	if (!/^[0-9a-f]{64}$/.test(expectedHash || "")) throw new Error("Missing pinned fixture digest");
	const root = await realpath(taskRoot);
	const fixture = join(root, ".fixture", "bin", "gh");
	const stat = await lstat(fixture);
	if (!stat.isFile() || await realpath(fixture) !== fixture) throw new Error("Invalid fixture executable");
	const hash = createHash("sha256").update(await readFile(fixture)).digest("hex");
	if (hash !== expectedHash) throw new Error("Fixture executable differs from pinned input");
	try {
		const result = await execFileAsync(fixture, args, {
			cwd: root,
			env: { PATH: "/usr/bin:/bin", HOME: root, LANG: "C.UTF-8" },
			timeout: 10000,
			maxBuffer: 1024 * 1024,
		});
		return { text: result.stdout + result.stderr, error: false };
	} catch (error) {
		return { text: String(error.stdout || "") + String(error.stderr || error.message), error: true };
	}
}
