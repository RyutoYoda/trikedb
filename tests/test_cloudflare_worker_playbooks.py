"""Cloudflare Worker graph and playbook bundle contract tests."""

from __future__ import annotations

import importlib.util
import asyncio
import copy
import json
import os
import shutil
import types
import sqlite3
import sys
from pathlib import Path

import pytest


WORKER_ROOT = Path(__file__).resolve().parents[1] / "mcp" / "cloudflare-worker"
SPEC = importlib.util.spec_from_file_location(
    "trikedb_worker_embed_graph", WORKER_ROOT / "tools" / "embed_graph.py"
)
embed_graph = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(embed_graph)
sys.path.insert(0, str(WORKER_ROOT / "src"))
from graph_assets import materialize_graph  # noqa: E402
from workflow_runtime import D1RunLedger, handle_agent_workflow  # noqa: E402
from workflow_rpc import handle_async, workflow_owner  # noqa: E402


def _graph(source: Path, playbook_path: str = "playbooks/review/guide.md") -> None:
    (source / "workspace.yaml").write_text(
        "graphs:\n  app: app.yaml\n", encoding="utf-8"
    )
    (source / "app.yaml").write_text(
        """ontology:
  predicates:
    HAS_PLAYBOOK: workflow to playbook
nodes:
  review-guide:
    type: playbook
    path: %s
workflows:
  review:
    label: Review
    steps:
      - id: inspect
        label: Inspect
        agent:
          outputs: [result]
triples:
  - {s: review, p: HAS_PLAYBOOK, o: review-guide}
""" % playbook_path,
        encoding="utf-8",
    )


def test_worker_bundle_includes_only_graph_yaml_and_linked_nested_playbooks(tmp_path):
    _graph(tmp_path)
    app = tmp_path / "app.yaml"
    text = app.read_text(encoding="utf-8")
    text = text.replace("nodes:\n", "nodes:\n  shared-policy:\n    type: playbook\n    scope: global\n    path: playbooks/shared.md\n  orphan-policy:\n    type: playbook\n    path: private/orphan.md\n")
    app.write_text(text, encoding="utf-8")
    guide = tmp_path / "playbooks" / "review" / "guide.md"
    guide.parent.mkdir(parents=True)
    guide.write_text("Synthetic guide text.", encoding="utf-8")
    (tmp_path / "playbooks" / "shared.md").write_text("Shared policy.", encoding="utf-8")
    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "orphan.md").write_text("Do not bundle.", encoding="utf-8")
    (tmp_path / "unrelated.md").write_text("Must not ship.", encoding="utf-8")

    files = embed_graph.collect_files(tmp_path)

    assert files == {
        "app.yaml": (tmp_path / "app.yaml").read_text(encoding="utf-8"),
        "workspace.yaml": (tmp_path / "workspace.yaml").read_text(encoding="utf-8"),
        "playbooks/review/guide.md": "Synthetic guide text.",
        "playbooks/shared.md": "Shared policy.",
    }


def test_worker_bundle_includes_canonical_read_playbook_links(tmp_path):
    _graph(tmp_path)
    graph = tmp_path / "app.yaml"
    graph.write_text(
        graph.read_text(encoding="utf-8").replace("HAS_PLAYBOOK", "READ_PLAYBOOK"),
        encoding="utf-8",
    )
    guide = tmp_path / "playbooks" / "review" / "guide.md"
    guide.parent.mkdir(parents=True)
    guide.write_text("Canonical guide.", encoding="utf-8")

    files = embed_graph.collect_files(tmp_path)

    assert files["playbooks/review/guide.md"] == "Canonical guide."


@pytest.mark.parametrize(
    "reference",
    ["../outside.md", "playbooks/../../outside.md", "/tmp/outside.md", "guide.txt"],
)
def test_worker_bundle_rejects_unsafe_or_non_markdown_playbook_paths(tmp_path, reference):
    _graph(tmp_path, reference)
    outside = tmp_path.parent / "outside.md"
    outside.write_text("Must never be bundled.", encoding="utf-8")

    with pytest.raises(ValueError, match="path"):
        embed_graph.collect_files(tmp_path)


def test_worker_bundle_rejects_missing_linked_playbook(tmp_path):
    _graph(tmp_path)

    with pytest.raises(ValueError, match="does not exist"):
        embed_graph.collect_files(tmp_path)


def test_worker_bundle_rejects_graph_yaml_symlink_outside_source(tmp_path):
    source = tmp_path / "graphs"
    source.mkdir()
    outside = tmp_path / "private.yaml"
    outside.write_text("nodes: {}\n", encoding="utf-8")
    (source / "graph.yaml").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink escapes"):
        embed_graph.collect_files(source)


