"""Verify stationary source tracks and materialize timed visual contacts."""

import hashlib
import json
import numpy as np
from pathlib import Path
from exercise_motion_pkg.support_answers import validated_body_support_contact_timeline


def _enclosing_stationary_contact_anchor(evidence, point, count):
    """Reuse one proven region anchor, never merge competing material identities."""
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact

    digest = point.get('contactTimelineSourceVideoSha256')
    if (not digest or evidence.get('sourceVideoSha256') != digest
            or (evidence.get('footPatchEvidence') or {}).get('sourceVideoSha256') != digest
            or not count or '_fitFrameBounds' not in point):
        return None
    first, last = contact_frame_bounds(point, count)
    if first != last:
        return None
    anchors = set()
    epochs = set()
    roles = {'toe_only': 'forefoot', 'forefoot': 'forefoot', 'full_sole': 'full_sole'}
    for contact in list(evidence.get('contacts') or []) + list(evidence.get('supportContacts') or []):
        if (not isinstance(contact, dict) or contact.get('jointName') != point['jointName']
                or contact.get('supportKind') == 'exact_timed_visual_contact'):
            continue
        start, end = contact_frame_bounds(contact, count)
        runs = contact.get('_fitFrameRuns')
        if not (start <= first <= end) or (
                runs is not None and not any(a <= first <= b for a, b in runs)):
            continue
        # A visible region point has no triangle/barycentric identity. It cannot
        # inherit a more specific material binding merely because times overlap.
        if (contact.get('contactMotion') != 'stationary'
                or contact.get('verticalOnly') is not False
                or not is_stationary_contact(contact)
                or contact.get('contactState') != point['contactState']
                or contact.get('surfaceKind') != point['surfaceKind']
                or not contact.get('anchorGroupId')
                or contact.get('sourceVideoSha256', digest) != digest
                or contact.get('regionRole', roles.get(point['contactState'])) != roles.get(point['contactState'])
                or any(key in contact for key in (
                    'materialPointId', 'materialRegionId', 'triangleIndex', 'barycentric',
                    'materialOffsetLocalMeters', 'materialStationarityEvidence'))
                or not any(key in contact for key in ('startRatio', 'startFrame', '_fitFrameBounds'))):
            return None
        anchors.add(contact['anchorGroupId'])
        epochs.add(contact.get('airborneEpoch'))
    return next(iter(anchors)) if len(anchors) == len(epochs) == 1 else None


