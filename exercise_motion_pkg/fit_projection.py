"""Calibrate image observations and check support and articulation during initialization."""
from __future__ import annotations

import hashlib
import json
import math
import numpy as np
from collections import defaultdict
from .support_contacts import _airborne_epoch_track, _airborne_scoped_anchor_id
from .fit_identity import _fit_source_interval_selection
from .fit_observations import (
    SOURCE_PROJECTION_FIT_WEIGHT, SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO,
    _source_foot_ray_fit_evidence, _source_foot_ray_heading_tolerance_radians, hinge_coordinates,
    transported_hinge_dots,
)
from .kinematic_policy import ANATOMY_FIT_MARGIN
from .anatomy_constraints import ARTICULATIONS, angles
from .rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
from .sequence_geometry import frame_basis
from .motion_metrics import body_orientation_axes


KEYFRAME_CONTACT_LIMIT_METERS = .0005


def support_foot_direction_changes(reference, candidate, names, direction_authority=None,
                                   heading_authority=None):
    """Body-local source foot-direction differences with constituent authority.

    ``heading_authority`` optionally narrows the heading component only. A
    reconstructed ankle-to-foot heading does not independently observe yaw, so
    frames whose heading is owned by observed camera rays keep their measured
    ray constraint instead of also being scored against the reconstructed 3D
    direction. Pitch authority is unchanged.
    """
    source, corrected = np.asarray(reference), np.asarray(candidate)
    result = {}
    for side in ('left', 'right'):
        ankle, foot = side+'_ankle', side+'_foot'
        if ankle not in names or foot not in names:
            continue
        source_axes = body_orientation_axes(source, names)
        corrected_axes = body_orientation_axes(corrected, names)
        if source_axes.shape != corrected_axes.shape or source_axes.shape[1] < 2:
            continue
        source_basis = frame_basis(source_axes[:, 1], source_axes[:, 0])
        corrected_basis = frame_basis(corrected_axes[:, 1], corrected_axes[:, 0])
        source_vector = source[:, names.index(foot)]-source[:, names.index(ankle)]
        corrected_vector = corrected[:, names.index(foot)]-corrected[:, names.index(ankle)]
        source_local = np.einsum('fji,fj->fi', source_basis, source_vector)
        corrected_local = np.einsum('fji,fj->fi', corrected_basis, corrected_vector)
        qualified = (np.ones(len(source), dtype=bool) if direction_authority is None else
                     np.all(np.asarray(direction_authority)[:, [names.index(ankle), names.index(foot)]], axis=1))
        heading_qualified = qualified
        if heading_authority is not None:
            mask = np.asarray((heading_authority or {}).get(
                side, np.zeros(len(source), dtype=bool)), dtype=bool)
            if mask.shape != qualified.shape:
                raise ValueError(f'{side} heading authority mask must match frames')
            heading_qualified = qualified & mask
        source_heading = np.arctan2(source_local[:, 2], source_local[:, 0])
        corrected_heading = np.arctan2(corrected_local[:, 2], corrected_local[:, 0])
        heading = np.abs(np.arctan2(np.sin(corrected_heading-source_heading),
                                    np.cos(corrected_heading-source_heading)))
        source_pitch = np.arctan2(source_local[:, 1], np.linalg.norm(source_local[:, [0, 2]], axis=1))
        corrected_pitch = np.arctan2(corrected_local[:, 1], np.linalg.norm(corrected_local[:, [0, 2]], axis=1))
        result[side] = {'headingDeltaRadians': heading,
                        'pitchDeltaRadians': np.abs(corrected_pitch-source_pitch),
                        'qualifiedMask': qualified,
                        'headingQualifiedMask': heading_qualified}
    return result


def support_initialization_articulation_regressions(
        reference, candidate, names, *, fps=30., ankle_excursion_masks=None,
        ankle_evidence_masks=None, direction_authority=None,
        foot_pitch_authority_mask_by_side=None, source_projection_constraint=None):
    """Reject support initialization that changes qualified leg/foot evidence.

    Ankle-to-foot world vectors from reconstructed joints do not independently
    observe yaw. Use the retained camera projection for heading, and only use
    source-conditioned pitch rows on their qualified observation mask.
    """
    source = np.asarray(reference, dtype=float)
    corrected = np.asarray(candidate, dtype=float)
    if source.shape != corrected.shape or source.ndim != 3 or source.shape[1:] != (len(names), 3):
        return [{'feature': 'shape', 'reason': 'incompatible_support_articulation'}]
    if not np.isfinite(source).all() or not np.isfinite(corrected).all():
        return [{'feature': 'coordinates', 'reason': 'nonfinite_support_articulation'}]

    regressions = []
    for label, a, b, c, tolerance in ARTICULATIONS:
        if not label.endswith(('_knee', '_ankle')) or not {a, b, c}.issubset(names):
            continue
        indices = [names.index(joint) for joint in (a, b, c)]
        delta = np.abs(angles(*(corrected[:, index] for index in indices))
                       - angles(*(source[:, index] for index in indices)))
        if label.endswith('_ankle') and foot_pitch_authority_mask_by_side is not None:
            # Reconstructed ankle-to-foot vectors do not observe the foot
            # direction (see docstring); the ankle angle is source evidence only
            # on rows where the foot direction is actually observed.
            side_name = label.split('_', 1)[0]
            observed = np.asarray(
                (foot_pitch_authority_mask_by_side or {}).get(side_name, np.zeros(len(source))),
                dtype=bool)
            if observed.shape == delta.shape:
                delta = delta[observed]
        percentile = float(np.percentile(np.rad2deg(delta), 95)) if delta.size else 0.
        if percentile > tolerance:
            regressions.append({
                'feature': label, 'p95ChangeDegrees': percentile,
                'toleranceDegrees': float(tolerance),
            })
        source_angles = angles(*(source[:, index] for index in indices))
        corrected_angles = angles(*(corrected[:, index] for index in indices))
        side = label.split('_', 1)[0]
        episode_mask = (ankle_excursion_masks or {}).get(side) if label.endswith('_ankle') else None
        if episode_mask is not None:
            episode_mask = np.asarray(episode_mask, dtype=bool)
            evidence_mask = np.asarray(
                (ankle_evidence_masks or {}).get(side, np.ones(len(source), dtype=bool)),
                dtype=bool)
            if episode_mask.shape != (len(source),):
                regressions.append({
                    'feature': f'{label}_excursion',
                    'reason': 'incompatible_full_sole_excursion_mask',
                })
                continue
            if evidence_mask.shape != (len(source),):
                regressions.append({
                    'feature': f'{label}_excursion',
                    'reason': 'incompatible_source_evidence_mask',
                })
                continue
            for authority, intervals in (
                    ('full_sole', episode_mask & evidence_mask),
                    ('raw_contact_state', ~episode_mask & evidence_mask)):
                edges = np.diff(np.r_[False, intervals, False].astype(np.int8))
                for start, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                    source_range = float(np.ptp(source_angles[start:stop]))
                    if source_range <= np.deg2rad(20.):
                        continue
                    range_ratio = float(np.ptp(corrected_angles[start:stop]) / source_range)
                    if not support_joint_range_preserved({label: range_ratio}):
                        regressions.append({
                            'feature': f'{label}_{authority}_episode_excursion',
                            'startFrame': int(start), 'endFrame': int(stop - 1),
                            'preservedRatio': range_ratio,
                            'minimumPreservedRatio': SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO,
                        })
        else:
            source_range = float(np.ptp(source_angles))
            if source_range > np.deg2rad(20.):
                range_ratio = float(np.ptp(corrected_angles) / source_range)
                if not support_joint_range_preserved({label: range_ratio}):
                    regressions.append({
                        'feature': f'{label}_excursion',
                        'preservedRatio': range_ratio,
                        'minimumPreservedRatio': SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO,
                    })

    from .anatomy_constraints import hinge_direction_events
    regressions.extend(
        {**event, 'feature': event['joint'] + '_bend_direction'}
        for event in hinge_direction_events(corrected, names, source, fps=fps, direction_authority=direction_authority)
        if event['joint'].endswith('_knee'))

    for side, changes in support_foot_direction_changes(
            source, corrected, names, direction_authority).items():
        pitch_authority = np.asarray(
            (foot_pitch_authority_mask_by_side or {}).get(side, np.zeros(len(source))),
            dtype=bool)
        if pitch_authority.shape != (len(source),):
            regressions.append({
                'feature': f'{side}_heel_pitch',
                'reason': 'incompatible_qualified_pitch_authority',
            })
            continue
        tolerance = next(tolerance for label, _, _, _, tolerance in ARTICULATIONS
                         if label == side+'_ankle')
        if np.any(pitch_authority):
            change = float(np.percentile(
                np.rad2deg(changes['pitchDeltaRadians'][pitch_authority]), 95))
            if change > tolerance:
                regressions.append({'feature': side+'_heel_pitch', 'p95ChangeDegrees': change,
                                    'toleranceDegrees': float(tolerance)})
    if source_projection_constraint is not None:
        camera_heading = _source_foot_ray_fit_evidence(corrected, source_projection_constraint)
        regressions.extend(_source_foot_ray_heading_regressions(camera_heading))
    return regressions


CONTACT_FIT_WEIGHT = 10. / (.8 * PLAYBACK_CONTACT_LIMIT_METERS)
ANATOMY_FIT_WEIGHT = 10000.


def fit_anatomy_structure_residuals(points, names, reference, *, span_targets=None, head_reference=None):
    """Use the same existing anatomy repair rows required by final acceptance.

    The fit objective receives ``ANATOMY_FIT_MARGIN`` so an active-set hinge at
    its sharp boundary has a continuous derivative; validation and repair keep
    the exact ``margin=0`` threshold through the same producer.
    """
    from .anatomical_repair import repair_residuals
    return repair_residuals(points, names, span_targets, reference=reference,
                            head_reference=head_reference, margin=ANATOMY_FIT_MARGIN)[0]


SOURCE_SUPPORT_RELATIVE_FIT_MULTIPLIER = 6.0
SOURCE_SUPPORT_RELATIVE_MIN_CONFIDENCE = .35
SOURCE_SUPPORT_RELATIVE_MIN_OBSERVATIONS = 3
SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO = .12
# Treat suppression beyond half of a materially visible source excursion as a
# fit failure; movement below 8% of pelvis-to-support image distance is not
# distinguishable from small pose-estimation drift for this gate.
SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO = .5
SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO = .08
SOURCE_CYCLE_BOUNDARY_FIT_MULTIPLIER = 2.0
SOURCE_CYCLE_BOUNDARY_MIN_EFFECTIVE_OBSERVATIONS = 3
SOURCE_ENDPOINT_POSTURE_FIT_MULTIPLIER = 1.5
SOURCE_ENDPOINT_POSTURE_MIN_WINDOW_SECONDS = 0.05
SOURCE_ENDPOINT_POSTURE_MAX_WINDOW_SECONDS = 0.2


def source_support_authority(payload, support_evidence, trajectory_evidence):
    """Separate verified support, unresolved required support, and N/A.

    An unknown contact state never creates a plant. Floor-contact mode alone
    does not imply stationary support (walking, rolling and gliding all use
    intermittent ground contact). Only timed observed stationary ground
    contacts or independently confirmed stationary body support authorize a
    planted-support claim.
    """
    from .support_contacts import (
        is_observed_ground_contact, is_observed_support_contact, is_observed_nonfoot_support_contact,
        motion_support_contacts, nonfoot_support_source_bound,
    )
    from .contact_exposures import is_stationary_contact
    from .body_support_observation import observed_body_support_contacts

    support_evidence = support_evidence if isinstance(support_evidence, dict) else {}
    body_support = support_evidence.get('bodySupport') or {}
    mode = str(payload.get('groundContactMode') or 'unknown').casefold()
    contacts = motion_support_contacts(support_evidence)
    def _is_xyz_anchor_contact(contact):
        if contact.get('verticalOnly') is True:
            return False
        if (contact.get('contactState') == 'toe_only'
                and contact.get('verticalOnly') is not False):
            return False
        return True
    observed_stationary_contacts = [
        contact for contact in contacts
        if is_stationary_contact(contact)
        and _is_xyz_anchor_contact(contact)
        and is_observed_ground_contact(contact, support_evidence)
    ]
    observed_stationary_support_contacts = [
        contact for contact in contacts
        if is_stationary_contact(contact)
        and _is_xyz_anchor_contact(contact)
        and is_observed_support_contact(contact, support_evidence)
    ]
    observed_non_ground_support_contacts = [
        contact for contact in observed_stationary_support_contacts
        if not is_observed_ground_contact(contact, support_evidence)
    ]
    # Body roles count only when the observation rows themselves verify the
    # exact source identity; a model-owned persistent anchor is not an extra
    # unobserved source fact.
    body_observation = support_evidence.get('bodySupportObservation') or {}
    verified_body_roles = (
        observed_body_support_contacts(body_observation)
        if nonfoot_support_source_bound(support_evidence) else set())
    # Ankle roles also require the canonical-pose-backed per-sample receipt;
    # a stale body-role summary plus old timeline rows cannot restore authority.
    verified_ankle_roles = {
        str(contact.get('jointName') or '')
        for contact in observed_stationary_support_contacts
        if str(contact.get('jointName') or '').endswith('_ankle')
        and is_observed_nonfoot_support_contact(contact, support_evidence)
    }
    verified_body_roles = {
        joint for joint in verified_body_roles if not joint.endswith('_ankle')
    } | verified_ankle_roles
    def source_verifies_body_anchor(joint):
        if joint in verified_body_roles:
            return True
        # Hand materialization uses the physical hand landmark when available,
        # while source contact rows are intentionally tracked at the wrist.
        if joint.endswith('_hand'):
            side = joint.rsplit('_', 1)[0]
            return f'{side}_wrist' in verified_body_roles
        return False

    nonfoot_limb_suffixes = ('_ankle', '_knee', '_wrist', '_hand')
    observed_nonfoot_body_roles = {
        joint for joint in (body_support.get('stationaryJoints') or [])
        if source_verifies_body_anchor(joint) and joint.endswith(nonfoot_limb_suffixes)
    }
    source_verified_body_joints = [
        joint for joint in (body_support.get('stationaryJoints') or [])
        if not joint.endswith(nonfoot_limb_suffixes) or source_verifies_body_anchor(joint)
    ]
    body_required = body_support.get('required') is True
    body_confirmed = (
        body_required and body_support.get('status') == 'confirmed'
        and bool(source_verified_body_joints)
    )
    required = bool(body_required or observed_stationary_support_contacts)
    if not required:
        observed_dynamic_ground_contacts = [
            contact for contact in contacts
            if (str(contact.get('contactMotion') or '').casefold()
                in {'sliding', 'rolling', 'moving'}
                or contact.get('allowSliding') is True)
            and is_observed_ground_contact(contact, support_evidence)
        ]
        unregistered_toe_only_contacts = [
            contact for contact in contacts
            if is_stationary_contact(contact)
            and contact.get('contactState') == 'toe_only'
            and contact.get('verticalOnly') is True
            and contact.get('_fitStationarityAuthority')
            == 'toe_only_height_without_scene_registered_material_anchor'
            and is_observed_ground_contact(contact, support_evidence)
        ]
        status = (
            'unresolved' if mode in {'continuous', 'intermittent'}
            and not observed_dynamic_ground_contacts
            else 'not_applicable'
        )
        reason = (
            'toe_only_without_scene_registration'
            if status == 'unresolved' and unregistered_toe_only_contacts
            else (
                'stationary_contact_evidence_unavailable'
                if status == 'unresolved'
                else 'no_stationary_support_claim_from_source_evidence'
            )
        )
        return {
            'required': False, 'status': status, 'passed': None,
            'reason': reason,
            'groundContactMode': mode,
            'observedContactCount': len(observed_stationary_contacts),
            'observedSupportContactCount': len(
                observed_stationary_support_contacts),
            'observedNonGroundSupportContactCount': len(
                observed_non_ground_support_contacts),
            'observedDynamicGroundContactCount': len(observed_dynamic_ground_contacts),
            'unregisteredStationaryToeContactCount': len(unregistered_toe_only_contacts),
        }

    reasons = []
    trajectory_evidence = trajectory_evidence if isinstance(
        trajectory_evidence, dict) else {}
    # Generic support anchors are preferred; retain the ground field fallback so
    # cached trajectory evidence from the ground-only policy still works.
    observed_anchors = int(trajectory_evidence.get('observedSupportAnchorSampleCount')
                           if trajectory_evidence.get('observedSupportAnchorSampleCount')
                           is not None else
                           (trajectory_evidence.get('observedGroundAnchorSampleCount') or 0))
    body_support_anchors = int(
        trajectory_evidence.get('observedBodySupportAnchorSampleCount') or 0)
    anchors = observed_anchors + body_support_anchors
    ground_anchors = int(
        trajectory_evidence.get('observedGroundAnchorSampleCount') or 0)
    support_anchor_confirmed = anchors > 0
    if not body_confirmed and not support_anchor_confirmed:
        reasons.append('observed_stationary_support_anchor_unavailable')
    camera_authority = trajectory_evidence.get('sourceCameraAuthority')
    # Camera and anchored-fit authority gate every observed non-foot support
    # role, not only the foot path; a confirmed body/ankle role must not
    # short-circuit trajectory proof.
    requires_source_proof = (
        support_anchor_confirmed
        or bool(observed_non_ground_support_contacts)
        or bool(observed_nonfoot_body_roles)
    )
    if requires_source_proof and camera_authority != 'retained_source_correction_camera':
        reasons.append('retained_source_camera_authority_unavailable')
    if requires_source_proof and trajectory_evidence.get('eligible') is not True:
        reasons.extend(trajectory_evidence.get('eligibilityReasons') or [
            'anchored_source_fit_validation_unavailable'])
    reasons = list(dict.fromkeys(reasons))
    passed = not reasons
    return {
        'required': True,
        'status': 'verified' if passed else 'unresolved',
        'passed': bool(passed),
        'reason': None if passed else 'required_support_validation_unresolved',
        'unresolvedReasons': reasons,
        'groundContactMode': mode,
        'observedContactCount': len(observed_stationary_contacts),
        'observedSupportContactCount': len(observed_stationary_support_contacts),
        'observedNonGroundSupportContactCount': len(
            observed_non_ground_support_contacts),
        'observedNonFootBodyRoleCount': len(observed_nonfoot_body_roles),
        'observedGroundAnchorSampleCount': ground_anchors,
        'observedSupportAnchorSampleCount': observed_anchors,
        'observedBodySupportAnchorSampleCount': body_support_anchors,
        'bodySupportConfirmed': bool(body_confirmed),
        'sourceCameraAuthority': camera_authority,
        'sourceToMotionSideMapping': trajectory_evidence.get(
            'sourceToMotionSideMapping') or {},
    }


