import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const MODEL_FAMILY_INSTRUCTIONS = [
	{
		pattern: /^gpt-/u,
		path: "../rules/model-families/gpt.md",
	},
];

const instructions = new Map(
	MODEL_FAMILY_INSTRUCTIONS.map(({ pattern, path }) => [
		pattern,
		readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8").trim(),
	]),
);

/** Returns the model-family fragment selected by the final segment of a model ID. */
export function getModelInstructions(modelId) {
	if (typeof modelId !== "string") return undefined;
	const modelName = modelId.split("/").at(-1);
	for (const [pattern, fragment] of instructions) {
		if (pattern.test(modelName)) return fragment;
	}
	return undefined;
}
