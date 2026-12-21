# Try TrikeDB from the command line

The [starter graph demo](https://ryutoyoda.github.io/trikedb/cli-starter-demo.html) is the same small graph created by the commands below. It is separate from the Colab notebook: you can build and inspect the graph locally, one command at a time.

From a new or empty project directory, initialize a `uv` project and add TrikeDB with its MCP extra:

```bash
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

Open the graph in a browser:

```bash
uv run trikedb ui graph.yaml
```

To expose this graph to a local MCP client, run:

```bash
uv run trikedb mcp graph.yaml
```

The MCP client must launch this command as a stdio server. Do not run it by itself in a terminal: without an MCP client sending JSON-RPC over stdin, a blank line or EOF produces a protocol error. For an existing graph, register the command with the client rather than rerunning `init`.

For example, from the project directory, add it to Codex CLI:

```bash
codex mcp add trikedb -- "$(pwd)/.venv/bin/trikedb" mcp "$(pwd)/graph.yaml"
codex mcp list
```

This adds the server to the Codex user's MCP configuration. Restart Codex CLI so it loads the server. Claude Code can instead use a project-scoped config:

```bash
claude mcp add --scope project trikedb -- uv run trikedb mcp graph.yaml
```

The reproducible source YAML for the published graph is [`examples/cli-starter-demo.yaml`](../examples/cli-starter-demo.yaml).