def materialize_timed_visual_contact_points(evidence, frames=None, joint_names=None, *,
                                           ground_contact_mode=None):
    """Add exact-time, visible contacts whose point geometry is representable."""
    if not isinstance(evidence, dict):
        return evidence
    if 'supportContacts' not in evidence:
        evidence['_fitGeneratedSupportContactsCollection'] = True
    contacts = evidence.setdefault('supportContacts', [])
    if not isinstance(contacts, list):
        contacts = []
        evidence['supportContacts'] = contacts
    # These rows are derived from the current timeline and fit clock. Never
    # carry them across a rematerialization when either input has changed.
    contacts[:] = [contact for contact in contacts
                   if not (isinstance(contact, dict)
                           and contact.get('supportKind') == 'exact_timed_visual_contact')]
    observed = evidence.get('bodySupportObservation') or {}
    rows = validated_body_support_contact_timeline(observed)
    if rows is None:
        return evidence
    digest = observed.get('sourceVideoSha256')
    mapping = evidence.get('motionSpaceMapping') or {}
    swapped = mapping.get('bilateralAssignment') == 'swapped'
    from exercise_motion_pkg.contact_exposures import (
        _body_exposure_resolver, _PatchTimeIndex, _indistinguishable_forefoot_patch_at_time,
        _neutral_pitch_forefoot_patch_at_time, _source_timeline_mapping_for_payload,
        _observed_full_sole_patch_support_at_time,
    )
    source_timeline_mapping = evidence.get('_fitSourceTimelineMapping')
    if source_timeline_mapping is None:
        source_timeline_mapping = _source_timeline_mapping_for_payload(evidence)
    resolve_exposure = _body_exposure_resolver(source_timeline_mapping, str(digest or '').casefold())
    patch_clock = _PatchTimeIndex(evidence)
    names = set(joint_names or [])
    times = []
    for frame in frames or []:
        if not isinstance(frame, dict) or frame.get('syntheticLoopBridge'):
            times.append(None)
            continue
        try:
            time = float(frame.get('sourceTimeSec'))
        except (TypeError, ValueError, OverflowError):
            times.append(None)
        else:
            times.append(time if np.isfinite(time) else None)
    from exercise_motion_pkg.contracts.ground_mode import ground_contact_mode_allows_floor_support
    allow_ground = ground_contact_mode_allows_floor_support(ground_contact_mode)
    for row in rows:
        # Raised forefoot points keep their source height; a full sole needs a measured plane.
        if (row['visible'] is not True
                or not row['sourceTrackStationary']
                or row.get('reviewOnly') is True
                or row['surface'] not in {'ground', 'raised_surface'}
                or (row['surface'] == 'ground' and not allow_ground)
                or (row['surface'] == 'raised_surface' and row['contactState'] != 'forefoot')
                # Cached heel rows cannot establish material stationarity until
                # the producer and consumer share a verified clock-domain join.
                or row['contactState'] not in {'full_sole', 'forefoot'}):
            continue
        source_side = row['side']
        parent_exposure_time = resolve_exposure(row)
        if parent_exposure_time is None:
            continue
        rig_side = ('right' if source_side == 'left' else 'left') if swapped else source_side
        joint = f'{rig_side}_foot'
        if names and joint not in names:
            continue
        source_foot_patch = ((evidence.get('footPatchEvidence') or {}).get('feet') or {}).get(source_side) or {}
        heel_unobserved = source_foot_patch.get('pitchReferenceSource') == 'heel_unobserved'
        indistinguishable_forefoot = _indistinguishable_forefoot_patch_at_time(
            evidence, source_side, row.get('sourceTimeSec'), clock=patch_clock)
        neutral_pitch_forefoot = _neutral_pitch_forefoot_patch_at_time(
            evidence, source_side, row.get('sourceTimeSec'), clock=patch_clock)
        patch_support = _observed_full_sole_patch_support_at_time(
            evidence, source_side, row.get('sourceTimeSec'), clock=patch_clock)
        point = {
            'jointName': joint,
            'supportKind': 'exact_timed_visual_contact',
            'contactState': ('heel_only' if row['contactState'] == 'heel_only'
                             else 'full_sole' if row['contactState'] == 'full_sole'
                             and not heel_unobserved and not indistinguishable_forefoot
                             and not neutral_pitch_forefoot
                             and patch_support != 'toe_only'
                             else 'toe_only'),
            'contactMotion': 'stationary',
            'surfaceKind': row['surface'],
            'verticalOnly': False,
            'sourceTimeSec': parent_exposure_time,
            'sourceTimeBasis': 'absolute_source_video',
            'contactTimelineSourceTimeSec': row['sourceTimeSec'],
            'contactTimelineParentExposureTimeSec': parent_exposure_time,
            'contactTimelineSourceClock': 'video_frame_zero_seconds',
            'contactTimelineSampleId': row['sampleId'],
            'contactTimelineSourceVideoSha256': digest,
        }
        if times:
            exact = [index for index, time in enumerate(times)
                     if time is not None and abs(time - point['sourceTimeSec']) <= 1e-6]
            if not exact:
                continue
            index = exact[0]
            point['_fitFrameBounds'] = [index, index]
            point['_fitFrameCount'] = len(times)
            anchor = _enclosing_stationary_contact_anchor(evidence, point, len(times))
            if anchor is not None:
                point['anchorGroupId'] = anchor
                point['anchorGroupSource'] = 'unique_enclosing_stationary_region_contact'
        contacts.append(point)
    return evidence


