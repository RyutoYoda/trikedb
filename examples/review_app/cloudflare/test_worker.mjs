import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import worker from "./worker.js";
import { createEditorService } from "./application/editorService.js";
import { relationLabel } from "../editor_domain.js";

const root = "https://example.test";
const data = JSON.parse(await readFile(new URL("./dist/demo-data.json", import.meta.url), "utf8"));
const accounting = data.workspaces.accounting;
const appScript = await readFile(new URL("./dist/app.js", import.meta.url), "utf8");
const editorModule = await readFile(new URL("./dist/editor-domain.js", import.meta.url), "utf8");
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

test("the Worker serves workspace-scoped state without publishing", async () => {
  const state = await (await request("/api/state")).json();
  assert.equal(state.demo, true);
  assert.equal(state.publishing, false);
  assert.equal(state.file, accounting.file);
  assert.equal(state.workspace, "accounting");
  assert.equal(state.workspaces.length, 7);
  const design = await (await request("/api/state?workspace=product-design")).json();
  assert.equal(design.file, data.workspaces["product-design"].file);
  assert.ok(design.graph.workflows["design-discovery"]);
  assert.equal((await request("/api/state?workspace=unknown")).status, 400);
  const publish = await request("/api/pr", { method: "POST" });
  assert.equal(publish.status, 503);
  assert.equal((await request("/api/setup/status")).status, 200);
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
