"""Focused API checks for review and publishing boundaries."""

import hashlib
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from examples.review_app import app as module


class ReviewAppTests(unittest.TestCase):
    def setUp(self):
        self.graph_patch = patch.object(
            module, "GRAPH", Path(__file__).parent / "demo.yaml"
        )
        self.graph_patch.start()
        self.addCleanup(self.graph_patch.stop)
        self.client = TestClient(module.app)
        self.original = (Path(__file__).parent / "demo.yaml").read_text(
            encoding="utf-8"
        )
        self.sha = hashlib.sha256(self.original.encode()).hexdigest()
        self.proposal = {
            "base_sha": self.sha,
            "operations": [
                {
                    "kind": "step",
                    "action": "create",
                    "workflow": "daily-order-report",
                    "id": "archive-orders",
                    "after": "publish-report",
                    "label": "Archive orders",
                    "description": "Keep a copy",
                    "next": [],
                }
            ],
            "source": "Example guide",
            "reason": "Keep an audit copy",
        }

    def test_workspace_manifest_lists_and_selects_source_graphs(self):
        manifest = Path(__file__).parents[1] / "workspace_split" / "workspace.yaml"
        with (
            patch.object(module, "GRAPH", manifest),
            patch.object(module, "REPO_FILE", ""),
            patch.object(module, "configured", return_value=False),
        ):
            response = self.client.get("/api/state?workspace=product-design")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["workspace"], "product-design")
        self.assertEqual(body["file"], "design.yaml")
        self.assertEqual(len(body["workspaces"]), 9)
        self.assertIn("design-discovery", body["graph"]["workflows"])

    def test_workspace_selector_rejects_unknown_graphs(self):
        manifest = Path(__file__).parents[1] / "workspace_split" / "workspace.yaml"
        with (
            patch.object(module, "GRAPH", manifest),
            patch.object(module, "REPO_FILE", ""),
            patch.object(module, "configured", return_value=False),
        ):
            response = self.client.get("/api/state?workspace=not-a-workspace")

        self.assertEqual(response.status_code, 400)

    def test_github_rest_requests_pin_the_current_supported_api_version(self):
        response = type("Response", (), {
            "status_code": 200,
            "content": b"{}",
            "json": lambda self: {},
        })()
        with (
            patch.object(module, "REPOSITORY", "example-org/graph-repo"),
            patch.object(module.httpx, "Client") as client_factory,
        ):
            client = client_factory.return_value.__enter__.return_value
            client.request.return_value = response

            module.git_request("token", "GET", "/contents/graph.yaml")

        headers = client.request.call_args.kwargs["headers"]
        self.assertEqual(headers["X-GitHub-Api-Version"], "2026-03-10")

    def test_global_playbook_metadata_and_markdown_are_preserved(self):
        proposal = module.Proposal(
            base_sha=self.sha,
            operations=[
                {
                    "kind": "node",
                    "action": "create",
                    "id": "shared-policy",
                    "type": "playbook",
                    "label": "Shared policy",
                    "description": "Guidance delivered before workflow selection.",
                    "path": "playbooks/shared-policy.md",
                    "scope": "global",
                    "priority": 90,
                }
            ],
            source="Example documentation",
            reason="Add shared guidance",
        )
        updated = module.apply_operations(
            "ontology:\n  predicates: {}\n  nodes: {}\n  triples: []\n  workflows: {}\n",
            proposal,
            {"playbooks/shared-policy.md": "# Shared policy\n\nUse verified sources.\n"},
        )
        self.assertIn("type: playbook", updated)
        self.assertIn("scope: global", updated)
        self.assertIn("path: playbooks/shared-policy.md", updated)
        self.assertIn("priority: 90", updated)

    def test_assigning_playbooks_uses_declared_read_predicate(self):
        proposal = module.Proposal(
            base_sha=self.sha,
            operations=[
                {
                    "kind": "workflow",
                    "action": "update",
                    "id": "daily-order-report",
                    "label": "Daily order report",
                    "summary": "Check and publish the daily order report.",
                    "playbooks": ["order-review-playbook"],
                }
            ],
            source="Editor test",
            reason="Exercise declared playbook predicate",
        )
        saved = module.yaml.load(module.apply_operations(self.original, proposal))
        edges = saved["ontology"]["triples"]
        self.assertIn(
            {"s": "daily-order-report", "p": "READ_PLAYBOOK", "o": "order-review-playbook", "prov": "Editor test"},
            edges,
        )
        self.assertFalse(
            any(edge.get("p") == "HAS_PLAYBOOK" for edge in edges)
        )

    def test_unsafe_playbook_metadata_is_rejected(self):
        invalid_values = [
            ("../outside.md", 90, "global"),
            ("/tmp/outside.md", 90, "global"),
            ("playbooks/nope.txt", 90, "global"),
            ("playbooks/policy.md", 101, "global"),
            ("playbooks/policy.md", 1.5, "global"),
            ("playbooks/policy.md", 90, "unknown"),
        ]
        source = "ontology:\n  predicates: {}\n  nodes: {}\n  triples: []\n  workflows: {}\n"
        for path, priority, scope in invalid_values:
            with self.subTest(path=path, priority=priority, scope=scope):
                proposal = module.Proposal(
                    base_sha=self.sha,
                    operations=[
                        {
                            "kind": "node",
                            "action": "create",
                            "id": "shared-policy",
                            "type": "playbook",
                            "label": "Shared policy",
                            "path": path,
                            "scope": scope,
                            "priority": priority,
                        }
                    ],
                    source="Example documentation",
                    reason="Add shared guidance",
                )
                with self.assertRaises(module.HTTPException):
                    module.apply_operations(source, proposal)

    def test_preview_validates_connected_workflow_and_does_not_write(self):
        editor_graph = self.client.get("/api/state").json()["graph"]
        self.assertIn("daily-order-report", editor_graph["workflows"])
        self.assertNotIn("nodes", editor_graph["ontology"])
        response = self.client.post("/api/preview", json=self.proposal)
        self.assertEqual(response.status_code, 200)
        self.assertIn("archive-orders", response.json()["diff"])
        preview = module.apply_operations(
            self.original, module.Proposal(**self.proposal),
            module._load_playbook_files(module._playbook_paths(self.original), None),
        )
        import yaml as pyyaml
        saved = pyyaml.safe_load(preview)
        self.assertEqual(set(saved), {"ontology"})
        self.assertIn("archive-orders", {
            step["id"] for step in saved["ontology"]["workflows"]["daily-order-report"]["steps"]
        })
        self.assertEqual(
            set(saved["ontology"]["workflows"]["daily-order-report"]["steps"][-1]),
            {"id", "next"},
        )
        self.assertEqual(
            saved["ontology"]["nodes"]["archive-orders"]["type"], "process_step"
        )
        self.assertEqual(
            (Path(__file__).parent / "demo.yaml").read_text(encoding="utf-8"),
            self.original,
        )
        self.assertEqual(
            self.client.post(
                "/api/pr",
                json={**self.proposal, "preview_hash": response.json()["preview_hash"]},
            ).status_code,
            503,
        )

    def test_stale_canonical_is_rejected(self):
        response = self.client.post(
            "/api/preview", json={**self.proposal, "base_sha": "0" * 64}
        )
        self.assertEqual(response.status_code, 409)

    def test_step_action_contract_survives_editor_preview(self):
        operation = {
            **self.proposal["operations"][0],
            "agent": {
                "affects": [{"concept": "report-table", "operation": "create"}],
                "executor": {
                    "kind": "mcp",
                    "server": "example-service",
                    "tool": "archive_report",
                    "parameter_map": {"id": "report_id"},
                },
            },
        }
        response = self.client.post(
            "/api/preview", json={**self.proposal, "operations": [operation]}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("archive_report", response.json()["diff"])
        self.assertIn("report-table", response.json()["diff"])
        updated = module.apply_operations(
            self.original,
            module.Proposal(**{**self.proposal, "operations": [operation]}),
        )
        saved = module.yaml.load(updated)
        self.assertEqual(
            saved["ontology"]["nodes"]["archive-orders"]["agent"]["executor"]["tool"],
            "archive_report",
        )
        operation["agent"]["affects"][0]["concept"] = "missing-concept"
        response = self.client.post(
            "/api/preview", json={**self.proposal, "operations": [operation]}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("unknown affects concept", response.text)

    def test_node_deletion_requires_relationship_cleanup(self):
        proposal = {
            **self.proposal,
            "operations": [{"kind": "node", "action": "remove", "id": "order-form"}],
        }
        self.assertEqual(
            self.client.post("/api/preview", json=proposal).status_code, 409
        )
        proposal["operations"] = [
            {
                "kind": "edge",
                "action": "remove",
                "s": "intake-orders",
                "p": "USES",
                "o": "order-form",
            },
            {"kind": "node", "action": "remove", "id": "order-form"},
        ]
        response = self.client.post("/api/preview", json=proposal)
        self.assertEqual(response.status_code, 200)
        self.assertIn("order-form", response.json()["diff"])

    def test_connected_graph_requires_editor_token_even_for_read(self):
        with (
            patch.object(module, "configured", return_value=True),
            patch.object(module, "EDITOR_TOKEN", "editor-secret"),
            patch.object(module, "_load_playbook_files", return_value={}),
            patch.object(
                module,
                "canonical",
                return_value=(self.original, self.sha, "test-token"),
            ),
        ):
            self.assertEqual(self.client.get("/api/state").status_code, 403)
            response = self.client.get(
                "/api/state", headers={"X-Editor-Token": "editor-secret"}
            )
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("editor-secret", response.text)

    def test_version_matches_installed_package(self):
        from importlib.metadata import version

        self.assertEqual(
            self.client.get("/api/meta").json()["version"], version("trikedb")
        )

    def test_file_history_uses_selected_graph_and_editor_access(self):
        with (
            patch.object(module, "configured", return_value=True),
            patch.object(module, "EDITOR_TOKEN", "editor-secret"),
            patch.object(module, "PUBLIC_BASE_URL", ""),
            patch.object(module, "REPO_FILE", "ontology/example.yaml"),
            patch.object(module, "installation_token", return_value="test-token"),
            patch.object(
                module,
                "git_request",
                return_value=[
                    {
                        "sha": "a" * 40,
                        "html_url": "https://github.com/example-org/graph-repo/commit/"
                        + "a" * 40,
                        "commit": {
                            "message": "Update example graph\nExtra detail",
                            "author": {
                                "name": "Example author",
                                "date": "2026-11-01T00:00:00Z",
                            },
                        },
                    }
                ],
            ) as github,
        ):
            self.assertEqual(self.client.get("/api/history").status_code, 403)
            response = self.client.get(
                "/api/history", headers={"X-Editor-Token": "editor-secret"}
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json()["commits"][0]["message"], "Update example graph"
            )
            github.assert_called_once_with(
                "test-token", "GET", "/commits?path=ontology/example.yaml&per_page=30"
            )

    def test_pr_status_checks_ownership_and_survives_deleted_head_repository(self):
        pull = {
            "number": 27,
            "state": "closed",
            "merged_at": "2026-11-25T00:00:00Z",
            "title": "Graph proposal: ontology/example.yaml",
            "base": {"ref": "main", "repo": {"full_name": "example-org/graph-repo"}},
            "head": {"ref": "trikedb/review-0123456789abcdef", "repo": None},
        }
        import base64

        def fake_git(token, method, endpoint, body=None):
            if endpoint == "/pulls/27":
                return pull
            if endpoint == "/contents/ontology/example.yaml?ref=main":
                return {
                    "encoding": "base64",
                    "content": base64.b64encode(self.original.encode()).decode(),
                }
            if endpoint == "/pulls/27/files?per_page=100&page=1":
                return [{"filename": "ontology/example.yaml"}]
            raise AssertionError(endpoint)

        with (
            patch.object(module, "configured", return_value=True),
            patch.object(module, "EDITOR_TOKEN", "editor-secret"),
            patch.object(module, "REPOSITORY", "example-org/graph-repo"),
            patch.object(module, "REPO_FILE", "ontology/example.yaml"),
            patch.object(module, "installation_token", return_value="test-token"),
            patch.object(module, "git_request", side_effect=fake_git) as github,
        ):
            self.assertEqual(
                self.client.get("/api/pr-status?number=27").status_code, 403
            )
            headers = {"X-Editor-Token": "editor-secret"}
            response = self.client.get("/api/pr-status?number=27", headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["state"], "merged")
            self.assertEqual(
                response.json()["url"],
                "https://github.com/example-org/graph-repo/pull/27",
            )
            self.assertGreater(github.call_count, 1)
            pull["merged_at"] = None
            self.assertEqual(
                self.client.get("/api/pr-status?number=27", headers=headers).json()[
                    "state"
                ],
                "closed",
            )
            pull["state"] = "open"
            self.assertEqual(
                self.client.get("/api/pr-status?number=27", headers=headers).json()[
                    "state"
                ],
                "open",
            )
            pull["title"] = "Unrelated proposal"
            self.assertEqual(
                self.client.get(
                    "/api/pr-status?number=27", headers=headers
                ).status_code,
                200,
            )

    def test_review_suggestion_requires_current_head_and_preview_before_commit(self):
        path = "ontology/example.yaml"
        line = next(i for i, text in enumerate(self.original.splitlines(), 1)
                    if text.strip() == "label: Daily order report")
        pull = {
            "number": 27,
            "state": "open",
            "html_url": "https://github.com/example-org/graph-repo/pull/27",
            "title": f"Graph proposal: {path}",
            "base": {"ref": "main", "repo": {"full_name": "example-org/graph-repo"}},
            "head": {
                "ref": "trikedb/review-0123456789abcdef",
                "sha": "head-sha",
                "repo": {"full_name": "example-org/graph-repo"},
            },
        }
        comment = {
            "id": 31,
            "body": "```suggestion\n      label: Daily orders report\n```",
            "path": path,
            "line": line,
            "side": "RIGHT",
            "commit_id": "head-sha",
            "pull_request_url": "https://api.github.com/repos/example-org/graph-repo/pulls/27",
        }
        calls = []

        def fake_git(_token, method, endpoint, body=None, *, allow_not_found=False):
            calls.append((method, endpoint, body))
            if endpoint == "/pulls/27":
                return pull
            if endpoint == "/pulls/comments/31":
                return comment
            if endpoint == f"/contents/{path}?ref=main":
                import base64

                return {
                    "encoding": "base64",
                    "content": base64.b64encode(self.original.encode()).decode(),
                }
            if endpoint == f"/pulls/27/files?per_page=100&page=1":
                return [{"filename": path}]
            if endpoint.startswith("/contents/playbooks/") and endpoint.endswith("?ref=head-sha"):
                import base64

                relative = endpoint.removeprefix("/contents/").split("?", 1)[0]
                if allow_not_found:
                    return None
                content = (module.ROOT / relative).read_bytes()
                return {
                    "type": "file",
                    "encoding": "base64",
                    "content": base64.b64encode(content).decode(),
                }
            if endpoint == f"/contents/{path}?ref=head-sha":
                import base64

                return {
                    "sha": "file-sha",
                    "content": base64.b64encode(self.original.encode()).decode(),
                }
            if endpoint == "/git/ref/heads/trikedb/review-0123456789abcdef":
                return {"object": {"sha": "head-sha"}}
            if method == "PUT":
                return {"commit": {"sha": "new-sha"}}
            raise AssertionError(endpoint)

        with (
            patch.object(module, "configured", return_value=True),
            patch.object(module, "EDITOR_TOKEN", "editor-secret"),
            patch.object(module, "REPOSITORY", "example-org/graph-repo"),
            patch.object(module, "REPO_FILE", path),
            patch.object(module, "installation_token", return_value="test-token"),
            patch.object(module, "git_request", side_effect=fake_git),
        ):
            headers = {"X-Editor-Token": "editor-secret"}
            self.assertEqual(
                self.client.post(
                    "/api/pr-suggestion-preview", json={"number": 27, "comment_id": 31}
                ).status_code,
                403,
            )
            preview = self.client.post(
                "/api/pr-suggestion-preview",
                json={"number": 27, "comment_id": 31},
                headers=headers,
            )
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertIn("Daily orders report", preview.json()["diff"])
            stale = self.client.post(
                "/api/pr-suggestion-apply",
                json={"number": 27, "comment_id": 31, "preview_hash": "0" * 64},
                headers=headers,
            )
            self.assertEqual(stale.status_code, 409)
            self.assertFalse(any(method == "PUT" for method, _, _ in calls))
            comment["commit_id"] = "old-head"
            self.assertEqual(
                self.client.post(
                    "/api/pr-suggestion-apply",
                    json={
                        "number": 27,
                        "comment_id": 31,
                        "preview_hash": preview.json()["preview_hash"],
                    },
                    headers=headers,
                ).status_code,
                409,
            )
            comment["commit_id"] = "head-sha"
            applied = self.client.post(
                "/api/pr-suggestion-apply",
                json={
                    "number": 27,
                    "comment_id": 31,
                    "preview_hash": preview.json()["preview_hash"],
                },
                headers=headers,
            )
            self.assertEqual(applied.status_code, 200, applied.text)
            self.assertEqual(applied.json()["commit_sha"], "new-sha")
            self.assertEqual(sum(method == "PUT" for method, _, _ in calls), 1)
            comment["body"] = "```suggestion\n      label: [invalid\n```"
            self.assertEqual(
                self.client.post(
                    "/api/pr-suggestion-preview",
                    json={"number": 27, "comment_id": 31},
                    headers=headers,
                ).status_code,
                400,
            )
            comment["body"] = "```suggestion\n      label: Daily orders report\n```"
            comment["path"] = "other.yaml"
            self.assertEqual(
                self.client.post(
                    "/api/pr-suggestion-preview",
                    json={"number": 27, "comment_id": 31},
                    headers=headers,
                ).status_code,
                409,
            )

    def test_suggestion_must_keep_graph_valid(self):
        line = next(i for i, text in enumerate(self.original.splitlines(), 1)
                    if text.strip() == "label: Daily order report")
        comment = {
            "body": "```suggestion\n      label: [invalid\n```",
            "line": line,
            "side": "RIGHT",
        }
        changed = module.suggested_yaml(self.original, comment)
        self.assertIn("label: [invalid", changed)
        comment["side"] = "LEFT"
        with self.assertRaises(module.HTTPException):
            module.suggested_yaml(self.original, comment)

    def test_draft_pr_requires_current_preview_and_targets_main(self):
        calls = []

        def fake_git(token, method, path, body=None, *, allow_not_found=False):
            calls.append((method, path, body))
            if path == "/contents/graph.yaml?ref=main":
                import base64

                return {
                    "sha": self.sha,
                    "encoding": "base64",
                    "content": base64.b64encode(self.original.encode()).decode(),
                }
            if path.startswith("/pulls/1/files?"):
                return [{"filename": "graph.yaml"}]
            if path.startswith("/pulls?"):
                return []
            if path.startswith("/contents/playbooks/") and "?ref=main" in path:
                import base64

                relative = path.removeprefix("/contents/").split("?", 1)[0]
                if allow_not_found:
                    return None
                content = (module.ROOT / relative).read_bytes()
                return {
                    "type": "file",
                    "encoding": "base64",
                    "content": base64.b64encode(content).decode(),
                }
            if path == "/git/ref/heads/main":
                return {"object": {"sha": "main-commit"}}
            if path.startswith("/contents/") and method == "GET":
                return {"sha": self.sha}
            if path == "/pulls" and method == "POST":
                return {
                    "html_url": "https://github.com/example-org/graph-repo/pull/1",
                    "number": 1,
                }
            return {}

        with (
            patch.object(module, "configured", return_value=True),
            patch.object(
                module,
                "canonical",
                return_value=(self.original, self.sha, "test-token"),
            ),
            patch.object(module, "require_editor"),
            patch.object(module, "git_request", side_effect=fake_git),
            patch.object(module, "REPOSITORY", "example-org/graph-repo"),
            patch.object(module, "REPO_FILE", "graph.yaml"),
        ):
            denied = self.client.post(
                "/api/pr", json={**self.proposal, "preview_hash": "0" * 64}
            )
            self.assertEqual(denied.status_code, 409)
            self.assertFalse(any(method == "POST" and path == "/pulls" for method, path, _ in calls))
            preview = self.client.post("/api/preview", json=self.proposal)
            self.assertEqual(preview.status_code, 200)
            response = self.client.post(
                "/api/pr",
                json={**self.proposal, "preview_hash": preview.json()["preview_hash"]},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["number"], 1)
            self.assertEqual(
                next(body for method, path, body in calls if path == "/pulls")["draft"],
                True,
            )
            self.assertIn("/git/ref/heads/main", [path for _, path, _ in calls])

    def test_setup_manifest_needs_token_and_uses_minimal_permissions(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(module, "STATE_DIR", Path(directory)),
            patch.object(module, "SETUP_TOKEN", "s" * 32),
            patch.object(module, "PUBLIC_BASE_URL", "https://example.test"),
            patch.object(module, "APP_ID", ""),
        ):
            data = {"repository": "example-org/graph-repo", "graph_path": "graph.yaml"}
            denied = self.client.post("/api/setup/start", json=data)
            self.assertEqual(denied.status_code, 403)
            response = self.client.post(
                "/api/setup/start", json=data, headers={"X-Setup-Token": "s" * 32}
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json()["manifest"]["default_permissions"],
                {"contents": "write", "pull_requests": "write"},
            )
            self.assertFalse(response.json()["manifest"]["hook_attributes"]["active"])
            self.assertTrue((Path(directory) / "pending.json").exists())

    def test_manifest_callback_keeps_private_key_server_side(self):
        class FakeResponse:
            status_code = 200

            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        class FakeGitHub:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def post(self, *_args, **_kwargs):
                return FakeResponse(
                    {"id": 123, "slug": "review-demo", "pem": "PRIVATE TEST KEY"}
                )

            def get(self, *_args, **_kwargs):
                return FakeResponse({"id": 456})

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(module, "STATE_DIR", Path(directory)),
            patch.object(module, "SETUP_TOKEN", "s" * 32),
            patch.object(module, "EDITOR_TOKEN", "e" * 32),
            patch.object(module, "PUBLIC_BASE_URL", "https://example.test"),
            patch.object(module, "APP_ID", ""),
            patch.object(module, "APP_SLUG", ""),
            patch.object(module, "KEY_FILE", ""),
            patch.object(module, "INSTALLATION_ID", ""),
            patch.object(module, "REPOSITORY", ""),
            patch.object(module, "REPO_FILE", ""),
            patch.object(module.httpx, "Client", return_value=FakeGitHub()),
            patch.object(module, "app_token", return_value="test-jwt"),
            patch.object(
                module,
                "canonical",
                return_value=(self.original, self.sha, "test-token"),
            ),
        ):
            start = self.client.post(
                "/api/setup/start",
                json={
                    "repository": "example-org/graph-repo",
                    "graph_path": "graph.yaml",
                },
                headers={"X-Setup-Token": "s" * 32},
            )
            state = start.json()["url"].split("state=", 1)[1]
            callback = self.client.get(
                "/api/setup/callback",
                params={"code": "test-code", "state": state},
                follow_redirects=False,
            )
            self.assertEqual(callback.status_code, 303)
            key = Path(directory) / "github-app.pem"
            self.assertEqual(key.read_text(), "PRIVATE TEST KEY")
            self.assertEqual(os.stat(key).st_mode & 0o777, 0o600)
            self.assertNotIn("PRIVATE TEST KEY", callback.text)
            finish = self.client.post(
                "/api/setup/finish", headers={"X-Setup-Token": "s" * 32}
            )
            self.assertEqual(finish.status_code, 200)
            self.assertTrue(finish.json()["connected"])

    def test_editor_i18n_keys_match_and_file_picker_is_localized(self):
        here = Path(__file__).parent
        app_js = (here / "app.js").read_text(encoding="utf-8")
        index = (here / "index.html").read_text(encoding="utf-8")
        en = app_js.split("\n  en: {")[1].split("\n  ja: {")[0]
        ja = app_js.split("\n  ja: {")[1].split("\n  },\n};")[0]
        keys = lambda block: set(re.findall(r"^    (\w+):", block, re.M))
        self.assertEqual(keys(en), keys(ja))
        # The native file-input button follows the browser locale, not the
        # app language, so the visible picker must be our own button.
        self.assertIn('id="generation-files-button"', index)
        self.assertIn('data-i18n="chooseFiles"', index)
        self.assertIn('id="generation-files" class="visually-hidden"', index)
        self.assertIn('chooseFiles: "Choose files"', en)
        self.assertIn('chooseFiles: "ファイルを選択"', ja)
        # Every aria-label in the static page is translated with the page.
        for label in re.findall(r'aria-label="[^"]+"([^>]*)>', index):
            self.assertIn("data-i18n-aria", label)


if __name__ == "__main__":
    unittest.main()
