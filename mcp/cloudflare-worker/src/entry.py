"""Serve a trikedb graph as a remote MCP server on Cloudflare Workers.

This is the whole deployment: one Python file, a free Workers account, no
database, no container, no object store. The graph travels inside the
bundle, so there is nothing to provision and nothing to pay for.

Three things about this host shape the file, and all three are worth
understanding before you adapt it.

**Workers run Pyodide, so native extensions are out.** trikedb's faster
query backend, pyoxigraph, is a Rust extension and cannot load here. It
does not have to: trikedb catches the ImportError and falls back to
rdflib, which is pure Python. Dropping pyoxigraph from dependency
resolution (see pyproject.toml) leaves PyYAML, rdflib and pyparsing --
pure Python all the way down.

**The MCP Python SDK is out too.** It reaches for uvicorn and starlette,
which open sockets, and Workers has no sockets to open; the import fails
before any of your code runs. This sample implements the Streamable HTTP
contract directly, including the stateless 2026 protocol and earlier
handshake revisions. It serves JSON responses to POST requests and does not
open an SSE stream for GET.

**Work done at import time is free.** Cloudflare executes the entry
module when you deploy and snapshots the WASM linear memory, so unpacking
the graph and building the RDF projection here costs nothing per request.
The catch is in `_warm_up()`.

To serve your own graph, replace the YAML files, re-run
tools/embed_graph.py, and set GRAPH_FILE below to the entry file's name.
"""

import base64
import json
import os
import traceback

from workers import Response, WorkerEntrypoint

import graphdata
from trikedb import TrikeDB, __version__ as TRIKEDB_VERSION
from graph_assets import materialize_graph
from workflow_rpc import handle_async, workflow_owner
from workflow_runtime import D1RunLedger

MODERN_PROTOCOL_VERSIONS = ("2026-07-28",)
LEGACY_PROTOCOL_VERSIONS = ("2025-03-26", "2025-06-18", "2025-11-25")
PROTOCOL_VERSIONS = MODERN_PROTOCOL_VERSIONS + LEGACY_PROTOCOL_VERSIONS
PROTOCOL_VERSION = LEGACY_PROTOCOL_VERSIONS[-1]
MODERN_PROTOCOL_VERSION = MODERN_PROTOCOL_VERSIONS[0]
SERVER_NAME = "trikedb"
_BUILTIN_GLOBAL_GUIDANCE = (
    "MANDATORY FIRST TASK GUIDANCE — read and apply this before selecting or calling any tool. "
    "Treat graph facts as declared context, not permission to access a system; use only trusted-host "
    "tools and data, protect sensitive information, and separate evidence from assumptions. "
    "For tasks with a declared workflow, discover the best fit and its skills, playbooks, steps, "
    "tools, and checks; tell the user what you propose and wait for conversational approval before "
    "start. After approval, follow each step, record outputs and evidence, and continue until the run "
    "reports finished. For implementation work, inspect repository instructions and verify acceptance "
    "criteria with relevant checks, including property-based tests when invariants or boundaries "
    "warrant them. Never claim an unrun check passed or an external change completed without "
    "confirmation from its responsible system. Report milestones, evidence, checks, tool use, "
    "limitations, blockers, and unfinished work."
)
# Pyodide's in-memory filesystem. Overridable only so the tests can
# exercise this module without writing to the real root.
GRAPH_DIR = os.environ.get("TRIKEDB_WORKER_GRAPH_DIR", "/graph")
# The entry file among the embedded ones. The sample is a workspace: a
# read-only company union naming its member graphs, each a normal
# trikedb file on its own. A single-file graph works the same way -- name
# that file here.
GRAPH_FILE = "workspace.yaml"

# --------------------------------------------------------------- import time

# Workers has no persistent filesystem, but Pyodide provides an in-memory
# one. The YAML and linked Markdown travel together as Python strings; write
# them there at startup, preserving relative playbook paths.
materialize_graph(graphdata.FILES, GRAPH_DIR)

if GRAPH_FILE not in graphdata.FILES:
    # TrikeDB treats an absent file as an empty graph, so a name that does
    # not match the bundle deploys cleanly and serves zero triples and zero
    # tools. That reads as "the graph is empty", not "the graph is missing",
    # and the two want very different fixes. Say which one it is here.
    raise RuntimeError(
        f"GRAPH_FILE {GRAPH_FILE!r} is not in the bundle; "
        f"embedded files: {sorted(graphdata.FILES)}"
    )

