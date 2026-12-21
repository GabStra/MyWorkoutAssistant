"""Assess observed and inferred support readiness, geometry and playback proofs."""
from __future__ import annotations

import hashlib
import json
import numpy as np
from copy import deepcopy
from pathlib import Path
from .kinematic_policy import SUPPORT_TOLERANCE_METERS as TOLERANCE_METERS
from .render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES as _NATIVE_SHOE_SOLE_RING_VERTICES
from .support_masks import (
    _mapped_contact_mask, _support_source_frame_count, _timed_support_joint_names,
    _validated_structured_definition_support, support_contact_masks,
)
from .surface_binding import (
    _body_surface_contact_records, _body_surface_verification_input,
    _required_body_surface_direct_contact_ids, evidence_is_complete, support_evidence,
)


POLICY_VERSION = 5
_SOURCE_AUDIT_SEAL = object()
_INFERRED_PLAYBACK_PROOF_SEAL = object()


class _InferredPlaybackProof:
    def __init__(self, identity, payload_digest, verification, seal):
        if seal is not _INFERRED_PLAYBACK_PROOF_SEAL:
            raise ValueError('inferred playback proof cannot be constructed externally')
        self.identity = identity
        self.payload_digest = payload_digest
        self.verification = verification
        self._seal = seal


