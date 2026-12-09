import { createEditorService } from "./application/editorService.js";
import { BundledWorkspaceRepository } from "./adapters/bundledWorkspaceRepository.js";

const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status,
  headers: {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
  },
});

const failure = (status, message) => json({ detail: message }, status);

// Composition root: production adapters can replace the bundled demo adapters.
function createApplication(env, request) {
  return createEditorService({
    workspaceRepository: new BundledWorkspaceRepository(env.ASSETS, request.url),
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) return env.ASSETS.fetch(request);

    try {
      const app = createApplication(env, request);
      if (request.method === "GET" && url.pathname === "/api/setup/status") {
        return json({ enabled: false, registered: false, connected: false, demo: true });
      }
      if (request.method === "GET" && url.pathname === "/api/history") {
        return json({ commits: [] });
      }
      if (request.method === "GET" && url.pathname === "/api/meta") {
        return json({ version: await app.getVersion() });
      }
      if (request.method === "GET" && url.pathname === "/api/state") {
        const workspace = await app.getWorkspace(url.searchParams.get("workspace"));
        if (!workspace) return failure(400, "Unknown workspace");
        return json({
          sha: workspace.sha,
          graph: workspace.graph,
          markdown_files: workspace.markdown_files,
          publishing: false,
          demo: true,
          file: workspace.file,
          workspace: workspace.id,
          workspaces: workspace.workspaces,
        });
      }
      if (request.method === "POST" && url.pathname === "/api/preview") {
        const raw = await request.text();
        if (raw.length > 65_536) return failure(413, "Proposal is too large");
        const proposal = JSON.parse(raw);
        const preview = await app.preview(proposal.workspace, proposal);
        return json({
          base_sha: preview.base_sha,
          preview_hash: preview.preview_hash,
          diff: preview.diff,
        });
      }
      if (request.method === "POST" && url.pathname === "/api/pr") {
        if (!app.publishingEnabled) {
          return failure(503, "GitHub publishing is not configured for this demo Worker");
        }
        const raw = await request.text();
        if (raw.length > 65_536) return failure(413, "Proposal is too large");
        const proposal = JSON.parse(raw);
        const result = await app.publish(proposal.workspace, proposal, { request });
        return json(result);
      }
      return failure(404, "Not found");
    } catch (error) {
      return failure(error.status || 400, error.message || "Invalid request");
    }
  },
};
