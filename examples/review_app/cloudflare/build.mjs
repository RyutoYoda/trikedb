import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";

const root = fileURLToPath(new URL("../", import.meta.url));
const dist = fileURLToPath(new URL("./dist/", import.meta.url));
await mkdir(dist, { recursive: true });
for (const file of ["index.html", "app.css", "app.js", "editor_domain.js"]) {
  await copyFile(new URL(`../${file}`, import.meta.url), new URL(`./dist/${file}`, import.meta.url));
}
await copyFile(new URL("../../../src/trikedb/trikedb-horizontal.png", import.meta.url), new URL("./dist/logo.png", import.meta.url));
const yaml = await readFile(new URL("../demo.yaml", import.meta.url), "utf8");
const document = parse(yaml);
const sections = document.ontology || {};
const graph = {
  ontology: { predicates: sections.predicates || {} },
  nodes: sections.nodes || {},
  triples: sections.triples || [],
  workflows: sections.workflows || {},
};
const markdownFiles = {};
for (const node of Object.values(graph.nodes || {})) {
  if (!["playbook", "skill"].includes(node.type) || typeof node.path !== "string") continue;
  if (!/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.md$/.test(node.path)) {
    throw new Error(`Invalid Markdown path in demo graph: ${node.path}`);
  }
  markdownFiles[node.path] = await readFile(new URL(`../${node.path}`, import.meta.url), "utf8");
}
const versionFile = await readFile(new URL("../../../pyproject.toml", import.meta.url), "utf8");
const version = versionFile.match(/^version\s*=\s*"([^"]+)"/m)?.[1];
if (!version) throw new Error("TrikeDB version missing from pyproject.toml");
await writeFile(new URL("./dist/demo-data.json", import.meta.url), JSON.stringify({
  sha: createHash("sha256").update(yaml).digest("hex"),
  graph,
  yaml,
  markdown_files: markdownFiles,
  version,
}));
