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

The remaining directories are focused demonstrations and datasets, not
alternative starting points:

- [`graphs/acme/`](graphs/acme/) is a larger business graph.
- [`graphs/trike/`](graphs/trike/) and [`graphs/freebase/`](graphs/freebase/)
  are multi-file graph datasets with workspace manifests.
- [`agent_workflow.yaml`](agent_workflow.yaml) and
  [`agent_workflow_decision.yaml`](agent_workflow_decision.yaml) focus on
  workflow sequencing and branching.
- [`agent_resources/`](agent_resources/) and
  [`agent_global_playbook.yaml`](agent_global_playbook.yaml) focus on agent
  resources and shared Playbooks.
- [`provenance_workflow.yaml`](provenance_workflow.yaml) focuses on PROV-O.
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
