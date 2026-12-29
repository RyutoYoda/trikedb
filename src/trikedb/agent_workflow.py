"""Agent workflow planning and a separate, durable execution ledger.

Workflow definitions remain ordinary TrikeDB nodes and edges. Runs are kept
out of the canonical graph, so a work session never becomes an ontology edit.
"""

from __future__ import annotations

import hashlib
import base64
import binascii
import json
import os
import re
import secrets
import sqlite3
import subprocess
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

import yaml

from .workflows import _validate_workflows, validate_agent_spec


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _definition(db, workflow_id: str) -> dict:
    if db.node(workflow_id).get("type") != "workflow":
        raise ValueError(f"{workflow_id!r} is not a declared workflow")
    members = list(db.triples(s=workflow_id, p="HAS_STEP"))
    if not members:
        raise ValueError(f"{workflow_id!r} has no HAS_STEP relations")
    all_members = [t.to_dict() for t in db.triples(p="HAS_STEP")]
    all_edges = [t.to_dict() for t in db.triples(p="NEXT_STEP")]
    _validate_workflows(all_members + all_edges, {"NEXT_STEP"}, "HAS_STEP")
    ids = {t.o for t in members}
    incoming = {step: set() for step in ids}
    outgoing = {step: set() for step in ids}
    for edge in db.triples(p="NEXT_STEP"):
        if edge.s in ids and edge.o in ids:
            incoming[edge.o].add(edge.s)
            outgoing[edge.s].add(edge.o)
    steps = []
    node_ids = set(db.nodes())
    for membership in sorted(members, key=lambda t: (t.attrs.get("order", 0), t.o)):
        meta = db.node(membership.o)
        spec = validate_agent_spec(meta.get("agent", {}), f"node {membership.o}")
        executors = [spec["executor"]] if spec.get("executor") else []
        for executor in executors:
            if db.node(executor["server"]).get("type") != "mcp_server":
                continue
            server = db.node(executor["server"])
            # Older graphs may still carry a hand-maintained tool catalog.
            # New linked-server definitions get their live tool list from the
            # trusted MCP host, so a missing catalog is deliberately allowed.
            if "tools" in server:
                declared_tools = server.get("tools")
                matches = [
                    tool for tool in declared_tools
                    if isinstance(tool, dict) and tool.get("name") == executor["tool"]
                ] if isinstance(declared_tools, list) else []
                if len(matches) != 1:
                    raise ValueError(
                        f"step {membership.o!r}: MCP tool {executor['tool']!r} "
                        f"is not registered on server node {executor['server']!r}"
                    )
                if "parameter_map" in executor:
                    parameters = matches[0].get("parameters", [])
                    if (not isinstance(parameters, list)
                        or any(not isinstance(name, str) or not name for name in parameters)
                        or len(set(parameters)) != len(parameters)
                        or set(parameters) != set(executor["parameter_map"])):
                        raise ValueError(
                            f"step {membership.o!r}: MCP tool inputs must match the declared parameter mapping"
                        )
        for effect in spec.get("affects", []):
            if effect["concept"] not in node_ids:
                raise ValueError(f"step {membership.o!r}: unknown affects concept {effect['concept']!r}")
        skills = []
        for edge in db.triples(s=membership.o, p="USES"):
            source = db.node(edge.o)
            if source.get("type") != "skill":
                continue
            if (bool(source.get("url")) == bool(source.get("path"))):
                raise ValueError(f"skill {edge.o!r}: declare exactly one url or path")
            priority = source.get("priority", 0)
            if type(priority) is not int or not 0 <= priority <= 100:
                raise ValueError(f"skill {edge.o!r}: priority must be an integer from 0 to 100")
            if source.get("url"):
                _github_skill_source(source["url"])
            else:
                _local_skill_path(source["path"], db.path)
            skills.append({"id": edge.o, "label": source.get("label", edge.o),
                           "priority": priority,
                           **({"url": source["url"]} if source.get("url") else
                              {"path": source["path"]})})
        step = {
            "id": membership.o,
            "label": meta.get("label", membership.o),
            "description": meta.get("description", ""),
            "order": membership.attrs.get("order"),
            "predecessors": sorted(incoming[membership.o]),
            "next": sorted(outgoing[membership.o]),
            "agent": spec,
        }
        if skills:
            step["skills"] = sorted(skills, key=lambda item: (-item["priority"], item["id"]))
        if meta.get("next_mode") == "choose_one":
            if len(outgoing[membership.o]) < 2:
                raise ValueError(f"step {membership.o!r}: choose_one needs two successors")
            step["next_mode"] = "choose_one"
        elif meta.get("next_mode") is not None:
            raise ValueError(f"step {membership.o!r}: invalid next_mode")
        mcp_servers = []
        for edge in db.triples(s=membership.o, p="USES"):
            server = db.node(edge.o)
            if server.get("type") != "mcp_server":
                continue
            mcp_servers.append({"id": edge.o, "label": server.get("label", edge.o),
                                "description": server.get("description", "")})
        if mcp_servers:
            step["mcp_servers"] = sorted(mcp_servers, key=lambda item: item["id"])
        steps.append(step)
    meta = db.node(workflow_id)
    plan = {"id": workflow_id, "label": meta.get("label", workflow_id),
            "summary": meta.get("summary", ""), "steps": steps}
    playbooks = _workflow_playbooks(db, workflow_id)
    if playbooks:
        plan["playbooks"] = playbooks
    return plan


def _fingerprint(plan: dict) -> str:
    payload = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _github_skill_source(url: str) -> tuple[str, str, str]:
    if not isinstance(url, str):
        raise ValueError("skill URL must be a GitHub SKILL.md blob pinned to a full commit SHA")
    parsed = urlparse(url)
    match = re.fullmatch(
        r"/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/blob/([0-9a-fA-F]{40})/"
        r"([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*/SKILL\.md)", parsed.path,
    )
    if (parsed.scheme != "https" or parsed.netloc.lower() != "github.com"
            or parsed.query or parsed.fragment or not match
            or match.group(1) in {".", ".."} or match.group(2) in {".", ".."}
            or any(part in {".", ".."} for part in match.group(4).split("/"))):
        raise ValueError("skill URL must be a GitHub SKILL.md blob pinned to a full commit SHA")
    return f"{match.group(1)}/{match.group(2)}", match.group(3), match.group(4)


def _local_skill_path(reference: str, graph_path) -> Path:
    if not isinstance(graph_path, Path) or not isinstance(reference, str):
        raise ValueError("local skill path requires a local graph")
    relative = Path(reference)
    if (relative.is_absolute() or not relative.parts or relative.name != "SKILL.md"
            or any(part in {".", ".."} for part in relative.parts)):
        raise ValueError("skill path must be a relative SKILL.md within the graph directory")
    root = graph_path.parent.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("skill path must stay within the graph directory")
    return path


