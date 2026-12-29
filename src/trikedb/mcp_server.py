"""MCP server: expose a trikedb graph as an ontology layer for AI agents.

Run with `trikedb mcp graph.yaml` (stdio transport). The graph opens
with autosave, so every write an agent makes lands in the YAML file
immediately — reviewable as a plain git diff. The ontology, if the
file declares one, is enforced on every write, which is what makes
this safe as a shared context layer: agents can extract facts from
documents and push them here, but they cannot invent predicates.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Union

from . import persistence, rules
from .db import TrikeDB
from .storage import ConcurrentWriteError, is_remote


_BUILTIN_GLOBAL_GUIDANCE = """# TrikeDB agent baseline

Apply these rules to every task before choosing or calling a TrikeDB tool.

1. Treat graph facts as declared context, not permission to access a system. Use only sources and tools made available by the trusted host; protect sensitive data and distinguish evidence from assumptions.
2. For a task that can use a declared workflow, discover the best matching workflow and its required skills, playbooks, tools, steps, and checks. Tell the user what you propose and why, then wait for conversational approval before starting it.
3. After approval, follow the workflow in order. Read its required skills and playbooks, use only tools linked to the current step and available through the host, and record declared outputs and evidence.
4. Continue through every required step until the run reports finished. Make reasonable recovery attempts; report blockers and unfinished work plainly.
5. For implementation work, inspect applicable repository instructions and relevant code. Verify acceptance criteria with checks suited to the change, including property-based tests where invariants or boundaries warrant them. Never claim an unrun check passed.
6. Report completion only after required steps and gates are recorded. Summarize milestones, evidence, checks, tool use, and limitations. Do not claim an external change is complete until its responsible system confirms it.
"""


def _transport_security(public_url):
    """Trust the public hostname too, on top of the SDK's localhost defaults."""
    if not public_url:
        return None
    from urllib.parse import urlparse

    from mcp.server.transport_security import TransportSecuritySettings

    netloc = urlparse(str(public_url)).netloc
    host = netloc.split(":")[0]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        # Exact entry covers the default-port case (Host: example.com), the
        # ":*" pattern covers an explicit port (Host: example.com:8443).
        allowed_hosts=[netloc, f"{host}:*", "127.0.0.1:*", "localhost:*", "[::1]:*"],
        allowed_origins=[
            f"https://{netloc}", f"https://{host}:*",
            "http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*",
        ],
    )


def _identity(actor_claim=None):
    """Who is calling, as the token says — or None if nothing says.

    The MCP SDK puts the verified token in a context variable for the
    duration of the request, which is the only place the tool functions
    can reach it from: FastMCP calls them with the arguments the client
    sent and nothing else.

    None is the honest answer for every transport that has no user behind
    it — stdio (authenticated by the OS), a static ``--token`` (a shared
    secret names nobody), and library use. The write path then leaves
    ``by`` alone, exactly as it always has.

    A configured ``actor_claim`` that the token does not carry raises
    rather than quietly falling back to ``sub``: the fallback would sign
    actions with a different kind of name than the graph was set up for,
    and only some of the time. A misconfiguration should fail on the
    first request, not on the first token that happens to be thin.
    """
    try:
        from mcp.server.auth.middleware.auth_context import get_access_token
    except ImportError:  # pragma: no cover - older SDKs carry no auth context
        return None
    token = get_access_token()
    if token is None:
        return None
    if not actor_claim:
        return getattr(token, "subject", None) or None
    value = (getattr(token, "claims", None) or {}).get(actor_claim)
    if value in (None, ""):
        raise ValueError(
            f"this token carries no {actor_claim!r} claim, so there is "
            f"nobody to sign an action as — check --actor-claim against "
            f"what your IdP actually issues"
        )
    return str(value)


