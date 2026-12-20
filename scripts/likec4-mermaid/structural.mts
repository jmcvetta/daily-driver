/** Deterministic structural-view comparison and Mermaid flowchart output. */

import {
  encodeMermaidText,
  normalizeDescription,
  normalizeTags,
  ordinalCompare,
} from "./text.mts";

const DIRECTIONS = new Set(["TB", "BT", "LR", "RL"]);

const STATUS_MARKERS: Record<string, string> = {
  added: "+",
  modified: "~",
  removed: "−",
  unchanged: "",
};

const NODE_CLASS_NAMES: Record<string, string> = {
  added: "mmAdded",
  modified: "mmModified",
  removed: "mmRemoved",
};

const NODE_CLASS_DEFINITIONS: Record<string, string> = {
  added: "fill:#d4edda,stroke:#2e7d32,color:#124116",
  modified: "fill:#fff3cd,stroke:#b26a00,color:#5c3c00",
  removed: "fill:#fdecea,stroke:#c62828,color:#7f1d1d,stroke-dasharray: 5 5",
};

const LINK_STYLES: Record<string, string> = {
  added: "stroke:#2e7d32,stroke-width:2px",
  modified: "stroke:#b26a00,stroke-width:2px",
  removed: "stroke:#c62828,stroke-width:2px,stroke-dasharray: 5 5",
};

function isPlainObject(value: unknown): value is Record<string, any> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function sortedKeys(values: Iterable<string>): string[] {
  return [...new Set(values)].sort(ordinalCompare);
}

function arraysEqual(left: string[], right: string[]): boolean {
  if (left.length !== right.length) {
    return false;
  }
  for (let index = 0; index < left.length; index += 1) {
    if (left[index] !== right[index]) {
      return false;
    }
  }
  return true;
}

type NodeEntry = {
  key: string;
  title: string;
  kind: string;
  technology: string;
  description: string;
  tags: string[];
  parentKey: string | null;
  modelRef: string | null;
  isGroup: boolean;
};

type RelationEntry = {
  fromKey: string;
  toKey: string;
  actualFrom: string;
  actualTo: string;
  label: string;
  rawTitle: string;
  kind: string;
  technology: string;
  description: string;
  tags: string[];
  bidirectional: boolean;
};

type EdgeResult = {
  status: "added" | "removed" | "modified" | "unchanged";
  oldEntry: RelationEntry | null;
  newEntry: RelationEntry | null;
};

type ViewData = {
  records: Map<string, NodeEntry>;
  keyByRawId: Map<string, string>;
  direction: string | null;
};

function belongsToModel(modelRef: string, ancestor: string): boolean {
  return modelRef === ancestor || modelRef.startsWith(`${ancestor}.`);
}

function viewDirection(view: Record<string, any>, viewId: string): string {
  const autoLayout = view.autoLayout;
  if (!isPlainObject(autoLayout) || typeof autoLayout.direction !== "string") {
    throw new Error(
      `view '${viewId}': structural view is missing its autoLayout direction`,
    );
  }
  if (!DIRECTIONS.has(autoLayout.direction)) {
    throw new Error(
      `view '${viewId}': unsupported layout direction '${autoLayout.direction}'`,
    );
  }
  return autoLayout.direction;
}

