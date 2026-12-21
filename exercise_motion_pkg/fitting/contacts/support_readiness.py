"""Classify exact support evidence and veto contradictory observations."""
from __future__ import annotations

import hashlib
import numpy as np
from pathlib import Path
from ...support_masks import _validated_structured_definition_support
from ...surface_binding import _body_surface_contact_records, _body_surface_verification_input, _required_body_surface_direct_contact_ids
from .inferred_playback import (
    _inferred_proof_matches,
)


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
    from .surface_evidence import verify_body_surface_contact_evidence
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
    from .sole_support import remove_unobserved_torso_support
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
    from .sole_support import materialize_stationary_sole_support
    from ...contracts.support_answers import validated_body_support_answer, validated_body_support_contact_timeline
    from ...contact_exposures import is_stationary_contact
    from ...support_contacts import motion_support_contacts, validated_support_contact_timeline_row
    from ...contact_constraints import source_support_mapping_unresolved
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
    timeline_rows = validated_body_support_contact_timeline(observed)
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
        from .sole_support import _has_timed_regional_direct_contact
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
            from ...support_stationarity import _verified_source_pose_track_proof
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
        from .sole_support import _has_uninterrupted_full_sole_patch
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
    from ...feco_contact import stationary_sole_sides
    dense_soles = stationary_sole_sides(payload, evidence) & stationary_required_sides
    coverage = {}
    count = len(payload.get('frames') or []) or max(
        (len(foot.get('states') or [])
         for foot in ((evidence.get('footPatchEvidence') or {}).get('feet') or {}).values()),
        default=0)
    if count:
        from .observed_pins import observed_contact_pins
        from ...support_contacts import stationary_contact_anchor_ids
        names = [f'{side}_{part}' for side in ('left', 'right') for part in ('ankle', 'foot')]
        contact_evidence = {'contacts': verified_contacts}
        pinned = observed_contact_pins(names, count, contact_evidence)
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
    from ...shoe_regions import observed_region_sides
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
    from ...contact_exposures import (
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
    from ...support_answers import validated_body_support_answer
    from ...infrastructure.verified_frame_clock import (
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


def _unresolved_continuous_full_sole_claims(evidence):
    """An entirely unknown same-cut patch does not corroborate a coarse sole claim."""
    from ...support_answers import validated_body_support_answer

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
    from ...sole_transition import conflicts as sole_transition_conflicts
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
    from ...contracts.foot_endpoint_evidence import source_foot_endpoint_readiness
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
        from .sole_support import materialize_stationary_sole_support
        from .support_authority import source_support_authority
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
