/** Deterministic dynamic-view to Mermaid sequenceDiagram renderer. */

import { encodeMermaidText } from "./text.mts";

function isPlainObject(value: unknown): value is Record<string, any> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function fragmentTitle(title: unknown): string {
  return typeof title === "string" && title.length > 0
    ? ` ${encodeMermaidText(title)}`
    : "";
}

/**
 * renderSequenceView renders one dynamic LikeC4 view as a sequenceDiagram,
 * walking its flow in order and preserving actors, nested fragments, and
 * branch membership without flattening unsupported constructs.
 */
export function renderSequenceView(options: {
  viewId: string;
  view: Record<string, any>;
}): string {
  const { viewId, view } = options;
  if (!isPlainObject(view) || view._type !== "dynamic") {
    throw new Error(`view '${viewId}': expected a dynamic view`);
  }
  if (
    !Array.isArray(view.nodes) ||
    !Array.isArray(view.edges) ||
    !Array.isArray(view.flow)
  ) {
    throw new Error(
      `view '${viewId}': dynamic view is missing nodes, edges, or flow`,
    );
  }

  const aliasByNodeId = new Map<string, string>();
  const lines: string[] = ["sequenceDiagram"];
  view.nodes.forEach((node: unknown, index: number) => {
    if (!isPlainObject(node) || typeof node.id !== "string" || node.id === "") {
      throw new Error(`view '${viewId}': dynamic view node is missing an id`);
    }
    if (aliasByNodeId.has(node.id)) {
      throw new Error(
        `view '${viewId}': duplicate dynamic view actor '${node.id}'`,
      );
    }
    const alias = `p${index}`;
    aliasByNodeId.set(node.id, alias);
    const title =
      typeof node.title === "string" && node.title.length > 0
        ? node.title
        : typeof node.modelRef === "string" && node.modelRef.length > 0
          ? node.modelRef
          : node.id;
    lines.push(`    participant ${alias} as ${encodeMermaidText(title)}`);
  });

  const edgeById = new Map<string, Record<string, any>>();
  for (const edge of view.edges) {
    if (!isPlainObject(edge) || typeof edge.id !== "string" || edge.id === "") {
      throw new Error(`view '${viewId}': dynamic view step is missing an id`);
    }
    if (edgeById.has(edge.id)) {
      throw new Error(
        `view '${viewId}': duplicate dynamic view step '${edge.id}'`,
      );
    }
    if (typeof edge.source !== "string" || edge.source === "") {
      throw new Error(
        `view '${viewId}': step '${edge.id}' is missing its source actor`,
      );
    }
    if (typeof edge.target !== "string" || edge.target === "") {
      throw new Error(
        `view '${viewId}': step '${edge.id}' is missing its target actor`,
      );
    }
    if (!aliasByNodeId.has(edge.source)) {
      throw new Error(
        `view '${viewId}': step '${edge.id}' references missing actor '${edge.source}'`,
      );
    }
    if (!aliasByNodeId.has(edge.target)) {
      throw new Error(
        `view '${viewId}': step '${edge.id}' references missing actor '${edge.target}'`,
      );
    }
    edgeById.set(edge.id, edge);
  }

  const stepLine = (stepId: string, indent: string): string => {
    const edge = edgeById.get(stepId);
    if (edge === undefined) {
      throw new Error(`view '${viewId}': missing step '${stepId}'`);
    }
    const fromAlias = aliasByNodeId.get(edge.source) as string;
    const toAlias = aliasByNodeId.get(edge.target) as string;
    const label =
      typeof edge.label === "string" ? encodeMermaidText(edge.label) : "";
    return `${indent}${fromAlias}->>${toAlias}:${label.length > 0 ? ` ${label}` : ""}`;
  };

  const collectParticipants = (
    flow: unknown[],
    participants: string[],
    seen: Set<string>,
  ): void => {
    for (const item of flow) {
      if (typeof item === "string") {
        const edge = edgeById.get(item);
        if (edge === undefined) {
          throw new Error(`view '${viewId}': missing step '${item}'`);
        }
        for (const nodeId of [edge.source, edge.target]) {
          const alias = aliasByNodeId.get(nodeId);
          if (alias === undefined) {
            throw new Error(
              `view '${viewId}': step '${item}' references missing actor '${nodeId}'`,
            );
          }
          if (!seen.has(alias)) {
            seen.add(alias);
            participants.push(alias);
          }
        }
        continue;
      }
      if (!isPlainObject(item)) {
        throw new Error(`view '${viewId}': invalid dynamic flow item`);
      }
      if (item._type === "alt") {
        if (!Array.isArray(item.flow)) {
          throw new Error(
            `view '${viewId}': invalid alt branch list`,
          );
        }
        for (const branch of item.flow) {
          if (
            !isPlainObject(branch) ||
            !Array.isArray(branch.flow) ||
            !["alt-when", "alt-if", "alt-else"].includes(branch._type)
          ) {
            throw new Error(`view '${viewId}': invalid alt branch`);
          }
          collectParticipants(branch.flow, participants, seen);
        }
        continue;
      }
      if (Array.isArray(item.flow)) {
        collectParticipants(item.flow, participants, seen);
      }
    }
  };

  const emitFlow = (flow: unknown[], level: number): void => {
    const indent = "    ".repeat(level + 1);
    for (const item of flow) {
      if (typeof item === "string") {
        lines.push(stepLine(item, indent));
        continue;
      }
      if (!isPlainObject(item)) {
        throw new Error(`view '${viewId}': invalid dynamic flow item`);
      }
      const type = item._type;
      if (typeof type !== "string" || type.length === 0) {
        throw new Error(
          `view '${viewId}': unsupported dynamic fragment 'unknown'`,
        );
      }
      switch (type) {
        case "loop":
        case "opt":
        case "break": {
          if (!Array.isArray(item.flow)) {
            throw new Error(
              `view '${viewId}': fragment '${type}' is missing its flow`,
            );
          }
          lines.push(`${indent}${type}${fragmentTitle(item.title)}`);
          emitFlow(item.flow, level + 1);
          lines.push(`${indent}end`);
          break;
        }
        case "alt": {
          if (!Array.isArray(item.flow) || item.flow.length === 0) {
            throw new Error(`view '${viewId}': invalid alt branch list`);
          }
          for (const branch of item.flow) {
            if (
              !isPlainObject(branch) ||
              typeof branch._type !== "string" ||
              !["alt-when", "alt-if", "alt-else"].includes(branch._type) ||
              !Array.isArray(branch.flow)
            ) {
              throw new Error(`view '${viewId}': invalid alt branch`);
            }
          }
          if (typeof item.title === "string" && item.title.length > 0) {
            const participants: string[] = [];
            collectParticipants(item.flow, participants, new Set());
            if (view.nodes.length > 0) {
              const first = participants[0] ?? "p0";
              const last = participants[participants.length - 1] ?? first;
              const target = first === last ? first : `${first},${last}`;
              lines.push(
                `${indent}Note over ${target}: ${encodeMermaidText(item.title)}`,
              );
            }
          }
          item.flow.forEach((branch: Record<string, any>, index: number) => {
            const keyword = index === 0 ? "alt" : "else";
            lines.push(
              `${indent}${keyword}${fragmentTitle(branch.title)}`,
            );
            emitFlow(branch.flow, level + 1);
          });
          lines.push(`${indent}end`);
          break;
        }
        case "par": {
          if (!Array.isArray(item.flow)) {
            throw new Error(`view '${viewId}': fragment 'par' is missing its flow`);
          }
          lines.push(`${indent}par${fragmentTitle(item.title)}`);
          item.flow.forEach((child: unknown, index: number) => {
            if (index > 0) {
              lines.push(`${indent}and`);
            }
            if (typeof child === "string") {
              lines.push(stepLine(child, `${indent}    `));
            } else {
              emitFlow([child], level + 1);
            }
          });
          lines.push(`${indent}end`);
          break;
        }
        case "alt-when":
        case "alt-if":
        case "alt-else":
          throw new Error(
            `view '${viewId}': invalid branch '${type}' outside alt`,
          );
        default:
          throw new Error(
            `view '${viewId}': unsupported dynamic fragment '${type}'`,
          );
      }
    }
  };

  emitFlow(view.flow, 0);
  return `${lines.join("\n")}\n`;
}