function extractViewNodes(
  view: Record<string, any> | null,
  data: Record<string, any>,
  viewId: string,
): ViewData {
  if (view === null) {
    return { records: new Map(), keyByRawId: new Map(), direction: null };
  }
  if (!Array.isArray(view.nodes) || !Array.isArray(view.edges)) {
    throw new Error(`view '${viewId}': unsupported structural view shape`);
  }
  const direction = viewDirection(view, viewId);
  const rawById = new Map<string, Record<string, any>>();
  for (const raw of view.nodes) {
    if (!isPlainObject(raw) || typeof raw.id !== "string" || raw.id === "") {
      throw new Error(`view '${viewId}': node is missing an id`);
    }
    if (rawById.has(raw.id)) {
      throw new Error(`view '${viewId}': duplicate node id '${raw.id}'`);
    }
    rawById.set(raw.id, raw);
  }
  for (const raw of rawById.values()) {
    const parent = raw.parent;
    if (parent !== null && parent !== undefined) {
      if (typeof parent !== "string" || !rawById.has(parent)) {
        throw new Error(
          `view '${viewId}': node '${raw.id}' references a missing parent`,
        );
      }
    }
    if (raw.modelRef !== null && raw.modelRef !== undefined) {
      if (typeof raw.modelRef !== "string") {
        throw new Error(
          `view '${viewId}': node '${raw.id}' has an invalid modelRef`,
        );
      }
      if (
        isPlainObject(data.elements) &&
        !Object.prototype.hasOwnProperty.call(data.elements, raw.modelRef)
      ) {
        throw new Error(
          `view '${viewId}': node '${raw.id}' references missing model element '${raw.modelRef}'`,
        );
      }
    }
    if (raw.children !== null && raw.children !== undefined) {
      if (!Array.isArray(raw.children)) {
        throw new Error(
          `view '${viewId}': node '${raw.id}' has an invalid children list`,
        );
      }
    }
  }

  const keyByRawId = new Map<string, string>();
  const visiting = new Set<string>();
  const resolveKey = (rawId: string): string => {
    const known = keyByRawId.get(rawId);
    if (known !== undefined) {
      return known;
    }
    if (visiting.has(rawId)) {
      throw new Error(`view '${viewId}': node hierarchy contains a cycle`);
    }
    visiting.add(rawId);
    const raw = rawById.get(rawId);
    if (raw === undefined) {
      throw new Error(`view '${viewId}': missing node '${rawId}'`);
    }
    const parent = raw.parent;
    const parentKey =
      parent === null || parent === undefined ? "" : resolveKey(parent);
    let key: string;
    if (typeof raw.modelRef === "string" && raw.modelRef.length > 0) {
      key = raw.modelRef;
    } else if (raw.kind === "@group") {
      const title = typeof raw.title === "string" ? raw.title : "";
      key = `group:${parentKey}/${JSON.stringify(title)}`;
    } else {
      key = `view:${rawId}`;
    }
    visiting.delete(rawId);
    keyByRawId.set(rawId, key);
    return key;
  };
  for (const rawId of rawById.keys()) {
    resolveKey(rawId);
  }

  const records = new Map<string, NodeEntry>();
  for (const [rawId, raw] of rawById) {
    const key = keyByRawId.get(rawId);
    if (key === undefined) {
      throw new Error(`view '${viewId}': missing node '${rawId}'`);
    }
    if (records.has(key)) {
      throw new Error(
        `view '${viewId}': ambiguous node grouping for '${key}'`,
      );
    }
    const parent = raw.parent;
    const parentKey =
      parent === null || parent === undefined
        ? null
        : (keyByRawId.get(parent) ?? null);
    records.set(key, {
      key,
      title: typeof raw.title === "string" ? raw.title : "",
      kind: typeof raw.kind === "string" ? raw.kind : "",
      technology: typeof raw.technology === "string" ? raw.technology : "",
      description: normalizeDescription(raw.description),
      tags: normalizeTags(raw.tags),
      parentKey,
      modelRef:
        typeof raw.modelRef === "string" && raw.modelRef.length > 0
          ? raw.modelRef
          : null,
      isGroup: raw.kind === "@group",
    });
  }

  const derivedChildren = new Map<string, Set<string>>();
  for (const record of records.values()) {
    if (record.parentKey !== null) {
      const children = derivedChildren.get(record.parentKey) ?? new Set();
      children.add(record.key);
      derivedChildren.set(record.parentKey, children);
    }
  }
  for (const [rawId, raw] of rawById) {
    if (raw.children === null || raw.children === undefined) {
      continue;
    }
    const key = keyByRawId.get(rawId);
    if (key === undefined) {
      throw new Error(`view '${viewId}': missing node '${rawId}'`);
    }
    const listed = new Set<string>();
    for (const childId of raw.children) {
      const childKey = keyByRawId.get(childId);
      if (typeof childId !== "string" || childKey === undefined) {
        throw new Error(
          `view '${viewId}': node '${rawId}' has an inconsistent hierarchy`,
        );
      }
      listed.add(childKey);
    }
    const derived = derivedChildren.get(key) ?? new Set<string>();
    if (
      listed.size !== derived.size ||
      [...listed].some((childKey) => !derived.has(childKey))
    ) {
      throw new Error(
        `view '${viewId}': node '${rawId}' has an inconsistent hierarchy`,
      );
    }
  }

  return { records, keyByRawId, direction };
}

