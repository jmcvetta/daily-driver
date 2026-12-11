import { readFile, rename, writeFile } from "node:fs/promises";
import { runStructuredSubagent, resolveEffectiveSubagentPolicy } from "@oh-my-pi/pi-coding-agent/task/structured-subagent";
import { cfgTaskStructured } from "@oh-my-pi/pi-coding-agent/task/settings";
import { formatModelStringWithRouting, resolveModelOverride } from "@oh-my-pi/pi-coding-agent/config/model-resolver";
import { splitThinkingSuffix } from "@oh-my-pi/pi-coding-agent/config/model-selector";

/** Bridge one evaluator command to Omp's native task subagent launcher, without a parent turn. */
export default function directReviewerExtension(pi) {
	const resultPath = process.env.CODER_EVAL_OMP_DIRECT_REVIEWER_RESULT;
	if (!resultPath) return;

	let invoked = false;
	pi.registerCommand("coder-eval-direct-reviewer", {
		description: "Run the configured reviewer without a parent model turn",
		async handler(args, ctx) {
			if (ctx.agent.kind !== "main" || invoked) throw new Error("Direct reviewer command is single-use");
			invoked = true;
			let result;
			try {
				const assignment = JSON.parse(args);
				if (typeof assignment !== "string" || !assignment) throw new Error("Missing reviewer assignment");
				const host = pi.pi.AgentRegistry.global().get(ctx.agent.id)?.session;
				const session = host?.getToolByName?.("task")?.session;
				if (!session?.settings || !session.modelRegistry) throw new Error("Native Omp task session is unavailable");
				const request = {
					// The native executor otherwise substitutes the parent's active
					// model when the child model lacks working credentials.
					session: { ...session, getActiveModelString: undefined, getModelString: undefined },
					// The native eval frontend preserves a label; the task frontend
					// generates one with the tiny model even with PI_NO_TITLE.
					invocationKind: "eval",
					identity: { label: "Reviewer" },
					agent: "reviewer",
					assignment,
					structured: cfgTaskStructured.get(session.settings),
					detached: false,
				};
				const policy = await resolveEffectiveSubagentPolicy(request);
				const [selector] = policy.modelOverride ?? [];
				if (policy.modelRole !== "review" || policy.modelOverride?.length !== 1 || typeof selector !== "string") {
					throw new Error("Direct reviewer requires one configured @review selector");
				}
				await session.modelRegistry.awaitBackgroundRefresh();
				const { model, thinkingLevel } = resolveModelOverride([selector], session.modelRegistry, session.settings, { exactOnly: true });
				const { base, level } = splitThinkingSuffix(selector);
				if (!model || formatModelStringWithRouting(model) !== base || (level !== undefined && level !== thinkingLevel)) {
					throw new Error(`Configured reviewer route is unavailable: ${selector}`);
				}
				const { result: observed } = await runStructuredSubagent(request);
				if (observed.exitCode !== 0 || observed.aborted || observed.error) {
					result = {
						id: observed.id,
						error: observed.error || observed.abortReason || observed.stderr || `Reviewer exited with code ${observed.exitCode}`,
						timed_out: observed.abortReason?.startsWith("Subagent runtime limit exceeded (") === true,
					};
				} else if (!observed.outputPath) {
					result = { id: observed.id, error: "Native reviewer completed without a raw output artifact" };
				} else {
					const response = await readFile(observed.outputPath, "utf-8");
					result = { id: observed.id, response };
				}
			} catch (error) {
				result = { error: error instanceof Error ? error.message : String(error) };
			}
			const temporary = `${resultPath}.tmp`;
			await writeFile(temporary, JSON.stringify(result), { mode: 0o600, flag: "wx" });
			await rename(temporary, resultPath);
		},
	});
}