def _local_playbook_path(reference: str, graph_path) -> Path:
    if not isinstance(graph_path, Path) or not isinstance(reference, str):
        raise ValueError("local playbook path requires a local graph")
    relative = Path(reference)
    if (relative.is_absolute() or not relative.parts or relative.suffix.lower() != ".md"
            or any(part in {".", ".."} for part in relative.parts)):
        raise ValueError("playbook path must be a relative .md file within the graph directory")
    root = graph_path.parent.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("playbook path must stay within the graph directory")
    return path


def _workflow_playbooks(db, workflow_id: str) -> list[dict]:
    playbooks = []
    edges = [*db.triples(s=workflow_id, p="HAS_PLAYBOOK"),
             *db.triples(s=workflow_id, p="READ_PLAYBOOK")]
    for edge in edges:
        source = db.node(edge.o)
        if source.get("type") != "playbook":
            raise ValueError(f"playbook {edge.o!r}: HAS_PLAYBOOK/READ_PLAYBOOK target must have type playbook")
        if "path" not in source or "url" in source:
            raise ValueError(f"playbook {edge.o!r}: declare exactly one local path")
        priority = source.get("priority", 0)
        if type(priority) is not int or not 0 <= priority <= 100:
            raise ValueError(f"playbook {edge.o!r}: priority must be an integer from 0 to 100")
        _local_playbook_path(source["path"], db.path)
        _, digest = _read_playbook_source({"path": source["path"]}, db.path)
        playbooks.append({
            "id": edge.o,
            "label": source.get("label", edge.o),
            "description": source.get("description", ""),
            "path": source["path"],
            "priority": priority,
            "sha256": digest,
        })
    return sorted(playbooks, key=lambda item: (-item["priority"], item["id"]))


def _global_playbooks(db) -> list[dict]:
    """Load shared Markdown policy declared in the graph, before task routing."""
    playbooks = []
    for node_id in db.nodes():
        source = db.node(node_id)
        if source.get("type") != "playbook" or source.get("scope") != "global":
            continue
        if "path" not in source or "url" in source:
            raise ValueError(f"global playbook {node_id!r}: declare exactly one local path")
        priority = source.get("priority", 0)
        if type(priority) is not int or not 0 <= priority <= 100:
            raise ValueError(f"global playbook {node_id!r}: priority must be an integer from 0 to 100")
        item = {
            "id": node_id,
            "label": source.get("label", node_id),
            "description": source.get("description", ""),
            "path": source["path"],
            "priority": priority,
            "scope": "global",
        }
        _, item["sha256"] = _read_playbook_source(item, db.path)
        playbooks.append(item)
    return sorted(playbooks, key=lambda item: (-item["priority"], item["id"]))


def _read_playbook_source(playbook: dict, graph_path) -> tuple[str, str]:
    path = _local_playbook_path(playbook["path"], graph_path)
    if not path.is_file():
        raise ValueError("playbook file is missing or too large")
    with path.open("rb") as source:
        content = source.read(200_001)
    if len(content) > 200_000:
        raise ValueError("playbook file is missing or too large")
    try:
        body = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("playbook must be UTF-8") from exc
    return body, hashlib.sha256(content).hexdigest()


def _read_skill_source(skill: dict, graph_path) -> tuple[str, str]:
    if "path" in skill:
        path = _local_skill_path(skill["path"], graph_path)
        if not path.is_file() or path.stat().st_size > 200_000:
            raise ValueError("skill file is missing or too large")
        content = path.read_bytes()
    else:
        repository, commit, path = _github_skill_source(skill["url"])
        headers = {"Accept": "application/vnd.github+json",
                   "User-Agent": "trikedb-agent-workflow"}
        token = os.environ.get("TRIKEDB_GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(
            f"https://api.github.com/repos/{repository}/contents/{quote(path)}?ref={commit}",
            headers=headers,
        )
        try:
            try:
                with urlopen(request, timeout=10) as response:
                    payload = response.read(300_001)
            except HTTPError as exc:
                if token or exc.code not in {401, 403, 404}:
                    raise
                # A local agent may already have `gh auth login` for a private
                # repository. Invoke gh without a shell; never copy its token
                # into YAML, the run ledger, or an error message.
                result = subprocess.run(
                    ["gh", "api", "-X", "GET", request.full_url],
                    capture_output=True, timeout=15, check=False,
                )
                if result.returncode:
                    raise ValueError("authenticated GitHub skill fetch failed")
                payload = result.stdout
            if len(payload) > 300_000:
                raise ValueError("skill response is too large")
            document = json.loads(payload)
            if (document.get("type") != "file" or document.get("encoding") != "base64"
                    or document.get("path") != path
                    or type(document.get("size")) is not int or document["size"] > 200_000):
                raise ValueError("GitHub did not return the declared skill file")
            if not isinstance(document.get("content"), str):
                raise ValueError("GitHub skill content is missing")
            content = base64.b64decode("".join(document["content"].split()), validate=True)
            if len(content) != document["size"]:
                raise ValueError("GitHub skill size does not match")
        except (HTTPError, URLError, OSError, subprocess.TimeoutExpired,
                json.JSONDecodeError, binascii.Error, KeyError, ValueError) as exc:
            raise ValueError("skill could not be fetched from GitHub") from exc
        if len(content) > 200_000:
            raise ValueError("skill file is too large")
    try:
        body = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("skill must be UTF-8") from exc
    if not body.startswith("---\n") or "\n---\n" not in body[4:]:
        raise ValueError("skill must contain YAML frontmatter")
    frontmatter = yaml.safe_load(body[4:body.index("\n---\n", 4)])
    if not isinstance(frontmatter, dict) or not all(
        isinstance(frontmatter.get(key), str) and frontmatter[key].strip()
        for key in ("name", "description")
    ):
        raise ValueError("skill frontmatter needs name and description")
    return body, hashlib.sha256(content).hexdigest()