def _inferred_payload_digest(payload):
    # Bind the proof to the rig, source review, contract and timing as well as
    # the visible pose and inferred geometry; none may change after sampling.
    data = json.dumps(payload, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _inferred_proof_matches(payload, proof):
    if not isinstance(proof, _InferredPlaybackProof) or proof._seal is not _INFERRED_PLAYBACK_PROOF_SEAL:
        return False
    try:
        names = payload['jointNames']
        points = np.asarray([[frame['joints'][name] for name in names]
                             for frame in payload['frames']], dtype=float)
        bundle = (payload.get('sourceFootSupportEvidence') or {}).get('bodySurfaceContactEvidence') or {}
        required = [row for row in bundle.get('reviews', [])
                    if isinstance(row, dict)
                    and (row.get('requirement') or {}).get('disposition') == 'required']
        surfaces = (payload.get('inferredBodySupportGeometry') or {}).get('surfaces') or []
        inferred = {(surface.get('bodyRegion', {}).get('name'),
                     surface.get('bodyRegion', {}).get('side'), surface.get('sourceSurface'))
                    for surface in surfaces if isinstance(surface, dict)}
        pending = {(row['requirement'].get('region'), row['requirement'].get('side'),
                    row['requirement'].get('surface')) for row in required}
        return (proof.identity == inferred_support_candidate_identity(payload, points, names)
                and proof.payload_digest == _inferred_payload_digest(payload)
                and proof.verification.get('passed') is True
                and proof.verification.get('sourceApproval') is False
                and bool(required) and all(row.get('status') == 'unresolved' for row in required)
                and pending == inferred)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def _inferred_playback_proof(payload, originals, points, names, cursors):
    from .rig_sampling import _native_sampling_rig, sample_rig
    rig = _native_sampling_rig(payload)
    cyclic = bool((payload.get('loop') or {}).get('enabled'))
    cursors = np.asarray(cursors, dtype=float)
    count = len(payload.get('frames') or [])
    if (cursors.ndim != 1 or len(cursors) < 2 or not np.isfinite(cursors).all()
            or np.any(np.diff(cursors) <= 0.) or np.max(np.diff(cursors)) > .250000001
            or cursors[0] > .250000001
            or cursors[-1] < (count if cyclic else count - 1) - .250000001):
        return None, {'applicable': True, 'passed': False, 'sourceApproval': False,
                      'reason': 'inferred_playback_grid_incomplete'}
    actual = sample_rig(rig, cursors, wrap=cyclic)
    stored = sample_rig(rig, np.arange(count, dtype=float), wrap=cyclic)
    if (not np.allclose(actual, np.asarray(points, dtype=float), rtol=0., atol=1e-7)
            or not np.allclose(stored, np.asarray(originals, dtype=float), rtol=0., atol=1e-7)):
        return None, {'applicable': True, 'passed': False,
                      'sourceApproval': False, 'reason': 'inferred_playback_sampler_mismatch'}
    verification = validate_inferred_body_support_playback(payload, originals, points, names, cursors)
    if verification.get('applicable') is not True or verification.get('passed') is not True:
        return None, verification
    proof = _InferredPlaybackProof(
        inferred_support_candidate_identity(payload, originals, names),
        _inferred_payload_digest(payload), verification, _INFERRED_PLAYBACK_PROOF_SEAL)
    return proof, verification


def _body_surface_source_review_errors(payload, source_evidence, source_pose, source_video_path):
    """Verify required visual contacts before 3D calibration is available."""
    required_ids = _required_body_surface_direct_contact_ids(source_evidence)
    if not required_ids:
        return []
    bundle = source_evidence.get('bodySurfaceContactEvidence') or {}
    if not isinstance(bundle, dict) or bundle.get('status') != 'observed':
        return ['body_surface_contact_source_review_unresolved']
    reviews = {row.get('contactId'): row for row in bundle.get('reviews') or []
               if isinstance(row, dict) and row.get('contactId')}
    if source_pose is None or source_video_path is None:
        return ['body_surface_contact_source_receipt_context_unavailable']
    from .body_surface_evidence import verify_body_surface_contact_evidence
    errors = []
    for contact_id in sorted(required_ids):
        review = reviews.get(contact_id)
        record = review.get('record') if isinstance(review, dict) else None
        if not isinstance(record, dict) or review.get('status') != 'observed':
            errors.append(f'body_surface_contact_review_missing:{contact_id}')
            continue
        try:
            verified = verify_body_surface_contact_evidence(
                _body_surface_verification_input(record), source_video_path, source_pose,
                review_receipt_path=review.get('receiptPath'),
                review_receipt_sha256=review.get('receiptSha256'))
            coverage = verified.get('coverage') or {}
            if (coverage.get('allCanonicalPoseFramesObserved') is not True
                    or len(verified.get('samples') or [])
                    != coverage.get('canonicalPoseFrameCount')
                    or any(row.get('visible') is not True
                           or row.get('contactState') != 'direct_contact'
                           for row in verified.get('samples') or [])):
                raise ValueError('required source contact review coverage is incomplete')
        except (OSError, TypeError, ValueError) as exc:
            errors.append(f'body_surface_contact_source_receipt_invalid:{contact_id}:{exc}')
    return errors


def declare_support_requirements(payload, contract):
    """Recheck observed contact authority; contracts do not establish contact."""
    from .body_support_observation import remove_unobserved_torso_support
    for key in ('sourceFootSupportEvidence', 'motionSpaceSupportEvidence'):
        evidence = payload.get(key)
        if isinstance(evidence, dict):
            remove_unobserved_torso_support(evidence)


def support_contact_readiness(payload, *, evidence=None, source_pose=None, source_video_path=None,
                              require_geometry=True, exercise_motion_contract=None,
                              _inferred_proof=None):
    """Classify support evidence without confusing missing evidence with conflict.

    Point contacts must match the fitter's exact-time materialized contacts.
    Raised-foot region observations instead require coverage of every verified
    canonical pose frame and never create joint anchors. Coarse summaries alone
    are not contact proof.
    """
    from . import body_support_observation
    materialize_stationary_sole_support = body_support_observation.materialize_stationary_sole_support
    validated_body_support_answer = body_support_observation.validated_body_support_answer
    from .contact_exposures import is_stationary_contact
    from .support_contacts import motion_support_contacts, validated_support_contact_timeline_row
    from .contact_constraints import source_support_mapping_unresolved
    if source_support_mapping_unresolved(payload):
        return _support_readiness_result(
            status='incomplete', required_sides=(), reason='source_support_mapping_unavailable',
            evaluated=False)
    evidence = materialize_stationary_sole_support(payload) if evidence is None else evidence
    observed = evidence.get('bodySupportObservation') or {}
    answer = validated_body_support_answer(observed)
    if observed and answer is None:
        return _support_readiness_result(
            status='incomplete', required_sides=('left', 'right'),
            reason='source_support_observation_invalid')
    if exercise_motion_contract is None:
        exercise_motion_contract = payload.get('exerciseMotionContract')
    explicit_support = _validated_structured_definition_support(exercise_motion_contract)
    required = {side for side in ('left', 'right')
                if answer is not None
                and answer.get(f'{side}Foot') in {'stationary_full_sole', 'stationary_forefoot'}}
    required_any_foot = []
    stationary_required_sides = set()
    if explicit_support is not None:
        # Discovery/coarse labels describe candidate observations, not hard
        # whole-clip obligations. Keep strict behavior for explicit foot intent.
        required = set()
        for requirement in explicit_support['required']:
            if (requirement.get('region') != 'foot'
                    or requirement.get('contactMode', 'stationary') != 'stationary'):
                # Moving/rolling foot requirements are evaluated by the
                # existing typed contact-requirement validator, not as plants.
                continue
            side = requirement.get('side')
            if side in {'left', 'right'}:
                required.add(side)
                stationary_required_sides.add(side)
            elif side == 'both':
                required.update(('left', 'right'))
                stationary_required_sides.update(('left', 'right'))
            elif side == 'either':
                required_any_foot.append(requirement)
                stationary_required_sides.update(('left', 'right'))
        stance = explicit_support['bilateralExecution'].get('stance')
        if stance == 'stationary_bilateral':
            required.update(('left', 'right'))
            stationary_required_sides.update(('left', 'right'))
    source_surface_evidence = payload.get('sourceFootSupportEvidence') or {}
    if require_geometry:
        surface_records, surface_errors = _body_surface_contact_records(
            payload, source_surface_evidence)
        surface_blockers = surface_errors
    else:
        surface_records = []
        surface_blockers = _body_surface_source_review_errors(
            payload, source_surface_evidence, source_pose, source_video_path)
    if (surface_blockers == ['body_surface_contact_source_review_unresolved']
            and _inferred_proof_matches(payload, _inferred_proof)):
        surface_blockers = []
    if surface_blockers:
        return _support_readiness_result(
            status='incomplete', required_sides=required,
            reason=('body_surface_contact_geometry_unavailable' if require_geometry
                    else 'body_surface_contact_source_evidence_unavailable'),
            evaluated=False)
    timeline_raw_present = isinstance(observed, dict) and 'contactTimeline' in observed
    timeline_rows = body_support_observation.validated_body_support_contact_timeline(observed)
    timeline_rows = timeline_rows if isinstance(timeline_rows, list) else []
    supported = set()
    regional_foot_sides = set()
    # A verified per-frame visible sole review is direct source evidence that
    # the foot was on the ground in those frames. It proves presence and floor
    # height only (no stationarity), so it satisfies the continuous-ground
    # source gate for its qualified frames without inventing a stationary
    # plant. Explicit stationary contracts still require their own coverage.
    visible_support = evidence.get('visibleContactSupport') or {}
    visible_states = visible_support.get('states') or {}
    visible_support_sides = {}
    visible_digest = str(visible_support.get('sourceVideoSha256') or '').casefold()
    observed_digest_for_visible = str(observed.get('sourceVideoSha256') or '').casefold()
    if (visible_digest and visible_digest == observed_digest_for_visible
            and (visible_support.get('verification') or {}).get('passed') is True):
        frame_count = len(payload.get('frames') or [])
        fit_indices = visible_support.get('fitFrameStateIndices')
        for side in ('left', 'right'):
            states = visible_states.get(side)
            if not isinstance(states, str) or not states:
                continue
            if (isinstance(fit_indices, (list, tuple))
                    and frame_count and len(fit_indices) == frame_count):
                qualified = []
                for index, native_index in enumerate(fit_indices):
                    try:
                        native_index = int(native_index)
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if (0 <= native_index < len(states)
                            and states[native_index] in {'G', 'T'}):
                        qualified.append(index)
            elif not frame_count or len(states) == frame_count:
                qualified = [index for index, state in enumerate(states)
                             if state in {'G', 'T'}]
            else:
                continue
            if qualified:
                # Qualified visible frames prove presence at those frames, not
                # whole-interval or whole-cycle support. Readiness below decides
                # whether that is enough for this side's actual requirement.
                visible_support_sides[side] = {
                    'qualifiedFrames': qualified,
                    'unqualifiedFrames': [index for index in range(len(states))
                                          if index not in set(qualified)],
                }
    if source_pose is not None and answer is not None:
        from .body_support_observation import _has_timed_regional_direct_contact
        pose = source_pose.get('pose') if isinstance(source_pose.get('pose'), dict) else source_pose
        coverage_sides = set(required)
        if required_any_foot:
            coverage_sides.update(('left', 'right'))
        for side in coverage_sides:
            surface = answer.get(f'{side}FootSurface')
            if surface != 'raised_surface':
                continue
            # Regional rows may clear this source gate only when rebound to the
            # canonical pose receipt for this exact selected video.
            from .support_stationarity import _verified_source_pose_track_proof
            digest = observed.get('sourceVideoSha256')
            proof, verified_pose = (_verified_source_pose_track_proof(
                source_video_path, side, digest) if source_video_path and digest else (None, None))
            if (not proof or not isinstance(verified_pose, dict)
                    or verified_pose.get('frames') != pose.get('frames')):
                continue
            if not _has_timed_regional_direct_contact(observed, 'foot', surface, source_pose, side=side):
                continue
            side_rows = [row for row in timeline_rows if row.get('landmark') == 'region'
                         and row.get('contactRegion') == 'foot' and row.get('side') == side
                         and row.get('contactState') == 'direct_contact'
                         and row.get('surface') == surface and row.get('visible') is True]
            expected_times = [float(frame['sourceTimeSec']) for frame in pose.get('frames') or []
                              if isinstance(frame, dict)
                              and isinstance(frame.get('sourceTimeSec'), (int, float))]
            observed_times = {float(row['sourceTimeSec']) for row in side_rows}
            if (expected_times and len(expected_times) == len(pose.get('frames') or [])
                    and len(observed_times) == len(expected_times)
                    and all(any(abs(value - target) <= 1e-6 for value in observed_times)
                            for target in expected_times)):
                regional_foot_sides.add(side)
                supported.add(side)
    support = evidence.get('bodySupport') or {}
    full_cycle_sides = set()
    verified_contacts = []
    # A full-cycle sole plane is also a fitter-consumed physical constraint,
    # but only when the current, per-side patch proves uninterrupted full-sole
    # contact and the materializer retained its exact-video identity.
    support_digest = str(support.get('sourceVideoSha256') or '').casefold()
    observed_digest = str(observed.get('sourceVideoSha256') or '').casefold()
    if (support.get('status') == 'confirmed' and support_digest
            and support_digest == observed_digest):
        from .body_support_observation import _has_uninterrupted_full_sole_patch
        for sole in support.get('soleContacts') or []:
            joints = sole.get('joints') or []
            if len(joints) != 3 or not joints[1].endswith('_ankle'):
                continue
            side = joints[1].split('_', 1)[0]
            if _has_uninterrupted_full_sole_patch(evidence, side):
                supported.add(side)
                full_cycle_sides.add(side)
    # The producer materializes these same observations as exact-time point
    # contacts. Require the join so readiness cannot pass while the fitter sees
    # no corresponding physical constraint.
    for contact in motion_support_contacts(evidence):
        name = str(contact.get('jointName') or '')
        if not name.endswith(('_ankle', '_foot')) or not is_stationary_contact(contact):
            continue
        # A reconstruction-compatible track is not independent contact evidence.
        if contact.get('reconstructed3dSupport') or contact.get('continuousSupportSource'):
            continue
        side = name.split('_', 1)[0]
        if contact.get('contactTimelineSampleId') is not None:
            row = validated_support_contact_timeline_row(contact, evidence)
            if row is None or row.get('reviewOnly') is True:
                continue
            supported.add(side)
            verified_contacts.append(contact)
            continue
        patch = evidence.get('footPatchEvidence') or {}
        side_patch = ((patch.get('feet') or {}).get(side) or {})
        side_has_observations = isinstance(side_patch.get('states'), list) and bool(side_patch.get('states'))
        state = str(contact.get('contactState') or '').casefold()
        if (name.endswith('_ankle')
                and contact.get('supportKind') == 'observed_stationary_ankle_restraint'
                and answer is not None
                and str(contact.get('sourceVideoSha256') or '').casefold() == observed_digest
                and answer.get(f'{side}Ankle') == 'stationary_support'
                and contact.get('surfaceKind') == answer.get(f'{side}AnkleContactSurface')):
            supported.add(side)
            verified_contacts.append(contact)
            continue
        if side_has_observations:
            if state not in {'full_sole', 'toe_only', 'heel_only'}:
                continue
        elif state not in {'full_sole', 'toe_only', 'heel_only'}:
            # Without a patch track, only an explicitly observed physical
            # contact state can complement an independently stationary track.
            continue
        supported.add(side)
        verified_contacts.append(contact)
    from .feco_contact import stationary_sole_sides
    dense_soles = stationary_sole_sides(payload, evidence) & stationary_required_sides
    coverage = {}
    count = len(payload.get('frames') or []) or max(
        (len(foot.get('states') or [])
         for foot in ((evidence.get('footPatchEvidence') or {}).get('feet') or {}).values()),
        default=0)
    if count:
        from .sequence_geometry import contact_mask
        from .support_contacts import stationary_contact_anchor_ids
        names = [f'{side}_{part}' for side in ('left', 'right') for part in ('ankle', 'foot')]
        contact_evidence = {'contacts': verified_contacts}
        pinned = contact_mask(payload, names, count, support_evidence=contact_evidence)
        anchor_ids = stationary_contact_anchor_ids(contact_evidence, names, count)
        for side in required:
            if side in regional_foot_sides:
                coverage[side] = {
                    'coveredFrames': len(pose['frames']), 'requiredFrames': len(pose['frames']),
                    'coverageDomain': 'canonical_source_pose_frames',
                    'evidenceKind': 'exact_source_raised_foot_region_contacts',
                    'timedEvidence': [
                        {'sourceTimeSec': row['sourceTimeSec'],
                         'sourcePoseFrameIndex': row['sourcePoseFrameIndex'],
                         'side': side, 'surface': row['surface'],
                         'contactState': row['contactState']}
                        for row in timeline_rows if row.get('landmark') == 'region'
                        and row.get('contactRegion') == 'foot' and row.get('side') == side
                        and row.get('contactState') == 'direct_contact'
                        and row.get('surface') == 'raised_surface' and row.get('visible') is True],
                    'intervalCoverageProven': True,
                    'observedSampleCount': len({row['sourceTimeSec'] for row in timeline_rows
                        if row.get('landmark') == 'region' and row.get('contactRegion') == 'foot'
                        and row.get('side') == side and row.get('contactState') == 'direct_contact'
                        and row.get('surface') == 'raised_surface' and row.get('visible') is True}),
                    'jointAnchorsCreated': False,
                }
                continue
            if side in dense_soles and side not in visible_support_sides:
                supported.add(side)
                coverage[side] = {'coveredFrames': count, 'requiredFrames': count,
                                  'evidenceKind': 'dense_feco_and_stationary_ankle',
                                  'jointAnchorsCreated': False}
                continue
            visible_side = visible_support_sides.get(side)
            if visible_side is not None:
                qualified = visible_side['qualifiedFrames']
                whole_cycle = (len(qualified) == count
                               and not visible_side['unqualifiedFrames'])
                coverage[side] = {
                    'coveredFrames': len(qualified),
                    'requiredFrames': count,
                    'coverageDomain': 'verified_visible_contact_frames',
                    'evidenceKind': 'verified_source_video_visible_sole',
                    'qualifiedFrames': qualified,
                    'unqualifiedFrames': visible_side['unqualifiedFrames'],
                    'stationarityClaimed': False,
                    'jointAnchorsCreated': False,
                    'intervalCoverageProven': False,
                    'wholeCycleCoverageProven': whole_cycle,
                }
                # Only an explicit stationary plant or a patch-proven
                # uninterrupted full-cycle sole contract needs whole-cycle
                # visible coverage. A coarse model answer such as
                # "footContactContinuity: continuous" is an observation label,
                # not per-frame source proof; letting it override the verified
                # pixel review would force contact on unresolved frames and
                # contradict the review's own unknown/airborne states.
                requires_complete = (
                    side in stationary_required_sides or side in full_cycle_sides)
                if not requires_complete or whole_cycle:
                    supported.add(side)
                continue
            active = (pinned[:, names.index(f'{side}_ankle')]
                      | pinned[:, names.index(f'{side}_foot')])
            if side in full_cycle_sides:
                active[:] = True
            coverage[side] = {'coveredFrames': int(active.sum()), 'requiredFrames': count}
            # A stationary whole-source claim needs coverage between observations,
            # and cannot join distinct replants into one immutable stance.
            changed_anchor = any(len({value for value in anchor_ids[:, names.index(f'{side}_{part}')]
                                      if value is not None}) > 1 for part in ('ankle', 'foot'))
            continuous = (side in stationary_required_sides
                          or (answer is not None
                              and answer.get(f'{side}FootContactContinuity') == 'continuous'))
            if not np.any(active) or (continuous and (not np.all(active) or changed_anchor)):
                supported.discard(side)
    from .shoe_regions import observed_region_sides
    region_required = {side for side in ('left', 'right')
                       if answer is not None and answer.get(side+'Foot') == 'supported_dorsum'}
    if ((payload.get('sourcePoseCameraReference') or {}).get('camera') or {}).get('bilateralAssignment') == 'swapped':
        region_required = {'right' if side == 'left' else 'left' for side in region_required}
    required.update(region_required)
    for side in observed_region_sides(payload):
        supported.add(side)
        coverage[side] = {'coveredFrames': count, 'requiredFrames': count,
                          'constraint': 'rolling_material_region',
                          'geometryCalibrationRequired': True}
    unresolved = sorted(required - supported)
    # A present but invalid timeline is missing/unresolved evidence, never a
    # contradictory source. Explicit same-time disagreement is evaluated
    # separately by source_support_contact_conflicts below.
    conflict = source_support_contact_conflicts(evidence, timeline_rows)
    # A presence-only contract does not need a measurement of which endpoint
    # bears load. Keep both readings and grant neither a material anchor.
    # Contacts that disagree about presence/surface, or about a required
    # material mode, remain blocking.
    presence_only = (
        explicit_support is not None
        and not explicit_support['required']
        and not explicit_support['prohibited']
        and not explicit_support['bilateralExecution'].get('stance')
        and exercise_motion_contract.get('groundContactMode') == 'continuous'
        and (evidence.get('footPatchEvidence') or {}).get('available') is True
        and not required
    )
    ambiguous_regions = [
        item for item in conflict
        if presence_only
        and {item['visualState'], item['patchState']} == {'heel_only', 'toe_only'}
        and any(row.get('side') == item['side']
                and row.get('landmark', 'foot') == 'foot'
                and row.get('visible') is True
                and row.get('surface') == 'ground'
                and row.get('contactState') == item['visualState']
                and _same_source_time(row.get('sourceTimeSec'), item['sourceTimeSec'])
                and row.get('reviewOnly') is not True
                for row in timeline_rows)
    ]
    blocking_conflicts = [item for item in conflict if item not in ambiguous_regions]
    # Disagreement between two observation channels is inconclusive evidence,
    # not proof that the source violates an exercise requirement. This gate
    # does not own the verified, time-scoped contract needed to make that call.
    if timeline_raw_present and not timeline_rows and required:
        unresolved = sorted(set(unresolved) | set(required))
    either_foot_satisfied = bool(supported.intersection({'left', 'right'}))
    either_foot_unresolved = bool(required_any_foot) and not either_foot_satisfied
    result = _support_readiness_result(
        status='ready' if not unresolved and not blocking_conflicts and not either_foot_unresolved else 'incomplete',
        required_sides=required,
        resolved_sides=(required - set(unresolved)) if not blocking_conflicts else (),
        unresolved_sides=(unresolved if not blocking_conflicts else required),
        reason='source_support_contact_evidence_incomplete'
        if unresolved or blocking_conflicts or either_foot_unresolved else None)
    if required_any_foot:
        result['required'] = True
        result['requiredContactRequirements'] = [dict(row) for row in required_any_foot]
        if either_foot_unresolved:
            result['unresolvedContactRequirements'] = [dict(row) for row in required_any_foot]
    if conflict:
        result['evidenceDisagreements'] = conflict
    if ambiguous_regions:
        result['unresolvedGroundContactRegions'] = [
            {**item, 'sourceVideoSha256': evidence['sourceVideoSha256'],
             'materialRegionResolved': False, 'stationarityEstablished': False}
            for item in ambiguous_regions
        ]
    result['stationaryContactCoverage'] = coverage
    result['raisedFootRegionSupportSides'] = sorted(regional_foot_sides)
    return result


def _same_source_time(left, right):
    try:
        left, right = float(left), float(right)
    except (TypeError, ValueError, OverflowError):
        return False
    return np.isfinite(left) and np.isfinite(right) and abs(left - right) <= 1e-6


def source_support_contact_conflicts(evidence, timeline_rows):
    """Return explicit same-side, same-time visual/patch disagreements.

    A ``toe_only`` patch from the uncalibrated classifier confirms forefoot
    contact but does not establish heel lift. It therefore cannot contradict a
    full-sole review unless the patch has an observed heel reference.
    """
    patch = evidence.get('footPatchEvidence') or {}
    times = patch.get('sourceTimesSec')
    if not isinstance(times, list) or not times:
        return []
    patch_digest = str(patch.get('sourceVideoSha256') or '').casefold()
    evidence_digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if not patch_digest or patch_digest != evidence_digest:
        return []
    observed_digest = str(
        ((evidence.get('bodySupportObservation') or {}).get('sourceVideoSha256') or '')
    ).casefold()
    if observed_digest and observed_digest != patch_digest:
        return []
    patch_state_to_visual_state = {
        'full_sole': 'full_sole', 'toe_only': 'forefoot',
        'heel_only': 'heel_only', 'airborne': 'airborne',
    }
    from .contact_exposures import (
        _indistinguishable_forefoot_patch_at_time, _neutral_pitch_forefoot_patch_at_time,
    )
    conflicts = []
    for row in timeline_rows:
        if (not isinstance(row, dict)
                or row.get('reviewOnly') is True
                or row.get('side') not in {'left', 'right'}):
            continue
        state = row.get('contactState')
        if state not in {'full_sole', 'forefoot', 'heel_only', 'airborne'}:
            continue
        mapping = evidence.get('motionSpaceMapping') or {}
        rig_side = (('right' if row['side'] == 'left' else 'left')
                    if mapping.get('bilateralAssignment') == 'swapped' else row['side'])
        patch_side = ((patch.get('feet') or {}).get(rig_side) or {})
        patch_states = patch_side.get('states')
        if not isinstance(patch_states, list):
            continue
        for index, timestamp in enumerate(times):
            if (index >= len(patch_states)
                    or not _same_source_time(timestamp, row.get('sourceTimeSec', 0.))):
                continue
            patch_state = str(patch_states[index]).casefold()
            reviewed_as_full_sole_without_patch_heel = (
                state == 'full_sole' and patch_state == 'toe_only'
                and (patch_side.get('pitchReferenceSource') == 'heel_unobserved'
                     or _indistinguishable_forefoot_patch_at_time(
                         evidence, rig_side, timestamp)
                     or _neutral_pitch_forefoot_patch_at_time(
                         evidence, rig_side, timestamp))
            )
            disagreement = (
                patch_state in patch_state_to_visual_state
                and patch_state_to_visual_state[patch_state] != state
                and not reviewed_as_full_sole_without_patch_heel
            )
            if disagreement:
                conflicts.append({'side': row['side'], 'rigSide': rig_side,
                                  'sourceTimeSec': row.get('sourceTimeSec'),
                                  'visualState': state, 'patchState': patch_state})
    return conflicts


def _support_readiness_result(*, status, required_sides, reason=None,
                              resolved_sides=None, unresolved_sides=None,
                              evaluated=True, conflicts=None):
    required = sorted(set(required_sides))
    resolved = sorted(set(resolved_sides or ()))
    unresolved = sorted(set(unresolved_sides if unresolved_sides is not None else set(required) - set(resolved)))
    reasons = [reason] if reason else []
    result = {'status': status, 'required': bool(required), 'available': status == 'ready',
              'evaluated': evaluated, 'passed': status == 'ready',
              'requiredSides': required, 'resolvedSides': resolved,
              'unresolvedSides': unresolved, 'rejectionReasons': reasons}
    if conflicts:
        result['conflicts'] = conflicts
    return result


def reviewed_source_support_veto(evidence, source_video_path):
    """Evaluate native visual exclusions only; never supply positive contact."""
    if not isinstance(evidence, dict) or 'reviewedNegativeSupport' not in evidence:
        return None
    from .support_answers import validated_body_support_answer
    from .source_frame_clock import (
        load_verified_source_frame_clock, source_frame_clock_path_for_video,
    )

    review = evidence['reviewedNegativeSupport']
    try:
        if not isinstance(review, dict) or type(review.get('schemaVersion')) is not int or review['schemaVersion'] != 1:
            raise ValueError('unsupported negative support review')
        video = Path(source_video_path)
        clock_path = source_frame_clock_path_for_video(video)
        clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
        if (review['videoSha256'] != evidence['sourceVideoSha256']
                or review['videoSha256'] != clock['outputVideoSha256']
                or review['clockSha256'] != hashlib.sha256(clock_path.read_bytes()).hexdigest()):
            raise ValueError('review does not bind to selected cut and clock')
        frames = clock['frames']
        feet = review['feet']
        if not isinstance(feet, dict) or not feet or not feet.keys() <= {'left', 'right'}:
            raise ValueError('invalid reviewed sides')
        answer = validated_body_support_answer(evidence.get('bodySupportObservation')) or {}
        dense = (evidence.get('stationarySoleIntervalReview') or {}).get('feet') or {}
        findings = {}
        for side, rows in feet.items():
            if not isinstance(rows, list) or len(rows) != len(frames):
                raise ValueError('incomplete native review')
            for index, (row, frame) in enumerate(zip(rows, frames)):
                if (type(row['outputFrameIndex']) is not int or row['outputFrameIndex'] != index
                        or type(row['sourceFrameIndex']) is not int
                        or row['sourceFrameIndex'] != frame['sourceFrameIndex']
                        or row['heel'] not in {'clear', 'unresolved'}
                        or row['surface'] not in {'same_floor_no_local_riser', 'unresolved'}):
                    raise ValueError('invalid native visual exclusion')
            coarse = [index for index, row in enumerate(rows)
                      if row['heel'] == 'clear' and answer.get(f'{side}Foot') == 'stationary_full_sole']
            conflicts = []
            for claim in dense.get(side, {}).get('frameObservations', []):
                index = claim['outputFrameIndex']
                if type(index) is not int or not 0 <= index < len(rows):
                    raise ValueError('invalid dense claim frame')
                row = rows[index]
                if claim['sourceFrameIndex'] != row['sourceFrameIndex']:
                    raise ValueError('dense claim does not bind to reviewed exposure')
                state = claim['contactState']
                if not isinstance(state, str):
                    raise ValueError('invalid dense claim state')
                reasons = []
                if row['heel'] == 'clear' and state.startswith(('full_sole_', 'heel_only_')):
                    reasons.append('heel_visibly_clear')
                if row['surface'] == 'same_floor_no_local_riser' and state.endswith('_raised_surface'):
                    reasons.append('no_local_riser')
                if reasons:
                    conflicts.append({'frame': index, 'claim': state, 'reasons': reasons})
            findings[side] = {'coarseFullSoleConflictFrames': coarse, 'denseConflicts': conflicts}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        return {'reason': 'native_floor_review_unverified', 'bindingError': str(error)}
    if any(side['coarseFullSoleConflictFrames'] or side['denseConflicts'] for side in findings.values()):
        return {'reason': 'native_floor_review_contradicts_support', 'feet': findings}
    return None


def inferred_support_candidate_identity(payload, points, names, *, frame_positions=None):
    """Build the exact source/clock/candidate binding consumed by the verifier.

    The candidate digest intentionally covers the actual 3-D coordinates and
    their joint ordering; it is not a signature and does not establish source
    approval. Callers must still run their normal source, anatomy, timing and
    playback gates against this same candidate.
    """
    points = np.asarray(points, dtype='<f8')
    names = list(names)
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or not len(points) or not np.isfinite(points).all()
            or not all(isinstance(name, str) and name for name in names)):
        raise ValueError('candidate geometry is malformed')
    reference = payload.get('sourcePoseCameraReference') or {}
    mapping = reference.get('sourceTimelineMapping') or {}
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    clock_sha = str(mapping.get('selectedFrameClockReceiptSha256') or '').casefold()
    if (len(selected_sha) != 64 or len(clock_sha) != 64
            or mapping.get('verified') is not True):
        raise ValueError('exact selected source and frame clock are unavailable')
    if frame_positions is None:
        frame_positions = np.arange(len(points), dtype='<f8')
    positions = np.asarray(frame_positions, dtype='<f8')
    if positions.shape != (len(points),) or not np.isfinite(positions).all():
        raise ValueError('candidate frame positions are malformed')
    candidate_hash = hashlib.sha256()
    candidate_hash.update(json.dumps(names, separators=(',', ':')).encode('utf-8'))
    candidate_hash.update(positions.tobytes(order='C'))
    candidate_hash.update(points.tobytes(order='C'))
    return {
        'selectedSegmentSha256': selected_sha,
        'sourceFrameClockReceiptSha256': clock_sha,
        'candidateSha256': candidate_hash.hexdigest(),
    }


def inferred_support_source_identity(payload):
    """Return the candidate-independent identity authenticated by a source audit."""
    reference = payload.get('sourcePoseCameraReference') or {}
    mapping = reference.get('sourceTimelineMapping') or {}
    selected_sha = str(mapping.get('selectedSegmentSha256') or '').casefold()
    clock_sha = str(mapping.get('selectedFrameClockReceiptSha256') or '').casefold()
    if (mapping.get('verified') is not True or len(selected_sha) != 64
            or len(clock_sha) != 64):
        raise ValueError('exact selected source and frame clock are unavailable')
    # Bind source authority to the reviewed contract, observations and clock,
    # not to mutable fitted joint coordinates.  Video/clock alone would let
    # an audit be reused after replacing the review or exercise contract.
    source_context = {
        'mapping': mapping,
        'sourcePoseReference': payload.get('sourcePoseReference'),
        'sourceFootSupportEvidence': payload.get('sourceFootSupportEvidence'),
        'exerciseMotionContract': payload.get('exerciseMotionContract'),
        'jointNames': payload.get('jointNames'),
        'frameClock': [{key: frame.get(key) for key in
                        ('timeSec', 'sourceFrameIndex', 'sourceTimeSec', 'sourceJoints')}
                       for frame in payload.get('frames') or []],
    }
    digest = hashlib.sha256(json.dumps(
        source_context, sort_keys=True, separators=(',', ':'), allow_nan=False
    ).encode('utf-8')).hexdigest()
    return {'selectedSegmentSha256': selected_sha,
            'sourceFrameClockReceiptSha256': clock_sha,
            'sourceContextSha256': digest}


