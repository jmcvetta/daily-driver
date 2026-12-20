/** Loads baseline and diff-applied LikeC4 models in private scratch copies. */

import { spawnSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const moduleDirectory = dirname(fileURLToPath(import.meta.url));
const likec4Binary = join(
  moduleDirectory,
  "node_modules",
  "likec4",
  "bin",
  "likec4.mjs",
);

function isPlainObject(value: unknown): value is Record<string, any> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isInside(candidate: string, directory: string): boolean {
  return candidate === directory || candidate.startsWith(directory + sep);
}

function scratchRoot(): string {
  const repositoryRoot = resolve(moduleDirectory, "..", "..");
  for (const candidate of [tmpdir(), "/tmp"]) {
    const resolved = resolve(candidate);
    if (!existsSync(resolved)) {
      continue;
    }
    if (isInside(resolved, repositoryRoot)) {
      continue;
    }
    return resolved;
  }
  return tmpdir();
}

function stripAnsi(text: string): string {
  return text.replace(/\u001b\[[0-9;]*m/g, "");
}

function digestToolOutput(text: string, scratch: string): string {
  const lines = stripAnsi(text)
    .split(/\r?\n/)
    .map((line) => line.replaceAll(scratch, "<workspace>"));
  const meaningful = lines.filter(
    (line) =>
      line.trim().length > 0 &&
      !/^\d{2}:\d{2}:\d{2}\.\d+\s+(INF|DBG|WRN)\b/.test(line.trim()),
  );
  const selected = meaningful.length > 0 ? meaningful : lines;
  return selected
    .filter((line) => line.trim().length > 0)
    .slice(-24)
    .join("\n")
    .trim();
}

function runLikeC4(
  args: string[],
  cwd: string,
  scratch: string,
): void {
  const environment: Record<string, string | undefined> = { ...process.env };
  for (const key of Object.keys(environment)) {
    if (key.startsWith("LIKEC4_")) {
      delete environment[key];
    }
  }
  const result = spawnSync(process.execPath, [likec4Binary, ...args], {
    cwd,
    encoding: "utf8",
    env: environment,
    maxBuffer: 32 * 1024 * 1024,
    stdio: ["ignore", "pipe", "pipe"],
  });
  if (result.error !== undefined) {
    throw new Error(
      `failed to execute LikeC4 CLI: ${result.error.message}`,
    );
  }
  if (result.status !== 0) {
    const stderr = digestToolOutput(result.stderr ?? "", scratch);
    const stdout = digestToolOutput(result.stdout ?? "", scratch);
    const detail = [stderr, stdout].filter(Boolean).join("\n");
    const command = args
      .filter((arg) => arg !== ".")
      .map((arg) => arg.replaceAll(scratch, "<workspace>"))
      .join(" ");
    throw new Error(
      `LikeC4 command failed (${command}, exit ${result.status})${detail ? `:\n${detail}` : ""}`,
    );
  }
}

function parseExport(filePath: string, label: string): Record<string, any> {
  let data: unknown;
  try {
    data = JSON.parse(readFileSync(filePath, "utf8"));
  } catch (error) {
    const code =
      error !== null && typeof error === "object" && "code" in error
        ? String(error.code)
        : "";
    throw new Error(
      `cannot read ${label} LikeC4 JSON export${code ? ` (${code})` : ""}`,
    );
  }
  if (!isPlainObject(data) || !isPlainObject(data.views)) {
    throw new Error(`${label} LikeC4 JSON export is missing its views`);
  }
  if (!isPlainObject(data.relations)) {
    throw new Error(`${label} LikeC4 JSON export is missing its relations`);
  }
  return data;
}

/**
 * loadModel validates and exports one self-contained LikeC4 model revision.
 * It leaves the source untouched and removes its private scratch workspace on
 * success or failure.
 */
export function loadModel(options: {
  modelPath: string;
}): Record<string, any> {
  if (!existsSync(likec4Binary)) {
    throw new Error(
      "LikeC4 CLI is not installed; run: npm ci --prefix scripts/likec4-mermaid",
    );
  }
  let modelBytes: Buffer;
  try {
    modelBytes = readFileSync(resolve(options.modelPath));
  } catch (error) {
    let code = "";
    if (error !== null && typeof error === "object" && "code" in error) {
      code = error.code === undefined ? "" : String(error.code);
    }
    throw new Error(
      `cannot read model file '${options.modelPath}'${code ? ` (${code})` : ""}`,
    );
  }

  const scratch = mkdtempSync(join(scratchRoot(), "likec4-mermaid-"));
  try {
    const modelDirectory = join(scratch, "model");
    mkdirSync(modelDirectory, { mode: 0o700 });
    writeFileSync(join(modelDirectory, "model.c4"), modelBytes);
    runLikeC4(
      ["validate", "--no-layout", "--no-use-dot", "."],
      modelDirectory,
      scratch,
    );
    const exportPath = join(scratch, "model.json");
    runLikeC4(
      [
        "export",
        "json",
        "--skip-layout",
        "--no-use-dot",
        "--pretty",
        "-o",
        exportPath,
        ".",
      ],
      modelDirectory,
      scratch,
    );
    return { model: parseExport(exportPath, "model") };
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}

/**
 * loadModelPair validates a self-contained LikeC4 model, exports its computed
 * model, applies the named diff in a separate copy, and returns both parsed
 * revisions. All scratch workspaces are removed before returning or throwing.
 */
export function loadModelPair(options: {
  modelPath: string;
  diffName: string;
}): Record<string, any> {
  if (!existsSync(likec4Binary)) {
    throw new Error(
      "LikeC4 CLI is not installed; run: npm ci --prefix scripts/likec4-mermaid",
    );
  }
  let modelBytes: Buffer;
  try {
    modelBytes = readFileSync(resolve(options.modelPath));
  } catch (error) {
    let code = "";
    if (error !== null && typeof error === "object" && "code" in error) {
      code = error.code === undefined ? "" : String(error.code);
    }
    throw new Error(
      `cannot read model file '${options.modelPath}'${code ? ` (${code})` : ""}`,
    );
  }

  const scratch = mkdtempSync(join(scratchRoot(), "likec4-mermaid-"));
  try {
    const baselineDirectory = join(scratch, "baseline");
    const resultDirectory = join(scratch, "result");
    mkdirSync(baselineDirectory, { mode: 0o700 });
    mkdirSync(resultDirectory, { mode: 0o700 });
    writeFileSync(join(baselineDirectory, "model.c4"), modelBytes);
    writeFileSync(join(resultDirectory, "model.c4"), modelBytes);

    const baselineJson = join(scratch, "baseline.json");
    const resultJson = join(scratch, "result.json");

    runLikeC4(
      ["validate", "--no-layout", "--no-use-dot", "."],
      baselineDirectory,
      scratch,
    );
    runLikeC4(
      [
        "export",
        "json",
        "--skip-layout",
        "--no-use-dot",
        "--pretty",
        "-o",
        baselineJson,
        ".",
      ],
      baselineDirectory,
      scratch,
    );
    runLikeC4(
      ["diff", "apply", options.diffName, "."],
      resultDirectory,
      scratch,
    );
    runLikeC4(
      ["validate", "--no-layout", "--no-use-dot", "."],
      resultDirectory,
      scratch,
    );
    runLikeC4(
      [
        "export",
        "json",
        "--skip-layout",
        "--no-use-dot",
        "--pretty",
        "-o",
        resultJson,
        ".",
      ],
      resultDirectory,
      scratch,
    );

    return {
      baseline: parseExport(baselineJson, "baseline"),
      result: parseExport(resultJson, "result"),
    };
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}
