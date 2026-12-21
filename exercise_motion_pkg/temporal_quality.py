"""Checks on the final exported tracks, independent of camera and root travel."""
from __future__ import annotations

from .motion_metrics import (
    DISCONTINUITY_JOINT_SUFFIXES, _metric_grid_samples, _reference_residual_on_grid,
    body_local_head_direction, body_orientation_axes, loop_motion_window, refresh_motion_bounds,
    track_discontinuity_metrics, transport_side,
)

import math
import statistics
from typing import Any

import numpy as np

from .render_geometry import (
    _cross3, _unit, rendered_leg_sides,
    _rendered_leg_sides as _rendered_leg_sides,
    coordinate_knee_side as coordinate_knee_side,
)


def intra_clip_detector_domain(points, names, *, fps, knot_count):
    """All identities the introduced-event producer can admit before the seam.

    Root-relative residuals use three consecutive velocities (time index +2).
    Only the detector's structural joint and clock exclusions are applied;
    current severity, speed, coordination and reference curvature never prune.
    """
    times, _ = _metric_grid_samples(np.asarray(points), fps)
    evaluation_fps = max(30., float(fps))
    end = float(knot_count) / fps - max(1.5 / fps, 1.5 / evaluation_fps)
    return [
        {'joint': name, 'metricSampleIndex': index}
        for name in names if name.endswith(DISCONTINUITY_JOINT_SUFFIXES)
        for index in range(max(0, len(times) - 3))
        if times[index + 2] < end
    ]


def third_difference_jerk_failure_evidence(
    points, reference, joint_names, *, fps, fit_times=None, source_times=None,
    top_joint_count=6, top_window_count=4, window_seconds=0.2,
):
    """Decompose excess third-difference energy without retaining fit poses."""
    values = np.asarray(points, dtype=float)
    baseline = np.asarray(reference, dtype=float)
    names = list(joint_names)
    if (values.ndim != 3 or values.shape[-1] != 3 or values.shape[1] != len(names)
            or baseline.shape != values.shape or values.shape[0] < 4
            or not np.isfinite(values).all() or not np.isfinite(baseline).all()
            or not np.isfinite(fps) or fps <= 0):
        return {"available": False, "reason": "invalid_jerk_tracks"}

    output_d3 = np.diff(values, n=3, axis=0)
    source_d3 = np.diff(baseline, n=3, axis=0)
    output_energy_by_joint = np.mean(output_d3 ** 2, axis=(0, 2))
    source_energy_by_joint = np.mean(source_d3 ** 2, axis=(0, 2))
    output_rms = float(np.sqrt(np.mean(output_energy_by_joint)))
    source_rms = float(np.sqrt(np.mean(source_energy_by_joint)))
    total_energy = float(np.sum(output_energy_by_joint))
    joint_order = np.argsort(output_energy_by_joint)[::-1][:max(0, int(top_joint_count))]
    joints = []
    for index in joint_order:
        output_joint_rms = float(np.sqrt(output_energy_by_joint[index]))
        source_joint_rms = float(np.sqrt(source_energy_by_joint[index]))
        joints.append({
            "joint": names[int(index)],
            "outputRms": output_joint_rms,
            "sourceRms": source_joint_rms,
            "energyFraction": float(output_energy_by_joint[index] / total_energy)
                if total_energy > 0 else 0.,
            "rmsRatio": float(output_joint_rms / source_joint_rms)
                if source_joint_rms > 1e-12 else None,
        })

    fit_clock = _valid_metric_clock(fit_times, len(values))
    source_clock = _valid_metric_clock(source_times, len(values))
    sample_count = len(output_d3)
    window_samples = min(sample_count, max(1, int(round(float(fps) * window_seconds))))
    output_sample_energy = np.mean(output_d3 ** 2, axis=(1, 2))
    source_sample_energy = np.mean(source_d3 ** 2, axis=(1, 2))
    candidates = []
    for start in range(sample_count - window_samples + 1):
        stop = start + window_samples
        output_energy = float(np.mean(output_sample_energy[start:stop]))
        source_energy = float(np.mean(source_sample_energy[start:stop]))
        excess_energy = output_energy - source_energy
        if excess_energy <= 0:
            continue
        last_frame = stop + 2  # Each third-difference sample spans four keyframes.
        window = {
            "startFrame": start,
            "endFrame": last_frame,
            "sampleCount": window_samples,
            "outputRms": float(np.sqrt(output_energy)),
            "sourceRms": float(np.sqrt(source_energy)),
            "excessEnergy": excess_energy,
        }
        if fit_clock is not None:
            window["fitTimeStartSec"] = float(fit_clock[start])
            window["fitTimeEndSec"] = float(fit_clock[last_frame])
        if source_clock is not None:
            window["sourceTimeStartSec"] = float(source_clock[start])
            window["sourceTimeEndSec"] = float(source_clock[last_frame])
        candidates.append(window)
    candidates.sort(key=lambda window: window["excessEnergy"], reverse=True)
    selected = []
    for candidate in candidates:
        if any(candidate["startFrame"] <= kept["endFrame"]
               and kept["startFrame"] <= candidate["endFrame"] for kept in selected):
            continue
        selected.append(candidate)
        if len(selected) >= max(0, int(top_window_count)):
            break

    reconstructed_rms = float(np.sqrt(np.mean([
        float(np.mean(output_d3[:, index, :] ** 2)) for index in range(len(names))
    ])))
    return {
        "available": True,
        "policy": "source_relative_third_difference_energy_v1",
        "globalOutputRms": output_rms,
        "globalSourceRms": source_rms,
        "globalOutputRmsFromJointContributions": reconstructed_rms,
        "topJointContributions": joints,
        "topExcessWindows": selected,
        "windowSeconds": window_samples / float(fps),
    }


