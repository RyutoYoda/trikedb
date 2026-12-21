"""A local review UI for a TrikeDB graph, with optional GitHub App PR publishing.

This example has no built-in accounts or persistent server drafts. The browser
keeps an unsent draft; the server always rebuilds a proposal from the current
canonical YAML before previewing or publishing it.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import io
import json
import logging
import os
import posixpath
import re
import secrets
import tempfile
import threading
import time
from urllib.parse import quote
from importlib.metadata import version
from pathlib import Path

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from trikedb import TrikeDB

ROOT = Path(__file__).resolve().parent
GRAPH = Path(os.environ.get("GRAPH_FILE", ROOT / "demo.yaml")).resolve()
STATE_DIR = Path(os.environ.get("STATE_DIR", "/state"))
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
SETUP_TOKEN = os.environ.get("SETUP_TOKEN", "")
REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "")
REPO_FILE = os.environ.get("GITHUB_GRAPH_PATH", "")
EDITOR_TOKEN = os.environ.get("EDITOR_TOKEN", "") or SETUP_TOKEN
APP_ID = os.environ.get("GITHUB_APP_ID", "")
INSTALLATION_ID = os.environ.get("GITHUB_INSTALLATION_ID", "")
KEY_FILE = os.environ.get("GITHUB_APP_PRIVATE_KEY_FILE", "")
APP_SLUG = ""
GITHUB_API = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{1,119}$")
UUID_URN_ID = re.compile(r"^urn:uuid:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FILE = re.compile(r"^[A-Za-z0-9_./-]+\.ya?ml$")
PLAYBOOK_FILE = re.compile(r"^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9_./-]+\.md$")
yaml = YAML(typ="rt")
yaml.preserve_quotes = True
yaml.width = 120
YAML_LOCK = threading.RLock()
app = FastAPI(title="TrikeDB ontology editor example", docs_url=None, redoc_url=None)
logger = logging.getLogger(__name__)


def load_yaml(text: str):
    """Load YAML through the shared round-trip parser without thread races."""
    with YAML_LOCK:
        return yaml.load(text)


def dump_yaml(document, stream) -> None:
    """Serialize YAML through the shared round-trip parser without thread races."""
    with YAML_LOCK:
        yaml.dump(document, stream)


def _graph_sections(document: dict) -> tuple[dict, bool]:
    """Return the graph section map and whether it is under ``ontology``."""
    ontology = document.get("ontology")
    if not isinstance(ontology, dict):
        return document, False
    graph_keys = {"nodes", "triples", "workflows", "mappings"}
    nested = bool(graph_keys.intersection(ontology)) or (
        "predicates" in ontology
        and not graph_keys.intersection(document)
    )
    return (ontology, True) if nested else (document, False)


def _editor_graph(document: dict) -> dict:
    """Keep the browser JSON contract flat while YAML stays ontology-rooted."""
    sections, _ = _graph_sections(document)
    graph = {
        "ontology": {"predicates": sections.get("predicates", {})}
        if sections is not document
        else document.get("ontology", {}),
        "nodes": sections.get("nodes", {}),
        "triples": sections.get("triples", []),
        "workflows": sections.get("workflows", {}),
        "mappings": sections.get("mappings", {}),
    }
    # The browser editor displays step labels/descriptions beside the workflow
    # references. In YAML, those fields live on the declared ontology nodes.
    for workflow in graph["workflows"].values():
        for step in workflow.get("steps", []):
            if isinstance(step.get("next"), str):
                step["next"] = [step["next"]]
            node = graph["nodes"].get(step.get("id"), {})
            for key in ("label", "description", "agent"):
                if key in node:
                    step[key] = node[key]
    return graph


def _nest_graph_document(document: dict) -> dict:
    """Move legacy graph sections into ontology without changing their values."""
    sections, nested = _graph_sections(document)
    if nested:
        return document
    old = document.get("ontology")
    predicates = old.get("predicates", old) if isinstance(old, dict) else CommentedMap()
    ontology = CommentedMap()
    ontology["predicates"] = predicates
    for key in ("nodes", "triples", "workflows", "mappings"):
        if key in document:
            ontology[key] = document.pop(key)
    document["ontology"] = ontology
    return document


@app.middleware("http")
async def private_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def load_saved_config():
    global REPOSITORY, REPO_FILE, APP_ID, INSTALLATION_ID, KEY_FILE, APP_SLUG
    config_file = STATE_DIR / "github.json"
    if config_file.exists():
        saved = json.loads(config_file.read_text(encoding="utf-8"))
        REPOSITORY = saved["repository"]
        REPO_FILE = saved["graph_path"]
        APP_ID = str(saved["app_id"])
        INSTALLATION_ID = str(saved.get("installation_id", ""))
        KEY_FILE = str(STATE_DIR / "github-app.pem")
        APP_SLUG = saved["app_slug"]


load_saved_config()


def private_write(path: Path, content: str):
    """Atomically replace a secret or setup record, never exposing a 0644 window."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=STATE_DIR, prefix=".private-", delete=False
    ) as handle:
        staging = Path(handle.name)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(staging, 0o600)
    staging.replace(path)


def save_config():
    target = STATE_DIR / "github.json"
    private_write(
        target,
        json.dumps(
            {
                "repository": REPOSITORY,
                "graph_path": REPO_FILE,
                "app_id": APP_ID,
                "installation_id": INSTALLATION_ID,
                "app_slug": APP_SLUG,
            }
        ),
    )


class Proposal(BaseModel):
    base_sha: str = Field(min_length=40, max_length=64)
    operations: list[dict] = Field(min_length=1, max_length=30)
    source: str = Field(min_length=1, max_length=1000)
    reason: str = Field(min_length=5, max_length=2000)
    preview_hash: str | None = None
    workspace: str | None = None


class SetupStart(BaseModel):
    repository: str
    graph_path: str


def configured() -> bool:
    safe_file = bool(FILE.fullmatch(REPO_FILE)) and all(
        part not in ("", ".", "..") for part in REPO_FILE.split("/")
    )
    return all(
        (
            REPO.fullmatch(REPOSITORY),
            safe_file,
            EDITOR_TOKEN,
            APP_ID,
            INSTALLATION_ID,
            KEY_FILE,
            Path(KEY_FILE).is_file() if KEY_FILE else False,
        )
    )