def build_server(
    path: Union[str, Path], auth=None, public_url=None, stateless: bool = False,
    graph=None, actor_claim=None, workflow_state_dir=None, workflow_evidence_dir=None,
    workflow_executor=None,
):
    """The MCP server. ``auth`` is an (AuthSettings, TokenVerifier) pair from
    ``trikedb.oauth.build_auth`` — pass it to require OAuth 2.1 on HTTP
    transports, leave it None for stdio (which authenticates via the OS).

    ``public_url`` is the address clients actually reach this server at. The
    SDK's DNS-rebinding guard only trusts localhost by default, so a server
    behind a proxy or tunnel must declare its public hostname or every
    request arrives with an untrusted Host header and is refused with 421.

    ``actor_claim`` names the JWT claim to take the acting identity from
    (default: ``sub``). Under OAuth the actor is the token's, not the
    caller's to choose — see ``rules.signed_by`` — so ``by`` on a write
    is filled in from here and a borrowed one is refused.

    ``stateless`` drops session tracking: each request is served on its own
    transport, so clients need not echo the ``Mcp-Session-Id`` header back and
    any replica can answer any request. Required for clients that don't carry
    the session forward, and for running more than one replica behind a load
    balancer — a session lives in one process's memory, so a second replica
    would reject it. Nothing these tools do needs the session, so SSE
    resumability is the only thing given up.

    Note that the graph is opened once, here, and the tools share that one
    instance for the life of the server, but local-file changes are checked
    before each request. Two processes serving the same file each hold their own copy and
    will not see each other's writes."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "MCP support requires the mcp package - pip install 'trikedb[mcp]'"
        ) from exc

    # Only a local file has a mode to check. Path() on a URL yields a
    # nonsense relative path whose exists() is False, so this guard used to
    # be silently inert for every remote graph rather than skipped on purpose.
    if not is_remote(path):
        p = Path(path)
        if p.exists() and not p.stat().st_mode & 0o200:
            raise PermissionError(f"{path} is read-only; MCP server needs write access")
    db = graph if graph is not None else TrikeDB(path, autosave=True)
    from .agent_workflow import AgentWorkflow
    workflow_service = AgentWorkflow(db, workflow_state_dir, workflow_evidence_dir,
                                     executor=workflow_executor)

    from functools import wraps

    def caller():
        """The acting identity as a node in *this* graph, or None."""
        who = _identity(actor_claim)
        return rules.actor_of(db, who) if who else None

    def serialized(fn):
        """One call at a time, and each one knowing who made it.

        The actor is bound here rather than on the four write tools
        because this is the wrapper none of them can be written without.
        A guard you have to remember to apply is one that eventually
        gets left off a new tool, and the tool that forgets it is the
        hole. Under the lock, so the one shared instance never carries
        another caller's identity into this one's write.
        """
        @wraps(fn)
        def call(*args, **kwargs):
            with db._lock:
                persistence.reload_local_if_changed(db)
                db._actor = caller()
                try:
                    return fn(*args, **kwargs)
                finally:
                    db._actor = None
        return call
    settings, verifier = auth if auth else (None, None)

    #: Longest a single retry will sleep. The delay doubles up to here and
    #: then stops: uncapped, the tries that actually matter get pushed out to
    #: minutes, which is why raising the attempt count alone does not help.
    BACKOFF_CAP = 1.0

    def write(mutate, attempts: int = 14):
        """Apply one mutation, losing the race gracefully.

        With the graph on shared storage, another writer can land between our
        read and our save; the save then refuses rather than overwriting them.
        Every write tool is a single self-contained mutation, so recovery is
        just: take their version, do ours again on top. Without this the agent
        sees a storage error it has no way to act on.

        Retries back off with jitter. Contended writers all wake at the same
        moment otherwise, and collide again for the same reason they collided
        the first time.

        The budget is generous because a warehouse needs it to be. On S3 the
        contention is per object, so writers to different graphs never meet;
        a warehouse serialises DML per *table*, and one table holds many
        graphs, so they queue behind each other by design. Measured with ten
        concurrent writers on one row, eight attempts was exactly enough and
        sometimes one short — no margin at all. Capped backoff buys many more
        tries for less total waiting than doubling ever could.
        """
        import random
        import time

        for attempt in range(attempts):
            try:
                return mutate()
            except ConcurrentWriteError:
                if attempt == attempts - 1:
                    raise
                time.sleep(random.uniform(0, min(0.05 * 2**attempt, BACKOFF_CAP)))
                db.reload()  # their save won; re-apply ours on top of it

    # MCP servers can send host-level instructions during initialize, before
    # the model is offered any tools. The built-in baseline is first; graph-
    # managed global playbooks follow it. Workflow actions still have their
    # own task_id/read gates below; this distributes guidance for ordinary
    # graph tools such as search and sparql too.
    from .agent_workflow import _global_playbooks, _read_playbook_source

    global_playbook_instructions = []
    for playbook in _global_playbooks(db):
        if playbook["priority"] < 100:
            continue
        body, digest = _read_playbook_source(playbook, db.path)
        if digest != playbook["sha256"]:
            raise ValueError(
                f"global playbook {playbook['id']!r} changed while loading MCP instructions"
            )
        global_playbook_instructions.append(
            f"### Priority {playbook['priority']}: {playbook['label']} "
            f"({playbook['id']})\n{body}"
        )

    instructions = (
        f"Knowledge graph stored in {path}. Read with sparql/match/get_node, "
        "write with add_triple/set_node/import_source. Call ontology() before "
        "adding facts: predicates outside the declared ontology are rejected. "
        "For every new task, first call agent_workflow(action='prepare_task', query=...). "
        "Read every returned global_playbooks Markdown item, then call recommend with the task_id. "
        "Present the best matching workflow, why it fits, and its linked skills, playbooks, tools, steps, and checks to the user; wait for conversational approval before start. "
        "When global playbooks are declared, list/select/recommend/start require the task_id returned by prepare_task. "
        "Call agent_workflow(action='recommend', query=..., task_id=...) "
        "to match workflow-linked Markdown playbooks, select(query, task_id=...), or list(task_id=...); explicitly start "
        "a chosen workflow, then use next/complete/choose/skip/resume with its run_id until finished is true. "
        "For a ready step with linked skill nodes, call read_skill for each before complete. "
        "For a workflow with linked playbooks, call read_playbook for each before executing or completing steps. "
        "For implementation steps, run relevant automated tests and property-based tests when applicable; never claim an unrun check passed. Complete a step only after providing its declared outputs and gate evidence. Report each completed milestone and its evidence; if blocked, report unfinished steps instead of claiming completion. "
        "To get facts out of a document, call extraction_prompt(text) and "
        "follow what it returns, then preview_triples(rows) to see what they "
        "would do, then add_triples(rows). Put supporting detail (URLs, dates, "
        "a quote in prov) in attrs/props."
    )
    instructions = (
        "MANDATORY FIRST TASK GUIDANCE — read and apply this before selecting or calling any tool.\n\n"
        + _BUILTIN_GLOBAL_GUIDANCE
        + "\nTask-specific global playbooks configured by this graph follow the built-in baseline:\n\n"
        + ("\n\n".join(global_playbook_instructions)
           if global_playbook_instructions else "(none configured)\n")
        + "\n\n--- TrikeDB tool reference ---\n\n"
        + instructions
    )

    server = FastMCP(
        "trikedb",
        auth=settings,
        token_verifier=verifier,
        transport_security=_transport_security(public_url),
        stateless_http=stateless,
        instructions=instructions,
    )

    @serialized
    def _agent_workflow_sync(
        action: str, workflow_id: Optional[str] = None,
        run_id: Optional[str] = None, step_id: Optional[str] = None,
        artifacts: Optional[dict[str, str]] = None,
        evidence: Optional[list[dict[str, str]]] = None,
        query: Optional[str] = None, target_id: Optional[str] = None,
        reason: Optional[str] = None, skill_id: Optional[str] = None,
        inputs: Optional[dict] = None, playbook_id: Optional[str] = None,
        task_id: Optional[str] = None, mcp_server: Optional[str] = None,
        mcp_tool: Optional[str] = None,
    ) -> dict:
        """Run the serialized graph and ledger operation in a worker thread."""
        if is_remote(db.path):
            db.reload()  # read the current remote definition before advancing a run
        return workflow_service.handle(
            action, _identity(actor_claim) or "", workflow_id, run_id,
            step_id, artifacts, evidence, query, target_id, reason, skill_id, inputs,
            playbook_id, task_id, mcp_server, mcp_tool,
        )

    @server.tool()
    async def agent_workflow(
        action: str, workflow_id: Optional[str] = None,
        run_id: Optional[str] = None, step_id: Optional[str] = None,
        artifacts: Optional[dict[str, str]] = None,
        evidence: Optional[list[dict[str, str]]] = None,
        query: Optional[str] = None, target_id: Optional[str] = None,
        reason: Optional[str] = None, skill_id: Optional[str] = None,
        inputs: Optional[dict] = None, playbook_id: Optional[str] = None,
        task_id: Optional[str] = None, mcp_server: Optional[str] = None,
        mcp_tool: Optional[str] = None,
    ) -> dict:
        """Guide an agent through a declared workflow with optional trusted dispatch.

        Actions: prepare_task(query); list; select(query, task_id); recommend(query, task_id);
        start(workflow_id, task_id); next(run_id);
        execute_step(run_id, step_id, mcp_server, mcp_tool, inputs) through a trusted configured executor;
        complete(run_id, step_id, artifacts, evidence);
        choose(run_id, step_id, target_id, reason); skip(run_id, step_id, reason);
        read_skill(run_id, step_id, skill_id); read_playbook(run_id, playbook_id);
        resume(run_id); export_rdf(run_id) returns a PROV-O/P-Plan Turtle
        projection of the run without prompts, tool arguments, or artifact bodies.
        `ready` contains
        steps on active routes whose predecessors are settled. Evidence items
        are {gate, result: "pass", reference}; references are recorded claims
        unless the gate declares a supported verifier. Runs survive restarts
        in a private SQLite ledger separate from the ontology YAML.
        """
        import asyncio

        return await asyncio.to_thread(
            _agent_workflow_sync, action, workflow_id, run_id, step_id,
            artifacts, evidence, query, target_id, reason, skill_id, inputs,
            playbook_id, task_id, mcp_server, mcp_tool,
        )

    @server.tool()
    @serialized
    def sparql(query: str) -> Any:
        """Run SPARQL 1.1 against the graph. Prefix t: is pre-bound (write t:PROVIDES).

        SELECT returns rows, ASK returns a bool. Update forms (INSERT DATA,
        DELETE WHERE, ...) mutate the graph, persist to the YAML file, and
        return the net change in triple count."""
        return write(lambda: db.sparql(query))

    @server.tool()
    @serialized
    def search(query: str, k: int = 10, model: Optional[str] = None) -> list:
        """Semantic search: rank facts by meaning, not spelling.

        Use this for fuzzy questions ("認証まわりの注意点", "what feeds the
        cost dashboard?") where you don't know the exact node names to
        match or SPARQL over. Returns scored triples and nodes. Requires
        the [semantic] extra on the server side.

        `model` names a model2vec model to use instead of the default
        multilingual one — a Transformer encoder cannot be passed here,
        because the embedding path is deliberately torch-free."""
        return db.search(query, k=k, model=model)

    @server.tool()
    @serialized
    def find(question: str, where: Optional[dict] = None, k: int = 10,
             model: Optional[str] = None) -> list:
        """Hybrid retrieval: semantic recall + a hard structured filter.

        The one-call version of "search, then narrow": recall candidate
        nodes by meaning, then keep only those whose properties match
        `where` (e.g. {"type": "table", "pii": true}). Returns each match
        with its properties and outgoing facts — a ready-to-use payload.
        Prefer this over search when you can name the hard constraints.
        Requires the [semantic] extra on the server side. `model` overrides
        the embedding model, as on `search`."""
        return db.find(question, where=where, k=k, model=model)

    @server.tool()
    @serialized
    def match(
        s: Optional[str] = None, p: Optional[str] = None, o: Optional[str] = None
    ) -> list:
        """Pattern-match triples. Omitted terms are wildcards; '*' globs.

        Returns each triple with its attributes."""
        return [t.to_dict() for t in db.triples(s=s, p=p, o=o)]

    @server.tool()
    @serialized
    def add_triple(s: str, p: str, o: str, attrs: Optional[dict] = None) -> dict:
        """Add (or upsert) one fact. Rejected if p is outside the ontology.

        Same (s, p, o) merges attrs. Use attrs for provenance and detail:
        source URL, date, schedule, deprecated, note...

        For something that *happened* — you changed a table, ran a job,
        deprecated a feed — call `act` instead, so the node ends up in its
        new state and the record of the change cannot go missing."""
        return write(lambda: db.add(s, p, o, **(attrs or {})).to_dict())

    @server.tool()
    @serialized
    def act(s: str, p: str, o: str, state: Optional[str] = None,
            by: Optional[str] = None, at: Optional[str] = None,
            attrs: Optional[dict] = None) -> dict:
        """Record that you did something to node `s`, and move it to its new state.

        `o` is what happened in words, `state` the state it leaves `s` in,
        `by` who did it, `at` when (omit it and now is stamped). On a
        server that authenticates you, `by` is your own identity whether
        you pass it or not, and passing somebody else's is refused — so
        leave it out unless you are recording what a third party did on
        an unauthenticated transport. The event
        is appended, never merged: doing the same thing twice leaves two
        records. Use this whenever you change something the graph
        describes — reading back `get_node(s)` then shows the new state
        and `history(s)` shows how it got there."""
        return write(lambda: db.act(s, p, o, state=state, by=by, at=at,
                                    **(attrs or {})).to_dict())

    @server.tool()
    @serialized
    def history(name: str) -> dict:
        """What has happened to a node, newest first, and the state it is in now."""
        return {
            "name": name,
            "state": db.state(name),
            "events": [t.to_dict() for t in db.history(name)],
        }

    @server.tool()
    @serialized
    def remove_triples(
        s: Optional[str] = None, p: Optional[str] = None, o: Optional[str] = None
    ) -> int:
        """Remove all triples matching the pattern (at least one term required).

        Returns how many were removed."""
        if s is None and p is None and o is None:
            raise ValueError("refusing to remove everything: give at least one of s/p/o")
        return write(lambda: db.remove(s=s, p=p, o=o))

    @server.tool()
    @serialized
    def set_node(name: str, props: dict, replace: bool = False) -> dict:
        """Attach (merge) free-form properties onto a node.

        Conventional keys: type (color grouping), label, url, description.
        Properties are queryable in SPARQL, e.g. ?x t:type "table".
        Changing the type of a node that already has one is refused unless
        replace=true: two different things sharing a name would otherwise
        silently overwrite each other."""
        return write(lambda: db.set_node(name, replace=replace, **props))

    @server.tool()
    @serialized
    def get_node(name: str) -> dict:
        """Everything known about a node: properties plus its outgoing and incoming triples."""
        return {
            "name": name,
            # Without this an agent cannot tell "no node by that name" from
            # "a node with nothing attached", and both read as an answer.
            "exists": name in db.nodes(),
            "properties": db.node(name),
            "outgoing": [t.to_dict() for t in db.triples(s=name)],
            "incoming": [t.to_dict() for t in db.triples(o=name)],
        }

    @server.tool()
    @serialized
    def ontology() -> dict:
        """The allowed predicates. Empty means free-form.

        A predicate with `domain`/`range` is enforced, not documented: an
        edge written between the wrong node types is refused, so read this
        before writing rather than after being rejected."""
        return {
            p: ({"description": desc,
                 **({"description_ja": db.predicate_descriptions_ja[p]}
                    if p in db.predicate_descriptions_ja else {}),
                 **{k: list(v) for k, v in db.predicate_rules.get(p, {}).items()}}
                if p in db.predicate_rules or p in db.predicate_descriptions_ja else desc)
            for p, desc in db.ontology.items()
        }

    @server.tool()
    @serialized
    def stats() -> dict:
        """Graph summary: triple/node counts and triples per predicate."""
        return {
            "path": str(db.path),
            "triples": len(db),
            "nodes": len(db.nodes()),
            "predicates": {
                p: sum(1 for _ in db.triples(p=p)) for p in db.predicates()
            },
        }

    @server.tool()
    @serialized
    def extraction_prompt(text: str, relevant_to: Optional[str] = None) -> str:
        """Turn a document into the extraction task for *this* graph.

        Pass the document text; you get back the instructions to follow,
        carrying this graph's declared predicates (the only ones you may
        use) and the names of the entities it already holds (the spellings
        you must reuse). Follow them, then hand the rows you produce to
        `preview_triples` before writing anything.

        Use this instead of extracting from the document directly. Working
        from the graph's own vocabulary is what keeps a second predicate
        for the same relation, and a second node for the same company, out
        of the file — neither of which can be fully repaired afterwards.

        `relevant_to` (a sentence describing the document) narrows which
        existing entities are offered, for a graph too large to list;
        it needs the [semantic] extra."""
        return db.extract_prompt(text, relevant_to=relevant_to)

    @server.tool()
    @serialized
    def preview_triples(triples: list) -> list:
        """What these triples would do to the graph. Writes nothing.

        Takes rows as [{"s","p","o", ...attrs}] and returns one verdict
        each: `new`, `same` (already here), `update` (attributes would
        change), `conflict` (the predicate is declared functional and the
        subject already holds a different object) or `rejected` (the write
        would be refused, with the reason).

        Call this after any extraction, and before `add_triples`. A
        `conflict` is a question for the human, not something to resolve
        by picking one — the graph is saying the document disagrees with
        what it already records."""
        return db.preview(triples)

    @server.tool()
    @serialized
    def add_triples(triples: list) -> dict:
        """Add many facts at once, all or nothing.

        Takes the same rows as `preview_triples` — run that first. If any
        row is refused, none of them are written, so a rejected predicate
        cannot leave half an extraction in the file."""
        def apply():
            before = len(db)
            with db.batch():
                for row in triples:
                    d = dict(row)
                    db.add(d.pop("s"), d.pop("p"), d.pop("o"), **d)
            return {"added": len(db) - before, "total": len(db)}

        return write(apply)

    @server.tool()
    @serialized
    def import_source(file_path: str) -> int:
        """Merge triples from a CSV/TSV file, Markdown document (s/p/o tables), or another YAML graph.

        Deterministic parsing, ontology enforced. Returns how many triples were added."""
        return write(lambda: db.import_file(file_path))

    return server


def serve(path: Union[str, Path]) -> None:
    """Blocking entry point: serve the graph over stdio."""
    build_server(path).run()