function effectiveRelationLabel(
  relationTitle: string,
  edgeLabel: unknown,
): string {
  if (typeof edgeLabel !== "string" || edgeLabel.length === 0) {
    return relationTitle;
  }
  if (edgeLabel === "[...]") {
    return relationTitle;
  }
  if (relationTitle.length === 0 || edgeLabel === relationTitle) {
    return edgeLabel;
  }
  return `${edgeLabel}: ${relationTitle}`;
}

function extractExpandedRelations(
  view: Record<string, any> | null,
  data: Record<string, any>,
  viewData: ViewData,
  viewId: string,
): RelationEntry[] {
  if (view === null) {
    return [];
  }
  const relations = data.relations;
  if (!isPlainObject(relations)) {
    throw new Error(`view '${viewId}': missing relations dictionary`);
  }
  const elements = isPlainObject(data.elements) ? data.elements : null;
  const entries: RelationEntry[] = [];
  for (const rawEdge of view.edges) {
    if (!isPlainObject(rawEdge)) {
      throw new Error(`view '${viewId}': edge has an unsupported shape`);
    }
    if (
      typeof rawEdge.source !== "string" ||
      typeof rawEdge.target !== "string"
    ) {
      throw new Error(
        `view '${viewId}': edge is missing its source or target`,
      );
    }
    const sourceKey = viewData.keyByRawId.get(rawEdge.source);
    const targetKey = viewData.keyByRawId.get(rawEdge.target);
    if (sourceKey === undefined || targetKey === undefined) {
      throw new Error(
        `view '${viewId}': edge references a missing view node`,
      );
    }
    const sourceNode = viewData.records.get(sourceKey);
    const targetNode = viewData.records.get(targetKey);
    if (sourceNode === undefined || targetNode === undefined) {
      throw new Error(
        `view '${viewId}': edge references a missing view node`,
      );
    }
    if (!Array.isArray(rawEdge.relations) || rawEdge.relations.length === 0) {
      throw new Error(
        `view '${viewId}': edge ${sourceKey} -> ${targetKey} has no model relations`,
      );
    }
    for (const relationKey of rawEdge.relations) {
      if (typeof relationKey !== "string") {
        throw new Error(
          `view '${viewId}': edge ${sourceKey} -> ${targetKey} has an invalid relation reference`,
        );
      }
      if (!Object.prototype.hasOwnProperty.call(relations, relationKey)) {
        throw new Error(
          `view '${viewId}': edge ${sourceKey} -> ${targetKey} references missing relation '${relationKey}'`,
        );
      }
      const relation = relations[relationKey];
      if (!isPlainObject(relation)) {
        throw new Error(
          `view '${viewId}': edge ${sourceKey} -> ${targetKey} references an invalid relation`,
        );
      }
      const actualFrom =
        isPlainObject(relation.source) &&
        typeof relation.source.model === "string"
          ? relation.source.model
          : null;
      const actualTo =
        isPlainObject(relation.target) &&
        typeof relation.target.model === "string"
          ? relation.target.model
          : null;
      if (
        actualFrom === null ||
        actualFrom === "" ||
        actualTo === null ||
        actualTo === ""
      ) {
        throw new Error(
          `view '${viewId}': relation '${relationKey}' has unresolved orientation`,
        );
      }
      if (
        elements !== null &&
        (!Object.prototype.hasOwnProperty.call(elements, actualFrom) ||
          !Object.prototype.hasOwnProperty.call(elements, actualTo))
      ) {
        throw new Error(
          `view '${viewId}': relation '${relationKey}' references a missing model element`,
        );
      }
      if (
        sourceNode.modelRef === null ||
        targetNode.modelRef === null ||
        !belongsToModel(actualFrom, sourceNode.modelRef) ||
        !belongsToModel(actualTo, targetNode.modelRef)
      ) {
        throw new Error(
          `view '${viewId}': relation '${relationKey}' orientation cannot be resolved for edge endpoints ${sourceKey} -> ${targetKey}`,
        );
      }
      const relationTitle =
        typeof relation.title === "string" ? relation.title : "";
      entries.push({
        fromKey: sourceKey,
        toKey: targetKey,
        actualFrom,
        actualTo,
        label: effectiveRelationLabel(relationTitle, rawEdge.label),
        rawTitle: relationTitle,
        kind: typeof relation.kind === "string" ? relation.kind : "",
        technology:
          typeof relation.technology === "string" ? relation.technology : "",
        description: normalizeDescription(relation.description),
        tags: normalizeTags(relation.tags),
        bidirectional: relation.isBidirectional === true,
      });
    }
  }
  return entries;
}

