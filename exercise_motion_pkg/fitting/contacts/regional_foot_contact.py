"""Reconcile contradictory observations of the same visible foot/platform interface."""
from collections import defaultdict, deque
from itertools import groupby

import cv2
import numpy as np

from exercise_motion_pkg.support_stationarity import _verified_source_pose_track_proof
from exercise_motion_pkg.support_answers import validated_body_support_answer, validated_body_support_contact_timeline


def _unchanged_interface(images, ankles):
    """Compare native, fixed coordinates. Never register the shoe to itself across a lift."""
    h, w = images[0].shape
    points = np.asarray(ankles, dtype=float)[:, :2] * [w, h]
    if not np.isfinite(points).all():
        return None
    x, y = np.rint(np.median(points, axis=0)).astype(int)
    # Use the same context below the ankle as the regional observation crop.
    radius, depth = round(w * .075), round(h * .13)
    if (min(radius, depth) < 16 or x < radius or x + radius > w or y < 0 or y + depth > h
            or np.max(np.abs(points - [x, y])) > min(radius, depth) / 8):
        return None
    patches = [image[y:y + depth, x - radius:x + radius] for image in images]
    # Require detail at the targeted ankle, not just texture elsewhere in the scene.
    if any(p[:depth // 2, radius // 2:radius + radius // 2].std() < 16 for p in patches):
        return None
    minimum, peak = 1., 0.
    for patch in patches[1:-1]:
        for anchor in (patches[0], patches[-1]):
            minimum = min(minimum, float(cv2.matchTemplate(
                patch, anchor, cv2.TM_CCOEFF_NORMED)[0, 0]))
            # Check local changes too: a toe lift can be tiny relative to the background.
            delta = cv2.absdiff(patch, anchor).astype(np.float32)
            peak = max(peak, float(cv2.blur(delta, (5, 5)).max()))
    if minimum < .995 or peak > 16:
        return None
    return dict(cropXYWH=[int(x - radius), int(y), 2 * radius, depth],
                minCorrelation=minimum, maxLocalDifference=peak)


def _intervals(video, reference, observed, rows):
    answer = validated_body_support_answer(observed) or {}
    for side in ('left', 'right'):
        foot = side + 'Foot'
        if (answer.get(foot) != 'stationary_full_sole'
                or answer.get(foot + 'Surface') != 'raised_surface'
                or answer.get(foot + 'SurfaceMotion') != 'stationary'
                or answer.get(foot + 'ContactContinuity') != 'continuous'):
            continue
        samples = [r for r in rows if r['side'] == side and r.get('contactRegion') == 'foot'
                   and r['landmark'] == 'region']
        if not any(r['contactState'] == 'no_contact' for r in samples):
            continue
        proof, pose = _verified_source_pose_track_proof(video, side, observed['sourceVideoSha256'])
        if (not proof or not proof['stationary']
                or pose.get('frames') != reference.get('pose', reference).get('frames')):
            continue
        frames = pose['frames']
        if len(samples) != len(frames) or any(
                r['sourceFrameIndex'] != i or r['sourcePoseFrameIndex'] != i
                or abs(r['sourceTimeSec'] - frame['sourceTimeSec']) > 1e-6
                or r.get('effectiveVisibility') != 'visible'
                or (r['contactState'], r['surface']) not in {
                    ('direct_contact', 'raised_surface'), ('no_contact', 'none')}
                for i, (r, frame) in enumerate(zip(samples, frames))):
            continue
        for state, group in groupby(samples, lambda r: r['contactState']):
            if state != 'no_contact':
                continue
            disputed = list(group)
            first, last = disputed[0]['sourceFrameIndex'] - 1, disputed[-1]['sourceFrameIndex'] + 1
            # At most one four-panel request, bounded by two direct observations.
            if first < 0 or last >= len(samples) or len(disputed) > 4:
                continue
            ankles = [f['joints'].get(side + '_ankle') for f in frames[first:last + 1]]
            if all(a is not None and len(a) >= 2 for a in ankles):
                yield samples[first:last + 1], ankles, proof['sourcePoseTrackSha256']


def reconcile_regional_foot_contacts(video, reference, observed):
    """Keep immutable model receipts. Derive only point decisions with independent image proof."""
    timeline = observed['contactTimeline']
    if not isinstance(timeline, dict) or not isinstance(timeline.get('samples'), list):
        return timeline
    if not any(isinstance(r, dict) and r.get('contactRegion') == 'foot'
               and r.get('rawContactState', r.get('contactState')) == 'no_contact'
               for r in timeline['samples']):
        return timeline
    # A retained derivation is not a new independent observation.
    if any(isinstance(r, dict) and 'regionalContactReconciliation' in r for r in timeline['samples']):
        samples = []
        for row in timeline['samples']:
            if isinstance(row, dict) and 'regionalContactReconciliation' in row:
                row = dict(row)
                row.pop('regionalContactReconciliation')
                row.update(contactState=row.pop('rawContactState', 'unknown'),
                           surface=row.pop('rawContactSurface', 'unknown'))
            samples.append(row)
        timeline = {**timeline, 'samples': samples}
        observed = {**observed, 'contactTimeline': timeline}
    if not isinstance(reference, dict) or not reference.get('sourceVideoSha256'):
        return timeline
    rows = validated_body_support_contact_timeline(
        observed, expected_video_sha256=reference.get('sourceVideoSha256'), require_complete=True)
    intervals = list(_intervals(video, reference, observed, rows or []))
    if not intervals:
        return timeline
    needed = {r['sourceFrameIndex'] for group, _, _ in intervals for r in group}
    ending = defaultdict(list)
    for group, ankles, track in intervals:
        ending[group[-1]['sourceFrameIndex']].append((group, ankles, track))
    images = deque(maxlen=max(len(group) for group, _, _ in intervals))
    resolved = {}
    capture = cv2.VideoCapture(str(video))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not np.isfinite(fps) or any(abs(r['sourceFps'] - fps) > 1e-6 for r in rows):
            return timeline
        for index in range(max(needed) + 1):
            if not capture.grab():
                return timeline
            if index in needed:
                ok, image = capture.retrieve()
                if not ok:
                    return timeline
                images.append(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
                for group, ankles, track in ending[index]:
                    match = _unchanged_interface(list(images)[-len(group):], ankles)
                    if match:
                        receipt = dict(**match, sourceVideoSha256=observed['sourceVideoSha256'],
                                       sourcePoseTrackSha256=track, method='fixed_interface_comparison_v1',
                                       anchors=[group[0]['sampleId'], group[-1]['sampleId']])
                        resolved.update((r['sampleId'], receipt) for r in group[1:-1])
    finally:
        capture.release()
    if not resolved:
        return timeline
    return {**timeline, 'samples': [
        {**r, 'rawContactState': r['contactState'], 'rawContactSurface': r['surface'],
         'contactState': 'direct_contact', 'surface': 'raised_surface',
         'regionalContactReconciliation': resolved[r['sampleId']]}
        if r['sampleId'] in resolved else r for r in timeline['samples']]}
