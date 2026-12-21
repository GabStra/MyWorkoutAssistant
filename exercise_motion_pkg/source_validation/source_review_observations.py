"""Bounded experimental source observations; not an admission authority.

The evidence inventory and clocks belong to the caller, never to the model.
Both comparison arms use the same fields, budget and images; only field order
and observation-first instruction differ.

Experimental limitation: decoder maxLength can close a string mid-description.
Schema validity is not semantic completeness and must never authorize admission.
"""
from __future__ import annotations

import json


SOURCE_REVIEW_OUTPUT_TOKENS = 1536
_TEXT_LIMIT = 180
_OBSERVATIONS = ("beginning", "middle", "ending")
_DECISIONS = ("returnVisible", "objectShape", "heelBehavior", "uncertainty")

# Separate pixel observations from contract adjudication. These choices do not
# imply anatomical identity, equipment identity, contact, or admission.
_FACTORS = {
    "excursion": {
        "excursion": ("visible", "absent", "unclear"),
        "return": ("visible", "absent", "unclear"),
    },
    "object": {
        "shape": ("paired_ends_and_connector", "mass_and_loop_handle",
                  "long_shaft", "other", "not_visible", "unclear"),
    },
    "shoes": {
        "screen_left_heel": ("raised", "level", "not_visible", "unclear"),
        "screen_right_heel": ("raised", "level", "not_visible", "unclear"),
    },
}
_FACTOR_QUESTIONS = {
    "excursion": "Read the full-body images chronologically. Is there a visible "
                 "excursion, and a return near its starting pose after that excursion? "
                 "Repeated identical poses alone are not an excursion or return.",
    "object": "Inspect only the held object's visible shape in this exposure. "
              "Choose paired enlarged ends joined by a connector, a mass with a "
              "loop handle, a long shaft, other, not visible, or unclear. "
              "Do not identify the equipment by its expected use.",
    "shoes": "Inspect each shoe in this exposure by screen position, not anatomy. "
             "Is its heel raised relative to its forefoot, level, not visible, or unclear? "
             "Do not infer force, stationary contact, or floor anchors.",
}


def source_factor_request(factor: str) -> tuple[str, dict]:
    """Single-factor diagnostic contract; caller binds images and exposure IDs."""
    fields = _FACTORS[factor]
    properties = {key: {"type": "string", "enum": list(choices)}
                  for key, choices in fields.items()}
    return (
        _FACTOR_QUESTIONS[factor] +
        " Full-body context accompanies any detail crops of the SAME exposure. "
        "Use unclear for obscured or ambiguous evidence. No exercise target is supplied.",
        {"type": "object", "properties": properties, "required": list(properties),
         "additionalProperties": False},
    )


def parse_source_factor(raw: str, *, factor: str, finish_reason: str | None) -> dict:
    """Protocol validity only, never factual correctness or admission."""
    if finish_reason != "stop":
        raise ValueError("Source factor did not finish normally")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate source factor field")
            result[key] = value
        return result

    value = json.loads(raw, object_pairs_hook=unique_object)
    fields = _FACTORS[factor]
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError("Unexpected source factor fields")
    if any(not isinstance(value[key], str) or value[key] not in choices
           for key, choices in fields.items()):
        raise ValueError("Invalid source factor choice")
    if factor == "excursion" and value["return"] == "visible" and value["excursion"] != "visible":
        raise ValueError("Return requires a visible excursion")
    return value


def source_observation_schema(*, observation_first: bool) -> dict:
    text = {"type": "string", "minLength": 1, "maxLength": _TEXT_LIMIT}
    observations = {
        "type": "object",
        "properties": {key: dict(text) for key in _OBSERVATIONS},
        "required": list(_OBSERVATIONS),
        "additionalProperties": False,
    }
    decisions = {
        "returnVisible": {"type": "string", "enum": ["yes", "no", "unclear"]},
        **{key: dict(text) for key in _DECISIONS[1:]},
    }
    properties = (
        {"observations": observations, **decisions}
        if observation_first else {**decisions, "observations": observations}
    )
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def source_observation_prompt(*, observation_first: bool) -> str:
    ordering = (
        "First describe beginning, middle and ending observations; then adjudicate."
        if observation_first else
        "First adjudicate; then describe beginning, middle and ending observations."
    )
    return (
        "These full-body images are supplied in chronological order. "
        "Do not infer an exercise name or expected action. " + ordering +
        " In each observation describe visible hands, torso and shoes together. "
        "Report returnVisible (yes/no/unclear): whether a visible excursion returns "
        "near its starting pose; objectShape: visible held-object geometry; "
        "heelBehavior: heel elevation relative to forefoot for each visible shoe, "
        "using screen sides, not anatomical sides; uncertainty: occlusion or other "
        "limits. A repeated still is not an excursion. Do not infer force, stationary "
        "material contacts, floor anchors or hidden anatomy. "
        "Use the bounded JSON schema; each text field is a short qualitative "
        "description. No frame numbers, measurements or invented observations."
    )


def parse_source_observation(raw: str, *, finish_reason: str | None) -> dict:
    """Reject incomplete/extra/oversized evidence without repairs or truncation."""
    if finish_reason != "stop":
        raise ValueError("Source observation did not finish normally")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate source observation field")
            result[key] = value
        return result

    value = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(value, dict) or set(value) != {*_DECISIONS, "observations"}:
        raise ValueError("Unexpected source observation fields")
    observations = value["observations"]
    if not isinstance(observations, dict) or set(observations) != set(_OBSERVATIONS):
        raise ValueError("Incomplete chronological observations")
    if value["returnVisible"] not in ("yes", "no", "unclear"):
        raise ValueError("Invalid return observation")
    for text in [*(value[key] for key in _DECISIONS[1:]), *observations.values()]:
        if not isinstance(text, str) or not text.strip() or len(text) > _TEXT_LIMIT:
            raise ValueError("Unbounded or empty source observation")
    return value
