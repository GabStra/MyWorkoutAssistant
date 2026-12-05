"""Checks on the final exported tracks, independent of camera and root travel."""
from __future__ import annotations

import math
import statistics
from typing import Any

import numpy as np


DISCONTINUITY_JOINT_SUFFIXES = ('elbow', 'wrist', 'hand', 'ankle', 'foot')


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


def _metric_grid_samples(points, native_fps):
    """Sample output points on the shared metric clock (never coarser than 30 Hz).

    This is the single sampling owner for the loop-motion detector and the
    signed vector exposure. Inputs at or above 30 Hz are judged on their own
    samples; slower inputs are resampled with a monotone PCHIP so linear
    upsampling never manufactures alternating zero/change acceleration.
    """
    native_fps = float(native_fps)
    old_times = np.arange(len(points))/native_fps
    if native_fps >= 30.:
        return old_times, points
    from scipy.interpolate import PchipInterpolator
    times = np.arange(int(np.floor(old_times[-1]*30+1e-8))+1)/30.
    sampled = PchipInterpolator(old_times, points, axis=0)(times)
    return times, sampled


def track_discontinuity_metrics(joint_tracks, *, root_joint, fps=30., body_height=None,
                                reference_tracks=None, reference_fps=None,
                                constraint_out=None, constraints_only=False):
    """Distinguish a local motion discontinuity from a smooth speed maximum.

    ``constraints_only`` populates the identical signed constraints but omits
    diagnostic events/alignment summaries and does not return a verdict.

    Evaluate on a common time grid that never subsamples the input: inputs at
    or below 30 Hz share the historical 30 Hz grid, faster inputs are sampled
    at their own rate so a one-frame defect at 45/60/120 fps can no longer be
    aliased away between grid samples. Step and residual thresholds are
    normalised to their 30 Hz-equivalent magnitudes, so the verdict for
    smooth, impulse and kink content is rate-invariant. Large displacement
    alone is not a tracking jump; it must also depart abruptly from
    neighbouring velocities.

    When ``reference_tracks`` (the source/articulation authority at the same
    clip rate, extended to the evaluated span) is supplied, every candidate is
    additionally classified against the reference residual *vector* at that
    sample, not only its magnitude. A candidate the source already contains at
    comparable magnitude and direction is source-faithful; a residual the
    output adds on top of the reference - in magnitude or in a direction the
    reference did not take - is reported as ``introducedByProcessing``. The
    vector channel keeps a perpendicular one-frame impulse detectable where
    the source's own curvature previously hid it inside the residual norm.
    Reference availability is never silent: ``referenceStatus`` records
    whether classification ran and, when it did not, exactly why.
    """
    if root_joint not in joint_tracks or len(joint_tracks[root_joint]) < 5 or fps <= 0:
        return {'available': False, 'severe': False, 'events': [],
                'referenceStatus': ('not_supplied' if reference_tracks is None
                                    else 'unusable_tracks')}
    names = [name for name, values in joint_tracks.items() if len(values) == len(joint_tracks[root_joint])]
    points = np.asarray([joint_tracks[name] for name in names]).transpose(1, 0, 2)
    if not np.isfinite(points).all():
        return {'available': False, 'severe': True, 'events': [], 'reason': 'nonfinite_motion'}
    if constraints_only and constraint_out is None:
        raise ValueError("constraint-only evaluation requires a constraint output")
    if body_height is not None and np.isfinite(body_height) and body_height > 0:
        scale = body_height
    else:
        scale = float(np.median(np.max(np.linalg.norm(
            points[:, :, None]-points[:, None, :], axis=-1), axis=(1, 2))))
    native_fps = float(fps)
    grid_fps = max(30., native_fps)
    rate_scale = grid_fps/30.
    times, sampled = _metric_grid_samples(points, native_fps)
    relative = sampled-sampled[:, names.index(root_joint):names.index(root_joint)+1]
    velocity = np.diff(relative, axis=0)
    residual = velocity[1:-1]-.5*(velocity[:-2]+velocity[2:])
    reference_residual, reference_evidence = _reference_residual_on_grid(
        reference_tracks, names, root_joint,
        fps if reference_fps is None else reference_fps, times,
        reference_fps_assumed=reference_fps is None,
        output_residual=None if constraints_only else residual)
    reference_velocity = reference_evidence.pop('_reference_velocity', None)
    if reference_velocity is not None and not constraints_only:
        # Record, never silently trust: the fit must stay within a few percent
        # of the reference's own per-frame travel or every relative threshold
        # below compares residuals from differently scaled clocks.
        ratios = []
        for j, name in enumerate(names):
            if not name.endswith(DISCONTINUITY_JOINT_SUFFIXES):
                continue
            output_pace = float(np.median(np.linalg.norm(velocity[1:-1, j], axis=-1)))
            reference_pace = float(np.median(np.linalg.norm(reference_velocity[1:-1, j], axis=-1)))
            if reference_pace > 1e-9:
                ratios.append(output_pace/reference_pace)
        if ratios:
            reference_evidence['referenceAmplitudeRatio'] = float(np.median(ratios))
    events = []
    for j, name in enumerate(names):
        if not name.endswith(DISCONTINUITY_JOINT_SUFFIXES):
            continue
        safe_scale = max(scale, 1e-8)
        steps = np.linalg.norm(velocity[1:-1, j], axis=-1)/safe_scale*rate_scale
        residual_meters = np.linalg.norm(residual[:, j], axis=-1)
        changes = residual_meters/safe_scale*rate_scale**3
        reference_meters = (
            np.linalg.norm(reference_residual[:, j], axis=-1)
            if reference_residual is not None else None)
        coordinated = np.zeros(len(steps), dtype=bool)
        counterparts = [name.replace('left_', 'right_', 1) if name.startswith('left_') else name.replace('right_', 'left_', 1)]
        if name.endswith('foot'):
            counterparts.append(name[:-4]+'ankle')
        if name.endswith('hand'):
            counterparts.append(name[:-4]+'wrist')
        if name.endswith('ankle'):
            counterparts.append(name[:-5]+'foot')
        if name.endswith('wrist'):
            counterparts.append(name[:-5]+'hand')
        a = velocity[1:-1, j]
        for other in counterparts:
            if other == name or other not in names:
                continue
            b = velocity[1:-1, names.index(other)]
            lengths = np.linalg.norm(a, axis=-1)*np.linalg.norm(b, axis=-1)
            coordinated |= ((np.sum(a*b, axis=-1)/np.maximum(lengths, 1e-12) > .8)
                            & (np.linalg.norm(b, axis=-1) > .5*np.linalg.norm(a, axis=-1)))
        limits = np.where(coordinated, .12, .03)
        # The absolute candidates are what the no-reference caller and the
        # loop-seam verdict see: a fast local step that departs from its
        # neighbours. With a reference, an isolated impulse can also be an
        # introduced defect even below the speed gate (a slow joint spiked by
        # interpolation); that path is source-relative only, so it can never
        # manufacture a seam event.
        candidates = (steps > limits) & (changes > .01)
        absolute_margin = np.maximum(limits-steps, .01-changes)
        introduced_margin = absolute_margin
        introduced_mask = np.zeros(len(steps), dtype=bool)
        if reference_meters is not None:
            excess = residual_meters - reference_meters
            vector_excess = np.linalg.norm(residual[:, j]-reference_residual[:, j], axis=-1)
            # Two independent explanations, neither a relaxation of the other:
            # * magnitude: the reference already carries at least two thirds
            #   of the residual or the raw excess stays under the historical
            #   .003-body absolute floor (unchanged v1416 authority);
            # * direction: the output's residual *vector* departs from the
            #   reference's by more than the fit-vs-reference model mismatch
            #   can explain. .015-body clears the retained artifact's clean
            #   candidate vector-excess maximum (10.7 mm) with 1 mm margin
            #   while a perpendicular 1 cm impulse adds 15 mm of raw residual
            #   at every evaluation rate (impulse residual is grid-rate
            #   invariant); 1.4*|r_ref| clears the worst clean parallel-shape
            #   deviation (29.6/31.4 = 0.94, and 20.8/15.7 = 1.32 at the
            #   anti-parallel samples) so the relative term never fires below
            #   the magnitude channel's own reach.
            introduced_mask = (changes > .01) & (
                (excess > np.maximum(reference_meters/3., .003*safe_scale))
                | (vector_excess > np.maximum(1.4*reference_meters, .015*safe_scale)))
            introduced_margin = np.maximum(
                .01-changes,
                np.minimum(
                    (np.maximum(reference_meters/3., .003*safe_scale)-excess)/safe_scale,
                    (np.maximum(1.4*reference_meters, .015*safe_scale)-vector_excess)/safe_scale))
            candidates = candidates | introduced_mask
        if constraint_out is not None:
            constraint_out[name] = dict(
                times=times[2:-1].copy(), absolute=absolute_margin,
                introduced=introduced_margin,
                # Solver diagnostics only: never freeze these choices in a
                # tangent. Norms and disjunctions must be reevaluated together.
                coordinated=coordinated.copy(),
                absoluteBranch=np.where(limits-steps >= .01-changes, 0, 1),
                introducedBranch=(
                    np.where(
                        .01-changes >= np.minimum(
                            (np.maximum(reference_meters/3., .003*safe_scale)-excess)/safe_scale,
                            (np.maximum(1.4*reference_meters, .015*safe_scale)-vector_excess)/safe_scale),
                        0,
                        np.where(
                            np.maximum(reference_meters/3., .003*safe_scale)-excess
                            <= np.maximum(1.4*reference_meters, .015*safe_scale)-vector_excess,
                            1, 2))
                    if reference_meters is not None else
                    np.where(limits-steps >= .01-changes, 0, 1)),
                referenceEnabled=reference_meters is not None)
        if constraints_only:
            continue
        for index in np.flatnonzero(candidates):
            event = {'joint': name, 'timeSec': float(times[index+2]),
                     'metricSampleIndex': int(index),
                     'stepBodyRatioAt30Hz': float(steps[index]),
                     'velocityResidualBodyRatioAt30Hz': float(changes[index]),
                     'absoluteCandidate': bool(steps[index] > limits[index])}
            if reference_meters is not None:
                reference_change = float(reference_meters[index])
                event['referenceVelocityResidualBodyRatioAt30Hz'] = (
                    reference_change*rate_scale**3/safe_scale)
                event['residualVectorExcessBodyRatioAt30Hz'] = (
                    float(vector_excess[index])*rate_scale**3/safe_scale)
                event['introducedByProcessing'] = bool(introduced_mask[index])
            else:
                event['introducedByProcessing'] = True
            events.append(event)
    if constraints_only:
        # No diagnostic verdict is exposed: consumers must inspect the signed
        # constraints. This mode skips only discarded reporting work, never
        # source-relative or coordination branches used by those constraints.
        return {'available': True, 'evaluationFps': grid_fps}
    result = {'available': True, 'severe': bool(events), 'events': events,
              'policy': 'time_normalized_local_velocity_discontinuity_v1',
              'referenceFps': grid_fps, 'evaluationFps': grid_fps}
    result.update(reference_evidence)
    return result


