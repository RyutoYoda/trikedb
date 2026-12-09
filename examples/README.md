# Examples

Every example is fictional. For one example that covers the main patterns,
start with [`ontology_all_patterns.yaml`](ontology_all_patterns.yaml). It shows
typed nodes, predicates, triples and their action metadata, workflow shorthand,
Playbooks, Skills, an MCP server, absolute IRIs, and RDF literal metadata.
For a larger business graph, see
[`graphs/acme/acme_pipeline.yaml`](graphs/acme/acme_pipeline.yaml).

## Choose an example

| Goal | Example |
| --- | --- |
| See the main YAML patterns together | [`ontology_all_patterns.yaml`](ontology_all_patterns.yaml) |
| Model workflow steps, gates, and branching | [`agent_workflow.yaml`](agent_workflow.yaml), [`agent_workflow_decision.yaml`](agent_workflow_decision.yaml) |
| Attach workflow-specific Markdown guidance | [`agent_playbook.yaml`](agent_playbook.yaml) |
| Deliver shared guidance before workflow selection | [`agent_global_playbook.yaml`](agent_global_playbook.yaml) |
| Add Playbooks, a required Skill, and an MCP server to a workflow | [`agent_resources/`](agent_resources/) |
| Try the browser viewer and ontology editor | [`review_app/`](review_app/) |
| Explore larger business graphs | [`graphs/acme/`](graphs/acme/), [`graphs/trike/`](graphs/trike/) |
| Browse a multi-graph workspace | [`graphs/freebase/freebase_workspace.yaml`](graphs/freebase/freebase_workspace.yaml) |
| Record an execution with PROV-O | [`provenance_workflow.yaml`](provenance_workflow.yaml) |

## Current conventions

- Ordered workflows are authored under `ontology.workflows:`. Each step's `next` field
  defines the flow. The recommended form declares the workflow and step nodes
  first under `ontology.nodes:`, then references their IDs in `workflows:`;
  TrikeDB compiles that ordering to ordinary graph relationships. Older inline
  workflow declarations remain supported for compatibility.
- Reusable items are graph nodes with a `type`. Types such as `mcp_server`,
  `playbook`, and `skill` are stored as node metadata and identify the item's
  role when the graph is read again.
- Link an MCP server node from a step with `USES`. The graph stores its ID and
  purpose. A trusted host maps the ID to a configured connection and provides
  its live tools; the agent chooses a tool at runtime. Keep endpoints,
  credentials, and tool schemas in the host.
- Link workflow-specific Playbooks from a workflow with `READ_PLAYBOOK`.
  `HAS_PLAYBOOK` remains accepted as a legacy alias. A global Playbook uses
  `scope: global` and is delivered before workflow selection. Markdown paths
  are relative to the graph file.
- Link a required Skill from its step with `USES`. Its Markdown file is named
  `SKILL.md`, and the Skill must be read before that step can be completed.

## Which example should I read?

- **All-in-one format reference:** `ontology_all_patterns.yaml` is the recommended
  starting point for ontology predicates, typed nodes, declared workflow nodes,
  agent resources, actions, absolute IRIs, and RDF literal metadata.
- **Larger business graph:** `graphs/acme/acme_pipeline.yaml` shows data lineage,
  typed predicates, lifecycle history, and several realistic workflows.
- **Agent resource extension:** `agent_resources/graph.yaml` adds global and
  workflow Playbooks, a required Skill, and an MCP server node. It demonstrates
  how those resources connect to workflow nodes; it is a focused extension, not
  a replacement for the core graph reference.
- **UI walkthrough:** `review_app/demo.yaml` is a small graph for trying the
  viewer and editor. It is intentionally not the comprehensive reference.

Inspect or query an example:

```sh
uvx --from trikedb trikedb check examples/agent_workflow.yaml
uvx --from trikedb trikedb html examples/agent_workflow.yaml
uvx --from trikedb trikedb mcp examples/agent_resources/graph.yaml
```

The browser graph viewer is for exploring nodes, types, and relationships; the
ontology editor is for changing a reviewed draft. Both work with the same YAML.
See the [editor guide](review_app/README.md) for setup and GitHub App publishing.

R2RML mappings and SHACL shapes remain separate standard Turtle files; they are
not embedded into the graph YAML document.
