# Serving a graph as a remote MCP server

A trikedb graph is a file, and the usual way to put it in front of a model
is to point a local MCP client at it — `trikedb serve graph.yaml`, or the
MCP entry in your client's config. Nothing in here is needed for that.

These are the two shapes that come up when the graph has to be reachable
from somewhere else: a hosted endpoint over HTTPS, for a browser-based
client, a shared team setup, or a graph you want to hand to someone who
will never clone the repository.

| | [`ecs/`](ecs/) | [`cloudflare-worker/`](cloudflare-worker/) |
|---|---|---|
| Graph lives in | a private S3 object | the deployed bundle |
| Writable | yes — agents can add triples | no, read-only |
| Runs | `trikedb serve` in a container | ~400 lines of Python on Pyodide |
| Auth | bearer token or OAuth issuer | bearer token out of the box; OAuth 2.1 via [`AUTH.md`](cloudflare-worker/AUTH.md) |
| Costs | ECS + S3 | nothing, on the free plan |
| Use it when | a team curates one graph together | you are publishing a graph that is already settled |

Both have deployment instructions and distinct use cases. Copy the one whose
row you recognise and change the names.

The standard Python MCP server offers `agent_workflow`, which records step
progress in a separate local SQLite ledger. Give a container a persistent
writable directory through `TRIKEDB_AGENT_WORKFLOW_STATE_DIR` if you use it.
The read-only Cloudflare Worker also exposes `agent_workflow`, with optional
D1-backed task contexts and run state. It does not execute downstream MCP
tools. A distributed standard-server deployment needs a shared run-store
adapter; the local SQLite ledger must not be assumed to follow requests across
independent replicas.

Browser-based MCP clients differ in their supported authentication and client
registration methods. Do not assume that every client requires Dynamic Client
Registration (DCR), or that a shared bearer token is supported. Check the
client's current connection instructions and the chosen OAuth provider's MCP
authorization guide. [`cloudflare-worker/AUTH.md`](cloudflare-worker/AUTH.md)
is a dated Cloudflare Access walkthrough; use it as a record of that tested
deployment, not as a current product setup contract.

They are distributed on GitHub only — `MANIFEST.in` prunes this directory,
so none of it is in the PyPI package. `pip install trikedb` does not need
any of it.
