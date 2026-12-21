"""Adapt a structured image request to the supplied caption callback."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Callable

from ..model_response import callable_accepts_keyword
from ..vlm_errors import wrap_vlm_infrastructure_error


STRUCTURED_RESPONSE_PROMPT_POLICY_VERSION = 1


def with_schema_choice_vocabulary(prompt: str, schema: dict | None) -> str:
    """Decoder constraints do not tell the model which choice tokens mean what."""
    properties = schema.get('properties') if isinstance(schema, dict) else None
    # Nested evidence structures stay with the caller's format description.
    choices = {name: field['enum'] for name, field in
               (properties.items() if isinstance(properties, dict) else [])
               if isinstance(field, dict) and isinstance(field.get('enum'), list) and field['enum']
               and all(value is None or isinstance(value, (str, int, float, bool))
                       for value in field['enum'])}
    if not choices:
        return prompt
    def visible(token):
        text = token if isinstance(token, str) else json.dumps(token)
        return re.search(r'(?<!\w)' + re.escape(text) + r'(?!\w)', prompt) is not None
    if all(visible(name) and all(visible(value) for value in values)
           for name, values in choices.items()):
        return prompt
    return prompt + '\nAllowed JSON choices by field: ' + json.dumps(choices, separators=(',', ':'))


def call_caption_images_json(
    caption_images: Callable[..., str],
    *,
    frame_paths: list[Path],
    prompt: str,
    max_tokens: int | None = None,
    request_timeout_seconds: float | None = None,
    disable_reasoning: bool | None = None,
    json_response: bool | None = None,
    response_schema: dict[str, Any] | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
) -> str:
    prompt = with_schema_choice_vocabulary(prompt, response_schema)
    kwargs: dict[str, Any] = {
        "frame_paths": frame_paths,
        "prompt": prompt,
    }
    if max_tokens is not None and callable_accepts_keyword(caption_images, "max_tokens"):
        kwargs["max_tokens"] = max(1, int(max_tokens))
    if (
        request_timeout_seconds is not None
        and callable_accepts_keyword(caption_images, "request_timeout_seconds")
    ):
        requested_timeout = float(request_timeout_seconds)
        kwargs["request_timeout_seconds"] = (
            0.0 if requested_timeout <= 0.0 else max(1.0, requested_timeout)
        )
    if disable_reasoning is not None and callable_accepts_keyword(caption_images, "disable_reasoning"):
        kwargs["disable_reasoning"] = bool(disable_reasoning)
    if json_response is not None and callable_accepts_keyword(caption_images, "json_response"):
        kwargs["json_response"] = bool(json_response)
    if response_schema is not None and callable_accepts_keyword(caption_images, "response_schema"):
        kwargs["response_schema"] = response_schema
    if temperature is not None and callable_accepts_keyword(caption_images, "temperature"):
        kwargs["temperature"] = max(0.0, float(temperature))
    if top_p is not None and callable_accepts_keyword(caption_images, "top_p"):
        kwargs["top_p"] = max(0.0, min(1.0, float(top_p)))
    if top_k is not None and callable_accepts_keyword(caption_images, "top_k"):
        kwargs["top_k"] = max(0, int(top_k))
    try:
        return caption_images(**kwargs)
    except TimeoutError:
        raise
    except Exception as exc:
        critical = wrap_vlm_infrastructure_error(
            exc,
            interaction="caption_images",
            timeout_seconds=kwargs.get("request_timeout_seconds")
            if isinstance(kwargs.get("request_timeout_seconds"), (int, float))
            else None,
        )
        if critical is not None:
            critical.add_details(
                frameCount=len(frame_paths),
                promptChars=len(prompt),
                maxTokens=kwargs.get("max_tokens"),
                jsonResponse=kwargs.get("json_response"),
                disableReasoning=kwargs.get("disable_reasoning"),
                temperature=kwargs.get("temperature"),
                topP=kwargs.get("top_p"),
                topK=kwargs.get("top_k"),
            )
            if critical is exc:
                raise
            raise critical from exc
        raise