def _valid_metric_clock(values, expected_count):
    if values is None:
        return None
    clock = np.asarray(values, dtype=float)
    if clock.shape != (expected_count,) or not np.isfinite(clock).all():
        return None
    return clock


def body_orientation_noise(points, names, reference, fps):
    """Detect added rotation roughness, not whether the source motion is correct.

    Unit-axis second differences avoid Euler wrap and world-frame dependence.
    Values are degree equivalents normalized to a 30 Hz sampling interval.
    """
    if len(points) < 5 or not np.isfinite(fps) or fps <= 0:
        return {'available': False, 'severe': False}
    axes = body_orientation_axes(points, names)
    source_axes = body_orientation_axes(reference, names)
    if not axes.shape[1] or axes.shape != source_axes.shape:
        return {'available': False, 'severe': False}
    def roughness(track):
        differences = np.diff(track, n=2, axis=0)
        return float(np.rad2deg(np.sqrt(np.mean(np.sum(differences**2, axis=-1)))) * (fps / 30.)**2)
    before, after = roughness(source_axes), roughness(axes)
    threshold = max(.5, before * 2.5)
    return {'available': True, 'severe': after > threshold,
            'sourceRmsDegreesAt30Hz': before, 'outputRmsDegreesAt30Hz': after,
            'limitDegreesAt30Hz': threshold, 'policy': 'introduced_body_rotation_noise_v1'}


def body_orientation_noise_from_payload(payload):
    names = ['left_hip', 'right_hip', 'pelvis', 'neck']
    frames = payload.get('frames') or []
    if not frames or any(any(n not in (f.get('joints') or {}) for n in names)
                         for f in frames):
        return {'available': False, 'severe': False}
    reference_field = 'controlledArticulationReferenceJoints'
    if not all(
        all(n in (frame.get(reference_field) or {}) for n in names)
        for frame in frames
    ):
        reference_field = 'sourceJoints'
    if any(any(n not in (frame.get(reference_field) or {}) for n in names) for frame in frames):
        return {'available': False, 'severe': False}
    points = np.asarray([[frame['joints'][n] for n in names] for frame in frames], dtype=float)
    reference = np.asarray(
        [[frame[reference_field][n] for n in names] for frame in frames],
        dtype=float,
    )
    return body_orientation_noise(points, names, reference, float(payload.get('fps') or 30.))