def require_editor(request: Request):
    if not EDITOR_TOKEN or not secrets.compare_digest(
        request.headers.get("x-editor-token", ""), EDITOR_TOKEN
    ):
        raise HTTPException(403, "Editor token required")
    origin = request.headers.get("origin")
    expected_origin = (
        PUBLIC_BASE_URL or f"{request.url.scheme}://{request.headers.get('host')}"
    )
    if origin and origin != expected_origin:
        raise HTTPException(403, "Cross-origin write refused")


def require_setup(request: Request):
    if (
        not SETUP_TOKEN
        or len(SETUP_TOKEN) < 24
        or not secrets.compare_digest(
            request.headers.get("x-setup-token", ""), SETUP_TOKEN
        )
    ):
        raise HTTPException(403, "Setup token required")
    if not PUBLIC_BASE_URL or not PUBLIC_BASE_URL.startswith(
        ("https://", "http://localhost:", "http://127.0.0.1:")
    ):
        raise HTTPException(400, "PUBLIC_BASE_URL must be HTTPS or local loopback")
    origin = request.headers.get("origin")
    if origin and origin != PUBLIC_BASE_URL:
        raise HTTPException(403, "Cross-origin setup refused")


def git_request(token: str, method: str, path: str, body: dict | None = None, *, allow_not_found: bool = False):
    with httpx.Client(timeout=20) as client:
        response = client.request(
            method,
            f"{GITHUB_API}/repos/{REPOSITORY}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
                "User-Agent": "trikedb-review-example",
            },
            json=body,
        )
    if response.status_code == 404 and allow_not_found:
        return None
    if response.status_code >= 400:
        raise HTTPException(502, f"GitHub request failed ({response.status_code})")
    return response.json() if response.content else None


def installation_token() -> str:
    key = Path(KEY_FILE).read_text(encoding="utf-8")
    now = int(time.time())
    assertion = jwt.encode(
        {"iat": now - 30, "exp": now + 540, "iss": APP_ID}, key, algorithm="RS256"
    )
    with httpx.Client(timeout=20) as client:
        response = client.post(
            f"{GITHUB_API}/app/installations/{INSTALLATION_ID}/access_tokens",
            headers={
                "Authorization": f"Bearer {assertion}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
                "User-Agent": "trikedb-review-example",
            },
            json={
                "repositories": [REPOSITORY.split("/", 1)[1]],
                "permissions": {"contents": "write", "pull_requests": "write"},
            },
        )
    if response.status_code >= 400:
        raise HTTPException(
            502, f"GitHub App authorization failed ({response.status_code})"
        )
    return response.json()["token"]


def app_token() -> str:
    now = int(time.time())
    return jwt.encode(
        {"iat": now - 30, "exp": now + 540, "iss": APP_ID},
        Path(KEY_FILE).read_text(encoding="utf-8"),
        algorithm="RS256",
    )


@app.get("/api/setup/status")
def setup_status():
    return {
        "enabled": bool(SETUP_TOKEN and len(SETUP_TOKEN) >= 24 and PUBLIC_BASE_URL),
        "registered": bool(APP_ID and KEY_FILE),
        "connected": configured(),
        "install_url": f"https://github.com/apps/{APP_SLUG}/installations/new"
        if APP_SLUG
        else None,
    }


@app.post("/api/setup/start")
def setup_start(data: SetupStart, request: Request):
    require_setup(request)
    if configured() or APP_ID:
        raise HTTPException(409, "A GitHub App is already registered")
    if (
        not REPO.fullmatch(data.repository)
        or not FILE.fullmatch(data.graph_path)
        or any(part in ("", ".", "..") for part in data.graph_path.split("/"))
    ):
        raise HTTPException(400, "Invalid repository or YAML path")
    pending = {
        "state": secrets.token_urlsafe(32),
        "repository": data.repository,
        "graph_path": data.graph_path,
        "created": int(time.time()),
    }
    pending_file = STATE_DIR / "pending.json"
    private_write(pending_file, json.dumps(pending))
    owner = data.repository.split("/", 1)[0]
    manifest = {
        "name": f"trikedb-review-{owner.lower()}",
        "url": PUBLIC_BASE_URL,
        "redirect_url": f"{PUBLIC_BASE_URL}/api/setup/callback",
        "hook_attributes": {
            "url": f"{PUBLIC_BASE_URL}/api/github/webhook",
            "active": False,
        },
        "public": False,
        "default_events": [],
        "default_permissions": {"contents": "write", "pull_requests": "write"},
    }
    return {
        "url": f"https://github.com/organizations/{owner}/settings/apps/new?state={pending['state']}",
        "personal_url": f"https://github.com/settings/apps/new?state={pending['state']}",
        "manifest": manifest,
    }


@app.get("/api/setup/callback")
def setup_callback(code: str, state: str):
    pending_file = STATE_DIR / "pending.json"
    if not pending_file.exists():
        raise HTTPException(400, "No pending registration")
    pending = json.loads(pending_file.read_text(encoding="utf-8"))
    if time.time() - pending["created"] > 3600 or not secrets.compare_digest(
        state, pending["state"]
    ):
        raise HTTPException(400, "Registration state expired or invalid")
    with httpx.Client(timeout=20) as client:
        response = client.post(
            f"{GITHUB_API}/app-manifests/{code}/conversions",
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
                "User-Agent": "trikedb-review-example",
            },
        )
    if response.status_code >= 400:
        raise HTTPException(502, f"GitHub registration failed ({response.status_code})")
    registration = response.json()
    global REPOSITORY, REPO_FILE, APP_ID, APP_SLUG, KEY_FILE
    REPOSITORY, REPO_FILE = pending["repository"], pending["graph_path"]
    APP_ID, APP_SLUG = str(registration["id"]), registration["slug"]
    KEY_FILE = str(STATE_DIR / "github-app.pem")
    key_path = Path(KEY_FILE)
    private_write(key_path, registration["pem"])
    save_config()
    pending_file.unlink(missing_ok=True)
    return RedirectResponse("/?setup=registered", status_code=303)


