"""Outbound model adapters. Optional SDKs are imported only when selected."""

from __future__ import annotations

from collections.abc import Callable


def model_callable(model: str, *, api_key: str | None = None,
                   base_url: str | None = None) -> Callable[[str], str]:
    """Select local Transformers for hub IDs, otherwise OpenAI Responses API.

    ``base_url`` forces the API adapter and supports OpenAI-compatible services.
    """
    if base_url or "/" not in model:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ImportError("API generation needs OpenAI's SDK; install trikedb[generation]") from exc
        client = OpenAI(api_key=api_key, base_url=base_url)
        return lambda prompt: client.responses.create(model=model, input=prompt).output_text

    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as exc:
        raise ImportError(
            "Open-Weight generation needs Transformers and PyTorch; install trikedb[generation-openweight]"
        ) from exc
    tokenizer = AutoTokenizer.from_pretrained(model)
    loaded_model = AutoModelForCausalLM.from_pretrained(
        model, torch_dtype="auto", device_map="auto")

    def complete(prompt: str) -> str:
        messages = [{"role": "user", "content": prompt}]
        inputs = tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=True,
            return_dict=True, return_tensors="pt",
        ).to(loaded_model.device)
        output = loaded_model.generate(**inputs, max_new_tokens=3072, do_sample=False)
        return tokenizer.decode(
            output[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True)
    return complete
