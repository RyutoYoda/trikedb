import { parse } from "yaml";
import { validateGraph } from "../domain/graph.js";

const API = "https://api.github.com";
const API_VERSION = "2022-11-28";
const REPOSITORY = /^[A-Za-z0-9_.-]{1,100}\/[A-Za-z0-9_.-]{1,100}$/;
const GRAPH_PATH = /^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.ya?ml$/;

const base64url = (bytes) => {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
};
const bytesFromBase64 = (value) => {
  const standard = value.replaceAll("-", "+").replaceAll("_", "/");
  return Uint8Array.from(atob(standard + "=".repeat((4 - standard.length % 4) % 4)), (char) => char.charCodeAt(0));
};
const textFromContent = (value) => new TextDecoder().decode(bytesFromBase64(value.replace(/\s/g, "")));
const base64FromText = (value) => {
  const bytes = new TextEncoder().encode(value);
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(binary);
};
const jsonError = (status, message) => Object.assign(new Error(message), { status });

export class GithubAppStore {
  constructor(db, encryptionKey) {
    this.db = db;
    this.encryptionKey = encryptionKey;
  }

  async setup() {
    if (!this.db) return null;
    return this.db.prepare("SELECT * FROM editor_github_setup WHERE id = 1").first();
  }

  async begin(repository, graphPath, state) {
    if (!this.db) throw jsonError(503, "GitHub App setup is not configured");
    if (!REPOSITORY.test(repository) || !GRAPH_PATH.test(graphPath)
      || graphPath.split("/").some((part) => ["", ".", ".."].includes(part))) {
      throw jsonError(400, "Enter a valid GitHub repository and YAML path");
    }
    await this.db.prepare(`INSERT INTO editor_pending_registration
      (id, state, repository, graph_path, created_at) VALUES (1, ?, ?, ?, ?)
      ON CONFLICT(id) DO UPDATE SET state=excluded.state,
      repository=excluded.repository, graph_path=excluded.graph_path,
      created_at=excluded.created_at`).bind(
      state, repository, graphPath, Math.floor(Date.now() / 1000),
    ).run();
  }

  async pending() {
    return this.db.prepare("SELECT * FROM editor_pending_registration WHERE id = 1").first();
  }

  async finishRegistration(pending, registration) {
    if (!this.encryptionKey) throw jsonError(503, "Worker encryption key is not configured");
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const keyBytes = bytesFromBase64(this.encryptionKey);
    if (keyBytes.length !== 32) throw jsonError(503, "Worker encryption key must be 32 bytes");
    const key = await crypto.subtle.importKey("raw", keyBytes, "AES-GCM", false, ["encrypt"]);
    const cipher = await crypto.subtle.encrypt(
      { name: "AES-GCM", iv }, key, new TextEncoder().encode(registration.pem),
    );
    await this.db.prepare(`INSERT INTO editor_github_setup
      (id, repository, graph_path, app_id, app_slug, private_key_cipher, private_key_iv, installation_id)
      VALUES (1, ?, ?, ?, ?, ?, ?, NULL)
      ON CONFLICT(id) DO UPDATE SET repository=excluded.repository,
      graph_path=excluded.graph_path, app_id=excluded.app_id, app_slug=excluded.app_slug,
      private_key_cipher=excluded.private_key_cipher, private_key_iv=excluded.private_key_iv,
      installation_id=NULL, updated_at=CURRENT_TIMESTAMP`).bind(
      pending.repository, pending.graph_path, String(registration.id), registration.slug,
      base64url(new Uint8Array(cipher)), base64url(iv),
    ).run();
    await this.db.prepare("DELETE FROM editor_pending_registration WHERE id = 1").run();
  }

  async privateKey(setup) {
    if (!this.encryptionKey) throw jsonError(503, "Worker encryption key is not configured");
    const keyBytes = bytesFromBase64(this.encryptionKey);
    const key = await crypto.subtle.importKey("raw", keyBytes, "AES-GCM", false, ["decrypt"]);
    const plain = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: bytesFromBase64(setup.private_key_iv) },
      key,
      bytesFromBase64(setup.private_key_cipher),
    );
    return new TextDecoder().decode(plain);
  }

  async setInstallation(id) {
    await this.db.prepare(`UPDATE editor_github_setup SET installation_id = ?,
      updated_at = CURRENT_TIMESTAMP WHERE id = 1`).bind(String(id)).run();
  }
}

