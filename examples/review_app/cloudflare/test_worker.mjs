import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import worker from "./worker.js";
import { createEditorService } from "./application/editorService.js";
import { generateOntologyDraft } from "./application/ontologyGenerator.js";
import { applyOperations, toNestedYaml } from "./domain/graph.js";
import { relationLabel } from "../editor_domain.js";
import { generateKeyPairSync, createVerify } from "node:crypto";
import { appJwt, GithubAppStore } from "./adapters/githubApp.js";
import { parse, stringify } from "yaml";

const root = "https://example.test";
const data = JSON.parse(await readFile(new URL("./dist/demo-data.json", import.meta.url), "utf8"));
const accounting = data.workspaces.accounting;
const appScript = await readFile(new URL("./dist/app.js", import.meta.url), "utf8");
const editorModule = await readFile(new URL("./dist/editor-domain.js", import.meta.url), "utf8");
const generationGuidelines = await readFile(new URL("./dist/ontology-generation-guidelines.md", import.meta.url), "utf8");
assert.match(appScript, /from ["']\/editor-domain\.js["']/);
assert.match(editorModule, /COMMON_NODE_TYPES/);
assert.equal(relationLabel("READ_PLAYBOOK", "ja", {
  predicates: { READ_PLAYBOOK: { description: "workflow must read this Markdown playbook" } },
}), "READ_PLAYBOOK");
assert.equal(relationLabel("READ", "ja"), "READ");
assert.equal(relationLabel("WRITES_TO", "en"), "WRITES_TO");
const env = {
  ASSETS: {
    async fetch() { return Response.json(data); },
  },
};
const request = (path, options) => worker.fetch(new Request(root + path, options), env);

test("Workers AI creates an additive nested YAML draft from document text", async () => {
  const template = await readFile(new URL("../../trikedb_ontology_template.yaml", import.meta.url), "utf8");
  let modelInput;
  const result = await generateOntologyDraft({
    ai: {
      async run(model, input) {
        modelInput = { model, input };
        return { output: [
          { type: "reasoning", summary: [] },
          { type: "message", content: [{ type: "output_text", text: `ontology:\n  predicates:\n    RECORDED_IN: {description: A record belongs to a source}\n  nodes:\n    uploaded-sales-note: {type: document, label: Uploaded sales note}\n    uploaded-store: {type: store, label: Uploaded store}\n    recorded-sales-workflow: {type: workflow, label: Record sales}\n    record-sales-step: {type: process_step, label: Record sales}\n  triples:\n    - {s: uploaded-sales-note, p: RECORDED_IN, o: uploaded-store}\n  workflows:\n    recorded-sales-workflow:\n      label: Record sales\n      steps:\n        - {id: record-sales-step, next: [end]}\n` }] },
        ] };
      },
    },
    template,
    guidelines: generationGuidelines,
    workspace: accounting,
    documentText: "The uploaded note says sales were recorded for the store.",
    sourceName: "sales-note.txt",
  });
  assert.equal(modelInput.model, "@cf/ibm-granite/granite-4.0-h-micro");
  assert.ok(modelInput.input.messages[0].content.startsWith(generationGuidelines));
  assert.match(modelInput.input.messages[0].content, /CALLER MODE: editor-additive/);
  assert.match(modelInput.input.messages[1].content, /sales-note\.txt/);
  assert.match(modelInput.input.messages[1].content, /The uploaded note says sales/);
  assert.match(result.yaml, /uploaded-sales-note/);
  assert.deepEqual(result.added, { predicates: 1, nodes: 4, triples: 1, workflows: 1 });
});

test("ontology generation extracts text from legacy Workers AI choices responses", async () => {
  const template = await readFile(new URL("../../trikedb_ontology_template.yaml", import.meta.url), "utf8");
  let calls = 0;
  const yaml = `ontology:\n  predicates:\n    RECORDED_IN: {description: A record belongs to a source}\n  nodes:\n    uploaded-note: {type: document, label: Uploaded note}\n    uploaded-store: {type: store, label: Uploaded store}\n  triples:\n    - {s: uploaded-note, p: RECORDED_IN, o: uploaded-store}\n`;
  const result = await generateOntologyDraft({
    ai: { async run() { calls += 1; return { id: "response-id", choices: [{ text: yaml, finish_reason: "stop" }] }; } },
    template,
    guidelines: generationGuidelines,
    workspace: accounting,
    documentText: "The uploaded note records sales for the store.",
    sourceName: "sales-note.txt",
  });
  assert.ok(calls >= 1);
  assert.match(result.yaml, /uploaded-note/);
});

test("GPT-OSS uses Responses API with low reasoning and extracts its text output", async () => {
  const template = await readFile(new URL("../../trikedb_ontology_template.yaml", import.meta.url), "utf8");
  let requestInput;
  const yaml = `ontology:\n  predicates:\n    RECORDED_IN: {description: A record belongs to a source}\n  nodes:\n    uploaded-note: {type: document, label: Uploaded note}\n    uploaded-store: {type: store, label: Uploaded store}\n  triples:\n    - {s: uploaded-note, p: RECORDED_IN, o: uploaded-store}\n`;
  const result = await generateOntologyDraft({
    ai: { async run(_model, input) {
      requestInput = input;
      return { output: [{ type: "message", content: [{ type: "output_text", text: yaml }] }] };
    } },
    model: "@cf/openai/gpt-oss-20b",
    template,
    guidelines: generationGuidelines,
    workspace: accounting,
    documentText: "The uploaded note records sales for the store.",
    sourceName: "sales-note.txt",
  });
  assert.ok(Array.isArray(requestInput.input));
  assert.equal(requestInput.reasoning.effort, "low");
  assert.equal(requestInput.messages, undefined);
  assert.match(result.yaml, /uploaded-note/);
});

test("document generation chunks long sources and deduplicates overlapping facts", async () => {
  const template = await readFile(new URL("../../trikedb_ontology_template.yaml", import.meta.url), "utf8");
  let calls = 0;
  const prompts = [];
  const result = await generateOntologyDraft({
    ai: {
      async run(_model, input) {
        calls += 1;
        prompts.push(input.messages);
        if (calls === 1) return { response: `ontology:
  predicates:
    RECORDED_IN: {description: A record belongs to a source}
  nodes:
    uploaded-note: {type: document, label: Uploaded note}
    uploaded-store: {type: store, label: Uploaded store}
  triples:
    - {s: uploaded-note, p: RECORDED_IN, o: uploaded-store}
` };
        if (calls === 3) return { response: `ontology:
  predicates:
    RECORDED_IN: {description: A record belongs to a source}
  nodes:
    uploaded-note: {type: document, label: Uploaded note}
    second-note: {type: document, label: Second note}
    uploaded-store: {type: store, label: Uploaded store}
  triples:
    - {s: uploaded-note, p: RECORDED_IN, o: uploaded-store}
    - {s: second-note, p: RECORDED_IN, o: uploaded-store}
` };
        return { response: `ontology:
  predicates:
    RECORDED_IN: {description: A record belongs to a source}
  nodes:
    second-note: {type: document, label: Second note}
    uploaded-store: {type: store, label: Uploaded store}
  triples:
    - {s: uploaded-note, p: RECORDED_IN, o: uploaded-store}
    - {s: second-note, p: RECORDED_IN, o: uploaded-store}
` };
      },
    },
    template,
    guidelines: generationGuidelines,
    workspace: accounting,
    documentText: "A".repeat(4_500),
    sourceName: "long-source.txt",
  });
  assert.equal(calls, 3);
  assert.match(prompts[0][1].content, /complete TrikeDB YAML pattern template/i);
  assert.match(prompts[0][0].content, /Example source:/);
  assert.match(prompts[1][1].content, /uploaded-note/);
  assert.match(prompts[2][1].content, /Review mode: compare every generated fact with the source document/);
  assert.deepEqual(result.added, { predicates: 1, nodes: 3, triples: 2, workflows: 0 });
});

test("the generation API checks origin, model binding, and source length", async () => {
  const template = await readFile(new URL("../../trikedb_ontology_template.yaml", import.meta.url), "utf8");
  const aiEnv = {
    ...env,
    AI: { async run() { return { response: `ontology:
  predicates:
    RECORDED_IN: {description: A record belongs to a source}
  nodes:
    source-note: {type: document, label: Source note}
    source-store: {type: store, label: Source store}
  triples:
    - {s: source-note, p: RECORDED_IN, o: source-store}
` }; } },
    ASSETS: { async fetch(request) {
      if (new URL(request.url).pathname === "/ontology-generation-template.yaml") return new Response(template);
      if (new URL(request.url).pathname === "/ontology-generation-guidelines.md") return new Response(generationGuidelines);
      return Response.json(data);
    } },
  };
  const invoke = (body, headers = { "content-type": "application/json", origin: root }) => worker.fetch(
    new Request(root + "/api/ontology/generate", { method: "POST", headers, body: JSON.stringify(body) }), aiEnv,
  );
  assert.equal((await (await worker.fetch(new Request(root + "/api/ontology/generator-status"), aiEnv)).json()).enabled, true);
  assert.equal((await invoke({ workspace: "accounting", document_text: "text" }, { origin: "https://attacker.test" })).status, 403);
  assert.equal((await invoke({ workspace: "accounting", model: "unknown/model", document_text: "text" })).status, 400);
  assert.equal((await invoke({ workspace: "accounting", document_text: "x".repeat(20_001) })).status, 400);
  const generatedResponse = await invoke({ workspace: "accounting", document_text: "A short source note." });
  const generated = await generatedResponse.json();
  assert.equal(generatedResponse.status, 200);
  const review = await worker.fetch(new Request(root + "/api/preview", {
    method: "POST",
    headers: { "content-type": "application/json", origin: root },
    body: JSON.stringify({
      workspace: "accounting", base_sha: accounting.sha, source: "source-note.txt",
      reason: "Reviewed generated draft", generated_yaml: generated.yaml,
    }),
  }), aiEnv);
  assert.equal(review.status, 200);
  assert.match((await review.json()).diff, /@@/);
});

function fakeDatabase() {
  const rows = { setup: null, pending: null };
  return {
    rows,
    prepare(sql) {
      return {
        values: [],
        bind(...values) { this.values = values; return this; },
        async first() {
          if (sql.includes("editor_github_setup")) return rows.setup;
          if (sql.includes("editor_pending_registration")) return rows.pending;
          return null;
        },
        async run() {
          if (sql.includes("INSERT INTO editor_pending_registration")) {
            rows.pending = { state: this.values[0], repository: this.values[1], graph_path: this.values[2], created_at: this.values[3] };
          } else if (sql.includes("INSERT INTO editor_github_setup")) {
            rows.setup = {
              id: 1, repository: this.values[0], graph_path: this.values[1],
              app_id: this.values[2], app_slug: this.values[3],
              private_key_cipher: this.values[4], private_key_iv: this.values[5],
              installation_id: null,
            };
          } else if (sql.includes("DELETE FROM editor_pending_registration")) rows.pending = null;
          else if (sql.includes("UPDATE editor_github_setup")) rows.setup.installation_id = this.values[0];
          return { success: true };
        },
      };
    },
  };
}

test("the Worker serves workspace-scoped state without publishing", async () => {
  const state = await (await request("/api/state")).json();
  assert.equal(state.demo, true);
  assert.equal(state.publishing, false);
  assert.equal(state.file, accounting.file);
  assert.equal(state.workspace, "accounting");
  assert.equal(state.workspaces.length, 9);
  assert.equal(accounting.graph.nodes["monthly-finance-close"].summary,
    "Reconcile balances, review exceptions, and publish the approved close report.");
  const design = await (await request("/api/state?workspace=product-design")).json();
  assert.equal(design.file, data.workspaces["product-design"].file);
  assert.ok(design.graph.workflows["design-discovery"]);
  assert.equal((await request("/api/state?workspace=unknown")).status, 400);
  const publish = await request("/api/pr", { method: "POST" });
  assert.equal(publish.status, 503);
  assert.equal((await request("/api/setup/status")).status, 200);
});

test("GitHub setup is enabled only with storage and stores a one-time registration state", async () => {
  const db = fakeDatabase();
  const setupEnv = { ...env, EDITOR_DB: db, APP_ENCRYPTION_KEY: Buffer.alloc(32, 7).toString("base64") };
  const invoke = (path, options) => worker.fetch(new Request(root + path, options), setupEnv);
  const status = await (await invoke("/api/setup/status")).json();
  assert.equal(status.enabled, true);
  assert.equal(status.registered, false);
  const started = await invoke("/api/setup/start", {
    method: "POST",
    headers: { "content-type": "application/json", origin: root },
    body: JSON.stringify({ repository: "example-org/graphs", graph_path: "examples/workspace_split/workspace.yaml" }),
  });
  assert.equal(started.status, 200);
  const body = await started.json();
  assert.match(body.manifest.redirect_url, /\/api\/setup\/callback$/);
  assert.deepEqual(body.manifest.default_permissions, { contents: "write", pull_requests: "write" });
  assert.ok(db.rows.pending.state.length >= 40);
  const forged = await invoke(`/api/setup/callback?code=fake&state=${encodeURIComponent("wrong")}`);
  assert.equal(forged.status, 400);
  assert.equal((await invoke("/api/setup/start", {
    method: "POST", headers: { "content-type": "application/json", origin: root },
    body: JSON.stringify({ repository: "example-org/graphs", graph_path: "../private.yaml" }),
  })).status, 400);
});

test("GitHub App private keys are encrypted in D1 and can sign short-lived App JWTs", async () => {
  const db = fakeDatabase();
  const store = new GithubAppStore(db, Buffer.alloc(32, 9).toString("base64"));
  const pair = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const pem = pair.privateKey.export({ type: "pkcs1", format: "pem" });
  const pending = { repository: "example-org/graphs", graph_path: "graph.yaml" };
  await store.finishRegistration(pending, { id: 12345, slug: "graphs-reviewer", pem });
  assert.equal(db.rows.setup.private_key_cipher.includes("PRIVATE KEY"), false);
  assert.equal(await store.privateKey(db.rows.setup), pem);
  const jwt = await appJwt(store, db.rows.setup);
  const [header, payload, signature] = jwt.split(".");
  const verifier = createVerify("RSA-SHA256");
  verifier.update(`${header}.${payload}`);
  verifier.end();
  const signatureBytes = Buffer.from(signature.replaceAll("-", "+").replaceAll("_", "/"), "base64");
  assert.equal(verifier.verify(pair.publicKey, signatureBytes), true);
  assert.equal(db.rows.pending, null);
});

test("the Worker previews a validated workspace YAML change and rejects stale edits", async () => {
  const proposal = {
    base_sha: accounting.sha,
    workspace: "accounting",
    source: "Example guide",
    reason: "Document a fictional process",
    operations: [{ kind: "node", action: "create", id: "example-note", type: "document", label: "Example note", description: "Fictional" }],
  };
  const preview = await request("/api/preview", { method: "POST", body: JSON.stringify(proposal) });
  assert.equal(preview.status, 200);
  const diff = (await preview.json()).diff;
  assert.match(diff, /workspace_split\/accounting\.yaml/);
  assert.match(diff, /^\+    example-note:$/m);
  assert.doesNotMatch(diff, /^\+nodes:$/m);
  const stale = await request("/api/preview", { method: "POST", body: JSON.stringify({ ...proposal, base_sha: "0".repeat(64) }) });
  assert.equal(stale.status, 409);
  const invalid = await request("/api/preview", { method: "POST", body: JSON.stringify({ ...proposal, operations: [{ kind: "edge", action: "add", s: "missing-node", p: "USES", o: "order-form" }] }) });
  assert.equal(invalid.status, 400);
});

test("updating a step label preserves its next step when the editor omits next", async () => {
  const updated = applyOperations(accounting.graph, [{
    kind: "step", action: "update", workflow: "monthly-finance-close", id: "approve-close",
    label: "Approved close", description: "Review and publish the signed report.",
  }], "Example guide");
  assert.deepEqual(updated.workflows["monthly-finance-close"].steps[1], {
    id: "approve-close", next: ["end"],
  });
  assert.equal(updated.nodes["approve-close"].label, "Approved close");
  assert.equal(updated.nodes["approve-close"].description, "Review and publish the signed report.");

  const proposal = {
    base_sha: accounting.sha,
    workspace: "accounting",
    source: "Example guide",
    reason: "Rename a workflow step",
    operations: [
      { kind: "node", action: "create", id: "test-close-output", type: "document",
        label: "Test close output", description: "A test artifact." },
      { kind: "edge", action: "add", s: "approve-close", p: "WRITES_TO", o: "test-close-output" },
      { kind: "step", action: "update", workflow: "monthly-finance-close", id: "approve-close",
        label: "Approved close", description: "Review and publish the signed report." },
    ],
  };
  const response = await request("/api/preview", {
    method: "POST", body: JSON.stringify(proposal),
  });
  const body = await response.json();
  assert.equal(response.status, 200, JSON.stringify(body));
  const { diff } = body;
  assert.match(diff, /Approved close/);
  assert.match(diff, /WRITES_TO/);
  assert.match(diff, /next: end/);
  const nested = parse(stringify(toNestedYaml(
    applyOperations(accounting.graph, proposal.operations, proposal.source),
  )));
  assert.deepEqual(nested.ontology.workflows["monthly-finance-close"].steps[1], {
    id: "approve-close", next: ["end"],
  });
});

test("ordinary editor operations preserve R2RML mappings alongside workflows", () => {
  const mapping = { standard: "R2RML", triples_maps: { product: { logical_table: { table_name: "products" } } } };
  const graph = {
    ontology: { predicates: {} }, nodes: {}, triples: [], workflows: { weekly: { steps: [] } },
    mappings: { "product-catalog": mapping },
  };
  const nested = toNestedYaml(applyOperations(graph, [], "Editor test"));
  assert.deepEqual(nested.ontology.workflows, graph.workflows);
  assert.deepEqual(nested.ontology.mappings, graph.mappings);
});

test("the Worker preserves generated node IDs and resource metadata in previews", async () => {
  const id = "urn:uuid:123e4567-e89b-12d3-a456-426614174000";
  const mcp = {
    base_sha: accounting.sha,
    workspace: "accounting",
    source: "Example guide",
    reason: "Add a fictional MCP plugin",
    operations: [{ kind: "node", action: "create", id, type: "mcp_server", label: "Reports MCP", description: "Creates and checks reports." }],
  };
  const mcpPreview = await request("/api/preview", { method: "POST", body: JSON.stringify(mcp) });
  assert.equal(mcpPreview.status, 200);
  assert.match((await mcpPreview.json()).diff, new RegExp(id.replaceAll(":", "\\:")));

  const playbook = {
    base_sha: accounting.sha,
    workspace: "accounting",
    source: "Example guide",
    reason: "Add a fictional workflow playbook",
    operations: [{ kind: "node", action: "create", id: "new-playbook", type: "playbook", label: "New playbook", description: "Review guidance.", path: "playbooks/new-playbook.md", priority: 70, scope: "global", content: "# New playbook\n\nCheck the source.\n" }],
  };
  const playbookPreview = await request("/api/preview", { method: "POST", body: JSON.stringify(playbook) });
  assert.equal(playbookPreview.status, 200);
  const { diff } = await playbookPreview.json();
  assert.match(diff, /type: playbook/);
  assert.match(diff, /priority: 70/);
  assert.match(diff, /playbooks\/new-playbook\.md/);
  assert.match(diff, /Check the source/);
});

test("the Worker retains an optional step action contract", async () => {
  const step = {kind: "step", action: "create", workflow: "monthly-finance-close",
    id: "archive-close", after: "approve-close", label: "Archive close",
    description: "Keep a fictional copy", next: [], agent: {
      affects: [{concept: "close-report", operation: "update"}],
      executor: {kind: "mcp", server: "example-service", tool: "archive_report",
        parameter_map: {id: "report_id"}},
    }};
  const proposal = {base_sha: accounting.sha, workspace: "accounting", source: "Example guide",
    reason: "Keep an audit copy", operations: [step]};
  const preview = await request("/api/preview", {method: "POST", body: JSON.stringify(proposal)});
  assert.equal(preview.status, 200);
  assert.match((await preview.json()).diff, /archive_report/);
  step.agent.affects[0].concept = "missing-concept";
  const invalid = await request("/api/preview", {method: "POST", body: JSON.stringify(proposal)});
  assert.equal(invalid.status, 400);
});

test("the application publishes through an injected adapter port", async () => {
  let publication;
  const service = createEditorService({
    workspaceRepository: {
      async find(id) { return id === accounting.id ? accounting : null; },
      async version() { return data.version; },
    },
    proposalPublisher: {
      async createDraftPullRequest(request) {
        publication = request;
        return { number: 42, url: "https://github.com/example/repo/pull/42" };
      },
    },
  });
  const proposal = {
    base_sha: accounting.sha,
    workspace: accounting.id,
    source: "Example guide",
    reason: "Document a fictional process",
    operations: [{ kind: "node", action: "create", id: "publish-port-note", type: "document", label: "Port note", description: "Fictional" }],
  };
  const preview = await service.preview(accounting.id, proposal);
  const result = await service.publish(accounting.id, {
    ...proposal,
    preview_hash: preview.preview_hash,
  }, { actor: "test" });
  assert.deepEqual(result, { number: 42, url: "https://github.com/example/repo/pull/42" });
  assert.equal(publication.context.actor, "test");
  assert.match(publication.prepared.updated_yaml, /publish-port-note/);
});