def _select_workflows(db, query: str, *, include_playbooks: bool = False) -> list[dict]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("select requires a non-empty query")
    normalized = unicodedata.normalize("NFKC", query).casefold()
    words = set(re.findall(r"[^\W_]+", normalized))
    terms = set(words)
    for word in words:
        if len(word) >= 3 and any(ord(char) > 127 for char in word):
            terms.update(word[index:index + 2] for index in range(len(word) - 1))
    # Use the RDF projection for workflow membership and metadata. TrikeDB's
    # SELECT path runs on PyOxigraph by default; keep lexical ranking in Python
    # so NFKC normalization and Japanese partial matches remain consistent.
    playbook_pattern = """
          OPTIONAL {
            ?workflow ?playbookPredicate ?playbook .
            VALUES ?playbookPredicate { t:HAS_PLAYBOOK t:READ_PLAYBOOK }
            ?playbook t:type "playbook" .
            OPTIONAL { ?playbook t:label ?playbookLabel }
            OPTIONAL { ?playbook t:description ?playbookDescription }
            OPTIONAL { ?playbook t:priority ?playbookPriority }
            OPTIONAL { ?playbook t:path ?playbookPath }
          }
    """ if include_playbooks else ""
    rows = db.sparql(f"""
        SELECT ?workflow ?label ?summary ?step ?stepLabel
               ?playbook ?playbookLabel ?playbookDescription ?playbookPriority ?playbookPath WHERE {{
          ?workflow t:type "workflow" .
          OPTIONAL {{ ?workflow t:label ?label }}
          OPTIONAL {{ ?workflow t:summary ?summary }}
          OPTIONAL {{
            ?workflow t:HAS_STEP ?step .
            OPTIONAL {{ ?step t:label ?stepLabel }}
          }}
          {playbook_pattern}
        }}
    """)
    workflows = {}
    for row in rows:
        workflow_id = row["workflow"]
        entry = workflows.setdefault(workflow_id, {
            "id": workflow_id, "label": row.get("label", workflow_id),
            "summary": row.get("summary", ""), "steps": {}, "playbooks": {},
        })
        if "step" in row:
            entry["steps"][row["step"]] = row.get("stepLabel", row["step"])
        if include_playbooks and "playbook" in row:
            entry["playbooks"][row["playbook"]] = {
                "id": row["playbook"],
                "label": row.get("playbookLabel", row["playbook"]),
                "description": row.get("playbookDescription", ""),
                "priority": row.get("playbookPriority", 0),
                "path": row.get("playbookPath"),
            }
    candidates = []
    for plan in workflows.values():
        workflow_fields = [plan["id"], plan["label"], plan["summary"]]
        workflow_fields.extend(plan["steps"].values())
        playbooks = _workflow_playbooks(db, plan["id"]) if include_playbooks else []
        playbook_fields = []
        if include_playbooks:
            for playbook in playbooks:
                body, _ = _read_playbook_source(playbook, db.path)
                playbook_fields.extend((playbook["label"], playbook["description"], body))
        workflow_text = unicodedata.normalize("NFKC", " ".join(workflow_fields)).casefold()
        playbook_text = unicodedata.normalize("NFKC", " ".join(playbook_fields)).casefold()
        haystack = f"{workflow_text} {playbook_text}"
        matched_workflow = sorted(term for term in terms if term in workflow_text)
        matched_playbook = sorted(term for term in terms if term in playbook_text)
        matched = sorted(set(matched_workflow) | set(matched_playbook))
        if matched:
            candidate = {"id": plan["id"], "label": plan["label"],
                         "summary": plan["summary"], "step_count": len(plan["steps"]),
                         "score": len(matched) + (3 if normalized in haystack else 0),
                         "matched_terms": matched,
                         "reason": "Matched workflow text; confirm the choice before start."}
            if include_playbooks:
                candidate["playbooks"] = playbooks
                candidate["priority"] = playbooks[0]["priority"] if playbooks else 0
                candidate["reason"] = (
                    "Matched terms in "
                    + ("workflow metadata" if matched_workflow else "")
                    + (" and " if matched_workflow and matched_playbook else "")
                    + ("linked playbook Markdown" if matched_playbook else "")
                    + ": " + ", ".join(matched)
                    + (f". Highest linked playbook priority: {candidate['priority']}."
                       if playbooks else ". No linked playbook."))
                candidate["matched_workflow_terms"] = matched_workflow
                candidate["matched_playbook_terms"] = matched_playbook
            candidates.append(candidate)
    return sorted(candidates,
                  key=lambda row: (-row["score"],
                                   -row.get("priority", 0) if include_playbooks else 0,
                                   row["id"]))


def _verify_junit(reference: str, root: Path | None) -> dict:
    if root is None:
        raise ValueError("JUnit verifier needs a configured evidence directory")
    candidate = Path(reference)
    if (candidate.is_absolute() or not candidate.parts or
            any(part in {".", ".."} for part in candidate.parts)):
        raise ValueError("JUnit reference must be a relative file within the evidence directory")
    directory = root.resolve()
    path = (directory / candidate).resolve()
    if not path.is_relative_to(directory) or not path.is_file():
        raise ValueError("JUnit reference must be a file within the evidence directory")
    if path.stat().st_size > 2_000_000:
        raise ValueError("JUnit report is too large")
    content = path.read_bytes()
    if b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
        raise ValueError("JUnit report must not contain XML entities")
    try:
        report = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise ValueError("JUnit report is invalid XML") from exc
    if report.tag not in {"testsuite", "testsuites"}:
        raise ValueError("JUnit report has no test suite")
    suites = list(report.iter("testsuite"))
    cases = list(report.iter("testcase"))
    if not suites or not cases:
        raise ValueError("JUnit report contains no tests")
    for suite in suites:
        for key in ("tests", "failures", "errors", "skipped"):
            if key in suite.attrib:
                try:
                    count = int(suite.attrib[key])
                except ValueError as exc:
                    raise ValueError("JUnit report has invalid counts") from exc
                if count < 0 or (key == "tests" and count == 0) or (key != "tests" and count != 0):
                    raise ValueError("JUnit report did not pass")
    if any(case.find(name) is not None for case in cases
           for name in ("failure", "error", "skipped")):
        raise ValueError("JUnit report did not pass")
    return {"verifier": "junit", "sha256": hashlib.sha256(content).hexdigest(),
            "tests": len(cases)}


def _verify_github_actions(reference: str, gate: dict, artifacts: dict) -> dict:
    parsed = urlparse(reference)
    repository = gate["repository"]
    prefix = f"/{repository}/actions/runs/"
    if (parsed.scheme != "https" or parsed.netloc.lower() != "github.com"
            or parsed.query or parsed.fragment or not parsed.path.startswith(prefix)
            or not re.fullmatch(r"[1-9][0-9]*", parsed.path[len(prefix):])):
        raise ValueError("GitHub Actions reference must be a run URL for the declared repository")
    expected_sha = artifacts[gate["subject_artifact"]]
    if not re.fullmatch(r"[0-9a-fA-F]{40}", expected_sha):
        raise ValueError("GitHub Actions commit artifact must be a full SHA")
    run_id = int(parsed.path[len(prefix):])
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "trikedb-agent-workflow"}
    token = os.environ.get("TRIKEDB_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        f"https://api.github.com/repos/{repository}/actions/runs/{run_id}",
        headers=headers,
    )
    try:
        with urlopen(request, timeout=10) as response:
            content = response.read(1_000_001)
        if len(content) > 1_000_000:
            raise ValueError("GitHub Actions response is too large")
        run = json.loads(content)
    except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
        raise ValueError("GitHub Actions run could not be verified") from exc
    if (run.get("id") != run_id
            or (run.get("repository") or {}).get("full_name", "").lower() != repository.lower()
            or run.get("head_sha", "").lower() != expected_sha.lower()):
        raise ValueError("GitHub Actions run does not match the declared repository and commit")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise ValueError("GitHub Actions run has not passed")
    if "workflow_id" in gate and run.get("workflow_id") != gate["workflow_id"]:
        raise ValueError("GitHub Actions run is not the declared workflow")
    verified_jobs = []
    if "required_jobs" in gate:
        jobs_request = Request(
            f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/jobs?per_page=100&filter=latest",
            headers=headers,
        )
        try:
            with urlopen(jobs_request, timeout=10) as response:
                jobs_content = response.read(1_000_001)
            if len(jobs_content) > 1_000_000:
                raise ValueError("GitHub Actions jobs response is too large")
            jobs_payload = json.loads(jobs_content)
        except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
            raise ValueError("GitHub Actions jobs could not be verified") from exc
        jobs = jobs_payload.get("jobs", [])
        if (not isinstance(jobs, list) or not isinstance(jobs_payload.get("total_count"), int)
                or jobs_payload["total_count"] > len(jobs)):
            raise ValueError("GitHub Actions required jobs could not be fully verified")
        for name in gate["required_jobs"]:
            matches = [job for job in jobs if job.get("name") == name]
            if (len(matches) != 1 or matches[0].get("status") != "completed"
                    or matches[0].get("conclusion") != "success"
                    or matches[0].get("run_attempt") != run.get("run_attempt")):
                raise ValueError(f"GitHub Actions required jobs did not pass: {name}")
            verified_jobs.append(name)
    return {"verifier": "github_actions", "run_id": run_id,
            "head_sha": expected_sha.lower(), "workflow_id": run.get("workflow_id"),
            "required_jobs": verified_jobs}


