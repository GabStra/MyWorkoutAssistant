"""Fixed-rig constraints, trajectory solving and fit reuse checks."""
from __future__ import annotations

import math
import numpy as np
from collections import defaultdict
from copy import deepcopy
from scipy.optimize import least_squares
from scipy.optimize._numdiff import approx_derivative, group_columns
from scipy.sparse import csr_matrix, vstack
from scipy.spatial.transform import Rotation
from time import monotonic
from .fit_geometry import project_neck_attachment_values, transported_bone_rotations
from .fit_identity import (
    _immutable_output_binding_matches, canonical_solver_input_digest,
    controlled_motion_fit_source_evidence, controlled_motion_fit_source_evidence_digest,
    joint_dependencies,
)
from .fit_observations import (
    _material_foot_ray_observations, _source_foot_ray_fit_evidence, body_relative_points,
)
from .fit_projection import (
    KEYFRAME_CONTACT_LIMIT_METERS, SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO,
    SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO, SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO,
    intentional_open_loop_seam, source_foot_patch_clock_failure,
)
from .kinematic_policy import ANATOMY_FIT_MARGIN
from .parallel_probe_pool import shared_pool
from .parallel_tail_jacobian import TailJacobianOverlap
from .anatomy_constraints import ARTICULATIONS, anatomical_structure_residuals
from .rig_interpolation import INTERPOLATION
from .rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
from .kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
from .sequence_geometry import frame_basis, pose_digest, unit
from .smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from .motion_metrics import body_orientation_axes


TRAJECTORY_SOLVER_FTOL = 1e-6
ROOT_TRAVEL_PRESERVATION_TOLERANCE_METERS = .001
ROOT_TRAVEL_MINIMUM_PRESERVED_RATIO = .9
ROOT_TRAVEL_SMALL_MOTION_BODY_RATIO = .05
# Coarse, additive wall-clock attribution for the hybrid point-space Jacobian.
# Populated only while a solve runs; solve_trajectory publishes the aggregate
# with its solver work so a slow Jacobian is measured by section instead of
# inferred from the aggregate total.
_JACOBIAN_SECTION_TIMINGS = {}


def merge_native_material_clock_metrics(playback_metrics, keyframe_metrics):
    """Preserve raw native material evidence while keeping both clocks typed."""
    playback = dict(playback_metrics or {})
    keyframe = dict(keyframe_metrics or {})
    merged = {**playback}
    merged['available'] = bool(playback.get('available') or keyframe.get('available'))
    merged['sampleCount'] = (int(playback.get('sampleCount') or 0)
                             + int(keyframe.get('sampleCount') or 0))
    merged['maximumErrorMeters'] = max(
        float(playback.get('maximumErrorMeters') or 0.),
        float(keyframe.get('maximumErrorMeters') or 0.))
    merged['playbackSampleCount'] = int(playback.get('sampleCount') or 0)
    merged['playbackMaximumErrorMeters'] = float(
        playback.get('maximumErrorMeters') or 0.)
    merged['keyframeSampleCount'] = int(keyframe.get('sampleCount') or 0)
    merged['keyframeMaximumErrorMeters'] = float(
        keyframe.get('maximumErrorMeters') or 0.)
    for clock, source in (('keyframe', keyframe), ('playback', playback)):
        for kind in ('Stationary', 'Height'):
            merged[f'{clock}{kind}SampleCount'] = int(
                source.get(f'{clock}{kind}SampleCount') or 0)
            merged[f'{clock}{kind}MaximumErrorMeters'] = float(
                source.get(f'{clock}{kind}MaximumErrorMeters') or 0.)
    merged['bySide'] = dict(playback.get('bySide') or {})
    if keyframe.get('bySide'):
        merged['keyframeBySide'] = dict(keyframe.get('bySide') or {})
    return merged


def native_material_contact_verdict(metrics, required=None, required_by_side=None):
    """Typed native material contact verdict by measurement clock and mode.

    Stationary material XYZ is a keyframe anchor (``KEYFRAME_CONTACT_LIMIT_METERS``
    = 0.5 mm). Height-only material is an observed plane on both clocks
    (``PLAYBACK_FLOOR_LIMIT_METERS`` = 2 mm). Dense playback of stationary or
    mixed material follows the playback contact contract
    (``PLAYBACK_CONTACT_LIMIT_METERS`` = 3 mm). A component is required exactly
    when it has samples or a required count; an active mode with missing
    required proof fails closed instead of passing an empty mask.

    ``required_by_side`` optionally carries per-side expected dense playback
    sample counts derived from the retained track episodes and the exact
    playback cursors. When supplied, a missing side row or an under-sampled
    side fails closed instead of being hidden by an aggregate total.
    """
    metrics = dict(metrics or {})
    required = dict(required or {})
    required_by_side = dict(required_by_side or {})

    def measure(value):
        try:
            value = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return value if np.isfinite(value) else None

    def sample_count(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError, OverflowError):
            return 0

    components = []

    def add(label, error_key, count_key, limit, *, strict, required_count=0):
        count = sample_count(metrics.get(count_key))
        error = measure(metrics.get(error_key))
        needed = max(count, int(required_count or 0))
        missing = needed > 0 and count < int(required_count or 0)
        within = (error is not None
                  and ((error < limit) if strict else (error <= limit)))
        components.append({
            'feature': label,
            'sampleCount': count,
            'requiredSampleCount': int(required_count or 0),
            'maximumErrorMeters': error,
            'limitMeters': float(limit),
            'strict': bool(strict),
            'missingProof': bool(missing),
            'passed': bool(needed <= 0 or (not missing and within)),
            'applicable': bool(needed > 0),
        })

    add('keyframe_stationary_material_xyz',
        'keyframeStationaryMaximumErrorMeters',
        'keyframeStationarySampleCount', KEYFRAME_CONTACT_LIMIT_METERS,
        strict=True,
        required_count=int(required.get('keyframeStationarySampleCount') or 0))
    add('keyframe_height_material_plane',
        'keyframeHeightMaximumErrorMeters',
        'keyframeHeightSampleCount', PLAYBACK_FLOOR_LIMIT_METERS,
        strict=False,
        required_count=int(required.get('keyframeHeightSampleCount') or 0))
    add('playback_stationary_material_xyz',
        'playbackStationaryMaximumErrorMeters',
        'playbackStationarySampleCount', PLAYBACK_CONTACT_LIMIT_METERS,
        strict=True,
        required_count=int(required.get('playbackStationarySampleCount') or 0))
    add('playback_height_material_plane',
        'playbackHeightMaximumErrorMeters',
        'playbackHeightSampleCount', PLAYBACK_FLOOR_LIMIT_METERS,
        strict=False,
        required_count=int(required.get('playbackHeightSampleCount') or 0))

    # The aggregate sample count must cover the expected dense playback
    # samples. This keeps an internally inconsistent report from satisfying
    # every per-mode row while still declaring ``sampleCount`` zero.
    required_playback_samples = (
        int(required.get('playbackStationarySampleCount') or 0)
        + int(required.get('playbackHeightSampleCount') or 0))
    if required_playback_samples > 0:
        reported = sample_count(metrics.get('sampleCount'))
        components.append({
            'feature': 'native_material_sample_count',
            'sampleCount': reported,
            'requiredSampleCount': required_playback_samples,
            'maximumErrorMeters': None,
            'limitMeters': None,
            'strict': False,
            'missingProof': reported < required_playback_samples,
            'passed': reported >= required_playback_samples,
            'applicable': True,
        })

    reported_by_side = metrics.get('bySide')
    reported_by_side = reported_by_side if isinstance(reported_by_side, dict) else {}
    keyframe_by_side = metrics.get('keyframeBySide')
    keyframe_by_side = keyframe_by_side if isinstance(keyframe_by_side, dict) else reported_by_side
    side_modes = (
        ('keyframe', 'stationary_xyz', 'keyframeStationarySampleCount',
         'keyframeStationaryMaximumErrorMeters', KEYFRAME_CONTACT_LIMIT_METERS,
         True),
        ('keyframe', 'height_plane', 'keyframeHeightSampleCount',
         'keyframeHeightMaximumErrorMeters', PLAYBACK_FLOOR_LIMIT_METERS,
         False),
        ('playback', 'stationary_xyz', 'playbackStationarySampleCount',
         'playbackStationaryMaximumErrorMeters', PLAYBACK_CONTACT_LIMIT_METERS,
         True),
        ('playback', 'height_plane', 'playbackHeightSampleCount',
         'playbackHeightMaximumErrorMeters', PLAYBACK_FLOOR_LIMIT_METERS,
         False),
    )
    for side in ('left', 'right'):
        expected = required_by_side.get(side)
        if not isinstance(expected, dict):
            continue
        for clock, label, count_key, error_key, limit, strict in side_modes:
            needed = sample_count(expected.get(count_key))
            if needed <= 0:
                continue
            row = (keyframe_by_side if clock == 'keyframe' else reported_by_side).get(side)
            row = row if isinstance(row, dict) else {}
            count = sample_count(row.get(count_key))
            error = measure(row.get(error_key))
            missing = count < needed
            within = (error is not None
                      and ((error < limit) if strict else (error <= limit)))
            components.append({
                'feature': (f'{side}_{label}' if clock == 'playback'
                            else f'{side}_{clock}_{label}'),
                'sampleCount': count,
                'requiredSampleCount': needed,
                'maximumErrorMeters': error,
                'limitMeters': float(limit),
                'strict': bool(strict),
                'missingProof': bool(missing),
                'passed': bool(not missing and within),
                'applicable': True,
            })
    failed = [row for row in components if not row['passed']]
    return {
        'available': True,
        'passed': not failed,
        'reason': (None if not failed else
                   'native_material_required_proof_missing'
                   if any(row['missingProof'] for row in failed) else
                   'native_material_typed_contact_exceeded'),
        'components': components,
    }


SUPPORT_REFERENCE_CONTACT_LIMIT_METERS = min(
    0.001,
    PLAYBACK_CONTACT_LIMIT_METERS * 0.5,
)
CONTROLLED_MOTION_STRATEGY = 'fixed_rig_controlled_motion_v140_heel_authority'
SUPPORT_HEAD_ARTICULATION_FIT_WEIGHT = 5000.
# A repair window shorter than this never executed a bounded finalization
# owner; its checks measured a non-final pose.
FINALIZATION_WINDOW_MIN_REPAIR_BUDGET_SECONDS = 0.5
ADVISORY_FIT_CHECKS = frozenset({'sourceArticulation'})
REQUIRED_FIT_CHECKS = ('anatomy', 'contacts', 'trajectoryFit',
                       'sourceKneeEnvelope', 'rootTravel', 'jointRange', 'jointShake', 'settling', 'jerk',
                       'fixedRig', 'playback', 'relativeJointShake', 'bodyRotation', 'rootContinuity', 'equipment', 'motionDiscontinuity', 'bodySupport', 'supportAlignment', 'sourceSupportAuthority', 'sourceSupportTrajectory')


def controlled_fit_processing_incomplete(report):
    """A deadline is missing processing evidence, not a failed geometry check."""
    if not isinstance(report, dict) or report.get('applied'):
        return False
    if report.get('supportInitializationTimedOut') or report.get('reason') == 'support_initialization_timed_out':
        # The support solve ran out of wall-clock before it could decide feasibility.
        return True
    if report.get('termination') in EVIDENCE_TERMINATIONS:
        return False
    if (report.get('boundedRefinement') or {}).get('stopReason') in EVIDENCE_TERMINATIONS:
        return False
    if (report.get('optimizerTermination') in INCOMPLETE_OPTIMIZER_TERMINATIONS
            and fit_finalization_window_starved(report)):
        # The solve cutoff consumed the initial validation's bounded repair
        # window, so the deadline-guarded finalization owners never ran. The
        # published checks measured a half-finalized pose: that is missing
        # processing evidence, not a decisive geometry rejection, and a
        # retried fit (or the reclaimed window in the same fit) can complete
        # the movement on the same unweakened gates.
        return True
    # A validated reject is decisive even when the soft LS hit its phase budget.
    if report.get('reason') == 'fit_validation_failed' and report.get('checks'):
        return False
    if report.get('reason') in {
            'loop_requires_cycle_repair', 'playback_validation_failed'} and report.get('checks'):
        return False
    if report.get('optimizerTermination') == 'objective_stalled' and report.get('checks'):
        return False
    checks = report.get('checks')
    # Finished acceptance with at least one failed check is a decisive reject.
    # Do not keep retrying just because the soft LS watchdog fired.
    if isinstance(checks, dict) and checks and fit_failed_check_names(checks):
        return False
    return (report.get('reason') in {
                'fit_timeout', 'fit_evaluation_limit',
                'retained_interval_skipped_insufficient_validation_budget',
                'source_cycle_parent_phase_coverage_unresolved',
            }
            or report.get('optimizerTermination') in {'time_budget', 'evaluation_limit'}) or any(
        controlled_fit_processing_incomplete(attempt.get('fitReport', attempt))
        for attempt in report.get('cycleSelectionAttempts', [])
    )


