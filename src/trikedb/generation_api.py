"""Public application facade for YAML generation."""

from __future__ import annotations

from pathlib import Path

from .generation import OntologyDraft, create_ontology_draft
from .generation_documents import read_generation_document
from .generation_providers import model_callable


def generate_ontology_yaml(
    document: str | bytes | Path,
    *,
    model: str,
    filename: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    api_mode: str = "responses",
) -> OntologyDraft:
    """Generate and strictly validate a YAML proposal from an uploaded document.

    A Hugging Face model ID runs locally using Transformers. A model name such
    as ``gpt-6-luna`` uses the OpenAI API and ``OPENAI_API_KEY``. Set
    ``base_url`` for an OpenAI-compatible endpoint. Set ``api_mode="chat_completions"``
    for endpoints such as Cloudflare Workers AI. Install ``trikedb[generation]``
    for the OpenAI API and spreadsheet adapters, or ``trikedb[generation-openweight]``
    for local Hugging Face model support.
    """
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a non-empty model name")
    source_name, text = read_generation_document(document, filename)
    complete = model_callable(
        model.strip(), api_key=api_key, base_url=base_url, api_mode=api_mode)
    return create_ontology_draft(
        text, source=source_name, model=model.strip(), complete=complete)