def _state_path(graph_path, state_dir=None) -> Path:
    root = Path(state_dir or os.environ.get("TRIKEDB_AGENT_WORKFLOW_STATE_DIR")
                or Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
                / "trikedb" / "agent-workflow")
    identity = str(graph_path.resolve()) if isinstance(graph_path, Path) else str(graph_path)
    return root / (hashlib.sha256(identity.encode()).hexdigest() + ".sqlite3")


def _edge_active(run: dict, predecessor: str, target: str) -> bool | None:
    record = run["completed"].get(predecessor)
    if record is None:
        return None
    if record.get("status") == "skipped":
        return False
    step = next(item for item in run["plan"]["steps"] if item["id"] == predecessor)
    if step.get("next_mode") == "choose_one":
        choice = record.get("choice")
        return None if choice is None else choice["target_id"] == target
    return True


def _ready_steps(run: dict) -> list[dict]:
    completed = run["completed"]
    return [step for step in run["plan"]["steps"]
            if step["id"] not in completed
            and all(parent in completed for parent in step["predecessors"])
            and (not step["predecessors"] or any(
                _edge_active(run, parent, step["id"]) is True
                for parent in step["predecessors"]))]


def _settle_skipped_routes(run: dict, reason: str) -> None:
    """Skip only nodes with no remaining active incoming route."""
    changed = True
    while changed:
        changed = False
        for step in run["plan"]["steps"]:
            if step["id"] in run["completed"] or not step["predecessors"]:
                continue
            if all(_edge_active(run, parent, step["id"]) is False
                   for parent in step["predecessors"]):
                run["completed"][step["id"]] = {
                    "at": _stamp(), "status": "skipped", "reason": reason,
                    "verification": "routing_decision",
                }
                changed = True