@app.post("/api/setup/finish")
def setup_finish(request: Request):
    require_setup(request)
    if not APP_ID or not KEY_FILE or not REPO.fullmatch(REPOSITORY):
        raise HTTPException(409, "Register a GitHub App first")
    with httpx.Client(timeout=20) as client:
        response = client.get(
            f"{GITHUB_API}/repos/{REPOSITORY}/installation",
            headers={
                "Authorization": f"Bearer {app_token()}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
                "User-Agent": "trikedb-review-example",
            },
        )
    if response.status_code >= 400:
        raise HTTPException(409, "Install the App on the selected repository first")
    global INSTALLATION_ID
    previous_installation = INSTALLATION_ID
    INSTALLATION_ID = str(response.json()["id"])
    try:
        canonical()  # Check that the App can read the chosen YAML on main.
    except Exception:
        INSTALLATION_ID = previous_installation
        raise
    save_config()
    return {"connected": True, "repository": REPOSITORY, "graph_path": REPO_FILE}


def _repo_path(path: str) -> str:
    if not FILE.fullmatch(path) or any(
        part in ("", ".", "..") for part in path.split("/")
    ):
        raise HTTPException(400, "Invalid graph path")
    return path


def canonical(path: str | None = None) -> tuple[str, str, str | None]:
    path = path or (REPO_FILE if configured() else GRAPH.name)
    if configured():
        token = installation_token()
        item = git_request(token, "GET", f"/contents/{_repo_path(path)}?ref=main")
        return base64.b64decode(item["content"]).decode("utf-8"), item["sha"], token
    local_path = GRAPH if not path or path == GRAPH.name else (GRAPH.parent / path).resolve()
    if not local_path.is_relative_to(GRAPH.parent):
        raise HTTPException(400, "Graph path must stay beside the workspace manifest")
    text = local_path.read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest(), None


def _workspace_entries(document: object) -> dict[str, str]:
    if not isinstance(document, dict) or not isinstance(document.get("graphs"), dict):
        return {}
    entries = document["graphs"]
    if not entries or not all(
        isinstance(name, str) and isinstance(path, str) for name, path in entries.items()
    ):
        raise HTTPException(400, "Workspace graphs must map names to YAML paths")
    return {name: _repo_path(posixpath.normpath(path)) for name, path in entries.items()}


def _selected_graph_path(workspace: str | None) -> tuple[str, dict[str, str]]:
    manifest_path = REPO_FILE if configured() else GRAPH.name
    if not workspace:
        return manifest_path, {}
    manifest_text, _, _ = canonical(manifest_path)
    entries = _workspace_entries(load_yaml(manifest_text))
    if not entries:
        raise HTTPException(400, "This graph does not define workspaces")
    key = workspace
    if key not in entries:
        raise HTTPException(400, "Unknown workspace")
    base = posixpath.dirname(manifest_path)
    selected_path = posixpath.normpath(posixpath.join(base, entries[key]))
    return _repo_path(selected_path), entries


def _workspace_list(entries: dict[str, str], manifest_path: str) -> list[dict[str, str]]:
    base = posixpath.dirname(manifest_path)
    return [
        {
            "id": name,
            "label": name.replace("-", " ").replace("_", " ").title(),
            "file": posixpath.normpath(posixpath.join(base, path)),
        }
        for name, path in entries.items()
    ]


def _repo_resource_path(graph_path: str, reference: str, workspace_scoped: bool) -> str:
    if not workspace_scoped:
        return reference
    return posixpath.normpath(posixpath.join(posixpath.dirname(graph_path), reference))


def _require_id(value: object, name: str) -> str:
    if not isinstance(value, str) or not (ID.fullmatch(value) or UUID_URN_ID.fullmatch(value)):
        raise HTTPException(400, f"Invalid {name}")
    return value