def transport_corrected_bone_sides(previous_frames: list[dict[str, Any]], payload: dict[str, Any]) -> None:
    """Keep axial orientation attached to a bone when an IK pass moves its joints."""
    from .reconstruction_convert import NATIVE_FOOT_SIDE_AXIS_PROVENANCE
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
    from .support_geometry import support_evidence, evidence_is_complete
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
    from .contact_constraints import motion_space_support_evidence, observed_ground_contact_mask
    frames = payload.get('frames', [])
    names = payload.get('jointNames', [])
    timed_evidence = motion_space_support_evidence(payload)
    ground = observed_ground_contact_mask(timed_evidence, names, len(frames))
    if frames and names:
        from .foot_geometry import calibrated_foot_rest_pitches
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
        from .rig_sampling import _native_sampling_rig, sample_rig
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


SPIKE_JOINT_NAMES = ("left_wrist", "right_wrist", "left_ankle", "right_ankle",
                     "left_knee", "right_knee", "left_elbow", "right_elbow")


def introduced_joint_spike_limit(before, scale):
    """Largest local residual allowed by the source-amplification spike gate."""
    return np.maximum(np.maximum(scale * .012, before * 2.5), before + scale * .008)


def introduced_joint_spikes(payload: dict[str, Any]) -> dict[str, Any]:
    """Detect local jitter amplified by postprocessing, allowing rigid motion.

    sourceJoints only establish what processing changed; they are not evidence
    that an upstream pose is correct. Root-relative residual lengths are also
    invariant to a fixed camera/world rotation.
    """
    frames = payload.get("frames", [])
    events = []
    spans = []
    for frame in frames:
        points = list(frame.get("joints", {}).values())
        if points:
            spans.append(float(np.linalg.norm(np.ptp(np.asarray(points), axis=0))))
    scale = statistics.median(spans) if spans else 0
    if scale <= 1e-8:
        return {"severe": False, "events": []}
    for i in range(1, len(frames) - 1):
        group = frames[i-1:i+2]
        for name in SPIKE_JOINT_NAMES:
            residuals = []
            for field in ("sourceJoints", "joints"):
                if not all(name in f.get(field, {}) and "pelvis" in f.get(field, {}) for f in group):
                    break
                points = [np.asarray(f[field][name]) - f[field]["pelvis"] for f in group]
                times = [f.get("timeSec") for f in group]
                alpha = ((times[1] - times[0]) / (times[2] - times[0])
                         if all(isinstance(t, (float, int)) for t in times) and times[2] > times[0]
                         else .5)
                residuals.append(float(np.linalg.norm(points[1] - (points[0] * (1-alpha) + points[2] * alpha))))
            if len(residuals) == 2 and residuals[1] > introduced_joint_spike_limit(residuals[0], scale):
                events.append({"joint": name, "frameIndex": i, "before": residuals[0], "after": residuals[1]})
    return {"severe": bool(events), "events": events}

