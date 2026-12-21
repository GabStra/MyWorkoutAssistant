"""Shared semantics for source-confirmed stationary surface contacts."""

from __future__ import annotations

from exercise_motion_pkg.support_contacts import (
    ANKLE_HEIGHT_SUPPORT_SOURCE, INFERRED_SOURCE_POSE_ANKLE_SOURCES, NONFOOT_SUPPORT_CONTACT_KIND,
    NONFOOT_SUPPORT_RECEIPT_SCHEMA_VERSION, REGION_MATERIAL_MIN_FRAMES, SUPPORT_SURFACE_KINDS,
    _FIT_SUPPORT_EVIDENCE_OVERRIDE, _airborne_epoch_track, _airborne_scoped_anchor_id,
    _bind_source_foot_flag_mask, _body_timeline_parent_exposure_time, _contiguous_runs,
    _fit_local_timed_support_evidence, _fit_patch_contact_runs, _fit_support_evidence_identity,
    _foot_patch_end_exclusive_in_parent_clock, _foot_patch_fit_time_offset,
    _foot_patch_times_in_parent_clock, _material_region_episodes,
    _recover_matching_cached_motion_support, _registered_raised_toe, _source_bound_foot_patch_context,
    _source_clock_fps, _source_evidence_from_motion_space, _source_exposure_groups,
    _support_evidence_digest, _support_timeline_rig_side, _swap_support_evidence_sides,
    _verified_patch_source_end_exclusive, _without_fit_local_timing_metadata,
    ankle_contact_owns_observed_world_anchor, contact_is_inferred_source_pose_anchor,
    fit_frame_foot_patch_states_by_side, has_continuous_ankle_support, is_observed_ground_contact,
    is_observed_nonfoot_support_contact, is_observed_support_contact, mapped_foot_patch_state_indices,
    motion_space_support_evidence, motion_support_contacts, nonfoot_support_source_bound,
    observed_ground_contact_mask, observed_sole_ground_mask, observed_sole_plane_mask,
    observed_toe_support_mask, remap_feco_sides, source_contact_is_ankle_height_only,
    stationary_contact_anchor_ids, stationary_target_track, validated_support_contact_timeline_row,
    vertical_only_contact_mask,
)
from exercise_motion_pkg.contact_exposures import (
    _INVALID_SOURCE_TIMELINE_MAPPING, _PatchTimeIndex, _body_exposure_resolver,
    _indistinguishable_forefoot_patch_at_time, _neutral_pitch_forefoot_patch_at_time,
    _observed_full_sole_patch_support_at_time, _same_source_time, _source_timeline_mapping_for_payload,
    _validated_selected_frame_lineage, contact_frame_bounds, is_stationary_contact,
)

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np


def weighted_stationary_anchor(points, weights, episode_ids, *, episode_count=None):
    """Project qualified 3D samples onto one weighted stationary anchor per episode.

    Samples with episode id -1 are excluded (e.g. observed/airborne contacts).
    Returns ``(anchors, residuals, active)``; anchors are (episodes, 3), residuals
    retain the input (samples, 3) shape, and inactive residuals are zero. The
    returned residuals are unweighted; a least-squares caller must multiply
    them and their Jacobian rows by ``sqrt(weights)``.
    """
    points = np.asarray(points, dtype=float)
    weights = np.asarray(weights, dtype=float)
    raw_ids = np.asarray(episode_ids)
    if raw_ids.dtype.kind not in 'iu' or raw_ids.dtype.kind == 'b':
        raise ValueError("anchor episode ids must be integers")
    episode_ids = raw_ids.astype(int, copy=False)
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError("anchor points must have shape (samples, 3)")
    count = points.shape[0]
    if weights.shape != (count,) or episode_ids.shape != (count,):
        raise ValueError("anchor weights and episode ids must match sample count")
    if not np.all(np.isfinite(points)) or not np.all(np.isfinite(weights)):
        raise ValueError("anchor points and weights must be finite")
    if np.any(weights < 0):
        raise ValueError("anchor weights must be nonnegative")
    if np.any(episode_ids < -1):
        raise ValueError("anchor episode ids must be -1 or nonnegative")
    inferred_count = int(np.max(episode_ids, initial=-1)) + 1
    if episode_count is None:
        episode_count = inferred_count
    if isinstance(episode_count, bool) or int(episode_count) != episode_count or episode_count < inferred_count:
        raise ValueError("episode_count is invalid for the supplied identities")
    episode_count = int(episode_count)
    active = (episode_ids >= 0) & (weights > 0)
    anchors = np.zeros((episode_count, 3), dtype=float)
    residuals = np.zeros_like(points)
    for episode in range(episode_count):
        selected = active & (episode_ids == episode)
        total = float(np.sum(weights[selected]))
        if total <= 0:
            if np.any(episode_ids == episode) or np.any(episode_ids > episode):
                raise ValueError("each represented episode needs positive total weight")
            continue
        anchors[episode] = np.einsum("i,ij->j", weights[selected], points[selected]) / total
        residuals[selected] = points[selected] - anchors[episode]
    return anchors, residuals, active


def weighted_stationary_anchor_jacobian(point_jacobian, weights, episode_ids,
                                         *, episode_count=None):
    """Return exact reduced residual Jacobians for weighted anchor elimination.

    ``point_jacobian`` has shape (samples, 3, parameters); output has the
    same shape, with the weighted episode-mean derivative removed per row.
    """
    jacobian = np.asarray(point_jacobian, dtype=float)
    weights = np.asarray(weights, dtype=float)
    episode_ids = np.asarray(episode_ids)
    if jacobian.ndim != 3 or jacobian.shape[1] != 3:
        raise ValueError("point Jacobian must have shape (samples, 3, parameters)")
    count = jacobian.shape[0]
    if weights.shape != (count,) or episode_ids.shape != (count,):
        raise ValueError("anchor weights and episode ids must match Jacobian samples")
    if not np.all(np.isfinite(jacobian)):
        raise ValueError("point Jacobian must be finite")
    # Share all weight/identity validation and establish the stable episode axis.
    _, _, active = weighted_stationary_anchor(
        np.zeros((count, 3)), weights, episode_ids, episode_count=episode_count
    )
    episodes = (int(np.max(episode_ids, initial=-1)) + 1
                if episode_count is None else int(episode_count))
    result = np.zeros_like(jacobian)
    for episode in range(episodes):
        selected = active & (episode_ids == episode)
        total = float(np.sum(weights[selected]))
        if total:
            mean_derivative = np.einsum("i,ijk->jk", weights[selected], jacobian[selected]) / total
            result[selected] = jacobian[selected] - mean_derivative
    return result

# Contact IK accepts angular residuals at this numerical precision (radians).
# Envelope validation must use the same precision after converting to degrees;
# this is solver roundoff tolerance, separate from source/anatomical allowances.
ANGLE_NUMERICAL_TOLERANCE_RADIANS = 1e-6
def rig_feco_contact(payload):
    evidence = payload.get("sourceFootSupportEvidence") or {}
    receipt = evidence.get("fecoContact") or {}
    camera = (payload.get("sourcePoseCameraReference") or {}).get("camera") or {}
    mapped = (evidence.get("motionSpaceMapping") or {}).get("bilateralAssignment")
    if receipt and (camera.get("bilateralAssignment") == "swapped") != (mapped == "swapped"):
        return remap_feco_sides(receipt)
    return receipt


def source_support_mapping_unresolved(payload: dict[str, Any]) -> bool:
    """Block reuse/refitting when a mapped source view lost its canonical proof."""
    source = payload.get("sourceFootSupportEvidence")
    if not isinstance(source, dict):
        return False
    mapping = source.get("motionSpaceMapping")
    if not isinstance(mapping, dict) or _source_evidence_from_motion_space(source) is not None:
        return False
    return _recover_matching_cached_motion_support(payload, mapping) is None


@contextmanager
def fit_motion_space_support_evidence_scope(payload: dict[str, Any], evidence: dict[str, Any]):
    """Expose materialized rig-side support only during this fit call tree."""
    evidence = _fit_local_timed_support_evidence(payload, evidence)
    token = _FIT_SUPPORT_EVIDENCE_OVERRIDE.set(
        (_fit_support_evidence_identity(payload), evidence)
    )
    try:
        yield evidence
    finally:
        _FIT_SUPPORT_EVIDENCE_OVERRIDE.reset(token)


