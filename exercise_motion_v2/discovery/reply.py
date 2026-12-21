"""Deterministic parsing of model replies: the model picks a decision, code owns everything else."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from exercise_motion_v2.discovery.model import DECISIONS

REASON_LIMIT = 180


class ReplyError(ValueError):
    pass


@dataclass(frozen=True)
class Reply:
    decision: str
    reason: str


def extract_json(text: str) -> Any:
    """First-to-last-brace JSON object (tolerates fences and prose); None when absent or invalid."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        return json.loads(match.group(0)) if match else None
    except ValueError:
        return None


def parse_reply(text: str) -> Reply:
    """A JSON object with a known ``decision``; anything else raises ``ReplyError``."""
    data = extract_json(text)
    decision = str(data.get("decision", "")).strip().lower() if isinstance(data, dict) else ""
    if decision not in DECISIONS:
        raise ReplyError(f"reply has no decision in {DECISIONS}")
    return Reply(decision, " ".join(str(data.get("reason", "")).split())[:REASON_LIMIT])


def reply_schema() -> dict:
    """JSON schema handed to the server to constrain output (grammar-enforced where supported)."""
    return {"type": "object", "required": ["decision", "reason"], "additionalProperties": False,
            "properties": {"decision": {"enum": list(DECISIONS)},
                           "reason": {"type": "string", "maxLength": REASON_LIMIT}}}
