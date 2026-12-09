# Agent workflow resources example

This fictional graph shows how TrikeDB combines reusable agent guidance with a
normal workflow graph. It contains no company data, credentials, or live MCP
connection.

## What's in the graph

- `shared-agent-baseline` is a global Playbook. It is delivered before the
  workflow is chosen.
- `order-reviewer-profile`, `order-review-checklist`, and
  `daily-report-template` are workflow Playbooks. The workflow links them with
  `READ_PLAYBOOK`; the legacy `HAS_PLAYBOOK` alias remains supported. Higher
  priorities are presented first.
- `order-quality-skill` is a step-scoped Skill. Its `SKILL.md` must be read
  before the inspection step can be completed.
- The final step links an `mcp_server` node with `USES`. The node's UUID is its
  stable graph ID; its label and description are for people and agents.

The MCP node describes which connected server is relevant. The trusted host
maps that ID to an allowlisted MCP connection and supplies its current tools and
input schemas at runtime. The agent chooses the appropriate tool. This graph
does not pin an individual tool, endpoint, or credential, and the sample does
not configure a live reporting connection.

## Try it

Start the local MCP server from the repository root:

```sh
uvx --from trikedb trikedb mcp examples/advanced/agent_resources/graph.yaml
```

Connect an MCP client to that stdio server, then use its `agent_workflow` tool:

1. Call `prepare_task` with the task request. It returns the shared baseline
   and a short-lived `task_id`.
2. Call `recommend` with that `task_id` to find the workflow.
3. Call `start` with the same `task_id`. It returns the workflow Playbooks and
   the first ready step.
4. Read the required Skill with `read_skill` before completing its step.
5. Continue the workflow and satisfy its declared output and evidence gates.

The MCP server tracks what it delivered and what the run reports. Delivery is
not proof that an agent followed the guidance. The example does not call a
database or publish a report.

## What the example does not enforce

The role profile contains a `model_preference` in Markdown as advice to the
agent or its host. TrikeDB does not choose or enforce a model. Likewise, a
generic MCP server cannot force every client to use a workflow for every task.
Put requirements that can be checked into workflow gates; use a host-specific
integration for model routing, MCP connection setup, and tool authorization.