def _verified_source_pose_track_proof(video_path, side, expected_digest):
    """Reopen the canonical pose receipt and recompute its source ankle track."""
    video_path = Path(video_path).expanduser().resolve()
    reference_path = (video_path.parent.parent / 'segment_detection'
                      / 'exact_source_pose_reference.json').resolve()
    try:
        from exercise_motion_pkg.fitting.anatomy.pose_reference import load_verified_source_pose_reference
        reference = load_verified_source_pose_reference(reference_path, video_path)
        if (not isinstance(reference, dict)
                or reference.get('sourceVideoSha256') != expected_digest):
            return None, None
        pose = reference.get('pose') if isinstance(reference.get('pose'), dict) else reference
        frames = pose.get('frames') if isinstance(pose, dict) else None
        if not isinstance(frames, list) or not frames:
            return None, None
        rows = []
        for frame in frames:
            joints = frame.get('joints') or {}
            rows.append({
                'sourceTimeSec': float(frame.get('sourceTimeSec')),
                'joint': joints.get(f'{side}_ankle'),
                'confidence': (frame.get('jointConfidence') or {}).get(f'{side}_ankle'),
            })
        proof = {
            'sourceVideoSha256': expected_digest,
            'jointName': f'{side}_ankle',
            'stationary': stationary_source_track(pose, f'{side}_ankle'),
            'sourcePoseFrameCount': len(frames),
            'sourcePoseReferencePath': str(reference_path),
            'sourcePoseReferenceSha256': hashlib.sha256(reference_path.read_bytes()).hexdigest(),
            'sourcePoseTrackSha256': hashlib.sha256(
                json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
        }
        return proof, pose
    except (OSError, ValueError, TypeError, OverflowError, AttributeError):
        return None, None


def stationary_source_track(source_pose, joint, *, max_leading_gap_ratio=0.15):
    """Reject absent, sparse, moving, or low-confidence source observations."""
    return source_track_stationarity(source_pose, joint, max_leading_gap_ratio=max_leading_gap_ratio) is True


def source_track_stationarity(source_pose, joint, *, max_leading_gap_ratio=0.15):
    """Distinguish a moving track from missing or sparse evidence."""
    from exercise_motion_pkg.fitting.contacts.pose_support import (
        SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
        SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD,
    )
    frames = (source_pose or {}).get('frames') or []
    if len(frames) < 6:
        return None
    key = 'nose' if joint == 'head' else joint
    tracks = []
    spans = []
    for index, frame in enumerate(frames):
        joints = frame.get('joints') or {}
        p = joints.get(key)
        confidence = (frame.get('jointConfidence') or {}).get(key, 1.)
        if (p is not None and confidence >= .5 and np.isfinite(p[:2]).all()
                and (source_pose.get('coordinateSpace') != 'normalized_image_xy'
                     or all(0. <= value <= 1. for value in p[:2]))):
            tracks.append((index, np.asarray(p[:2], dtype=float)))
        if joints:
            points = np.asarray(list(joints.values()), dtype=float)[:, :2]
            spans.append(np.linalg.norm(np.ptp(points, axis=0)))
    if len(tracks) < max(6, .7*len(frames)) or not spans:
        return None
    indexes, points = zip(*tracks)
    if (indexes[0] > max_leading_gap_ratio*len(frames)
            or indexes[-1] < .85*(len(frames)-1)):
        return None
    centers = np.asarray([np.median(chunk, axis=0) for chunk in np.array_split(points, 4)])
    scale = max(float(np.median(spans)), 1e-8)
    return bool(np.isfinite(centers).all()
                and np.linalg.norm(np.ptp(centers, axis=0))/scale
                <= SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD
                and np.linalg.norm(centers[-1]-centers[0])/scale
                <= SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD)
