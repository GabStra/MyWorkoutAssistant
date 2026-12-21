"""Project validated support observations into contact claims and receipts."""

from copy import deepcopy
from pathlib import Path

import numpy as np

from ...contracts.support_answers import (
    validated_body_support_answer,
    validated_body_support_contact_timeline,
)


BODY_SUPPORT_ANCHORS = ('pelvis', 'left_shoulder', 'right_shoulder')
NONFOOT_SUPPORT_RECEIPT_SCHEMA_VERSION = 1


def body_support_contact_timeline_completeness(observed, *, expected_video_sha256=None):
    """Return explicit coverage state for one validated contact timeline.

    ``complete`` is ``None`` for legacy timelines that predate explicit coverage
    metadata; absence of that metadata is never treated as proof of coverage.
    Consumers that need whole-timeline proof must either pass
    ``require_complete=True`` to :func:`validated_body_support_contact_timeline`
    or inspect ``complete is True`` here. Row presence proves only that exact
    sample; a missing row must never be read as "no contact" or as no release.
    """
    timeline = (observed.get('contactTimeline', observed)
                if isinstance(observed, dict) else None)
    rows = validated_body_support_contact_timeline(
        observed, expected_video_sha256=expected_video_sha256)
    if rows is None:
        return None
    declared_complete = timeline.get('complete') if isinstance(timeline, dict) else None
    missing = timeline.get('missingSampleIds') if isinstance(timeline, dict) else None
    expected = timeline.get('expectedSampleIds') if isinstance(timeline, dict) else None
    return {
        'complete': declared_complete if type(declared_complete) is bool else None,
        'declared': type(declared_complete) is bool,
        'observedSampleIds': [row['sampleId'] for row in rows],
        'missingSampleIds': list(missing) if isinstance(missing, list) else None,
        'expectedSampleIds': list(expected) if isinstance(expected, list) else None,
        'batchFailures': deepcopy(timeline.get('batchFailures') or [])
                         if isinstance(timeline, dict) else [],
    }


def _has_timed_direct_contact(observed, joint, surface, source_pose=None, *, require_stationary=True):
    rows = validated_body_support_contact_timeline(observed) or []
    matching = [row for row in rows if row.get('jointName') == joint]
    if len(matching) < 2 or any(row.get('contactState') != 'direct_contact'
           or row.get('surface') != surface or row.get('visible') is not True
           or (require_stationary and row.get('sourceTrackStationary') is not True)
           for row in matching):
        return False
    if source_pose is not None:
        reference = source_pose if isinstance(source_pose, dict) else {}
        pose = (reference.get('pose') if isinstance(reference.get('pose'), dict) else reference)
        digest = reference.get('sourceVideoSha256') or pose.get('sourceVideoSha256')
        if not digest or digest != observed.get('sourceVideoSha256'):
            return False
        frames = (pose or {}).get('frames') or []
        if any(row['sourcePoseFrameIndex'] >= len(frames)
               or not isinstance(frames[row['sourcePoseFrameIndex']].get('sourceTimeSec'), (int, float))
               or not abs(float(frames[row['sourcePoseFrameIndex']]['sourceTimeSec'])
                          - row['sourceTimeSec']) <= 1e-6 for row in matching):
            return False
    return len({row['sourceTimeSec'] for row in matching}) >= 2


def observed_body_support_contact_claims(observed, source_pose=None):
    """Return only source-verified (joint locator, support surface) claims."""
    answer = validated_body_support_answer(observed)
    if answer is None:
        return {}
    contacts = {}
    for region, joints in (('pelvis', ('pelvis',)),
                           ('upperBack', ('left_shoulder', 'right_shoulder')),
                           ('head', ('head',))):
        surface = answer.get(f'{region}ContactSurface')
        if answer.get(region) == 'stationary_support':
            contacts.update({joint: surface for joint in joints
                             if _has_timed_direct_contact(observed, joint, surface, source_pose)})
    for side in ('left', 'right'):
        for region, joint_region in (('Hand', 'wrist'), ('Ankle', 'ankle'), ('Knee', 'knee')):
            field = f'{side}{region}'
            joint = f'{side}_{joint_region}'
            if (answer.get(field) == 'stationary_support'
                    and _has_timed_direct_contact(
                        observed, joint, answer.get(f'{field}ContactSurface'), source_pose)):
                contacts[joint] = answer.get(f'{field}ContactSurface')
    return contacts


