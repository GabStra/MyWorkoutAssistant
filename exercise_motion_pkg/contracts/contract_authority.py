"""Requirements from explicit names and reviewed definitions, never model assertions."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any, Literal


@dataclass(frozen=True)
class ContractField:
    value: Any
    origin: Literal["exercise_name", "generated_expectation", "structured_definition"]
    required: bool
    evidence: str


def shared_dumbbell_hold(context: Any) -> str:
    """Only explicit reviewed wording can override the default one-arm convention."""
    definition = context.get("exerciseDefinition") if isinstance(context, dict) else None
    review = definition.get("review") if isinstance(definition, dict) else None
    if not isinstance(review, dict) or review.get("status") != "approved":
        return ""
    action = str(definition.get("definingAction") or "").casefold()
    for clause in re.split(r"[.;!?]", action):
        if (re.search(r"\b(?:one|single|a|the same)\s+dumbbell\b", clause)
                and re.search(r"\b(?:both hands|two hands|two[- ]handed)\b", clause)
                and re.search(r"\b(?:hold|grip|grasp)(?:s|ing|ping)?\b", clause)
                and not re.search(r"\b(?:each hand|not|never|without)\b", clause)):
            return clause.strip()
    return ""


def contract_field_authority(exercise_name: str, generated: dict[str, Any], *,
                             motion_context: Any = None) -> dict[str, dict[str, Any]]:
    fields = {key: ContractField(value, "generated_expectation", False, "")
              for key, value in generated.items()}
    name = re.sub(r"[-_]", " ", exercise_name.lower())
    # An explicit arm count remains binding even for a conflicting definition.
    for key, pattern, value in (
        ("implementCount", r"\bsingle\s+(?:dumbbell|kettlebell)\b", 1),
        ("actingArmCount", r"\bsingle\s+dumbbell\b", 1),
        ("actingArmCount", r"\b(?:single|one)[ -]arm\b|\bone[ -]handed\b", 1),
    ):
        match = re.search(pattern, name)
        if match:
            fields[key] = ContractField(value, "exercise_name", True, match.group())
    hold = shared_dumbbell_hold(motion_context)
    if hold and not re.search(r"\b(?:single|one) (?:arm|handed)\b", name):
        for key, value in (("implementCount", 1), ("actingArmCount", 2)):
            fields[key] = ContractField(value, "structured_definition", True, hold)
    return {key: asdict(value) for key, value in fields.items()}
