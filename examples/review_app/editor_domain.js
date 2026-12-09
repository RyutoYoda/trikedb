// Domain rules used by the browser editor. Keep graph semantics out of DOM code.
const COMMON_NODE_TYPES = [
  "concept", "service", "system", "application", "database", "schema",
  "table", "view", "dataset", "source", "document", "repository",
  "rule", "workflow", "mcp_server", "playbook", "skill",
];

const RELATION_LABELS = {
  USES: { en: "Uses", ja: "使う" },
  READ: { en: "Reads", ja: "読む" },
  READS: { en: "Reads", ja: "読む" },
  READS_FROM: { en: "Reads from", ja: "読む" },
  WRITES_TO: { en: "Writes to", ja: "書き込む" },
  DOCUMENTED_IN: { en: "Reference", ja: "参考にする" },
  HAS_CONVENTION: { en: "Follows procedure", ja: "規約・手順に従う" },
  USES_MECHANISM: { en: "Uses as a mechanism", ja: "仕組みとして使う" },
};

// Relationships that make sense when attaching an item to a workflow step.
// Other ontology predicates (events, ownership, pipeline flow, etc.) remain
// available in the general graph editor, not in this focused picker.
const STEP_RELATION_PREDICATES = [
  "USES", "READ", "READS_FROM", "WRITES_TO", "DOCUMENTED_IN", "HAS_CONVENTION",
];

export function nodeTypeChoices(graph) {
  const present = new Set(Object.values(graph?.nodes || {}).map((node) => node.type).filter(Boolean));
  const ordered = COMMON_NODE_TYPES;
  const additional = [...present].filter((type) => !COMMON_NODE_TYPES.includes(type)).sort();
  return [...ordered, ...additional];
}

export function suggestedNodeType(predicate) {
  return ({
    USES: "service",
    READS_FROM: "dataset",
    READ: "dataset",
    WRITES_TO: "dataset",
    DOCUMENTED_IN: "document",
    HAS_CONVENTION: "rule",
  })[predicate] || "concept";
}

export function relationLabel(predicate, language = "en", ontology = {}) {
  const known = RELATION_LABELS[predicate]?.[language];
  if (known) return known;
  const declared = ontology?.predicates?.[predicate];
  const description = typeof declared === "string" ? declared : declared?.label || declared?.description;
  if (description && !description.includes("->")) return description;
  return String(predicate || "").replaceAll("_", " ").toLowerCase();
}

export function relationChoices(graph, language = "en") {
  const declared = graph?.ontology?.predicates || {};
  return STEP_RELATION_PREDICATES
    .filter((predicate) => Object.hasOwn(declared, predicate))
    .map((predicate) => ({
      value: predicate,
      label: relationLabel(predicate, language, graph?.ontology),
    }));
}

export function createRelatedNodeOperations(node, relation) {
  const { related_predicate: _predicate, related_note: _note, ...nodeFields } = node;
  const edge = {
    kind: "edge",
    action: "add",
    s: relation.source,
    p: relation.predicate,
    o: node.id,
  };
  if (relation.note?.trim()) edge.note = relation.note.trim();
  return [
    { kind: "node", action: "create", ...nodeFields },
    edge,
  ];
}

export function isMcpServer(node) {
  return node?.type === "mcp_server";
}