def failed_check_names(checks):
    """Return admission failures; advisory measurements stay in the check map."""
    if not isinstance(checks, dict):
        return []
    return [key for key, passed in checks.items()
            if not passed and key not in ADVISORY_FIT_CHECKS]


def support_reference_contacts_pass(maximum_error_meters):
    """Allow a near-miss initializer to reach the strict trajectory fit.

    The supported reference only seeds the solver. Final keyframe and playback
    contact checks remain stricter than this initializer tolerance.
    """
    return float(maximum_error_meters or 0.) < SUPPORT_REFERENCE_CONTACT_LIMIT_METERS


def support_reference_anatomy_metrics(points, names, reference):
    """Use the shared reference policy while retaining strict output diagnostics."""
    from .anatomical_repair import repair_residuals
    from .physical_validation import anatomical_reference_is_usable
    errors, labels = repair_residuals(points, names, reference=reference)
    failed = np.max(errors, axis=0) > 1e-6
    return {
        'passed': anatomical_reference_is_usable(points, names, reference=reference),
        'violations': [labels[index] for index in np.flatnonzero(failed)],
        'residualByViolation': {labels[index]: float(np.max(errors[:, index]))
                                for index in np.flatnonzero(failed)},
    }


def supported_reference_projection_metrics(
    points,
    *,
    payload,
    names,
    alignment_reference,
    anatomy_reference,
    body_support,
    equipment,
    pinned,
    contact_targets,
    native_side_axes=None,
):
    """Keep local support projections only when every seed-reference gate holds."""
    from .equipment_constraints import validate_grip
    from .support_alignment import validate_alignment
    from .support_evidence import validate_support_geometry

    anatomy = support_reference_anatomy_metrics(points, names, anatomy_reference)
    geometry = validate_support_geometry(
        payload, points, names, evidence_override=body_support,
        native_side_axes=native_side_axes)
    alignment = validate_alignment(points, alignment_reference, names, body_support)
    grip = validate_grip(points, names, equipment)
    contact_error = float(np.max(
        np.linalg.norm((points - contact_targets)[pinned], axis=-1), initial=0.))
    contacts = {
        'passed': support_reference_contacts_pass(contact_error),
        'maximumErrorMeters': contact_error,
        'toleranceMeters': SUPPORT_REFERENCE_CONTACT_LIMIT_METERS,
    }
    rejection_reasons = []
    if not anatomy['passed']:
        rejection_reasons.append('support_reference_anatomy_invalid')
    if not geometry['passed']:
        rejection_reasons.extend(geometry.get('rejectionReasons') or ['support_reference_geometry_invalid'])
    if not alignment['passed']:
        rejection_reasons.append(alignment.get('reason') or 'support_alignment_invalid')
    if not grip['passed']:
        rejection_reasons.append('support_equipment_invalid')
    if not contacts['passed']:
        rejection_reasons.append('support_reference_contacts_invalid')
    return {
        'passed': not rejection_reasons,
        'rejectionReasons': list(dict.fromkeys(rejection_reasons)),
        'anatomy': anatomy,
        'geometry': geometry,
        'alignment': alignment,
        'equipment': grip,
        'contacts': contacts,
    }


def support_articulation_guard_required(pinned_foot_contact_owned, body_support, *, names=None,
                                        frame_count=None):
    """Require articulation guards for observed pins and validated native support owners."""
    if pinned_foot_contact_owned or body_support.get('_floorMaterialContacts'):
        return True
    if names is None or type(frame_count) is not int:
        return False
    return active_native_stationary_fullsole_episode(
        body_support.get('_nativeFootMaterialTracks'), names, frame_count)


def active_native_stationary_fullsole_episode(tracks, names, frame_count):
    """Whether validated native material evidence owns a stationary full sole."""
    if (not isinstance(tracks, dict) or tracks.get('version') != 2
            or type(frame_count) is not int or frame_count <= 0):
        return False
    from .contact_tracks import _validated_native_side_track
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        try:
            active, _, _, _ = _validated_native_side_track(track, frame_count, side)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if f'{side}_ankle' not in names or f'{side}_foot' not in names:
            continue
        for episode in track.get('episodes') or ():
            if (episode.get('regionRole') == 'full_sole'
                    and episode.get('mode') == 'stationary'
                    and np.any(active[episode['startFrame']:episode['endFrame'] + 1])):
                return True
    return False


EVIDENCE_TERMINATIONS = frozenset({
    'objective_stalled', 'acceptance_stalled', 'seam_playback_only',
    'seam_excess_needs_different_cycle', 'hard_trajectory_root_failure',
    'unreachable_conflict', 'polish_stalled', 'hard_polish_exhausted',
})
INCOMPLETE_OPTIMIZER_TERMINATIONS = frozenset({
    'time_budget', 'solve_phase_budget', 'evaluation_limit',
})


def fit_finalization_window_starved(report):
    """True when the initial validation never got its bounded repair window.

    Every deadline-guarded finalization owner inside ``_validate_solution_impl``
    (playback plants, spike projection, knee-hinge plane, native fullsole
    orientation, numerical anatomy polish, neck clearance) is skipped when the
    outer clock already passed the repair deadline. A report with a
    near-zero recorded repair budget therefore measured a non-final pose.
    """
    budget = report.get('initialValidationRepairBudgetSeconds')
    if isinstance(budget, bool) or not isinstance(budget, (int, float)):
        return False
    return float(budget) < FINALIZATION_WINDOW_MIN_REPAIR_BUDGET_SECONDS


def native_height_material_reuse_proof(payload):
    """Require calibrated key/dense material proof for native height-only fits.

    The gate is selective: only native ``verticalOnly`` contact tracks (or the
    producer signals specific to them) are checked. Non-native and stationary
    or full-sole caches keep their previous admission behavior. Legacy payloads
    that carry the aggregate height-only flag but not the actual measured
    key/dense material proof fail closed.
    """
    try:
        report = payload.get('controlledMotionFit')
        report = report if isinstance(report, dict) else {}
        constraint = report.get('heightOnlyContactConstraint')
        constraint = constraint if isinstance(constraint, dict) else {}
        tracks = (payload.get('fixedRig') or {}).get('contactFootTracks')
        raw_material = (report.get('playback') or {}).get(
            'nativeHeightOnlyMaterialShoes')
        material = raw_material if isinstance(raw_material, dict) else {}

        def sample_count(value):
            try:
                return int(value or 0)
            except (TypeError, ValueError, OverflowError):
                return None

        def finite_number(value):
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                return None
            return number if math.isfinite(number) else None

        vertical_only = bool(
            isinstance(tracks, dict) and tracks.get('version') == 2
            and any(
                str(episode.get('mode')) == 'verticalOnly'
                for side in ('left', 'right')
                for episode in ((tracks.get(side) or {}).get('episodes') or [])
                if isinstance(episode, dict)))
        native_frame_count = sample_count(
            constraint.get('nativeMaterialFrameCount'))
        applicable = bool(
            vertical_only
            or (native_frame_count is not None and native_frame_count > 0)
            or material.get('applicable') is True)
        if not applicable:
            return True
        if raw_material is not None and not isinstance(raw_material, dict):
            return False

        key_samples = sample_count(constraint.get('nativeMaterialKeySampleCount'))
        playback_samples = sample_count(
            constraint.get('nativeMaterialPlaybackSampleCount'))
        stored_samples = sample_count(material.get('storedFrameSampleCount'))
        dense_samples = sample_count(material.get('sampleCount'))
        key_error = finite_number(
            constraint.get('nativeMaterialKeyMaximumErrorMeters'))
        playback_error = finite_number(
            constraint.get('nativeMaterialPlaybackMaximumErrorMeters'))
        stored_error = finite_number(
            material.get('storedFrameMaximumErrorMeters'))
        dense_error = finite_number(material.get('maximumErrorMeters'))
        counts = (key_samples, playback_samples, stored_samples, dense_samples)
        if any(value is None for value in counts):
            return False
        return bool(
            constraint.get('nativeMaterialMeasured') is True
            and constraint.get('nativeMaterialPassed') is True
            and key_samples > 0
            and playback_samples > 0
            and stored_samples > 0
            and dense_samples > 0
            and key_error is not None
            and key_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and playback_error is not None
            and playback_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and stored_error is not None
            and stored_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and dense_error is not None
            and dense_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and material.get('available') is True
            and material.get('passed') is True)
    except Exception:
        return False


def native_typed_material_reuse_proof(payload):
    """Require persisted typed key and rendered proof before native-v2 reuse.

    Complements ``native_height_material_reuse_proof`` (heightOnly planes). The
    gate is selective on active native-v2 material: non-native caches keep
    their previous admission behavior. Any active native track requires both
    its persisted key/dense typed metrics and the rendered final-pose proof;
    green caches without that evidence fail closed and are revalidated rather
    than replaying raw-only measurements. Keyframe and rendered coverage are
    recomputed from the retained episodes instead of trusting self-attested
    counts, and the raw key proof must itself be available with per-side and
    per-mode coverage. Single-frame native tracks are rejected: the playback
    sampler cannot render them, so raw-only evidence cannot prove a usable
    artifact.
    """
    try:
        tracks = (payload.get('fixedRig') or {}).get('contactFootTracks')
        if not (isinstance(tracks, dict) and tracks.get('version') == 2):
            return True
        # Mirror the renderer's native-v2 schema validation before deriving
        # requirements: a truthy-but-non-int version or an extra top-level
        # field would fail at playback, so it must not be reused.
        if type(tracks.get('version')) is not int:
            return False
        from .contact_sampling import validate_native_track_options
        validate_native_track_options(tracks)
        from .contact_tracks import _validated_native_side_track
        from .contact_interpolation import native_material_key_sample_requirements
        # A present-but-unreadable native-v2 side track must not collapse into
        # an empty key demand (which would read as "no coverage required" and
        # silently admit the cache). The shared validator owns track semantics:
        # malformed/non-finite stationary targets and invalid height-only
        # planes fail closed before required counts are derived.
        for side in ('left', 'right'):
            side_track = tracks.get(side)
            if side_track is None:
                continue
            active = side_track.get('active') if isinstance(side_track, dict) else None
            if not isinstance(active, (list, tuple)):
                return False
            try:
                _validated_native_side_track(side_track, len(active), side)
            except (KeyError, TypeError, ValueError, IndexError):
                return False
        if not native_material_tracks_active(tracks):
            return True
        required = native_material_key_sample_requirements(tracks)
        if sum(int(value or 0) for value in required.values()) <= 0:
            return False
        required_by_side = native_material_key_sample_requirements_by_side(
            tracks)
        if not required_by_side:
            return False
        for key, total in required.items():
            if sum(int(row.get(key) or 0)
                   for row in required_by_side.values()) != int(total or 0):
                return False
        report = payload.get('controlledMotionFit')
        report = report if isinstance(report, dict) else {}
        evidence = report.get('contactConstraintEvidence')
        if not isinstance(evidence, dict):
            return False
        if (evidence.get('nativeMaterialActive') is not True
                or evidence.get('nativeMaterialEvaluated') is not True):
            return False
        metrics = evidence.get('nativeMaterialPlayback')
        if not isinstance(metrics, dict):
            return False
        if metrics.get('available') is not True:
            return False
        # Recompute the verdict from persisted metrics against the required key
        # sample counts of the retained tracks, including per-side coverage; a
        # stale, aggregate-only or empty-mask proof cannot self-attest.
        verdict = native_material_contact_verdict(
            metrics, required=required, required_by_side=required_by_side)
        if not (verdict['available'] is True and verdict['passed'] is True):
            return False
        # Reconstruct the same quarter-frame playback clock the renderer and
        # the fresh fit consume, then derive expected dense coverage from the
        # retained episodes per mode and side. A malformed report with
        # available=True/sampleCount=0 cannot pass an empty requirement.
        frame_count = native_material_track_frame_count(tracks)
        if frame_count is None or frame_count < 2:
            return False
        # The retained side-track clock must match every serialized clock the
        # renderer compares against: fixedRig.coordinates, top-level frames and
        # materialFrames.referenceCoordinates. This makes reuse admit only
        # payloads that playback can actually sample.
        clock_lengths = native_material_serialized_clock_lengths(payload)
        if clock_lengths is None or any(
                length != frame_count for length in clock_lengths):
            return False
        # Playback interprets the loop flag with ``bool``; reuse must use the
        # same semantics (e.g. ``enabled=1`` is cyclic) or it validates a
        # different clock than the renderer.
        cyclic = bool((payload.get('loop') or {}).get('enabled'))
        cursors = native_material_dense_playback_cursors(
            frame_count, cyclic=cyclic)
        if cursors is None or cursors.size == 0:
            return False
        playback_required, playback_by_side = (
            native_material_playback_sample_requirements(
                tracks, cursors, cyclic=cyclic))
        if sum(int(value or 0) for value in playback_required.values()) <= 0:
            return False
        # Dense active native material requires the rendered final-pose proof
        # on reuse. A legacy report that carries only the raw pre-contact-IK
        # measurement must fail closed and be revalidated; the marker is not an
        # opt-in escape hatch.
        rendered = evidence.get('nativeMaterialRenderedPlayback')
        if (evidence.get('nativeMaterialRenderedEvaluated') is not True
                or not isinstance(rendered, dict)
                or rendered.get('available') is not True):
            return False
        rendered_verdict = native_material_contact_verdict(
            rendered, required=playback_required,
            required_by_side=playback_by_side)
        return bool(rendered_verdict['available'] is True
                    and rendered_verdict['passed'] is True)
    except Exception:
        return False