def test_worker_bundle_includes_only_a_skill_with_a_local_markdown_path(tmp_path):
    _graph(tmp_path)
    guide = tmp_path / "playbooks" / "review" / "guide.md"
    guide.parent.mkdir(parents=True)
    guide.write_text("Synthetic guide.", encoding="utf-8")
    (tmp_path / "skills.yaml").write_text(
        "nodes:\n  local-skill:\n    type: skill\n    path: skills/review/SKILL.md\n"
        "triples:\n  - {s: inspect, p: USES, o: local-skill}\n",
        encoding="utf-8",
    )
    skill = tmp_path / "skills" / "review" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Synthetic skill.", encoding="utf-8")
    files = embed_graph.collect_files(tmp_path)
    assert files["skills/review/SKILL.md"] == "Synthetic skill."


def test_worker_materializes_nested_assets_for_the_in_memory_filesystem(tmp_path):
    materialize_graph(
        {"catalog.yaml": "nodes: {}\n", "playbooks/review/guide.md": "Read this."},
        tmp_path / "graph",
    )

    assert (tmp_path / "graph" / "catalog.yaml").read_text(encoding="utf-8") == "nodes: {}\n"
    assert (tmp_path / "graph" / "playbooks" / "review" / "guide.md").read_text(
        encoding="utf-8"
    ) == "Read this."


def test_worker_materializer_rejects_paths_outside_graph_directory(tmp_path):
    with pytest.raises(ValueError, match="asset path"):
        materialize_graph({"../outside.md": "Do not write."}, tmp_path / "graph")


class MemoryRunLedger:
    """D1-shaped run store for deterministic Worker runtime tests."""

    def __init__(self):
        self.rows = {}

    async def get(self, run_id, owner):
        row = self.rows.get(run_id)
        if row is None or row["record"]["owner"] != owner:
            raise ValueError("workflow run not found for this caller")
        return copy.deepcopy(row)

    async def create(self, record):
        if record["run_id"] in self.rows:
            raise ValueError("workflow run already exists")
        self.rows[record["run_id"]] = {"record": copy.deepcopy(record), "version": 1}

    async def compare_and_swap(self, record, expected_version):
        row = await self.get(record["run_id"], record["owner"])
        if row["version"] != expected_version:
            raise ValueError("workflow run changed concurrently; reload and retry")
        self.rows[record["run_id"]] = {
            "record": copy.deepcopy(record), "version": expected_version + 1,
        }


class FakeD1:
    """Small D1 binding fake that exercises the adapter's SQL and CAS."""

    def __init__(self):
        self.rows = {}
        self.task_rows = {}

    def prepare(self, sql):
        return FakeD1Statement(self, sql)


class FakeD1Statement:
    def __init__(self, database, sql):
        self.database = database
        self.sql = sql
        self.parameters = ()

    def bind(self, *parameters):
        self.parameters = parameters
        return self

    async def first(self):
        is_task = self.sql.startswith("SELECT record, version FROM workflow_task_contexts")
        key, owner = self.parameters
        row = (self.database.task_rows if is_task else self.database.rows).get(key)
        if row is None or row["owner"] != owner:
            return None
        return {"record": row["record"], "version": row["version"]}

    async def run(self):
        if self.sql.startswith("INSERT INTO workflow_task_contexts"):
            task_id, owner, record, updated_at = self.parameters
            if task_id in self.database.task_rows:
                return {"meta": {"changes": 0}}
            self.database.task_rows[task_id] = {
                "owner": owner, "record": record, "version": 1,
                "updated_at": updated_at,
            }
            return {"meta": {"changes": 1}}
        if self.sql.startswith("UPDATE workflow_task_contexts"):
            record, updated_at, task_id, owner, expected_version = self.parameters
            row = self.database.task_rows.get(task_id)
            if row is None or row["owner"] != owner or row["version"] != expected_version:
                return {"meta": {"changes": 0}}
            row.update(record=record, updated_at=updated_at, version=expected_version + 1)
            return {"meta": {"changes": 1}}
        if self.sql.startswith("INSERT INTO workflow_runs"):
            run_id, owner, record, updated_at = self.parameters
            if run_id in self.database.rows:
                return {"meta": {"changes": 0}}
            self.database.rows[run_id] = {
                "owner": owner, "record": record, "version": 1,
                "updated_at": updated_at,
            }
            return {"meta": {"changes": 1}}
        record, updated_at, run_id, owner, expected_version = self.parameters
        row = self.database.rows.get(run_id)
        if row is None or row["owner"] != owner or row["version"] != expected_version:
            return {"meta": {"changes": 0}}
        row.update(record=record, updated_at=updated_at, version=expected_version + 1)
        return {"meta": {"changes": 1}}


