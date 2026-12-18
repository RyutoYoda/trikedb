import { createEditorService } from "./application/editorService.js";
import { BundledWorkspaceRepository } from "./adapters/bundledWorkspaceRepository.js";
import { DEFAULT_MODEL, generateOntologyDraft } from "./application/ontologyGenerator.js";
import {
  appJwt,
  createGithubPublisher,
  decodeManifestCode,
  GithubAppStore,
  GithubRepository,
  githubRequest,
  githubHistory,
  githubPullStatus,
} from "./adapters/githubApp.js";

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
async function createApplication(env, request) {
  const store = new GithubAppStore(env.EDITOR_DB, env.APP_ENCRYPTION_KEY);
  const setup = await store.setup();
  const connected = Boolean(setup?.installation_id);
  return createEditorService({
    workspaceRepository: connected
      ? new GithubRepository(store)
      : new BundledWorkspaceRepository(env.ASSETS, request.url),
    proposalPublisher: connected ? createGithubPublisher(store) : null,
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) return env.ASSETS.fetch(request);

    try {
      const store = new GithubAppStore(env.EDITOR_DB, env.APP_ENCRYPTION_KEY);
      if (request.method === "GET" && url.pathname === "/api/setup/status") {
        const setup = await store.setup();
        const enabled = Boolean(env.EDITOR_DB && validEncryptionKey(env.APP_ENCRYPTION_KEY));
        return json({
          enabled,
          registered: Boolean(setup),
          connected: Boolean(setup?.installation_id),
          demo: false,
          install_url: setup?.app_slug
            ? `https://github.com/apps/${setup.app_slug}/installations/new`
            : null,
        });
      }
      if (request.method === "POST" && url.pathname === "/api/setup/start") {
        if (!env.EDITOR_DB || !validEncryptionKey(env.APP_ENCRYPTION_KEY)) return failure(503, "GitHub App setup is not configured");
        if (request.headers.get("origin") && request.headers.get("origin") !== url.origin) {
          return failure(403, "Cross-origin setup refused");
        }
        const raw = await request.text();
        if (raw.length > 4096) return failure(413, "Setup request is too large");
        const body = JSON.parse(raw);
        const repository = String(body.repository || "").trim();
        const graphPath = String(body.graph_path || "").trim();
        if (await store.setup()) return failure(409, "A GitHub App is already registered");
        const state = base64url(crypto.getRandomValues(new Uint8Array(32)));
        await store.begin(repository, graphPath, state);
        const owner = repository.split("/")[0];
        const baseUrl = url.origin;
        const manifest = {
          name: `trikedb-ontology-editor-${owner.toLowerCase()}`,
          url: baseUrl,
          redirect_url: `${baseUrl}/api/setup/callback`,
          hook_attributes: { url: `${baseUrl}/api/github/webhook`, active: false },
          public: false,
          default_events: [],
          default_permissions: { contents: "write", pull_requests: "write" },
        };
        return json({
          url: `https://github.com/organizations/${encodeURIComponent(owner)}/settings/apps/new?state=${encodeURIComponent(state)}`,
          personal_url: `https://github.com/settings/apps/new?state=${encodeURIComponent(state)}`,
          manifest,
        });
      }
      if (request.method === "GET" && url.pathname === "/api/setup/callback") {
        const code = url.searchParams.get("code") || "";
        const state = url.searchParams.get("state") || "";
        const pending = await store.pending();
        if (!pending || !code || code.length > 2048 || state.length > 256
          || Date.now() / 1000 - pending.created_at > 3600
          || !constantTimeEqual(state, pending.state)) {
          return failure(400, "Registration state expired or invalid");
        }
        const registration = await decodeManifestCode(code);
        if (!registration.id || !registration.slug || !registration.pem) return failure(502, "GitHub returned incomplete App registration data");
        await store.finishRegistration(pending, registration);
        return Response.redirect(`${url.origin}/?setup=registered`, 303);
      }
      if (request.method === "POST" && url.pathname === "/api/setup/finish") {
        const setup = await store.setup();
        if (!setup) return failure(409, "Register a GitHub App first");
        const assertion = await appJwt(store, setup);
        const installation = await githubRequest(assertion, "GET", `/repos/${setup.repository}/installation`);
        await store.setInstallation(installation.id);
        try {
          const connected = await new GithubRepository(store).find(null);
          if (!connected) throw new Error("Graph could not be loaded");
        } catch (error) {
          await store.setInstallation(null);
          if (error.status === 404) return failure(409, "Install the App on the selected repository first");
          throw error;
        }
        return json({ connected: true, repository: setup.repository, graph_path: setup.graph_path });
      }
      const app = await createApplication(env, request);
      if (request.method === "GET" && url.pathname === "/api/history") {
        const commits = app.publishingEnabled
          ? await githubHistory(store, url.searchParams.get("workspace"))
          : [];
        return json({ commits });
      }
      if (request.method === "GET" && url.pathname === "/api/pr-status") {
        if (!app.publishingEnabled) return failure(503, "GitHub App is not connected");
        const number = Number(url.searchParams.get("number"));
        const pull = await githubPullStatus(store, url.searchParams.get("workspace"), number);
        return json(pull);
      }
      if (request.method === "GET" && url.pathname === "/api/meta") {
        return json({ version: await new BundledWorkspaceRepository(env.ASSETS, request.url).version() });
      }
      if (request.method === "GET" && url.pathname === "/api/ontology/generator-status") {
        const model = env.ONTOLOGY_GENERATION_DEFAULT_MODEL || DEFAULT_MODEL;
        return json({
          enabled: Boolean(env.AI && typeof env.AI.run === "function"),
          default_model: model,
          models: [
            { id: DEFAULT_MODEL, label: "Granite 4.0 Micro · lower usage" },
            { id: "@cf/openai/gpt-oss-20b", label: "GPT-OSS 20B · larger model" },
          ],
          max_document_characters: 20_000,
        });
      }
      if (request.method === "POST" && url.pathname === "/api/ontology/generate") {
        if (request.headers.get("origin") && request.headers.get("origin") !== url.origin) {
          return failure(403, "Cross-origin generation refused");
        }
        if (!env.AI || typeof env.AI.run !== "function") return failure(503, "Workers AI is not enabled for this Worker");
        const raw = await request.text();
        if (raw.length > 65_536) return failure(413, "Generation request is too large");
        const body = JSON.parse(raw);
        const model = String(body.model || env.ONTOLOGY_GENERATION_DEFAULT_MODEL || DEFAULT_MODEL);
        const allowedModels = new Set([DEFAULT_MODEL, "@cf/openai/gpt-oss-20b"]);
        if (!allowedModels.has(model)) return failure(400, "Choose a supported model from the list");
        const app = await createApplication(env, request);
        const workspace = await app.getWorkspace(body.workspace || url.searchParams.get("workspace"));
        if (!workspace) return failure(400, "Unknown workspace");
        const templateResponse = await env.ASSETS.fetch(new Request(new URL("/ontology-generation-template.yaml", request.url)));
        if (!templateResponse.ok) return failure(503, "The TrikeDB YAML template is missing");
        const guidelinesResponse = await env.ASSETS.fetch(new Request(new URL("/ontology-generation-guidelines.md", request.url)));
        if (!guidelinesResponse.ok) return failure(503, "The shared ontology-generation guidelines are missing");
        const result = await generateOntologyDraft({
          ai: env.AI,
          model,
          template: await templateResponse.text(),
          guidelines: await guidelinesResponse.text(),
          workspace,
          documentText: body.document_text,
          sourceName: body.source_name,
        });
        return json(result);
      }
      if (request.method === "GET" && url.pathname === "/api/state") {
        const workspace = await app.getWorkspace(url.searchParams.get("workspace"));
        if (!workspace) return failure(400, "Unknown workspace");
        return json({
          sha: workspace.sha,
          graph: workspace.graph,
          markdown_files: workspace.markdown_files,
          publishing: app.publishingEnabled,
          demo: !app.publishingEnabled,
          auth_mode: "cloudflare_access",
          github_features: { review_prs: false, feedback: false },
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

function base64url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || left.length !== right.length) return false;
  let difference = 0;
  for (let index = 0; index < left.length; index++) difference |= left.charCodeAt(index) ^ right.charCodeAt(index);
  return difference === 0;
}

function validEncryptionKey(value) {
  if (typeof value !== "string") return false;
  try {
    const standard = value.replaceAll("-", "+").replaceAll("_", "/");
    const decoded = atob(standard + "=".repeat((4 - standard.length % 4) % 4));
    return decoded.length === 32;
  } catch { return false; }
}
