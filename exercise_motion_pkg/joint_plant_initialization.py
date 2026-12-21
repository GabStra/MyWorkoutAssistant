"""Bounded common-root and closed-chain initialization for observed foot plants."""
from __future__ import annotations

from copy import deepcopy
from time import monotonic

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares, minimize
from scipy.sparse import block_diag, diags, eye, kron, lil_matrix
from scipy.sparse.linalg import spsolve
from scipy.spatial.transform import Rotation

from .contact_heel_repair import (
    _EPS, _INTERIOR_MARGIN_DEGREES, _ROOT_LIMIT_METERS,
    _encode_foot_world_orientations, _encode_root_adjusted_pose,
    _frame_state as _closed_chain_frame_state, _follow_translation, _unit,
)
from .foot_kinematics import _source_knee_poles
from .physical_validation import ARTICULATIONS, angles, source_articulation_fit_bounds
from .support_geometry import _native_side_axes_for_coordinates
from .sequence_stabilization import frame_basis
from .temporal_quality import body_orientation_axes

_ROOT_COST_WEIGHT = 1e-3
_NATIVE_FULLSOLE_TOLERANCE_METERS = 1e-5
_ROOT_FEASIBILITY_TOLERANCE_RADIANS = 1e-7
# Numerical restoration radius for released feet, not an anatomical tolerance.
# Root, material rotation, and all emitted-pose constraints remain independent.
_RELEASED_FOOT_SEARCH_LIMIT_METERS = .12


def _frame_state(specs, frame, translation):
    margins, knees = _closed_chain_frame_state(specs, frame, translation)
    context = specs[0].get('sourceHingeContext') if specs else None
    if context is None:
        return margins, knees
    if knees is None:
        return np.r_[margins, np.full(len(specs), np.pi)], knees
    from .controlled_motion import hinge_coordinates, transported_hinge_dots
    names, points, source_reference, source_parent, source_bend, reliable = context
    candidate = points[frame:frame+1].copy() + translation
    for spec, knee in zip(specs, knees):
        active = spec.get('activePoseTarget', spec.get('activeContact'))
        if active is not None and not active[frame]:
            continue
        _, knee_i, ankle_i, toe_i = spec['indices']
        candidate[0, knee_i] = knee
        candidate[0, ankle_i] = spec['targetAnkle'][frame] + _follow_translation(
            spec, 'ankleFollowsRoot', frame, translation)
        candidate[0, toe_i] = spec['targetToe'][frame] + _follow_translation(
            spec, 'toeFollowsRoot', frame, translation)
    project_emitted = specs[0].get('projectEmittedPoints')
    if project_emitted is not None:
        candidate = project_emitted(frame, translation, candidate)
        if candidate is None:
            return np.r_[margins, np.full(len(specs), -np.pi)], knees
        for index, spec in enumerate(specs):
            hip, knee, ankle, toe = spec['indices']
            knee_angle = angles(candidate[:, hip], candidate[:, knee], candidate[:, ankle])[0]
            ankle_angle = angles(candidate[:, knee], candidate[:, ankle], candidate[:, toe])[0]
            margins[2 * index] = min(margins[2 * index],
                knee_angle - spec['kneeLower'][frame], spec['kneeUpper'][frame] - knee_angle)
            margins[2 * index + 1] = min(margins[2 * index + 1],
                spec['ankleTolerance'] - np.deg2rad(_INTERIOR_MARGIN_DEGREES)
                - abs(ankle_angle - spec['referenceAnkleAngle'][frame]))
    # Express the candidate limbs in the source torso frame so a baseline that
    # merely differs in torso/arm placement is not mistaken for a knee-plane
    # change. Genuine torso-relative bend motion is still measured.
    parent, bend, sine = hinge_coordinates(
        candidate, names, basis_points=source_reference[frame:frame+1])
    dots = transported_hinge_dots(
        source_parent[frame:frame+1], source_bend[frame:frame+1], parent, bend)
    hinge_specs = [row for row in ARTICULATIONS if row[0].endswith(('_knee', '_elbow'))]
    hinge_margins = np.full(len(specs), np.pi)
    for index, spec in enumerate(specs):
        column = next(i for i, row in enumerate(hinge_specs) if row[0] == spec['side']+'_knee')
        if reliable[frame, column] and sine[0, column] > np.sin(np.deg2rad(15.)):
            angle = np.arccos(np.clip(dots[0, column], -1., 1.))
            # Keep solver feasibility slack inside the unchanged strict postcheck.
            hinge_margins[index] = (np.deg2rad(hinge_specs[column][-1]) - angle
                                   - 2. * _ROOT_FEASIBILITY_TOLERANCE_RADIANS)
    return np.r_[margins, hinge_margins], knees


def _root_bend_deviation(specs, frame, translation, knees):
    """Source-reference bend preference for common-root seed selection.

    Sum of squared hip-ankle-relative knee-bend deviations from the inferred
    source-reference bend, normalised by thigh length. Selecting the offset
    that minimises it keeps the closed-chain seed on the source's bend branch
    instead of crossing the outer reach fold, where the clip/clamp in the
    shared frame state silently flattens a bent source knee (or over-bends it
    as the cyclic track resizes the span on the other seam end). This is a
    selection preference, not a feasibility floor: a legitimately straight or
    locked leg (reference bend ~0) and support-driven flexion stay possible.
    """
    if knees is None:
        return 0.
    total = 0.
    for spec, knee in zip(specs, knees):
        active = spec.get('activePoseTarget', spec.get('activeContact'))
        if active is not None and not active[frame]:
            continue
        source_height = spec.get('sourceKneeHeight')
        if source_height is None:
            continue
        hip = spec['hip'][frame] + translation
        ankle = spec['targetAnkle'][frame] + _follow_translation(
            spec, 'ankleFollowsRoot', frame, translation)
        line = ankle - hip
        distance = float(np.linalg.norm(line))
        if distance < _EPS:
            continue
        axis = line / distance
        relative = knee - hip
        bend_height = float(np.linalg.norm(relative - np.dot(relative, axis) * axis))
        scale = max(float(spec['thigh'][frame]), _EPS)
        total += ((bend_height - float(source_height[frame])) / scale) ** 2
    return total


