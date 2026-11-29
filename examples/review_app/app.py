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
import re
import secrets
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from ruamel.yaml import YAML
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
ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{1,119}$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FILE = re.compile(r"^[A-Za-z0-9_./-]+\.ya?ml$")
yaml = YAML(typ="rt")
yaml.preserve_quotes = True
yaml.width = 120
app = FastAPI(title="TrikeDB ontology editor example", docs_url=None, redoc_url=None)
logger = logging.getLogger(__name__)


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


def git_request(token: str, method: str, path: str, body: dict | None = None):
    with httpx.Client(timeout=20) as client:
        response = client.request(
            method,
            f"{GITHUB_API}/repos/{REPOSITORY}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "trikedb-review-example",
            },
            json=body,
        )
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
                "X-GitHub-Api-Version": "2022-11-28",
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
                "X-GitHub-Api-Version": "2022-11-28",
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
                "X-GitHub-Api-Version": "2022-11-28",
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


def canonical() -> tuple[str, str, str | None]:
    if configured():
        token = installation_token()
        item = git_request(token, "GET", f"/contents/{REPO_FILE}?ref=main")
        return base64.b64decode(item["content"]).decode("utf-8"), item["sha"], token
    text = GRAPH.read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest(), None


def _require_id(value: object, name: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise HTTPException(400, f"Invalid {name}")
    return value


def _text(value: object, name: str, limit: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise HTTPException(400, f"Invalid {name}")
    return value.strip()


def apply_operations(original: str, proposal: Proposal) -> str:
    document = yaml.load(original)
    if not isinstance(document, dict):
        raise HTTPException(409, "Graph YAML must be a mapping")
    nodes = document.setdefault("nodes", {})
    triples = document.setdefault("triples", [])
    workflows = document.setdefault("workflows", {})
    predicates = document.get("ontology", {}).get("predicates", {})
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
                if any(
                    edge.get("s") == node_id or edge.get("o") == node_id
                    for edge in triples
                ):
                    raise HTTPException(409, "Remove this node's relationships first")
                del nodes[node_id]
                continue
            if (node_id in nodes) != (action == "update"):
                raise HTTPException(409, "Node existence changed")
            value = nodes.get(node_id, {})
            value["type"] = _require_id(operation.get("type"), "node type")
            value["label"] = _text(operation.get("label"), "node label")
            value["description"] = str(operation.get("description") or "")[:4000]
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
                triples.append(
                    {
                        "s": source,
                        "p": predicate,
                        "o": target,
                        "prov": proposal.source.strip(),
                    }
                )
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
                after = operation.get("after")
                prior = next((step for step in steps if step.get("id") == after), None)
                if steps and prior is None:
                    raise HTTPException(400, "Choose an existing step to insert after")
                inherited_next = list(prior.get("next", [])) if prior else []
                steps.append({"id": step_id})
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
            else:
                step = steps[found[0]]
                step["label"] = _text(operation.get("label"), "step label")
                step["description"] = str(operation.get("description") or "")[:4000]
                if "agent" in operation:
                    if not isinstance(operation["agent"], dict):
                        raise HTTPException(400, "Invalid agent action")
                    if operation["agent"]:
                        step["agent"] = operation["agent"]
                    else:
                        step.pop("agent", None)
                next_ids = operation.get("next", [])
                if action == "create" and not next_ids:
                    next_ids = inherited_next
                if not isinstance(next_ids, list) or len(next_ids) > 30:
                    raise HTTPException(400, "Invalid next steps")
                step["next"] = [_require_id(item, "next step") for item in next_ids]
        else:
            raise HTTPException(400, "Unsupported operation")
    buffer = io.StringIO()
    yaml.dump(document, buffer)
    updated = buffer.getvalue()
    with tempfile.TemporaryDirectory() as directory:
        candidate = Path(directory) / "candidate.yaml"
        candidate.write_text(updated, encoding="utf-8")
        try:
            graph = TrikeDB(candidate, validate_on_load=True)
            from trikedb.agent_workflow import _definition

            for workflow_id in document.get("workflows") or {}:
                _definition(graph, workflow_id)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, f"Invalid graph: {exc}") from exc
    if updated == original:
        raise HTTPException(400, "No change")
    return updated


def prepare(proposal: Proposal):
    if not proposal.source.strip() or len(proposal.reason.strip()) < 5:
        raise HTTPException(
            400, "A source and reason of at least 5 characters are required"
        )
    original, sha, token = canonical()
    if proposal.base_sha != sha:
        raise HTTPException(409, "Canonical YAML changed. Reload before editing.")
    updated = apply_operations(original, proposal)
    digest = hashlib.sha256(
        json.dumps(
            {
                "sha": sha,
                "updated": updated,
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
            fromfile=f"a/{REPO_FILE or GRAPH.name}",
            tofile=f"b/{REPO_FILE or GRAPH.name}",
        )
    )
    return updated, digest, diff, sha, token


@app.get("/")
def page():
    return FileResponse(ROOT / "index.html")


@app.get("/app.css")
def css():
    return FileResponse(ROOT / "app.css", media_type="text/css")


@app.get("/app.js")
def javascript():
    return FileResponse(ROOT / "app.js", media_type="text/javascript")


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
    original, sha, _ = canonical()
    parsed = yaml.load(original)
    return {
        "sha": sha,
        "graph": json.loads(json.dumps(parsed)),
        "publishing": configured(),
        "file": REPO_FILE or GRAPH.name,
    }


@app.get("/api/history")
def history(request: Request):
    if not configured():
        return {"commits": []}
    require_editor(request)
    commits = git_request(
        installation_token(), "GET", f"/commits?path={REPO_FILE}&per_page=30"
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
    pull = git_request(installation_token(), "GET", f"/pulls/{number}")
    base = pull.get("base") or {}
    head = pull.get("head") or {}
    if not (
        (base.get("repo") or {}).get("full_name", "").lower() == REPOSITORY.lower()
        and base.get("ref") == "main"
        and pull.get("title") == f"Graph proposal: {REPO_FILE}"
        and re.fullmatch(r"trikedb/review-[0-9a-f]{16}", head.get("ref") or "")
    ):
        raise HTTPException(404, "PR does not belong to this graph")
    if open_only and pull.get("state") != "open":
        raise HTTPException(409, "PR is no longer open")
    if (
        open_only
        and (head.get("repo") or {}).get("full_name", "").lower() != REPOSITORY.lower()
    ):
        raise HTTPException(403, "PR branch is not in the connected repository")
    return pull


def github_pages(token: str, path: str) -> list[dict]:
    items = []
    for page in range(1, 6):
        batch = git_request(token, "GET", f"{path}?per_page=100&page={page}")
        if not isinstance(batch, list):
            raise HTTPException(502, "Unexpected GitHub response")
        items.extend(batch)
        if len(batch) < 100:
            break
    return items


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
    token = installation_token()
    comment = git_request(token, "GET", f"/pulls/comments/{comment_id}")
    if (
        comment.get("pull_request_url")
        != f"{GITHUB_API}/repos/{REPOSITORY}/pulls/{number}"
        or comment.get("path") != REPO_FILE
        or comment.get("commit_id") != (pull.get("head") or {}).get("sha")
    ):
        raise HTTPException(
            409, "Suggestion is not on this graph at the current PR head"
        )
    head = pull["head"]
    file = git_request(token, "GET", f"/contents/{REPO_FILE}?ref={head['sha']}")
    source = base64.b64decode(file["content"]).decode("utf-8")
    updated = suggested_yaml(source, comment)
    if updated == source:
        raise HTTPException(400, "Suggestion makes no change")
    with tempfile.TemporaryDirectory() as directory:
        candidate = Path(directory) / "candidate.yaml"
        candidate.write_text(updated, encoding="utf-8")
        try:
            graph = TrikeDB(candidate, validate_on_load=True)
            from trikedb.agent_workflow import _definition

            for workflow_id in yaml.load(updated).get("workflows") or {}:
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
            fromfile=f"a/{REPO_FILE}",
            tofile=f"b/{REPO_FILE}",
        )
    )
    return token, pull, file, updated, digest, diff


@app.get("/api/pr-feedback")
def pr_feedback(request: Request, number: int):
    pull = graph_pull(request, number)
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
                    and item.get("path") == REPO_FILE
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
    current = git_request(token, "GET", f"/git/ref/heads/{head['ref']}")
    if current["object"]["sha"] != head["sha"]:
        raise HTTPException(409, "PR changed; preview the suggestion again")
    written = git_request(
        token,
        "PUT",
        f"/contents/{REPO_FILE}",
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
    _, digest, diff, sha, _ = prepare(proposal)
    return {"base_sha": sha, "preview_hash": digest, "diff": diff}


@app.post("/api/pr")
def publish(proposal: Proposal, request: Request):
    if not configured():
        raise HTTPException(
            503, "Configure a GitHub App and editor token before publishing"
        )
    require_editor(request)
    updated, digest, _, sha, token = prepare(proposal)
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
    current = git_request(token, "GET", f"/contents/{REPO_FILE}?ref={main}")
    if current["sha"] != sha:
        raise HTTPException(409, "Canonical YAML changed after preview")
    git_request(
        token, "POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": main}
    )
    try:
        git_request(
            token,
            "PUT",
            f"/contents/{REPO_FILE}",
            {
                "message": f"docs(graph): propose {REPO_FILE} update",
                "content": base64.b64encode(updated.encode()).decode(),
                "sha": sha,
                "branch": branch,
            },
        )
        pull = git_request(
            token,
            "POST",
            "/pulls",
            {
                "title": f"Graph proposal: {REPO_FILE}",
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