def fit_frame_full_sole_masks(evidence, frame_times, frame_count):
    """Return physical full-sole state per fit frame, independent of pins.

    The observed foot patch owns the sole state. Exact XYZ point ownership stays
    in the pin mask, where a full-sole foot contact pins only the foot and an
    explicit ankle contact owns the ankle.
    """
    count = max(0, int(frame_count))
    masks = {side: np.zeros(count, dtype=bool) for side in ('left', 'right')}
    if count == 0:
        return masks
    aligned = fit_frame_foot_patch_states_by_side(evidence, count)
    patch_feet = ((evidence or {}).get('footPatchEvidence') or {}).get('feet') or {}
    state_indices = (evidence or {}).get('_fitFrameStateIndices')
    if (not isinstance(state_indices, (list, tuple))
            or len(state_indices) != count):
        state_indices = None
    for side in ('left', 'right'):
        selected = aligned.get(side)
        if selected is None or len(selected) != count:
            record = patch_feet.get(side) if isinstance(patch_feet, dict) else None
            patch_states = record.get('states') if isinstance(record, dict) else None
            if not isinstance(patch_states, list) or not patch_states:
                continue
            if state_indices is None:
                state_indices = mapped_foot_patch_state_indices(
                    evidence, frame_times, count)
            selected = [
                (patch_states[int(index)]
                 if 0 <= int(index) < len(patch_states) else 'unknown')
                for index in state_indices
            ]
        masks[side] = np.asarray(
            [str(state).casefold() == 'full_sole' for state in selected],
            dtype=bool,
        )
    # Legacy callers may carry timed full-sole contacts without a patch track.
    # The contact interval is still observed physical state, not a joint pin.
    for contact in motion_support_contacts(evidence):
        if (str(contact.get('contactState') or '').casefold() != 'full_sole'
                or not is_stationary_contact(contact)):
            continue
        joint = str(contact.get('jointName') or '')
        if not joint.endswith(('_ankle', '_foot')):
            continue
        side = joint.split('_', 1)[0]
        if side not in masks:
            continue
        start, stop = contact_frame_bounds(contact, count)
        if stop >= start:
            masks[side][start:stop + 1] = True
    return masks


# Inferred stationary-support qualification.
#
# A sparse ankle-stationarity interval plus a dense observed toe/sole patch
# state is *not* an observed world-XYZ pin. It is, however, independent evidence
# that the named contact endpoint stayed on the ground while the rest of the
# foot could pivot or lift. These constants qualify that inference and keep it
# clearly separate from observed anchors. Consumers must label the resulting
# episodes as inferred and must not use ``verticalOnly`` contacts to claim
# horizontal stationarity.
INFERRED_SUPPORT_MIN_FRAMES = 3
INFERRED_SUPPORT_MIN_ANKLE_CONFIDENCE = 0.75
INFERRED_SUPPORT_MIN_ANKLE_COVERAGE = 0.60
INFERRED_SUPPORT_ENDPOINT_MIN_CONFIDENCE = 0.50
INFERRED_SUPPORT_ENDPOINT_MIN_VALID_FRACTION = 0.60
INFERRED_SUPPORT_ENDPOINT_MAX_STEP_NORMALIZED = 0.008
INFERRED_SUPPORT_ENDPOINT_MAX_RANGE_NORMALIZED = 0.03
INFERRED_SUPPORT_MIN_KNOWN_ROLE_FRACTION = 0.40

_INFERRED_SUPPORT_STATE_ROLES = {
    "toe_only": "forefoot",
    "forefoot": "forefoot",
    "full_sole": "full_sole",
    "heel_only": "heel",
}


def _inferred_support_state_role(state):
    """Map a dense foot-patch state to the contact region that owns it."""
    text = str(state or "").casefold()
    if text == "airborne":
        return "barrier"
    return _INFERRED_SUPPORT_STATE_ROLES.get(text)


def _inferred_support_endpoint(record, role, frame):
    """Return one observed 2D contact endpoint and its confidence."""
    if role == "heel":
        point, confidence = record.get("heelImagePoint"), record.get("heelConfidence")
    else:
        point, confidence = record.get("toeImagePoint"), record.get("toeConfidence")
    try:
        point = np.asarray(point, dtype=float)
        confidence = float(confidence)
    except (TypeError, ValueError, OverflowError):
        return None, 0.
    if (point.shape != (2,) or not np.isfinite(point).all()
            or not np.isfinite(confidence)):
        return None, 0.
    return point, confidence


def _region_material_states_for_frames(evidence, side, frame_count):
    states = fit_frame_foot_patch_states_by_side(evidence, frame_count).get(side)
    if not isinstance(states, (list, tuple)) or len(states) != frame_count:
        return None
    return [str(state).casefold() for state in states]


def infer_source_guided_material_trajectory(
        measurement, prior_world, projection_pixels, *, source_video_sha256,
        surface_normal=None, plane_offset=None, smoothness=1.):
    """Propose a moving world trajectory, never an observed or stationary anchor.

    The caller supplies one fixed material identity evaluated on the retained
    pose at the measurement's exact source times and its placement-aware camera
    Jacobian (pixels/metre). Region texture displacement constrains observable
    motion only, with an uncertainty dead zone. Camera-nullspace depth is an
    inferred variable with the same weak reconstruction preference as visible
    coordinates and a temporal acceleration cost. It is neither frozen nor
    pinned to reconstruction steps that the camera cannot observe.
    Unknown/released samples have no floor equality. Support state alone never
    establishes a plane: omit both plane arguments for unresolved world height.
    Native sole, reach and root/leg dynamics must be checked by the coupled
    consumer before admission.
    """
    from scipy.optimize import least_squares

    if (not isinstance(measurement, dict)
            or measurement.get('reference') != 'registered_scene'
            or not source_video_sha256
            or measurement.get('sourceVideoSha256') != source_video_sha256):
        raise ValueError('source trajectory requires matching registered source identity')
    times = np.asarray(measurement.get('sourceTimesSec'), dtype=float)
    pixels = np.asarray(measurement.get('positionsPixels'), dtype=float)
    uncertainty = np.asarray(measurement.get('uncertaintyRadiusPixels'), dtype=float)
    prior = np.asarray(prior_world, dtype=float)
    projection = np.asarray(projection_pixels, dtype=float)
    has_plane = surface_normal is not None and plane_offset is not None
    if (surface_normal is None) != (plane_offset is None):
        raise ValueError('source trajectory plane needs both normal and offset')
    normal = np.asarray(surface_normal if has_plane else [0., 1., 0.], dtype=float)
    states = measurement.get('supportStates') or []
    count = len(times) if times.ndim == 1 else 0
    if (count < 3 or prior.shape != (count, 3) or pixels.shape != (count, 2)
            or uncertainty.shape != (count,) or len(states) != count
            or projection.shape != (2, 3) or normal.shape != (3,)
            or not all(np.isfinite(value).all()
                       for value in (times, pixels, uncertainty, prior, projection, normal))
            or np.any(np.diff(times) <= 0.) or np.any(uncertainty <= 0.)
            or np.linalg.norm(normal) < 1e-9
            or (has_plane and not np.isfinite(plane_offset)) or not np.isfinite(smoothness)
            or smoothness < 0. or np.linalg.matrix_rank(projection) != 2):
        raise ValueError('source trajectory geometry or clock is malformed')
    normal = normal / np.linalg.norm(normal)
    role = measurement.get('regionRole')
    supported_states = {
        'forefoot': {'toe_only', 'forefoot', 'full_sole'},
        'heel': {'heel_only', 'full_sole'},
    }.get(role)
    if supported_states is None:
        raise ValueError('source trajectory requires a named rolling region')
    supported = np.asarray([state in supported_states for state in states])
    grounded = supported & has_plane
    # Anchor only the arbitrary world gauge to the retained candidate, not the
    # opposite endpoint: independent endpoint gauges caused the rolling jump.
    image_delta = pixels - pixels[0]
    dt = np.diff(times)
    nominal_dt = float(np.median(dt))
    velocity_dt = (dt[:-1] + dt[1:]) / 2.
    pixel_scale = float(np.linalg.norm(projection, ord=2))
    radius = uncertainty + uncertainty[0]

    def residual(flat):
        world = flat.reshape(count, 3)
        error = (world - world[0]) @ projection.T - image_delta
        length = np.linalg.norm(error, axis=1)
        image_rows = error * np.maximum(0., 1. - radius / np.maximum(length, 1e-12))[:, None]
        velocity = np.diff(world, axis=0) / dt[:, None]
        # Velocities live at interval midpoints. Using their actual separation
        # makes the regularizer independent of irregular source-frame spacing.
        acceleration = np.diff(velocity, axis=0) / velocity_dt[:, None]
        return np.concatenate((
            image_rows.ravel(),
            ((world[0] - prior[0]) * pixel_scale * 10.).ravel(),
            ((world[grounded] @ normal - plane_offset) * pixel_scale * 10.
             if has_plane else np.empty(0)),
            (acceleration * nominal_dt**2 * pixel_scale * smoothness).ravel(),
            ((world - prior) * pixel_scale * .01).ravel(),
        ))

    result = least_squares(residual, prior.ravel(), max_nfev=20)
    targets = result.x.reshape(count, 3)
    image_errors = np.linalg.norm(
        (targets - targets[0]) @ projection.T - image_delta, axis=1)
    return {
        'kind': 'inferred_source_guided_material_trajectory',
        'sourceVideoSha256': source_video_sha256,
        'sourceTimesSec': times.tolist(),
        'targetWorld': targets.tolist(),
        'grounded': grounded.tolist(),
        'regionSupported': supported.tolist(),
        'heightAuthority': 'caller_supplied_plane' if has_plane else 'unresolved',
        'supportStates': list(states),
        'regionRole': role,
        'imageUncertaintyRadiusPixels': radius.tolist(),
        'worldXyzObserved': False,
        'meshPointCorrespondenceObserved': False,
        'stationarityClaimed': False,
        'admitted': False,
        'requiresCoupledAdmission': ['native_sole_clearance', 'root_leg_dynamics',
                                     'contact_transitions', 'full_loop_source_and_camera'],
        'solverConverged': bool(result.success),
        'maximumImageResidualPixels': float(image_errors.max()),
        # A soft dead-zone objective is not proof of satisfying observations.
        # Expose its excess separately from numerical solver convergence.
        'maximumImageUncertaintyExcessPixels': float(np.maximum(
            image_errors - radius, 0.).max()),
        'provenance': {
            'reference': 'registered_scene',
            'referenceFrame': measurement.get('referenceFrame'),
            'depthAuthority': 'temporally_regularized_inference_not_observed',
            'worldGaugeAuthority': 'retained_first_material_position_not_observed',
        },
    }