def split_loop_motion_events(metrics, *, knot_count, fps):
    """Split one loop-motion metric into its seam / intra-clip / source buckets.

    The seam verdict owns only the wrap window. Repeating the clip duplicates
    every intra-clip event, so the first copy is the complete unique set; the
    intra-clip window therefore runs up to ``knot_count / fps`` minus the
    metric's own seam tolerance. This is the single source of truth shared by
    production playback (``rig_playback``) and the reduced-feasibility
    admission so both judge the exact same quantity.
    """
    metric_fps = float(metrics.get('evaluationFps')
                       or metrics.get('referenceFps') or 30.)
    seam_time, seam_tolerance = loop_motion_window(knot_count, fps, metric_fps)
    events = metrics.get('events') or []
    seam_events = [
        event for event in events
        if abs(float(event.get('timeSec', -1.)) - seam_time) <= seam_tolerance
        and event.get('absoluteCandidate', True) is not False]
    intra_clip_events = [
        event for event in events
        if float(event.get('timeSec', 0.)) < seam_time - seam_tolerance
        and event.get('introducedByProcessing') is not False]
    source_explained_events = [
        event for event in events
        if float(event.get('timeSec', 0.)) < seam_time - seam_tolerance
        and event.get('introducedByProcessing') is False]
    return seam_events, intra_clip_events, source_explained_events


def loop_intra_clip_events(tracks, *, fps, body_height, knot_count,
                           reference_tracks=None, cyclic=True):
    """Production intra-clip severe events for one stored knot track.

    Returns ``(intra_clip_events, metrics)``. Non-cyclic motion has no loop
    seam or intra-clip duplication, so it reports an empty list.
    """
    if not cyclic:
        return [], {'available': False, 'severe': False, 'events': []}
    reference_kwargs = ({'reference_tracks': reference_tracks,
                         'reference_fps': fps}
                        if reference_tracks is not None else {})
    metrics = track_discontinuity_metrics(
        tracks, root_joint='pelvis', fps=fps, body_height=body_height,
        **reference_kwargs)
    _, intra_clip_events, _ = split_loop_motion_events(
        metrics, knot_count=knot_count, fps=fps)
    return intra_clip_events, metrics


def intra_clip_event_identities(events):
    """Stable ``(joint, rounded time)`` identity for intra-clip severe events."""
    return frozenset(
        (str(event.get('joint')), round(float(event.get('timeSec', 0.)), 2))
        for event in events or [])


def intra_clip_event_regressions(baseline_events, proposal_events):
    """Proposal intra-clip event identities that the baseline did not carry."""
    return sorted(intra_clip_event_identities(proposal_events)
                  - intra_clip_event_identities(baseline_events))