export class GithubRepository {
  constructor(store) { this.store = store; }

  async find(id) {
    const setup = await this.store.setup();
    if (!setup?.installation_id) return null;
    const token = await installationToken(this.store, setup);
    const metadata = await githubRequest(token, "GET", `/repos/${setup.repository}`);
    const branch = metadata.default_branch || "main";
    const configuredFile = await githubRequest(token, "GET", `/repos/${setup.repository}/contents/${encodePath(setup.graph_path)}?ref=${encodeURIComponent(branch)}`);
    const configuredText = textFromContent(configuredFile.content);
    const configuredDocument = parse(configuredText);
    let graphPath = setup.graph_path;
    let workspaceList = [];
    let workspaceId = id || "github";
    let yaml = configuredText;
    let file = configuredFile;
    let document = configuredDocument;
    if (configuredDocument?.graphs && typeof configuredDocument.graphs === "object"
      && !Array.isArray(configuredDocument.graphs)) {
      const entries = Object.entries(configuredDocument.graphs);
      if (!entries.length || entries.some(([name, path]) => !name || typeof path !== "string")) {
        throw new Error("Workspace manifest must map names to YAML paths");
      }
      workspaceList = entries.map(([name, path]) => ({
        id: name,
        label: name.replaceAll("-", " ").replaceAll("_", " ").replace(/\b\w/g, (character) => character.toUpperCase()),
        file: joinRepoPath(dirname(setup.graph_path), path),
      }));
      const selected = entries.find(([name]) => name === id) || (id ? null : entries[0]);
      if (!selected) return null;
      workspaceId = selected[0];
      graphPath = joinRepoPath(dirname(setup.graph_path), selected[1]);
      file = await githubRequest(token, "GET", `/repos/${setup.repository}/contents/${encodePath(graphPath)}?ref=${encodeURIComponent(branch)}`);
      yaml = textFromContent(file.content);
      document = parse(yaml);
    } else if (id && id !== "github") {
      // Keep old direct-graph URLs working after the demo data changes.
      workspaceId = id;
    }
    if (!document || typeof document !== "object" || !document.ontology) throw new Error("The selected YAML must contain an ontology section");
    const ontology = document.ontology;
    const graph = {
      ontology: { predicates: ontology.predicates || {} },
      nodes: ontology.nodes || {},
      triples: ontology.triples || [],
      workflows: ontology.workflows || {},
      mappings: ontology.mappings || {},
    };
    for (const workflow of Object.values(graph.workflows)) {
      for (const step of workflow.steps || []) if (typeof step.next === "string") step.next = [step.next];
    }
    validateGraph(graph);
    const root = dirname(graphPath);
    const markdownFiles = {};
    for (const node of Object.values(graph.nodes)) {
      if (!["playbook", "skill"].includes(node?.type) || typeof node.path !== "string") continue;
      if (!/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.md$/.test(node.path)) {
        throw new Error("Invalid Markdown path in graph");
      }
      const path = root ? `${root}/${node.path}` : node.path;
      const content = await githubRequest(token, "GET", `/repos/${setup.repository}/contents/${encodePath(path)}?ref=${encodeURIComponent(branch)}`);
      markdownFiles[node.path] = textFromContent(content.content);
    }
    return {
      id: workspaceId,
      sha: file.sha,
      graph,
      yaml,
      markdown_files: markdownFiles,
      file: setup.graph_path,
      workspaces: workspaceList.length ? workspaceList : [{ id: workspaceId, label: setup.repository, file: graphPath }],
      repository: setup.repository,
      graph_path: graphPath,
      branch,
    };
  }

  async version() { return "GitHub connected"; }
}