def intentional_open_loop_seam(payload):
    """Fit kept an otherwise-valid body with an honest non-continuous wrap."""
    report = payload.get('controlledMotionFit') or {}
    return bool(
        report.get('applied')
        and (
            report.get('reason') == 'validated_controlled_motion_open_seam'
            or report.get('loopSeamOpen') is True
        )
    )


def source_foot_patch_clock_failure(payload, evidence=None):
    """Reject malformed declared source-patch clocks before they erase support.

    Foot-patch states and timestamps are native source evidence. A selected
    cycle may change the fit-frame subset, but must not leave those arrays at
    different lengths or make every overlapping real source frame unmap.
    """
    source_evidence = evidence if isinstance(evidence, dict) else (
        payload.get('sourceFootSupportEvidence') or {})
    patch = source_evidence.get('footPatchEvidence') or {}
    if patch.get('available') is not True:
        return None
    if patch.get('sourceTimeBasis') != 'absolute_source_video':
        if (patch.get('sourceTimeBasis') is not None
                or patch.get('sourceTimesSec') is not None):
            return {'reason': 'source_foot_patch_clock_invalid',
                    'detail': 'unsupported_source_time_basis'}
        return None
    native_times = patch.get('sourceTimesSec')
    feet = patch.get('feet') or {}
    if not isinstance(native_times, list) or not native_times:
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'absolute_source_times_missing'}
    state_counts = {
        side: len(record.get('states'))
        for side, record in feet.items()
        if isinstance(record, dict) and isinstance(record.get('states'), list)
    }
    if (not state_counts or any(count != len(native_times)
                                for count in state_counts.values())):
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'state_timestamp_count_mismatch',
                'sourceTimestampCount': len(native_times),
                'stateCountsBySide': state_counts}
    frames = [frame for frame in (payload.get('frames') or [])
              if isinstance(frame, dict)]
    frame_times = [None if frame.get('syntheticLoopBridge')
                   else frame.get('sourceTimeSec') for frame in frames]
    real_times = []
    for value in frame_times:
        try:
            time_value = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(time_value):
            real_times.append(time_value)
    if not real_times:
        return None
    try:
        native_clock = np.asarray(native_times, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'invalid_absolute_source_times'}
    if (not np.isfinite(native_clock).all()
            or np.any(np.diff(native_clock) <= 0.)):
        return {'reason': 'source_foot_patch_clock_invalid',
                'detail': 'nonmonotonic_or_nonfinite_absolute_source_times'}
    from .support_contacts import mapped_foot_patch_state_indices
    mapped = mapped_foot_patch_state_indices(
        source_evidence,
        frame_times,
        len(frames),
        source_timeline_mapping=(
            (payload.get('sourcePoseCameraReference') or {}).get('sourceTimelineMapping')
            if isinstance(payload.get('sourcePoseCameraReference'), dict)
            else None
        ),
    )
    if real_times and not np.any(mapped >= 0):
        return {'reason': 'source_foot_patch_clock_unmapped',
                'detail': 'real_source_frames_all_unmapped',
                'realSourceFrameCount': len(real_times),
                'sourceTimestampCount': len(native_times),
                'stateCountsBySide': state_counts}
    return None


def support_joint_range_preserved(articulation_ratios):
    """Under body support, jointRange is articulation excursion only.

    World-space spans also encode torso placement/orientation that observed
    support is allowed to correct, so they must not AND with articulation.
    """
    return (all(ratio >= SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO
                for ratio in articulation_ratios.values())
            if articulation_ratios else True)


ROOT_CONTACT_REPAIR_SUBFRAME_STEP = .25
ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS = .02


def _dense_cyclic_root_samples(roots, *, count, fps, scale,
                               step=ROOT_CONTACT_REPAIR_SUBFRAME_STEP):
    """Sample the production dense-root clock from root translations alone.

    The playback root gate reads the Hermite-interpolated pelvis positions on
    the quarter-frame render clock, including both wrap stencils. Root
    interpolation is independent of the rotation channels, so this evaluates
    exactly the gate owner's root path without re-sampling every joint.
    """
    from .rig_interpolation import hermite_samples
    from .quarter_frame_playback import dense_root_continuity_samples
    roots = np.asarray(roots, dtype=float).reshape(-1, 3)
    cursors = np.arange(0., float(count), float(step))
    first = np.floor(cursors).astype(int)
    last = (first + 1) % int(count)
    alpha = cursors - first
    sampled = hermite_samples(roots, first, last, alpha, wrap=True,
                              quaternion=False, smooth_limiter=True)
    samples = dense_root_continuity_samples(
        cursors, sampled, fps=fps, scale=scale, period=count)
    return cursors, sampled, samples


def _worst_dense_root_sample(samples):
    return max(samples, key=lambda sample: sample['secondDifferenceMetersAt30Hz'])


def _leg_plant_chain(rig, side):
    """``(hip, knee, ankle, foot)`` joints for one side, or ``None``.

    The root re-plant owns only the standard knee -> ankle -> foot articulation
    below the hip socket. Another layout is refused instead of guessed.
    """
    names = list(rig.names)
    parents = list(rig.parents)
    chain = []
    for part in ('hip', 'knee', 'ankle', 'foot'):
        name = f'{side}_{part}'
        if name not in names:
            return None
        chain.append(names.index(name))
    hip, knee, ankle, foot = chain
    if parents[knee] != hip or parents[ankle] != knee or parents[foot] != ankle:
        return None
    for joint in (knee, ankle, foot):
        if joint not in rig.slots:
            return None
    return chain


def source_hinge_reliability(parent, bend, sine, fps):
    from .body_frame import _source_branch_is_temporally_supported
    reliable = np.empty(sine.shape, dtype=bool)
    radius = max(1, round(fps * .1))
    for column in range(parent.shape[1]):
        track = list(zip(parent[:, column], bend[:, column]))
        reliable[:, column] = [_source_branch_is_temporally_supported(track, frame, radius)
                               for frame in range(len(parent))]
    return reliable & (sine > np.sin(np.deg2rad(15.)))


def reliable_knee_hinge_residuals(candidate, names, source_parent, source_bend, source_reliable,
                                  *, scaled_candidate=True, basis_points=None):
    """The existing source-conditioned keyframe/subframe knee-plane objective."""
    parent, bend, sine = hinge_coordinates(candidate, names, basis_points=basis_points)
    dots = transported_hinge_dots(source_parent, source_bend, parent, bend)
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee', '_elbow'))]
    columns = [index for index, spec in enumerate(specs) if spec[0].endswith('_knee')]
    reliability = (np.clip(sine[:, columns] / np.sin(np.deg2rad(15.)), 0., 1.)
                   if scaled_candidate else sine[:, columns] > np.sin(np.deg2rad(15.)))
    tolerances = np.deg2rad([specs[index][-1] - .5 for index in columns])
    return (500. * np.maximum(np.arccos(np.clip(dots[:, columns], -1., 1.)) - tolerances, 0.)
            * source_reliable[:, columns] * reliability)


def _stationary_source_anchor_groups(payload, names, count):
    """Map source-confirmed planted feet/ankles to shared stance identities."""
    from .contact_exposures import contact_frame_bounds, is_stationary_contact
    from .support_contacts import motion_space_support_evidence, motion_support_contacts

    groups = np.full((count, len(names)), None, dtype=object)
    confidences = np.full((count, len(names)), np.nan, dtype=float)
    evidence = motion_space_support_evidence(payload)
    airborne_epochs = {}
    for contact_index, contact in enumerate(motion_support_contacts(evidence)):
        if (not is_stationary_contact(contact)
                or contact.get('contactState') == 'heel_only'):
            continue
        name = str(contact.get('jointName') or '')
        if name not in names or not name.endswith(('_foot', '_ankle')):
            continue
        start, end = contact_frame_bounds(contact, count)
        side = name.split('_', 1)[0]
        full_sole = contact.get('contactState') == 'full_sole'
        supplied_anchor = contact.get('anchorGroupId')
        row_identity = str(supplied_anchor) if supplied_anchor is not None else f'contact:{contact_index}'
        if full_sole:
            if name.endswith('_foot'):
                anchor_by_joint = {
                    f'{side}_foot': row_identity,
                    f'{side}_ankle': str(contact.get('ankleAnchorGroupId') or row_identity),
                }
            else:
                anchor_by_joint = {
                    f'{side}_ankle': row_identity,
                    f'{side}_foot': str(contact.get('ankleAnchorGroupId') or row_identity),
                }
            joint_names = (f'{side}_foot', f'{side}_ankle')
        else:
            anchor_by_joint = {name: row_identity}
            joint_names = (name,)
        confidence = contact.get('confidence')
        try:
            confidence = float(confidence)
        except (TypeError, ValueError, OverflowError):
            confidence = .1
        if not np.isfinite(confidence):
            confidence = .1
        confidence = float(np.clip(confidence, 0., 1.))
        if side not in airborne_epochs:
            airborne_epochs[side] = _airborne_epoch_track(
                evidence, f'{side}_ankle', count,
            )
        epochs = airborne_epochs[side]
        for frame_index in range(start, end + 1):
            scoped_anchors = {
                joint_name: _airborne_scoped_anchor_id(
                    anchor_id,
                    None if epochs is None else epochs[frame_index],
                )
                for joint_name, anchor_id in anchor_by_joint.items()
            }
            if full_sole:
                group_key = (
                    'sole', side, scoped_anchors[f'{side}_foot'],
                    scoped_anchors[f'{side}_ankle'],
                )
            else:
                group_key = (
                    'joint', side, name.rsplit('_', 1)[-1],
                    scoped_anchors[name],
                )
            for joint_name in joint_names:
                if joint_name not in names:
                    continue
                joint = names.index(joint_name)
                groups[frame_index, joint] = group_key
                confidences[frame_index, joint] = confidence
    return groups, confidences


def _authoritative_support_projection_joints(body_support, names):
    """Return stationary joints whose observed 3D support plane outranks image lift."""
    if (not isinstance(body_support, dict)
            or body_support.get('required') is not True
            or body_support.get('status') != 'confirmed'):
        return set()
    stationary = set(body_support.get('stationaryJoints') or []) & set(names)
    if not stationary:
        return set()
    from .surface_binding import evidence_is_complete
    if not evidence_is_complete(body_support, names):
        return set()
    plane_constrained_joints = {
        joint_name
        for group in body_support.get('coplanarGroups') or []
        if group.get('planeOffsetMeters') is not None
        for joint_name in group.get('joints') or []
    }
    return stationary & plane_constrained_joints