def _material_region_support_runs(evidence, side, count, *, episodes=None):
    """Infer region runs whose registered shoe texture stayed approximately planted.

    This is independent of ankle stationarity: a rolling foot moves the ankle
    while the named ground-facing toe/heel material keeps one stationary
    tracked point. Each run preserves the source video identity, the measured
    interval, the region and its texture residual. It never claims world XYZ;
    the native material binding downstream owns the world target.
    """
    diagnostic = {'available': False, 'reason': None, 'runs': [], 'episodes': []}
    if not isinstance(evidence, dict):
        diagnostic['reason'] = 'evidence_unavailable'
        return [], diagnostic
    if evidence.get('elevatedSupportSurfaces'):
        diagnostic['reason'] = 'elevated_support_not_inferred'
        return [], diagnostic
    frame_count = int(count)
    if frame_count <= 0:
        diagnostic['reason'] = 'frame_count_invalid'
        return [], diagnostic
    if episodes is None:
        episodes = _material_region_episodes(evidence, side)
    if not episodes:
        diagnostic['reason'] = 'no_verified_region_material_episode'
        return [], diagnostic
    states = _region_material_states_for_frames(evidence, side, frame_count)
    if states is None:
        diagnostic['reason'] = 'dense_foot_patch_states_unavailable'
        return [], diagnostic
    naming = {
        'forefoot': {'toe_only', 'forefoot', 'full_sole'},
        'heel': {'heel_only', 'full_sole'},
    }
    # Episode bounds are on the detector clock, not the selected loop's
    # clock. Crops, repeated exposures and synthetic gaps must not acquire
    # support from a numerically coincident source frame.
    indices = evidence.get('_fitFrameStateIndices')
    if indices is not None and (not isinstance(indices, list) or len(indices) != frame_count):
        diagnostic['reason'] = 'invalid_material_frame_mapping'
        return [], diagnostic
    intervals = []
    for row in episodes:
        try:
            start = int(row['startFrame'])
            end = int(row['endFrame'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        role = str(row['regionRole'])
        if start < 0 or end - start + 1 < REGION_MATERIAL_MIN_FRAMES:
            continue
        if indices is None:
            spans = [(start, end)] if end < frame_count else []
        else:
            spans = _contiguous_runs([
                type(index) is int and start <= index <= end for index in indices])
        for first, last in spans:
            window = states[first:last + 1]
            if 'airborne' in window or not any(state in naming[role] for state in window):
                continue
            intervals.append((first, last, role, row))
    if not intervals:
        diagnostic['reason'] = 'no_qualified_region_material_interval'
        return [], diagnostic
    intervals.sort(key=lambda item: (item[0], item[1]))
    merged = []
    for start, end, role, row in intervals:
        if merged and merged[-1][2] == role and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
            merged[-1][3].append(row)
        else:
            merged.append([start, end, role, [row]])
    runs = []
    for start, end, role, rows in merged:
        best = None
        for row in rows:
            metrics = row.get('toe' if role == 'forefoot' else 'heel') or {}
            try:
                value = float(metrics.get('minimumFeatureMaximumDisplacementPixels'))
            except (TypeError, ValueError):
                value = float('inf')
            if best is None or value < best[0]:
                best = (value, row)
        minimum_feature = best[0] if best and np.isfinite(best[0]) else None
        digest = str((best[1].get('sourceVideoSha256')
                      or (evidence.get('sourceVideoSha256')) or '')).casefold()
        runs.append({
            'startFrame': int(start), 'endFrame': int(end), 'regionRole': role,
            'supportInterval': {
                'startFrame': int(start), 'endFrame': int(end), 'regionRole': role,
                'sourceVideoSha256': digest,
                'sourceBasis': 'registered_source_material_texture',
            },
            'ankleInterval': {
                'startFrame': int(start), 'endFrame': int(end),
                'confidence': None, 'stationarityClaimed': False,
            },
            'observedStationaryAuthorityCount': int(len(rows)),
            'minimumFeatureMaximumDisplacementPixels': minimum_feature,
            'materialIntervalCount': int(len(rows)),
            'inferenceBasis': [
                'registered_source_material_texture',
                'region_material_near_stationary',
                'dense_region_contact_state',
            ],
            'uncertainty': {
                'continuousAnkleSupport': False,
                'ankleStationary': False,
                'regionMaterialStationary': True,
                'temporalContactCoverageRatio': None,
                'worldXyzObserved': False,
                'sourceEvidence': 'monocular_texture_tracking',
            },
        })
    diagnostic['available'] = bool(runs)
    diagnostic['episodes'] = [
        {k: row.get(k) for k in ('episodeId', 'side', 'regionRole', 'startFrame',
                                 'endFrame', 'status', 'passed', 'regionStationary')}
        for row in episodes
    ]
    diagnostic['runs'] = runs
    if not runs:
        diagnostic['reason'] = 'no_qualified_region_material_run'
    return runs, diagnostic


def registered_forefoot_coverage(evidence, side):
    """Fit frames with matching scene-registered toe material, never ankle pins."""
    count = evidence.get('_fitFrameCount')
    patch = evidence.get('footPatchEvidence') or {}
    digest = evidence.get('sourceVideoSha256')
    indices = evidence.get('_fitFrameStateIndices')
    if (side not in ('left', 'right') or not digest or digest != patch.get('sourceVideoSha256')
            or not isinstance(indices, list) or not indices or len(indices) != count):
        return None
    # Require explicit source identity on both the measurement and its owner.
    # An unregistered or refuted measurement cannot be rescued by overlap.
    confirmed = np.zeros(count, dtype=bool)
    refuted = np.zeros(count, dtype=bool)
    states = _region_material_states_for_frames(evidence, side, count)
    if not states:
        return None
    failed = []
    episodes = _material_region_episodes(evidence, side, toe_anchors=True, refuted=failed)
    runs, _ = _material_region_support_runs(evidence, side, count, episodes=episodes)
    for run in runs:
        confirmed[run['startFrame']:run['endFrame'] + 1] = True
    for row in failed:
        first, last = row.get('startFrame'), row.get('endFrame')
        if type(first) is int and type(last) is int:
            refuted |= np.array([type(i) is int and first <= i <= last for i in indices])
    return confirmed & ~refuted & (np.asarray(states) == 'toe_only')


def qualified_stationary_support_runs(evidence, side, count):
    """Infer contiguous planted-endpoint runs from independent source evidence.

    Returns ``(runs, diagnostic)``. A run is admitted only when all of the
    following hold inside one producer-declared stationary *ankle* interval:

    * the interval meets a minimum confidence and temporal coverage, but does
      not claim continuous support (``continuousSupport`` is intentionally not
      required: sparse observation is exactly the occlusion case this covers);
    * the dense per-frame foot-patch states name one contact region (toe/sole/
      heel) and never report that foot airborne;
    * an observed visible ground row that is not stationary splits the run;
    * the matching 2D toe/heel endpoint stays within calibrated step/range
      limits, so a genuinely sliding or swinging foot is not frozen;
    * at least one observed stationary anchor row or stationary patch contact
      overlaps the run.

    The returned runs carry the evidence and uncertainty needed by the track
    producer and by acceptance. They are inferences about an endpoint, never
    observed world-XYZ material anchors.
    """
    diagnostic = {
        'available': False,
        'reason': None,
        'runs': [],
        'intervals': [],
    }
    if not isinstance(evidence, dict):
        diagnostic['reason'] = 'evidence_unavailable'
        return [], diagnostic
    if evidence.get('elevatedSupportSurfaces'):
        diagnostic['reason'] = 'elevated_support_not_inferred'
        return [], diagnostic
    frame_count = int(count)
    if frame_count <= 0:
        diagnostic['reason'] = 'frame_count_invalid'
        return [], diagnostic
    conflict = ((evidence.get('feet') or {}).get(side) or {}).get('groundContactConflict') or {}
    if (conflict.get('reason') == 'elevated_ankle_at_supported_knee'
            and conflict.get('sourceVideoSha256') == evidence.get('sourceVideoSha256')):
        diagnostic['reason'] = conflict['reason']
        return [], diagnostic
    # Region material evidence is independent of ankle stationarity. A rolling
    # toe keeps one stationary material point while the ankle moves, so these
    # runs can qualify even when no stationary ankle interval exists.
    material_runs, material_diagnostic = _material_region_support_runs(
        evidence, side, frame_count)

    def without_ankle_evidence(reason):
        diagnostic.update(available=bool(material_runs), reason=None if material_runs else reason,
                          runs=material_runs, ankleEvidenceReason=reason)
        if material_runs:
            diagnostic['materialRegionDiagnostic'] = material_diagnostic
        return material_runs, diagnostic

    record = (evidence.get('feet') or {}).get(side)
    if not isinstance(record, dict):
        return without_ankle_evidence('ankle_support_record_unavailable')
    intervals = [item for item in (record.get('contactIntervals') or [])
                 if isinstance(item, dict)
                 and item.get('contactMotion') == 'stationary'
                 and item.get('startFrame') is not None
                 and item.get('endFrame') is not None]
    if not intervals:
        return without_ankle_evidence('no_stationary_ankle_interval')
    coverage = record.get('temporalContactCoverageRatio')
    try:
        coverage = float(coverage)
    except (TypeError, ValueError, OverflowError):
        coverage = 0.
    if not np.isfinite(coverage) or coverage < INFERRED_SUPPORT_MIN_ANKLE_COVERAGE:
        diagnostic['temporalContactCoverageRatio'] = float(coverage)
        return without_ankle_evidence('ankle_stationarity_coverage_insufficient')
    states = fit_frame_foot_patch_states_by_side(evidence, frame_count).get(side)
    if not isinstance(states, (list, tuple)) or len(states) != frame_count:
        return without_ankle_evidence('dense_foot_patch_states_unavailable')
    patch_side = (((evidence.get('footPatchEvidence') or {}).get('feet') or {})
                  .get(side) or {})
    observations = patch_side.get('heelImageObservations')
    if not isinstance(observations, list) or len(observations) != frame_count:
        return without_ankle_evidence('dense_endpoint_observations_unavailable')

    # A visible observed ground row that explicitly is not stationary is a
    # motion boundary, not an occlusion gap. Stationary rows additionally name
    # the region of an otherwise-unknown dense state.
    observation = evidence.get('bodySupportObservation') or {}
    rows = (observation.get('samples')
            or (observation.get('contactTimeline') or {}).get('samples') or [])
    row_role = [None] * frame_count
    row_barrier = np.zeros(frame_count, dtype=bool)
    for row in rows:
        if (not isinstance(row, dict) or row.get('visible') is not True
                or str(row.get('side') or '') != side):
            continue
        if str(row.get('surface') or '').casefold() not in {'ground', 'raised_surface'}:
            continue
        role = _inferred_support_state_role(row.get('contactState'))
        if role is None:
            continue
        index = row.get('sourceFrameIndex')
        if (isinstance(index, bool) or not isinstance(index, int)
                or not 0 <= index < frame_count):
            index = row.get('sourcePoseFrameIndex')
        if (isinstance(index, bool) or not isinstance(index, int)
                or not 0 <= index < frame_count):
            continue
        if role == 'barrier' or row.get('sourceTrackStationary') is not True:
            row_barrier[index] = True
        elif row_role[index] is None:
            row_role[index] = role
        elif row_role[index] != role:
            row_barrier[index] = True

    # Stationary patch contacts are independent observed anchors. They also
    # bound the runs that may claim an inferred material point.
    observed_contacts = []
    for contact in motion_support_contacts(evidence):
        if (not isinstance(contact, dict)
                or str(contact.get('jointName') or '') != f'{side}_foot'
                or not is_stationary_contact(contact)):
            continue
        role = _inferred_support_state_role(contact.get('contactState'))
        if role is None or role == 'barrier':
            continue
        start, end = contact_frame_bounds(contact, frame_count)
        if end >= start:
            observed_contacts.append((start, end, role))

    accepted = []
    for interval in intervals:
        try:
            interval_start = int(interval['startFrame'])
            interval_end = int(interval['endFrame'])
            confidence = float(interval.get('confidence') or 0.)
        except (TypeError, ValueError, OverflowError):
            continue
        detail = {
            'startFrame': interval_start,
            'endFrame': interval_end,
            'confidence': confidence,
            'accepted': False,
            'reason': None,
        }
        diagnostic['intervals'].append(detail)
        if not (0 <= interval_start <= interval_end < frame_count):
            detail['reason'] = 'interval_bounds_invalid'
            continue
        if not np.isfinite(confidence) or confidence < INFERRED_SUPPORT_MIN_ANKLE_CONFIDENCE:
            detail['reason'] = 'interval_confidence_insufficient'
            continue
        barrier = row_barrier.copy()
        roles = [None] * frame_count
        for index in range(frame_count):
            role = _inferred_support_state_role(states[index])
            if role == 'barrier':
                barrier[index] = True
                roles[index] = None
            elif role is not None:
                roles[index] = role
            if roles[index] is None and row_role[index] is not None:
                roles[index] = row_role[index]
            elif (roles[index] is not None and row_role[index] is not None
                  and roles[index] != row_role[index]
                  and {roles[index], row_role[index]} != {'forefoot', 'full_sole'}):
                # Full-sole and forefoot both contain the toe region. A review
                # that names the whole sole where the dense patch names the toe
                # is compatible with a toe endpoint; heel support is not. Keep
                # the dense-state role rather than inventing a whole-sole pin.
                barrier[index] = True
        # Split at barriers and at a change of named contact region. Unknown
        # frames are occlusions inside an otherwise consistent run, not proof
        # that the endpoint left the ground.
        segments = []
        current_start = None
        current_role = None
        known = 0
        for index in range(interval_start, interval_end + 1):
            if barrier[index]:
                if current_start is not None:
                    segments.append((current_start, index - 1, current_role, known))
                    current_start, current_role, known = None, None, 0
                continue
            role = roles[index]
            if role is None:
                if current_start is None:
                    current_start = index
                continue
            if current_start is None:
                current_start, current_role, known = index, role, 1
            elif role != current_role:
                segments.append((current_start, index - 1, current_role, known))
                current_start, current_role, known = index, role, 1
            else:
                known += 1
        if current_start is not None:
            segments.append((current_start, interval_end, current_role, known))

        for start, end, role, known_count in segments:
            length = end - start + 1
            if length < INFERRED_SUPPORT_MIN_FRAMES:
                continue
            if known_count < max(1, int(np.ceil(INFERRED_SUPPORT_MIN_KNOWN_ROLE_FRACTION * length))):
                continue
            authority = sum(1 for anchor_start, anchor_end, anchor_role in observed_contacts
                            if anchor_role == role and anchor_start <= end and anchor_end >= start)
            authority += sum(1 for row in rows
                             if isinstance(row, dict) and row.get('visible') is True
                             and str(row.get('side') or '') == side
                             and row.get('sourceTrackStationary') is True
                             and _inferred_support_state_role(row.get('contactState')) == role
                             and isinstance(row.get('sourceFrameIndex'), int)
                             and not isinstance(row.get('sourceFrameIndex'), bool)
                             and start <= row['sourceFrameIndex'] <= end)
            if authority <= 0:
                continue
            points = []
            for index in range(start, end + 1):
                point, point_confidence = _inferred_support_endpoint(
                    observations[index], role, index)
                if (point is not None
                        and point_confidence >= INFERRED_SUPPORT_ENDPOINT_MIN_CONFIDENCE):
                    points.append((index, point))
            valid_fraction = len(points) / max(1, length)
            if valid_fraction < INFERRED_SUPPORT_ENDPOINT_MIN_VALID_FRACTION:
                continue
            values = np.asarray([point for _, point in points], dtype=float)
            indexes = np.asarray([index for index, _ in points], dtype=float)
            steps = np.linalg.norm(np.diff(values, axis=0), axis=1)
            gaps = np.diff(indexes)
            if len(steps) and np.any(gaps <= 0):
                continue
            step_rate = (steps / gaps) if len(steps) else np.zeros(0)
            median = np.median(values, axis=0)
            endpoint_range = float(np.max(np.linalg.norm(values - median, axis=1)))
            max_step = float(np.max(step_rate)) if len(step_rate) else 0.
            if max_step > INFERRED_SUPPORT_ENDPOINT_MAX_STEP_NORMALIZED:
                continue
            if endpoint_range > INFERRED_SUPPORT_ENDPOINT_MAX_RANGE_NORMALIZED:
                continue
            run = {
                'startFrame': int(start),
                'endFrame': int(end),
                'regionRole': role,
                'ankleInterval': {
                    'startFrame': interval_start,
                    'endFrame': interval_end,
                    'confidence': confidence,
                },
                'observedStationaryAuthorityCount': int(authority),
                'endpointValidFraction': float(valid_fraction),
                'endpointMaxStepNormalized': max_step,
                'endpointRangeNormalized': endpoint_range,
                'knownRoleFrameCount': int(known_count),
                'inferenceBasis': [
                    'stationary_ankle_interval',
                    'dense_foot_patch_contact_state',
                    'observed_stationary_ground_rows',
                    'stable_2d_contact_endpoint',
                ],
                'uncertainty': {
                    'continuousAnkleSupport': False,
                    'temporalContactCoverageRatio': float(coverage),
                    'endpointEvidence': '2d_landmark_estimator_prediction',
                    'worldXyzObserved': False,
                },
            }
            accepted.append(run)
    # Do not duplicate a region already owned by a stronger stationary-ankle
    # run; otherwise add each independent region material run.
    for run in material_runs:
        if any(run['regionRole'] == other['regionRole']
               and run['startFrame'] <= other['endFrame']
               and other['startFrame'] <= run['endFrame']
               for other in accepted):
            continue
        accepted.append(run)
    if material_diagnostic.get('episodes'):
        diagnostic['materialRegionDiagnostic'] = material_diagnostic
    diagnostic['available'] = bool(accepted)
    diagnostic['runs'] = accepted
    if not accepted and diagnostic['reason'] is None:
        diagnostic['reason'] = 'no_qualified_support_run'
    return accepted, diagnostic


def observed_full_sole_patch_support_at_time(evidence, side, source_time):
    return _observed_full_sole_patch_support_at_time(evidence, side, source_time)


def observed_support_contact_mask(evidence, names, count):
    """Observed stationary toe/sole anchors on any verified support surface."""
    result = np.zeros((count, len(names)), dtype=bool)
    support = (evidence or {}).get('bodySupport') or {}
    calibrated = set(support.get('stationaryJoints', [])) if (
        support.get('required') and support.get('status') == 'confirmed') else set()
    for contact in motion_support_contacts(evidence):
        name = str(contact.get('jointName') or '')
        if name not in names or not is_stationary_contact(contact):
            continue
        nonfoot = is_observed_nonfoot_support_contact(contact, evidence)
        if not nonfoot and (name in calibrated or not name.endswith('_foot')
                            or contact.get('contactState') == 'heel_only'):
            continue
        if not is_observed_support_contact(contact, evidence):
            continue
        start, end = contact_frame_bounds(contact, count)
        result[start:end+1, names.index(name)] = True
    return result


def verified_body_support_anchor_samples(evidence, names, frames, source_pose):
    """Count exact, source-bound body-support rows inside the retained fit clock."""
    result = {'sampleCount': 0, 'jointSampleCounts': {}}
    if not isinstance(evidence, dict) or not isinstance(source_pose, dict):
        return result
    support = evidence.get('bodySupport') or {}
    observed = evidence.get('bodySupportObservation') or {}
    pose = source_pose.get('pose') if isinstance(source_pose.get('pose'), dict) else source_pose
    digest = str(source_pose.get('sourceVideoSha256') or pose.get('sourceVideoSha256') or '').casefold()
    evidence_digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if (support.get('required') is not True or support.get('status') != 'confirmed'
            or support.get('source') != 'exact_source_contacts_and_stationary_pose_tracks'
            or not digest or digest != evidence_digest
            or str(support.get('sourceVideoSha256') or '').casefold() != digest):
        return result

    from exercise_motion_pkg.fitting.contacts.support_claims import observed_body_support_contact_claims
    from exercise_motion_pkg.support_stationarity import stationary_source_track
    if not nonfoot_support_source_bound(evidence):
        return result
    claims = observed_body_support_contact_claims(observed, source_pose)
    verified_roles = set(claims)
    source_frames = pose.get('frames') or []
    source_times = []
    try:
        source_times = [float(frame['sourceTimeSec']) for frame in source_frames]
    except (KeyError, TypeError, ValueError, OverflowError):
        return result
    if (not source_times or not np.isfinite(source_times).all()
            or np.any(np.diff(source_times) < -1e-9)):
        return result
    fit_times = []
    try:
        source_origin = float(pose.get('sourceTimeOriginSec', 0.))
        if not np.isfinite(source_origin):
            return result
        for frame in frames:
            if not isinstance(frame, dict) or frame.get('syntheticLoopBridge'):
                fit_times.append(np.nan)
            elif frame.get('sourceTimeSec') is not None:
                fit_times.append(float(frame['sourceTimeSec']))
            elif frame.get('cycleSourceTimeSec') is not None:
                fit_times.append(source_origin + float(frame['cycleSourceTimeSec']))
            else:
                return result
    except (TypeError, ValueError, OverflowError):
        return result
    fit_times = np.asarray(fit_times, dtype=float)
    valid_fit_times = fit_times[np.isfinite(fit_times)]
    if (not len(valid_fit_times)
            or np.any(np.diff(valid_fit_times) < -1e-9)
            or np.any((valid_fit_times < source_times[0] - 1e-6)
                      | (valid_fit_times > source_times[-1] + 1e-6))):
        return result

    from exercise_motion_pkg.support_answers import validated_body_support_contact_timeline
    timeline = validated_body_support_contact_timeline(
        observed, expected_video_sha256=digest)
    if timeline is None:
        return result
    for joint in support.get('stationaryJoints') or []:
        side, _, part = str(joint).partition('_')
        locator = f'{side}_wrist' if part == 'hand' else str(joint)
        if joint not in names or locator not in verified_roles:
            continue
        if part == 'wrist' and f'{side}_hand' in names:
            # The producer anchors the physical hand when the rig exposes it.
            continue
        if not stationary_source_track(pose, locator):
            continue
        surface = claims.get(locator)
        if surface is None:
            continue
        row_times = [float(row['sourceTimeSec']) for row in timeline
                     if row.get('jointName') == locator
                     and row.get('contactState') == 'direct_contact'
                     and row.get('surface') == surface and row.get('visible') is True
                     and row.get('sourceTrackStationary') is True]
        if len(set(row_times)) < 2:
            continue
        samples = sorted({time for time in row_times
                          if valid_fit_times[0] - 1e-6 <= time <= valid_fit_times[-1] + 1e-6})
        if len(samples) >= 2:
            result['jointSampleCounts'][joint] = len(samples)
    result['sampleCount'] = sum(result['jointSampleCounts'].values())
    return result


def interpolated_contact_mask(pinned, first, last, anchor_ids=None, *, model_pinned=None):
    """A stationary interval needs one stable identity at both ends.

    Observed contacts are stable only when their source anchor identity agrees
    across the interval. Model-declared stance pins carry their own stable,
    separately typed identity: an unknown source patch at one endpoint must not
    erase a declared stationary model pin. ``model_pinned`` is intentionally
    separate from ``anchor_ids`` so source facts are never synthesized.
    """
    active = pinned[first] & pinned[last]
    if anchor_ids is None and model_pinned is None:
        return active
    stable = np.ones(pinned.shape[1], dtype=bool)
    if anchor_ids is not None:
        identities = np.asarray(anchor_ids, dtype=object)
        if identities.shape != pinned.shape:
            raise ValueError('contact anchor identities must match pinned frames and joints')
        stable = identities[first] == identities[last]
    if model_pinned is not None:
        model = np.asarray(model_pinned, dtype=bool)
        if model.shape != pinned.shape:
            raise ValueError('model contact pins must match pinned frames and joints')
        stable = stable | (model[first] & model[last])
    return active & stable


def vertical_only_contact_targets(points, evidence, names, *, floor=None):
    """Return height-only targets while leaving each contact's tangent free.

    The absolute floor-plane target applies only to contacts whose world
    height the producer resolved. An ankle-height-only fallback proves contact
    presence and stationarity but explicitly refused a world height, so it
    keeps its observed stance median (the foot-local height/stationarity
    authority). The evidence therefore still reaches the solver as a local
    target, owns no support plane, and cannot drive a whole-body vertical
    shift toward a fabricated placement. This mirrors the ``require_resolved``
    authority scene grounding and the absolute-sole playback check already use.
    """
    values = np.asarray(points, dtype=float)
    mask = vertical_only_contact_mask(evidence, names, len(values))
    targets = values.copy()
    if not np.any(mask):
        return mask, targets
    anchor_ids = stationary_contact_anchor_ids(evidence, names, len(values))
    for joint in range(len(names)):
        track, _ = stationary_target_track(
            values[:, joint], mask[:, joint], anchor_ids=anchor_ids[:, joint],
        )
        targets[:, joint] = track
    ground = observed_ground_contact_mask(
        evidence, names, len(values), require_resolved=True) & mask
    ground_y = floor if floor is not None else (evidence or {}).get('sharedSupportPlaneY')
    try:
        ground_y = float(ground_y)
    except (TypeError, ValueError, OverflowError):
        ground_y = None
    if ground_y is not None and np.isfinite(ground_y):
        targets[:, :, 1][ground] = ground_y
    return mask, targets


HEIGHT_CONTRACT_VERSION_LEGACY_ABSOLUTE = 1
HEIGHT_CONTRACT_VERSION_ANKLE_EPISODE_RELATIVE = 2
HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE = 3
HEIGHT_CONTRACT_KIND = "ankle_episode_relative_final_pose_plus_resolved_absolute"
HEIGHT_CONTRACT_KIND_RELATIVE_ONLY = "ankle_episode_relative_plus_resolved_absolute"
# The evaluation rule is part of the contract, not an implementation detail.
# Every consumer (objective, playback helper, capture and validation) must
# sample the same production final pose F at keys and qualified quarter
# subframes, measure one keyframe-derived scalar per episode and share it
# unchanged across all samples.  Projection keeps one free common episode
# offset instead of fixing the incoming mean.
HEIGHT_CONTRACT_EVALUATION = {
    "sampling": "production_sample_rig",
    "keyframeScalar": "episode_mean_of_final_pose_keys",
    "qualifiedSamples": "quarter_frame_shared_episode_scalar",
    "projection": "free_common_episode_offset",
    "episodeDependency": "dense_episode_translation_outside_frame_local_fk",
}


def _indexed_contact_runs(contacts):
    """Expand fit-local runs without losing the originating evidence row index."""
    for index, contact in enumerate(contacts):
        if not isinstance(contact, dict):
            continue
        if '_fitFrameRuns' in contact:
            for bounds in contact['_fitFrameRuns'] or []:
                yield index, {**contact, '_fitFrameBounds': bounds}
        else:
            yield index, contact


def ankle_height_only_stationary_episodes(evidence, names, count):
    """Return evidence-linked stationary *ankle* episodes for unresolved rows.

    The ``worldHeightResolved: False`` fallback is emitted on the patch joint
    (historically ``*_foot``) while the producer's actual stationarity proof is
    the independently observed same-side ``*_ankle`` support run.  Presence of
    ``worldHeightResolved: False`` alone is not stationarity evidence.  An
    episode is admitted only when the explicit exact-fallback source string is
    present *and* exactly one stationary ankle interval covers the emitted foot
    interval.  The raw rows are never rewritten; the returned records preserve
    both identities and their exact clocks.
    """
    evidence = evidence if isinstance(evidence, dict) else {}
    names = list(names)
    raw_contacts = list(evidence.get("contacts") or []) + list(
        evidence.get("supportContacts") or [])
    episodes = []
    unmatched = []
    for source_index, contact in _indexed_contact_runs(raw_contacts):
        if not isinstance(contact, dict) or not source_contact_is_ankle_height_only(contact):
            continue
        foot_joint = str(contact.get("jointName") or "")
        side, _, part = foot_joint.partition("_")
        start, end = contact_frame_bounds(contact, count)
        record = {
            "sourceContactIndex": int(source_index),
            "side": side,
            "emittedJoint": foot_joint,
            "source": contact.get("source"),
            "worldHeightResolved": contact.get("worldHeightResolved"),
            "anchorGroupId": contact.get("anchorGroupId"),
            "ankleAnchorGroupId": contact.get("ankleAnchorGroupId"),
            "startFrame": int(start),
            "endFrame": int(end),
        }
        if contact.get("source") != ANKLE_HEIGHT_SUPPORT_SOURCE:
            unmatched.append({**record, "reason": "no_explicit_stationary_ankle_source"})
            continue
        if not is_stationary_contact(contact) or contact.get("contactState") == "heel_only":
            unmatched.append({**record, "reason": "contact_is_not_stationary"})
            continue
        if part not in ("foot", "ankle"):
            unmatched.append({**record, "reason": "unresolved_row_is_not_a_foot_or_ankle"})
            continue
        if end < start:
            unmatched.append({**record, "reason": "contact_interval_is_empty"})
            continue
        ankle_joint = f"{side}_ankle"
        if ankle_joint not in names:
            unmatched.append({**record, "reason": "observed_ankle_joint_absent"})
            continue
        intervals = ((evidence.get("feet") or {}).get(side) or {}).get(
            "contactIntervals") or []
        matches = []
        for interval_index, interval in _indexed_contact_runs(intervals):
            if not isinstance(interval, dict):
                continue
            if str(interval.get("jointName") or "") != ankle_joint:
                continue
            if not is_stationary_contact(interval):
                continue
            try:
                first, last = contact_frame_bounds(interval, count)
            except (TypeError, ValueError):
                continue
            if first <= start and end <= last:
                matches.append((interval_index, first, last, interval))
        if len(matches) != 1:
            unmatched.append({
                **record,
                "reason": ("ambiguous_stationary_ankle_episode" if matches
                           else "missing_stationary_ankle_episode"),
                "matchingAnkleIntervalCount": len(matches),
            })
            continue
        interval_index, first, last, interval = matches[0]
        episodes.append({
            **record,
            "observedJoint": ankle_joint,
            "ankleIntervalIndex": int(interval_index),
            "ankleStartFrame": int(first),
            "ankleEndFrame": int(last),
            "ankleIntervalSource": interval.get("source"),
            "ankleIntervalAnchorGroupId": interval.get("anchorGroupId"),
            "ankleSourceStartTimeSec": interval.get("sourceStartTimeSec"),
            "ankleSourceEndTimeSec": interval.get("sourceEndTimeSec"),
            "ankleSourceTimeBasis": interval.get("sourceTimeBasis"),
            "ankleContactMotion": interval.get("contactMotion"),
            "ankleSupportKind": interval.get("supportKind"),
            "matchedBy": "same_side_stationary_ankle_interval_covers_foot_run",
        })
    return episodes, unmatched


def height_only_contact_contract(points, evidence, names, *, floor=None,
                                 native_tracks=None):
    """Classify height-only evidence into absolute and relative ankle contracts.

    Resolved/observed targets keep the existing absolute floor or observed
    stance median and the unchanged tolerance.  Unresolved ankle-height-only
    rows own no world height: they are removed from the absolute mask and, when
    a proven same-side stationary ankle episode exists, become one shared
    per-episode height nuisance ``h_E`` measured on the emitted ankle.  Native
    material ownership suppresses foot rows only; identity is derived from the
    raw source rows first so native overlap never splits or discharges an ankle
    episode.  Unproven unresolved rows retain presence/clearance but provide no
    stationarity measurement and are reported explicitly.
    """
    values = np.asarray(points, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract points must be (frames, joints, xyz)")
    count, joints = values.shape[:2]
    names = list(names)
    base_mask, targets = vertical_only_contact_targets(
        values, evidence, names, floor=floor)

    raw_contacts = list((evidence or {}).get("contacts") or []) + list(
        (evidence or {}).get("supportContacts") or [])
    raw_contacts = [contact for _, contact in _indexed_contact_runs(raw_contacts)]
    unresolved_named = np.zeros((count, joints), dtype=bool)
    unresolved_rows = []
    for contact in raw_contacts:
        if not isinstance(contact, dict) or not source_contact_is_ankle_height_only(contact):
            continue
        name = str(contact.get("jointName") or "")
        if name not in names:
            continue
        start, end = contact_frame_bounds(contact, count)
        if end >= start:
            unresolved_named[start:end + 1, names.index(name)] = True
            side = name.split("_", 1)[0]
            for frame in range(start, end + 1):
                unresolved_rows.append((frame, side))
    absolute_mask = base_mask & ~unresolved_named
    if isinstance(native_tracks, dict) and native_tracks.get("version") == 2:
        from exercise_motion_pkg.contact_tracks import suppress_native_foot_pins
        absolute_mask = suppress_native_foot_pins(
            absolute_mask, names, native_tracks, support_evidence=evidence)

    episodes, unmatched = ankle_height_only_stationary_episodes(
        evidence, names, count)
    # Material-point stationarity and ankle-height stationarity have distinct
    # evidence owners. Inferred horizontal support cannot discharge the
    # original ankle episode's normal-axis constraint, even with full coverage.
    # Keep one nuisance height for the whole original episode.
    discharged_frames = 0
    relative_mask = np.zeros((count, joints), dtype=bool)
    episode_index = np.full((count, joints), -1, dtype=int)
    reference_frame = np.full((count, joints), -1, dtype=int)
    records = []
    for episode_id, episode in enumerate(episodes):
        joint_index = names.index(episode["observedJoint"])
        start, end = episode["startFrame"], episode["endFrame"]
        frames = np.arange(start, end + 1)
        episode["episodeIndex"] = int(episode_id)
        episode["jointIndex"] = int(joint_index)
        if len(frames) < 2:
            episode.update(
                measurable=False,
                reason="singleton_episode_has_no_stationarity_measurement")
            records.append(episode)
            continue
        relative_mask[frames, joint_index] = True
        episode_index[frames, joint_index] = episode_id
        episode["measurable"] = True
        episode["reason"] = None
        heights = values[frames, joint_index, 1]
        median_height = float(np.median(heights))
        reference = int(frames[int(np.argmin(np.abs(heights - median_height)))])
        episode["referenceFrame"] = reference
        episode["sourceMedianHeightMeters"] = median_height
        # A same-joint observed absolute anchor, when present, fixes the
        # nuisance scalar instead of leaving it free.  A forefoot anchor alone
        # does not fix ankle height without orientation, so only an ankle row
        # that owns an observed world anchor qualifies.
        fixed = None
        for anchor in raw_contacts:
            if not isinstance(anchor, dict):
                continue
            if str(anchor.get("jointName") or "") != episode["observedJoint"]:
                continue
            if not is_stationary_contact(anchor):
                continue
            if not ankle_contact_owns_observed_world_anchor(anchor, evidence):
                continue
            try:
                first, last = contact_frame_bounds(anchor, count)
            except (TypeError, ValueError):
                continue
            if first <= start and end <= last:
                fixed = float(np.median(values[first:last + 1, joint_index, 1]))
                break
        episode["fixedHeightMeters"] = fixed
        episode["fixedHeightSource"] = (
            "observed_same_joint_anchor" if fixed is not None else None)
        reference_frame[frames, joint_index] = reference
        records.append(episode)

    measurable_ids = [record["episodeIndex"] for record in records
                      if record.get("measurable")]
    covered_frames = {
        side: np.zeros(count, dtype=bool)
        for side in {record["side"] for record in records if record.get("measurable")}
    }
    native_overlap = 0
    for record in records:
        if not record.get("measurable"):
            continue
        start, end = record["startFrame"], record["endFrame"]
        covered_frames[record["side"]][start:end + 1] = True
        if isinstance(native_tracks, dict) and native_tracks.get("version") == 2:
            track = native_tracks.get(record["side"])
            active = (track or {}).get("active")
            if isinstance(active, list) and len(active) == count:
                native_overlap += int(np.count_nonzero(
                    np.asarray(active, dtype=bool)[start:end + 1]))
    unmeasured_rows = sum(
        1 for frame, side in unresolved_rows
        if side not in covered_frames or not covered_frames[side][frame])
    coverage = {
        "version": HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE,
        "kind": HEIGHT_CONTRACT_KIND,
        "evaluation": dict(HEIGHT_CONTRACT_EVALUATION),
        "absoluteFrameJointCount": int(np.count_nonzero(absolute_mask)),
        "relativeFrameJointCount": int(np.count_nonzero(relative_mask)),
        "sourceContactCount": len(episodes) + len(unmatched),
        "provenEpisodeCount": len(episodes),
        "measuredEpisodeCount": len(measurable_ids),
        "singletonEpisodeCount": sum(
            1 for record in records if not record.get("measurable")),
        "unmatchedContactCount": len(unmatched),
        "unmatchedReasons": sorted({str(item.get("reason")) for item in unmatched}),
        "observedJoints": sorted({record["observedJoint"] for record in records}),
        "sides": sorted({record["side"] for record in records}),
        "nativeOverlapDischargedFrames": int(discharged_frames),
        "nativeOverlapWithinEpisodeFrameCount": native_overlap,
        "unmeasuredUnresolvedFrameJointCount": int(unmeasured_rows),
    }
    return {
        "version": HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE,
        "kind": HEIGHT_CONTRACT_KIND,
        "evaluation": dict(HEIGHT_CONTRACT_EVALUATION),
        "absoluteMask": absolute_mask,
        "relativeMask": relative_mask,
        "episodeIndex": episode_index,
        "referenceFrame": reference_frame,
        "targets": targets,
        "episodes": records,
        "unmatched": unmatched,
        "coverage": coverage,
        "available": bool(np.any(absolute_mask) or measurable_ids),
    }


def height_only_contract_heights(points, contract):
    """Measure one shared nuisance height per relative episode."""
    values = np.asarray(points, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract points must be (frames, joints, xyz)")
    heights = {}
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        joint = int(episode["jointIndex"])
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        fixed = episode.get("fixedHeightMeters")
        heights[key] = (float(fixed) if fixed is not None
                        else float(np.mean(values[start:end + 1, joint, 1])))
    return heights


def height_only_contract_residuals(points, contract, heights=None):
    """Absolute residual on resolved rows plus relative ankle residual.

    ``heights`` lets a caller reuse the one keyframe-derived scalar instead of
    re-centering a subset.  Passing it is mandatory whenever ``points`` is a
    subframe or other qualified sample array.  When omitted the scalar is
    measured on these keyframes, which is the production rule at integer keys.
    """
    values = np.asarray(points, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract points must be (frames, joints, xyz)")
    y = values[:, :, 1]
    residual = np.zeros(y.shape, dtype=float)
    absolute = np.asarray(contract.get("absoluteMask", np.zeros(y.shape, dtype=bool)),
                          dtype=bool)
    targets = np.asarray(contract.get("targets"), dtype=float)
    if targets.shape != values.shape:
        raise ValueError("height contract targets shape mismatch")
    if np.any(absolute):
        residual[absolute] = y[absolute] - targets[:, :, 1][absolute]
    if heights is None:
        heights = height_only_contract_heights(values, contract)
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        joint = int(episode["jointIndex"])
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        if heights.get(key) is None:
            continue
        residual[start:end + 1, joint] = y[start:end + 1, joint] - heights[key]
    return residual


def height_only_contract_sample_residuals(samples, contract, heights, *,
                                          episode_ids, active):
    """Residual for arbitrary production samples sharing one episode scalar.

    ``episode_ids`` maps each sample to its contract episode (``-1`` when
    none) and ``active`` selects samples qualified by the enclosing keyframe
    interval.  The supplied ``heights`` must come from the final pose at the
    integer keyframes; this function never re-centers a sample subset.
    """
    values = np.asarray(samples, dtype=float)
    if values.ndim != 3:
        raise ValueError("height contract samples must be (samples, joints, xyz)")
    episode_ids = np.asarray(episode_ids, dtype=int)
    active = np.asarray(active, dtype=bool)
    if episode_ids.shape != values.shape[:2] or active.shape != values.shape[:2]:
        raise ValueError("height contract sample qualification shape mismatch")
    y = values[:, :, 1]
    residual = np.zeros(y.shape, dtype=float)
    baseline = np.zeros(y.shape, dtype=float)
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        height = heights.get(key)
        if height is None:
            continue
        baseline[episode_ids == key] = float(height)
    selected = active & (episode_ids >= 0)
    residual[selected] = y[selected] - baseline[selected]
    return residual


def height_only_contract_projection_targets(points, contract):
    """Shared projection target: absolute rows keep targets, relative share h_E."""
    values = np.asarray(points, dtype=float)
    targets = np.asarray(contract.get("targets"), dtype=float).copy()
    if targets.shape != values.shape:
        raise ValueError("height contract targets shape mismatch")
    heights = height_only_contract_heights(values, contract)
    for episode in contract.get("episodes") or []:
        if not episode.get("measurable"):
            continue
        key = int(episode["episodeIndex"])
        joint = int(episode["jointIndex"])
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        if heights.get(key) is not None:
            targets[start:end + 1, joint, 1] = heights[key]
    return targets


class InfeasibleContactCorrection(ValueError):
    """A contact proposal cannot satisfy its geometric constraints."""


def calibrate_shared_contact_pair(points, mask, anchor_ids, *, distance, ground_mask, floor):
    """Calibrate linked stationary anchors without splitting their identities.

    Each node is one observed anchor, each edge one fixed-length segment. The small
    static solve changes anchor positions, never contact intervals or releases.
    Calibration is bounded to ten percent of the segment length; larger source
    disagreements need new evidence rather than a substantially rewritten stance.
    """
    from scipy.optimize import minimize

    groups = np.full(mask.shape, -1, dtype=int)
    members = []
    for joint in range(2):
        identities = {}
        episode = -1
        for frame in range(len(points)):
            if not mask[frame, joint]:
                continue
            if frame == 0 or not mask[frame - 1, joint]:
                episode += 1
            identity = anchor_ids[frame, joint]
            key = ('observed', identity) if identity is not None else ('episode', episode)
            if key not in identities:
                identities[key] = len(members)
                members.append((joint, []))
            group = identities[key]
            groups[frame, joint] = group
            members[group][1].append(frame)
    reference = np.asarray([np.mean(points[frames, joint], axis=0) for joint, frames in members])
    weights = np.asarray([len(frames) for _, frames in members], dtype=float)
    weights /= weights.max()
    edges = np.unique(groups[np.all(mask, axis=1)], axis=0)
    first, last = edges.T
    length_squared = float(distance)**2
    allowance = .1 * float(distance)
    bounds = [(value - allowance, value + allowance) for value in reference.ravel()]
    for group, (joint, frames) in enumerate(members):
        if floor is not None and np.any(ground_mask[frames, joint]):
            bounds[group * 3 + 1] = (float(floor), float(floor))

    def objective(values):
        delta = values.reshape(-1, 3) - reference
        return .5 * np.sum(weights[:, None] * delta**2) / length_squared

    def gradient(values):
        return (weights[:, None] * (values.reshape(-1, 3) - reference) / length_squared).ravel()

    def lengths(values):
        values = values.reshape(-1, 3)
        return np.sum((values[first] - values[last])**2, axis=1) / length_squared - 1.

    def length_jacobian(values):
        values = values.reshape(-1, 3)
        delta = 2. * (values[first] - values[last]) / length_squared
        jacobian = np.zeros((len(edges), len(reference), 3))
        jacobian[np.arange(len(edges)), first] = delta
        jacobian[np.arange(len(edges)), last] = -delta
        return jacobian.reshape(len(edges), -1)

    def correction_limits(values):
        return 1. - np.sum((values.reshape(-1, 3) - reference)**2, axis=1) / allowance**2

    def correction_jacobian(values):
        jacobian = np.zeros((len(reference), len(reference), 3))
        indexes = np.arange(len(reference))
        jacobian[indexes, indexes] = -2. * (values.reshape(-1, 3) - reference) / allowance**2
        return jacobian.reshape(len(reference), -1)

    solved = minimize(objective, reference.ravel(), jac=gradient, method='SLSQP', bounds=bounds,
                      constraints=[{'type': 'eq', 'fun': lengths, 'jac': length_jacobian},
                                   {'type': 'ineq', 'fun': correction_limits, 'jac': correction_jacobian}],
                      options={'maxiter': 100, 'ftol': 1e-12})
    calibrated = solved.x.reshape(-1, 3)
    errors = np.abs(np.linalg.norm(calibrated[first] - calibrated[last], axis=1) - distance)
    if (not solved.success or not np.isfinite(calibrated).all()
            or np.max(errors, initial=0.) > 1e-7
            or np.max(np.linalg.norm(calibrated - reference, axis=1), initial=0.)
            > allowance + 1e-7):
        raise InfeasibleContactCorrection('Stationary anchors cannot share rigid lengths within the calibration allowance')
    result = points.copy()
    for group, (joint, frames) in enumerate(members):
        result[frames, joint] = calibrated[group]
    return result


def reachable_root_track(
    count: int, fps: float, constraints: list[tuple[np.ndarray, np.ndarray, float]],
) -> np.ndarray:
    """Fit one smooth body translation inside all active chain reach balls.

    Entries contain frame indexes, target-minus-root offsets, and rigid reach.
    This changes neither body proportions nor contact anchors.
    """
    from scipy.linalg import cho_factor, cho_solve

    correction = np.zeros((count, 3))
    if not constraints:
        return correction
    indexes = np.concatenate([item[0] for item in constraints])
    offsets = np.concatenate([item[1] for item in constraints])
    radii = np.concatenate([np.full(len(item[0]), item[2]) for item in constraints])
    if np.all(np.linalg.norm(offsets, axis=1) <= radii):
        return correction
    second_difference = np.diff(np.eye(count), n=2, axis=0)
    system = np.eye(count) + (max(fps, 1.0) * 0.10)**4 * second_difference.T @ second_difference

    # Split smooth trajectory fitting from convex reach-ball projections.
    # The factorization is reused; no per-frame nonlinear optimization.
    penalty = 10.0
    factor = cho_factor(2 * system + penalty * np.diag(np.bincount(indexes, minlength=count)))
    projected = offsets.copy()
    dual = np.zeros_like(projected)
    constraint_counts = np.diag(np.bincount(indexes, minlength=count))
    for iteration in range(4000):
        rhs = np.zeros_like(correction)
        np.add.at(rhs, indexes, penalty * (projected - dual))
        correction = cho_solve(factor, rhs)
        previous = projected.copy()
        relative = correction[indexes] + dual - offsets
        projected = offsets + relative * np.minimum(
            1, radii / np.maximum(np.linalg.norm(relative, axis=1), 1e-10)
        )[:, None]
        residual = correction[indexes] - projected
        dual += residual
        if np.max(np.abs(residual)) < 1e-7 and np.max(np.abs(projected - previous)) < 1e-7:
            break
        # A fixed penalty can stall close to a contact boundary and exhaust
        # the budget on a feasible trajectory. Balance primal feasibility
        # against dual convergence; rescale the scaled dual when rho changes.
        if (iteration + 1) % 50 == 0:
            primal_norm = float(np.linalg.norm(residual))
            dual_norm = penalty * float(np.linalg.norm(projected - previous))
            new_penalty = penalty
            if primal_norm > 10 * dual_norm:
                new_penalty = min(penalty * 2, 1e6)
            elif dual_norm > 10 * primal_norm:
                new_penalty = max(penalty / 2, 1e-4)
            if new_penalty != penalty:
                dual *= penalty / new_penalty
                penalty = new_penalty
                factor = cho_factor(2 * system + penalty * constraint_counts)
    maximum_excess = float(np.max(np.linalg.norm(correction[indexes] - offsets, axis=1) - radii))
    if maximum_excess > 1e-6:
        raise InfeasibleContactCorrection(f"Support trajectory solver did not reach feasibility; reach excess {maximum_excess:.6g}")
    return correction
