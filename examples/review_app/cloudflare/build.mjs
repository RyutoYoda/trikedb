import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";

const dist = fileURLToPath(new URL("./dist/", import.meta.url));
const workspaceRoot = new URL("../../workspace_split/", import.meta.url);
await mkdir(dist, { recursive: true });
await mkdir(new URL("./dist/libs/", import.meta.url), { recursive: true });
for (const file of ["index.html", "app.css", "app.js"]) {
  await copyFile(new URL(`../${file}`, import.meta.url), new URL(`./dist/${file}`, import.meta.url));
}
await copyFile(
  new URL("../editor_domain.js", import.meta.url),
  new URL("./dist/editor-domain.js", import.meta.url),
);
await copyFile(
  new URL("../../trikedb_ontology_template.yaml", import.meta.url),
  new URL("./dist/ontology-generation-template.yaml", import.meta.url),
);
await copyFile(
  new URL("../../../src/trikedb/assets/ontology_generation_guidelines.md", import.meta.url),
  new URL("./dist/ontology-generation-guidelines.md", import.meta.url),
);
await copyFile(new URL("../../../src/trikedb/trikedb-horizontal.png", import.meta.url), new URL("./dist/logo.png", import.meta.url));
await copyFile(new URL("node_modules/mammoth/mammoth.browser.min.js", import.meta.url), new URL("./dist/libs/mammoth.browser.min.js", import.meta.url));
await copyFile(new URL("node_modules/fflate/esm/browser.js", import.meta.url), new URL("./dist/libs/fflate.js", import.meta.url));

const manifest = parse(await readFile(new URL("workspace.yaml", workspaceRoot), "utf8"));
if (!manifest.graphs || typeof manifest.graphs !== "object") {
  throw new Error("Workspace manifest must define graphs");
}
const workspaces = {};
for (const [id, relativePath] of Object.entries(manifest.graphs)) {
  if (typeof relativePath !== "string" || relativePath.startsWith("/")
      || relativePath.split("/").some((part) => part === "..")) {
    throw new Error(`Invalid graph path for workspace ${id}`);
  }
  const yaml = await readFile(new URL(relativePath, workspaceRoot), "utf8");
  const document = parse(yaml);
  const sections = document.ontology || {};
  const graph = {
    ontology: { predicates: sections.predicates || {} },
    nodes: sections.nodes || {},
    triples: sections.triples || [],
    workflows: sections.workflows || {},
  };
  for (const workflow of Object.values(graph.workflows)) {
    for (const step of workflow.steps || []) {
      if (typeof step.next === "string") step.next = [step.next];
    }
  }
  const markdownFiles = {};
  for (const node of Object.values(graph.nodes)) {
    if (!["playbook", "skill"].includes(node.type) || typeof node.path !== "string") continue;
    if (!/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.md$/.test(node.path)) {
      throw new Error(`Invalid Markdown path in ${relativePath}: ${node.path}`);
    }
    markdownFiles[node.path] = await readFile(new URL(node.path, workspaceRoot), "utf8");
  }
  workspaces[id] = {
    sha: createHash("sha256").update(yaml).digest("hex"),
    graph,
    yaml,
    markdown_files: markdownFiles,
    file: `workspace_split/${relativePath}`,
  };
}

const versionFile = await readFile(new URL("../../../pyproject.toml", import.meta.url), "utf8");
const version = versionFile.match(/^version\s*=\s*"([^"]+)"/m)?.[1];
if (!version) throw new Error("TrikeDB version missing from pyproject.toml");
await writeFile(new URL("./dist/demo-data.json", import.meta.url), JSON.stringify({
  default_workspace: Object.keys(workspaces)[0],
  workspaces,
  version,
}));
