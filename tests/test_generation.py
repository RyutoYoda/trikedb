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

MERGED_OUTPUT = """ontology:
  predicates:
    RECORDED_IN:
      description: A note belongs to a source
  nodes:
    uploaded-note:
      type: document
      label: Uploaded note
    second-note:
      type: document
      label: Second note
    source-store:
      type: store
      label: Source store
  triples:
    - s: uploaded-note
      p: RECORDED_IN
      o: source-store
    - s: second-note
      p: RECORDED_IN
      o: source-store
"""


def test_library_api_generates_a_valid_draft_and_does_not_write_to_graph(monkeypatch):
    seen = {}
    prompts = []

    # The backend fixture returns one deterministic YAML answer.
    def backend(model, *, api_key=None, base_url=None, api_mode="responses"):
        seen["model"] = model
        def complete(prompt, **kwargs):
            prompts.append(prompt)
            seen["system_prompt"] = kwargs.get("system_prompt")
            return OUTPUT
        return complete

    monkeypatch.setattr(generation_api, "model_callable", backend)
    draft = generate_ontology_yaml(
        "The uploaded note records sales for the source store.",
        filename="sales-note.md", model="Qwen/Qwen3.5-4B",
    )

    assert seen["model"] == "Qwen/Qwen3.5-4B"
    assert "COMPLETE TrikeDB YAML pattern template" in prompts[0]
    assert any("COMPLETE FORMAT TEMPLATE" in prompt for prompt in prompts[1:])
    assert "R2RML mapping" in seen["system_prompt"]
    assert "example-release-flow" in seen["system_prompt"]
    assert draft.nodes == 2 and draft.triples == 1 and draft.chunks == 1
    graph = yaml.safe_load(draft.yaml)["ontology"]
    assert graph["triples"][0]["prov"] == "sales-note.md"
    assert "example-release-flow" not in graph["nodes"]


def test_parser_accepts_model_output_without_outer_ontology_key():
    from textwrap import dedent
    from trikedb.generation import _parse_model_yaml

    unwrapped = dedent("\n".join(OUTPUT.splitlines()[1:]))
    part = _parse_model_yaml(unwrapped)
    assert "uploaded-note" in part["nodes"]
    assert part["triples"][0]["p"] == "RECORDED_IN"


def test_library_api_chunks_and_merges_overlapping_extractions(monkeypatch):
    calls = []

    def backend(model, *, api_key=None, base_url=None, api_mode="responses"):
        def complete(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                return OUTPUT
            if len(calls) in (2, 3):
                return OUTPUT.replace("uploaded-note", "second-note")
            return MERGED_OUTPUT
        return complete

    monkeypatch.setattr(generation_api, "model_callable", backend)
    draft = generate_ontology_yaml("X" * 4_500, filename="long.txt", model="test/hf-model")
    assert draft.chunks == 2
    # Each chunk is extracted, then the merged graph is source-reviewed.
    assert len(calls) == 5
    assert "uploaded-note" in calls[1]
    assert "COMPLETE FORMAT TEMPLATE" in calls[2]
    assert draft.triples == 2
    assert "validate_nested" in draft.yaml or draft.yaml.startswith("ontology:")


def test_model_provider_receives_only_the_selected_model_configuration(monkeypatch):
    captured = {}

    def backend(model, *, api_key=None, base_url=None, api_mode="responses"):
        captured.update(model=model, api_key=api_key, base_url=base_url, api_mode=api_mode)
        return lambda prompt, **kwargs: OUTPUT

    monkeypatch.setattr(generation_api, "model_callable", backend)
    generate_ontology_yaml(
        b"A short source note.", filename="note.txt", model="gpt-6-luna",
        api_key="provided-in-memory", base_url="https://api.example.test/v1",
        api_mode="chat_completions",
    )
    assert captured == {
        "model": "gpt-6-luna", "api_key": "provided-in-memory",
        "base_url": "https://api.example.test/v1",
        "api_mode": "chat_completions",
    }


def test_chat_completions_provider_sends_shared_guidelines_as_system(monkeypatch):
    from types import SimpleNamespace
    from trikedb.generation_providers import model_callable

    captured = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kwargs):
            captured["request"] = kwargs
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ontology: {}"))])

    monkeypatch.setitem(__import__("sys").modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    complete = model_callable(
        "@cf/ibm-granite/granite-4.0-h-micro",
        api_key="cf-token",
        base_url="https://api.cloudflare.com/client/v4/accounts/account-id/ai/v1",
        api_mode="chat_completions",
    )
    assert complete("source prompt", system_prompt="shared rules") == "ontology: {}"
    assert captured["client"]["api_key"] == "cf-token"
    assert captured["request"]["model"] == "@cf/ibm-granite/granite-4.0-h-micro"
    assert captured["request"]["messages"] == [
        {"role": "system", "content": "shared rules"},
        {"role": "user", "content": "source prompt"},
    ]
    assert captured["request"]["temperature"] == 0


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

    def backend(model, *, api_key=None, base_url=None, api_mode="responses"):
        return lambda prompt, **kwargs: unsafe

    monkeypatch.setattr(generation_api, "model_callable", backend)
    import pytest
    with pytest.raises(ValueError, match="credential-like field"):
        generate_ontology_yaml("A source note.", model="gpt-6-luna")