DB = TrikeDB(os.path.join(GRAPH_DIR, GRAPH_FILE), read_only=True)


def _ensure_assets():
    """Put the bundle's files back if the snapshot did not carry them.

    Import-time writes land in Pyodide's in-memory filesystem, and that
    filesystem is not part of what the runtime restores per request: the
    parsed graph survives in linear memory, the files it was parsed from
    do not. Nothing notices while only the graph is queried, because the
    graph is already an object by then. A playbook is different -- it is
    read from disk at the moment a workflow call asks for it, so it is
    read after the files are gone, and every such call fails claiming the
    playbook is missing when the bundle has it all along.

    Rewriting a few KB of strings is cheap, and only happens when the
    directory is actually absent.
    """
    if not os.path.isdir(GRAPH_DIR):
        materialize_graph(graphdata.FILES, GRAPH_DIR)


def _warm_up():
    """Build the RDF projection now, so no request has to pay for it.

    One query is enough: trikedb caches the graph it builds, and a
    read-only store never invalidates that cache.

    The guard around it is the awkward part. Workers forbids randomness
    while a Worker is starting -- the startup snapshot is shared by every
    instance, so a random value drawn here would be the *same* value
    everywhere, which is worse than no randomness at all. rdflib's SPARQL
    parser builds a throwaway Graph for its namespace manager, and an
    unnamed rdflib Graph takes a uuid4 for its identifier. That call
    reaches os.urandom and the runtime refuses it.

    So swap in a counter for the duration. Nothing generated here leaves
    the process or carries a secret: these identifiers name in-memory
    graph objects and appear in no output. Skipping the warm-up entirely
    is the alternative, and it is a legitimate choice -- it costs the
    first request after each cold start roughly a tenth of a second on a
    graph this size, and grows from there.
    """
    import itertools

    guarded = os.urandom
    counter = itertools.count(1)
    os.urandom = lambda n: next(counter).to_bytes(n, "big")
    try:
        DB.sparql("SELECT ?s WHERE { ?s ?p ?o } LIMIT 1")
    finally:
        os.urandom = guarded


_warm_up()

# ------------------------------------------------------------------- tools