def inferred_finite_body_support_residuals(
        points, names, *, surface, activation_logits=None, activation_weights=None, torso_binding=None,
        frame_positions=None, body_axes=None):
    """Fixed-layout joint residuals for an inferred finite torso support.

    The unknown bench plane/rectangle and per-frame activations are
    caller-owned optimization variables. Explicit weights permit an optimizer
    to use bounded [0, 1] variables without a saturated logit transform;
    the caller remains responsible for requiring appropriate support coverage.
    Contact is measured on the native
    posterior torso quads, never on a caller-selected joint proxy. Rows are
    returned for every candidate frame regardless of activation; inactive
    frames still enforce whole-mesh non-penetration. `surface` contains
    `center`, unit `normal`, in-plane unit `axisU`, and positive `halfExtents`.
    Finite clipped triangles provide one whole-shell non-penetration row and
    one upper-back gap row per frame. When the patch misses the footprint,
    two additional rows guide it towards the finite rectangle.
    Subset callers must supply axes computed on the full trajectory so native
    seven-frame axis smoothing is not silently replaced by single-frame axes.
    """
    from .render_geometry import native_torso_shell_geometry

    points = np.asarray(points, dtype=float)
    names = list(names)
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3) or not len(points)
            or not np.isfinite(points).all()):
        raise ValueError('candidate torso points are malformed')
    required = {'pelvis', 'neck', 'left_hip', 'right_hip',
                'left_shoulder', 'right_shoulder'}
    if not required <= set(names):
        raise ValueError('native upper-back support joints are unavailable')
    if (activation_logits is None) == (activation_weights is None):
        raise ValueError('provide exactly one support activation representation')
    if activation_weights is not None:
        activation = np.asarray(activation_weights, dtype=float)
        if (activation.shape != (len(points),) or not np.isfinite(activation).all()
                or np.any(activation < 0.) or np.any(activation > 1.)):
            raise ValueError('support activation weights must be finite values in [0, 1]')
    else:
        logits = np.asarray(activation_logits, dtype=float)
        if logits.shape != (len(points),) or not np.isfinite(logits).all():
            raise ValueError('support activation logits must have one finite value per frame')
        activation = 1. / (1. + np.exp(-np.clip(logits, -40., 40.)))
    center = np.asarray(surface.get('center'), dtype=float)
    normal = np.asarray(surface.get('normal'), dtype=float)
    axis_u = np.asarray(surface.get('axisU'), dtype=float)
    extents = np.asarray(surface.get('halfExtents'), dtype=float)
    if (center.shape != (3,) or normal.shape != (3,) or axis_u.shape != (3,)
            or extents.shape != (2,) or not np.isfinite(
                np.r_[center, normal, axis_u, extents]).all()
            or abs(np.linalg.norm(normal)-1.) > 1e-5
            or abs(np.linalg.norm(axis_u)-1.) > 1e-5
            or abs(float(np.dot(normal, axis_u))) > 1e-5
            or np.any(extents <= .01) or np.any(extents > 2.)):
        raise ValueError('finite support surface parameters are malformed')
    if frame_positions is not None:
        positions = np.asarray(frame_positions, dtype=float)
        if positions.shape != (len(points),) or not np.isfinite(positions).all():
            raise ValueError('candidate source-frame positions are malformed')
    if body_axes is not None:
        body_axes = np.asarray(body_axes, dtype=float)
        if body_axes.shape != (len(points), 3, 3) or not np.isfinite(body_axes).all():
            raise ValueError('native body-axis context is malformed')
    # A material contact must follow the same torso surface as the trajectory
    # moves; rebuilding its binding on each probe changes the contact point.
    if torso_binding is None:
        raise ValueError('fixed source torso material binding is required')
    binding = torso_binding
    shell = native_torso_shell_geometry(points, names, binding=binding, body_axes=body_axes)
    quads = shell['upperBackQuads']
    contact_vertices = quads.reshape(len(points), -1, 3)
    axis_v = np.cross(normal, axis_u)
    polygon = np.asarray([
        center-axis_u*extents[0]-axis_v*extents[1],
        center+axis_u*extents[0]-axis_v*extents[1],
        center+axis_u*extents[0]+axis_v*extents[1],
        center-axis_u*extents[0]+axis_v*extents[1],
    ])
    from .body_surface_geometry import native_min_signed_distance, _relaxed_torso_support_rows
    starts = np.arange(quads.shape[1], dtype=np.int64) * 4
    triangles = np.vstack((
        np.column_stack((starts, starts + 1, starts + 2)),
        np.column_stack((starts, starts + 2, starts + 3))))
    offset = float(center @ normal)
    minimum = native_min_signed_distance(contact_vertices, triangles, normal, offset, polygon)
    clearance = native_min_signed_distance(
        shell['vertices'], shell['triangles'], normal, offset, polygon)
    return _relaxed_torso_support_rows(
        contact_vertices, minimum, clearance, center, normal, axis_u,
        extents[0], extents[1], activation)


class _VerifiedInferredSupportAudit:
    """In-process audit token; its producer must validate the bound evidence."""

    __slots__ = ('identity', 'contradictions', 'status', 'allowed_requirements',
                 'phase_clock', '_seal')

    def __init__(self, identity, contradictions, seal, *, allowed_requirements=(),
                 phase_clock=None):
        if seal is not _SOURCE_AUDIT_SEAL:
            raise TypeError('source audits must be produced by audit_inferred_support_source')
        self.identity = identity
        self.contradictions = contradictions
        self.status = 'verified'
        self.allowed_requirements = frozenset(allowed_requirements)
        self.phase_clock = phase_clock
        self._seal = seal


def inferred_support_fit_contract(payload, *, source_audit, requirement):
    """Bind a minimal inferred-support fit prior to an audited requirement.

    One equivalent frame is a discrete optimization prior that prevents the
    all-off solution, not an observed contact duration or a physical verdict.
    """
    if (not isinstance(source_audit, _VerifiedInferredSupportAudit)
            or source_audit._seal is not _SOURCE_AUDIT_SEAL
            or source_audit.status != 'verified'
            or source_audit.contradictions != []
            or source_audit.identity != inferred_support_source_identity(payload)
            or not isinstance(requirement, (tuple, list))
            or tuple(requirement) not in source_audit.allowed_requirements):
        raise ValueError('inferred support coverage has no matching source authority')
    phases = source_audit.phase_clock
    if not phases:
        raise ValueError('inferred support coverage has no verified movement clock')
    frame_count = len(payload.get('frames') or [])
    start, end = phases[0][1], phases[-1][3]
    if (type(start) is not int or type(end) is not int
            or not 0 <= start <= end < frame_count):
        raise ValueError('verified movement clock does not cover the fit')
    return {
        'kind': 'inferred_support_fit_contract',
        'schemaVersion': 1,
        'sourceIdentity': dict(source_audit.identity),
        'requirement': list(requirement),
        'phaseClock': [list(phase) for phase in phases],
        'cycleFrameRange': [start, end],
        'fitFrameCount': frame_count,
        'surfaceModel': 'finite_planar_patch',
        'surfaceHalfExtentBoundsMeters': {'exclusiveMinimum': .01, 'inclusiveMaximum': 2.},
        'surfaceOrientation': 'orthonormal',
        'activationBounds': [0., 1.],
        'minimumEquivalentFrames': 1.,
        'coverageProvenance': 'inferred_discrete_required_support_prior',
        'sourceApproval': False,
    }


def inferred_support_coverage_margin(
        payload, activation_weights, *, source_audit, fit_contract):
    """Necessary support-coverage inequality and its exact timing Jacobian.

    This fit constraint is neither a source contact observation nor an
    admission verdict; physical geometry and playback remain independent.
    """
    if not isinstance(fit_contract, dict):
        raise ValueError('inferred support fit contract is missing')
    expected = inferred_support_fit_contract(
        payload, source_audit=source_audit, requirement=fit_contract.get('requirement'))
    if fit_contract != expected:
        raise ValueError('inferred support fit contract does not match source authority')
    frame_count = expected['fitFrameCount']
    weights = np.asarray(activation_weights, dtype=float)
    if (weights.shape != (frame_count,) or not np.isfinite(weights).all()
            or np.any(weights < 0.) or np.any(weights > 1.)):
        raise ValueError('support activation weights must be finite values in [0, 1]')
    start, end = expected['cycleFrameRange']
    jacobian = np.zeros(frame_count, dtype=float)
    jacobian[start:end + 1] = 1.
    margin = float(np.sum(weights[start:end + 1]) - expected['minimumEquivalentFrames'])
    return margin, jacobian


def _verified_phase_fit_clock(payload, selected_phase, source_pose, clock):
    """Map source movement-phase samples to fit frames; do not infer contact."""
    if not isinstance(selected_phase, dict) or selected_phase.get('passed') is not True:
        return None
    runs = selected_phase.get('majorPhaseRuns')
    if not runs:
        return None
    coverage = selected_phase.get('phaseEvidenceCoverage') or {}
    sample_times = coverage.get('sourceSampleTimesSec')
    sample_indices = selected_phase.get('sampleFrameIndices')
    pose_frames = source_pose.get('frames') or []
    clock_frames = clock.get('frames') or []
    output_pts = (clock.get('outputPtsVerification') or {}).get('timestampsSec') or []
    tick = (clock.get('outputPtsVerification') or {}).get('timeBaseSec')
    fit_frames = payload.get('frames') or []
    if (not isinstance(runs, list) or not runs or not isinstance(sample_times, list)
            or not isinstance(sample_indices, list) or len(sample_times) != len(sample_indices)
            or len(clock_frames) != len(output_pts) or not clock_frames
            or not isinstance(tick, (int, float)) or not np.isfinite(tick) or tick <= 0):
        raise ValueError('verified phase or exposure clock is incomplete')
    pts = np.asarray(output_pts, dtype=float)
    if not np.isfinite(pts).all() or np.any(np.diff(pts) <= 0.):
        raise ValueError('verified exposure timestamps are invalid')
    pts -= pts[0]
    fit_by_source = {}
    for index, frame in enumerate(fit_frames):
        key = frame.get('sourceFrameIndex')
        if type(key) is not int or key in fit_by_source:
            raise ValueError('fit source frame identity is invalid or ambiguous')
        fit_by_source[key] = (index, frame.get('sourceTimeSec'))
    resolved = []
    for time, pose_index in zip(sample_times, sample_indices):
        if (not isinstance(time, (int, float)) or not np.isfinite(time)
                or type(pose_index) is not int or not 0 <= pose_index < len(pose_frames)
                or not isinstance(pose_frames[pose_index].get('sourceTimeSec'), (int, float))
                or abs(pose_frames[pose_index]['sourceTimeSec'] - time) > 1e-6):
            raise ValueError('phase sample does not match verified source pose')
        distance = np.abs(pts - time)
        matches = np.flatnonzero(distance <= tick + 1e-6)
        if len(matches) != 1:
            raise ValueError('phase sample is not a unique verified output exposure')
        output_index = int(matches[0])
        exposure = clock_frames[output_index]
        if exposure.get('outputFrameIndex') != output_index:
            raise ValueError('verified output exposure identity is invalid')
        fit = fit_by_source.get(exposure.get('sourceFrameIndex'))
        source_time = exposure.get('sourceTimeSec')
        if (fit is None or not isinstance(fit[1], (int, float))
                or not np.isfinite(fit[1])
                or not isinstance(source_time, (int, float)) or not np.isfinite(source_time)
                or abs(fit[1] - source_time) > 1e-6):
            raise ValueError('phase exposure is not bound to the fit source clock')
        resolved.append(fit[0])
    if any(right <= left for left, right in zip(resolved, resolved[1:])):
        raise ValueError('phase samples do not map to distinct ordered fit frames')
    mapped = []
    for run in runs:
        if not isinstance(run, dict) or run.get('phase') not in ('high', 'low'):
            raise ValueError('source movement phase is malformed')
        indices = [run.get(key) for key in ('startFrameIndex', 'extremumFrameIndex', 'endFrameIndex')]
        if (any(type(i) is not int or not 0 <= i < len(resolved) for i in indices)
                or not indices[0] <= indices[1] <= indices[2]):
            raise ValueError('source movement phase indices are invalid')
        mapped.append((run['phase'], *(resolved[i] for i in indices)))
    return tuple(mapped)


def audit_inferred_support_source(
        payload, points, names, *, exercise_motion_contract,
        source_foot_support_evidence, source_pose, selected_video_path,
        frame_positions=None):
    """Verify source provenance and return an in-process-only audit authority.

    This deliberately permits *unknown* source contact when the approved
    contract permits inference, but rejects a visible no-contact review.
    """
    from .source_metrics import body_support_contract_evidence_status
    from .discovery_contract import exercise_motion_contract_prompt_sha256
    from .source_pose_metrics import load_verified_source_pose_reference
    from .body_surface_evidence import verify_body_surface_contact_evidence
    from .source_frame_clock import load_verified_source_frame_clock

    # Candidate coordinates are accepted only to validate the input shape and
    # caller's frame mapping. They do not authenticate source-review receipts:
    # optimizers must be free to move the candidate while this token remains
    # tied to the immutable selected source and clock.
    inferred_support_candidate_identity(payload, points, names, frame_positions=frame_positions)
    identity = inferred_support_source_identity(payload)
    reference = payload['sourcePoseCameraReference']
    mapping = reference['sourceTimelineMapping']
    video_path = Path(selected_video_path).expanduser().resolve()
    if not video_path.is_file():
        raise ValueError('selected source video is unavailable')
    if hashlib.sha256(video_path.read_bytes()).hexdigest() != identity['selectedSegmentSha256']:
        raise ValueError('selected source video digest mismatch')
    receipt_path = Path(mapping['selectedFrameClockReceiptPath']).expanduser().resolve()
    if hashlib.sha256(receipt_path.read_bytes()).hexdigest() != identity['sourceFrameClockReceiptSha256']:
        raise ValueError('source frame clock receipt digest mismatch')
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    # Clock receipts bind to their original outputVideoPath. The selected
    # segment may be a relocated byte-identical copy; verify its digest above.
    clock = load_verified_source_frame_clock(
        receipt_path, expected_video_path=Path(receipt['outputVideoPath']))
    if str(clock.get('outputVideoSha256') or '').casefold() != identity['selectedSegmentSha256']:
        raise ValueError('source frame clock video digest mismatch')
    pose_path = Path(mapping['sourcePoseReferencePath']).expanduser().resolve()
    pose_digest = hashlib.sha256(pose_path.read_bytes()).hexdigest()
    if mapping.get('sourcePoseReferenceSha256') != pose_digest:
        raise ValueError('source pose mapping digest mismatch')
    verified_pose = load_verified_source_pose_reference(pose_path, video_path)
    if (not isinstance(verified_pose, dict)
            or source_pose != payload.get('sourcePoseReference')
            or source_pose != verified_pose):
        raise ValueError('source pose reference is unavailable or mismatched')
    selection_path = Path(mapping['selectionReceiptPath']).expanduser().resolve()
    if hashlib.sha256(selection_path.read_bytes()).hexdigest() != mapping.get('selectionReceiptSha256'):
        raise ValueError('source selection receipt digest mismatch')
    selection = json.loads(selection_path.read_text(encoding='utf-8'))
    selected_contract = selection.get('exerciseMotionContract')
    if not isinstance(exercise_motion_contract, dict) or not (
            exercise_motion_contract.get('bodySupportRequirements') or {}).get('required'):
        raise ValueError('approved required body-support contract is unavailable')
    if (not isinstance(selected_contract, dict)
            or exercise_motion_contract != payload.get('exerciseMotionContract')
            or exercise_motion_contract_prompt_sha256(exercise_motion_contract)
            != exercise_motion_contract_prompt_sha256(selected_contract)):
        raise ValueError('exercise body-support contract binding mismatch')
    definition = ((selected_contract.get('motionContext') or {}).get('exerciseDefinition') or {})
    if (definition.get('review') or {}).get('status') != 'approved':
        raise ValueError('exercise body-support contract is not approved')
    selected_evidence = ((selection.get('exactSourcePhaseValidation') or {})
                         .get('sourceFootSupportEvidence') or {})
    if (not isinstance(source_foot_support_evidence, dict)
            or source_foot_support_evidence != payload.get('sourceFootSupportEvidence')
            or any(source_foot_support_evidence.get(key) != selected_evidence.get(key)
                   for key in ('sourceVideoSha256', 'contacts', 'supportContacts',
                               'footPatchEvidence', 'sourceMaterialStationarityEvidence',
                               'sourceRegionMaterialStationarityEvidence',
                               'stationarySoleIntervalReview',
                               'bodySurfaceContactEvidence', 'bodySupportObservation'))):
        raise ValueError('source support evidence binding mismatch')
    status = body_support_contract_evidence_status(
        selected_contract, selected_evidence,
        source_pose=verified_pose, selected_video_path=video_path)
    if status.get('status') != 'insufficient_evidence':
        raise ValueError('source support status is not the expected unresolved inference case')
    required = exercise_motion_contract['bodySupportRequirements']['required']
    surfaces = {(item.get('region'), item.get('surface'))
                for item in required if isinstance(item, dict)}
    if not surfaces:
        raise ValueError('required body-support region/surface is missing')
    pending = status.get('pendingInferenceRequirements') or []
    if not pending or any(item.get('observedStates') != ['unknown'] for item in pending):
        raise ValueError('unresolved support lacks source-bound unknown evidence')
    pending_ids = {contact_id for item in pending for contact_id in item.get('reviewContactIds', [])}
    reviews = ((selected_evidence.get('bodySurfaceContactEvidence') or {})
               .get('reviews') or [])
    contradictions = []
    verified_ids = set()
    for review in reviews:
        record = review.get('record') if isinstance(review, dict) else None
        if not isinstance(record, dict) or review.get('contactId') not in pending_ids:
            continue
        verified = verify_body_surface_contact_evidence(
            _body_surface_verification_input(record), video_path, verified_pose,
            review_receipt_path=review.get('receiptPath'),
            review_receipt_sha256=review.get('receiptSha256'),
            source_pose_reference_path=pose_path,
            source_pose_reference_sha256=pose_digest)
        verified_ids.add(review['contactId'])
        for observation in verified.get('samples') or []:
            state = observation.get('contactState')
            if observation.get('visible') is True and state in {'no_contact', 'no-contact'}:
                region = (record.get('bodyRegion') or {}).get('name')
                surface = observation.get('surfaceId')
                if (region, surface) in surfaces:
                    contradictions.append({'surfaceId': surface, 'activeFrameIndices':
                                           [observation.get('outputFrameIndex')]})
    if contradictions:
        raise ValueError('visible source review contradicts required inferred contact')
    if not pending_ids or verified_ids != pending_ids:
        raise ValueError('required source review receipt is unavailable')
    allowed = {(item['requirement'].get('region'), item['requirement'].get('side'),
                item['requirement'].get('surface')) for item in pending}
    if not allowed or any(not all(isinstance(part, str) and part for part in row)
                          for row in allowed):
        raise ValueError('inferred support requirement binding is malformed')
    selected_phase = selection.get('exactSourcePhaseValidation')
    if (isinstance(selected_phase, dict) and selected_phase.get('passed') is True
            and selected_phase.get('majorPhaseRuns')
            and (selected_phase.get('sourceVideoSha256') != identity['selectedSegmentSha256']
                 or selected_phase.get('sourcePoseReferenceSha256') != pose_digest)):
        raise ValueError('movement phase source or pose identity mismatch')
    phase_clock = _verified_phase_fit_clock(payload, selected_phase, verified_pose, clock)
    return _VerifiedInferredSupportAudit(
        identity, contradictions, _SOURCE_AUDIT_SEAL, allowed_requirements=allowed,
        phase_clock=phase_clock)


