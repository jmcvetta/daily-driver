import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { loadModelPair } from "./likec4-mermaid/model.mts";
import { renderSequenceView } from "./likec4-mermaid/sequence.mts";
import { renderStructuralDiff } from "./likec4-mermaid/structural.mts";
import { selectView } from "./likec4-mermaid/views.mts";

const scriptsDirectory = dirname(fileURLToPath(import.meta.url));
const cliPath = join(scriptsDirectory, "likec4-mermaid.mts");
const packageDirectory = join(scriptsDirectory, "likec4-mermaid");

const requireFromPackage = createRequire(
  join(packageDirectory, "package.json"),
);
const { JSDOM } = requireFromPackage("jsdom");
const dom = new JSDOM("<!doctype html><html><body></body></html>");
globalThis.window = dom.window;
globalThis.document = dom.window.document;

const mermaidPackage = JSON.parse(
  readFileSync(
    join(packageDirectory, "node_modules", "mermaid", "package.json"),
    "utf8",
  ),
);
const mermaidEntry = join(
  packageDirectory,
  "node_modules",
  "mermaid",
  mermaidPackage.module ?? mermaidPackage.main,
);
const { default: mermaid } = await import(
  pathToFileURL(mermaidEntry).href
);
mermaid.initialize({ startOnLoad: false });

const TYPES = {
  MESSAGE: 0,
  NOTE: 2,
  LOOP_START: 10,
  LOOP_END: 11,
  ALT_START: 12,
  ALT_ELSE: 13,
  ALT_END: 14,
  OPT_START: 15,
  OPT_END: 16,
  PAR_START: 19,
  PAR_AND: 20,
  PAR_END: 21,
  BREAK_START: 30,
  BREAK_END: 31,
};

const MINIMAL_MODEL = `specification {
  element component
}
model {
  gate = component 'Dispatcher'
  worker = component 'Worker'
  gate -> worker 'Run'
}
views {
  view overview {
    include *
    autoLayout TopBottom
  }
}
diff change 'Route through a lock' {
  remove {
    gate -> worker 'Run'
  }
  add {
    lock = component 'Lock'
    gate -> lock 'Acquire'
    lock -> worker 'Run'
  }
  views {
    dynamic view guarded {
      variant sequence
      gate -> lock 'Acquire'
      alt {
        when 'Granted' {
          lock -> worker 'Run'
        }
        else 'Busy' {
          lock -> gate 'Wait'
        }
      }
    }
  }
}
`;

const MINIMAL_SEQUENCE = `sequenceDiagram
    participant p0 as Dispatcher
    participant p1 as Lock
    participant p2 as Worker
    p0->>p1: Acquire
    alt Granted
        p1->>p2: Run
    else Busy
        p1->>p0: Wait
    end
`;