def _text(value: object, name: str, limit: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise HTTPException(400, f"Invalid {name}")
    return value.strip()


def _playbook_paths(original: str, proposal: Proposal | None = None) -> set[str]:
    document = load_yaml(original)
    sections, _ = _graph_sections(document) if isinstance(document, dict) else ({}, False)
    nodes = sections.get("nodes", {})
    triples = sections.get("triples", [])
    for operation in proposal.operations if proposal else ():
        if operation.get("kind") != "node":
            continue
        node_id = operation.get("id")
        if operation.get("action") == "remove":
            nodes.pop(node_id, None)
        elif operation.get("type") in {"playbook", "skill"}:
            node = nodes.setdefault(node_id, {})
            node["type"] = operation.get("type")
            node["path"] = operation.get("path", node.get("path"))
        elif operation.get("action") == "update" and nodes.get(node_id, {}).get("type") in {"playbook", "skill"}:
            nodes[node_id]["type"] = operation.get("type")
    paths = {node.get("path") for node in nodes.values()
             if isinstance(node, dict) and node.get("type") in {"playbook", "skill"}}
    for path in paths:
        if not isinstance(path, str) or not PLAYBOOK_FILE.fullmatch(path):
            raise HTTPException(400, "Every Markdown resource needs a graph-relative .md file path")
    return paths


def _load_playbook_files(
    paths: set[str], token: str | None, *, allow_missing: set[str] | None = None,
    ref: str = "main",
    graph_path: str | None = None,
    workspace_scoped: bool = False,
) -> dict[str, str]:
    result = {}
    allow_missing = allow_missing or set()
    graph_path = graph_path or (REPO_FILE if configured() else GRAPH.name)
    root = (GRAPH.parent / posixpath.dirname(graph_path)).resolve()
    for reference in paths:
        if token:
            repo_resource_path = _repo_resource_path(graph_path, reference, workspace_scoped)
            item = git_request(
                token,
                "GET",
                f"/contents/{quote(repo_resource_path, safe='/')}?ref={quote(ref, safe='')}",
                allow_not_found=reference in allow_missing,
            )
            if item is None:
                result[reference] = ""
                continue
            if item.get("type") != "file" or item.get("encoding") != "base64":
                raise HTTPException(400, f"Playbook Markdown file is missing: {reference}")
            try:
                content = base64.b64decode(item["content"]).decode("utf-8")
            except (KeyError, UnicodeDecodeError, ValueError) as exc:
                raise HTTPException(400, f"Playbook Markdown must be UTF-8: {reference}") from exc
        else:
            path = (root / reference).resolve()
            if not path.is_relative_to(root):
                raise HTTPException(400, f"Playbook path must stay beside the graph: {reference}")
            if not path.is_file() and reference in allow_missing:
                result[reference] = ""
                continue
            if not path.is_file():
                raise HTTPException(400, f"Playbook Markdown file is missing: {reference}")
            content = path.read_text(encoding="utf-8")
        if len(content.encode("utf-8")) > 200_000:
            raise HTTPException(400, f"Playbook Markdown is too large: {reference}")
        result[reference] = content
    return result


def _playbook_content_changes(proposal: Proposal) -> dict[str, str]:
    changes = {}
    for operation in proposal.operations:
        if operation.get("kind") != "node" or operation.get("type") not in {"playbook", "skill"}:
            continue
        if "content" not in operation:
            continue
        path = operation.get("path")
        content = operation.get("content")
        if not isinstance(path, str) or not PLAYBOOK_FILE.fullmatch(path):
            raise HTTPException(400, "Playbook path must be a graph-relative .md file")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 200_000:
            raise HTTPException(400, "Playbook Markdown must contain text and stay under 200 KB")
        changes[path] = content
    return changes


def apply_operations(original: str, proposal: Proposal, playbook_files: dict[str, str] | None = None) -> str:
    document = load_yaml(original)
    if not isinstance(document, dict):
        raise HTTPException(409, "Graph YAML must be a mapping")
    sections, _ = _graph_sections(document)
    nodes = sections.setdefault("nodes", {})
    triples = sections.setdefault("triples", [])
    workflows = sections.setdefault("workflows", {})
    ontology = document.get("ontology", {})
    predicates = (sections.get("predicates", {}) if sections is not document
                  else ontology.get("predicates", ontology))
    if not all(
        isinstance(x, dict) for x in (nodes, workflows, predicates)
    ) or not isinstance(triples, list):
        raise HTTPException(409, "Unsupported graph document")
    for operation in proposal.operations:
        if not isinstance(operation, dict):
            raise HTTPException(400, "Invalid operation")
        kind = operation.get("kind")
        action = operation.get("action")
        if kind == "node" and action in ("create", "update", "remove"):
            node_id = _require_id(operation.get("id"), "node ID")
            if action == "remove":
                if node_id not in nodes:
                    raise HTTPException(409, "Node is missing")
                if nodes[node_id].get("type") in {"playbook", "skill"}:
                    triples[:] = [edge for edge in triples if edge.get("o") != node_id and edge.get("s") != node_id]
                elif any(
                    edge.get("s") == node_id or edge.get("o") == node_id
                    for edge in triples
                ):
                    raise HTTPException(409, "Remove this node's relationships first")
                del nodes[node_id]
                continue
            if (node_id in nodes) != (action == "update"):
                raise HTTPException(409, "Node existence changed")
            value = nodes.get(node_id, {})
            previous_type = value.get("type")
            value["type"] = _require_id(operation.get("type"), "node type")
            value["label"] = _text(operation.get("label"), "node label")
            value["description"] = str(operation.get("description") or "")[:4000]
            if value["type"] == "playbook":
                path = _text(operation.get("path"), "playbook path", 240)
                if not PLAYBOOK_FILE.fullmatch(path):
                    raise HTTPException(400, "Playbook path must be a relative .md file without parent traversal")
                priority = operation.get("priority")
                if type(priority) is not int or not 0 <= priority <= 100:
                    raise HTTPException(400, "Playbook priority must be an integer from 0 to 100")
                scope = operation.get("scope")
                if scope not in ("global", "workflow"):
                    raise HTTPException(400, "Playbook scope must be global or workflow")
                value["path"] = path
                value["priority"] = priority
                value.pop("content", None)
                if scope == "global":
                    value["scope"] = "global"
                else:
                    value.pop("scope", None)
            elif value["type"] == "skill":
                path = _text(operation.get("path"), "skill path", 240)
                if not PLAYBOOK_FILE.fullmatch(path) or Path(path).name != "SKILL.md":
                    raise HTTPException(400, "Skill path must be a relative SKILL.md file without parent traversal")
                priority = operation.get("priority")
                if type(priority) is not int or not 0 <= priority <= 100:
                    raise HTTPException(400, "Skill priority must be an integer from 0 to 100")
                value["path"] = path
                value["priority"] = priority
                value.pop("scope", None)
            elif value["type"] == "mcp_server":
                # The graph stores the server identity and purpose only.
                # Its live MCP client supplies the complete tool catalog at runtime.
                for key in ("path", "scope", "priority"):
                    value.pop(key, None)
                value.pop("tools", None)
            elif previous_type == "playbook":
                for key in ("path", "scope", "priority"):
                    value.pop(key, None)
            elif previous_type == "skill":
                for key in ("path", "priority"):
                    value.pop(key, None)
            elif previous_type == "mcp_server":
                value.pop("tools", None)
            value["prov"] = proposal.source.strip()
            nodes[node_id] = value
        elif kind == "edge" and action in ("add", "remove"):
            source = _require_id(operation.get("s"), "subject")
            predicate = _require_id(operation.get("p"), "predicate")
            target = _require_id(operation.get("o"), "object")
            if predicate not in predicates:
                raise HTTPException(400, "Undeclared relationship")
            found = [
                index
                for index, edge in enumerate(triples)
                if edge.get("s") == source
                and edge.get("p") == predicate
                and edge.get("o") == target
            ]
            if action == "add":
                step_ids = {
                    step.get("id")
                    for workflow in workflows.values()
                    for step in workflow.get("steps", [])
                }
                if (
                    found
                    or (source not in nodes and source not in step_ids)
                    or target not in nodes
                ):
                    raise HTTPException(
                        409, "Relationship exists or an endpoint is missing"
                    )
                edge = {
                    "s": source,
                    "p": predicate,
                    "o": target,
                    "prov": proposal.source.strip(),
                }
                note = operation.get("note", "")
                if not isinstance(note, str) or len(note) > 1000:
                    raise HTTPException(400, "Relationship note must be at most 1000 characters")
                if note.strip():
                    edge["note"] = note.strip()
                triples.append(edge)
            else:
                if len(found) != 1:
                    raise HTTPException(409, "Relationship is missing or ambiguous")
                del triples[found[0]]
        elif kind == "workflow" and action in ("create", "update"):
            workflow_id = _require_id(operation.get("id"), "workflow ID")
            if (workflow_id in workflows) != (action == "update"):
                raise HTTPException(409, "Workflow existence changed")
            value = workflows.get(workflow_id, {})
            value["label"] = _text(operation.get("label"), "workflow label")
            value["summary"] = _text(operation.get("summary"), "workflow summary", 1000)
            value.setdefault("steps", [])
            workflows[workflow_id] = value
            if "playbooks" in operation:
                selected_playbooks = operation["playbooks"]
                if not isinstance(selected_playbooks, list) or len(selected_playbooks) > 100:
                    raise HTTPException(400, "Invalid workflow Playbooks")
                playbook_predicate = next(
                    (name for name in ("READ_PLAYBOOK", "HAS_PLAYBOOK") if name in predicates),
                    None,
                )
                if selected_playbooks and playbook_predicate is None:
                    raise HTTPException(400, "Declare READ_PLAYBOOK before assigning workflow Playbooks")
                selected_playbooks = [_require_id(item, "Playbook ID") for item in selected_playbooks]
                if len(set(selected_playbooks)) != len(selected_playbooks):
                    raise HTTPException(400, "A Playbook can only be assigned once")
                for playbook_id in selected_playbooks:
                    if nodes.get(playbook_id, {}).get("type") != "playbook" or nodes[playbook_id].get("scope") == "global":
                        raise HTTPException(400, "Workflow Playbooks must reference non-global playbook nodes")
                triples[:] = [edge for edge in triples
                              if not (edge.get("s") == workflow_id and edge.get("p") in {"READ_PLAYBOOK", "HAS_PLAYBOOK"})]
                triples.extend({"s": workflow_id, "p": playbook_predicate, "o": playbook_id,
                                "prov": proposal.source.strip()}
                               for playbook_id in selected_playbooks)
        elif kind == "step" and action in ("create", "update", "remove"):
            workflow_id = _require_id(operation.get("workflow"), "workflow ID")
            step_id = _require_id(operation.get("id"), "step ID")
            if workflow_id not in workflows:
                raise HTTPException(409, "Workflow is missing")
            steps = workflows[workflow_id].setdefault("steps", [])
            found = [
                index for index, step in enumerate(steps) if step.get("id") == step_id
            ]
            if action == "create":
                if found:
                    raise HTTPException(409, "Step already exists")
                if step_id in nodes:
                    raise HTTPException(409, "Step node already exists")
                after = operation.get("after")
                prior = next((step for step in steps if step.get("id") == after), None)
                if steps and prior is None:
                    raise HTTPException(400, "Choose an existing step to insert after")
                inherited_next = list(prior.get("next", [])) if prior else []
                steps.append({"id": step_id})
                # Workflow steps are ontology nodes too. Keep the editor's
                # operation contract compact while ensuring nested YAML has an
                # explicit declaration for every referenced step.
                node = {
                    "type": "process_step",
                    "label": _text(operation.get("label"), "step label"),
                    "description": str(operation.get("description") or "")[:4000],
                }
                if operation.get("agent"):
                    if not isinstance(operation["agent"], dict):
                        raise HTTPException(400, "Invalid agent action")
                    node["agent"] = operation["agent"]
                nodes[step_id] = node
                found = [len(steps) - 1]
                if prior is not None:
                    prior["next"] = [step_id]
            elif len(found) != 1:
                raise HTTPException(409, "Step is missing or ambiguous")
            if action == "remove":
                del steps[found[0]]
                for step in steps:
                    if step_id in step.get("next", []):
                        step["next"].remove(step_id)
                triples[:] = [
                    edge
                    for edge in triples
                    if edge.get("s") != step_id and edge.get("o") != step_id
                ]
                nodes.pop(step_id, None)
            else:
                step = steps[found[0]]
                if step_id not in nodes:
                    raise HTTPException(409, "Step node is missing")
                nodes[step_id]["label"] = _text(operation.get("label"), "step label")
                nodes[step_id]["description"] = str(operation.get("description") or "")[:4000]
                if "agent" in operation:
                    if not isinstance(operation["agent"], dict):
                        raise HTTPException(400, "Invalid agent action")
                    if operation["agent"]:
                        nodes[step_id]["agent"] = operation["agent"]
                    else:
                        nodes[step_id].pop("agent", None)
                next_ids = operation.get("next", step.get("next", []))
                if action == "create" and not next_ids:
                    next_ids = inherited_next
                if not isinstance(next_ids, list) or len(next_ids) > 30:
                    raise HTTPException(400, "Invalid next steps")
                step["next"] = [_require_id(item, "next step") for item in next_ids]
        else:
            raise HTTPException(400, "Unsupported operation")
    _nest_graph_document(document)
    buffer = io.StringIO()
    dump_yaml(document, buffer)
    updated = buffer.getvalue()
    if playbook_files is None:
        paths = _playbook_paths(updated)
        existing_paths = _playbook_paths(original)
        playbook_files = _load_playbook_files(paths, None, allow_missing=paths - existing_paths)
    playbook_files.update(_playbook_content_changes(proposal))
    with tempfile.TemporaryDirectory() as directory:
        candidate = Path(directory) / "candidate.yaml"
        candidate.write_text(updated, encoding="utf-8")
        for reference, content in playbook_files.items():
            asset = (candidate.parent / reference).resolve()
            if not asset.is_relative_to(candidate.parent.resolve()):
                raise HTTPException(400, "Playbook path must stay beside the graph")
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_text(content, encoding="utf-8")
        try:
            graph = TrikeDB(candidate, validate_on_load=True)
            from trikedb.agent_workflow import _definition, _global_playbooks

            _global_playbooks(graph)
            from trikedb.agent_workflow import _read_skill_source
            for node_id in graph.nodes():
                skill = graph.node(node_id)
                if skill.get("type") == "skill":
                    _read_skill_source(skill, graph.path)
            candidate_doc = load_yaml(updated)
            candidate_sections, _ = _graph_sections(candidate_doc)
            for workflow_id in candidate_sections.get("workflows") or {}:
                _definition(graph, workflow_id)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, f"Invalid graph: {exc}") from exc
    if updated == original and not _playbook_content_changes(proposal):
        raise HTTPException(400, "No change")
    return updated


