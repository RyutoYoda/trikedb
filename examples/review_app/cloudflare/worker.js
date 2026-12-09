import { createTwoFilesPatch } from "diff";
import { stringify } from "yaml";

const idPattern = /^(?:[A-Za-z][A-Za-z0-9_.-]{1,119}|urn:uuid:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$/;
const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status,
  headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff" },
});

function fail(status, message) {
  return json({ detail: message }, status);
}

function validId(value, label) {
  if (typeof value !== "string" || !idPattern.test(value)) throw new Error(`Invalid ${label}`);
  return value;
}

function validText(value, label, max = 200) {
  if (typeof value !== "string" || !value.trim() || value.length > max) throw new Error(`Invalid ${label}`);
  return value.trim();
}

function validMarkdownPath(value, label) {
  if (typeof value !== "string" || !/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.md$/.test(value)) {
    throw new Error(`Invalid ${label}`);
  }
  return value;
}

function stepIds(graph) {
  return new Set(Object.values(graph.workflows).flatMap((workflow) => (workflow.steps || []).map((step) => step.id)));
}

function applyOperations(original, operations, source) {
  const graph = structuredClone(original);
  graph.nodes ||= {};
  graph.triples ||= [];
  graph.workflows ||= {};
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
        if (!Array.isArray(operation.next) || operation.next.length > 30) throw new Error("Invalid next steps");
        Object.assign(steps[index], {
          label: validText(operation.label, "step label"),
          description: String(operation.description || "").slice(0, 4000),
          next: operation.next.map((next) => validId(next, "next step")),
        });
        if (Object.hasOwn(operation, "agent")) {
          if (!operation.agent || typeof operation.agent !== "object" || Array.isArray(operation.agent)) throw new Error("Invalid agent action");
          if (Object.keys(operation.agent).length) steps[index].agent = operation.agent;
          else delete steps[index].agent;
        }
      }
    } else throw new Error("Unsupported operation");
  }
  validateGraph(graph);
  return graph;
}

function validateGraph(graph) {
  const ids = stepIds(graph);
  for (const edge of graph.triples) {
    if (!Object.hasOwn(graph.ontology.predicates, edge.p)
        || (!graph.nodes[edge.s] && !Object.hasOwn(graph.workflows, edge.s) && !ids.has(edge.s))
        || (!graph.nodes[edge.o] && !Object.hasOwn(graph.workflows, edge.o) && !ids.has(edge.o))) throw new Error("Invalid relationship endpoint");
  }
  for (const workflow of Object.values(graph.workflows)) {
    const local = new Set((workflow.steps || []).map((step) => step.id));
    for (const step of workflow.steps || []) {
      if ((step.next || []).some((next) => next !== "end" && !local.has(next))) throw new Error("Next step is missing");
      const agent = step.agent;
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

function toNestedYaml(graph) {
  const ontology = { ...(graph.ontology || {}) };
  ontology.predicates ||= {};
  ontology.nodes = graph.nodes || {};
  ontology.triples = graph.triples || [];
  ontology.workflows = graph.workflows || {};
  return { ontology };
}

async function digest(value) {
  const bytes = new TextEncoder().encode(value);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(hash)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function demo(env, request) {
  const asset = await env.ASSETS.fetch(new Request(new URL("/demo-data.json", request.url)));
  if (!asset.ok) throw new Error("Demo data was not built");
  return asset.json();
}

function selectedWorkspace(data, id) {
  const workspace = id || data.default_workspace;
  const selected = data.workspaces?.[workspace];
  if (!selected) throw new Error("Unknown workspace");
  return {
    id: workspace,
    ...selected,
    workspaces: Object.entries(data.workspaces).map(([key, value]) => ({
      id: key,
      label: key.replaceAll("-", " ").replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase()),
      file: value.file,
    })),
  };
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (!path.startsWith("/api/")) return env.ASSETS.fetch(request);
    try {
      if (request.method === "GET" && path === "/api/setup/status") return json({ enabled: false, registered: false, connected: false, demo: true });
      if (request.method === "GET" && path === "/api/history") return json({ commits: [] });
      const data = await demo(env, request);
      if (request.method === "GET" && path === "/api/meta") return json({ version: data.version });
      if (request.method === "GET" && path === "/api/state") {
        let selected;
        try {
          selected = selectedWorkspace(data, new URL(request.url).searchParams.get("workspace"));
        } catch {
          return fail(400, "Unknown workspace");
        }
        return json({
          sha: selected.sha,
          graph: selected.graph,
          markdown_files: selected.markdown_files,
          publishing: false,
          demo: true,
          file: selected.file,
          workspace: selected.id,
          workspaces: selected.workspaces,
        });
      }
      if (request.method === "POST" && path === "/api/pr") return fail(503, "GitHub PR publishing requires the self-hosted editor backend");
      if (request.method === "POST" && path === "/api/preview") {
        const raw = await request.text();
        if (raw.length > 65536) return fail(413, "Proposal is too large");
        const proposal = JSON.parse(raw);
        let selected;
        try {
          selected = selectedWorkspace(data, proposal.workspace);
        } catch {
          return fail(400, "Unknown workspace");
        }
        if (proposal.base_sha !== selected.sha) return fail(409, "Canonical YAML changed. Reload before editing.");
        const source = validText(proposal.source, "source", 1000);
        const reason = validText(proposal.reason, "reason", 2000);
        if (reason.length < 5 || !Array.isArray(proposal.operations) || proposal.operations.length < 1 || proposal.operations.length > 30) throw new Error("A source, reason, and 1-30 changes are required");
        const updatedGraph = applyOperations(selected.graph, proposal.operations, source);
        // The editor API uses a flattened graph object internally, but the
        // persisted authoring format keeps every section under ontology:.
        const updated = stringify(toNestedYaml(updatedGraph));
        const files = { ...(selected.markdown_files || {}) };
        const changedFiles = {};
        for (const operation of proposal.operations) {
          if (operation.kind !== "node" || !["playbook", "skill"].includes(operation.type) || !Object.hasOwn(operation, "content")) continue;
          const file = validMarkdownPath(operation.path, "Markdown path");
          if (typeof operation.content !== "string" || !operation.content.trim() || new TextEncoder().encode(operation.content).length > 200_000) throw new Error("Markdown must contain text and stay under 200 KB");
          const before = files[file] || "";
          if (before === operation.content) continue;
          changedFiles[file] = operation.content;
          files[file] = operation.content;
        }
        const diffs = [];
        if (selected.yaml !== updated) diffs.push(createTwoFilesPatch(`a/${selected.file}`, `b/${selected.file}`, selected.yaml, updated));
        const workspaceRoot = selected.file.slice(0, selected.file.lastIndexOf("/"));
        for (const [file, content] of Object.entries(changedFiles)) diffs.push(createTwoFilesPatch(`a/${workspaceRoot}/${file}`, `b/${workspaceRoot}/${file}`, (selected.markdown_files || {})[file] || "", content));
        if (!diffs.length) throw new Error("No change");
        return json({ base_sha: selected.sha, preview_hash: await digest(selected.id + selected.sha + updated + JSON.stringify(changedFiles) + source + reason), diff: diffs.join("\n") });
      }
      return fail(404, "Not found");
    } catch (error) {
      return fail(400, error.message || "Invalid request");
    }
  },
};