function runCli(modelSource, args) {
  const root = mkdtempSync(join(tmpdir(), "likec4-mermaid-test-"));
  try {
    const modelPath = join(root, "model.c4");
    if (modelSource !== null) {
      writeFileSync(modelPath, modelSource);
    }
    const before =
      modelSource === null ? null : readFileSync(modelPath);
    const scratchDirectory = join(root, "scratch");
    const workDirectory = join(root, "work");
    mkdirSync(scratchDirectory);
    mkdirSync(workDirectory);
    const result = spawnSync(
      process.execPath,
      [
        cliPath,
        "--model",
        modelPath,
        ...args,
      ],
      {
        cwd: workDirectory,
        encoding: "utf8",
        env: {
          ...process.env,
          TMPDIR: scratchDirectory,
          NO_COLOR: "1",
        },
        maxBuffer: 32 * 1024 * 1024,
        timeout: 120000,
      },
    );
    if (result.error !== undefined) {
      throw result.error;
    }
    if (before !== null) {
      assert.deepEqual(
        readFileSync(modelPath),
        before,
        "the supplied model file was modified",
      );
    }
    assert.deepEqual(
      readdirSync(scratchDirectory),
      [],
      "temporary workspace was not cleaned up",
    );
    return {
      status: result.status,
      stdout: result.stdout ?? "",
      stderr: result.stderr ?? "",
    };
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

function memoize(operation) {
  let result;
  return () => {
    result ??= operation();
    return result;
  };
}

const minimalGuarded = memoize(() =>
  runCli(MINIMAL_MODEL, ["--diff", "change", "--view", "guarded"]),
);
const minimalOverview = memoize(() =>
  runCli(MINIMAL_MODEL, ["--diff", "change", "--view", "overview"]),
);
const minimalBaseOverview = memoize(() =>
  runCli(MINIMAL_MODEL, ["--view", "overview"]),
);

function decodeMermaidText(raw) {
  if (raw === null || raw === undefined) {
    return raw;
  }
  const html = String(raw)
    .replaceAll("ﬂ°°", "&#")
    .replaceAll("ﬂ°", "&")
    .replaceAll("¶ß", ";");
  const element = dom.window.document.createElement("div");
  element.innerHTML = html;
  return element.textContent;
}

async function parseDiagram(source) {
  return mermaid.mermaidAPI.getDiagramFromText(source);
}

async function parseSequence(source) {
  const diagram = await parseDiagram(source);
  assert.equal(diagram.type, "sequence");
  const actors = [...diagram.db.getActors().entries()].map(
    ([id, actor]) => ({
      id,
      description: decodeMermaidText(actor.description),
    }),
  );
  const messages = diagram.db.getMessages().map((message) => ({
    type: message.type,
    from: message.from,
    to: message.to,
    message: decodeMermaidText(message.message ?? ""),
  }));
  return { actorKeys: diagram.db.getActorKeys(), actors, messages };
}

async function parseFlowchart(source) {
  const diagram = await parseDiagram(source);
  assert.equal(diagram.type, "flowchart-v2");
  const vertices = [...diagram.db.getVertices().entries()].map(
    ([id, vertex]) => ({
      id,
      text: decodeMermaidText(vertex.text),
      classes: vertex.classes,
    }),
  );
  const subgraphs = diagram.db.getSubGraphs().map((subgraph) => ({
    id: subgraph.id,
    title: decodeMermaidText(subgraph.title),
    nodes: subgraph.nodes,
    classes: subgraph.classes,
  }));
  const edges = diagram.db.getEdges().map((edge) => ({
    from: edge.start,
    to: edge.end,
    text: decodeMermaidText(edge.text ?? ""),
    type: edge.type,
    stroke: edge.stroke,
  }));
  return {
    direction: diagram.db.getDirection(),
    vertices,
    subgraphs,
    edges,
    classes: diagram.db.getClasses(),
  };
}

function vertexText(parsed, id) {
  const vertex = parsed.vertices.find((entry) => entry.id === id);
  assert.ok(vertex, `missing vertex ${id}`);
  return vertex.text;
}

function edgeSummary(parsed, edge) {
  return `${vertexText(parsed, edge.from)} -> ${vertexText(parsed, edge.to)}: ${edge.text}`;
}

function structuralProject(views, relations = {}) {
  return { views, relations };
}

function structuralView(direction, nodes, edges) {
  return {
    _type: "element",
    autoLayout: { direction },
    nodes,
    edges,
  };
}

function dynamicView(nodes, edges, flow) {
  return {
    _type: "dynamic",
    variant: "sequence",
    autoLayout: { direction: "LR" },
    nodes,
    edges,
    flow,
  };
}

function node(id, title, extra = {}) {
  return {
    id,
    modelRef: id,
    kind: "component",
    title,
    parent: null,
    children: [],
    ...extra,
  };
}

function relation(id, source, target, title, extra = {}) {
  return {
    id,
    source: { model: source },
    target: { model: target },
    title,
    ...extra,
  };
}

function viewEdge(id, source, target, label, relations) {
  return { id, source, target, label, relations, parent: null };
}

function renderStructural(baseline, result, viewId) {
  const selected = selectView(baseline, result, viewId);
  assert.equal(selected.kind, "element");
  return renderStructuralDiff({
    viewId,
    baselineData: baseline,
    resultData: result,
    baselineView: selected.baselineView,
    resultView: selected.resultView,
  });
}

function renderSequence(baseline, result, viewId) {
  const selected = selectView(baseline, result, viewId);
  assert.equal(selected.kind, "dynamic");
  return renderSequenceView({ viewId, view: selected.view });
}

// ---------------------------------------------------------------------------
// Real CLI end-to-end fixtures
// ---------------------------------------------------------------------------

test("minimal fixture renders the exact guarded sequence and overview flowchart", async () => {
  const guarded = minimalGuarded();
  assert.equal(guarded.status, 0, guarded.stderr);
  assert.equal(guarded.stdout, MINIMAL_SEQUENCE);
  assert.ok(guarded.stdout.endsWith("\n"));
  assert.ok(!guarded.stdout.endsWith("\n\n"));

  const sequence = await parseSequence(guarded.stdout);
  assert.deepEqual(sequence.actors, [
    { id: "p0", description: "Dispatcher" },
    { id: "p1", description: "Lock" },
    { id: "p2", description: "Worker" },
  ]);
  assert.deepEqual(
    sequence.messages.map(({ type, from, to, message }) => ({
      type,
      from,
      to,
      message,
    })),
    [
      { type: 0, from: "p0", to: "p1", message: "Acquire" },
      { type: 12, from: undefined, to: undefined, message: "Granted" },
      { type: 0, from: "p1", to: "p2", message: "Run" },
      { type: 13, from: undefined, to: undefined, message: "Busy" },
      { type: 0, from: "p1", to: "p0", message: "Wait" },
      { type: 14, from: undefined, to: undefined, message: "" },
    ],
  );

  const overview = minimalOverview();
  assert.equal(overview.status, 0, overview.stderr);
  const flowchart = await parseFlowchart(overview.stdout);
  assert.equal(flowchart.direction, "TB");
  assert.deepEqual(
    flowchart.vertices.map(({ id, text, classes }) => ({
      id,
      text,
      classes,
    })),
    [
      { id: "n0", text: "Dispatcher", classes: [] },
      { id: "n1", text: "+ Lock", classes: ["mmAdded"] },
      { id: "n2", text: "Worker", classes: [] },
    ],
  );
  assert.deepEqual(
    flowchart.edges.map((edge) => ({
      from: edge.from,
      to: edge.to,
      text: edge.text,
      type: edge.type,
    })),
    [
      { from: "n0", to: "n1", text: "+ Acquire", type: "arrow_point" },
      { from: "n0", to: "n2", text: "− Run", type: "arrow_point" },
      { from: "n1", to: "n2", text: "+ Run", type: "arrow_point" },
    ],
  );
  assert.ok(!overview.stdout.includes("[...]"));
  assert.match(overview.stdout, /linkStyle 0 stroke:#2e7d32/);
  assert.match(
    overview.stdout,
    /linkStyle 1 stroke:#c62828,stroke-width:2px,stroke-dasharray: 5 5/,
  );
  assert.match(overview.stdout, /linkStyle 2 stroke:#2e7d32/);
});

const SINGLE_REVISION_MODEL = `specification { element component }
model {
  cloud = component 'Cloud' {
    gateway = component 'Gateway'
    worker = component 'Worker'
  }
  store = component 'Store'
  cloud.gateway -> cloud.worker 'Dispatch request'
  cloud.worker -> store 'Persist result'
}
views {
  view current {
    include cloud
    include cloud.*
    include store
    autoLayout LeftRight
  }
  dynamic view currentSequence {
    variant sequence
    cloud.gateway -> cloud.worker 'Dispatch request'
  }
}
`;

test("single revision renders nested groups and labeled directed relationships without diff styling", async () => {
  const result = runCli(SINGLE_REVISION_MODEL, ["--view", "current"]);
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.equal(flowchart.direction, "LR");
  assert.equal(flowchart.subgraphs.length, 1);
  assert.equal(flowchart.subgraphs[0].title, "Cloud");
  assert.deepEqual(
    flowchart.edges.map((edge) => edgeSummary(flowchart, edge)),
    [
      "Gateway -> Worker: Dispatch request",
      "Worker -> Store: Persist result",
    ],
  );
  assert.ok(result.stdout.endsWith("\n"));
  assert.ok(!/linkStyle|classDef mm|[+~−]/u.test(result.stdout));
  assert.equal(runCli(SINGLE_REVISION_MODEL, ["--view", "current"]).stdout, result.stdout);
});

test("omitting --diff renders only the computed baseline even when the model declares a diff", async () => {
  const result = minimalBaseOverview();
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.deepEqual(
    flowchart.vertices.map((entry) => entry.text),
    ["Dispatcher", "Worker"],
  );
  assert.deepEqual(
    flowchart.edges.map((edge) => edgeSummary(flowchart, edge)),
    ["Dispatcher -> Worker: Run"],
  );
  assert.ok(!/[+~−]|linkStyle|classDef mm/u.test(result.stdout));
});

test("real LikeC4 export proves baseline lacks the added view while result keeps labels, order and direction", () => {
  const root = mkdtempSync(join(tmpdir(), "likec4-export-proof-"));
  const originalTmpdir = process.env.TMPDIR;
  try {
    const modelPath = join(root, "model.c4");
    writeFileSync(modelPath, MINIMAL_MODEL);
    const scratch = join(root, "scratch");
    mkdirSync(scratch);
    process.env.TMPDIR = scratch;
    const { baseline, result } = loadModelPair({
      modelPath,
      diffName: "change",
    });
    assert.equal(baseline.views.guarded, undefined);
    assert.equal(result.views.guarded._type, "dynamic");
    assert.equal(result.views.guarded.variant, "sequence");
    assert.deepEqual(
      baseline.views.overview.nodes.map((entry) => entry.title),
      ["Dispatcher", "Worker"],
    );
    assert.deepEqual(
      result.views.overview.nodes.map((entry) => entry.title),
      ["Dispatcher", "Lock", "Worker"],
    );
    assert.equal(result.views.overview.autoLayout.direction, "TB");
    assert.deepEqual(
      result.views.guarded.nodes.map((entry) => entry.title),
      ["Dispatcher", "Lock", "Worker"],
    );
    const guardedEdges = result.views.guarded.edges;
    assert.deepEqual(
      guardedEdges.map((entry) => entry.label),
      ["Acquire", "Run", "Wait"],
    );
    assert.equal(guardedEdges[2].dir, "back");
    assert.deepEqual(
      result.views.guarded.flow.map((entry) =>
        typeof entry === "string" ? entry : entry._type,
      ),
      ["step-01", "alt"],
    );
    assert.deepEqual(readdirSync(scratch), []);
  } finally {
    if (originalTmpdir === undefined) {
      delete process.env.TMPDIR;
    } else {
      process.env.TMPDIR = originalTmpdir;
    }
    rmSync(root, { recursive: true, force: true });
  }
});

const REFERENCE_MODEL = `specification { element component }
model {
  dispatcher = component 'Dispatcher'
  op1 = component 'Operation One'
  op2 = component 'Operation Two'
  dispatcher -> op1 'Run one'
  dispatcher -> op2 'Run two'
}
views {
  view routes {
    include *
    autoLayout LeftRight
  }
}
diff lock 'Exclusive lock' {
  remove {
    dispatcher -> op1 'Run one'
    dispatcher -> op2 'Run two'
  }
  add {
    lock = component 'Exclusive Lock'
    op3 = component 'Operation Three'
    dispatcher -> lock 'Acquire'
    lock -> op1 'Run one'
    lock -> op2 'Run two'
    lock -> op3 'Run three'
  }
}
`;

const referenceRoutes = memoize(() =>
  runCli(REFERENCE_MODEL, ["--diff", "lock", "--view", "routes"]),
);

test("reference structural case removes both direct routes, adds four routes and two elements, retains actors", async () => {
  const result = referenceRoutes();
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.equal(flowchart.direction, "LR");
  assert.deepEqual(
    flowchart.vertices.map((entry) => ({
      text: entry.text,
      classes: entry.classes,
    })),
    [
      { text: "Dispatcher", classes: [] },
      { text: "+ Exclusive Lock", classes: ["mmAdded"] },
      { text: "Operation One", classes: [] },
      { text: "Operation Two", classes: [] },
      { text: "+ Operation Three", classes: ["mmAdded"] },
    ],
  );
  const summaries = flowchart.edges.map((edge) =>
    edgeSummary(flowchart, edge),
  );
  assert.deepEqual(summaries, [
    "Dispatcher -> + Exclusive Lock: + Acquire",
    "Dispatcher -> Operation One: − Run one",
    "Dispatcher -> Operation Two: − Run two",
    "+ Exclusive Lock -> Operation One: + Run one",
    "+ Exclusive Lock -> Operation Two: + Run two",
    "+ Exclusive Lock -> + Operation Three: + Run three",
  ]);
  assert.equal(flowchart.edges.length, 6);
  const removedIndexes = flowchart.edges
    .map((edge, index) => (edge.text.startsWith("−") ? index : -1))
    .filter((index) => index >= 0);
  assert.deepEqual(removedIndexes, [1, 2]);
  for (const index of [0, 3, 4, 5]) {
    assert.match(
      result.stdout,
      new RegExp(`linkStyle ${index} stroke:#2e7d32,stroke-width:2px`),
    );
  }
  for (const index of [1, 2]) {
    assert.match(
      result.stdout,
      new RegExp(
        `linkStyle ${index} stroke:#c62828,stroke-width:2px,stroke-dasharray: 5 5`,
      ),
    );
  }
  assert.ok(!result.stdout.includes("~"));
  assert.ok(!result.stdout.includes("[...]"));
});

const RICH_STRUCTURAL_MODEL = `specification {
  element component
  relationship async
  tag base
  tag rpc
  tag next
}
model {
  a = component 'A' {
    #base
    technology 'old-tech'
    description 'old desc'
  }
  b = component 'B'
  a -> b 'read' {
    #rpc
    technology 'SQL'
    description 'old read'
  }
  a -> b 'check'
  b -> a 'reply'
}
views {
  view aggregate {
    include *
    autoLayout LeftRight
  }
  view expanded {
    include a -> b with {
      multiple true
    }
    autoLayout RightLeft
  }
}
diff change 'Change' {
  remove {
    a -> b 'read'
    b -> a 'reply'
  }
  add {
    a -> b 'read' {
      #next
      technology 'HTTP'
      description 'new read'
    }
    a -> b 'reply'
    extend a {
      #next
    }
  }
}
`;

const richAggregate = memoize(() =>
  runCli(RICH_STRUCTURAL_MODEL, ["--diff", "change", "--view", "aggregate"]),
);
const richExpanded = memoize(() =>
  runCli(RICH_STRUCTURAL_MODEL, ["--diff", "change", "--view", "expanded"]),
);

test("rich structural view marks modified fields, expands parallel edges, and treats a reversed direction as remove plus add", async () => {
  const result = richAggregate();
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.equal(flowchart.direction, "LR");
  const nodeA = flowchart.vertices.find((entry) => entry.id === "n0");
  assert.equal(nodeA.classes.includes("mmModified"), true);
  assert.match(nodeA.text, /^~ A /);
  assert.match(
    nodeA.text,
    /tags: "base" → "base, next"/,
  );

  const edges = flowchart.edges.map((edge) => ({
    from: edge.from,
    to: edge.to,
    text: edge.text,
  }));
  assert.ok(!result.stdout.includes("[...]"));
  const readEdge = edges.find((edge) => edge.text.startsWith("~ read"));
  assert.ok(readEdge);
  assert.equal(readEdge.from, "n0");
  assert.equal(readEdge.to, "n1");
  assert.match(readEdge.text, /technology: "SQL" → "HTTP"/);
  assert.match(readEdge.text, /description: "old read" → "new read"/);
  assert.match(readEdge.text, /tags: "rpc" → "next"/);
  assert.deepEqual(
    edges.filter((edge) => edge.text.includes("check")),
    [{ from: "n0", to: "n1", text: "check" }],
  );
  assert.deepEqual(
    edges.filter((edge) => edge.text.includes("reply")),
    [
      { from: "n0", to: "n1", text: "+ reply" },
      { from: "n1", to: "n0", text: "− reply" },
    ],
  );
});

test("expanded parallel edges keep separate relationships without a collapsed label", async () => {
  const result = richExpanded();
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.equal(flowchart.direction, "RL");
  const edges = flowchart.edges.map((edge) => ({
    from: edge.from,
    to: edge.to,
    text: edge.text,
  }));
  assert.equal(edges.length, 3);
  assert.ok(
    edges.some(
      (edge) =>
        edge.from === "n0" &&
        edge.to === "n1" &&
        edge.text.startsWith("~ read") &&
        edge.text.includes('technology: "SQL" → "HTTP"'),
    ),
  );
  assert.deepEqual(
    edges.filter((edge) => !edge.text.startsWith("~ read")),
    [
      { from: "n0", to: "n1", text: "+ reply" },
      { from: "n0", to: "n1", text: "check" },
    ],
  );
  assert.ok(!result.stdout.includes("[...]"));
});

const GROUPED_MODEL = `specification {
  element system
  element component
  tag base
  tag next
}
model {
  cloud = system 'Cloud' {
    gate = component 'Dispatcher' {
      #base
      technology 'Node.js'
    }
    worker = component 'Worker'
    store = component 'Store'
    gate -> worker 'Run'
  }
}
views {
  view grouped {
    group 'Outer' {
      group 'Workers' {
        include cloud.gate, cloud.worker
      }
      include cloud.store
    }
    autoLayout RightLeft
  }
  view nested {
    include cloud
    include cloud.*
    autoLayout TopBottom
  }
}
diff change 'Change' {
  add {
    extend cloud.gate {
      #next
    }
  }
}
`;

const groupedOutput = memoize(() =>
  runCli(GROUPED_MODEL, ["--diff", "change", "--view", "grouped"]),
);
const nestedOutput = memoize(() =>
  runCli(GROUPED_MODEL, ["--diff", "change", "--view", "nested"]),
);

test("nested groups render as nested subgraphs and preserve explicit layout direction", async () => {
  const result = groupedOutput();
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.equal(flowchart.direction, "RL");
  assert.equal(flowchart.subgraphs.length, 2);
  const outer = flowchart.subgraphs.find((entry) => entry.title === "Outer");
  const workers = flowchart.subgraphs.find(
    (entry) => entry.title === "Workers",
  );
  assert.ok(outer);
  assert.ok(workers);
  assert.ok(flowchart.subgraphs.some((entry) => entry.nodes.includes(workers.id)));
  const gate = flowchart.vertices.find((entry) =>
    entry.text.startsWith("~ Dispatcher"),
  );
  assert.ok(gate);
  assert.ok(gate.classes.includes("mmModified"));
  assert.match(gate.text, /tags: "base" → "base, next"/);
});

test("element hierarchy nests child nodes inside a parent subgraph and keeps edges attached to the hierarchy", async () => {
  const result = nestedOutput();
  assert.equal(result.status, 0, result.stderr);
  const flowchart = await parseFlowchart(result.stdout);
  assert.equal(flowchart.direction, "TB");
  assert.equal(flowchart.subgraphs.length, 1);
  const cloud = flowchart.subgraphs[0];
  assert.equal(cloud.title, "Cloud");
  assert.equal(cloud.nodes.length, 3);
  assert.equal(flowchart.vertices.filter((entry) => entry.classes.includes("mmModified")).length, 1);
  assert.ok(
    flowchart.edges.some(
      (edge) =>
        edge.text === "Run" &&
        vertexText(flowchart, edge.from).startsWith("~ Dispatcher") &&
        vertexText(flowchart, edge.to) === "Worker",
    ),
  );
});

const BEHAVIORAL_MODEL = `specification { element component }
model {
  candidate = component 'Candidate Store'
  validator = component 'Validator'
  protected = component 'Protected Records'
  flag = component 'Flag'
  a = component 'Actor A'
  b = component 'Actor B'
  a -> b 'ask'
  b -> candidate 'list'
  candidate -> validator 'validate'
  validator -> candidate 'record'
  candidate -> protected 'remove'
  candidate -> flag 'check'
  flag -> candidate 'reply'
}
views {
  dynamic view guardedUpdate {
    variant sequence
    a -> b 'request update'
    loop 'over candidates' {
      b -> candidate 'read candidate'
      opt 'skip protected' {
        candidate -> protected 'is protected?'
      }
      break 'invalid evidence' {
        candidate -> a 'stop'
      }
      opt 'optionally update before removal' {
        candidate -> validator 'validate evidence'
        validator -> candidate 'accept'
      }
      candidate -> candidate 'update record'
    }
    alt 'reuse decision' {
      when 'flag absent' {
        flag -> candidate 'check identity before reuse'
      }
      if 'flag false' {
        flag -> candidate 'validate before rebuild'
      }
      else 'other value' {
        flag -> candidate 'reject'
      }
    }
    par 'independent work' {
      candidate -> protected 'scan protected'
      validator -> flag 'check flag'
    }
    a -> a 'self check'
    candidate -> a 'reply to earlier participant'
  }
}
diff update 'Update' {
  remove {
    candidate -> protected 'remove'
  }
  add {
    candidate -> validator 'verify before delete'
  }
}
`;

const behavioralOutput = memoize(() =>
  runCli(BEHAVIORAL_MODEL, [
    "--diff",
    "update",
    "--view",
    "guardedUpdate",
  ]),
);

test("behavioral sequence keeps loops, options, early stop and nested decisions in order", async () => {
  const result = behavioralOutput();
  assert.equal(result.status, 0, result.stderr);
  const parsed = await parseSequence(result.stdout);
  const alias = (description) => {
    const actor = parsed.actors.find(
      (entry) => entry.description === description,
    );
    assert.ok(actor, `missing actor ${description}`);
    return actor.id;
  };
  const a = alias("Actor A");
  const b = alias("Actor B");
  const candidate = alias("Candidate Store");
  const protectedActor = alias("Protected Records");
  const validator = alias("Validator");
  const flag = alias("Flag");

  const normalized = parsed.messages.map((message) =>
    message.type === TYPES.MESSAGE
      ? {
          type: message.type,
          from: message.from,
          to: message.to,
          message: message.message,
        }
      : { type: message.type, message: message.message },
  );

  assert.deepEqual(normalized, [
    { type: 0, from: a, to: b, message: "request update" },
    { type: 10, message: "over candidates" },
    { type: 0, from: b, to: candidate, message: "read candidate" },
    { type: 15, message: "skip protected" },
    { type: 0, from: candidate, to: protectedActor, message: "is protected?" },
    { type: 16, message: "" },
    { type: 30, message: "invalid evidence" },
    { type: 0, from: candidate, to: a, message: "stop" },
    { type: 31, message: "" },
    { type: 15, message: "optionally update before removal" },
    { type: 0, from: candidate, to: validator, message: "validate evidence" },
    { type: 0, from: validator, to: candidate, message: "accept" },
    { type: 16, message: "" },
    { type: 0, from: candidate, to: candidate, message: "update record" },
    { type: 11, message: "" },
    { type: 2, message: "reuse decision" },
    { type: 12, message: "flag absent" },
    { type: 0, from: flag, to: candidate, message: "check identity before reuse" },
    { type: 13, message: "flag false" },
    { type: 0, from: flag, to: candidate, message: "validate before rebuild" },
    { type: 13, message: "other value" },
    { type: 0, from: flag, to: candidate, message: "reject" },
    { type: 14, message: "" },
    { type: 19, message: "independent work" },
    { type: 0, from: candidate, to: protectedActor, message: "scan protected" },
    { type: 20, message: "" },
    { type: 0, from: validator, to: flag, message: "check flag" },
    { type: 21, message: "" },
    { type: 0, from: a, to: a, message: "self check" },
    { type: 0, from: candidate, to: a, message: "reply to earlier participant" },
  ]);

  const rebuildIndex = normalized.findIndex(
    (entry) => entry.message === "validate before rebuild",
  );
  const rejectIndex = normalized.findIndex(
    (entry) => entry.message === "reject",
  );
  assert.ok(rebuildIndex > normalized.findIndex((entry) => entry.type === 12));
  assert.ok(rejectIndex > rebuildIndex);
  assert.ok(
    !normalized
      .slice(0, normalized.findIndex((entry) => entry.type === 12))
      .some((entry) =>
        ["validate before rebuild", "reject", "check identity before reuse"].includes(
          entry.message,
        ),
      ),
  );
});

test("parallel and self messages preserve branch, self-call and reply direction", async () => {
  const result = behavioralOutput();
  assert.equal(result.status, 0, result.stderr);
  const parsed = await parseSequence(result.stdout);
  const selfMessage = parsed.messages.find(
    (entry) => entry.message === "self check",
  );
  assert.equal(selfMessage.from, selfMessage.to);
  const reply = parsed.messages.find(
    (entry) => entry.message === "reply to earlier participant",
  );
  const a = parsed.actors.find((entry) => entry.description === "Actor A");
  const candidate = parsed.actors.find(
    (entry) => entry.description === "Candidate Store",
  );
  assert.equal(reply.from, candidate.id);
  assert.equal(reply.to, a.id);

  const parStart = parsed.messages.findIndex(
    (entry) => entry.type === 19 && entry.message === "independent work",
  );
  const andIndex = parsed.messages.findIndex(
    (entry) => entry.type === 20,
  );
  const parEnd = parsed.messages.findIndex((entry) => entry.type === 21);
  assert.ok(parStart >= 0 && parStart < andIndex && andIndex < parEnd);
  assert.equal(
    parsed.messages[parStart + 1].message,
    "scan protected",
  );
  assert.equal(parsed.messages[andIndex + 1].message, "check flag");
});

const ESCAPING_DYNAMIC_MODEL = `specification { element component }
model {
  first = component "First # hash; semi 'quote' <script>x</script> end"
  second = component "Second | pipe [brackets] (parens) \`tick\` %% comment"
  first -> second "send #1; end <b>bold</b> \`code\` %%{init: {'theme':'dark'}}%%"
}
views {
  dynamic view escape {
    variant sequence
    first -> second "step #1; end 'q' <script>alert(1)</script>"
    loop "end" {
      second -> first "back; \`x\` %%{init: {'theme':'dark'}}%% [link](http://example.com)"
    }
  }
}
diff change 'Change' {
  remove {
    first -> second "send #1; end <b>bold</b> \`code\` %%{init: {'theme':'dark'}}%%"
  }
  add {
    first -> second "changed #2; end <i>ital</i>"
  }
}
`;

test("syntax-laden labels stay inert and cannot add participants, steps, directives or markup", async () => {
  const result = runCli(ESCAPING_DYNAMIC_MODEL, [
    "--diff",
    "change",
    "--view",
    "escape",
  ]);
  assert.equal(result.status, 0, result.stderr);
  assert.ok(!result.stdout.includes("<script"));
  assert.ok(!result.stdout.includes("<b>"));
  assert.ok(!result.stdout.includes("<!"));
  assert.ok(!result.stdout.includes("%%"));
  assert.ok(!result.stdout.includes("`"));
  assert.match(result.stdout, /#35;/);
  assert.match(result.stdout, /#59;/);
  assert.match(result.stdout, /#37;/);
  const parsed = await parseSequence(result.stdout);
  assert.equal(parsed.actors.length, 2);
  assert.deepEqual(
    parsed.actors.map((entry) => entry.description),
    [
      "First # hash; semi 'quote' <script>x</script> end",
      "Second | pipe [brackets] (parens) `tick` %% comment",
    ],
  );
  assert.deepEqual(
    parsed.messages.map((entry) => ({
      type: entry.type,
      message: entry.message,
    })),
    [
      { type: 0, message: "step #1; end 'q' <script>alert(1)</script>" },
      { type: 10, message: "end" },
      {
        type: 0,
        message:
          "back; `x` %%{init: {'theme':'dark'}}%% [link](http://example.com)",
      },
      { type: 11, message: "" },
    ],
  );
  assert.equal(
    parsed.messages.filter((entry) => entry.type === 0).length,
    2,
  );
});

test("independent runs produce byte-identical output", () => {
  const firstGuarded = minimalGuarded();
  const secondGuarded = runCli(MINIMAL_MODEL, [
    "--diff",
    "change",
    "--view",
    "guarded",
  ]);
  assert.equal(firstGuarded.status, 0, firstGuarded.stderr);
  assert.equal(secondGuarded.status, 0, secondGuarded.stderr);
  assert.equal(secondGuarded.stdout, firstGuarded.stdout);
});

// ---------------------------------------------------------------------------
// Failure behavior
// ---------------------------------------------------------------------------

const AMBIGUOUS_MODEL = `specification { element component }
model {
  a = component 'A'
  b = component 'B'
  a -> b 'read'
  a -> b 'write'
}
views {
  view pairs {
    include *
  }
}
diff change 'Change' {
  remove {
    a -> b 'read'
    a -> b 'write'
  }
  add {
    a -> b 'fetch'
    a -> b 'save'
  }
}
`;

const TRY_MODEL = `specification { element component }
model {
  a = component 'A'
  b = component 'B'
  a -> b 'go'
}
views {
  dynamic view attempt {
    variant sequence
    a -> b 'go'
    try {
      a -> b 'try step'
    } catch 'failure' {
      b -> a 'error'
    }
  }
}
diff change 'Change' {
  add {
    c = component 'C'
  }
}
`;

test("CLI rejects ambiguous relationship identity and unsupported try fragments with empty stdout", () => {
  const ambiguous = runCli(AMBIGUOUS_MODEL, [
    "--diff",
    "change",
    "--view",
    "pairs",
  ]);
  assert.notEqual(ambiguous.status, 0);
  assert.equal(ambiguous.stdout, "");
  assert.match(ambiguous.stderr, /view 'pairs'/u);
  assert.match(ambiguous.stderr, /ambiguous relationship identity/u);
  assert.match(ambiguous.stderr, /a -> b/u);

  const unsupported = runCli(TRY_MODEL, [
    "--diff",
    "change",
    "--view",
    "attempt",
  ]);
  assert.notEqual(unsupported.status, 0);
  assert.equal(unsupported.stdout, "");
  assert.match(unsupported.stderr, /view 'attempt'/u);
  assert.match(unsupported.stderr, /unsupported dynamic fragment 'try'/u);
});

test("single-revision mode rejects invalid input and missing or dynamic views without stdout and cleans scratch", () => {
  for (const [source, view, diagnostic] of [
    ["not a LikeC4 model", "missing", "Error:"],
    [SINGLE_REVISION_MODEL, "missing", "not found"],
    [SINGLE_REVISION_MODEL, "currentSequence", "dynamic"],
  ]) {
    const result = runCli(source, ["--view", view]);
    assert.notEqual(result.status, 0);
    assert.equal(result.stdout, "");
    assert.match(result.stderr, new RegExp(diagnostic, "u"));
  }
});

test("invalid model and unknown diff fail with empty stdout and actionable stderr", () => {
  const invalid = runCli("specification { element component }\nmodel {\n  broken = component\n  broken -> missing 'x'\n}\n", [
    "--diff",
    "change",
    "--view",
    "overview",
  ]);
  assert.notEqual(invalid.status, 0);
  assert.equal(invalid.stdout, "");
  assert.match(invalid.stderr, /LikeC4/u);
  assert.match(invalid.stderr, /Invalid|failed/u);

  const unknownDiff = runCli(MINIMAL_MODEL, [
    "--diff",
    "does-not-exist",
    "--view",
    "overview",
  ]);
  assert.notEqual(unknownDiff.status, 0);
  assert.equal(unknownDiff.stdout, "");
  assert.match(unknownDiff.stderr, /does-not-exist/);

  const missingModel = runCli(null, [
    "--diff",
    "change",
    "--view",
    "overview",
  ]);
  assert.notEqual(missingModel.status, 0);
  assert.equal(missingModel.stdout, "");
  assert.match(missingModel.stderr, /cannot read model file/u);
});

test("pure structural errors reject ambiguous identities, missing references, orientation and grouping conflicts", () => {
  const baseline = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "a", "b", "[...]", ["r1", "r2"]),
    ]),
  }, {
    r1: relation("r1", "a", "b", "read"),
    r2: relation("r2", "a", "b", "write"),
  });
  const result = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "a", "b", "[...]", ["r1", "r2"]),
    ]),
  }, {
    r1: relation("r1", "a", "b", "fetch"),
    r2: relation("r2", "a", "b", "save"),
  });
  assert.throws(
    () => renderStructural(baseline, result, "v"),
    /view 'v'.*ambiguous relationship identity.*a -> b/u,
  );

  const missingRelation = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "a", "b", "Missing", ["nope"]),
    ]),
  });
  assert.throws(
    () => renderStructural(missingRelation, missingRelation, "v"),
    /references missing relation 'nope'/u,
  );

  const missingNode = structuralProject({
    v: structuralView("TB", [node("a", "A")], [
      viewEdge("e1", "ghost", "a", "Missing", ["r1"]),
    ]),
  }, { r1: relation("r1", "a", "a", "Missing") });
  assert.throws(
    () => renderStructural(missingNode, missingNode, "v"),
    /references a missing view node/u,
  );

  const orientation = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "a", "b", "Back", ["r1"]),
    ]),
  }, {
    r1: relation("r1", "b", "a", "Back"),
  });
  assert.throws(
    () => renderStructural(orientation, orientation, "v"),
    /orientation cannot be resolved/u,
  );

  const groupedResult = structuralProject({
    v: structuralView(
      "TB",
      [
        node("g", "Group", { modelRef: undefined, kind: "@group", children: ["a"] }),
        node("a", "A", { parent: "g" }),
      ],
      [],
    ),
  });
  assert.throws(
    () => renderStructural(baseline, groupedResult, "v"),
    /grouping conflict/u,
  );

  const directionConflict = structuralProject({
    v: structuralView("LR", [node("a", "A")], []),
  });
  const directionOther = structuralProject({
    v: structuralView("TB", [node("a", "A")], []),
  });
  assert.throws(
    () => renderStructural(directionConflict, directionOther, "v"),
    /layout direction conflict/u,
  );

  const missingView = structuralProject({});
  assert.throws(
    () => selectView(missingView, missingView, "v"),
    /not found in either/u,
  );

  const dynamic = { views: { v: dynamicView([], [], []) } };
  assert.throws(
    () => selectView(baseline, dynamic, "v"),
    /view kind changed/u,
  );

  const unsupported = {
    views: { v: { _type: "deployment", autoLayout: { direction: "TB" }, nodes: [], edges: [] } },
  };
  assert.throws(
    () => selectView(unsupported, unsupported, "v"),
    /unsupported view type/u,
  );
});

