# TrikeDB examples

Start with one of these two files:

1. **[Ontology template](trikedb_ontology_template.yaml)** — the complete
   reference for the current YAML format: predicates, typed nodes, triples,
   actions, PROV-O IRIs, workflows, Skills, Playbooks, and an MCP server.
2. **[Quickstart notebook](trikedb_quickstart.ipynb)** — a short, runnable
   walkthrough that builds and queries a small graph using the same nested
   `ontology:` format.

If you want to keep parts of a graph in separate YAML files, see the
**[split workspace example](workspace_split/workspace.yaml)**. Its manifest
joins two independently editable graph files as a read-only workspace. Both
files declare the same `monthly-invoices` ID, showing how one shared node
connects facts across the workspace without combining the source files.

Other material is grouped by purpose; it is optional reference material, not
another starting path:

- [`advanced/`](advanced/) contains focused workflow, Playbook, Skill, MCP,
  PROV-O, and provider examples.
- [`graphs/`](graphs/) contains larger business graphs and multi-file datasets.
- [`review_app/`](review_app/) is the browser editor and viewer example.

Every example is fictional. All graph files use the nested YAML authoring
format. Workspace manifests are the exception: they contain only a `graphs:`
map of member names to relative YAML paths.

Run these commands from the repository root:

```sh
uv run trikedb validate-nested examples/trikedb_ontology_template.yaml
uv run trikedb check examples/workspace_split/workspace.yaml
uv run trike ui generate examples/workspace_split/workspace.yaml
```

R2RML mappings and SHACL shapes remain separate standard Turtle files; they
are not embedded in graph YAML.