def _canonical_fingerprint_sha256(value):
    """Stable digest for already-finite JSON-like provenance data."""
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'),
                         default=str).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _source_calibration_provenance(payload, frames, projection, side_mapping,
                                   gauge_by_side, times):
    """Freeze where the ray gauge came from, independent of any candidate pose.

    The exact solver authority owns the source pose, source axes, native shoe
    geometry, camera, source clock and side mapping. Candidate coordinates must
    never enter this record: if these inputs are present, recomputing the gauge
    from the same authority yields the same provenance and the same constant.
    """
    payload = payload if isinstance(payload, dict) else {}
    reference = payload.get('sourcePoseCameraReference') or {}
    source_pose = reference.get('sourcePose') or {}
    camera = reference.get('camera') or {}
    geometry = payload.get('nativeFootGeometry') or {}
    missing = []
    source_pose_sha256 = None
    if source_pose:
        try:
            from .pose_fidelity import _canonical_source_pose_sha256
            source_pose_sha256 = _canonical_source_pose_sha256(source_pose)
        except (KeyError, TypeError, ValueError, OverflowError):
            missing.append('source_pose_digest_unavailable')
    else:
        missing.append('source_pose')
    if not camera.get('cameraRotation'):
        missing.append('source_camera_rotation')
    if not geometry:
        missing.append('native_foot_geometry')
    if not side_mapping:
        missing.append('source_foot_side_mapping')
    axes = [frame.get('boneSides') for frame in frames or []
            if isinstance(frame, dict)]
    if not any(isinstance(axis, dict) and axis for axis in axes):
        missing.append('source_axes')
    gauge = {}
    for side, value in sorted((gauge_by_side or {}).items()):
        if not isinstance(value, dict):
            continue
        gauge[side] = {
            'biasDegrees': value.get('biasDegrees'),
            'sampleCount': value.get('sampleCount'),
            'observationCount': value.get('observationCount'),
            'dispersionP95Degrees': value.get('dispersionP95Degrees'),
            'basis': value.get('basis'),
        }
    return {
        'status': 'source_authority_resolved' if not missing else 'source_authority_unresolved',
        'missing': missing,
        'basis': 'exact_solver_input_source_pose_axes_geometry_camera_time_side',
        'candidatePoseContributes': False,
        'sourcePoseSha256': source_pose_sha256,
        'sourceVideoSha256': source_pose.get('sourceVideoSha256'),
        'sourceTimelineMapping': {
            key: (reference.get('sourceTimelineMapping') or {}).get(key)
            for key in ('selectedSegmentSha256', 'parentSourceSha256')
        },
        'sourceAxesSha256': _canonical_fingerprint_sha256(axes),
        'nativeFootGeometrySha256': (
            _canonical_fingerprint_sha256(geometry) if geometry else None),
        'cameraRotationSha256': (
            _canonical_fingerprint_sha256(camera.get('cameraRotation'))
            if camera.get('cameraRotation') else None),
        'cameraImageTransformSha256': (
            _canonical_fingerprint_sha256(camera.get('cameraImageTransform'))
            if camera.get('cameraImageTransform') else None),
        'sourceTimeSha256': _canonical_fingerprint_sha256(
            np.asarray(times, dtype=float).tolist() if times is not None else None),
        'projectionSha256': _canonical_fingerprint_sha256(
            np.asarray(projection, dtype=float).tolist() if projection is not None else None),
        'sideMapping': dict(side_mapping or {}),
        'materialGaugeBySide': gauge,
    }