test("pure structural cases cover multiplicity, reversed direction, one-sided views, tags-as-sets, descriptions and escaping", async () => {
  const baseline = structuralProject({
    v: structuralView("TB", [node("a", "A")], [
      viewEdge("e1", "a", "a", "[...]", ["r1", "r2"]),
    ]),
  }, {
    r1: relation("r1", "a", "a", "dup"),
    r2: relation("r2", "a", "a", "dup"),
  });
  const resultOne = structuralProject({
    v: structuralView("TB", [node("a", "A")], [
      viewEdge("e1", "a", "a", "[...]", ["r1"]),
    ]),
  }, {
    r1: relation("r1", "a", "a", "dup"),
  });
  const multiplicity = await parseFlowchart(renderStructural(baseline, resultOne, "v"));
  assert.equal(multiplicity.edges.length, 2);
  assert.deepEqual(
    multiplicity.edges.map((edge) => edge.text).sort(),
    ["dup", "− dup"],
  );
  assert.ok(!renderStructural(baseline, resultOne, "v").includes("[...]"));

  const reversedBaseline = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "a", "b", "Call", ["r1"]),
    ]),
  }, { r1: relation("r1", "a", "b", "Call") });
  const reversedResult = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "b", "a", "Call", ["r1"]),
    ]),
  }, { r1: relation("r1", "b", "a", "Call") });
  const reversed = await parseFlowchart(renderStructural(reversedBaseline, reversedResult, "v"));
  assert.deepEqual(
    reversed.edges.map((edge) => edge.text).sort(),
    ["+ Call", "− Call"],
  );

  const oneSided = await parseFlowchart(renderStructural(
    structuralProject({}),
    resultOne,
    "v",
  ));
  assert.equal(oneSided.vertices[0].text, "+ A");
  assert.equal(oneSided.edges[0].text, "+ dup");
  assert.equal(
    oneSided.edges[0].type,
    "arrow_point",
  );

  const fieldsBaseline = structuralProject({
    v: structuralView("TB", [
      node("a", "Same", {
        technology: "Old",
        description: { txt: "old desc" },
        tags: ["b", "a"],
      }),
      node("b", "B", { tags: ["x"] }),
    ], []),
  });
  const fieldsResult = structuralProject({
    v: structuralView("TB", [
      node("a", "Same", {
        technology: "",
        description: { md: "new desc" },
        tags: ["b", "a"],
      }),
      node("b", "B", { tags: ["x"] }),
    ], []),
  });
  const fields = await parseFlowchart(renderStructural(fieldsBaseline, fieldsResult, "v"));
  const modifiedA = fields.vertices.find((entry) => entry.text.startsWith("~ Same"));
  assert.ok(modifiedA);
  assert.match(modifiedA.text, /technology: "Old" → ""/u);
  assert.match(modifiedA.text, /description: "old desc" → "new desc"/u);
  assert.ok(!modifiedA.text.includes("tags:"));

  const inertTagsBaseline = structuralProject({
    v: structuralView("TB", [node("a", "A", { tags: ["b", "a"] })], []),
  });
  const inertTagsResult = structuralProject({
    v: structuralView("TB", [node("a", "A", { tags: ["a", "b"] })], []),
  });
  const inertTags = await parseFlowchart(renderStructural(inertTagsBaseline, inertTagsResult, "v"));
  assert.equal(inertTags.vertices[0].text, "A");

  const nastyTitle = "A # hash; \"quote\" <script>alert(1)</script> end %% `code`";
  const nastyRelation = "send; end #1 <b>bold</b>";
  const nastyBaseline = structuralProject({
    v: structuralView("TB", [node("a", nastyTitle), node("b", "B")], [
      viewEdge("e1", "a", "b", nastyRelation, ["r1"]),
    ]),
  }, { r1: relation("r1", "a", "b", nastyRelation) });
  const nastySource = renderStructural(nastyBaseline, nastyBaseline, "v");
  assert.ok(!nastySource.includes("<script"));
  assert.ok(!nastySource.includes("<b>"));
  assert.ok(!nastySource.includes("%%"));
  assert.ok(!nastySource.includes("`"));
  assert.match(nastySource, /#35;/);
  assert.match(nastySource, /#59;/);
  const nastyParsed = await parseFlowchart(nastySource);
  assert.equal(nastyParsed.vertices.length, 2);
  assert.equal(nastyParsed.edges.length, 1);
  assert.equal(nastyParsed.vertices[0].text, nastyTitle);
  assert.equal(nastyParsed.edges[0].text, nastyRelation);

  const bidirectional = structuralProject({
    v: structuralView("TB", [node("a", "A"), node("b", "B")], [
      viewEdge("e1", "a", "b", "Sync", ["r1"]),
    ]),
  }, {
    r1: relation("r1", "a", "b", "Sync", { isBidirectional: true }),
  });
  const bidirectionalParsed = await parseFlowchart(
    renderStructural(bidirectional, bidirectional, "v"),
  );
  assert.equal(bidirectionalParsed.edges[0].type, "double_arrow_point");

  const permutedBaseline = structuredClone(baseline);
  const permutedView = permutedBaseline.views.v;
  permutedView.nodes.reverse();
  permutedView.edges.reverse();
  permutedView.edges[0].relations.reverse();
  permutedBaseline.relations = Object.fromEntries(
    Object.entries(permutedBaseline.relations).reverse(),
  );
  assert.equal(
    renderStructural(permutedBaseline, resultOne, "v"),
    renderStructural(baseline, resultOne, "v"),
  );

  const unorderedBaseline = structuralProject({
    v: structuralView("LR", [
      node("a", "Alpha"),
      node("b", "Beta"),
    ], [
      viewEdge("e1", "a", "b", "One", ["r1"]),
      viewEdge("e2", "b", "a", "Two", ["r2"]),
    ]),
  }, {
    r1: relation("r1", "a", "b", "One"),
    r2: relation("r2", "b", "a", "Two"),
  });
  const unorderedResult = structuralProject({
    v: structuralView("LR", [node("a", "Alpha"), node("b", "Beta")], []),
  });
  const unorderedPermuted = structuredClone(unorderedBaseline);
  unorderedPermuted.views.v.nodes.reverse();
  unorderedPermuted.views.v.edges.reverse();
  for (const edge of unorderedPermuted.views.v.edges) {
    edge.relations.reverse();
  }
  unorderedPermuted.relations = Object.fromEntries(
    Object.entries(unorderedPermuted.relations).reverse(),
  );
  assert.equal(
    renderStructural(unorderedPermuted, unorderedResult, "v"),
    renderStructural(unorderedBaseline, unorderedResult, "v"),
  );
});

