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

This starts the stdio MCP server. The MCP client must be configured to launch that command; running it in a terminal by itself does not connect an agent. Keep the server process running while the client uses it. The `uv run trikedb init --mcp-client claude-code` option can write a repository-scoped config when initializing a new graph for Claude Code. For an existing graph, add the `uv run trikedb mcp graph.yaml` command to the client's MCP configuration without rerunning `init`.

The reproducible source YAML for the published graph is [`examples/cli-starter-demo.yaml`](../examples/cli-starter-demo.yaml).
