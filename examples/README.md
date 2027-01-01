# TrikeDB examples

Start with the **[Dinosaur Egg workspace](workspace_split/workspace.yaml)**.
It is the live demo and the multi-team example for a fictional ice cream company:
Accounting, Data Platform, Engineering, Sales, People Operations, Product Design,
Marketing, and Product Development each own a separate YAML graph. Shared product
data connects the teams, including an R2RML mapping, a virtual graph, and a Snowflake
Semantic View. The workspace also includes workflows, Playbooks, Skills, MCP server
nodes, and a global Playbook.

For the compact 10-triple graph shown in the README screenshot, open the
**[Dinosaur Egg graph demo](dinosaur-egg-graph-demo.yaml)**. It uses circular
nodes and straight edges in the HTML workbench.

Then use one of these focused references:

1. **[Ontology template](trikedb_ontology_template.yaml)** — the complete
   reference for the current YAML format: predicates, typed nodes, triples,
   actions, PROV-O IRIs, workflows, Skills, Playbooks, and an MCP server.
2. **Quickstart notebooks** — short, runnable walkthroughs that build and query a
   small Dinosaur Egg graph using the nested `ontology:` format. Open the
   [English version in Colab](https://colab.research.google.com/github/RyutoYoda/trikedb/blob/main/examples/trikedb_quickstart.ipynb)
   or the [Japanese version in Colab](https://colab.research.google.com/github/RyutoYoda/trikedb/blob/main/examples/trikedb_quickstart_jp.ipynb).

Other material is grouped by purpose; it is optional reference material, not
another starting path:

- [`advanced/`](advanced/) contains focused workflow, PROV-O, and provider
  examples. The full agent-resource example is included in the Dinosaur Egg
  workspace.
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