def _reference_residual_on_grid(reference_tracks, names, root_joint, reference_fps, times,
                                *, reference_fps_assumed=False, output_residual=None):
    """Resample the reference tracks onto the metric grid, returning evidence.

    The reference is expressed on its own clock, so it is interpolated onto the
    exact samples used to evaluate the output. The result never depends on
    extrapolation: a reference shorter than the evaluated span disables
    classification. Every branch reports ``referenceStatus`` plus the reference
    rate and coverage so a caller can see why source-relative explanation is
    or is not available instead of silently reverting to absolute-only
    verdicts. Alignment and scale are recorded, not silently trusted: the
    best small integer frame shift and the reference/output speed ratio are
    reported so producer reference drift is visible in the artifact.
    """
    if reference_tracks is None:
        return None, {'referenceStatus': 'not_supplied'}
    if not isinstance(reference_tracks, dict) or not names:
        return None, {'referenceStatus': 'unusable_tracks'}
    try:
        values = np.asarray([reference_tracks[name] for name in names],
                            dtype=float).transpose(1, 0, 2)
    except (KeyError, TypeError, ValueError):
        return None, {'referenceStatus': 'unusable_tracks'}
    if (values.ndim != 3 or values.shape[1:] != (len(names), 3)
            or values.shape[0] < 5 or not np.isfinite(reference_fps)
            or reference_fps <= 0 or not np.isfinite(values).all()):
        return None, {'referenceStatus': 'unusable_tracks'}
    reference_fps = float(reference_fps)
    evidence = {'referenceStatus': 'enabled',
                'referenceNativeFps': reference_fps,
                'referenceSampleCount': int(values.shape[0]),
                'referenceCoverageEndSec': (len(values)-1)/reference_fps,
                'referencePolicy': 'source_relative_residual_excess_v1'}
    if reference_fps_assumed:
        evidence['referenceFpsAssumed'] = True
    evaluated_end = float(times[-1])
    if evidence['referenceCoverageEndSec']+1e-9 < evaluated_end:
        evidence.pop('referencePolicy')
        evidence['referenceStatus'] = 'insufficient_coverage'
        evidence['evaluatedCoverageEndSec'] = evaluated_end
        return None, evidence
    from scipy.interpolate import PchipInterpolator

    sampled = PchipInterpolator(np.arange(len(values))/reference_fps, values, axis=0)(times)
    relative = sampled - sampled[:, names.index(root_joint):names.index(root_joint)+1]
    velocity = np.diff(relative, axis=0)
    residual = velocity[1:-1]-.5*(velocity[:-2]+velocity[2:])
    if output_residual is not None and len(output_residual) == len(residual):
        # Alignment is recorded, never re-anchored. A uniform whole-frame
        # offset between reference and output is itself a defect (or producer
        # bookkeeping) that re-alignment would erase; classifying against the
        # best-shift reference would hide real phase drift. Instead the best
        # of a bounded non-negative integer shift is reported diagnostically
        # while classification always uses the honest shift-0 comparison.
        scores = []
        for shift in (0, 1, 2):
            shifted = PchipInterpolator((np.arange(len(values))-shift)/reference_fps,
                                        values, axis=0)(times)
            relative = shifted - shifted[:, names.index(root_joint):names.index(root_joint)+1]
            shifted_velocity = np.diff(relative, axis=0)
            shifted_residual = shifted_velocity[1:-1]-.5*(shifted_velocity[:-2]+shifted_velocity[2:])
            scores.append(float(np.median(np.linalg.norm(
                shifted_residual-output_residual[:len(shifted_residual)], axis=(1, 2)))))
        evidence['referenceAlignmentShiftFrames'] = int(np.argmin(scores))
        evidence['referenceMisalignmentMeters'] = scores[0]
    else:
        evidence['referenceAlignmentShiftFrames'] = 0
        evidence['referenceMisalignmentMeters'] = None
    return residual, dict(evidence, _reference_velocity=velocity)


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


