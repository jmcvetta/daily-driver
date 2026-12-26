import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { createExaminations } from "./rmb-examination.mjs";
import { createGitHubClient } from "./rmb-github.mjs";
import { prActions } from "./rmb-pr.mjs";

const execute = promisify(execFile);

async function githubAccess(host, signal) {
	// Only the configured gh host, never a URL or credential selected by a watch.
	const { stdout } = await execute("gh", ["auth", "token", "--hostname", host], {
		signal, timeout: 10000, maxBuffer: 65536, env: { ...process.env, GH_PROMPT_DISABLED: "1" },
	});
	// The client includes a digest of the exact token in every identity. Do not
	// retain credentials between passes or use a login as a substitute for it.
	return { token: stdout.trim(), principal: `gh:${host}`, scope: "github-read" };
}

/** Create the live session's pass factory. All workflows share one client and one pass per deadline. */
export function createConsiderance({ host = (process.env.GH_HOST || "github.com").toLowerCase(),
	client, authenticate = githubAccess, listServices } = {}) {
	return async function beginConsiderance(input) {
		const { ctx, now, signal } = input;
		if (!/^[a-z0-9][a-z0-9.-]*(?::[0-9]+)?$/u.test(host)) throw new Error("Invalid GitHub host");
		client ??= createGitHubClient({ root: host === "github.com" ? undefined : `https://${host}/api/v3/`, now });
		let access;
		try { access = await authenticate(host, signal); }
		catch { /* Missing access is a read gap, not permission to use stale evidence. */ }
		const services = listServices ?? (async () => {
			const { stdout } = await execute("omp", ["ps", "list", "--json", "--dir", ctx.cwd], { signal, timeout: 10000 });
			return JSON.parse(stdout);
		});
		const pass = client.considerance(signal);
		const examinations = createExaminations({ pass, access, context: ctx, now, listServices: services });
		const shared = { ...input, examinations, client, pass, access, listServices: services };
		const pr = prActions(shared);
		return {
			examine(record) {
				if (!record.key.startsWith(`pr:${host}/`) && !record.key.startsWith(`review-cycle:${host}/`)) {
					return { coverage: "failed", failure: "unavailable", observedAt: now() };
				}
				return pr.examine(record);
			},
			decide: pr.decide,
			close: pass.close,
		};
	};
}
