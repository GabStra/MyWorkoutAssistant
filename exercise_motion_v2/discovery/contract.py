"""Exercise contract (definition) handling: critic patch validation, definition trust, query inputs.

The contract is plain JSON from the definition library. The critic model may only *replace* whitelisted fields
with values from closed enums or bounded free text; exact identity and numbers never come from the model.
"""
from __future__ import annotations

import json
import re
from typing import Any

from exercise_motion_v2.discovery.model import ClientError, ModelClient
from exercise_motion_v2.discovery.reply import extract_json

TEXT_MIN, TEXT_MAX, MAX_ISSUES, MAX_PHASES = 12, 280, 8, 8
POSE_ENUMS = {
    "supportMode": ("standing", "seated", "lying", "kneeling", "hanging", "any"),
    "handHeight": ("above_head", "shoulder_chest", "hip", "below_hips", "any"),
    "torsoOrientation": ("upright", "hinged", "horizontal", "any"),
    "kneeState": ("extended", "flexed", "deep_flexion", "any"),
    "stance": ("narrow", "shoulder_width", "wide", "split", "any"),
}
# field -> closed enum, or None for bounded free text, or "phases" for a list of bounded sentences.
PATCHABLE: dict[str, Any] = {
    "movementType": ("repetition", "cyclic", "hold", "carry", "transition_sequence", "unknown"),
    "completionMode": ("return_to_start", "distinct_end_state", "stable_hold", "active_travel",
                       "representative_cycle", "alternating_pair"),
    "requiresReturnToStart": ("true", "false"),
    "groundContactMode": ("continuous", "intermittent", "none"),
    "implementSupportMode": ("hands_only", "body_supported", "mixed", "external", "none"),
    "handRelationship": ("rigid_pair", "independent", "single", "none", "unknown"),
    "validStartState": None, "validEndState": None, "requiredPhases": "phases",
    **{f"{side}PoseConstraints.{k}": v for side in ("start", "end") for k, v in POSE_ENUMS.items()},
}
TRUSTED_SOURCES = {"", "approved", "library", "manual", "user"}


def _text(value: Any) -> str:
    return str(value).strip().lower() if not isinstance(value, bool) else str(value).lower()


def _bounded(value: Any) -> str | None:
    s = str(value or "").strip()
    return s if TEXT_MIN <= len(s) <= TEXT_MAX else None


def _issue_value(field: str, raw: Any) -> Any:
    """Validated replacement value, or None when the model proposed something outside the whitelist."""
    allowed = PATCHABLE[field]
    if allowed is None:
        return _bounded(raw)
    if allowed == "phases":
        phases = [_bounded(p) for p in raw] if isinstance(raw, list) else []
        return phases if 1 <= len(phases) <= MAX_PHASES and all(phases) else None
    return _text(raw) if _text(raw) in allowed else None


def parse_issues(raw: str) -> list[dict[str, Any]] | None:
    """Whitelist-constrained patch issues; None when the reply is not an object with an ``issues`` list."""
    data = extract_json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        return None
    issues = []
    for item in data["issues"][:MAX_ISSUES]:
        field = str(item.get("field", "")).strip() if isinstance(item, dict) else ""
        value = _issue_value(field, item.get("value")) if field in PATCHABLE else None
        evidence = str(item.get("evidence", "")).strip()[:TEXT_MAX] if value is not None else ""
        if evidence:
            issues.append({"field": field, "value": value, "evidence": evidence, "from": item.get("from")})
    return issues


def apply_patches(contract: dict, issues: list[dict]) -> tuple[dict, list[dict]]:
    """Replace-only: skip a patch whose path is absent, whose ``from`` is stale, or that changes nothing."""
    patched, applied = json.loads(json.dumps(contract)), []
    for issue in issues:
        *path, leaf = issue["field"].split(".")
        target = patched
        for key in path:
            target = target.get(key) if isinstance(target, dict) else None
        if not isinstance(target, dict) or target.get(leaf) is None:
            continue
        value = _text(issue["value"]) == "true" if leaf == "requiresReturnToStart" else issue["value"]
        stale = issue.get("from") and _text(target[leaf]) != _text(issue["from"])
        if not stale and target[leaf] != value:
            target[leaf] = value
            applied.append({**issue, "value": value})
    return patched, applied


def critic_prompt(contract: dict) -> str:
    fields = {f: (v if isinstance(v, tuple) else "free text" if v is None else "list of sentences")
              for f, v in PATCHABLE.items()}
    return ("Check this exercise contract for internal contradictions. Reply with JSON "
            '{"issues": [{"field", "value", "from", "evidence"}]}; use [] when consistent. '
            "Only these fields may be patched, with these values:\n"
            + json.dumps(fields) + "\nContract:\n" + json.dumps(contract, sort_keys=True))


def critique(contract: dict, client: ModelClient, timeout_s: float, retries: int = 1) -> tuple[dict, list[dict]]:
    """Ask the critic (one retry on an invalid reply or client error) and apply its valid patches."""
    for _ in range(retries + 1):
        try:
            issues = parse_issues(client.ask(critic_prompt(contract), (), timeout_s))
        except ClientError:
            continue
        if issues is not None:
            return apply_patches(contract, issues)
    return contract, []


def is_trusted_definition(definition: dict) -> bool:
    """Approved library/manual definition with a complete review record and an explicit bilateral flag."""
    if not isinstance(definition, dict) or "bilateralExecution" not in definition:
        return False
    if str(definition.get("source") or "").strip().lower() not in TRUSTED_SOURCES:
        return False
    review = definition.get("review")
    if review is None:
        return True
    return isinstance(review, dict) and review.get("status") == "approved" and all(
        review.get(k) for k in ("approvedAtUtc", "reviewArtifactSha256", "proposalContractSha256"))


def readiness(definitions: dict[str, dict]) -> dict[str, str]:
    """Per exercise id: ``ready`` when trusted, ``needs_review`` otherwise (pending drafts are only queued)."""
    return {k: "ready" if is_trusted_definition(d) else "needs_review" for k, d in definitions.items()}


def query_aliases(contract: dict | None, limit: int = 5, item_limit: int = 80) -> tuple[str, ...]:
    """Cleaned ``youtubeQueryAliases`` from a contract."""
    raw = (contract or {}).get("youtubeQueryAliases")
    items = [re.sub(r"\s+", " ", str(a)).strip()[:item_limit] for a in raw] if isinstance(raw, list) else []
    return tuple(dict.fromkeys(a for a in items if a))[:limit]