def _workflow_graph(tmp_path):
    source = tmp_path / "graph.yaml"
    source.write_text(
        """ontology:
  predicates:
    HAS_STEP: workflow to step
    HAS_PLAYBOOK: workflow to playbook
nodes:
  guide:
    type: playbook
    label: Fictional guide
    path: playbooks/guide.md
workflows:
  review:
    label: Review a fictional package
    summary: Read the linked guide before reviewing.
    steps:
      - id: inspect
        label: Inspect the sample
        agent:
          outputs: [answer]
triples:
  - {s: review, p: HAS_PLAYBOOK, o: guide}
""",
        encoding="utf-8",
    )
    playbook = tmp_path / "playbooks" / "guide.md"
    playbook.parent.mkdir()
    playbook.write_text("Synthetic code: CYPRESS-4831.", encoding="utf-8")
    from trikedb import TrikeDB

    return TrikeDB(source, read_only=True), playbook


def _global_workflow_graph(tmp_path):
    graph, _ = _workflow_graph(tmp_path)
    source = tmp_path / "graph.yaml"
    text = source.read_text(encoding="utf-8")
    text = text.replace(
        "  guide:\n    type: playbook\n",
        "  global-guide:\n    type: playbook\n    scope: global\n    priority: 100\n    path: playbooks/global.md\n  guide:\n    type: playbook\n",
    )
    source.write_text(text, encoding="utf-8")
    (tmp_path / "playbooks" / "global.md").write_text(
        "Synthetic global rule: inspect the sample first.", encoding="utf-8"
    )
    from trikedb import TrikeDB

    return TrikeDB(source, read_only=True)


def test_worker_global_playbook_is_delivered_and_gates_workflow_selection_and_start(tmp_path):
    graph = _global_workflow_graph(tmp_path)
    binding = FakeD1()
    ledger = D1RunLedger(binding)
    owner = "synthetic-owner-hash"
    request_root = tmp_path / "request-state"

    prepared = asyncio.run(handle_agent_workflow(
        graph, ledger,
        {"action": "prepare_task", "query": "Review the fictional package"},
        owner, state_root=request_root,
    ))
    task_id = prepared["task_id"]
    assert task_id
    assert prepared["global_playbooks"][0]["content"] == (
        "Synthetic global rule: inspect the sample first."
    )
    persisted = json.dumps(binding.task_rows)
    assert "Synthetic global rule" not in persisted
    assert "Review the fictional package" not in persisted

    with pytest.raises(ValueError, match="prepare_task before recommend"):
        asyncio.run(handle_agent_workflow(
            graph, ledger, {"action": "recommend", "query": "Review"}, owner,
            state_root=request_root,
        ))

    candidates = asyncio.run(handle_agent_workflow(
        graph, ledger,
        {"action": "recommend", "query": "Review", "task_id": task_id},
        owner, state_root=request_root,
    ))["candidates"]
    assert [candidate["id"] for candidate in candidates] == ["review"]

    started = asyncio.run(handle_agent_workflow(
        graph, ledger,
        {"action": "start", "workflow_id": "review", "task_id": task_id},
        owner, state_root=request_root,
    ))
    assert started["playbooks"][0]["id"] == "global-guide"
    assert started["playbooks"][0]["read"] is True
    with pytest.raises(ValueError, match="already started"):
        asyncio.run(handle_agent_workflow(
            graph, ledger,
            {"action": "start", "workflow_id": "review", "task_id": task_id},
            owner, state_root=request_root,
        ))
    with pytest.raises(ValueError, match="not found for this caller"):
        asyncio.run(handle_agent_workflow(
            graph, ledger,
            {"action": "recommend", "query": "Review", "task_id": task_id},
            "other-owner", state_root=request_root,
        ))


def test_worker_global_playbook_requires_d1_for_prepare_task(tmp_path):
    graph = _global_workflow_graph(tmp_path)
    with pytest.raises(ValueError, match="global playbook.*D1 binding"):
        asyncio.run(handle_agent_workflow(
            graph, None, {"action": "prepare_task", "query": "Review"},
            "synthetic-owner", state_root=tmp_path / "request-state",
        ))


