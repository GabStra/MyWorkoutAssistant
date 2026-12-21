"""Body orientation, temporal variation and loop measurement utilities."""
from __future__ import annotations

import math
import numpy as np
from typing import Any
from .render_geometry import _cross3, _unit


DISCONTINUITY_JOINT_SUFFIXES = ('elbow', 'wrist', 'hand', 'ankle', 'foot')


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


def transport_side(side: np.ndarray, old_axis: np.ndarray, new_axis: np.ndarray) -> np.ndarray | None:
    """Minimal rotation of a bone frame, without attributing bone swing to roll."""
    cosine = float(np.clip(np.dot(old_axis, new_axis), -1, 1))
    if cosine < -0.999999:
        return None  # Antiparallel swing has no unique minimal transport axis.
    cross = _cross3(old_axis, new_axis)
    cross_side = _cross3(cross, side)
    transported = side + cross_side + _cross3(cross, cross_side) / (1 + cosine)
    return _unit(transported - new_axis * np.dot(transported, new_axis))


def loop_motion_window(knot_count, fps, evaluation_fps):
    """Shared wrap window for detector verdicts and numerical constraints."""
    return (float(knot_count)/float(fps),
            max(1.5/float(fps), 1.5/float(evaluation_fps)))
