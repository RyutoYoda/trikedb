"""First-class document-to-YAML generation API."""

import yaml

from trikedb import generate_ontology_yaml
from trikedb import generation_api


OUTPUT = """ontology:
  predicates:
    RECORDED_IN:
      description: A note belongs to a source
  nodes:
    uploaded-note:
      type: document
      label: Uploaded note
    source-store:
      type: store
      label: Source store
  triples:
    - s: uploaded-note
      p: RECORDED_IN
      o: source-store
"""


def test_library_api_generates_a_valid_draft_and_does_not_write_to_graph(monkeypatch):
    seen = {}

    # The backend fixture returns one deterministic YAML answer.
    def backend(model, *, api_key=None, base_url=None):
        seen["model"] = model
        return lambda prompt: (seen.setdefault("prompt", prompt), OUTPUT)[1]

    monkeypatch.setattr(generation_api, "model_callable", backend)
    draft = generate_ontology_yaml(
        "The uploaded note records sales for the source store.",
        filename="sales-note.md", model="Qwen/Qwen3.5-4B",
    )

    assert seen["model"] == "Qwen/Qwen3.5-4B"
    assert "COMPLETE YAML TEMPLATE" in seen["prompt"]
    assert "example-release-flow" in seen["prompt"]
    assert draft.nodes == 2 and draft.triples == 1 and draft.chunks == 1
    graph = yaml.safe_load(draft.yaml)["ontology"]
    assert graph["triples"][0]["prov"] == "sales-note.md"
    assert "example-release-flow" not in graph["nodes"]


def test_library_api_chunks_and_merges_overlapping_extractions(monkeypatch):
    calls = []

    def backend(model, *, api_key=None, base_url=None):
        def complete(prompt):
            calls.append(prompt)
            return OUTPUT if len(calls) == 1 else OUTPUT.replace(
                "uploaded-note", "second-note")
        return complete

    monkeypatch.setattr(generation_api, "model_callable", backend)
    draft = generate_ontology_yaml("X" * 4_500, filename="long.txt", model="test/hf-model")
    assert draft.chunks == 2
    assert len(calls) == 2
    assert "uploaded-note" in calls[1]
    assert draft.triples == 2
    assert "validate_nested" in draft.yaml or draft.yaml.startswith("ontology:")


def test_model_provider_receives_only_the_selected_model_configuration(monkeypatch):
    captured = {}

    def backend(model, *, api_key=None, base_url=None):
        captured.update(model=model, api_key=api_key, base_url=base_url)
        return lambda prompt: OUTPUT

    monkeypatch.setattr(generation_api, "model_callable", backend)
    generate_ontology_yaml(
        b"A short source note.", filename="note.txt", model="gpt-6-luna",
        api_key="provided-in-memory", base_url="https://api.example.test/v1",
    )
    assert captured == {
        "model": "gpt-6-luna", "api_key": "provided-in-memory",
        "base_url": "https://api.example.test/v1",
    }


def test_library_template_copy_is_the_public_template():
    from importlib.resources import files
    from pathlib import Path

    packaged = files("trikedb").joinpath("assets/trikedb_ontology_template.yaml").read_text()
    public = Path("examples/trikedb_ontology_template.yaml").read_text()
    assert packaged == public


def test_generation_refuses_credential_like_fields(monkeypatch):
    unsafe = OUTPUT.replace(
        "    uploaded-note:\n      type: document\n      label: Uploaded note",
        "    uploaded-note:\n      type: document\n      label: Uploaded note\n      api_key: leaked",
    )

    def backend(model, *, api_key=None, base_url=None):
        return lambda prompt: unsafe

    monkeypatch.setattr(generation_api, "model_callable", backend)
    import pytest
    with pytest.raises(ValueError, match="credential-like field"):
        generate_ontology_yaml("A source note.", model="gpt-6-luna")
