"""Run the shared TrikeDB workflow engine with a D1-backed Worker ledger."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from trikedb.agent_workflow import AgentWorkflow


def _field(value, name):
    """Read a field from either a Python mapping or a Pyodide JS proxy."""
    try:
        return value[name]
    except (KeyError, TypeError, AttributeError):
        return getattr(value, name)


def _changes(result) -> int:
    return int(_field(_field(result, "meta"), "changes"))


class D1RunLedger:
    """Minimal D1 adapter with owner checks and optimistic concurrency."""

    def __init__(self, binding):
        self.binding = binding

    async def get(self, run_id: str, owner: str) -> dict:
        row = await self.binding.prepare(
            "SELECT record, version FROM workflow_runs WHERE run_id = ? AND owner = ?"
        ).bind(run_id, owner).first()
        if row is None:
            raise ValueError("workflow run not found for this caller")
        raw_record = _field(row, "record")
        record = json.loads(raw_record if isinstance(raw_record, str) else str(raw_record))
        return {"record": record, "version": int(_field(row, "version"))}

    async def create(self, record: dict) -> None:
        result = await self.binding.prepare(
            "INSERT INTO workflow_runs (run_id, owner, version, record, updated_at) "
            "VALUES (?, ?, 1, ?, ?)"
        ).bind(record["run_id"], record["owner"],
               json.dumps(record, ensure_ascii=False, separators=(",", ":")),
               record["updated_at"]).run()
        if _changes(result) != 1:
            raise ValueError("workflow run could not be created")

    async def compare_and_swap(self, record: dict, expected_version: int) -> None:
        result = await self.binding.prepare(
            "UPDATE workflow_runs SET record = ?, updated_at = ?, version = version + 1 "
            "WHERE run_id = ? AND owner = ? AND version = ?"
        ).bind(json.dumps(record, ensure_ascii=False, separators=(",", ":")),
               record["updated_at"], record["run_id"], record["owner"],
               expected_version).run()
        if _changes(result) != 1:
            raise ValueError("workflow run changed concurrently; reload and retry")


_READ_ONLY_ACTIONS = {"list", "select", "recommend"}
_MUTATING_ACTIONS = {"read_skill", "read_playbook", "complete", "choose", "skip"}


def _invoke(graph, args: dict, owner: str, state_root: Path | str,
            snapshot: dict | None = None) -> tuple[dict, dict | None]:
    """Reuse TrikeDB's workflow rules in a throwaway per-request SQLite ledger."""
    root = Path(state_root) if state_root else Path(tempfile.gettempdir())
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trikedb-run-", dir=root) as request_dir:
        workflow = AgentWorkflow(graph, state_dir=request_dir)
        if snapshot is not None:
            workflow.store.restore(snapshot)
        action = args.get("action")
        result = workflow.handle(
            action, owner,
            workflow_id=args.get("workflow_id"), run_id=args.get("run_id"),
            step_id=args.get("step_id"), artifacts=args.get("artifacts"),
            evidence=args.get("evidence"), query=args.get("query"),
            target_id=args.get("target_id"), reason=args.get("reason"),
            skill_id=args.get("skill_id"), inputs=args.get("inputs"),
            playbook_id=args.get("playbook_id"),
        )
        if action in {"start", "next", "resume"}:
            for step in result.get("ready", []):
                for skill in step.get("skills", []):
                    if not skill.get("path"):
                        raise ValueError(
                            "this Worker can only deliver bundled local skills; "
                            "remote URL skills need a local runtime"
                        )
        run_id = result.get("run_id")
        updated = workflow.store.snapshot(run_id, owner) if run_id else None
        return result, updated


async def handle_agent_workflow(graph, ledger, args: dict, owner: str,
                                state_root: Path | str | None = None) -> dict:
    """Apply one workflow action and persist state changes using D1 semantics."""
    action = args.get("action")
    if action in _READ_ONLY_ACTIONS:
        return _invoke(graph, args, owner, state_root)[0]
    if action == "execute_step":
        raise ValueError("this read-only Worker does not execute external tools")
    if ledger is None:
        raise ValueError(
            "agent_workflow run state requires a WORKFLOW_RUNS D1 binding; "
            "see mcp/cloudflare-worker/README.md"
        )
    if action == "start":
        result, snapshot = _invoke(graph, args, owner, state_root)
        await ledger.create(snapshot)
        return result

    run_id = args.get("run_id")
    if not run_id:
        raise ValueError(f"{action} requires run_id")
    stored = await ledger.get(run_id, owner)
    result, snapshot = _invoke(graph, args, owner, state_root, stored["record"])
    if action in _MUTATING_ACTIONS:
        await ledger.compare_and_swap(snapshot, stored["version"])
    return result