export function createGithubPublisher(store) {
  return {
    async createDraftPullRequest({ workspace, prepared }) {
      const setup = await store.setup();
      if (!setup?.installation_id) throw jsonError(409, "Install the GitHub App first");
      if (workspace.repository !== setup.repository || !workspace.graph_path) {
        throw jsonError(409, "The selected GitHub graph changed; reload before publishing");
      }
      const token = await installationToken(store, setup);
      const repo = await githubRequest(token, "GET", `/repos/${setup.repository}`);
      const base = repo.default_branch || "main";
      const latest = await githubRequest(token, "GET", `/repos/${setup.repository}/contents/${encodePath(workspace.graph_path)}?ref=${encodeURIComponent(base)}`);
      if (latest.sha !== workspace.sha) throw jsonError(409, "Canonical YAML changed. Reload before publishing.");
      const ref = await githubRequest(token, "GET", `/repos/${setup.repository}/git/ref/heads/${encodeURIComponent(base)}`);
      const short = crypto.randomUUID().replaceAll("-", "").slice(0, 10);
      const branch = `trikedb/ontology-${short}`;
      await githubRequest(token, "POST", `/repos/${setup.repository}/git/refs`, {
        ref: `refs/heads/${branch}`, sha: ref.object.sha,
      });
      const files = { [workspace.graph_path]: prepared.updated_yaml };
      const root = dirname(workspace.graph_path);
      for (const [relative, content] of Object.entries(prepared.changed_files || {})) {
        files[root ? `${root}/${relative}` : relative] = content;
      }
      for (const [path, content] of Object.entries(files)) {
        let existing = null;
        try {
          existing = await githubRequest(token, "GET", `/repos/${setup.repository}/contents/${encodePath(path)}?ref=${encodeURIComponent(branch)}`);
        } catch (error) { if (error.status !== 404) throw error; }
        await githubRequest(token, "PUT", `/repos/${setup.repository}/contents/${encodePath(path)}`, {
          message: `Update ${path} via TrikeDB ontology editor`,
          content: base64FromText(content),
          branch,
          ...(existing?.sha ? { sha: existing.sha } : {}),
        });
      }
      const pull = await githubRequest(token, "POST", `/repos/${setup.repository}/pulls`, {
        title: prepared.reason.slice(0, 240),
        head: branch,
        base,
        draft: true,
        body: `## Source\n${prepared.source}\n\n## Reason\n${prepared.reason}\n\nCreated by the TrikeDB ontology editor.`,
      });
      return { number: pull.number, url: pull.html_url };
    },
  };
}

export async function githubHistory(store, workspaceId) {
  const setup = await store.setup();
  if (!setup?.installation_id) return [];
  const workspace = await new GithubRepository(store).find(workspaceId);
  if (!workspace) throw jsonError(400, "Unknown workspace");
  const token = await installationToken(store, setup);
  const commits = await githubRequest(token, "GET", `/repos/${setup.repository}/commits?path=${encodeURIComponent(workspace.graph_path)}&per_page=30`);
  return commits.map((entry) => ({
    sha: entry.sha,
    message: (entry.commit?.message || "").split("\n")[0].slice(0, 200),
    author: entry.commit?.author?.name || "Unknown",
    date: entry.commit?.author?.date || "",
    url: entry.html_url,
  }));
}

export async function githubPullStatus(store, workspaceId, number) {
  const setup = await store.setup();
  if (!setup?.installation_id) throw jsonError(503, "GitHub App is not connected");
  if (!Number.isInteger(number) || number < 1) throw jsonError(400, "Invalid pull request number");
  const workspace = await new GithubRepository(store).find(workspaceId);
  if (!workspace) throw jsonError(400, "Unknown workspace");
  const token = await installationToken(store, setup);
  const pull = await githubRequest(token, "GET", `/repos/${setup.repository}/pulls/${number}`);
  const baseRepo = pull.base?.repo?.full_name?.toLowerCase();
  if (baseRepo !== setup.repository.toLowerCase()) throw jsonError(404, "Pull request does not belong to this repository");
  const files = await githubRequest(token, "GET", `/repos/${setup.repository}/pulls/${number}/files?per_page=100`);
  const root = dirname(workspace.graph_path);
  const linked = new Set(Object.keys(workspace.markdown_files || {}).map((path) => root ? `${root}/${path}` : path));
  linked.add(workspace.graph_path);
  if (!files.some((file) => linked.has(file.filename))) throw jsonError(404, "Pull request does not change this graph");
  return {
    number,
    state: pull.merged_at ? "merged" : pull.state,
    url: pull.html_url,
  };
}

