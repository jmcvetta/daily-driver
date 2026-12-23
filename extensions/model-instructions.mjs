import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const MODEL_FAMILY_INSTRUCTIONS = [
	{
		pattern: /^gpt-/u,
		path: "../rules/model-families/gpt.md",
	},
];

const instructions = new Map();

/** Returns the model-family fragment selected by the final segment of a model ID. */
export function getModelInstructions(modelId) {
	if (typeof modelId !== "string") return undefined;
	const modelName = modelId.split("/").at(-1);
	for (const entry of MODEL_FAMILY_INSTRUCTIONS) {
		if (!entry.pattern.test(modelName)) continue;
		let fragment = instructions.get(entry);
		if (fragment === undefined) {
			fragment = readFileSync(fileURLToPath(new URL(entry.path, import.meta.url)), "utf8").trim();
			instructions.set(entry, fragment);
		}
		return fragment;
	}
	return undefined;
}
