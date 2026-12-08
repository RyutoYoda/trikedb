# Examples

Every example is fictional. Start with the closest one, then adapt its YAML to
your graph.

## Choose an example

| Goal | Example |
| --- | --- |
| Model workflow steps, gates, and branching | [`agent_workflow.yaml`](agent_workflow.yaml), [`agent_workflow_decision.yaml`](agent_workflow_decision.yaml) |
| Attach workflow-specific Markdown guidance | [`agent_playbook.yaml`](agent_playbook.yaml) |
| Deliver shared guidance before workflow selection | [`agent_global_playbook.yaml`](agent_global_playbook.yaml) |
| Combine Playbooks, a required Skill, an MCP plugin, and a workflow | [`pstack_style/`](pstack_style/) |
| Explore and edit a graph in a browser | [`review_app/`](review_app/) |
| Explore larger business graphs | [`graphs/acme/`](graphs/acme/), [`graphs/trike/`](graphs/trike/) |
| Browse a multi-graph workspace | [`graphs/freebase/freebase_workspace.yaml`](graphs/freebase/freebase_workspace.yaml) |
| Record an execution with PROV-O | [`provenance_workflow.yaml`](provenance_workflow.yaml) |

## Current conventions

- Ordered workflows are authored under `workflows:`. Each step's `next` field
  defines the flow; TrikeDB compiles this shorthand to ordinary graph nodes and
  relationships.
- Reusable items are graph nodes with a `type`. Types such as `mcp_server`,
  `playbook`, and `skill` are stored as node metadata and identify the item's
  role when the graph is read again.
- Link an MCP server node from a step with `USES`. The graph stores its ID and
  purpose. A trusted host maps the ID to a configured connection and provides
  its live tools; the agent chooses a tool at runtime. Keep endpoints,
  credentials, and tool schemas in the host.
- Link workflow-specific Playbooks from a workflow with `HAS_PLAYBOOK`. A
  global Playbook uses `scope: global` and is delivered before workflow
  selection. Markdown paths are relative to the graph file.
- Link a required Skill from its step with `USES`. Its Markdown file is named
  `SKILL.md`, and the Skill must be read before that step can be completed.

Inspect or query an example:

```sh
uvx --from trikedb trikedb check examples/agent_workflow.yaml
uvx --from trikedb trikedb html examples/agent_workflow.yaml
uvx --from trikedb trikedb mcp examples/pstack_style/graph.yaml
```

The browser graph viewer is for exploring nodes, types, and relationships; the
ontology editor is for changing a reviewed draft. Both work with the same YAML.
See the [editor guide](review_app/README.md) for setup and GitHub App publishing.
