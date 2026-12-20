#!/usr/bin/env node
/** CLI for deterministic Mermaid output from LikeC4 models and diffs. */

import { loadModel, loadModelPair } from "./likec4-mermaid/model.mts";
import { renderSequenceView } from "./likec4-mermaid/sequence.mts";
import { renderStructuralDiff } from "./likec4-mermaid/structural.mts";
import { selectView } from "./likec4-mermaid/views.mts";

const USAGE =
  "Usage: node scripts/likec4-mermaid.mts --model FILE.c4 [--diff NAME] --view ID";

const HELP = `${USAGE}
       node scripts/likec4-mermaid.mts --help

Setup:
  npm ci --prefix scripts/likec4-mermaid

Reads one self-contained LikeC4 model file, validates it, and writes one
GitHub-compatible Mermaid diagram to stdout. With --diff, it applies the named
diff to a temporary copy; without --diff, it renders the validated model
revision directly. Output is deterministic and has no Markdown fences.

Options:
  --model FILE.c4   self-contained LikeC4 model file to read
  --diff NAME       optional named LikeC4 diff to apply to the temporary copy
  --view ID         LikeC4 view id to render
  -h, --help        show this help

Supported constructs:
  Structural views flowchart with nested subgraphs, TB/BT/LR/RL direction,
                   expanded model relationships, and diff markers only in diff mode.
  Dynamic views    sequenceDiagram with participants in view order, steps,
                   loop/opt/break, alt/else branches, par/and, and nested
                   fragments.

Errors are reported on stderr with a nonzero exit status and no stdout.
Unsupported dynamic fragments such as try, unknown views/diffs, ambiguous
relationship identities, and invalid or unsupported model shapes fail the
conversion instead of being flattened or dropped.
`;

type CliOptions = {
  help: boolean;
  model: string;
  diff?: string;
  view: string;
};

function parseArguments(argv: string[]): CliOptions {
  const values: Record<string, string> = {};
  let help = false;
  const keys = new Map([
    ["--model", "model"],
    ["--diff", "diff"],
    ["--view", "view"],
  ]);
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (argument === "--help" || argument === "-h") {
      help = true;
      continue;
    }
    const equals = argument.indexOf("=");
    const flag = equals === -1 ? argument : argument.slice(0, equals);
    const key = keys.get(flag);
    if (key === undefined) {
      throw new Error(`unknown argument '${argument}'`);
    }
    if (Object.prototype.hasOwnProperty.call(values, key)) {
      throw new Error(`option '${flag}' was specified more than once`);
    }
    let value: string | undefined;
    if (equals !== -1) {
      value = argument.slice(equals + 1);
    } else {
      index += 1;
      value = argv[index];
    }
    if (value === undefined || value.length === 0) {
      throw new Error(`option '${flag}' requires a value`);
    }
    values[key] = value;
  }
  if (help) {
    return { help: true, model: "", diff: "", view: "" };
  }
  for (const key of ["model", "view"]) {
    if (values[key] === undefined) {
      throw new Error(`missing required option '--${key}'`);
    }
  }
  return {
    help: false,
    model: values.model,
    ...(values.diff === undefined ? {} : { diff: values.diff }),
    view: values.view,
  };
}

function main(): void {
  let options: CliOptions;
  try {
    options = parseArguments(process.argv.slice(2));
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    process.stderr.write(`Error: ${message}\n${USAGE}\n`);
    process.exitCode = 2;
    return;
  }
  if (options.help) {
    process.stdout.write(HELP);
    return;
  }
  try {
    const { baseline, result } =
      options.diff === undefined
        ? (() => {
            const model = loadModel({ modelPath: options.model }).model;
            return { baseline: model, result: model };
          })()
        : loadModelPair({
            modelPath: options.model,
            diffName: options.diff,
          });
    const selected = selectView(baseline, result, options.view);
    if (options.diff === undefined && selected.kind === "dynamic") {
      throw new Error(
        `view '${options.view}' is dynamic; single-revision mode supports structural views only`,
      );
    }
    const output =
      selected.kind === "element"
        ? renderStructuralDiff({
            viewId: options.view,
            baselineData: baseline,
            resultData: result,
            baselineView: selected.baselineView,
            resultView: selected.resultView,
          })
        : renderSequenceView({
            viewId: options.view,
            view: selected.view,
          });
    process.stdout.write(output);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    process.stderr.write(`Error: ${message}\n`);
    process.exitCode = 1;
  }
}

main();