function identityKey(entry: RelationEntry): string {
  return JSON.stringify([
    entry.kind,
    entry.rawTitle,
    entry.bidirectional ? "bidirectional" : "directed",
  ]);
}

function semanticKey(entry: RelationEntry): string {
  return JSON.stringify([
    entry.fromKey,
    entry.toKey,
    entry.actualFrom,
    entry.actualTo,
    entry.label,
    entry.kind,
    entry.technology,
    entry.description,
    entry.tags,
    entry.bidirectional ? "bidirectional" : "directed",
  ]);
}

function groupEntries(
  entries: RelationEntry[],
  keyOf: (entry: RelationEntry) => string,
): Map<string, RelationEntry[]> {
  const grouped = new Map<string, RelationEntry[]>();
  for (const entry of entries) {
    const key = keyOf(entry);
    const bucket = grouped.get(key) ?? [];
    bucket.push(entry);
    grouped.set(key, bucket);
  }
  return grouped;
}

function cancelIdentical(
  oldEntries: RelationEntry[],
  newEntries: RelationEntry[],
): {
  matched: Array<[RelationEntry, RelationEntry]>;
  remainingOld: RelationEntry[];
  remainingNew: RelationEntry[];
} {
  const oldByKey = groupEntries(oldEntries, semanticKey);
  const newByKey = groupEntries(newEntries, semanticKey);
  const matched: Array<[RelationEntry, RelationEntry]> = [];
  const remainingOld: RelationEntry[] = [];
  const remainingNew: RelationEntry[] = [];
  const keys = sortedKeys([
    ...oldByKey.keys(),
    ...newByKey.keys(),
  ]);
  for (const key of keys) {
    const olds = oldByKey.get(key) ?? [];
    const news = newByKey.get(key) ?? [];
    const common = Math.min(olds.length, news.length);
    for (let index = 0; index < common; index += 1) {
      matched.push([olds[index], news[index]]);
    }
    remainingOld.push(...olds.slice(common));
    remainingNew.push(...news.slice(common));
  }
  return { matched, remainingOld, remainingNew };
}

function pairDisplay(entry: RelationEntry): string {
  return `${entry.actualFrom} -> ${entry.actualTo}`;
}

function relationEquals(left: RelationEntry, right: RelationEntry): boolean {
  return (
    semanticKey(left) === semanticKey(right)
  );
}

function matchRelationPair(
  oldEntries: RelationEntry[],
  newEntries: RelationEntry[],
  viewId: string,
): EdgeResult[] {
  const results: EdgeResult[] = [];
  const oldByIdentity = groupEntries(oldEntries, identityKey);
  const newByIdentity = groupEntries(newEntries, identityKey);
  const identityKeys = sortedKeys([
    ...oldByIdentity.keys(),
    ...newByIdentity.keys(),
  ]);
  const leftoverOld: RelationEntry[] = [];
  const leftoverNew: RelationEntry[] = [];
  for (const key of identityKeys) {
    const olds = oldByIdentity.get(key) ?? [];
    const news = newByIdentity.get(key) ?? [];
    if (olds.length === 0) {
      leftoverNew.push(...news);
      continue;
    }
    if (news.length === 0) {
      leftoverOld.push(...olds);
      continue;
    }
    const cancelled = cancelIdentical(olds, news);
    for (const [oldEntry, newEntry] of cancelled.matched) {
      results.push({ status: "unchanged", oldEntry, newEntry });
    }
    if (
      cancelled.remainingOld.length > 0 &&
      cancelled.remainingNew.length > 0
    ) {
      if (
        cancelled.remainingOld.length === 1 &&
        cancelled.remainingNew.length === 1
      ) {
        results.push({
          status: "modified",
          oldEntry: cancelled.remainingOld[0],
          newEntry: cancelled.remainingNew[0],
        });
      } else {
        const sample = cancelled.remainingOld[0] ?? cancelled.remainingNew[0];
        throw new Error(
          `view '${viewId}': ambiguous relationship identity for ${pairDisplay(sample)} (kind '${sample.kind || "default"}')`,
        );
      }
    } else {
      leftoverOld.push(...cancelled.remainingOld);
      leftoverNew.push(...cancelled.remainingNew);
    }
  }

  const crossCancelled = cancelIdentical(leftoverOld, leftoverNew);
  for (const [oldEntry, newEntry] of crossCancelled.matched) {
    results.push({ status: "unchanged", oldEntry, newEntry });
  }
  const oldByKind = groupEntries(crossCancelled.remainingOld, (entry) => entry.kind);
  const newByKind = groupEntries(crossCancelled.remainingNew, (entry) => entry.kind);
  const kindKeys = sortedKeys([...oldByKind.keys(), ...newByKind.keys()]);
  for (const kind of kindKeys) {
    const olds = oldByKind.get(kind) ?? [];
    const news = newByKind.get(kind) ?? [];
    if (olds.length === 0) {
      for (const newEntry of news) {
        results.push({ status: "added", oldEntry: null, newEntry });
      }
      continue;
    }
    if (news.length === 0) {
      for (const oldEntry of olds) {
        results.push({ status: "removed", oldEntry, newEntry: null });
      }
      continue;
    }
    if (olds.length === 1 && news.length === 1) {
      if (relationEquals(olds[0], news[0])) {
        results.push({
          status: "unchanged",
          oldEntry: olds[0],
          newEntry: news[0],
        });
      } else {
        results.push({
          status: "modified",
          oldEntry: olds[0],
          newEntry: news[0],
        });
      }
      continue;
    }
    throw new Error(
      `view '${viewId}': ambiguous relationship identity for ${pairDisplay(olds[0] ?? news[0])} (kind '${kind || "default"}')`,
    );
  }
  return results;
}

