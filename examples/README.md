# TrikeDB examples

Start with the **[Northstar Air workspace](workspace_split/workspace.yaml)**.
It is the live demo and the complete fictional company example: Accounting,
Data Platform, Application Engineering, Sales, People and Crew Operations, and Product
Design each own a separate YAML graph. The workspace joins shared company,
team, and flight-operations-mart nodes without merging the source files. It includes
typed predicate definitions, dated changes, twelve workflows, team Playbooks and
Skills, MCP server nodes, and a global Playbook with `priority: 100`.

Then use one of these focused references:

1. **[Ontology template](trikedb_ontology_template.yaml)** — the complete
   reference for the current YAML format: predicates, typed nodes, triples,
   actions, PROV-O IRIs, workflows, Skills, Playbooks, and an MCP server.
2. **[Quickstart notebook](trikedb_quickstart.ipynb)** — a short, runnable
   walkthrough that builds and queries a small graph using the same nested
   `ontology:` format.

Other material is grouped by purpose; it is optional reference material, not
another starting path:

- [`advanced/`](advanced/) contains focused workflow, PROV-O, and provider
  examples. The full agent-resource example is in the Northstar workspace.
- [`graphs/freebase/`](graphs/freebase/) is a separate multi-graph dataset;
  [`graphs/acme/`](graphs/acme/) and `graphs/python_ecosystem.yaml` are focused
  domain examples.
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
