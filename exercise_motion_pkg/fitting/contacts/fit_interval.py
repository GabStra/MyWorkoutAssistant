"""Bind physical source bounds without revalidating or promoting a stale fit receipt."""
from __future__ import annotations

from typing import Any

from ...contracts.artifact_lineage import BOUNDED_MOVEMENT_SELECTION, CYCLE_SELECTION


def attach_materialized_source_interval(
    movement_payload: dict[str, Any],
    selection_evidence: dict[str, Any],
    *,
    selection_class: str,
) -> bool:
    """Keep source-frame bounds alongside any fit-local loop bounds."""
    selection_key = (
        "cycleSelection"
        if selection_class == CYCLE_SELECTION
        else "boundedMovementSelection"
        if selection_class == BOUNDED_MOVEMENT_SELECTION
        else None
    )
    selection = (
        selection_evidence.get(selection_key)
        if selection_key is not None
        else None
    )
    interval = selection.get("sourceInterval", selection.get("interval")) if isinstance(selection, dict) else None
    loop = movement_payload.get("loop")
    if not isinstance(interval, dict) or not isinstance(loop, dict):
        return False
    fit_report = movement_payload.get("controlledMotionFit")
    immutable_fit = isinstance(fit_report, dict) and (
        fit_report.get("validationOnly") is True
        or "immutableValidationBinding" in fit_report
    )
    fit_pose_digest = None
    fit_source_evidence_digest = None
    if not immutable_fit and isinstance(fit_report, dict) and fit_report.get("applied") is True:
        from .pose_identity import pose_digest
        from ..anatomy.fit_source_evidence import controlled_motion_fit_source_evidence_digest

        fit_pose_digest = pose_digest(movement_payload)
        fit_source_evidence_digest = controlled_motion_fit_source_evidence_digest(movement_payload)
    loop.update({
        "sourceStartFrame": interval.get("startFrame"),
        "sourceEndFrame": interval.get("endFrame"),
        "sourceStartTimeSec": interval.get("startTimeSec"),
        "sourceEndTimeSec": interval.get("endTimeSec"),
    })
    if immutable_fit:
        from .pose_identity import invalidate_changed_controlled_motion_receipt

        checked = invalidate_changed_controlled_motion_receipt(movement_payload)
        movement_payload["controlledMotionFit"] = checked["controlledMotionFit"]
        return True
    if (
        isinstance(fit_report, dict)
        and fit_report.get("applied") is True
        and fit_report.get("outputPoseDigest") == fit_pose_digest
    ):
        # These source bounds bind the selected lineage; they do not alter the
        # fitted frames or the fit-local loop. Keep the pose digest current so
        # valid selected artifacts remain reusable by downstream gates.
        fit_report["outputPoseDigest"] = pose_digest(movement_payload)
    if (
        isinstance(fit_report, dict)
        and fit_report.get("applied") is True
        and fit_report.get("fitSourceEvidenceDigest") == fit_source_evidence_digest
    ):
        from ..anatomy.fit_source_evidence import controlled_motion_fit_source_evidence_digest

        fit_report["fitSourceEvidenceDigest"] = controlled_motion_fit_source_evidence_digest(
            movement_payload
        )
    return True