def _prepare_source_projection_fit_constraints(
        payload, frames, names, points, pinned, scale, *, foot_ray_holdout_source_frames=()):
    """Project retained source observations into the fit using its fixed camera."""
    retained = payload.get('sourcePoseCameraReference')
    unavailable = {'available': False, 'observations': [], 'reason': 'source_camera_reference_missing'}
    if not isinstance(retained, dict):
        return unavailable
    source_pose = retained.get('sourcePose')
    camera = retained.get('camera')
    if not isinstance(source_pose, dict) or not isinstance(camera, dict):
        return {**unavailable, 'reason': 'source_camera_reference_incomplete'}
    if not frames or not all(
        isinstance(frame, dict) and ('sourceTimeSec' in frame or 'cycleSourceTimeSec' in frame)
        for frame in frames
    ):
        return {**unavailable, 'reason': 'source_timestamps_unavailable'}
    try:
        rotation = np.asarray(camera.get('cameraRotation'), dtype=float)
        image_transform = tuple(float(value) for value in camera.get('cameraImageTransform', []))
    except (TypeError, ValueError, OverflowError):
        return {**unavailable, 'reason': 'invalid_source_camera_registration'}
    if (
        rotation.shape != (3, 3)
        or not np.isfinite(rotation).all()
        or len(image_transform) != 6
        or not np.isfinite(image_transform).all()
    ):
        return {**unavailable, 'reason': 'invalid_source_camera_registration'}

    from .pose_fidelity import (
        _bilateral_name,
        _pose_frames,
        _recenter_constant_image_offset,
        source_pose_reference_for_motion,
    )
    from .pose_fidelity import materialized_camera_placement_transform
    placement = materialized_camera_placement_transform(source_pose, payload)
    if not placement.get('available'):
        return {**unavailable, 'reason': placement.get('reason', 'source_camera_placement_unavailable')}
    # Transport the retained camera into the placed skeleton's coordinate frame.
    rotation = rotation @ placement['orientation'] / placement['scale']
    source_window = source_pose_reference_for_motion(
        source_pose,
        payload,
        include_adjacent_boundary_evidence=True,
    )
    source_frames = _pose_frames(source_window, source=True)
    if len(source_frames) < 3:
        return {**unavailable, 'reason': 'insufficient_timestamped_source_observations'}

    try:
        source_window_origin = float(source_window.get('sourceTimeOriginSec', 0.))
        source_video_origin = float(source_pose.get('sourceTimeOriginSec', 0.))
        fit_source_times = []
        for frame in frames:
            source_time = frame.get('sourceTimeSec')
            if source_time is None:
                cycle_time = frame.get('cycleSourceTimeSec')
                if cycle_time is None:
                    raise ValueError('missing_source_timestamp')
                source_time = source_video_origin + float(cycle_time)
            fit_source_times.append(float(source_time) - source_window_origin)
        times = np.asarray(fit_source_times, dtype=float)
    except (KeyError, TypeError, ValueError, OverflowError):
        return {**unavailable, 'reason': 'fit_source_timestamps_unavailable'}
    # The source clock is the exposure clock, so it may contain repeated times
    # when several prepared frames refer to one native exposure. It must remain
    # ordered; nominal playback time is deliberately not used for source joins.
    if (not np.isfinite(times).all()
            or np.any(np.diff(times) < -1e-9)
            or not np.isfinite(source_window_origin)):
        return {**unavailable, 'reason': 'invalid_fit_source_timestamps'}
    source_support_evidence = payload.get('sourceFootSupportEvidence') or {}
    source_foot_pitch_authority = (
        source_support_evidence.get('groundPitchAuthority')
        or (source_support_evidence.get('footPatchEvidence') or {}).get(
            'groundPitchAuthority')
        or {})
    ray_holdouts = frozenset(foot_ray_holdout_source_frames)
    from .support_contacts import _foot_patch_times_in_parent_clock
    from .contact_exposures import _source_timeline_mapping_for_payload
    source_timeline_mapping = _source_timeline_mapping_for_payload(payload)

    def patch_times_in_fit_clock(source_times, evidence=source_support_evidence):
        """Join cut-relative evidence by verified decoded-frame lineage."""
        parent_times = _foot_patch_times_in_parent_clock(
            evidence, source_timeline_mapping, source_times,
        )
        if parent_times is None:
            return None
        return np.asarray(parent_times, dtype=float) - source_window_origin

    pixel_evidence = source_support_evidence.get('supportRelativePixelTracks') or {}
    pixel_source_sha = str(pixel_evidence.get('sourceVideoSha256') or '').casefold()
    pixel_identity_sha_values = [
        str(value or '').casefold()
        for value in (
            source_support_evidence.get('sourceVideoSha256'),
            (source_support_evidence.get('bodySupportObservation') or {}).get(
                'sourceVideoSha256'),
            (source_support_evidence.get('footPatchEvidence') or {}).get(
                'sourceVideoSha256'),
            source_pose.get('sourceVideoSha256'),
        )
        if value
    ]
    pixel_identity_matches = bool(
        pixel_source_sha and pixel_identity_sha_values
        and all(value == pixel_source_sha for value in pixel_identity_sha_values)
    )
    pixel_source_times = []
    pixel_rows_flat = []
    for track_rows in (pixel_evidence.get('tracks') or {}).values():
        for row in track_rows or []:
            try:
                pixel_source_times.append(float(row['sourceTimeSec']))
                pixel_rows_flat.append(row)
            except (KeyError, TypeError, ValueError, OverflowError):
                pixel_source_times.append(float('nan'))
                pixel_rows_flat.append(row)
    mapped_pixel_times = (
        patch_times_in_fit_clock(pixel_source_times)
        if pixel_source_times and np.isfinite(pixel_source_times).all()
        else None
    )
    pixel_track_usable = bool(
        pixel_evidence.get('available') is True
        and pixel_identity_matches
        and mapped_pixel_times is not None
    )
    if pixel_evidence.get('available') is not True:
        pixel_track_reason = pixel_evidence.get('reason') or 'pixel_tracks_unavailable'
    elif not pixel_identity_matches:
        pixel_track_reason = 'source_identity_mismatch'
    elif mapped_pixel_times is None:
        pixel_track_reason = 'source_timeline_mapping_unavailable'
    else:
        pixel_track_reason = None
    pixel_track_availability = {
        'available': pixel_track_usable,
        'reason': pixel_track_reason,
        'policyVersion': pixel_evidence.get('policyVersion'),
        'hipCenterCoverage': pixel_evidence.get('hipCenterCoverage'),
        'trackCoverage': pixel_evidence.get('trackCoverage') or {},
        'sourceIdentityMatched': pixel_identity_matches,
    }
    patch = source_support_evidence.get('footPatchEvidence') or {}
    patch_ray_rows = [
        row for foot in (patch.get('feet') or {}).values()
        for row in (foot.get('rayObservations') or [])
    ]
    patch_heel_rows = [
        row for foot in (patch.get('feet') or {}).values()
        for row in (foot.get('heelImageObservations') or [])
    ]
    def patch_track_time_lookup(field):
        lookup = {}
        for foot in (patch.get('feet') or {}).values():
            rows = list(foot.get(field) or [])
            mapped = patch_times_in_fit_clock([row.get('sourceTimeSec') for row in rows])
            if mapped is None:
                return None
            lookup.update({id(row): float(value) for row, value in zip(rows, mapped)})
        return lookup
    ray_fit_time_by_id = patch_track_time_lookup('rayObservations')
    heel_fit_time_by_id = patch_track_time_lookup('heelImageObservations')
    ray_fit_times = None if ray_fit_time_by_id is None else tuple(ray_fit_time_by_id.values())
    ray_fit_time_by_id = ray_fit_time_by_id or {}
    heel_fit_time_by_id = heel_fit_time_by_id or {}
    selected_source_frames = [
        frame for frame in source_frames
        if times[0] - 1e-9 <= float(frame['time']) <= times[-1] + 1e-9
    ]
    if len(selected_source_frames) < 3:
        return {**unavailable, 'reason': 'insufficient_in_interval_source_observations'}
    projection_source_time_tolerance = max(
        0.5 / float(payload.get('fps') or 30.), 1e-6,
    )
    selected_interval = _fit_source_interval_selection(payload)
    selected_interval_kind = selected_interval.get('kind') if selected_interval.get('available') else None
    selected_cycle = selected_interval_kind == 'cycle'
    selected_movement = selected_interval_kind in {'cycle', 'bounded_movement'}
    cycle_boundary_roles = defaultdict(set)
    cycle_boundary_coverage = {
        'selectedCycle': selected_cycle,
        'selectedMovement': selected_movement,
        'start': {'available': False},
        'end': {'available': False},
    }
    endpoint_posture_observations = []
    endpoint_posture_coverage = {
        'selectedCycle': selected_cycle,
        'selectedMovement': selected_movement,
        'start': {'available': False},
        'end': {'available': False},
    }
    swap = camera.get('bilateralAssignment') == 'swapped'

    def source_confidence(frame, joint_names):
        values = frame.get('jointConfidence') or {}
        confidences = []
        for joint_name in joint_names:
            try:
                value = float(values.get(joint_name, .1))
            except (TypeError, ValueError, OverflowError):
                value = .1
            if not np.isfinite(value):
                value = .1
            confidences.append(float(np.clip(value, 0., 1.)))
        return min(confidences, default=.1)

    if selected_movement:
        source_times = np.asarray([float(frame['time']) for frame in source_frames], dtype=float)
        positive_source_deltas = np.diff(source_times)
        positive_source_deltas = positive_source_deltas[positive_source_deltas > 0.]
        source_step = (
            float(np.median(positive_source_deltas))
            if positive_source_deltas.size
            else 0.
        )
        positive_fit_deltas = np.diff(times)
        positive_fit_deltas = positive_fit_deltas[positive_fit_deltas > 0.]
        fit_step = (
            float(np.median(positive_fit_deltas))
            if positive_fit_deltas.size
            else 0.
        )
        coverage_tolerance = max(.5 * source_step, .5 * fit_step, 1e-6)
        projection_source_time_tolerance = coverage_tolerance
        if selected_cycle:
            for role, target_time in (('start', float(times[0])), ('end', float(times[-1]))):
                nearest_index = int(np.argmin(np.abs(source_times - target_time)))
                delta = abs(float(source_times[nearest_index] - target_time))
                source_joint_count = sum(
                    _bilateral_name(name, swap=swap) in names
                    for name in source_frames[nearest_index]['joints']
                )
                covered = delta <= coverage_tolerance + 1e-9 and source_joint_count >= 3
                cycle_boundary_coverage[role] = {
                    'available': covered,
                    'sourceObservationIndex': nearest_index if covered else None,
                    'offsetSeconds': delta if covered else None,
                    'toleranceSeconds': coverage_tolerance,
                    'jointObservationCount': source_joint_count,
                }
                if covered:
                    cycle_boundary_roles[nearest_index].add(role)
        requested_posture_window_half_width = min(
            SOURCE_ENDPOINT_POSTURE_MAX_WINDOW_SECONDS,
            max(SOURCE_ENDPOINT_POSTURE_MIN_WINDOW_SECONDS, 1.5 * source_step, 2. * fit_step),
        )
        cycle_duration = max(0., float(times[-1] - times[0]))
        posture_window_half_width = min(
            requested_posture_window_half_width,
            cycle_duration / 4.,
        )
        fit_joint_index = {name: index for index, name in enumerate(names)}
        can_use_pelvis_center = 'pelvis' in fit_joint_index
        can_use_hip_center = {'left_hip', 'right_hip'} <= set(fit_joint_index)
        if can_use_pelvis_center or can_use_hip_center:
            def source_center(frame):
                joints = frame['joints']
                pelvis_confidence = (
                    source_confidence(frame, ('pelvis',))
                    if 'pelvis' in joints else 0.
                )
                if (can_use_pelvis_center and 'pelvis' in joints
                        and pelvis_confidence >= .35):
                    center = np.asarray(joints['pelvis'], dtype=float)
                    confidence_names = ('pelvis',)
                    center_joint_indices = (fit_joint_index['pelvis'],)
                elif (can_use_hip_center and {'left_hip', 'right_hip'} <= joints.keys()
                      and source_confidence(frame, ('left_hip', 'right_hip')) >= .35):
                    center = (np.asarray(joints['left_hip'], dtype=float)
                              + np.asarray(joints['right_hip'], dtype=float)) * .5
                    confidence_names = ('left_hip', 'right_hip')
                    center_joint_indices = (
                        fit_joint_index['left_hip'], fit_joint_index['right_hip'],
                    )
                elif can_use_pelvis_center and 'pelvis' in joints:
                    center = np.asarray(joints['pelvis'], dtype=float)
                    confidence_names = ('pelvis',)
                    center_joint_indices = (fit_joint_index['pelvis'],)
                elif (can_use_hip_center and {'left_hip', 'right_hip'} <= joints.keys()):
                    center = (np.asarray(joints['left_hip'], dtype=float)
                              + np.asarray(joints['right_hip'], dtype=float)) * .5
                    confidence_names = ('left_hip', 'right_hip')
                    center_joint_indices = (
                        fit_joint_index['left_hip'], fit_joint_index['right_hip'],
                    )
                else:
                    return None, .1, ()
                return center, source_confidence(frame, confidence_names), center_joint_indices

            for role, target_time in (('start', float(times[0])), ('end', float(times[-1]))):
                window_frames = [
                    (frame_index, frame)
                    for frame_index, frame in enumerate(source_frames)
                    if abs(float(frame['time']) - target_time) <= posture_window_half_width + 1e-9
                ]
                samples_by_joint = defaultdict(dict)
                center_sample_times = []
                role_observations = []
                for source_frame_index, source_frame in window_frames:
                    source_time = float(source_frame['time'])
                    center, center_confidence, center_joint_indices = source_center(source_frame)
                    if center is None:
                        continue
                    source_time_key = next((known_time for known_time in center_sample_times
                                            if abs(known_time - source_time) <= 1e-6), None)
                    if source_time_key is None:
                        source_time_key = source_time
                        center_sample_times.append(source_time_key)
                    right = int(np.searchsorted(times, source_time, side='left'))
                    if right <= 0:
                        left, right, alpha = 0, 0, 0.
                    elif right >= len(times):
                        left, right, alpha = len(times) - 1, len(times) - 1, 0.
                    else:
                        left = right - 1
                        span = float(times[right] - times[left])
                        alpha = 0. if span <= 1e-12 else float((source_time - times[left]) / span)
                    for source_name, source_point in source_frame['joints'].items():
                        motion_name = _bilateral_name(source_name, swap=swap)
                        joint_index = fit_joint_index.get(motion_name)
                        if joint_index is None or joint_index in center_joint_indices:
                            continue
                        point_confidence_names = (source_name,)
                        if (source_name == 'pelvis'
                                and source_confidence(source_frame, ('pelvis',)) < .35
                                and {'left_hip', 'right_hip'} <= source_frame['joints'].keys()
                                and source_confidence(
                                    source_frame, ('left_hip', 'right_hip')) >= .35):
                            source_point = (
                                np.asarray(source_frame['joints']['left_hip'], dtype=float)
                                + np.asarray(source_frame['joints']['right_hip'], dtype=float)
                            ) * .5
                            point_confidence_names = ('left_hip', 'right_hip')
                        confidence = min(
                            source_confidence(source_frame, point_confidence_names),
                            center_confidence,
                        )
                        if confidence <= 0.:
                            continue
                        sample = {
                            'sourceDelta': np.asarray(source_point, dtype=float) - center,
                            'confidence': confidence,
                            'centerJointIndices': center_joint_indices,
                            'leftFrame': left,
                            'rightFrame': right,
                            'alpha': alpha,
                            'sourceFrameIndex': source_frame_index,
                            'sourceTime': source_time,
                        }
                        previous = samples_by_joint[joint_index].get(source_time_key)
                        if previous is None or confidence > previous['confidence']:
                            samples_by_joint[joint_index][source_time_key] = sample
                covered_joints = 0
                for joint_index, samples_by_time in samples_by_joint.items():
                    samples = list(samples_by_time.values())
                    # A posture window needs multiple source times; a single
                    # landmark would duplicate the pointwise boundary row.
                    if len(samples) < 2:
                        continue
                    sample_weights = np.asarray([sample['confidence'] for sample in samples], dtype=float)
                    weight_sum = float(sample_weights.sum())
                    if not np.isfinite(weight_sum) or weight_sum <= 1e-9:
                        continue
                    confidence_weight = float(np.sqrt(np.mean(sample_weights)))
                    for sample, sample_weight in zip(samples, sample_weights):
                        role_observations.append({
                            'role': role,
                            'jointIndex': joint_index,
                            'centerJointIndices': sample['centerJointIndices'],
                            'sourceDelta': sample['sourceDelta'],
                            'fitLinks': [{
                                'leftFrame': sample['leftFrame'],
                                'rightFrame': sample['rightFrame'],
                                'alpha': sample['alpha'],
                                'weight': 1.,
                            }],
                            'confidenceWeight': confidence_weight,
                            'sampleWeight': float(np.sqrt(sample_weight / weight_sum)),
                            'sourceSampleCount': len(samples),
                        })
                    covered_joints += 1
                role_available = len(center_sample_times) >= 2 and covered_joints >= 3
                if role_available:
                    endpoint_posture_observations.extend(role_observations)
                endpoint_posture_coverage[role] = {
                    'available': role_available,
                    'sourceSampleCount': len(center_sample_times),
                    'constrainedJointCount': covered_joints if role_available else 0,
                    'meanConfidenceWeight': float(np.mean([
                        observation['confidenceWeight'] for observation in role_observations
                    ])) if role_available else 0.,
                    'windowHalfWidthSeconds': float(posture_window_half_width),
                    'sourceTimeStartSec': float(min((frame['time'] for _, frame in window_frames), default=target_time)),
                    'sourceTimeEndSec': float(max((frame['time'] for _, frame in window_frames), default=target_time)),
                }
        else:
            posture_window_half_width = 0.
            for role in ('start', 'end'):
                endpoint_posture_coverage[role]['reason'] = 'fit_pelvis_unavailable'
    else:
        posture_window_half_width = 0.
        for role in ('start', 'end'):
            endpoint_posture_coverage[role]['reason'] = 'selected_source_interval_unavailable'
    axis_flip = np.asarray([1., -1., -1.])
    transformed_input = []
    for index, frame in enumerate(frames):
        transformed = (rotation @ points[index].T).T * axis_flip
        transformed_input.append({
            'time': float(times[index]),
            'joints': {name: tuple(point) for name, point in zip(names, transformed)},
        })
    transform = _recenter_constant_image_offset(
        selected_source_frames,
        transformed_input,
        swap,
        image_transform,
    )
    a, b, source_x, source_y, target_x, target_y = transform
    projection_scale = float(np.hypot(a, b))
    if not np.isfinite(projection_scale) or projection_scale <= 1e-9:
        return {**unavailable, 'reason': 'source_camera_scale_unavailable'}
    projection = np.asarray([
        a * rotation[0] - b * rotation[1],
        b * rotation[0] + a * rotation[1],
    ])
    offset = np.asarray([
        -a * source_x + b * source_y + target_x,
        -b * source_x - a * source_y + target_y,
    ])

    observations = []
    source_foot_ray_observations = []
    source_foot_point_observations = []
    source_foot_point_offset_by_side = {}
    source_foot_ray_side_mapping = {}
    source_foot_material_gauge_by_side = {}
    source_foot_ray_excluded_by_side = {}
    source_foot_heel_trajectory_observations = []
    source_foot_heel_trajectory_events = []
    source_foot_heel_image_observations = []
    source_foot_native_marker_vector_candidates = []
    source_foot_heel_calibration_by_side = {}
    source_foot_heel_calibration_observations = []
    source_foot_heel_neutral_context = {}
    source_foot_heel_relative_stance_rest_pitch = {}
    source_foot_heel_unresolved_toe_only_count = 0
    source_foot_heel_unresolved_toe_only_by_side = {}
    source_foot_pitch_reference_source_by_side = {}
    fit_joint_index = {name: index for index, name in enumerate(names)}
    from .support_contacts import motion_space_support_evidence
    body_support = motion_space_support_evidence(payload).get('bodySupport') or {}
    support_plane_authoritative_joints = _authoritative_support_projection_joints(
        body_support, names,
    )
    confirmed_body_support_joints = (
        set(body_support.get('stationaryJoints') or [])
        if body_support.get('required') is True and body_support.get('status') == 'confirmed'
        else set()
    )
    anchor_groups, anchor_confidences = _stationary_source_anchor_groups(
        payload, names, len(frames))
    cycle_boundary_observation_count = {'start': 0, 'end': 0}
    support_anchor_observation_count = 0
    support_anchor_projection_omitted_count = 0
    for source_frame_index, source_frame in enumerate(source_frames):
        source_time = float(source_frame['time'])
        if (source_time < times[0] - projection_source_time_tolerance
                or source_time > times[-1] + projection_source_time_tolerance):
            continue
        right = int(np.searchsorted(times, source_time, side='left'))
        if right <= 0:
            left, right, alpha = 0, 0, 0.
        elif right >= len(times):
            left, right, alpha = len(times) - 1, len(times) - 1, 0.
        else:
            left = right - 1
            span = float(times[right] - times[left])
            alpha = 0. if span <= 1e-12 else float((source_time - times[left]) / span)
        confidence = source_frame.get('jointConfidence') or {}
        for source_name, source_point in source_frame['joints'].items():
            motion_name = _bilateral_name(source_name, swap=swap)
            joint_index = fit_joint_index.get(motion_name)
            if joint_index is None:
                continue
            if motion_name in support_plane_authoritative_joints:
                # The retained source-camera lift is noisy along image vertical.
                # A confirmed, explicit 3D support plane already fixes these
                # anchors; allowing the image lift to move them breaks contact
                # geometry. Keep source-camera rows for every other joint.
                support_anchor_projection_omitted_count += 1
                continue
            anchor_group = None
            if pinned[left, joint_index] and pinned[right, joint_index]:
                if not motion_name.endswith(('_foot', '_ankle')):
                    # Confirmed body-support anchors are already constrained by
                    # the support geometry in 3D. Keep that geometry authoritative
                    # for depth, while also giving the fit the exact source-camera
                    # observation for each pinned joint. Unconfirmed or unrelated
                    # pinned joints remain excluded from this additional prior.
                    if motion_name not in confirmed_body_support_joints:
                        continue
                else:
                    left_group = anchor_groups[left, joint_index]
                    right_group = anchor_groups[right, joint_index]
                    if left_group is not None and left_group == right_group:
                        anchor_group = left_group
                    elif motion_name not in confirmed_body_support_joints:
                        # Contact-derived anchor identities are required for
                        # unconfirmed distal pins. A confirmed body-support
                        # joint is already fixed by its 3D support geometry,
                        # so its source-camera observation can still constrain
                        # the visible placement when no foot-patch group exists.
                        continue
                if motion_name in confirmed_body_support_joints:
                    support_anchor_observation_count += 1
            # An absent confidence value is unknown; keep the observation at
            # low trust instead of silently promoting it to full authority.
            confidence_value = confidence.get(source_name)
            if (source_name == 'pelvis'
                    and (confidence_value is None or confidence_value < .35)
                    and {'left_hip', 'right_hip'} <= source_frame['joints'].keys()):
                hip_confidence = source_confidence(
                    source_frame, ('left_hip', 'right_hip'))
                if hip_confidence >= .35:
                    # Some pose extractors synthesize pelvis from the hips but
                    # omit its confidence. Treat that derived center as no more
                    # uncertain than its observed bilateral inputs.
                    source_point = (
                        np.asarray(source_frame['joints']['left_hip'], dtype=float)
                        + np.asarray(source_frame['joints']['right_hip'], dtype=float)
                    ) * .5
                    confidence_value = hip_confidence
            try:
                confidence_value = float(confidence_value)
            except (TypeError, ValueError, OverflowError):
                confidence_value = .1
            if not np.isfinite(confidence_value):
                confidence_value = .1
            confidence_value = float(np.clip(confidence_value, 0., 1.))
            if anchor_group is not None:
                contact_confidence = np.nanmean([
                    anchor_confidences[left, joint_index],
                    anchor_confidences[right, joint_index],
                ])
                if not np.isfinite(contact_confidence):
                    contact_confidence = .1
                confidence_value = min(confidence_value, float(contact_confidence))
            confidence_weight = float(np.sqrt(confidence_value))
            boundary_roles = sorted(cycle_boundary_roles.get(source_frame_index, ()))
            fit_confidence_weight = confidence_weight * (
                SOURCE_CYCLE_BOUNDARY_FIT_MULTIPLIER if boundary_roles else 1.0
            )
            for role in boundary_roles:
                cycle_boundary_observation_count[role] += 1
            observations.append({
                'leftFrame': left,
                'rightFrame': right,
                'alpha': alpha,
                'jointIndex': joint_index,
                'sourcePoint': np.asarray(source_point, dtype=float),
                'confidenceWeight': confidence_weight,
                'fitConfidenceWeight': fit_confidence_weight,
                'cycleBoundaryRoles': boundary_roles,
                'sharedAnchorGroup': anchor_group,
                'sourceTime': source_time,
                'outsideSelectedInterval': bool(
                    source_time < times[0] - 1e-9 or source_time > times[-1] + 1e-9
                ),
            })
    patch_feet = (((payload.get('sourceFootSupportEvidence') or {}).get(
        'footPatchEvidence') or {}).get('feet') or {})
    for source_side in ('left', 'right'):
        motion_ankle_name = _bilateral_name(f'{source_side}_ankle', swap=swap)
        motion_side = motion_ankle_name[:-6]
        motion_foot_name = f'{motion_side}_foot'
        ankle_index = fit_joint_index.get(motion_ankle_name)
        foot_index = fit_joint_index.get(motion_foot_name)
        source_foot_ray_side_mapping[source_side] = motion_side
        if ankle_index is None or foot_index is None:
            continue
        foot_data = patch_feet.get(source_side) or {}
        source_foot_pitch_reference_source_by_side[source_side] = str(
            foot_data.get('pitchReferenceSource')
            or ('no_observed_stance_calibration'
                if foot_data.get('reason') == 'no_observed_stance_calibration'
                else 'unknown'))
        side_rays = []
        if patch_ray_rows and ray_fit_times is None:
            # The selected cut and parent clock cannot be joined by verified
            # provenance. Keep pose projection, but do not use unaligned
            # patch-derived ray or heel measurements as fit targets.
            continue
        for ray in foot_data.get('rayObservations') or []:
            try:
                source_time = ray_fit_time_by_id[id(ray)]
                source_ray = np.asarray(ray['ankleToToeImageRay'], dtype=float)
                confidence_value = float(ray['confidence'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            try:
                toe_image_point = np.asarray(ray.get('toeImagePoint'), dtype=float)
            except (TypeError, ValueError, OverflowError):
                toe_image_point = np.empty(0, dtype=float)
            if toe_image_point.shape != (2,) or not np.isfinite(toe_image_point).all():
                toe_image_point = None
            if (not np.isfinite(source_time) or source_ray.shape != (2,)
                    or not np.isfinite(source_ray).all() or np.linalg.norm(source_ray) < 1e-8
                    or not np.isfinite(confidence_value) or confidence_value < .8
                    or source_time < times[0] - projection_source_time_tolerance
                    or source_time > times[-1] + projection_source_time_tolerance):
                continue
            right = int(np.searchsorted(times, source_time, side='left'))
            if right <= 0:
                left, right, alpha = 0, 0, 0.
            elif right >= len(times):
                left, right, alpha = len(times) - 1, len(times) - 1, 0.
            else:
                left = right - 1
                span = float(times[right] - times[left])
                alpha = 0. if span <= 1e-12 else float((source_time - times[left]) / span)
            # A zero-weight neighbor is not evidence for this exposure.
            # Exclude blind rays before the dependent heading-gauge fit, not
            # merely from the residual rows emitted at the end.
            effective = (left,) if alpha <= 0. else (right,) if alpha >= 1. else (left, right)
            if any(frames[i].get('sourceFrameIndex') in ray_holdouts for i in effective):
                continue
            source_ray = source_ray / np.linalg.norm(source_ray)
            source_angle = float(np.arctan2(source_ray[1], source_ray[0]))
            side_rays.append({
                'leftFrame': left, 'rightFrame': right, 'alpha': alpha,
                'ankleJointIndex': ankle_index, 'footJointIndex': foot_index,
                'sourceRay': source_ray, 'sourceAngle': source_angle,
                'toeImagePoint': toe_image_point,
                'confidenceWeight': float(np.sqrt(np.clip(confidence_value, 0., 1.))),
                'sourceTime': source_time,
                'state': str(ray.get('state', 'unknown')),
                'stationaryAnchorGroupId': ray.get('stationaryAnchorGroupId'),
                'sourceSide': source_side, 'motionSide': motion_side,
                'measurementBasis': ray.get(
                    'measurementBasis', 'landmark_estimator_prediction'),
            })
        if len(side_rays) < 3:
            continue
        full_sole_angles = [ray['sourceAngle'] for ray in side_rays
                            if ray['state'] == 'full_sole']
        stance_source_angle = None
        stance_angle_noise = None
        if len(full_sole_angles) >= 3:
            stance_center = float(np.arctan2(
                np.mean(np.sin(full_sole_angles)), np.mean(np.cos(full_sole_angles)),
            ))
            stance_offsets_from_native = np.asarray([
                np.arctan2(np.sin(angle - stance_center), np.cos(angle - stance_center))
                for angle in full_sole_angles
            ])
            stance_source_angle = float(stance_center + np.median(stance_offsets_from_native))
            stance_residuals = np.asarray([
                np.arctan2(np.sin(angle - stance_source_angle),
                           np.cos(angle - stance_source_angle))
                for angle in full_sole_angles
            ])
            stance_angle_noise = float(max(
                np.deg2rad(8),
                3 * 1.4826 * np.median(np.abs(stance_residuals)),
            ))
        # Remove only a robust constant rest-heading bias, calibrated from
        # independently observed full-sole frames when available. This leaves
        # each frame's source angular change intact and adds no contact pins.
        stance_offsets = []
        stance_toe_offsets = []
        stationary_toe_points_by_anchor = {}
        for ray in side_rays:
            anchor_group = ray.get('stationaryAnchorGroupId')
            if anchor_group is not None and ray['toeImagePoint'] is not None:
                stationary_toe_points_by_anchor.setdefault(anchor_group, []).append(
                    ray['toeImagePoint'])
            if ray['state'] != 'full_sole' or ray['toeImagePoint'] is None:
                continue
            left, right, alpha = ray['leftFrame'], ray['rightFrame'], ray['alpha']
            source_ankle = (points[left, ankle_index] * (1. - alpha)
                            + points[right, ankle_index] * alpha)
            source_foot = (points[left, foot_index] * (1. - alpha)
                           + points[right, foot_index] * alpha)
            fitted_ray = projection @ (source_foot - source_ankle)
            if np.linalg.norm(fitted_ray) < 1e-8:
                continue
            fitted_angle = float(np.arctan2(fitted_ray[1], fitted_ray[0]))
            stance_offsets.append(float(np.arctan2(
                np.sin(fitted_angle - ray['sourceAngle']),
                np.cos(fitted_angle - ray['sourceAngle']),
            )))
            projected_foot = projection @ source_foot + offset
            stance_toe_offsets.append(projected_foot - ray['toeImagePoint'])
        heading_offset = 0.
        if stance_offsets:
            circular_center = float(np.arctan2(
                np.mean(np.sin(stance_offsets)), np.mean(np.cos(stance_offsets)),
            ))
            unwrapped_offsets = [circular_center + float(np.arctan2(
                np.sin(value - circular_center), np.cos(value - circular_center),
            )) for value in stance_offsets]
            heading_offset = float(np.median(unwrapped_offsets))
        cosine, sine = np.cos(heading_offset), np.sin(heading_offset)
        heading_rotation = np.asarray([[cosine, -sine], [sine, cosine]])
        # Aggregate stationary full-sole episodes to their robust circular-median
        # ray so a motionless planted shoe does not chase per-frame 2-D detector
        # jitter while keeping dynamic (non-stationary) rays strictly per-frame.
        stationary_sides = set()
        if isinstance(body_support, dict):
            for joint_name in body_support.get('stationaryJoints') or ():
                if str(joint_name).endswith(('_ankle', '_foot')):
                    stationary_sides.add(str(joint_name).split('_', 1)[0])
        if (payload.get('canonicalExecution') or {}).get('stance') == 'stationary_bilateral':
            stationary_sides.update(('left', 'right'))
        from .contact_constraints import rig_feco_contact
        feco = rig_feco_contact(payload)
        stationary_ray_groups = {}
        side_has_dynamic_state = any(
            item['state'] in ('toe_only', 'heel_only', 'airborne')
            for item in side_rays
        )
        side_is_stationary_stance = (
            motion_side in stationary_sides
            and not side_has_dynamic_state
            and any(item['state'] == 'full_sole' for item in side_rays)
        )
        for ray in side_rays:
            group_key = ray.get('stationaryAnchorGroupId')
            if group_key is not None and ray['state'] != 'full_sole':
                group_key = None
            if group_key is None and (side_is_stationary_stance or motion_side in feco.get('stationary', ())):
                group_key = f'__stationary_full_sole__:{motion_side}'
            if group_key is not None:
                stationary_ray_groups.setdefault(group_key, []).append(ray)
        for group_key, group_rays in stationary_ray_groups.items():
            if len(group_rays) < 3:
                continue
            angles = np.asarray([float(item['sourceAngle']) for item in group_rays], dtype=float)
            center_angle = float(np.arctan2(np.mean(np.sin(angles)), np.mean(np.cos(angles))))
            unwrapped = np.arctan2(np.sin(angles - center_angle), np.cos(angles - center_angle))
            consensus_angle = float(center_angle + np.median(unwrapped))
            consensus_ray = np.asarray([np.cos(consensus_angle), np.sin(consensus_angle)], dtype=float)
            dispersion_p95 = float(np.percentile(
                np.abs(np.degrees(np.arctan2(
                    np.sin(angles - consensus_angle), np.cos(angles - consensus_angle)))), 95))
            for item in group_rays:
                item['rawSourceRay'] = np.asarray(item['sourceRay'], dtype=float).copy()
                item['rawSourceAngle'] = float(item['sourceAngle'])
                item['sourceRay'] = consensus_ray.copy()
                item['sourceAngle'] = consensus_angle
                item['stationaryRayAggregation'] = 'stationary_full_sole_circular_median'
                item['stationaryRayDispersionP95Degrees'] = dispersion_p95
        for ray in side_rays:
            ray['targetRay'] = heading_rotation @ ray['sourceRay']
            ray['headingOffsetRadians'] = heading_offset
            if stance_source_angle is not None and ray['state'] == 'toe_only':
                native_phase = float(np.arctan2(
                    np.sin(ray['sourceAngle'] - stance_source_angle),
                    np.cos(ray['sourceAngle'] - stance_source_angle),
                ))
                if abs(native_phase) > stance_angle_noise:
                    ray['heelPhasePreservation'] = {
                        'nativePhaseRadians': native_phase,
                        'stanceTargetAngleRadians': stance_source_angle + heading_offset,
                        'noiseThresholdRadians': stance_angle_noise,
                        'fitMinimumRatio': .92,
                        'acceptanceMinimumRatio': .85,
                    }
            source_foot_ray_observations.append(ray)
        # Calibrate the constant material-toe gauge offset from fixed SOURCE data
        # only (candidates never contribute). When full-sole stance frames exist,
        # flatten the source foot's pitch onto the support plane normal while
        # preserving its exact source 3-D yaw so avatar-vs-subject ankle height
        # does not inject a constant vertical-drop projection bias.
        full_sole_rays_for_gauge = [item for item in side_rays if item['state'] == 'full_sole']
        flat_sole_normal = None
        if stance_offsets and len(full_sole_rays_for_gauge) >= 3:
            sole_normal = None
            for contact in (body_support.get('soleContacts') or ()):
                joints = contact.get('joints') or ()
                if len(joints) == 3 and str(joints[1]).split('_', 1)[0] == motion_side and contact.get('normal') is not None:
                    sole_normal = np.asarray(contact['normal'], dtype=float)
                    break
            flat_sole_normal = np.asarray([0., 1., 0.], dtype=float) if sole_normal is None else sole_normal
        # Continuous material contact fixes pitch, not heading. Calibrate
        # against the same flat source shoe, never against a fitted pose.
        if motion_side in feco.get('fullSole', {}) and flat_sole_normal is None:
            flat_sole_normal = np.array([0., 1., 0.])
            full_sole_rays_for_gauge = side_rays
        from .native_foot_geometry import promote_native_foot_geometry
        resolved_foot_geometry = (
            payload.get('nativeFootGeometry') or promote_native_foot_geometry(payload) or {}
        )
        gauge_frames = frames
        if (set(feco.get('stationary', ())) == {'left', 'right'}
                and (payload.get('canonicalExecution') or {}).get('legs') == 'mirrored'):
            from .feco_contact import mirrored_source_gauge
            gauge_frames = mirrored_source_gauge(frames)
        gauge = _source_material_gauge_bias(
            gauge_frames, names,
            full_sole_rays_for_gauge if flat_sole_normal is not None else side_rays,
            projection,
            resolved_foot_geometry.get('sides'),
            motion_side, source_side,
            flat_sole_normal=flat_sole_normal,
        )
        if gauge is not None:
            for ray in side_rays:
                ray['materialGaugeBiasRadians'] = gauge['biasRadians']
                ray['materialGaugeSampleCount'] = gauge['sampleCount']
                ray['materialGaugeDispersionP95Degrees'] = gauge['dispersionP95Degrees']
            source_foot_material_gauge_by_side[source_side] = gauge
            heading_tolerance_degrees = float(
                np.rad2deg(_source_foot_ray_heading_tolerance_radians()))
            if gauge['dispersionP95Degrees'] > heading_tolerance_degrees:
                # Source-only evidence: after the best constant offset this side's camera
                # rays disagree with the source's own 3-D foot pose by more than the
                # tolerance. A planted foot with a reliable contact reading still has a
                # constant heading the fit can recover from noisy rays, so only the rays
                # from frames without such a reading (unreliable for heading) are
                # excluded from fitting and gating. A side left with none is reported
                # as unobservable.
                unreliable = {id(ray) for ray in side_rays
                              if ray['state'] not in ('toe_only', 'full_sole')}
                # An unknown patch is not evidence that the side lacks a stance.
                # If no patch resolves, a stationary ankle interval still gives
                # the camera rays a stance reference. Keep the entire sequence
                # (including swing) for both fitting and validation; this does
                # not grant contact authority or source approval.
                feet = (payload.get('sourceFootSupportEvidence') or {}).get('feet') or {}
                intervals = (feet.get(source_side) or {}).get('contactIntervals') or []
                has_stance_reference = len(unreliable) == len(side_rays) and any(
                    isinstance(interval, dict)
                    and interval.get('jointName') == f'{source_side}_ankle'
                    and interval.get('contactMotion') == 'stationary'
                    for interval in intervals
                )
                if (unreliable and not has_stance_reference
                        and motion_side not in feco.get('fullSole', {})):
                    source_foot_ray_observations[:] = [
                        ray for ray in source_foot_ray_observations
                        if id(ray) not in unreliable]
                    source_foot_ray_excluded_by_side[source_side] = {
                        'reason': 'source_ray_gauge_dispersion_exceeds_heading_tolerance',
                        'materialGaugeDispersionP95Degrees': float(
                            gauge['dispersionP95Degrees']),
                        'headingToleranceDegrees': heading_tolerance_degrees,
                        'excludedUnreliableRayCount': len(unreliable),
                        'remainingRayCount': len(side_rays) - len(unreliable),
                    }
        if len(stance_toe_offsets) >= 3:
            toe_offset = np.median(np.asarray(stance_toe_offsets), axis=0)
            source_foot_point_offset_by_side[source_side] = toe_offset.tolist()
            stationary_toe_targets = {
                anchor_group: np.median(np.asarray(points, dtype=float), axis=0)
                for anchor_group, points in stationary_toe_points_by_anchor.items()
            }
            for ray in side_rays:
                if ray['toeImagePoint'] is None:
                    continue
                anchor_group = ray.get('stationaryAnchorGroupId')
                source_toe_point = stationary_toe_targets.get(
                    anchor_group, ray['toeImagePoint'])
                source_foot_point_observations.append({
                    'leftFrame': ray['leftFrame'],
                    'rightFrame': ray['rightFrame'],
                    'alpha': ray['alpha'],
                    'jointIndex': foot_index,
                    'sourcePoint': source_toe_point + toe_offset,
                    'confidenceWeight': ray['confidenceWeight'],
                    'fitConfidenceWeight': ray['confidenceWeight'],
                    'sourceTime': ray['sourceTime'],
                    'sourceSide': source_side,
                    'motionSide': motion_side,
                    'sourceEvidence': 'native_foot_landmark_toe',
                    'stationaryAnchorGroupId': anchor_group,
                    'sourcePointAggregation': (
                        'stationary_anchor_median' if anchor_group is not None
                        else 'per_frame_native'),
                })
        # Calibrate the rendered material heel-to-toe image vector once from
        # reliable full-sole samples. Toe-only samples preserve the observed
        # heel trajectory without inferring a 3D height or adding contact pins.
        from .foot_geometry import sample_material_foot_points
        native_heel_rows = []
        source_heel_calibration_context = []
        for heel_row in foot_data.get('heelImageObservations') or []:
            try:
                source_time = heel_fit_time_by_id[id(heel_row)]
                heel_image = np.asarray(heel_row['heelImagePoint'], dtype=float)
                toe_image = np.asarray(heel_row['toeImagePoint'], dtype=float)
                heel_confidence = float(heel_row['heelConfidence'])
                toe_confidence = float(heel_row['toeConfidence'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            confidence = min(heel_confidence, toe_confidence)
            if (not np.isfinite(source_time) or heel_image.shape != (2,)
                    or toe_image.shape != (2,) or not np.isfinite(heel_image).all()
                    or not np.isfinite(toe_image).all()
                    or not np.isfinite(heel_confidence)
                    or not np.isfinite(toe_confidence)
                    or confidence < .8
                    or float(np.linalg.norm(heel_image - toe_image)) <= 1e-9):
                continue
            if (heel_row.get('state') == 'full_sole'
                    and heel_row.get('stationaryAnchorGroupId') is not None):
                # Same-source calibration is not a rendered observation. Keep
                # verified context before cropping, without fabricating FK
                # cursors, contact pins or phases beyond the selected interval.
                source_heel_calibration_context.append({
                    'sourceTime': source_time,
                    'sourceFeature': heel_row.get('sourceFeature', 'legacy_material_heel_to_toe'),
                    'sourceHeelToToeVector': heel_image - toe_image,
                    'stationaryAnchorGroupId': heel_row['stationaryAnchorGroupId'],
                })
            if source_time < times[0] - 1e-9 or source_time > times[-1] + 1e-9:
                continue
            right = int(np.searchsorted(times, source_time, side='left'))
            if right <= 0:
                left, right, alpha = 0, 0, 0.
            elif right >= len(times):
                left, right, alpha = len(times) - 1, len(times) - 1, 0.
            else:
                left = right - 1
                span = float(times[right] - times[left])
                alpha = 0. if span <= 1e-12 else float((source_time - times[left]) / span)
            native_heel_rows.append({
                'leftFrame': left, 'rightFrame': right, 'alpha': alpha,
                'ankleJointIndex': ankle_index, 'footJointIndex': foot_index,
                'sourceHeelToToeVector': heel_image - toe_image,
                'confidenceWeight': float(np.sqrt(np.clip(confidence, 0., 1.))),
                'sourceTime': source_time,
                'state': str(heel_row.get('state', 'unknown')),
                'stationaryAnchorGroupId': heel_row.get('stationaryAnchorGroupId'),
                'sourceSide': source_side, 'motionSide': motion_side,
                'sourceFeature': heel_row.get('sourceFeature', 'legacy_material_heel_to_toe'),
            })
        source_foot_native_marker_vector_candidates.extend(
            dict(row) for row in native_heel_rows)
        fullsole_rows = [row for row in native_heel_rows
                         if row['state'] == 'full_sole'
                         and row.get('stationaryAnchorGroupId') is not None]
        source_foot_heel_neutral_context[motion_side] = source_heel_calibration_context
        # A toe-anchored stance can carry the same source heel lift without a
        # classified full-sole row. Its pitch is relative to that anchor's own
        # observed stance, so calibrate one baseline per stationary anchor group
        # instead of requiring a full-sole row that the classifier never saw.
        toe_rows_by_group = {}
        for row in native_heel_rows:
            if (row['state'] == 'toe_only'
                    and row.get('stationaryAnchorGroupId') is not None):
                toe_rows_by_group.setdefault(
                    row['stationaryAnchorGroupId'], []).append(row)
        relative_stance_source = str(
            foot_data.get('pitchReferenceSource') or '').casefold()
        relative_stance_supported = (
            relative_stance_source == 'relative_stance'
            and any(len(rows) >= 3 for rows in toe_rows_by_group.values()))
        if len(source_heel_calibration_context) >= 3 and fullsole_rows:
            calibration_rows = fullsole_rows
            calibration_context = source_heel_calibration_context
            calibration_basis = 'full_sole_stance'
        elif relative_stance_supported:
            calibration_rows = [row for rows in toe_rows_by_group.values()
                                if len(rows) >= 3 for row in rows]
            calibration_context = calibration_rows
            calibration_basis = 'per_anchor_relative_stance_toe_contact'
        else:
            calibration_rows = []
            calibration_context = []
            calibration_basis = None
        if calibration_basis is not None:
            lift_direction = projection @ np.asarray([0., 1., 0.])
            lift_direction /= max(float(np.linalg.norm(lift_direction)), 1e-12)
            cursors = [row['leftFrame'] + row['alpha'] for row in calibration_rows]
            material = sample_material_foot_points(payload, cursors, points=points)[motion_side]
            predicted = np.asarray([
                projection @ (heel - toe)
                for heel, toe in zip(material['heel'], material['toe'])
            ])
            observed = np.asarray([row['sourceHeelToToeVector'] for row in calibration_rows])
            image_offset = np.median(predicted - observed, axis=0)
            grouped_baselines = {}
            calibration_observations = []
            for group_id in {row['stationaryAnchorGroupId'] for row in calibration_rows}:
                group_indices = [index for index, row in enumerate(calibration_rows)
                                 if row.get('stationaryAnchorGroupId') == group_id]
                source_group = [row for row in calibration_context
                                if row['stationaryAnchorGroupId'] == group_id]
                if len(source_group) < 3:
                    continue
                group_calibration_rows = source_group
                if calibration_basis == 'per_anchor_relative_stance_toe_contact':
                    # The neutral reference is the flattest observed part of
                    # this anchor's stance, not its median (a median would put
                    # half the measured heel lift below the inversion baseline).
                    source_matrix = np.asarray([
                        row['sourceHeelToToeVector'] for row in source_group])
                    group_lifts = source_matrix @ lift_direction
                    flat_limit = float(np.quantile(group_lifts, .25))
                    group_calibration_rows = [
                        row for row, lift in zip(source_group, group_lifts)
                        if float(lift) <= flat_limit]
                    if not group_calibration_rows:
                        continue
                    calibration_ids = {id(row) for row in group_calibration_rows}
                    group_indices = [
                        index for index, row in enumerate(calibration_rows)
                        if id(row) in calibration_ids]
                source_vector = np.asarray([
                    row['sourceHeelToToeVector'] for row in group_calibration_rows])
                source_lift_samples = source_vector @ lift_direction
                group_predicted = (predicted[group_indices]
                                   if group_indices else np.asarray([]))
                group_observed = (observed[group_indices]
                                  if group_indices else np.asarray([]))
                if not len(group_predicted):
                    continue
                group_image_offset = np.median(
                    group_predicted - group_observed, axis=0)
                grouped_baselines[group_id] = {
                    'sourceVector': np.median(source_vector, axis=0),
                    'fitVector': np.median(group_predicted, axis=0),
                    'imageOffset': group_image_offset,
                    'sourceNoiseImageUnits': float(max(
                        1. / max(float(source_pose.get('imageHeight') or 1000), 1.),
                        3 * 1.4826 * np.median(np.abs(
                            source_lift_samples - np.median(source_lift_samples))),
                    )),
                    'observationCount': len(group_calibration_rows),
                    'groupObservationCount': len(source_group),
                    'renderedCalibrationObservationCount': len(group_indices),
                    'sourceCalibrationTimes': [
                        row['sourceTime'] for row in group_calibration_rows],
                    'calibrationState': (
                        'full_sole' if calibration_basis == 'full_sole_stance'
                        else 'toe_only'),
                }
                calibration_observations.extend(group_calibration_rows)
            if calibration_basis == 'full_sole_stance':
                # Full-sole calibration observations stay bound to the fit
                # clock, as before; the wider source context is contextual.
                calibration_observations = list(fullsole_rows)
            source_foot_heel_calibration_by_side[source_side] = {
                'imageOffset': image_offset.tolist(),
                'calibrationBasis': calibration_basis,
                'pitchReferenceSource': relative_stance_source,
                'observationCount': len(calibration_observations),
                'sourceCalibrationGroups': {
                    key: {**baseline,
                          'sourceVector': baseline['sourceVector'].tolist(),
                          'fitVector': baseline['fitVector'].tolist(),
                          'imageOffset': np.asarray(
                              baseline['imageOffset']).tolist()}
                    for key, baseline in grouped_baselines.items()
                },
                'groupBaselineCount': len(grouped_baselines),
                'toeOnlyWithoutEpisodeBaselineCount': sum(
                    row['state'] == 'toe_only'
                    and row.get('stationaryAnchorGroupId') not in grouped_baselines
                    for row in native_heel_rows),
                'unknownStateObservationCount': sum(
                    row['state'] == 'unknown' for row in native_heel_rows),
                'medianAbsoluteCalibrationResidualPixels': float(np.median(np.linalg.norm(
                    predicted - observed - image_offset, axis=1)
                    * max(float(source_pose.get('imageHeight') or 1.), 1.))),
            }
            source_foot_heel_calibration_observations.extend(
                calibration_observations)
            if calibration_basis == 'per_anchor_relative_stance_toe_contact':
                # The same flat relative-stance rows also define the rig-side
                # neutral foot pitch. This mirrors full-sole neutral
                # calibration without inventing a full-sole contact.
                neutral_pitches = []
                for row in calibration_observations:
                    cursor = float(row['leftFrame']) + float(row['alpha'])
                    left = int(np.clip(math.floor(cursor), 0, len(points) - 1))
                    right = min(left + 1, len(points) - 1)
                    fraction = cursor - math.floor(cursor)
                    ankle = (points[right, ankle_index] * fraction
                             + points[left, ankle_index] * (1. - fraction))
                    toe = (points[right, foot_index] * fraction
                           + points[left, foot_index] * (1. - fraction))
                    bone = toe - ankle
                    length = float(np.linalg.norm(bone))
                    if length > 1e-9 and np.isfinite(bone).all():
                        neutral_pitches.append(float(np.arcsin(np.clip(
                            bone[1] / length, -1., 1.))))
                if neutral_pitches:
                    source_foot_heel_relative_stance_rest_pitch[motion_side] = float(
                        np.median(neutral_pitches))
            side_unresolved_toe_only = sum(
                row['state'] == 'toe_only'
                and row.get('stationaryAnchorGroupId') not in grouped_baselines
                for row in native_heel_rows)
            source_foot_heel_unresolved_toe_only_by_side[source_side] = int(
                side_unresolved_toe_only)
            source_foot_heel_unresolved_toe_only_count += side_unresolved_toe_only
            side_noise = float(np.median([
                baseline['sourceNoiseImageUnits']
                for baseline in grouped_baselines.values()
            ])) if grouped_baselines else 1. / max(
                float(source_pose.get('imageHeight') or 1000), 1.)
            row_baselines = {}
            for row in native_heel_rows:
                baseline = grouped_baselines.get(row.get('stationaryAnchorGroupId'))
                row_baselines[id(row)] = baseline
                image_row = {
                    **row,
                    'imageOffset': (
                        baseline['imageOffset'] if baseline is not None
                        else image_offset),
                    'sourceNoiseImageUnits': (
                        baseline['sourceNoiseImageUnits'] if baseline else side_noise),
                }
                source_foot_heel_image_observations.append(image_row)

            # Episodes follow the classifier's toe-only state and anchor identity.
            # A state change or missing native sample closes an episode; timestamps
            # are retained as-is, so the fit never shifts or warps the source curve.
            native_intervals = np.diff(sorted(row['sourceTime'] for row in native_heel_rows))
            native_intervals = native_intervals[native_intervals > 1e-6]
            max_episode_gap = (2.5 * float(np.median(native_intervals))
                               if native_intervals.size else 0.)
            toe_episodes = []
            active_episode = []
            previous = None
            for row in native_heel_rows:
                baseline = row_baselines[id(row)]
                contiguous = (
                    previous is not None
                    and row['state'] == 'toe_only'
                    and previous['state'] == 'toe_only'
                    and row.get('stationaryAnchorGroupId')
                    == previous.get('stationaryAnchorGroupId')
                    and row['sourceTime'] - previous['sourceTime'] <= max_episode_gap
                    and baseline is not None
                )
                if not contiguous and active_episode:
                    toe_episodes.append(active_episode)
                    active_episode = []
                if row['state'] == 'toe_only' and baseline is not None:
                    active_episode.append(row)
                previous = row
            if active_episode:
                toe_episodes.append(active_episode)
            image_row_by_time = {
                (row['sourceSide'], round(float(row['sourceTime']), 8)): row
                for row in source_foot_heel_image_observations
            }
            for episode_index, episode in enumerate(toe_episodes):
                baseline = row_baselines[id(episode[0])]
                source_curve = np.asarray([
                    float((row['sourceHeelToToeVector'] - baseline['sourceVector'])
                          @ lift_direction)
                    for row in episode
                ])
                source_amplitude = float(max(0., np.quantile(source_curve, .9)))
                if source_amplitude <= baseline['sourceNoiseImageUnits']:
                    continue
                event_id = (source_side, episode[0].get('stationaryAnchorGroupId'),
                            episode_index)
                event_observations = []
                for row in episode:
                    image_row = image_row_by_time[
                        (row['sourceSide'], round(float(row['sourceTime']), 8))]
                    trajectory_row = {
                        **image_row,
                        'baselineSourceVector': baseline['sourceVector'],
                        'baselineFitVector': baseline['fitVector'],
                        'sourceNoiseImageUnits': baseline['sourceNoiseImageUnits'],
                        'liftDirection': lift_direction,
                        'episodeId': event_id,
                    }
                    source_foot_heel_trajectory_observations.append(trajectory_row)
                    event_observations.append(trajectory_row)
                source_foot_heel_trajectory_events.append({
                    'episodeId': event_id,
                    'sourceSide': source_side,
                    'motionSide': motion_side,
                    'stationaryAnchorGroupId': episode[0].get('stationaryAnchorGroupId'),
                    'observationTimes': [row['sourceTime'] for row in event_observations],
                    'sourceExcursionImageUnits': source_amplitude,
                    'sourceNoiseImageUnits': baseline['sourceNoiseImageUnits'],
                    'fitMinimumRatio': .92,
                    'acceptanceMinimumRatio': .85,
                })
        else:
            side_unresolved_toe_only = sum(
                row['state'] == 'toe_only' for row in native_heel_rows)
            source_foot_heel_unresolved_toe_only_by_side[source_side] = int(
                side_unresolved_toe_only)
            source_foot_heel_unresolved_toe_only_count += side_unresolved_toe_only
    support_relative_observations = []
    support_relative_joint_names = []
    stationary_relative_pose_observations = 0
    if (body_support.get('required') is True
            and body_support.get('status') == 'confirmed'):
        support_plane_joints = {
            joint_name
            for group in body_support.get('coplanarGroups') or []
            if group.get('planeOffsetMeters') is not None
            for joint_name in group.get('joints') or []
        }
        measured_support_joints = set()
        for support_name in sorted(
            set(body_support.get('stationaryJoints') or []) & support_plane_joints
        ):
            source_support_base = _bilateral_name(support_name, swap=swap)
            source_support_names = [source_support_base]
            if source_support_base.endswith('_foot'):
                source_support_names.append(source_support_base[:-5] + '_ankle')
            source_support_name = next((
                name for name in source_support_names
                if any(name in frame['joints'] for frame in selected_source_frames)
            ), None)
            if source_support_name is None:
                continue
            support_motion_name = _bilateral_name(source_support_name, swap=swap)
            support_joint_index = fit_joint_index.get(support_motion_name)
            if support_joint_index is None or support_motion_name in measured_support_joints:
                continue
            measured_support_joints.add(support_motion_name)
            support_evidence = payload.get('sourceFootSupportEvidence') or {}
            pixel_evidence = support_evidence.get('supportRelativePixelTracks') or {}
            pixel_rows = {}
            patch = support_evidence.get('footPatchEvidence') or {}
            patch_source_sha = str(
                patch.get('sourceVideoSha256')
                or support_evidence.get('sourceVideoSha256') or ''
            ).casefold()
            pixel_source_sha = str(pixel_evidence.get('sourceVideoSha256') or '').casefold()
            if (pixel_evidence.get('available') is True
                    and pixel_source_sha
                    and pixel_source_sha == patch_source_sha
                    and pixel_source_sha == str(
                        (support_evidence.get('bodySupportObservation') or {}).get(
                            'sourceVideoSha256') or ''
                    ).casefold()
                    and mapped_pixel_times is not None):
                pixel_time_by_id = {
                    id(row): float(value)
                    for row, value in zip(pixel_rows_flat, mapped_pixel_times)
                }
                pixel_rows = {
                    round(pixel_time_by_id[id(row)], 6): row['sourceDelta']
                    for row in (pixel_evidence.get('tracks') or {}).get(source_support_name, [])
                    if id(row) in pixel_time_by_id
                }

            source_center_modes = []
            if 'pelvis' in fit_joint_index:
                source_center_modes.append((('pelvis',), (fit_joint_index['pelvis'],)))
            if {'left_hip', 'right_hip'} <= set(fit_joint_index):
                source_center_modes.append((
                    ('left_hip', 'right_hip'),
                    tuple(fit_joint_index[_bilateral_name(name, swap=swap)]
                          for name in ('left_hip', 'right_hip')),
                ))
            if not source_center_modes:
                continue

            def support_source_confidence(source_frame, joint_names):
                confidence_values = source_frame.get('jointConfidence') or {}
                values = []
                for joint_name in joint_names:
                    try:
                        value = float(confidence_values.get(joint_name, .1))
                    except (TypeError, ValueError, OverflowError):
                        value = .1
                    if not np.isfinite(value):
                        value = .1
                    values.append(float(np.clip(value, 0., 1.)))
                return min(values, default=.1)

            seen_times = set()
            for source_frame in selected_source_frames:
                source_time = float(source_frame['time'])
                if source_time in seen_times:
                    continue
                source_joints = source_frame['joints']

                support_point = source_joints.get(source_support_name)
                if (support_point is None
                        or support_source_confidence(source_frame, (source_support_name,))
                        < SOURCE_SUPPORT_RELATIVE_MIN_CONFIDENCE):
                    continue
                center_names = None
                center_indices = None
                center_point = None
                center_confidence = .1
                for source_names, candidate_indices in source_center_modes:
                    if not all(name in source_joints for name in source_names):
                        continue
                    candidate_confidence = support_source_confidence(source_frame, source_names)
                    if candidate_confidence >= SOURCE_SUPPORT_RELATIVE_MIN_CONFIDENCE:
                        center_names = source_names
                        center_indices = candidate_indices
                        center_point = np.mean(
                            [np.asarray(source_joints[name], dtype=float)[:2]
                             for name in source_names], axis=0,
                        )
                        center_confidence = candidate_confidence
                        break
                if center_point is None:
                    continue

                right = int(np.searchsorted(times, source_time, side='left'))
                if right <= 0:
                    left, right, alpha = 0, 0, 0.
                elif right >= len(times):
                    left, right, alpha = len(times) - 1, len(times) - 1, 0.
                else:
                    left = right - 1
                    span = float(times[right] - times[left])
                    alpha = 0. if span <= 1e-12 else float((source_time - times[left]) / span)
                support_point = np.asarray(support_point, dtype=float)[:2]
                source_delta = center_point - support_point
                pixel_delta = pixel_rows.get(round(source_time, 6))
                use_pixel_delta = (
                    center_names == ('left_hip', 'right_hip') and pixel_delta is not None
                    and np.asarray(pixel_delta).shape == (2,)
                    and np.isfinite(pixel_delta).all())
                if use_pixel_delta:
                    source_delta = np.asarray(pixel_delta, dtype=float)
                center_is_stationary = (
                    'pelvis' in confirmed_body_support_joints
                    if center_names == ('pelvis',) or set(center_names) == {'left_hip', 'right_hip'}
                    else all(names[index] in confirmed_body_support_joints for index in center_indices)
                )
                # Pose-detector jitter cannot require relative travel between two verified plants.
                if (not use_pixel_delta and center_is_stationary
                        and support_motion_name in confirmed_body_support_joints):
                    stationary_relative_pose_observations += 1
                    continue
                if (not np.isfinite(source_delta).all()
                        or not np.isfinite(support_point).all()):
                    continue
                support_relative_observations.append({
                    'leftFrame': left,
                    'rightFrame': right,
                    'alpha': alpha,
                    'centerJointIndices': tuple(center_indices),
                    'supportJointIndex': support_joint_index,
                    'sourceDelta': source_delta,
                    'confidenceWeight': float(np.sqrt(min(
                        center_confidence,
                        support_source_confidence(source_frame, (source_support_name,)),
                    ))),
                    'sourceTime': source_time,
                    'sourceCenterJoints': tuple(center_names),
                    'sourceSupportJoint': source_support_name,
                    'supportGroup': support_motion_name,
                    'sourceEvidence': 'source_pixel_tracking' if use_pixel_delta else 'source_pose',
                })
                seen_times.add(source_time)
                support_relative_joint_names.append(support_motion_name)

    support_relative_times = {
        round(row['sourceTime'], 6) for row in support_relative_observations
    }
    if len(support_relative_times) < SOURCE_SUPPORT_RELATIVE_MIN_OBSERVATIONS:
        support_relative_observations = []
    support_evidence_sources = {
        row.get('sourceEvidence') for row in support_relative_observations
        if row.get('sourceEvidence')
    }
    if support_evidence_sources == {'source_pixel_tracking'}:
        support_relative_evidence_basis = 'source_pixel_tracks'
    elif support_evidence_sources == {'source_pose'}:
        support_relative_evidence_basis = 'pose_landmarks'
    elif support_evidence_sources:
        support_relative_evidence_basis = 'mixed'
    else:
        support_relative_evidence_basis = 'unavailable'
    support_relative_material_motion = _source_support_relative_has_material_motion(
        support_relative_observations,
    )
    distinct_frames = len({(row['leftFrame'], row['rightFrame']) for row in observations})
    for role in ('start', 'end'):
        cycle_boundary_coverage[role]['effectiveObservationCount'] = (
            cycle_boundary_observation_count[role]
        )
        cycle_boundary_coverage[role]['effectiveAvailable'] = (
            cycle_boundary_observation_count[role]
            >= SOURCE_CYCLE_BOUNDARY_MIN_EFFECTIVE_OBSERVATIONS
        )
    from .contact_heel_pitch import calibrate_anatomical_heel_markers
    anatomical_calibrations = calibrate_anatomical_heel_markers(
        payload, points, names, projection, source_foot_heel_image_observations,
        source_foot_heel_neutral_context)
    relative_stance_calibrated_motion_sides = {
        source_foot_ray_side_mapping.get(source_side, source_side)
        for source_side, calibration in source_foot_heel_calibration_by_side.items()
        if calibration.get('calibrationBasis')
        == 'per_anchor_relative_stance_toe_contact'
    }
    unmapped_anatomical = [row for row in source_foot_heel_image_observations
                          if row.get('sourceFeature') == 'anatomical_heel_to_toe'
                          and row['motionSide'] not in anatomical_calibrations
                          and row['motionSide']
                          not in relative_stance_calibrated_motion_sides]
    if unmapped_anatomical:
        unresolved_sides = {row['motionSide'] for row in unmapped_anatomical}
        source_foot_heel_unresolved_toe_only_count = max(
            source_foot_heel_unresolved_toe_only_count,
            sum(row['state'] == 'toe_only' for row in unmapped_anatomical))
        for side in unresolved_sides:
            source_side = next((source for source, motion in source_foot_ray_side_mapping.items()
                                if motion == side), side)
            source_foot_heel_unresolved_toe_only_by_side[source_side] = max(
                source_foot_heel_unresolved_toe_only_by_side.get(source_side, 0),
                sum(row['state'] == 'toe_only' for row in unmapped_anatomical
                    if row['motionSide'] == side))
        source_foot_heel_unresolved_toe_only_count = sum(
            source_foot_heel_unresolved_toe_only_by_side.values())
        source_foot_heel_image_observations = [row for row in source_foot_heel_image_observations
                                             if row['motionSide'] not in unresolved_sides]
        source_foot_heel_trajectory_observations = [row for row in source_foot_heel_trajectory_observations
                                                  if row['motionSide'] not in unresolved_sides]
        source_foot_heel_calibration_observations = [row for row in source_foot_heel_calibration_observations
                                                   if row['motionSide'] not in unresolved_sides]
        source_foot_heel_trajectory_events = [row for row in source_foot_heel_trajectory_events
                                            if row['motionSide'] not in unresolved_sides]
    from .native_foot_geometry import (
        native_foot_geometry_from_prior, validated_native_foot_geometry,
    )
    native_marker_geometry = validated_native_foot_geometry(
        payload.get('nativeFootGeometry')) or native_foot_geometry_from_prior(
            payload.get('sourceFootMarkerPrior'))
    calibrated_marker_times = {
        (row['sourceSide'], round(float(row['sourceTime']), 8))
        for row in (source_foot_heel_image_observations
                    + source_foot_heel_trajectory_observations)
    }
    source_foot_native_marker_vector_observations = []
    if native_marker_geometry is not None:
        available_marker_sides = {
            side for side in ('left', 'right')
            if (f'{side}_ankle' in fit_joint_index and f'{side}_foot' in fit_joint_index
                and side in (native_marker_geometry.get('sides') or {}))
        }
        for row in source_foot_native_marker_vector_candidates:
            key = (row['sourceSide'], round(float(row['sourceTime']), 8))
            side = row['motionSide']
            if (key in calibrated_marker_times
                    or f'{side}_ankle' not in fit_joint_index
                    or f'{side}_foot' not in fit_joint_index
                    or row['motionSide'] not in available_marker_sides):
                continue
            source_foot_native_marker_vector_observations.append({
                **row,
                'sourceHeelToToeVector': np.asarray(
                    row['sourceHeelToToeVector'], dtype=float),
            })
    native_marker_initial_side_axes = {}
    marker_sides = {row['motionSide'] for row in source_foot_native_marker_vector_observations}
    if marker_sides:
        # Carried per-frame axes are the preferred model gauge. The shared
        # pose-aware resolver completes missing gauge samples from the current
        # source pose; these are initializer axes, not additional observations.
        from .heel_contacts import resolved_foot_side_axes
        resolved = resolved_foot_side_axes(points, names, payload.get('frames'))
        for side in marker_sides:
            axes = np.asarray(resolved[side], dtype=float)
            if axes.shape != (len(points), 3) or not np.isfinite(axes).all():
                raise ValueError(f'{side} native marker initializer side-axis is malformed')
            native_marker_initial_side_axes[side] = axes
    for row in (source_foot_heel_image_observations + source_foot_heel_calibration_observations
                + source_foot_heel_trajectory_observations):
        calibration = (anatomical_calibrations.get(row['motionSide'])
                       if row.get('sourceFeature') == 'anatomical_heel_to_toe' else None)
        if calibration is not None:
            row['anatomicalMarkerLocalVector'] = calibration['localVector']
            row['sourceFeature'] = calibration['sourceFeature']
            row['imageOffset'] = np.zeros(2)
            if 'baselineFitVector' in row:
                row['baselineFitVector'] = np.asarray(calibration['neutralProjectedVector'])
    from .body_support_observation import (
        indicated_foot_support_sides, observed_body_support_contact_claims,
    )
    source_calibration_provenance = _source_calibration_provenance(
        payload, frames, projection, source_foot_ray_side_mapping,
        source_foot_material_gauge_by_side, times)
    support_evidence_payload = payload.get('sourceFootSupportEvidence') or {}
    indicated_foot_support = {
        source_foot_ray_side_mapping.get(side, side)
        for side in indicated_foot_support_sides(support_evidence_payload.get('bodySupportObservation'))
    }
    has_confirmed_nonfoot_support = any(
        part not in ('left_foot', 'right_foot', 'foot')
        for part in observed_body_support_contact_claims(
            support_evidence_payload.get('bodySupportObservation'),
            payload.get('sourcePoseReference'),
        )
    )
    if len(observations) < 6 or distinct_frames < 3:
        return {**unavailable, 'reason': 'insufficient_source_projection_coverage'}
    return {
        'available': True,
        'sourceTimeOriginSec': source_window_origin,
        'observations': observations,
        'sourceFootRayObservations': source_foot_ray_observations,
        'sourceFootRaySideMapping': source_foot_ray_side_mapping,
        'sourceFootRayExcludedBySide': source_foot_ray_excluded_by_side,
        'sourceFootMaterialGaugeBySide': dict(source_foot_material_gauge_by_side),
        'sourceFootRayWeight': SOURCE_PROJECTION_FIT_WEIGHT,
        'sourceCalibrationProvenance': _source_calibration_provenance(
            payload, frames, projection, source_foot_ray_side_mapping,
            source_foot_material_gauge_by_side, times),
        'sourceFootPointObservations': source_foot_point_observations,
        'sourceFootHeelTrajectoryObservations': source_foot_heel_trajectory_observations,
        'sourceFootHeelTrajectoryEvents': source_foot_heel_trajectory_events,
        'sourceFootHeelImageObservations': source_foot_heel_image_observations,
        'sourceFootNativeMarkerVectorObservations': (
            source_foot_native_marker_vector_observations),
        'nativeMarkerGeometry': native_marker_geometry,
        'nativeMarkerInitialSideAxes': native_marker_initial_side_axes,
        'sourceFootAnatomicalMarkerCalibrations': anatomical_calibrations,
        'sourceFootHeelUnmappedAnatomicalObservations': unmapped_anatomical,
        'sourceFootHeelUnresolvedToeOnlyObservationCount': (
            source_foot_heel_unresolved_toe_only_count),
        'sourceFootHeelUnresolvedToeOnlyObservationCountBySide': dict(
            source_foot_heel_unresolved_toe_only_by_side),
        'sourceFootPitchReferenceSourceBySide': dict(
            source_foot_pitch_reference_source_by_side),
        # Fit-frame consumers use motion-side labels, which differ under a
        # verified bilateral assignment swap.
        'sourceFootPitchReferenceSourceByMotionSide': {
            source_foot_ray_side_mapping.get(side, side): source
            for side, source in source_foot_pitch_reference_source_by_side.items()
        },
        'sourceFootDirectionStateByMotionSide': {
            side: (
                'direction_owed'
                if (any(row.get('motionSide') == side for row in
                           source_foot_heel_trajectory_observations)
                    or any(row.get('motionSide') == side for row in
                           source_foot_heel_trajectory_events)
                    or ((payload.get('sourceFootDirectionContract') or {}).get(
                        'required') is True
                        and side in ((payload.get('sourceFootDirectionContract')
                                      or {}).get('requiredSides') or
                                     ('left', 'right'))))
                else 'calibration_only'
                if (source_timeline_mapping.get('verified') is True
                    and source_foot_pitch_reference_source_by_side.get(
                        next((source for source, motion in
                              source_foot_ray_side_mapping.items()
                              if motion == side), side)) == 'relative_stance'
                    and any(row.get('motionSide') == side
                            and row.get('state') == 'full_sole'
                            for row in source_foot_heel_calibration_observations)
                    and source_foot_pitch_authority.get('available') is False
                    and source_foot_pitch_authority.get('reason') ==
                        'absolute_sole_reference_unavailable'
                    and not any(
                        row.get('motionSide') == side for row in
                        source_foot_heel_trajectory_observations)
                    and not any(
                        row.get('motionSide') == side for row in
                        source_foot_heel_trajectory_events)
                    and not ((payload.get('sourceFootDirectionContract') or {}).get(
                        'required') is True
                        and side in ((payload.get('sourceFootDirectionContract')
                                      or {}).get('requiredSides') or
                                     ('left', 'right'))))
                else 'image_observed_3d_unobservable'
                if (source_timeline_mapping.get('verified') is True
                    and source_foot_patch_clock_failure(payload) is None
                    and source_timeline_mapping.get('selectedSegmentSha256') ==
                        source_calibration_provenance.get('sourceVideoSha256')
                    and side in source_foot_ray_side_mapping.values()
                    and bool([row for row in source_foot_native_marker_vector_observations
                              if row.get('motionSide') == side])
                    and all(row.get('motionSide') == side
                            and np.asarray(row.get('sourceHeelToToeVector'),
                                           dtype=float).shape == (2,)
                            and np.isfinite(np.asarray(
                                row.get('sourceHeelToToeVector'),
                                dtype=float)).all()
                            and float(np.linalg.norm(np.asarray(
                                row.get('sourceHeelToToeVector'),
                                dtype=float))) > 1e-9
                            and np.isfinite(float(row.get('confidenceWeight', np.nan)))
                            for row in source_foot_native_marker_vector_observations
                            if row.get('motionSide') == side)
                    and side in native_marker_initial_side_axes
                    and payload.get('nativeFootGeometry') is not None
                    and validated_native_foot_geometry(
                        payload.get('nativeFootGeometry')) is not None
                    and source_calibration_provenance.get('missing') == []
                    and bool(source_foot_ray_side_mapping)
                    and source_foot_pitch_reference_source_by_side.get(
                        next((source for source, motion in
                              source_foot_ray_side_mapping.items()
                              if motion == side), side)) in
                        ('relative_stance', 'heel_unobserved',
                         'no_observed_stance_calibration')
                    and source_foot_pitch_authority.get('available') is False
                    and source_foot_pitch_authority.get('reason') ==
                        'absolute_sole_reference_unavailable'
                    and not any(row.get('motionSide') == side for row in
                                source_foot_heel_trajectory_observations)
                    and not any(row.get('motionSide') == side for row in
                                source_foot_heel_trajectory_events)
                    and not ((payload.get('sourceFootDirectionContract') or {}).get(
                        'required') is True
                        and side in ((payload.get('sourceFootDirectionContract')
                                      or {}).get('requiredSides') or
                                     ('left', 'right'))))
                else 'non_foot_support_unobserved'
                if (source_timeline_mapping.get('verified') is True
                    and source_calibration_provenance.get('missing') == []
                    and has_confirmed_nonfoot_support
                    and side not in indicated_foot_support
                    and not (((support_evidence_payload.get('feet') or {}).get(side)
                              or {}).get('continuousSupport'))
                    and not (((support_evidence_payload.get('feet') or {}).get(side)
                              or {}).get('contactIntervals'))
                    and not any(
                        (row.get('motionSide') or source_foot_ray_side_mapping.get(row.get('sourceSide'))) == side
                        for row in source_foot_ray_observations)
                    and not any(row.get('motionSide') == side
                                for row in source_foot_native_marker_vector_observations)
                    and not any(row.get('motionSide') == side
                                for row in source_foot_heel_calibration_observations)
                    and not any(row.get('motionSide') == side
                                for row in source_foot_heel_image_observations)
                    and not any(row.get('motionSide') == side
                                for row in source_foot_heel_trajectory_observations)
                    and not any(row.get('motionSide') == side
                                for row in source_foot_heel_trajectory_events)
                    and source_foot_pitch_reference_source_by_side.get(
                        next((source for source, motion in
                              source_foot_ray_side_mapping.items()
                              if motion == side), side)) in (None, 'unknown')
                    and not ((payload.get('sourceFootDirectionContract') or {}).get(
                        'required') is True
                        and side in ((payload.get('sourceFootDirectionContract')
                                      or {}).get('requiredSides') or
                                     ('left', 'right'))))
                else 'unknown'
            )
            for side in ('left', 'right')
        },
        'sourceFootDirectionSourceBindingByMotionSide': {
            side: {
                'available': bool(
                    source_timeline_mapping.get('verified') is True
                    and source_foot_patch_clock_failure(payload) is None
                    and source_timeline_mapping.get('selectedSegmentSha256') ==
                        source_calibration_provenance.get('sourceVideoSha256')),
                'reason': (
                    None if (source_timeline_mapping.get('verified') is True
                             and source_foot_patch_clock_failure(payload) is None
                             and source_timeline_mapping.get('selectedSegmentSha256') ==
                                 source_calibration_provenance.get('sourceVideoSha256'))
                    else 'source_foot_patch_clock_binding_unavailable'),
            }
            for side in ('left', 'right')
            if side in source_foot_ray_side_mapping.values()
        },
        'sourceFootDirectionContract': payload.get('sourceFootDirectionContract'),
        'sourceFootHeelUnresolvedToeOnlyObservationCountByMotionSide': {
            source_foot_ray_side_mapping.get(side, side): count
            for side, count in source_foot_heel_unresolved_toe_only_by_side.items()
        },
        'sourceFootHeelCalibrationObservationCountBySide': {
            side: sum(row['sourceSide'] == side
                      for row in source_foot_heel_calibration_observations)
            for side in ('left', 'right')
        },
        'sourceFootHeelCalibrationObservationCountByMotionSide': {
            side: sum(row.get('motionSide') == side
                      for row in source_foot_heel_calibration_observations)
            for side in ('left', 'right')
        },
        'sourceFootHeelTrajectoryCalibrationBySide': source_foot_heel_calibration_by_side,
        'sourceFootHeelCalibrationObservations': source_foot_heel_calibration_observations,
        'sourceFootHeelRelativeStanceRestPitchByMotionSide': dict(
            source_foot_heel_relative_stance_rest_pitch),
        # Bind heel baselines to the shoe calibration used to measure them.
        'footGeometryPayload': {
            **payload,
            'footRestPitchRadians': {
                **dict(payload.get('footRestPitchRadians') or {}),
                **source_foot_heel_relative_stance_rest_pitch,
            },
        },
        'sourceFootPointOffsetBySide': source_foot_point_offset_by_side,
        'supportRelativeObservations': support_relative_observations,
        'supportRelativeStationaryPoseObservationsExcluded': stationary_relative_pose_observations,
        'supportRelativeEvidenceBasis': support_relative_evidence_basis,
        'supportRelativePixelTrackAvailability': pixel_track_availability,
        'cameraModel': camera.get('cameraModel'),
        'supportRelativeMaterialMotion': support_relative_material_motion,
        'supportRelativeJointNames': sorted(set(support_relative_joint_names)),
        'supportRelativeWeight': SOURCE_PROJECTION_FIT_WEIGHT * SOURCE_SUPPORT_RELATIVE_FIT_MULTIPLIER,
        'supportRelativeMaxRmsBodyRatio': SOURCE_SUPPORT_RELATIVE_MAX_RMS_BODY_RATIO,
        'supportRelativeMinTravelRatio': SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_RATIO,
        'supportRelativeMinTravelDistanceRatio': SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO,
        'projection': projection,
        'offset': offset,
        'normalization': max(float(scale) * projection_scale, 1e-9),
        'weight': SOURCE_PROJECTION_FIT_WEIGHT,
        'sourceFrameCount': len(selected_source_frames),
        'boundaryEvidenceFrameCount': len(source_frames) - len(selected_source_frames),
        'boundaryEvidenceSourceTimesSec': source_window.get(
            'boundaryEvidenceSourceTimesSec', [],
        ),
        'observationCount': len(observations),
        'distinctFitTimeCount': distinct_frames,
        'cycleBoundaryCoverage': cycle_boundary_coverage,
        'cycleBoundaryObservationCount': cycle_boundary_observation_count,
        'supportAnchorObservationCount': support_anchor_observation_count,
        'supportAnchorProjectionOmittedCount': support_anchor_projection_omitted_count,
        'cycleBoundaryFitMultiplier': SOURCE_CYCLE_BOUNDARY_FIT_MULTIPLIER,
        'endpointPostureObservations': endpoint_posture_observations,
        'endpointPostureObservationCount': len(endpoint_posture_observations),
        'endpointPostureCoverage': endpoint_posture_coverage,
        'endpointPostureWindowHalfWidthSeconds': float(posture_window_half_width),
        'endpointPostureFitMultiplier': SOURCE_ENDPOINT_POSTURE_FIT_MULTIPLIER,
        'cameraAuthority': 'retained_source_correction_camera',
        'selectedIntervalKind': selected_interval_kind,
        'selectedIntervalEvidenceSource': selected_interval.get('source'),
        'selectedIntervalReason': selected_interval.get('reason'),
        'anchorGroups': anchor_groups,
        'reason': None,
    }


def _source_material_gauge_bias(frames, names, rays, projection, geometry_sides,
                                motion_side, source_side, *, flat_sole_normal=None):
    """Estimate one side's constant camera-ray gauge bias from fixed source data.

    The returned ``biasRadians`` is the circular median of the signed angle
    from each observed ray to the SOURCE pose's own material toe vector under
    the same native foot geometry the fit gate scores. It is computed only
    from retained source observations, never from a candidate, so applying it
    cannot conceal a candidate heading that differs from the source: such a
    candidate still shows the full deviation in its residual. When
    ``flat_sole_normal`` is provided for full-sole stance frames, only the
    source foot's pitch/roll is flattened onto that support plane (preserving
    exact source 3-D yaw) so avatar-vs-subject ankle height does not bias the
    flat-sole material projection.
    """
    if (not isinstance(geometry_sides, dict) or len(rays) < 3
            or projection is None or not frames):
        return None
    side_geometry = geometry_sides.get(motion_side)
    if not isinstance(side_geometry, dict):
        return None
    from .native_foot_geometry import native_foot_marker_world
    plane_normal = None
    alpha_flat = 0.
    toe_local = None
    ref_length = None
    if flat_sole_normal is not None:
        normal_arr = np.asarray(flat_sole_normal, dtype=float)
        if normal_arr.shape == (3,) and np.isfinite(normal_arr).all() and np.linalg.norm(normal_arr) > 1e-8:
            plane_normal = normal_arr / float(np.linalg.norm(normal_arr))
            heel_local = np.asarray(side_geometry.get('heelFromAnkleLocalMeters'), dtype=float)
            toe_local = np.asarray(side_geometry.get('toeFromAnkleLocalMeters'), dtype=float)
            ref_length = float(side_geometry.get('ankleToFootJointLengthMeters') or 0.)
            if (heel_local.shape != (3,) or toe_local.shape != (3,)
                    or not np.isfinite(heel_local).all() or not np.isfinite(toe_local).all()
                    or not np.isfinite(ref_length) or ref_length <= 0.):
                return None
            sole_delta = toe_local - heel_local
            alpha_flat = float(np.arctan2(-sole_delta[2], sole_delta[0]))
    residuals = []
    try:
        for ray in rays:
            left, right = int(ray['leftFrame']), int(ray['rightFrame'])
            alpha = float(ray['alpha'])
            if not 0 <= left < len(frames) or not 0 <= right < len(frames):
                continue
            left_pose = frames[left].get('sourceJoints') or frames[left].get('joints') or {}
            right_pose = frames[right].get('sourceJoints') or frames[right].get('joints') or {}
            def source_point(name):
                for pose in (left_pose, right_pose):
                    if name not in pose:
                        return None
                return (np.asarray(left_pose[name], dtype=float) * (1. - alpha)
                        + np.asarray(right_pose[name], dtype=float) * alpha)
            ankle = source_point(f'{motion_side}_ankle')
            foot = source_point(f'{motion_side}_foot')
            if ankle is None or foot is None:
                continue
            if plane_normal is not None:
                bone = foot - ankle
                length = float(np.linalg.norm(bone))
                if length <= 1e-9:
                    continue
                horizontal = bone - float(np.dot(bone, plane_normal)) * plane_normal
                horiz_len = float(np.linalg.norm(horizontal))
                if horiz_len <= 1e-9:
                    continue
                h_fwd = horizontal / horiz_len
                h_lat = np.cross(h_fwd, plane_normal)
                h_lat /= max(float(np.linalg.norm(h_lat)), 1e-12)
                b_fwd = np.cos(alpha_flat) * h_fwd + np.sin(alpha_flat) * plane_normal
                b_up = np.cross(h_lat, b_fwd)
                factor = length / ref_length
                toe_rel = (b_fwd * toe_local[0] + h_lat * toe_local[1] + b_up * toe_local[2]) * factor
                vector = projection @ toe_rel
            else:
                axis_key = f'{motion_side}_ankle->{motion_side}_foot'
                axis = (np.asarray(frames[left].get('boneSides', {}).get(axis_key), dtype=float) * (1. - alpha)
                        + np.asarray(frames[right].get('boneSides', {}).get(axis_key), dtype=float) * alpha)
                if axis.shape != (3,) or not np.isfinite(axis).all():
                    continue
                axis = axis / max(float(np.linalg.norm(axis)), 1e-12)
                heel, toe = native_foot_marker_world(ankle, foot, axis, side_geometry)
                vector = projection @ (toe - ankle)
            if not np.isfinite(vector).all() or float(np.linalg.norm(vector)) <= 1e-9:
                continue
            target = np.asarray(ray.get('rawSourceRay', ray.get('sourceRay', ray.get('targetRay'))), dtype=float)
            residuals.append(float(np.degrees(np.arctan2(
                target[0] * vector[1] - target[1] * vector[0],
                float(np.dot(target, vector))))))
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if len(residuals) < 3:
        return None
    radians = np.radians(np.asarray(residuals, dtype=float))
    circular_center = float(np.arctan2(np.mean(np.sin(radians)), np.mean(np.cos(radians))))
    unwrapped = radians - circular_center
    unwrapped = np.arctan2(np.sin(unwrapped), np.cos(unwrapped))
    bias = float(np.median(unwrapped)) + circular_center
    centered = np.degrees(unwrapped - float(np.median(unwrapped)))
    mad_scale = 1.4826 * float(np.median(np.abs(centered)))
    if not np.isfinite(bias) or not np.isfinite(mad_scale):
        return None
    return {
        'biasRadians': float(bias),
        'biasDegrees': float(np.degrees(bias)),
        'sampleCount': int(len(residuals)),
        'observationCount': int(len(rays)),
        'dispersionP95Degrees': float(np.percentile(np.abs(centered), 95)),
        'circularMadDegrees': float(mad_scale),
        'sourceSide': source_side, 'motionSide': motion_side,
        'basis': 'source_material_toe_vs_camera_ray_circular_median',
        'frameSource': 'exact_solver_input_source_axes_and_source_pose_joints',
        'candidatePoseContributes': False,
    }


def _source_foot_ray_heading_regressions(evidence):
    """Return only failures from observed, source-clock camera-ray heading rows."""
    if (not isinstance(evidence, dict) or not evidence.get('gateApplied')
            or evidence.get('passed') is not False):
        return []
    regressions = list(evidence.get('regressions') or [])
    if regressions:
        return regressions
    return [{'feature': 'source_camera_foot_heading',
             'reason': evidence.get('reason') or 'observed_camera_heading_unresolved'}]


def _source_support_relative_has_material_motion(observations):
    grouped = defaultdict(list)
    for observation in observations or []:
        grouped[observation.get('supportGroup')].append(observation['sourceDelta'])
    for tracks in grouped.values():
        source_tracks = np.asarray(tracks, dtype=float)
        if len(source_tracks) < 2:
            continue
        typical_source_distance = max(
            float(np.median(np.linalg.norm(source_tracks, axis=1))), 1e-9,
        )
        source_span = np.ptp(source_tracks, axis=0) / typical_source_distance
        if np.any(source_span >= SOURCE_SUPPORT_RELATIVE_MIN_TRAVEL_DISTANCE_RATIO):
            return True
    return False
