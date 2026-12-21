"""The task bootstrap delivers shared guidance before workflow selection."""

import asyncio
import json
from pathlib import Path

import pytest
from mcp.server.fastmcp.exceptions import ToolError


GRAPH = """
ontology:
  predicates:
    HAS_STEP: workflow to step
    HAS_PLAYBOOK: workflow to playbook
nodes:
  agent-baseline:
    type: playbook
    scope: global
    label: Shared agent baseline
    path: playbooks/agent-baseline.md
    priority: 100
  report-guide:
    type: playbook
    label: Report guide
    path: playbooks/report-guide.md
    priority: 10
workflows:
  prepare-report:
    label: Prepare a sample report
    summary: Review fictional source data and create a sample report.
    steps:
      - id: review-source
        label: Review the sample source
        agent:
          outputs: [review]
triples:
  - {s: prepare-report, p: HAS_PLAYBOOK, o: report-guide}
"""


def _call(server, action, **kwargs):
    result = asyncio.run(server.call_tool("agent_workflow", {"action": action, **kwargs}))
    blocks = result[0] if isinstance(result, tuple) else result
    return json.loads(blocks[0].text)


def _server(tmp_path):
    from trikedb.mcp_server import build_server

    graph = tmp_path / "graph.yaml"
    graph.write_text(GRAPH, encoding="utf-8")
    guides = tmp_path / "playbooks"
    guides.mkdir()
    (guides / "agent-baseline.md").write_text(
        "# Shared baseline\n\nRead the task, inspect sources, protect secrets, verify results.\n",
        encoding="utf-8",
    )
    (guides / "report-guide.md").write_text(
        "# Report guide\n\nUse only the fictional source material.\n",
        encoding="utf-8",
    )
    return build_server(graph, workflow_state_dir=tmp_path / "state"), graph


def test_prepare_task_delivers_global_playbook_before_workflow_start(tmp_path):
    server, _ = _server(tmp_path)

    prepared = _call(server, "prepare_task", query="Prepare a sample report")

    assert prepared["global_playbooks"][0]["id"] == "agent-baseline"
    assert "protect secrets" in prepared["global_playbooks"][0]["content"]
    assert prepared["global_playbooks"][0]["sha256"]
    assert prepared["task_id"]

    with pytest.raises(ToolError, match="prepare_task"):
        _call(server, "start", workflow_id="prepare-report")
    with pytest.raises(ToolError, match="select or list"):
        _call(server, "start", workflow_id="prepare-report", task_id=prepared["task_id"])
    recommended = _call(server, "recommend", query="Prepare a sample report",
                        task_id=prepared["task_id"])
    assert recommended["candidates"][0]["id"] == "prepare-report"

    started = _call(server, "start", workflow_id="prepare-report", task_id=prepared["task_id"])
    assert [item["id"] for item in started["playbooks"]] == [
        "agent-baseline", "report-guide",
    ]
    assert started["playbooks"][0]["scope"] == "global"
    assert started["playbooks"][0]["read"] is True
    assert started["playbooks"][1]["read"] is False
    advanced = _call(server, "next", run_id=started["run_id"])
    assert advanced["definition_changed"] is False
    (tmp_path / "playbooks" / "agent-baseline.md").write_text(
        "# Changed after run start\n", encoding="utf-8",
    )
    changed = _call(server, "next", run_id=started["run_id"])
    assert changed["definition_changed"] is True


def test_priority_100_global_playbook_is_sent_in_initialize_instructions(tmp_path):
    server, _ = _server(tmp_path)

    # MCP initialize instructions are delivered before the client can call
    # search, sparql, agent_workflow, or any other registered tool.
    assert "MANDATORY FIRST TASK GUIDANCE" in server.instructions
    assert "# Shared baseline" in server.instructions
    assert "priority 100" in server.instructions.lower()
    assert "before selecting or calling any tool" in server.instructions


def test_prepare_task_context_is_owner_scoped_single_use_and_does_not_store_prompt_or_markdown(
    tmp_path, monkeypatch,
):
    from trikedb import mcp_server

    monkeypatch.setattr(mcp_server, "_identity", lambda claim=None: "owner-a")
    server, _ = _server(tmp_path)
    task = "Prepare a sample report; synthetic confidential-looking prompt marker"
    prepared = _call(server, "prepare_task", query=task)

    monkeypatch.setattr(mcp_server, "_identity", lambda claim=None: "owner-b")
    with pytest.raises(ToolError, match="not found for this caller"):
        _call(server, "start", workflow_id="prepare-report", task_id=prepared["task_id"])

    monkeypatch.setattr(mcp_server, "_identity", lambda claim=None: "owner-a")
    _call(server, "recommend", query=task, task_id=prepared["task_id"])
    _call(server, "start", workflow_id="prepare-report", task_id=prepared["task_id"])
    with pytest.raises(ToolError, match="already started"):
        _call(server, "start", workflow_id="prepare-report", task_id=prepared["task_id"])

    ledger = next((tmp_path / "state").glob("*.sqlite3"))
    raw = ledger.read_bytes()
    assert b"synthetic confidential-looking prompt marker" not in raw
    assert b"protect secrets" not in raw
    assert b"Use only the fictional source material" not in raw


def test_prepare_task_requires_refresh_when_global_playbook_changes(tmp_path):
    server, graph = _server(tmp_path)
    prepared = _call(server, "prepare_task", query="Prepare a sample report")
    (tmp_path / "playbooks" / "agent-baseline.md").write_text(
        "# Updated shared baseline\n", encoding="utf-8",
    )

    with pytest.raises(ToolError, match="global playbook definition changed"):
        _call(server, "start", workflow_id="prepare-report", task_id=prepared["task_id"])

    assert graph.exists()


def test_global_playbooks_require_bootstrap_before_recommendation(tmp_path):
    server, _ = _server(tmp_path)
    with pytest.raises(ToolError, match="prepare_task"):
        _call(server, "recommend", query="Prepare a sample report")

    prepared = _call(server, "prepare_task", query="Prepare a sample report")
    recommended = _call(server, "recommend", query="Prepare a sample report",
                        task_id=prepared["task_id"])
    assert recommended["candidates"][0]["id"] == "prepare-report"


def test_list_after_prepare_task_returns_workflows_and_allows_start(tmp_path):
    server, _ = _server(tmp_path)
    prepared = _call(server, "prepare_task", query="Prepare a sample report")

    listed = _call(server, "list", task_id=prepared["task_id"])

    assert [item["id"] for item in listed["workflows"]] == ["prepare-report"]
    started = _call(server, "start", workflow_id="prepare-report",
                    task_id=prepared["task_id"])
    assert started["run_id"]