function compareAllRelations(
  oldEntries: RelationEntry[],
  newEntries: RelationEntry[],
  viewId: string,
): EdgeResult[] {
  const oldByPair = groupEntries(
    oldEntries,
    (entry) => `${entry.actualFrom}\u0000${entry.actualTo}`,
  );
  const newByPair = groupEntries(
    newEntries,
    (entry) => `${entry.actualFrom}\u0000${entry.actualTo}`,
  );
  const pairKeys = new Set<string>([
    ...oldByPair.keys(),
    ...newByPair.keys(),
  ]);
  // Sort pairs by their actual endpoints so error reporting and matching are
  // independent of input array order.
  const orderedPairs = [...pairKeys].sort((left, right) => {
    const [leftFrom, leftTo] = left.split("\u0000");
    const [rightFrom, rightTo] = right.split("\u0000");
    return (
      ordinalCompare(leftFrom, rightFrom) ||
      ordinalCompare(leftTo, rightTo)
    );
  });
  const results: EdgeResult[] = [];
  for (const pairKey of orderedPairs) {
    const olds = oldByPair.get(pairKey) ?? [];
    const news = newByPair.get(pairKey) ?? [];
    if (olds.length === 0) {
      for (const newEntry of news) {
        results.push({ status: "added", oldEntry: null, newEntry });
      }
      continue;
    }
    if (news.length === 0) {
      for (const oldEntry of olds) {
        results.push({ status: "removed", oldEntry, newEntry: null });
      }
      continue;
    }
    results.push(...matchRelationPair(olds, news, viewId));
  }
  return results;
}

function nodeFieldChanges(
  oldNode: NodeEntry,
  newNode: NodeEntry,
): string[] {
  const changes: string[] = [];
  if (oldNode.title !== newNode.title) {
    changes.push(
      `title: "${oldNode.title}" → "${newNode.title}"`,
    );
  }
  if (oldNode.kind !== newNode.kind) {
    changes.push(`kind: "${oldNode.kind}" → "${newNode.kind}"`);
  }
  if (oldNode.technology !== newNode.technology) {
    changes.push(
      `technology: "${oldNode.technology}" → "${newNode.technology}"`,
    );
  }
  if (oldNode.description !== newNode.description) {
    changes.push(
      `description: "${oldNode.description}" → "${newNode.description}"`,
    );
  }
  if (!arraysEqual(oldNode.tags, newNode.tags)) {
    changes.push(
      `tags: "${oldNode.tags.join(", ")}" → "${newNode.tags.join(", ")}"`,
    );
  }
  return changes;
}

