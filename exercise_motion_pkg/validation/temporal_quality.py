"""Checks on the final exported tracks, independent of camera and root travel."""
from __future__ import annotations

from exercise_motion_pkg.motion_metrics import (
    DISCONTINUITY_JOINT_SUFFIXES, _metric_grid_samples, _reference_residual_on_grid,
    body_local_head_direction, body_orientation_axes, loop_motion_window, refresh_motion_bounds,
    track_discontinuity_metrics, transport_side,
)

import math
import statistics
from typing import Any

import numpy as np

from exercise_motion_pkg.render_geometry import (
    _cross3, _unit, rendered_leg_sides,
    _rendered_leg_sides as _rendered_leg_sides,
    coordinate_knee_side as coordinate_knee_side,
)
from exercise_motion_pkg.fitting.contacts.bone_transport import transport_corrected_bone_sides
from exercise_motion_pkg.fitting.anatomy.temporal_metrics import (
    SPIKE_JOINT_NAMES,
    intra_clip_detector_domain,
    third_difference_jerk_failure_evidence,
    _valid_metric_clock,
    body_orientation_noise,
    body_orientation_noise_from_payload,
    introduced_joint_spike_limit,
    introduced_joint_spikes,
    split_loop_motion_events,
    loop_intra_clip_events,
    intra_clip_event_identities,
    intra_clip_event_regressions,
    metric_grid_signed_vectors,
    fixed_position_event_vectors,
    intra_clip_event_signed_vectors,
    intra_clip_event_magnitude_growth,
)


def bone_roll_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    """Locate abrupt axial changes separately from anatomical joint angles.

    Smooth pronation, including angles crossing +/-180, is permitted. Missing
    samples split the track; they must never be joined into a fictitious step.
    """
    frames = payload.get("frames", [])
    keys = sorted({key for frame in frames for key in frame.get("boneSides", {})})
    events = []
    maximum = 0.0
    fps = max(1.0, float(payload.get("fps") or 30))
    for key in keys:
        if "->" not in key:
            continue
        start, end = key.split("->", 1)
        previous = None
        steps: dict[int, float] = {}
        for index, frame in enumerate(frames):
            joints = frame.get("joints", {})
            side_value = frame.get("boneSides", {}).get(key)
            if side_value is None or start not in joints or end not in joints:
                previous = None
                continue
            axis = _unit(np.asarray(joints[end], dtype=float) - joints[start])
            side = np.asarray(side_value, dtype=float)
            side = _unit(side - axis * np.dot(side, axis)) if axis is not None else None
            if side is None:
                previous = None
                events.append({"bone": key, "frameIndex": index, "reason": "invalid_bone_orientation"})
                continue
            if previous is not None:
                transported = transport_side(previous[1], previous[0], axis)
                if transported is not None:
                    angle = math.degrees(math.atan2(float(np.dot(axis, _cross3(transported, side))),
                                                   float(np.dot(transported, side))))
                    steps[index] = angle
                    maximum = max(maximum, abs(angle))
            previous = axis, side
        for index, angle in steps.items():
            neighbours = [steps[j] for j in range(index - 3, index + 4) if j != index and j in steps]
            if len(neighbours) < 3:
                continue
            expected = statistics.median(neighbours)
            # Time-scaled limits plus an absolute orientation jump floor.
            threshold = max(15.0, 600.0 / fps)
            reversal = any(angle * steps.get(j, 0) < 0 and abs(steps.get(j, 0)) > 12
                           for j in (index - 1, index + 1, index + 2))
            if reversal:
                threshold = max(12.0, 360.0 / fps)
            if abs(angle - expected) > threshold and (abs(angle) > 25 or reversal):
                events.append({"bone": key, "frameIndex": index, "stepDegrees": angle,
                               "localExpectedStepDegrees": expected, "reason": "axial_twist_discontinuity"})
    return {"available": bool(keys), "severe": bool(events), "maxStepDegrees": maximum, "events": events}


def rendered_bone_roll_metrics(payload: dict[str, Any], *, use_fixed_rig=True) -> dict[str, Any]:
    frames = payload.get("frames", [])
    rig = payload.get("fixedRig")
    if use_fixed_rig and frames and isinstance(rig, dict) and "materialFrames" in rig:
        # The renderer replaces serialized native foot axes (and joint poses)
        # with fixed-rig playback. A pose repair may leave those derived frame
        # fields stale; auditing them can both hide real roll and invent roll.
        # Resolve the same owner without mutating evidence or calibration.
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig
        sampling = _native_sampling_rig(payload)
        points, axes = sample_rig(
            sampling, np.arange(len(frames), dtype=float),
            wrap=(payload.get("loop") or {}).get("enabled") is True,
            return_side_axes=True)
        frames = [
            {**frame, "joints": dict(zip(rig["jointNames"], points[index].tolist())),
             "boneSides": {
                 **frame.get("boneSides", {}),
                 **{f"{side}_ankle->{side}_foot": values[index].tolist()
                    for side, values in axes.items()}}}
            for index, frame in enumerate(frames)]
    resolved = rendered_leg_sides(frames)
    metrics = bone_roll_metrics({**payload, "frames": [
        {**frame, "boneSides": {**frame.get("boneSides", {}), **sides}}
        for frame, sides in zip(frames, resolved)
    ]})
    metrics["orientationSource"] = "exported_forearms_and_rendered_leg_frames"
    metrics["renderedLegFrameCount"] = sum(bool(sides) for sides in resolved)
    return metrics
