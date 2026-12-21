// Pure graph rules: no Cloudflare, HTTP, GitHub, or storage dependencies.
const idPattern = /^(?:[A-Za-z][A-Za-z0-9_.-]{1,119}|urn:uuid:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$/;

export function validId(value, label) {
  if (typeof value !== "string" || !idPattern.test(value)) throw new Error(`Invalid ${label}`);
  return value;
}

export function validText(value, label, max = 200) {
  if (typeof value !== "string" || !value.trim() || value.length > max) throw new Error(`Invalid ${label}`);
  return value.trim();
}

export function validMarkdownPath(value, label) {
  if (typeof value !== "string" || !/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.md$/.test(value)) {
    throw new Error(`Invalid ${label}`);
  }
  return value;
}

export function stepIds(graph) {
  return new Set(Object.values(graph.workflows).flatMap((workflow) => (workflow.steps || []).map((step) => step.id)));
}

export function applyOperations(original, operations, source) {
  const graph = structuredClone(original);
  graph.nodes ||= {};
  graph.triples ||= [];
  graph.workflows ||= {};
  graph.mappings ||= {};
  const predicates = graph.ontology?.predicates || {};
  for (let operation of operations) {
    if (!operation || typeof operation !== "object") throw new Error("Invalid operation");
    const { kind, action } = operation;
    if (kind === "node" && ["create", "update", "remove"].includes(action)) {
      const id = validId(operation.id, "node ID");
      if (action === "remove") {
        if (!graph.nodes[id]) throw new Error("Node is missing");
        if (["playbook", "skill"].includes(graph.nodes[id].type)) {
          graph.triples = graph.triples.filter((edge) => edge.s !== id && edge.o !== id);
        } else if (graph.triples.some((edge) => edge.s === id || edge.o === id)) {
          throw new Error("Remove this node's relationships first");
        }
        delete graph.nodes[id];
      } else {
        if (Boolean(graph.nodes[id]) !== (action === "update")) throw new Error("Node existence changed");
        const previousType = graph.nodes[id]?.type;
        const node = {
          ...(graph.nodes[id] || {}),
          type: validId(operation.type, "node type"),
          label: validText(operation.label, "node label"),
          description: String(operation.description || "").slice(0, 4000),
          prov: source,
        };
        if (node.type === "playbook") {
          node.path = validMarkdownPath(operation.path, "Playbook path");
          if (!Number.isInteger(operation.priority) || operation.priority < 0 || operation.priority > 100) throw new Error("Playbook priority must be an integer from 0 to 100");
          if (!["global", "workflow"].includes(operation.scope)) throw new Error("Playbook scope must be global or workflow");
          node.priority = operation.priority;
          if (operation.scope === "global") node.scope = "global";
          else delete node.scope;
          delete node.content;
        } else if (node.type === "skill") {
          node.path = validMarkdownPath(operation.path, "Skill path");
          if (node.path.split("/").at(-1) !== "SKILL.md") throw new Error("Skill path must end in SKILL.md");
          if (!Number.isInteger(operation.priority) || operation.priority < 0 || operation.priority > 100) throw new Error("Skill priority must be an integer from 0 to 100");
          node.priority = operation.priority;
          delete node.scope;
          delete node.content;
        } else if (node.type === "mcp_server") {
          for (const key of ["path", "scope", "priority", "tools", "content"]) delete node[key];
        } else {
          if (["playbook", "skill"].includes(previousType)) {
            for (const key of ["path", "scope", "priority"]) delete node[key];
          }
          if (previousType === "mcp_server") delete node.tools;
        }
        graph.nodes[id] = node;
      }
    } else if (kind === "edge" && ["add", "remove"].includes(action)) {
      const s = validId(operation.s, "subject");
      const p = validId(operation.p, "predicate");
      const o = validId(operation.o, "object");
      if (!Object.hasOwn(predicates, p)) throw new Error("Undeclared relationship");
      const index = graph.triples.findIndex((edge) => edge.s === s && edge.p === p && edge.o === o);
      if (action === "add") {
        if (index !== -1 || (!graph.nodes[s] && !stepIds(graph).has(s)) || !graph.nodes[o]) throw new Error("Relationship exists or an endpoint is missing");
        graph.triples.push({ s, p, o, prov: source });
      } else {
        if (index === -1) throw new Error("Relationship is missing");
        graph.triples.splice(index, 1);
      }
    } else if (kind === "workflow" && ["create", "update"].includes(action)) {
      const id = validId(operation.id, "workflow ID");
      if (Boolean(graph.workflows[id]) !== (action === "update")) throw new Error("Workflow existence changed");
      graph.workflows[id] = {
        ...(graph.workflows[id] || {}),
        label: validText(operation.label, "workflow label"),
        summary: validText(operation.summary, "workflow summary", 1000),
        steps: graph.workflows[id]?.steps || [],
      };
    } else if (kind === "step" && ["create", "update", "remove"].includes(action)) {
      const workflowId = validId(operation.workflow, "workflow ID");
      const id = validId(operation.id, "step ID");
      const steps = graph.workflows[workflowId]?.steps;
      if (!steps) throw new Error("Workflow is missing");
      let index = steps.findIndex((step) => step.id === id);
      if (action === "create") {
        if (index !== -1 || stepIds(graph).has(id)) throw new Error("Step already exists");
        const prior = steps.find((step) => step.id === operation.after);
        if (steps.length && !prior) throw new Error("Choose a step to insert after");
        const inheritedNext = prior ? [...(prior.next || [])] : [];
        steps.push({ id });
        index = steps.length - 1;
        if (prior) prior.next = [id];
        if (!operation.next?.length) operation = { ...operation, next: inheritedNext };
      } else if (index === -1) throw new Error("Step is missing");
      if (action === "remove") {
        steps.splice(index, 1);
        for (const step of steps) step.next = (step.next || []).filter((next) => next !== id);
        graph.triples = graph.triples.filter((edge) => edge.s !== id && edge.o !== id);
      } else {
        const existingNext = steps[index].next;
        const nextSteps = Object.hasOwn(operation, "next")
          ? operation.next
          : Array.isArray(existingNext)
            ? existingNext
            : typeof existingNext === "string"
              ? [existingNext]
              : [];
        if (!Array.isArray(nextSteps) || nextSteps.length > 30) throw new Error("Invalid next steps");
        const node = graph.nodes[id] || { type: "process_step" };
        node.type = "process_step";
        node.label = validText(operation.label, "step label");
        node.description = String(operation.description || "").slice(0, 4000);
        steps[index].next = nextSteps.map((next) => validId(next, "next step"));
        for (const key of ["label", "description", "agent"]) delete steps[index][key];
        if (Object.hasOwn(operation, "agent")) {
          if (!operation.agent || typeof operation.agent !== "object" || Array.isArray(operation.agent)) throw new Error("Invalid agent action");
          if (Object.keys(operation.agent).length) node.agent = operation.agent;
          else delete node.agent;
        }
        graph.nodes[id] = node;
      }
    } else throw new Error("Unsupported operation");
  }
  validateGraph(graph);
  return graph;
}

export function validateGraph(graph) {
  const ids = stepIds(graph);
  for (const edge of graph.triples) {
    const literalObject = edge?.rdf_terms?.o?.kind === "literal"
      && String(edge.rdf_terms.o.value) === String(edge.o);
    if (!Object.hasOwn(graph.ontology.predicates, edge.p)) {
      throw new Error(`Triple predicate ${JSON.stringify(edge.p)} is not declared`);
    }
    if (!graph.nodes[edge.s] && !Object.hasOwn(graph.workflows, edge.s) && !ids.has(edge.s)) {
      throw new Error(`Triple subject ${JSON.stringify(edge.s)} is not a declared node, workflow, or workflow step`);
    }
    if (edge?.rdf_terms?.o?.kind === "literal" && !literalObject) {
      throw new Error("RDF literal value must match triple object o");
    }
    if (!literalObject && !graph.nodes[edge.o] && !Object.hasOwn(graph.workflows, edge.o) && !ids.has(edge.o)) {
      throw new Error(`Triple object ${JSON.stringify(edge.o)} is not a declared node, workflow, workflow step, or typed RDF literal`);
    }
  }
  for (const workflow of Object.values(graph.workflows)) {
    const local = new Set((workflow.steps || []).map((step) => step.id));
    for (const step of workflow.steps || []) {
      if ((step.next || []).some((next) => next !== "end" && !local.has(next))) throw new Error("Next step is missing");
      const agent = graph.nodes[step.id]?.agent ?? step.agent;
      if (!agent) continue;
      if (!Array.isArray(agent.affects || [])) throw new Error("Invalid affects declaration");
      const effects = new Set();
      for (const effect of agent.affects || []) {
        if (!effect || typeof effect !== "object" || !graph.nodes[effect.concept]
            || !["create", "update", "delete"].includes(effect.operation)
            || (effect.fields !== undefined && (effect.operation === "delete" || !Array.isArray(effect.fields)
                || effect.fields.some((field) => typeof field !== "string" || !field.trim())))) throw new Error("Invalid affects declaration");
        const key = `${effect.concept}:${effect.operation}`;
        if (effects.has(key)) throw new Error("Duplicate affects declaration");
        effects.add(key);
      }
      if (agent.executor) {
        const executor = agent.executor;
        if (executor.kind !== "mcp" || !/^[A-Za-z0-9_.-]{1,100}$/.test(executor.server)
            || !/^[A-Za-z0-9_.-]{1,100}$/.test(executor.tool)
            || !executor.parameter_map || typeof executor.parameter_map !== "object"
            || Array.isArray(executor.parameter_map)
            || Object.entries(executor.parameter_map).some(([parameter, name]) =>
                typeof name !== "string" || !/^[A-Za-z][A-Za-z0-9_]{0,99}$/.test(name)
                || /secret|password|token|credential|api[_-]?key|private[_-]?key/i.test(parameter)
                || /secret|password|token|credential|api[_-]?key|private[_-]?key/i.test(name))) throw new Error("Invalid executor declaration");
      }
    }
  }
}

export function toNestedYaml(graph) {
  const ontology = { ...(graph.ontology || {}) };
  ontology.predicates ||= {};
  ontology.nodes = graph.nodes || {};
  ontology.triples = graph.triples || [];
  ontology.workflows = graph.workflows || {};
  ontology.mappings = graph.mappings || {};
  return { ontology };
}