// ---------------------------------------------------------------------------
// Pure dynamic renderer edge cases
// ---------------------------------------------------------------------------

test("dynamic text positions neutralize line breaks and control characters", async () => {
  const view = dynamicView(
    [{ id: "a", title: "Line\nBreak", modelRef: "a" }],
    [
      {
        id: "s1",
        source: "a",
        target: "a",
        label: "one\ntwo\tthree",
        relations: [],
      },
    ],
    ["s1"],
  );
  const source = renderSequenceView({ viewId: "seq", view });
  assert.ok(!source.includes("Line\nBreak"));
  const parsed = await parseSequence(source);
  assert.equal(parsed.actors[0].description, "Line Break");
  assert.equal(parsed.messages[0].message, "one two three");
});

test("pure dynamic errors fail on missing step, missing actor, invalid branch and unsupported try", () => {
  const nodes = [
    { id: "a", title: "A", modelRef: "a" },
    { id: "b", title: "B", modelRef: "b" },
  ];
  const edges = [viewEdge("s1", "a", "b", "Step", [])];

  const missingStep = dynamicView(nodes, edges, ["missing"]);
  assert.throws(
    () =>
      renderSequenceView({ viewId: "seq", view: missingStep }),
    /view 'seq'.*missing step 'missing'/u,
  );

  const missingActor = dynamicView(
    nodes,
    [
      { id: "s1", source: "a", target: "ghost", label: "Step", relations: [] },
    ],
    ["s1"],
  );
  assert.throws(
    () =>
      renderSequenceView({ viewId: "seq", view: missingActor }),
    /view 'seq'.*missing actor 'ghost'/u,
  );

  const invalidBranch = dynamicView(nodes, edges, [
    {
      _type: "alt",
      id: "alt-1",
      flow: [{ _type: "opt", id: "opt", flow: ["s1"] }],
    },
  ]);
  assert.throws(
    () =>
      renderSequenceView({ viewId: "seq", view: invalidBranch }),
    /view 'seq'.*invalid alt branch/u,
  );

  const unsupported = dynamicView(nodes, edges, [
    { _type: "try", id: "try-1", flow: [] },
  ]);
  assert.throws(
    () => renderSequenceView({ viewId: "seq", view: unsupported }),
    /view 'seq'.*unsupported dynamic fragment 'try'/u,
  );
});