def _inferred_surface_sample_indices(indices, payload, sample_count, frame_positions):
    """Map inferred keyframe activity onto the caller's playback clock."""
    source_count = len(payload.get('frames') or []) or sample_count
    if (not isinstance(indices, list) or not indices
            or any(type(index) is not int or index < 0 or index >= source_count
                   for index in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError('inferred contact frame binding is invalid')
    positions = (np.arange(sample_count, dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (sample_count,) or not np.isfinite(positions).all():
        raise ValueError('inferred contact playback clock is invalid')
    cyclic = bool((payload.get('loop') or {}).get('enabled'))
    upper = source_count if cyclic else source_count - 1
    if np.any(positions < 0.) or np.any(positions >= upper if cyclic else positions > upper):
        raise ValueError('inferred contact playback clock is outside the fit')
    first = np.floor(positions).astype(int)
    nearest = np.rint(positions).astype(int)
    exact = np.isclose(positions, nearest, atol=1e-9, rtol=0.)
    first[exact] = nearest[exact] % source_count if cyclic else nearest[exact]
    last = (first + 1) % source_count if cyclic else np.minimum(first + 1, source_count - 1)
    active = np.zeros(source_count, dtype=bool)
    active[indices] = True
    rows = np.flatnonzero(active[first] & (exact | active[last]))
    if not len(rows):
        raise ValueError('inferred contact has no playback samples')
    return rows.tolist()


def verify_inferred_support_geometry(
        payload, points, names, hypothesis, *, candidate_identity,
        source_audit, frame_positions=None, tolerance_meters=TOLERANCE_METERS):
    """Numerically test an authorized inferred finite support surface.

    Schema v1 ``hypothesis`` fields:
      ``kind='inferred_support_geometry_hypothesis'``,
      ``schemaVersion=1``, ``status='authorized_inference'``,
      ``identity`` (the mapping returned by
      :func:`inferred_support_candidate_identity`),
      ``surfaces=[{surfaceId, bodyRegion:{name, side}, sourceSurface,
      normal, planeOffsetMeters, polygonMeters,
      contactPoints:[{jointName, activeFrameIndices}]}]``.

    ``source_audit`` must be the independently verified audit for the selected
    source and candidate, with matching ``identity`` and a ``contradictions``
    list. Each contradiction names ``surfaceId`` and ``activeFrameIndices``.
    This function only returns a geometry result; it never changes source
    evidence, contact labels, or approval flags.
    """
    result = {
        'schemaVersion': 1,
        'kind': 'inferred_support_geometry_verification',
        'sourceApproval': False,
        'geometryApproval': False,
        'passed': False,
        'rejectionReasons': [],
    }

    def reject(reason):
        result['rejectionReasons'].append(reason)

    try:
        points = np.asarray(points, dtype=float)
        names = list(names)
        if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
                or not len(points) or not np.isfinite(points).all()):
            raise ValueError('candidate geometry is malformed')
        if not isinstance(candidate_identity, dict):
            raise ValueError('candidate identity is missing')
        actual_identity = inferred_support_candidate_identity(
            payload, points, names, frame_positions=frame_positions)
        if candidate_identity != actual_identity:
            raise ValueError('candidate/source/clock identity mismatch')
        if (not isinstance(hypothesis, dict)
                or hypothesis.get('schemaVersion') != 1
                or hypothesis.get('kind') != 'inferred_support_geometry_hypothesis'
                or hypothesis.get('status') != 'authorized_inference'):
            raise ValueError('inferred geometry hypothesis is missing or unauthorized')
        if hypothesis.get('identity') != actual_identity:
            raise ValueError('inferred geometry hypothesis identity mismatch')
        if (not isinstance(source_audit, _VerifiedInferredSupportAudit)
                or source_audit._seal is not _SOURCE_AUDIT_SEAL
                or source_audit.status != 'verified'
                or source_audit.identity != inferred_support_source_identity(payload)):
            raise ValueError('source contradiction audit is missing or mismatched')
        if not isinstance(source_audit.contradictions, list):
            raise ValueError('source contradiction inventory is malformed')
        tolerance = float(tolerance_meters)
        if not np.isfinite(tolerance) or tolerance <= 0 or tolerance > .02:
            raise ValueError('support geometry tolerance is invalid')
        surfaces = hypothesis.get('surfaces')
        if not isinstance(surfaces, list) or not surfaces:
            raise ValueError('inferred support surfaces are missing')
        if len({surface.get('surfaceId') for surface in surfaces
                if isinstance(surface, dict)}) != len(surfaces):
            raise ValueError('inferred support surface identity is missing or duplicated')

        measured = []
        matched_requirements = set()
        for surface in surfaces:
            if not isinstance(surface, dict):
                raise ValueError('inferred support surface is malformed')
            surface_id = surface.get('surfaceId')
            region = surface.get('bodyRegion') or {}
            requirement = (region.get('name'), region.get('side'), surface.get('sourceSurface'))
            if requirement not in source_audit.allowed_requirements:
                raise ValueError('inferred surface is not bound to a pending support requirement')
            matched_requirements.add(requirement)
            normal = np.asarray(surface.get('normal'), dtype=float)
            offset = float(surface.get('planeOffsetMeters'))
            polygon = np.asarray(surface.get('polygonMeters'), dtype=float)
            contacts = surface.get('contactPoints')
            if (not isinstance(surface_id, str) or not surface_id
                    or normal.shape != (3,) or not np.isfinite(normal).all()
                    or abs(float(np.linalg.norm(normal)) - 1.) > 1e-4
                    or not np.isfinite(offset)
                    or polygon.ndim != 2 or polygon.shape[0] < 3 or polygon.shape[1] != 3
                    or not np.isfinite(polygon).all()
                    or not isinstance(contacts, list) or not contacts):
                raise ValueError('inferred support surface geometry is malformed')
            if np.max(np.abs(polygon @ normal - offset)) > tolerance:
                raise ValueError('support polygon is not on its declared plane')
            origin = polygon[0]
            basis_u = polygon[1] - origin
            basis_length = float(np.linalg.norm(basis_u))
            if basis_length <= 1e-8:
                raise ValueError('support polygon is degenerate')
            basis_u /= basis_length
            basis_v = np.cross(normal, basis_u)
            basis_v_length = float(np.linalg.norm(basis_v))
            if basis_v_length <= 1e-8:
                raise ValueError('support polygon is degenerate')
            basis_v /= basis_v_length
            polygon_2d = np.column_stack(((polygon-origin) @ basis_u,
                                          (polygon-origin) @ basis_v))
            if abs(_polygon_signed_area(polygon_2d)) <= 1e-8:
                raise ValueError('support polygon has no finite area')

            def inside_polygon(point_2d):
                x, y = point_2d
                inside = False
                j = len(polygon_2d) - 1
                for i in range(len(polygon_2d)):
                    xi, yi = polygon_2d[i]
                    xj, yj = polygon_2d[j]
                    if ((yi > y) != (yj > y)
                            and x < (xj-xi) * (y-yi) / (yj-yi) + xi):
                        inside = not inside
                    j = i
                return inside

            active_by_surface = set()
            max_gap, max_penetration = 0., 0.
            if 'activationWeights' in surface:
                # Fitted weights must serialize the exact discrete timing the
                # geometry checker will inspect; a diffuse relaxed solution
                # must not silently become an observed contact episode.
                weights = np.asarray(surface['activationWeights'], dtype=float)
                if (weights.shape != (len(payload.get('frames') or []),)
                        or not np.isfinite(weights).all()
                        or np.any((weights != 0.) & (weights != 1.))):
                    raise ValueError('serialized inferred support timing must be binary')
                declared = set()
                for contact in contacts:
                    if not isinstance(contact, dict) or not isinstance(
                            contact.get('activeFrameIndices'), list):
                        raise ValueError('inferred contact binding is malformed')
                    declared.update(contact['activeFrameIndices'])
                if declared != set(np.flatnonzero(weights).tolist()):
                    raise ValueError('serialized support timing and contact frames differ')
                fit_contract = inferred_support_fit_contract(
                    payload, source_audit=source_audit, requirement=requirement)
                coverage, _ = inferred_support_coverage_margin(
                    payload, weights, source_audit=source_audit, fit_contract=fit_contract)
                if coverage < 0.:
                    raise ValueError('serialized inferred support coverage is insufficient')
            for contact in contacts:
                if (not isinstance(contact, dict)
                        or contact.get('jointName') not in names
                        or not isinstance(contact.get('activeFrameIndices'), list)
                        or not contact['activeFrameIndices']):
                    raise ValueError('inferred contact binding is malformed')
                joint_index = names.index(contact['jointName'])
                indices = _inferred_surface_sample_indices(
                    contact['activeFrameIndices'], payload, len(points), frame_positions)
                active_by_surface.update(indices)
                for frame_index in indices:
                    # Torso support is a native material-surface claim.  A
                    # caller-selected joint is only a timing carrier here; its
                    # position cannot prove that the rendered back touches.
                    if region.get('name') == 'upper_back':
                        continue
                    point = points[frame_index, joint_index]
                    signed_distance = float(point @ normal - offset)
                    max_gap = max(max_gap, max(signed_distance, 0.))
                    max_penetration = max(max_penetration, max(-signed_distance, 0.))
                    projection = point - signed_distance * normal
                    projected_2d = np.array([(projection-origin) @ basis_u,
                                             (projection-origin) @ basis_v])
                    if abs(signed_distance) > tolerance:
                        reject(f'contact_plane_residual:{surface_id}:{frame_index}')
                    if not inside_polygon(projected_2d):
                        reject(f'contact_outside_finite_surface:{surface_id}:{frame_index}')
            native_torso = None
            if region.get('name') == 'upper_back':
                # The exact native checker owns finite-surface contact and
                # whole-torso clearance; its timing is still inferred and is
                # not an observed-contact or movement-acceptance receipt.
                from .body_surface_geometry import check_native_torso_surface_contact_clearance
                from .render_geometry import native_torso_material_binding

                if len(polygon) != 4:
                    raise ValueError('native inferred support requires a rectangular surface')
                low, high = polygon_2d.min(axis=0), polygon_2d.max(axis=0)
                corners = np.asarray([[low[0], low[1]], [low[0], high[1]],
                                      [high[0], low[1]], [high[0], high[1]]])
                if (np.any(high - low <= 1e-8)
                        or any(np.min(np.linalg.norm(polygon_2d - corner, axis=1)) > 1e-6
                               for corner in corners)):
                    raise ValueError('native inferred support polygon is not a rectangle')
                source_frames = payload.get('frames') or []
                try:
                    source_points = np.asarray([
                        [frame['sourceJoints'][name] for name in names]
                        for frame in source_frames], dtype=float)
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError('source torso material binding is unavailable') from error
                if (source_points.ndim != 3 or source_points.shape[1:] != (len(names), 3)
                        or not len(source_points) or not np.isfinite(source_points).all()):
                    raise ValueError('source torso material binding is unavailable')
                center_2d = (low + high) / 2.
                native_surface = {
                    'center': (origin + center_2d[0] * basis_u
                               + center_2d[1] * basis_v).tolist(),
                    'normal': normal.tolist(), 'axisU': basis_u.tolist(),
                    'halfExtents': ((high - low) / 2.).tolist(),
                }
                native_torso = check_native_torso_surface_contact_clearance(
                    points, names, native_surface, sorted(active_by_surface),
                    torso_binding=native_torso_material_binding(source_points, names),
                    tolerance_meters=min(tolerance, .002))
                result['timingApproval'] = False
                if not native_torso['passed']:
                    reject(f'native_torso_surface_failed:{surface_id}')
            for contradiction in source_audit.contradictions:
                if (not isinstance(contradiction, dict)
                        or not isinstance(contradiction.get('activeFrameIndices'), list)):
                    raise ValueError('source contradiction record is malformed')
                positions = (np.arange(len(points), dtype=float) if frame_positions is None
                             else np.asarray(frame_positions, dtype=float))
                active_source_positions = {positions[index] for index in active_by_surface}
                if (contradiction.get('surfaceId') == surface_id
                        and active_source_positions.intersection(
                            contradiction['activeFrameIndices'])):
                    reject(f'source_contradicts_inferred_contact:{surface_id}')
            if native_torso is not None:
                clearances = [row['minimumTorsoClearance'] for row in native_torso['frames']
                              if row['minimumTorsoClearance'] is not None]
                minimum_clearance = min(clearances) if clearances else None
            else:
                clearance_names = surface.get('clearanceJointNames')
                if (not isinstance(clearance_names, list) or not clearance_names
                        or any(name not in names for name in clearance_names)):
                    raise ValueError('support non-penetration bindings are missing or invalid')
                clearance = points[:, [names.index(name) for name in clearance_names]]
                signed_clearance = np.einsum('fji,i->fj', clearance, normal) - offset
                minimum_clearance = float(np.min(signed_clearance))
                if minimum_clearance < -tolerance:
                    reject(f'non_contact_geometry_penetrates_surface:{surface_id}')
            measured.append({
                'surfaceId': surface_id,
                'contactFrameCount': len(active_by_surface),
                'maximumGapMeters': max_gap,
                'maximumPenetrationMeters': max_penetration,
                'minimumClearanceMeters': minimum_clearance,
                **({'nativeTorsoSurface': native_torso,
                    'timingProvenance': 'inferred_not_source_approved'}
                   if native_torso is not None else {}),
            })
        if matched_requirements != source_audit.allowed_requirements:
            raise ValueError('inferred support requirements are incomplete')
        if not hypothesis.get('surfaces'):
            reject('inferred_support_surfaces_missing')
        result['surfaces'] = measured
        result['candidateIdentity'] = actual_identity
        result['toleranceMeters'] = tolerance
        result['passed'] = not result['rejectionReasons']
        # A geometric pass is deliberately not a source or overall acceptance.
        result['geometryApproval'] = result['passed']
        return result
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        reject(str(error))
        return result


def validate_inferred_body_support_playback(payload, originals, points, names, cursors):
    """Verify a candidate-bound inferred surface on stored and playback poses.

    The source audit is reconstructed from the retained receipts, never from a
    serialized approval flag. Dense identity is derived only after the stored
    candidate identity and geometry have independently passed.
    """
    hypothesis = payload.get('inferredBodySupportGeometry')
    if hypothesis is None:
        return {'applicable': False, 'passed': True}
    result = {'applicable': True, 'passed': False, 'sourceApproval': False}
    try:
        surfaces = hypothesis.get('surfaces') if isinstance(hypothesis, dict) else None
        if (not isinstance(surfaces, list) or not surfaces
                or any(not isinstance(surface, dict) or 'activationWeights' not in surface
                       for surface in surfaces)):
            raise ValueError('serialized inferred support timing is required')
        mapping = (payload.get('sourcePoseCameraReference') or {}).get('sourceTimelineMapping') or {}
        audit = audit_inferred_support_source(
            payload, originals, names,
            exercise_motion_contract=payload.get('exerciseMotionContract'),
            source_foot_support_evidence=payload.get('sourceFootSupportEvidence'),
            source_pose=payload.get('sourcePoseReference'),
            selected_video_path=mapping.get('selectedSegmentPath'))
        identity = inferred_support_candidate_identity(payload, originals, names)
        stored = verify_inferred_support_geometry(
            payload, originals, names, hypothesis, candidate_identity=identity,
            source_audit=audit)
        result['stored'] = stored
        if not stored['passed']:
            return result
        dense_identity = inferred_support_candidate_identity(
            payload, points, names, frame_positions=cursors)
        dense_hypothesis = deepcopy(hypothesis)
        dense_hypothesis['identity'] = dense_identity
        dense = verify_inferred_support_geometry(
            payload, points, names, dense_hypothesis, candidate_identity=dense_identity,
            source_audit=audit, frame_positions=cursors)
        result['densePlayback'] = dense
        result['passed'] = dense['passed'] is True
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError) as error:
        result['error'] = str(error)
    return result


def _polygon_signed_area(points_2d):
    x, y = points_2d[:, 0], points_2d[:, 1]
    return .5 * float(np.sum(x * np.roll(y, -1) - y * np.roll(x, -1)))


def _unresolved_continuous_full_sole_claims(evidence):
    """An entirely unknown same-cut patch does not corroborate a coarse sole claim."""
    from .support_answers import validated_body_support_answer

    observation = evidence.get('bodySupportObservation') or {}
    patch = evidence.get('footPatchEvidence') or {}
    digest = evidence.get('sourceVideoSha256')
    if (not digest or observation.get('sourceVideoSha256') != digest
            or patch.get('sourceVideoSha256') != digest):
        return []
    answer = validated_body_support_answer(observation) or {}
    return [
        side for side in ('left', 'right')
        if answer.get(f'{side}Foot') == 'stationary_full_sole'
        and answer.get(f'{side}FootSurface') == 'ground'
        and answer.get(f'{side}FootContactContinuity') == 'continuous'
        and (states := (patch.get('feet', {}).get(side) or {}).get('states'))
        and isinstance(states, list)
        and len(states) == patch.get('sourceFrameCount')
        and all(state == 'unknown' for state in states)
    ]


def pre_reconstruction_source_support_readiness(
        source_evidence, *, source_frames=None, ground_contact_mode=None,
        source_pose=None, source_video_path=None, exercise_motion_contract=None):
    """Join contact points and required ground authority before reconstruction."""
    evidence = source_evidence if isinstance(source_evidence, dict) else {}
    veto = reviewed_source_support_veto(evidence, source_video_path)
    if veto is not None:
        return {
            **_support_readiness_result(
                status='incomplete', required_sides=(), reason=veto['reason']),
            'reviewedNegativeSupportVeto': veto,
        }
    from .sole_transition import conflicts as sole_transition_conflicts
    disputed = sole_transition_conflicts(evidence)
    if disputed:
        return _support_readiness_result(
            status='incomplete', required_sides={item['side'] for item in disputed},
            reason='source_contact_transition_unresolved', conflicts=disputed)
    payload = {'sourceFootSupportEvidence': evidence, 'groundContactMode': ground_contact_mode}
    if exercise_motion_contract is not None:
        payload['exerciseMotionContract'] = exercise_motion_contract
    if source_frames is not None:
        payload['frames'] = [{'sourceTimeSec': frame.get('sourceTimeSec')} for frame in source_frames]
    readiness = support_contact_readiness(
        payload, source_pose=source_pose, source_video_path=source_video_path,
        require_geometry=False, exercise_motion_contract=exercise_motion_contract)
    from .source_observability import source_foot_endpoint_readiness
    endpoints = source_foot_endpoint_readiness(evidence)
    if not endpoints['passed']:
        return {**readiness, 'status': 'incomplete', 'available': False, 'passed': False,
                'sourceEndpointEvidence': endpoints,
                'rejectionReasons': [*readiness.get('rejectionReasons', []),
                                     'physical_endpoint_visibility_unresolved']}
    if readiness['passed'] and ground_contact_mode == 'continuous':
        unresolved_claims = _unresolved_continuous_full_sole_claims(evidence)
        if unresolved_claims:
            # Continuity alone does not require either side to stay planted.
            # Do not let a count from other rows certify a separate explicit
            # continuous full-sole claim whose entire patch remains unknown.
            return {**readiness, 'status': 'incomplete', 'available': False, 'passed': False,
                    'unresolvedContinuousFullSoleClaimSides': unresolved_claims,
                    'rejectionReasons': ['continuous_full_sole_claim_unverified']}
    if readiness['passed'] and ground_contact_mode in {'continuous', 'intermittent'}:
        from .body_support_observation import materialize_stationary_sole_support
        from .fit_projection import source_support_authority
        authority = source_support_authority(
            payload, materialize_stationary_sole_support(payload), {})
        if authority.get('reason') in {
            'stationary_contact_evidence_unavailable',
            'toe_only_without_scene_registration',
        }:
            readiness = {**readiness, 'status': 'incomplete', 'available': False,
                         'passed': False, 'rejectionReasons': [authority['reason']]}
        elif authority.get('required') and authority.get('observedSupportContactCount'):
            # Observed support exists; regional evidence never creates anchors.
            # Camera/side-mapping and anchored-fit validation need the actual
            # reconstruction, so they stay deferred exactly as they are for
            # observed ground support.
            readiness = {
                **readiness,
                'observedSupportContactCount': authority['observedSupportContactCount'],
                'observedNonGroundSupportContactCount': authority.get(
                    'observedNonGroundSupportContactCount', 0),
                'requiredSourceSupportValidationDeferred': True,
            }
    return readiness


def _native_fullsole_coverage(evidence, side, frame_count, frame_positions=None):
    """Return frames covered by a validated native full-sole plane episode."""
    tracks = evidence.get('_nativeFootMaterialTracks')
    track = tracks.get(side) if isinstance(tracks, dict) and tracks.get('version') == 2 else None
    if not isinstance(track, dict):
        return np.zeros(frame_count, dtype=bool)
    try:
        from .contact_tracks import _validated_native_side_track
        active, _, _, _ = _validated_native_side_track(track, len(track['active']), side)
        positions = (np.arange(frame_count, dtype=float) if frame_positions is None
                     else np.asarray(frame_positions, dtype=float))
        if positions.shape != (frame_count,) or not np.isfinite(positions).all():
            raise ValueError('native full-sole coverage clock is invalid')
        coverage = np.zeros(frame_count, dtype=bool)
        for episode in track['episodes']:
            if (episode.get('regionRole') == 'full_sole'
                    and np.asarray(episode.get('surfaceNormal'), dtype=float).shape == (3,)
                    and np.isfinite(float(episode.get('planeOffsetMeters')))):
                in_episode = ((positions >= episode['startFrame'] - 1e-9)
                              & (positions <= episode['endFrame'] + 1e-9))
                if (int(episode['startFrame']) == 0
                        and int(episode['endFrame']) == len(active) - 1
                        and active[0] and active[-1]):
                    in_episode |= (positions >= len(active) - 1 - 1e-9) & (positions < len(active))
                coverage |= in_episode
        return coverage & np.asarray([
            0 <= value < len(active) and active[int(np.clip(np.floor(value), 0, len(active)-1))]
            for value in positions], dtype=bool)
    except (KeyError, TypeError, ValueError, IndexError, OverflowError):
        return np.zeros(frame_count, dtype=bool)


def _missing_material_sole_pitch_sides(evidence, names=None, frame_count=None,
                                       frame_positions=None, full_sole_active=None):
    """Require legacy pitch only where no validated native fullsole plane is bound."""
    pitches = (evidence.get('materialFootRestPitchRadians')
               or evidence.get('footRestPitchRadians') or {})
    if full_sole_active is None and names is not None and frame_count is not None:
        full_sole_active = full_sole_contact_masks(
            evidence, names, frame_count, frame_positions=frame_positions)
    missing = []
    for contact in evidence.get('soleContacts', []):
        joints = contact.get('joints') or []
        if len(joints) != 3:
            continue
        side = str(joints[1]).split('_', 1)[0]
        try:
            pitch = float(pitches[side])
        except (KeyError, TypeError, ValueError, OverflowError):
            pitch_missing = True
        else:
            pitch_missing = not np.isfinite(pitch)
        if pitch_missing:
            if (names is not None and full_sole_active is not None
                    and len(joints) == 3 and joints[1] in names and joints[2] in names):
                sole_active = (full_sole_active[:, names.index(joints[1])] &
                               full_sole_active[:, names.index(joints[2])])
                native_active = _native_fullsole_coverage(
                    evidence, side, len(sole_active), frame_positions)
                if not np.any(sole_active & ~native_active):
                    continue
            missing.append(side)
            continue
    return sorted(set(missing))


def chain_support_plane(chain, evidence):
    """Use observed anchors instead of letting a free endpoint lower clearance."""
    normal = np.asarray(chain['normal'], dtype=float)
    normal /= np.linalg.norm(normal)
    for group in evidence.get('coplanarGroups', []):
        group_normal = np.asarray(group['normal'], dtype=float)
        group_normal /= np.linalg.norm(group_normal)
        if (set(chain['endpoints']).intersection(group['joints'])
                and len(set(group['joints'])-set(chain['joints'])-set(chain['endpoints'])) > 0
                and abs(np.dot(normal, group_normal)) > 1.-1e-6):
            return group
    return None


def _body_surface_contact_columns(record):
    mode = record.get('contactMode')
    if mode == 'rolling':
        return 1
    points = len((record.get('patchBinding') or {}).get('points') or [])
    if points <= 0:
        return 1
    polygon_columns = 1 if (record.get('surfaceEstimate') or {}).get('polygonWorld') else 0
    # Every stationary/sliding contact also owns one whole-material
    # nonpenetration row, independent of the binding's patch point.
    return points * ((3 if mode == 'stationary' else 1) + polygon_columns) + 1


def _surface_polygon_outside_distances(points, polygon, normal):
    """Distance of 3D points outside a finite planar polygon, in meters."""
    points = np.asarray(points, dtype=float)
    polygon = np.asarray(polygon, dtype=float)
    normal = np.asarray(normal, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 3 or polygon.ndim != 2
            or polygon.shape[1] != 3 or len(polygon) < 3
            or not np.isfinite(points).all() or not np.isfinite(polygon).all()
            or normal.shape != (3,) or not np.isfinite(normal).all()):
        raise ValueError('body_surface_contact_polygon_unsupported')
    axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
    tangent_one = np.cross(normal, axis)
    tangent_one /= max(np.linalg.norm(tangent_one), 1e-12)
    tangent_two = np.cross(normal, tangent_one)
    projected_polygon = np.stack((polygon @ tangent_one, polygon @ tangent_two), axis=1)
    projected_points = np.stack((points @ tangent_one, points @ tangent_two), axis=1)
    edges = np.roll(projected_polygon, -1, axis=0) - projected_polygon
    lengths_squared = np.einsum('ij,ij->i', edges, edges)
    if np.any(lengths_squared <= 1e-16):
        raise ValueError('body_surface_contact_polygon_unsupported')
    relative = projected_points[:, None, :] - projected_polygon[None, :, :]
    fractions = np.clip(np.einsum('pvi,vi->pv', relative, edges) / lengths_squared, 0., 1.)
    nearest = projected_polygon[None, :, :] + fractions[:, :, None] * edges[None, :, :]
    edge_distances = np.linalg.norm(projected_points[:, None, :] - nearest, axis=2)
    outside_distance = np.min(edge_distances, axis=1)
    inside = np.zeros(len(projected_points), dtype=bool)
    x, y = projected_points.T
    for index, start in enumerate(projected_polygon):
        end = projected_polygon[(index + 1) % len(projected_polygon)]
        crosses = ((start[1] > y) != (end[1] > y)) & (
            x < (end[0] - start[0]) * (y - start[1]) /
            (end[1] - start[1] + np.finfo(float).tiny) + start[0])
        inside ^= crosses
    return np.where(inside, 0., outside_distance)


def _body_surface_contact_frame_map(record, count, frame_positions=None):
    positions = (np.arange(count, dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (count,) or not np.isfinite(positions).all():
        return None, 'body_surface_contact_fit_clock_invalid'
    rows = [row for row in (record.get('sourceEvidence') or {}).get('observations') or []
            if row.get('contactState') == 'direct_contact' and row.get('visible') is True]
    if not rows:
        return None, 'body_surface_contact_has_no_direct_samples'
    active = np.zeros(count, dtype=bool)
    for row in rows:
        source_index = row.get('sourcePoseFrameIndex')
        if isinstance(source_index, bool) or not isinstance(source_index, int):
            return None, 'body_surface_contact_source_frame_index_invalid'
        matches = np.flatnonzero(np.abs(positions - source_index) <= 1e-6)
        # Contacts outside this selected fit window are not missing evidence;
        # a repeated source key may map to multiple playback rows. Fractional
        # positions never match and therefore never inherit a nearby contact.
        active[matches] = True
    return active, None


def _body_surface_penetration(primitive, normal, offset, polygon):
    """Whole-native penetration below a support; positive gap is allowed."""
    from .body_surface_geometry import native_min_signed_distance
    minimum_distance = native_min_signed_distance(
        primitive['vertices'], primitive['triangles'], normal, offset, polygon)
    return np.where(
        np.isfinite(minimum_distance), np.minimum(minimum_distance, 0.), 0.)


def _body_surface_contact_residuals(points, names, evidence, *, frame_positions=None):
    """Material-patch surface residuals on directly observed source samples only."""
    records = evidence.get('bodySurfaceContacts') or []
    count = len(points)
    if not records and not evidence.get('_bodySurfaceContactErrors'):
        return np.empty((count, 0)), []
    columns = []
    declared_errors = list(evidence.get('_bodySurfaceContactErrors') or [])
    errors = list(declared_errors)
    if frame_positions is None:
        selected_mapping = evidence.get('_fitFrameStateIndices')
        if isinstance(selected_mapping, list) and len(selected_mapping) == count:
            frame_positions = selected_mapping
    meshes = None
    for record in records:
        mode = record.get('contactMode')
        width = _body_surface_contact_columns(record)
        active, mapping_error = _body_surface_contact_frame_map(
            record, count, frame_positions)
        if active is None:
            errors.append(mapping_error or 'body_surface_contact_mapping_unresolved')
            columns.append(np.full((count, width), 2. * TOLERANCE_METERS))
            continue
        try:
            if meshes is None:
                from .body_surface_geometry import body_surface_primitive_meshes
                binding = {}
                native_foot_geometry = evidence.get('nativeFootGeometry')
                if native_foot_geometry is not None:
                    binding['nativeFootGeometry'] = native_foot_geometry
                meshes = body_surface_primitive_meshes(
                    points, names, binding=binding)
            from .body_surface_geometry import evaluate_contact_patch
            patch_points = evaluate_contact_patch(meshes, record['patchBinding'])
            estimate = record['surfaceEstimate']
            normal = np.asarray(estimate['normal'], dtype=float)
            offset = float(estimate['offsetMeters'])
            primitive = meshes[record['patchBinding']['primitiveId']]
            if mode == 'rolling':
                polygon_world = estimate.get('polygonWorld')
                if polygon_world is not None:
                    # A finite support footprint confines the admissible
                    # contact to material over the bench. Clipping each native
                    # triangle to the polygon ignores legitimate overhang past
                    # the edge, and an active frame whose material misses the
                    # footprint yields +inf (a hard, non-finite failure).
                    from .body_surface_geometry import native_min_signed_distance
                    minimum_distance = native_min_signed_distance(
                        primitive['vertices'], primitive['triangles'],
                        normal, offset, np.asarray(polygon_world, dtype=float))
                else:
                    vertex_distances = np.einsum(
                        'fvc,c->fv', primitive['vertices'], normal) - offset
                    # Signed minimum over the complete bound mesh gives both the
                    # contact gap (>0) and deepest penetration (<0), while
                    # allowing the supporting material point to migrate during
                    # rolling.
                    minimum_distance = np.min(vertex_distances, axis=1)
                residual = np.where(active[:, None], minimum_distance[:, None], 0.)
            elif mode == 'sliding':
                penetration = _body_surface_penetration(
                    primitive, normal, offset, estimate.get('polygonWorld'))
                signed_distance = np.einsum('fpc,c->fp', patch_points, normal) - offset
                residual_parts = [signed_distance]
                if estimate.get('polygonWorld'):
                    outside = _surface_polygon_outside_distances(
                        patch_points.reshape(-1, 3), estimate['polygonWorld'], normal
                    ).reshape(count, -1)
                    residual_parts.append(outside)
                residual = np.concatenate(
                    residual_parts + [penetration[:, None]], axis=1)
                residual = np.where(active[:, None], residual, 0.)
            elif mode == 'stationary':
                penetration = _body_surface_penetration(
                    primitive, normal, offset, estimate.get('polygonWorld'))
                signed_distance = np.einsum('fpc,c->fp', patch_points, normal) - offset
                active_rows = np.flatnonzero(active)
                reference = patch_points[active_rows[0]]
                axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
                tangent_one = np.cross(normal, axis)
                tangent_one /= max(np.linalg.norm(tangent_one), 1e-12)
                tangent_two = np.cross(normal, tangent_one)
                displacement = patch_points - reference[None, :, :]
                tangent_one_delta = np.einsum('fpc,c->fp', displacement, tangent_one)
                tangent_two_delta = np.einsum('fpc,c->fp', displacement, tangent_two)
                residual_parts = [signed_distance, tangent_one_delta, tangent_two_delta]
                if estimate.get('polygonWorld'):
                    outside = _surface_polygon_outside_distances(
                        patch_points.reshape(-1, 3), estimate['polygonWorld'], normal
                    ).reshape(count, -1)
                    residual_parts.append(outside)
                residual = np.concatenate([
                    np.stack(residual_parts, axis=-1).reshape(count, -1),
                    penetration[:, None],
                ], axis=1)
                residual = np.where(active[:, None], residual, 0.)
            else:
                raise ValueError('body_surface_contact_mode_unsupported')
            if residual.shape != (count, width) or not np.isfinite(residual).all():
                raise ValueError('body_surface_contact_residual_shape_invalid')
            columns.append(residual)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            errors.append(f"body_surface_contact_{record.get('contactId')}_geometry_unavailable:{exc}")
            columns.append(np.full((count, width), 2. * TOLERANCE_METERS))
    if declared_errors:
        columns.append(np.full((count, len(declared_errors)), 2. * TOLERANCE_METERS))
    return np.concatenate(columns, axis=1) if columns else np.empty((count, 0)), errors


def _body_surface_contact_validation(points, names, evidence, *, frame_positions=None):
    residuals, errors = _body_surface_contact_residuals(
        points, names, evidence, frame_positions=frame_positions)
    if not evidence.get('bodySurfaceContacts') and not evidence.get('_bodySurfaceContactErrors'):
        return {'required': False, 'passed': True}
    maximum = float(np.max(np.abs(residuals), initial=0.))
    reasons = ['body_surface_contact_evidence_unresolved'] if errors else []
    if maximum > TOLERANCE_METERS:
        reasons.append('body_surface_contact_geometry_mismatch')
    return {'required': True, 'passed': not reasons,
            'maximumSurfaceErrorMeters': maximum,
            'toleranceMeters': TOLERANCE_METERS,
            'rejectionReasons': reasons, 'evidenceErrors': errors}


def _native_foot_material_contact_residuals(points, names, evidence, *, frame_positions=None,
                                           side_axes_override=None):
    """Evaluate bound native shoe points without fabricating body-surface source rows."""
    declared_errors = list(evidence.get('_nativeFootMaterialErrors') or [])
    tracks = evidence.get('_nativeFootMaterialTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        if declared_errors:
            return np.full((len(points), len(declared_errors)), 2. * TOLERANCE_METERS), declared_errors
        return np.empty((len(points), 0)), []
    from .native_foot_geometry import validated_native_foot_geometry
    from .shoe_geometry import foot_scale_from_pose, shoe_vertices
    from .shoe_regions import shoe_triangles
    native = validated_native_foot_geometry(evidence.get('nativeFootGeometry'))
    if native is None:
        errors = declared_errors or ['native_foot_material_geometry_unavailable']
        return np.full((len(points), len(errors)), 2. * TOLERANCE_METERS), errors
    positions = (np.arange(len(points), dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (len(points),) or not np.isfinite(positions).all():
        return np.full((len(points), 1), 2. * TOLERANCE_METERS), [
            'native_foot_material_fit_clock_invalid']
    if '_nativeFootScale' in evidence:
        scale = float(evidence['_nativeFootScale'])
    else:
        scale = float(foot_scale_from_pose(points[0], names))
    if not np.isfinite(scale) or scale <= 0.:
        return np.full((len(points), 1), 2. * TOLERANCE_METERS), [
            'native_foot_material_foot_scale_invalid']
    triangles = shoe_triangles()
    errors, columns = list(declared_errors), []
    axes_at_positions = {}
    if declared_errors:
        columns.append(np.full((len(points), len(declared_errors)), 2. * TOLERANCE_METERS))
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        try:
            ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
            directions = np.asarray(track['directions'], dtype=float)
            override = (side_axes_override or {}).get(side)
            side_axes = np.asarray(track['sideAxes'] if override is None else override,
                                   dtype=float)
            if (directions.shape != (len(tracks[side]['active']), 3)
                    or side_axes.ndim != 2 or side_axes.shape[1] != 3
                    or not np.isfinite(side_axes).all()
                    or (override is None and side_axes.shape != directions.shape)
                    or (override is not None and len(side_axes) != len(points))):
                raise ValueError('native material track basis is malformed')
            count = len(directions)
            if len(points) != count and np.max(positions, initial=0.) >= count:
                raise ValueError('native material track frame map is unavailable')
        except (KeyError, ValueError, IndexError) as exc:
            errors.append(f'native_foot_material_{side}_track_unavailable:{exc}')
            columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
            continue
        if override is None:
            first = np.clip(np.floor(positions).astype(int), 0, count - 1)
            last = np.clip(first + 1, 0, count - 1)
            alpha = (positions - np.floor(positions))[:, None]
            axis_rows = side_axes[first] * (1. - alpha) + side_axes[last] * alpha
        else:
            axis_rows = side_axes
        axes_at_positions[side] = axis_rows
        from .contact_sampling import (
            _native_episode_by_frame, _native_lowest_admissible_sole_points,
            is_native_rolling_interval_episode, native_rolling_interval_continues,
        )
        episode_by_frame = _native_episode_by_frame(track)
        for episode in track.get('episodes') or []:
            try:
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
                plane_offset = float(episode['planeOffsetMeters'])
                triangle_index = int(episode['triangleIndex'])
                bary = np.asarray(episode['barycentric'], dtype=float)
                if (normal.shape != (3,) or abs(np.linalg.norm(normal) - 1.) > 1e-6
                        or not 0 <= triangle_index < len(triangles) or bary.shape != (3,)
                        or not np.isfinite(bary).all() or np.any(bary < 0.)
                        or not np.isclose(bary.sum(), 1., atol=1e-6, rtol=0.)):
                    raise ValueError('native material binding is malformed')
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                errors.append(f'native_foot_material_{side}_binding_unavailable:{exc}')
                columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
                continue
            rolling = is_native_rolling_interval_episode(episode)
            if rolling:
                next_episode = episode_by_frame.get(int(episode['endFrame']) + 1)
                if native_rolling_interval_continues(episode, next_episode):
                    # Fractional samples belong to this rolling interval until
                    # the next qualified key; the next key owns itself.
                    active = ((positions >= int(episode['startFrame']) - 1e-9)
                              & (positions < int(next_episode['startFrame']) - 1e-9))
                else:
                    active = ((positions >= int(episode['startFrame']) - 1e-9)
                              & (positions <= int(episode['endFrame']) + 1e-9))
            else:
                active = (positions >= int(episode['startFrame']) - 1e-9) & (
                    positions <= int(episode['endFrame']) + 1e-9)
                track_active = track.get('active')
                if (int(episode['startFrame']) == 0 and int(episode['endFrame']) == count - 1
                        and isinstance(track_active, (list, tuple, np.ndarray))
                        and len(track_active) == count
                        and bool(track_active[0]) and bool(track_active[-1])):
                    active |= (positions >= count - 1 - 1e-9) & (positions < count)
            ankle, foot = points[:, ankle_i], points[:, foot_i]
            vector = foot - ankle
            lengths = np.linalg.norm(vector, axis=1)
            if np.any(lengths <= 1e-9):
                errors.append(f'native_foot_material_{side}_zero_bone')
                columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
                continue
            forward = vector / lengths[:, None]
            lateral = axis_rows - forward * np.sum(axis_rows * forward, axis=1, keepdims=True)
            lateral_length = np.linalg.norm(lateral, axis=1)
            if np.any(lateral_length <= 1e-9):
                errors.append(f'native_foot_material_{side}_side_axis_collinear')
                columns.append(np.full((len(points), 1), 2. * TOLERANCE_METERS))
                continue
            lateral /= lateral_length[:, None]
            shoes = shoe_vertices(
                ankle, foot, lateral, None, scale,
                native_geometry=native['sides'][side])
            if rolling:
                # Evaluate the moving lowest admissible sole point only at the
                # samples this interval owns; the fixed barycentric point stays
                # as the episode's own stored identity. Reuse the shoe vertices
                # already built for this side instead of rebuilding one shoe per
                # active sample, while keeping the same region clipping,
                # triangle/corner order and first-tie selection.
                lowest = np.zeros((len(points), 3), dtype=float)
                active_indices = np.flatnonzero(active)
                if active_indices.size:
                    role = str(episode.get('regionRole') or 'full_sole')
                    lowest[active_indices], _ = _native_lowest_admissible_sole_points(
                        ankle[active_indices], foot[active_indices],
                        lateral[active_indices],
                        np.broadcast_to(normal, (active_indices.size, 3)),
                        [role] * active_indices.size,
                        native['sides'][side], scale,
                        mesh=shoes[active_indices])
                contact_error = np.where(
                    active[:, None], (lowest @ normal - plane_offset)[:, None], 0.)
            else:
                from .body_surface_geometry import evaluate_contact_patch
                primitive_id = episode['primitiveId']
                material = evaluate_contact_patch(
                    {primitive_id: {'vertices': shoes, 'triangles': triangles}},
                    {'primitiveId': primitive_id,
                     'points': [{'triangleIndex': triangle_index,
                                 'barycentric': bary.tolist()}]})[:, 0]
                if episode.get('mode') == 'verticalOnly':
                    contact_error = (material @ normal - plane_offset)[:, None]
                else:
                    target = np.asarray(episode['targetWorld'], dtype=float)
                    contact_error = material - target
            penetration = np.minimum(np.min(shoes @ normal - plane_offset, axis=1), 0.)[:, None]
            residual_parts = [contact_error, penetration]
            if episode.get('regionRole') == 'full_sole':
                # The native rendered shoe uses three 8-vertex rings. Vertices
                # 5/6 in each ring are the heel, midfoot, and forefoot sole edge
                # samples; constrain those actual mesh points to the observed
                # plane so a fixed barycentric anchor cannot hide a lifted heel.
                # A rolling interval must not flatten its changing sole, but the
                # column shape is kept stable with an inactive zero block.
                if rolling:
                    residual_parts.append(np.zeros(
                        (len(points), len(_NATIVE_SHOE_SOLE_RING_VERTICES))))
                else:
                    sole_vertices = shoes[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
                    residual_parts.append(
                        np.einsum('fvc,c->fv', sole_vertices, normal) - plane_offset)
            residual = np.concatenate(residual_parts, axis=1)
            columns.append(np.where(active[:, None], residual, 0.))
    if evidence.get('_nativeFootMirrorRequired') is True and all(
            f'{side}_{joint}' in names for side in ('left', 'right')
            for joint in ('hip', 'ankle', 'foot')):
        try:
            hip_axis = (points[:, names.index('right_hip')]
                        - points[:, names.index('left_hip')])
            # Canonical stance reflection is a vertical sagittal plane. Hip
            # height asymmetry must not tilt that plane and reflect foot
            # material through the ground; the world-up direction is shared.
            hip_axis[:, 1] = 0.
            hip_length = np.linalg.norm(hip_axis, axis=1, keepdims=True)
            if np.any(hip_length <= 1e-9):
                raise ValueError('bilateral hip reflection axis is degenerate')
            hip_axis /= hip_length
            left_forward = points[:, names.index('left_foot')] - points[:, names.index('left_ankle')]
            right_forward = points[:, names.index('right_foot')] - points[:, names.index('right_ankle')]
            left_forward /= np.maximum(np.linalg.norm(left_forward, axis=1, keepdims=True), 1e-9)
            right_forward /= np.maximum(np.linalg.norm(right_forward, axis=1, keepdims=True), 1e-9)
            left_axis = np.asarray((side_axes_override or {}).get(
                'left', tracks['left']['sideAxes']), dtype=float)
            right_axis = np.asarray((side_axes_override or {}).get(
                'right', tracks['right']['sideAxes']), dtype=float)
            left_axis -= left_forward * np.sum(left_axis * left_forward, axis=1, keepdims=True)
            right_axis -= right_forward * np.sum(right_axis * right_forward, axis=1, keepdims=True)
            left_axis /= np.maximum(np.linalg.norm(left_axis, axis=1, keepdims=True), 1e-9)
            right_axis /= np.maximum(np.linalg.norm(right_axis, axis=1, keepdims=True), 1e-9)
            reflected_forward = right_forward - 2. * hip_axis * np.sum(
                right_forward * hip_axis, axis=1, keepdims=True)
            reflected_axis = right_axis - 2. * hip_axis * np.sum(
                right_axis * hip_axis, axis=1, keepdims=True)
            # The side axis is cross(forward, up), an axial vector under
            # reflection; unlike forward it picks up the determinant sign.
            left_ankle = points[:, names.index('left_ankle')]
            right_ankle = points[:, names.index('right_ankle')]
            left_mesh = shoe_vertices(
                left_ankle, points[:, names.index('left_foot')], left_axis,
                None, scale, native_geometry=native['sides']['left'])
            right_mesh = shoe_vertices(
                right_ankle, points[:, names.index('right_foot')], right_axis,
                None, scale, native_geometry=native['sides']['right'])
            left_relative, right_relative = (left_mesh - left_ankle[:, None, :],
                                             right_mesh - right_ankle[:, None, :])
            forward_reach = np.maximum(
                np.max(np.abs(np.sum(left_relative * left_forward[:, None, :], axis=2)), axis=1),
                np.max(np.abs(np.sum(right_relative * right_forward[:, None, :], axis=2)), axis=1))
            lateral_reach = np.maximum(
                np.max(np.abs(np.sum(left_relative * left_axis[:, None, :], axis=2)), axis=1),
                np.max(np.abs(np.sum(right_relative * right_axis[:, None, :], axis=2)), axis=1))
            # Convert orientation-vector disagreement into the displacement it
            # creates at the actual rendered shoe's longitudinal and lateral
            # extents. These residuals are therefore meters, like the geometry
            # tolerance, rather than unitless direction deltas.
            columns.append(np.concatenate((
                (left_forward - reflected_forward) * forward_reach[:, None],
                (left_axis + reflected_axis) * lateral_reach[:, None]), axis=1))
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            errors.append(f'native_foot_material_bilateral_orientation_unavailable:{exc}')
            columns.append(np.full((len(points), 6), 2. * TOLERANCE_METERS))
    fit_constraints = evidence.get('_nativeFullsoleFitConstraints')
    if isinstance(fit_constraints, dict):
        first = np.clip(np.floor(positions).astype(int), 0, count - 1)
        last = np.clip(np.ceil(positions).astype(int), 0, count - 1)
        alpha = (positions - np.floor(positions))[:, None]
        for side, values in (fit_constraints.get('orientationTargets') or {}).items():
            try:
                active = np.asarray(values['active'], dtype=bool)
                target_axes = np.asarray(values['sideAxes'], dtype=float)
                current_axes = np.asarray(axes_at_positions[side], dtype=float)
                if (active.shape != (len(tracks[side]['active']),)
                        or target_axes.shape != (len(active), 3)
                        or current_axes.shape != (len(points), 3)
                        or len(points) != len(active)):
                    raise ValueError('native full-sole fit orientation binding is malformed')
                rows = active[first] & active[last]
                target = target_axes[first] * (1. - alpha) + target_axes[last] * alpha
                # A stationary full-sole material episode fixes its carried
                # lateral axis as well as its anchor and plane. Keep this fit
                # target separate from source observations and source pins.
                columns.append(np.where(rows[:, None], scale * (current_axes - target), 0.))
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                errors.append(f'native_foot_material_{side}_fit_orientation_unavailable:{exc}')
                columns.append(np.full((len(points), 3), 2. * TOLERANCE_METERS))
    if not columns:
        return np.empty((len(points), 0)), errors
    return np.concatenate(columns, axis=1), errors


def geometry_errors(points, names, evidence, *, frame_positions=None, bounded=False,
                    native_side_axes=None):
    """Plane equality and one-sided chain clearance in observed contact time."""
    errors = []
    active, _ = support_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    full_sole_active = full_sole_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    missing_pitch_sides = set(_missing_material_sole_pitch_sides(
        evidence, names, len(points), frame_positions, full_sole_active))
    native_fullsole = {
        side: _native_fullsole_coverage(evidence, side, len(points), frame_positions)
        for side in ('left', 'right')}
    for contact in evidence.get('soleContacts', []):
        _, ankle, toe = (points[:, names.index(n)] for n in contact['joints'])
        side = str(contact['joints'][1]).split('_', 1)[0]
        sole_active = (full_sole_active[:, names.index(contact['joints'][1])] &
                       full_sole_active[:, names.index(contact['joints'][2])])
        native_active = native_fullsole.get(side, np.zeros(len(points), dtype=bool))
        legacy_active = sole_active & ~native_active
        if side in missing_pitch_sides:
            # Keep optimizer residuals finite while making absent geometry
            # authority impossible to satisfy where the legacy proxy remains
            # authoritative. A toe-only episode cannot replace heel geometry.
            errors.append(np.where(legacy_active, 2. * TOLERANCE_METERS, 0.)[:, None])
            continue
        normal = np.asarray(contact['normal'], dtype=float)
        normal /= np.linalg.norm(normal)
        pitches = evidence.get('materialFootRestPitchRadians') or evidence.get('footRestPitchRadians') or {}
        try:
            rest_pitch = float(pitches.get(side, 0.))
        except (AttributeError, TypeError, ValueError, OverflowError):
            rest_pitch = 0.
        error = _material_sole_plane_error(ankle, toe, normal, rest_pitch)
        errors.append(np.where(legacy_active, error, 0.)[:, None])
    for group in evidence.get('coplanarGroups', []):
        indices = [names.index(n) for n in group['joints']]
        normal = np.asarray(group['normal'], dtype=float)
        normal /= np.linalg.norm(normal)
        heights = points[:, indices] @ normal
        group_active = np.logical_and.reduce([active[:, index] for index in indices])
        errors.append(np.where(group_active[:, None], heights[:, 1:] - heights[:, :1], 0.))
        if 'planeOffsetMeters' in group:
            errors.append(np.where(group_active[:, None],
                                   heights[:, :1]-float(group['planeOffsetMeters']), 0.))
    for chain in evidence.get('nonPenetrationChains', []):
        normal = np.asarray(chain['normal'], dtype=float)
        normal /= np.linalg.norm(normal)
        plane = chain_support_plane(chain, evidence)
        if plane is not None:
            # Endpoints are also subject to the observed support: otherwise a
            # lowered neck can redefine a sloping chord that legitimizes sag.
            anchor_index = names.index(plane['joints'][0])
            anchor = points[:, anchor_index]
            chain_active = active[:, anchor_index]
            for name in dict.fromkeys(chain['joints']+chain['endpoints']):
                error = np.minimum((points[:, names.index(name)]-anchor) @ normal, 0.)
                errors.append(np.where(chain_active, error, 0.)[:, None])
            continue
        start, end = (points[:, names.index(n)] for n in chain['endpoints'])
        chain_active = active[:, names.index(chain['endpoints'][0])] & active[:, names.index(chain['endpoints'][1])]
        direction = end - start
        denominator = np.maximum(np.sum(direction * direction, axis=-1), 1e-12)
        for name in chain['joints']:
            point = points[:, names.index(name)]
            ratio = np.clip(np.sum((point-start)*direction, axis=-1)/denominator, 0., 1.)
            chord = start + ratio[:, None]*direction
            error = np.minimum(np.sum((point-chord)*normal, axis=-1), 0.)
            errors.append(np.where(chain_active, error, 0.)[:, None])
    for joint in evidence.get('_floorMaterialContacts', []):
        region = _floor_material_region(points, names, evidence, joint, frame_positions)
        minimum = region[:, :, 1].min(axis=1)-evidence['_renderFloorY']
        if bounded:
            minimum = np.minimum(minimum, 0.) + np.maximum(minimum - TOLERANCE_METERS, 0.)
        errors.append(np.where(active[:, names.index(joint)], minimum, np.minimum(minimum, 0.))[:, None])
    body_surface_errors, _ = _body_surface_contact_residuals(
        points, names, evidence, frame_positions=frame_positions)
    if body_surface_errors.shape[1]:
        errors.append(body_surface_errors)
    native_errors, _ = _native_foot_material_contact_residuals(
        points, names, evidence, frame_positions=frame_positions,
        side_axes_override=native_side_axes)
    if native_errors.shape[1]:
        errors.append(native_errors)
    return np.concatenate(errors, axis=1) if errors else np.empty((len(points), 0))


def candidate_material_evidence(points, names, evidence):
    """Predict the same material frames native playback builds from stored joints."""
    if not evidence.get('_floorMaterialContacts'):
        return evidence
    from .render_geometry import material_body_axes, material_leg_sides
    frames = [{'joints': dict(zip(names, row.tolist()))} for row in points]
    return {**evidence, '_materialReferencePoints': points,
            '_materialBodyAxes': material_body_axes(points, names),
            '_materialLegSides': material_leg_sides(frames, loopable=bool(evidence.get('_materialLoopable')))}


def _floor_material_region(points, names, evidence, joint, positions):
    from .render_geometry import knee_support_region
    side = joint.split('_')[0]
    tracks = evidence.get('_materialLegSides') or []
    # A one-pose calibration uses the representative source material frame;
    # trajectory/dense callers supply their actual source frame positions.
    positions = (np.full(len(points),evidence['_materialCalibrationPosition'])
                 if positions is None and '_materialCalibrationPosition' in evidence else
                 np.linspace(0, max(0,len(tracks)-1),len(points))
                 if positions is None else np.asarray(positions))
    key = side+'_knee->'+side+'_ankle'
    axes = np.asarray([row.get(key, [1.,0.,0.]) for row in tracks])
    first = np.floor(positions).astype(int)
    first = np.clip(first, 0, len(axes)-1)
    last = ((first+1) % len(axes) if evidence.get('_materialLoopable') else
            np.minimum(first+1,len(axes)-1))
    alpha = (positions-np.floor(positions))[:,None]
    sampled = axes[first]*(1-alpha)+axes[last]*alpha
    body = evidence.get('_materialBodyAxes')
    # The native renderer holds its stabilized body axes at playbackIndex;
    # only limb-side tracks interpolate toward playbackNextIndex.
    body_sampled = None if body is None else body[first].copy()
    reference = evidence.get('_materialReferencePoints')
    if reference is not None and not evidence.get('_materialFinalValidation'):
        source = np.stack([np.column_stack([
            np.interp(positions,np.arange(len(reference)),reference[:,joint_index,i])
            for i in range(3)]) for joint_index in range(len(names))],axis=1)
        def frame(values):
            unit = lambda a: a / np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-12)
            lateral = unit(values[:,names.index('right_hip')]-values[:,names.index('left_hip')])
            up = values[:,names.index('neck')]-values[:,names.index('pelvis')]
            up = unit(up-lateral*np.sum(up*lateral,axis=1)[:,None])
            return np.stack([lateral,up,unit(np.cross(lateral,up))],axis=1)
        source_frame, candidate_frame = frame(source), frame(points)
        if body_sampled is not None:
            local = np.einsum('fai,fbi->fab',body_sampled,source_frame)
            body_sampled = np.einsum('fab,fbi->fai',local,candidate_frame)
        from .render_geometry import transport_sides
        unit = lambda a: a / np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-12)
        a,b = names.index(side+'_knee'),names.index(side+'_ankle')
        sampled = transport_sides(sampled,unit(source[:,b]-source[:,a]),
                                  unit(points[:,b]-points[:,a]),candidate_frame[:,0])
    return knee_support_region(points,names,joint,
        lengths=evidence['_materialSegmentLengths'][side],side_axes=sampled,body_axes=body_sampled)


def full_sole_contact_masks(evidence, names, count, *, frame_positions=None):
    """Identify only timed full-sole frames for shoe-plane constraints."""
    from .contact_exposures import contact_frame_bounds, is_stationary_contact
    from .support_contacts import motion_support_contacts

    support = evidence if isinstance(evidence, dict) else {}
    masks = np.zeros((count, len(names)), dtype=bool)
    contacts = motion_support_contacts(support)
    timed_names = _timed_support_joint_names(support)
    for contact in contacts:
        if (contact.get('contactState') != 'full_sole'
                or contact.get('verticalOnly') is True
                or not is_stationary_contact(contact)):
            continue
        try:
            positions = (np.arange(count, dtype=float) if frame_positions is None
                         else np.asarray(frame_positions, dtype=float))
            source_count = (count if frame_positions is None
                            else _support_source_frame_count(support, count, positions))
            active = _mapped_contact_mask(contact, positions, source_count)
        except (TypeError, ValueError):
            continue
        if not np.any(active):
            continue
        name = str(contact.get('jointName') or '')
        joints = [name]
        if name.endswith(('_ankle', '_foot')):
            side = name.split('_', 1)[0]
            joints = [f'{side}_ankle', f'{side}_foot']
        for joint in joints:
            if joint in names:
                masks[active, names.index(joint)] = True
    # Legacy sole geometry has whole-clip scope only for sides with no
    # authoritative contact clock. One side's clock must not erase the other's
    # direct evidence or make an unknown timed state look full-sole.
    for contact in support.get('soleContacts') or []:
        joints = contact.get('joints', [])[1:]
        if not joints:
            continue
        if any(joint in timed_names for joint in joints):
            continue
        for joint in joints:
            if joint in names:
                masks[:, names.index(joint)] = True
    return masks


def _stationary_geometry_contact_masks(
    evidence, names, active, anchor_ids, frame_times, frame_positions=None,
):
    """Add derived ankle stationarity only when a pinned toe has timed full-sole support.

    The resulting mask is used only for physical geometry validation. It does
    not add XYZ pins or change the source contact anchor mask.
    """
    stationary = np.asarray(active, dtype=bool).copy()
    identities = np.asarray(anchor_ids, dtype=object).copy()
    source_count = len(frame_times) if frame_times is not None else 0
    if source_count <= 0:
        return stationary, identities
    from .contact_constraints import fit_frame_full_sole_masks
    full_sole_by_side = fit_frame_full_sole_masks(
        evidence, frame_times, source_count)
    if frame_positions is None:
        if len(stationary) != source_count:
            return stationary, identities
        positions = np.arange(source_count, dtype=float)
    else:
        positions = np.asarray(frame_positions, dtype=float)
        if positions.shape != (len(stationary),) or not np.isfinite(positions).all():
            return stationary, identities
        if (evidence.get('_materialLoopable') is True and source_count > 0):
            positions = np.mod(positions, source_count)
        else:
            positions = np.clip(positions, 0., max(0, source_count - 1))
    first = np.floor(positions).astype(int)
    last = np.ceil(positions).astype(int)
    if evidence.get('_materialLoopable') is True:
        last %= source_count
    else:
        last = np.clip(last, 0, source_count - 1)
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        full_sole = np.asarray(full_sole_by_side.get(side), dtype=bool)
        if full_sole.shape != (source_count,):
            continue
        toe = names.index(toe_name)
        ankle = names.index(ankle_name)
        physical_sole = full_sole[first] & full_sole[last]
        derived = physical_sole & stationary[:, toe] & ~stationary[:, ankle]
        stationary[derived, ankle] = True
        identities[derived, ankle] = identities[derived, toe]
    return stationary, identities


def _material_sole_plane_error(ankle, toe, normal, rest_pitch):
    """Signed heel-to-forefoot height using the renderer's calibrated shoe pitch."""
    from .shoe_geometry import SHOE_LENGTH_RATIO

    ankle = np.asarray(ankle, dtype=float)
    toe = np.asarray(toe, dtype=float)
    normal = np.asarray(normal, dtype=float)
    normal = normal / max(np.linalg.norm(normal), 1e-12)
    vector = toe - ankle
    length = np.linalg.norm(vector, axis=-1)
    forward = vector / np.maximum(length[..., None], 1e-12)
    up = normal - np.sum(normal * forward, axis=-1, keepdims=True) * forward
    up_length = np.linalg.norm(up, axis=-1)
    up = up / np.maximum(up_length[..., None], 1e-12)
    material_forward = (forward * np.cos(rest_pitch)
                        - up * np.sin(rest_pitch))
    # When the ankle-to-toe bone is nearly parallel to the plane normal,
    # sagittal pitch is undefined; retain a strong finite error rather than
    # manufacturing a flat sole orientation from an unstable axis.
    signed_height = -SHOE_LENGTH_RATIO * length * np.sum(material_forward * normal, axis=-1)
    return np.where(up_length > 1e-8, signed_height, SHOE_LENGTH_RATIO * length)


def validate_support_geometry(payload, points=None, names=None, *, frame_positions=None,
                              evidence_override=None, native_side_axes=None,
                              dense_margins_out=None, _inferred_proof=None):
    from .material_region_support import native_region_geometry
    material = native_region_geometry(payload, points=points, cursors=frame_positions,
                                      dense_margins_out=dense_margins_out)
    skeletal = _validate_skeletal_support_geometry(
        payload, points, names, frame_positions=frame_positions,
        evidence_override=evidence_override, native_side_axes=native_side_axes,
        _inferred_proof=_inferred_proof)
    if not material['required']:
        return skeletal
    return {**skeletal, 'required': True,
            'passed': bool(skeletal['passed'] and material['passed']),
            'materialRegionGeometry': material,
            'rejectionReasons': list(skeletal.get('rejectionReasons', [])) + material['rejectionReasons']}


def validate_final_support_geometry(payload):
    """Recheck unresolved body support with the native candidate-bound proof."""
    observed = validate_support_geometry(payload)
    if (observed.get('passed') is True
            or payload.get('inferredBodySupportGeometry') is None
            or observed.get('evidenceErrors') != ['body_surface_contact_source_review_unresolved']):
        return observed

    from .rig_sampling import _native_sampling_rig, sample_rig

    try:
        names = payload['jointNames']
        originals = np.asarray([[frame['joints'][name] for name in names]
                                for frame in payload['frames']], dtype=float)
        cyclic = bool((payload.get('loop') or {}).get('enabled'))
        count = len(originals)
        cursors = np.arange((count if cyclic else count - 1) * 4 + (not cyclic)) / 4.
        points = sample_rig(_native_sampling_rig(payload), cursors, wrap=cyclic)
        proof, _ = _inferred_playback_proof(payload, originals, points, names, cursors)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError):
        return observed
    if proof is None:
        return observed
    return validate_support_geometry(payload, _inferred_proof=proof)


def _validate_skeletal_support_geometry(payload, points=None, names=None, *, frame_positions=None,
                                        evidence_override=None, native_side_axes=None,
                                        _inferred_proof=None):
    from .body_support_observation import materialize_stationary_sole_support
    materialized = materialize_stationary_sole_support(payload)
    evidence = {
        **support_evidence(payload, materialized=materialized),
        **(evidence_override if isinstance(evidence_override, dict) else {}),
        '_materialFinalValidation': True,
    }
    names = names or payload.get('jointNames', [])
    body_surface = {'required': False, 'passed': True}
    if evidence.get('bodySurfaceContacts') or evidence.get('_bodySurfaceContactErrors'):
        if points is None:
            try:
                points = np.array([[frame['joints'][name] for name in names]
                                   for frame in payload['frames']], dtype=float)
            except (KeyError, TypeError, ValueError):
                return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                        'rejectionReasons': ['body_surface_contact_geometry_unavailable']}
        points = np.asarray(points, dtype=float)
        if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
                or not np.isfinite(points).all()):
            return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                    'rejectionReasons': ['body_surface_contact_geometry_unavailable']}
        body_surface = _body_surface_contact_validation(
            points, names, evidence, frame_positions=frame_positions)
        if not body_surface['passed']:
            reasons = set(body_surface.get('rejectionReasons') or ())
            errors = body_surface.get('evidenceErrors') or []
            if (errors == ['body_surface_contact_source_review_unresolved']
                    and reasons <= {'body_surface_contact_evidence_unresolved',
                                    'body_surface_contact_geometry_mismatch'}
                    and _inferred_proof_matches(payload, _inferred_proof)):
                body_surface = {'required': True, 'passed': True,
                                'provenance': 'candidate_bound_inferred_surface',
                                'sourceApproval': False,
                                'observedSurfaceEvidence': body_surface}
                # The inferred proof resolves only the missing surface. Keep
                # separately observed skeletal support under its own status.
                observed_support = materialized.get('bodySupport') or {}
                override_status = (evidence_override or {}).get('status')
                if (observed_support.get('status') == 'confirmed'
                        and override_status in (None, 'confirmed')):
                    evidence['status'] = 'confirmed'
                evidence['_bodySurfaceGenericRequired'] = False
                evidence.pop('_bodySurfaceContactErrors', None)
                evidence.pop('_bodySurfaceGeometryPending', None)
            else:
                return {**body_surface, 'policyVersion': POLICY_VERSION}
    readiness = support_contact_readiness(payload, evidence=materialized,
                                          _inferred_proof=_inferred_proof)
    if not readiness['passed']:
        return {**readiness, 'policyVersion': POLICY_VERSION}
    if evidence.get('_bodySurfaceOnlyRequired'):
        return {**body_surface, 'policyVersion': POLICY_VERSION,
                'sourceContactReadiness': readiness}
    if not evidence.get('required'):
        if body_surface.get('required'):
            return {**body_surface, 'policyVersion': POLICY_VERSION}
        return {'required': False, 'passed': True, 'policyVersion': POLICY_VERSION,
                'sourceContactReadiness': readiness}
    if evidence.get('status') != 'confirmed':
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['supported_body_evidence_unresolved']}
    if not evidence_is_complete(evidence, names) or (points is None and not payload.get('frames')):
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['supported_body_evidence_unresolved']}
    if points is None:
        try:
            points = np.array([[f['joints'][n] for n in names] for f in payload['frames']], dtype=float)
        except (KeyError, TypeError, ValueError):
            return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                    'rejectionReasons': ['supported_body_geometry_unavailable']}
    if not np.isfinite(points).all():
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['supported_body_geometry_unavailable']}
    if (len(points) == len(payload.get('frames', []))
            and (frame_positions is None or np.array_equal(frame_positions, np.arange(len(points))))):
        evidence = candidate_material_evidence(points, names, evidence)
    active, anchor_ids = support_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    source_frames = payload.get('frames') or []
    source_times = [
        frame.get('sourceTimeSec') if isinstance(frame, dict) else None
        for frame in source_frames
    ]
    stationary_active, stationary_anchor_ids = (
        _stationary_geometry_contact_masks(
            evidence, names, active, anchor_ids, source_times,
            frame_positions=frame_positions,
        )
    )
    full_sole_active = full_sole_contact_masks(
        evidence, names, len(points), frame_positions=frame_positions)
    active_sole_sides = {
        str(contact['joints'][1]).split('_', 1)[0]
        for contact in evidence.get('soleContacts', [])
        if len(contact.get('joints') or []) == 3
        and contact['joints'][1] in names and contact['joints'][2] in names
        and np.any(full_sole_active[:, names.index(contact['joints'][1])] &
                   full_sole_active[:, names.index(contact['joints'][2])])
    }
    missing_pitch_sides = sorted(active_sole_sides.intersection(
        _missing_material_sole_pitch_sides(
            evidence, names, len(points), frame_positions, full_sole_active)))
    if missing_pitch_sides:
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'unresolvedSides': missing_pitch_sides,
                'rejectionReasons': ['supported_material_sole_pitch_unavailable']}
    stationary = [name for name in evidence.get('stationaryJoints', []) if name in names]
    unresolved = [name for name in stationary
                  if not np.any(stationary_active[:, names.index(name)])]
    if unresolved:
        return {'required': True, 'passed': False, 'policyVersion': POLICY_VERSION,
                'rejectionReasons': ['support_contact_timing_unresolved'],
                'unresolvedJoints': unresolved}
    drift = 0.
    for name in stationary:
        joint = names.index(name)
        indexes = np.flatnonzero(stationary_active[:, joint])
        if not len(indexes):
            continue
        # Never compare across a release/unknown frame or between distinct
        # observed anchors. Each active episode owns one stationary position.
        run_start = 0
        groups = []
        for offset in range(1, len(indexes) + 1):
            split = offset == len(indexes)
            if not split:
                previous, current = indexes[offset - 1], indexes[offset]
                split = (current != previous + 1 or
                         (stationary_anchor_ids[previous, joint] is not None and
                          stationary_anchor_ids[current, joint] !=
                          stationary_anchor_ids[previous, joint]))
            if split:
                groups.append(indexes[run_start:offset])
                run_start = offset
        for episode in groups:
            drift = max(drift, float(np.linalg.norm(
                np.ptp(points[episode, joint], axis=0))))
    if native_side_axes is None and 'materialFrames' in (payload.get('fixedRig') or {}):
        from .shoe_geometry import _sample_material_foot_geometry
        cursors = np.arange(len(points)) if frame_positions is None else frame_positions
        native_side_axes = {side: frame['lateral'] for side, frame in
                            _sample_material_foot_geometry(payload, cursors, points).items()}
    geometry = float(np.max(np.abs(geometry_errors(
        points, names, evidence, frame_positions=frame_positions,
        native_side_axes=native_side_axes)), initial=0.))
    reasons = []
    if drift > TOLERANCE_METERS:
        reasons.append('supported_body_moves')
    if geometry > TOLERANCE_METERS:
        reasons.append('support_surface_geometry_mismatch')
    active_counts = {name: int(stationary_active[:, names.index(name)].sum())
                     for name in stationary}
    return {'required': True, 'passed': not reasons and body_surface.get('passed', True), 'policyVersion': POLICY_VERSION,
            'maximumStationaryJointRangeMeters': drift,
            'maximumSurfaceErrorMeters': geometry,
            'toleranceMeters': TOLERANCE_METERS, 'rejectionReasons': reasons,
            'activeContactFrameCountByJoint': active_counts,
            'bodySurfaceContactGeometry': body_surface}


