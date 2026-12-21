"""Acceptance policy: how independent failures, missing evidence and review combine. Pure.

Ported from legacy validation/acceptance.py decide_acceptance (same precedence, same reason strings).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_EVIDENCE_INCOMPLETE = frozenset({
    "source_support_contact_evidence_incomplete", "source_support_observation_invalid",
    "source_support_mapping_unavailable"})
_RENDER_PREFIXES = ("materialized_exported_preview_", "materialized_preview_video_", "final_render_")
_REQUIRED_METRICS = frozenset({
    "materialized_motion_metrics_unavailable", "materialized_preview_readability_metrics_unavailable",
    "materialized_kinematic_metrics_unavailable", "materialized_hand_lock_arm_metrics_unavailable",
    "materialized_paired_hands_metrics_unavailable"})


@dataclass(frozen=True)
class Decision:
    status: str  # valid | invalid | needs_manual_review
    owner: str | None
    reasons: tuple[str, ...]
    can_regenerate: bool = False


def evidence_gaps(metrics: dict[str, Any]) -> list[str]:
    required = set(_REQUIRED_METRICS)
    if metrics.get("loopContinuityRequired"):
        required.add("materialized_loop_bridge_metrics_unavailable")
    skipped = set(metrics.get("skippedReasons") or [])
    gaps = sorted(skipped & required)
    if not metrics:
        gaps.append("materialized_output_evidence_missing")
    for name, value in metrics.items():
        if isinstance(value, dict) and value.get("required") is True and (
                value.get("available") is False or value.get("evaluated") is False or value.get("passed") is None):
            gaps.append(f"required_evidence_unavailable:{name}")
    if "materialized_output_skeleton_missing" in skipped:
        gaps.append("materialized_output_skeleton_missing")
    return list(dict.fromkeys(gaps))


def _is_concrete(reason: str) -> bool:
    soft = any(word in reason for word in ("unavailable", "missing", "validator_failed"))
    return reason not in _EVIDENCE_INCOMPLETE and not soft


def _source_failure(reason: str) -> bool:
    return "source" in reason and any(w in reason for w in ("incomplete", "identity", "boundary", "variant"))


def _review_decision(review: dict[str, Any], review_rejections: list[str], require_review: bool) -> Decision:
    if review.get("advisoryOnly") is True:
        if require_review:
            return Decision("needs_manual_review", "rendering", ("required_render_evidence_missing",))
        return Decision("valid", None, ())
    if review.get("failureOwner") == "review" or review.get("reviewStatus") == "needs_manual_review":
        return Decision("needs_manual_review", review.get("failureOwner") or "review",
                        tuple(review_rejections or ["review_unresolved"]))
    if review_rejections:
        owner = review.get("failureOwner") or "motion_output"
        return Decision("invalid", owner, tuple(review_rejections), owner == "motion_output")
    if require_review and review.get("passed") is not True:
        return Decision("needs_manual_review", "review", ("visual_review_not_approved",))
    return Decision("valid", None, ())


def decide(metrics: dict[str, Any], review: dict[str, Any], *, deterministic_rejections: list[str],
           review_rejections: list[str], require_visual_review: bool = True) -> Decision:
    """Independent failures survive review uncertainty; missing evidence can never approve."""
    rejections = [r for r in deterministic_rejections if r != "physical_balance_requires_review"]
    all_reasons = tuple(dict.fromkeys(rejections))
    concrete = [r for r in rejections if _is_concrete(r)]
    if concrete:
        if all(r.startswith(_RENDER_PREFIXES) for r in concrete):
            return Decision("invalid", "rendering", all_reasons)
        from_source = any(_source_failure(r) for r in concrete)
        return Decision("invalid", "source" if from_source else "motion_output", all_reasons, not from_source)
    gaps = evidence_gaps(metrics)
    if gaps or rejections:
        return Decision("needs_manual_review", "evidence", tuple(dict.fromkeys([*gaps, *rejections])))
    return _review_decision(review, review_rejections, require_visual_review)