def test_worker_workflow_keeps_read_gate_across_d1_backed_requests(tmp_path):
    graph, playbook = _workflow_graph(tmp_path)
    binding = FakeD1()
    ledger = D1RunLedger(binding)
    owner = "synthetic-owner-hash"

    started = asyncio.run(handle_agent_workflow(
        graph, ledger, {"action": "start", "workflow_id": "review"}, owner,
        state_root=tmp_path / "request-state",
    ))
    run_id = started["run_id"]
    with pytest.raises(ValueError, match="read required playbook"):
        asyncio.run(handle_agent_workflow(
            graph, ledger,
            {"action": "complete", "run_id": run_id, "step_id": "inspect",
             "artifacts": {"answer": "sample"}, "evidence": []},
            owner, state_root=tmp_path / "request-state",
        ))

    delivered = asyncio.run(handle_agent_workflow(
        graph, ledger,
        {"action": "read_playbook", "run_id": run_id, "playbook_id": "guide"},
        owner, state_root=tmp_path / "request-state",
    ))
    assert delivered["content"] == playbook.read_text(encoding="utf-8")
    assert "CYPRESS-4831" not in json.dumps(binding.rows)

    resumed = asyncio.run(handle_agent_workflow(
        graph, ledger, {"action": "resume", "run_id": run_id}, owner,
        state_root=tmp_path / "another-request-state",
    ))
    assert resumed["playbooks"][0]["read"] is True
    completed = asyncio.run(handle_agent_workflow(
        graph, ledger,
        {"action": "complete", "run_id": run_id, "step_id": "inspect",
         "artifacts": {"answer": "synthetic review"}, "evidence": []},
        owner, state_root=tmp_path / "third-request-state",
    ))
    assert completed["finished"] is True


def test_d1_run_ledger_rejects_stale_updates_and_hides_runs_from_other_owners(tmp_path):
    graph, _ = _workflow_graph(tmp_path)
    binding = FakeD1()
    ledger = D1RunLedger(binding)
    owner = "synthetic-owner-hash"
    started = asyncio.run(handle_agent_workflow(
        graph, ledger, {"action": "start", "workflow_id": "review"}, owner,
        state_root=tmp_path / "request-state",
    ))
    initial = asyncio.run(ledger.get(started["run_id"], owner))
    with pytest.raises(ValueError, match="not found for this caller"):
        asyncio.run(ledger.get(started["run_id"], "different-owner"))

    snapshot = initial["record"]
    snapshot["updated_at"] = "synthetic-update"
    asyncio.run(ledger.compare_and_swap(snapshot, initial["version"]))
    with pytest.raises(ValueError, match="changed concurrently"):
        asyncio.run(ledger.compare_and_swap(snapshot, initial["version"]))


def test_worker_workflow_refuses_external_execution_and_enforces_owner_scope(tmp_path):
    graph, _ = _workflow_graph(tmp_path)
    ledger = MemoryRunLedger()
    started = asyncio.run(handle_agent_workflow(
        graph, ledger, {"action": "start", "workflow_id": "review"}, "owner-a",
        state_root=tmp_path / "request-state",
    ))

    with pytest.raises(ValueError, match="not found for this caller"):
        asyncio.run(handle_agent_workflow(
            graph, ledger, {"action": "resume", "run_id": started["run_id"]}, "owner-b",
            state_root=tmp_path / "request-state",
        ))
    with pytest.raises(ValueError, match="does not execute external tools"):
        asyncio.run(handle_agent_workflow(
            graph, ledger,
            {"action": "execute_step", "run_id": started["run_id"], "step_id": "inspect"},
            "owner-a", state_root=tmp_path / "request-state",
        ))


def test_json_rpc_dispatch_exposes_d1_backed_agent_workflow(tmp_path):
    graph, _ = _workflow_graph(tmp_path)
    ledger = D1RunLedger(FakeD1())
    start_message = {
        "jsonrpc": "2.0", "id": 11, "method": "tools/call",
        "params": {"name": "agent_workflow", "arguments": {
            "action": "start", "workflow_id": "review",
        }},
    }
    started_rpc = asyncio.run(handle_async(
        start_message, graph, lambda message, version: None, ledger, "opaque-owner",
        tmp_path / "first-request",
    ))
    assert started_rpc["id"] == 11
    started = started_rpc["result"]["structuredContent"]
    run_id = started["run_id"]

    resume_rpc = asyncio.run(handle_async(
        {"jsonrpc": "2.0", "id": 12, "method": "tools/call",
         "params": {"name": "agent_workflow", "arguments": {
             "action": "resume", "run_id": run_id,
         }}},
        graph, lambda message, version: None, ledger, "opaque-owner",
        tmp_path / "second-request",
    ))
    assert resume_rpc["result"]["structuredContent"]["run_id"] == run_id

    unavailable = asyncio.run(handle_async(
        start_message, graph, lambda message, version: None, None, "opaque-owner",
        tmp_path / "no-d1",
    ))
    assert unavailable["result"]["isError"] is True
    assert "WORKFLOW_RUNS D1 binding" in unavailable["result"]["content"][0]["text"]