def body_orientation_axes(points, names):
    """Dimensionless axes expose rotation noise even on a narrow skeleton."""
    required = ('left_hip', 'right_hip', 'pelvis', 'neck')
    if not all(name in names for name in required):
        return np.empty((len(points), 0, 3))
    left, right, pelvis, neck = [points[:, names.index(name)] for name in required]
    lateral = right - left
    lateral /= np.maximum(np.linalg.norm(lateral, axis=1, keepdims=True), 1e-12)
    up = neck - pelvis
    up -= lateral * np.sum(up * lateral, axis=1, keepdims=True)
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-12)
    return np.stack([lateral, up], axis=1)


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


def body_local_head_direction(points, names):
    """Head articulation relative to the moving torso, independent of world pose."""
    if 'head' not in names or 'neck' not in names:
        return None
    axes = body_orientation_axes(points, names)
    if not axes.shape[1]:
        return None
    direction = points[:, names.index('head')] - points[:, names.index('neck')]
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-12)
    lateral, up = axes[:, 0], axes[:, 1]
    return np.stack([np.sum(direction * axis, axis=1)
                     for axis in (lateral, up, np.cross(lateral, up))], axis=1)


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


def refresh_motion_bounds(payload: dict[str, Any]) -> None:
    """Bounds describe final joints; the floor is a separate, persistent plane."""
    points = [point for frame in payload.get("frames", [])
              for point in frame.get("joints", {}).values()
              if isinstance(point, (list, tuple)) and len(point) == 3
              and all(math.isfinite(float(value)) for value in point)]
    if not points:
        return
    values = np.asarray(points, dtype=float)
    low, high = values.min(axis=0), values.max(axis=0)
    payload["bounds"] = {
        **{f"min{axis}": float(low[i]) for i, axis in enumerate("XYZ")},
        **{f"max{axis}": float(high[i]) for i, axis in enumerate("XYZ")},
        "center": ((low + high) / 2).tolist(), "size": (high - low).tolist(),
    }


