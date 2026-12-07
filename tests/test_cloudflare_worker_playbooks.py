"""Cloudflare Worker graph and playbook bundle contract tests."""

from __future__ import annotations

import importlib.util
import asyncio
import copy
import json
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
    guide = tmp_path / "playbooks" / "review" / "guide.md"
    guide.parent.mkdir(parents=True)
    guide.write_text("Synthetic guide text.", encoding="utf-8")
    (tmp_path / "unrelated.md").write_text("Must not ship.", encoding="utf-8")

    files = embed_graph.collect_files(tmp_path)

    assert files == {
        "app.yaml": (tmp_path / "app.yaml").read_text(encoding="utf-8"),
        "workspace.yaml": (tmp_path / "workspace.yaml").read_text(encoding="utf-8"),
        "playbooks/review/guide.md": "Synthetic guide text.",
    }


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
        "nodes:\n  local-skill:\n    type: skill\n    path: skills/review/SKILL.md\n",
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
        run_id, owner = self.parameters
        row = self.database.rows.get(run_id)
        if row is None or row["owner"] != owner:
            return None
        return {"record": row["record"], "version": row["version"]}

    async def run(self):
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
        start_message, graph, lambda message: None, ledger, "opaque-owner",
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
        graph, lambda message: None, ledger, "opaque-owner",
        tmp_path / "second-request",
    ))
    assert resume_rpc["result"]["structuredContent"]["run_id"] == run_id

    unavailable = asyncio.run(handle_async(
        start_message, graph, lambda message: None, None, "opaque-owner",
        tmp_path / "no-d1",
    ))
    assert unavailable["result"]["isError"] is True
    assert "WORKFLOW_RUNS D1 binding" in unavailable["result"]["content"][0]["text"]


class RequestIdentity:
    def __init__(self, headers, url="https://worker.example/mcp"):
        self.headers = headers
        self.url = url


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