class RequestIdentity:
    def __init__(self, headers, url="https://worker.example/mcp"):
        self.headers = headers
        self.url = url


class MCPHttpRequest(RequestIdentity):
    method = "POST"

    def __init__(self, message, headers):
        super().__init__(CaseInsensitiveHeaders(headers))
        self._body = json.dumps(message)

    async def text(self):
        return self._body


class CaseInsensitiveHeaders(dict):
    def get(self, key, default=None):
        key = key.lower()
        return next((value for name, value in self.items()
                     if name.lower() == key), default)


def _modern_request(method, params=None, rpc_id=1):
    params = dict(params or {})
    params["_meta"] = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "test-client", "version": "1"},
    }
    return {"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params}


def _modern_headers(method, name=None):
    headers = {
        "Content-Type": "application/json",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
    }
    if name is not None:
        headers["Mcp-Name"] = name
    return headers


def test_worker_serves_modern_mcp_discovery_and_cacheable_tools_list(tmp_path):
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, _ = _load_entry_module(tmp_path, files)
    worker = entry.Default(env=types.SimpleNamespace(DEV_OPEN="1"))

    discover = _modern_request("server/discover")
    response = asyncio.run(worker.fetch(MCPHttpRequest(
        discover, _modern_headers("server/discover")
    )))
    assert response.status == 200, response.body
    result = json.loads(response.body)["result"]
    assert response.status == 200
    assert result["resultType"] == "complete"
    assert "2026-07-28" in result["supportedVersions"]
    assert result["capabilities"] == {"tools": {}}
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["version"] == entry.TRIKEDB_VERSION

    tool_list = _modern_request("tools/list", rpc_id=2)
    response = asyncio.run(worker.fetch(MCPHttpRequest(
        tool_list, _modern_headers("tools/list")
    )))
    result = json.loads(response.body)["result"]
    assert response.status == 200
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 60_000
    assert result["cacheScope"] == "private"
    assert any(tool["name"] == "agent_workflow" for tool in result["tools"])


def test_worker_validates_modern_mcp_request_headers_and_protocol_versions(tmp_path):
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, _ = _load_entry_module(tmp_path, files)
    worker = entry.Default(env=types.SimpleNamespace(DEV_OPEN="1"))
    message = _modern_request("tools/list")

    mismatch = _modern_headers("tools/call", "stats")
    response = asyncio.run(worker.fetch(MCPHttpRequest(message, mismatch)))
    assert response.status == 400
    assert json.loads(response.body)["error"]["code"] == -32020

    missing_header = _modern_headers("tools/list")
    del missing_header["MCP-Protocol-Version"]
    response = asyncio.run(worker.fetch(MCPHttpRequest(message, missing_header)))
    assert response.status == 400
    assert json.loads(response.body)["error"]["code"] == -32020

    unsupported = _modern_headers("tools/list")
    unsupported["MCP-Protocol-Version"] = "2099-01-01"
    response = asyncio.run(worker.fetch(MCPHttpRequest(message, unsupported)))
    error = json.loads(response.body)["error"]
    assert response.status == 400
    assert error["code"] == -32022
    assert "2026-07-28" in error["data"]["supported"]
    assert error["data"]["requested"] == "2099-01-01"


def test_worker_modern_tool_call_result_and_method_not_found_status(tmp_path):
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, _ = _load_entry_module(tmp_path, files)
    worker = entry.Default(env=types.SimpleNamespace(DEV_OPEN="1"))

    call = _modern_request("tools/call", {"name": "stats", "arguments": {}}, rpc_id=3)
    response = asyncio.run(worker.fetch(MCPHttpRequest(
        call, _modern_headers("tools/call", "stats")
    )))
    result = json.loads(response.body)["result"]
    assert response.status == 200
    assert result["resultType"] == "complete"
    assert isinstance(result["structuredContent"], dict)
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "trikedb"

    workflow_call = _modern_request(
        "tools/call", {"name": "agent_workflow", "arguments": {"action": "list"}},
        rpc_id=31,
    )
    response = asyncio.run(worker.fetch(MCPHttpRequest(
        workflow_call, _modern_headers("tools/call", "agent_workflow")
    )))
    workflow_result = json.loads(response.body)["result"]
    assert response.status == 200
    assert workflow_result["resultType"] == "complete"
    assert isinstance(workflow_result["structuredContent"], dict)

    unknown = _modern_request("resources/list", rpc_id=4)
    response = asyncio.run(worker.fetch(MCPHttpRequest(
        unknown, _modern_headers("resources/list")
    )))
    assert response.status == 404
    assert json.loads(response.body)["error"]["code"] == -32601


def test_worker_keeps_legacy_initialize_compatibility_over_http(tmp_path):
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, _ = _load_entry_module(tmp_path, files)
    worker = entry.Default(env=types.SimpleNamespace(DEV_OPEN="1"))
    request = {"jsonrpc": "2.0", "id": 5, "method": "initialize",
               "params": {"protocolVersion": "2025-11-25"}}
    headers = {"Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-11-25"}
    response = asyncio.run(worker.fetch(MCPHttpRequest(request, headers)))
    result = json.loads(response.body)["result"]
    assert response.status == 200
    assert result["protocolVersion"] == "2025-11-25"
    assert "resultType" not in result
    assert result["serverInfo"]["version"] == entry.TRIKEDB_VERSION


def test_worker_ledger_identity_is_hashed_and_dev_open_is_shared():
    access_a = workflow_owner(RequestIdentity({
        "cf-access-authenticated-user-email": "Alice@example.invalid",
    }), identity_secret="synthetic-hmac-key")
    access_b = workflow_owner(RequestIdentity({
        "cf-access-authenticated-user-email": "alice@EXAMPLE.invalid",
    }), identity_secret="synthetic-hmac-key")
    assert access_a == access_b
    assert "alice" not in access_a
    assert workflow_owner(RequestIdentity({"authorization": "Bearer secret"})) != "secret"
    with pytest.raises(ValueError, match="WORKFLOW_ID_SECRET"):
        workflow_owner(RequestIdentity({
            "cf-access-authenticated-user-email": "alice@example.invalid",
        }))
    assert workflow_owner(RequestIdentity({
        "cf-access-authenticated-user-email": "spoofed@example.invalid",
    }), dev_open=True) == workflow_owner(RequestIdentity({}), dev_open=True)


def test_d1_migration_creates_the_run_ledger_schema(tmp_path):
    database = sqlite3.connect(tmp_path / "worker.sqlite3")
    migration = WORKER_ROOT / "migrations" / "0001_agent_workflow_runs.sql"
    database.executescript(migration.read_text(encoding="utf-8"))
    columns = {row[1] for row in database.execute("PRAGMA table_info(workflow_runs)")}
    indexes = {row[1] for row in database.execute("PRAGMA index_list(workflow_runs)")}
    assert columns == {"run_id", "owner", "version", "record", "updated_at"}
    assert "workflow_runs_owner_updated" in indexes

    task_migration = WORKER_ROOT / "migrations" / "0002_agent_task_contexts.sql"
    database.executescript(task_migration.read_text(encoding="utf-8"))
    task_columns = {
        row[1] for row in database.execute("PRAGMA table_info(workflow_task_contexts)")
    }
    task_indexes = {
        row[1] for row in database.execute("PRAGMA index_list(workflow_task_contexts)")
    }
    assert task_columns == {"task_id", "owner", "version", "record", "updated_at"}
    assert "workflow_task_contexts_owner_updated" in task_indexes


def _bundle_files(playbook_body: str = "Synthetic guide: CYPRESS-4831.") -> dict:
    """The embedded strings a deployed Worker carries, graph plus playbook."""
    return {
        "app.yaml": """ontology:
  predicates:
    HAS_PLAYBOOK: workflow to playbook
nodes:
  guide:
    type: playbook
    label: Fictional guide
    path: playbooks/guide.md
workflows:
  review:
    label: Review a fictional package
    steps:
      - id: inspect
        label: Inspect the sample
        agent:
          outputs: [answer]
triples:
  - {s: review, p: HAS_PLAYBOOK, o: guide}
""",
        "playbooks/guide.md": playbook_body,
    }


def test_worker_reads_a_playbook_after_the_in_memory_filesystem_is_lost(tmp_path):
    """A playbook must survive the gap between import time and a request.

    The Worker writes its bundle into Pyodide's in-memory filesystem when
    the module is imported, and the runtime snapshots linear memory -- not
    that filesystem. The parsed graph is an object by then and comes back;
    the files it was parsed from do not. Queries stay fine, so nothing
    looks wrong until a workflow call reads a playbook from disk and is
    told the playbook is missing while the bundle still holds it.

    Every other test here builds the graph on a tmp_path that nobody takes
    away, so none of them can see this.
    """
    from trikedb import TrikeDB

    graph_dir = tmp_path / "graph"
    files = _bundle_files()
    materialize_graph(files, graph_dir)
    graph = TrikeDB(graph_dir / "app.yaml", read_only=True)

    ledger = D1RunLedger(FakeD1())
    owner = "synthetic-owner-hash"
    started = asyncio.run(handle_agent_workflow(
        graph, ledger, {"action": "start", "workflow_id": "review"}, owner,
        state_root=tmp_path / "request-state",
    ))
    run_id = started["run_id"]

    # The snapshot restores the graph object but not the files behind it.
    shutil.rmtree(graph_dir)
    assert len(graph) > 0, "the parsed graph should outlive its files"
    with pytest.raises(ValueError, match="missing or too large"):
        asyncio.run(handle_agent_workflow(
            graph, ledger,
            {"action": "read_playbook", "run_id": run_id, "playbook_id": "guide"},
            owner, state_root=tmp_path / "second-request-state",
        ))

    # What entry.py's _ensure_assets() does at the top of every request.
    materialize_graph(files, graph_dir)
    delivered = asyncio.run(handle_agent_workflow(
        graph, ledger,
        {"action": "read_playbook", "run_id": run_id, "playbook_id": "guide"},
        owner, state_root=tmp_path / "third-request-state",
    ))
    assert delivered["content"] == files["playbooks/guide.md"]


def _load_entry_module(tmp_path, files):
    """Import the Worker entry module against a temporary filesystem.

    entry.py cannot be imported as-is from a test: it expects the Workers
    SDK, and it materializes its bundle into GRAPH_DIR at import time,
    which in production is the absolute path /graph. Stub the SDK, hand it
    a bundle, and point GRAPH_DIR somewhere writable.
    """
    workers = types.ModuleType("workers")

    class _Response:
        def __init__(self, body="", status=200, headers=None):
            self.body, self.status, self.headers = body, status, headers

    class _WorkerEntrypoint:
        def __init__(self, *args, **kwargs):
            self.env = kwargs.get("env")

    workers.Response = _Response
    workers.WorkerEntrypoint = _WorkerEntrypoint

    graphdata = types.ModuleType("graphdata")
    graphdata.FILES = files

    graph_dir = tmp_path / "graph"
    saved = {k: sys.modules.get(k) for k in ("workers", "graphdata", "entry")}
    sys.modules["workers"] = workers
    sys.modules["graphdata"] = graphdata
    os.environ["TRIKEDB_WORKER_GRAPH_DIR"] = str(graph_dir)
    try:
        spec = importlib.util.spec_from_file_location(
            "trikedb_worker_entry", WORKER_ROOT / "src" / "entry.py"
        )
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module, graph_dir
    finally:
        os.environ.pop("TRIKEDB_WORKER_GRAPH_DIR", None)
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


def test_worker_entry_restores_bundle_assets_lost_with_the_snapshot(tmp_path):
    """_ensure_assets() must put the files back before a request reads them."""
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, graph_dir = _load_entry_module(tmp_path, files)

    assert (graph_dir / "playbooks" / "guide.md").is_file()
    shutil.rmtree(graph_dir)
    assert not graph_dir.exists()

    entry._ensure_assets()

    assert (graph_dir / "workspace.yaml").is_file()
    assert (graph_dir / "playbooks" / "guide.md").read_text(
        encoding="utf-8") == files["playbooks/guide.md"]


def test_worker_entry_refuses_a_graph_file_that_is_not_in_the_bundle(tmp_path):
    """A name that misses the bundle must not deploy as an empty graph."""
    files = _bundle_files()
    files["some-other-name.yaml"] = files.pop("app.yaml")
    with pytest.raises(RuntimeError, match="not in the bundle"):
        _load_entry_module(tmp_path, files)


def test_worker_mcp_schema_and_instructions_expose_global_task_bootstrap(tmp_path):
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, _ = _load_entry_module(tmp_path, files)
    tool = next(tool for tool in entry.TOOLS if tool["name"] == "agent_workflow")

    assert "prepare_task" in tool["inputSchema"]["properties"]["action"]["enum"]
    assert "task_id" in tool["inputSchema"]["properties"]
    initialize = entry.handle({
        "jsonrpc": "2.0", "id": 99, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18"},
    })
    unsupported = entry.handle({
        "jsonrpc": "2.0", "id": 100, "method": "initialize",
        "params": {"protocolVersion": "future-version"},
    })
    assert initialize["result"]["protocolVersion"] == "2025-06-18"
    assert unsupported["result"]["protocolVersion"] == "2025-11-25"
    instructions = initialize["result"]["instructions"]
    assert instructions.startswith("MANDATORY FIRST TASK GUIDANCE")
    assert "Treat graph facts as declared context" in instructions
    assert "prepare_task" in instructions
    assert "same task_id" in instructions

    discovery = entry.handle({
        "jsonrpc": "2.0", "id": 101, "method": "server/discover",
    }, protocol_version="2026-07-28")
    assert discovery["result"]["instructions"].startswith("MANDATORY FIRST TASK GUIDANCE")


def test_worker_origin_policy_and_tool_response_version_shape(tmp_path):
    files = _bundle_files()
    files["workspace.yaml"] = files.pop("app.yaml")
    entry, _ = _load_entry_module(tmp_path, files)

    assert entry._origin_allowed(RequestIdentity({"Origin": "https://worker.example"}))
    assert not entry._origin_allowed(RequestIdentity({"Origin": "https://evil.example"}))
    assert entry._origin_allowed(
        RequestIdentity({"Origin": "https://client.example"}),
        "https://client.example",
    )
    assert not entry._origin_allowed(
        RequestIdentity({"Origin": "https://client.example/path"}),
        "https://client.example",
    )

    old_result = entry.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "stats", "arguments": {}},
    }, "2025-03-26")
    current_result = entry.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "stats", "arguments": {}},
    }, "2025-11-25")
    assert "structuredContent" not in old_result["result"]
    assert "structuredContent" in current_result["result"]