def metric_grid_signed_vectors(
        joint_tracks, *, root_joint, fps, body_height=None,
        reference_tracks=None, reference_fps=None, positions=None):
    """Continuous signed velocity/residual vectors on the shared metric clock.

    Evaluates the *exact* detector sampling and velocity-residual pipeline and
    reports, at each requested position, the signed candidate residual vector,
    the signed source/articulation reference residual vector, their signed
    difference, and the unchanged branch floors and slacks. Positions are
    evaluated whether or not they are currently severe, so a caller can
    differentiate the residual continuously across a branch switch instead of
    reconstructing approximate numbers.

    A position may be given as an explicit integer ``metricSampleIndex`` (the
    residual row returned in every sample) or as ``metricTimeSec``. Derivative
    consumers must use the integer index: converting a detector timestamp back
    to a row by rounding can select a neighbouring sample and silently move the
    measured vector. The index is the stable identity; the time is derived from
    it, never the reverse.
    """
    if (root_joint not in joint_tracks
            or len(joint_tracks[root_joint]) < 5 or float(fps) <= 0.):
        return {'available': False, 'samples': [],
                'referenceStatus': ('not_supplied' if reference_tracks is None
                                    else 'unusable_tracks')}
    names = [name for name, values in joint_tracks.items()
             if len(values) == len(joint_tracks[root_joint])]
    points = np.asarray([joint_tracks[name] for name in names]).transpose(1, 0, 2)
    scale = float(np.median(np.max(np.linalg.norm(
        points[:, :, None] - points[:, None, :], axis=-1), axis=(1, 2))))
    if body_height is not None and np.isfinite(body_height) and body_height > 0:
        scale = float(body_height)
    safe_scale = max(scale, 1e-8)
    native_fps = float(fps)
    grid_fps = max(30., native_fps)
    times, sampled = _metric_grid_samples(points, native_fps)
    root_index = names.index(root_joint)
    relative = sampled - sampled[:, root_index:root_index + 1]
    velocity = np.diff(relative, axis=0)
    residual = velocity[1:-1] - .5 * (velocity[:-2] + velocity[2:])
    reference_residual, reference_evidence = _reference_residual_on_grid(
        reference_tracks, names, root_joint,
        native_fps if reference_fps is None else reference_fps, times,
        reference_fps_assumed=reference_fps is None, output_residual=residual)
    reference_evidence.pop('_reference_velocity', None)

    if positions is None:
        positions = []
    samples = []
    for item in positions:
        wanted_index = None
        wanted_time = None
        if isinstance(item, dict):
            name = str(item.get('joint'))
            wanted_index = item.get('metricSampleIndex')
            if wanted_index is None:
                wanted_time = float(item.get('metricTimeSec', item.get('timeSec', 0.)))
        else:
            name = str(item[0])
            if len(item) > 2 and item[2] is not None:
                wanted_index = item[2]
            else:
                wanted_time = float(item[1])
        if name not in names:
            continue
        if wanted_index is None:
            index = int(np.argmin(np.abs(times - wanted_time))) - 2
        else:
            index = int(wanted_index)
        if index < 0 or index >= residual.shape[0]:
            continue
        column = names.index(name)
        candidate = np.asarray(residual[index, column], dtype=float)
        reference = (np.asarray(reference_residual[index, column], dtype=float)
                     if reference_residual is not None else np.zeros(3, dtype=float))
        added = candidate - reference
        candidate_meters = float(np.linalg.norm(candidate))
        reference_meters = float(np.linalg.norm(reference))
        added_meters = float(np.linalg.norm(added))
        magnitude_floor = float(max(reference_meters / 3., .003 * safe_scale))
        vector_floor = float(max(1.4 * reference_meters, .015 * safe_scale))
        samples.append({
            'joint': name,
            'metricTimeSec': float(times[index + 2]),
            'metricSampleIndex': int(index),
            'signedCandidateResidualMeters': candidate.tolist(),
            'signedReferenceResidualMeters': reference.tolist(),
            'signedAddedResidualMeters': added.tolist(),
            'candidateResidualMeters': candidate_meters,
            'referenceResidualMeters': reference_meters,
            'addedResidualMeters': added_meters,
            'magnitudeBranchFloorMeters': magnitude_floor,
            'vectorBranchFloorMeters': vector_floor,
            'magnitudeBranchSlackMeters': float(
                candidate_meters - reference_meters - magnitude_floor),
            'vectorBranchSlackMeters': float(added_meters - vector_floor),
            'magnitudeBranchActive': bool(
                candidate_meters - reference_meters - magnitude_floor > 0.),
            'vectorBranchActive': bool(added_meters - vector_floor > 0.),
        })
    return {
        'available': True,
        'referencePolicy': reference_evidence.get('referencePolicy'),
        'referenceStatus': reference_evidence.get('referenceStatus'),
        'bodyScaleMeters': float(scale),
        'evaluationFps': float(grid_fps),
        'metricGridSampleCount': int(residual.shape[0]),
        'samples': samples,
    }