class RunStore:
    """SQLite transaction boundary; safe across server restarts and processes."""

    def __init__(self, path: Path, evidence_dir: Path | None = None):
        self.path = path
        self.evidence_dir = evidence_dir

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        os.chmod(self.path, 0o600)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("""CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL, owner TEXT NOT NULL,
            plan TEXT NOT NULL, fingerprint TEXT NOT NULL,
            completed TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            skill_reads TEXT NOT NULL DEFAULT '{}',
            playbook_reads TEXT NOT NULL DEFAULT '{}',
            executions TEXT NOT NULL DEFAULT '{}',
            events TEXT NOT NULL DEFAULT '[]'
        )""")
        columns = {column[1] for column in conn.execute("PRAGMA table_info(runs)")}
        if "skill_reads" not in columns:
            conn.execute("ALTER TABLE runs ADD COLUMN skill_reads TEXT NOT NULL DEFAULT '{}'")
        if "executions" not in columns:
            conn.execute("ALTER TABLE runs ADD COLUMN executions TEXT NOT NULL DEFAULT '{}'")
        if "playbook_reads" not in columns:
            conn.execute("ALTER TABLE runs ADD COLUMN playbook_reads TEXT NOT NULL DEFAULT '{}'")
        if "events" not in columns:
            conn.execute("ALTER TABLE runs ADD COLUMN events TEXT NOT NULL DEFAULT '[]'")
        conn.execute("""CREATE TABLE IF NOT EXISTS task_contexts (
            task_id TEXT PRIMARY KEY, owner TEXT NOT NULL, global_hashes TEXT NOT NULL,
            candidates TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, used_at TEXT
        )""")
        context_columns = {column[1] for column in conn.execute("PRAGMA table_info(task_contexts)")}
        if "candidates" not in context_columns:
            conn.execute("ALTER TABLE task_contexts ADD COLUMN candidates TEXT NOT NULL DEFAULT '[]'")
        return conn

    @contextmanager
    def transaction(self):
        conn = self.connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create(self, plan: dict, owner: str) -> dict:
        now = _stamp()
        run = {"run_id": secrets.token_urlsafe(24), "workflow_id": plan["id"],
               "owner": owner, "plan": plan, "fingerprint": _fingerprint(plan),
               "completed": {}, "skill_reads": {}, "playbook_reads": {},
               "executions": {}, "events": [], "created_at": now, "updated_at": now}
        with self.transaction() as conn:
            conn.execute("""INSERT INTO runs
                (run_id, workflow_id, owner, plan, fingerprint, completed,
                created_at, updated_at, skill_reads, playbook_reads, executions, events)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                         (run["run_id"], run["workflow_id"], owner,
                          json.dumps(plan, ensure_ascii=False), run["fingerprint"],
                          "{}", now, now, "{}", "{}", "{}", "[]"))
        return run

    def prepare_task(self, owner: str, global_hashes: dict[str, str]) -> str:
        """Persist only an owner-bound, single-use digest receipt, never prompt text."""
        task_id = secrets.token_urlsafe(24)
        with self.transaction() as conn:
            cutoff = datetime.fromtimestamp(
                datetime.now(timezone.utc).timestamp() - 86_400, timezone.utc
            ).isoformat()
            conn.execute("DELETE FROM task_contexts WHERE created_at < ?", (cutoff,))
            conn.execute("""INSERT INTO task_contexts
                (task_id, owner, global_hashes, candidates, created_at, used_at)
                VALUES (?, ?, ?, '[]', ?, NULL)""",
                (task_id, owner, json.dumps(global_hashes, sort_keys=True), _stamp()))
        return task_id

    def snapshot_task_context(self, task_id: str, owner: str) -> dict:
        """Export only the opaque task receipt needed by a durable host ledger."""
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM task_contexts WHERE task_id=? AND owner=?",
                (task_id, owner),
            ).fetchone()
        if row is None:
            raise ValueError("task context not found for this caller")
        return {
            "task_id": row["task_id"], "owner": row["owner"],
            "global_hashes": json.loads(row["global_hashes"]),
            "candidates": json.loads(row["candidates"]),
            "created_at": row["created_at"], "used_at": row["used_at"],
        }

    def restore_task_context(self, context: dict) -> None:
        """Restore one trusted context snapshot into an isolated request ledger."""
        required = {"task_id", "owner", "global_hashes", "candidates", "created_at", "used_at"}
        if not isinstance(context, dict) or set(context) != required:
            raise ValueError("task context snapshot is incomplete")
        if any(not isinstance(context[key], str) or not context[key]
               for key in ("task_id", "owner", "created_at")):
            raise ValueError("task context snapshot has invalid identifiers")
        if (not isinstance(context["global_hashes"], dict)
                or not all(isinstance(key, str) and isinstance(value, str)
                           for key, value in context["global_hashes"].items())
                or not isinstance(context["candidates"], list)
                or not all(isinstance(item, str) for item in context["candidates"])
                or (context["used_at"] is not None and not isinstance(context["used_at"], str))):
            raise ValueError("task context snapshot has invalid state")
        try:
            with self.transaction() as conn:
                conn.execute("""INSERT INTO task_contexts
                    (task_id, owner, global_hashes, candidates, created_at, used_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (context["task_id"], context["owner"],
                     json.dumps(context["global_hashes"], sort_keys=True),
                     json.dumps(context["candidates"], sort_keys=True),
                     context["created_at"], context["used_at"]))
        except sqlite3.IntegrityError as exc:
            raise ValueError("task context snapshot already exists") from exc

    def consume_task(self, task_id: str, owner: str, global_hashes: dict[str, str],
                     *, candidate_ids: list[str] | None = None,
                     workflow_id: str | None = None,
                     consume: bool = True) -> None:
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM task_contexts WHERE task_id=?", (task_id,)).fetchone()
            if row is None or row["owner"] != owner:
                raise ValueError("task context not found for this caller; call prepare_task first")
            if row["used_at"] is not None:
                raise ValueError("task context was already started; call prepare_task again")
            expected = json.loads(row["global_hashes"])
            if expected != global_hashes:
                raise ValueError("global playbook definition changed; call prepare_task again")
            created = datetime.fromisoformat(row["created_at"])
            if (datetime.now(timezone.utc) - created).total_seconds() > 86_400:
                raise ValueError("task context expired; call prepare_task again")
            if not consume:
                # Validation only: the caller (list) records candidates
                # in a follow-up call once it knows the workflow ids.
                return
            if candidate_ids is not None:
                existing = set(json.loads(row["candidates"]))
                existing.update(candidate_ids)
                conn.execute("UPDATE task_contexts SET candidates=? WHERE task_id=?",
                             (json.dumps(sorted(existing)), task_id))
            if workflow_id is not None:
                if workflow_id not in set(json.loads(row["candidates"])):
                    raise ValueError("select or list a workflow with this task_id before start")
                conn.execute("UPDATE task_contexts SET used_at=? WHERE task_id=?", (_stamp(), task_id))

    def mark_global_playbooks_read(self, run_id: str, owner: str,
                                   global_playbooks: list[dict]) -> dict:
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            for item in global_playbooks:
                run["playbook_reads"][item["id"]] = {
                    "sha256": item["sha256"], "at": _stamp(), "delivered_at": "prepare_task",
                }
            self._save(conn, run)
            return run

    @staticmethod
    def _load(conn, run_id: str, owner: str) -> dict:
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None or row["owner"] != owner:
            raise ValueError("workflow run not found for this caller")
        run = dict(row)
        run["plan"] = json.loads(run["plan"])
        run["completed"] = json.loads(run["completed"])
        run["skill_reads"] = json.loads(run["skill_reads"])
        run["playbook_reads"] = json.loads(run["playbook_reads"])
        run["executions"] = json.loads(run["executions"])
        run["events"] = json.loads(run.get("events") or "[]")
        return run

    def get(self, run_id: str, owner: str) -> dict:
        with self.transaction() as conn:
            return self._load(conn, run_id, owner)

    def snapshot(self, run_id: str, owner: str) -> dict:
        """Export one caller-owned run for a durable host-managed ledger."""
        return self.get(run_id, owner)

    def append_event(self, run_id: str, owner: str, event: dict) -> dict:
        """Append a content-free action receipt to the caller-owned run."""
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            run["events"].append(dict(event, sequence=len(run["events"]) + 1))
            self._save(conn, run)
            return run

    def restore(self, run: dict) -> None:
        """Load a trusted ledger snapshot into an isolated local run store."""
        required = {
            "run_id", "workflow_id", "owner", "plan", "fingerprint", "completed",
            "created_at", "updated_at", "skill_reads", "playbook_reads", "executions",
        }
        if not isinstance(run, dict) or not required.issubset(run):
            raise ValueError("workflow run snapshot is incomplete")
        if any(not isinstance(run[key], str) or not run[key] for key in (
            "run_id", "workflow_id", "owner", "fingerprint", "created_at", "updated_at",
        )):
            raise ValueError("workflow run snapshot has invalid identifiers")
        if not isinstance(run["plan"], dict) or _fingerprint(run["plan"]) != run["fingerprint"]:
            raise ValueError("workflow run snapshot has an invalid plan fingerprint")
        if any(not isinstance(run[key], dict) for key in (
            "completed", "skill_reads", "playbook_reads", "executions",
        )):
            raise ValueError("workflow run snapshot has invalid state")
        events = run.get("events", [])
        if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
            raise ValueError("workflow run snapshot has invalid event history")
        try:
            with self.transaction() as conn:
                conn.execute("""INSERT INTO runs
                    (run_id, workflow_id, owner, plan, fingerprint, completed,
                    created_at, updated_at, skill_reads, playbook_reads, executions, events)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (run["run_id"], run["workflow_id"], run["owner"],
                     json.dumps(run["plan"], ensure_ascii=False), run["fingerprint"],
                     json.dumps(run["completed"], ensure_ascii=False),
                     run["created_at"], run["updated_at"],
                     json.dumps(run["skill_reads"], ensure_ascii=False),
                     json.dumps(run["playbook_reads"], ensure_ascii=False),
                     json.dumps(run["executions"], ensure_ascii=False),
                     json.dumps(events, ensure_ascii=False)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("workflow run snapshot already exists") from exc

    @staticmethod
    def _save(conn, run: dict) -> None:
        run["updated_at"] = _stamp()
        conn.execute("UPDATE runs SET completed=?, skill_reads=?, playbook_reads=?, executions=?, events=?, updated_at=? WHERE run_id=?",
                     (json.dumps(run["completed"], ensure_ascii=False),
                      json.dumps(run["skill_reads"], ensure_ascii=False),
                      json.dumps(run["playbook_reads"], ensure_ascii=False),
                      json.dumps(run["executions"], ensure_ascii=False),
                      json.dumps(run.get("events", []), ensure_ascii=False),
                      run["updated_at"], run["run_id"]))

    @staticmethod
    def _require_current(run: dict, current_fingerprint: str) -> None:
        if run["fingerprint"] != current_fingerprint:
            raise ValueError("workflow definition changed; start a new run")

    def record_skill(self, run_id: str, owner: str, step_id: str, skill_id: str,
                     digest: str, current_fingerprint: str) -> dict:
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            self._require_current(run, current_fingerprint)
            step = next((s for s in _ready_steps(run) if s["id"] == step_id), None)
            if step is None or skill_id not in {s["id"] for s in step.get("skills", [])}:
                raise ValueError("skill is not required by a ready step")
            run["skill_reads"].setdefault(step_id, {})[skill_id] = {
                "sha256": digest, "at": _stamp(),
            }
            self._save(conn, run)
            return run

    def record_playbook(self, run_id: str, owner: str, playbook_id: str,
                        digest: str, current_fingerprint: str) -> dict:
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            self._require_current(run, current_fingerprint)
            if playbook_id not in {item["id"] for item in run["plan"].get("playbooks", [])}:
                raise ValueError("playbook is not linked to this workflow")
            run["playbook_reads"][playbook_id] = {"sha256": digest, "at": _stamp()}
            self._save(conn, run)
            return run

    def reserve_execution(self, run_id: str, owner: str, step_id: str,
                          inputs: dict, current_fingerprint: str,
                          server: str | None = None, tool: str | None = None
                          ) -> tuple[dict, dict, str | None]:
        """Durably reserve one side effect before calling an external tool.

        An interrupted call remains uncertain and cannot be retried blindly.
        """
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            self._require_current(run, current_fingerprint)
            step = next((s for s in _ready_steps(run) if s["id"] == step_id), None)
            if step is None:
                raise ValueError("step is not ready")
            legacy_executor = step["agent"].get("executor")
            execution_key = None
            if server is not None or tool is not None:
                if not server or not tool:
                    raise ValueError("mcp_server and mcp_tool must be supplied together")
                server_binding = next((item for item in step.get("mcp_servers", [])
                                       if item["id"] == server), None)
                if server_binding is None:
                    raise ValueError("MCP server is not linked to this workflow step")
                if (not isinstance(tool, str) or not tool.strip() or len(tool) > 200
                    or any(ord(char) < 32 for char in tool)):
                    raise ValueError("mcp_tool must be a non-empty tool name")
                if not isinstance(inputs, dict):
                    raise ValueError("inputs must be an object containing the selected tool's arguments")
                executor = {"server": server, "tool": tool}
                arguments = inputs
                execution_key = f"{server}::{tool}"
            elif legacy_executor is not None:
                executor = legacy_executor
                if server is not None and server != executor["server"]:
                    raise ValueError("server does not match the step's declared MCP binding")
                if tool is not None and tool != executor["tool"]:
                    raise ValueError("tool does not match the step's declared MCP binding")
                mapping = executor["parameter_map"]
                if not isinstance(inputs, dict) or set(inputs) != set(mapping.values()):
                    raise ValueError(f"inputs must match declared names: {sorted(mapping.values())}")
                arguments = {parameter: inputs[name] for parameter, name in mapping.items()}
            else:
                raise ValueError("step has no declared MCP tool")
            missing_playbooks = {item["id"] for item in run["plan"].get("playbooks", [])} - set(
                run["playbook_reads"])
            if missing_playbooks:
                raise ValueError(f"read required playbook(s) before executing: {sorted(missing_playbooks)}")
            step_executions = run["executions"].get(step_id)
            if execution_key is None:
                if step_executions is not None:
                    raise ValueError("step execution is already recorded; reconcile an uncertain result before retrying")
            else:
                if isinstance(step_executions, dict) and "status" in step_executions:
                    raise ValueError("a legacy execution is already recorded for this step")
                step_executions = step_executions or {}
                if execution_key in step_executions:
                    raise ValueError("this tool execution is already recorded; reconcile an uncertain result before retrying")
            missing_skills = {skill["id"] for skill in step.get("skills", [])} - set(
                run["skill_reads"].get(step_id, {}))
            if missing_skills:
                raise ValueError(f"read required skill(s) before executing: {sorted(missing_skills)}")
            receipt = {"status": "in_progress", "at": _stamp(),
                       "server": executor["server"], "tool": executor["tool"]}
            if execution_key is None:
                run["executions"][step_id] = receipt
            else:
                step_executions[execution_key] = receipt
                run["executions"][step_id] = step_executions
            self._save(conn, run)
            return executor, arguments, execution_key

    def finish_execution(self, run_id: str, owner: str, step_id: str,
                         status: str, execution_key: str | None = None) -> dict:
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            step_executions = run["executions"].get(step_id)
            receipt = (step_executions.get(execution_key)
                       if execution_key and isinstance(step_executions, dict)
                       else step_executions)
            if receipt is None or receipt["status"] != "in_progress":
                raise ValueError("step has no pending execution")
            receipt.update(status=status, ended_at=_stamp())
            self._save(conn, run)
            return run

    def choose(self, run_id: str, owner: str, step_id: str, target_id: str,
               reason: str, current_fingerprint: str) -> dict:
        if not reason or not reason.strip():
            raise ValueError("choose requires a reason")
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            self._require_current(run, current_fingerprint)
            step = next((s for s in run["plan"]["steps"] if s["id"] == step_id), None)
            if step is None or step.get("next_mode") != "choose_one":
                raise ValueError("step has no choose_one branch")
            if target_id not in step["next"]:
                raise ValueError("target_id is not a successor of this step")
            record = run["completed"].get(step_id)
            if record is None or record.get("status") == "skipped":
                raise ValueError("complete the branch step before choosing")
            if "choice" in record:
                raise ValueError("branch choice is already recorded")
            record["choice"] = {"target_id": target_id, "reason": reason.strip(),
                                "at": _stamp()}
            _settle_skipped_routes(run, reason.strip())
            self._save(conn, run)
            return run

    def skip(self, run_id: str, owner: str, step_id: str, reason: str,
             current_fingerprint: str) -> dict:
        if not reason or not reason.strip():
            raise ValueError("skip requires a reason")
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            self._require_current(run, current_fingerprint)
            step = next((s for s in run["plan"]["steps"] if s["id"] == step_id), None)
            if step is None or not step["agent"].get("skippable"):
                raise ValueError("step is not declared skippable")
            if step not in _ready_steps(run):
                raise ValueError("step is not ready")
            run["completed"][step_id] = {
                "at": _stamp(), "status": "skipped", "reason": reason.strip(),
                "verification": "declared_optional",
            }
            _settle_skipped_routes(run, f"Skipped predecessor: {reason.strip()}")
            self._save(conn, run)
            return run

    def complete(self, run_id: str, owner: str, step_id: str, artifacts: dict,
                 evidence: list[dict], current_fingerprint: str) -> dict:
        with self.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._load(conn, run_id, owner)
            self._require_current(run, current_fingerprint)
            step = next((s for s in run["plan"]["steps"] if s["id"] == step_id), None)
            if step is None:
                raise ValueError(f"step {step_id!r} is not in this workflow")
            if step_id in run["completed"]:
                raise ValueError(f"step {step_id!r} is already complete")
            if step not in _ready_steps(run):
                raise ValueError("finish predecessor step(s) and choose an active route first")
            missing_skills = {skill["id"] for skill in step.get("skills", [])} - set(
                run["skill_reads"].get(step_id, {})
            )
            if missing_skills:
                raise ValueError(f"read required skill(s) before completing: {sorted(missing_skills)}")
            missing_playbooks = {item["id"] for item in run["plan"].get("playbooks", [])} - set(
                run["playbook_reads"])
            if missing_playbooks:
                raise ValueError(f"read required playbook(s) before completing: {sorted(missing_playbooks)}")
            if step["agent"].get("executor") and run["executions"].get(step_id, {}).get("status") != "succeeded":
                raise ValueError("execute the declared tool successfully before completing this step")
            required = set(step["agent"]["outputs"])
            if not isinstance(artifacts, dict) or set(artifacts) != required or any(
                not isinstance(v, str) or not v.strip() for v in artifacts.values()
            ):
                raise ValueError(f"artifacts must name every declared output: {sorted(required)}")
            gates = {g["id"]: g for g in step["agent"]["gates"]}
            if not isinstance(evidence, list) or any(not isinstance(e, dict) for e in evidence):
                raise ValueError("evidence must be a list of gate results")
            if any(not isinstance(e.get("gate"), str) for e in evidence):
                raise ValueError("each evidence item needs a gate id")
            reported = {e["gate"]: e for e in evidence}
            if len(reported) != len(evidence) or set(reported) != set(gates):
                raise ValueError(f"evidence must cover every declared gate: {sorted(gates)}")
            checks = []
            for gate_id, item in reported.items():
                if (set(item) != {"gate", "result", "reference"}
                        or item["result"] != "pass"
                        or not isinstance(item["reference"], str)
                        or not item["reference"].strip()):
                    raise ValueError(f"gate {gate_id!r} needs a passing result and evidence reference")
                if gates[gate_id].get("verifier") == "junit":
                    checks.append({"gate": gate_id,
                                   **_verify_junit(item["reference"], self.evidence_dir)})
                elif gates[gate_id].get("verifier") == "github_actions":
                    checks.append({"gate": gate_id,
                                   **_verify_github_actions(item["reference"], gates[gate_id], artifacts)})
            run["completed"][step_id] = {
                "at": _stamp(), "status": "completed", "artifacts": artifacts,
                "evidence": evidence, "checks": checks,
                "verification": ("verified_report" if checks and len(checks) == len(gates)
                                 else "mixed" if checks else "reported_by_agent"),
            }
            self._save(conn, run)
            return run


def _result(run: dict, current_fingerprint: str) -> dict:
    plan = run["plan"]
    completed = run["completed"]
    ready = [{**step, **({"skills": [
        {**skill, "read": skill["id"] in run["skill_reads"].get(step["id"], {})}
        for skill in step["skills"]]} if step.get("skills") else {})}
        for step in _ready_steps(run)]
    playbooks = [{**playbook, "read": playbook["id"] in run["playbook_reads"]}
                 for playbook in plan.get("playbooks", [])]
    return {
        "run_id": run["run_id"], "workflow_id": run["workflow_id"],
        "workflow": {"label": plan["label"], "summary": plan["summary"]},
        "ready": ready, "completed": completed,
        **({"playbooks": playbooks} if playbooks else {}),
        "executions": run["executions"],
        "finished": len(completed) == len(plan["steps"]),
        "definition_changed": run["fingerprint"] != current_fingerprint,
        "updated_at": run["updated_at"],
        "evidence_note": "Unverified references are agent-reported. Verified gates inspect JUnit or GitHub Actions results but do not execute tests or establish who produced the work.",
    }


class AgentWorkflow:
    """Run ledger and optional dispatch through an explicitly trusted adapter."""

    def __init__(self, db, state_dir=None, evidence_dir=None, executor=None):
        self.db = db
        self.executor = executor
        configured_evidence = evidence_dir or os.environ.get("TRIKEDB_AGENT_WORKFLOW_EVIDENCE_DIR")
        self.store = RunStore(_state_path(db.path, state_dir),
                              Path(configured_evidence) if configured_evidence else None)

    def handle(self, action: str, owner: str, workflow_id: str | None = None,
               run_id: str | None = None, step_id: str | None = None,
               artifacts: dict | None = None, evidence: list[dict] | None = None,
               query: str | None = None, target_id: str | None = None,
               reason: str | None = None, skill_id: str | None = None,
               inputs: dict | None = None, playbook_id: str | None = None,
               task_id: str | None = None, mcp_server: str | None = None,
               mcp_tool: str | None = None) -> dict:
        started_at = _stamp()
        try:
            result = self._handle(
                action, owner, workflow_id, run_id, step_id, artifacts, evidence,
                query, target_id, reason, skill_id, inputs, playbook_id, task_id,
                mcp_server, mcp_tool,
            )
        except Exception as exc:
            if run_id and action != "export_rdf":
                try:
                    self.store.append_event(run_id, owner, {
                        "action": action, "started_at": started_at,
                        "ended_at": _stamp(), "status": "failed",
                        "step_id": step_id, "mcp_server": mcp_server,
                        "mcp_tool": mcp_tool, "error_type": type(exc).__name__,
                    })
                except (ValueError, sqlite3.Error):
                    pass
            raise
        event_run_id = run_id or (result.get("run_id") if isinstance(result, dict) else None)
        if event_run_id and action != "export_rdf":
            recorded_server, recorded_tool = mcp_server, mcp_tool
            if action == "execute_step" and (not recorded_server or not recorded_tool):
                try:
                    saved = self.store.get(event_run_id, owner)
                    target = next((item for item in saved["plan"].get("steps", [])
                                   if item.get("id") == step_id), {})
                    executor = target.get("agent", {}).get("executor", {})
                    recorded_server = recorded_server or executor.get("server")
                    recorded_tool = recorded_tool or executor.get("tool")
                except (ValueError, sqlite3.Error):
                    pass
            self.store.append_event(event_run_id, owner, {
                "action": action, "started_at": started_at, "ended_at": _stamp(),
                "status": "succeeded", "step_id": step_id,
                "mcp_server": recorded_server, "mcp_tool": recorded_tool,
            })
        return result

    def _handle(self, action: str, owner: str, workflow_id: str | None = None,
                run_id: str | None = None, step_id: str | None = None,
                artifacts: dict | None = None, evidence: list[dict] | None = None,
                query: str | None = None, target_id: str | None = None,
                reason: str | None = None, skill_id: str | None = None,
                inputs: dict | None = None, playbook_id: str | None = None,
                task_id: str | None = None, mcp_server: str | None = None,
                mcp_tool: str | None = None) -> dict:
        global_playbooks = _global_playbooks(self.db)
        if action == "prepare_task":
            if not isinstance(query, str) or not query.strip():
                raise ValueError("prepare_task requires the user's task in query")
            hashes = {item["id"]: item["sha256"] for item in global_playbooks}
            delivered = []
            total_bytes = 0
            for item in global_playbooks:
                body, digest = _read_playbook_source(item, self.db.path)
                if digest != item["sha256"]:
                    raise ValueError("global playbook changed during task preparation; retry prepare_task")
                total_bytes += len(body.encode("utf-8"))
                if total_bytes > 1_000_000:
                    raise ValueError("combined global playbooks exceed the 1 MB task context limit")
                delivered.append({**item, "content": body})
            context_id = self.store.prepare_task(owner, hashes) if global_playbooks else None
            return {
                "task_id": context_id,
                "global_playbooks": delivered,
                "next": ("Read the global playbooks, then call recommend with this task_id."
                         if global_playbooks else
                         "No global playbooks are configured; call recommend(query) directly."),
            }
        if action == "export_rdf":
            if not run_id:
                raise ValueError("export_rdf requires run_id")
            from .workflow_rdf import workflow_run_to_turtle
            return {"run_id": run_id,
                    "format": "text/turtle",
                    "rdf": workflow_run_to_turtle(self.store.get(run_id, owner))}
        if global_playbooks and action in {"list", "select", "recommend", "start"}:
            if not task_id:
                raise ValueError(f"call prepare_task before {action} so shared playbooks are delivered first")
        if action == "select":
            candidates = _select_workflows(self.db, query)
            if global_playbooks:
                self.store.consume_task(task_id, owner,
                                        {item["id"]: item["sha256"] for item in global_playbooks},
                                        candidate_ids=[item["id"] for item in candidates])
            return {"query": query, "candidates": candidates}
        if action == "recommend":
            candidates = _select_workflows(self.db, query, include_playbooks=True)
            if global_playbooks:
                self.store.consume_task(task_id, owner,
                                        {item["id"]: item["sha256"] for item in global_playbooks},
                                        candidate_ids=[item["id"] for item in candidates])
            return {"query": query, "candidates": candidates}
        if action == "list":
            if global_playbooks:
                self.store.consume_task(task_id, owner,
                                        {item["id"]: item["sha256"] for item in global_playbooks},
                                        consume=False)
            workflows = []
            for node in self.db.nodes():
                if self.db.node(node).get("type") == "workflow":
                    plan = _definition(self.db, node)
                    workflows.append({"id": node, "label": plan["label"],
                                      "summary": plan["summary"],
                                      "step_count": len(plan["steps"])})
            if global_playbooks:
                self.store.consume_task(task_id, owner,
                                        {item["id"]: item["sha256"] for item in global_playbooks},
                                        candidate_ids=[item["id"] for item in workflows])
            return {"workflows": sorted(workflows, key=lambda w: w["id"])}
        if action == "start":
            if not workflow_id:
                raise ValueError("start requires workflow_id")
            plan = _definition(self.db, workflow_id)
            if global_playbooks:
                if not task_id:
                    raise ValueError("start requires task_id from prepare_task")
                self.store.consume_task(task_id, owner,
                                        {item["id"]: item["sha256"] for item in global_playbooks},
                                        workflow_id=workflow_id)
            if global_playbooks:
                plan["playbooks"] = global_playbooks + plan.get("playbooks", [])
            run = self.store.create(plan, owner)
            if global_playbooks:
                run = self.store.mark_global_playbooks_read(run["run_id"], owner, global_playbooks)
            return _result(run, run["fingerprint"])
        if action not in {"next", "resume", "complete", "choose", "skip", "read_skill",
                          "read_playbook", "execute_step"}:
            raise ValueError("action must be list, select, recommend, start, next, execute_step, complete, choose, skip, read_skill, read_playbook or resume")
        if not run_id:
            raise ValueError(f"{action} requires run_id")
        run = self.store.get(run_id, owner)
        try:
            current_plan = _definition(self.db, run["workflow_id"])
            if global_playbooks:
                current_plan["playbooks"] = global_playbooks + current_plan.get("playbooks", [])
            current = _fingerprint(current_plan)
        except ValueError:
            current = "missing"
        if action == "execute_step":
            if not step_id:
                raise ValueError("execute_step requires step_id")
            if self.executor is None:
                raise ValueError("no trusted action executor is configured")
            binding, arguments, execution_key = self.store.reserve_execution(
                run_id, owner, step_id, inputs if inputs is not None else {}, current,
                server=mcp_server, tool=mcp_tool)
            try:
                response = self.executor(binding["server"], binding["tool"], arguments, owner)
                if response is None or response is False or getattr(response, "isError", False) or (
                    isinstance(response, dict) and response.get("isError")
                ):
                    raise ValueError("declared MCP tool reported an error")
            except Exception:
                self.store.finish_execution(run_id, owner, step_id, "uncertain", execution_key)
                raise
            run = self.store.finish_execution(run_id, owner, step_id, "succeeded", execution_key)
            return _result(run, current)
        if action == "read_skill":
            if not step_id or not skill_id:
                raise ValueError("read_skill requires step_id and skill_id")
            step = next((s for s in _ready_steps(run) if s["id"] == step_id), None)
            skill = next((s for s in step.get("skills", []) if s["id"] == skill_id), None) if step else None
            if skill is None:
                raise ValueError("skill is not required by a ready step")
            body, digest = _read_skill_source(skill, self.db.path)
            self.store.record_skill(run_id, owner, step_id, skill_id, digest, current)
            return {"run_id": run_id, "step_id": step_id, "skill_id": skill_id,
                    "content": body, "sha256": digest,
                    "note": "Skill content was delivered; completion still requires declared evidence."}
        if action == "read_playbook":
            if not playbook_id:
                raise ValueError("read_playbook requires playbook_id")
            playbook = next((item for item in run["plan"].get("playbooks", [])
                             if item["id"] == playbook_id), None)
            if playbook is None:
                raise ValueError("playbook is not linked to this workflow")
            body, digest = _read_playbook_source(playbook, self.db.path)
            if digest != playbook["sha256"]:
                raise ValueError("playbook changed after this run started; start a new run")
            self.store.record_playbook(run_id, owner, playbook_id, digest, current)
            return {"run_id": run_id, "playbook_id": playbook_id,
                    "content": body, "sha256": digest,
                    "note": "Playbook content was delivered; the ledger records its digest, not its text."}
        if action == "complete":
            if not step_id:
                raise ValueError("complete requires step_id")
            run = self.store.complete(run_id, owner, step_id, artifacts or {},
                                      evidence or [], current)
        elif action == "choose":
            if not step_id or not target_id:
                raise ValueError("choose requires step_id and target_id")
            run = self.store.choose(run_id, owner, step_id, target_id, reason, current)
        elif action == "skip":
            if not step_id:
                raise ValueError("skip requires step_id")
            run = self.store.skip(run_id, owner, step_id, reason, current)
        return _result(run, current)
