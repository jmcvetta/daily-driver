/** Shared Mermaid text encoding and deterministic ordering helpers. */

const RESERVED_WORDS = new Set([
  "activate",
  "actor",
  "alt",
  "and",
  "autonumber",
  "box",
  "break",
  "critical",
  "deactivate",
  "else",
  "end",
  "flowchart",
  "graph",
  "loop",
  "note",
  "opt",
  "option",
  "par",
  "participant",
  "rect",
  "sequencediagram",
  "subgraph",
]);

const CHARACTER_ENTITIES: Record<string, string> = {
  "#": "#35;",
  '"': "#34;",
  "%": "#37;",
  "&": "#38;",
  "'": "#39;",
  ";": "#59;",
  "<": "#60;",
  ">": "#62;",
  "\\": "#92;",
  "`": "#96;",
};

/**
 * encodeMermaidText returns text safe for a Mermaid label, title, message, or
 * note position. It encodes syntax-significant characters, line breaks, and
 * whole-text reserved words in one pass, so entity codes introduced here are
 * never encoded again.
 */
export function encodeMermaidText(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  const text = String(value);
  const trimmed = text.trim();
  const reservedWholeWord =
    trimmed.length > 0 &&
    /^[A-Za-z]+$/.test(trimmed) &&
    RESERVED_WORDS.has(trimmed.toLowerCase());
  const firstNonSpace = text.search(/\S/);
  let output = "";
  let index = 0;
  while (index < text.length) {
    const character = text[index];
    const code = text.charCodeAt(index);

    if (character === "\r" && text[index + 1] === "\n") {
      output += " ";
      index += 2;
      continue;
    }
    if (
      code < 0x20 ||
      code === 0x7f ||
      code === 0x2028 ||
      code === 0x2029
    ) {
      output += " ";
      index += 1;
      continue;
    }

    if (reservedWholeWord && index === firstNonSpace) {
      output += `#${code};`;
      index += 1;
      continue;
    }

    const entity = CHARACTER_ENTITIES[character];
    if (entity !== undefined) {
      output += entity;
    } else {
      output += character;
    }
    index += 1;
  }
  return output;
}

/** ordinalCompare orders strings by UTF-16 code units, independent of locale. */
export function ordinalCompare(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

/** normalizeDescription extracts inert text from a LikeC4 description value. */
export function normalizeDescription(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  if (typeof value === "string") {
    return value.replace(/\r\n?/g, "\n");
  }
  if (typeof value === "object" && !Array.isArray(value)) {
    const record = value as Record<string, unknown>;
    if (typeof record.txt === "string") {
      return record.txt.replace(/\r\n?/g, "\n");
    }
    if (typeof record.md === "string") {
      return record.md.replace(/\r\n?/g, "\n");
    }
  }
  return "";
}

/** normalizeTags returns a deterministic sorted set of tag strings. */
export function normalizeTags(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }
  const unique = new Set<string>();
  for (const entry of value) {
    if (typeof entry === "string") {
      unique.add(entry);
    }
  }
  return [...unique].sort(ordinalCompare);
}