def _native_fullsole_reference_normals(evidence, side, mapped, source_count):
    """Per-row calibrated sole invariant for a validated native full-sole track.

    Returns ``(world_normal, forward_component, owned)`` when a validated
    stationary ``full_sole`` episode covers at least one source row, else
    ``None``. ``world_normal`` is the episode support-plane normal and
    ``forward_component`` is the sole normal expressed along the material
    ``forward`` (ankle->foot bone) axis. A rigid sole keeps
    ``bone_forward . world_normal == forward_component`` at every episode frame.
    Rows without a qualified, calibrated episode are not owned and must keep the
    legacy raw contact-foot vector.
    """
    tracks = (evidence or {}).get('_nativeFootMaterialTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return None
    track = tracks.get(side)
    if not isinstance(track, dict):
        return None
    try:
        from .contact_interpolation import _validated_native_side_track
        active, _, _, _ = _validated_native_side_track(
            track, len(track['active']), side)
    except (KeyError, TypeError, ValueError):
        return None
    track_count = len(active)
    track_normal = np.zeros((track_count, 3), dtype=float)
    track_forward = np.zeros(track_count, dtype=float)
    track_owned = np.zeros(track_count, dtype=bool)
    for episode in track['episodes']:
        if (not isinstance(episode, dict)
                or str(episode.get('regionRole')) != 'full_sole'
                or str(episode.get('mode')) != 'stationary'):
            continue
        try:
            start = int(episode['startFrame'])
            end = int(episode['endFrame'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not 0 <= start <= end < track_count:
            continue
        sole_local = episode.get('soleNormalLocalMeters')
        normal = episode.get('surfaceNormal')
        if sole_local is None or normal is None:
            continue
        try:
            sole_local = np.asarray(sole_local, dtype=float)
            normal = np.asarray(normal, dtype=float)
        except (TypeError, ValueError):
            continue
        sole_length = float(np.linalg.norm(sole_local))
        normal_length = float(np.linalg.norm(normal))
        if (sole_local.shape != (3,) or not np.isfinite(sole_local).all()
                or normal.shape != (3,) or not np.isfinite(normal).all()
                or sole_length <= _EPS or abs(sole_length - 1.) > 1e-6
                or normal_length <= _EPS):
            continue
        rows = np.arange(start, end + 1)[active[start:end + 1]]
        if not len(rows):
            continue
        track_normal[rows] = normal / normal_length
        track_forward[rows] = float(sole_local[0] / sole_length)
        track_owned[rows] = True
    if not np.any(track_owned):
        return None
    mapped = np.asarray(mapped, dtype=int)
    valid = (mapped >= 0) & (mapped < track_count)
    rows = np.flatnonzero(valid)
    if not len(rows):
        return None
    owned_rows = rows[track_owned[mapped[rows]]]
    if not len(owned_rows):
        return None
    world_normal = np.zeros((source_count, 3), dtype=float)
    forward_component = np.zeros(source_count, dtype=float)
    owned = np.zeros(source_count, dtype=bool)
    track_rows = mapped[owned_rows]
    world_normal[owned_rows] = track_normal[track_rows]
    forward_component[owned_rows] = track_forward[track_rows]
    owned[owned_rows] = True
    return world_normal, forward_component, owned


def contact_conditioned_articulation_reference(reference, pinned, targets, names,
                                               evidence, frame_times):
    """Replace reconstructed foot pitch only on observed, mapped full-sole pins.

    The source knee and ankle remain immutable. On a trusted full-sole sample,
    only the foot vector is taken from the physical contact target. A validated,
    calibrated native full-sole episode additionally qualifies the bone forward
    direction with its rigid sole-normal invariant, preserving the source
    tangential heading and bone length. Unknown, released, partial-contact,
    uncalibrated, and out-of-source-clock rows keep the raw source articulation.
    """
    source = np.asarray(reference, dtype=float)
    pins = np.asarray(pinned, dtype=bool)
    contacts = np.asarray(targets, dtype=float)
    if (source.ndim != 3 or source.shape != contacts.shape
            or pins.shape != source.shape[:2] or source.shape[1:] != (len(names), 3)):
        raise ValueError('incompatible contact-conditioned articulation inputs')
    conditioned = source.copy()
    masks, observed_masks = {}, {}
    report = {}
    native_reference_applied = False
    patch = (evidence or {}).get('footPatchEvidence') or {}
    feet = patch.get('feet') or {}
    if patch.get('available') is not True:
        return conditioned, masks, observed_masks, {
            'available': False, 'reason': 'foot_patch_unavailable'}
    from .contact_constraints import (
        fit_frame_foot_patch_states_by_side,
        mapped_foot_patch_state_indices,
    )
    mapped = np.asarray(
        mapped_foot_patch_state_indices(evidence, frame_times, len(source)), dtype=int)
    indices = mapped
    fit_states = fit_frame_foot_patch_states_by_side(evidence, len(source))
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        foot = feet.get(side)
        states = foot.get('states') if isinstance(foot, dict) else None
        if (ankle_name not in names or toe_name not in names
                or not isinstance(states, list)):
            continue
        if indices.shape != (len(source),):
            continue
        full_sole = np.zeros(len(source), dtype=bool)
        valid = (indices >= 0) & (indices < len(states))
        aligned = fit_states.get(side)
        if aligned is not None:
            full_sole = np.asarray([
                str(state).casefold() == 'full_sole' for state in aligned
            ], dtype=bool)
            valid |= np.asarray([
                str(state).casefold() not in {'', 'unknown', 'unobserved', 'none'}
                for state in aligned
            ], dtype=bool)
        else:
            full_sole[valid] = np.asarray([
                str(states[index]).casefold() == 'full_sole' for index in indices[valid]
            ], dtype=bool)
        ankle_i, toe_i = names.index(ankle_name), names.index(toe_name)
        # The observed foot patch owns the physical full-sole state. Only the
        # foot pin is an exact point anchor here; the ankle follows from the
        # conditioned foot vector and must not be promoted to an XYZ pin.
        active = full_sole & pins[:, toe_i]
        # Native material constraints need no XYZ pin. Their episodes are on
        # the fit clock, not the original video patch clock.
        from .contact_interpolation import _stationary_feco_sole
        material_plant = _stationary_feco_sole(evidence, side)
        track = ((evidence.get('_nativeFootMaterialTracks') or {}).get(side) or {})
        fit_clock = material_plant and len(track.get('active', ())) == len(source)
        native = _native_fullsole_reference_normals(
            evidence, side, np.arange(len(source)) if fit_clock else indices, len(source))
        if native is not None and fit_clock:
            active |= valid & native[2]
        if not np.any(valid):
            report[side] = {
                'conditionedFrameCount': 0,
                'mappedFrameCount': 0,
                'mappedFullSoleFrameCount': 0,
                'unmappedFrameCount': int(len(indices)),
                'reason': 'source_patch_clock_unresolved',
            }
            continue
        observed_masks[side] = valid
        masks[side] = active
        if not np.any(active):
            report[side] = {
                'conditionedFrameCount': 0,
                'mappedFrameCount': int(valid.sum()),
                'mappedFullSoleFrameCount': int(full_sole.sum()),
                'unmappedFrameCount': int(np.count_nonzero(indices < 0)),
            }
            continue
        source_ankle = source[active, ankle_i]
        target_vector = contacts[active, toe_i] - contacts[active, ankle_i]
        unpinned = ~pins[active, toe_i]
        target_vector[unpinned] = (source[active, toe_i] - source_ankle)[unpinned]
        vectors = target_vector
        native_owned = np.zeros(int(active.sum()), dtype=bool)
        qualified = np.zeros(int(active.sum()), dtype=bool)
        fallback = {}
        invariant_residual = 0.
        native_frame = None
        if native is not None:
            world_normal, forward_component, owned_all = native
            native_owned = owned_all[active]
            target_length = np.linalg.norm(target_vector, axis=1)
            length_ok = target_length > _EPS
            raw_hat = np.zeros_like(target_vector)
            np.divide(target_vector, target_length[:, None], out=raw_hat,
                      where=length_ok[:, None])
            normal = world_normal[active]
            forward_component = np.clip(forward_component[active], -1., 1.)
            tangential = raw_hat - np.sum(
                raw_hat * normal, axis=1, keepdims=True) * normal
            tangential_length = np.linalg.norm(tangential, axis=1)
            heading_ok = tangential_length > 1e-8
            qualified = native_owned & length_ok & heading_ok
            if np.any(qualified):
                tangent = np.zeros_like(tangential)
                np.divide(tangential, tangential_length[:, None], out=tangent,
                          where=heading_ok[:, None])
                scale = np.sqrt(np.maximum(0., 1. - forward_component ** 2))
                bone = (forward_component[:, None] * normal
                        + scale[:, None] * tangent)
                vectors = target_vector.copy()
                vectors[qualified] = bone[qualified] * target_length[qualified, None]
                invariant_residual = float(np.max(np.abs(
                    np.sum(bone[qualified] * normal[qualified], axis=1)
                    - forward_component[qualified]), initial=0.))
                native_reference_applied = True
                native_frame = {
                    'worldNormal': normal[qualified][0].tolist(),
                    'forwardComponent': float(forward_component[qualified][0]),
                }
            fallback = {
                'boneLength': int(np.count_nonzero(native_owned & ~length_ok)),
                'tangentialHeading': int(np.count_nonzero(
                    native_owned & length_ok & ~heading_ok)),
            }
        conditioned[active, toe_i] = source_ankle + vectors
        report[side] = {
            'conditionedFrameCount': int(active.sum()),
            'mappedFrameCount': int(valid.sum()),
            'mappedFullSoleFrameCount': int(full_sole.sum()),
            'unmappedFrameCount': int(np.count_nonzero(indices < 0)),
            'nativeFullsoleOwnedFrameCount': int(native_owned.sum()),
            'nativeFullsoleUnownedFrameCount': int(
                active.sum() - native_owned.sum()),
            'nativeFullsoleReferenceFrameCount': int(qualified.sum()),
            'nativeFullsoleFallbackFrameCount': int(
                native_owned.sum() - qualified.sum()),
            'nativeFullsoleFallbackReasons': fallback,
            'nativeFullsoleMaximumNormalInvariantResidual': invariant_residual,
            'nativeFullsoleFrame': native_frame,
            'nativeFullsoleReference': (
                'calibrated_native_material_frame' if np.any(qualified)
                else 'raw_contact_target_fallback'),
        }
    return conditioned, masks, observed_masks, {
        'available': bool(masks),
        'reference': ('source_shin_with_calibrated_native_full_sole_reference_frame'
                      if native_reference_applied
                      else 'source_shin_with_observed_full_sole_foot_vector'),
        'nativeFullsoleFrameBasis': (
            'inferred_rigid_material_frame_from_calibrated_sole_normal_and_observed_contact'
            if native_reference_applied else 'not_applied'),
        'sides': report,
    }


def _angle_delta(a, b):
    return np.arctan2(np.sin(a - b), np.cos(a - b))


def _foot_pose_report(source, target):
    source = np.asarray(source, dtype=float)
    target = np.asarray(target, dtype=float)
    def heading_pitch(vector):
        return (np.arctan2(vector[..., 0], vector[..., 2]),
                np.arctan2(vector[..., 1], np.linalg.norm(vector[..., [0, 2]], axis=-1)))
    source_heading, source_pitch = heading_pitch(source)
    target_heading, target_pitch = heading_pitch(target)
    return {
        'sourceHeadingDegrees': np.rad2deg(source_heading),
        'targetHeadingDegrees': np.rad2deg(target_heading),
        'sourcePitchDegrees': np.rad2deg(source_pitch),
        'targetPitchDegrees': np.rad2deg(target_pitch),
        'headingDeltaDegrees': np.rad2deg(_angle_delta(target_heading, source_heading)),
        'pitchDeltaDegrees': np.rad2deg(target_pitch - source_pitch),
    }


def source_conditioned_foot_direction_reference(
        reference, pinned, names, desired_world_foot_directions,
        pitch_trajectory_mask_by_side, *, source_reference, frame_times):
    """Transport calibrated foot-angle corrections over the source clock.

    Directions are measured only on qualified trajectories. Their angular
    correction relative to the immutable pre-contact source is carried through
    free frames, so entering or leaving a measured segment does not switch
    between calibrated and raw angle baselines.
    """
    source = np.asarray(reference, dtype=float)
    original = np.asarray(source_reference, dtype=float)
    pins = np.asarray(pinned, dtype=bool)
    directions = np.asarray(desired_world_foot_directions, dtype=float)
    if (source.ndim != 3 or source.shape[1:] != (len(names), 3)
            or original.shape != source.shape
            or pins.shape != source.shape[:2]
            or directions.shape != (len(source), 2, 3)):
        raise ValueError('incompatible source foot direction reference inputs')
    trajectories = {
        side: np.asarray(
            (pitch_trajectory_mask_by_side or {}).get(side, np.zeros(len(source))),
            dtype=bool)
        for side in ('left', 'right')
    }
    for side, trajectory in trajectories.items():
        if trajectory.shape != (len(source),):
            raise ValueError(f'{side} pitch trajectory mask must have shape (frames,)')
    if not any(np.any(trajectory) for trajectory in trajectories.values()):
        return source.copy(), {'left': 0, 'right': 0}, {
            side: {'trajectoryFrameCount': 0, 'transportedFrameCount': 0}
            for side in ('left', 'right')
        }
    clock = np.asarray(frame_times, dtype=float)
    if (clock.shape != (len(source),) or not np.isfinite(clock).all()
            or np.any(np.diff(clock) < 0.)):
        raise ValueError('source foot direction clock must be finite and nondecreasing')
    conditioned = source.copy()
    counts = {}
    details = {}
    from scipy.interpolate import PchipInterpolator

    for side_index, side in enumerate(('left', 'right')):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            counts[side] = 0
            continue
        ankle_i, toe_i = names.index(ankle_name), names.index(toe_name)
        trajectory = trajectories[side]
        rows = trajectory
        lengths = np.linalg.norm(directions[:, side_index], axis=1)
        if np.any(rows & (~np.isfinite(lengths) | (lengths <= _EPS))):
            raise ValueError(f'{side} source foot direction is invalid on its trajectory')
        source_bones = original[:, toe_i] - original[:, ankle_i]
        source_lengths = np.linalg.norm(source_bones, axis=1)
        source_length = float(np.median(source_lengths))
        if np.any(rows) and source_length <= _EPS:
            raise ValueError(f'{side} source foot length is unavailable')
        if not np.any(rows):
            counts[side] = 0
            details[side] = {'trajectoryFrameCount': 0, 'transportedFrameCount': 0}
            continue

        source_unit = source_bones / np.maximum(source_lengths[:, None], _EPS)
        target_unit = directions[:, side_index] / np.maximum(lengths[:, None], _EPS)
        source_yaw = np.arctan2(source_unit[:, 0], source_unit[:, 2])
        source_pitch = np.arctan2(source_unit[:, 1], np.linalg.norm(source_unit[:, [0, 2]], axis=1))
        target_yaw = np.arctan2(target_unit[:, 0], target_unit[:, 2])
        target_pitch = np.arctan2(target_unit[:, 1], np.linalg.norm(target_unit[:, [0, 2]], axis=1))
        owned = np.flatnonzero(rows)
        yaw_correction = np.unwrap(_angle_delta(target_yaw[owned], source_yaw[owned]))
        pitch_correction = target_pitch[owned] - source_pitch[owned]
        knot_times, inverse = np.unique(clock[owned], return_inverse=True)
        # These corrections compare reconstructed bones to observed directions;
        # same-exposure reconstruction rows may differ. Use representative
        # transport knots without discarding the exact measured row corrections.
        knot_yaw = np.array([np.median(yaw_correction[inverse == index])
                             for index in range(len(knot_times))])
        knot_pitch = np.array([np.median(pitch_correction[inverse == index])
                               for index in range(len(knot_times))])
        if len(knot_times) == 1:
            yaw_track = np.full(len(source), knot_yaw[0], dtype=float)
            pitch_track = np.full(len(source), knot_pitch[0], dtype=float)
        else:
            clipped_clock = np.clip(clock, knot_times[0], knot_times[-1])
            yaw_track = np.asarray(PchipInterpolator(
                knot_times, knot_yaw, extrapolate=False)(clipped_clock), dtype=float)
            pitch_track = np.asarray(PchipInterpolator(
                knot_times, knot_pitch, extrapolate=False)(clipped_clock), dtype=float)
        yaw_track[owned] = yaw_correction
        pitch_track[owned] = pitch_correction

        transported_yaw = source_yaw + yaw_track
        transported_pitch = source_pitch + pitch_track
        transported_direction = np.stack((
            np.sin(transported_yaw) * np.cos(transported_pitch),
            np.sin(transported_pitch),
            np.cos(transported_yaw) * np.cos(transported_pitch),
        ), axis=1)
        conditioned[:, toe_i] = (
            conditioned[:, ankle_i] + transported_direction * source_length)
        counts[side] = int(rows.sum())
        details[side] = {
            'trajectoryFrameCount': int(rows.sum()),
            'transportedFrameCount': int((~rows).sum()),
            'yawCorrectionRangeDegrees': np.rad2deg([
                float(np.min(yaw_track)), float(np.max(yaw_track))]).tolist(),
            'pitchCorrectionRangeDegrees': np.rad2deg([
                float(np.min(pitch_track)), float(np.max(pitch_track))]).tolist(),
            'maximumCorrectionStepDegrees': float(np.rad2deg(max(
                np.max(np.abs(np.diff(yaw_track))) if len(yaw_track) > 1 else 0.,
                np.max(np.abs(np.diff(pitch_track))) if len(pitch_track) > 1 else 0.))),
        }
    return conditioned, counts, details


def _carry_contact_placement(source_ankle, source_toe, target_ankle, target_toe,
                             owned, *, ankle_owned=None, cyclic=False):
    """Carry placement between contacts without filtering the source motion."""
    rows = np.flatnonzero(owned)
    if not len(rows):
        return target_ankle, target_toe
    ankle_owned = owned if ankle_owned is None else np.asarray(ankle_owned, dtype=bool)
    source_anchor = np.where(ankle_owned[:, None], source_ankle, source_toe)
    target_anchor = np.where(ankle_owned[:, None], target_ankle, target_toe)
    corrections = target_anchor[rows] - source_anchor[rows]
    clock = np.arange(len(owned), dtype=float)
    if cyclic:
        rows = np.concatenate((rows - len(owned), rows, rows + len(owned)))
        corrections = np.tile(corrections, (3, 1))
    if len(rows) == 1:
        correction = np.broadcast_to(corrections[0], source_ankle.shape)
    else:
        correction = PchipInterpolator(rows, corrections, axis=0)(
            np.clip(clock, rows[0], rows[-1]))
    free = ~owned
    target_ankle[free] = source_ankle[free] + correction[free]
    target_toe[free] = source_toe[free] + correction[free]
    return target_ankle, target_toe


def _native_fullsole_target(episode, material, normal):
    """Stationary full-sole world target for the current material sample."""
    target = episode.get('targetWorld')
    if target is not None:
        target = np.asarray(target, dtype=float)
        if target.shape != (3,) or not np.isfinite(target).all():
            return None
        return np.broadcast_to(target, material.shape).copy()
    offset = episode.get('planeOffsetMeters')
    try:
        offset = float(offset)
    except (TypeError, ValueError, OverflowError):
        return None
    if not np.isfinite(offset):
        return None
    return material - (material @ normal - offset)[:, None] * normal


def _native_fullsole_material_rotation(source_normal, source_heading,
                                       target_normal, target_heading):
    """Closest proper rotation mapping the sole plane while keeping heading."""
    source_normal = _unit(source_normal)
    target_normal = _unit(target_normal)
    if np.linalg.norm(source_normal) <= _EPS or np.linalg.norm(target_normal) <= _EPS:
        return None
    source_heading = source_heading - source_normal * np.dot(source_heading, source_normal)
    target_heading = target_heading - target_normal * np.dot(target_heading, target_normal)
    if np.linalg.norm(source_heading) <= 1e-8 or np.linalg.norm(target_heading) <= 1e-8:
        return Rotation.align_vectors(
            target_normal[None, :], source_normal[None, :])[0].as_matrix()
    source_heading = _unit(source_heading)
    target_heading = _unit(target_heading)
    return Rotation.align_vectors(
        np.stack((target_normal, target_heading)),
        np.stack((source_normal, source_heading)))[0].as_matrix()


def _stationary_anchor_coverage(entries):
    """Combine full-sole rows of one physical anchor without filling point-contact gaps."""
    if len(entries) == 1:
        return entries[0]
    first = entries[0]
    anchor = first['episode']
    if not anchor.get('anchorId') or anchor.get('mode') != 'stationary':
        return None
    for entry in entries:
        episode = entry['episode']
        if (episode.get('regionRole') != 'full_sole'
                or episode.get('mode') != 'stationary'
                or episode.get('anchorId') != anchor['anchorId']
                or entry.get('referenceFrame') != first.get('referenceFrame')
                or any(not np.allclose(episode.get(key), anchor.get(key), atol=1e-8, rtol=0.)
                       for key in ('targetWorld', 'surfaceNormal'))):
            return None
    merged = dict(first)
    for key in ('frames', 'targets', 'material'):
        if key in first:
            merged[key] = np.concatenate([entry[key] for entry in entries])
    if len(np.unique(merged['frames'])) != len(merged['frames']):
        return None
    return merged


def _native_fullsole_mirror_pair(coverage, native_foot_mirror_required):
    """Return the overlapping bilateral full-sole rows eligible for shared orientation."""
    if (native_foot_mirror_required is not True
            or not isinstance(coverage, dict)
            or set(coverage) != {'left', 'right'}
            or not all(coverage.values())):
        return None
    try:
        left, right = (_stationary_anchor_coverage(coverage[side]) for side in ('left', 'right'))
    except (KeyError, ValueError, TypeError):
        return None
    if left is None or right is None:
        return None
    for entry in (left, right):
        episode = entry.get('episode') or {}
        if (episode.get('mode') != 'stationary'
                or episode.get('regionRole') != 'full_sole'):
            return None
    try:
        left_normal = _unit(np.asarray(left['episode']['surfaceNormal'], dtype=float))
        right_normal = _unit(np.asarray(right['episode']['surfaceNormal'], dtype=float))
        left_frames = np.asarray(left['frames'], dtype=int)
        right_frames = np.asarray(right['frames'], dtype=int)
    except (KeyError, TypeError, ValueError):
        return None
    if (left_frames.ndim != 1 or right_frames.ndim != 1
            or left_frames.size < 2 or right_frames.size < 2
            or np.linalg.norm(left_normal) <= _EPS
            or np.linalg.norm(right_normal) <= _EPS
            or not np.allclose(left_normal, right_normal, rtol=0., atol=1e-6)):
        return None
    try:
        left_anchor = np.asarray(left['episode']['targetWorld'], dtype=float)
        right_anchor = np.asarray(right['episode']['targetWorld'], dtype=float)
    except (KeyError, TypeError, ValueError):
        return None
    if (left_anchor.shape != (3,) or right_anchor.shape != (3,)
            or not np.isfinite(left_anchor).all() or not np.isfinite(right_anchor).all()
            or abs(float(left_anchor[1] - right_anchor[1]))
            > _NATIVE_FULLSOLE_TOLERANCE_METERS):
        return None
    mirror_normal = right_anchor - left_anchor
    mirror_normal[1] = 0.
    mirror_length = float(np.linalg.norm(mirror_normal))
    if not np.isfinite(mirror_length) or mirror_length <= _EPS:
        return None
    mirror_normal /= mirror_length
    common = np.intersect1d(left_frames, right_frames)
    if len(common) < 2:
        return None
    left_lookup = {int(frame): i for i, frame in enumerate(left_frames)}
    right_lookup = {int(frame): i for i, frame in enumerate(right_frames)}
    return {
        'left': left, 'right': right, 'frames': common,
        'mirrorNormal': mirror_normal,
        'leftIndexes': np.asarray([left_lookup[int(frame)] for frame in common], dtype=int),
        'rightIndexes': np.asarray([right_lookup[int(frame)] for frame in common], dtype=int),
    }


def _native_fullsole_track_mirror_pair(native_foot_tracks, frame_count,
                                       native_foot_mirror_required):
    """Find the qualified bilateral full-sole anchors before root-heading seeding."""
    if (native_foot_mirror_required is not True
            or not isinstance(native_foot_tracks, dict)
            or native_foot_tracks.get('version') != 2):
        return None
    frames = np.arange(frame_count, dtype=int)
    coverage = {}
    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        # The v2 schema version belongs to the enclosing track bundle; side
        # tracks contain only their frame arrays and episodes.
        if not isinstance(track, dict):
            return None
        active = np.asarray(track.get('active', ()), dtype=bool)
        if active.shape != (frame_count,):
            return None
        entries = []
        for episode in track.get('episodes') or ():
            if (not isinstance(episode, dict)
                    or episode.get('mode') != 'stationary'
                    or episode.get('regionRole') != 'full_sole'):
                continue
            try:
                start = int(episode['startFrame'])
                end = int(episode['endFrame'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            rows = frames[active & (frames >= start) & (frames <= end)]
            if len(rows):
                entries.append({'episode': episode, 'frames': rows})
        coverage[side] = entries
    return _native_fullsole_mirror_pair(coverage, native_foot_mirror_required)


def native_fullsole_endpoint_eligibility(
        native_foot_tracks, source_pinned, source_anchor_ids, joint_names):
    """Derive source-owned ankle/foot rows from validated native stance tracks.

    This is deliberately independent of fit/candidate masks. A pair is
    eligible only when one stationary full-sole episode owns both endpoints,
    its native per-frame anchor agrees exactly, and neither endpoint already
    has a source pin. Material seed pins are not represented by these tracks
    and therefore cannot be promoted by this selector.
    """
    names = list(joint_names)
    pinned = np.asarray(source_pinned, dtype=bool)
    anchors = np.asarray(source_anchor_ids, dtype=object)
    if (not isinstance(native_foot_tracks, dict)
            or native_foot_tracks.get('version') != 2
            or pinned.ndim != 2 or pinned.shape[1] != len(names)
            or anchors.shape != pinned.shape):
        return None
    count = pinned.shape[0]
    eligible = np.zeros_like(pinned)
    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict):
            continue
        active = np.asarray(track.get('active', ()), dtype=bool)
        native_ids = np.asarray(track.get('anchorIds', ()), dtype=object)
        if active.shape != (count,) or native_ids.shape != (count,):
            continue
        try:
            endpoint_indexes = (names.index(f'{side}_ankle'),
                                names.index(f'{side}_foot'))
        except ValueError:
            continue
        ankle_i, foot_i = endpoint_indexes
        episodes = track.get('episodes') or ()
        if not isinstance(episodes, (list, tuple)):
            continue
        # Respect track ordering. If a track contains overlapping qualified
        # episodes, the first owning episode claims its frames.
        claimed = np.zeros(count, dtype=bool)
        for episode in episodes:
            if (not isinstance(episode, dict)
                    or episode.get('mode') != 'stationary'
                    or episode.get('regionRole') != 'full_sole'):
                continue
            try:
                start = int(episode['startFrame'])
                end = int(episode['endFrame'])
                anchor = episode['anchorId']
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if start < 0 or end < start or end >= count or not isinstance(anchor, str) or not anchor:
                continue
            rows = (active & ~claimed & (np.arange(count) >= start)
                    & (np.arange(count) <= end) & (native_ids == anchor))
            claimed |= rows
            pair_free = ~pinned[:, ankle_i] & ~pinned[:, foot_i]
            eligible[rows & pair_free, ankle_i] = True
            eligible[rows & pair_free, foot_i] = True
    return eligible


def _native_fullsole_solver_constraints(
        rig, points, coordinates, pinned, contact_targets, *,
        native_foot_tracks, native_foot_geometry, side_axis_by_side, foot_scale,
        native_foot_mirror_required=False, source_projection_constraint=None,
        fps=30.):
    """Add transient full-sole ankle/foot targets without changing evidence.

    A qualified stationary native full-sole episode owns the rendered sole
    support. Its actual six sole-bottom mesh samples define a rigid material
    transform that maps the sampled sole plane and material point to the
    observed world support. Only frames where neither ankle nor foot already
    carries an observed pin receive transient solver targets; the caller's
    pinned mask and contact targets stay untouched.
    """
    empty = {
        'pins': pinned, 'targets': contact_targets, 'orientations': {},
        'coverage': {}, 'report': {'available': False, 'sides': {}},
    }
    if (not isinstance(native_foot_tracks, dict)
            or native_foot_tracks.get('version') != 2):
        return empty
    from .native_foot_geometry import validated_native_foot_geometry
    geometry = validated_native_foot_geometry(native_foot_geometry)
    if geometry is None:
        return empty
    from .support_geometry import (
        _NATIVE_SHOE_SOLE_RING_VERTICES, _native_side_axes_for_coordinates,
    )
    try:
        current_axes = _native_side_axes_for_coordinates(
            rig, coordinates, {'_nativeFootMaterialTracks': native_foot_tracks})
    except (KeyError, TypeError, ValueError):
        return empty
    if not current_axes:
        return empty
    from .body_surface_geometry import evaluate_contact_patch
    from .foot_geometry import foot_scale_from_pose, shoe_vertices
    from .material_region_support import shoe_triangles

    scale = foot_scale
    if scale is None:
        scale = foot_scale_from_pose(points[0], rig.names)
    try:
        scale = float(scale)
    except (TypeError, ValueError, OverflowError):
        return empty
    if not np.isfinite(scale) or scale <= 0.:
        return empty
    triangles = shoe_triangles()
    count = len(points)
    frames = np.arange(count)
    derived_pins = pinned.copy()
    derived_targets = contact_targets.copy()
    orientations, coverage, report_sides = {}, {}, {}
    roll_groups = {}
    from .contact_interpolation import (
        _STATIONARY_CANONICAL_FLIP, _stationary_track_basis,
        stationary_material_support_groups,
    )

    def add_orientations(side, rows, desired_world, local_axes, roll_only=False):
        rows = np.asarray(rows, dtype=int)
        if not len(rows):
            return
        desired_world = np.asarray(desired_world, dtype=float)
        local_axes = np.asarray(local_axes, dtype=float)
        if desired_world.shape != (len(rows), 3, 3):
            desired_world = np.broadcast_to(desired_world, (len(rows), 3, 3)).copy()
        if local_axes.shape != (len(rows), 3):
            local_axes = np.broadcast_to(local_axes, (len(rows), 3)).copy()
        roll_only = np.broadcast_to(np.asarray(roll_only, dtype=bool), (len(rows),))
        if side in orientations:
            orientations[side] = {
                'frames': np.concatenate((orientations[side]['frames'], rows)),
                'worldRotations': np.concatenate(
                    (orientations[side]['worldRotations'], desired_world), axis=0),
                'localMaterialAxes': np.concatenate(
                    (orientations[side]['localMaterialAxes'], local_axes), axis=0),
                'rollOnly': np.concatenate(
                    (orientations[side]['rollOnly'], roll_only)),
            }
        else:
            orientations[side] = {
                'frames': rows, 'worldRotations': desired_world,
                'localMaterialAxes': local_axes, 'rollOnly': roll_only,
            }

    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        side_geometry = (geometry.get('sides') or {}).get(side)
        basis = current_axes.get(side)
        if (not isinstance(track, dict) or side_geometry is None
                or basis is None or len(basis) != count):
            continue
        active = np.asarray(track.get('active', ()), dtype=bool)
        if active.shape != (count,) or not np.any(active):
            continue
        episodes = track.get('episodes') or ()
        if not isinstance(episodes, (list, tuple)) or not episodes:
            continue
        ankle_i, toe_i = (rig.names.index(f'{side}_ankle'),
                          rig.names.index(f'{side}_foot'))
        try:
            shoes = shoe_vertices(
                points[:, ankle_i], points[:, toe_i], np.asarray(basis, dtype=float),
                None, scale, native_geometry=side_geometry)
        except (TypeError, ValueError):
            continue
        sole = shoes[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
        centered = sole - sole.mean(axis=1, keepdims=True)
        _, singular, vectors = np.linalg.svd(centered, full_matrices=False)
        if singular.shape[1] < 3:
            continue
        normals = vectors[:, -1, :]
        forward = points[:, toe_i] - points[:, ankle_i]
        lengths = np.linalg.norm(forward, axis=1)
        if np.any(lengths <= _EPS):
            continue
        forward /= lengths[:, None]
        lateral = np.asarray(basis, dtype=float)
        lateral -= forward * np.sum(lateral * forward, axis=1, keepdims=True)
        lateral_lengths = np.linalg.norm(lateral, axis=1)
        if np.any(lateral_lengths <= _EPS):
            continue
        lateral /= lateral_lengths[:, None]
        up = np.cross(lateral, forward)
        normals *= np.where(np.sum(normals * up, axis=1) >= 0., 1., -1.)[:, None]
        world_rotations = rig.global_rotations(coordinates)
        anchor_ids = track.get('anchorIds')
        if anchor_ids is not None:
            anchor_ids = np.asarray(anchor_ids, dtype=object)
            if anchor_ids.shape != (count,):
                continue
        side_derived = np.zeros(count, dtype=bool)
        side_skipped = 0
        normalized_residuals = []
        handled_episode_keys = set()
        try:
            support_groups = stationary_material_support_groups(
                track, side, count, forwards=forward, laterals=lateral)
        except (KeyError, TypeError, ValueError, IndexError):
            support_groups = []
        for group in support_groups:
            if not group.get('reconciled'):
                continue
            rotation = np.asarray(group.get('rotation'), dtype=float)
            sole_normal_local = group.get('soleNormalLocalMeters')
            if (rotation.shape != (3, 3) or not np.isfinite(rotation).all()
                    or sole_normal_local is None):
                continue
            target_normal = _unit(np.asarray(group['surfaceNormal'], dtype=float))
            reference_frame = int(group['referenceFrame'])
            basis_frame = _stationary_track_basis(
                track, reference_frame, forward=forward[reference_frame],
                lateral=lateral[reference_frame])
            if basis_frame is None:
                continue
            canonical = basis_frame[4]
            local_frame = world_rotations[toe_i][reference_frame].T @ canonical
            local_axis = -local_frame[:, 1]
            local_length = float(np.linalg.norm(local_axis))
            if (not np.isfinite(local_axis).all() or local_length <= _EPS):
                continue
            local_axis = local_axis / local_length
            desired_world = rotation @ local_frame.T
            if (not np.isfinite(desired_world).all()
                    or abs(float(np.linalg.det(desired_world)) - 1.) > 1e-5):
                continue
            # Validate and prepare every full-sole episode before mutating the
            # shared masks; a malformed member falls back to the legacy path.
            group_fullsole = []
            group_valid = True
            for episode in group['episodes']:
                if (str(episode.get('regionRole')) != 'full_sole'
                        or str(episode.get('mode')) != 'stationary'):
                    continue
                try:
                    start = int(episode['startFrame'])
                    end = int(episode['endFrame'])
                    triangle_index = int(episode['triangleIndex'])
                    barycentric = np.asarray(episode['barycentric'], dtype=float)
                    primitive_id = str(episode['primitiveId'])
                    offset = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
                    reference_length = float(episode['referenceLengthMeters'])
                    target_world = np.asarray(episode['targetWorld'], dtype=float)
                except (KeyError, TypeError, ValueError, OverflowError):
                    group_valid = False
                    break
                if (not 0 <= triangle_index < len(triangles)
                        or barycentric.shape != (3,) or not np.isfinite(barycentric).all()
                        or np.any(barycentric < 0.)
                        or not np.isclose(barycentric.sum(), 1., atol=1e-6)
                        or offset.shape != (3,) or not np.isfinite(offset).all()
                        or not np.isfinite(reference_length) or reference_length <= _EPS
                        or target_world.shape != (3,) or not np.isfinite(target_world).all()):
                    group_valid = False
                    break
                mask = active & (frames >= start) & (frames <= end)
                anchor = episode.get('anchorId')
                if anchor_ids is not None and anchor is not None:
                    mask &= anchor_ids == anchor
                rows = np.flatnonzero(mask)
                if not len(rows):
                    group_valid = False
                    break
                eligible = rows[~derived_pins[rows, ankle_i] & ~derived_pins[rows, toe_i]]
                if not len(eligible):
                    continue
                try:
                    material = evaluate_contact_patch(
                        {primitive_id: {'vertices': shoes, 'triangles': triangles}},
                        {'primitiveId': primitive_id,
                         'points': [{'triangleIndex': triangle_index,
                                     'barycentric': barycentric.tolist()}]})[:, 0]
                except (KeyError, ValueError):
                    group_valid = False
                    break
                group_fullsole.append({
                    'episode': episode, 'start': start, 'end': end,
                    'rows': rows, 'eligible': eligible, 'anchor': anchor,
                    'material': material, 'offset': offset,
                    'reference_length': reference_length,
                    'target_world': target_world,
                })
            if not group_valid or not group_fullsole:
                continue
            group_pins = group['activeFrames']
            group_fullsole_rows = {
                int(row) for item in group_fullsole for row in item['rows']}
            gap_rows = np.asarray([
                int(row) for row in group_pins
                if int(row) not in group_fullsole_rows
                and not bool(pinned[int(row), ankle_i])
                and not bool(pinned[int(row), toe_i])
            ], dtype=int)
            # All fullsole frames in this reconciled rigid group share one
            # exact ankle target, one foot world rotation and one lateral axis.
            fixed_bone_length = float(np.linalg.norm(rig.offsets[toe_i]))
            for item in group_fullsole:
                episode = item['episode']
                eligible = item['eligible']
                reference_length = item['reference_length']
                factor = fixed_bone_length / reference_length
                canonical_offset = factor * (
                    _STATIONARY_CANONICAL_FLIP @ item['offset'])
                ankle_target = item['target_world'] - rotation @ canonical_offset
                toe_target = ankle_target + desired_world @ np.asarray(
                    rig.offsets[toe_i], dtype=float)
                if (not np.isfinite(ankle_target).all()
                        or not np.isfinite(toe_target).all()
                        or abs(float(np.linalg.norm(toe_target - ankle_target))
                               - fixed_bone_length) > 1e-5):
                    group_valid = False
                    break
                item['ankle_target'] = ankle_target
                item['toe_target'] = toe_target
            if not group_valid:
                continue
            for item in group_fullsole:
                episode = item['episode']
                eligible = item['eligible']
                rows = item['rows']
                side_skipped += int(len(rows) - len(eligible))
                derived_pins[eligible, ankle_i] = True
                derived_pins[eligible, toe_i] = True
                derived_targets[eligible, ankle_i] = item['ankle_target']
                derived_targets[eligible, toe_i] = item['toe_target']
                side_derived[eligible] = True
                add_orientations(side, eligible, desired_world, local_axis)
                frame_deltas = np.einsum(
                    'ij,fjk->fik', desired_world,
                    np.swapaxes(world_rotations[toe_i][eligible], 1, 2))
                corrected_normals = np.einsum(
                    'fij,fj->fi', frame_deltas, normals[eligible])
                normalized_residuals.append(float(np.max(
                    np.abs(corrected_normals - target_normal), initial=0.)))
                coverage.setdefault(side, []).append({
                    'episode': {**episode,
                                'targetWorld': item['target_world'].tolist()},
                    'frames': eligible,
                    'stationarityFrames': rows,
                    'targets': np.broadcast_to(
                        item['target_world'], (len(eligible), 3)).copy(),
                    'material': item['material'][eligible],
                    'referenceFrame': reference_frame,
                    'rollOnly': False,
                })
                handled_episode_keys.add((
                    int(item['start']), int(item['end']),
                    str(episode.get('anchorId'))))
            if len(gap_rows):
                roll_groups.setdefault(side, []).append((gap_rows, target_normal))
                add_orientations(
                    side, gap_rows, desired_world, local_axis, roll_only=True)
        for episode in episodes:
            if (not isinstance(episode, dict)
                    or str(episode.get('regionRole')) != 'full_sole'
                    or str(episode.get('mode')) != 'stationary'):
                continue
            try:
                start = int(episode['startFrame'])
                end = int(episode['endFrame'])
                target_normal = np.asarray(episode['surfaceNormal'], dtype=float)
                triangle_index = int(episode['triangleIndex'])
                barycentric = np.asarray(episode['barycentric'], dtype=float)
                primitive_id = str(episode['primitiveId'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (start, end, str(episode.get('anchorId'))) in handled_episode_keys:
                continue
            if (target_normal.shape != (3,) or not np.isfinite(target_normal).all()
                    or np.linalg.norm(target_normal) <= _EPS
                    or not 0 <= triangle_index < len(triangles)
                    or barycentric.shape != (3,) or not np.isfinite(barycentric).all()
                    or np.any(barycentric < 0.)
                    or not np.isclose(barycentric.sum(), 1., atol=1e-6)):
                continue
            target_normal = _unit(target_normal)
            mask = active & (frames >= start) & (frames <= end)
            anchor = episode.get('anchorId')
            if anchor_ids is not None and anchor is not None:
                mask &= anchor_ids == anchor
            rows = np.flatnonzero(mask)
            if not len(rows):
                continue
            eligible = rows[~derived_pins[rows, ankle_i] & ~derived_pins[rows, toe_i]]
            side_skipped += int(len(rows) - len(eligible))
            if not len(eligible):
                continue
            try:
                material = evaluate_contact_patch(
                    {primitive_id: {'vertices': shoes, 'triangles': triangles}},
                    {'primitiveId': primitive_id,
                     'points': [{'triangleIndex': triangle_index,
                                 'barycentric': barycentric.tolist()}]})[:, 0]
            except (KeyError, ValueError):
                continue
            target = _native_fullsole_target(episode, material, target_normal)
            if target is None:
                continue
            # A stationary full-sole episode owns one rigid material frame for
            # its whole interval. Select a measured source frame by quaternion
            # medoid so isolated tracker noise cannot choose an extreme pose.
            # Per-frame heading preservation only fixes one material point and
            # the plane; it lets the rest of a stationary sole yaw around that
            # point and moves the ankle/forefoot locators.
            from .contact_interpolation import stationary_material_reference_frames
            reference_rows = stationary_material_reference_frames(track, episode, count)
            source_rotations = np.empty((len(reference_rows), 3, 3), dtype=float)
            for index, frame in enumerate(reference_rows):
                rotation = _native_fullsole_material_rotation(
                    normals[frame], forward[frame], target_normal,
                    forward[frame])
                if rotation is None:
                    source_rotations = None
                    break
                source_rotations[index] = rotation
            if source_rotations is None:
                continue
            source_world = np.einsum(
                'fij,fjk->fik', source_rotations, world_rotations[toe_i][reference_rows])
            quaternions = Rotation.from_matrix(source_world).as_quat()
            pairwise_angles = 2. * np.arccos(np.clip(
                np.abs(quaternions @ quaternions.T), 0., 1.))
            reference_position = int(np.argmin(pairwise_angles.sum(axis=1)))
            reference_frame = int(reference_rows[reference_position])
            material_target = _native_fullsole_target(
                episode, material[reference_frame:reference_frame + 1], target_normal)
            if material_target is None:
                continue
            fixed_target = material_target[0]
            fixed_rotation = source_rotations[reference_position]
            ankle_target = fixed_target + fixed_rotation @ (
                points[reference_frame, ankle_i] - material[reference_frame])
            toe_target = fixed_target + fixed_rotation @ (
                points[reference_frame, toe_i] - material[reference_frame])
            if (not np.isfinite(ankle_target).all() or not np.isfinite(toe_target).all()
                    or abs(np.linalg.norm(toe_target - ankle_target)
                           - lengths[reference_frame]) > 1e-5):
                continue
            derived_pins[eligible, ankle_i] = True
            derived_pins[eligible, toe_i] = True
            derived_targets[eligible, ankle_i] = ankle_target
            derived_targets[eligible, toe_i] = toe_target
            side_derived[eligible] = True
            desired_world = source_world[reference_position]
            frame_deltas = np.einsum(
                'ij,fjk->fik', desired_world,
                np.swapaxes(world_rotations[toe_i][eligible], 1, 2))
            corrected_normals = np.einsum(
                'fij,fj->fi', frame_deltas, normals[eligible])
            normalized_residuals.append(float(np.max(
                np.abs(corrected_normals - target_normal), initial=0.)))
            # The shared axis transport binds one source-measured local
            # material axis for this stationary full-sole episode, so one
            # world rotation is sufficient for the episode. Save that local
            # axis so the post-root encoder can apply only axial twist, leaving
            # the closed-chain foot endpoint untouched.
            desired = np.broadcast_to(desired_world, (len(eligible), 3, 3)).copy()
            local_material_axes = np.einsum(
                'fji,fj->fi', world_rotations[toe_i][eligible], basis[eligible])
            add_orientations(
                side, eligible, desired, local_material_axes, roll_only=False)
            coverage.setdefault(side, []).append({
                'episode': {**episode, 'targetWorld': fixed_target.tolist()},
                'frames': eligible,
                'stationarityFrames': rows,
                'targets': np.broadcast_to(fixed_target, (len(eligible), 3)).copy(),
                'material': material[eligible],
                'referenceFrame': reference_frame,
            })
        if np.any(side_derived):
            report_sides[side] = {
                'derivedFrameCount': int(side_derived.sum()),
                'explicitPinSkippedFrameCount': side_skipped,
                'maximumNormalResidual': max(normalized_residuals, default=0.),
            }
    mirror_pair = _native_fullsole_mirror_pair(
        coverage, native_foot_mirror_required)
    camera_yaw_report = None
    if coverage and source_projection_constraint is not None:
        # The camera-ray selector must score the pose after the base material
        # point and sole plane have been imposed. This is a bounded in-memory
        # counterfactual; no camera estimate is promoted to observed 3D data.
        base_points = points.copy()
        for side, entries in coverage.items():
            ankle_i, toe_i = (rig.names.index(f'{side}_ankle'),
                              rig.names.index(f'{side}_foot'))
            for entry in entries:
                frames = np.asarray(entry['frames'], dtype=int)
                base_points[frames, ankle_i] = derived_targets[frames, ankle_i]
                base_points[frames, toe_i] = derived_targets[frames, toe_i]
        # The camera selector sees only frames that actually received the
        # base material/plane projection. Keep the source tracks immutable and
        # retain episode/anchor identity while masking uncovered or skipped
        # rows, including the unowned opposite side.
        selector_tracks = dict(native_foot_tracks)
        for side in ('left', 'right'):
            track = native_foot_tracks.get(side)
            if not isinstance(track, dict):
                continue
            eligible = np.zeros(count, dtype=bool)
            episodes = []
            for entry in coverage.get(side, ()):
                frames = np.asarray(entry['frames'], dtype=int)
                eligible[frames] = True
                episodes.append(entry['episode'])
            selector_tracks[side] = {
                **track, 'active': eligible, 'episodes': episodes,
            }
        try:
            from .controlled_motion import _native_fullsole_camera_yaw_by_side
            base_material_axes = None
            if getattr(rig, 'material_frames', None) is not None:
                base_material_axes = {side:np.asarray(axis).copy() for side,axis in current_axes.items()}
                for side, orientation in orientations.items():
                    base_material_axes[side][orientation['frames']] = np.einsum(
                        'fij,fj->fi',orientation['worldRotations'],orientation['localMaterialAxes'])
            yaw_by_side, camera_yaw_report = _native_fullsole_camera_yaw_by_side(
                base_points, rig.names, selector_tracks,
                source_projection_constraint, fps=fps,
                material_side_axes=base_material_axes, native_geometry=geometry)
        except (KeyError, TypeError, ValueError, RuntimeError) as error:
            return {**empty, 'report': {
                'available': False,
                'reason': f'native_fullsole_camera_yaw_unavailable:{error}',
            }}
        if not isinstance(yaw_by_side, dict):
            return {**empty, 'report': {
                'available': False, 'reason': 'native_fullsole_camera_yaw_invalid',
            }}
        coupled_yaw_by_side = {}
        if mirror_pair is not None:
            independent_left = float(yaw_by_side.get('left', 0.))
            independent_right = float(yaw_by_side.get('right', 0.))
            coupled_left = .5 * (independent_left - independent_right)
            coupled_yaw_by_side = {'left': coupled_left, 'right': -coupled_left}
        for side, raw_yaw in yaw_by_side.items():
            if side not in coverage:
                continue
            try:
                yaw = (float(coupled_yaw_by_side[side]) if side in coupled_yaw_by_side
                       else float(raw_yaw))
            except (TypeError, ValueError, OverflowError):
                return {**empty, 'report': {
                    'available': False, 'reason': f'{side}_native_camera_yaw_invalid',
                }}
            if not np.isfinite(yaw):
                return {**empty, 'report': {
                    'available': False, 'reason': f'{side}_native_camera_yaw_invalid',
                }}
            ankle_i, toe_i = (rig.names.index(f'{side}_ankle'),
                              rig.names.index(f'{side}_foot'))
            values = orientations.get(side)
            if values is None:
                return {**empty, 'report': {
                    'available': False, 'reason': f'{side}_native_camera_yaw_orientation_missing',
                }}
            orientation_frames = np.asarray(values['frames'], dtype=int)
            orientation_by_frame = {
                int(frame): rotation for frame, rotation in zip(
                    orientation_frames, np.asarray(values['worldRotations'], dtype=float))
            }
            local_axis_by_frame = {
                int(frame): axis for frame, axis in zip(
                    orientation_frames, np.asarray(values['localMaterialAxes'], dtype=float))
            }
            for entry in coverage[side]:
                frames = np.asarray(entry['frames'], dtype=int)
                target = np.asarray(entry['targets'], dtype=float)
                if target.shape != (len(frames), 3):
                    return {**empty, 'report': {
                        'available': False,
                        'reason': f'{side}_native_camera_yaw_anchor_invalid',
                    }}
                selected_independent = float(raw_yaw)
                for frame_index, frame in enumerate(frames):
                    rotation = orientation_by_frame.get(int(frame))
                    if rotation is None:
                        return {**empty, 'report': {
                            'available': False,
                            'reason': f'{side}_native_camera_yaw_orientation_missing',
                        }}
                    yaw_rotation = Rotation.from_rotvec(
                        _unit(np.asarray(entry['episode']['surfaceNormal'], dtype=float))
                        * yaw).as_matrix()
                    derived_targets[frame, ankle_i] = target[frame_index] + yaw_rotation @ (
                        derived_targets[frame, ankle_i] - target[frame_index])
                    derived_targets[frame, toe_i] = target[frame_index] + yaw_rotation @ (
                        derived_targets[frame, toe_i] - target[frame_index])
                    orientation_by_frame[int(frame)] = yaw_rotation @ rotation
            # The same rigid shoe spans partial-contact rows. Carry its yaw
            # through those rows without pinning their ankle or toe positions.
            for rows, normal in roll_groups.get(side, ()):
                yaw_rotation = Rotation.from_rotvec(normal * yaw).as_matrix()
                for frame in rows:
                    orientation_by_frame[int(frame)] = yaw_rotation @ orientation_by_frame[int(frame)]
            orientation_frames = sorted(orientation_by_frame)
            original_frames = np.asarray(
                values.get('frames', ()), dtype=int)
            original_roll = values.get('rollOnly')
            roll_by_frame = (
                {int(frame): bool(roll)
                 for frame, roll in zip(original_frames,
                                        np.asarray(original_roll, dtype=bool))}
                if original_roll is not None and len(original_roll) == len(original_frames)
                else {})
            orientations[side] = {
                'frames': np.asarray(orientation_frames, dtype=int),
                'worldRotations': np.asarray([
                    orientation_by_frame[frame] for frame in orientation_frames
                ], dtype=float),
                'localMaterialAxes': np.asarray([
                    local_axis_by_frame[frame] for frame in orientation_frames
                ], dtype=float),
                'rollOnly': np.asarray([
                    roll_by_frame.get(int(frame), False)
                    for frame in orientation_frames], dtype=bool),
            }
            report_sides[side]['appliedCameraYawRadians'] = yaw
            if mirror_pair is not None and side in coupled_yaw_by_side:
                camera_yaw_report['bySide'][side]['independentSelectedYawRadians'] = (
                    selected_independent)
                camera_yaw_report['bySide'][side]['yawRadians'] = yaw
                camera_yaw_report['bySide'][side]['yawDegrees'] = float(np.degrees(yaw))
    mirrored_report = None
    # A verified mirrored-leg contract may infer the unsupported foot's
    # orientation from the one qualified full-sole side. These are transient
    # solver targets, not observations: the caller's pin mask and source
    # evidence remain unchanged, and any actual opposite-side support wins.
    if native_foot_mirror_required is True and len(coverage) == 1:
        owner = next(iter(coverage))
        inferred = 'right' if owner == 'left' else 'left'
        owner_track = native_foot_tracks.get(owner) or {}
        inferred_track = native_foot_tracks.get(inferred) or {}
        inferred_active = np.asarray(inferred_track.get('active', ()), dtype=bool)
        if (inferred_active.shape == (count,)
                and f'{owner}_hip' in rig.names and f'{inferred}_hip' in rig.names):
            owner_ankle, owner_toe = (rig.names.index(f'{owner}_ankle'),
                                      rig.names.index(f'{owner}_foot'))
            inferred_ankle, inferred_toe = (rig.names.index(f'{inferred}_ankle'),
                                            rig.names.index(f'{inferred}_foot'))
            left_hip, right_hip = (rig.names.index('left_hip'),
                                   rig.names.index('right_hip'))
            current_world = rig.global_rotations(coordinates)
            owner_desired = {}
            owner_orientation = orientations.get(owner)
            if owner_orientation is not None:
                owner_desired = {
                    int(frame): rotation for frame, rotation in zip(
                        np.asarray(owner_orientation['frames'], dtype=int),
                        np.asarray(owner_orientation['worldRotations'], dtype=float))
                }
            inferred_foot_index = rig.names.index(f'{inferred}_foot')
            rows, inferred_forward, inferred_world, inferred_local_axes = [], [], [], []
            for entry in coverage[owner]:
                for frame in np.asarray(entry['frames'], dtype=int):
                    if (inferred_active[frame] or pinned[frame, inferred_ankle]
                            or not pinned[frame, inferred_toe]):
                        continue
                    owner_rotation = owner_desired.get(int(frame))
                    if owner_rotation is None:
                        continue
                    hip_axis = points[frame, right_hip] - points[frame, left_hip]
                    # Canonical stance reflection is a vertical sagittal plane,
                    # matching the level-plane normal used by the support
                    # residual and _native_fullsole_mirror_pair. Hip height
                    # asymmetry must not tilt the mirror and leak a vertical
                    # error into the inferred opposite foot.
                    hip_axis[1] = 0.
                    hip_length = float(np.linalg.norm(hip_axis))
                    owner_bone = (derived_targets[frame, owner_toe]
                                  - derived_targets[frame, owner_ankle])
                    owner_length = float(np.linalg.norm(owner_bone))
                    inferred_length = float(np.linalg.norm(
                        points[frame, inferred_toe] - points[frame, inferred_ankle]))
                    if min(hip_length, owner_length, inferred_length) <= _EPS:
                        return {**empty, 'report': {
                            'available': False,
                            'reason': 'mirrored_native_foot_geometry_unresolved',
                        }}
                    normal = hip_axis / hip_length
                    forward = owner_bone / owner_length
                    reflected = forward - 2. * float(np.dot(forward, normal)) * normal
                    reflected_length = float(np.linalg.norm(reflected))
                    if reflected_length <= _EPS:
                        return {**empty, 'report': {
                            'available': False,
                            'reason': 'mirrored_native_foot_direction_unresolved',
                        }}
                    reflected /= reflected_length
                    owner_delta = owner_rotation @ current_world[owner_toe][frame].T
                    owner_lateral = owner_delta @ current_axes[owner][frame]
                    reflected_lateral = -(owner_lateral - 2. * float(
                        np.dot(owner_lateral, normal)) * normal)
                    source_forward = points[frame, inferred_toe] - points[frame, inferred_ankle]
                    source_forward /= inferred_length
                    source_lateral = current_axes[inferred][frame].copy()
                    source_lateral -= source_forward * float(np.dot(source_lateral, source_forward))
                    source_lateral_length = float(np.linalg.norm(source_lateral))
                    target_lateral = reflected_lateral - reflected * float(
                        np.dot(reflected_lateral, reflected))
                    target_lateral_length = float(np.linalg.norm(target_lateral))
                    if min(source_lateral_length, target_lateral_length) <= _EPS:
                        return {**empty, 'report': {
                            'available': False,
                            'reason': 'mirrored_native_foot_axes_unresolved',
                        }}
                    source_lateral /= source_lateral_length
                    target_lateral /= target_lateral_length
                    delta = Rotation.align_vectors(
                        np.stack((reflected, target_lateral)),
                        np.stack((source_forward, source_lateral)))[0].as_matrix()
                    rows.append(int(frame))
                    inferred_forward.append(reflected)
                    inferred_world.append(delta @ current_world[
                        inferred_foot_index][frame])
                    # Express the source material side axis in the inferred
                    # foot's local frame so the shared twist encoder can roll
                    # the mirrored foot onto the reflected lateral target. The
                    # single-coverage branch must carry this axis; otherwise the
                    # encoder skips the inferred foot and the source roll leaks
                    # into the mirror residual.
                    inferred_local_axes.append(np.einsum(
                        'ji,j->i', current_world[inferred_foot_index][frame],
                        current_axes[inferred][frame]))
            if rows:
                rows = np.asarray(rows, dtype=int)
                inferred_forward = np.asarray(inferred_forward, dtype=float)
                inferred_local_axes = np.asarray(inferred_local_axes, dtype=float)
                toe_target = contact_targets[rows, inferred_toe].copy()
                ankle_target = toe_target - inferred_forward * np.linalg.norm(
                    points[rows, inferred_toe] - points[rows, inferred_ankle],
                    axis=1)[:, None]
                derived_pins[rows, inferred_ankle] = True
                derived_pins[rows, inferred_toe] = True
                derived_targets[rows, inferred_ankle] = ankle_target
                derived_targets[rows, inferred_toe] = toe_target
                inferred_foot = inferred_foot_index
                inferred_rotations = np.asarray(inferred_world, dtype=float)
                if inferred in orientations:
                    old_frames = np.asarray(orientations[inferred]['frames'], dtype=int)
                    old_roll = orientations[inferred].get('rollOnly')
                    if old_roll is None:
                        old_roll = np.zeros(len(old_frames), dtype=bool)
                    orientations[inferred] = {
                        'frames': np.concatenate((old_frames, rows)),
                        'worldRotations': np.concatenate((
                            np.asarray(orientations[inferred]['worldRotations'], dtype=float),
                            inferred_rotations), axis=0),
                        'localMaterialAxes': np.concatenate((
                            np.asarray(orientations[inferred]['localMaterialAxes'],
                                       dtype=float),
                            inferred_local_axes), axis=0),
                        'rollOnly': np.concatenate((
                            np.asarray(old_roll, dtype=bool),
                            np.zeros(len(rows), dtype=bool))),
                    }
                else:
                    orientations[inferred] = {
                        'frames': rows,
                        'worldRotations': inferred_rotations,
                        'localMaterialAxes': inferred_local_axes,
                        'rollOnly': np.zeros(len(rows), dtype=bool),
                    }
                mirrored_report = {
                    'ownerSide': owner,
                    'inferredSide': inferred,
                    'frameCount': int(len(rows)),
                    'sourceObservationsAdded': 0,
                    'explicitPinSkippedFrameCount': len({
                        int(frame)
                        for entry in coverage[owner]
                        for frame in np.asarray(entry['frames'], dtype=int)
                        if pinned[int(frame), inferred_ankle]
                    }),
                }
    if mirror_pair is not None:
        # Both feet have observed stationary full-sole episodes. Build the
        # second target in the first side's calibrated material frame, while
        # retaining the second side's own measured material anchor and plane.
        # This couples bilateral geometry without replacing either contact.
        left_world = orientations.get('left')
        right_world = orientations.get('right')
        if left_world is not None and right_world is not None:
            current_world = rig.global_rotations(coordinates)

            def orientation_cost(side, values):
                frames = np.asarray(values['frames'], dtype=int)
                rotations = np.asarray(values['worldRotations'], dtype=float)
                foot_index = rig.names.index(f'{side}_foot')
                deltas = np.einsum(
                    'fij,fjk->fik', rotations,
                    np.swapaxes(current_world[foot_index][frames], 1, 2))
                return float(np.sum(Rotation.from_matrix(deltas).magnitude()))

            owner = min(('left', 'right'), key=lambda side: (
                orientation_cost(side, orientations[side]), side))
            inferred = 'right' if owner == 'left' else 'left'
            inferred_entry = mirror_pair[inferred]
            owner_toe = rig.names.index(f'{owner}_foot')
            owner_ankle = rig.names.index(f'{owner}_ankle')
            inferred_toe = rig.names.index(f'{inferred}_foot')
            inferred_ankle = rig.names.index(f'{inferred}_ankle')
            inferred_frames = np.asarray(inferred_entry['frames'], dtype=int)
            inferred_indexes = {
                int(frame): index for index, frame in enumerate(inferred_frames)}
            inferred_side_geometry = (geometry.get('sides') or {}).get(inferred)
            if inferred_side_geometry is None:
                return {**empty, 'report': {
                    'available': False,
                    'reason': 'mirrored_native_fullsole_pair_geometry_unavailable',
                }}
            inferred_shoes = shoe_vertices(
                points[:, rig.names.index(f'{inferred}_ankle')],
                points[:, rig.names.index(f'{inferred}_foot')],
                np.asarray(current_axes[inferred], dtype=float), None, scale,
                native_geometry=inferred_side_geometry)
            inferred_sole = inferred_shoes[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
            inferred_centered = inferred_sole - inferred_sole.mean(axis=1, keepdims=True)
            _, _, inferred_plane_axes = np.linalg.svd(
                inferred_centered, full_matrices=False)
            inferred_normals = inferred_plane_axes[:, -1, :]
            inferred_forward_rows = points[:, inferred_toe] - points[:, inferred_ankle]
            inferred_forward_rows /= np.maximum(
                np.linalg.norm(inferred_forward_rows, axis=1, keepdims=True), _EPS)
            inferred_lateral_rows = np.asarray(current_axes[inferred], dtype=float)
            inferred_lateral_rows -= inferred_forward_rows * np.sum(
                inferred_lateral_rows * inferred_forward_rows, axis=1, keepdims=True)
            inferred_lateral_rows /= np.maximum(
                np.linalg.norm(inferred_lateral_rows, axis=1, keepdims=True), _EPS)
            inferred_up_rows = np.cross(inferred_lateral_rows, inferred_forward_rows)
            inferred_normals *= np.where(
                np.sum(inferred_normals * inferred_up_rows, axis=1) >= 0., 1., -1.)[:, None]
            inferred_material_axes = {
                int(frame): axis for frame, axis in zip(
                    orientations[inferred]['frames'],
                    orientations[inferred]['localMaterialAxes'])}
            inferred_orientation_by_frame = {
                int(row): value for row, value in zip(
                    np.asarray(orientations[inferred]['frames'], dtype=int),
                    np.asarray(orientations[inferred]['worldRotations'], dtype=float))}
            # The overlap determines one reflected heading. A stationary
            # sole must retain it for its entire own interval, even when the
            # opposite foot rolls or releases. Never extend the contact mask.
            paired_rows = np.asarray(mirror_pair['frames'], dtype=int)
            owner_bone = np.mean(
                derived_targets[paired_rows, owner_toe] - derived_targets[paired_rows, owner_ankle],
                axis=0)
            for frame in inferred_frames:
                owner_length = float(np.linalg.norm(owner_bone))
                inferred_bone = points[frame, inferred_toe] - points[frame, inferred_ankle]
                inferred_length = float(np.linalg.norm(inferred_bone))
                if min(owner_length, inferred_length) <= _EPS:
                    return {**empty, 'report': {
                        'available': False,
                        'reason': 'mirrored_native_fullsole_pair_geometry_unresolved',
                    }}
                mirror_normal = np.asarray(mirror_pair['mirrorNormal'], dtype=float)
                owner_forward = owner_bone / owner_length
                reflected_forward = owner_forward - 2. * float(
                    np.dot(owner_forward, mirror_normal)) * mirror_normal
                reflected_forward_length = float(np.linalg.norm(reflected_forward))
                if reflected_forward_length <= _EPS:
                    return {**empty, 'report': {
                        'available': False,
                        'reason': 'mirrored_native_fullsole_pair_direction_unresolved',
                    }}
                reflected_forward /= reflected_forward_length
                source_forward = inferred_bone / inferred_length
                target_normal = _unit(np.asarray(
                    inferred_entry['episode']['surfaceNormal'], dtype=float))
                delta = _native_fullsole_material_rotation(
                    inferred_normals[frame], source_forward,
                    target_normal, reflected_forward)
                if delta is None:
                    return {**empty, 'report': {
                        'available': False,
                        'reason': 'mirrored_native_fullsole_pair_frame_unresolved',
                    }}
                inferred_index = inferred_indexes[int(frame)]
                target_material = np.asarray(
                    inferred_entry['targets'][inferred_index], dtype=float)
                source_material = np.asarray(
                    inferred_entry['material'][inferred_index], dtype=float)
                derived_targets[frame, inferred_ankle] = target_material + delta @ (
                    points[frame, inferred_ankle] - source_material)
                derived_targets[frame, inferred_toe] = target_material + delta @ (
                    points[frame, inferred_toe] - source_material)
                derived_pins[frame, inferred_ankle] = True
                derived_pins[frame, inferred_toe] = True
                inferred_material_axes[int(frame)] = np.einsum(
                    'ji,j->i', current_world[inferred_toe][frame],
                    current_axes[inferred][frame])
                inferred_world = delta @ current_world[inferred_toe][frame]
                inferred_orientation_by_frame[int(frame)] = inferred_world
            ordered_frames = np.asarray(sorted(inferred_orientation_by_frame), dtype=int)
            inferred_roll = {}
            if inferred in orientations:
                prior_frames = np.asarray(orientations[inferred].get('frames', ()), dtype=int)
                prior_roll = orientations[inferred].get('rollOnly')
                if prior_roll is not None and len(prior_roll) == len(prior_frames):
                    inferred_roll = {
                        int(frame): bool(roll)
                        for frame, roll in zip(prior_frames, np.asarray(prior_roll, dtype=bool))}
            orientations[inferred] = {
                'frames': ordered_frames,
                'worldRotations': np.asarray([
                    inferred_orientation_by_frame[int(frame)] for frame in ordered_frames]),
                'localMaterialAxes': np.asarray([
                    inferred_material_axes[int(frame)] for frame in ordered_frames]),
                'rollOnly': np.asarray([
                    inferred_roll.get(int(frame), False)
                    for frame in ordered_frames], dtype=bool),
            }
            mirrored_report = {
                'ownerSide': owner,
                'inferredSide': inferred,
                'reference': 'overlapping_observed_bilateral_fullsole_material_frames',
                'frameCount': int(len(paired_rows)),
                'targetAnchorsPreserved': True,
                'sourceObservationsAdded': 0,
            }
            if camera_yaw_report is not None:
                camera_yaw_report['mirroredPairCoupling'] = {
                    'ownerSide': owner,
                    'inferredSide': inferred,
                    'frameCount': int(len(paired_rows)),
                    'appliedYawRadiansBySide': {
                        side: report_sides[side].get('appliedCameraYawRadians')
                        for side in ('left', 'right')},
                }
    for side, values in list(orientations.items()):
        frames = np.asarray(values['frames'], dtype=int)
        if frames.size < 2:
            continue
        order = np.argsort(frames, kind='stable')
        roll_only = values.get('rollOnly')
        if roll_only is None:
            roll_only = np.zeros(len(frames), dtype=bool)
        orientations[side] = {
            'frames': frames[order],
            'worldRotations': np.asarray(values['worldRotations'], dtype=float)[order],
            'localMaterialAxes': np.asarray(values['localMaterialAxes'], dtype=float)[order],
            'rollOnly': np.asarray(roll_only, dtype=bool)[order],
        }
    if not report_sides:
        return empty
    report = {
        'available': True,
        'reference': 'qualified_native_fullsole_material_episode',
        'sides': report_sides,
    }
    if mirrored_report is not None:
        report['canonicalMirroredInference'] = mirrored_report
        if mirrored_report.get('reference') == (
                'overlapping_observed_bilateral_fullsole_material_frames'):
            report['mirroredPairCoupling'] = mirrored_report
    if camera_yaw_report is not None:
        report['sourceCameraYaw'] = camera_yaw_report
        if mirror_pair is not None and source_projection_constraint is not None:
            try:
                from .controlled_motion import _source_foot_ray_fit_evidence
                coupled_points = points.copy()
                for side in ('left', 'right'):
                    ankle_i, toe_i = (rig.names.index(f'{side}_ankle'),
                                      rig.names.index(f'{side}_foot'))
                    for entry in coverage[side]:
                        frames = np.asarray(entry['frames'], dtype=int)
                        coupled_points[frames, ankle_i] = derived_targets[frames, ankle_i]
                        coupled_points[frames, toe_i] = derived_targets[frames, toe_i]
                camera_yaw_report['sourceRayFitAfterMirroredPair'] = (
                    _source_foot_ray_fit_evidence(
                        coupled_points, source_projection_constraint))
            except (KeyError, TypeError, ValueError):
                camera_yaw_report['sourceRayFitAfterMirroredPair'] = {
                    'available': False, 'reason': 'coupled_source_ray_fit_unavailable'}
    # Carry the actual physical sole normal into encoding. A material lateral
    # axis is not a plane constraint: projecting its old world direction onto
    # a new bone direction can roll an otherwise flat, yawed sole.
    reference_world = rig.global_rotations(coordinates)
    for side, values in orientations.items():
        rows = np.asarray(values['frames'], dtype=int)
        ankle_i, toe_i = (rig.names.index(f'{side}_ankle'),
                          rig.names.index(f'{side}_foot'))
        world = reference_world[toe_i][rows]
        axes = np.einsum('fij,fj->fi', world, values['localMaterialAxes'])
        vertices = shoe_vertices(
            points[rows, ankle_i], points[rows, toe_i], axes, None, scale,
            native_geometry=geometry['sides'][side])
        sole = vertices[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
        _, _, vectors = np.linalg.svd(
            sole - sole.mean(axis=1, keepdims=True), full_matrices=False)
        normals = vectors[:, -1]
        up = np.cross(axes, points[rows, toe_i] - points[rows, ankle_i])
        normals *= np.where(np.sum(normals * up, axis=1) >= 0., 1., -1.)[:, None]
        values['localSoleNormals'] = np.einsum('fji,fj->fi', world, normals)
    return {
        'pins': derived_pins, 'targets': derived_targets,
        'orientations': orientations, 'coverage': coverage,
        'report': report,
    }


def _native_material_point_solver_constraints(
        rig, points, coordinates, pinned, contact_targets, *,
        native_foot_tracks, excluded_pins=None, ankle_height_episodes=None):
    """Seed ankle/toe targets for fully anchored native material points.

    A stationary native material episode (forefoot/heel) owns the rendered
    material point, not the whole sole plane and not the foot's heading. The
    playback sampler reconstructs that point from the episode's cached local
    offset expressed in the stored track direction and side axis; reproduce
    exactly that geometry so the continuous root track starts from the same
    placement playback will sample. Reusing the stored direction preserves the
    frame-varying toe/ankle pitch and heading instead of imposing a fabricated
    flat-sole frame.

    Only the anatomical endpoint that owns the episode's region is pinned: the
    toe for a forefoot contact and the ankle for a heel contact. The other
    endpoint remains free for the independently measured source foot direction,
    so a toe-only contact cannot freeze the ankle against the observed heel
    pitch. Both endpoint targets are still derived because the material point
    geometry needs the complete segment; only the contact-owning endpoint is a
    seed pin.

    These ankle/toe pins are an *initializer seed only*. They are not the fit
    authority: promoting them into the main fit freezes an unobserved yaw that
    cannot coexist with the observed camera-ray heading. The fit instead keeps
    the calibrated actual-shoe material-point residual
    (``geometry_constraint_errors``), which leaves the legal foot rotation about
    that point free; ``initialize_joint_plant_coordinates`` excludes these seed
    pins from the ``native_fullsole_constraint_capture`` handoff.

    Only fully anchored ``stationary`` episodes with ``targetWorld`` contribute
    full 3D seed pins. ``verticalOnly`` rows, released/unknown authority and
    rows already owned by an explicit pin stay on their existing paths, and the
    caller's observed pin mask/evidence are never modified.
    """
    empty_targets = np.asarray(contact_targets, dtype=float).copy()
    empty = {
        'pins': np.asarray(pinned, dtype=bool).copy(),
        'targets': empty_targets,
        'coverage': {},
        'report': {'available': False, 'sides': {}},
    }
    if (not isinstance(native_foot_tracks, dict)
            or native_foot_tracks.get('version') != 2):
        return empty
    from .contact_interpolation import _validated_native_side_track
    count = len(points)
    occupied = np.asarray(pinned, dtype=bool).copy()
    if excluded_pins is not None:
        excluded = np.asarray(excluded_pins, dtype=bool)
        if excluded.shape == occupied.shape:
            occupied |= excluded
    derived_pins = np.asarray(pinned, dtype=bool).copy()
    derived_targets = empty_targets.copy()
    coverage, report_sides = {}, {}
    # One shared measured height per proven ankle episode.  An *inferred*
    # horizontal material authority has no trustworthy normal coordinate: its
    # median Y is an artefact of the reconstruction pose.  When a same-side
    # ankle-height episode covers these frames, the rigid shoe is rolled about
    # the lateral axis so the material point and the ankle height are satisfied
    # together, while the inferred tangential (X,Z) authority is preserved.
    # Observed pins never enter this map, so their three-axis authority is
    # untouched.
    height_mask_by_side, height_value_by_side = {}, {}
    for height_episode in ankle_height_episodes or []:
        if not isinstance(height_episode, dict):
            continue
        side = str(height_episode.get('side') or '')
        if side not in ('left', 'right'):
            continue
        try:
            joint = int(height_episode['jointIndex'])
            first = int(height_episode['startFrame'])
            last = int(height_episode['endFrame'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not (0 <= first <= last < count) or not 0 <= joint < len(rig.names):
            continue
        fixed = height_episode.get('heightMeters')
        value = (float(fixed) if fixed is not None
                 else float(np.mean(points[first:last + 1, joint, 1])))
        if not np.isfinite(value):
            continue
        height_mask_by_side.setdefault(
            side, np.zeros(count, dtype=bool))[first:last + 1] = True
        height_value_by_side.setdefault(
            side, np.full(count, np.nan))[first:last + 1] = value
    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict):
            continue
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in rig.names or toe_name not in rig.names:
            continue
        try:
            active, directions, side_axes, anchor_ids = _validated_native_side_track(
                track, count, side)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        ankle_i, toe_i = rig.names.index(ankle_name), rig.names.index(toe_name)
        bone_length = float(np.linalg.norm(rig.offsets[toe_i]))
        if not np.isfinite(bone_length) or bone_length <= _EPS:
            continue
        anchor_ids = np.asarray(anchor_ids, dtype=object)
        frames = np.arange(count)
        side_derived = []
        side_entries = []
        skipped = 0
        kinds = {}
        side_inferred_normal = {}
        for episode in track.get('episodes') or ():
            if not isinstance(episode, dict):
                continue
            mode = str(episode.get('mode'))
            # ``verticalOnly`` has no world anchor: keep the existing
            # height-only plane path and horizontal freedom.
            if mode != 'stationary':
                continue
            role = str(episode.get('regionRole'))
            if role == 'full_sole':
                # The qualified calibrated full-sole owner already derives its
                # rigid material frame in _native_fullsole_solver_constraints.
                continue
            if role == 'forefoot':
                contact_indices = (toe_i,)
            elif role == 'heel':
                contact_indices = (ankle_i,)
            else:
                # No validated anatomical owner means the material point cannot
                # decide which endpoint is actually supported.
                continue
            try:
                start = int(episode['startFrame'])
                end = int(episode['endFrame'])
                local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
                reference = float(episode['referenceLengthMeters'])
                target_world = np.asarray(episode['targetWorld'], dtype=float)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (local.shape != (3,) or not np.isfinite(local).all()
                    or not np.isfinite(reference) or reference <= _EPS
                    or target_world.shape != (3,) or not np.isfinite(target_world).all()):
                continue
            mask = active & (frames >= start) & (frames <= end)
            anchor = episode.get('anchorId')
            if anchor is not None:
                mask &= anchor_ids == anchor
            rows = np.flatnonzero(mask)
            if not len(rows):
                continue
            eligible = rows[~occupied[rows, ankle_i] & ~occupied[rows, toe_i]]
            skipped += int(len(rows) - len(eligible))
            if not len(eligible):
                continue
            forward = directions[eligible]
            lateral = side_axes[eligible]
            # Match the playback sampler's orthonormal contact frame. The
            # stored side axis can contain a small forward component after the
            # measured pitch changes the bone direction; leaving it in would
            # reconstruct a different material offset than playback samples.
            lateral = lateral - forward * np.sum(lateral * forward, axis=1, keepdims=True)
            lateral_lengths = np.linalg.norm(lateral, axis=1)
            if np.any(lateral_lengths <= _EPS):
                continue
            lateral = lateral / lateral_lengths[:, None]
            up = np.cross(lateral, forward)
            offset = ((forward * local[0] + lateral * local[1] + up * local[2])
                      * (bone_length / reference))
            material = points[eligible, ankle_i] + offset
            anchor_id = str(episode.get('anchorId') or '')
            height_mask = height_mask_by_side.get(side)
            inferred_normalised = 0
            pinned_ankle_rows = np.zeros(len(eligible), dtype=bool)
            ankle_target = points[eligible, ankle_i] + (target_world - material)
            toe_target = ankle_target + forward * bone_length
            if anchor_id.startswith('inferred-') and height_mask is not None:
                covered = height_mask[eligible]
                if np.any(covered):
                    # Coupled foot-roll solve.  The inferred episode owns the
                    # material point tangentially and the same-side ankle
                    # episode owns its normal height.  A rigid shoe satisfies
                    # both at one foot pitch: rotate about the lateral axis so
                    # the material offset's vertical component equals
                    # (targetY - sharedHeight), then place the ankle so the
                    # material point lands on the full target and the ankle
                    # lands on the measured height.  Heading (lateral axis) is
                    # preserved; an unreachable pitch is refused, not clamped.
                    rows_c = np.flatnonzero(covered)
                    heights = height_value_by_side[side][eligible][rows_c]
                    required = target_world[1] - heights
                    f = forward[rows_c]
                    l = lateral[rows_c]
                    u = up[rows_c]
                    scale_off = bone_length / reference
                    a_term = scale_off * (local[0] * f[:, 1] + local[2] * u[:, 1])
                    b_term = scale_off * (local[0] * u[:, 1] - local[2] * f[:, 1])
                    c_term = scale_off * local[1] * l[:, 1]
                    deficit = required - c_term
                    radius = np.hypot(a_term, b_term)
                    phase = np.arctan2(b_term, a_term)
                    ratio = np.clip(
                        np.divide(deficit, radius, out=np.zeros_like(deficit),
                                  where=radius > _EPS), -1., 1.)
                    swing = np.arccos(ratio)
                    wrap = lambda value: (value + np.pi) % (2. * np.pi) - np.pi
                    first = phase + swing
                    second = phase - swing
                    theta = np.where(np.abs(wrap(first)) <= np.abs(wrap(second)),
                                     first, second)
                    theta = wrap(theta)
                    ankle_tol = np.deg2rad(
                        next(float(row[4]) for row in ARTICULATIONS
                             if row[0] == f'{side}_ankle') - _INTERIOR_MARGIN_DEGREES)
                    solvable = ((radius > _EPS) & np.isfinite(theta)
                                & (np.abs(theta) <= ankle_tol))
                    if np.all(solvable):
                        ct, st = np.cos(theta), np.sin(theta)
                        rolled_forward = ct[:, None] * f + st[:, None] * u
                        rolled_up = -st[:, None] * f + ct[:, None] * u
                        rolled_offset = ((rolled_forward * local[0]
                                          + l * local[1]
                                          + rolled_up * local[2]) * scale_off)
                        ankle_c = (np.broadcast_to(target_world, (len(rows_c), 3))
                                   .astype(float) - rolled_offset)
                        toe_c = ankle_c + rolled_forward * bone_length
                        ankle_target[rows_c] = ankle_c
                        toe_target[rows_c] = toe_c
                        pinned_ankle_rows[rows_c] = True
                        inferred_normalised = int(len(rows_c))
            if (not np.isfinite(ankle_target).all()
                    or not np.isfinite(toe_target).all()):
                continue
            # Region ownership replaces the old rigid two-endpoint seed. Keep
            # the derived targets for both endpoints, but pin only the joint
            # that the observed material region actually supports.
            derived_pins[eligible, contact_indices[0]] = True
            if np.any(pinned_ankle_rows):
                derived_pins[eligible[pinned_ankle_rows], ankle_i] = True
            derived_targets[eligible, ankle_i] = ankle_target
            derived_targets[eligible, toe_i] = toe_target
            occupied[eligible, ankle_i] = True
            occupied[eligible, toe_i] = True
            side_derived.append(eligible)
            side_entries.append({'episode': episode, 'frames': eligible})
            if inferred_normalised:
                side_inferred_normal[side] = (
                    side_inferred_normal.get(side, 0) + inferred_normalised)
            kinds[f'{role}:stationary'] = kinds.get(f'{role}:stationary', 0) + 1
        if side_derived:
            coverage.setdefault(side, []).extend(side_entries)
            report_sides[side] = {
                'derivedSeedFrameCount': int(
                    sum(len(rows) for rows in side_derived)),
                'regionModes': kinds,
                'observedPinSkippedFrameCount': int(skipped),
                'inferredCoupledFootRollFrameCount': int(
                    side_inferred_normal.get(side, 0)),
                'reference': 'stored_playback_material_point_seed',
            }
    if not coverage:
        return empty
    return {
        'pins': derived_pins, 'targets': derived_targets,
        'coverage': coverage,
        'report': {
            'available': True,
            'reference': 'qualified_native_stationary_material_point_seed',
            'derivedSource': 'stored_playback_direction_and_side_axis',
            'pinsDerived': int(np.count_nonzero(derived_pins & ~np.asarray(
                pinned, dtype=bool))),
            'seedOnly': True,
            'fitAuthority': 'calibrated_material_point_residual',
            'orientationsAdded': False,
            'observedContactMaskChanged': False,
            'sides': report_sides,
        },
    }


def _native_plane_projection_targets(names, points, projection_tracks, coordinate_clock):
    """Transient plane-consistent targets for rows the emitted projection owns.

    ``project_supported_native_foot_coordinates(current_knee_pivot=True)``
    re-orbits the shank around the current knee so a native material point on a
    support-plane (``verticalOnly``) episode lands on the observed plane. That
    emitted placement authority must not be discovered only after the root
    track solved a different geometry: rows still owned by the projection get
    the same material-to-plane correction applied to their transient IK targets
    (XZ stays free, pins stay untouched), so the continuous root track and the
    hinge-direction feasibility model measure the geometry that is actually
    emitted. Fully anchored ``stationary`` episodes with ``targetWorld`` remain
    owned by ``_native_material_point_solver_constraints``/observed pins, and
    calibrated full-sole plane rows keep their dedicated rigid-solver path.
    Returns ``{side: [{'rows', 'axes', 'episode'}, ...]}`` mirroring the
    projector's episode gating, or ``{}`` when nothing is owned.
    """
    if (not isinstance(projection_tracks, dict)
            or projection_tracks.get('version') != 2):
        return {}
    from .supported_contact_rig import _episode_mask
    count = len(points)
    frames = np.arange(count)
    side_axes = _native_side_axes_for_coordinates(
        coordinate_clock['rig'], coordinate_clock['coordinates'],
        {'_nativeFootMaterialTracks': projection_tracks}) or {}
    result = {}
    for side in ('left', 'right'):
        track = projection_tracks.get(side)
        if not isinstance(track, dict) or side not in side_axes:
            continue
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        active = np.asarray(track.get('active', ()), dtype=bool)
        if active.shape != (count,):
            raise ValueError(f'{side} native material track does not match the rig frame count')
        episodes = track.get('episodes') or ()
        if not isinstance(episodes, (list, tuple)):
            raise ValueError(f'{side} native material episodes are malformed')
        axes = np.asarray(side_axes[side], dtype=float)
        entries = []
        for episode in episodes:
            if not isinstance(episode, dict):
                raise ValueError(f'{side} native material episode is malformed')
            if ('targetWorld' in episode
                    or (str(episode.get('regionRole')) == 'full_sole'
                        and str(episode.get('mode')) == 'stationary'
                        and episode.get('soleNormalLocalMeters') is not None)):
                # XYZ-anchor rows are owned by the material-point solver path;
                # rigid full-sole rows re-solve the knee and are not a
                # shin-orbit plane correction.
                continue
            mask = _episode_mask(track, episode, active, active, frames, count)
            rows = np.flatnonzero(mask)
            if not len(rows):
                continue
            entries.append({'rows': rows, 'axes': axes[rows].copy(),
                            'episode': episode})
        if entries:
            result[side] = entries
    return result


def _native_tracks_without_solved_fullsole(native_foot_tracks, coverage):
    """Remove already encoded native material rows from a projector track copy."""
    if not coverage:
        return native_foot_tracks
    tracks = dict(native_foot_tracks)
    for side, entries in coverage.items():
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict):
            continue
        count = len(track.get('active', ()))
        solved = np.zeros(count, dtype=bool)
        for entry in entries:
            solved[np.asarray(entry['frames'], dtype=int)] = True
        episodes = track.get('episodes') or ()
        if not isinstance(episodes, (list, tuple)):
            continue
        rebuilt = []
        anchor_ids = track.get('anchorIds')
        anchor_ids = (None if anchor_ids is None else np.asarray(anchor_ids, dtype=object))
        for episode in episodes:
            if not isinstance(episode, dict):
                rebuilt.append(episode)
                continue
            try:
                start, end = int(episode['startFrame']), int(episode['endFrame'])
            except (KeyError, TypeError, ValueError, OverflowError):
                rebuilt.append(episode)
                continue
            rows = np.arange(max(start, 0), min(end, count - 1) + 1)
            anchor = episode.get('anchorId')
            if anchor_ids is not None and anchor is not None:
                rows = rows[anchor_ids[rows] == anchor]
            rows = rows[~solved[rows]]
            if not len(rows):
                continue
            breaks = np.flatnonzero(np.diff(rows) != 1)
            starts = np.r_[rows[0], rows[breaks + 1]]
            ends = np.r_[rows[breaks], rows[-1]]
            for run_start, run_end in zip(starts, ends):
                if run_start == start and run_end == end:
                    rebuilt.append(episode)
                else:
                    rebuilt.append({**episode, 'startFrame': int(run_start),
                                    'endFrame': int(run_end)})
        tracks[side] = {**track, 'episodes': rebuilt}
    return tracks


def _native_fullsole_encoded_check(
        rig, encoded, coverage, native_foot_tracks, native_foot_geometry, foot_scale):
    """Validate encoded material anchors and rendered sole-plane samples."""
    from .body_surface_geometry import evaluate_contact_patch
    from .foot_geometry import shoe_vertices
    from .material_region_support import shoe_triangles
    from .native_foot_geometry import validated_native_foot_geometry
    from .support_geometry import (
        _NATIVE_SHOE_SOLE_RING_VERTICES, _native_side_axes_for_coordinates,
    )
    geometry = validated_native_foot_geometry(native_foot_geometry)
    if geometry is None:
        return {'passed': False, 'reason': 'native_foot_geometry_unavailable'}
    points = rig.decode(encoded)
    try:
        axes = _native_side_axes_for_coordinates(
            rig, encoded, {'_nativeFootMaterialTracks': native_foot_tracks})
    except (KeyError, TypeError, ValueError) as error:
        return {'passed': False, 'reason': f'native_side_axes_unavailable:{error}'}
    if not axes:
        return {'passed': False, 'reason': 'native_side_axes_unavailable'}
    triangles = shoe_triangles()
    maximum_anchor = 0.
    maximum_sole = 0.
    maximum_stationarity = 0.
    by_side = {}
    for side, entries in coverage.items():
        track = native_foot_tracks.get(side)
        side_geometry = (geometry.get('sides') or {}).get(side)
        basis = axes.get(side)
        if not isinstance(track, dict) or side_geometry is None or basis is None:
            return {'passed': False, 'reason': f'{side}_native_geometry_unavailable'}
        ankle_i, toe_i = (rig.names.index(f'{side}_ankle'),
                          rig.names.index(f'{side}_foot'))
        try:
            shoes = shoe_vertices(
                points[:, ankle_i], points[:, toe_i], np.asarray(basis, dtype=float),
                None, float(foot_scale), native_geometry=side_geometry)
        except (TypeError, ValueError) as error:
            return {'passed': False, 'reason': f'{side}_shoe_geometry_unavailable:{error}'}
        side_anchor, side_sole, side_stationarity = 0., 0., 0.
        for entry in entries:
            episode = entry['episode']
            frames = np.asarray(entry['frames'], dtype=int)
            stationarity_frames = np.asarray(
                entry.get('stationarityFrames', frames), dtype=int)
            try:
                target_normal = _unit(np.asarray(episode['surfaceNormal'], dtype=float))
                primitive_id = str(episode['primitiveId'])
                material = evaluate_contact_patch(
                    {primitive_id: {'vertices': shoes, 'triangles': triangles}},
                    {'primitiveId': primitive_id,
                     'points': [{'triangleIndex': int(episode['triangleIndex']),
                                 'barycentric': list(episode['barycentric'])}]})[:, 0]
            except (KeyError, TypeError, ValueError) as error:
                return {'passed': False,
                        'reason': f'{side}_native_patch_unavailable:{error}'}
            target = _native_fullsole_target(episode, material, target_normal)
            if target is None:
                return {'passed': False, 'reason': f'{side}_native_target_unavailable'}
            anchor = float(np.max(
                np.linalg.norm(material[frames] - target[frames], axis=1), initial=0.))
            offset = episode.get('planeOffsetMeters')
            if offset is None:
                offset = float(np.asarray(episode['targetWorld'], dtype=float) @ target_normal)
            plane = float(np.max(np.abs(
                shoes[frames][:, _NATIVE_SHOE_SOLE_RING_VERTICES] @ target_normal
                - float(offset)), initial=0.))
            if str(episode.get('mode')) == 'stationary':
                sole_points = shoes[stationarity_frames][:, _NATIVE_SHOE_SOLE_RING_VERTICES]
                stationarity = float(np.max(np.linalg.norm(
                    sole_points - sole_points[:1], axis=-1), initial=0.))
                side_stationarity = max(side_stationarity, stationarity)
            side_anchor = max(side_anchor, anchor)
            side_sole = max(side_sole, plane)
        maximum_anchor = max(maximum_anchor, side_anchor)
        maximum_sole = max(maximum_sole, side_sole)
        maximum_stationarity = max(maximum_stationarity, side_stationarity)
        by_side[side] = {
            'maximumAnchorErrorMeters': side_anchor,
            'maximumSolePlaneErrorMeters': side_sole,
            'maximumSoleMaterialStationarityMeters': side_stationarity,
        }
    return {
        'passed': bool(
            maximum_anchor <= _NATIVE_FULLSOLE_TOLERANCE_METERS
            and maximum_sole <= _NATIVE_FULLSOLE_TOLERANCE_METERS
            and maximum_stationarity <= _NATIVE_FULLSOLE_TOLERANCE_METERS),
        'maximumAnchorErrorMeters': maximum_anchor,
        'maximumSolePlaneErrorMeters': maximum_sole,
        'maximumSoleMaterialStationarityMeters': maximum_stationarity,
        'toleranceMeters': _NATIVE_FULLSOLE_TOLERANCE_METERS,
        'bySide': by_side,
    }


def _material_anchor_positions(rig, coordinates, coverage, geometry, scale, *,
                               frame_indices=None):
    """Evaluate the owned mesh points, never their provisional IK endpoints."""
    from .body_surface_geometry import evaluate_contact_patch
    from .foot_geometry import shoe_vertices
    from .material_region_support import shoe_triangles

    points = rig.decode(coordinates)
    axes = _native_side_axes_for_coordinates(
        rig, coordinates, {}, frame_indices=frame_indices)
    positions = {}
    for side, entries in coverage.items():
        ankle, toe = (rig.names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        vertices = shoe_vertices(
            points[:, ankle], points[:, toe], axes[side], None, scale,
            native_geometry=geometry['sides'][side])
        for index, entry in enumerate(entries):
            episode = entry['episode']
            primitive = episode['primitiveId']
            positions[side, index] = evaluate_contact_patch(
                {primitive: {'vertices': vertices, 'triangles': shoe_triangles()}},
                {'primitiveId': primitive, 'points': [{
                    'triangleIndex': episode['triangleIndex'],
                    'barycentric': episode['barycentric'],
                }]})[:, 0]
    return positions


def _native_material_seed_check(rig, coordinates, coverage, geometry, scale, *,
                                frame_indices=None):
    """A material seed owns its calibrated anchor, not a derived ankle/toe."""
    try:
        positions = _material_anchor_positions(
            rig, coordinates, coverage, geometry, scale, frame_indices=frame_indices)
        errors = [
            np.linalg.norm(positions[side, index][entry['frames']]
                           - np.asarray(entry['episode']['targetWorld']), axis=-1)
            for side, entries in coverage.items()
            for index, entry in enumerate(entries)
        ]
        maximum = max((float(np.max(row, initial=0.)) for row in errors), default=0.)
    except (KeyError, TypeError, ValueError, IndexError) as error:
        return {'passed': False, 'reason': f'material_seed_geometry_unavailable:{error}'}
    return {
        'passed': bool(np.isfinite(maximum)
                       and maximum <= _NATIVE_FULLSOLE_TOLERANCE_METERS),
        'maximumAnchorErrorMeters': maximum,
        'toleranceMeters': _NATIVE_FULLSOLE_TOLERANCE_METERS,
    }


def _solve_material_seed_frame(evaluate, seeds, bounds, *, released_translation_slices=()):
    """Find a feasible bounded pose, not an optimum inside the feasible set.

    An anchored sole can lie exactly on its floor, so the positive interior
    target used by numerical restoration need not be attainable. Retain the
    first actually evaluated feasible pose, including finite-difference probes,
    rather than polishing an already acceptable seed toward that target.
    The emitted whole-track checks remain authoritative.
    """
    class FeasiblePose(Exception):
        def __init__(self, value, margins, coordinates):
            self.result = (float(np.min(margins)), value.copy(), coordinates.copy())

    def checked(value):
        margins, coordinates = evaluate(value)
        if (coordinates is not None and np.isfinite(coordinates).all()
                and np.isfinite(margins).all()
                and np.all(np.abs(value) <= bounds)
                and np.min(margins) >= -1e-8):
            raise FeasiblePose(value, margins, coordinates)
        return margins, coordinates

    best = None
    expansion_attempted = False

    def expand_saturated(value):
        nonlocal expansion_attempted
        if expansion_attempted:
            return None
        expanded = bounds.copy()
        for section in released_translation_slices:
            if np.any(np.abs(value[section]) >= bounds[section] - 1e-6):
                expanded[section] = np.maximum(
                    bounds[section], _RELEASED_FOOT_SEARCH_LIMIT_METERS)
        if not np.any(expanded > bounds):
            return None
        expansion_attempted = True
        return _solve_material_seed_frame(evaluate, [value], expanded)

    try:
        for seed in seeds:
            result = least_squares(
                lambda value: np.minimum(checked(value)[0] - 1e-6, 0.),
                np.clip(seed, -bounds, bounds), bounds=(-bounds, bounds),
                max_nfev=100, diff_step=1e-5, ftol=1e-10, xtol=1e-10, gtol=1e-10)
            trial_margins, trial_q = checked(result.x)
            if trial_q is not None and np.min(trial_margins) < -1e-8:
                # Restore a saturated numerical box before spending two more
                # optimizer passes polishing its infeasible boundary.
                expanded_result = expand_saturated(result.x)
                if expanded_result is not None:
                    if expanded_result[0] >= -1e-8:
                        return expanded_result
                    if best is None or expanded_result[0] > best[0]:
                        best = expanded_result
                polished = minimize(
                    lambda value: float(np.sum((value / bounds) ** 2)) * 1e-4,
                    result.x, method='SLSQP', bounds=list(zip(-bounds, bounds)),
                    constraints=[{'type': 'ineq',
                                  'fun': lambda value: checked(value)[0] - 1e-6}],
                    options={'maxiter': 100, 'ftol': 1e-10})
                if np.min(checked(polished.x)[0]) > np.min(checked(result.x)[0]):
                    result = polished
                if np.min(checked(result.x)[0]) < -1e-8:
                    restored = least_squares(
                        lambda value: np.minimum(checked(value)[0] - 1e-6, 0.),
                        np.clip(result.x, -bounds, bounds), bounds=(-bounds, bounds),
                        max_nfev=100, diff_step=1e-7,
                        ftol=1e-12, xtol=1e-12, gtol=1e-12)
                    if np.min(checked(restored.x)[0]) > np.min(checked(result.x)[0]):
                        result = restored
            margins, coordinates = checked(result.x)
            score = float(np.min(margins))
            if best is None or score > best[0]:
                best = (score, result.x.copy(), coordinates)
    except FeasiblePose as feasible:
        return feasible.result
    if best is not None and best[0] < -1e-8:
        restored = expand_saturated(best[1])
        if restored is not None and restored[0] > best[0]:
            return restored
    return best


def _material_seed_constraint_diagnostics(specs, margins, heights):
    """Name feasibility rows without treating source priors as measurements.

    The source-relative angle envelopes are acceptance policies, not measured
    uncertainty intervals or independent anatomical limits. Floor/contact rows
    are geometric requirements. Numerical search boxes are reported separately.
    """
    rows = []
    for spec in specs:
        rows.extend((f"{spec['side']}_knee_source_envelope",
                     f"{spec['side']}_ankle_source_envelope"))
    rows.extend(f"{spec['side']}_hinge_source_direction" for spec in specs)
    floor_start = len(rows)
    rows.extend(("left_native_shoe_floor", "right_native_shoe_floor"))
    for spec in specs:
        rows.extend((f"{spec['side']}_foot_source_heading",
                     f"{spec['side']}_foot_source_pitch"))
    contact_start = len(rows)
    rows.append("required_joint_pin")
    rows.extend(f"ankle_height_episode_{index}" for index in range(len(heights)))
    if len(rows) != len(margins):
        raise ValueError("material seed diagnostic rows do not match feasibility margins")
    result = []
    for index, (name, value) in enumerate(zip(rows, margins)):
        geometric = floor_start <= index < floor_start + 2 or index >= contact_start
        result.append({
            "constraint": name,
            "kind": "geometric_requirement" if geometric else "source_reference_policy",
            "margin": float(value * .1 if geometric else value),
            "unit": "meters" if geometric else "radians",
        })
    return result


def _temporal_playback_floor_margins(rig, coordinates, frame, *, project, tracks,
                                     geometry, scale, floor_y, cyclic):
    """Measure a proposal through the actual projection and playback owners.

    A changed key affects four Hermite intervals (including their tangents).
    Keep the complete clock/material binding, sampling only that neighborhood;
    slicing the rig would change both the interpolation and contact ownership.
    """
    from .controlled_motion import _sampling_payload
    from .contact_interpolation import ContactFootIKUnreachable, refresh_contact_foot_tracks
    from .foot_geometry import shoe_vertices
    from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS, sample_rig

    projected = project(coordinates)
    axes = _native_side_axes_for_coordinates(
        rig, projected, {'_nativeFootMaterialTracks': tracks})
    refreshed = refresh_contact_foot_tracks(
        rig, rig.decode(projected), tracks, side_axes=axes)
    count = len(coordinates)
    intervals = (np.atleast_1d(frame)[:, None] + np.arange(-2, 2)).ravel()
    intervals = (np.unique(intervals % count) if cyclic else
                 intervals[(intervals >= 0) & (intervals < count - 1)])
    cursors = np.unique((intervals[:, None] + np.arange(5) / 4.).ravel())
    if cyclic:
        cursors = np.unique(cursors % count)
    payload = _sampling_payload(rig, projected)
    payload.update(contactFootTracks=refreshed,
                   _nativeFootGeometryForSampling=geometry,
                   _nativeFootScaleForSampling=scale)
    try:
        sampled, sampled_axes = sample_rig(
            payload, cursors, wrap=cyclic, return_side_axes=True)
    except ContactFootIKUnreachable:
        return np.full(2 * len(cursors), -1.)
    margins = []
    for side in ('left', 'right'):
        ankle, foot = (rig.names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        surface = shoe_vertices(
            sampled[:, ankle], sampled[:, foot], sampled_axes[side], None, scale,
            native_geometry=geometry['sides'][side])
        margins.extend((surface[:, :, 1].min(axis=1) - floor_y
                        + PLAYBACK_FLOOR_LIMIT_METERS) / .1)
    return np.asarray(margins)


def _coupled_temporal_root_seed(nodes, encoded, *, cyclic, deadline,
                                playback_margins=None):
    """Improve temporal root motion without leaving the material pose manifold.

    Each block contains root and foot variables together. A root-only filtered
    track is not a feasible pose: rotating an anchored shoe changes the ankle
    and hence the admissible hip position. Keep the first feasible track as a
    fidelity reference and accept only feasible, objective-decreasing blocks.
    """
    count = len(encoded)
    if len(nodes) != count or count < 3:
        return encoded, {'applied': False, 'reason': 'incomplete_temporal_window'}
    roots = encoded[:, :3].copy()
    initial_roots = roots.copy()
    initial_values = [node['value'].copy() for node in nodes]
    d2 = np.zeros((count if cyclic else count - 2, count))
    for row in range(len(d2)):
        center = row if cyclic else row + 1
        d2[row, (center - 1) % count] = 1.
        d2[row, center] = -2.
        d2[row, (center + 1) % count] = 1.
    before = float(np.sum((d2 @ roots) ** 2))
    accepted = 0
    result = encoded.copy()
    attempts = []

    def report(reason=None):
        return {'applied': bool(accepted), 'acceptedBlocks': accepted,
                'initialRootCurvature': before,
                'finalRootCurvature': float(np.sum((d2 @ roots) ** 2)),
                'playbackConstrained': playback_margins is not None,
                'attempts': attempts, **({'reason': reason} if reason else {})}

    # Two bounded Gauss-Seidel sweeps couple neighboring poses without a dense
    # whole-clip numerical Jacobian. Every block retains all original constraints.
    for _ in range(2):
        # Spend a bounded budget on the largest defects, not always the prefix.
        curvature_energy = np.sum((d2 @ roots) ** 2, axis=1)
        priority = np.abs(d2).T @ curvature_energy
        order = np.argsort(-priority, kind='stable')
        for frame in order:
            if monotonic() >= deadline:
                return result, report('temporal_deadline')
            # A transition can already be floor-infeasible before the later
            # free-foot repair. One key alone cannot fix its neighboring
            # tangent while retaining its material anchor. Solve those keys
            # together rather than repeatedly rejecting the same block.
            block = np.array([frame])
            if (playback_margins is not None
                    and np.min(playback_margins(result, block)) < 0.):
                block = np.arange(frame - 1, frame + 2)
                block = (np.unique(block % count) if cyclic else
                         block[(block >= 0) & (block < count)])
            sizes = [len(nodes[index]['value']) for index in block]
            edges = np.r_[0, np.cumsum(sizes)]
            value = np.concatenate([nodes[index]['value'] for index in block])
            bounds = np.concatenate([nodes[index]['bounds'] for index in block])
            rows = np.flatnonzero(np.any(d2[:, block], axis=1))
            coefficients = d2[np.ix_(rows, block)]
            neighbor = d2[rows] @ roots - coefficients @ roots[block]
            cache = {}
            key_margin_counts = {}

            def state(x):
                if monotonic() >= deadline:
                    raise TimeoutError('coupled temporal seed exceeded deadline')
                key = tuple(x)
                if key not in cache:
                    evaluated = [nodes[index]['evaluate'](x[start:end])
                                 for index, start, end in zip(block, edges[:-1], edges[1:])]
                    margins = np.concatenate([entry[0] for entry in evaluated])
                    key_margin_counts[key] = len(margins)
                    q = (np.concatenate([entry[1] for entry in evaluated])
                         if all(entry[1] is not None for entry in evaluated) else None)
                    if playback_margins is not None:
                        # Always retain a fixed constraint dimension, including
                        # outside the key-pose construction domain.
                        trial = result.copy()
                        if q is not None:
                            trial[block] = q
                        dense = playback_margins(trial, block)
                        margins = np.r_[margins, dense if q is not None else
                                        np.full_like(dense, -1.)]
                    cache[key] = margins, q
                return cache[key]

            def objective(x):
                _, q = state(x)
                if q is None:
                    return 1e12
                curvature = neighbor + coefficients @ q[:, :3]
                fidelity = (q[:, :3] - initial_roots[block]) / .02
                material_change = np.concatenate([
                    (x[start + 3:end] - initial_values[index][3:]) / .35
                    for index, start, end in zip(block, edges[:-1], edges[1:])])
                return float(8. * np.sum((curvature / .02) ** 2)
                             + np.sum(fidelity ** 2) + material_change @ material_change)

            try:
                old_cost = objective(value)
                proposal = minimize(
                    objective, value, method='SLSQP', bounds=list(zip(-bounds, bounds)),
                    constraints=[{'type': 'ineq', 'fun': lambda x: state(x)[0]}],
                    options={'maxiter': 12, 'ftol': 1e-8, 'disp': False})
                margins, q = state(proposal.x)
                admissible = (q is not None and np.isfinite(q).all()
                        and np.isfinite(margins).all() and np.min(margins) >= -1e-8
                        and np.all(np.abs(proposal.x) <= bounds)
                        and objective(proposal.x) < old_cost - 1e-9)
                split = key_margin_counts[tuple(proposal.x)]
                attempts.append({
                    'frames': block.tolist(), 'accepted': bool(admissible),
                    'solverMessage': str(proposal.message),
                    'iterations': int(proposal.nit),
                    'minimumKeyMargin': float(np.min(margins[:split])),
                    'minimumPlaybackMarginMeters': (
                        float(np.min(margins[split:]) * .1)
                        if playback_margins is not None else None),
                })
                if admissible:
                    for index, start, end in zip(block, edges[:-1], edges[1:]):
                        nodes[index]['value'] = proposal.x[start:end].copy()
                    result[block] = q
                    roots[block] = q[:, :3]
                    accepted += 1
            except TimeoutError:
                return result, report('temporal_deadline')
    return result, report()


def _paired_material_seed(problem, initial, bounds):
    """Propose a common placement for a stationary toe split by a tracking gap.

    Only the initial tangential offsets change. The two measured intervals stay
    independent solver variables, and no contact is added between them.
    """
    from .support_geometry import TOLERANCE_METERS

    if (not (problem.observations or {}).get('mirroredLegs')
            or not problem.bench_pads or problem.pins.any()
            or problem.observations.get('inferredGeometryIntent')):
        return initial
    sides = ('left', 'right')
    if any(len(problem.tracks.get(s, {}).get('active', ())) != problem.count for s in sides):
        return initial
    full = [s for s in sides if np.all(problem.tracks[s]['active'])]
    if len(full) != 1:
        return initial
    other = full[0]
    side = next(s for s in sides if s != other)
    episodes = problem.tracks[side]['episodes']
    if len(episodes) < 2 or not problem.admission_context:
        return initial
    first = episodes[0]
    if any(e.get('worldXyzObserved') is not False or e.get('mode') != 'stationary'
           or e.get('regionRole') != 'forefoot'
           or not str(e.get('anchorId', '')).startswith('inferred-')
           or any(e.get(key) != first.get(key) for key in (
               'primitiveId', 'triangleIndex', 'barycentric', 'surfaceNormal', 'planeOffsetMeters'))
           or not np.allclose(e['materialOffsetLocalMeters'], first['materialOffsetLocalMeters'],
                              atol=1e-8, rtol=0.) for e in episodes):
        return initial
    # A stable reconstructed pose alone cannot prove the same placement.
    # The independent scene-registered toe observations bracketing each gap
    # must agree within their measured image uncertainty.
    samples = {}
    for region in problem.observations.get('regions') or ():
        if (region.get('side') != side or region.get('regionRole') != 'forefoot'
                or region.get('reference') != 'registered_scene'):
            continue
        for frame, point, radius in zip(region['cursors'], region['positionsPixels'],
                                        region['uncertaintyRadiusPixels'], strict=True):
            samples.setdefault(frame, []).append((np.asarray(point), radius))
    reference = problem.admission_context['reference']
    for prior, following in zip(episodes, episodes[1:]):
        gap = slice(prior['endFrame'], following['startFrame'] + 1)
        before, after = samples.get(gap.start), samples.get(gap.stop - 1)
        if (gap.stop <= gap.start + 1 or not before or not after
                or any(not np.linalg.norm(a - b) <= ra + rb
                       for a, ra in before for b, rb in after)):
            return initial
        for joint in ('ankle', 'foot'):
            a, b = [problem.rig.names.index(s + '_' + joint) for s in (side, other)]
            separation = reference[gap, a] - reference[gap, b]
            if not np.linalg.norm(np.ptp(separation, axis=0)) <= TOLERANCE_METERS:
                return initial
    positions = np.asarray([e['targetWorld'] for e in episodes], dtype=float)
    center = positions.mean(axis=0)
    proposal = initial.copy()
    changes = proposal[problem.pose_size:problem.anchor_end].reshape(-1, 2)
    for index, ((owner, _), rows) in enumerate(problem.anchor_groups):
        if owner == side:
            changes[index] = problem.anchor_bases[index].T @ (center - positions[rows[0]])
    return proposal if np.all(np.abs(proposal) <= bounds) else initial


def _coupled_material_seed(rig, baseline, specs, coverage, pins, targets, *,
                           geometry, scale, floor_y, deadline, project,
                           projection_pins=None, trajectory_input_key=None,
                           root_prefix=(), ankle_height_episodes=None,
                           projection_tracks=None, cyclic=False, playback_tracks=None,
                           region_observations=None, fps=30., seed_coordinates=None,
                           fullsole_orientations=None, capture_admission=None):
    from .coupled_trajectory_initialization import solve_coupled_trajectory

    if playback_tracks is None:
        return None, None, {
            'feasible': False, 'reason': 'production_playback_tracks_required',
            'status': 'bounded_solver_failure', 'infeasibilityProven': False}
    return solve_coupled_trajectory(
        rig, baseline, specs, pins, targets, project=project, tracks=playback_tracks,
        projection_inputs=(trajectory_input_key, projection_tracks, projection_pins),
        geometry=geometry, scale=scale, floor_y=floor_y, cyclic=cyclic,
        deadline=deadline, height_episodes=ankle_height_episodes,
        region_observations=region_observations, fps=fps,
        seed_coordinates=seed_coordinates,
        fullsole_orientations=fullsole_orientations, capture_admission=capture_admission)


def _per_key_material_seed(rig, baseline, specs, coverage, pins, targets, *,
                           geometry, scale, floor_y, deadline, project,
                           root_prefix=(), ankle_height_episodes=None,
                           projection_tracks=None, cyclic=False, playback_tracks=None):
    """Historical per-key diagnostic, no longer a production initializer.

    Endpoint owners are immutable. Material owners rotate about their actual
    barycentric shoe point; released feet may translate within a small search
    box. These are search bounds, not relaxed acceptance tolerances.
    """
    from .contact_heel_repair import _encode_targets
    from .foot_geometry import shoe_vertices
    from .anatomical_repair import repair_residuals

    points = rig.decode(baseline)
    height_episodes = _resolve_ankle_height_episodes(ankle_height_episodes, points)
    world = rig.global_rotations(baseline)
    # At fixed integer frames, native material calibration and shoe shape are
    # immutable. Sample the production geometry once, then transport its local
    # vertices with the current FK foot rotation. This avoids resampling the
    # entire reference curve and rebuilding the cage on every derivative probe.
    # Keep the original consumer for rigs without an immutable material binding.
    local_shoes = {}
    if getattr(rig, 'material_frames', None) is not None:
        axes = _native_side_axes_for_coordinates(
            rig, baseline, {}, frame_indices=np.arange(len(points)))
        for side in ('left', 'right'):
            ankle, toe = (rig.names.index(f'{side}_{part}')
                          for part in ('ankle', 'foot'))
            vertices = shoe_vertices(
                points[:, ankle], points[:, toe], axes[side], None, scale,
                native_geometry=geometry['sides'][side])
            local_shoes[side] = np.einsum(
                'fji,fvj->fvi', world[toe], vertices - points[:, ankle, None, :])
    materials = _material_anchor_positions(rig, baseline, coverage, geometry, scale)
    # Plane-only episodes still own a material point. If they are omitted from
    # the coupled variables, the final shin-orbit projector can destroy a
    # floor-feasible seed. Keep their inferred material identity fixed across
    # the episode, but do not manufacture a stationary world anchor: each
    # frame retains its source tangent position on the observed plane.
    plane_coverage = {}
    for side, entries in _native_plane_projection_targets(
            rig.names, points, projection_tracks,
            {'rig': rig, 'coordinates': baseline}).items():
        ankle, toe = (rig.names.index(f'{side}_{part}')
                      for part in ('ankle', 'foot'))
        for entry in entries:
            rows = np.asarray(entry['rows'], dtype=int)
            # Observed endpoint pins retain their existing placement owner.
            rows = rows[~pins[rows, ankle] & ~pins[rows, toe]]
            if len(rows):
                plane_coverage.setdefault(side, []).append(
                    {'episode': entry['episode'], 'frames': rows})
    plane_materials = _material_anchor_positions(
        rig, baseline, plane_coverage, geometry, scale)
    names, _, reference, *_ = specs[0]['sourceHingeContext']
    body_axes = body_orientation_axes(points, names)
    basis = frame_basis(body_axes[:, 1], body_axes[:, 0])
    moving = sorted({joint for spec in specs for joint in spec['indices'][1:]})
    altered = deepcopy(specs)
    for spec in altered:
        spec.pop('projectEmittedPoints', None)
    # A source envelope is an acceptance constraint, not a geometric singularity.
    # Keep constructing the exact two-bone pose across that boundary so shoe
    # clearance retains its gradient. Strict margins from ``altered`` below
    # still reject every out-of-envelope pose; reach-annulus failure stays fatal.
    construction_specs = [
        {**spec, 'kneeLower': np.zeros(len(points)),
         'kneeUpper': np.full(len(points), np.pi)}
        for spec in altered
    ]
    encoded = baseline.copy()
    offsets = np.zeros((len(points), 3))
    previous = None
    previous_variables = None
    evaluations = 0
    frame_reports = []
    temporal_nodes = []
    for frame in range(len(points)):
        frame_started = monotonic()
        frame_evaluations = evaluations
        heights = [episode for episode in height_episodes
                   if episode['startFrame'] <= frame <= episode['endFrame']]
        owners = {}
        for side, entries in coverage.items():
            for index, entry in enumerate(entries):
                if frame in entry['frames']:
                    owners[side] = (entry, materials[side, index][frame])
        for side, entries in plane_coverage.items():
            if side in owners:
                continue
            for index, entry in enumerate(entries):
                if frame in entry['frames']:
                    owners[side] = (entry, plane_materials[side, index][frame])
        variables = []
        for spec in altered:
            side = spec['side']
            _, _, ankle, toe = spec['indices']
            if side in owners:
                variables.append((spec, 'rotation', .35))
            elif (not pins[frame, ankle] and not pins[frame, toe]
                  and not spec['activeContact'][frame]
                  and not spec['ankleHeightEpisodeMask'][frame]):
                variables.append((spec, 'translation', .04))
        bounds = np.r_[np.full(3, _ROOT_LIMIT_METERS),
                       *[np.full(3, bound) for _, _, bound in variables]]
        variable_keys = tuple((spec['side'], kind) for spec, kind, _ in variables)
        continuation = previous is not None and previous_variables == variable_keys
        if continuation:
            for index, (_, kind, _) in enumerate(variables):
                section = slice(3 + 3 * index, 6 + 3 * index)
                if kind == 'translation' and np.any(
                        np.abs(previous[section]) > bounds[section]):
                    # Preserve a previously accepted search-box expansion.
                    # Never carry a rotation into a translation slot (or a
                    # different side) merely because the vector sizes match.
                    bounds[section] = _RELEASED_FOOT_SEARCH_LIMIT_METERS
        original_targets = {spec['side']: (
            spec['targetAnkle'][frame].copy(), spec['targetToe'][frame].copy())
            for spec in altered}

        def evaluate(value, frame=frame, variables=variables, owners=owners,
                     original_targets=original_targets, heights=heights):
            nonlocal evaluations
            if monotonic() >= deadline:
                raise TimeoutError(
                    f'coupled material seed exceeded deadline at frame {frame}; '
                    f'{evaluations} geometry evaluations')
            evaluations += 1
            orientations = {}
            for index, (spec, kind, _) in enumerate(variables):
                side = spec['side']
                _, _, ankle, toe = spec['indices']
                change = value[3 + 3 * index:6 + 3 * index]
                if kind == 'rotation':
                    entry, material = owners[side]
                    rotation = Rotation.from_rotvec(change).as_matrix()
                    episode = entry['episode']
                    if 'targetWorld' in episode:
                        target = np.asarray(episode['targetWorld'])
                    else:
                        normal = np.asarray(episode['surfaceNormal'], dtype=float)
                        target = material + (
                            float(episode['planeOffsetMeters']) - material @ normal) * normal
                    spec['targetAnkle'][frame] = (
                        target - rotation @ (material - points[frame, ankle]))
                    spec['targetToe'][frame] = (
                        spec['targetAnkle'][frame]
                        + rotation @ (points[frame, toe] - points[frame, ankle]))
                    orientations[side] = {
                        'frames': np.array([0]),
                        'worldRotations': (rotation @ world[toe][frame])[None],
                    }
                else:
                    old_ankle, old_toe = original_targets[side]
                    spec['targetAnkle'][frame] = old_ankle + change
                    spec['targetToe'][frame] = old_toe + change
            margins, knees = _frame_state(altered, frame, value[:3])
            if knees is None:
                construction_margins, knees = _frame_state(
                    construction_specs, frame, value[:3])
                if knees is not None:
                    margins[2 * len(specs):] = construction_margins[2 * len(specs):]
            # Keep residual dimensions fixed even outside the reach annulus.
            extra_count = 2 + len(specs) * 2 + 1 + len(heights)
            extra = np.full(extra_count, -1.)
            if knees is None:
                return np.r_[margins, extra], None
            target = points[frame:frame + 1].copy() + value[:3]
            for spec, knee in zip(altered, knees):
                _, ki, ai, ti = spec['indices']
                if not spec['activePoseTarget'][frame]:
                    continue
                target[0, ki] = knee
                target[0, ai] = spec['targetAnkle'][frame] + _follow_translation(
                    spec, 'ankleFollowsRoot', frame, value[:3])
                target[0, ti] = spec['targetToe'][frame] + _follow_translation(
                    spec, 'toeFollowsRoot', frame, value[:3])
            q = baseline[frame:frame + 1].copy()
            q[:, :3] += value[:3]
            q = _encode_targets(rig, q, target, moving)
            if q is None:
                return np.r_[margins, extra], None
            q = _encode_foot_world_orientations(rig, q, orientations)
            decoded = rig.decode(q)
            if local_shoes:
                current_world = rig.global_rotations(q)
            else:
                axes = _native_side_axes_for_coordinates(
                    rig, q, {}, frame_indices=np.array([frame]))
            extra = []
            for side in ('left', 'right'):
                ai, ti = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
                if local_shoes:
                    shoe = decoded[:, ai, None, :] + np.einsum(
                        'fij,vj->fvi', current_world[ti], local_shoes[side][frame])
                else:
                    shoe = shoe_vertices(decoded[:, ai], decoded[:, ti], axes[side],
                                         None, scale, native_geometry=geometry['sides'][side])
                extra.append((float(shoe[:, :, 1].min()) - floor_y) / .1)
            for spec in altered:
                ai, ti = spec['indices'][2:]
                pose = _foot_pose_report(
                    basis[frame].T @ (reference[frame, ti] - reference[frame, ai]),
                    basis[frame].T @ (decoded[0, ti] - decoded[0, ai]))
                allowed = next(float(row[4]) for row in ARTICULATIONS
                               if row[0] == spec['side'] + '_ankle')
                extra.extend(np.deg2rad(allowed - np.abs([
                    pose['headingDeltaDegrees'], pose['pitchDeltaDegrees']])))
            pin_error = np.max(np.linalg.norm(
                (decoded[0] - targets[frame])[pins[frame]], axis=-1), initial=0.)
            extra.append((1e-5 - pin_error) / .1)
            extra.extend((1e-5 - abs(
                decoded[0, episode['jointIndex'], 1] - episode['heightMeters'])) / .1
                for episode in heights)
            return np.r_[margins, extra], q

        seeds = [np.zeros(len(bounds))]
        seeds[0][:3] = np.clip(specs[0]['rootSeed'][frame], -bounds[:3], bounds[:3])
        if frame < len(root_prefix):
            root_seed = np.zeros(len(bounds))
            root_seed[:3] = root_prefix[frame]
            seeds.insert(0, root_seed)
        if continuation:
            seeds.insert(0, previous.copy())
        best = _solve_material_seed_frame(
            evaluate, seeds, bounds,
            released_translation_slices=tuple(
                slice(3 + 3 * index, 6 + 3 * index)
                for index, (_, kind, _) in enumerate(variables)
                if kind == 'translation'))
        frame_reports.append({
            'frame': frame, 'seconds': monotonic() - frame_started,
            'evaluations': evaluations - frame_evaluations,
            'minimumScaledMargin': best[0],
        })
        if best[2] is None or best[0] < -1e-8:
            failed_margins = evaluate(best[1])[0]
            floor_start = 3 * len(specs)
            return None, None, {
                'feasible': False, 'reason': 'coupled_material_seed_not_feasible',
                'frame': frame, 'minimumScaledMargin': best[0],
                'constraintMargins': failed_margins.tolist(),
                'constraintDiagnostics': _material_seed_constraint_diagnostics(
                    specs, failed_margins, heights),
                'numericalSearchPolicy': {
                    'rootLimitMeters': _ROOT_LIMIT_METERS,
                    'initialVariableBounds': bounds.tolist(),
                    'releasedTranslationExpansionLimitMeters':
                        _RELEASED_FOOT_SEARCH_LIMIT_METERS,
                    'note': 'Search bounds are not anatomical limits or measured uncertainty.',
                },
                'soleClearanceMetersBySide': {
                    side: float(failed_margins[floor_start + index] * .1)
                    for index, side in enumerate(('left', 'right'))
                } if best[2] is not None else None,
                'searchCoordinates': best[1].tolist(),
                'evaluations': evaluations,
                'frames': frame_reports,
            }
        previous = best[1]
        previous_variables = variable_keys
        offsets[frame] = previous[:3]
        encoded[frame] = best[2][0]
        temporal_nodes.append({
            'frame': frame, 'evaluate': evaluate, 'value': previous.copy(),
            'bounds': np.maximum(bounds, np.abs(previous)),
        })
    encoded, temporal_report = _coupled_temporal_root_seed(
        temporal_nodes, encoded, cyclic=cyclic,
        deadline=min(deadline - 5., monotonic() + 60.),
        playback_margins=(lambda value, frame: _temporal_playback_floor_margins(
            rig, value, frame, project=project, tracks=playback_tracks,
            geometry=geometry, scale=scale, floor_y=floor_y, cyclic=cyclic))
        if playback_tracks is not None else None)
    for node in temporal_nodes:
        offsets[node['frame']] = node['value'][:3]
    # Apply the real downstream owners, then validate the resulting artifact.
    encoded = project(encoded)
    actual = rig.decode(encoded)
    anatomy, _ = repair_residuals(actual, names, reference=reference)
    material_check = _native_material_seed_check(
        rig, encoded, coverage, geometry, scale)
    if not material_check['passed'] or np.max(anatomy, initial=0.) > 1e-8:
        return None, None, {
            'feasible': False, 'reason': 'coupled_material_seed_emitted_postcheck',
            'material': material_check,
            'maximumAnatomyResidual': float(np.max(anatomy, initial=0.)),
            'evaluations': evaluations, 'frames': frame_reports,
        }
    return encoded, offsets, {
        'feasible': True, 'materialOwnedCoupledSeed': True,
        'temporalRootInitialization': temporal_report,
        'evaluations': evaluations,
        'frames': frame_reports,
        'maxAbsCorrectionXYZMeters': np.max(np.abs(offsets), axis=0).tolist(),
    }


def _inferred_support_stance_clearance(rig, encoded, coverage, native_geometry,
                                       floor_y, native_foot_tracks):
    """Measured native sole clearance on every inferred stance run.

    Runs come from the full-sole episodes built from source stance evidence,
    never from the fit pin mask, so an empty solver-pin set cannot be mistaken
    for proof of grounding. Each run reports its own coverage and the rendered
    calibrated-shoe sole-ring clearance against the support plane. The foot
    scale is recomputed from the decoded final pose so this measurement matches
    the renderer instead of inheriting an earlier stage's scale.
    """
    if (not isinstance(coverage, dict) or not coverage or floor_y is None
            or not isinstance(native_foot_tracks, dict)):
        return None
    from .foot_geometry import foot_scale_from_pose, shoe_vertices
    from .native_foot_geometry import validated_native_foot_geometry
    from .support_geometry import (_NATIVE_SHOE_SOLE_RING_VERTICES,
                                   _native_side_axes_for_coordinates)
    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None:
        return None
    points = rig.decode(encoded)
    try:
        axes = _native_side_axes_for_coordinates(
            rig, encoded, {'_nativeFootMaterialTracks': native_foot_tracks})
        foot_scale = float(foot_scale_from_pose(points[0], rig.names))
    except (KeyError, TypeError, ValueError):
        return None
    if not axes:
        return None
    report = {}
    for side, entries in coverage.items():
        if side not in axes or side not in (geometry.get('sides') or {}):
            continue
        runs = []
        for entry in entries:
            frames = sorted({int(frame) for frame in
                             np.asarray(entry.get('frames', ()), dtype=int)})
            if not frames:
                continue
            ankle_i, toe_i = rig.names.index(f'{side}_ankle'), rig.names.index(f'{side}_foot')
            shoes = np.asarray([shoe_vertices(
                points[frame, ankle_i], points[frame, toe_i],
                np.asarray(axes[side][frame], dtype=float), None, foot_scale,
                native_geometry=geometry['sides'][side]) for frame in frames], dtype=float)
            lowest = (shoes[:, list(_NATIVE_SHOE_SOLE_RING_VERTICES), 1].min(axis=1)
                      - float(floor_y))
            gaps = np.diff(np.asarray(frames)) - 1
            runs.append({
                'frames': [int(frames[0]), int(frames[-1])],
                'coveredFrameCount': int(len(frames)),
                'maximumUncoveredGapFrames': int(max(gaps, default=0)),
                'minimumClearanceMeters': float(np.min(lowest)),
                'maximumPenetrationMeters': float(max(0., -np.min(lowest))),
                'maximumFloatMeters': float(max(0., np.max(lowest))),
            })
        if runs:
            report[side] = {
                'source': 'inferred_full_sole_episode_runs_from_source_stance_evidence',
                'runs': runs,
                'fromFitPins': False,
            }
    return report or None


def _native_playback_sole_clearance(rig, encoded, native_foot_tracks, native_foot_geometry,
                                    foot_scale, floor_y, rest_pitch_radians, cyclic,
                                    subdivisions=4, query_cursors=None):
    """Signed rendered sole clearance at the contact-corrected playback clocks."""
    from .controlled_motion import _sampling_payload
    from .foot_geometry import foot_scale_from_pose, shoe_vertices
    from .native_foot_geometry import validated_native_foot_geometry
    from .rig_playback import sample_rig

    geometry = validated_native_foot_geometry(native_foot_geometry)
    if geometry is None:
        return None
    count = len(encoded)
    cursors = np.arange(
        count * subdivisions if cyclic else (count - 1) * subdivisions + 1,
        dtype=float) / float(subdivisions)
    if query_cursors is not None:
        cursors = np.asarray(query_cursors, dtype=float)
    points = rig.decode(encoded)
    scale = (float(foot_scale) if foot_scale is not None
             else float(foot_scale_from_pose(points[0], rig.names)))
    payload = _sampling_payload(rig, encoded)
    payload['contactFootTracks'] = native_foot_tracks
    payload['_nativeFootGeometryForSampling'] = geometry
    payload['_nativeFootScaleForSampling'] = scale
    try:
        sampled, axes = sample_rig(
            payload, cursors, wrap=cyclic, return_side_axes=True)
    except (KeyError, TypeError, ValueError, IndexError):
        # A seed-only fixture may omit playback cache fields; it then has no
        # rendered contact path to clear, so this optional correction abstains.
        return None
    if not isinstance(axes, dict):
        return None
    pitches = rest_pitch_radians or {}
    clearance = {}
    for side in ('left', 'right'):
        side_geometry = (geometry.get('sides') or {}).get(side)
        side_axis = axes.get(side)
        if side_geometry is None or side_axis is None:
            continue
        ankle_i, foot_i = (rig.names.index(f'{side}_ankle'),
                           rig.names.index(f'{side}_foot'))
        surface = shoe_vertices(
            sampled[:, ankle_i], sampled[:, foot_i], np.asarray(side_axis, dtype=float),
            (float(pitches[side]) if side in pitches else None), scale,
            native_geometry=side_geometry)
        # The floor gate (``validate_material_shoes``) measures penetration over
        # every rendered shoe vertex, not just the six mid-sole samples. Using a
        # narrower set here under-lifted pitched free feet and then reported a
        # clearance the gate never accepted.
        clearance[side] = surface[:, :, 1].min(axis=1) - float(floor_y)
    return cursors, clearance


def _final_native_floor_report(rig, encoded, tracks, geometry, foot_scale,
                               floor_y, rest_pitches, cyclic, observed_ground, pins):
    """Measure readiness only after the emitted pose and tracks are final."""
    from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS

    measured = (_native_playback_sole_clearance(
        rig, encoded, tracks, geometry, foot_scale, floor_y, rest_pitches, cyclic,
        32)
        if isinstance(tracks, dict) else None)
    if measured is None:
        return {
            'required': True, 'passed': False, 'sampleCount': 0,
            'bySideMeters': {}, 'needsPlaybackFloorRefinement': True,
            'playbackSamplingFallback': 'final_native_playback_unavailable',
            'sampling': 'final_emitted_pose_and_tracks',
        }
    cursors, clearance = measured
    count = len(encoded)
    first = np.floor(cursors).astype(int) % count
    last = np.ceil(cursors).astype(int) % count
    key_samples = np.flatnonzero(cursors == np.floor(cursors))
    violations, plane_errors, pinned_clearance = {}, {}, {}
    for side, values in clearance.items():
        ankle, toe = (rig.names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        active = observed_ground[first, toe] & observed_ground[last, toe]
        owned = (pins[:, ankle] | pins[:, toe])[first[key_samples]]
        violations[side] = max(0., -float(np.min(values)))
        plane_errors[side] = float(np.max(np.abs(values[active]), initial=0.))
        pinned_clearance[side] = float(np.max(values[key_samples][owned], initial=0.))
    maximum_penetration = max(violations.values(), default=0.)
    maximum_plane_error = max(plane_errors.values(), default=0.)
    maximum_pinned_clearance = max(pinned_clearance.values(), default=0.)
    finite = bool(clearance) and all(np.isfinite(v).all() for v in clearance.values())
    passed = finite and max(
        maximum_penetration, maximum_plane_error, maximum_pinned_clearance
    ) <= PLAYBACK_FLOOR_LIMIT_METERS
    return {
        'required': True, 'evaluatedSides': list(clearance),
        'sampleCount': int(len(cursors)),
        'maximumSurfacePenetrationMeters': maximum_penetration,
        'limitMeters': PLAYBACK_FLOOR_LIMIT_METERS,
        'bySideMeters': violations,
        'observedSolePlaneErrorBySideMeters': plane_errors,
        'maximumObservedSolePlaneErrorMeters': maximum_plane_error,
        'bySidePinnedSoleClearanceMeters': pinned_clearance,
        'maximumPinnedSoleClearanceMeters': maximum_pinned_clearance,
        'passed': bool(passed), 'needsPlaybackFloorRefinement': not passed,
        'playbackSamplingFallback': None,
        'sampling': 'final_emitted_pose_and_tracks',
    }


def _final_playback_floor_correction(rig, encoded, tracks, geometry, foot_scale,
                                     floor_y, rest_pitches, cyclic, observed_ground,
                                     pins, *, deadline=None, articulation_reference=None,
                                     source_basis=None):
    """Repair a finalization residual without changing any contact owner.

    Anchor alignment changes the interpolation neighborhood even on the opposite
    free foot. Repair that final playback, not the earlier pre-alignment pose.
    Free endpoints permit two-link lift and foot pitch. Inferred stationary
    endpoints permit only a rotation about the ankle-to-material-anchor axis:
    this leaves the ankle and material anchor fixed. Observed contact endpoints
    are not optimization variables. Every proposal uses refreshed playback.
    """
    from .controlled_motion import _refresh_native_foot_contact_tracks
    from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS
    from .support_geometry import _native_side_axes_for_coordinates
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation

    before = _final_native_floor_report(
        rig, encoded, tracks, geometry, foot_scale, floor_y, rest_pitches,
        cyclic, observed_ground, pins)
    if before['passed'] or not isinstance(tracks, dict):
        return encoded, tracks, {'applied': False, 'before': before, 'after': before}
    measured = _native_playback_sole_clearance(
        rig, encoded, tracks, geometry, foot_scale, floor_y, rest_pitches,
        cyclic, subdivisions=32)
    if measured is None:
        return encoded, tracks, {'applied': False, 'before': before, 'after': before}
    cursors, clearance = measured
    q = np.asarray(encoded, dtype=float)
    count = len(q)
    points = rig.decode(q)
    world = rig.global_rotations(q)
    axes = _native_side_axes_for_coordinates(rig, q, {'_nativeFootMaterialTracks': tracks})
    variables = []
    for side, low in clearance.items():
        ankle, foot = (rig.names.index(side + '_' + name) for name in ('ankle', 'foot'))
        track = tracks.get(side) or {}
        protected = np.asarray(track.get('active', np.ones(count)), dtype=bool).copy()
        if protected.shape != (count,) or axes is None or side not in axes:
            continue
        owners = {}
        for episode in track.get('episodes') or []:
            for frame in range(max(0, int(episode['startFrame'])),
                               min(count, int(episode['endFrame']) + 1)):
                protected[frame] = True
                owners[frame] = episode
        if pins is not None:
            protected |= np.asarray(pins, dtype=bool)[:, ankle] | np.asarray(pins, dtype=bool)[:, foot]
        failing = cursors[low < -.9 * PLAYBACK_FLOOR_LIMIT_METERS]
        endpoints = np.unique(np.r_[np.floor(failing), np.ceil(failing)]).astype(int) % count
        # A stationary interval's spline also depends on neighboring tangents.
        # Those keys may have directional freedom when both enclosing keys are
        # already at the source-direction limit.
        tangent_neighbors = {(int(frame) + delta) % count
                            for frame in endpoints for delta in (-1, 1)
                            if cyclic or 0 <= int(frame) + delta < count}
        for frame in sorted(set(endpoints) | tangent_neighbors):
            if frame in (0, count - 1):
                continue
            if not protected[frame]:
                if frame in endpoints:
                    if pins is None or not pins[frame, rig.names.index(side + '_knee')]:
                        variables.append((side, frame, 'lift', None))
                    variables.append((side, frame, 'pitch', axes[side][frame]))
            else:
                episode = owners.get(frame) or {}
                if (str(episode.get('anchorId', '')).startswith('inferred-')
                        and episode.get('mode') == 'stationary'
                        and articulation_reference is not None and source_basis is not None):
                    axis = np.asarray(episode['targetWorld']) - points[frame, ankle]
                    length = np.linalg.norm(axis)
                    if length > 1e-9:
                        variables.append((side, frame, 'anchor_twist', axis / length))
    bounds = []
    constrained_variables = []
    for variable in variables:
        side, frame, kind, axis = variable
        if kind == 'lift':
            constrained_variables.append(variable)
            bounds.append((0., 2.))
            continue
        low_bound, high_bound = -2., 2.
        if articulation_reference is not None and source_basis is not None:
            ankle, foot = (rig.names.index(side + '_' + name) for name in ('ankle', 'foot'))
            allowed = next(float(row[4]) for row in ARTICULATIONS if row[0] == side + '_ankle')
            source = source_basis[frame].T @ (
                articulation_reference[frame, foot] - articulation_reference[frame, ankle])
            vector = points[frame, foot] - points[frame, ankle]

            def source_safe(amount):
                rotated = Rotation.from_rotvec(axis * amount * .05).apply(vector)
                pose = _foot_pose_report(source, source_basis[frame].T @ rotated)
                return max(abs(float(pose[key])) for key in
                           ('headingDeltaDegrees', 'pitchDeltaDegrees')) <= allowed

            if not source_safe(0.):
                continue
            limits = []
            for bound in (low_bound, high_bound):
                if source_safe(bound):
                    limits.append(bound)
                    continue
                valid, invalid = 0., bound
                for _ in range(40):
                    middle = (valid + invalid) * .5
                    if source_safe(middle):
                        valid = middle
                    else:
                        invalid = middle
                limits.append(valid)
            low_bound, high_bound = limits
        if high_bound - low_bound > 1e-10:
            constrained_variables.append(variable)
            bounds.append((low_bound, high_bound))
    variables = constrained_variables
    if not variables:
        return encoded, tracks, {'applied': False, 'before': before, 'after': before}
    # Cubic interpolation only changes adjacent tangent neighborhoods. Optimize
    # those intervals; the final admission still measures the entire loop.
    affected_intervals = {
        (frame + offset) % count
        for _, frame, _, _ in variables for offset in (-2, -1, 0, 1)
        if cyclic or 0 <= frame + offset < count - 1}
    local_cursors = cursors[np.isin(np.floor(cursors).astype(int),
                                   sorted(affected_intervals))]
    stop = min(monotonic() + 45., deadline if deadline is not None else float('inf'))
    best = [encoded, tracks, before, float('inf')]
    evaluation_count = 0
    stop_reason = 'evaluation_budget'

    class ProposalFinished(Exception):
        pass

    def evaluate(value):
        nonlocal evaluation_count, stop_reason
        if monotonic() >= stop:
            stop_reason = 'deadline'
            raise ProposalFinished
        evaluation_count += 1
        proposal = q.copy()
        for side in ('left', 'right'):
            lifts = np.zeros(count)
            for amount, (owner, frame, kind, _) in zip(value, variables):
                if owner == side and kind == 'lift':
                    lifts[frame] = amount * .01
            proposal = _lift_free_foot_frames(rig, proposal, side, lifts)
        current_world = rig.global_rotations(proposal)
        for amount, (side, frame, kind, axis) in zip(value, variables):
            if kind == 'lift':
                continue
            foot = rig.names.index(side + '_foot')
            rotation = Rotation.from_rotvec(axis * amount * .05).as_matrix()
            proposal[frame, rig.slots[foot]:rig.slots[foot] + 3] = Rotation.from_matrix(
                current_world[rig.parents[foot]][frame].T @ rotation @ world[foot][frame]
            ).as_rotvec()
        proposed_tracks = _refresh_native_foot_contact_tracks(rig, proposal, tracks, {})
        measured = _native_playback_sole_clearance(
            rig, proposal, proposed_tracks, geometry, foot_scale, floor_y,
            rest_pitches, cyclic, subdivisions=32, query_cursors=local_cursors)
        if measured is None:
            stop_reason = 'playback_unavailable'
            raise ProposalFinished
        rows = np.concatenate(list(measured[1].values()))
        worst = float(-np.min(rows))
        if worst < best[3]:
            best[:] = [proposal, proposed_tracks, None, worst]
        if worst <= .95 * PLAYBACK_FLOOR_LIMIT_METERS:
            stop_reason = 'clearance_margin_reached'
            raise ProposalFinished
        return np.r_[1000. * np.minimum(rows + .9 * PLAYBACK_FLOOR_LIMIT_METERS, 0.),
                     .01 * value]

    try:
        least_squares(evaluate, np.array([
            .05 if kind == 'lift' else 0. for _, _, kind, _ in variables]),
                      bounds=np.asarray(bounds).T,
                      max_nfev=20, diff_step=.001)
    except ProposalFinished:
        pass
    proposal, proposed_tracks = best[:2]
    after = _final_native_floor_report(
        rig, proposal, proposed_tracks, geometry, foot_scale, floor_y,
        rest_pitches, cyclic, observed_ground, pins)
    report = {'applied': bool(after['passed']), 'before': before, 'after': after,
              'scope': 'floor_only_not_full_candidate_acceptance',
              'evaluations': evaluation_count, 'stopReason': stop_reason,
              'variables': [{'side': side, 'frame': int(frame), 'kind': kind}
                            for side, frame, kind, _ in variables]}
    if not after['passed']:
        return encoded, tracks, report
    return proposal, proposed_tracks, report


def _lift_free_foot_frames(rig, encoded, side, lifts):
    """Lift the ankle by closing the leg while preserving world shoe rotation."""
    from .projected_trajectory_fit import reclose_two_link_socket

    q = np.asarray(encoded, dtype=float).copy()
    lifts = np.asarray(lifts, dtype=float)
    rows = lifts > 1e-12
    if not rows.any():
        return q
    chain = [rig.names.index(f'{side}_{part}')
             for part in ('hip', 'knee', 'ankle', 'foot')]
    goal = rig.decode(q)[:, chain[2]].copy()
    goal[rows, 1] += lifts[rows]
    try:
        reclose_two_link_socket(
            rig, q, chain, goal, rig.global_rotations(q)[chain[3]], rows)
    except ValueError:
        # Unreachable targets or undefined poles cannot supply a safe lift.
        return np.asarray(encoded, dtype=float).copy()
    return q


def _level_free_foot_frames(rig, encoded, side, frames, native_foot_tracks,
                            native_foot_geometry, foot_scale, rest_pitch_radians,
                            cyclic, *, target_clearance=None, floor_y=None):
    """Level only the rendered sole plane of provably free foot frames.

    A near-vertical shin cannot raise its ankle by rotating the knee (the ankle
    moves almost horizontally), so the last millimetres of a free-shoe floor
    dip are removed by the smallest rigid foot rotation that brings the shoe's
    rendered sole plane parallel to the support plane. The ankle, knee, root,
    every bone length and every contact episode stay unchanged; only the free
    foot's own pitch changes, and only where no contact or episode owns the
    frame.
    """
    from scipy.spatial.transform import Rotation
    from .controlled_motion import _sampling_payload
    from .foot_geometry import shoe_vertices
    from .native_foot_geometry import validated_native_foot_geometry
    from .support_geometry import _NATIVE_SHOE_SOLE_RING_VERTICES

    q = np.asarray(encoded, dtype=float).copy()
    mask = np.asarray(frames, dtype=bool).copy()
    if not np.any(mask):
        return q
    count = len(q)
    payload = _sampling_payload(rig, q)
    payload['contactFootTracks'] = native_foot_tracks
    payload['_nativeFootGeometryForSampling'] = native_foot_geometry
    payload['_nativeFootScaleForSampling'] = float(foot_scale)
    from .rig_playback import sample_rig
    _, axes = sample_rig(payload, np.arange(count, dtype=float),
                         wrap=cyclic, return_side_axes=True)
    side_axis = np.asarray(axes[side], dtype=float)
    points = rig.decode(q)
    world = rig.global_rotations(q)
    foot_i = rig.names.index(f'{side}_foot')
    ankle_i = rig.names.index(f'{side}_ankle')
    parent = rig.parents[foot_i]
    slot = rig.slots[foot_i]
    geometry = validated_native_foot_geometry(native_foot_geometry)
    pitch = (float(rest_pitch_radians[side]) if side in (rest_pitch_radians or {}) else None)
    up = np.array([0., 1., 0.])
    ring = np.asarray(sorted(_NATIVE_SHOE_SOLE_RING_VERTICES), dtype=int)
    minimal = (target_clearance is not None and floor_y is not None
               and np.isfinite(float(target_clearance))
               and np.isfinite(float(floor_y)))
    target_height = (float(floor_y) + float(target_clearance)) if minimal else None
    for frame in np.flatnonzero(mask):
        rendered = np.asarray(shoe_vertices(
            points[frame, ankle_i], points[frame, foot_i], side_axis[frame],
            pitch, float(foot_scale), native_geometry=geometry['sides'][side]),
            dtype=float)
        sole = rendered[ring]
        centered = sole - sole.mean(axis=0, keepdims=True)
        try:
            normal = np.linalg.svd(centered, full_matrices=False)[2][-1]
        except np.linalg.LinAlgError:
            continue
        if float(np.dot(normal, up)) < 0.:
            normal = -normal
        cross = np.cross(normal, up)
        cross_length = float(np.linalg.norm(cross))
        if cross_length <= 1e-12:
            continue
        angle = np.arctan2(cross_length, float(np.clip(np.dot(normal, up), -1., 1.)))
        axis = cross / cross_length
        if minimal:
            # Smallest sole pitch that lifts the lowest rendered vertex to the
            # clearance target. Full leveling over-rotates a swing foot and
            # moves the toe joint enough to read as shake; the minimal angle
            # clears the same floor while preserving as much source pose as
            # possible.
            ankle = points[frame, ankle_i].copy()
            relative = rendered - ankle
            if float(np.min(rendered[:, 1])) >= target_height:
                continue

            def lowest(sample_angle):
                trial = Rotation.from_rotvec(axis * sample_angle).as_matrix()
                return float(np.min((trial @ relative.T).T[:, 1] + ankle[1]))

            if lowest(angle) < target_height:
                sample_angle = angle
            else:
                low, high = 0., angle
                for _ in range(40):
                    middle = .5 * (low + high)
                    if lowest(middle) >= target_height:
                        high = middle
                    else:
                        low = middle
                sample_angle = high
        else:
            sample_angle = angle
        rotation = Rotation.from_rotvec(axis * sample_angle).as_matrix()
        new_foot_world = rotation @ world[foot_i][frame]
        q[frame, slot:slot + 3] = Rotation.from_matrix(
            world[parent][frame].T @ new_foot_world).as_rotvec()
    return q


def _align_inferred_material_anchors(rig, encoded, tracks, native_foot_geometry,
                                     foot_scale, rest_pitch_radians, cyclic,
                                     iterations=4):
    """Place the emitted material point exactly on its inferred world target.

    ``resign_inferred_material_targets`` re-expresses the *target* from the baked
    pose, but the baked foot orientation can still leave the per-key material
    point up to a millimetre off that target. The strict keyframe stationarity
    contract measures exactly that point. This applies the minimal rigid foot
    rotation about the unmoved ankle that maps the current material point onto
    the episode target, so the published target is achievable by the published
    pose. Root, knee, ankle height, bone lengths and every contact episode stay
    unchanged; only the free rotation of the foot about its own ankle moves, and
    only for inferred stationary episodes (observed anchors are never touched).
    """
    from scipy.spatial.transform import Rotation
    from .contact_interpolation import (_native_material_point,
                                        is_unobserved_stationary_material_anchor)
    from .foot_geometry import _sample_material_foot_geometry
    from .native_foot_geometry import validated_native_foot_geometry

    if not (isinstance(tracks, dict) and tracks.get('version') == 2
            and native_foot_geometry is not None
            and getattr(rig, 'material_frames', None) is not None):
        return None
    geometry = validated_native_foot_geometry(native_foot_geometry)
    if geometry is None:
        return None
    try:
        scale = float(foot_scale)
    except (TypeError, ValueError, OverflowError):
        return None
    if not np.isfinite(scale) or scale <= 0.:
        return None
    names = list(rig.names)
    q = np.asarray(encoded, dtype=float).copy()
    count = len(q)
    episodes_by_side = {}
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        episodes = [
            episode for episode in track.get('episodes') or []
            if is_unobserved_stationary_material_anchor(episode)
            and side in (geometry.get('sides') or {})]
        if episodes:
            episodes_by_side[side] = episodes
    if not episodes_by_side:
        return None
    alignments = 0
    for _ in range(max(1, int(iterations))):
        points = rig.decode(q)
        from .controlled_motion import _sampling_payload
        payload = {
            'fixedRig': _sampling_payload(rig, q),
            'jointNames': names,
            'frames': [{'joints': dict(zip(names, row))} for row in points],
            'loop': {'enabled': bool(cyclic)},
            'nativeFootGeometry': native_foot_geometry,
            'footRestPitchRadians': dict(rest_pitch_radians or {}),
        }
        sampled = _sample_material_foot_geometry(
            payload, np.arange(count, dtype=float), points)
        world = rig.global_rotations(q)
        changed = False
        for side, episodes in episodes_by_side.items():
            ankle_i = names.index(f'{side}_ankle')
            foot_i = names.index(f'{side}_foot')
            parent = rig.parents[foot_i]
            slot = rig.slots[foot_i]
            axes = np.asarray(sampled[side]['lateral'], dtype=float)
            for episode in episodes:
                target = np.asarray(episode['targetWorld'], dtype=float)
                if target.shape != (3,) or not np.isfinite(target).all():
                    continue
                for frame in range(int(episode['startFrame']),
                                   int(episode['endFrame']) + 1):
                    material = _native_material_point(
                        points[frame, ankle_i], points[frame, foot_i], axes[frame],
                        episode, geometry['sides'][side], scale)
                    current_vector = material - points[frame, ankle_i]
                    target_vector = target - points[frame, ankle_i]
                    current_length = float(np.linalg.norm(current_vector))
                    target_length = float(np.linalg.norm(target_vector))
                    if current_length <= 1e-9 or target_length <= 1e-9:
                        continue
                    rotation = Rotation.align_vectors(
                        (target_vector / target_length)[None],
                        (current_vector / current_length)[None])[0].as_matrix()
                    new_foot_world = rotation @ world[foot_i][frame]
                    q[frame, slot:slot + 3] = Rotation.from_matrix(
                        world[parent][frame].T @ new_foot_world).as_rotvec()
                    alignments += 1
                    changed = True
        if not changed:
            break
    return q if alignments else None


def _free_foot_playback_clearance(rig, encoded, native_foot_tracks, native_foot_geometry,
                                  foot_scale, floor_y, rest_pitch_radians, cyclic, *,
                                  limit, pins=None, iterations=8,
                                  maximum_lift_meters=0.02,
                                  source_projection_constraint=None,
                                  articulation_reference=None, fps=None,
                                  deadline=None):
    """Clear interpolated free-foot outsole penetration at the shipped basis.

    Native contact owns the support plane and the planted side; this correction
    only raises non-contact feet whose dense playback path dips below the same
    fixed floor. It never lifts a contact frame, so no anchored sole floats and
    no episode target or plane offset is changed.

    Level the free sole first, then lift residual dips with two-link IK. Both
    mechanisms leave the root, bone lengths, contact targets and planted side
    untouched, and a result that worsens the worst rendered penetration is
    rejected.
    """
    if not isinstance(native_foot_tracks, dict) or floor_y is None:
        return np.asarray(encoded, dtype=float).copy(), None
    from .coupled_foot_clearance import CoupledSolveStopped
    base = np.asarray(encoded, dtype=float).copy()
    count = len(base)
    total = {side: np.zeros(count, dtype=float) for side in ('left', 'right')}
    level = {side: np.zeros(count, dtype=bool) for side in ('left', 'right')}
    protected = {}
    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict):
            protected[side] = np.ones(count, dtype=bool)
            continue
        active = np.asarray(track.get('active', ()), dtype=bool)
        if active.shape != (count,):
            protected[side] = np.ones(count, dtype=bool)
            continue
        guard = active.copy()
        for episode in track.get('episodes') or []:
            try:
                start, end = int(episode['startFrame']), int(episode['endFrame'])
            except (KeyError, TypeError, ValueError):
                continue
            guard[max(0, start):min(count, end + 1)] = True
        if pins is not None:
            pinned_mask = np.asarray(pins, dtype=bool)
            if pinned_mask.shape == (count, len(rig.names)):
                guard |= (pinned_mask[:, rig.names.index(f'{side}_knee')]
                          | pinned_mask[:, rig.names.index(f'{side}_ankle')]
                          | pinned_mask[:, rig.names.index(f'{side}_foot')])
        protected[side] = guard
    history = []
    corrected = base
    baseline_measurement = _native_playback_sole_clearance(
        rig, base, native_foot_tracks, native_foot_geometry, foot_scale,
        floor_y, rest_pitch_radians, cyclic)
    baseline_worst = (0. if baseline_measurement is None else
                      max((float(np.max(np.maximum(-low, 0.))) for low in
                           baseline_measurement[1].values()), default=0.))
    # Source-driven continuation: only use the coupled rotation solve when a
    # complete stationary sole owns one side and the other chain is unpinned.
    # All other contact patterns retain the established correction below.
    try:
        if (rig is not None and not cyclic and baseline_measurement is not None
                and source_projection_constraint is not None
                and articulation_reference is not None and fps is not None
                and count >= 5 and (count - 1) % 4 == 0 and count - 1 <= 240
                and baseline_worst > float(limit)):
            from .controlled_motion import (
                _material_foot_ray_observations, _sampling_payload,
            )
            from .coupled_foot_clearance import solve_coupled_foot_clearance
            from .foot_geometry import shoe_vertices, foot_scale_from_pose
            from .native_foot_geometry import validated_native_foot_geometry
            from .native_foot_observations import (
                SourceFootMarkerSampler, foot_markers_from_pose,
                projected_foot_vectors,
            )
            from .physical_validation import (
                PreparedHingeContext, articulation_repair_margins,
                hinge_direction_events,
            )
            from .rig_playback import sample_rig

            rays = _material_foot_ray_observations(
                source_projection_constraint["sourceFootRayObservations"])
            geometry = validated_native_foot_geometry(native_foot_geometry)
            if geometry is None:
                raise ValueError("native sole geometry is unavailable")
            scale = (float(foot_scale) if foot_scale is not None
                     else float(foot_scale_from_pose(rig.decode(base)[0], rig.names)))
            payload = _sampling_payload(rig, base)
            payload.update(contactFootTracks=native_foot_tracks,
                           _nativeFootGeometryForSampling=geometry,
                           _nativeFootScaleForSampling=scale)
            sampler = SourceFootMarkerSampler(
                payload, rays, native_foot_geometry, wrap=False,
                build_pattern=False)
            ray_clocks = np.asarray(sampler.cursors, dtype=float)
            if (not len(rays) or not np.isfinite(ray_clocks).all()
                    or not np.isfinite(source_projection_constraint["projection"]).all()):
                raise ValueError("unusable source ray observations")
            ray_sides = np.asarray([row["motionSide"] for row in rays])
            sides = ("left", "right")
            full_anchor = []
            for side in sides:
                track = native_foot_tracks.get(side, {})
                episodes = track.get("episodes") or []
                selected = [episode for episode in episodes
                            if episode.get("regionRole") == "full_sole"
                            and episode.get("mode") == "stationary"
                            and int(episode.get("startFrame", -1)) == 0
                            and int(episode.get("endFrame", -1)) == count - 1
                            and episode.get("anchorId")
                            and all(value == episode.get("anchorId")
                                    for value in track.get("anchorIds", ()))]
                if len(selected) == 1 and np.all(track.get("active", False)):
                    full_anchor.append(side)
            anchored = full_anchor[0] if len(full_anchor) == 1 else None
            free = next((side for side in sides if side != anchored), None)
            if anchored is not None and free is not None:
                chain_ids = [rig.names.index(f"{free}_{joint}")
                             for joint in ("knee", "ankle", "foot")]
                pinned = (np.asarray(pins, dtype=bool) if pins is not None
                          else np.zeros((count, len(rig.names)), dtype=bool))
                if (pinned.shape != (count, len(rig.names))
                        or np.any(pinned[:, chain_ids])
                        or any(name in rig.names and
                               np.any(pinned[:, rig.names.index(name)])
                               for name in (f"{free}_toe",))):
                    raise ValueError("edited chain is pinned")
                columns = np.concatenate([
                    np.arange(rig.slots[index], rig.slots[index] + 3)
                    for index in chain_ids])
                ids = chain_ids
                reference = np.asarray(articulation_reference, dtype=float)
                if reference.shape != (count, len(rig.names), 3):
                    raise ValueError("invalid articulation reference")
                ankle_reference = angles(*(reference[:, index] for index in ids))
                free_mask = ray_sides == free
                if not free_mask.any() or not (~free_mask).any():
                    raise ValueError("source rays must cover both sides")

                def measure(coords, density):
                    floor_clocks = np.arange((count - 1) * density + 1) / density
                    points, axes = sample_rig(
                        dict(payload, coordinates=coords),
                        np.r_[floor_clocks, ray_clocks], wrap=False,
                        return_side_axes=True)
                    floor_values = {}
                    for side in sides:
                        axis = np.asarray(axes.get(side))[:len(floor_clocks)]
                        side_geometry = (geometry.get("sides") or {}).get(side)
                        if axis is None or side_geometry is None:
                            raise ValueError("shoe sampler did not return both feet")
                        ankle_i, foot_i = (rig.names.index(f"{side}_{part}")
                                           for part in ("ankle", "foot"))
                        vertices = shoe_vertices(
                            points[:len(floor_clocks), ankle_i],
                            points[:len(floor_clocks), foot_i], axis,
                            (float(rest_pitch_radians[side])
                             if isinstance(rest_pitch_radians, dict)
                             and side in rest_pitch_radians else None),
                            scale, native_geometry=side_geometry)
                        floor_values[side] = vertices[:, :, 1].min(axis=1) - floor_y
                    n = len(floor_clocks)
                    markers = foot_markers_from_pose(
                        points[n:], rig.names,
                        {key: value[n:] for key, value in axes.items()},
                        rays, native_foot_geometry)
                    vectors = projected_foot_vectors(
                        markers, source_projection_constraint["projection"])[:, 0]
                    target = np.asarray([row["targetRay"] for row in rays])
                    error = np.arctan2(
                        target[:, 0] * vectors[:, 1] - target[:, 1] * vectors[:, 0],
                        np.sum(target * vectors, axis=1))
                    ankle = angles(*(points[::density][:count, index]
                                     for index in ids))
                    return floor_values, error, ankle

                measure.free_side = free
                measure.ray_clocks = ray_clocks
                hinge_key = f"repair_hinge_direction:{free}_knee"
                prepared = PreparedHingeContext()

                def hinge_margins(coords):
                    constraints = {}
                    xyz = rig.decode(coords)
                    hinge_direction_events(
                        xyz, rig.names, reference, fps=fps,
                        direction_authority=getattr(
                            rig, "source_direction_authority", None),
                        constraint_out=constraints, prepared=prepared)
                    physical = articulation_repair_margins(
                        xyz, rig.names, reference)
                    if hinge_key not in constraints or f"{free}_knee" not in physical:
                        raise ValueError("selected knee hinge constraint unavailable")
                    return np.minimum(
                        constraints[hinge_key],
                        np.deg2rad(physical[f"{free}_knee"]))

                result = solve_coupled_foot_clearance(
                    base, columns, measure, hinge_margins,
                    ankle_reference=ankle_reference, free_ray_mask=free_mask,
                    hinge_key=hinge_key, deadline=deadline)
                candidate = result.coordinates
                clocks, measured = _native_playback_sole_clearance(
                    rig, candidate, native_foot_tracks, native_foot_geometry,
                    foot_scale, floor_y, rest_pitch_radians, False,
                    subdivisions=32)
                decoded = rig.decode(candidate)
                final_worst = max(
                    (float(np.max(np.maximum(-values, 0.)))
                     for values in measured.values()), default=0.)
                if (clocks is None or final_worst > float(limit)
                        or hinge_direction_events(
                            decoded, rig.names, reference, fps=fps,
                            direction_authority=getattr(
                                rig, "source_direction_authority", None))
                        or any(not np.isfinite(value).all()
                               or np.min(value) < 0
                               for value in articulation_repair_margins(
                                   decoded, rig.names, reference).values())):
                    raise ValueError("coupled candidate failed postchecks")
                if deadline is not None and monotonic() >= deadline:
                    raise CoupledSolveStopped("deadline")
                candidate_ankle = measure(candidate, 4)[2]
                ankle_delta = np.rad2deg(np.abs(candidate_ankle - ankle_reference))
                if (np.percentile(ankle_delta, 95) > 2.5
                        or np.ptp(candidate_ankle) <
                        .94 * np.ptp(ankle_reference)):
                    raise ValueError("coupled ankle articulation postcheck failed")
                candidate_rays = np.abs(np.rad2deg(measure(candidate, 4)[1]))
                if (np.percentile(candidate_rays[free_mask], 95) > 3.
                        or np.percentile(candidate_rays[~free_mask], 95) > 15.):
                    raise ValueError("coupled source-ray postcheck failed")
                # Coordinates alone do not guarantee immutable playback:
                # compare the anchored sole's rendered ankle/toe and side axis.
                source_sample, source_axes = sample_rig(
                    payload, clocks, wrap=False, return_side_axes=True)
                candidate_payload = dict(payload, coordinates=candidate)
                candidate_sample, candidate_axes = sample_rig(
                    candidate_payload, clocks, wrap=False,
                    return_side_axes=True)
                anchored_ids = [rig.names.index(f"{anchored}_{joint}")
                                for joint in ("ankle", "foot")]
                np.testing.assert_allclose(
                    candidate_sample[:, anchored_ids],
                    source_sample[:, anchored_ids], rtol=0, atol=1e-10)
                np.testing.assert_allclose(
                    candidate_axes[anchored], source_axes[anchored],
                    rtol=0, atol=1e-10)
                if deadline is not None and monotonic() >= deadline:
                    raise CoupledSolveStopped("deadline")
                report = {
                    "iterations": 2, "history": [],
                    "baselineWorstPenetrationMeters": float(baseline_worst),
                    "finalWorstPenetrationMeters": float(final_worst),
                    "rejectedRegression": False,
                    "coupledApplied": True,
                    "coupledStopReason": result.stop_reason,
                    "maximumLiftMetersBySide": {"left": 0., "right": 0.},
                    "liftedFrameCountBySide": {"left": 0, "right": 0},
                    "leveledFrameCountBySide": {"left": 0, "right": 0},
                }
                return candidate, report
    except CoupledSolveStopped:
        # A timed-out attempt is atomic. Keep legacy behavior only while the
        # parent still has budget; never start another correction after expiry.
        if deadline is not None and monotonic() >= deadline:
            return base, None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, AssertionError):
        pass
    target_clearance = 0.75 * float(limit)
    # Level free feet first: a minimal sole pitch clears the rendered shoe
    # without moving the ankle, so a free swing never acquires the shin-lift
    # acceleration spike that the old capped retraction introduced. Only the
    # residual a flat sole cannot reach (an ankle genuinely below the floor)
    # falls through to the leg lift below.
    if rig is not None:
        for _ in range(3):
            measurement = _native_playback_sole_clearance(
                rig, corrected, native_foot_tracks, native_foot_geometry, foot_scale,
                floor_y, rest_pitch_radians, cyclic)
            if measurement is None:
                break
            cursors, clearance = measurement
            added = False
            for side, low in clearance.items():
                if side not in protected:
                    continue
                guard = protected[side]
                first = np.floor(cursors).astype(int)
                last = np.ceil(cursors).astype(int) % count
                # At touchdown/liftoff only the free endpoint may move. Requiring
                # both endpoints to be free leaves transition dips unowned.
                free_cursor = (low < -target_clearance) & ~(guard[first] & guard[last])
                for index in np.flatnonzero(free_cursor):
                    for frame in (int(first[index]), int(last[index])):
                        if guard[frame]:
                            continue
                        if not level[side][frame]:
                            level[side][frame] = True
                            added = True
            if not added:
                break
            for side in ('left', 'right'):
                corrected = _level_free_foot_frames(
                    rig, corrected, side, level[side], native_foot_tracks,
                    native_foot_geometry, foot_scale, rest_pitch_radians, cyclic,
                    target_clearance=target_clearance, floor_y=floor_y)
    smoothed_base = corrected.copy()
    for iteration in range(int(iterations)):
        measurement = _native_playback_sole_clearance(
            rig, corrected, native_foot_tracks, native_foot_geometry, foot_scale,
            floor_y, rest_pitch_radians, cyclic)
        if measurement is None:
            return corrected, None
        cursors, clearance = measurement
        # All samples in this pass measure the same pre-lift trajectory.
        previous = {side: amounts.copy() for side, amounts in total.items()}
        applied = False
        worst = 0.
        for side, low in clearance.items():
            if side not in protected:
                continue
            guard = protected[side]
            first = np.floor(cursors).astype(int)
            last = np.ceil(cursors).astype(int) % count
            worst = max(worst, float(-np.min(low)))
            free_cursor = (low < -target_clearance) & ~(guard[first] & guard[last])
            for index in np.flatnonzero(free_cursor):
                a, b = int(first[index]), int(last[index])
                deficit = float(-low[index]) * 1.05
                for frame in (a, b):
                    if guard[frame]:
                        continue
                    updated = min(maximum_lift_meters, previous[side][frame] + deficit)
                    if updated > total[side][frame] + 1e-12:
                        total[side][frame] = updated
                        applied = True
        history.append({'iteration': iteration, 'minimumClearanceMeters': worst,
                        'applied': bool(applied)})
        if not applied:
            break
        corrected = smoothed_base.copy()
        for side in ('left', 'right'):
            corrected = _lift_free_foot_frames(rig, corrected, side, total[side])
    # Residual dips beyond the bounded leg lift
    # are removed by leveling the free foot's rendered sole plane. A fixture
    # without a rig has no geometry to level and keeps the lifted estimate.
    for _ in range(3 if rig is not None else 0):
        measurement = _native_playback_sole_clearance(
            rig, corrected, native_foot_tracks, native_foot_geometry, foot_scale,
            floor_y, rest_pitch_radians, cyclic)
        if measurement is None:
            break
        cursors, clearance = measurement
        added = False
        for side, low in clearance.items():
            if side not in protected:
                continue
            guard = protected[side]
            first = np.floor(cursors).astype(int)
            last = np.ceil(cursors).astype(int) % count
            free_cursor = (low < -target_clearance) & ~(guard[first] & guard[last])
            for index in np.flatnonzero(free_cursor):
                for frame in (int(first[index]), int(last[index])):
                    if guard[frame]:
                        continue
                    if not level[side][frame]:
                        level[side][frame] = True
                        added = True
        if not added:
            break
        corrected = smoothed_base.copy()
        for side in ('left', 'right'):
            corrected = _lift_free_foot_frames(rig, corrected, side, total[side])
            corrected = _level_free_foot_frames(
                rig, corrected, side, level[side], native_foot_tracks,
                native_foot_geometry, foot_scale, rest_pitch_radians, cyclic,
                target_clearance=target_clearance, floor_y=floor_y)
    # A correction that does not strictly reduce the worst rendered sole
    # penetration must never be returned: an ineffective retraction can drag a
    # different vertex below the floor. Reject it and keep the true residual.
    final_measurement = _native_playback_sole_clearance(
        rig, corrected, native_foot_tracks, native_foot_geometry, foot_scale,
        floor_y, rest_pitch_radians, cyclic)
    final_worst = (baseline_worst if final_measurement is None else
                   max((float(np.max(np.maximum(-low, 0.))) for low in
                        final_measurement[1].values()), default=0.))
    rejected = bool(final_worst > baseline_worst + 1e-9)
    if rejected:
        corrected = base
    report = {
        'iterations': len(history),
        'history': history,
        'baselineWorstPenetrationMeters': float(baseline_worst),
        'finalWorstPenetrationMeters': float(final_worst),
        'rejectedRegression': rejected,
        'maximumLiftMetersBySide': {side: float(np.max(total[side], initial=0.))
                                    for side in ('left', 'right')},
        'liftedFrameCountBySide': {side: int(np.count_nonzero(total[side] > 1e-9))
                                   for side in ('left', 'right')},
        'liftFramesBySide': {
            side: [{'frame': int(frame), 'liftMeters': float(total[side][frame])}
                   for frame in np.flatnonzero(total[side] > 1e-9)]
            for side in ('left', 'right')},
        'leveledFrameCountBySide': {
            side: int(np.count_nonzero(level[side])) for side in ('left', 'right')},
        'leveledFramesBySide': {
            side: [int(frame) for frame in np.flatnonzero(level[side])]
            for side in ('left', 'right')},
    }
    return corrected, report


def _encode_native_fullsole_material_twists(rig, coordinates, orientations):
    """Align physical sole normals without moving solved foot points.

    With fixed ankle/foot endpoints, axial roll generally is not a feasible
    full-sole degree of freedom.  Plane-normal encoding removes that roll but
    preserves feasible heading changes already selected by the trajectory.
    Rows marked ``rollOnly`` belong to stationary forefoot/heel sub-episodes
    that share a rigid shoe with a full-sole interval: they preserve ankle/toe
    positions and pitch and only align the carried lateral axis with the shared
    flat shoe frame.  Legacy orientation records without physical normals
    retain their exact lateral-axis contract.  Stationarity and anchor checks
    remain mandatory: plane alignment alone does not establish a stationary
    material patch.
    """
    encoded = np.asarray(coordinates, dtype=float).copy()
    if not isinstance(orientations, dict):
        return encoded
    world = rig.global_rotations(encoded)
    from .native_material_frames import apply_foot_roll_targets
    for side, values in orientations.items():
        try:
            frames = np.asarray(values['frames'], dtype=int)
            desired_world = np.asarray(values['worldRotations'], dtype=float)
            local_axes = np.asarray(values.get(
                'localSoleNormals', values['localMaterialAxes']), dtype=float)
            local_material_axes = np.asarray(values['localMaterialAxes'], dtype=float)
        except (KeyError, TypeError, ValueError):
            continue
        if (frames.ndim != 1 or desired_world.shape != (len(frames), 3, 3)
                or local_axes.shape != (len(frames), 3)
                or local_material_axes.shape != (len(frames), 3)
                or not np.isfinite(desired_world).all()
                or not np.isfinite(local_axes).all()
                or not np.isfinite(local_material_axes).all()
                or np.any(frames < 0) or np.any(frames >= len(encoded))):
            return None
        roll_only = values.get('rollOnly')
        if roll_only is None:
            roll_mask = np.zeros(len(frames), dtype=bool)
        else:
            roll_mask = np.asarray(roll_only, dtype=bool)
            if roll_mask.shape != (len(frames),):
                return None
        if np.any(roll_mask):
            try:
                encoded = apply_foot_roll_targets(
                    rig, encoded, side, frames[roll_mask],
                    desired_world[roll_mask], local_material_axes[roll_mask])
            except (KeyError, TypeError, ValueError):
                return None
        if not np.any(~roll_mask):
            continue
        active_frames = frames[~roll_mask]
        active_desired = desired_world[~roll_mask]
        active_axes = local_axes[~roll_mask]
        foot = rig.names.index(f'{side}_foot')
        ankle = rig.names.index(f'{side}_ankle')
        if foot not in rig.slots or ankle not in rig.parents:
            return None
        offset = np.asarray(rig.offsets[foot], dtype=float)
        offset_length = float(np.linalg.norm(offset))
        if offset_length <= _EPS:
            return None
        current_world = world[foot][active_frames]
        forward = np.einsum('fij,j->fi', current_world, offset / offset_length)
        current_axis = np.einsum('fij,fj->fi', current_world, active_axes)
        target_axis = np.einsum('fij,fj->fi', active_desired, active_axes)
        current_lateral = current_axis - forward * np.sum(
            current_axis * forward, axis=1, keepdims=True)
        target_lateral = target_axis - forward * np.sum(
            target_axis * forward, axis=1, keepdims=True)
        current_length = np.linalg.norm(current_lateral, axis=1)
        target_length = np.linalg.norm(target_lateral, axis=1)
        if np.any(current_length <= _EPS) or np.any(target_length <= _EPS):
            return None
        current_lateral /= current_length[:, None]
        target_lateral /= target_length[:, None]
        sine = np.sum(forward * np.cross(current_lateral, target_lateral), axis=1)
        cosine = np.clip(np.sum(current_lateral * target_lateral, axis=1), -1., 1.)
        angles = np.arctan2(sine, cosine)
        corrected_world = (Rotation.from_rotvec(forward * angles[:, None])
                           * Rotation.from_matrix(current_world)).as_matrix()
        parent_world = world[ankle][active_frames]
        local = np.einsum('fji,fjk->fik', parent_world, corrected_world)
        slot = rig.slots[foot]
        encoded[active_frames, slot:slot + 3] = Rotation.from_matrix(local).as_rotvec()
    return encoded


_RIGID_FOOT_ANKLE_HORIZONTAL_STATIONARY_METERS = 1e-3
_RIGID_FOOT_FLAT_SOLE_SPREAD_METERS = 2e-3


def _flat_sole_foot_pitch(heading, length, side_axis, foot_scale, native_geometry):
    """Ankle-to-toe pitch at which the calibrated native sole ring is flat.

    Returns ``None`` when no pitch flattens the sole within tolerance, so a shoe
    that cannot lie flat is never forced to.
    """
    from .foot_geometry import shoe_vertices
    from .support_geometry import _NATIVE_SHOE_SOLE_RING_VERTICES

    def spread(pitches):
        count = len(pitches)
        toe = length * np.stack([np.cos(pitches) * np.sin(heading), np.sin(pitches),
                                 np.cos(pitches) * np.cos(heading)], axis=1)
        ring = shoe_vertices(np.zeros((count, 3)), toe, np.tile(side_axis, (count, 1)),
                             None, foot_scale, native_geometry=native_geometry
                             )[:, _NATIVE_SHOE_SOLE_RING_VERTICES, 1]
        return ring.max(axis=1) - ring.min(axis=1)

    coarse = np.radians(np.linspace(-60., 30., 361))
    center = coarse[int(np.argmin(spread(coarse)))]
    fine = center + np.radians(np.linspace(-.5, .5, 101))
    values = spread(fine)
    best = int(np.argmin(values))
    return float(fine[best]) if values[best] <= _RIGID_FOOT_FLAT_SOLE_SPREAD_METERS else None


def _rigid_stationary_foot_vectors(source_vector, rows, ankle_targets, side_axes,
                                   foot_scale, native_geometry):
    """One rigid ankle-to-toe vector per held, flat-sole run.

    A verified stationary full-sole contact is one planted shoe: its heading
    and pitch cannot vary within the run, so per-frame source variation is
    reconstruction noise, not articulation. The run takes the circular median
    heading of the observed vector and the pitch that lays the calibrated
    native sole flat, at the median observed length. Runs whose ankle target
    is not itself held still in the floor plane, shoes that cannot lie flat,
    and every frame outside the flat-sole mask (heel lifts, toe pivots,
    releases) keep the observed vector. Returns (vectors, replaced_mask).
    """
    vectors = np.array(source_vector, dtype=float, copy=True)
    replaced = np.zeros(len(vectors), dtype=bool)
    if native_geometry is None or foot_scale is None or side_axes is None:
        return vectors, replaced
    rows = np.asarray(rows, dtype=bool)
    edges = np.diff(np.r_[False, rows, False].astype(int))
    for first, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        run = slice(first, stop)
        # Height may carry a rigid per-frame floor/body gauge; held means fixed in
        # the floor plane, which is what makes the shoe one rigid placement.
        if np.ptp(ankle_targets[run][:, (0, 2)], axis=0).max() > _RIGID_FOOT_ANKLE_HORIZONTAL_STATIONARY_METERS:
            continue
        observed = vectors[run]
        horizontal = np.hypot(observed[:, 0], observed[:, 2])
        length = np.linalg.norm(observed, axis=1)
        if not (np.all(np.isfinite(observed)) and np.all(horizontal > _EPS)
                and np.all(length > _EPS)):
            continue
        headings = np.arctan2(observed[:, 0], observed[:, 2])
        center = np.arctan2(np.mean(np.sin(headings)), np.mean(np.cos(headings)))
        heading = center + np.median(np.angle(np.exp(1j * (headings - center))))
        # A flat sole has no roll: its lateral axis is the horizontal
        # perpendicular of the run's heading, signed like the observed axis.
        axis = np.array([-np.cos(heading), 0., np.sin(heading)])
        if np.dot(np.mean(side_axes[run], axis=0), axis) < 0.:
            axis = -axis
        pitch = _flat_sole_foot_pitch(heading, float(np.median(length)), axis,
                                      foot_scale, native_geometry)
        if pitch is None:
            continue
        direction = np.array([np.cos(pitch) * np.sin(heading), np.sin(pitch),
                              np.cos(pitch) * np.cos(heading)])
        vectors[run] = direction * np.median(length)
        replaced[run] = True
    return vectors, replaced



def _camera_stationary_pair(rig, points, directions, axes, full_rows, pins, targets,
                            tracks, mirror, constraint, geometry, scale):
    """Choose one mirrored pair in the planted plane, not two independent yaws."""
    from .controlled_motion import (_material_foot_ray_observations,
                                    _source_foot_ray_heading_tolerance_radians)
    from .native_foot_geometry import native_foot_marker_world

    if directions is None or axes is None or not (constraint or {}).get('available'):
        return None
    pair = _native_fullsole_track_mirror_pair(tracks, len(points), mirror)
    if pair is None or len(pair['frames']) != len(points):
        return None
    camera = np.asarray(constraint.get('projection'))
    observations = _material_foot_ray_observations(
        constraint.get('sourceFootRayObservations') or ())
    if camera.shape != (2, 3) or not np.isfinite(camera).all():
        return None
    # Reflect the two forward vectors about the same vertical sagittal plane
    # used by native support geometry. Search only forward-facing solutions.
    hip = points[:, rig.names.index('right_hip')] - points[:, rig.names.index('left_hip')]
    normal = np.median(hip, axis=0)
    if np.hypot(*normal[::2]) < _EPS:
        return None
    center = np.arctan2(normal[0], normal[2]) + np.pi / 2
    spread = np.linspace(-np.pi / 2, np.pi / 2, 721)
    scores, choices = [], []
    for i, side in enumerate(('left', 'right')):
        ankle, foot = (rig.names.index(side + suffix) for suffix in ('_ankle', '_foot'))
        episode = pair[side]['episode']
        if (episode.get('worldXyzObserved') is not False
                or not np.all(pins[:, ankle] & ~pins[:, foot])
                or not np.all(full_rows.get(side, False))):
            return None
        rays = np.asarray([o['targetRay'] for o in observations if o.get('motionSide') == side])
        native = (geometry or {}).get('sides', {}).get(side)
        if (native is None or rays.ndim != 2 or rays.shape[1] != 2
                or not np.isfinite(rays).all() or np.any(np.linalg.norm(rays, axis=1) < _EPS)):
            return None
        length = np.linalg.norm(rig.offsets[foot])
        raw = np.asarray(directions)[:, i]
        norms = np.linalg.norm(raw, axis=1)
        if np.any(norms < _EPS):
            return None
        axis = np.asarray(axes)[:, i]
        held, mask = _rigid_stationary_foot_vectors(
            raw * (length / norms[:, None]), full_rows[side], targets[:, ankle], axis, scale, native)
        if not np.all(mask):
            return None
        original = np.arctan2(held[0, 0], held[0, 2])
        headings = np.r_[original, center + (1 - 2*i) * spread]
        radius = np.hypot(*held[0, ::2])
        vectors = np.column_stack((radius*np.sin(headings), np.full(len(headings), held[0, 1]),
                                   radius*np.cos(headings)))
        lateral = _flat_foot_lateral_axes(vectors, np.mean(axis, axis=0))
        _, toe = native_foot_marker_world(np.zeros_like(vectors), vectors, lateral, native)
        image = toe @ camera.T
        errors = (np.arctan2(image[:, 1], image[:, 0])[:, None]
                  - np.arctan2(rays[:, 1], rays[:, 0]))
        score = np.percentile(np.abs(np.arctan2(np.sin(errors), np.cos(errors))), 95, axis=1)
        score[np.linalg.norm(image, axis=1) < _EPS] = np.inf
        scores.append(score)
        choices.append(vectors / length)
    worst = np.maximum(*scores)
    limit = _source_foot_ray_heading_tolerance_radians()
    best = 1 + np.argmin(worst[1:])
    if worst[0] <= limit or not worst[best] <= limit:
        return None
    return np.broadcast_to(np.array(choices)[:, best], np.shape(directions)).copy()


def _flat_foot_lateral_axes(vectors, observed_axes):
    """Horizontal lateral axis of a roll-free foot, signed like the observed axis."""
    lateral = np.cross(vectors, np.array([0., 1., 0.]))
    lateral /= np.maximum(np.linalg.norm(lateral, axis=1, keepdims=True), _EPS)
    sign = np.where(np.sum(lateral * observed_axes, axis=1) < 0., -1., 1.)
    return lateral * sign[:, None]


def _make_specs(names, points, pinned, targets, reference, *,
                desired_world_foot_directions=None, pitch_authority_mask_by_side=None,
                pitch_trajectory_mask_by_side=None, cyclic=False, floor_y=None,
                rest_pitch_radians=None, foot_scale=None, side_axis_by_side=None, fps=30.,
                direction_authority=None, native_projection_targets=None,
                fixed_foot_lengths=None, native_foot_geometry=None,
                inferred_ground_support=None, ankle_height_episodes=None,
                observed_sole_plane=None, rigid_stationary_foot_rows=None, stationary_pair=None):
    index = {name: i for i, name in enumerate(names)}
    native_sides = ((native_foot_geometry or {}).get('sides')
                    if isinstance(native_foot_geometry, dict) else None) or {}
    specs, preflight = [], {}
    height_frames_by_side, height_values_by_side = {}, {}
    for episode in ankle_height_episodes or []:
        if not isinstance(episode, dict):
            continue
        side = str(episode.get('side') or '')
        if side not in ('left', 'right'):
            continue
        try:
            joint = int(episode['jointIndex'])
            start = int(episode['startFrame'])
            end = int(episode['endFrame'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not (0 <= start <= end < len(points)) or not 0 <= joint < len(names):
            continue
        fixed = episode.get('heightMeters')
        height = (float(fixed) if fixed is not None
                  else float(np.mean(points[start:end + 1, joint, 1])))
        if not np.isfinite(height):
            continue
        height_frames_by_side.setdefault(
            side, np.zeros(len(points), dtype=bool))[start:end + 1] = True
        height_values_by_side.setdefault(
            side, np.full(len(points), np.nan))[start:end + 1] = height
    directions = (None if desired_world_foot_directions is None else
                  np.asarray(desired_world_foot_directions, dtype=float))
    if directions is not None and directions.shape != (len(points), 2, 3):
        raise ValueError('desired foot directions must have shape (frames, 2, 3)')
    side_axes = (None if side_axis_by_side is None else
                 np.asarray(side_axis_by_side, dtype=float))
    if rest_pitch_radians is None:
        rest_pitch_radians = {}
    if floor_y is not None:
        if (side_axes is None or side_axes.shape != (len(points), 2, 3)
                or not isinstance(rest_pitch_radians, dict)
                or any(side not in ('left', 'right') for side in rest_pitch_radians)
                or any(not np.isfinite(float(value))
                       for value in rest_pitch_radians.values())
                or foot_scale is None or not np.isfinite(float(floor_y))
                or not np.isfinite(float(foot_scale)) or float(foot_scale) <= 0.
                or not np.isfinite(fps) or fps <= 0.):
            raise ValueError('material floor correction requires finite floor, optional pitch, scale, and side axes')
    root_seed_sum = np.zeros((len(points), 3), dtype=float)
    root_seed_count = np.zeros(len(points), dtype=float)
    for side_index, side in enumerate(('left', 'right')):
        labels = [f'{side}_{part}' for part in ('hip', 'knee', 'ankle', 'foot')]
        if any(name not in index for name in labels):
            continue
        hip_i, knee_i, ankle_i, toe_i = (index[name] for name in labels)
        ankle_pin, toe_pin = pinned[:, ankle_i], pinned[:, toe_i]
        owned = ankle_pin | toe_pin
        sole_rows = np.zeros(len(points), dtype=bool)
        if observed_sole_plane is not None and floor_y is not None:
            sole_rows = np.asarray(observed_sole_plane, dtype=bool)[:, toe_i] & ~owned
        height_mask = height_frames_by_side.get(side)
        if (not np.any(owned) and not np.any(sole_rows)
                and (height_mask is None or not np.any(height_mask))):
            continue
        knee_spec = next(row for row in ARTICULATIONS if row[0] == f'{side}_knee')
        source_knee_angles = angles(reference[:, hip_i], reference[:, knee_i], reference[:, ankle_i])
        knee_low, knee_high = source_articulation_fit_bounds(
            source_knee_angles[:, None], [(knee_spec[0], (hip_i, knee_i, ankle_i), knee_spec[4])])
        source_vector = reference[:, toe_i] - reference[:, ankle_i]
        trajectory = np.zeros(len(points), dtype=bool)
        if directions is not None:
            authority = np.asarray(
                (pitch_authority_mask_by_side or {}).get(side, np.zeros(len(points))),
                dtype=bool).copy()
            trajectory_source = (pitch_trajectory_mask_by_side
                                 if pitch_trajectory_mask_by_side is not None
                                 else pitch_authority_mask_by_side)
            trajectory = np.asarray(
                (trajectory_source or {}).get(side, authority), dtype=bool).copy()
            if authority.shape != (len(points),) or trajectory.shape != (len(points),):
                raise ValueError(f'{side} foot direction authority must have shape (frames,)')
            if np.any(authority & ~trajectory):
                raise ValueError(f'{side} measured pitch authority is outside its trajectory')
            # Geometry may carry a measured foot-direction trajectory through
            # an unpinned interval. The trajectory mask owns this reference;
            # endpoint pins still alone control contact targets below.
            direction_rows = trajectory
            lengths = np.linalg.norm(directions[:, side_index], axis=1)
            if np.any(direction_rows & (~np.isfinite(lengths) | (lengths <= _EPS))):
                raise ValueError(f'{side} authoritative foot direction is invalid')
            direction = directions[:, side_index] / np.maximum(lengths[:, None], _EPS)
            source_vector[direction_rows] = direction[direction_rows] * np.linalg.norm(
                source_vector[0])
        rigid_frames = 0
        rigid_rows = (rigid_stationary_foot_rows or {}).get(side)
        if rigid_rows is not None:
            source_vector, rigid_mask = _rigid_stationary_foot_vectors(
                source_vector, np.asarray(rigid_rows, dtype=bool) & ankle_pin & ~toe_pin,
                targets[:, ankle_i],
                None if side_axes is None else side_axes[:, side_index],
                foot_scale, native_sides.get(side))
            if stationary_pair is not None and np.all(rigid_mask):
                source_vector = stationary_pair[:, side_index] * np.linalg.norm(source_vector, axis=1)[:, None]
            rigid_frames = int(rigid_mask.sum())
        target_ankle = points[:, ankle_i].copy()
        target_toe = points[:, toe_i].copy()
        both = ankle_pin & toe_pin
        ankle_only = ankle_pin & ~toe_pin
        toe_only = toe_pin & ~ankle_pin
        target_ankle[ankle_pin] = targets[ankle_pin, ankle_i]
        target_toe[toe_pin] = targets[toe_pin, toe_i]
        root_seed_sum[ankle_pin] += targets[ankle_pin, ankle_i] - points[ankle_pin, ankle_i]
        root_seed_count[ankle_pin] += 1.
        root_seed_sum[toe_pin] += targets[toe_pin, toe_i] - points[toe_pin, toe_i]
        root_seed_count[toe_pin] += 1.
        follows_root = ~owned
        target_ankle[follows_root] = points[follows_root, ankle_i]
        target_toe[follows_root] = points[follows_root, toe_i]

        source_length = np.linalg.norm(source_vector, axis=1)
        source_direction = source_vector / np.maximum(source_length[:, None], _EPS)
        # The fixed rig's ankle-to-foot offset is the bone-length authority.
        # Source joint samples can differ slightly (e.g. reconstructed native
        # foot tracks); using their first-frame length makes every contact
        # target unencodable by the actual rig.
        fixed_foot_length = float(
            (fixed_foot_lengths or {}).get(
                side, np.linalg.norm(source_vector[0])))
        source_vector = source_direction * fixed_foot_length
        target_toe[ankle_only] = target_ankle[ankle_only] + source_vector[ankle_only]
        target_ankle[toe_only] = target_toe[toe_only] - source_vector[toe_only]
        # Root correction moves the hip, not a released foot's world trajectory.
        # Interpolate placement only; source-clock pitch and heading stay intact.
        source_ankle = points[:, ankle_i].copy()
        # The caller already transported measured direction corrections over
        # the source clock. Keep that angular authority separate from placement.
        source_toe = source_ankle + source_vector
        target_ankle, target_toe = _carry_contact_placement(
            source_ankle, source_toe, target_ankle, target_toe,
            owned, ankle_owned=ankle_pin, cyclic=cyclic)
        # A static foot's support height belongs to its contact frames only.
        # When one side has disjoint contact runs, interpolating the world
        # vertical correction across the intervening swing would force the
        # airborne foot toward the floor and overdrive the closed chain.
        # Tangential placement may still carry (reconstruction drift); only the
        # floor-height component is contact-owned.
        inferred_mask = (inferred_ground_support or {}).get(side)
        if inferred_mask is not None:
            inferred_mask = np.asarray(inferred_mask, dtype=bool)
            if inferred_mask.shape == (len(points),):
                # Mesh-derived stance height belongs to the inferred contact
                # frames only. Interpolating it across an inferred swing gap
                # would force an airborne foot toward the floor, so reset the
                # carried vertical component outside the eligible frames.
                free_rows = ~owned & ~inferred_mask
                target_ankle[free_rows, 1] = points[free_rows, ankle_i, 1]
                target_toe[free_rows, 1] = points[free_rows, toe_i, 1]
        floor_corrections = np.zeros(len(points), dtype=float)
        if floor_y is not None:
            from .foot_geometry import free_foot_floor_translation
            free = ~owned
            for frame in np.flatnonzero(free):
                floor_corrections[frame] = free_foot_floor_translation(
                    target_ankle[frame], target_toe[frame], floor_y=floor_y,
                    rest_pitch_radians=rest_pitch_radians.get(side),
                    foot_scale=foot_scale, side_axis=side_axes[frame, side_index],
                    native_geometry=native_sides.get(side))
            target_ankle[free, 1] += floor_corrections[free]
            target_toe[free, 1] += floor_corrections[free]

        # Rows still owned by the emitted native-foot projection (support-plane
        # episodes without an XYZ anchor) share their placement authority with
        # the root solve: correct the transient IK targets by the same
        # material-to-plane shift the projector applies.  Only unowned rows are
        # touched (pins stay pins, XZ stays free), the foot vector is translated
        # rigidly so pose/length preflight stays identical, and the emitted
        # projection then measures the same geometry the continuous root track
        # solved instead of discovering a post-solve ankle move at postcheck.
        if (native_projection_targets or {}).get(side):
            from .supported_contact_rig import _episode_targets, _material_points
            for entry in native_projection_targets[side]:
                entry_rows = np.asarray(entry['rows'], dtype=int)
                unowned = ~owned[entry_rows]
                rows = entry_rows[unowned]
                if not len(rows):
                    continue
                material = _material_points(target_ankle[rows], target_toe[rows],
                                            np.asarray(entry['axes'], dtype=float)[unowned],
                                            entry['episode'])
                delta = _episode_targets(entry['episode'], material) - material
                target_ankle[rows] += delta
                target_toe[rows] += delta
        # A stationary ankle-height episode is a normal-axis obligation with
        # no resolved world height and no tangential anchor. Anchor its ankle
        # at the episode's single shared height while letting the horizontal
        # placement follow the common root, so a root shift demanded by the
        # opposite leg's material support cannot drag this ankle vertically.
        # Fully anchored rows keep their observed/material target untouched.
        ankle_follows_mask = np.zeros((len(points), 3), dtype=bool)
        toe_follows_mask = np.zeros((len(points), 3), dtype=bool)
        height_only_rows = np.zeros(len(points), dtype=bool)
        if height_mask is not None:
            height_only_rows = ~owned & height_mask
            if np.any(height_only_rows):
                target_ankle[height_only_rows, 1] = height_values_by_side[
                    side][height_only_rows]
                target_toe[height_only_rows] = (
                    target_ankle[height_only_rows]
                    + source_vector[height_only_rows])
                ankle_follows_mask[height_only_rows] = (True, False, True)
                toe_follows_mask[height_only_rows] = (True, False, True)
        if np.any(sole_rows):
            # Transient normal-axis targets only. Preserve the rigid shoe vector
            # (including a heel-up pivot), and let XZ follow the common root.
            # Material/XYZ-owned rows above are never rewritten.
            from .foot_geometry import shoe_vertices
            vertices = shoe_vertices(
                target_ankle[sole_rows], target_toe[sole_rows],
                side_axes[sole_rows, side_index], rest_pitch_radians.get(side),
                foot_scale, native_geometry=native_sides.get(side))
            shift = float(floor_y) - vertices[:, :, 1].min(axis=1)
            target_ankle[sole_rows, 1] += shift
            target_toe[sole_rows, 1] += shift
            ankle_follows_mask[sole_rows] = (True, False, True)
            toe_follows_mask[sole_rows] = (True, False, True)
            height_only_rows |= sole_rows
        target_vector = target_toe - target_ankle
        target_length = np.linalg.norm(target_vector, axis=1)
        source_knee = angles(reference[:, hip_i], reference[:, knee_i], reference[:, ankle_i])
        source_foot = reference[:, toe_i].copy()
        source_foot[owned] = reference[owned, ankle_i] + source_vector[owned]
        source_ankle = angles(reference[:, knee_i], reference[:, ankle_i], source_foot)
        poles = _source_knee_poles(points[:, hip_i], points[:, knee_i], points[:, ankle_i])
        if np.any(np.linalg.norm(poles, axis=1) <= 1e-5):
            if (not np.any(owned) and height_mask is not None
                    and np.any(~owned & height_mask)):
                # A height-only leg whose source knee bend is undefined cannot
                # be rebuilt as a closed chain; keep the source pose and report
                # the unresolved height episode instead of failing the plant.
                preflight[f'{side}HeightOnlyPoleUnresolved'] = True
                continue
            return None, {'feasible': False, 'reason': f'{side}_source_knee_pole_unresolved'}
        body_axes = body_orientation_axes(points, names)
        body_basis = frame_basis(body_axes[:, 1], body_axes[:, 0]) if body_axes.shape[1] else np.tile(
            np.eye(3), (len(points), 1, 1))
        source_local = np.einsum('fji,fj->fi', body_basis, source_vector)
        target_local = np.einsum('fji,fj->fi', body_basis, target_vector)
        qualified = owned.copy()
        if direction_authority is not None:
            qualified &= np.all(np.asarray(direction_authority)[:, [ankle_i, toe_i]], axis=1)
        pose = _foot_pose_report(source_local[qualified], target_local[qualified])
        allowed = next(float(row[4]) for row in ARTICULATIONS if row[0] == f'{side}_ankle')
        max_heading = float(np.max(np.abs(pose['headingDeltaDegrees']), initial=0.))
        max_pitch = float(np.max(np.abs(pose['pitchDeltaDegrees']), initial=0.))
        p95_heading = (float(np.percentile(np.abs(pose['headingDeltaDegrees']), 95))
                       if np.any(qualified) else 0.)
        p95_pitch = (float(np.percentile(np.abs(pose['pitchDeltaDegrees']), 95))
                     if np.any(qualified) else 0.)
        pair_error = float(np.max(np.abs(target_length[both] - fixed_foot_length), initial=0.))
        preflight[side] = {
            'activeFrames': int(owned.sum()), 'bothEndpointsPinnedFrames': int(both.sum()),
            'observedSolePlaneTargetFrames': int(sole_rows.sum()),
            'rigidStationaryFootFrames': int(rigid_frames),
            'sourceDirectionFrameCount': int(qualified.sum()),
            'fixedRigFootLengthMeters': fixed_foot_length,
            'maxPinnedPairLengthErrorMeters': pair_error,
            'medianSourceHeadingDegrees': (float(np.median(pose['sourceHeadingDegrees'])) if np.any(qualified) else None),
            'medianTargetHeadingDegrees': (float(np.median(pose['targetHeadingDegrees'])) if np.any(qualified) else None),
            'medianSourcePitchDegrees': (float(np.median(pose['sourcePitchDegrees'])) if np.any(qualified) else None),
            'medianTargetPitchDegrees': (float(np.median(pose['targetPitchDegrees'])) if np.any(qualified) else None),
            'maxSourceHeadingDeltaDegrees': max_heading,
            'maxSourcePitchDeltaDegrees': max_pitch,
            'p95SourceHeadingDeltaDegrees': p95_heading,
            'p95SourcePitchDeltaDegrees': p95_pitch,
            'maximumHeadingDeltaDegrees': max_heading,
            'maximumPitchDeltaDegrees': max_pitch,
            'maxHeadingDeltaDegrees': max_heading,
            'maxPitchDeltaDegrees': max_pitch,
            'materialFloorCorrection': {
                'frameCount': int(np.count_nonzero(floor_corrections)),
                'maximumTranslationMeters': float(np.max(floor_corrections, initial=0.)),
                'timeSpanSeconds': ([float(np.flatnonzero(floor_corrections)[0] / fps),
                                     float(np.flatnonzero(floor_corrections)[-1] / fps)]
                                    if np.any(floor_corrections) else None),
            },
        }
        # The same immutable pre-support limits used by the independent guard
        # bound contact-owned foot pose. A contradictory target must be fixed at
        # its evidence owner, not accommodated by changing valid articulation.
        if pair_error > 1e-5 or p95_heading > allowed or p95_pitch > allowed:
            return None, {'feasible': False, 'reason': f'{side}_contact_target_changes_source_foot_pose',
                          'preflight': preflight,
                          'sourceTargetEvidence': {key: np.asarray(value).tolist()
                                                   for key, value in pose.items()}}
        source_axis = _unit(points[:, ankle_i] - points[:, hip_i])
        source_knee_rel = points[:, knee_i] - points[:, hip_i]
        source_knee_height = np.linalg.norm(
            source_knee_rel
            - np.sum(source_knee_rel * source_axis, axis=1, keepdims=True) * source_axis,
            axis=1)
        specs.append({
            'side': side, 'indices': (hip_i, knee_i, ankle_i, toe_i),
            'hip': points[:, hip_i], 'knee': points[:, knee_i],
            'ankle': points[:, ankle_i], 'toe': points[:, toe_i],
            'targetAnkle': target_ankle, 'targetToe': target_toe,
            'activeContact': owned.copy(),
            # Released pose targets carry source motion and clearance, not support.
            # A leg admitted only by an ankle-height episode is active exactly on
            # that episode's frames; its other frames stay source-relative to the
            # common root.
            # Joint pins alone do not own released world-space articulation.
            # Keep the existing whole-path policy when geometry/floor or a
            # supplied direction trajectory requires it; otherwise only actual
            # contact/height rows may replace the source-relative leg pose.
            'activePoseTarget': (
                np.ones(len(points), dtype=bool)
                if np.any(owned) and (
                    floor_y is not None
                    or bool((native_projection_targets or {}).get(side))
                    or directions is not None)
                else owned | height_only_rows),
            'ankleFollowsRoot': np.zeros(len(points), dtype=bool),
            'toeFollowsRoot': np.zeros(len(points), dtype=bool),
            'ankleFollowsRootMask': ankle_follows_mask,
            'toeFollowsRootMask': toe_follows_mask,
            'ankleHeightEpisodeMask': height_only_rows.copy(),
            'thigh': np.linalg.norm(points[:, knee_i] - points[:, hip_i], axis=1),
            'shin': np.linalg.norm(points[:, ankle_i] - points[:, knee_i], axis=1),
            'pole': _unit(poles), 'sourceAxis': source_axis,
            # Source-reference knee bend inferred from the source points
            # (perpendicular offset from the hip-ankle line). Common-root
            # selection prefers keeping this bend instead of silently flattening
            # it at the outer reach singularity.
            'sourceKneeHeight': source_knee_height,
            'referenceKneeAngle': source_knee, 'referenceAnkleAngle': source_ankle,
            'kneeLower': knee_low[:, 0], 'kneeUpper': knee_high[:, 0],
            # Feasibility and its interior preference must use the same interval.
            # The old broad phase target is unattainable inside a narrower source envelope.
            'kneeMarginTarget': ((knee_high[:, 0] - knee_low[:, 0]) * .5
                                 + np.deg2rad(_INTERIOR_MARGIN_DEGREES)),
            'kneeTolerance': np.deg2rad(next(float(row[4]) for row in ARTICULATIONS
                                              if row[0] == f'{side}_knee')),
            'ankleTolerance': np.deg2rad(allowed),
        })
    root_seed = root_seed_sum / np.maximum(root_seed_count[:, None], 1.)
    from .controlled_motion import hinge_coordinates, source_hinge_reliability
    from .physical_validation import hinge_direction_mask
    source_parent, source_bend, source_sine = hinge_coordinates(reference, names)
    reliable = source_hinge_reliability(source_parent, source_bend, source_sine, fps)
    if direction_authority is not None:
        reliable &= hinge_direction_mask(np.asarray(direction_authority, dtype=bool), names)
    # Keep the source torso pose alongside the source hinge planes so feasibility
    # can compare candidate and source limbs in one common body frame.
    hinge_context = (names, points, reference, source_parent, source_bend, reliable)
    for spec in specs:
        spec['rootSeed'] = root_seed
        spec['sourceHingeContext'] = hinge_context
    return specs, {'feasible': bool(specs), 'feet': preflight}


def _mirrored_point_seed(spec, fullsole):
    """Continue a paired stance around the actual shoe pivot, retaining pitch variation."""
    from .support_geometry import TOLERANCE_METERS

    side = spec['side']
    other = 'left' if side == 'right' else 'right'
    if not fullsole.get('report', {}).get('mirroredPairCoupling'):
        return spec
    seed = dict(spec)
    paired = np.concatenate([item['frames'] for item in fullsole['coverage'][other]])
    _, _, ankle, toe = spec['indices']
    for entry in fullsole['materialCoverage'].get(side, ()):
        episode = entry['episode']
        rows = entry['frames']
        if (episode.get('worldXyzObserved') is not False
                or np.any(spec['ankleHeightEpisodeMask'][rows])
                or not np.all(np.isin(rows, paired))):
            continue
        flat = fullsole['coverage'][side][0]
        anchor = np.asarray(episode['targetWorld'])
        if (episode['anchorId'] != flat['episode']['anchorId']
                or not np.allclose(anchor, flat['episode']['targetWorld'], atol=1e-6, rtol=0.)):
            continue
        a, b = fullsole['targets'][flat['frames'][0], [ankle, toe]]
        normal = _unit(np.asarray(episode['surfaceNormal']))
        forward = _unit(b - a)
        axis = _unit(np.cross(forward, normal))
        source = _unit(spec['targetToe'][rows] - spec['targetAnkle'][rows])
        pitch = np.arcsin(np.clip(source @ normal, -1., 1.)) - np.arcsin(np.clip(forward @ normal, -1., 1.))
        # One scale for the entire episode retains the shape of the lift.
        reach = np.linalg.norm(anchor - a)
        peak = np.max(np.abs(pitch))
        if min(reach, peak) <= _EPS:
            continue
        limit = 2. * np.arcsin(min(1., TOLERANCE_METERS / (2. * reach)))
        rotation = Rotation.from_rotvec((pitch * min(1., limit / peak))[:, None] * axis)
        for key, point in (('targetAnkle', a), ('targetToe', b)):
            if seed[key] is spec[key]:
                seed[key] = spec[key].copy()
            seed[key][rows] = anchor + rotation.apply(point - anchor)
    return seed


def _stationary_gap_seed_specs(rig, specs, fullsole, observations, fps):
    """Continue a held shoe through point contacts without imposing a flat pin."""
    context = (observations or {}).get('admissionContext')
    if not context or list(observations['admissionJointNames']) != list(rig.names):
        return [_mirrored_point_seed(spec, fullsole) for spec in specs]
    reference = np.asarray(context['reference'], dtype=float)
    result = []
    for spec in specs:
        orientation = fullsole['orientations'].get(spec['side'], {})
        frames = np.asarray(orientation.get('frames', ()), dtype=int)
        roll = np.asarray(orientation.get('rollOnly', ()), dtype=bool)
        if not roll.any():
            result.append(spec)
            continue
        _, knee, ankle, toe = spec['indices']
        seed = dict(spec)
        for key in ('targetAnkle', 'targetToe', 'referenceAnkleAngle'):
            seed[key] = spec[key].copy()
        result.append(seed)
        blended = np.zeros_like(roll)
        edges = np.diff(np.r_[False, roll, False].astype(int))
        for start, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            if start == 0 or stop == len(frames):
                continue
            rows = frames[start:stop]
            ends = frames[[start - 1, stop]]
            if (np.any(np.diff(frames[start - 1:stop + 1]) != 1)
                    or not np.all(fullsole['materialDerivedPins'][rows, toe])
                    or not np.allclose(spec['targetAnkle'][ends[0]],
                                       spec['targetAnkle'][ends[1]],
                                       atol=_NATIVE_FULLSOLE_TOLERANCE_METERS, rtol=0.)):
                continue
            # Keep the excess source bend as heel lift. Ease into and out of
            # it over 0.2 s, leaving room inside the immutable ankle envelope.
            flat = orientation['worldRotations'][start:stop] @ rig.offsets[toe]
            shin = reference[rows, knee]
            origin = reference[rows, ankle]
            delta = (angles(shin, origin, reference[rows, toe])
                     - angles(shin, origin, origin + flat))
            distance = np.minimum(rows - ends[0], ends[1] - rows)
            weight = np.clip(1. - .6 * spec['ankleTolerance'] / np.maximum(delta, _EPS), 0., 1.)
            weight *= np.minimum(1., distance / (.2 * fps))
            source = spec['targetToe'][rows] - spec['targetAnkle'][rows]
            vector = _unit(flat + weight[:, None] * (source - flat)) * np.linalg.norm(rig.offsets[toe])
            flat_toe = spec['targetAnkle'][ends[0]] + flat
            seed['targetToe'][rows] = flat_toe + weight[:, None] * (spec['targetToe'][rows] - flat_toe)
            seed['targetAnkle'][rows] = seed['targetToe'][rows] - vector
            blended[start:stop] = True
        if blended.any():
            # Only the seed preference follows the actual endpoint geometry.
            # The coupled solver still receives the original specs and reference.
            keys = frames[~roll | blended]
            vectors = seed['targetToe'][keys] - seed['targetAnkle'][keys]
            seed['referenceAnkleAngle'][keys] = angles(
                reference[keys, knee], reference[keys, ankle], reference[keys, ankle] + vectors)
    return result


def _root_track(specs, count, deadline, cyclic, fps, *, _cache_frame_state=True,
                seed_offsets=None, continuation_only=False,
                temporal_smoothing=True):
    """Solve the common-root offset track, preferring a physically feasible seed.

    ``seed_offsets`` re-encodes an already-computed per-frame feasible track
    instead of solving it again. That path exists so the initializer can retain
    its feasible seed when cyclic smoothing would break the induced joint
    boundary; every frame is still re-validated against the same constraints.
    """
    bounds = [(-_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS)] * 3
    translations = np.zeros((count, 3), dtype=float)
    provided_seed = seed_offsets is not None

    if _cache_frame_state:
        from functools import lru_cache

        @lru_cache(maxsize=8192)
        def cached_frame_state(frame, x, y, z):
            margins, knees = _frame_state(
                specs, frame, np.asarray((x, y, z), dtype=float))
            margins.setflags(write=False)
            if knees is not None:
                knees.setflags(write=False)
            return margins, knees

    def frame_state(frame, value):
        if monotonic() >= deadline:
            raise TimeoutError('joint plant root frame-state evaluation exceeded deadline')
        value = np.asarray(value, dtype=float)
        if not _cache_frame_state or not np.isfinite(value).all():
            return _frame_state(specs, frame, value)
        # Float keys retain the exact optimizer input; no quantization can
        # merge distinct feasibility points.
        return cached_frame_state(
            int(frame), float(value[0]), float(value[1]), float(value[2]))

    def feasible(frame, value, tolerance=-_ROOT_FEASIBILITY_TOLERANCE_RADIANS):
        margins, knees = frame_state(frame, value)
        active = any(spec.get('activePoseTarget', spec.get('activeContact')) is not None
                     and spec.get('activePoseTarget', spec.get('activeContact'))[frame]
                     for spec in specs)
        return ((not active or knees is not None)
                and np.min(margins) >= tolerance)

    if provided_seed:
        candidate = np.asarray(seed_offsets, dtype=float)
        if candidate.shape != (count, 3) or not np.isfinite(candidate).all():
            return None, {'feasible': False, 'reason': 'provided_root_seed_invalid'}
        translations[:] = candidate
        for frame in range(count):
            if monotonic() >= deadline:
                raise TimeoutError('joint plant root seed validation exceeded deadline')
            if feasible(frame, translations[frame]):
                continue
            margins = frame_state(frame, translations[frame])[0]
            return None, {'feasible': False, 'reason': 'provided_root_seed_not_feasible',
                          'frame': frame,
                          'minimumMarginDegrees': float(np.rad2deg(np.min(margins)))}
    else:
        for frame in range(count):
            if monotonic() >= deadline:
                raise TimeoutError('joint plant root feasibility exceeded deadline')
            if (feasible(frame, np.zeros(3), tolerance=-1e-8)
                    and all(np.max(np.abs(spec['targetAnkle'][frame] - spec['ankle'][frame]), initial=0.) < 1e-10
                            and np.max(np.abs(spec['targetToe'][frame] - spec['toe'][frame]), initial=0.) < 1e-10
                            for spec in specs)):
                continue
            def frame_margins(value, f=frame):
                if monotonic() >= deadline:
                    raise TimeoutError('joint plant frame feasibility exceeded deadline')
                return frame_state(f, value)[0]

            constraints = [{'type': 'ineq', 'fun': frame_margins}]
            root_seed = specs[0]['rootSeed'][frame].copy()
            if frame:
                previous_seed = translations[frame - 1].copy()
            elif cyclic:
                previous_seed = translations[-1].copy()
            else:
                previous_seed = None
            if continuation_only:
                # A bounded initializer seed only needs one feasible root offset
                # close to the previous frame; the coupled solver owns temporal
                # optimization. Trying every seed here spends the whole seed
                # budget on redundant SLSQP runs.
                seeds = []
                if previous_seed is not None:
                    seeds.append(previous_seed)
                if (not seeds
                        or not np.allclose(root_seed, seeds[0], rtol=0., atol=1e-12)):
                    seeds.append(root_seed)
                if not any(np.allclose(np.zeros(3), seed, rtol=0., atol=1e-12)
                           for seed in seeds):
                    seeds.append(np.zeros(3))
            else:
                seeds = [np.zeros(3)]
                if not np.allclose(root_seed, seeds[0], rtol=0., atol=1e-12):
                    seeds.append(root_seed)
                if (previous_seed is not None
                        and not any(np.allclose(previous_seed, seed, rtol=0., atol=1e-12)
                                    for seed in seeds)):
                    seeds.append(previous_seed)
            def cost(value):
                all_margins, knees = frame_state(frame, value)
                current_margins = all_margins[:2*len(specs)]
                tolerance = np.asarray([
                    item for spec in specs for item in
                    ((spec['kneeMarginTarget'][frame] if 'kneeMarginTarget' in spec
                      else spec['kneeTolerance']), spec['ankleTolerance'])])
                delta = np.maximum(tolerance - np.deg2rad(_INTERIOR_MARGIN_DEGREES)
                                   - current_margins, 0.)
                bend = _root_bend_deviation(specs, frame, value, knees)
                return (float(delta @ delta)
                        + _ROOT_COST_WEIGHT * (value @ value) / (_ROOT_LIMIT_METERS ** 2)
                        + bend)
            attempts = []
            feasible_offsets = []
            for seed in seeds:
                result = minimize(cost, seed,
                                  method='SLSQP',
                                  bounds=bounds, constraints=constraints,
                                  options={'maxiter': 35, 'ftol': 1e-9, 'disp': False})
                attempts.append(result)
                if feasible(frame, result.x):
                    feasible_offsets.append(np.asarray(result.x, dtype=float))
                    if continuation_only:
                        break
            if not feasible_offsets:
                # SLSQP also minimizes the pose preference, which can stall just
                # outside a constraint near a closed-chain reach fold. Restore
                # feasibility independently before declaring the seed unusable.
                # Keep the same bounds and recheck the complete frame state;
                # optimizer success alone does not establish encodability.
                best = max(attempts, key=lambda result:
                           float(np.min(frame_state(frame, result.x)[0])))
                restored = least_squares(
                    lambda value: np.minimum(frame_margins(value) - 1e-6, 0.),
                    np.clip(best.x, -_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS),
                    bounds=(-_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS),
                    diff_step=1e-5, max_nfev=100,
                    ftol=1e-12, xtol=1e-12, gtol=1e-12)
                attempts.append(restored)
                if feasible(frame, restored.x):
                    feasible_offsets.append(np.asarray(restored.x, dtype=float))
            if not feasible_offsets:
                margins = [np.min(frame_state(frame, result.x)[0]) for result in attempts]
                return None, {'feasible': False, 'frame': frame,
                              'feasiblePrefixOffsetsMeters': translations[:frame].tolist(),
                              'bestMinimumMarginDegrees': float(np.rad2deg(max(margins)))}
            translations[frame] = min(feasible_offsets, key=cost)

    seed_translations = translations.copy()
    seed_margins = np.asarray([
        frame_state(frame, seed_translations[frame])[0]
        for frame in range(count)
    ])
    minimum_seed_margin = float(np.rad2deg(np.min(seed_margins)))
    rejected_projection_margins = []

    if count > 2 and not provided_seed and temporal_smoothing:
        d2 = diags([np.ones(count - 2), -2. * np.ones(count - 2),
                    np.ones(count - 2)], [0, 1, 2], shape=(count - 2, count), format='lil')
        if cyclic:
            d2 = lil_matrix((count, count), dtype=float)
            for row in range(count):
                d2[row, row] = -2.
                d2[row, (row - 1) % count] = 1.
                d2[row, (row + 1) % count] = 1.
        d2 = d2.tocsr()
        system = eye(count, format='csr') + 8. * (d2.T @ d2)
        smooth = np.column_stack([np.asarray(
            spsolve(system.tocsc(), translations[:, axis])).ravel() for axis in range(3)])
        for _ in range(3):
            feasible_translations = translations.copy()
            projected = np.clip(smooth, -_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS)
            for frame in range(count):
                if monotonic() >= deadline:
                    raise TimeoutError('joint plant root smoothing exceeded deadline')
                if feasible(frame, projected[frame]):
                    continue
                def smooth_frame_margins(value, f=frame):
                    if monotonic() >= deadline:
                        raise TimeoutError('joint plant smoothing feasibility exceeded deadline')
                    return frame_state(f, value)[0]

                def smooth_objective(value, f=frame):
                    # Same soft source-reference bend preference as the
                    # per-frame seed cost, so cyclic smoothing does not restore
                    # the near-reach fold when a bend-preserving feasible
                    # projection exists.
                    _, smooth_knees = frame_state(f, value)
                    return (float(np.sum(((value - smooth[f]) / .02) ** 2))
                            + _root_bend_deviation(specs, f, value, smooth_knees))

                result = minimize(
                    smooth_objective,
                    projected[frame], method='SLSQP', bounds=bounds,
                    constraints=[{'type': 'ineq', 'fun': smooth_frame_margins}],
                    options={'maxiter': 30, 'ftol': 1e-9, 'disp': False})
                if feasible(frame, result.x):
                    projected[frame] = result.x
                else:
                    # Smoothing is only a preference for the initializer seed.
                    # Never replace a known-feasible root offset with a failed
                    # projection; the coupled fit still owns final validation.
                    rejected_projection_margins.append(float(np.rad2deg(
                        np.min(frame_state(frame, projected[frame])[0]))))
                    projected[frame] = feasible_translations[frame]
            translations = projected
            smooth = np.column_stack([np.asarray(
                spsolve(system.tocsc(), translations[:, axis])).ravel() for axis in range(3)])
        margin_rows = [frame_state(frame, projected[frame])
                       for frame in range(count)]
        margins = np.asarray([row[0] for row in margin_rows])
        if (not np.isfinite(margins).all() or np.min(margins) < -_ROOT_FEASIBILITY_TOLERANCE_RADIANS
                or any(not feasible(frame, projected[frame])
                       for frame in range(count))):
            return None, {'feasible': False, 'reason': 'smoothed_root_track_not_feasible',
                          'minimumMarginDegrees': float(np.rad2deg(np.nanmin(margins))),
                          'perFrameFeasibleSeedMinimumMarginDegrees': minimum_seed_margin,
                          'rejectedSmoothingProjectionCount': len(rejected_projection_margins),
                          'minimumRejectedSmoothingProjectionMarginDegrees': (
                              min(rejected_projection_margins, default=None)),
                          }
        translations = projected
    cyclic_differences = (np.diff(np.vstack((translations[-1:], translations)), axis=0)
                          if cyclic else np.diff(translations, axis=0))
    second_difference = ((np.roll(translations, 1, axis=0) - 2. * translations
                          + np.roll(translations, -1, axis=0)) if cyclic else
                         np.diff(translations, n=2, axis=0))
    smoothing_changed = bool(not provided_seed
                             and not np.array_equal(translations, seed_translations))
    report = {
        'feasible': True,
        'maxMagnitudeMeters': float(np.max(np.linalg.norm(translations, axis=1), initial=0.)),
        'maxAbsCorrectionXYZMeters': [
            float(np.max(np.abs(translations[:, axis]), initial=0.))
            for axis in range(3)
        ],
        'rmsMagnitudeMeters': float(np.sqrt(np.mean(np.sum(translations ** 2, axis=1)))),
        'maxStepMeters': float(np.max(np.linalg.norm(cyclic_differences, axis=1), initial=0.)),
        'maxSecondDifferenceMeters': float(np.max(np.linalg.norm(second_difference, axis=1), initial=0.)),
        'maxCorrectionSpeedMetersPerSecond': float(
            np.max(np.linalg.norm(cyclic_differences, axis=1), initial=0.) * fps),
        'maxCorrectionAccelerationMetersPerSecondSquared': float(
            np.max(np.linalg.norm(second_difference, axis=1), initial=0.) * fps * fps),
        'perFrameFeasibleSeedMinimumMarginDegrees': minimum_seed_margin,
        'rejectedSmoothingProjectionCount': len(rejected_projection_margins),
        'minimumRejectedSmoothingProjectionMarginDegrees': (
            min(rejected_projection_margins, default=None)),
        'cyclic': bool(cyclic),
        'smoothingChangedOffsets': smoothing_changed,
    }
    if smoothing_changed:
        # Retained only when smoothing actually moved the feasible track: this
        # is the seed the initializer may re-encode once if the smoothed
        # induced joint trajectory breaks the cycle boundary.
        report['perFrameFeasibleSeedOffsetsMeters'] = seed_translations.tolist()
    if provided_seed:
        report['providedSeedOffsets'] = True
    return translations, report


def _canonical_stance_heading_seed(rig, coordinates, contact_targets, execution, *,
                                   articulation_reference_out=None):
    """Encode canonical stance heading as a rigid root rotation and translation."""
    from .controlled_motion import canonical_stance_heading_target

    seed = np.asarray(coordinates, dtype=float)
    points = rig.decode(seed)
    target, report = canonical_stance_heading_target(
        points, rig.names, execution, contact_targets)
    if not report.get('required') or not report.get('applied'):
        return None, report
    pelvis = rig.names.index('pelvis')
    if rig.root != pelvis or rig.root not in rig.slots:
        return None, {**report, 'applied': False,
                      'reason': 'canonical_stance_rig_root_unavailable'}
    try:
        from .sequence_stabilization import frame_basis
        source_lateral = (points[:, rig.names.index('right_hip')]
                          - points[:, rig.names.index('left_hip')])
        target_lateral = (target[:, rig.names.index('right_hip')]
                          - target[:, rig.names.index('left_hip')])
        source_lateral[:, 1] = 0.
        target_lateral[:, 1] = 0.
        up = np.broadcast_to([0., 1., 0.], source_lateral.shape)
        source_basis = frame_basis(up, source_lateral)
        target_basis = frame_basis(up, target_lateral)
        rotation = np.einsum('fij,fkj->fik', target_basis, source_basis)
        source_root = points[:, pelvis]
        target_root = target[:, pelvis]
        translation = target_root - np.einsum('fij,fj->fi', rotation, source_root)
        rigid_target = (np.einsum('fij,fnj->fni', rotation, points)
                        + translation[:, None, :])
        rigid_error = float(np.max(np.abs(rigid_target - target), initial=0.))
        if not np.isfinite(rigid_error) or rigid_error > 1e-8:
            return None, {**report, 'applied': False,
                          'reason': 'canonical_stance_heading_not_rigid',
                          'maximumRigidTargetErrorMeters': rigid_error}
        root_world = rig.global_rotations(seed)[rig.root]
        corrected_world = np.einsum('fij,fjk->fik', rotation, root_world)
        encoded = seed.copy()
        encoded[:, :3] = target_root
        slot = rig.slots[rig.root]
        encoded[:, slot:slot + 3] = Rotation.from_matrix(
            corrected_world).as_rotvec()
        decoded = rig.decode(encoded)
        encode_error = float(np.max(np.abs(decoded - target), initial=0.))
    except (KeyError, TypeError, ValueError, IndexError):
        return None, {**report, 'applied': False,
                      'reason': 'canonical_stance_heading_seed_encoding_unavailable'}
    if not np.isfinite(encode_error) or encode_error > 1e-8:
        return None, {**report, 'applied': False,
                      'reason': 'canonical_stance_heading_seed_encoding_mismatch',
                      'maximumSeedEncodingErrorMeters': encode_error}
    # Preflight compares both vectors in the seeded body basis. Carry the
    # source articulation through the very same world-frame change, leaving
    # observed world pins, support normals and camera rays untouched.
    if articulation_reference_out is not None:
        articulation_reference_out[:] = (
            np.einsum('fij,fnj->fni', rotation, articulation_reference_out)
            + translation[:, None, :])
    return encoded, {
        **report,
        'seedEncodingApplied': True,
        'maximumSeedEncodingErrorMeters': encode_error,
        'seedEncoding': 'common_rigid_root_heading_and_translation',
    }


def _smooth_material_seed(rig, baseline, specs, offsets, encoded, deadline):
    """Reduce whole-body jerk with one common-root step through the planted chains."""
    count = len(offsets)
    if count < 4 or monotonic() >= deadline:
        return encoded
    points = rig.decode(encoded)
    # Each frame's closed-chain IK depends only on its own translation.
    # Three batched probes recover all diagonal blocks, including the knees:
    # smoothing the pelvis alone can amplify knee jitter near full extension.
    columns = []
    step = 1e-6
    for perturbation in step * np.eye(3):
        trial, _, _ = _encode_root_adjusted_pose(rig, baseline, specs, offsets + perturbation)
        if trial is None or monotonic() >= deadline:
            return encoded
        columns.append((rig.decode(trial) - points) / step)
    jacobian = block_diag(np.stack(columns, axis=-1).reshape(count, -1, 3), format='csr')
    # Match the fit's world-space third differences. Penalize displacement
    # from the feasible seed and keep the loop seam under dense admission.
    difference = diags([-1., 3., -3., 1.], [0, 1, 2, 3], shape=(count - 3, count))
    operator = kron(difference, eye(points[0].size), format='csr')
    slope = operator @ jacobian
    residual = operator @ points.ravel()
    delta = spsolve((slope.T @ slope + eye(3 * count)).tocsc(), -slope.T @ residual)
    proposal = offsets + delta.reshape(count, 3)
    if not np.isfinite(proposal).all() or np.max(np.abs(proposal)) > _ROOT_LIMIT_METERS:
        return encoded
    for frame, translation in enumerate(proposal):
        if monotonic() >= deadline:
            return encoded
        margins, knees = _frame_state(specs, frame, translation)
        if knees is None or not np.all(margins >= -_ROOT_FEASIBILITY_TOLERANCE_RADIANS):
            return encoded
    trial, _, _ = _encode_root_adjusted_pose(rig, baseline, specs, proposal)
    if trial is not None and np.linalg.norm(operator @ rig.decode(trial).ravel()) < np.linalg.norm(residual):
        return trial
    return encoded


def _smooth_plant_knees(specs, offsets, *, cyclic, deadline):
    """Reduce induced knee jitter while retaining the feasible planted chain."""
    original = np.asarray(offsets, dtype=float)
    if len(original) < 3 or not specs:
        return original
    rows = [_frame_state(specs, i, value)[1] for i, value in enumerate(original)]
    if any(row is None for row in rows):
        return original
    knees = np.stack(rows)
    source = np.stack([spec['knee'] for spec in specs], axis=1)
    if source.shape != knees.shape:
        return original
    before = float(np.linalg.norm(np.diff(knees, n=2, axis=0)))
    source_motion = float(np.linalg.norm(np.diff(source, n=2, axis=0)))
    if before <= 1.2 * source_motion:
        return original
    target = gaussian_filter1d(knees, 1., axis=0, mode='wrap' if cyclic else 'nearest')
    proposed = original.copy()
    bounds = [(-_ROOT_LIMIT_METERS, _ROOT_LIMIT_METERS)] * 3
    for frame in range(len(original)):
        if monotonic() >= deadline:
            return original

        def state(value):
            return _frame_state(specs, frame, value)

        def cost(value):
            _, points = state(value)
            if points is None:
                return 1e4 + float(np.sum((value - original[frame]) ** 2))
            return float(np.sum((points - target[frame]) ** 2)
                         + .05 * np.sum((value - original[frame]) ** 2))

        trial = minimize(cost, original[frame], method='SLSQP', bounds=bounds,
                         constraints=[{'type': 'ineq', 'fun': lambda value: state(value)[0]}],
                         options={'maxiter': 18, 'ftol': 1e-10, 'disp': False})
        margins, points = state(trial.x)
        if (points is not None and np.isfinite(trial.x).all()
                and np.min(margins) >= -1e-8 and cost(trial.x) < cost(original[frame])):
            proposed[frame] = trial.x
    final = [_frame_state(specs, i, value)[1] for i, value in enumerate(proposed)]
    if any(row is None for row in final):
        return original
    after = float(np.linalg.norm(np.diff(np.stack(final), n=2, axis=0)))
    return proposed if after < before else original


def native_floor_body_height_gauge(rig, points, reference, pinned, contact_targets, *,
                                   native_foot_geometry=None, side_axis_by_side=None,
                                   foot_scale=None, floor_y=None, rest_pitch_radians=None,
                                   cyclic=False, rigid_stationary_foot_rows=None, stationary_pair=None):
    """Per-frame vertical gauge that clears the calibrated native shoe from the floor.

    The floor gate samples the calibrated native shoe, so the producer must use
    exactly that mesh. Each frame's requirement is the smallest upward shift that
    lifts the deepest sole-ring vertex to ``floor_y`` at the frame's own contact
    target pose (pinned rows keep their joint target; released rows carry the
    registered placement). One rigid per-frame gauge (the maximum requirement of
    both feet) is returned: applying it to the whole body preserves every joint
    angle and bone length, and the free-foot clearance branch only handles the
    residual. Stationary material anchors stay on the floor because the shift is
    purely vertical and therefore leaves their horizontal world positions fixed.

    Returns ``None`` when the native mesh or floor is unavailable, which keeps
    candidates without calibrated native geometry on their existing path.
    """
    from .foot_geometry import shoe_vertices
    from .native_foot_geometry import validated_native_foot_geometry
    from .support_geometry import _NATIVE_SHOE_SOLE_RING_VERTICES

    geometry = validated_native_foot_geometry(native_foot_geometry)
    if (geometry is None or floor_y is None or foot_scale is None
            or side_axis_by_side is None):
        return None
    try:
        floor = float(floor_y)
        scale = float(foot_scale)
        axes = np.asarray(side_axis_by_side, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return None
    count = len(points)
    if (not np.isfinite(floor) or not np.isfinite(scale) or scale <= 0.
            or axes.shape != (count, 2, 3) or not np.isfinite(axes).all()):
        return None
    near, far = np.asarray(pinned, dtype=bool), np.asarray(contact_targets, dtype=float)
    if near.shape != (count, len(rig.names)) or far.shape != (count, len(rig.names), 3):
        return None
    if getattr(rig, 'offsets', None) is None:
        return None
    requirements, by_side = [], {}
    for side_index, side in enumerate(('left', 'right')):
        side_geometry = (geometry.get('sides') or {}).get(side)
        if side_geometry is None:
            return None
        ankle_i, toe_i = rig.names.index(f'{side}_ankle'), rig.names.index(f'{side}_foot')
        ankle_pin, toe_pin = near[:, ankle_i], near[:, toe_i]
        owned = ankle_pin | toe_pin
        fixed_length = float(np.linalg.norm(rig.offsets[toe_i]))
        source_vector = reference[:, toe_i] - reference[:, ankle_i]
        source_vector = (source_vector
                         / np.maximum(np.linalg.norm(source_vector, axis=1, keepdims=True), _EPS)
                         * fixed_length)
        rigid_rows = (rigid_stationary_foot_rows or {}).get(side)
        if rigid_rows is not None:
            # Same single shoe placement the root solve targets (see _make_specs).
            source_vector, rigid_mask = _rigid_stationary_foot_vectors(
                source_vector, np.asarray(rigid_rows, dtype=bool) & ankle_pin & ~toe_pin,
                far[:, ankle_i], axes[:, side_index], scale, side_geometry)
        else:
            rigid_mask = np.zeros(count, dtype=bool)
        if stationary_pair is not None and np.all(rigid_mask):
            source_vector = stationary_pair[:, side_index] * np.linalg.norm(source_vector, axis=1)[:, None]
        side_axis_rows = axes[:, side_index].copy()
        if np.any(rigid_mask):
            # Clearance of the rigid placement is measured on that placement's own
            # roll-free lateral axis, not the stale per-frame source axis.
            side_axis_rows[rigid_mask] = _flat_foot_lateral_axes(
                source_vector[rigid_mask], side_axis_rows[rigid_mask])
        source_ankle = np.asarray(points[:, ankle_i], dtype=float)
        source_toe = source_ankle + source_vector
        target_ankle = np.where(ankle_pin[:, None], far[:, ankle_i], source_ankle)
        target_toe = np.where(toe_pin[:, None], far[:, toe_i], source_toe)
        both, ankle_only, toe_only = ankle_pin & toe_pin, ankle_pin & ~toe_pin, toe_pin & ~ankle_pin
        target_toe[ankle_only] = target_ankle[ankle_only] + source_vector[ankle_only]
        target_ankle[toe_only] = target_toe[toe_only] - source_vector[toe_only]
        target_ankle, target_toe = _carry_contact_placement(
            source_ankle, source_toe, target_ankle, target_toe, owned,
            ankle_owned=ankle_pin, cyclic=cyclic)
        pitch = (rest_pitch_radians or {}).get(side)
        surface = shoe_vertices(
            target_ankle, target_toe, side_axis_rows, pitch, scale,
            native_geometry=side_geometry)
        lowest = np.min(surface[:, _NATIVE_SHOE_SOLE_RING_VERTICES, 1], axis=1)
        requirement = np.maximum(0., floor - lowest)
        if not np.isfinite(requirement).all():
            return None
        requirements.append(requirement)
        by_side[side] = {
            'maximumLiftMeters': float(np.max(requirement, initial=0.)),
            'liftedFrameCount': int(np.count_nonzero(requirement > 1e-9)),
        }
    requirement = np.max(np.stack(requirements, axis=1), axis=1)
    if cyclic and len(requirement) > 1:
        seam = max(float(requirement[0]), float(requirement[-1]))
        requirement = requirement.copy()
        requirement[0] = requirement[-1] = seam
    if not np.any(requirement > 1e-9):
        return None
    # A rigid gauge cannot satisfy two pinned feet with different native
    # requirements. Measure the float it would add to each pinned contact and
    # reject it above the same floor limit, rather than trading a hidden
    # penetration for an equally hidden lifted contact.
    from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS
    pinned_float = {}
    for side_index, side in enumerate(('left', 'right')):
        ankle_i, toe_i = rig.names.index(f'{side}_ankle'), rig.names.index(f'{side}_foot')
        rows = np.asarray(near[:, ankle_i] | near[:, toe_i], dtype=bool)
        pinned_float[side] = (float(np.max(
            requirement[rows] - requirements[side_index][rows], initial=0.))
            if np.any(rows) else 0.)
    maximum_pinned_float = max(pinned_float.values(), default=0.)
    return {
        'gauge': requirement,
        'admissible': bool(maximum_pinned_float <= PLAYBACK_FLOOR_LIMIT_METERS),
        'maximumPinnedSoleFloatMeters': maximum_pinned_float,
        'bySidePinnedSoleFloatMeters': pinned_float,
        'maximumLiftMeters': float(np.max(requirement)),
        'seamLiftMeters': float(requirement[0]) if cyclic else 0.,
        'bySide': by_side,
        'reference': 'calibrated_native_sole_floor_clearance',
    }



def _ankle_height_episodes(evidence, names, points):
    """Measured stationary ankle-height episodes from shared source evidence.

    One record per original episode, preserving the source side, joint and
    frame clock.  These are normal-axis obligations only: no world height and
    no tangential stationarity are asserted here.
    """
    from .contact_constraints import height_only_contact_contract
    count = len(points)
    try:
        episodes = height_only_contact_contract(points, evidence, names)['episodes']
    except (TypeError, ValueError, KeyError, AttributeError):
        return []
    result = []
    for episode in episodes:
        if not isinstance(episode, dict):
            continue
        joint_name = str(episode.get('observedJoint') or '')
        if joint_name not in names:
            continue
        try:
            start = int(episode['startFrame'])
            end = int(episode['endFrame'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        # A single frame carries no stationarity measurement; the shared
        # contract treats it the same way.  Longer unresolved runs become one
        # normal-axis obligation with a single height scalar.
        if end - start < 1 or not 0 <= start <= end < count:
            continue
        result.append({
            'side': str(episode.get('side')),
            'jointIndex': int(names.index(joint_name)),
            'startFrame': start,
            'endFrame': end,
            'source': episode.get('source'),
            'fixedHeightMeters': episode.get('fixedHeightMeters'),
        })
    return result


def _resolve_ankle_height_episodes(episodes, points):
    """Attach the one shared episode height measured on these keyframe points."""
    resolved = []
    values = np.asarray(points, dtype=float)
    for episode in episodes or []:
        record = dict(episode)
        joint = int(record['jointIndex'])
        start, end = int(record['startFrame']), int(record['endFrame'])
        if not (0 <= start <= end < len(values)):
            continue
        fixed = record.get('fixedHeightMeters')
        record['heightMeters'] = (float(fixed) if fixed is not None
                                  else float(np.mean(values[start:end + 1, joint, 1])))
        resolved.append(record)
    return resolved


def _ankle_height_episode_report(points, episodes):
    """Frame-wise signed residuals of each episode's shared scalar."""
    values = np.asarray(points, dtype=float)
    report = []
    for episode in episodes or []:
        record = dict(episode)
        joint = int(record['jointIndex'])
        start, end = int(record['startFrame']), int(record['endFrame'])
        height = record.get('heightMeters')
        if height is None or not (0 <= start <= end < len(values)):
            continue
        residual = values[start:end + 1, joint, 1] - float(height)
        record.update({
            'heightMeters': float(height),
            'frameCount': int(end - start + 1),
            'maxAbsResidualMeters': float(np.max(np.abs(residual), initial=0.)),
            'residualRangeMeters': float(np.ptp(residual)),
        })
        report.append(record)
    return report


def initialize_joint_plant_coordinates(rig, coordinates, pinned, contact_targets, *,
                                       trajectory_input_key=None,
                                       coupled_floor=None,
                                       articulation_reference, fps, cyclic=False, deadline,
                                       desired_world_foot_directions=None,
                                       pitch_authority_mask_by_side=None,
                                       pitch_trajectory_mask_by_side=None, floor_y=None,
                                       rest_pitch_radians=None, foot_scale=None,
                                       side_axis_by_side=None,
                                       native_foot_geometry=None,
                                       native_foot_tracks=None,
                                       native_foot_mirror_required=False,
                                       source_projection_constraint=None,
                                       region_observations=None,
                                       canonical_execution=None,
                                       native_fullsole_constraint_capture=None,
                                       capture_admission=None,
                                       diagnostic_stage_capture=None,
                                       failure_capture=None,
                                       root_track_offsets=None,
                                       inferred_ground_support=None,
                                       height_evidence=None,
                                       sole_plane_evidence=None,
                                       ankle_height_episodes=None):
    """Solve planted poses with bounded root travel and only supported-leg articulation."""
    baseline = np.asarray(coordinates, dtype=float)
    pins = np.asarray(pinned, dtype=bool)
    targets = np.asarray(contact_targets, dtype=float)
    reference = np.asarray(articulation_reference, dtype=float)
    if (baseline.ndim != 2 or pins.shape != (len(baseline), len(rig.names))
            or targets.shape != (len(baseline), len(rig.names), 3)
            or reference.shape != targets.shape):
        return None, {'feasible': False, 'reason': 'incompatible_initializer_inputs'}
    points = rig.decode(baseline)
    from .contact_constraints import (observed_sole_plane_mask,
                                      observed_sole_ground_mask)
    sole_evidence = (sole_plane_evidence if sole_plane_evidence is not None
                     else height_evidence)
    observed_sole_plane = observed_sole_plane_mask(
        sole_evidence, rig.names, len(points))
    # Lowest-sole-vertex transient targets may also use the bounded
    # occluded-heel toe tier. Flat-sole/material re-signing stays on the
    # visible plane mask below.
    observed_sole_ground = observed_sole_ground_mask(
        sole_evidence, rig.names, len(points))
    from .contact_constraints import fit_frame_full_sole_masks
    # The observed foot patch owns flat-sole state; only these frames may share
    # one rigid shoe placement per held run (see _rigid_stationary_foot_vectors).
    full_sole_rows = fit_frame_full_sole_masks(
        sole_evidence if isinstance(sole_evidence, dict) else {}, None, len(points))
    if ankle_height_episodes is None and height_evidence is not None:
        ankle_height_episodes = _ankle_height_episodes(
            height_evidence, rig.names, points)

    if inferred_ground_support is None and isinstance(native_foot_tracks, dict):
        # Identify mesh-derived stance coverage from its labelled episode
        # identity. Only inferred episodes are allowed to suppress the carried
        # world-height correction across a swing gap; observed native episodes
        # keep their existing placement continuity.
        inferred_ground_support = {}
        for side in ('left', 'right'):
            track = native_foot_tracks.get(side) or {}
            mask = np.zeros(len(points), dtype=bool)
            for episode in track.get('episodes') or []:
                anchor = str((episode or {}).get('anchorId') or '')
                if not anchor.startswith(('inferred-mesh-sole:',
                                          'inferred-qualified-stationary:')):
                    continue
                try:
                    start = int(episode['startFrame'])
                    end = int(episode['endFrame'])
                except (KeyError, TypeError, ValueError):
                    continue
                if 0 <= start <= end < len(points):
                    mask[start:end + 1] = True
            if np.any(mask):
                inferred_ground_support[side] = mask
        inferred_ground_support = inferred_ground_support or None

    def capture_failure(stage, coordinates, details=None):
        if callable(failure_capture):
            failure_capture(str(stage), np.asarray(coordinates, dtype=float).copy(),
                            deepcopy(details) if details is not None else {})

    canonical_heading_report = None
    native_floor_gauge = None
    if canonical_execution is not None:
        heading_targets = targets
        anchor_pair = _native_fullsole_track_mirror_pair(
            native_foot_tracks, len(points), native_foot_mirror_required)
        if anchor_pair is not None:
            from .native_foot_geometry import validated_native_foot_geometry
            validated_geometry = validated_native_foot_geometry(native_foot_geometry)
            if (validated_geometry is not None
                    and all(side in (validated_geometry.get('sides') or {})
                            for side in ('left', 'right'))):
                heading_targets = targets.copy()
                for side in ('left', 'right'):
                    target_world = np.asarray(
                        anchor_pair[side]['episode']['targetWorld'], dtype=float)
                    heading_targets[:, rig.names.index(f'{side}_foot')] = target_world
        reference = reference.copy()
        seeded, canonical_heading_report = _canonical_stance_heading_seed(
            rig, baseline, heading_targets, canonical_execution,
            articulation_reference_out=reference)
        if heading_targets is not targets and canonical_heading_report.get('required'):
            canonical_heading_report['headingReference'] = (
                'qualified_native_bilateral_fullsole_anchor_pair')
        if canonical_heading_report.get('required'):
            if seeded is None or not canonical_heading_report.get('applied'):
                capture_failure('canonical_stance_heading_seed', baseline,
                                canonical_heading_report)
                return None, {
                    'feasible': False,
                    'reason': canonical_heading_report.get(
                        'reason', 'canonical_stance_heading_seed_unavailable'),
                    'canonicalStanceHeadingSeed': canonical_heading_report,
                }
            baseline = seeded
            points = rig.decode(baseline)

    stationary_pair = _camera_stationary_pair(
        rig, points, desired_world_foot_directions, side_axis_by_side, full_sole_rows,
        pins, targets, native_foot_tracks, native_foot_mirror_required,
        source_projection_constraint, native_foot_geometry, foot_scale)
    native_floor_gauge = native_floor_body_height_gauge(
        rig, points, reference, pins, targets,
        native_foot_geometry=native_foot_geometry,
        side_axis_by_side=side_axis_by_side, foot_scale=foot_scale,
        floor_y=floor_y, rest_pitch_radians=rest_pitch_radians, cyclic=cyclic,
        rigid_stationary_foot_rows=full_sole_rows, stationary_pair=stationary_pair)
    if native_floor_gauge is not None and native_floor_gauge.get('admissible'):
        lift = np.asarray(native_floor_gauge['gauge'], dtype=float)
        # Rigid per-frame vertical gauge: every joint, the articulation
        # reference and every joint contact target move together, so joint
        # angles, bone lengths and pin offsets are unchanged. Only the world
        # height of the whole body changes, which is the under-constrained
        # reconstructed quantity the floor/support plane owns.
        baseline = np.array(baseline, dtype=float, copy=True)
        baseline[:, 1] += lift
        points = rig.decode(baseline)
        reference = np.array(reference, dtype=float, copy=True)
        reference[:, :, 1] += lift[:, None]
        targets = np.array(targets, dtype=float, copy=True)
        targets[:, :, 1] += lift[:, None]
        native_floor_gauge['maximumPinTargetLiftMeters'] = float(np.max(
            lift[:, None] * np.asarray(pins, dtype=float), initial=0.))

    fullsole = _native_fullsole_solver_constraints(
        rig, points, baseline, pins, targets,
        native_foot_tracks=native_foot_tracks,
        native_foot_geometry=native_foot_geometry,
        side_axis_by_side=side_axis_by_side, foot_scale=foot_scale,
        native_foot_mirror_required=native_foot_mirror_required,
        source_projection_constraint=source_projection_constraint, fps=fps)
    if canonical_heading_report is not None:
        fullsole['report']['canonicalStanceHeadingSeed'] = deepcopy(
            canonical_heading_report)
    def attach_material_constraints(candidate):
        """Merge fully anchored native point targets and solved coverage."""
        material = _native_material_point_solver_constraints(
            rig, points, baseline, pins, targets,
            native_foot_tracks=native_foot_tracks,
            excluded_pins=candidate['pins'],
            ankle_height_episodes=ankle_height_episodes)
        derived = np.zeros_like(np.asarray(pins, dtype=bool))
        if material['coverage']:
            derived = np.asarray(material['pins'], dtype=bool) & ~np.asarray(
                candidate['pins'], dtype=bool)
            if np.any(derived):
                candidate['targets'][derived] = material['targets'][derived]
                candidate['pins'] = np.asarray(candidate['pins'], dtype=bool) | derived
            solved_coverage = {}
            for source in (candidate['coverage'], material['coverage']):
                for side, entries in source.items():
                    solved_coverage.setdefault(side, []).extend(entries)
            candidate['solvedCoverage'] = solved_coverage
            candidate['report']['material'] = material['report']
        else:
            candidate['solvedCoverage'] = candidate['coverage']
        candidate['materialDerivedPins'] = derived
        candidate['materialCoverage'] = material['coverage']

    attach_material_constraints(fullsole)
    if fullsole['report'].get('reason'):
        capture_failure('native_fullsole_constraint_preflight', baseline,
                        fullsole['report'])
        return None, {'feasible': False, 'nativeFullsole': fullsole['report'],
                      'reason': fullsole['report']['reason']}

    def projection_track_copy(candidate):
        """Exact projector track copy for one solved candidate's coverage."""
        if not isinstance(native_foot_tracks, dict):
            return None
        return _native_tracks_without_solved_fullsole(
            native_foot_tracks, candidate['solvedCoverage'])

    def capture_native_stage(stage, stage_coordinates):
        """Capture every ownership mode; full-sole metrics apply only to its rows."""
        if not callable(diagnostic_stage_capture):
            return None
        postcheck = {'required': False, 'reason': 'no_fullsole_coverage'}
        if fullsole['coverage']:
            check_scale = foot_scale
            if check_scale is None:
                from .foot_geometry import foot_scale_from_pose
                check_scale = foot_scale_from_pose(points[0], rig.names)
            postcheck = _native_fullsole_encoded_check(
                rig, stage_coordinates, fullsole['coverage'], native_foot_tracks,
                native_foot_geometry, check_scale)
        diagnostic_stage_capture(
            str(stage), np.asarray(stage_coordinates, dtype=float).copy(), deepcopy(postcheck))
        return postcheck

    capture_native_stage('before_root_adjusted_pose_encode', baseline)

    def make_specs(candidate):
        # Transient support-plane targets must follow the same filtered tracks
        # the emitted projector will consume for this candidate, so solved
        # coverage changes (including the camera-yaw rebuild) cannot reopen the
        # model-versus-emit ownership split.
        native_projection_targets = _native_plane_projection_targets(
            rig.names, points, projection_track_copy(candidate),
            {'rig': rig, 'coordinates': baseline})
        result, report = _make_specs(
            rig.names, points, candidate['pins'], candidate['targets'], reference,
            desired_world_foot_directions=desired_world_foot_directions,
            pitch_authority_mask_by_side=pitch_authority_mask_by_side,
            pitch_trajectory_mask_by_side=pitch_trajectory_mask_by_side, cyclic=cyclic,
            floor_y=floor_y, rest_pitch_radians=rest_pitch_radians,
            foot_scale=foot_scale, side_axis_by_side=side_axis_by_side, fps=fps,
            direction_authority=getattr(rig, "source_direction_authority", None),
            native_projection_targets=native_projection_targets,
            ankle_height_episodes=ankle_height_episodes,
            observed_sole_plane=observed_sole_ground,
            rigid_stationary_foot_rows=full_sole_rows, stationary_pair=stationary_pair,
            fixed_foot_lengths={
                side: float(np.linalg.norm(rig.offsets[rig.names.index(f'{side}_foot')]))
                for side in ('left', 'right')
                if f'{side}_foot' in rig.names},
            native_foot_geometry=native_foot_geometry,
            inferred_ground_support=inferred_ground_support)
        report['observedSolePlaneFrameCount'] = int(observed_sole_plane.sum())
        report['observedToeSupportFrameCount'] = int(
            np.count_nonzero(observed_sole_ground & ~observed_sole_plane))
        if result and native_projection_targets:
            from .contact_heel_repair import _encode_targets
            from .contact_interpolation import project_supported_material_contact
            from .support_geometry import _native_side_axes_for_coordinates as material_side_axes
            from .supported_contact_rig import _episode_targets, _material_points
            tracks = projection_track_copy(candidate)
            baseline_axes = material_side_axes(
                rig, baseline, {'_nativeFootMaterialTracks': tracks})
            baseline_world = rig.global_rotations(baseline)
            local_axes = {side: np.einsum('fji,fj->fi',
                baseline_world[rig.names.index(f'{side}_foot')], axes)
                for side, axes in baseline_axes.items()}
            moving = [index for spec in result for index in spec['indices'][1:]]
            by_frame = [[] for _ in points]
            for side, entries in native_projection_targets.items():
                for entry in entries:
                    for frame in entry['rows']:
                        by_frame[frame].append((side, entry['episode']))

            def project_emitted(frame, translation, target_points):
                if not by_frame[frame]:
                    return target_points
                q = baseline[frame:frame + 1].copy()
                q[:, :3] += translation
                q = _encode_targets(rig, q, target_points, moving)
                if q is None:
                    return None
                world = rig.global_rotations(q)
                axes = {side: world[rig.names.index(f'{side}_foot')] @ values[frame]
                        for side, values in local_axes.items()}
                source = rig.decode(q)
                emitted = source.copy()
                for side, episode in by_frame[frame]:
                    knee, ankle, toe = (rig.names.index(f'{side}_{part}')
                                        for part in ('knee', 'ankle', 'foot'))
                    material = _material_points(source[:, ankle], source[:, toe], axes[side], episode)
                    try:
                        new_ankle, new_toe, _, _ = project_supported_material_contact(
                            source[:, knee], source[:, ankle], source[:, toe], material,
                            _episode_targets(episode, material), axes[side], side)
                    except ValueError:
                        return None
                    emitted[:, ankle], emitted[:, toe] = new_ankle, new_toe
                return emitted

            for spec in result:
                spec['projectEmittedPoints'] = project_emitted
        return result, report

    specs, preflight = make_specs(fullsole)
    if not specs and source_projection_constraint is not None:
        failed_side = next((side for side in ('left', 'right')
                            if preflight.get('reason') ==
                            f'{side}_contact_target_changes_source_foot_pose'), None)
        camera_report = fullsole['report'].get('sourceCameraYaw') or {}
        camera_side = (camera_report.get('bySide') or {}).get(failed_side) or {}
        proposed_yaw = (fullsole['report'].get('sides') or {}).get(
            failed_side, {}).get('appliedCameraYawRadians')
        if (failed_side is not None and camera_side.get('available') is True
                and proposed_yaw is not None):
            # The camera-ray optimum is only a proposal. Re-run the existing
            # downstream articulation preflight without that inferred yaw; the
            # source-preserving material rotation remains subject to all normal
            # full-sole, root, and joint limits.
            source_preserving = _native_fullsole_solver_constraints(
                rig, points, baseline, pins, targets,
                native_foot_tracks=native_foot_tracks,
                native_foot_geometry=native_foot_geometry,
                side_axis_by_side=side_axis_by_side, foot_scale=foot_scale,
                native_foot_mirror_required=native_foot_mirror_required,
                source_projection_constraint=None, fps=fps)
            # A rejected camera yaw rebuilds the full-sole constraints, so
            # re-merge the native point targets against the rebuilt pins before
            # the source-preserving preflight consumes them.
            attach_material_constraints(source_preserving)
            source_specs, source_preflight = make_specs(source_preserving)
            if source_specs:
                source_preserving['report']['sourceCameraYawRejected'] = {
                    'side': failed_side,
                    'reason': 'source_articulation_pose_bound',
                    'proposedYawRadians': float(proposed_yaw),
                    'proposedCameraReport': camera_report,
                    'proposedPreflight': preflight.get('preflight', {}).get(failed_side),
                }
                fullsole = source_preserving
                specs, preflight = source_specs, source_preflight
    if not specs:
        capture_failure('source_articulation_preflight', baseline, preflight)
        return None, {'feasible': False, **preflight}
    if (callable(native_fullsole_constraint_capture)
            and fullsole.get('solvedCoverage')):
        # Material-point seed pins place the initializer's closed chain on the
        # stored playback anchor. They must not become fit endpoint pins: the
        # fit keeps the calibrated actual-shoe material-point residual so
        # legal foot rotation about that point stays free for the observed
        # camera rays. The strict keyframe-stationary acceptance authority is
        # the same source anchor, so the exact rows are carried through the
        # handoff as material-anchor projection ownership: the final fit
        # output re-applies the emitted placement instead of letting the
        # optimizer leave the strict keys unowned after initialization.
        material_seed_pins = np.asarray(
            fullsole.get('materialDerivedPins')
            if fullsole.get('materialDerivedPins') is not None
            else np.zeros(np.asarray(pins, dtype=bool).shape, dtype=bool),
            dtype=bool)
        handoff_pins = (np.asarray(fullsole['pins'], dtype=bool)
                        & ~np.asarray(pins, dtype=bool) & ~material_seed_pins)
        orientation_targets = {}
        for side, orientation in fullsole['orientations'].items():
            frames = np.asarray(orientation['frames'], dtype=int)
            world_rotations = np.asarray(orientation['worldRotations'], dtype=float)
            local_axes = np.asarray(orientation['localMaterialAxes'], dtype=float)
            orientation_targets[side] = {
                'frames': frames.copy(),
                'sideAxes': np.einsum('fij,fj->fi', world_rotations, local_axes),
                'worldRotations': world_rotations.copy(),
                'localMaterialAxes': local_axes.copy(),
                'rollOnly': np.asarray(
                    orientation.get('rollOnly', np.zeros(len(frames), dtype=bool)),
                    dtype=bool).copy(),
            }
            if 'localSoleNormals' in orientation:
                orientation_targets[side]['localSoleNormals'] = np.asarray(
                    orientation['localSoleNormals'], dtype=float).copy()
        native_fullsole_constraint_capture({
            'pinned': handoff_pins.copy(),
            'materialSeedPins': material_seed_pins.copy(),
            'targets': np.asarray(fullsole['targets'], dtype=float).copy(),
            'orientationTargets': orientation_targets,
            'materialSeedPinnedFrameCount': int(np.count_nonzero(
                material_seed_pins)),
        })
    material_trajectory_owned = bool(
        fullsole['materialCoverage'] and native_foot_geometry is not None
        and floor_y is not None)
    if material_trajectory_owned:
        # Native material transitions have one trajectory owner even when a
        # root-only prefix happens to be feasible. Do not select incompatible
        # keys first and wait for a later floor/contact repair to reject them.
        offsets, root_report = None, {'reason': 'single_material_trajectory_owner'}
    else:
        offsets, root_report = _root_track(
            specs, len(points), deadline, cyclic, fps,
            seed_offsets=root_track_offsets)
    coupled_encoded = None
    if material_trajectory_owned:
        from .supported_contact_rig import project_supported_native_foot_coordinates
        from .foot_geometry import foot_scale_from_pose

        def solver_orientations(orientations):
            # The coupled hard-contract restoration places full-sole keys; its
            # roll-only forefoot/heel rows are fit guidance and must not add a
            # nonlinear projection to every hard probe.  The fit receives and
            # enforces them from the full orientation handoff below.
            filtered = {}
            for side, values in (orientations or {}).items():
                frames = np.asarray(values.get('frames', ()), dtype=int)
                roll = values.get('rollOnly')
                if roll is None:
                    filtered[side] = values
                    continue
                keep = ~np.asarray(roll, dtype=bool)
                if not np.any(keep):
                    continue
                filtered[side] = {
                    key: (value[keep] if isinstance(value, np.ndarray)
                          and value.shape[:1] == frames.shape else value)
                    for key, value in values.items()
                    if key != 'rollOnly'
                }
            return filtered

        coupled_orientations = solver_orientations(fullsole['orientations'])

        # The coupled solve releases the material seed pins below. Only
        # full soles are already placed, so the projector still owns the
        # remaining anchored points throughout the solve, including release.
        coupled_projection = _native_tracks_without_solved_fullsole(
            native_foot_tracks, fullsole['coverage'])

        def project_material_seed(value, trajectory_tracks=None):
            projection = deepcopy(coupled_projection)
            if trajectory_tracks is not None:
                # Only the coupled owner may revise explicitly inferred anchor
                # placement; binding, observations and plane authority stay put.
                for side in ('left', 'right'):
                    selected = {
                        entry['anchorId']: entry['targetWorld']
                        for entry in trajectory_tracks.get(side, {}).get('episodes', [])
                        if str(entry.get('anchorId', '')).startswith('inferred-')
                        and entry.get('worldXyzObserved') is not True
                        and 'targetWorld' in entry}
                    for entry in projection.get(side, {}).get('episodes', []):
                        if entry.get('anchorId') in selected:
                            entry['targetWorld'] = selected[entry['anchorId']]
            projected = project_supported_native_foot_coordinates(
                rig, value, projection, {},
                current_knee_pivot=True, joint_pins=pins)
            if coupled_orientations:
                projected = _encode_native_fullsole_material_twists(
                    rig, projected, coupled_orientations)
            return projected

        seed_encoded = None
        if np.any(fullsole['pins'] & ~pins):
            # The observed solver pins derived full-sole ankle/toe targets on
            # the raw source pose, which is a much harder start than the
            # closed-chain root track. Seed the coupled solve from that track
            # (plus the same material twist and free-foot floor clearance the
            # non-coupled path owns) when it is available in bounded time.
            try:
                from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS
                seed_budget = min(deadline, monotonic() + min(
                    30., max(5., (deadline - monotonic()) * .15)))
                seed_specs = _stationary_gap_seed_specs(
                    rig, specs, fullsole, region_observations, fps)
                seed_offsets, _ = _root_track(
                    seed_specs, len(points), seed_budget, cyclic, fps,
                    seed_offsets=root_track_offsets,
                    continuation_only=True, temporal_smoothing=False)
                if seed_offsets is not None:
                    seed_encoded, _, _ = _encode_root_adjusted_pose(
                        rig, baseline, seed_specs, seed_offsets)
                    if seed_encoded is not None and root_track_offsets is None:
                        seed_encoded = _smooth_material_seed(
                            rig, baseline, seed_specs, seed_offsets, seed_encoded, seed_budget)
                    if seed_encoded is not None and fullsole['orientations']:
                        seed_encoded = _encode_native_fullsole_material_twists(
                            rig, seed_encoded, fullsole['orientations'])
                    if seed_encoded is not None:
                        from .contact_interpolation import refresh_contact_foot_tracks
                        from .support_geometry import _native_side_axes_for_coordinates
                        seed_points = rig.decode(seed_encoded)
                        seed_axes = _native_side_axes_for_coordinates(
                            rig, seed_encoded,
                            {'_nativeFootMaterialTracks': native_foot_tracks})
                        seed_tracks = refresh_contact_foot_tracks(
                            rig, seed_points, native_foot_tracks, side_axes=seed_axes)
                        seed_encoded, _ = _free_foot_playback_clearance(
                            rig, seed_encoded, seed_tracks, native_foot_geometry,
                            (foot_scale if foot_scale is not None
                             else foot_scale_from_pose(points[0], rig.names)),
                            floor_y, rest_pitch_radians, cyclic,
                            limit=PLAYBACK_FLOOR_LIMIT_METERS,
                            pins=fullsole['pins'],
                            source_projection_constraint=None,
                            articulation_reference=reference, fps=fps,
                            deadline=seed_budget)
            except (TimeoutError, KeyError, TypeError, ValueError, IndexError,
                    AttributeError, FloatingPointError):
                seed_encoded = None
        solver_pins = (np.asarray(fullsole['pins'], dtype=bool)
                       & ~np.asarray(fullsole['materialDerivedPins'], dtype=bool))
        if (region_observations and region_observations.get('stationaryTorsoBench')
                and (canonical_execution or {}).get('legs') == 'mirrored'):
            region_observations = {**region_observations, 'mirroredLegs': True}
        coupled_encoded, offsets, coupled_report = _coupled_material_seed(
            rig, baseline, specs, fullsole['materialCoverage'],
            solver_pins, fullsole['targets'],
            projection_pins=pins, trajectory_input_key=trajectory_input_key,
            seed_coordinates=seed_encoded,
            fullsole_orientations=coupled_orientations, capture_admission=capture_admission,
            geometry=native_foot_geometry,
            scale=(foot_scale if foot_scale is not None
                   else foot_scale_from_pose(points[0], rig.names)),
            floor_y=floor_y, deadline=deadline, project=project_material_seed,
            root_prefix=root_report.get('feasiblePrefixOffsetsMeters', ()),
            ankle_height_episodes=ankle_height_episodes,
            projection_tracks=coupled_projection, cyclic=cyclic,
            playback_tracks=native_foot_tracks,
            region_observations=region_observations, fps=fps)
        root_report = {**coupled_report, 'endpointSeedAttempt': root_report}
        if coupled_encoded is not None:
            native_foot_tracks = coupled_report['trajectoryContactTracks']
            for coverage_name in ('coverage', 'materialCoverage'):
                for side, entries in fullsole[coverage_name].items():
                    revised = {
                        episode['anchorId']: episode for episode in
                        native_foot_tracks.get(side, {}).get('episodes', [])}
                    for entry in entries:
                        episode = entry['episode']
                        anchor = str(episode.get('anchorId', ''))
                        if (anchor.startswith('inferred-') and anchor in revised
                                and episode.get('worldXyzObserved') is not True):
                            entry['episode'] = {**episode,
                                'targetWorld': revised[anchor]['targetWorld']}
    if offsets is None:
        capture_failure('root_track', baseline, {'preflight': preflight, 'root': root_report})
        return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                      'nativeFloorBodyHeightGauge': native_floor_gauge}
    # Root-only smoothing would invalidate the jointly solved foot orientation.
    # Temporal acceptance below still evaluates the complete emitted trajectory.
    smoothed_offsets = (offsets if coupled_encoded is not None else
                        _smooth_plant_knees(specs, offsets, cyclic=cyclic, deadline=deadline))
    root_report['kneeTemporalAdjusted'] = not np.array_equal(smoothed_offsets, offsets)
    offsets = smoothed_offsets
    if monotonic() >= deadline:
        raise TimeoutError('joint plant encoding exceeded deadline')
    if coupled_encoded is not None:
        encoded, initialized = coupled_encoded, rig.decode(coupled_encoded)
        margins = np.empty((len(points), 2 * len(specs)))
        for index, spec in enumerate(specs):
            hip, knee, ankle, toe = spec['indices']
            knee_angle = angles(initialized[:, hip], initialized[:, knee], initialized[:, ankle])
            ankle_angle = angles(initialized[:, knee], initialized[:, ankle], initialized[:, toe])
            margins[:, 2 * index] = np.minimum(
                knee_angle - spec['kneeLower'], spec['kneeUpper'] - knee_angle)
            margins[:, 2 * index + 1] = (
                spec['ankleTolerance'] - np.deg2rad(_INTERIOR_MARGIN_DEGREES)
                - np.abs(ankle_angle - spec['referenceAnkleAngle']))
    else:
        encoded, initialized, margins = _encode_root_adjusted_pose(rig, baseline, specs, offsets)
    if monotonic() >= deadline:
        raise TimeoutError('joint plant encoding exceeded deadline')
    if encoded is None:
        capture_failure('root_adjusted_pose_encode', baseline,
                        {'preflight': preflight, 'root': root_report})
        return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                      'reason': 'closed_chain_encoding_failed'}
    capture_native_stage('after_root_adjusted_pose_encode', encoded)
    if native_foot_tracks is not None and coupled_encoded is None:
        from .supported_contact_rig import project_supported_native_foot_coordinates
        # Observed joint pins own joint positions: the projector keeps every
        # pinned ankle/knee bit-exact and applies only the material-patch
        # orientation authority on those rows (the dedicated full-sole solver
        # above already skips pinned rows by contract).
        encoded = project_supported_native_foot_coordinates(
            rig, encoded, projection_track_copy(fullsole),
            {}, current_knee_pivot=True, joint_pins=pins)
    capture_native_stage('after_native_track_projection', encoded)
    if fullsole['orientations'] and coupled_encoded is None:
        encoded = _encode_native_fullsole_material_twists(
            rig, encoded, fullsole['orientations'])
        if encoded is None:
            capture_failure('native_fullsole_material_twist_encode', baseline,
                            {'preflight': preflight, 'root': root_report,
                             'nativeFullsole': fullsole['report']})
            return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                          'nativeFullsole': fullsole['report'],
                          'reason': 'native_fullsole_material_twist_encoding_failed'}
    captured_postcheck = capture_native_stage(
        'after_native_fullsole_material_twist_encode', encoded)
    actual = rig.decode(encoded)
    material_check = None
    if np.any(fullsole['materialDerivedPins']):
        from .foot_geometry import foot_scale_from_pose
        material_check = _native_material_seed_check(
            rig, encoded, fullsole['materialCoverage'], native_foot_geometry,
            foot_scale if foot_scale is not None else foot_scale_from_pose(points[0], rig.names))
        if not material_check['passed']:
            capture_failure('native_material_anchor_postcheck', encoded,
                            {'preflight': preflight, 'root': root_report,
                             'nativeMaterial': material_check})
            return None, {'feasible': False, 'preflight': preflight,
                          'root': root_report,
                          'nativeFullsole': {
                              **fullsole['report'], 'materialPostcheck': material_check},
                          'reason': 'native_material_anchor_postcheck_failed'}
    fullsole_check = None
    if fullsole['coverage']:
        check_scale = foot_scale
        if check_scale is None:
            from .foot_geometry import foot_scale_from_pose
            check_scale = foot_scale_from_pose(points[0], rig.names)
        fullsole_check = (captured_postcheck if captured_postcheck is not None else
                          _native_fullsole_encoded_check(
                              rig, encoded, fullsole['coverage'], native_foot_tracks,
                              native_foot_geometry, check_scale))
        if not fullsole_check['passed']:
            capture_failure('native_fullsole_postcheck', encoded,
                            {'preflight': preflight, 'root': root_report,
                             'nativeFullsole': fullsole_check})
            return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                          'nativeFullsole': {
                              **fullsole['report'], 'postcheck': fullsole_check},
                          'reason': 'native_fullsole_postcheck_failed'}
    playback_tracks = native_foot_tracks
    if isinstance(native_foot_tracks, dict):
        # The stored track frame was bound before the closed-chain solve. The
        # renderers sample the serialized frame, so refresh directions and side
        # axes to this encoded pose before judging or repairing playback
        # geometry. Episode identity, offsets and targets are unchanged.
        try:
            from .contact_interpolation import refresh_contact_foot_tracks
            from .support_geometry import _native_side_axes_for_coordinates
            current_axes = _native_side_axes_for_coordinates(
                rig, encoded, {'_nativeFootMaterialTracks': native_foot_tracks})
            playback_tracks = refresh_contact_foot_tracks(
                rig, actual, native_foot_tracks, side_axes=current_axes)
        except (KeyError, TypeError, ValueError, IndexError):
            playback_tracks = native_foot_tracks
    free_foot_clearance = None
    if (coupled_encoded is None and floor_y is not None
            and isinstance(native_foot_tracks, dict)):
        from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS
        if monotonic() >= deadline:
            raise TimeoutError('joint plant free-foot clearance exceeded deadline')
        encoded, free_foot_clearance = _free_foot_playback_clearance(
            rig, encoded, playback_tracks, native_foot_geometry, foot_scale,
            floor_y, rest_pitch_radians, cyclic, limit=PLAYBACK_FLOOR_LIMIT_METERS,
            pins=pins,
            source_projection_constraint=source_projection_constraint,
            articulation_reference=reference, fps=fps, deadline=deadline)
        if free_foot_clearance is not None:
            actual = rig.decode(encoded)
            correction = np.linalg.norm((actual - targets)[pins], axis=-1)
            if float(np.max(correction, initial=0.)) > 1e-5:
                capture_failure('free_foot_clearance_contact_drift', encoded,
                                {'maximumContactErrorMeters': float(np.max(correction, initial=0.))})
                return None, {'feasible': False, 'preflight': preflight,
                              'root': root_report,
                              'reason': 'free_foot_clearance_contact_drift',
                              'maximumContactErrorMeters': float(np.max(correction, initial=0.))}
    capture_native_stage('after_free_foot_playback_clearance', encoded)
    from .physical_validation import hinge_direction_events
    hinge_events = [] if coupled_encoded is not None else hinge_direction_events(
        actual, rig.names, reference, fps=fps,
        direction_authority=getattr(rig, 'source_direction_authority', None))
    if hinge_events:
        capture_failure('source_hinge_plane_postcheck', encoded,
                        {'hingeEvents': hinge_events, 'preflight': preflight,
                         'root': root_report})
        return None, {'feasible': False, 'reason': 'source_hinge_plane_postcheck_failed',
                      'hingeEvents': hinge_events, 'preflight': preflight, 'root': root_report}
    contact_error = np.linalg.norm((actual - targets)[pins], axis=-1)
    if not np.isfinite(actual).all() or np.max(contact_error, initial=0.) > 1e-5:
        capture_failure('exact_contact_postcheck', encoded,
                        {'preflight': preflight, 'root': root_report,
                         'maximumContactErrorMeters': float(np.max(contact_error, initial=0.))})
        return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                      'reason': 'exact_contact_postcheck_failed',
                      'maximumContactErrorMeters': float(np.max(contact_error, initial=0.))}
    if floor_y is not None:
        if monotonic() >= deadline:
            raise TimeoutError('joint plant material-floor validation exceeded deadline')
        from .controlled_motion import _sampling_payload
        from .foot_geometry import _sample_material_foot_geometry, shoe_vertices
        from .rig_playback import PLAYBACK_FLOOR_LIMIT_METERS, sample_rig
        floor_side_axes = np.asarray(side_axis_by_side, dtype=float).copy()
        if floor_side_axes.shape != (len(actual), 2, 3):
            return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                          'reason': 'native_floor_side_axes_unavailable'}
        if native_foot_tracks is not None:
            from .support_geometry import _native_side_axes_for_coordinates
            try:
                current_axes = _native_side_axes_for_coordinates(
                    rig, encoded, {'_nativeFootMaterialTracks': native_foot_tracks})
            except (KeyError, TypeError, ValueError) as error:
                return None, {'feasible': False, 'preflight': preflight, 'root': root_report,
                              'reason': f'native_floor_side_axes_unavailable:{error}'}
            for side_index, side in enumerate(('left', 'right')):
                if side in current_axes:
                    floor_side_axes[:, side_index] = current_axes[side]
        frame_rows = []
        for frame_points, axes in zip(actual, floor_side_axes):
            frame_rows.append({
                'joints': dict(zip(rig.names, frame_points.tolist())),
                'boneSides': {
                    f'{side}_ankle->{side}_foot': axes[side_index].tolist()
                    for side_index, side in enumerate(('left', 'right'))
                },
            })
        sample_count = len(actual) * 4 if cyclic else max(1, (len(actual) - 1) * 4 + 1)
        cursors = np.arange(sample_count, dtype=float) / 4.
        sampling_payload = _sampling_payload(rig, encoded)
        playback_axes = None
        playback_geometry = None
        floor_playback_fallback = None
        if native_foot_geometry is not None:
            from .native_foot_geometry import validated_native_foot_geometry
            playback_geometry = validated_native_foot_geometry(native_foot_geometry)
        if isinstance(native_foot_tracks, dict) and playback_geometry is not None:
            # Measure the same contact-corrected path the renderer plays, and
            # let the sampler report its current-pose material side axes. A raw
            # Hermite sample would judge a different physical sole than the
            # exported contact sampling.
            from .foot_geometry import foot_scale_from_pose
            sampling_payload['contactFootTracks'] = playback_tracks
            sampling_payload['_nativeFootGeometryForSampling'] = playback_geometry
            sampling_payload['_nativeFootScaleForSampling'] = (
                float(foot_scale) if foot_scale is not None
                else float(foot_scale_from_pose(actual[0], rig.names)))
            try:
                sampled, playback_axes = sample_rig(
                    sampling_payload, cursors, wrap=cyclic, return_side_axes=True)
            except (KeyError, TypeError, ValueError, IndexError) as error:
                # Seed-only native tracks may not be complete playback tracks;
                # measure the raw interpolated sole and report the fallback
                # instead of failing the whole initializer on an optional cache.
                sampling_payload.pop('contactFootTracks', None)
                sampled = sample_rig(sampling_payload, cursors, wrap=cyclic)
                playback_axes = None
                floor_playback_fallback = f'{type(error).__name__}: {error}'
        else:
            sampled = sample_rig(sampling_payload, cursors, wrap=cyclic)
        geometry_payload = {
            'frames': frame_rows, 'jointNames': list(rig.names),
            'footRestPitchRadians': rest_pitch_radians,
            'renderFloorY': float(floor_y), 'loop': {'enabled': bool(cyclic)},
        }
        if native_foot_geometry is not None:
            geometry_payload['nativeFootGeometry'] = native_foot_geometry
        geometry = _sample_material_foot_geometry(geometry_payload, cursors, sampled)
        floor_violations = {}
        sole_plane_errors = {}
        first = np.floor(cursors).astype(int) % len(actual)
        last = np.ceil(cursors).astype(int) % len(actual)
        from .foot_geometry import foot_scale_from_pose
        material_scale = float(foot_scale) if foot_scale is not None else foot_scale_from_pose(actual[0], rig.names)
        for side in ('left', 'right'):
            if side not in geometry:
                continue
            ankle_i, toe_i = rig.names.index(f'{side}_ankle'), rig.names.index(f'{side}_foot')
            floor_axes = (playback_axes.get(side)
                          if isinstance(playback_axes, dict) and side in playback_axes
                          else geometry[side]['lateral'])
            surface = shoe_vertices(
                sampled[:, ankle_i], sampled[:, toe_i], floor_axes,
                (float(rest_pitch_radians[side]) if side in (rest_pitch_radians or {}) else None),
                material_scale, orientation=geometry[side].get('orientation'),
                native_geometry=geometry[side].get('nativeGeometry'))
            penetration = max(0., float(floor_y) - float(np.min(surface[:, :, 1])))
            floor_violations[side] = penetration
            active = (observed_sole_ground[first, toe_i]
                      & observed_sole_ground[last, toe_i])
            sole_plane_errors[side] = float(np.max(np.abs(
                surface[active, :, 1].min(axis=1) - float(floor_y)), initial=0.))
        maximum_floor_penetration = max(floor_violations.values(), default=0.)
        maximum_sole_plane_error = max(sole_plane_errors.values(), default=0.)
        # A vertical gauge that clears the deepest foot must not silently lift a
        # genuinely owned contact. Measure the signed sole clearance on every
        # pinned side/frame instead of only the non-penetration limit.
        pinned_clearance = {}
        for side_index, side in enumerate(('left', 'right')):
            if side not in geometry:
                continue
            ankle_i, toe_i = rig.names.index(f'{side}_ankle'), rig.names.index(f'{side}_foot')
            surface = shoe_vertices(
                actual[:, ankle_i], actual[:, toe_i], floor_side_axes[:, side_index],
                (float(rest_pitch_radians[side]) if side in (rest_pitch_radians or {}) else None),
                material_scale, native_geometry=(native_foot_geometry or {}).get('sides', {}).get(side)
                or geometry[side].get('nativeGeometry'))
            clearance = np.min(surface[:, :, 1], axis=1) - float(floor_y)
            owned_rows = np.asarray(pins[:, ankle_i] | pins[:, toe_i], dtype=bool)
            pinned_clearance[side] = (float(np.max(clearance[owned_rows], initial=0.))
                                      if np.any(owned_rows) else 0.)
        floor_report = {
            'required': True,
            'evaluatedSides': list(floor_violations),
            'sampleCount': int(len(cursors)),
            'maximumSurfacePenetrationMeters': maximum_floor_penetration,
            'limitMeters': PLAYBACK_FLOOR_LIMIT_METERS,
            'bySideMeters': floor_violations,
            'observedSolePlaneErrorBySideMeters': sole_plane_errors,
            'maximumObservedSolePlaneErrorMeters': maximum_sole_plane_error,
            'bySidePinnedSoleClearanceMeters': pinned_clearance,
            'maximumPinnedSoleClearanceMeters': max(pinned_clearance.values(), default=0.),
            'passed': (bool(floor_violations)
                       and max(maximum_floor_penetration, maximum_sole_plane_error)
                       <= PLAYBACK_FLOOR_LIMIT_METERS),
            'needsPlaybackFloorRefinement': (
                max(maximum_floor_penetration, maximum_sole_plane_error)
                > PLAYBACK_FLOOR_LIMIT_METERS),
            'playbackSamplingFallback': floor_playback_fallback,
        }
    else:
        floor_report = {'required': False, 'passed': True,
                        'sampleCount': 0, 'bySideMeters': {},
                        'needsPlaybackFloorRefinement': False}

    knee_margins = margins[:, 0::2]
    ankle_margins = margins[:, 1::2]
    for side_index, spec in enumerate(specs):
        preflight['feet'][spec['side']].update({
            'minimumKneeMarginDegrees': float(np.rad2deg(np.min(knee_margins[:, side_index]))),
            'minimumAnkleMarginDegrees': float(np.rad2deg(np.min(ankle_margins[:, side_index]))),
        })
    # A coupled path has already been admitted with these precise anchors.
    # Refresh derived frames, but do not realign, resign, or level it afterward.
    native_material_tracks = playback_tracks if coupled_encoded is not None else None
    inferred_target_resign = None
    if (coupled_encoded is None and isinstance(native_foot_tracks, dict)
            and native_foot_tracks.get('version') == 2
            and native_foot_geometry is not None):
        try:
            from .contact_interpolation import (refresh_contact_foot_tracks,
                                                resign_inferred_material_targets)
            from .foot_geometry import (foot_scale_from_pose,
                                        _sample_material_foot_geometry)
            resign_scale = (float(foot_scale) if foot_scale is not None
                            else float(foot_scale_from_pose(actual[0], rig.names)))
            resign_payload = {
                'frames': [{'joints': dict(zip(rig.names, row))} for row in actual],
                'jointNames': list(rig.names),
                'footRestPitchRadians': rest_pitch_radians or {},
                'renderFloorY': floor_y,
                'loop': {'enabled': bool(cyclic)},
                'nativeFootGeometry': native_foot_geometry,
            }
            resign_geometry = _sample_material_foot_geometry(
                resign_payload, np.arange(len(actual), dtype=float), actual)
            resign_axes = {side: frame['lateral']
                           for side, frame in resign_geometry.items()
                           if side in ('left', 'right')}
            # The stored direction keyframes were captured before the
            # closed-chain solve. Re-derive them (and the transported side
            # axes) from the exact emitted pose first, otherwise playback
            # interpolates the pre-fit foot rotation between solved keys and
            # reintroduces the source twitch as subframe ankle-height bob.
            # Side axes must use the same material-frame transport the
            # serialized playback reads; a pose-only fallback would give the
            # legacy sampler a different shoe basis between keys.
            from .support_geometry import _native_side_axes_for_coordinates
            emitted_axes = _native_side_axes_for_coordinates(
                rig, encoded, {'_nativeFootMaterialTracks': native_foot_tracks})
            if emitted_axes is None:
                emitted_axes = resign_axes
            from .contact_interpolation import refresh_native_contact_side_axes
            playback_tracks = refresh_contact_foot_tracks(
                rig, actual, native_foot_tracks)
            playback_tracks = refresh_native_contact_side_axes(
                playback_tracks, emitted_axes)
            native_material_tracks, inferred_target_resign = (
                resign_inferred_material_targets(
                    playback_tracks, actual, rig.names,
                    side_axes=emitted_axes,
                    native_geometry=native_foot_geometry,
                    foot_scale=resign_scale,
                    sole_plane_mask=observed_sole_plane, coupled_floor=coupled_floor))
            aligned_coordinates = _align_inferred_material_anchors(
                rig, encoded, native_material_tracks, native_foot_geometry,
                resign_scale, rest_pitch_radians, cyclic)
            if aligned_coordinates is not None:
                encoded = aligned_coordinates
                actual = rig.decode(encoded)
                aligned_tracks = refresh_contact_foot_tracks(
                    rig, actual, native_material_tracks)
                aligned_axes = _native_side_axes_for_coordinates(
                    rig, encoded,
                    {'_nativeFootMaterialTracks': native_material_tracks})
                if aligned_axes is not None:
                    aligned_tracks = refresh_native_contact_side_axes(
                        aligned_tracks, aligned_axes)
                native_material_tracks = aligned_tracks
                inferred_target_resign = {
                    **(inferred_target_resign or {}),
                    'anchorAlignment': {
                        'applied': True,
                        'policy': 'minimal_foot_rotation_about_ankle',
                    },
                }
        except (KeyError, TypeError, ValueError, IndexError) as error:
            native_material_tracks = None
            inferred_target_resign = {
                'available': False,
                'reason': f'{type(error).__name__}: {error}'}
    final_free_foot_clearance = None
    if (coupled_encoded is None and floor_y is not None and native_foot_geometry is not None
            and isinstance(native_material_tracks, dict)):
        direction_axes = body_orientation_axes(points, rig.names)
        encoded, native_material_tracks, final_free_foot_clearance = (
            _final_playback_floor_correction(
                rig, encoded, native_material_tracks, native_foot_geometry,
                foot_scale, floor_y, rest_pitch_radians, cyclic,
                observed_sole_ground, pins, deadline=deadline,
                articulation_reference=reference,
                source_basis=frame_basis(direction_axes[:, 1], direction_axes[:, 0])))
        actual = rig.decode(encoded)
        contact_error = np.linalg.norm((actual - targets)[pins], axis=-1)
        hinge_events = hinge_direction_events(
            actual, rig.names, reference, fps=fps,
            direction_authority=getattr(rig, 'source_direction_authority', None))
        if (not np.isfinite(actual).all()
                or np.max(contact_error, initial=0.) > 1e-5 or hinge_events):
            return None, {
                'feasible': False, 'reason': 'final_free_foot_postcheck_failed',
                'maximumContactErrorMeters': float(np.max(contact_error, initial=0.)),
                'hingeEvents': hinge_events, 'root': root_report,
            }
    if fullsole['materialCoverage']:
        from .foot_geometry import foot_scale_from_pose
        # Clearance correction and track refresh are consumers too: check the
        # final artifact against the original owner, not a re-signed target.
        material_check = _native_material_seed_check(
            rig, encoded, fullsole['materialCoverage'], native_foot_geometry,
            foot_scale if foot_scale is not None else foot_scale_from_pose(points[0], rig.names))
        axes = body_orientation_axes(points, rig.names)
        basis = frame_basis(axes[:, 1], axes[:, 0])
        direction_errors = {}
        for side, entries in fullsole['materialCoverage'].items():
            rows = np.unique(np.concatenate([entry['frames'] for entry in entries]))
            ankle, toe = (rig.names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
            pose = _foot_pose_report(
                np.einsum('fji,fj->fi', basis[rows],
                          reference[rows, toe] - reference[rows, ankle]),
                np.einsum('fji,fj->fi', basis[rows],
                          actual[rows, toe] - actual[rows, ankle]))
            allowed = next(float(row[4]) for row in ARTICULATIONS
                           if row[0] == side + '_ankle')
            direction_errors[side] = max(
                float(np.max(np.abs(pose[key]), initial=0.)) - allowed
                for key in ('headingDeltaDegrees', 'pitchDeltaDegrees'))
        material_check['sourceDirectionExcessDegreesBySide'] = direction_errors
        if (not material_check['passed']
                or (coupled_encoded is None
                    and max(direction_errors.values(), default=0.) > 1e-8)):
            return None, {
                'feasible': False, 'reason': 'final_material_seed_postcheck_failed',
                'root': root_report, 'nativeMaterial': material_check,
            }
    # Inferred-anchor alignment above rotates the emitted foot and refreshes
    # its playback tracks. The earlier floor proof describes the pre-alignment
    # artifact and cannot authorize render readiness for these final values.
    if (floor_y is not None and native_foot_geometry is not None
            and isinstance(native_foot_tracks, dict)):
        floor_report = _final_native_floor_report(
            rig, encoded, native_material_tracks, native_foot_geometry, foot_scale,
            floor_y, rest_pitch_radians, cyclic, observed_sole_ground, pins)
    capture_native_stage('final_initializer', encoded)
    return encoded, {
        'feasible': True, 'strategy': 'bounded_joint_root_and_closed_chain_legs',
        'preflight': preflight, 'root': root_report,
        'nativeMaterialTracks': native_material_tracks,
        'inferredMaterialTargetResign': inferred_target_resign,
        'ankleHeightEpisodes': _ankle_height_episode_report(
            actual, _resolve_ankle_height_episodes(ankle_height_episodes, actual)),
        'nativeFullsole': {
            **fullsole['report'], 'postcheck': fullsole_check,
            'materialPostcheck': material_check,
            'inferredSupportClearance': _inferred_support_stance_clearance(
                rig, encoded, fullsole.get('coverage'), native_foot_geometry,
                floor_y, native_foot_tracks)},
        'materialFloor': floor_report,
        'freeFootPlaybackClearance': free_foot_clearance,
        'finalFreeFootPlaybackClearance': final_free_foot_clearance,
        'nativeFloorBodyHeightGauge': native_floor_gauge,
        'initializerFeasible': True,
        'renderReady': bool(floor_report['passed']),
        'maximumContactErrorMeters': float(np.max(contact_error, initial=0.)),
        'minimumKneeMarginDegrees': float(np.rad2deg(np.min(knee_margins))),
        'minimumAnkleMarginDegrees': float(np.rad2deg(np.min(ankle_margins))),
        'maximumRootTranslationMeters': float(np.max(np.linalg.norm(offsets, axis=1), initial=0.)),
    }