def _nonfoot_support_receipts(observed, source_pose, joint, surface,
                              source_video_path, track_proof):
    """Create one source-time anchor per validated visible contact sample."""
    rows = [row for row in (validated_body_support_contact_timeline(observed) or [])
            if row.get('jointName') == joint]
    if (len(rows) < 2 or not source_video_path
            or not isinstance(track_proof, dict)
            or track_proof.get('stationary') is not True
            or any(row.get('contactState') != 'direct_contact'
                   or row.get('surface') != surface
                   or row.get('visible') is not True
                   or row.get('sourceTrackStationary') is not True
                   for row in rows)
            or len({float(row['sourceTimeSec']) for row in rows}) < 2):
        return None
    digest = str(observed.get('sourceVideoSha256') or '')
    pose = (source_pose.get('pose') if isinstance(source_pose, dict)
            and isinstance(source_pose.get('pose'), dict) else source_pose) or {}
    frames = pose.get('frames') or []
    facts = []
    for row in rows:
        pose_index = row.get('sourcePoseFrameIndex')
        if (type(pose_index) is not int or pose_index < 0 or pose_index >= len(frames)
                or not isinstance(frames[pose_index].get('sourceTimeSec'), (int, float))
                or abs(float(frames[pose_index]['sourceTimeSec'])
                       - float(row['sourceTimeSec'])) > 1e-6):
            return None
        facts.append({
            'sampleId': str(row['sampleId']),
            'side': row['side'],
            'jointName': row['jointName'],
            'contactState': row['contactState'],
            'surface': row['surface'],
            'visible': row['visible'],
            'sourceTrackStationary': row['sourceTrackStationary'],
            'sourceTimeSec': float(row['sourceTimeSec']),
            'sourceFrameIndex': int(row['sourceFrameIndex']),
            'sourcePoseFrameIndex': int(row['sourcePoseFrameIndex']),
            'sourceFps': float(row['sourceFps']),
        })
    receipts = []
    for fact in facts:
        timestamp = fact['sourceTimeSec']
        frame = frames[fact['sourcePoseFrameIndex']]
        if abs(float(frame['sourceTimeSec']) - timestamp) > 1e-6:
            return None
        receipts.append({
            'schemaVersion': NONFOOT_SUPPORT_RECEIPT_SCHEMA_VERSION,
            'source': 'verified_nonfoot_support_source_rows',
            'sourceVideoSha256': digest,
            'sourceClock': 'video_frame_zero_seconds',
            'jointName': joint,
            'surfaceKind': surface,
            'rowId': fact['sampleId'],
            'row': fact,
            'sourcePoseVideoPath': str(Path(source_video_path).expanduser().resolve()),
            'sourcePoseTrackProof': deepcopy(track_proof),
        })
    return receipts


def _body_support_has_complete_ground_sole(support, side):
    ankle, foot, knee = (f'{side}_ankle', f'{side}_foot', f'{side}_knee')
    stationary = set(support.get('stationaryJoints') or [])
    has_plane = any(
        list(group.get('joints') or []) == [foot]
        and isinstance(group.get('planeOffsetMeters'), (int, float))
        and np.isfinite(group.get('planeOffsetMeters'))
        for group in support.get('coplanarGroups') or []
    )
    has_sole = any(
        {knee, ankle, foot}.issubset(set(contact.get('joints') or []))
        for contact in support.get('soleContacts') or []
    )
    return {ankle, foot}.issubset(stationary) and has_plane and has_sole


def indicated_foot_support_sides(observed):
    """Positive evidence blocks a no-foot exemption even when it cannot prove an anchor."""
    answer = validated_body_support_answer(observed) or {}
    sides = {side for side in ('left', 'right')
             if answer.get(f'{side}Foot') in ('stationary_full_sole', 'stationary_forefoot',
                                               'supported_dorsum')
             or answer.get(f'{side}FootContactContinuity') == 'continuous'}
    for row in validated_body_support_contact_timeline(observed) or ():
        if (row.get('contactRegion') == 'foot' and row.get('side') in ('left', 'right')
                and row.get('contactState') in ('direct_contact', 'full_sole', 'forefoot', 'heel_only')):
            sides.add(row['side'])
    return sides


def observed_body_support_contacts(observed, source_pose=None):
    """Only exact-time visible contact can authorize a persistent anchor."""
    return set(observed_body_support_contact_claims(observed, source_pose))
