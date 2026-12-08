"""Review-app coverage for safe Playbook metadata edits."""

import pytest
from fastapi import HTTPException

from examples.review_app.app import Proposal, apply_operations


def proposal(node):
    return Proposal(
        base_sha="a" * 40,
        operations=[{"kind": "node", "action": "create", **node}],
        source="Example documentation",
        reason="Add a sample playbook node",
    )


def test_review_app_creates_global_markdown_playbook_metadata():
    updated = apply_operations(
        "ontology:\n  predicates: {}\nnodes: {}\ntriples: []\nworkflows: {}\n",
        proposal({
            "id": "shared-policy",
            "type": "playbook",
            "label": "Shared policy",
            "description": "Guidance delivered before workflow selection.",
            "path": "playbooks/shared-policy.md",
            "scope": "global",
            "priority": 90,
        }),
        {"playbooks/shared-policy.md": "# Shared policy\n\nUse verified sources.\n"},
    )
    assert "type: playbook" in updated
    assert "scope: global" in updated
    assert "path: playbooks/shared-policy.md" in updated
    assert "priority: 90" in updated


@pytest.mark.parametrize(
    ("path", "priority", "scope"),
    [
        ("../outside.md", 90, "global"),
        ("/tmp/outside.md", 90, "global"),
        ("playbooks/nope.txt", 90, "global"),
        ("playbooks/policy.md", 101, "global"),
        ("playbooks/policy.md", 1.5, "global"),
        ("playbooks/policy.md", 90, "unknown"),
    ],
)
def test_review_app_rejects_unsafe_playbook_metadata(path, priority, scope):
    with pytest.raises(HTTPException):
        apply_operations(
            "ontology:\n  predicates: {}\nnodes: {}\ntriples: []\nworkflows: {}\n",
            proposal({
                "id": "shared-policy",
                "type": "playbook",
                "label": "Shared policy",
                "path": path,
                "scope": scope,
                "priority": priority,
            }),
        )
