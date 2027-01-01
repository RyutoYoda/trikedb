# Try TrikeDB from the command line

The [starter graph demo](https://ryutoyoda.github.io/trikedb/cli-starter-demo.html) is the same small graph created by the commands below. It is separate from the Colab notebook: you can build and inspect the graph locally, one command at a time.

Create a throwaway directory for the demo, enter it, then initialize a `uv` project and add TrikeDB with its MCP extra. `uv` creates the project-local `.venv` used by the MCP registration below:

```bash
mkdir trikedb-sandbox
cd trikedb-sandbox
uv init
uv add 'trikedb[mcp]'
```

Initialize a useful starter graph, add one fact, and query it:

```bash
uv run trikedb init
uv run trikedb add graph.yaml sample-vendor PROVIDES sample-job
uv run trikedb query graph.yaml -w '?vendor PROVIDES ?job'
uv run trikedb stats graph.yaml
```

Confirm that the graph was loaded before registering it with an agent. The starter graph should report 7 triples and 2 `PROVIDES` facts:

```bash
uv run trikedb stats graph.yaml
```

Open the graph in a browser:

```bash
uv run trikedb ui graph.yaml
```

Open the gear menu in the upper-right corner to change the language, theme,
node shape, and edge style. The default view uses circular nodes and straight
edges. Event markers remain diamonds. Choose **Graph guide** in the menu for a
short explanation of the graph symbols.

## Use the graph from an agent

MCP clients start the server process for you. Do not run `trikedb mcp graph.yaml` by itself in a terminal: without an MCP client sending JSON-RPC over stdin, a blank line or EOF produces a protocol error. For an existing graph, register the command with the client rather than rerunning `init`.

Use a demo-specific server name so the demo can be removed without touching any existing MCP configuration.

### Codex CLI

From the project directory:

```bash
uv run trikedb connect codex --name trikedb-cli-demo
codex mcp list
```

Codex stores this in the user's MCP configuration. Start or restart Codex CLI in the project directory. Run `/mcp` by itself to confirm the server is connected and see its tools.

### Claude Code

From the project directory:

```bash
uv run trikedb connect claude --name trikedb-cli-demo
claude mcp list
```

Start or restart Claude Code in the project directory and approve the project MCP server if prompted. Run `/mcp` by itself to confirm the server is connected, then send the question below as a normal message.

### Ask a question

After `/mcp` shows the server as connected, send the question as plain text. Do not append the question to the `/mcp` command or prefix it with `/mcp trikedb`; `/mcp` is for connection status and management. The `@` picker is also unrelated; it selects mentions such as files, folders, plugins, skills, or tasks. Ask the agent:

> Use the TrikeDB MCP tools to search `graph.yaml`. List every vendor-to-job `PROVIDES` fact and say whether each job has an `INGESTS_TO` table recorded. Do not infer missing relationships.

Expected result: `salesflow-crm` provides `crm-sync-job`, which writes to `RAW_CRM_CONTACTS`; `sample-vendor` provides `sample-job`, which has no recorded `INGESTS_TO` destination.

### Clean up

Exit the agent session, then remove only the demo server registration:

```bash
codex mcp remove trikedb-cli-demo
```

For Claude Code, remove the project-scoped registration instead:

```bash
claude mcp remove trikedb-cli-demo --scope project
```

If you created a throwaway project directory for the demo, remove that directory when finished. Keep `graph.yaml` and the environment if you want to continue using them.

The reproducible source YAML for the published graph is [`examples/cli-starter-demo.yaml`](../examples/cli-starter-demo.yaml).