def prepare(proposal: Proposal):
    if not proposal.source.strip() or len(proposal.reason.strip()) < 5:
        raise HTTPException(
            400, "A source and reason of at least 5 characters are required"
        )
    graph_path, _ = _selected_graph_path(proposal.workspace)
    original, sha, token = canonical(graph_path)
    if proposal.base_sha != sha:
        raise HTTPException(409, "Canonical YAML changed. Reload before editing.")
    paths = _playbook_paths(original, proposal)
    existing_paths = _playbook_paths(original)
    new_paths = paths - existing_paths
    before_files = _load_playbook_files(
        paths, token, allow_missing=new_paths, graph_path=graph_path,
        workspace_scoped=bool(proposal.workspace),
    )
    playbook_files = {**before_files, **_playbook_content_changes(proposal)}
    updated = apply_operations(original, proposal, playbook_files)
    changed_files = {
        path: content for path, content in _playbook_content_changes(proposal).items()
        if before_files.get(path, "") != content
    }
    base_file_hashes = {
        path: hashlib.sha256(before_files.get(path, "").encode("utf-8")).hexdigest()
        for path in changed_files
    }
    digest = hashlib.sha256(
        json.dumps(
            {
                "sha": sha,
                "graph_path": graph_path,
                "updated": updated,
                "files": changed_files,
                "base_files": base_file_hashes,
                "source": proposal.source.strip(),
                "reason": proposal.reason.strip(),
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    diff = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{graph_path}",
            tofile=f"b/{graph_path}",
        )
    )
    for path, content in changed_files.items():
        diff += "".join(difflib.unified_diff(
            before_files.get(path, "").splitlines(keepends=True),
            content.splitlines(keepends=True),
            fromfile=f"a/{path}" if before_files.get(path) else "/dev/null",
            tofile=f"b/{path}",
        ))
    return updated, digest, diff, sha, token, changed_files, base_file_hashes, graph_path


@app.get("/")
def page():
    return FileResponse(ROOT / "index.html")


@app.get("/app.css")
def css():
    return FileResponse(ROOT / "app.css", media_type="text/css")


@app.get("/app.js")
def javascript():
    return FileResponse(ROOT / "app.js", media_type="text/javascript")


@app.get("/editor-domain.js")
def editor_domain_javascript():
    return FileResponse(ROOT / "editor_domain.js", media_type="text/javascript")


@app.get("/libs/{filename}")
def browser_library(filename: str):
    if filename not in {"fflate.js", "mammoth.browser.min.js"}:
        raise HTTPException(404, "Browser library not found")
    return FileResponse(ROOT / "libs" / filename, media_type="text/javascript")


@app.get("/logo.png")
def logo():
    return FileResponse(
        ROOT.parents[1] / "src" / "trikedb" / "trikedb-horizontal.png",
        media_type="image/png",
    )


@app.get("/api/meta")
def meta():
    return {"version": version("trikedb")}


@app.get("/api/state")
def state(request: Request):
    if configured():
        require_editor(request)
    manifest_path = REPO_FILE if configured() else GRAPH.name
    manifest_text, _, _ = canonical(manifest_path)
    entries = _workspace_entries(load_yaml(manifest_text))
    workspace = request.query_params.get("workspace")
    if not workspace:
        workspace = next(iter(entries), None)
    if workspace:
        graph_path, entries = _selected_graph_path(workspace)
    else:
        graph_path = manifest_path
    original, sha, token = canonical(graph_path)
    parsed = _editor_graph(load_yaml(original))
    playbook_files = _load_playbook_files(
        _playbook_paths(original), token, graph_path=graph_path,
        workspace_scoped=bool(workspace),
    )
    return {
        "sha": sha,
        "graph": json.loads(json.dumps(parsed)),
        "publishing": configured(),
        "file": graph_path,
        "workspace": workspace,
        "workspaces": _workspace_list(entries, manifest_path),
        "markdown_files": playbook_files,
    }


@app.get("/api/history")
def history(request: Request):
    if not configured():
        return {"commits": []}
    require_editor(request)
    graph_path, _ = _selected_graph_path(request.query_params.get("workspace"))
    commits = git_request(
        installation_token(), "GET", f"/commits?path={graph_path}&per_page=30"
    )
    return {
        "commits": [
            {
                "sha": entry["sha"],
                "message": entry["commit"]["message"].splitlines()[0][:200],
                "author": (entry["commit"].get("author") or {}).get("name")
                or "Unknown",
                "date": (entry["commit"].get("author") or {}).get("date") or "",
                "url": entry["html_url"],
            }
            for entry in commits
        ]
    }


@app.get("/api/pr-status")
def pr_status(request: Request, number: int):
    pull = graph_pull(request, number)
    return {
        "number": number,
        "state": "merged" if pull.get("merged_at") else pull.get("state"),
        "url": f"https://github.com/{REPOSITORY}/pull/{number}",
    }


def graph_pull(request: Request, number: int, *, open_only: bool = False):
    if not configured():
        raise HTTPException(503, "GitHub App is not connected")
    require_editor(request)
    if number < 1:
        raise HTTPException(400, "Invalid PR number")
    token = installation_token()
    pull = git_request(token, "GET", f"/pulls/{number}")
    base = pull.get("base") or {}
    if ((base.get("repo") or {}).get("full_name", "").lower() != REPOSITORY.lower()
            or base.get("ref") != "main"):
        raise HTTPException(404, "PR does not belong to this graph")
    if open_only and pull.get("state") != "open":
        raise HTTPException(409, "PR is no longer open")
    graph_path, _ = _selected_graph_path(request.query_params.get("workspace"))
    relevant_paths = _reviewable_graph_paths(
        token, graph_path, bool(request.query_params.get("workspace"))
    )
    files = github_pages(token, f"/pulls/{number}/files")
    if not any(file.get("filename") in relevant_paths for file in files):
        raise HTTPException(404, "PR does not change this graph or its Markdown resources")
    return pull


def github_pages(token: str, path: str) -> list[dict]:
    items = []
    separator = "&" if "?" in path else "?"
    for page in range(1, 6):
        batch = git_request(token, "GET", f"{path}{separator}per_page=100&page={page}")
        if not isinstance(batch, list):
            raise HTTPException(502, "Unexpected GitHub response")
        items.extend(batch)
        if len(batch) < 100:
            break
    return items


def _reviewable_graph_paths(
    token: str, graph_path: str, workspace_scoped: bool = False
) -> set[str]:
    source = git_request(token, "GET", f"/contents/{graph_path}?ref=main")
    if source.get("encoding") != "base64":
        raise HTTPException(502, "Could not read the canonical graph")
    canonical_text = base64.b64decode(source["content"]).decode("utf-8")
    resources = {
        _repo_resource_path(graph_path, path, workspace_scoped)
        for path in _playbook_paths(canonical_text)
    }
    return {graph_path, *resources}


@app.get("/api/reviewable-prs")
def reviewable_prs(request: Request):
    if not configured():
        raise HTTPException(503, "GitHub App is not connected")
    require_editor(request)
    token = installation_token()
    graph_path, _ = _selected_graph_path(request.query_params.get("workspace"))
    relevant_paths = _reviewable_graph_paths(
        token, graph_path, bool(request.query_params.get("workspace"))
    )
    pulls = github_pages(token, "/pulls?state=open&base=main")
    candidates = []
    for pull in pulls:
        base = pull.get("base") or {}
        if ((base.get("repo") or {}).get("full_name", "").lower() != REPOSITORY.lower()
                or base.get("ref") != "main"):
            continue
        files = github_pages(token, f"/pulls/{pull['number']}/files")
        if not relevant_paths.intersection(file.get("filename") for file in files):
            continue
        candidates.append({
            "number": pull["number"],
            "title": pull.get("title") or "",
            "url": pull.get("html_url") or "",
            "author": (pull.get("user") or {}).get("login", "Unknown"),
            "updated_at": pull.get("updated_at") or "",
            "draft": bool(pull.get("draft")),
            "head_repository": ((pull.get("head") or {}).get("repo") or {}).get("full_name"),
        })
    candidates.sort(key=lambda item: item["updated_at"], reverse=True)
    return {"pull_requests": candidates}


def suggestion_lines(body: str) -> list[str] | None:
    fences = re.findall(
        r"^```suggestion\s*\r?\n([\s\S]*?)^```[ \t]*$", body or "", re.MULTILINE
    )
    if len(fences) != 1:
        return None
    content = fences[0].removesuffix("\n").removesuffix("\r")
    return content.splitlines() if content else []


def suggested_yaml(source: str, comment: dict) -> str:
    replacement = suggestion_lines(comment.get("body", ""))
    start = comment.get("start_line") or comment.get("line")
    end = comment.get("line")
    if (
        replacement is None
        or not isinstance(start, int)
        or not isinstance(end, int)
        or start < 1
        or end < start
        or end - start > 79
        or comment.get("side") != "RIGHT"
        or (comment.get("start_line") and comment.get("start_side") != "RIGHT")
    ):
        raise HTTPException(400, "Suggestion cannot be applied automatically")
    lines = source.splitlines()
    if end > len(lines):
        raise HTTPException(409, "Suggestion line is no longer present")
    result = "\n".join(lines[: start - 1] + replacement + lines[end:])
    return result + ("\n" if source.endswith("\n") else "")


def prepared_suggestion(request: Request, number: int, comment_id: int):
    if comment_id < 1:
        raise HTTPException(400, "Invalid comment ID")
    pull = graph_pull(request, number, open_only=True)
    graph_path, _ = _selected_graph_path(request.query_params.get("workspace"))
    if ((pull.get("head") or {}).get("repo") or {}).get("full_name", "").lower() != REPOSITORY.lower():
        raise HTTPException(403, "Suggestions from fork PRs are read-only here")
    token = installation_token()
    comment = git_request(token, "GET", f"/pulls/comments/{comment_id}")
    if (
        comment.get("pull_request_url")
        != f"{GITHUB_API}/repos/{REPOSITORY}/pulls/{number}"
        or comment.get("path") != graph_path
        or comment.get("commit_id") != (pull.get("head") or {}).get("sha")
    ):
        raise HTTPException(
            409, "Suggestion is not on this graph at the current PR head"
        )
    head = pull["head"]
    file = git_request(token, "GET", f"/contents/{graph_path}?ref={head['sha']}")
    source = base64.b64decode(file["content"]).decode("utf-8")
    updated = suggested_yaml(source, comment)
    if updated == source:
        raise HTTPException(400, "Suggestion makes no change")
    try:
        referenced_playbooks = _playbook_paths(updated)
    except (ValueError, TypeError, AttributeError, YAMLError) as exc:
        raise HTTPException(400, f"Invalid suggested graph: {exc}") from exc
    playbook_files = _load_playbook_files(
        referenced_playbooks, token, ref=head["sha"], graph_path=graph_path,
        workspace_scoped=bool(request.query_params.get("workspace")),
    )
    with tempfile.TemporaryDirectory() as directory:
        candidate = Path(directory) / "candidate.yaml"
        candidate.write_text(updated, encoding="utf-8")
        for reference, content in playbook_files.items():
            asset = (candidate.parent / reference).resolve()
            if not asset.is_relative_to(candidate.parent.resolve()):
                raise HTTPException(400, "Playbook path must stay beside the graph")
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_text(content, encoding="utf-8")
        try:
            graph = TrikeDB(candidate, validate_on_load=True)
            from trikedb.agent_workflow import _definition

            candidate_doc = load_yaml(updated)
            candidate_sections, _ = _graph_sections(candidate_doc)
            for workflow_id in candidate_sections.get("workflows") or {}:
                _definition(graph, workflow_id)
        except (ValueError, TypeError, AttributeError, YAMLError) as exc:
            raise HTTPException(400, f"Invalid suggested graph: {exc}") from exc
    digest = hashlib.sha256(
        json.dumps(
            {
                "number": number,
                "comment_id": comment_id,
                "head": head["sha"],
                "file_sha": file["sha"],
                "updated": updated,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    diff = "".join(
        difflib.unified_diff(
            source.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{graph_path}",
            tofile=f"b/{graph_path}",
        )
    )
    return token, pull, file, updated, digest, diff


@app.get("/api/pr-feedback")
def pr_feedback(request: Request, number: int):
    pull = graph_pull(request, number)
    graph_path, _ = _selected_graph_path(request.query_params.get("workspace"))
    token = installation_token()
    reviews = github_pages(token, f"/pulls/{number}/reviews")
    inline = github_pages(token, f"/pulls/{number}/comments")
    conversation = github_pages(token, f"/issues/{number}/comments")
    feedback = [
        *(
            {
                "kind": "review",
                "id": item["id"],
                "state": item.get("state"),
                "author": (item.get("user") or {}).get("login", "Unknown"),
                "body": item.get("body") or "",
                "at": item.get("submitted_at"),
                "url": item.get("html_url"),
            }
            for item in reviews
            if item.get("submitted_at") and item.get("state") != "PENDING"
        ),
        *(
            {
                "kind": "line",
                "id": item["id"],
                "author": (item.get("user") or {}).get("login", "Unknown"),
                "body": item.get("body") or "",
                "at": item.get("created_at"),
                "url": item.get("html_url"),
                "path": item.get("path"),
                "line": item.get("line") or item.get("original_line"),
                "can_apply_suggestion": bool(
                    pull.get("state") == "open"
                    and ((pull.get("head") or {}).get("repo") or {}).get("full_name", "").lower() == REPOSITORY.lower()
                    and item.get("path") == graph_path
                    and item.get("commit_id") == (pull.get("head") or {}).get("sha")
                    and isinstance(item.get("line"), int)
                    and item["line"] > 0
                    and suggestion_lines(item.get("body", "")) is not None
                    and item.get("side") == "RIGHT"
                    and (
                        not item.get("start_line") or item.get("start_side") == "RIGHT"
                    )
                ),
            }
            for item in inline
        ),
        *(
            {
                "kind": "conversation",
                "id": item["id"],
                "author": (item.get("user") or {}).get("login", "Unknown"),
                "body": item.get("body") or "",
                "at": item.get("created_at"),
                "url": item.get("html_url"),
            }
            for item in conversation
        ),
    ]
    feedback.sort(key=lambda item: item.get("at") or "")
    return {"number": number, "feedback": feedback}


class SuggestionRequest(BaseModel):
    number: int = Field(gt=0)
    comment_id: int = Field(gt=0)
    preview_hash: str | None = None


@app.post("/api/pr-suggestion-preview")
def suggestion_preview(body: SuggestionRequest, request: Request):
    _, _, _, _, digest, diff = prepared_suggestion(
        request, body.number, body.comment_id
    )
    return {"diff": diff, "preview_hash": digest}


@app.post("/api/pr-suggestion-apply")
def suggestion_apply(body: SuggestionRequest, request: Request):
    token, pull, file, updated, digest, _ = prepared_suggestion(
        request, body.number, body.comment_id
    )
    if not body.preview_hash or not secrets.compare_digest(body.preview_hash, digest):
        raise HTTPException(409, "Preview the current suggestion diff again")
    head = pull["head"]
    graph_path, _ = _selected_graph_path(request.query_params.get("workspace"))
    current = git_request(token, "GET", f"/git/ref/heads/{head['ref']}")
    if current["object"]["sha"] != head["sha"]:
        raise HTTPException(409, "PR changed; preview the suggestion again")
    written = git_request(
        token,
        "PUT",
        f"/contents/{graph_path}",
        {
            "message": f"docs(graph): apply review suggestion #{body.comment_id}",
            "content": base64.b64encode(updated.encode()).decode(),
            "sha": file["sha"],
            "branch": head["ref"],
        },
    )
    return {"url": pull.get("html_url"), "commit_sha": written["commit"]["sha"]}


@app.post("/api/preview")
def preview(proposal: Proposal, request: Request):
    if configured():
        require_editor(request)
    _, digest, diff, sha, _, _, _, _ = prepare(proposal)
    return {"base_sha": sha, "preview_hash": digest, "diff": diff}


@app.post("/api/pr")
def publish(proposal: Proposal, request: Request):
    if not configured():
        raise HTTPException(
            503, "Configure a GitHub App and editor token before publishing"
        )
    require_editor(request)
    updated, digest, _, sha, token, files, base_file_hashes, graph_path = prepare(proposal)
    if not proposal.preview_hash or not secrets.compare_digest(
        proposal.preview_hash, digest
    ):
        raise HTTPException(409, "Preview the current YAML diff before publishing")
    owner = REPOSITORY.split("/", 1)[0]
    branch = f"trikedb/review-{digest[:16]}"
    existing = git_request(token, "GET", f"/pulls?state=open&head={owner}:{branch}")
    if existing:
        return {"url": existing[0]["html_url"], "number": existing[0]["number"]}
    main = git_request(token, "GET", "/git/ref/heads/main")["object"]["sha"]
    current = git_request(token, "GET", f"/contents/{graph_path}?ref={main}")
    if current["sha"] != sha:
        raise HTTPException(409, "Canonical YAML changed after preview")
    file_objects = {}
    for path, expected_hash in base_file_hashes.items():
        file_object = git_request(
            token,
            "GET",
            f"/contents/{quote(_repo_resource_path(graph_path, path, bool(proposal.workspace)), safe='/')}?ref={main}",
            allow_not_found=True,
        )
        current_content = base64.b64decode(file_object["content"]).decode("utf-8") if file_object else ""
        actual_hash = hashlib.sha256(current_content.encode("utf-8")).hexdigest()
        if actual_hash != expected_hash:
            raise HTTPException(409, f"Playbook changed after preview: {path}")
        file_objects[path] = file_object
    git_request(
        token, "POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": main}
    )
    try:
        git_request(
            token,
            "PUT",
            f"/contents/{graph_path}",
            {
                "message": f"docs(graph): propose {graph_path} update",
                "content": base64.b64encode(updated.encode()).decode(),
                "sha": sha,
                "branch": branch,
            },
        )
        for path, content in files.items():
            file_object = file_objects[path]
            payload = {
                "message": f"docs(playbook): update {path}",
                "content": base64.b64encode(content.encode()).decode(),
                "branch": branch,
            }
            if file_object:
                payload["sha"] = file_object["sha"]
            git_request(
                token,
                "PUT",
                f"/contents/{quote(_repo_resource_path(graph_path, path, bool(proposal.workspace)), safe='/')}",
                payload,
            )
        pull = git_request(
            token,
            "POST",
            "/pulls",
            {
                "title": f"Graph proposal: {graph_path}",
                "head": branch,
                "base": "main",
                "draft": True,
                "body": f"Source: {proposal.source.strip()}\n\nReason: {proposal.reason.strip()}\n\nPreview SHA-256: {digest}",
            },
        )
    except Exception:
        try:
            git_request(token, "DELETE", f"/git/refs/heads/{branch}")
        except (HTTPException, httpx.HTTPError) as cleanup_error:
            logger.warning("Could not remove failed proposal branch: %s", cleanup_error)
        raise
    return {"url": pull["html_url"], "number": pull["number"]}