export async function githubRequest(token, method, path, body) {
  const response = await fetch(`${API}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": API_VERSION,
      "User-Agent": "trikedb-ontology-editor",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  if (!response.ok) {
    let message = `GitHub request failed (${response.status})`;
    try {
      const details = await response.json();
      if (details.message === "Not Found") message = "GitHub resource not found or the App lacks access";
      else if (details.message === "Validation Failed") message = "GitHub rejected the requested change";
    } catch { /* Keep error generic. */ }
    throw jsonError(response.status === 404 ? 404 : 502, message);
  }
  return response.status === 204 ? null : response.json();
}

export async function appJwt(store, setup) {
  const now = Math.floor(Date.now() / 1000);
  const header = base64url(new TextEncoder().encode(JSON.stringify({ alg: "RS256", typ: "JWT" })));
  const claims = base64url(new TextEncoder().encode(JSON.stringify({
    iat: now - 30, exp: now + 540, iss: setup.app_id,
  })));
  const unsigned = `${header}.${claims}`;
  const pem = await store.privateKey(setup);
  let der = bytesFromBase64(pem.replace(/-----BEGIN RSA PRIVATE KEY-----|-----END RSA PRIVATE KEY-----|-----BEGIN PRIVATE KEY-----|-----END PRIVATE KEY-----|\s/g, ""));
  if (pem.includes("BEGIN RSA PRIVATE KEY")) der = wrapPkcs1AsPkcs8(der);
  const key = await crypto.subtle.importKey("pkcs8", der, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(unsigned));
  return `${unsigned}.${base64url(new Uint8Array(signature))}`;
}

function wrapPkcs1AsPkcs8(pkcs1) {
  const lengthBytes = (length) => {
    if (length < 128) return Uint8Array.of(length);
    const bytes = [];
    while (length) { bytes.unshift(length & 255); length >>>= 8; }
    return Uint8Array.of(0x80 | bytes.length, ...bytes);
  };
  const octetLength = lengthBytes(pkcs1.length);
  const octet = Uint8Array.of(0x04, ...octetLength, ...pkcs1);
  const contents = Uint8Array.of(0x02, 0x01, 0x00, 0x30, 0x0d,
    0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01,
    0x05, 0x00, ...octet);
  return Uint8Array.of(0x30, ...lengthBytes(contents.length), ...contents);
}

async function installationToken(store, setup) {
  if (!setup.installation_id) throw jsonError(409, "Install the GitHub App on the selected repository first");
  const assertion = await appJwt(store, setup);
  const response = await fetch(`${API}/app/installations/${setup.installation_id}/access_tokens`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${assertion}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": API_VERSION,
      "User-Agent": "trikedb-ontology-editor",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      repositories: [setup.repository.split("/")[1]],
      permissions: { contents: "write", pull_requests: "write" },
    }),
  });
  if (!response.ok) throw jsonError(502, `GitHub App authorization failed (${response.status})`);
  return (await response.json()).token;
}

export async function decodeManifestCode(code) {
  const response = await fetch(`${API}/app-manifests/${encodeURIComponent(code)}/conversions`, {
    method: "POST",
    headers: { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION, "User-Agent": "trikedb-ontology-editor" },
  });
  if (!response.ok) throw jsonError(502, `GitHub App registration failed (${response.status})`);
  return response.json();
}

function encodePath(path) { return path.split("/").map(encodeURIComponent).join("/"); }

function dirname(path) { return path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : ""; }

function joinRepoPath(root, path) {
  if (typeof path !== "string" || path.startsWith("/") || path.split("/").some((part) => ["", ".", ".."].includes(part))) {
    throw jsonError(400, "Workspace graph paths must stay inside the repository");
  }
  const joined = root ? `${root}/${path}` : path;
  if (!GRAPH_PATH.test(joined)) throw jsonError(400, "Invalid workspace YAML path");
  return joined;
}