def _resolved_sole_contact_side(contact, names):
    """Return the side only for a complete side-qualified sole chain."""
    joints = contact.get('joints') or []
    if len(joints) != 3 or any(joint not in names for joint in joints):
        return None
    side = str(joints[1]).split('_', 1)[0]
    if (side not in {'left', 'right'} or str(joints[0]) != f'{side}_knee'
            or str(joints[1]) != f'{side}_ankle'
            or str(joints[2]) != f'{side}_foot'):
        return None
    return side


def _independent_reviewed_sole_evidence(payload, evidence, names, *, _verified_rows=None):
    """Verify foot stance without treating an unresolved bench as a foot failure."""
    errors = evidence.get('_bodySurfaceContactErrors') or []
    if (evidence.get('status') != 'unknown'
            or not isinstance(errors, list) or not errors
            or any(error != 'body_surface_contact_source_review_unresolved' for error in errors)
            or evidence.get('_nativeFootMaterialErrors')
            or not isinstance(evidence.get('_nativeFootMaterialTracks'), dict)):
        return False
    contacts = evidence.get('soleContacts') or []
    if not isinstance(contacts, list) or any(not isinstance(contact, dict) for contact in contacts):
        return False
    sides = {_resolved_sole_contact_side(contact, names) for contact in contacts}
    if not contacts or None in sides:
        return False
    tracks = evidence['_nativeFootMaterialTracks']
    native_sides = {side for side in ('left', 'right')
                    if any(episode.get('regionRole') == 'full_sole'
                           and episode.get('mode') == 'stationary'
                           for episode in (tracks.get(side) or {}).get('episodes', []))}
    if sides != native_sides:
        return False
    scoped = {'stationaryJoints': [name for name in evidence.get('stationaryJoints', [])
                                   if isinstance(name, str)
                                   and name.endswith(('_ankle', '_foot'))],
              'soleContacts': contacts}
    if not evidence_is_complete(scoped, names):
        return False
    from .support_answers import _CONTACT_TIMELINE_FOOT_BATCH_SIZE
    from .body_support_observation import (
        _dense_sole_review_timeline_rows, _stance_has_conflicting_observations,
    )
    from .support_contacts import motion_space_support_evidence
    try:
        source = motion_space_support_evidence(payload)
        review = source.get('stationarySoleIntervalReview') or {}
        pose_frames = (payload.get('sourcePoseReference') or {}).get('frames') or []
        rows = (_dense_sole_review_timeline_rows(source, payload, review)
                if _verified_rows is None else _verified_rows)
    except (OSError, KeyError, TypeError, ValueError, IndexError, AttributeError):
        return False
    if not isinstance(pose_frames, list) or not pose_frames or not isinstance(review, dict):
        return False
    feet = review.get('feet') or {}
    count = review.get('sourceFrameCount')
    chunk = review.get('framesPerChunk')
    if (not isinstance(feet, dict) or type(count) is not int or count <= 0
            or chunk != _CONTACT_TIMELINE_FOOT_BATCH_SIZE):
        return False
    for side in sides:
        finding = feet.get(side) or {}
        if not isinstance(finding, dict):
            return False
        decisions = finding.get('decisions') or []
        try:
            contradictory = _stance_has_conflicting_observations(source, side)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            return False
        if (finding.get('confirmed') is not True or not isinstance(decisions, list)
                or finding.get('reviewedFrameCount') != count
                or len(decisions) != (count + chunk - 1) // chunk
                or any(value != 'stationary_full_sole_ground' for value in decisions)
                or contradictory):
            return False
        covered = {row.get('sourcePoseFrameIndex') for row in rows
                   if row.get('side') == side and row.get('contactState') == 'full_sole'
                   and row.get('surface') == 'ground' and row.get('visible') is True}
        if covered != set(range(len(pose_frames))):
            return False
    return True