def fixed_position_event_vectors(
        joint_tracks, *, root_joint, fps, positions, body_height=None,
        reference_tracks=None, reference_fps=None):
    """Signed added residual vectors at fixed integer metric positions.

    The detector reports an event only while it is severe. Restoration must keep
    measuring the same position after the event clears; otherwise the missing
    sample becomes an implicit zero and ``decreased`` cannot be distinguished
    from ``disappeared``. Every requested position is therefore evaluated
    unconditionally on the shared metric grid. A position that cannot be
    evaluated is reported ``available=False``/``missing=True`` and is never
    filled with a zero vector.
    """
    positions = list(positions or [])
    vectors = metric_grid_signed_vectors(
        joint_tracks, root_joint=root_joint, fps=fps, body_height=body_height,
        reference_tracks=reference_tracks, reference_fps=reference_fps,
        positions=positions)
    if not vectors.get('available'):
        return {'available': False, 'positions': [], 'missingCount': len(positions),
                'referenceStatus': vectors.get('referenceStatus')}
    by_position = {(sample['joint'], int(sample['metricSampleIndex'])): sample
                   for sample in vectors['samples']}
    evaluated = []
    for item in positions:
        joint = str(item.get('joint'))
        index = int(item.get('metricSampleIndex', -1))
        sample = by_position.get((joint, index))
        if sample is None:
            evaluated.append({'joint': joint, 'metricSampleIndex': index,
                              'available': False, 'missing': True})
            continue
        row = dict(sample)
        row['available'] = True
        row['missing'] = False
        evaluated.append(row)
    return {
        'available': True,
        'referencePolicy': vectors.get('referencePolicy'),
        'referenceStatus': vectors.get('referenceStatus'),
        'bodyScaleMeters': vectors.get('bodyScaleMeters'),
        'evaluationFps': vectors.get('evaluationFps'),
        'positions': evaluated,
    }


def intra_clip_event_signed_vectors(
        joint_tracks, *, root_joint, fps, body_height=None,
        reference_tracks=None, reference_fps=None, fixed_positions=None):
    """Exact signed intra-clip event vectors and restoration branch slacks.

    Shared owner for the playback intra-clip defect. Every event identity,
    severity selection and ``introducedByProcessing`` flag comes straight from
    :func:`track_discontinuity_metrics` (branch parity), while the signed
    candidate/reference/added residual vectors are evaluated by
    :func:`metric_grid_signed_vectors` on the identical metric-grid velocity
    residual the detector uses. No norm surrogate, threshold relaxation or
    source-explained relabelling is introduced.

    ``fixed_positions`` (``[{'joint': ..., 'metricSampleIndex': int}, ...]``)
    are evaluated unconditionally and returned as ``fixedSamples`` with a
    ``detected`` flag. ``events`` remains the unchanged detected-only production
    set; ``fixedSamples`` is the continuous exposure a restoration model must
    use so a cleared event keeps a measured, non-zero-filled vector.
    """
    if (root_joint not in joint_tracks
            or len(joint_tracks[root_joint]) < 5 or float(fps) <= 0.):
        return {'available': False, 'events': [], 'fixedSamples': [],
                'referenceStatus': ('not_supplied' if reference_tracks is None
                                    else 'unusable_tracks')}
    metrics = track_discontinuity_metrics(
        joint_tracks, root_joint=root_joint, fps=fps, body_height=body_height,
        reference_tracks=reference_tracks, reference_fps=reference_fps)
    if not metrics.get('available'):
        return {'available': False, 'events': [], 'fixedSamples': [],
                'referenceStatus': metrics.get('referenceStatus')}
    detected_events = list(metrics.get('events') or [])
    detected_keys = []
    requested = []
    for event in detected_events:
        index = event.get('metricSampleIndex')
        if index is None:
            continue
        key = (str(event.get('joint')), int(index))
        detected_keys.append(key)
        requested.append({'joint': key[0], 'metricSampleIndex': key[1]})
    for item in fixed_positions or []:
        requested.append({'joint': str(item.get('joint')),
                          'metricSampleIndex': int(item.get('metricSampleIndex'))})
    vectors = metric_grid_signed_vectors(
        joint_tracks, root_joint=root_joint, fps=fps, body_height=body_height,
        reference_tracks=reference_tracks, reference_fps=reference_fps,
        positions=requested)
    if not vectors.get('available'):
        return {'available': False, 'events': [], 'fixedSamples': [],
                'referenceStatus': vectors.get('referenceStatus')}
    by_position = {(sample['joint'], int(sample['metricSampleIndex'])): sample
                   for sample in vectors['samples']}
    events = []
    for event in detected_events:
        index = event.get('metricSampleIndex')
        if index is None:
            continue
        sample = by_position.get((str(event.get('joint')), int(index)))
        if sample is None:
            continue
        row = dict(sample)
        row.update({
            'identity': [row['joint'], round(float(event.get('timeSec', 0.)), 2)],
            'timeSec': float(event.get('timeSec', 0.)),
            'introducedByProcessing': bool(event.get('introducedByProcessing')),
            'absoluteCandidate': bool(event.get('absoluteCandidate')),
            'stepBodyRatioAt30Hz': float(event.get('stepBodyRatioAt30Hz', 0.)),
            'velocityResidualBodyRatioAt30Hz': float(
                event.get('velocityResidualBodyRatioAt30Hz', 0.)),
            'referenceVelocityResidualBodyRatioAt30Hz': float(
                event.get('referenceVelocityResidualBodyRatioAt30Hz', 0.)),
            'residualVectorExcessBodyRatioAt30Hz': float(
                event.get('residualVectorExcessBodyRatioAt30Hz', 0.)),
        })
        events.append(row)
    detected_key_set = set(detected_keys)
    fixed_samples = []
    for item in fixed_positions or []:
        joint = str(item.get('joint'))
        index = int(item.get('metricSampleIndex'))
        sample = by_position.get((joint, index))
        if sample is None:
            fixed_samples.append({'joint': joint, 'metricSampleIndex': index,
                                  'available': False, 'missing': True,
                                  'detected': False})
            continue
        row = dict(sample)
        row['available'] = True
        row['missing'] = False
        row['detected'] = (joint, index) in detected_key_set
        row['identity'] = [joint, round(float(row['metricTimeSec']), 2)]
        fixed_samples.append(row)
    return {
        'available': True,
        'policy': metrics.get('policy'),
        'referencePolicy': metrics.get('referencePolicy'),
        'referenceStatus': vectors.get('referenceStatus'),
        'bodyScaleMeters': float(vectors['bodyScaleMeters']),
        'evaluationFps': float(vectors['evaluationFps']),
        'events': events,
        'fixedSamples': fixed_samples,
    }