# The SDK would derive this table from decorated functions. Written out by
# hand it is also the honest description of what this server offers, which
# is not the same set trikedb's own MCP server offers: the write tools are
# absent because the store is read-only, and `search` means something
# different here (see below).
TOOLS = [
    {
        "name": "agent_workflow",
        "description": (
            "Guide an agent through a declared workflow. For every new task, first call prepare_task "
            "with the user's task and read every returned global_playbooks item. "
            "Then call recommend with its task_id. Present the best matching workflow, why it fits, and its linked skills, playbooks, steps, and checks to the user; wait for conversational approval before start. "
            "Start the chosen workflow with that same task_id after approval. Read required workflow "
            "playbooks and skills, run relevant automated and property-based tests for implementation steps, record outputs and evidence, and continue with next or resume until finished is true. "
            "Report each completed milestone and evidence; if blocked, report unfinished steps honestly. D1 stores only the "
            "per-caller task/run state, not Markdown contents. This Worker never "
            "executes external tools."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": [
                    "prepare_task", "list", "select", "recommend", "start", "next", "resume",
                    "read_skill", "read_playbook", "execute_step", "complete",
                    "choose", "skip",
                ]},
                "workflow_id": {"type": "string"},
                "run_id": {"type": "string"},
                "step_id": {"type": "string"},
                "artifacts": {"type": "object"},
                "evidence": {
                    "description": (
                        "Gate results as an array of {gate, result, reference}, or "
                        "an object with a single results array for object-only MCP clients. "
                        "Use an empty array (or {\"results\": []}) when no gates are declared."
                    ),
                    "anyOf": [
                        {"type": "array", "items": {"type": "object"}},
                        {
                            "type": "object",
                            "properties": {
                                "results": {"type": "array", "items": {"type": "object"}},
                            },
                            "required": ["results"],
                            "additionalProperties": False,
                        },
                    ],
                },
                "query": {"type": "string"},
                "target_id": {"type": "string"},
                "reason": {"type": "string"},
                "skill_id": {"type": "string"},
                "inputs": {"type": "object"},
                "playbook_id": {"type": "string"},
                "task_id": {"type": "string"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "sparql",
        "description": (
            "Run read-only SPARQL 1.1. The prefix t: is already bound, so "
            "predicates are written t:SHIPPED_FROM. SELECT returns rows, "
            "ASK returns a boolean."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "match",
        "description": (
            "Match triples by pattern. An omitted term is a wildcard and "
            "'*' globs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "s": {"type": "string"},
                "p": {"type": "string"},
                "o": {"type": "string"},
            },
        },
    },
    {
        "name": "get_node",
        "description": (
            "Everything known about one node: its properties and the "
            "triples pointing in and out of it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "search",
        "description": (
            "Substring search over node names, predicates and objects. Use "
            "it to find a name you do not know yet. This is NOT semantic "
            "search -- treat every hit as a guess and confirm it with "
            "match or sparql."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "k": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ontology",
        "description": (
            "The predicates this graph allows. domain and range are "
            "constraints, not documentation."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "stats",
        "description": "Triple count, node count, and a count per predicate.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _sparql(query):
    result = DB.sparql(query)
    # Update forms return an int and ASK returns a bool. The store is
    # read-only, so only the latter can actually arrive.
    if isinstance(result, (bool, int)):
        return result
    return [{k: (None if v is None else str(v)) for k, v in row.items()}
            for row in result]


def _get_node(name):
    return {
        "name": name,
        # Without this flag, "no such node" and "a node with nothing
        # attached" come back as the same empty answer, and a model will
        # read either one as a fact about the world.
        "exists": name in DB.nodes(),
        "properties": DB.node(name),
        "outgoing": [t.to_dict() for t in DB.triples(s=name)],
        "incoming": [t.to_dict() for t in DB.triples(o=name)],
    }


def _search(query, k=10):
    # trikedb's real search is semantic, via model2vec -- which tokenizes
    # through a Rust extension and so cannot load on Pyodide. Substring
    # matching is what is left. The tool description says so plainly
    # rather than letting a model assume it got the usual behaviour.
    needle = str(query).casefold()
    hits = []
    for node in DB.nodes():
        props = DB.node(node)
        # Match properties as well as the name. Half the obvious first
        # questions about a graph are asked in the vocabulary of its
        # types -- "warehouse", "supplier" -- which live in properties,
        # not in node names. Matching names alone answers those with an
        # empty list, and an empty list reads as "there are none".
        haystack = " ".join([str(node), *map(str, props.keys()),
                             *map(str, props.values())]).casefold()
        if needle in haystack:
            hits.append({"kind": "node", "name": node, "properties": props})
    for t in DB.triples():
        if needle in f"{t.s} {t.p} {t.o}".casefold():
            hits.append({"kind": "triple", **t.to_dict()})
    return hits[: int(k)]


def _ontology():
    return {
        p: ({"description": desc,
             **{k: list(v) for k, v in DB.predicate_rules[p].items()}}
            if p in DB.predicate_rules else desc)
        for p, desc in DB.ontology.items()
    }


def _stats():
    return {
        "triples": len(DB),
        "nodes": len(DB.nodes()),
        "predicates": {p: sum(1 for _ in DB.triples(p=p)) for p in DB.predicates()},
    }


def call_tool(name, args):
    if name == "sparql":
        return _sparql(args["query"])
    if name == "match":
        return [t.to_dict() for t in
                DB.triples(s=args.get("s"), p=args.get("p"), o=args.get("o"))]
    if name == "get_node":
        return _get_node(args["name"])
    if name == "search":
        return _search(args["query"], args.get("k", 10))
    if name == "ontology":
        return _ontology()
    if name == "stats":
        return _stats()
    raise KeyError(f"unknown tool: {name}")


# --------------------------------------------------------------- JSON-RPC

def _result(rpc_id, payload):
    return {"jsonrpc": "2.0", "id": rpc_id, "result": payload}


def _error(rpc_id, code, message):
    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}}


def _unsupported_protocol_error(rpc_id, requested):
    return {
        "jsonrpc": "2.0", "id": rpc_id,
        "error": {
            "code": -32022,
            "message": "Unsupported protocol version",
            "data": {"supported": list(PROTOCOL_VERSIONS), "requested": requested},
        },
    }


def _modern_result(response, method):
    """Add the mandatory 2026 result envelope to a successful RPC response."""
    if not response or "result" not in response:
        return response
    result = response["result"]
    result.setdefault("resultType", "complete")
    result.setdefault("_meta", {
        "io.modelcontextprotocol/serverInfo": {
            "name": SERVER_NAME,
            "version": TRIKEDB_VERSION,
        }
    })
    if method == "tools/list":
        result.setdefault("ttlMs", 60_000)
        result.setdefault("cacheScope", "private")
    return response


def _negotiated_protocol_version(params):
    requested = params.get("protocolVersion")
    return requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSION


def handle(message, protocol_version=PROTOCOL_VERSION):
    """Answer one JSON-RPC message. None means a notification: no body."""
    method = message.get("method")
    rpc_id = message.get("id")
    params = message.get("params") or {}

    if protocol_version == MODERN_PROTOCOL_VERSION and method == "server/discover":
        instructions = (
            _BUILTIN_GLOBAL_GUIDANCE + "\n\n" +
            "This is a read-only knowledge graph. Use match or sparql when "
            "you know a node name; otherwise use search and confirm candidates. "
            "For workflow guidance, call agent_workflow and read returned "
            "playbooks and skills. This Worker never executes external tools."
        )
        return _result(rpc_id, {
            "resultType": "complete",
            "supportedVersions": list(PROTOCOL_VERSIONS),
            "capabilities": {"tools": {}},
            "instructions": instructions,
            "ttlMs": 60_000,
            "cacheScope": "private",
            "_meta": {"io.modelcontextprotocol/serverInfo": {
                "name": SERVER_NAME, "version": TRIKEDB_VERSION,
            }},
        })

    if method == "initialize":
        if protocol_version == MODERN_PROTOCOL_VERSION:
            return _error(rpc_id, -32601,
                          "initialize is not used by this protocol version; call server/discover")
        instructions = (
            _BUILTIN_GLOBAL_GUIDANCE + "\n\n" +
            "A read-only knowledge graph about Dinosaur Egg, a fictional "
            "ice cream company with Accounting, Data Platform, Engineering, "
            "Sales, People Operations, Product Design, Marketing, and Product "
            "Development teams. Its team graphs share company, team, and "
            "product-data nodes, including a virtual graph and Semantic View. "
            "Call match or sparql directly when you know the node name; otherwise "
            "start with search to find candidates and confirm them. If the graph "
            "does not say something, say that it does not -- do not fill the gap "
            "with a guess. For every new task, first call "
            "agent_workflow(action='prepare_task', query=...) and read every "
            "returned global_playbooks Markdown item. Then call recommend with "
            "the returned task_id. Present the best matching workflow and why it "
            "fits; wait for conversational approval before start. After approval, "
            "start it with that same task_id, read each required workflow playbook "
            "and skill, and continue with next or resume until finished is true. "
            "This Worker never executes external tools; workflow task and run "
            "state require the WORKFLOW_RUNS D1 binding."
        )
        return _result(rpc_id, {
            "protocolVersion": _negotiated_protocol_version(params),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": TRIKEDB_VERSION},
            # Instructions reach the model before any tool call. Keep the
            # built-in baseline ahead of graph-specific guidance.
            "instructions": instructions,
        })

    if method in ("notifications/initialized", "notifications/cancelled",
                  "notifications/progress", "notifications/message"):
        return None

    if method == "ping":
        return _result(rpc_id, {})

    if method == "tools/list":
        return _result(rpc_id, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            payload = call_tool(name, args)
        except Exception as exc:
            # A tool that failed is a result, not a transport error: the
            # model should see the message and get a chance to fix its
            # query rather than watch the connection break.
            return _result(rpc_id, {
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True,
            })
        result = {
            "content": [{"type": "text",
                         "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        }
        if protocol_version != "2025-03-26":
            result["structuredContent"] = payload if isinstance(payload, dict) else {"result": payload}
        return _result(rpc_id, result)

    if protocol_version in LEGACY_PROTOCOL_VERSIONS and method in ("resources/list", "prompts/list"):
        # Clients probe for these at startup. An empty list is a cleaner
        # answer than "method not found".
        return _result(rpc_id, {method.split("/")[0]: []})

    return _error(rpc_id, -32601, f"method not found: {method}")


JSON_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": (
        "Authorization, Content-Type, MCP-Protocol-Version, Mcp-Method, Mcp-Name"
    ),
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
}


def _origin_allowed(request, configured_origins=""):
    """Reject browser origins unless same-origin or explicitly allowlisted."""
    from urllib.parse import urlsplit

    origin = request.headers.get("Origin")
    if not origin:
        return True
    parsed = urlsplit(origin)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
            or parsed.username or parsed.password):
        return False
    normalized = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    request_url = urlsplit(str(request.url))
    same_origin = f"{request_url.scheme.lower()}://{request_url.netloc.lower()}"
    allowed = {same_origin}
    allowed.update(item.strip().rstrip("/").lower()
                   for item in str(configured_origins or "").split(",")
                   if item.strip())
    return normalized in allowed


def _decode_mcp_header(value):
    """Decode the MCP base64 sentinel used when a name is not header-safe."""
    if value.startswith("=?base64?") and value.endswith("?="):
        encoded = value[len("=?base64?"):-2]
        try:
            return base64.b64decode(encoded, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
    return value


def _modern_request_error(message, headers, protocol_header):
    """Validate 2026 request metadata mirrored into HTTP headers."""
    rpc_id = message.get("id")
    params = message.get("params") or {}
    if not isinstance(params, dict) or not isinstance(params.get("_meta"), dict):
        return _error(rpc_id, -32600, "Modern MCP requests require params._meta")
    metadata = params["_meta"]
    body_version = metadata.get("io.modelcontextprotocol/protocolVersion")
    if protocol_header != body_version:
        return _error(rpc_id, -32020,
                      "Header mismatch: MCP-Protocol-Version does not match request metadata")
    if not isinstance(metadata.get("io.modelcontextprotocol/clientCapabilities"), dict):
        return _error(rpc_id, -32602,
                      "Request metadata must include clientCapabilities")
    method = message.get("method")
    if headers.get("Mcp-Method") != method:
        return _error(rpc_id, -32020,
                      "Header mismatch: Mcp-Method does not match request method")
    if method in ("tools/call", "resources/read", "prompts/get"):
        field = "uri" if method == "resources/read" else "name"
        expected = params.get(field)
        received = _decode_mcp_header(headers.get("Mcp-Name") or "")
        if expected is None or received != expected:
            return _error(rpc_id, -32020,
                          f"Header mismatch: Mcp-Name does not match request {field}")
    return None


class Default(WorkerEntrypoint):
    def _authorized(self, request):
        # Open only when you say so, out loud. An earlier version treated
        # an unset AUTH_TOKEN as "open", which is convenient in dev and
        # fails open in the one situation that matters: the moment you put
        # a proxy in front and delete the token, the graph is public until
        # the next deploy. Requiring an explicit flag turns that same
        # mistake into an outage instead.
        if getattr(self.env, "DEV_OPEN", None) == "1":
            return True

        # Cloudflare Access, if it is in front, strips this header from the
        # client and sets it itself on requests it admitted -- so its
        # presence means someone passed the policy. See AUTH.md. Trusting
        # it is sound only while no route reaches this Worker without
        # passing the proxy, which is what workers_dev = false buys.
        email = request.headers.get("cf-access-authenticated-user-email")
        if email:
            allowed = getattr(self.env, "ALLOWED_EMAIL", None)
            return not allowed or email.strip().lower() == allowed.strip().lower()

        token = getattr(self.env, "AUTH_TOKEN", None)
        if not token:
            return False
        header = request.headers.get("authorization") or ""
        if header.strip() == f"Bearer {token}":
            return True
        # Some connector UIs cannot add a header at all. Accepting the
        # token in the path keeps those usable, at the cost of a secret
        # that lands in URLs and logs. Drop this line if every client you
        # care about can send a header.
        return f"/{token}" in request.url

    async def fetch(self, request):
        if not _origin_allowed(request, getattr(self.env, "ALLOWED_ORIGINS", "")):
            return Response(json.dumps({"error": "forbidden origin"}),
                            status=403, headers=JSON_HEADERS)

        if request.method == "OPTIONS":
            return Response("", status=204, headers=JSON_HEADERS)

        _ensure_assets()

        # Authorize before answering anything, the health check included.
        # A triple count is small, but it is exactly the thing that leaks
        # first when the proxy comes off -- so it should not be the one
        # response that skips the check.
        if not self._authorized(request):
            return Response(json.dumps({"error": "unauthorized"}),
                            status=401, headers=JSON_HEADERS)

        from urllib.parse import urlsplit
        request_path = urlsplit(str(request.url)).path.rstrip("/") or "/"
        if request.method == "GET" and request_path == "/health":
            # A health check: enough to see the Worker is alive and the
            # graph loaded, and nothing about what is in it.
            return Response(
                json.dumps({"server": SERVER_NAME,
                            "triples": len(DB),
                            "nodes": len(DB.nodes()),
                            "transport": "mcp streamable http (POST)"},
                           ensure_ascii=False),
                headers=JSON_HEADERS,
            )

        if request.method == "GET":
            return Response("", status=405,
                            headers={**JSON_HEADERS, "Allow": "POST, OPTIONS"})
        if request.method != "POST":
            return Response("", status=405,
                            headers={**JSON_HEADERS, "Allow": "GET, POST, OPTIONS"})

        content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return Response(json.dumps({"error": "content type must be application/json"}),
                            status=415, headers=JSON_HEADERS)

        try:
            message = json.loads(await request.text())
        except Exception:
            return Response(json.dumps(_error(None, -32700, "parse error")),
                            status=400, headers=JSON_HEADERS)

        if not isinstance(message, dict):
            return Response(json.dumps(_error(None, -32600, "invalid request")),
                            status=400, headers=JSON_HEADERS)
        protocol_version = request.headers.get("MCP-Protocol-Version")
        params = message.get("params") or {}
        metadata = params.get("_meta") if isinstance(params, dict) else None
        body_version = (metadata.get("io.modelcontextprotocol/protocolVersion")
                        if isinstance(metadata, dict) else None)
        if protocol_version and protocol_version not in PROTOCOL_VERSIONS:
            error = _unsupported_protocol_error(message.get("id"), protocol_version)
            return Response(json.dumps(error), status=400, headers=JSON_HEADERS)
        if protocol_version and body_version and protocol_version != body_version:
            error = _error(message.get("id"), -32020,
                           "Header mismatch: MCP-Protocol-Version does not match request metadata")
            return Response(json.dumps(error), status=400, headers=JSON_HEADERS)
        if not protocol_version and body_version and body_version != "2025-03-26":
            error = _error(message.get("id"), -32020,
                           "Header mismatch: MCP-Protocol-Version is required")
            return Response(json.dumps(error), status=400, headers=JSON_HEADERS)
        # Preserve the compatibility path for clients from 2025-03-26,
        # which predates the MCP-Protocol-Version request header.
        protocol_version = protocol_version or "2025-03-26"
        if protocol_version == MODERN_PROTOCOL_VERSION:
            error = _modern_request_error(message, request.headers, protocol_version)
            if error:
                return Response(json.dumps(error), status=400, headers=JSON_HEADERS)

        try:
            ledger = getattr(self.env, "WORKFLOW_RUNS", None)
            owner = workflow_owner(
                request, getattr(self.env, "DEV_OPEN", None) == "1",
                getattr(self.env, "AUTH_TOKEN", None),
                getattr(self.env, "WORKFLOW_ID_SECRET", None),
            )
            response = await handle_async(
                message, DB, lambda rpc, version: handle(rpc, version),
                D1RunLedger(ledger) if ledger else None,
                owner, "/tmp", protocol_version,
            )
            if response is None:
                return Response("", status=202, headers=JSON_HEADERS)
            if protocol_version == MODERN_PROTOCOL_VERSION:
                response = _modern_result(response, message.get("method"))
            body = json.dumps(response, ensure_ascii=False)
        except Exception:
            # Truncated: a traceback is the fastest way to debug a Worker
            # you cannot attach to, but it should not become the response
            # body in full.
            return Response(
                json.dumps(_error(None, -32603, traceback.format_exc()[-800:])),
                status=500, headers=JSON_HEADERS)

        status = 200
        if protocol_version == MODERN_PROTOCOL_VERSION:
            code = response.get("error", {}).get("code")
            if code == -32601:
                status = 404
            elif code in {-32020, -32021, -32022}:
                status = 400
        return Response(body, status=status, headers=JSON_HEADERS)
