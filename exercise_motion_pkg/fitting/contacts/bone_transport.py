"""Carry bone roll across position corrections while respecting support evidence."""
from __future__ import annotations

import numpy as np
from typing import Any

from exercise_motion_pkg.contracts.foot_axes import NATIVE_FOOT_SIDE_AXIS_PROVENANCE
from exercise_motion_pkg.motion_metrics import transport_side
from exercise_motion_pkg.render_geometry import _cross3, _unit


def transport_corrected_bone_sides(previous_frames: list[dict[str, Any]], payload: dict[str, Any]) -> None:
    """Keep axial orientation attached to a bone when an IK pass moves its joints."""
    previous_frames = list(previous_frames)
    for frame_index, frame in enumerate(payload.get("frames", [])):
        for key, provenance in (frame.get("boneSideProvenance") or {}).items():
            if provenance != NATIVE_FOOT_SIDE_AXIS_PROVENANCE:
                continue
            try:
                start, end = key.split("->", 1)
                axis = np.asarray(frame["boneSides"][key], dtype=float)
                source_frame = previous_frames[frame_index] if frame_index < len(previous_frames) else frame
                forward = np.asarray(source_frame["joints"][end], dtype=float) - np.asarray(source_frame["joints"][start], dtype=float)
                unit_forward = _unit(forward) if np.isfinite(forward).all() else None
                if (axis.shape != (3,) or not np.isfinite(axis).all()
                        or abs(float(np.linalg.norm(axis)) - 1.0) > 1e-4
                        or unit_forward is None):
                    raise ValueError
                # The side is a model-pose estimate, not an exact function of the
                # reference joints: grounding, fit and timing passes legitimately
                # move the bones after it was produced, so a usable side is only
                # approximately perpendicular to the reference axis. Reject only
                # genuine malformation (a side parallel to the bone, which carries
                # no roll); the projection below re-orthonormalizes a stale side
                # instead of aborting the whole payload.
                if abs(float(np.dot(axis, unit_forward))) > 1.0 - 1e-6:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"Malformed qualified bone side for {key}.")
    for before, after in zip(previous_frames, payload.get("frames", [])):
        for key, value in list(after.get("boneSides", {}).items()):
            if "->" not in key:
                continue
            start, end = key.split("->", 1)
            if not all(start in frame.get("joints", {}) and end in frame.get("joints", {})
                       for frame in (before, after)):
                continue
            axes = [_unit(np.asarray(frame["joints"][end]) - frame["joints"][start])
                    for frame in (before, after)]
            if any(axis is None for axis in axes):
                continue
            side = _unit(np.asarray(value) - axes[0] * np.dot(value, axes[0]))
            if side is not None:
                transported = transport_side(side, axes[0], axes[1])
                if transported is not None:
                    after["boneSides"][key] = transported.tolist()
    # A confirmed sole contact owns shoe roll. Transporting the old roll after
    # correcting pitch would preserve the very tilt the support repair removed.
    from exercise_motion_pkg.surface_binding import support_evidence, evidence_is_complete
    evidence = support_evidence(payload)
    if evidence.get('status') == 'confirmed' and evidence_is_complete(evidence, payload.get('jointNames', [])):
        for contact in evidence.get('soleContacts', []):
            _, ankle, toe = contact['joints']
            normal = np.asarray(contact['normal'], dtype=float)
            key = f'{ankle}->{toe}'
            for frame in payload.get('frames', []):
                if (frame.get('boneSideProvenance') or {}).get(key) == (
                        NATIVE_FOOT_SIDE_AXIS_PROVENANCE):
                    # The native sole solver owns the corrected model frame;
                    # this cross-product cannot represent calibrated heel/toe offsets.
                    continue
                forward = np.asarray(frame['joints'][toe])-frame['joints'][ankle]
                side = _unit(_cross3(forward, normal))
                if side is not None:
                    frame.setdefault('boneSides', {})[key] = side.tolist()
    # Timed ground patches also own sole roll, even without torso bodySupport.
    # This rotates mesh axes only; toe-only pitch and all joint positions stay free.
    from exercise_motion_pkg.support_contacts import motion_space_support_evidence, observed_ground_contact_mask
    frames = payload.get('frames', [])
    names = payload.get('jointNames', [])
    timed_evidence = motion_space_support_evidence(payload)
    ground = observed_ground_contact_mask(timed_evidence, names, len(frames))
    if frames and names:
        from exercise_motion_pkg.foot_geometry import calibrated_foot_rest_pitches
        payload['footRestPitchRadians'] = {
            **calibrated_foot_rest_pitches(
                np.asarray([[frame['joints'][name] for name in names] for frame in frames]),
                names, timed_evidence,
                frame_times=[frame.get('sourceTimeSec') for frame in frames],
                canonical_execution=payload.get('canonicalExecution')),
            **payload.get('footRestPitchRadians', {}),
        }
    for leg in ('left', 'right'):
        ankle, toe = f'{leg}_ankle', f'{leg}_foot'
        if toe not in names:
            continue
        for index in np.flatnonzero(ground[:, names.index(toe)]):
            frame = frames[index]
            if ankle not in frame.get('joints', {}) or toe not in frame.get('joints', {}):
                continue
            key = f'{ankle}->{toe}'
            if (frame.get('boneSideProvenance') or {}).get(key) == (
                    NATIVE_FOOT_SIDE_AXIS_PROVENANCE):
                # A qualified model-pose estimate already carries the ankle
                # bone roll; the legacy global-up convention would replace it.
                continue
            forward = np.asarray(frame['joints'][toe]) - frame['joints'][ankle]
            side = _unit(_cross3(forward, np.array([0., 1., 0.])))
            if side is not None:
                frame.setdefault('boneSides', {})[key] = side.tolist()
