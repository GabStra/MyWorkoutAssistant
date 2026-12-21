"""Recover a JSON object from supported model response envelopes."""
import json
import re


def extract_json_object(raw: str) -> dict | None:
    text = normalize_json_like_model_output(raw)
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(normalize_json_like_model_output(text[start : end + 1]))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def normalize_json_like_model_output(raw: str) -> str:
    text = raw.strip()
    text = strip_empty_llama_cpp_thought_prefix(text)
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.IGNORECASE | re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()
    return re.sub(r",(\s*[}\]])", r"\1", text)


def strip_empty_llama_cpp_thought_prefix(raw: str) -> str:
    text = raw.strip()
    return re.sub(r"^(?:<\|channel>thought\s*<channel\|>\s*)+", "", text)
