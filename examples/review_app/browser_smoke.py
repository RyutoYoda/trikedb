"""Smoke-check the workspace-aware ontology editor in a real browser.

Start the local Compose example, then run this script with Playwright installed.
"""

import os

from playwright.sync_api import sync_playwright


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1000}, locale="ja-JP")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        generated_yaml = """ontology:
  predicates: {}
  nodes:
    sample-product:
      type: product
      label: Sample product
  triples: []
  workflows: {}
"""

        def mock_generation(route):
            if route.request.url.endswith("/api/ontology/generator-status"):
                route.fulfill(json={
                    "enabled": True,
                    "models": [{"id": "test-model", "label": "Test model"}],
                    "default_model": "test-model",
                })
            elif route.request.url.endswith("/api/ontology/generate"):
                route.fulfill(json={
                    "yaml": generated_yaml,
                    "model": "test-model",
                    "added": {"predicates": 0, "nodes": 1, "triples": 0, "workflows": 0},
                })
            else:
                route.continue_()

        page.route("**/api/ontology/**", mock_generation)
        page.goto(
            os.environ.get("REVIEW_APP_URL", "http://127.0.0.1:8765/"),
            wait_until="domcontentloaded",
        )

        response = page.request.get(f"{page.url.rstrip('/')}/api/state")
        assert response.ok, f"/api/state returned {response.status}: {response.text()}"
        state = response.json()
        assert len(state.get("workspaces", [])) == 9, state
        workspace = page.locator("#workspace-filter")
        try:
            workspace.wait_for(state="visible", timeout=10_000)
        except Exception as error:
            raise AssertionError(
                "workspace selector stayed hidden; "
                f"status={page.locator('#status').inner_text()!r}; "
                f"page errors={errors!r}"
            ) from error
        assert workspace.is_visible()
        assert workspace.locator("option").count() == 9
        assert workspace.input_value() == "accounting"

        # A completed generation is a browser draft immediately, and survives
        # a reload so closing the modal or refreshing cannot discard the work.
        page.locator("#generate-ontology-open").wait_for(state="visible")
        page.locator("#generate-ontology-open").click()
        page.locator("#generation-files").set_input_files({
            "name": "source.md", "mimeType": "text/markdown",
            "buffer": b"A sample product is available.",
        })
        page.locator("#generation-run").click()
        page.wait_for_function("""() => {
          const saved = JSON.parse(localStorage.getItem('trikedb-review-example:accounting'));
          return saved?.generated_yaml?.includes('sample-product');
        }""")
        saved = page.evaluate(
            "JSON.parse(localStorage.getItem('trikedb-review-example:accounting'))"
        )
        assert saved["source"] == "source.md"
        assert len(saved["reason"]) >= 5
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('#change-count').textContent === '1'")
        page.locator("#review").click()
        assert page.locator("#review-dialog").is_visible()
        assert "test-model" in page.locator("#review-intro").inner_text()
        assert page.locator("#preview").is_enabled()
        page.locator("#review-dialog [data-close='review-dialog']").click()

        page.locator("#section-workflows").click()
        page.locator(".step-wrap .card").first.wait_for()
        page.wait_for_function("document.querySelectorAll('.workflow-flow .connection-path').length > 0")
        assert page.locator(".workflow-flow .connection-label").count() == 0

        # The sample exposes MCP capability as a typed graph node and an edge;
        # the step editor must not ask business users to select tools or map args.
        page.locator("#section-mcp").click()
        page.locator("#list .item").filter(has_text="Finance MCP").click()
        body = page.locator("#canvas").inner_text()
        assert "MCP plugin" in body or "MCP" in body

        page.locator("#section-workflows").click()
        page.locator(".step-wrap .card").filter(has_text="Approve close report").click()
        dialog = page.locator("#edit-dialog")
        assert dialog.is_visible()
        assert "step-editor-dialog" in dialog.get_attribute("class")
        assert not dialog.locator(".action-contract").count()
        assert not dialog.locator('[name="executor_tool"]').count()
        assert not dialog.locator('[name="parameter_map"]').count()
        assert dialog.locator(".step-related").is_visible()
        dialog.locator(".step-related button").last.click()
        relationship_labels = dialog.locator('[name="p"] option').all_text_contents()
        assert "READ" in relationship_labels
        assert "WRITES_TO" in relationship_labels
        assert all(label == label.upper() for label in relationship_labels)
        page.locator("#edit-dialog .icon-close").click()

        # New steps get an internal ID from their display name; people do not
        # have to understand or fill a second identifier field.
        page.locator("#add").click()
        assert not page.locator('#fields [name="id"]').count()
        page.locator('#fields [name="label"]').fill("Archive close")
        page.locator('#edit-form button[type="submit"]').click()
        draft = page.evaluate(
            "JSON.parse(localStorage.getItem('trikedb-review-example:accounting')).operations"
        )
        created_step = next(operation for operation in draft if operation.get("kind") == "step")
        assert created_step["id"] == "archive-close"
        assert page.locator(".workflow-flow .card").filter(has_text="Archive close").count() == 1

        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