def can_reuse_controlled_motion(payload):
    from .equipment_scene import check_scene_contract
    try:
        check_scene_contract(payload.get("exerciseMotionContract"), payload.get("equipmentConstraints") or {})
    except (ValueError, KeyError, TypeError, IndexError):
        return False
    from .feco_contact import missing_bilateral_evidence
    if missing_bilateral_evidence(payload):
        return False
    from .support_evidence import validate_support_geometry, validate_supported_shoe_orientation
    from .support_alignment import validate_payload_alignment
    from .contact_constraints import source_support_mapping_unresolved
    from .rig_playback import mirrored_arm_policy_evidence, canonical_execution_policy_evidence
    from .foot_geometry import canonical_material_shoe_evidence
    if (source_support_mapping_unresolved(payload)
            or source_foot_patch_clock_failure(payload)
            or source_foot_patch_pose_binding_failure(payload)):
        return False
    report = payload.get('controlledMotionFit') or {}
    if not _immutable_output_binding_matches(payload, report):
        return False
    from .stationary_loop import close_bar_hinge_required
    if (close_bar_hinge_required(payload)
            and (payload.get('equipmentConstraints') or {}).get('distanceSource') == 'robust_reconstruction_estimate'
            and not report.get('standingBarReference')
            and not report.get('standingBarReferenceUnavailable')):
        return False
    authority = report.get('sourceSupportAuthority') or {}
    if authority.get('status') == 'unresolved':
        diag_support = report.get('diagnosticSourceSupport') or {}
        floor_proof = authority.get('candidateBoundInferredFloorProof') or {}
        if not (
            authority.get('required') is False
            and authority.get('reason') == 'stationary_contact_evidence_unavailable'
            and diag_support.get('acceptanceEligible') is True
            and diag_support.get('provenance') == 'candidate_bound_inferred_floor_support'
            and diag_support.get('sourceApproval') is False
            and floor_proof.get('passed') is True
            and floor_proof.get('sourceApproval') is False
        ):
            return False
    checks = report.get('checks') or {}
    open_seam = intentional_open_loop_seam(payload)
    # Open-seam accepts waive only wrap checks; body/contact checks still bind.
    waived = {'loopSeam'} | ({'playback'} if open_seam else set())
    required_ok = all(
        checks.get(key) is True for key in REQUIRED_FIT_CHECKS if key not in waived)
    checks_ok = all(
        value is True for key, value in checks.items()
        if key not in waived and key not in ADVISORY_FIT_CHECKS)
    seam_ok = open_seam or (
        not (payload.get('loop') or {}).get('enabled') or checks.get('loopSeam') is True)
    fit_source_evidence_digest = report.get('fitSourceEvidenceDigest')
    source_evidence_ok = (
        fit_source_evidence_digest == controlled_motion_fit_source_evidence_digest(payload)
        if isinstance(fit_source_evidence_digest, str)
        else not controlled_motion_has_source_fit_evidence(payload)
    )
    return bool(payload.get('fixedRig') and report.get('applied')
                and trajectory_fit_reuse_proof(report, payload)
                and report.get('strategy') == CONTROLLED_MOTION_STRATEGY
                and required_ok and checks_ok and seam_ok
                and source_evidence_ok
                and native_height_material_reuse_proof(payload)
                and native_typed_material_reuse_proof(payload)
                and report.get('canonicalExecution', {}) == payload.get('canonicalExecution', {})
                and validate_support_geometry(payload)['passed']
                and validate_payload_alignment(payload)['passed']
                and validate_supported_shoe_orientation(payload)['passed']
                and mirrored_arm_policy_evidence(payload)['passed']
                and canonical_execution_policy_evidence(payload)['passed']
                and canonical_material_shoe_evidence(payload)['passed']
                and report.get('outputPoseDigest') == pose_digest(payload))


def trajectory_fit_reuse_proof(report, payload):
    """Do not reuse fits that never retained their independent trajectory target."""
    if not isinstance(report, dict) or not isinstance(payload, dict):
        return False
    digest = report.get('trajectoryFitTargetInputDigest')
    source_digest = report.get('trajectoryFitTargetSourceDigest')
    outer_digest = report.get('trajectoryFitTargetOuterSourceDigest')
    solver_digest = report.get('solverInputPayloadDigest')
    if (not isinstance(digest, str) or len(digest) != 64
            or any(c not in '0123456789abcdef' for c in digest.lower())
            or (source_digest is not None and (
                not isinstance(source_digest, str) or len(source_digest) != 64
                or any(c not in '0123456789abcdef' for c in source_digest.lower())))
            or (outer_digest is not None and (
                not isinstance(outer_digest, str) or len(outer_digest) != 64
                or any(c not in '0123456789abcdef' for c in outer_digest.lower())))
            or (solver_digest is not None and solver_digest not in (digest, source_digest, outer_digest))):
        return False
    try:
        target = np.asarray(report.get('trajectoryFitTarget'), dtype=float)
    except (TypeError, ValueError):
        return False
    shape = (len(payload.get('frames') or []), len(payload.get('jointNames') or []), 3)
    return bool(shape[0] and shape[1] and target.shape == shape and np.isfinite(target).all())


def source_foot_patch_pose_binding_failure(payload, evidence=None):
    """Do not calibrate shoes from landmark tracks associated to another pose."""
    from .foot_contact_observation import foot_patch_pose_binding_failure

    source = evidence if isinstance(evidence, dict) else (
        payload.get('sourceFootSupportEvidence') or {})
    pose = (payload.get('sourcePoseCameraReference') or {}).get('sourcePose')
    if not isinstance(pose, dict):
        pose = payload.get('sourcePoseReference')
    detail = foot_patch_pose_binding_failure(source.get('footPatchEvidence'), pose)
    if detail == 'foot_patch_classification_stale':
        return {'reason': 'source_foot_patch_classification_stale', 'detail': detail}
    if detail:
        return {'reason': 'source_foot_patch_pose_binding_invalid', 'detail': detail}
    return None


def controlled_motion_has_source_fit_evidence(payload):
    evidence = controlled_motion_fit_source_evidence(payload)
    has_direct_source_evidence = any(
        value is not None
        for key, value in evidence.items()
        if key != 'sourceFrameProvenance'
    )
    return has_direct_source_evidence


def controlled_motion_fit_raw_fallback(payload):
    """Allow a failed, no-op fit to reach independent artifact validation.

    The fallback is limited to a complete fit rejection on the exact unchanged
    pose, with a passing raw-RECONSTRUCTION gate recorded for this candidate. All later
    source, physical, support, playback, render, and review gates still apply.
    """
    report = payload.get('controlledMotionFit') or {}
    evidence = payload.get('rawMotionFallbackEvidence') or {}
    if report.get('applied') is not False or report.get('reason') not in {
        'fit_validation_failed',
        'retained_interval_skipped_after_unreachable_core_cycle_failure',
    } or controlled_fit_processing_incomplete(report):
        return None
    fit_failures = [report] if report.get('reason') == 'fit_validation_failed' else [
        attempt.get('fitReport')
        for attempt in report.get('cycleSelectionAttempts') or []
        if isinstance(attempt, dict)
        and isinstance(attempt.get('fitReport'), dict)
        and attempt['fitReport'].get('reason') == 'fit_validation_failed'
    ]
    complete_failure = next((
        fit_report for fit_report in fit_failures
        if fit_report.get('applied') is False
        and isinstance(fit_report.get('checks'), dict)
        and all(type(fit_report['checks'].get(name)) is bool
                for name in (*REQUIRED_FIT_CHECKS, *ADVISORY_FIT_CHECKS))
        and not controlled_fit_processing_incomplete(fit_report)
    ), None)
    if complete_failure is None:
        return None
    checks = complete_failure['checks']
    if evidence.get('schemaVersion') != 1 or evidence.get('rawReconstructionMotionGatePassed') is not True:
        return None
    gate_fingerprint = evidence.get('rawReconstructionMotionGateFingerprint')
    if (not isinstance(gate_fingerprint, str) or len(gate_fingerprint) != 64
            or any(character not in '0123456789abcdef' for character in gate_fingerprint.lower())):
        return None
    fit_input_digest = report.get('fitInputPoseDigest')
    if not isinstance(fit_input_digest, str) or fit_input_digest != pose_digest(payload):
        return None
    source_evidence_digest = report.get('fitSourceEvidenceDigest')
    if isinstance(source_evidence_digest, str):
        if source_evidence_digest != controlled_motion_fit_source_evidence_digest(payload):
            return None
    elif controlled_motion_has_source_fit_evidence(payload):
        return None
    return {
        'used': True,
        'reason': 'unmodified_raw_reconstruction_after_terminal_fit_rejection',
        'fitFailureReason': complete_failure.get('reason'),
        'fitSelectionReason': report.get('reason'),
        'failedChecks': sorted(name for name, passed in checks.items() if passed is False),
        'rawReconstructionMotionGateFingerprint': gate_fingerprint,
        'fitInputPoseDigest': fit_input_digest,
    }


