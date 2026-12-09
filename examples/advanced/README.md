# Focused examples

These examples explain individual features. For a first read, use the
[complete YAML template](../trikedb_ontology_template.yaml) instead.

- `agent_workflow.yaml` and `agent_workflow_decision.yaml`: workflow steps,
  sequencing, branching, and agent gates.
- `agent_playbook.yaml` and `agent_global_playbook.yaml`: workflow-specific and
  global Markdown Playbooks.
- `agent_resources/`: Playbooks, a required Skill, and an MCP server in one
  agent workflow.
- `provenance_workflow.yaml`: a planned workflow and its PROV-O execution
  record.
- `extract_providers.py`: optional examples for connecting a model provider to
  TrikeDB's extraction callback.

All graph files use the current nested `ontology:` YAML format. Markdown paths
are relative to the YAML file that declares them.
