"""Smoke-check the fictional ontology editor in a real browser.

Start the local Compose example, then run this script with Playwright installed.
"""

import os

from playwright.sync_api import sync_playwright


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(
            os.environ.get("REVIEW_APP_URL", "http://127.0.0.1:8765/"),
            wait_until="networkidle",
        )

        page.locator("#section-workflows").click()
        page.locator(".step-wrap .card").first.wait_for()
        page.wait_for_function(
            "document.querySelectorAll('.workflow-flow .connection-path').length === 3"
        )
        assert page.locator(".workflow-flow .connection-label").count() == 0

        # The sample exposes MCP capability as a typed graph node and an edge;
        # the step editor must not ask business users to select tools or map args.
        page.locator("#section-mcp").click()
        page.locator("#list .item").filter(has_text="Example reporting MCP").click()
        body = page.locator("#canvas").inner_text()
        assert "MCP plugin" in body or "MCP" in body

        page.locator("#section-workflows").click()
        page.locator(".step-wrap .card").filter(has_text="Publish report").click()
        dialog = page.locator("#edit-dialog")
        assert dialog.is_visible()
        assert "step-editor-dialog" in dialog.get_attribute("class")
        assert not dialog.locator(".action-contract").count()
        assert not dialog.locator('[name="executor_tool"]').count()
        assert not dialog.locator('[name="parameter_map"]').count()
        assert dialog.locator(".step-related").is_visible()
        page.locator("#edit-dialog .icon-close").click()

        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