class FixedRig:
    """One set of offsets; root travel and local rotations are the only variables.

    Hip and collar sockets inherit the pelvis/chest transform. Their offsets
    cannot float independently. Axial twist is not inferred from joint positions.
    """
    def __init__(self, points, names):
        self.names = names
        self.contact_anchor_ids = None
        self.parents = [names.index(SMPL_JOINT_NAMES[SMPL_JOINT_PARENTS[SMPL_JOINT_NAMES.index(n)]] )
                        if n != 'pelvis' else -1 for n in names]
        self.order = [names.index(n) for n in SMPL_JOINT_NAMES]
        self.root = names.index('pelvis')
        self.fixed = {names.index(n) for n in ('left_hip', 'right_hip', 'left_collar', 'right_collar')}
        self.active = [j for j in self.order if j not in self.fixed]
        self.slots = {j: 3+3*i for i,j in enumerate(self.active)}
        self.width = 3+3*len(self.active)
        self.offsets = np.zeros((len(names), 3))
        self.initial = np.zeros((len(points), self.width))
        self.initial[:, :3] = points[:, self.root]
        matrices = {}
        axes = body_orientation_axes(points, names)
        matrices[self.root] = frame_basis(axes[:, 1], axes[:, 0])
        self.initial[:, self.slots[self.root]:self.slots[self.root]+3] = Rotation.from_matrix(matrices[self.root]).as_rotvec()
        for j in self.order[1:]:
            parent = self.parents[j]
            local = np.einsum('fji,fj->fi', matrices[parent], points[:, j]-points[:, parent])
            length = float(np.median(np.linalg.norm(local, axis=1)))
            if j in self.fixed:
                self.offsets[j] = unit(np.median(local, axis=0))*length
                matrices[j] = matrices[parent]
            else:
                self.offsets[j] = [0., length, 0.]
                rotation = transported_bone_rotations(local)
                self.initial[:, self.slots[j]:self.slots[j]+3] = rotation.as_rotvec()
                matrices[j] = matrices[parent]@rotation.as_matrix()
        # Calibrate anatomy, not pose symmetry. Each limb keeps its own local
        # rotations while matching bones share one length for the entire clip.
        for name in names:
            other = name.replace('left_', 'right_', 1)
            if not name.startswith('left_') or other not in names:
                continue
            left, right = names.index(name), names.index(other)
            length = (np.linalg.norm(self.offsets[left])+np.linalg.norm(self.offsets[right]))*.5
            if left in self.fixed:
                # Mirror sockets across the parent's sagittal (local x=0) plane;
                # a source chest twist must not become permanent anatomy.
                reflect = np.array([-1., 1., 1.])
                shared = (self.offsets[left]+self.offsets[right]*reflect)*.5
                self.offsets[left] = shared
                self.offsets[right] = shared*reflect
            self.offsets[left] = unit(self.offsets[left])*length
            self.offsets[right] = unit(self.offsets[right])*length
        # Center the neck attachment in the calibrated chest socket plane.
        # Preserve the head's world direction while rebasing its parent frame.
        self.project_neck_attachment(maximum_lateral_ratio=0.)
        self.material_reference_coordinates = self.initial.copy()
        self.dependencies = np.zeros((len(names)*3, self.width))
        for j in self.order:
            columns = [0, 1, 2]
            ancestor = j
            while ancestor >= 0:
                if ancestor in self.slots:
                    columns.extend(range(self.slots[ancestor], self.slots[ancestor]+3))
                ancestor = self.parents[ancestor]
            self.dependencies[j*3:j*3+3, columns] = 1.

    def project_neck_attachment(self, *, maximum_lateral_ratio):
        """Clamp socket offset analytically, retaining length and head direction."""
        self.initial[:] = project_neck_attachment_values(
            self.initial, self.offsets, self.names, self.active, maximum_lateral_ratio)

    def decode(self, values, *, project_socket=True):
        from .anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        # Same analytic socket clamp as sample_rig / export projection so residual,
        # keyframe acceptance, and interpolated playback share one neck attachment.
        values = np.asarray(values, dtype=float)
        if project_socket:
            values = project_neck_attachment_values(
                values, self.offsets, self.names, self.active,
                SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN)
        points = np.empty((len(values), len(self.names), 3))
        points[:, self.root] = values[:, :3]
        matrices = {}
        rotations = Rotation.from_rotvec(values[:, 3:].reshape(-1,3)).as_matrix().reshape(len(values),len(self.active),3,3)
        identity = np.tile(np.eye(3), (len(values),1,1))
        for j in self.order:
            local = rotations[:, (self.slots[j]-3)//3] if j in self.slots else identity
            parent = self.parents[j]
            matrices[j] = local if parent < 0 else matrices[parent]@local
            if parent >= 0:
                points[:, j] = points[:, parent]+np.einsum('fij,j->fi', matrices[j], self.offsets[j])
        return points

    def global_rotations(self, values, *, project_socket=True):
        """Return the same FK world matrices used by decode for every joint."""
        from .anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        values = np.asarray(values, dtype=float)
        if values.ndim == 1:
            values = values[None, :]
        if project_socket:
            values = project_neck_attachment_values(
                values, self.offsets, self.names, self.active,
                SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN)
        rotations = Rotation.from_rotvec(
            values[:, 3:].reshape(-1, 3)).as_matrix().reshape(
                len(values), len(self.active), 3, 3)
        identity = np.tile(np.eye(3), (len(values), 1, 1))
        world = {}
        for joint in self.order:
            local = rotations[:, (self.slots[joint] - 3) // 3] if joint in self.slots else identity
            parent = self.parents[joint]
            world[joint] = local if parent < 0 else world[parent] @ local
        return world

    def material_side_axes(self, values, source_axes, side):
        """Transport carried model foot-side axes through current rig FK rotation."""
        source_axes = np.asarray(source_axes, dtype=float)
        values = np.asarray(values, dtype=float)
        if values.ndim == 1:
            values = values[None, :]
        foot = self.names.index(f'{side}_foot')
        if source_axes.shape != (len(values), 3) or not np.isfinite(source_axes).all():
            raise ValueError('native material source side axes do not match rig frames')
        initial_world = self.global_rotations(self.material_reference_coordinates)[foot]
        current_world = self.global_rotations(values)[foot]
        local = np.einsum('fji,fj->fi', initial_world, source_axes)
        return np.einsum('fij,fj->fi', current_world, local)

    def fk_jacobian(self, values, *, project_socket=True):
        """Exact ∂decoded points/∂rig coordinates as a frame-block-diagonal
        sparse matrix.

        The chain recursion is the decode itself differentiated: a rotation
        vector ω_j moves every point in joint j's subtree by
        M_parent @ (∂R_j/∂ω_j) @ c where c is the point's offset in joint j's
        frame. ∂R_j/∂ω_j uses central differences on the 3x3 rotation matrices
        (three cheap batched conversions per joint - exact to ~1e-9 and
        decoupled from rotvec convention pitfalls). The neck socket clamp is
        piecewise; frames where it engages differentiate the clamp itself.
        """
        from scipy.sparse import coo_matrix
        from .anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        values = np.asarray(values, dtype=float)
        count = len(values)
        clamp_limit = SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN
        clamped = values
        if project_socket:
            clamped = project_neck_attachment_values(
                values, self.offsets, self.names, self.active, clamp_limit)
        clamp_active = np.any(clamped != values, axis=1) if project_socket else np.zeros(count, dtype=bool)
        step = 1e-6
        rotations = Rotation.from_rotvec(clamped[:, 3:].reshape(-1, 3)).as_matrix().reshape(count, len(self.active), 3, 3)
        rotvecs = clamped[:, 3:].reshape(count, len(self.active), 3)
        d_rotations = np.zeros((count, len(self.active), 3, 3, 3))
        for k in range(3):
            plus = rotvecs.copy()
            minus = rotvecs.copy()
            plus[:, :, k] += step
            minus[:, :, k] -= step
            d_plus = Rotation.from_rotvec(plus.reshape(-1, 3)).as_matrix().reshape(count, len(self.active), 3, 3)
            d_minus = Rotation.from_rotvec(minus.reshape(-1, 3)).as_matrix().reshape(count, len(self.active), 3, 3)
            d_rotations[:, :, :, :, k] = (d_plus - d_minus) / (2. * step)
        descendants = {j: [] for j in self.order}
        for j in self.order:
            ancestor = j
            while ancestor >= 0:
                if ancestor in self.slots:
                    descendants[ancestor].append(j)
                ancestor = self.parents[ancestor]
        row_indices, column_indices, entries = [], [], []
        joints_count = len(self.names)
        # Vectorized over frames: one einsum chain per (active joint,
        # descendant) pair, with index grids assembled as numpy arrays.
        identity = np.eye(3)
        matrices = {}
        points_all = np.empty((count, joints_count, 3))
        points_all[:, self.root] = clamped[:, :3]
        for j in self.order:
            parent = self.parents[j]
            local = (rotations[:, (self.slots[j] - 3) // 3]
                     if j in self.slots else identity[None, :, :])
            matrices[j] = local if parent < 0 else matrices[parent] @ local
            if parent >= 0:
                points_all[:, j] = (points_all[:, parent]
                                    + np.einsum('fij,j->fi', matrices[j], self.offsets[j]))
        frame_base_rows = np.arange(count)[:, None] * joints_count * 3
        frame_base_cols = np.arange(count)[:, None] * self.width
        axis_grid = np.arange(3)
        for j in self.active:
            parent = self.parents[j]
            matrix_parent = (identity if parent < 0 else matrices[parent])
            if matrix_parent.ndim == 2:
                matrix_parent = np.broadcast_to(matrix_parent, (count, 3, 3))
            d_rot = d_rotations[:, (self.slots[j] - 3) // 3]
            slot = self.slots[j]
            moved = [i for i in descendants[j] if not (i == j and parent < 0)]
            if not moved:
                continue
            moved_index = np.asarray(moved)
            # chain[f, i] = o_j + M_j^T (p_i - p_j) for descendants; exactly
            # o_j for i == j (the joint's own point rides on its bone).
            delta = (points_all[:, moved_index] - points_all[:, j][:, None, :])
            local_chain = np.einsum('fmi,fdm->fdi', matrices[j], delta)
            local_chain += self.offsets[j]
            # derivative[f, i, axis, comp] = Mp @ dR[..., comp] @ chain
            derivative = np.einsum(
                'fij,fjmc,fdm->fdic', matrix_parent, d_rot, local_chain)
            rows = (frame_base_rows[:, :, None] + moved_index[None, :, None] * 3 + axis_grid[None, None, :])
            cols = (frame_base_cols.reshape(count, 1, 1) + slot + axis_grid.reshape(1, 1, 3))
            rows = rows[:, :, :, None]
            cols = cols[:, :, None, :]
            row_indices.append(np.broadcast_to(rows, (count, len(moved), 3, 3)).ravel())
            column_indices.append(np.broadcast_to(cols, (count, len(moved), 3, 3)).ravel())
            entries.append(derivative.ravel())
        joint_index = np.asarray(self.order)
        rows = (frame_base_rows[:, :, None] + (joint_index[None, :, None] * 3 + axis_grid[None, None, :]))
        cols = (frame_base_cols.reshape(count, 1, 1) + axis_grid.reshape(1, 1, 3))
        eye = (axis_grid[None, None, :] == axis_grid[None, :, None]).astype(float)
        rows = rows[:, :, :, None]
        cols = cols[:, :, None, :]
        row_indices.append(np.broadcast_to(rows, (count, len(joint_index), 3, 3)).ravel())
        column_indices.append(np.broadcast_to(cols, (count, len(joint_index), 3, 3)).ravel())
        entries.append(np.broadcast_to(eye, (count, len(joint_index), 3, 3)).ravel())
        shape = (count * joints_count * 3, count * self.width)
        jacobian = coo_matrix(
            (np.concatenate(entries),
             (np.concatenate(row_indices), np.concatenate(column_indices))),
            shape=shape).tocsr()
        if not np.any(clamp_active) or not project_socket:
            return jacobian
        # Frames with an engaged neck clamp differentiate the clamp itself:
        # jacobian(original) = jacobian(clamped path) @ clamp_jacobian, where
        # clamp_jacobian is the identity with the active frames' neck/head
        # entries replaced by the clamp's own derivative (it only reads and
        # writes the neck/head rotation vectors).
        neck_slot = self.slots[self.names.index('neck')]
        head_slot = self.slots[self.names.index('head')]
        clamp_columns = list(range(neck_slot, neck_slot + 3)) + list(range(head_slot, head_slot + 3))
        clamped_frames = np.flatnonzero(clamp_active)
        clamp_outputs = np.asarray(clamp_columns, dtype=int)
        base = clamped[clamped_frames][:, clamp_outputs]
        clamp_derivatives = np.empty(
            (len(clamped_frames), len(clamp_outputs), len(clamp_columns)), dtype=float)
        # The socket projection changes only neck/head rotation coordinates.
        # Probe all clamped frames together instead of making six tiny calls per
        # frame and building a dense frame-by-frame identity map.
        for input_index, column in enumerate(clamp_columns):
            probes = values[clamped_frames].copy()
            probes[:, column] += step
            moved = project_neck_attachment_values(
                probes, self.offsets, self.names, self.active, clamp_limit)
            clamp_derivatives[:, :, input_index] = (
                moved[:, clamp_outputs] - base) / step

        # Compose only the changed neck/head columns. The full clamp Jacobian
        # is identity outside these small per-frame blocks, so multiplying by a
        # dense identity-like sparse matrix needlessly scales as frames × rig².
        clamp_derivatives[:, np.arange(len(clamp_outputs)), np.arange(len(clamp_columns))] -= 1.0
        correction_rows = np.broadcast_to(
            np.arange(len(clamped_frames))[:, None, None] * len(clamp_outputs)
            + np.arange(len(clamp_outputs))[None, :, None],
            clamp_derivatives.shape,
        )
        correction_columns = np.broadcast_to(
            clamped_frames[:, None, None] * self.width
            + np.asarray(clamp_columns)[None, None, :],
            clamp_derivatives.shape,
        )
        nonzero = clamp_derivatives != 0.0
        correction = coo_matrix(
            (clamp_derivatives[nonzero],
             (correction_rows[nonzero], correction_columns[nonzero])),
            shape=(len(clamped_frames) * len(clamp_outputs), shape[1]),
        ).tocsr()
        output_columns = (
            clamped_frames[:, None] * self.width + clamp_outputs[None, :]
        ).ravel()
        return jacobian + jacobian[:, output_columns] @ correction


def anatomical_structure_dependencies(rig, points, names):
    """Keep the structure residual Jacobian local to the affected chains."""
    rows = []
    for label in anatomical_structure_residuals(points, names, pose_only=True)[1]:
        reason, joint = label.split(':', 1)
        if reason == 'anatomy_degenerate_bone':
            affected = [joint, names[rig.parents[names.index(joint)]]]
        elif reason == 'anatomy_bilateral_proportions':
            affected = [joint, joint.replace('left_', 'right_', 1)]
            affected += [names[rig.parents[names.index(n)]] for n in affected.copy()]
        elif reason == 'anatomy_socket_alignment':
            suffix = 'hip' if joint == 'pelvis' else 'collar'
            affected = [joint, 'left_'+suffix, 'right_'+suffix]
        elif reason == 'anatomy_hinge_collapse':
            side, hinge = joint.split('_')
            affected = [side+'_'+n for n in (('hip','knee','ankle') if hinge == 'knee' else ('shoulder','elbow','wrist'))]
        elif reason == 'anatomy_spine_deviation':
            affected = ['pelvis', 'neck', joint]
        elif reason == 'anatomy_spine_fold':
            affected = ['pelvis', 'neck', joint, names[rig.parents[names.index(joint)]]]
        elif reason == 'anatomy_neck_fold':
            affected = ['spine3', 'neck', 'head']
        elif reason == 'anatomy_torso_bend':
            affected = ['left_hip', 'right_hip', 'spine1']
            affected += ['left_shoulder', 'right_shoulder'] if joint == 'shoulders' else ['neck']
        elif reason == 'anatomy_chest_attachment':
            affected = ['spine3', 'neck']
            affected += ['left_shoulder', 'right_shoulder'] if joint == 'shoulders' else ['left_collar', 'right_collar']
        else:
            raise ValueError('Missing anatomy residual dependencies: '+reason)
        dependency = joint_dependencies(rig, affected)
        dependency[:3] = 0.
        dependency[rig.slots[rig.root]:rig.slots[rig.root]+3] = 0.
        rows.append(dependency)
    return np.stack(rows)


def weighted_settling_speed(points, names, fps, weights):
    relative = body_relative_points(points, names)
    return float(np.sqrt(np.sum((np.diff(relative, axis=0)*fps*weights)**2)
                         / max(np.sum(weights)*3, 1.)))


def fit_failed_check_names(checks):
    """Return admission failures, excluding advisory source-deviation evidence."""
    return failed_check_names(checks)


def _refresh_native_foot_contact_tracks(rig, coordinates, tracks, evidence):
    """Serialize the same episode-bound material axes used by support checks."""
    from .surface_binding import _native_side_axes_for_coordinates
    bound_evidence = {**(evidence or {}), '_nativeFootMaterialTracks': tracks}
    side_axes = _native_side_axes_for_coordinates(rig, coordinates, bound_evidence)
    expected_sides = {side for side in ('left', 'right') if side in tracks}
    if side_axes is None or not expected_sides.issubset(side_axes):
        raise ValueError('native material side-axis binding is unavailable')
    from .contact_interpolation import refresh_contact_foot_tracks
    return refresh_contact_foot_tracks(
        rig, rig.decode(coordinates), tracks, side_axes=side_axes)


def native_material_tracks_active(tracks):
    return bool(isinstance(tracks, dict) and tracks.get('version') == 2
                and any(np.any((tracks.get(side) or {}).get('active', ()))
                        for side in ('left', 'right')))


def native_material_playback_sample_requirements(tracks, cursors, *, cyclic):
    """Expected dense playback samples by material mode and side.

    The rendered-pose proof owns the quarter-frame playback clock, and its
    required coverage depends on where episodes are active in that clock. This
    asks the production residual sampler for the exact query selection
    (episode boundaries, contact identity, interpolation envelope and exact-key
    exclusion) using neutral geometry, so expected counts cannot drift from
    the metrics they validate. Neutral points only avoid material-frame
    degeneracy; the returned counts do not depend on their values.
    """
    required = {'playbackStationarySampleCount': 0,
                'playbackHeightSampleCount': 0}
    by_side = {}
    if not (isinstance(tracks, dict) and tracks.get('version') == 2):
        return required, by_side
    positions = np.asarray(cursors, dtype=float).reshape(-1)
    if positions.size == 0:
        return required, by_side
    if not np.isfinite(positions).all():
        raise ValueError('native material playback cursors are malformed')
    sides = [side for side in ('left', 'right') if side in tracks]
    if not sides:
        return required, by_side
    names = [f'{side}_{part}' for side in sides for part in ('ankle', 'foot')]
    offsets = np.zeros((len(names), 3), dtype=float)
    points = np.zeros((len(positions), len(names), 3), dtype=float)
    for index in range(0, len(names), 2):
        offsets[index + 1] = [0., 0., .1]
        points[:, index + 1] = [.1, 0., 0.]
    from .contact_interpolation import native_material_playback_residuals
    _, metrics = native_material_playback_residuals(
        points, names, offsets, tracks, positions, wrap=cyclic,
        interpolation=INTERPOLATION, return_metrics=True)
    for key in required:
        required[key] = int(metrics.get(key) or 0)
    for side, row in (metrics.get('bySide') or {}).items():
        if not isinstance(row, dict):
            continue
        by_side[side] = {key: int(row.get(key) or 0) for key in required}
    return required, by_side


def native_material_dense_playback_cursors(frame_count, *, cyclic):
    """Renderer quarter-frame clock, or ``None`` when playback cannot sample.

    The native contact sampler rejects rigs with fewer than two frames, so a
    single-frame native material track has no supported dense playback clock
    at all (cyclic or not). Callers must fail closed instead of measuring an
    empty or unsupported clock.
    """
    if int(frame_count) < 2:
        return None
    interval_count = int(frame_count) if cyclic else int(frame_count) - 1
    return (np.arange(interval_count)[:, None]
            + np.array([.25, .5, .75])).ravel()


def native_material_track_frame_count(tracks):
    """Shared native-v2 side-track frame count, or ``None`` when inconsistent."""
    counts = {
        side: len((tracks.get(side) or {}).get('active') or ())
        for side in ('left', 'right')
        if isinstance(tracks.get(side), dict)}
    if not counts:
        return None
    unique = set(counts.values())
    if len(unique) != 1:
        return None
    return next(iter(unique))


def native_material_serialized_clock_lengths(payload):
    """Serialized frame clocks a native-v2 artifact must share, or ``None``.

    Playback validates a native side track against ``fixedRig.coordinates`` and
    rejects a payload whose ``frames`` or ``materialFrames`` clock differs. Reuse
    must enforce the same identities from the real artifact instead of deriving
    the clock only from the side-track ``active`` lengths, otherwise a corrupt
    cache can be admitted and then crash the renderer. Missing optional clocks
    are skipped, but a present malformed or empty clock yields ``None`` so the
    caller fails closed rather than bypassing the proof.
    """
    if not isinstance(payload, dict):
        return None
    clock_types = (list, tuple, np.ndarray)
    lengths = []
    fixed_rig = payload.get('fixedRig')
    if isinstance(fixed_rig, dict):
        if 'coordinates' in fixed_rig:
            coordinates = fixed_rig.get('coordinates')
            if not isinstance(coordinates, clock_types):
                return None
            lengths.append(len(coordinates))
        if 'materialFrames' in fixed_rig:
            material = fixed_rig.get('materialFrames')
            if not isinstance(material, dict) or 'referenceCoordinates' not in material:
                return None
            reference = material.get('referenceCoordinates')
            if not isinstance(reference, clock_types):
                return None
            lengths.append(len(reference))
    if 'frames' in payload:
        frames = payload.get('frames')
        if not isinstance(frames, clock_types):
            return None
        lengths.append(len(frames))
    return lengths


def native_material_key_sample_requirements_by_side(tracks):
    """Per-side exact-key counts using the shared episode-key ownership.

    ``native_material_key_sample_requirements`` owns the aggregate contract;
    this walks the same validated tracks and episode map so per-side coverage
    cannot drift from the aggregate demand it is checked against.
    """
    required_by_side = {}
    if not (isinstance(tracks, dict) and tracks.get('version') == 2):
        return required_by_side
    from .contact_sampling import _native_episode_by_frame
    from .contact_tracks import _validated_native_side_track
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        try:
            active, _, _, _ = _validated_native_side_track(
                track, len(track.get('active', ())), side)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        episode_by_frame = _native_episode_by_frame(track)
        counts = {'keyframeStationarySampleCount': 0,
                  'keyframeHeightSampleCount': 0}
        for frame in np.flatnonzero(active):
            episode = episode_by_frame.get(int(frame))
            if episode is None:
                continue
            mode = str(episode.get('mode'))
            if mode == 'stationary':
                counts['keyframeStationarySampleCount'] += 1
            elif mode == 'verticalOnly':
                counts['keyframeHeightSampleCount'] += 1
        required_by_side[side] = counts
    return required_by_side


def native_material_contact_domain(key_points, dense_points, names, offsets, tracks,
                                   dense_cursors, *, cyclic, key_side_axes,
                                   dense_side_axes, native_geometry, foot_scale,
                                   include_keyframe_clock=True, sample_rows_out=None):
    """One typed material-contact domain for iterate admission and final checks.

    Callers supply the actual stage geometry and its matching material axes;
    this function never substitutes stored joint points or a different q pose.

    ``include_keyframe_clock`` keeps the keyframe proof in the returned metrics
    and required counts. Rendered-pose evidence disables it because the exact
    keyframe contract is already measured on the raw candidate; the rendered
    call then proves only the dense playback clock without conflating the two.
    """
    from .contact_interpolation import (native_material_playback_residuals,
                                        native_material_key_sample_requirements)
    active = native_material_tracks_active(tracks)
    metrics = {'available': False, 'sampleCount': 0, 'maximumErrorMeters': 0.,
               'bySide': {}}
    required = {}
    frame_count = (
        len(key_points) if key_points is not None
        else native_material_track_frame_count(tracks))
    positions = np.asarray(dense_cursors if dense_cursors is not None else (),
                           dtype=float).reshape(-1)
    unsupported_clock = bool(
        active and (frame_count is None or frame_count < 2
                    or (dense_points is not None and positions.size == 0)))
    if unsupported_clock:
        # The production sampler refuses single-frame native tracks, so there
        # is no dense playback clock to prove. Exact keys are still measured
        # here so the raw proof stays truthful, but the verdict fails closed
        # with an explicit reason instead of raising an opaque reshape error.
        key_metrics = {}
        if include_keyframe_clock and key_points is not None:
            _, key_metrics = native_material_playback_residuals(
                key_points, names, offsets, tracks,
                np.arange(len(key_points), dtype=float),
                wrap=False, interpolation=INTERPOLATION, return_metrics=True,
                key_side_axes=key_side_axes, native_geometry=native_geometry,
                foot_scale=foot_scale)
            required = native_material_key_sample_requirements(tracks)
        metrics = merge_native_material_clock_metrics({}, key_metrics)
        return active, metrics, required, {
            'available': bool(metrics.get('available')),
            'passed': False,
            'reason': 'native_material_playback_clock_unsupported',
            'components': [],
        }
    if active:
        dense_metrics = {}
        if dense_points is not None:
            _, dense_metrics = native_material_playback_residuals(
                dense_points, names, offsets, tracks, dense_cursors, wrap=cyclic,
                interpolation=INTERPOLATION, return_metrics=True,
                fractional_side_axes=dense_side_axes,
                native_geometry=native_geometry, foot_scale=foot_scale,
                sample_rows_out=sample_rows_out)
        key_metrics = {}
        if include_keyframe_clock:
            _, key_metrics = native_material_playback_residuals(
                key_points, names, offsets, tracks,
                np.arange(len(key_points), dtype=float),
                wrap=False, interpolation=INTERPOLATION, return_metrics=True,
                key_side_axes=key_side_axes, native_geometry=native_geometry,
                foot_scale=foot_scale, sample_rows_out=sample_rows_out)
            required = native_material_key_sample_requirements(tracks)
        metrics = merge_native_material_clock_metrics(dense_metrics, key_metrics)
        playback_required = {}
        playback_by_side = {}
        if not include_keyframe_clock:
            try:
                playback_required, playback_by_side = (
                    native_material_playback_sample_requirements(
                        tracks, dense_cursors, cyclic=cyclic))
            except (KeyError, TypeError, ValueError, IndexError):
                # The sampling metric above proved the track readable; an
                # inability to derive expected coverage is missing proof.
                playback_required = {}
                playback_by_side = {}
                playback_requirement_failure = True
            else:
                playback_requirement_failure = False
            required = {**required, **playback_required}
        else:
            playback_requirement_failure = False
    else:
        playback_requirement_failure = False
        playback_by_side = {}
    verdict = (native_material_contact_verdict(
        metrics, required=required,
        required_by_side=(playback_by_side if not include_keyframe_clock else None))
        if active
               else {'available': False, 'passed': True, 'reason': None, 'components': []})
    if active and not include_keyframe_clock and playback_requirement_failure:
        verdict = {**verdict, 'passed': False,
                   'reason': 'native_material_required_proof_missing'}
    return active, metrics, required, verdict


def playback_path_admission_regressions(before, after, *, lost_rows_out=None):
    """Compare exact production playback verdicts, not repair-objective scores."""
    for measurement in (before, after):
        if not isinstance(measurement, dict):
            return ['playback_admission_unverified']
        clock = measurement.get('admissionClock') or {}
        if not isinstance(clock, dict):
            return ['playback_admission_unverified']
        times = clock.get('knotTimes')
        fps = clock.get('fps')
        checks = measurement.get('admissionChecks')
        rows = measurement.get('failedAdmissionRows')
        subdivisions = measurement.get('subdivisions')
        offset = clock.get('sampleOffset', 0.)
        if (not isinstance(checks, dict) or not checks
                or any(type(value) is not bool for value in checks.values())
                or not isinstance(rows, list)
                or any(not isinstance(row, list) or not row
                       or any(value is not None and type(value) not in (str, int)
                              for value in row) for row in rows)
                or type(subdivisions) is not int or subdivisions <= 0
                or not isinstance(offset, (float, int)) or not 0 <= offset < 1
                or type(clock.get('cyclic')) is not bool
                or not isinstance(fps, (float, int)) or not math.isfinite(fps) or fps <= 0
                or not isinstance(times, list) or not times
                or any(not isinstance(value, (int, float)) or not math.isfinite(value)
                       for value in times)
                or any(b <= a for a, b in zip(times, times[1:]))):
            return ['playback_admission_unverified']
        expected_count = (len(times) * subdivisions if clock['cyclic']
                          else (len(times) - 1) * subdivisions + (offset == 0.))
        if expected_count <= 0 or measurement.get('sampleCount') != expected_count:
            return ['playback_admission_unverified']
    if any(before.get(key) != after.get(key)
           for key in ('sampleCount', 'subdivisions', 'admissionClock')):
        return ['playback_admission_clock_changed']
    if before.get('sampledAdmissionCoverage') != after.get('sampledAdmissionCoverage'):
        return ['playback_admission_coverage_changed']
    old_checks, new_checks = before['admissionChecks'], after['admissionChecks']
    if old_checks.keys() != new_checks.keys():
        return ['playback_admission_checks_changed']
    failures = [
        f'playback_check_regressed:{key}'
        for key in old_checks if old_checks[key] and not new_checks[key]
    ]
    if before.get('seamContinuous') is True and after.get('seamContinuous') is not True:
        failures.append('playback_check_regressed:loopSeam')
    old_rows = {tuple(row) for row in before['failedAdmissionRows']}
    lost_rows = [row for row in after['failedAdmissionRows'] if tuple(row) not in old_rows]
    if lost_rows:
        failures.append('playback_admission_row_regressed')
        if lost_rows_out is not None:
            lost_rows_out.extend(lost_rows)
    return failures


def reliable_knee_hinge_dependencies(rig):
    basis = joint_dependencies(rig, ('pelvis', 'neck', 'left_shoulder', 'right_shoulder'))
    return np.stack([np.maximum(basis, joint_dependencies(rig, (a, h, b)))
                     for label, a, h, b, _ in ARTICULATIONS if label.endswith('_knee')])


def declared_jacobian_row_count(jacobian, initial):
    """Row count of a tail Jacobian without differentiating it.

    Every tail producer in this module knows the structural row layout of its
    conditional sections (an inactive section keeps its row with a zero
    derivative, it does not disappear). Expose that count on the callable so
    ``solve_trajectory`` can size the local slice instead of spending a full
    derivative evaluation only to read ``shape[0]``.

    Unknown callables keep the previous contract: one evaluation at ``initial``.
    """
    for attribute in ('row_count', 'n_rows'):
        declared = getattr(jacobian, attribute, None)
        if declared is not None:
            rows = int(declared)
            if rows < 0:
                raise ValueError('declared jacobian row_count must not be negative')
            return rows
    return int(jacobian(initial).shape[0])


def solve_trajectory(residual, initial, pattern, max_evaluations, *,
                     local_jacobian=None, tail_jacobian=None,
                     initial_jacobian=None, local_residual=None,
                     bounds=(-np.inf, np.inf)):
    # Use an absolute perturbation throughout the solve. Relative steps shrink
    # toward cancellation at tiny rotations, especially under stiff penalties.
    # Reuse the coloring; one-sided grouped differences avoid doubling all FK
    # and interpolated-frame evaluations as central differences would.
    started = monotonic()
    work = {
        'status': 'completed',
        'residualEvaluationCount': 0,
        'jacobianEvaluationCount': 0,
        'jacobianProbeResidualCount': 0,
        'residualWallSeconds': 0.,
        'jacobianWallSeconds': 0.,
        'totalWallSeconds': 0.,
        # One entry per residual evaluation: the cost sequence makes a
        # rejected first trial visible instead of collapsing it into an
        # unexplained zero-step return.
        'residualCosts': [],
        'residualEvaluationSeconds': [],
        'solverStatus': None,
        'solverCost': None,
        'solverOptimality': None,
        'solverNfev': None,
        'solverNjev': None,
        'solverMessage': None,
        'stepNorm': None,
    }

    _JACOBIAN_SECTION_TIMINGS.clear()

    def publish_jacobian_section_timings():
        work['jacobianSectionSeconds'] = {
            name: {'seconds': round(values[0], 6), 'calls': int(values[1])}
            for name, values in _JACOBIAN_SECTION_TIMINGS.items()
        }

    def timed_residual(values):
        moment = monotonic()
        errors = None
        try:
            errors = residual(values)
            return errors
        finally:
            elapsed = max(0., monotonic() - moment)
            work['residualEvaluationCount'] += 1
            work['residualWallSeconds'] += elapsed
            work['residualEvaluationSeconds'].append(elapsed)
            if errors is not None:
                array = np.asarray(errors, dtype=float).reshape(-1)
                work['residualCosts'].append(
                    0.5 * float(np.dot(array, array))
                    if np.all(np.isfinite(array)) else float('inf'))

    tail_rows = (0 if tail_jacobian is None
                 else declared_jacobian_row_count(tail_jacobian, initial))
    if tail_rows > pattern.shape[0]:
        raise ValueError(
            'declared tail row count exceeds the residual pattern')
    local_pattern = ((pattern[:-tail_rows] if tail_rows else pattern)
                     if local_jacobian is None else None)
    groups = group_columns(local_pattern) if local_jacobian is None else None
    tail_overlap = (TailJacobianOverlap(tail_jacobian)
                    if local_jacobian is not None and tail_rows else None)
    initial_values = np.asarray(initial, dtype=float).reshape(-1)
    seeded_jacobian = initial_jacobian
    if (seeded_jacobian is not None
            and getattr(seeded_jacobian, 'shape', None) != pattern.shape):
        seeded_jacobian = None

    def evaluate_local(values):
        if local_residual is not None:
            return local_residual(values)
        errors = timed_residual(values)
        return errors[:-tail_rows] if tail_rows else errors

    def jacobian(values):
        nonlocal seeded_jacobian
        moment = monotonic()
        probe_start = work['residualEvaluationCount']
        try:
            if seeded_jacobian is not None:
                if np.array_equal(np.asarray(values, dtype=float), initial_values):
                    result = seeded_jacobian
                    seeded_jacobian = None
                    return result
                seeded_jacobian = None
            if local_jacobian is not None:
                if tail_overlap is not None:
                    local, tail = tail_overlap.evaluate(local_jacobian, values)
                    return vstack([local, tail], format='csr')
                local = local_jacobian(values)
                return (vstack([local, tail_jacobian(values)], format='csr')
                        if tail_rows else local)
            local = approx_derivative(evaluate_local, values, method='2-point',
                abs_step=np.sqrt(np.finfo(float).eps), sparsity=(local_pattern, groups),
                bounds=bounds)
            return (vstack([local, tail_jacobian(values)], format='csr')
                    if tail_rows else local)
        finally:
            work['jacobianEvaluationCount'] += 1
            work['jacobianProbeResidualCount'] += (
                work['residualEvaluationCount'] - probe_start)
            work['jacobianWallSeconds'] += max(0., monotonic() - moment)
    # Coordinates are meters/radians; residual stiffness must not set trust-region units.
    try:
        try:
            solved = least_squares(timed_residual, initial, jac=jacobian,
                                   bounds=bounds,
                                   max_nfev=max_evaluations, ftol=TRAJECTORY_SOLVER_FTOL,
                                   xtol=None, gtol=1e-6,
                                   x_scale=1.0, tr_options={'maxiter': 600})
        finally:
            if tail_overlap is not None:
                tail_overlap.close()
                work['tailOverlap'] = dict(tail_overlap.stats)
            work['probePool'] = dict(shared_pool().stats)
    except TimeoutError as error:
        # SciPy cannot return an OptimizeResult when our budget fence raises.
        # Preserve the work already measured by the wrappers, without inventing
        # nfev, convergence, or an accepted step from residual trial evaluations.
        work['status'] = 'interrupted'
        work['reason'] = 'time_budget'
        work['evaluations'] = None
        work['totalWallSeconds'] = max(0., monotonic() - started)
        publish_jacobian_section_timings()
        error.solverWork = deepcopy(work)
        raise
    work['totalWallSeconds'] = max(0., monotonic() - started)
    publish_jacobian_section_timings()
    for attribute, key in (
            ('status', 'solverStatus'), ('cost', 'solverCost'),
            ('optimality', 'solverOptimality'), ('nfev', 'solverNfev'),
            ('njev', 'solverNjev'), ('message', 'solverMessage')):
        try:
            value = getattr(solved, attribute)
        except (AttributeError, TypeError):
            continue
        work[key] = value.item() if isinstance(value, np.generic) else value
    work['stepNorm'] = float(np.linalg.norm(
        np.asarray(solved.x, dtype=float).reshape(-1) - initial_values))
    work['evaluations'] = int(getattr(solved, 'nfev', 0) or 0)
    if work['residualEvaluationCount'] > 0:
        work['secondsPerResidualEvaluation'] = (
            work['residualWallSeconds'] / work['residualEvaluationCount'])
    else:
        work['secondsPerResidualEvaluation'] = None
    if work['jacobianEvaluationCount'] > 0:
        work['secondsPerJacobianEvaluation'] = (
            work['jacobianWallSeconds'] / work['jacobianEvaluationCount'])
    else:
        work['secondsPerJacobianEvaluation'] = None
    try:
        solved['solverWork'] = dict(work)
        solved['residualEvaluationCount'] = work['residualEvaluationCount']
        solved['jacobianEvaluationCount'] = work['jacobianEvaluationCount']
        solved['residualWallSeconds'] = work['residualWallSeconds']
        solved['jacobianWallSeconds'] = work['jacobianWallSeconds']
        solved['totalWallSeconds'] = work['totalWallSeconds']
    except (AttributeError, TypeError):
        pass
    return solved


def _native_fullsole_camera_yaw_by_side(
        base_fullsole_points, names, native_foot_tracks,
        source_projection_constraint, *, fps=30., material_side_axes=None, native_geometry=None):
    """Choose a common full-sole yaw from qualified camera rays.

    ``base_fullsole_points`` must already satisfy each episode's exact material
    anchor and sole-plane constraints. The returned yaw is an inference from
    the retained 2D camera rays; it is not an observed 3D heading.
    """
    points = np.asarray(base_fullsole_points, dtype=float)
    names = list(names)
    empty_report = {
        'available': False,
        'source': 'inferred_from_qualified_2d_camera_rays',
        'reason': None,
        'objective': 'minimum_absolute_angular_residual_p95_degrees',
        'bySide': {},
    }
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or not np.isfinite(points).all()):
        empty_report['reason'] = 'invalid_base_fullsole_points'
        return {}, empty_report
    if (not isinstance(native_foot_tracks, dict)
            or native_foot_tracks.get('version') != 2):
        empty_report['reason'] = 'validated_native_foot_tracks_unavailable'
        return {}, empty_report
    if (not isinstance(source_projection_constraint, dict)
            or source_projection_constraint.get('available') is not True):
        empty_report['reason'] = 'qualified_source_projection_unavailable'
        return {}, empty_report
    projection = np.asarray(source_projection_constraint.get('projection'), dtype=float)
    if projection.shape != (2, 3) or not np.isfinite(projection).all():
        empty_report['reason'] = 'invalid_source_projection'
        return {}, empty_report
    observations = source_projection_constraint.get('sourceFootRayObservations') or []
    if not observations:
        empty_report['reason'] = 'qualified_source_foot_rays_unavailable'
        return {}, empty_report

    from scipy.optimize import minimize_scalar

    yaw_by_side = {}
    report = dict(empty_report)
    report['bySide'] = {}
    for side in ('left', 'right'):
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict):
            continue
        active = np.asarray(track.get('active'), dtype=bool)
        anchor_ids = np.asarray(track.get('anchorIds'), dtype=object)
        if active.shape != (len(points),) or anchor_ids.shape != (len(points),):
            continue
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or foot_name not in names:
            continue
        ankle_index, foot_index = names.index(ankle_name), names.index(foot_name)
        episodes = []
        for episode in track.get('episodes') or []:
            if (not isinstance(episode, dict)
                    or episode.get('mode') != 'stationary'
                    or episode.get('regionRole') != 'full_sole'):
                continue
            try:
                first = int(episode['startFrame'])
                last = int(episode['endFrame'])
                target = np.asarray(episode['targetWorld'], dtype=float)
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
                anchor_id = episode['anchorId']
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (first < 0 or last < first or last >= len(points)
                    or target.shape != (3,) or normal.shape != (3,)
                    or not np.isfinite(target).all() or not np.isfinite(normal).all()
                    or not isinstance(anchor_id, str) or not anchor_id):
                continue
            normal_length = float(np.linalg.norm(normal))
            if normal_length <= 1e-9 or abs(normal_length - 1.) > 1e-5:
                continue
            normal = normal / normal_length
            interval_frames = np.arange(first, last + 1, dtype=int)
            frames = interval_frames[
                active[interval_frames]
                & (anchor_ids[interval_frames] == anchor_id)]
            if not len(frames):
                continue
            if any(np.any(np.isin(frames, prior['frames'])) for prior in episodes):
                episodes = []
                break
            episodes.append({
                'frames': frames,
                'first': first,
                'last': last,
                'target': target,
                'normal': normal,
                'ankleIndex': ankle_index,
                'footIndex': foot_index,
                'anchorId': anchor_id,
            })
        if not episodes:
            continue

        side_mapping = source_projection_constraint.get('sourceFootRaySideMapping') or {}
        side_observations = []
        for observation in observations:
            if not isinstance(observation, dict):
                continue
            source_side = observation.get('sourceSide')
            if source_side not in ('left', 'right') or side_mapping.get(source_side, source_side) != side:
                continue
            if (observation.get('motionSide', side) != side
                    or observation.get('ankleJointIndex') != ankle_index
                    or observation.get('footJointIndex') != foot_index):
                continue
            try:
                first_frame = int(observation['leftFrame'])
                last_frame = int(observation['rightFrame'])
                alpha = float(observation['alpha'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (first_frame < 0 or last_frame < 0 or first_frame >= len(points)
                    or last_frame >= len(points) or not np.isfinite(alpha)
                    or alpha < 0. or alpha > 1.):
                continue
            if any(first_frame in ep['frames'] and last_frame in ep['frames']
                   for ep in episodes):
                side_observations.append(observation)
        if not side_observations:
            continue

        side_constraint = dict(source_projection_constraint)
        side_constraint['sourceFootRayObservations'] = side_observations
        if material_side_axes is not None:
            if any('sourceRay' not in row for row in side_observations):
                raise ValueError('physical camera yaw requires observed source rays')
            # Initializing against raw rays while the objective and validator
            # use calibrated material rays imposes two different headings on
            # the same rigid sole. Preserve the source-owned calibration here.
            side_observations = _material_foot_ray_observations(side_observations)
            side_constraint['sourceFootRayObservations'] = side_observations

        def yawed_material_vectors(yaw, candidate):
            if material_side_axes is None:
                return None
            from .native_foot_observations import foot_markers_from_pose, projected_foot_vectors
            axes = {key:np.asarray(value,dtype=float).copy() for key,value in material_side_axes.items()}
            for episode in episodes:
                rotation = Rotation.from_rotvec(episode['normal']*float(yaw))
                axes[side][episode['frames']] = rotation.apply(axes[side][episode['frames']])
            # This initializer proposes rigid transforms of its already projected
            # key poses. Carry their material frames through the SAME pose clock.
            sampled_points=[];sampled_axes={key:[] for key in axes}
            for row in side_observations:
                left,right,alpha=row['leftFrame'],row['rightFrame'],row['alpha']
                sampled_points.append(candidate[left]*(1-alpha)+candidate[right]*alpha)
                for key,value in axes.items():
                    sampled_axes[key].append(value[left]*(1-alpha)+value[right]*alpha)
            markers=foot_markers_from_pose(np.asarray(sampled_points),names,sampled_axes,
                                           side_observations,native_geometry)
            return projected_foot_vectors(markers,projection)

        def yawed_points(yaw):
            candidate = points.copy()
            for episode in episodes:
                frames = episode['frames']
                normal = episode['normal']
                target = episode['target']
                ankle_i, foot_i = episode['ankleIndex'], episode['footIndex']
                ankle = points[frames, ankle_i]
                foot = points[frames, foot_i]
                offset_to_anchor = target[None, :] - ankle
                rotation = Rotation.from_rotvec(normal * float(yaw))
                rotated_offset = rotation.apply(offset_to_anchor)
                rotated_bone = rotation.apply(foot - ankle)
                candidate[frames, ankle_i] = target[None, :] - rotated_offset
                candidate[frames, foot_i] = (
                    candidate[frames, ankle_i] + rotated_bone)
            return candidate

        def score(yaw):
            candidate = yawed_points(yaw)
            evidence = _source_foot_ray_fit_evidence(candidate, side_constraint,
                physical_vectors=yawed_material_vectors(yaw,candidate))
            side_evidence = (evidence.get('bySide') or {}).get(side) or {}
            if (not side_evidence.get('available')
                    or side_evidence.get('degenerateObservationCount', 0)):
                return float('inf')
            return float(side_evidence['absoluteAngularResidualP95Degrees'])

        baseline = score(0.)
        if not np.isfinite(baseline):
            report['bySide'][side] = {
                'available': False,
                'reason': 'invalid_or_degenerate_qualified_camera_rays',
                'observationCount': len(side_observations),
            }
            continue

        # Search the physical yaw circle, then refine each sampled local
        # minimum. This avoids a clip-specific angle bound or preferred yaw.
        sample_count = 360
        step = (2. * np.pi) / sample_count
        samples = -np.pi + step * np.arange(sample_count, dtype=float)
        sample_scores = np.asarray([score(value) for value in samples], dtype=float)
        minima = [i for i in range(sample_count)
                  if sample_scores[i] <= sample_scores[(i - 1) % sample_count]
                  and sample_scores[i] <= sample_scores[(i + 1) % sample_count]]
        candidates = [(baseline, 0.)]
        for index in minima:
            center = float(samples[index])
            lower, upper = center - step, center + step
            result = minimize_scalar(
                score, bounds=(lower, upper), method='bounded',
                options={'xatol': 1e-9})
            if result.success and np.isfinite(result.fun):
                angle = float(np.arctan2(np.sin(result.x), np.cos(result.x)))
                candidates.append((float(result.fun), angle))
            candidates.append((float(sample_scores[index]), center))
        best_score = min(value for value, _ in candidates)
        tied = [(value, angle) for value, angle in candidates
                if value <= best_score + 1e-9]
        selected_score, selected_yaw = min(
            tied, key=lambda item: abs(item[1]))
        if selected_score >= baseline - 1e-9:
            selected_yaw, selected_score = 0., baseline
        yaw_by_side[side] = float(selected_yaw)
        report['bySide'][side] = {
            'available': True,
            'source': 'inferred_from_qualified_2d_camera_rays',
            'observationCount': len(side_observations),
            'episodeCount': len(episodes),
            'yawRadians': float(selected_yaw),
            'yawDegrees': float(np.degrees(selected_yaw)),
            'absoluteAngularResidualP95BeforeDegrees': float(baseline),
            'absoluteAngularResidualP95AfterDegrees': float(selected_score),
            'headingToleranceDegrees': float(
                _source_foot_ray_fit_evidence(points, side_constraint,
                    physical_vectors=yawed_material_vectors(0.,points))
                .get('bySide', {}).get(side, {}).get('headingToleranceDegrees') or 15.),
            'anchorAndPlanePreservedByConstruction': True,
            'endpointKind': 'native_material_toe' if material_side_axes is not None else 'rig_foot_joint',
        }
    report['available'] = bool(yaw_by_side)
    if not yaw_by_side:
        report['reason'] = 'no_qualified_fullsole_camera_ray_rows'
    return yaw_by_side, report


def _source_support_relative_fit_rows(candidate, constraint):
    """Match source-projected temporal travel, invariant to one constant offset."""
    pairs = _source_support_relative_fit_pairs(constraint)
    if not constraint.get('available') or not pairs:
        return np.empty(0, dtype=float)
    projection = constraint['projection']
    normalization = constraint['normalization']
    weight = constraint['supportRelativeWeight']
    rows = []
    for reference, observation in pairs:
        fitted_delta = _projected_source_support_delta(candidate, observation, projection)
        reference_delta = _projected_source_support_delta(candidate, reference, projection)
        source_delta = observation['sourceDelta'] - reference['sourceDelta']
        error = (fitted_delta - reference_delta) - source_delta
        confidence_weight = min(
            observation['confidenceWeight'], reference['confidenceWeight'],
        )
        rows.extend((weight * confidence_weight * error / normalization).tolist())
    return np.asarray(rows, dtype=float)


def _source_support_relative_fit_pairs(constraint):
    if not constraint.get('supportRelativeMaterialMotion', False):
        return []
    grouped = defaultdict(list)
    for observation in constraint.get('supportRelativeObservations') or []:
        grouped[observation.get('supportGroup')].append(observation)
    return [
        (observations[0], observation)
        for observations in grouped.values()
        for observation in observations[1:]
    ]


def _projected_source_support_delta(candidate, observation, projection):
    left, right, alpha = (
        observation['leftFrame'], observation['rightFrame'], observation['alpha'],
    )
    center_joints = observation['centerJointIndices']
    center = np.mean(candidate[left, center_joints], axis=0) * (1. - alpha)
    center += np.mean(candidate[right, center_joints], axis=0) * alpha
    support_joint = observation['supportJointIndex']
    support = (candidate[left, support_joint] * (1. - alpha)
               + candidate[right, support_joint] * alpha)
    return projection @ (center - support)


def _source_support_relative_fit_jacobian(
    constraint, *, frame_count, joint_count, rig, coordinates, fk_jacobian=None,
):
    pairs = _source_support_relative_fit_pairs(constraint)
    if not constraint.get('available') or not pairs:
        return csr_matrix((0, frame_count * rig.width))
    rows, columns, values = [], [], []
    projection = constraint['projection']
    normalization = constraint['normalization']
    weight = constraint['supportRelativeWeight']
    for observation_index, (reference, observation) in enumerate(pairs):
        confidence_weight = min(
            observation['confidenceWeight'], reference['confidenceWeight'],
        )
        gain = weight * confidence_weight / normalization
        for sample, sample_sign in ((observation, 1.), (reference, -1.)):
            left, right, alpha = (
                sample['leftFrame'], sample['rightFrame'], sample['alpha'],
            )
            endpoints = [(left, 1. - alpha)]
            if right != left:
                endpoints.append((right, alpha))
            center_joints = sample['centerJointIndices']
            support_joint = sample['supportJointIndex']
            for frame_index, interpolation_weight in endpoints:
                if interpolation_weight == 0.:
                    continue
                for output_axis in range(2):
                    row = observation_index * 2 + output_axis
                    for coordinate in range(3):
                        component_gain = (sample_sign * gain * interpolation_weight
                                          * projection[output_axis, coordinate])
                        if component_gain == 0.:
                            continue
                        center_gain = component_gain / len(center_joints)
                        for center_joint in center_joints:
                            rows.append(row)
                            columns.append((frame_index * joint_count + center_joint) * 3 + coordinate)
                            values.append(center_gain)
                        rows.append(row)
                        columns.append((frame_index * joint_count + support_joint) * 3 + coordinate)
                        values.append(-component_gain)
    point_jacobian = csr_matrix(
        (values, (rows, columns)),
        shape=(len(pairs) * 2, frame_count * joint_count * 3),
    )
    if fk_jacobian is None:
        fk_jacobian = rig.fk_jacobian(coordinates)
    return point_jacobian @ fk_jacobian


def _source_support_relative_fit_evidence(candidate, constraint):
    observations = constraint.get('supportRelativeObservations') or []
    confidence_weights = []
    for row in observations:
        try:
            weight = float(row.get('confidenceWeight'))
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(weight):
            confidence_weights.append(weight)
    confidence_summary = {
        'kind': 'fit_confidence_weight_sqrt_min_source_joint_confidence',
        'observationCount': len(confidence_weights),
        'minimum': min(confidence_weights) if confidence_weights else None,
        'median': float(np.median(confidence_weights)) if confidence_weights else None,
        'maximum': max(confidence_weights) if confidence_weights else None,
    }
    provenance = {
        'evidenceBasis': constraint.get('supportRelativeEvidenceBasis', 'unavailable'),
        'pixelTrackAvailability': constraint.get(
            'supportRelativePixelTrackAvailability',
            {'available': False, 'reason': 'pixel_track_provenance_unavailable'},
        ),
        'observationConfidenceWeight': confidence_summary,
        'cameraModel': constraint.get('cameraModel'),
    }
    if not constraint.get('available') or not observations:
        return {
            'available': False, 'status': 'not_applicable', 'passed': None,
            'reason': 'confirmed_source_support_unavailable',
            **provenance,
        }
    projection = constraint['projection']
    normalization = constraint['normalization']
    grouped = defaultdict(list)
    for observation in observations:
        grouped[observation.get('supportGroup')].append(observation)
    path_errors = []
    relevant_travel_ratios = []
    source_travel_by_support = {}
    fitted_travel_by_support = {}
    retention_by_support = {}
    position_offsets = []
    material_motion = False
    for support_group, group_observations in grouped.items():
        source_tracks = np.asarray([row['sourceDelta'] for row in group_observations], dtype=float)
        fitted_tracks = np.asarray([
            _projected_source_support_delta(candidate, row, projection)
            for row in group_observations
        ], dtype=float)
        if len(source_tracks) < 2:
            continue
        raw_error = fitted_tracks - source_tracks
        position_offsets.append(np.mean(raw_error, axis=0) / normalization)
        path_error = (fitted_tracks - fitted_tracks[0]) - (source_tracks - source_tracks[0])
        path_errors.extend(path_error[1:] / normalization)
        typical_source_distance = max(
            float(np.median(np.linalg.norm(source_tracks, axis=1))), 1e-9,
        )
        source_span = np.ptp(source_tracks, axis=0) / typical_source_distance
        fitted_span = np.ptp(fitted_tracks, axis=0) / typical_source_distance
        relevant_axes = source_span >= SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO
        ratios = np.divide(
            fitted_span,
            np.maximum(source_span, 1e-12),
            out=np.ones_like(fitted_span),
            where=relevant_axes,
        )
        source_travel_by_support[str(support_group)] = source_span.tolist()
        fitted_travel_by_support[str(support_group)] = fitted_span.tolist()
        retention_by_support[str(support_group)] = [float(value) for value in ratios]
        if np.any(relevant_axes):
            material_motion = True
            relevant_travel_ratios.extend(ratios[relevant_axes].tolist())
    path_errors = np.asarray(path_errors, dtype=float)
    rms_body_ratio = float(np.sqrt(np.mean(np.sum(path_errors ** 2, axis=1)))) if len(path_errors) else 0.
    minimum_travel_ratio = (
        float(np.min(relevant_travel_ratios)) if relevant_travel_ratios else None
    )
    position_offset_body_ratio = (
        float(np.sqrt(np.mean(np.sum(np.asarray(position_offsets) ** 2, axis=1))))
        if position_offsets else 0.
    )
    passed = (
        (not material_motion or rms_body_ratio <= SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO)
        and (minimum_travel_ratio is None
             or minimum_travel_ratio >= SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO)
    )
    return {
        'available': True,
        **provenance,
        'status': 'verified' if passed else 'failed',
        'passed': bool(passed),
        'observationCount': len(observations),
        'supportJointNames': constraint.get('supportRelativeJointNames') or [],
        'pixelTrackObservationCount': sum(
            row.get('sourceEvidence') == 'source_pixel_tracking' for row in observations),
        'relativePathRmsBodyRatio': rms_body_ratio,
        'relativePositionOffsetBodyRatio': position_offset_body_ratio,
        'sourceTravelRatiosBySupport': source_travel_by_support,
        'fittedTravelRatiosBySupport': fitted_travel_by_support,
        'travelRetentionRatiosBySupport': retention_by_support,
        'minimumRelevantTravelRetentionRatio': minimum_travel_ratio,
        'materialMotion': material_motion,
        'reason': 'source_path_mismatch' if material_motion and not passed else (
            'not_materially_moving' if not material_motion else None),
        'maximumRmsBodyRatio': SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO,
        'minimumTravelRetentionRatio': SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO,
        'minimumSourceTravelRelativeDistanceRatio': SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO,
    }


def _trajectory_fit_clock_digest(payload):
    """Bind the fit rows to their ordered playback and source sample identities."""
    fields = ('timeSec', 'sourceFrameIndex', 'sourceTimeSec',
              'cycleSourceFrameIndex', 'cycleSourceTimeSec', 'inferenceFrameIndex')
    return canonical_solver_input_digest({
        'fps': payload.get('fps'),
        'frames': [[frame.get(field) for field in fields]
                   for frame in payload.get('frames') or []],
    })


def _trajectory_fit_target_from_authority(authority, payload, shape, *, input_digest=None):
    """Resolve the generation target only when it belongs to this fitting input."""
    if not isinstance(authority, dict):
        return None
    provenance = authority.get('provenance') or {}
    digest = provenance.get('solverInputPayloadDigest')
    allowed = authority.get('trajectoryFitInputDigests') or []
    if (not digest or not isinstance(allowed, list)
            or (input_digest or canonical_solver_input_digest(payload)) not in (digest, *allowed)):
        return None
    target_provenance = authority.get('trajectoryFitTargetProvenance')
    if target_provenance is not None and (
            not isinstance(target_provenance, dict)
            or target_provenance.get('fitClockDigest') != _trajectory_fit_clock_digest(payload)):
        return None
    try:
        target = np.asarray(authority.get('trajectoryFitTarget'), dtype=float)
    except (TypeError, ValueError):
        return None
    return target if target.shape == shape and np.isfinite(target).all() else None


def _immutable_candidate_source_identity(payload, candidate):
    """Fail closed unless the candidate's source observations are the payload's.

    A warm start and immutable validation both need the exact same source
    timeline, pose observations, coordinate reference and camera that the
    candidate was authored against. Re-deriving any of them would make the
    candidate's own fit evidence describe a different movement.
    """
    expected = payload.get('sourcePoseCameraReference') or {}
    actual = candidate.get('sourcePoseCameraReference') or {}
    from .pose_fidelity import _canonical_source_pose_sha256
    for key in ('selectedSegmentSha256', 'parentSourceSha256'):
        left = (expected.get('sourceTimelineMapping') or {}).get(key)
        right = (actual.get('sourceTimelineMapping') or {}).get(key)
        if not left or left != right:
            raise ValueError('Immutable candidate source video identity differs')
    if (_canonical_source_pose_sha256(expected.get('sourcePose') or {})
            != _canonical_source_pose_sha256(actual.get('sourcePose') or {})):
        raise ValueError('Immutable candidate source observations differ')
    for reference in ('coordinateReference',):
        left = (expected.get(reference) or {}).get('frames') or []
        right = (actual.get(reference) or {}).get('frames') or []
        if not left or len(left) != len(right) or any(
                a.get('joints') != b.get('joints') for a, b in zip(left, right)):
            raise ValueError('Immutable candidate source coordinates differ')
    if (expected.get('camera', {}).get('cameraRotation')
            != actual.get('camera', {}).get('cameraRotation')):
        raise ValueError('Immutable candidate source camera differs')
    _immutable_candidate_object_binding(payload, candidate)


def _immutable_candidate_object_binding(payload, candidate):
    """Source owns evidence and geometry; the submitted artifact owns motion."""
    source_equipment = payload.get('equipmentConstraints') or {}
    candidate_equipment = candidate.get('equipmentConstraints') or {}
    shared = source_equipment.get('sharedObject')
    submitted = candidate_equipment.get('sharedObject')
    if shared is None and submitted is None:
        return
    motion_fields = {'poses', 'materialPhaseTrack'}
    separately_bound = motion_fields | {'sourceObservations'}
    if (not isinstance(shared, dict) or not isinstance(submitted, dict)
            or {k: v for k, v in source_equipment.items() if k != 'sharedObject'}
            != {k: v for k, v in candidate_equipment.items() if k != 'sharedObject'}
            or {k: v for k, v in shared.items() if k not in separately_bound}
            != {k: v for k, v in submitted.items() if k not in separately_bound}
            # Source observations can be native tuples before serialization.
            # Compare their canonical JSON, not the in-memory container type.
            or ('sourceObservations' in shared) != ('sourceObservations' in submitted)
            or _binding_digest(shared.get('sourceObservations'))
            != _binding_digest(submitted.get('sourceObservations'))
            or any(payload.get(k) != candidate.get(k) for k in (
                'sourceObjectBinding', 'inferredSupportTimeline',
                'inferredSupportMapping', 'inferredSupportModel'))):
        raise ValueError('Immutable candidate object or inferred support evidence differs')


def _canonical_binding_payload(value):
    """Deterministic JSON-compatible projection for identity digests."""
    if isinstance(value, dict):
        return {str(key): _canonical_binding_payload(item)
                for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical_binding_payload(item) for item in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _binding_digest(value):
    import hashlib
    import json
    payload = json.dumps(_canonical_binding_payload(value),
                         sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()
