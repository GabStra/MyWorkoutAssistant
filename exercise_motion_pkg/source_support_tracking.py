"""Measure support travel and carried-hand motion without rewriting pose landmarks."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

POLICY_VERSION = 3
FOOT_MATERIAL_POLICY_VERSION = 11
MIN_MATERIAL_CORNERS_PER_PATCH = 3
MIN_MATERIAL_PATCH_SPREAD_EIGENVALUE_PX2 = 0.5

# A shoe contact region may be approximate under a rolling/pivoting foot: the
# named ground-facing patch keeps a stationary material point while the rest of
# the shoe lifts or rotates. These maps connect the observed contact state to the
# anatomical region that owns the measurement and to the texture patches that
# must stay identifiable. They are region labels, never world-XYZ claims.
FOOT_MATERIAL_REGION_ROLES = {
    'full_sole': 'full_sole',
    'toe_only': 'forefoot',
    'forefoot': 'forefoot',
    'heel_only': 'heel',
}
FOOT_MATERIAL_REGION_PARTS = {
    'full_sole': ('heel', 'toe'),
    'forefoot': ('toe',),
    'heel': ('heel',),
}


def foot_material_region_role(contact_state):
    """Map a dense contact state to the region a material measurement owns."""
    return FOOT_MATERIAL_REGION_ROLES.get(str(contact_state or '').casefold())


def material_episode_scene_registered(episode):
    """Return whether the region's tracked shoe patches were scene-registered.

    A full-sole episode needs both heel and toe texture registered. A
    region-only (rolling toe or heel) episode needs only the patch that owns the
    named ground-facing region; the other patch legitimately rotates or lifts.
    """
    if not isinstance(episode, dict):
        return False
    role = str(episode.get('regionRole') or 'full_sole')
    parts = FOOT_MATERIAL_REGION_PARTS.get(role)
    if parts is None:
        return False
    return all(isinstance(episode.get(part), dict)
               and episode[part].get('reference') == 'registered_scene'
               for part in parts)


def _region_states_supported(window_states, region_role):
    """Whether a dense-state window can anchor one anatomical region.

    An explicit airborne frame always disqualifies the window. Unknown frames
    are occlusions, not proof that the named endpoint left the ground, so they
    are tolerated inside an otherwise named region. A full-sole measurement
    still requires every frame to be observed as full_sole.
    """
    if 'airborne' in window_states:
        return False
    if region_role == 'full_sole':
        return bool(window_states) and all(state == 'full_sole' for state in window_states)
    if region_role == 'forefoot':
        return any(state in {'toe_only', 'forefoot', 'full_sole'} for state in window_states)
    if region_role == 'heel':
        return any(state in {'heel_only', 'full_sole'} for state in window_states)
    return False


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def observe_support_relative_tracks(video_path, source_pose, observation, *, cache_dir):
    """Corroborate hip-to-foot travel and check claimed fixed hand contacts.

    Low texture, occlusion, inconsistent tracking or mismatched source bytes leave
    the original detector evidence in charge. Pixel motion is checked against the
    observed source pose. Hand motion uses the scene background and hip-relative
    travel to distinguish a carried implement from an externally fixed support.
    """
    unavailable = {'available': False, 'policyVersion': POLICY_VERSION, 'tracks': {}}
    from .body_support_observation import validated_body_support_answer
    answer = validated_body_support_answer(observation or {})
    if (answer is None
            or (source_pose or {}).get('coordinateSpace') != 'normalized_image_xy'):
        return {**unavailable, 'reason': 'source_support_observation_unavailable'}
    video_path = Path(video_path)
    digest = hashlib.sha256(video_path.read_bytes()).hexdigest()
    if digest != observation.get('sourceVideoSha256'):
        return {**unavailable, 'reason': 'source_identity_mismatch'}
    key = hashlib.sha256(json.dumps(
        [POLICY_VERSION, digest, source_pose, answer], sort_keys=True).encode()).hexdigest()
    cache = Path(cache_dir) / f'pixel-support-{key}.json'
    if cache.is_file():
        try:
            cached = json.loads(cache.read_text(encoding='utf-8'))
            requested_hands = {f'{side}_wrist' for side in ('left', 'right')
                               if answer.get(f'{side}Hand') == 'stationary_support'}
            contact_evidence = (cached.get('stationaryContactEvidence') or {}
                                if isinstance(cached, dict) else {})
            if (isinstance(cached, dict)
                    and isinstance(contact_evidence, dict)
                    and all(isinstance(contact_evidence.get(name), dict)
                            and 'movesWithBody' in contact_evidence[name] for name in requested_hands)):
                return cached
        except (ValueError, OSError):
            pass
    result = _track_support_pixels(video_path, source_pose, answer)
    result.update(policyVersion=POLICY_VERSION, sourceVideoSha256=digest,
                  source='forward_backward_source_pixel_tracks')
    cache.parent.mkdir(parents=True, exist_ok=True)
    from .bake_and_rank import write_json_atomic
    write_json_atomic(cache, result)
    return result


def _track_support_pixels(video_path, pose, answer):
    import cv2

    unavailable = {'available': False, 'tracks': {}}
    frames = pose.get('frames') or []
    if len(frames) < 6:
        return {**unavailable, 'reason': 'insufficient_pose_coverage'}
    capture = cv2.VideoCapture(str(video_path))
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        ok, image = capture.read()
        if not ok or not np.isfinite(fps) or fps <= 0 or count/fps > 30.:
            return {**unavailable, 'reason': 'source_decode_or_duration_unavailable'}
        height, width = image.shape[:2]
        axes = np.array([width, height], dtype=float)
        origin = float(pose.get('sourceTimeOriginSec', 0.))
        if abs(float(frames[0]['sourceTimeSec'])-origin) > .5/fps:
            return {**unavailable, 'reason': 'source_start_observation_missing'}
        first = frames[0]
        joints = first.get('joints') or {}
        confidence = first.get('jointConfidence') or {}
        centers = ('left_hip', 'right_hip')
        supports = [f'{side}_ankle' for side in ('left', 'right')
                    if answer.get(f'{side}Foot') == 'stationary_full_sole'
                    and answer.get(f'{side}FootSurface') == 'ground']
        hands = [f'{side}_wrist' for side in ('left', 'right')
                 if answer.get(f'{side}Hand') == 'stationary_support']
        if not all(n in joints and confidence.get(n, 0.) >= .65 for n in centers):
            return {**unavailable, 'reason': 'hip_observation_unavailable'}
        supports = [n for n in supports if n in joints and confidence.get(n, 0.) >= .65]
        hands = [n for n in hands if n in joints and confidence.get(n, 0.) >= .65]
        if not supports and not hands:
            return {**unavailable, 'reason': 'support_observation_unavailable'}
        observed_points = np.array([p[:2] for p in joints.values()], dtype=float)*axes
        body_span = float(np.linalg.norm(np.ptp(observed_points, axis=0)))
        radius = max(10, round(.05*body_span))
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        groups = {}
        group_definitions = [('hips', centers), *((n, (n,)) for n in supports + hands)]
        if hands:
            group_definitions.append(('background', ()))
        for group, names in group_definitions:
            mask = np.zeros_like(gray)
            if names:
                for name in names:
                    point = np.asarray(joints[name][:2])*axes
                    cv2.circle(mask, tuple(point.astype(int)), radius, 255, -1)
            else:
                mask[:] = 255
                # Keep tracking windows around body patches out of the scene reference.
                low = np.floor(observed_points.min(axis=0) - 2 * radius).astype(int)
                high = np.ceil(observed_points.max(axis=0) + 2 * radius).astype(int)
                cv2.rectangle(mask, tuple(low), tuple(high), 0, -1)
            features = cv2.goodFeaturesToTrack(gray, 30, .01, 3, mask=mask)
            if features is None or len(features) < 6:
                continue
            groups[group] = {'points': features, 'initial': features.copy(),
                             'valid': np.ones(len(features), dtype=bool),
                             'origin': (np.mean([joints[n][:2] for n in names], axis=0)*axes
                                        if names else np.zeros(2))}
        if 'hips' not in groups and not hands:
            return {**unavailable, 'reason': 'hip_texture_unavailable'}
        tracks = {n: [] for n in supports if n in groups}
        hand_positions = {n: [] for n in hands}
        hand_body_relative_positions = {n: [] for n in hands}
        hip_center_observed = 0
        samples = {int(round((float(f['sourceTimeSec'])-origin)*fps)): f for f in frames}
        for index in range(count):
            if index:
                ok, image = capture.read()
                if not ok:
                    return {**unavailable, 'reason': 'incomplete_source_decode'}
                current_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                for data in groups.values():
                    moved, status, _ = cv2.calcOpticalFlowPyrLK(gray, current_gray, data['points'], None)
                    if moved is None or status is None or not np.isfinite(moved).all():
                        data['valid'][:] = False
                        continue
                    back, back_status, _ = cv2.calcOpticalFlowPyrLK(current_gray, gray, moved, None)
                    if back is None or back_status is None:
                        data['valid'][:] = False
                        continue
                    data['valid'] &= ((status[:, 0] == 1) & (back_status[:, 0] == 1)
                                      & (np.linalg.norm(back-data['points'], axis=2)[:, 0] < 1.))
                    data['points'] = moved
                gray = current_gray
            frame = samples.get(index)
            if frame is None:
                continue
            positions = {}
            for group, data in groups.items():
                valid = data['valid']
                if valid.sum() < max(6, .7*len(valid)):
                    continue
                displacements = (data['points']-data['initial'])[valid, 0]
                displacement = np.median(displacements, axis=0)
                deviations = np.linalg.norm(displacements-displacement, axis=1)
                if group == 'background':
                    # Moving limbs can occlude a few initially clear scene features.
                    inliers = deviations <= max(1., .01 * body_span)
                    if inliers.sum() >= max(6, .7 * len(valid)):
                        positions[group] = np.median(displacements[inliers], axis=0)
                    continue
                if np.percentile(deviations, 90) > max(1., .01*body_span):
                    continue
                names = centers if group == 'hips' else (group,)
                pose_joints = frame.get('joints') or {}
                if not all(n in pose_joints and (frame.get('jointConfidence') or {}).get(n, 0.) >= .65 for n in names):
                    continue
                point = data['origin']+displacement
                pose_point = np.mean([pose_joints[n][:2] for n in names], axis=0)*axes
                if np.linalg.norm(point-pose_point) <= .08*body_span:
                    positions[group] = point
            if 'background' in positions:
                for name, rows in hand_positions.items():
                    if name in positions:
                        rows.append(positions[name] - positions['background'])
                        pose_joints = frame.get('joints') or {}
                        if all(n in pose_joints and (frame.get('jointConfidence') or {}).get(n, 0.) >= .65
                               for n in centers):
                            body_center = np.mean([pose_joints[n][:2] for n in centers], axis=0) * axes
                            hand_body_relative_positions[name].append(positions[name] - body_center)
            if 'hips' in positions:
                hip_center_observed += 1
                for name in tracks:
                    if name in positions:
                        tracks[name].append({'sourceTimeSec': float(frame['sourceTimeSec']),
                                             'sourceDelta': ((positions['hips']-positions[name])/height).tolist()})
        # Partial tracking cannot silently replace the rest with stationary data.
        # Keep coverage counts for diagnosis while withholding incomplete tracks.
        coverage = {name: {'observed': len(rows), 'expected': len(frames)}
                    for name, rows in tracks.items()}
        tracks = {name: rows for name, rows in tracks.items() if len(rows) == len(frames)}
        stationary_contacts = {}
        for name, rows in hand_positions.items():
            complete = len(rows) == len(frames)
            travel = float(np.linalg.norm(np.ptp(rows, axis=0))) if len(rows) >= 6 else None
            limit = max(1., .01 * body_span)
            body_rows = hand_body_relative_positions[name]
            body_relative_travel = (float(np.linalg.norm(np.ptp(body_rows, axis=0)))
                                    if len(body_rows) == len(rows) and len(rows) >= 6 else None)
            stationary_contacts[name] = {
                'available': complete or (travel is not None and travel > limit),
                'passed': complete and travel <= limit,
                'observedFrameCount': len(rows), 'expectedFrameCount': len(frames),
                'maximumImageTravelPixels': travel, 'limitPixels': limit,
                'maximumBodyRelativeTravelPixels': body_relative_travel,
                'movesWithBody': (travel > limit and body_relative_travel <= 2 * limit
                                  if travel is not None and body_relative_travel is not None else None),
                'reference': 'tracked_scene_background',
            }
        available = bool(tracks) or any(row['available'] for row in stationary_contacts.values())
        return {'available': available, 'tracks': tracks,
                'stationaryContactEvidence': stationary_contacts,
                'hipCenterCoverage': {'observed': hip_center_observed,
                                      'expected': len(frames)},
                'trackCoverage': coverage,
                'reason': None if available else 'pixel_track_coverage_incomplete'}
    finally:
        capture.release()


def _track_material_seeds_fb(seeds, images, masks, seed_index, cv2):
    """Track seed points forward and backward; require mask identity and 2D spread."""
    if seeds is None or len(seeds) == 0:
        return None, 0
    tracks = np.zeros((len(images), len(seeds), 1, 2), np.float32)
    tracks[seed_index] = seeds
    valid = np.ones(len(seeds), bool)
    for direction in (-1, 1):
        points = seeds.copy()
        for index in range(seed_index+direction, len(images) if direction > 0 else -1, direction):
            previous = index-direction
            moved, status, _ = cv2.calcOpticalFlowPyrLK(
                images[previous], images[index], points, None, winSize=(21, 21), maxLevel=3)
            back, back_status, _ = (
                cv2.calcOpticalFlowPyrLK(
                    images[index], images[previous], moved, None, winSize=(21, 21), maxLevel=3)
                if moved is not None else (None, None, None))
            if moved is None or back is None or status is None or back_status is None:
                return None, 0
            xy = np.rint(moved[:, 0]).astype(int)
            inside = (
                (xy[:, 0] >= 0) & (xy[:, 0] < images[index].shape[1])
                & (xy[:, 1] >= 0) & (xy[:, 1] < images[index].shape[0]))
            identity = np.zeros(len(seeds), bool)
            # Material identity was assigned at the clean seed exposure.
            # Joint jitter must not relabel a tracked corner between halves.
            whole_shoe = masks[index]
            identity[inside] = whole_shoe[xy[inside, 1], xy[inside, 0]] > 0
            valid &= (
                (status[:, 0] == 1) & (back_status[:, 0] == 1)
                & (np.linalg.norm(back-points, axis=2)[:, 0] < 1.) & identity)
            tracks[index] = moved
            points = moved
    selected = tracks[:, valid]
    surviving = int(valid.sum())
    if selected.shape[1] < MIN_MATERIAL_CORNERS_PER_PATCH:
        return None, surviving
    centered = selected[seed_index, :, 0]-selected[seed_index, :, 0].mean(axis=0)
    if np.linalg.eigvalsh(centered.T@centered/len(centered))[0] < MIN_MATERIAL_PATCH_SPREAD_EIGENVALUE_PX2:
        return None, surviving
    return selected, surviving


def _dense_gradient_grid_seeds(image, mask, cv2, *, min_gradient=8.0, stride=2, max_seeds=40):
    """Select textured grid pixels inside ``mask`` when sparse corners are too scarce."""
    gx = cv2.Sobel(image, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(image, cv2.CV_32F, 0, 1, ksize=3)
    grad = cv2.magnitude(gx, gy)
    ys, xs = np.nonzero(mask > 0)
    if ys.size == 0:
        return None
    on_grid = ((ys % stride) == 0) & ((xs % stride) == 0)
    ys, xs = ys[on_grid], xs[on_grid]
    if ys.size == 0:
        return None
    strengths = grad[ys, xs]
    keep = strengths >= float(min_gradient)
    ys, xs, strengths = ys[keep], xs[keep], strengths[keep]
    if ys.size < MIN_MATERIAL_CORNERS_PER_PATCH:
        return None
    if ys.size > max_seeds:
        order = np.argsort(strengths)[::-1][:max_seeds]
        ys, xs = ys[order], xs[order]
    return np.stack([xs, ys], axis=1).astype(np.float32)[:, None, :]


def _material_identity_tracks(images, joints, side, scale, cv2, diagnostics=None, *,
                              parts=('heel', 'toe')):
    """Track the same visible shoe features both ways; anatomy only bounds identity."""
    masks = []
    shoe_axes = []
    visibility = []
    for image, row in zip(images, joints):
        ankle, heel, toe = [np.asarray(row[f'{side}_{part}']['image'][:2])*scale
                            for part in ('ankle', 'heel', 'toe')]
        vector = toe-heel
        length = float(np.linalg.norm(vector))
        mask = np.zeros_like(image)
        cv2.fillConvexPoly(mask, cv2.convexHull(np.rint([ankle, heel, toe]).astype(np.int32)), 255)
        margin = max(2, int(round(.15*length)))
        mask = cv2.dilate(mask, np.ones((2*margin+1, 2*margin+1), np.uint8))
        masks.append(mask)
        shoe_axes.append((heel, vector, length))
        # Prefer the exposure whose independently observed hands are farthest
        # from the shoe. This selects visibility, never low measured motion.
        hands = [np.asarray(point['image'][:2])*scale for name, point in row.items()
                 if ('wrist' in name or 'hand' in name) and point.get('confidence', 0.) >= .8
                 and isinstance(point.get('image'), list) and len(point['image']) >= 2]
        visibility.append(min((np.linalg.norm(hand-point) for hand in hands
                               for point in (heel, toe)), default=0.)/max(length, 1e-12))
    seed_index = int(np.argmax(visibility))
    # Only the seed assigns a corner to heel/toe. Subsequent frames use
    # the union, which is the original dilated mask on every finite axis.
    heel, vector, length = shoe_axes[seed_index]
    yy, xx = np.ogrid[:images[seed_index].shape[0], :images[seed_index].shape[1]]
    along = ((xx-heel[0])*vector[0]+(yy-heel[1])*vector[1])/max(length**2, 1e-12)
    seed_masks = {name: np.where(region, masks[seed_index], 0).astype(np.uint8)
                  for name, region in [('heel', along <= .5), ('toe', along > .5)]}
    if diagnostics is not None:
        diagnostics['seedFrameOffset'] = seed_index
        diagnostics['parts'] = {}
    groups = {}
    for name in parts:
        method = 'good_features_to_track_fb'
        seeds = cv2.goodFeaturesToTrack(images[seed_index], maxCorners=40,
                                       qualityLevel=.01, minDistance=2, mask=seed_masks[name])
        selected, surviving = _track_material_seeds_fb(seeds, images, masks, seed_index, cv2)
        if selected is None:
            grid_seeds = _dense_gradient_grid_seeds(images[seed_index], seed_masks[name], cv2)
            grid_selected, grid_surviving = _track_material_seeds_fb(
                grid_seeds, images, masks, seed_index, cv2)
            if grid_selected is not None:
                seeds, selected, surviving = grid_seeds, grid_selected, grid_surviving
                method = 'dense_gradient_grid_fb'
        if diagnostics is not None:
            diagnostics['parts'][name] = {
                'seedFeatureCount': 0 if seeds is None else len(seeds),
                'fullIntervalIdentityFeatureCount': surviving,
                'trackingMethod': method,
            }
        if selected is None:
            return None
        groups[name] = {'available': True, 'points': selected[0], 'initial': selected[0].copy(),
                        'valid': np.ones(selected.shape[1], bool), 'positions': [],
                        'validFeatureCounts': [], 'consensusPassed': True,
                        'identityTracks': selected, 'seedFrameOffset': seed_index,
                        'trackingMethod': method}
    return groups


def observe_foot_material_episodes(
        video_path, observations, patch_evidence, episodes, *, cache_dir):
    """Measure exact-window shoe-material motion for caller-proposed support regions.

    This corroborates a contact proposal; it never creates a contact or changes
    the detector's contact-state labels. Each result requires independent,
    fully covered region texture tracks. Full-sole stationarity additionally
    requires both heel and toe patches and a stable heading vector.
    """
    from .camera_stability import (
        CAMERA_STABILITY_PERSON_MASK_PADDING_RATIO,
        estimate_background_camera_transform,
    )
    video_path = Path(video_path)
    episodes = [dict(row) for row in (episodes or []) if isinstance(row, dict)]
    unavailable = {
        'available': False, 'policyVersion': FOOT_MATERIAL_POLICY_VERSION,
        'source': 'forward_backward_heel_toe_material_tracks', 'episodes': [],
    }
    if not video_path.is_file():
        return {**unavailable, 'reason': 'source_video_unavailable'}
    digest = _sha256_file(video_path)
    if (not isinstance(observations, dict)
            or observations.get('available') is not True
            or observations.get('sourceVideoSha256') != digest
            or (patch_evidence or {}).get('sourceVideoSha256') != digest):
        return {**unavailable, 'sourceVideoSha256': digest,
                'reason': 'source_identity_mismatch'}
    if not episodes:
        return {**unavailable, 'sourceVideoSha256': digest,
                'reason': 'no_proposed_full_sole_episodes'}

    observation_digest = hashlib.sha256(json.dumps(
        observations, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if (not isinstance(patch_evidence, dict)
            or patch_evidence.get('available') is not True
            or patch_evidence.get('sourceTimeBasis') != 'absolute_source_video'):
        return {**unavailable, 'sourceVideoSha256': digest,
                'reason': 'timed_full_sole_patch_evidence_unavailable'}
    foot_states = (patch_evidence.get('feet') or {})
    normalized_episodes = []
    for episode in episodes:
        contact_state = str(episode.get('contactState') or '').casefold()
        normalized_episodes.append({
            'episodeId': episode.get('episodeId'),
            'side': str(episode.get('side') or '').casefold(),
            'contactState': contact_state,
            'regionRole': foot_material_region_role(contact_state),
            'startFrame': episode.get('startFrame'),
            'endFrame': episode.get('endFrame'),
            'startTimeSec': episode.get('startTimeSec'),
            'endTimeSec': episode.get('endTimeSec'),
            'maximumDisplacementPixels': episode.get('maximumDisplacementPixels'),
        })
    cache_key = hashlib.sha256(json.dumps([
        FOOT_MATERIAL_POLICY_VERSION, digest, observation_digest,
        'bidirectional_per_frame_material_identity',
        (patch_evidence or {}).get('sourceTimeOriginSec', 0.),
        (patch_evidence or {}).get('sourceFps'),
        (patch_evidence or {}).get('sourceTimesSec'),
        foot_states, normalized_episodes,
    ], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    cache = Path(cache_dir) / f'foot-material-{cache_key}.json'
    if cache.is_file():
        try:
            cached = json.loads(cache.read_text(encoding='utf-8'))
            if (cached.get('sourceVideoSha256') == digest
                    and cached.get('observationDigest') == observation_digest
                    and cached.get('episodeIdentity') == normalized_episodes):
                return cached
        except (ValueError, OSError):
            pass

    result = {
        **unavailable,
        'sourceVideoSha256': digest,
        'observationDigest': observation_digest,
        'episodeIdentity': normalized_episodes,
        'episodes': [],
    }
    try:
        import cv2
    except ImportError:
        return {**result, 'reason': 'opencv_unavailable'}
    frames = observations.get('frames') or []
    if not frames:
        return {**result, 'reason': 'landmark_observations_unavailable'}
    capture = cv2.VideoCapture(str(video_path))
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if (not capture.isOpened() or not np.isfinite(fps) or fps <= 0.
                or frame_count != len(frames)
                or (int(observations.get('imageWidth') or 0),
                    int(observations.get('imageHeight') or 0)) != (width, height)
                or abs(float(observations.get('fps') or 0.) - fps) > max(1e-6, fps * 1e-4)):
            return {**result, 'reason': 'source_clock_or_image_geometry_mismatch'}
        try:
            patch_fps = float((patch_evidence or {}).get('sourceFps'))
        except (TypeError, ValueError, OverflowError):
            patch_fps = float('nan')
        try:
            patch_frame_count = ((patch_evidence or {}).get('sourceFrameCount')
                                 if (patch_evidence or {}).get('sourceFrameCount') is None
                                 else int((patch_evidence or {})['sourceFrameCount']))
        except (TypeError, ValueError, OverflowError):
            patch_frame_count = -1
        if (not np.isfinite(patch_fps)
                or abs(patch_fps - fps) > max(1e-6, fps * 1e-4)
                or (patch_frame_count is not None and patch_frame_count != frame_count)):
            return {**result, 'reason': 'patch_source_clock_or_frame_count_mismatch'}
        patch_times = (patch_evidence or {}).get('sourceTimesSec') or []
        observation_origin = float(observations.get('sourceTimeOriginSec') or 0.)
        if ((patch_evidence or {}).get('sourceTimeBasis') != 'absolute_source_video'
                or len(patch_times) != frame_count):
            return {**result, 'reason': 'patch_clock_coverage_mismatch'}
        clock_tolerance = .5 / fps + 1e-7
        try:
            frame_local_times = np.asarray([
                float(frame.get('timeSeconds', float('nan'))) for frame in frames
            ], dtype=float)
            native_times = np.asarray(patch_times, dtype=float)
        except (TypeError, ValueError, OverflowError):
            return {**result, 'reason': 'source_native_clock_mismatch'}
        expected_native_times = observation_origin + frame_local_times
        if (not np.isfinite(frame_local_times).all()
                or not np.isfinite(native_times).all()
                or np.any(np.diff(native_times) <= 0.)
                or np.any(np.abs(frame_local_times - np.arange(frame_count) / fps)
                          > clock_tolerance)
                or np.any(np.abs(native_times - expected_native_times) > clock_tolerance)):
            return {**result, 'reason': 'source_native_clock_mismatch'}

        # Reuse decoded exposures only within this verified video and clock.
        # Avoid predecoding long clips or holding an unbounded frame cache.
        gray_frames = None
        if len(episodes) > 1 and frame_count * width * height <= 128 * 1024**2:
            gray_frames = []
            for frame_index in range(frame_count):
                ok, image = capture.read()
                if not ok or capture.get(cv2.CAP_PROP_POS_FRAMES) != frame_index + 1:
                    gray_frames = None
                    break
                gray_frames.append(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
        for episode in episodes:
            side = str(episode.get('side') or '').casefold()
            start = episode.get('startFrame')
            end = episode.get('endFrame')
            contact_state = str(episode.get('contactState') or '').casefold()
            region_role = foot_material_region_role(contact_state)
            required_parts = FOOT_MATERIAL_REGION_PARTS.get(region_role, ())
            record = {
                'episodeId': episode.get('episodeId'), 'side': side,
                'startFrame': start, 'endFrame': end,
                'contactState': contact_state, 'regionRole': region_role,
                'sourceVideoSha256': digest,
                'source': 'forward_backward_heel_toe_material_tracks',
                'passed': None, 'status': 'unresolved',
            }
            states = ((foot_states.get(side) or {}).get('states')
                      if side in {'left', 'right'} else None)
            if (not required_parts or not isinstance(states, list)
                    or not isinstance(start, int) or not isinstance(end, int)
                    or start < 0 or end >= frame_count or end < start
                    or len(states) != frame_count):
                result['episodes'].append({
                    **record, 'status': 'not_applicable',
                    'reason': 'interval_not_observed_for_region',
                })
                continue
            window_states = [str(state).casefold() for state in states[start:end + 1]]
            if not _region_states_supported(window_states, region_role):
                result['episodes'].append({
                    **record, 'status': 'not_applicable',
                    'reason': 'interval_not_observed_for_region',
                })
                continue
            tolerance = episode.get('maximumDisplacementPixels')
            if (not isinstance(tolerance, (int, float))
                    or not np.isfinite(float(tolerance)) or float(tolerance) <= 0.):
                result['episodes'].append({
                    **record, 'reason': 'material_displacement_tolerance_unavailable',
                })
                continue
            source_start = float(native_times[start])
            source_end = float(native_times[end])
            try:
                requested_start = (float(episode['startTimeSec'])
                                   if 'startTimeSec' in episode else source_start)
                requested_end = (float(episode['endTimeSec'])
                                 if 'endTimeSec' in episode else source_end)
            except (TypeError, ValueError, OverflowError):
                requested_start = requested_end = float('nan')
            if (not np.isfinite(requested_start) or not np.isfinite(requested_end)
                    or abs(requested_start - source_start) > clock_tolerance
                    or abs(requested_end - source_end) > clock_tolerance):
                result['episodes'].append({
                    **record, 'reason': 'episode_clock_mismatch',
                })
                continue
            record.update({
                'sourceStartTimeSec': source_start,
                'sourceEndTimeSec': source_end,
                'maximumDisplacementPixels': float(tolerance),
            })
            if end - start + 1 < 3:
                result['episodes'].append({
                    **record, 'status': 'not_applicable',
                    'reason': 'episode_too_short_for_material_tracking',
                })
                continue
            episode_joints = [(frame.get('joints') or {}) for frame in frames[start:end + 1]]
            material_points = {
                part: [joints.get(f'{side}_{part}') or {} for joints in episode_joints]
                for part in ('ankle', 'heel', 'toe')
            }
            points_observable = all(
                float(point.get('confidence') or 0.) >= .8
                and isinstance(point.get('image'), list)
                and len(point['image']) >= 2
                and np.isfinite(point['image'][:2]).all()
                and all(0. <= float(value) <= 1. for value in point['image'][:2])
                for part in required_parts for point in material_points[part]
            ) and all(
                float(point.get('confidence') or 0.) >= .65
                and isinstance(point.get('image'), list)
                and len(point['image']) >= 2
                and np.isfinite(point['image'][:2]).all()
                and all(0. <= float(value) <= 1. for value in point['image'][:2])
                for point in material_points['ankle']
            )
            if not points_observable:
                result['episodes'].append({
                    **record, 'reason': 'foot_material_landmarks_occluded_or_low_confidence',
                })
                continue
            first_joints = episode_joints[0]
            heel = material_points['heel'][0]
            toe = material_points['toe'][0]
            scale = np.array([width, height], dtype=float)
            heel_xy = np.asarray(heel.get('image'), dtype=float) * scale
            toe_xy = np.asarray(toe.get('image'), dtype=float) * scale
            if (heel_xy.shape != (2,) or toe_xy.shape != (2,)
                    or not np.isfinite(heel_xy).all() or not np.isfinite(toe_xy).all()):
                result['episodes'].append({
                    **record, 'reason': 'heel_toe_landmark_geometry_invalid',
                })
                continue
            foot_vector = toe_xy - heel_xy
            foot_length = float(np.linalg.norm(foot_vector))
            if foot_length < 4.:
                result['episodes'].append({
                    **record, 'reason': 'foot_material_region_too_small',
                })
                continue
            if gray_frames is not None:
                identity_images = gray_frames[start:end+1]
                gray = identity_images[0]
            else:
                ok = capture.set(cv2.CAP_PROP_POS_FRAMES, start)
                decoded, image = capture.read()
                if not ok or not decoded:
                    result['episodes'].append({**record, 'reason': 'episode_frame_decode_failed'})
                    continue
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                identity_images = [gray]
                for _ in range(start+1, end+1):
                    decoded, identity_image = capture.read()
                    if not decoded:
                        break
                    identity_images.append(cv2.cvtColor(identity_image, cv2.COLOR_BGR2GRAY))
            identity_diagnostics = {}
            identity_groups = (_material_identity_tracks(
                identity_images, episode_joints, side, scale, cv2, identity_diagnostics,
                parts=required_parts)
                if len(identity_images) == end-start+1 else None)
            if identity_groups is None:
                result['episodes'].append({**record,
                    'reason': 'foot_material_identity_or_visibility_incomplete',
                    'materialIdentity': identity_diagnostics})
                continue
            material_groups = identity_groups
            if not all(material_groups.get(name, {}).get('available')
                       for name in required_parts):
                result['episodes'].append({
                    **record,
                    'reason': 'region_material_texture_unavailable',
                    **{part: {k: v for k, v in material_groups[part].items()
                              if k not in {'points', 'initial', 'valid', 'positions',
                                           'validFeatureCounts'}}
                       for part in required_parts if part in material_groups},
                })
                continue
            body_points = [
                np.asarray(point.get('image')[:2], dtype=float) * scale
                for point in first_joints.values()
                if isinstance(point, dict) and isinstance(point.get('image'), list)
                and len(point['image']) >= 2 and float(point.get('confidence') or 0.) >= .65
                and np.isfinite(point['image'][:2]).all()
            ]
            body_span = (float(np.linalg.norm(np.ptp(np.asarray(body_points), axis=0)))
                         if len(body_points) >= 3 else float(height))
            consensus_limit = max(1., .01 * body_span)
            scene_points = [
                np.asarray(point['image'][:2], dtype=float) * scale
                for joints in episode_joints for point in joints.values()
                if isinstance(point, dict) and isinstance(point.get('image'), list)
                and len(point['image']) >= 2 and float(point.get('confidence') or 0.) >= .65
                and np.isfinite(point['image'][:2]).all()
            ]
            scene_transforms = [np.eye(2, 3)] if len(scene_points) >= 3 else []
            if scene_transforms:
                lower = np.min(scene_points, axis=0)
                upper = np.max(scene_points, axis=0)
                padding = np.maximum(4., (upper - lower) * CAMERA_STABILITY_PERSON_MASK_PADDING_RATIO)
                scene_mask = np.full_like(gray, 255)
                cv2.rectangle(scene_mask, tuple(np.floor(lower - padding).astype(int)),
                              tuple(np.ceil(upper + padding).astype(int)), 0, -1)
            previous_gray = gray
            for _frame_index in range(start, end + 1):
                if _frame_index > start:
                    current_gray = identity_images[_frame_index - start]
                    if scene_transforms:
                        scene = estimate_background_camera_transform(
                            previous_gray=gray, current_gray=current_gray,
                            previous_mask=scene_mask, current_mask=scene_mask, cv2_module=cv2,
                        )
                        # The shared estimator owns confidence and spatial coverage.
                        if scene.get('status') == 'ok':
                            matrix = cv2.getRotationMatrix2D(
                                (0., 0.), -scene['rotationDegrees'], np.exp(scene['logScaleChange']))
                            matrix[:, 2] = np.array([
                                scene['translationXRatio'], scene['translationYRatio'],
                            ]) * np.hypot(width, height)
                            scene_transforms.append(cv2.invertAffineTransform(matrix))
                        else:
                            scene_transforms.clear()
                    for track in material_groups.values():
                        track['points'] = track['identityTracks'][_frame_index-start]
                    previous_gray = current_gray
                for track in material_groups.values():
                    valid = track['valid']
                    required_features = max(
                        MIN_MATERIAL_CORNERS_PER_PATCH,
                        int(np.ceil(.7 * len(track['initial']))),
                    )
                    if valid.sum() < required_features:
                        track['validFeatureCounts'].append(int(valid.sum()))
                        track['positions'].append(None)
                        continue
                    displacements = (track['points'] - track['initial'])[valid, 0]
                    center = np.median(displacements, axis=0)
                    residual_p90 = float(np.percentile(
                        np.linalg.norm(displacements - center, axis=1), 90))
                    track['consensusPassed'] &= residual_p90 <= consensus_limit
                    track['positions'].append(
                        (track['initial'][:, 0].mean(axis=0) + center).tolist())
                    track['validFeatureCounts'].append(int(valid.sum()))

            metrics = {}
            registered_tracks = {}
            scene_verified = len(scene_transforms) == end - start + 1
            for name, track in material_groups.items():
                positions = [point for point in track['positions'] if point is not None]
                if len(positions) != end - start + 1:
                    metrics[name] = {
                        'available': False,
                        'featureCount': int(len(track['initial'])),
                        'validFrameCount': len(positions),
                        'frameCount': end - start + 1,
                        'coverageRatio': len(positions) / (end - start + 1),
                        'consensusPassed': bool(track['consensusPassed']),
                    }
                    continue
                positions = np.asarray(positions, dtype=float)
                raw_delta = positions - positions[0]
                if scene_verified:
                    positions = np.einsum('fij,fj->fi', scene_transforms,
                                          np.column_stack((positions, np.ones(len(positions)))))
                registered_tracks[name] = positions
                delta = positions - positions[0]
                metrics[name] = {
                    'available': bool(track['consensusPassed']),
                    'featureCount': int(len(track['initial'])),
                    'validFrameCount': len(positions),
                    'frameCount': end - start + 1,
                    'coverageRatio': 1.,
                    'maximumDisplacementPixels': float(np.max(np.linalg.norm(delta, axis=1))),
                    'rangePixels': float(np.linalg.norm(np.ptp(positions, axis=0))),
                    'maximumRawDisplacementPixels': float(np.max(np.linalg.norm(raw_delta, axis=1))),
                    'reference': 'registered_scene' if scene_verified else 'source_image',
                    'consensusP90LimitPixels': consensus_limit,
                    'consensusPassed': bool(track['consensusPassed']),
                }
            # A rolling toe/heel keeps one stationary material point while the
            # patch centroid rotates, so the region gate is the least-moving
            # tracked feature. A full-sole still requires both full-patch
            # centroids and a stable heading.
            for name in required_parts:
                pair = material_groups.get(name) or {}
                tracks_xy = pair.get('identityTracks')
                if (isinstance(tracks_xy, np.ndarray) and tracks_xy.ndim == 4
                        and tracks_xy.shape[0] == end - start + 1):
                    feature_positions = tracks_xy[:, :, 0, :]
                    if scene_verified:
                        # The pivot gate must use the same scene coordinates
                        # as the patch centroid, not raw camera-relative pixels.
                        feature_positions = np.einsum(
                            'fij,fkj->fki', scene_transforms,
                            np.concatenate((
                                feature_positions,
                                np.ones((*feature_positions.shape[:2], 1)),
                            ), axis=2),
                        )
                    per_feature = np.linalg.norm(
                        feature_positions - feature_positions[0], axis=2)
                    feature_delta = feature_positions - feature_positions[0]
                    motion_envelope = np.maximum(consensus_limit, np.percentile(
                        np.linalg.norm(feature_delta - np.median(
                            feature_delta, axis=1)[:, None], axis=2), 90, axis=1))
                    per_feature_max = per_feature.max(axis=0)
                    within = per_feature_max <= float(tolerance)
                    metrics[name] = {
                        **metrics.get(name, {}),
                        'minimumFeatureMaximumDisplacementPixels':
                            float(per_feature_max.min()),
                        'stationaryFeatureCount': int(within.sum()),
                        'stationaryFeatureRatio': float(within.mean()),
                        'motionUncertaintyRadiusPixels': motion_envelope.tolist(),
                    }
            region_part = required_parts[0] if region_role != 'full_sole' else None
            if region_part is not None and metrics.get(region_part, {}).get('coverageRatio') == 1.:
                metrics[region_part]['available'] = True
            region_stationary = None
            if region_part is not None:
                stat = metrics.get(region_part, {})
                region_stationary = bool(
                    int(stat.get('stationaryFeatureCount') or 0) >= 1
                    and float(stat.get('minimumFeatureMaximumDisplacementPixels', float('inf')))
                    <= float(tolerance))
            heel_positions = (material_groups['heel']['positions']
                              if 'heel' in material_groups else [])
            toe_positions = (material_groups['toe']['positions']
                             if 'toe' in material_groups else [])
            heading = {'available': False, 'passed': None}
            if ('heel' in registered_tracks and 'toe' in registered_tracks
                    and len(heel_positions) == end - start + 1
                    and len(toe_positions) == end - start + 1
                    and all(point is not None for point in heel_positions + toe_positions)):
                heel_positions = np.asarray(heel_positions, dtype=float)
                toe_positions = np.asarray(toe_positions, dtype=float)
                heading_vectors = registered_tracks['toe'] - registered_tracks['heel']
                initial_heading = heading_vectors[0]
                heading_length = max(float(np.linalg.norm(initial_heading)), 1e-6)
                vector_delta = heading_vectors - initial_heading
                angles = np.arctan2(
                    initial_heading[0] * heading_vectors[:, 1]
                    - initial_heading[1] * heading_vectors[:, 0],
                    initial_heading @ heading_vectors.T,
                )
                heading = {
                    'available': True,
                    'maximumHeadingChangeDegrees': float(np.max(np.abs(np.rad2deg(angles)))),
                    'maximumHeadingVectorDisplacementPixels': float(
                        np.max(np.linalg.norm(vector_delta, axis=1))),
                    'headingLengthPixels': heading_length,
                    'passed': bool(np.max(np.linalg.norm(vector_delta, axis=1))
                                   <= float(tolerance)),
                }
            # Image motion cannot establish movement relative to the floor.
            if region_role == 'full_sole':
                evidence_complete = bool(
                    scene_verified
                    and all(metrics.get(name, {}).get('available') for name in ('heel', 'toe'))
                    and heading.get('available'))
                passed = bool(
                    evidence_complete and heading.get('passed')
                    and all(metrics[name]['maximumDisplacementPixels'] <= float(tolerance)
                            for name in ('heel', 'toe')))
                failure_reason = 'material_motion_exceeds_stationary_tolerance'
            else:
                evidence_complete = bool(
                    scene_verified and metrics.get(region_part, {}).get('available'))
                passed = bool(evidence_complete and region_stationary)
                failure_reason = 'region_material_motion_exceeds_stationary_tolerance'
            base_timed = []
            if ((len(heel_positions) == end - start + 1
                 and all(point is not None for point in heel_positions))
                    or (len(toe_positions) == end - start + 1
                        and all(point is not None for point in toe_positions))):
                for offset in range(end - start + 1):
                    sample = {'sourceTimeSec': float(native_times[start + offset])}
                    if (len(heel_positions) == end - start + 1
                            and heel_positions[offset] is not None):
                        sample['heelCenterPx'] = np.asarray(
                            heel_positions[offset], dtype=float).tolist()
                    if (len(toe_positions) == end - start + 1
                            and toe_positions[offset] is not None):
                        sample['toeCenterPx'] = np.asarray(
                            toe_positions[offset], dtype=float).tolist()
                    base_timed.append(sample)
            # Keep the measured trajectory even when stationarity fails.
            # A failed stationary hypothesis can still supply usable motion;
            # the centroid names a texture region, not a particular mesh point.
            region_trajectory = None
            if (scene_verified and region_part in registered_tracks
                    and metrics[region_part].get('coverageRatio') == 1.):
                region_trajectory = {
                    'sourceVideoSha256': digest,
                    'side': side, 'regionRole': region_role,
                    'reference': 'registered_scene',
                    'referenceFrame': start,
                    'sourceTimesSec': native_times[start:end + 1].tolist(),
                    'positionsPixels': registered_tracks[region_part].tolist(),
                    'supportStates': window_states,
                    # This is a conservative envelope, not a calibrated sigma.
                    # It includes within-patch rotation/rolling disagreement.
                    'uncertaintyRadiusPixels':
                        metrics[region_part]['motionUncertaintyRadiusPixels'],
                    'uncertaintyKind': 'texture_consensus_envelope_not_statistical_sigma',
                    'worldXyzObserved': False,
                    'meshPointCorrespondenceObserved': False,
                }
            result['episodes'].append({
                **record,
                'regionRole': region_role,
                'regionStationary': region_stationary,
                'status': ('verified' if passed else 'failed') if evidence_complete else 'unresolved',
                'passed': passed if evidence_complete else None,
                'reason': (None if passed else failure_reason)
                if evidence_complete else ('background_camera_registration_incomplete'
                                          if not scene_verified
                                          else 'material_track_coverage_or_consensus_incomplete'),
                'heel': metrics.get('heel'), 'toe': metrics.get('toe'), 'heading': heading,
                'cameraRegistration': {
                    'status': 'complete' if scene_verified else 'incomplete',
                    'referenceFrame': start, 'frameCount': end - start + 1,
                },
                'landmarkConfidence': {
                    part: {
                        'minimum': float(min(float(point.get('confidence') or 0.)
                                             for point in material_points[part])),
                        'median': float(np.median([
                            float(point.get('confidence') or 0.)
                            for point in material_points[part]
                        ])),
                    }
                    for part in tuple(required_parts) + ('ankle',)
                },
                'timedMaterialCenters': base_timed,
                'regionMotionTrajectory': region_trajectory,
            })
        result['available'] = bool(result['episodes'])
        result['status'] = 'verified' if any(row.get('passed') for row in result['episodes']) else 'unresolved'
        result['reason'] = None if result['available'] else 'no_material_episode_results'
        result['fps'] = fps
        result['frameCount'] = frame_count
    finally:
        capture.release()

    cache_path = Path(cache_dir) / f'foot-material-{cache_key}.json'
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    from .bake_and_rank import write_json_atomic
    write_json_atomic(cache_path, result)
    return result