test("pure dynamic rendering preserves participant order, repeated calls, right-to-left direction and fragment titles", async () => {
  const nodes = [
    { id: "z", title: "Zeta", modelRef: "z" },
    { id: "a", title: "Alpha", modelRef: "a" },
  ];
  const edges = [
    { id: "one", source: "z", target: "a", label: "first", relations: [] },
    { id: "two", source: "a", target: "z", label: "back", relations: [], dir: "back" },
    { id: "three", source: "z", target: "a", label: "first", relations: [] },
    { id: "four", source: "z", target: "z", label: "self", relations: [] },
  ];
  const view = dynamicView(nodes, edges, [
    "one",
    "two",
    "three",
    {
      _type: "alt",
      id: "alt",
      title: "Outer title",
      flow: [
        { _type: "alt-when", id: "w", title: "When one", flow: ["four"] },
        { _type: "alt-if", id: "i", title: "If two", flow: ["one"] },
        { _type: "alt-else", id: "e", title: "Else three", flow: ["two"] },
      ],
    },
  ]);
  const source = renderSequenceView({ viewId: "seq", view });
  const parsed = await parseSequence(source);
  assert.deepEqual(
    parsed.actors.map((entry) => ({
      id: entry.id,
      description: entry.description,
    })),
    [
      { id: "p0", description: "Zeta" },
      { id: "p1", description: "Alpha" },
    ],
  );
  assert.deepEqual(
    parsed.messages.map((entry) => ({
      type: entry.type,
      from: entry.from,
      to: entry.to,
      message: entry.message,
    })),
    [
      { type: 0, from: "p0", to: "p1", message: "first" },
      { type: 0, from: "p1", to: "p0", message: "back" },
      { type: 0, from: "p0", to: "p1", message: "first" },
      { type: 2, from: "p0", to: "p1", message: "Outer title" },
      { type: 12, from: undefined, to: undefined, message: "When one" },
      { type: 0, from: "p0", to: "p0", message: "self" },
      { type: 13, from: undefined, to: undefined, message: "If two" },
      { type: 0, from: "p0", to: "p1", message: "first" },
      { type: 13, from: undefined, to: undefined, message: "Else three" },
      { type: 0, from: "p1", to: "p0", message: "back" },
      { type: 14, from: undefined, to: undefined, message: "" },
    ],
  );
});
