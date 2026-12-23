# Remote MCP on Cloudflare Workers

A trikedb graph served as a remote MCP endpoint from a Cloudflare Worker.
The graph and its global or workflow-linked Markdown playbooks ship inside the immutable
bundle. An optional D1 database stores workflow run state; read-only graph
queries still need no database.

Compare this with [`mcp/ecs/`](../ecs/), which runs the real
`trikedb serve` against a graph in S3. That one is for a graph several
people write to. This one is for a graph you publish — read-only, small
enough to embed, and in front of whatever model you point at it.

```
src/entry.py          the server: unpack assets, build the graph, answer JSON-RPC
src/graphdata.py      graph YAML and declared Markdown, embedded as strings (generated)
src/workflow_runtime.py shared workflow rules with D1-backed task/run ledgers
tools/embed_graph.py  bundles YAML, global/workflow playbooks and linked local skills
migrations/           optional D1 schema for task contexts and workflow runs
pyproject.toml        dependencies, minus the one that cannot load here
wrangler.toml         Worker name and entry point
```

## Deploy it

Needs a Cloudflare account, [`uv`](https://docs.astral.sh/uv/), and
`npx`. From this directory:

```bash
python3 tools/embed_graph.py     # bundles examples/workspace_split by default
uv run pywrangler deploy
npx wrangler secret put AUTH_TOKEN     # reads from stdin
```

That publishes the demo graph — the fictional Dinosaur Egg ice cream company,
with separate Accounting, Data Platform, Engineering, Sales, People Operations,
Product Design, Marketing, and Product Development graphs — at
`https://trikedb-mcp.<your-subdomain>.workers.dev`. MCP uses `POST /`.
`GET /` returns 405 because this server does not provide an SSE stream;
`GET /health` returns a health check with the triple count. If a browser-based
MCP client sends an `Origin` header, allow its exact origin with the Worker
variable `ALLOWED_ORIGINS` (comma-separated for multiple origins). Requests
without `Origin` and same-origin requests need no allowlist entry.

The token is not an optional third step. With neither `AUTH_TOKEN` nor
`DEV_OPEN` set, every request is refused with 401, health check included
— the server fails closed rather than treating "not configured yet" as
"open to everyone". To run it open on purpose, say so out loud:

```bash
npx wrangler secret put DEV_OPEN       # the value "1"
```

### Workflow runs and Markdown playbooks

The graph YAML and Markdown playbooks or local skills declared in the graph
are a single deployable snapshot, but stay separate reviewable files in
Git. The embed script refuses missing, absolute, traversal, or non-Markdown
document paths and excludes unreferenced Markdown files. Remote URL skills are
not delivered by this Worker; a run stops with an explicit error when one is
required. Re-run the embed script after either
the graph or a declared playbook changes. Deploy only playbooks that are
appropriate to expose to every authorized caller of this Worker.

The Worker exposes the shared `agent_workflow` API. When the graph declares
global playbooks, call `prepare_task` first and read the returned Markdown,
then pass its `task_id` to `recommend`, `select`, or `list`, and finally to
`start`. This ties workflow selection and start to the same task context and
checks that global playbook definitions have not changed. Task contexts are
caller-scoped, one-time, and expire under the same rules as the standard
TrikeDB runtime. D1 stores only opaque IDs, playbook digests, candidate
workflow IDs, and timestamps; prompt text and Markdown are not persisted.

The Worker also supports starting/resuming runs, reading required playbooks,
and guarded completion. It does not execute external MCP tools: `execute_step`
returns an explicit error because this read-only Worker has no trusted tool
dispatcher. Workflow task contexts and runs require a D1 binding; without it,
ordinary graph queries and workflows without global playbooks remain usable,
while global task preparation and run actions return a clear setup error.

For `agent_workflow(action="complete")`, the canonical `evidence` value is
an array of gate results. If an MCP connector exposes this parameter as an
object rather than an array, submit the equivalent object wrapper:

```json
{"evidence": {"results": [{"gate": "tests", "result": "pass", "reference": "example://report"}]}}
```

For a step without gates, use `{"evidence": {"results": []}}` (or omit
`evidence`). The Worker unwraps the object before passing the array to the
shared workflow engine; missing, failed, duplicate and unknown gate reports
remain rejected. Refresh the MCP connector's tool definition after deploying
a schema change. The standard Python MCP server still accepts the canonical
array.

To enable D1-backed runs:

1. Create a D1 database in your own Cloudflare account.
2. Apply the migrations in `migrations/` with Wrangler, including
   `0002_agent_task_contexts.sql`.
3. Uncomment the `WORKFLOW_RUNS` binding in `wrangler.toml`, substituting your
   database name and ID. Keep account IDs and secrets out of source control.
4. Deploy the Worker again.

The D1 ledger stores the run plan, completion state, artifacts, evidence, and
hashes of linked documents, not the Markdown contents. Do not put credentials
or other sensitive values in workflow artifacts or evidence. Caller identity
is stored as an HMAC digest, never as an email or bearer token. For
Cloudflare Access, set a random `WORKFLOW_ID_SECRET` with Wrangler; each
authenticated email gets a separate ledger scope. A shared bearer token gives
its holders a shared scope. Do not use
`DEV_OPEN` for private workflows or a public route with D1 enabled.

This Worker uses the published `trikedb` package. When upgrading it, regenerate
the Worker dependency lock so the Pyodide build resolves the intended release
before deploying.

A shared token is suitable only when every caller can securely store and
send the same secret. ChatGPT's custom MCP setup now offers authentication
choices; the exact methods supported by its UI can change, so do not treat
this bearer-token quick start as a universal ChatGPT setup. For per-user
OAuth through Cloudflare Access, see [AUTH.md](AUTH.md); it records a dated
deployment walkthrough and links to Cloudflare's current MCP authorization
guide.

**Protocol support is dual-era.** The Worker supports the stateless
`2026-07-28` protocol, including `server/discover`, per-request metadata,
request-header validation, cache hints, and modern result envelopes. It also
retains handshake compatibility for `2025-03-26`, `2025-06-18`, and
`2025-11-25` clients. It advertises only its implemented tools capability;
it does not implement resources, prompts, subscriptions, server-initiated
streams, or external MCP tool execution.

To serve your own graph instead, point the embed script at it and
redeploy. If your entry file is not named `workspace.yaml`, change
`GRAPH_FILE` in `src/entry.py` to match, and update the `instructions` in
both `server/discover` (modern clients) and `initialize` (legacy clients) —
that text is the first thing a model reads about your graph.

```bash
python3 tools/embed_graph.py path/to/your/graphs
uv run pywrangler deploy
```

To move to a newer trikedb, regenerate the lock file as well.
`pywrangler` resolves from `pylock.toml`, not from `uv.lock`, so bumping
the version with `uv lock` alone deploys the old wheel and looks like the
upgrade silently did nothing:

```bash
uv lock --upgrade-package trikedb
uv export --format pylock.toml --no-emit-project -o pylock.toml
uv run pywrangler deploy
```

## Connecting a client

```bash
claude mcp add --transport http my-graph \
  https://trikedb-mcp.<your-subdomain>.workers.dev/ \
  --header "Authorization: Bearer $AUTH_TOKEN"
```

Some connector UIs cannot attach a header. For those, `_authorized()`
also accepts the token inside the path
(`https://.../<AUTH_TOKEN>/mcp`). It is a real downgrade — the secret
ends up in URL bars, history and logs — so prefer the header, treat a
path token as rotatable, and delete that branch if no client you use
needs it. The clients that cannot send a header are mostly
the ones that can do OAuth instead, so [AUTH.md](AUTH.md) removes the
reason this branch exists.

## Why it works at all

trikedb's fast query backend, pyoxigraph, is a Rust extension, and
Workers runs Pyodide, which has no place to put one. It loads anyway
because trikedb never required it: `_oxigraph_available()` catches the
`ImportError` and reads fall back to rdflib. pyoxigraph is declared as a
core dependency, though, so resolution has to be told to skip it —
that's the `override-dependencies` line in `pyproject.toml`. What's left
(PyYAML, rdflib, pyparsing) is pure Python.

Three more decisions follow from the host:

**No MCP SDK.** It pulls in uvicorn and starlette, which want sockets
Workers does not have; the import fails before your code runs. This sample
implements the stateless `2026-07-28` Streamable HTTP protocol and the earlier
handshake-based `2025-03-26`, `2025-06-18`, and `2025-11-25` revisions. Each
request is handled independently; GET returns 405 because the Worker does not
provide an SSE stream. The cost is that the tool table is written out by hand
instead of derived from decorated functions.

**The graph is a Python module, not a file.** Workers ships code, not
files. Pyodide does provide an in-memory filesystem, so `entry.py` writes
the embedded strings out at import time and opens them normally. Every
top-level YAML is embedded together. Markdown is included when its
`type: playbook` node is global (`scope: global`) or linked by `READ_PLAYBOOK`
(`HAS_PLAYBOOK` remains a legacy alias),
or when its local `type: skill` node is linked by `USES`; unrelated documents
are excluded. Relative paths are preserved for the workflow reader. Remote URL
skills are not supported in this Worker.

**`search` is not semantic here.** trikedb's real `search` tokenizes
through model2vec, another Rust extension. This one is substring
matching over node names, properties, predicates and objects. The tool
description says so outright, so a model does not assume it got fuzzy
matching and trust a near-miss.

## Things that will bite you

| Symptom | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: No module named 'workers'` | `npx wrangler deploy` reads neither `requirements.txt` nor `pyproject.toml`, so nothing is bundled | Use `uv run pywrangler deploy`, which resolves dependencies into `python_modules/` and attaches them. Needs `workers-py >= 1.9` |
| `OSError: Randomness is not allowed while a Worker is starting` | Cloudflare executes the entry module at deploy time and snapshots WASM memory, so a random value drawn at startup would be identical across every instance. rdflib's SPARQL parser builds a throwaway `Graph` for its namespace manager, and an unnamed rdflib `Graph` takes a `uuid4` for its identifier | `_warm_up()` swaps `os.urandom` for a counter while it runs the first query, then puts it back. Nothing generated there leaves the process. Dropping the warm-up entirely also works, at the cost of building the graph on the first request after each cold start |
| `pyoxigraph` will not resolve | It is a core dependency, not an extra | The `override-dependencies` line above |
| A new trikedb release does not take effect | `pywrangler` bundles from `pylock.toml`; `uv lock` writes `uv.lock` | Re-export after locking: `uv export --format pylock.toml --no-emit-project -o pylock.toml` |
| Empty answers from `search` | It is substring matching, not semantic | Confirm with `match` or `sparql`; see above |

## Measurements

From the deployment this example was derived from, on 2026-10-02, on the
Free plan with a 234-triple graph. Your numbers will differ — this
sample's graph is larger — and these are a snapshot, not a contract.

| | Measured | Documented free limit |
|---|---|---|
| Upload | 10.0 MB (2.3 MB gzipped, 855 modules) | 64 MiB |
| Worker startup | 2,712 ms | 1 s — exceeded, still deployed |
| CPU per request | 3–55 ms (15 of 15 ok) | 10 ms — exceeded, still served |
| Round trip from Japan | 60–110 ms warm, 1.4–1.7 s cold | — |

Startup time and CPU both ran over the published free-tier limits
without being throttled. Do not read that as headroom you are entitled
to: it is what one account saw on one day. If error 1102 (CPU exceeded)
starts appearing, the first thing to cut is large `SELECT` results.

## What this server does not do

The ontology is read-only. trikedb's own MCP server exposes `add_triple`, `act`,
`set_node` and the rest; none of them are here, because a Worker bundle
is immutable — a write would land in the in-memory filesystem and vanish
at the end of the request. Workflow run state is the exception and lives
in the separately configured D1 ledger. A graph that people write to wants
[`mcp/ecs/`](../ecs/) or a local `trikedb serve`.

It does not scale by growing the graph. The whole graph is built once,
at deploy time, into the snapshot — which is why a request pays
milliseconds instead of rebuilding anything. The cost moves to startup,
and startup is paid in full on every deploy whether or not anyone calls
the server. So the limit that arrives first is not query speed but the
snapshot: a graph large enough to stretch startup past what the host
allows takes the deploy down, while per-request CPU is still
comfortable. At that point the answer is not a faster query engine —
`pyoxigraph` cannot load here anyway — it is to stop building the whole
graph at startup, which is a different server than this one. Keep that
threshold in mind rather than discovering it, and measure startup time
on each deploy; it is the number that moves.