function edgeFieldChanges(
  oldEntry: RelationEntry,
  newEntry: RelationEntry,
): string[] {
  const changes: string[] = [];
  if (oldEntry.fromKey !== newEntry.fromKey) {
    changes.push(
      `source: "${oldEntry.fromKey}" → "${newEntry.fromKey}"`,
    );
  }
  if (oldEntry.toKey !== newEntry.toKey) {
    changes.push(`target: "${oldEntry.toKey}" → "${newEntry.toKey}"`);
  }
  if (oldEntry.label !== newEntry.label) {
    changes.push(`label: "${oldEntry.label}" → "${newEntry.label}"`);
  }
  if (oldEntry.kind !== newEntry.kind) {
    changes.push(`kind: "${oldEntry.kind}" → "${newEntry.kind}"`);
  }
  if (oldEntry.technology !== newEntry.technology) {
    changes.push(
      `technology: "${oldEntry.technology}" → "${newEntry.technology}"`,
    );
  }
  if (oldEntry.description !== newEntry.description) {
    changes.push(
      `description: "${oldEntry.description}" → "${newEntry.description}"`,
    );
  }
  if (!arraysEqual(oldEntry.tags, newEntry.tags)) {
    changes.push(
      `tags: "${oldEntry.tags.join(", ")}" → "${newEntry.tags.join(", ")}"`,
    );
  }
  if (oldEntry.bidirectional !== newEntry.bidirectional) {
    changes.push(
      `direction: "${oldEntry.bidirectional ? "bidirectional" : "directed"}" → "${newEntry.bidirectional ? "bidirectional" : "directed"}"`,
    );
  }
  return changes;
}

function edgeBaseLabel(entry: RelationEntry): string {
  let label = entry.label;
  if (entry.kind.length > 0) {
    label = label.length > 0 ? `${label} [${entry.kind}]` : `[${entry.kind}]`;
  }
  return label;
}

function renderNodeLabel(
  status: string,
  oldNode: NodeEntry | null,
  newNode: NodeEntry | null,
): string {
  const base = status === "removed" ? oldNode : newNode;
  if (base === null) {
    return "";
  }
  const marker = STATUS_MARKERS[status];
  const title = base.title.length > 0 ? base.title : base.key;
  let label = marker.length > 0
    ? title.length > 0
      ? `${marker} ${title}`
      : marker
    : title;
  if (status === "modified" && oldNode !== null && newNode !== null) {
    const changes = nodeFieldChanges(oldNode, newNode);
    if (changes.length > 0) {
      label = label.length > 0 ? `${label} (${changes.join("; ")})` : `(${changes.join("; ")})`;
    }
  }
  return label;
}

function renderEdgeLabel(result: EdgeResult): string {
  const baseEntry =
    result.status === "removed" ? result.oldEntry : result.newEntry;
  if (baseEntry === null) {
    return "";
  }
  const marker = STATUS_MARKERS[result.status];
  const base = edgeBaseLabel(baseEntry);
  let label = marker.length > 0
    ? base.length > 0
      ? `${marker} ${base}`
      : marker
    : base;
  if (
    result.status === "modified" &&
    result.oldEntry !== null &&
    result.newEntry !== null
  ) {
    const changes = edgeFieldChanges(result.oldEntry, result.newEntry);
    if (changes.length > 0) {
      label = label.length > 0
        ? `${label} (${changes.join("; ")})`
        : `(${changes.join("; ")})`;
    }
  }
  return label;
}

function edgeSortParts(result: EdgeResult): {
  sourceKey: string;
  targetKey: string;
  kind: string;
  oldText: string;
  newText: string;
} {
  const baseEntry =
    result.status === "removed" ? result.oldEntry : result.newEntry;
  const sourceKey = baseEntry === null ? "" : baseEntry.fromKey;
  const targetKey = baseEntry === null ? "" : baseEntry.toKey;
  const kind = baseEntry === null ? "" : baseEntry.kind;
  const oldText = result.oldEntry === null ? "" : result.oldEntry.label;
  const newText = result.newEntry === null ? "" : result.newEntry.label;
  return { sourceKey, targetKey, kind, oldText, newText };
}

function relationTieString(entry: RelationEntry | null): string {
  if (entry === null) {
    return "";
  }
  return JSON.stringify([
    entry.fromKey,
    entry.toKey,
    entry.actualFrom,
    entry.actualTo,
    entry.label,
    entry.rawTitle,
    entry.kind,
    entry.technology,
    entry.description,
    entry.tags,
    entry.bidirectional,
  ]);
}