def intra_clip_event_magnitude_growth(
        baseline_events, proposal_events, *, tolerance_meters=0.):
    """Existing intra-clip identities whose added residual magnitude grew.

    The identity-only guard admits a proposal that keeps every baseline
    identity, even when one of those retained events grows materially worse.
    This regression closes that gap for the shared signed vector exposure:
    it returns every baseline identity that survives into the proposal with a
    larger ``addedResidualMeters`` than ``tolerance_meters`` allows. An identity
    that disappears is a *clear* and is not reported.
    """
    def keyed(events):
        result = {}
        for event in events or []:
            joint = str(event.get('joint'))
            index = event.get('metricSampleIndex')
            if index is not None:
                key = (joint, int(index))
            else:
                time = float(event.get('metricTimeSec', event.get('timeSec', 0.)))
                key = (joint, round(time, 2))
            result[key] = event
        return result

    base = keyed(baseline_events)
    proposal = keyed(proposal_events)
    growth = []
    for identity, before in base.items():
        after = proposal.get(identity)
        if after is None:
            continue
        baseline_meters = float(before.get('addedResidualMeters', 0.))
        proposal_meters = float(after.get('addedResidualMeters', 0.))
        if proposal_meters - baseline_meters > float(tolerance_meters) + 1e-12:
            event_time = float(before.get(
                'metricTimeSec', before.get('timeSec', 0.)))
            growth.append({
                'identity': [identity[0], round(event_time, 2)],
                'baselineAddedMeters': baseline_meters,
                'proposalAddedMeters': proposal_meters,
                'growthMeters': proposal_meters - baseline_meters,
            })
    return sorted(growth, key=lambda item: (item['identity'][0], item['identity'][1]))