def _unit(value: np.ndarray) -> np.ndarray | None:
    # These hot paths only operate on 3D vectors. Avoid NumPy's general
    # dimensionality/axis handling for each vector in every rendered frame.
    x, y, z = float(value[0]), float(value[1]), float(value[2])
    length = math.sqrt(x * x + y * y + z * z)
    if not math.isfinite(length) or length <= 1e-8:
        return None
    return np.array((x / length, y / length, z / length))


def _cross3(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    ax, ay, az = float(first[0]), float(first[1]), float(first[2])
    bx, by, bz = float(second[0]), float(second[1]), float(second[2])
    return np.array((ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx))


def transport_side(side: np.ndarray, old_axis: np.ndarray, new_axis: np.ndarray) -> np.ndarray | None:
    """Minimal rotation of a bone frame, without attributing bone swing to roll."""
    cosine = float(np.clip(np.dot(old_axis, new_axis), -1, 1))
    if cosine < -0.999999:
        return None  # Antiparallel swing has no unique minimal transport axis.
    cross = _cross3(old_axis, new_axis)
    cross_side = _cross3(cross, side)
    transported = side + cross_side + _cross3(cross, cross_side) / (1 + cosine)
    return _unit(transported - new_axis * np.dot(transported, new_axis))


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


def coordinate_knee_side(thigh, shin, foot, previous, *, previous_jacobian=False):
    """Native knee-frame step, optionally differentiated through its history."""
    projected = (previous - shin * np.dot(previous, shin)
                 if previous is not None else None)
    reference = _unit(projected) if projected is not None else None
    history_reference = reference is not None
    if reference is None:
        reference = _unit(_cross3(foot, -shin))
    knee_side = _cross3(thigh, shin)
    bend = math.sqrt(float(np.dot(knee_side, knee_side)))
    side = knee_side / bend if bend > .342 else reference
    if side is None:
        return (None, np.zeros((3, 3))) if previous_jacobian else None
    if reference is not None and np.dot(side, reference) < 0:
        side = -side
    weight = 0.
    mixed = side
    if reference is not None and previous is not None:
        weight = .2 * float(np.clip((bend - .342) / .3, 0, 1))
        mixed = reference * (1 - weight) + side * weight
        side = _unit(mixed)
    if not previous_jacobian:
        return side
    derivative = np.zeros((3, 3))
    if previous is not None and history_reference:
        def unit_derivative(value):
            length = np.linalg.norm(value)
            normal = value / length
            return (np.eye(3) - np.outer(normal, normal)) / length
        # Below the bend threshold the selected side is the reference itself.
        reference_weight = 1. if bend <= .342 else 1. - weight
        derivative = (unit_derivative(mixed) @ (reference_weight * unit_derivative(projected))
                      @ (np.eye(3) - np.outer(shin, shin)))
    return side, derivative


def rendered_leg_sides(frames: list[dict[str, Any]]) -> list[dict[str, list[float]]]:
    """Replay the renderer's knee frames, including axes absent from boneSides.

    Keep this kernel in parity with wearCoordinateLegSides and Kotlin's
    coordinateLegSides. Production-JavaScript regression tests verify parity.
    Missing joints break a track instead of carrying an old orientation over it.
    """
    from .render_geometry import geometry_dependency_value
    names = [f"{side}_{joint}" for side in ("left", "right")
             for joint in ("hip", "knee", "ankle", "foot")]
    keys = [f"{side}_ankle->{side}_foot" for side in ("left", "right")]
    if not all(all(name in frame.get("joints", {}) for name in names) for frame in frames):
        return _rendered_leg_sides(frames)
    points = np.asarray([[frame["joints"][name] for name in names] for frame in frames], float)
    exported = [
        tuple(None if frame.get("boneSides", {}).get(key) is None else
              np.asarray(frame["boneSides"][key], float) for key in keys)
        for frame in frames]
    inputs = (points, exported)
    return geometry_dependency_value(
        "rendered_leg_sides", inputs, lambda: _rendered_leg_sides(frames))


def _rendered_leg_sides(frames):
    previous: dict[str, np.ndarray] = {}
    result = []
    for frame in frames:
        current: dict[str, np.ndarray] = {}
        joints = frame.get("joints", {})
        for leg in ("left", "right"):
            names = [f"{leg}_{joint}" for joint in ("hip", "knee", "ankle", "foot")]
            if not all(name in joints for name in names):
                continue
            hip, knee, ankle, toe = (np.asarray(joints[name], dtype=float) for name in names)
            thigh, shin, foot = (_unit(vector) for vector in (knee - hip, ankle - knee, toe - ankle))
            if thigh is None or shin is None or foot is None:
                continue
            shin_key = f"{leg}_knee->{leg}_ankle"
            old = previous.get(shin_key)
            side = coordinate_knee_side(thigh, shin, foot, old)
            if side is None:
                continue
            current[f"{leg}_hip->{leg}_knee"] = side
            current[shin_key] = side
            # Match playback: knee articulation must not become shoe roll.
            old_foot = previous.get(f"{leg}_ankle->{leg}_foot")
            foot_side = (_unit(old_foot - foot * np.dot(old_foot, foot))
                         if old_foot is not None else _unit(_cross3(foot, -shin)))
            ankle_reference = _unit(_cross3(foot, -shin))
            current[f"{leg}_ankle->{leg}_foot"] = (
                foot_side if foot_side is not None
                else ankle_reference if ankle_reference is not None else side
            )
            exported = frame.get('boneSides', {}).get(f'{leg}_ankle->{leg}_foot')
            if exported is not None:
                observed_side = np.asarray(exported, dtype=float)
                observed_side = _unit(observed_side - foot * np.dot(observed_side, foot))
                if observed_side is not None:
                    current[f'{leg}_ankle->{leg}_foot'] = observed_side
        result.append({key: value.tolist() for key, value in current.items()})
        previous = current
    return result


def rendered_bone_roll_metrics(payload: dict[str, Any], *, use_fixed_rig=True) -> dict[str, Any]:
    frames = payload.get("frames", [])
    rig = payload.get("fixedRig")
    if use_fixed_rig and frames and isinstance(rig, dict) and "materialFrames" in rig:
        # The renderer replaces serialized native foot axes (and joint poses)
        # with fixed-rig playback. A pose repair may leave those derived frame
        # fields stale; auditing them can both hide real roll and invent roll.
        # Resolve the same owner without mutating evidence or calibration.
        from .rig_playback import _native_sampling_rig, sample_rig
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

def loop_motion_window(knot_count, fps, evaluation_fps):
    """Shared wrap window for detector verdicts and numerical constraints."""
    return (float(knot_count)/float(fps),
            max(1.5/float(fps), 1.5/float(evaluation_fps)))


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