function compareEdgeResults(left: EdgeResult, right: EdgeResult): number {
  const leftParts = edgeSortParts(left);
  const rightParts = edgeSortParts(right);
  return (
    ordinalCompare(leftParts.sourceKey, rightParts.sourceKey) ||
    ordinalCompare(leftParts.targetKey, rightParts.targetKey) ||
    ordinalCompare(leftParts.kind, rightParts.kind) ||
    ordinalCompare(leftParts.oldText, rightParts.oldText) ||
    ordinalCompare(leftParts.newText, rightParts.newText) ||
    ordinalCompare(left.status, right.status) ||
    ordinalCompare(
      relationTieString(left.oldEntry),
      relationTieString(right.oldEntry),
    ) ||
    ordinalCompare(
      relationTieString(left.newEntry),
      relationTieString(right.newEntry),
    )
  );
}

function nodeStatus(
  oldNode: NodeEntry | null,
  newNode: NodeEntry | null,
): "added" | "removed" | "modified" | "unchanged" {
  if (oldNode === null) {
    return "added";
  }
  if (newNode === null) {
    return "removed";
  }
  return nodeFieldChanges(oldNode, newNode).length > 0
    ? "modified"
    : "unchanged";
}

type UnionNode = {
  key: string;
  oldNode: NodeEntry | null;
  newNode: NodeEntry | null;
  status: "added" | "removed" | "modified" | "unchanged";
  parentKey: string | null;
  children: string[];
  isGroup: boolean;
};

/**
 * renderStructuralDiff compares two revision views and renders one Mermaid
 * flowchart with hierarchy, expanded relationships, diff markers, and
 * deterministic aliases and ordering.
 */