def validate_supported_shoe_orientation(payload, *, points=None, cursors=None,
                                        signed_margins_out=None,
                                        _verified_dense_review_rows=None):
    """Check rendered shoe-up during full-sole contact at stored or dense times."""
    from .body_support_observation import materialize_stationary_sole_support
    verified_rows = []
    materialized = materialize_stationary_sole_support(
        payload,
        _verified_dense_review_rows=_verified_dense_review_rows,
        _verified_dense_review_rows_out=(None if _verified_dense_review_rows is not None else verified_rows))
    resolved_verified_rows = (
        _verified_dense_review_rows if _verified_dense_review_rows is not None else verified_rows[0]
    )
    evidence = support_evidence(payload, materialized=materialized)
    contacts = evidence.get('soleContacts', [])
    if not contacts:
        return {'required': False, 'passed': True}
    names = payload.get('jointNames', [])
    if ((evidence.get('status') != 'confirmed' or not evidence_is_complete(evidence, names))
            and not _independent_reviewed_sole_evidence(
                payload, evidence, names, _verified_rows=resolved_verified_rows)):
        return {'required': True, 'passed': False, 'reason': 'sole_orientation_evidence_unresolved'}
    frames = payload.get('frames') or []
    dense_input = points is not None
    if not dense_input:
        points = np.asarray([[frame['joints'][name] for name in names]
                             for frame in frames], dtype=float)
        sample_positions = np.arange(len(frames), dtype=float)
    else:
        points = np.asarray(points, dtype=float)
        if cursors is None:
            raise ValueError('Dense shoe-orientation samples require cursors')
        sample_positions = np.asarray(cursors, dtype=float)
        if points.shape != (len(sample_positions), len(names), 3):
            raise ValueError('shoe-orientation points must match the cursor clock')
    full_sole_active = full_sole_contact_masks(
        evidence, names, len(points), frame_positions=sample_positions)
    timed_names = _timed_support_joint_names(evidence)
    from .support_contacts import motion_support_contacts
    unresolved_timed_sides = set()
    known_states = {'full_sole', 'toe_only', 'heel_only', 'airborne'}
    for contact in motion_support_contacts(evidence):
        name = str(contact.get('jointName') or '')
        # Stationary ankle entries synthesized from confirmed bodySupport are
        # geometric anchors whose timing can be inherited from the matching
        # observed foot patch. A timed foot record itself still needs an
        # explicit state, even when it came through a legacy contact schema.
        synthesized_ankle_anchor = (
            name.endswith('_ankle')
            and contact.get('supportKind') != 'observed_foot_patch'
            and not contact.get('contactState')
        )
        if (synthesized_ankle_anchor or name not in timed_names
                or not name.endswith(('_ankle', '_foot'))):
            continue
        state = str(contact.get('contactState') or '').casefold()
        if state not in known_states:
            unresolved_timed_sides.add(name.split('_', 1)[0])
    resolved_contacts = []
    for contact in contacts:
        side = _resolved_sole_contact_side(contact, names)
        if side is None:
            continue
        ankle, toe = contact['joints'][1], contact['joints'][2]
        if np.any(full_sole_active[:, names.index(ankle)]
                  & full_sole_active[:, names.index(toe)]):
            resolved_contacts.append((contact, side))
    relevant_sides = {side for _, side in resolved_contacts}
    sole_sides = {str(contact['joints'][1]).split('_', 1)[0] for contact in contacts}
    unresolved_sides = sorted(unresolved_timed_sides.intersection(sole_sides))
    if unresolved_sides:
        return {'required': True, 'passed': False,
                'reason': 'sole_contact_timing_unresolved',
                'unresolvedSides': unresolved_sides}
    if not relevant_sides:
        # Timed toe-only, heel-only, airborne, or unknown intervals do not
        # authorize a whole-foot material orientation constraint.
        # A full-sole clock or legacy whole-clip sole plane without a complete
        # side-qualified foot chain is unresolved geometry, not a pass.
        timed_full_sole = any(
            str(contact.get('contactState') or '').casefold() == 'full_sole'
            for contact in motion_support_contacts(evidence))
        if np.any(full_sole_active) or timed_full_sole:
            return {'required': True, 'passed': False,
                    'reason': 'sole_orientation_unavailable'}
        return {'required': False, 'passed': True, 'reason': 'no_active_full_sole_contact'}
    if relevant_sides.intersection(_missing_material_sole_pitch_sides(
            evidence, names, len(points), sample_positions, full_sole_active)):
        return {'required': True, 'passed': False, 'reason': 'sole_orientation_unavailable'}
    maximum = 0.
    orientation_margins = []
    pitches = (evidence.get('materialFootRestPitchRadians')
               or payload.get('footRestPitchRadians') or {})
    try:
        if not payload.get('frames'):
            raise ValueError('Missing frames')
        from .shoe_geometry import _sample_material_foot_geometry
        try:
            geometry = _sample_material_foot_geometry(payload, sample_positions, points)
        except KeyError:
            # Small retained fixtures may contain foot-side evidence without
            # the renderer's complete leg chain. Production payloads use the
            # renderer helper above; this fallback transports the stored side
            # onto the sampled ankle-to-toe axis for those partial fixtures.
                geometry = {}
                from .motion_metrics import transport_side
                first = np.floor(sample_positions).astype(int)
                last = np.minimum(first + 1, len(frames) - 1)
                alpha = sample_positions - first
                for side_name in relevant_sides:
                    candidates = [contact['joints'] for contact in contacts
                                  if str(contact['joints'][1]).split('_', 1)[0] == side_name]
                    if not candidates:
                        continue
                    _, ankle, toe = candidates[0]
                    key = f'{ankle}->{toe}'
                    axes = []
                    for row, (a, b, amount) in enumerate(zip(first, last, alpha)):
                        vector = points[row, names.index(toe)] - points[row, names.index(ankle)]
                        axis = vector / max(np.linalg.norm(vector), 1e-12)
                        endpoints = []
                        for frame_index in (a, b):
                            frame = frames[frame_index]
                            old = np.asarray(frame['joints'][toe]) - np.asarray(frame['joints'][ankle])
                            old /= max(np.linalg.norm(old), 1e-12)
                            endpoints.append(transport_side(
                                np.asarray(frame['boneSides'][key], dtype=float), old, axis))
                        lateral = endpoints[0] * (1. - amount) + endpoints[1] * amount
                        lateral -= axis * np.dot(lateral, axis)
                        axes.append(lateral / max(np.linalg.norm(lateral), 1e-12))
                geometry[side_name] = {'lateral': np.asarray(axes), 'orientation': None}
        evaluated_sides = set()
        for contact, side_name in resolved_contacts:
            _, ankle, toe = contact['joints']
            if side_name not in geometry:
                continue
            evaluated_sides.add(side_name)
            try:
                rest_pitch = float(pitches[side_name])
            except (KeyError, TypeError, ValueError, OverflowError):
                rest_pitch = None
            normal = np.asarray(contact['normal'], dtype=float)
            normal /= np.linalg.norm(normal)
            ankle_index = names.index(ankle)
            toe_index = names.index(toe)
            material = geometry[side_name]
            native_fullsole_coverage = _native_fullsole_coverage(
                evidence, side_name, len(points), sample_positions)
            for frame_index in range(len(points)):
                if not (full_sole_active[frame_index, ankle_index]
                        and full_sole_active[frame_index, toe_index]):
                    continue
                if native_fullsole_coverage[frame_index]:
                    continue
                if rest_pitch is None:
                    raise ValueError('Legacy full-sole contact has no calibrated pitch')
                ankle_point = points[frame_index, ankle_index]
                toe_point = points[frame_index, toe_index]
                vector = toe_point - ankle_point
                length = np.linalg.norm(vector)
                if length < 1e-8:
                    raise ValueError('Degenerate foot')
                forward = vector / length
                side = np.asarray(material['lateral'][frame_index], dtype=float)
                side -= forward*np.dot(side, forward)
                side_length = np.linalg.norm(side)
                if side_length < 1e-8:
                    raise ValueError('Degenerate shoe side')
                side /= side_length
                from .shoe_geometry import material_foot_points
                orientation = material.get('orientation')
                if orientation is not None:
                    material_forward = orientation['forward'][frame_index]
                    side = orientation['side'][frame_index]
                else:
                    heel, material_toe = material_foot_points(
                        ankle_point, toe_point, side, rest_pitch)
                    material_forward = material_toe - heel
                    material_forward /= np.linalg.norm(material_forward)
                up = np.cross(side, material_forward)
                up /= max(np.linalg.norm(up), 1e-12)
                error = np.linalg.norm(up-normal)*length
                if not np.isfinite(error):
                    raise ValueError('Nonfinite shoe orientation')
                maximum = max(maximum, float(error))
                orientation_margins.append(1. - float(error) / TOLERANCE_METERS)
        unresolved_geometry_sides = sorted(relevant_sides - evaluated_sides)
        if unresolved_geometry_sides:
            return {'required': True, 'passed': False,
                    'reason': 'sole_orientation_unavailable',
                    'unresolvedSides': unresolved_geometry_sides}
        native_errors, native_errors_detail = _native_foot_material_contact_residuals(
            points, names, evidence, frame_positions=sample_positions)
        if native_errors_detail:
            raise ValueError('Native sole plane is unavailable')
        if native_errors.shape[1]:
            maximum = max(maximum, float(np.max(np.abs(native_errors), initial=0.)))
            orientation_margins.extend((1. - np.abs(native_errors.ravel()) / TOLERANCE_METERS).tolist())
    except (KeyError, TypeError, ValueError):
        return {'required': True, 'passed': False, 'reason': 'sole_orientation_unavailable'}
    if signed_margins_out is not None:
        signed_margins_out.extend(orientation_margins)
    return {'required': True, 'passed': maximum <= TOLERANCE_METERS,
            'maximumOrientationErrorMeters': maximum}
