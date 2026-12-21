"""Materialize only time-bound and independently corroborated support claims."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path

import numpy as np

from ...contracts.support_answers import (
    CONTACT_TIMELINE_POLICY_VERSION, _CONTACT_TIMELINE_FOOT_BATCH_SIZE,
    validated_body_support_answer, validated_body_support_contact_timeline,
)
from ...support_stationarity import (
    _verified_source_pose_track_proof, materialize_timed_visual_contact_points, stationary_source_track,
)
from .support_claims import (
    BODY_SUPPORT_ANCHORS, _body_support_has_complete_ground_sole, observed_body_support_contacts,
)


def _has_registered_material_stationarity_conflict(
        evidence, side, source_frame_index=None, region_role=None):
    """Return whether registered same-source shoe material rejects stationarity."""
    patch = evidence.get('footPatchEvidence') or {}
    source_material = evidence.get('sourceMaterialStationarityEvidence') or {}
    patch_material = patch.get('materialStationarityEvidence') or {}
    material_rows = [
        (source_material, row) for row in source_material.get('episodes', [])
    ] + [
        (patch_material, row) for row in patch_material.get('episodes', [])
    ]
    from ...contracts.material_regions import material_episode_scene_registered

    def registered_source_conflict(container, row):
        if (not isinstance(row, dict) or row.get('side') != side
                or row.get('passed') is not False
                or not material_episode_scene_registered(row)):
            return False
        if source_frame_index is not None:
            start, end = row.get('startFrame'), row.get('endFrame')
            if (type(start) is not int or type(end) is not int
                    or not start <= source_frame_index <= end):
                return False
        roles = ({region_role} if isinstance(region_role, str)
                 else set(region_role or ()))
        if roles and row.get('regionRole') not in roles:
            return False
        hashes = [value for value in (
            evidence.get('sourceVideoSha256'), patch.get('sourceVideoSha256'),
            container.get('sourceVideoSha256'), row.get('sourceVideoSha256'),
        ) if isinstance(value, str) and value]
        return len(set(hashes)) <= 1

    return any(registered_source_conflict(container, row)
               for container, row in material_rows)


def _has_registered_stationary_heel_material(evidence, side, source_frame_index):
    """Require affirmative same-source scene-registered heel-patch proof."""
    digest = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    if not digest or type(source_frame_index) is not int or source_frame_index < 0:
        return False
    from ...contracts.material_regions import material_episode_scene_registered

    containers = [
        evidence.get('sourceMaterialStationarityEvidence') or {},
        ((evidence.get('footPatchEvidence') or {}).get('materialStationarityEvidence') or {}),
    ]
    for container in containers:
        if (not isinstance(container, dict)
                or str(container.get('sourceVideoSha256') or '').casefold() != digest):
            continue
        for episode in container.get('episodes') or []:
            if (not isinstance(episode, dict) or episode.get('side') != side
                    or episode.get('passed') is not True
                    or episode.get('regionRole') != 'heel'
                    or str(episode.get('sourceVideoSha256') or '').casefold() != digest
                    or not material_episode_scene_registered(episode)):
                continue
            start, end = episode.get('startFrame'), episode.get('endFrame')
            if type(start) is int and type(end) is int and start <= source_frame_index <= end:
                return True
    return False


def _stance_has_conflicting_observations(evidence, side, *, allow_forefoot=False):
    patch = evidence.get('footPatchEvidence') or {}
    foot_patch = (patch.get('feet') or {}).get(side) or {}
    states = foot_patch.get('states') or []
    # ``toe_only`` normally means the patch observed the heel raised and must
    # block a full-sole stance review. Explicit unobserved-heel and neutral-
    # pitch/forefoot provenance preserve only the common forefoot constraint.
    heel_unobserved = foot_patch.get('pitchReferenceSource') == 'heel_unobserved'
    allowed = {'full_sole', 'unknown'} | (
        {'toe_only'} if allow_forefoot or heel_unobserved else set())
    if 'toe_only' in states and 'toe_only' not in allowed:
        from ...contact_exposures import _neutral_pitch_forefoot_patch_at_time
        times = patch.get('sourceTimesSec') or []
        neutral_forefoot_only = (
            len(times) == len(states)
            and all(_neutral_pitch_forefoot_patch_at_time(evidence, side, times[index])
                    for index, state in enumerate(states)
                    if str(state).casefold() == 'toe_only')
            and any(str(state).casefold() == 'toe_only' for state in states)
        )
        if neutral_forefoot_only:
            allowed.add('toe_only')
    return (not states or not set(states).issubset(allowed)
            or _has_registered_material_stationarity_conflict(evidence, side))


COARSE_STATIONARY_SOLE_REVIEW = 'coarse_stationary_sole'
UNRESOLVED_CONTINUOUS_GROUND_SOLE_REVIEW = 'unresolved_continuous_ground_sole'
_MOSTLY_UNKNOWN_PATCH_RATIO = .8


def _dense_sole_review_timeline_rows(evidence, payload, review):
    """Map cached pixel labels to exact pose times, gated by the source ankle track."""
    digest = evidence.get('sourceVideoSha256')
    patch = evidence.get('footPatchEvidence') or {}
    proof = review.get('sourceFrameClockProof') or {}
    if (not digest or review.get('sourceVideoSha256') != digest
            or patch.get('sourceVideoSha256') != digest
            or review.get('sourceFrameCount') != patch.get('sourceFrameCount')):
        return []
    try:
        receipt_path = Path(proof['receiptPath']).expanduser().resolve()
        if hashlib.sha256(receipt_path.read_bytes()).hexdigest() != proof.get('receiptSha256'):
            return []
        from ...infrastructure.verified_frame_clock import load_verified_source_frame_clock
        receipt = load_verified_source_frame_clock(
            receipt_path, expected_video_path=Path(proof['outputVideoPath']))
    except (KeyError, OSError, ValueError, TypeError):
        return []
    try:
        count = int(review['sourceFrameCount'])
        fps = float(receipt.get('outputFps', 0.))
        proof_fps = float(proof.get('outputFps', -1.))
    except (TypeError, ValueError, OverflowError):
        return []
    if count <= 0 or not np.isfinite([fps, proof_fps]).all():
        return []
    frames = receipt.get('frames') or []
    patch_times = patch.get('sourceTimesSec') or []
    try:
        patch_fps = float(patch.get('sourceFps', 0.))
    except (TypeError, ValueError, OverflowError):
        return []
    if (receipt.get('outputVideoSha256') != digest
            or receipt.get('outputFrameCount') != count
            or proof.get('outputVideoSha256') != digest
            or proof.get('outputFrameCount') != count
            or abs(fps - proof_fps) > .02
            or len(frames) != count or len(patch_times) != count
            or not np.isfinite(patch_fps) or abs(patch_fps - fps) > .02):
        return []

    pose_frames = payload.get('frames') or []
    rows = []
    existing_observation = evidence.get('bodySupportObservation') or {}
    if (existing_observation.get('sourceVideoSha256') != digest
            or existing_observation.get('source') != 'exact_source_visual_support_observation'
            or existing_observation.get('status') != 'observed'):
        return []
    existing_timeline = existing_observation.get('contactTimeline')
    if existing_timeline is not None and validated_body_support_contact_timeline(existing_observation) is None:
        return []

    for side in ('left', 'right'):
        finding = (review.get('feet') or {}).get(side) or {}
        track, verified_pose = _verified_source_pose_track_proof(
            receipt['outputVideoPath'], side, digest)
        declared_track = finding.get('sourcePoseTrackProof') or {}
        if (track is None or track.get('stationary') is not True
                or declared_track != track):
            continue
        verified_pose_frames = verified_pose.get('frames') or []
        for item in finding.get('frameObservations', []):
            if not isinstance(item, dict):
                continue
            output_index = item.get('outputFrameIndex')
            pose_index = item.get('sourcePoseFrameIndex')
            if (type(output_index) is not int or not 0 <= output_index < count
                    or type(pose_index) is not int or not 0 <= pose_index < len(verified_pose_frames)):
                continue
            pose_frame = verified_pose_frames[pose_index]
            try:
                pose_time = float(pose_frame.get('sourceTimeSec'))
                patch_time = float(patch_times[output_index])
                selected_time = float(item.get('sourceTimeSec'))
                selected_source_time = float(item.get('selectedSourceTimeSec'))
            except (TypeError, ValueError, OverflowError):
                continue
            if (not np.isfinite([pose_time, patch_time, selected_time, selected_source_time]).all()
                    or abs(patch_time - pose_time) > 1e-6
                    or abs(selected_time - output_index / fps) > 1e-6):
                continue
            clock_frame = frames[output_index]
            try:
                clock_source_time = float(clock_frame.get('sourceTimeSec'))
            except (TypeError, ValueError, OverflowError):
                continue
            if (item.get('sourceFrameIndex') != clock_frame.get('sourceFrameIndex')
                    or abs(selected_source_time - clock_source_time) > 1e-6
                    or item.get('sourceFrameClockSha256') != proof.get('receiptSha256')):
                continue
            label = item.get('contactState')
            if label not in {'full_sole_ground', 'forefoot_ground', 'heel_only_ground'}:
                continue
            if item.get('heelMotion') != 'stationary' and label == 'heel_only_ground':
                continue
            heel_only_with_moving_forefoot = (
                label == 'heel_only_ground'
                and item.get('heelMotion') == 'stationary'
                and item.get('forefootMotion') == 'moving'
                and _has_registered_stationary_heel_material(
                    evidence, side, clock_frame.get('sourceFrameIndex')))
            if (item.get('forefootMotion') != 'stationary'
                    and not heel_only_with_moving_forefoot):
                continue
            # A moving or unseen heel does not invalidate a planted forefoot.
            state = ('full_sole' if label == 'full_sole_ground'
                     and item.get('heelMotion') == 'stationary'
                     else 'heel_only' if label == 'heel_only_ground'
                     else 'forefoot')
            # Retain exact visual groundedness, but never let a static ankle
            # track turn it into a stationary anchor when registered shoe
            # material proves motion on this same side.
            contact_region = ('heel' if label == 'heel_only_ground'
                              else 'forefoot' if label == 'forefoot_ground'
                              else ('full_sole', 'heel', 'forefoot', 'toe'))
            # Keep heel observations for review, but do not grant them anchor
            # authority while registered regional motion cannot reliably veto.
            stationary = state != 'heel_only' and not _has_registered_material_stationarity_conflict(
                evidence, side, clock_frame.get('sourceFrameIndex'), contact_region)
            rows.append({
                'sampleId': f'dense-sole-{digest[:12]}-{side}-{output_index}',
                'side': side,
                'landmark': 'foot',
                'jointName': None,
                'contactState': state,
                'surface': 'ground',
                'visible': True,
                'sourceTrackStationary': stationary,
                'heelMotion': item.get('heelMotion'),
                'forefootMotion': item.get('forefootMotion'),
                'sourcePoseFrameIndex': pose_index,
                'sourceFrameIndex': output_index,
                'sourceFps': fps,
                'sourceTimeSec': selected_time,
                'sourcePoseTimeSec': pose_time,
                'selectedSourceFrameIndex': clock_frame['sourceFrameIndex'],
                'selectedSourceTimeSec': clock_frame['sourceTimeSec'],
                'sourceFrameClockSha256': proof['receiptSha256'],
                **({'reviewOnly': True} if state == 'heel_only' else {}),
            })
    return rows


def _materialize_dense_sole_review_timeline(evidence, payload, review, *, verified_rows=None,
                                            verified_rows_out=None):
    rows = (_dense_sole_review_timeline_rows(evidence, payload, review)
            if verified_rows is None else deepcopy(verified_rows))
    if verified_rows_out is not None:
        verified_rows_out.append(deepcopy(rows))
    if not rows:
        return rows
    observed = evidence['bodySupportObservation']
    timeline = observed.get('contactTimeline')
    if timeline is None:
        timeline = {
            'schemaVersion': 1,
            'policyVersion': CONTACT_TIMELINE_POLICY_VERSION,
            'source': 'exact_source_visual_contact_timeline',
            'sourceVideoSha256': evidence['sourceVideoSha256'],
            'sourceClock': 'video_frame_zero_seconds',
            'status': 'observed',
            'samples': [],
        }
        observed['contactTimeline'] = timeline
    existing_ids = {row.get('sampleId') for row in timeline.get('samples') or []
                    if isinstance(row, dict)}
    added = [row for row in rows if row['sampleId'] not in existing_ids]
    if not added:
        return rows
    timeline.setdefault('samples', []).extend(added)
    # Dense-sole rows are additional, individually validated observations, not
    # a replacement of the reviewed candidate set. Extending the declared
    # expectation keeps an existing complete timeline readable; otherwise the
    # stricter coverage validator would reject every row after this append.
    expected = timeline.get('expectedSampleIds')
    if isinstance(expected, list):
        timeline['expectedSampleIds'] = [*expected, *(row['sampleId'] for row in added)]
    return rows


def _has_timed_regional_direct_contact(observed, region, surface, source_pose=None, *, side=None):
    """Require exact-time visible region contact, not an inferred joint anchor."""
    rows = validated_body_support_contact_timeline(observed) or []
    side = 'center' if region == 'upper_back' else side
    if region == 'foot' and side not in {'left', 'right'}:
        return False
    matching = [row for row in rows if row.get('landmark') == 'region'
                and row.get('contactRegion') == region
                and (side is None or row.get('side') == side)]
    minimum_samples = 3 if region == 'foot' else 2
    if (len(matching) < minimum_samples or any(
            row.get('contactState') != 'direct_contact'
            or row.get('surface') != surface or row.get('visible') is not True
            for row in matching)):
        return False
    if not isinstance(source_pose, dict):
        return False
    pose = source_pose.get('pose') if isinstance(source_pose.get('pose'), dict) else source_pose
    digest = source_pose.get('sourceVideoSha256') or (pose or {}).get('sourceVideoSha256')
    if not digest or digest != observed.get('sourceVideoSha256'):
        return False
    frames = (pose or {}).get('frames') or []
    if any(row['sourcePoseFrameIndex'] >= len(frames)
           or not isinstance(frames[row['sourcePoseFrameIndex']].get('sourceTimeSec'), (int, float))
           or abs(float(frames[row['sourcePoseFrameIndex']]['sourceTimeSec'])
                  - row['sourceTimeSec']) > 1e-6 for row in matching):
        return False
    return len({row['sourceTimeSec'] for row in matching}) >= minimum_samples


def remove_unobserved_torso_support(evidence):
    support = evidence.get('bodySupport') or {}
    if support.get('reason') == 'supported_reference_body_requires_observed_surface_geometry':
        evidence.pop('bodySupport', None)
    elif support.get('source') == 'exact_source_contacts_and_stationary_pose_tracks':
        observed = evidence.get('bodySupportObservation') or {}
        answer = validated_body_support_answer(observed)
        same_source = (
            answer is not None
            and support.get('sourceVideoSha256') == observed.get('sourceVideoSha256')
        )
        contacts = observed_body_support_contacts(observed) if same_source else set()
        if not set(BODY_SUPPORT_ANCHORS).issubset(contacts):
            contacts = set()
        removed = set(BODY_SUPPORT_ANCHORS) | {'head', 'neck', 'spine1', 'spine2', 'spine3'}
        if contacts:
            removed -= contacts | {'neck', 'spine1', 'spine2', 'spine3'}
        if not same_source:
            for side in ('left', 'right'):
                removed.update((f'{side}_ankle', f'{side}_foot'))
        _remove_materialized_support_joints(evidence, removed)


def add_ground_sole_contacts(payload, support, medians, sides, *, evidence):
    """Use the same shoe dimensions for every explicitly observed ground contact."""
    camera_reference = payload.get('sourcePoseCameraReference') or {}
    camera = camera_reference.get('camera') or {}
    source_labels_swapped = (
        camera.get('bilateralAssignment') == 'swapped'
        and not isinstance(evidence.get('motionSpaceMapping'), dict)
    )
    for side in sides:
        ankle, foot, knee = [f'{side}_{part}' for part in ('ankle', 'foot', 'knee')]
        if not {ankle, foot, knee}.issubset(medians):
            continue
        # Canonical source labels can name the opposite baked rig side. Keep
        # constraint labels canonical, but measure geometry on their rig side.
        geometry_side = ('right' if side == 'left' else 'left') if source_labels_swapped else side
        geometry_ankle, geometry_foot = (f'{geometry_side}_{part}' for part in ('ankle', 'foot'))
        if not {geometry_ankle, geometry_foot}.issubset(medians):
            continue
        for joint in (ankle, foot):
            if joint not in support['stationaryJoints']:
                support['stationaryJoints'].append(joint)
        # `foot` is the renderer's forefoot pivot and the lowest material-sole
        # vertices lie on its calibrated ground plane. Do not add a shoe-height
        # offset here: that creates a visible gap at the anchor and fails the
        # rendered full-sole contact check.
        plane_height = float(payload.get('renderFloorY') or 0.)
        existing_planes = [group for group in support['coplanarGroups']
                           if set(group['joints']) in ({foot}, {ankle, foot})
                           and np.allclose(group['normal'], [0., 1., 0.])]
        if existing_planes:
            # Confirmed ground contact belongs to today's floor and shoe geometry,
            # not a cached per-foot height from another placement or bake. The
            # forefoot is the observed sole anchor; ankle-to-toe pitch belongs
            # to the calibrated shoe geometry below, not a horizontal bone rule.
            for group in existing_planes:
                group['joints'] = [foot]
                group.pop('anchorJoint', None)
                group['planeOffsetMeters'] = plane_height
        else:
            support['coplanarGroups'].append({'joints': [foot], 'normal': [0, 1, 0],
                                             'planeOffsetMeters': plane_height})
        if not any(contact['joints'] == [knee, ankle, foot] for contact in support['soleContacts']):
            support['soleContacts'].append({'joints': [knee, ankle, foot], 'normal': [0, 1, 0]})
    canonical_planes = []
    seen_feet = set()
    for group in support['coplanarGroups']:
        joints = group.get('joints') or []
        side = (joints[0].removesuffix('_foot')
                if len(joints) == 1 and joints[0].endswith('_foot') else None)
        if (side in sides and np.allclose(group.get('normal'), [0., 1., 0.])):
            if side in seen_feet:
                continue
            seen_feet.add(side)
        canonical_planes.append(group)
    support['coplanarGroups'] = canonical_planes
    _remove_superseded_ground_sole_planes(support, sides)


def _confirmed_observed_ground_sole_sides(evidence, source_pose, joint_names):
    """Return foot sides backed by the same confirmed video and stable source tracks."""
    support = evidence.get('bodySupport') or {}
    observed = evidence.get('bodySupportObservation') or {}
    video_digest = observed.get('sourceVideoSha256')
    if (support.get('status') != 'confirmed'
            or not isinstance(video_digest, str) or not video_digest
            or support.get('sourceVideoSha256') != video_digest
            or validated_body_support_answer(observed) is None):
        return set()

    answer = validated_body_support_answer(observed)
    names = set(joint_names or [])
    mapping = evidence.get('motionSpaceMapping') or {}
    swapped = mapping.get('bilateralAssignment') == 'swapped'
    confirmed = set()
    for side in ('left', 'right'):
        if not {f'{side}_ankle', f'{side}_foot', f'{side}_knee'}.issubset(names):
            continue
        if (answer.get(f'{side}Foot') != 'stationary_full_sole'
                or answer.get(f'{side}FootSurface') != 'ground'):
            continue
        # Sparse visual review and unknown patch samples cannot establish a
        # whole-clip full-sole anchor; timed contacts remain available below.
        if not _has_uninterrupted_full_sole_patch(evidence, side):
            continue
        source_side = ('right' if side == 'left' else 'left') if swapped else side
        # An exact-video observation can confirm that a foot remains planted
        # while the source pose tracker briefly loses it at the clip start.
        # Keep the usual 70% sample, endpoint, and displacement checks; relax
        # only the leading-coverage guard for this hash- and patch-gated path.
        if stationary_source_track(
                source_pose, f'{source_side}_ankle', max_leading_gap_ratio=.30):
            confirmed.add(side)
    return confirmed


def _remove_superseded_ground_sole_planes(support, sides):
    """A calibrated full sole replaces earlier ground-point plane estimates."""
    complete = [side for side in sides if _body_support_has_complete_ground_sole(support, side)]
    groups = []
    for group in support.get('coplanarGroups', []):
        joints = list(group['joints'])
        for side in complete:
            sole = {f'{side}_ankle', f'{side}_foot'}
            if sole.issubset(group['joints']):
                joints = [name for name in joints if name not in sole]
        if len(joints) < (1 if 'planeOffsetMeters' in group else 2):
            continue
        updated = {**group, 'joints': joints}
        if 'anchorJoint' in updated and updated['anchorJoint'] not in joints:
            updated['anchorJoint'] = joints[0]
        groups.append(updated)
    support['coplanarGroups'] = groups


def _augment_confirmed_ground_sole_support(payload, evidence, source_pose, *, sides=None):
    support = evidence.get('bodySupport') or {}
    if (support.get('status') != 'confirmed'
            or payload.get('groundContactMode') in {'intermittent', 'none'}):
        return set()
    confirmed_sides = (_confirmed_observed_ground_sole_sides(
        evidence, source_pose, payload.get('jointNames'))
        if sides is None else set(sides))
    _remove_superseded_ground_sole_planes(support, confirmed_sides)
    frames = payload.get('frames') or []
    names = payload.get('jointNames') or []
    if not confirmed_sides or not frames or not set(names).issubset(
            set(frames[0].get('joints') or {})):
        return confirmed_sides
    medians = {
        name: np.median([frame['joints'][name] for frame in frames], axis=0)
        for name in names
    }
    add_ground_sole_contacts(payload, support, medians, sorted(confirmed_sides), evidence=evidence)
    return confirmed_sides


def observed_stationary_sole_contacts(evidence):
    from ...support_contacts import motion_support_contacts
    return [c for c in motion_support_contacts(evidence)
            if c.get('contactState') == 'full_sole' and c.get('contactMotion') == 'stationary'
            and c.get('verticalOnly') is not True]


def _has_uninterrupted_full_sole_patch(evidence, side):
    patch = evidence.get('footPatchEvidence') or {}
    states = ((patch.get('feet') or {}).get(side) or {}).get('states') or []
    contact_intervals = patch.get('contacts') or []
    return bool(patch.get('available') is True and states
                and all(str(state).casefold() == 'full_sole' for state in states)
                and any(contact.get('jointName') == f'{side}_foot'
                        and contact.get('contactState') == 'full_sole'
                        and contact.get('contactMotion') == 'stationary'
                        and contact.get('startRatio') == 0.
                        and contact.get('endRatio') == 1.
                        for contact in contact_intervals))


def corroborated_stationary_sole(evidence, side):
    """Require frame-complete full-sole patches before bridging ankle evidence."""
    if evidence.get('temporalResolutionSufficient') is not True:
        return False
    if not _has_uninterrupted_full_sole_patch(evidence, side):
        return False
    # These ratios describe the full source, so this evidence also covers any
    # selected subinterval. Partial ankle tracks cannot fill missing contacts.
    return any(c.get('jointName') == f'{side}_ankle'
               and c.get('contactMotion') == 'stationary'
               and c.get('startRatio') == 0. and c.get('endRatio') == 1.
               for c in evidence.get('footContactCandidates') or [])


def _has_full_cycle_stationary_sole(evidence, side, frame_count):
    if not _has_uninterrupted_full_sole_patch(evidence, side):
        return False
    if frame_count > 1:
        from ...contact_exposures import contact_frame_bounds
        if any(
            ('startRatio' in contact or 'startFrame' in contact)
            and ('endRatio' in contact or 'endFrame' in contact)
            and contact_frame_bounds(contact, frame_count) == (0, frame_count - 1)
            for contact in observed_stationary_sole_contacts(evidence)
            if contact.get('jointName') == f'{side}_foot'
        ):
            return True
    return corroborated_stationary_sole(evidence, side)


def _remove_unverified_materialized_foot_support(evidence, corroborated_sides):
    support = evidence.get('bodySupport')
    if not isinstance(support, dict) or support.get('source') not in {
        'exact_source_contacts_and_stationary_pose_tracks',
        'observed_full_cycle_ground_sole_contacts',
    }:
        return

    removed_joints = {
        f'{side}_{joint}'
        for side in ('left', 'right') if side not in corroborated_sides
        for joint in ('ankle', 'foot')
    }
    _remove_materialized_support_joints(evidence, removed_joints)


def _remove_materialized_support_joints(evidence, removed_joints):
    from ...support_contacts import motion_support_contacts
    support = evidence.get('bodySupport') or {}
    digest = (evidence.get('bodySupportObservation') or {}).get('sourceVideoSha256')
    restrained = {row.get('jointName') for row in motion_support_contacts(evidence)
                  if row.get('supportKind') == 'observed_stationary_ankle_restraint'
                  and digest and row.get('sourceVideoSha256') == digest == support.get('sourceVideoSha256')}
    removed_joints = set(removed_joints) - restrained
    if not removed_joints.intersection(support.get('stationaryJoints') or []):
        return

    support['stationaryJoints'] = [
        joint for joint in support.get('stationaryJoints') or []
        if joint not in removed_joints
    ]
    groups = []
    for group in support.get('coplanarGroups') or []:
        joints = [joint for joint in group.get('joints') or [] if joint not in removed_joints]
        minimum_count = 1 if 'planeOffsetMeters' in group else 2
        if len(joints) < minimum_count:
            continue
        updated_group = {**group, 'joints': joints}
        if ('anchorJoint' in updated_group
                and updated_group['anchorJoint'] not in joints):
            updated_group['anchorJoint'] = joints[0]
        groups.append(updated_group)
    support['coplanarGroups'] = groups
    support['soleContacts'] = [
        contact for contact in support.get('soleContacts') or []
        if not removed_joints.intersection(contact.get('joints') or [])
    ]
    support['nonPenetrationChains'] = [
        chain for chain in support.get('nonPenetrationChains') or []
        if not removed_joints.intersection(
            [*(chain.get('joints') or []), *(chain.get('endpoints') or [])])
    ]

    if (not support['stationaryJoints'] and not support['coplanarGroups']
            and not support.get('nonPenetrationChains') and not support['soleContacts']):
        evidence.pop('bodySupport', None)


def calibrate_material_sole_floor(payload, *, ground_contact_up=None,
                                  ground_contact_points=None, contact_masks=None,
                                  surface_kind='ground'):
    """Re-estimate a floor for verified same-floor shoe contacts.

    An explicit finite floor keeps its existing authority. When no floor exists,
    verified ground-contact material tracks may supply a registered up axis and
    anchors; the resulting height is labelled an inferred scene gauge, never an
    observed metric floor. Missing or ambiguous inputs leave the payload as-is.
    """
    floor = payload.get('renderFloorY')
    if not (isinstance(floor, (int, float)) and np.isfinite(floor)):
        return _place_inferred_ground_contact_floor(
            payload, up=ground_contact_up, points=ground_contact_points,
            masks=contact_masks, surface_kind=surface_kind)
    if (payload.get('renderFloorSource') != 'motion_contact_authoritative'
            or payload.get('groundContactMode') != 'continuous'):
        return payload
    evidence = materialize_stationary_sole_support(payload)
    body = evidence.get('bodySupport') or {}
    answer = validated_body_support_answer(evidence.get('bodySupportObservation') or {})
    feet = {'left_foot', 'right_foot'}
    if (not answer or answer.get('pelvis') != 'stationary_support'
            or body.get('status') != 'confirmed'
            or not body.get('sourceVideoSha256')
            or body['sourceVideoSha256'] != evidence.get('sourceVideoSha256')
            or not {'pelvis', *feet}.issubset(body.get('stationaryJoints') or [])
            or {row['joints'][-1] for row in body.get('soleContacts', [])} != feet
            or any(answer.get(f'{side}FootSurface') != 'ground'
                   or answer.get(f'{side}Foot') != 'stationary_full_sole'
                   for side in ('left', 'right'))):
        return payload
    frames = [frame for frame in payload.get('frames', []) if not frame.get('syntheticLoopBridge')]
    try:
        samples = np.asarray([[frame['sourceJoints'][joint] for joint in sorted(feet)]
                              for frame in frames], dtype=float)
    except (KeyError, TypeError, ValueError):
        return payload
    if samples.shape != (len(frames), 2, 3) or not np.isfinite(samples).all():
        return payload
    material_floor = float(np.median(samples[:, :, 1]))
    result = dict(payload)
    result['renderFloorY'] = material_floor
    result['renderFloorSource'] = 'verified_forefoot_pivots'
    # Preserve canonical labels; the calibrated height is the same for both sides.
    evidence = result.get('sourceFootSupportEvidence')
    body_support = evidence.get('bodySupport') if isinstance(evidence, dict) else None
    coplanar_groups = body_support.get('coplanarGroups') if isinstance(body_support, dict) else None
    if isinstance(coplanar_groups, list):
        new_groups = []
        changed = False
        for group in coplanar_groups:
            if (isinstance(group, dict)
                    and set(group.get('joints') or ()) in ({'left_foot'}, {'right_foot'})
                    and group.get('planeOffsetMeters') == floor):
                new_group = dict(group)
                new_group['planeOffsetMeters'] = material_floor
                new_groups.append(new_group)
                changed = True
            else:
                new_groups.append(group)
        if changed:
            new_body_support = dict(body_support)
            new_body_support['coplanarGroups'] = new_groups
            new_evidence = dict(evidence)
            new_evidence['bodySupport'] = new_body_support
            result['sourceFootSupportEvidence'] = new_evidence
    return result


def _place_inferred_ground_contact_floor(payload, *, up, points, masks, surface_kind):
    """Attach an inferred scene gauge without inventing observed floor facts."""
    if up is None or points is None:
        return payload
    from ...ground_contact_plane import infer_ground_contact_plane
    plane = infer_ground_contact_plane(points, up=up, contact_masks=masks,
                                       surface_kind=surface_kind)
    if not plane.get('resolved'):
        return payload
    result = dict(payload)
    result['renderFloorY'] = plane['offsetMeters']
    result['renderFloorSource'] = plane['provenance']
    result['renderFloorProvenance'] = {
        'authority': plane['authority'],
        'provenance': plane['provenance'],
        'observedFloorHeight': False,
        'surfaceKind': plane['surfaceKind'],
        'pointCount': plane['pointCount'],
        'normal': plane['normal'],
    }
    return result


def materialize_visible_contact_support(evidence, *, frame_count=None):
    """Materialize a verified per-frame visible sole-contact review.

    A source-bound visible review owns only the *lowest visible surface*: the
    foot is on the ground for that frame, but the review explicitly does not
    assert horizontal stationarity, sole flatness or heel height. Each contact
    is therefore published as a one-frame ``verticalOnly`` rolling contact.
    The native material binder selects the actual lowest shoe point for that
    frame, so a toe pivot, a heel pivot and a lateral side-of-foot tilt all use
    the same generic constraint and keep the source foot orientation.

    The review must be verified against the exact source video. Contradictory
    derived foot contacts are replaced by this direct per-frame pixel evidence;
    non-foot and ankle-restraint rows are preserved.
    """
    if not isinstance(evidence, dict):
        return 0
    review = evidence.get('visibleContactEvidence')
    if not isinstance(review, dict):
        return 0
    verification = review.get('verification') or {}
    if verification.get('passed') is not True:
        return 0
    digest = str(evidence.get('sourceVideoSha256') or '').casefold()
    if (not digest
            or str(review.get('sourceVideoSha256') or '').casefold() != digest):
        return 0
    feet = review.get('feet') or {}
    states_by_side = {}
    for side in ('left', 'right'):
        states = ((feet.get(side) or {}).get('states')
                  if isinstance(feet.get(side), dict) else None)
        if not isinstance(states, (list, tuple)) or not states:
            return 0
        states_by_side[side] = [str(state).casefold() for state in states]
    if any(len(states) != len(states_by_side['left'])
           for states in states_by_side.values()):
        return 0
    native_count = len(states_by_side['left'])
    count = int(frame_count if frame_count is not None else native_count)
    # Readiness may run on the sparse source-pose clock. Reuse the same
    # native-to-fit mapping the foot patch uses so every visible row lands on
    # the fit frame that actually owns it.
    state_indices = evidence.get('_fitFrameStateIndices')
    if (isinstance(state_indices, (list, tuple)) and len(state_indices) == count):
        mapping = []
        for value in state_indices:
            try:
                value = int(value)
            except (TypeError, ValueError, OverflowError):
                value = -1
            mapping.append(value)
    elif native_count == count:
        mapping = list(range(count))
    else:
        return 0
    superseded = 0
    for key in ('contacts', 'supportContacts'):
        rows = evidence.get(key)
        if not isinstance(rows, list):
            continue
        kept = []
        for row in rows:
            if (isinstance(row, dict)
                    and str(row.get('jointName') or '').endswith('_foot')):
                superseded += 1
                continue
            kept.append(row)
        rows[:] = kept
    contacts = evidence.setdefault('contacts', [])
    added = 0
    for side, states in states_by_side.items():
        for index, native_index in enumerate(mapping):
            if not 0 <= native_index < len(states):
                continue
            state = states[native_index]
            if state not in {'grounded_lowest_surface', 'toe_only'}:
                continue
            contacts.append({
                'jointName': f'{side}_foot',
                'supportKind': 'observed_visible_contact',
                'contactState': 'full_sole',
                'contactMotion': 'rolling',
                'surfaceKind': 'ground',
                'verticalOnly': True,
                'startFrame': index,
                'endFrame': index,
                '_fitFrameBounds': [index, index],
                '_fitFrameCount': count,
                'sourceVideoSha256': review['sourceVideoSha256'],
                'visibleContactState': state,
                'visibleContactSource': 'verified_source_video_pixels',
            })
            added += 1
    evidence['visibleContactSupport'] = {
        'schemaVersion': 1,
        'sourceVideoSha256': review['sourceVideoSha256'],
        'frameCount': count,
        'contactCount': added,
        'supersededFootContactCount': superseded,
        'states': {side: ''.join(
            {'grounded_lowest_surface': 'G', 'toe_only': 'T',
             'unknown': 'U', 'airborne': 'A'}.get(state, '?')
            for state in states)
            for side, states in states_by_side.items()},
        'fitFrameStateIndices': mapping,
        'verification': verification,
        'reviewBasis': review.get('reviewBasis'),
    }
    return added


def materialize_stationary_sole_support(payload, *, _verified_dense_review_rows=None,
                                        _verified_dense_review_rows_out=None):
    """Return rig-side evidence with eligible full-cycle sole support materialized."""
    from ...contact_exposures import contact_frame_bounds
    from ...support_contacts import motion_space_support_evidence
    raw_evidence = motion_space_support_evidence(payload)
    if isinstance(raw_evidence, dict) and 'footPatchEvidence' in raw_evidence:
        evidence = {
            k: (v if k == 'footPatchEvidence' else deepcopy(v))
            for k, v in raw_evidence.items()
        }
    else:
        evidence = deepcopy(raw_evidence)
    dense_rows = _materialize_dense_sole_review_timeline(
        evidence, payload, evidence.get('stationarySoleIntervalReview') or {},
        verified_rows=_verified_dense_review_rows, verified_rows_out=_verified_dense_review_rows_out)
    materialize_timed_visual_contact_points(
        evidence, payload.get('frames'), payload.get('jointNames'),
        ground_contact_mode=payload.get('groundContactMode'))
    review = evidence.get('stationarySoleIntervalReview') or {}
    patch = evidence.get('footPatchEvidence') or {}
    frames_per_chunk = review.get('framesPerChunk')
    if (review.get('sourceVideoSha256')
            and review.get('sourceVideoSha256') == evidence.get('sourceVideoSha256') == patch.get('sourceVideoSha256')
            and review.get('sourceFrameCount', 0) > 0
            and review.get('sourceFrameCount') == patch.get('sourceFrameCount')
            and type(frames_per_chunk) is int and frames_per_chunk == _CONTACT_TIMELINE_FOOT_BATCH_SIZE):
        from ...support_contacts import _contiguous_runs
        for side, finding in (review.get('feet') or {}).items():
            review_has_forefoot = any(value == 'stationary_forefoot_ground'
                                       for value in finding.get('decisions', []))
            review_has_heel_only = 'stationary_heel_ground' in finding.get('decisions', [])
            patch_side = ((patch.get('feet') or {}).get(side) or {})
            heel_unobserved = patch_side.get('pitchReferenceSource') == 'heel_unobserved'
            neutral_forefoot_only = False
            if not (review_has_forefoot or review_has_heel_only or heel_unobserved):
                from ...contact_exposures import _neutral_pitch_forefoot_patch_at_time
                times = patch.get('sourceTimesSec') or []
                states = patch_side.get('states') or []
                neutral_forefoot_only = (
                    len(times) == len(states)
                    and any(str(state).casefold() == 'toe_only'
                            and _neutral_pitch_forefoot_patch_at_time(evidence, side, times[index])
                            for index, state in enumerate(states))
                )
            # A full-sole review still establishes forefoot support when the
            # pose track cannot calibrate heel height. Preserve that support
            # without turning it into a full-sole constraint or heel plane.
            forefoot_only = review_has_forefoot or heel_unobserved or neutral_forefoot_only
            heel_only_support = review_has_heel_only and not (
                review_has_forefoot or heel_unobserved or neutral_forefoot_only)
            if (side not in {'left', 'right'} or finding.get('confirmed') is not True
                    or finding.get('reviewedFrameCount') != review['sourceFrameCount']
                    or not finding.get('decisions')
                    or len(finding['decisions']) != (review['sourceFrameCount'] + frames_per_chunk - 1) // frames_per_chunk
                    or any(value not in {'stationary_full_sole_ground', 'stationary_forefoot_ground',
                                         'stationary_heel_ground'}
                           for value in finding['decisions'])
                    or _stance_has_conflicting_observations(evidence, side, allow_forefoot=forefoot_only)):
                continue
            for key in ('contacts', 'supportContacts'):
                evidence[key] = [contact for contact in evidence.get(key, [])
                                 if (contact.get('supportKind') == 'observed_stationary_ankle_restraint'
                                     or contact.get('jointName') not in {f'{side}_ankle', f'{side}_foot'})]
            contact = {'jointName': f'{side}_foot',
                       'contactState': ('heel_only' if heel_only_support else
                                        'toe_only' if forefoot_only else 'full_sole'),
                       'contactMotion': 'stationary', 'surfaceKind': 'ground',
                       'verticalOnly': heel_only_support,
                       'supportKind': 'observed_source_stance_interval',
                       'sourceVideoSha256': review['sourceVideoSha256'],
                       'sourceFrameCount': review['sourceFrameCount'],
                       'sourceFrameBounds': [0, review['sourceFrameCount'] - 1],
                       'startRatio': 0., 'endRatio': 1.,
                       'anchorGroupId': f'{side}:reviewed-stance:' + (
                           'heel' if heel_only_support else 'toe')}
            mapped = evidence.get('_fitFrameStateIndices')
            if isinstance(mapped, list):
                contact['_fitFrameRuns'] = _contiguous_runs([
                    0 <= index < review['sourceFrameCount'] for index in mapped])
                contact['_fitFrameCount'] = len(mapped)
            evidence.setdefault('contacts', []).append(contact)
            if forefoot_only and not heel_unobserved and not neutral_forefoot_only:
                # Review batches are not physical contact boundaries. Emit
                # only stricter modes than the base contact, over maximal
                # contiguous runs, so native binding cannot re-anchor at
                # every review batch boundary.
                modes = [finding['decisions'][index // frames_per_chunk]
                         for index in range(review['sourceFrameCount'])]
                # A mixed sheet proves continuous forefoot support. Add heel
                # support only at individually verified stationary exposures.
                for row in dense_rows:
                    index = row['sourceFrameIndex']
                    if (row['side'] == side and row['contactState'] == 'full_sole'
                            and row['sourceTrackStationary'] and not row.get('reviewOnly')
                            and modes[index] == 'stationary_forefoot_ground'):
                        modes[index] = 'stationary_full_sole_ground'
                for decision, state in (
                    ('stationary_full_sole_ground', 'full_sole'),
                    ('stationary_heel_ground', 'heel_only'),
                ):
                    for first, last in _contiguous_runs([value == decision for value in modes]):
                        refined = {**contact, 'contactState': state,
                                   'verticalOnly': state == 'heel_only',
                                   'sourceFrameBounds': [first, last],
                                   'startRatio': first / max(1, review['sourceFrameCount'] - 1),
                                   'endRatio': last / max(1, review['sourceFrameCount'] - 1)}
                        if isinstance(mapped, list):
                            refined['_fitFrameRuns'] = _contiguous_runs([
                                first <= index <= last for index in mapped])
                        evidence['contacts'].append(refined)
            if forefoot_only:
                observed = evidence.get('bodySupportObservation') or {}
                if isinstance(observed.get('observation'), dict):
                    observed['observation'][f'{side}Foot'] = 'stationary_forefoot'
    remove_unobserved_torso_support(evidence)
    existing = evidence.get('bodySupport') or {}
    if existing.get('required') and existing.get('status') != 'confirmed':
        return evidence  # New foot evidence cannot resolve missing torso observations.
    count = len(payload.get('frames') or [])
    names = payload.get('jointNames') or []
    patch = evidence.get('footPatchEvidence') or {}
    source_pose_reference = payload.get('sourcePoseCameraReference') or {}
    source_pose = source_pose_reference.get('sourcePose') or {}
    materialize_visible_contact_support(evidence, frame_count=count)
    source_confirmed_sides = set()
    if payload.get('groundContactMode') not in {'intermittent', 'none'}:
        source_confirmed_sides = _confirmed_observed_ground_sole_sides(
            evidence, source_pose, names)
    if patch.get('available') is True:
        corroborated_sides = {
            side for side in ('left', 'right')
            if _has_full_cycle_stationary_sole(evidence, side, count)
        }
        corroborated_sides.update(source_confirmed_sides)
        # Retained source evidence may carry bodySupport anchors materialized by
        # an older cache policy. Recheck them in the fit's motion-space view so
        # direct fitting and source digests cannot bypass the temporal patch
        # gate used by the normal source-preparation path.
        _remove_unverified_materialized_foot_support(evidence, corroborated_sides)
    existing = evidence.get('bodySupport') or {}
    _augment_confirmed_ground_sole_support(
        payload, evidence, source_pose, sides=source_confirmed_sides)
    existing = evidence.get('bodySupport') or {}
    observed = evidence.get('bodySupportObservation') or {}
    answer = validated_body_support_answer(observed)
    if answer is None:
        return evidence
    if count < 7 or not {'left_hip', 'right_hip', 'left_shoulder', 'right_shoulder'}.issubset(names):
        return evidence
    floor = payload.get('renderFloorY')
    if not isinstance(floor, (int, float)) or not np.isfinite(floor):
        return evidence
    sides = []
    existing_soles = {c['joints'][2] for c in existing.get('soleContacts', [])}
    for side in ('left', 'right'):
        if side in source_confirmed_sides:
            if not _body_support_has_complete_ground_sole(existing, side):
                sides.append(side)
            continue
        if f'{side}_foot' in existing_soles:
            continue
        if answer.get(f'{side}Foot') != 'stationary_full_sole' or answer.get(f'{side}FootSurface') != 'ground':
            continue
        contacts = [c for c in observed_stationary_sole_contacts(evidence)
                    if c.get('jointName') == f'{side}_foot']
        if any(('startRatio' in c or 'startFrame' in c) and ('endRatio' in c or 'endFrame' in c)
               and contact_frame_bounds(c, count) == (0, count-1)
               for c in contacts) or (contacts and corroborated_stationary_sole(evidence, side)):
            sides.append(side)
    if not sides:
        return evidence
    medians = {n: np.median([f['joints'][n] for f in payload['frames']], axis=0) for n in names}
    support = deepcopy(existing) if existing else {'required': True, 'status': 'confirmed',
               'source': 'observed_full_cycle_ground_sole_contacts',
               'sourceVideoSha256': observed.get('sourceVideoSha256'),
               'stationaryJoints': [], 'coplanarGroups': [], 'nonPenetrationChains': [], 'soleContacts': []}
    for field in ('stationaryJoints', 'coplanarGroups', 'nonPenetrationChains', 'soleContacts'):
        support.setdefault(field, [])
    affected = {f'{side}_{part}' for side in sides for part in ('ankle', 'foot')}
    groups = []
    for group in support['coplanarGroups']:
        joints = [name for name in group['joints'] if name not in affected]
        if joints:
            groups.append({**group, 'joints': joints})
    support['coplanarGroups'] = groups
    add_ground_sole_contacts(payload, support, medians, sides, evidence=evidence)
    if support['soleContacts']:
        evidence['bodySupport'] = support
    return evidence