export function renderStructuralDiff(options: {
  viewId: string;
  baselineData: Record<string, any>;
  resultData: Record<string, any>;
  baselineView: Record<string, any> | null;
  resultView: Record<string, any> | null;
}): string {
  const { viewId, baselineData, resultData, baselineView, resultView } =
    options;
  const baselineNodes = extractViewNodes(baselineView, baselineData, viewId);
  const resultNodes = extractViewNodes(resultView, resultData, viewId);

  if (
    baselineNodes.direction !== null &&
    resultNodes.direction !== null &&
    baselineNodes.direction !== resultNodes.direction
  ) {
    throw new Error(
      `view '${viewId}': layout direction conflict between '${baselineNodes.direction}' and '${resultNodes.direction}'`,
    );
  }
  const direction = baselineNodes.direction ?? resultNodes.direction;
  if (direction === null) {
    throw new Error(
      `view '${viewId}': structural view is missing its autoLayout direction`,
    );
  }

  const allNodeKeys = sortedKeys([
    ...baselineNodes.records.keys(),
    ...resultNodes.records.keys(),
  ]);
  const unionNodes = new Map<string, UnionNode>();
  for (const key of allNodeKeys) {
    const oldNode = baselineNodes.records.get(key) ?? null;
    const newNode = resultNodes.records.get(key) ?? null;
    const oldParent = oldNode === null ? null : oldNode.parentKey;
    const newParent = newNode === null ? null : newNode.parentKey;
    if (
      oldNode !== null &&
      newNode !== null &&
      oldParent !== newParent
    ) {
      throw new Error(
        `view '${viewId}': grouping conflict for '${key}' (parent '${oldParent ?? "(root)"}' vs '${newParent ?? "(root)"}')`,
      );
    }
    const representative = newNode ?? oldNode;
    if (representative === null) {
      throw new Error(`view '${viewId}': missing node '${key}'`);
    }
    unionNodes.set(key, {
      key,
      oldNode,
      newNode,
      status: nodeStatus(oldNode, newNode),
      parentKey: newNode === null ? oldParent : newParent,
      children: [],
      isGroup: representative.isGroup,
    });
  }
  for (const node of unionNodes.values()) {
    if (node.parentKey !== null) {
      const parent = unionNodes.get(node.parentKey);
      if (parent === undefined) {
        throw new Error(
          `view '${viewId}': grouping conflict for '${node.key}' (missing parent '${node.parentKey}')`,
        );
      }
      parent.children.push(node.key);
    }
  }
  for (const node of unionNodes.values()) {
    node.children.sort(ordinalCompare);
  }
  const roots = allNodeKeys
    .filter((key) => unionNodes.get(key)?.parentKey === null)
    .sort(ordinalCompare);

  const aliases = new Map<string, string>();
  const orderedKeys: string[] = [];
  const visit = (key: string): void => {
    if (aliases.has(key)) {
      throw new Error(
        `view '${viewId}': grouping conflict creates a cycle at '${key}'`,
      );
    }
    const node = unionNodes.get(key);
    if (node === undefined) {
      throw new Error(`view '${viewId}': missing node '${key}'`);
    }
    aliases.set(key, `n${orderedKeys.length}`);
    orderedKeys.push(key);
    for (const child of node.children) {
      visit(child);
    }
  };
  for (const root of roots) {
    visit(root);
  }
  if (orderedKeys.length !== unionNodes.size) {
    throw new Error(
      `view '${viewId}': grouping conflict leaves nodes outside the hierarchy`,
    );
  }

  const oldRelations = extractExpandedRelations(
    baselineView,
    baselineData,
    baselineNodes,
    viewId,
  );
  const newRelations = extractExpandedRelations(
    resultView,
    resultData,
    resultNodes,
    viewId,
  );
  const edgeResults = compareAllRelations(oldRelations, newRelations, viewId);
  edgeResults.sort(compareEdgeResults);

  const lines: string[] = [`flowchart ${direction}`];
  const renderNodeTree = (key: string, depth: number): void => {
    const node = unionNodes.get(key);
    if (node === undefined) {
      throw new Error(`view '${viewId}': missing node '${key}'`);
    }
    const alias = aliases.get(key);
    if (alias === undefined) {
      throw new Error(`view '${viewId}': missing alias for '${key}'`);
    }
    const indent = "    ".repeat(depth + 1);
    const label = encodeMermaidText(
      renderNodeLabel(node.status, node.oldNode, node.newNode),
    );
    if (node.children.length > 0 || node.isGroup) {
      lines.push(`${indent}subgraph ${alias}["${label}"]`);
      for (const child of node.children) {
        renderNodeTree(child, depth + 1);
      }
      lines.push(`${indent}end`);
    } else {
      lines.push(`${indent}${alias}["${label}"]`);
    }
  };
  for (const root of roots) {
    renderNodeTree(root, 0);
  }

  const linkStyles: string[] = [];
  edgeResults.forEach((result, index) => {
    const baseEntry =
      result.status === "removed" ? result.oldEntry : result.newEntry;
    if (baseEntry === null) {
      return;
    }
    const fromAlias = aliases.get(baseEntry.fromKey);
    const toAlias = aliases.get(baseEntry.toKey);
    if (fromAlias === undefined || toAlias === undefined) {
      throw new Error(
        `view '${viewId}': edge references a missing node '${baseEntry.fromKey}' -> '${baseEntry.toKey}'`,
      );
    }
    const arrow = baseEntry.bidirectional ? "<-->" : "-->";
    const label = encodeMermaidText(renderEdgeLabel(result));
    if (label.length > 0) {
      lines.push(`    ${fromAlias} ${arrow}|"${label}"| ${toAlias}`);
    } else {
      lines.push(`    ${fromAlias} ${arrow} ${toAlias}`);
    }
    const style = LINK_STYLES[result.status];
    if (style !== undefined) {
      linkStyles.push(`    linkStyle ${index} ${style}`);
    }
  });

  const usedClasses = new Set<string>();
  const classAssignments: string[] = [];
  for (const key of orderedKeys) {
    const node = unionNodes.get(key);
    const alias = aliases.get(key);
    if (node === undefined || alias === undefined) {
      throw new Error(`view '${viewId}': missing node '${key}'`);
    }
    const className = NODE_CLASS_NAMES[node.status];
    if (className === undefined) {
      continue;
    }
    usedClasses.add(node.status);
    classAssignments.push(`    class ${alias} ${className}`);
  }
  for (const status of ["added", "removed", "modified"]) {
    if (usedClasses.has(status)) {
      lines.push(
        `    classDef ${NODE_CLASS_NAMES[status]} ${NODE_CLASS_DEFINITIONS[status]}`,
      );
    }
  }
  lines.push(...classAssignments);
  lines.push(...linkStyles);

  return `${lines.join("\n")}\n`;
}