@pytest.mark.parametrize("gated, wire_format", [
    (False, "object"), (True, "object"),
    (False, "array"), (True, "array"), (False, "omitted"),
])
def test_worker_mcp_evidence_object_wrapper_preserves_gate_validation(tmp_path, gated, wire_format):
    """Object-only MCP clients can submit evidence without weakening checks."""
    from jsonschema import validate

    files = _bundle_files()
    graph_yaml = files.pop("app.yaml")
    if gated:
        graph_yaml = graph_yaml.replace(
            "          outputs: [answer]",
            "          outputs: [answer]\n"
            "          gates:\n"
            "            - {id: tests, kind: test, description: Run tests}",
        )
    files["workspace.yaml"] = graph_yaml
    entry, _ = _load_entry_module(tmp_path, files)
    worker = entry.Default(env=types.SimpleNamespace(DEV_OPEN="1", WORKFLOW_RUNS=FakeD1()))

    def rpc(method, params=None):
        name = (params or {}).get("name")
        response = asyncio.run(worker.fetch(MCPHttpRequest(
            _modern_request(method, params), _modern_headers(method, name),
        )))
        assert response.status == 200, response.body
        return json.loads(response.body)["result"]

    schema = next(tool["inputSchema"] for tool in rpc("tools/list")["tools"]
                  if tool["name"] == "agent_workflow")

    def call(action, **kwargs):
        return rpc("tools/call", {"name": "agent_workflow",
                                 "arguments": {"action": action, **kwargs}})

    started = call("start", workflow_id="review")["structuredContent"]
    run_id = started["run_id"]
    call("read_playbook", run_id=run_id, playbook_id="guide")
    args = {"action": "complete", "run_id": run_id, "step_id": "inspect",
            "artifacts": {"answer": "synthetic report"}}
    evidence = [{"gate": "tests", "result": "pass", "reference": "example://tests"}] if gated else []
    valid = {"results": evidence}
    # Both wire formats are advertised by tools/list.
    validate({**args, "evidence": valid}, schema)
    validate({**args, "evidence": evidence}, schema)
    bad = [{"results": {}}, {"results": [], "unexpected": True}, {"wrong": []}, False, ""]
    if gated:
        bad += [{}, {"results": []}, {"results": [dict(evidence[0], result="fail")]},
                {"results": evidence * 2}, {"results": [dict(evidence[0], gate="unknown")]}]
    for item in bad:
        result = call("complete", run_id=run_id, step_id="inspect",
                      artifacts=args["artifacts"], evidence=item)
        assert result["isError"] is True
        assert not call("resume", run_id=run_id)["structuredContent"]["completed"]
    if gated:
        assert call("complete", run_id=run_id, step_id="inspect",
                    artifacts=args["artifacts"])["isError"] is True
    wire_args = ({"evidence": valid} if wire_format == "object" else
                 {"evidence": evidence} if wire_format == "array" else {})
    result = call("complete", run_id=run_id, step_id="inspect",
                  artifacts=args["artifacts"], **wire_args)["structuredContent"]
    assert result["finished"]
    assert result["completed"]["inspect"]["evidence"] == evidence
    assert call("resume", run_id=run_id)["structuredContent"]["finished"]
