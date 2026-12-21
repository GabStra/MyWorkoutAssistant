"""Interpolate ankle and sole contact tracks and resolve sampled leg geometry."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation
from exercise_motion_pkg.contact_tracks import _validated_native_side_track
from exercise_motion_pkg.rig_interpolation import hermite_samples


class ContactFootIKUnreachable(ValueError):
    """A planted ankle target lies outside its measured two-bone chain."""

    def __init__(self, side, indexes, hip, target_ankle, minimum, maximum, distance):
        self.side = str(side)
        self.samples = np.asarray(indexes, dtype=int)
        self.hip = np.asarray(hip, dtype=float)
        self.target_ankle = np.asarray(target_ankle, dtype=float)
        self.minimum = np.asarray(minimum, dtype=float)
        self.maximum = np.asarray(maximum, dtype=float)
        self.distance = np.asarray(distance, dtype=float)
        self.query_indexes = None
        self.frame_cursors = None
        super().__init__(
            f'{self.side} contact foot IK is unreachable at samples '
            f'{self.samples[:8].tolist()}')

    def bind_sampling_context(self, query_indexes, frame_cursors):
        """Attach the playback clock without changing local geometry indexes."""
        indexes = np.asarray(query_indexes, dtype=int)
        cursors = np.asarray(frame_cursors, dtype=float)
        if indexes.shape != self.distance.shape or cursors.shape != self.distance.shape:
            raise ValueError('contact IK sampling context must match the solved batch')
        self.query_indexes = indexes.copy()
        self.frame_cursors = cursors.copy()
        self.args = (
            f'{self.side} contact foot IK is unreachable at frame cursors '
            f'{self.frame_cursors[self.samples[:8]].tolist()}',)
        return self

    def evidence(self):
        def row(index):
            i = int(index)
            distance = float(self.distance[i])
            minimum = float(self.minimum[i])
            maximum = float(self.maximum[i])
            result = {
                'sampleIndex': i,
                'sampleIndexBasis': 'local_solve_batch',
                'hipTargetMeters': self.hip[i].tolist(),
                'ankleTargetMeters': self.target_ankle[i].tolist(),
                'hipToAnkleTargetDistanceMeters': distance,
                'minimumReachMeters': minimum,
                'maximumReachMeters': maximum,
                'lowerReachDeficitMeters': max(0., minimum - distance),
                'upperReachExcessMeters': max(0., distance - maximum),
            }
            if self.query_indexes is not None:
                result['queryIndex'] = int(self.query_indexes[i])
                result['frameCursor'] = float(self.frame_cursors[i])
            return result

        rows = [row(index) for index in self.samples[:32]]
        deficits = np.maximum(self.minimum - self.distance, self.distance - self.maximum)
        worst = self.samples[np.argmax(deficits[self.samples])] if len(self.samples) else None
        return {
            'side': self.side,
            'unreachableSampleCount': int(len(self.samples)),
            'samplesTruncated': bool(len(self.samples) > len(rows)),
            'samples': rows,
            'worstSample': None if worst is None else row(worst),
        }


def mirrored_leg_pairs_in_phase(points, names, tolerance=0.0005):
    """Whether a clip is already an in-phase mirrored leg pair.

    A canonical zero-phase mirror is a fixed point of such a pair. A residual
    above the pose-policy tolerance therefore identifies static asymmetry or
    anti-phase (alternating) motion, which must keep its independent
    articulation. This is the sample-time half of the shared
    ``mirrored_leg_coupling_authority`` semantics.
    """
    from exercise_motion_pkg.fit_geometry import canonical_bilateral_reference

    points = np.asarray(points, dtype=float)
    leg_joints = [names.index(f'{side}_{part}')
                  for side in ('left', 'right')
                  for part in ('hip', 'knee', 'ankle', 'foot')
                  if f'{side}_{part}' in names]
    if len(leg_joints) != 8:
        raise ValueError('mirrored leg coupling requires complete bilateral leg chains')
    reference = canonical_bilateral_reference(points, names, {'legs': 'mirrored'})
    residual = np.linalg.norm(points[:, leg_joints] - reference[:, leg_joints], axis=-1)
    return float(np.max(residual)) <= float(tolerance)


def build_contact_foot_tracks(rig, keypoints, pinned_mask, *, anchor_ids=None):
    """Build immutable world-space toe and direction tracks for pinned feet."""
    names = list(rig.names if hasattr(rig, 'names') else rig['jointNames'])
    points = np.asarray(keypoints, dtype=float)
    pinned = np.asarray(pinned_mask, dtype=bool)
    if points.ndim != 3 or points.shape[1:] != (len(names), 3):
        raise ValueError('keypoints must have shape (frames, joints, 3)')
    if pinned.shape != points.shape[:2]:
        raise ValueError('pinned_mask must have shape (frames, joints)')
    identities = None if anchor_ids is None else np.asarray(anchor_ids, dtype=object)
    if identities is not None and identities.shape != pinned.shape:
        raise ValueError('anchor_ids must have shape (frames, joints)')
    if not np.isfinite(points).all():
        raise ValueError('keypoints contain non-finite values')

    tracks = {}
    for side in ('left', 'right'):
        joint_names = [f'{side}_{part}' for part in ('hip', 'knee', 'ankle', 'foot')]
        if any(name not in names for name in joint_names):
            continue
        ankle_index, toe_index = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        bone = points[:, toe_index] - points[:, ankle_index]
        lengths = np.linalg.norm(bone, axis=1)
        if np.any(lengths <= 1e-9):
            raise ValueError(f'{side} foot track contains a zero-length ankle-to-toe vector')
        active = pinned[:, toe_index]
        tracks[side] = {
            'active': active.tolist(),
            'toes': points[:, toe_index].tolist(),
            'directions': (bone / lengths[:, None]).tolist(),
        }
        if identities is not None:
            tracks[side]['anchorIds'] = identities[:, toe_index].tolist()
    return {'version': 1, **tracks}


def rebind_native_contact_geometry(tracks, old_geometry, new_geometry, foot_scale):
    """Migrate a surface without changing the existing contact obligation.

    Preserve episode clocks, anchors, planes, world targets and local material
    points. Only triangle/barycentric coordinates may change, and only when the
    identical point lies on the new surface. This is not contact re-inference.
    """
    from copy import deepcopy
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry

    old = validated_native_foot_geometry(old_geometry)
    new = validated_native_foot_geometry(new_geometry)
    if old is None or new is None or not isinstance(tracks, dict) or tracks.get('version') != 2:
        raise ValueError('native geometry migration requires valid geometry and v2 tracks')
    result = deepcopy(tracks)
    triangles = shoe_triangles()
    for side in ('left', 'right'):
        track = result.get(side)
        if track is None:
            continue
        _validated_native_side_track(track, len(track['active']), side)
        for episode in track['episodes']:
            length = float(episode['referenceLengthMeters'])
            args = (np.zeros(3), np.array([0., 0., length]),
                    np.array([1., 0., 0.]), None, float(foot_scale))
            old_mesh = shoe_vertices(*args, native_geometry=old['sides'][side])
            new_mesh = shoe_vertices(*args, native_geometry=new['sides'][side])
            point = np.asarray(episode['barycentric']) @ old_mesh[
                triangles[int(episode['triangleIndex'])]]
            local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
            if not np.allclose(point, [local[1], -local[2], local[0]], atol=1e-8, rtol=0.):
                raise ValueError(f'{side} old material cache differs from its mesh binding')
            binding = None
            for index, triangle in enumerate(triangles):
                a, b, c = new_mesh[triangle]
                uv, _, rank, _ = np.linalg.lstsq(
                    np.stack([b - a, c - a], axis=1), point - a, rcond=None)
                barycentric = np.array([1. - uv.sum(), uv[0], uv[1]])
                if (rank == 2 and np.min(barycentric) >= -1e-9
                        and np.max(barycentric) <= 1. + 1e-9
                        and np.linalg.norm(barycentric @ new_mesh[triangle] - point) <= 1e-8):
                    barycentric = np.clip(barycentric, 0., 1.)
                    barycentric /= barycentric.sum()
                    binding = index, barycentric
                    break
            if binding is None:
                raise ValueError(f'{side} material point is outside migrated surface; explicit rebinding required')
            episode['triangleIndex'] = binding[0]
            episode['barycentric'] = binding[1].tolist()
        _validated_native_side_track(track, len(track['active']), side)
    return result


def _validated_side_track(track, count, side):
    if not isinstance(track, dict) or not {'active', 'toes', 'directions'} <= track.keys():
        raise ValueError(f'{side} contact foot track is malformed')
    raw_active = np.asarray(track['active'])
    if raw_active.dtype != np.dtype(bool):
        raise ValueError(f'{side} contact foot active states must be booleans')
    active = raw_active
    toes = np.asarray(track['toes'], dtype=float)
    directions = np.asarray(track['directions'], dtype=float)
    if active.shape != (count,) or toes.shape != (count, 3) or directions.shape != (count, 3):
        raise ValueError(f'{side} contact foot track has incompatible frame dimensions')
    if not np.isfinite(toes).all() or not np.isfinite(directions).all():
        raise ValueError(f'{side} contact foot track contains non-finite values')
    lengths = np.linalg.norm(directions, axis=1)
    if np.any(lengths <= 1e-9) or not np.allclose(lengths, 1., atol=1e-4, rtol=1e-4):
        raise ValueError(f'{side} contact foot directions must be normalized')
    anchor_ids = track.get('anchorIds')
    if anchor_ids is not None and (not isinstance(anchor_ids, (list, tuple))
            or len(anchor_ids) != count
            or any(value is not None and not isinstance(value, str) for value in anchor_ids)):
        raise ValueError(f'{side} contact foot anchor identities are malformed')
    return active, toes, directions / lengths[:, None], anchor_ids


def _native_episode_by_frame(track):
    """Map every active frame index to its owning native material episode."""
    episodes = {}
    for episode in track['episodes']:
        for frame_index in range(episode['startFrame'], episode['endFrame'] + 1):
            episodes[frame_index] = episode
    return episodes


def _native_vertical_planes_match(left, right, tolerance=1e-6):
    """Only identical observed planes may be treated as one height-only contact."""
    left_normal = np.asarray(left['surfaceNormal'], dtype=float)
    right_normal = np.asarray(right['surfaceNormal'], dtype=float)
    if (left_normal.shape != (3,) or right_normal.shape != (3,)
            or not np.isfinite(left_normal).all() or not np.isfinite(right_normal).all()):
        return False
    try:
        left_plane = float(left['planeOffsetMeters'])
        right_plane = float(right['planeOffsetMeters'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return (np.isfinite(left_plane) and np.isfinite(right_plane)
            and ((abs(left_plane - right_plane) <= tolerance
                  and np.linalg.norm(left_normal - right_normal) <= tolerance)
                 or (abs(left_plane + right_plane) <= tolerance
                     and np.linalg.norm(left_normal + right_normal) <= tolerance)))


def _native_rolling_interval_id(episode):
    """Evidence-qualified rolling-support interval identity, if any."""
    if not isinstance(episode, dict):
        return None
    value = episode.get('supportIntervalId')
    return value if isinstance(value, str) and value else None


def is_native_rolling_interval_episode(episode):
    """Whether an episode is a frame of an explicitly evidenced rolling interval.

    A rolling interval still owns a height-only plane: it never becomes a
    stationary XYZ anchor and never publishes a flattened sole normal. Its
    individual episodes keep their own material point identity; only support
    continuity between adjacent frames is shared.
    """
    return (isinstance(episode, dict)
            and str(episode.get('mode')) == 'verticalOnly'
            and _native_rolling_interval_id(episode) is not None)


def native_rolling_interval_continues(start_episode, end_episode):
    """Whether two adjacent height-only episodes share one evidenced interval.

    Continuity is separate from material-point identity. Adjacent observations
    alone never qualify: both episodes must carry the same producer-verified
    rolling interval id and describe the same observed support plane. Releases,
    unknown/airborne gaps and unverified seams are excluded by the producer,
    which only stamps a shared id across source states it proved continuous.
    """
    if not isinstance(start_episode, dict) or not isinstance(end_episode, dict):
        return False
    if start_episode is end_episode:
        return is_native_rolling_interval_episode(start_episode)
    if not (is_native_rolling_interval_episode(start_episode)
            and is_native_rolling_interval_episode(end_episode)):
        return False
    if _native_rolling_interval_id(start_episode) != _native_rolling_interval_id(end_episode):
        return False
    # Only physically adjacent episodes of one interval continue it. A loop
    # seam pair (last frame -> first frame) is a separate, unverified interval
    # unless the producer creates an explicit adjacent run.
    try:
        if int(end_episode['startFrame']) != int(start_episode['endFrame']) + 1:
            return False
    except (KeyError, TypeError, ValueError):
        return False
    return _native_vertical_planes_match(start_episode, end_episode)


def _native_lowest_admissible_sole_points(ankles, toes, side_axes, normals, roles,
                                          side_geometry, foot_scale, *, mesh=None):
    """Batched lowest admissible sole point of the calibrated shoe at many poses.

    :func:`native_lowest_admissible_sole_point` is the one-row wrapper of this
    helper.  Each query carries its own ankle, toe, side axis, support normal
    and anatomical region role, so many independent rolling observations can be
    batched through one ``shoe_vertices`` call while preserving triangle order,
    first-tie selection and exact physical-cage corner identity.  A caller that
    already built those exact vertices for the same poses may pass ``mesh`` to
    reuse them instead of rebuilding the shoe.  Every derived array is
    invocation-local; nothing is cached across poses.
    """
    from exercise_motion_pkg.body_surface_geometry import native_shoe_region_candidates
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles

    ankles = np.asarray(ankles, dtype=float)
    toes = np.asarray(toes, dtype=float)
    side_axes = np.asarray(side_axes, dtype=float)
    normals = np.asarray(normals, dtype=float)
    roles = list(roles)
    count = ankles.shape[0] if ankles.ndim == 2 else -1
    if (count < 1 or ankles.ndim != 2 or ankles.shape[1] != 3
            or toes.shape != ankles.shape or side_axes.shape != ankles.shape
            or normals.shape != ankles.shape or len(roles) != count
            or not np.isfinite(ankles).all() or not np.isfinite(toes).all()
            or not np.isfinite(side_axes).all() or not np.isfinite(normals).all()
            or np.any(np.abs(np.linalg.norm(normals, axis=1) - 1.) > 1e-6)):
        raise ValueError('native rolling sole point inputs are malformed')
    if any(role not in ('forefoot', 'heel', 'full_sole') for role in roles):
        raise ValueError('native shoe region geometry is malformed')
    if mesh is None:
        mesh = shoe_vertices(ankles, toes, side_axes, None,
                             float(foot_scale), native_geometry=side_geometry)
    else:
        mesh = np.asarray(mesh, dtype=float)
    triangles = shoe_triangles()
    if (mesh.ndim != 3 or mesh.shape[-1] != 3 or mesh.shape[0] != count
            or not np.isfinite(mesh).all()):
        raise ValueError('native shoe region geometry is malformed')
    flat_triangles = np.asarray(triangles, dtype=np.int64).ravel()
    lowest = np.empty((count, 3), dtype=float)
    for index in range(count):
        role = roles[index]
        if role == 'full_sole':
            # Every triangle corner in triangle/corner order, each an exact
            # one-hot weight.  A row-wise argmin keeps first-tie corner order
            # and the exact physical-cage corner, never a re-normalised point.
            corners = np.asarray(mesh[index, flat_triangles], dtype=float)
            if corners.shape[0] == 0 or not np.isfinite(corners).all():
                raise ValueError('native rolling sole point has no admissible shoe point')
            lowest[index] = corners[int(np.argmin(corners @ normals[index]))]
            continue
        eligible = native_shoe_region_candidates(
            mesh[index:index + 1], triangles, ankles[index:index + 1],
            toes[index:index + 1], side_axes[index:index + 1], [0], role)
        points = np.asarray(
            [np.asarray(barycentric, dtype=float) @ mesh[index, triangles[int(triangle)]]
             for triangle, barycentric in eligible], dtype=float)
        if points.shape[0] == 0 or not np.isfinite(points).all():
            raise ValueError('native rolling sole point has no admissible shoe point')
        lowest[index] = points[int(np.argmin(points @ normals[index]))]
    return lowest, normals


def native_lowest_admissible_sole_point(ankle, toe, side_axis, episode,
                                        side_geometry, foot_scale):
    """Lowest admissible sole point of the actual calibrated shoe at one pose.

    The support point is chosen from the episode's anatomical region on the
    sampled shoe, so a toe pivot, a heel lift or a lateral tilt keeps the real
    shoe orientation while the active contact point moves. No fixed
    barycentric anchor and no flattened sole normal is imposed. Returns the
    point and the episode's support normal.
    """
    ankle = np.asarray(ankle, dtype=float)
    toe = np.asarray(toe, dtype=float)
    side_axis = np.asarray(side_axis, dtype=float)
    normal = np.asarray(episode['surfaceNormal'], dtype=float)
    role = str(episode.get('regionRole') or 'full_sole')
    if (ankle.shape != (3,) or toe.shape != (3,) or side_axis.shape != (3,)
            or normal.shape != (3,) or not np.isfinite(normal).all()
            or abs(float(np.linalg.norm(normal)) - 1.) > 1e-6):
        raise ValueError('native rolling sole point inputs are malformed')
    lowest, _ = _native_lowest_admissible_sole_points(
        ankle[None], toe[None], side_axis[None], normal[None], [role],
        side_geometry, foot_scale)
    return lowest[0], normal


def _native_interval_contact_mask(start_active, end_active, first, last,
                                  episode_by_frame, anchor_ids):
    """Frames an interval only when it belongs to one material contact.

    Stationary contacts keep their non-empty shared anchor identity. A
    height-only contact has no XYZ anchor by design: its identity is the
    episode's own material point and observed plane. Continuous frames of that
    episode therefore remain one contact, while a release, a different episode
    or an incompatible plane breaks the interval instead of blending it.
    """
    same = np.zeros(len(first), dtype=bool)
    queries = np.flatnonzero(np.asarray(start_active, dtype=bool)
                             & np.asarray(end_active, dtype=bool))
    edges, inverse = np.unique(
        np.column_stack((first[queries], last[queries])), axis=0, return_inverse=True)
    same_edge = np.zeros(len(edges), dtype=bool)
    for index, (start_frame, end_frame) in enumerate(edges):
        start_episode = episode_by_frame.get(start_frame)
        end_episode = episode_by_frame.get(end_frame)
        if start_episode is None or end_episode is None:
            continue
        start_mode, end_mode = str(start_episode['mode']), str(end_episode['mode'])
        if start_mode != end_mode:
            continue
        anchor_start = anchor_ids[start_frame] if anchor_ids is not None else None
        anchor_end = anchor_ids[end_frame] if anchor_ids is not None else None
        if start_mode == 'verticalOnly':
            if not _native_vertical_planes_match(start_episode, end_episode):
                continue
            same_episode = (start_episode is end_episode
                            or (int(start_episode['startFrame']) == int(end_episode['startFrame'])
                                and int(start_episode['endFrame']) == int(end_episode['endFrame'])))
            # Two evidence-qualified adjacent rolling observations keep one
            # support interval without merging their material-point identity.
            # This is what lets fractional playback measure the moving sole
            # instead of only the stored keys.
            same_edge[index] = bool(
                same_episode
                or native_rolling_interval_continues(start_episode, end_episode)
                or (anchor_start is not None and anchor_end is not None
                    and str(anchor_start) == str(anchor_end)))
            continue
        same_edge[index] = bool(
            anchor_start is not None and anchor_end is not None
            and str(anchor_start) == str(anchor_end))
    same[queries] = same_edge[inverse]
    return same


def _native_material_point(ankle, foot, side_axis, episode, side_geometry, foot_scale):
    """Material triangle point on the actual calibrated shoe at one pose."""
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles

    vertices = shoe_vertices(
        ankle, foot, side_axis, None, float(foot_scale), native_geometry=side_geometry)
    triangle = shoe_triangles()[int(episode['triangleIndex'])]
    barycentric = np.asarray(episode['barycentric'], dtype=float)
    return barycentric @ np.asarray(vertices, dtype=float)[triangle]


def _sample_leg_track(track, first, last, alpha, *, wrap, smooth_limiter):
    active, toes, directions, anchor_ids = track
    toe_targets = hermite_samples(
        toes, first, last, alpha, wrap=wrap, smooth_limiter=smooth_limiter)
    raw_yaw = np.arctan2(directions[:, 0], directions[:, 2])
    if wrap:
        count = len(raw_yaw)
        yaw = np.unwrap(np.tile(raw_yaw, 3))[:, None]
        yaw_first, yaw_last = first + count, last + count
        yaw_last = yaw_last + (last <= first) * count
        yaw_wrap = False
    else:
        yaw = np.unwrap(raw_yaw)[:, None]
        yaw_first, yaw_last = first, last
        yaw_wrap = False
    pitch = np.arctan2(directions[:, 1], np.linalg.norm(directions[:, [0, 2]], axis=1))[:, None]
    sampled_yaw = hermite_samples(
        yaw, yaw_first, yaw_last, alpha, wrap=yaw_wrap,
        smooth_limiter=smooth_limiter)[:, 0]
    sampled_pitch = hermite_samples(
        pitch, first, last, alpha, wrap=wrap, smooth_limiter=smooth_limiter)[:, 0]
    world_direction = np.column_stack((
        np.cos(sampled_pitch) * np.sin(sampled_yaw),
        np.sin(sampled_pitch),
        np.cos(sampled_pitch) * np.cos(sampled_yaw),
    ))

    start_active, end_active = active[first], active[last]
    smooth = alpha * alpha * (3. - 2. * alpha)
    weight = np.where(start_active & end_active, 1.,
                      np.where(start_active, 1. - smooth,
                               np.where(end_active, smooth, 0.)))
    if anchor_ids is not None:
        same_anchor = np.asarray([
            bool(anchor_ids[int(a)]) and anchor_ids[int(a)] == anchor_ids[int(b)]
            for a, b in zip(first, last)], dtype=bool)
        weight[start_active & end_active & ~same_anchor] = 0.
    return toe_targets, world_direction, weight


def _solve_knee(hip, knee, ankle, target_ankle, thigh_length, shin_length, side):
    """Reach the ankle with exact two-bone lengths and transported knee pole."""
    from exercise_motion_pkg.leg_geometry import _transport_knee_poles

    def lengths(value, label):
        result = np.asarray(value, dtype=float)
        if result.ndim == 0:
            result = np.full(len(hip), float(result))
        if result.shape != (len(hip),) or not np.isfinite(result).all() or np.any(result <= 0.):
            raise ValueError(f'{side} contact foot IK has invalid {label} length')
        return result

    thigh = lengths(thigh_length, 'thigh')
    shin = lengths(shin_length, 'shin')
    reach = target_ankle - hip
    distance = np.linalg.norm(reach, axis=1)
    minimum = np.abs(thigh - shin)
    maximum = thigh + shin
    reachable = ((distance > 1e-9)
                 & (distance >= minimum - 1e-8)
                 & (distance <= maximum + 1e-8))
    if not np.all(reachable):
        indexes = np.flatnonzero(~reachable)
        raise ContactFootIKUnreachable(
            side, indexes, hip, target_ankle, minimum, maximum, distance)

    axis = reach / distance[:, None]
    along = (thigh**2 - shin**2 + distance**2) / (2. * distance)
    height_squared = thigh**2 - along**2
    if np.any(height_squared < -1e-8):
        indexes = np.flatnonzero(height_squared < -1e-8)
        raise ValueError(f'{side} contact foot IK has invalid knee geometry at samples {indexes[:8].tolist()}')

    source_axes = ankle - hip
    source_axis_lengths = np.linalg.norm(source_axes, axis=1)
    source_axes /= np.maximum(source_axis_lengths[:, None], 1e-12)
    raw_thigh = knee - hip
    poles = raw_thigh - source_axes * np.sum(raw_thigh * source_axes, axis=1, keepdims=True)
    pole_lengths = np.linalg.norm(poles, axis=1)
    pole_defined = (source_axis_lengths > 1e-9) & (pole_lengths > 1e-9)
    unchanged_ankle = np.linalg.norm(target_ankle - ankle, axis=1) <= 1e-9
    if np.any(~pole_defined & ~unchanged_ankle):
        indexes = np.flatnonzero(~pole_defined & ~unchanged_ankle)
        raise ValueError(f'{side} contact foot IK needs an undefined source knee pole at samples {indexes[:8].tolist()}')
    poles /= np.maximum(pole_lengths[:, None], 1e-12)
    transported = _transport_knee_poles(poles, ankle - hip, reach)
    bend = transported - axis * np.sum(transported * axis, axis=1, keepdims=True)
    bend_length = np.linalg.norm(bend, axis=1)
    if np.any((bend_length <= 1e-9) & ~unchanged_ankle):
        indexes = np.flatnonzero((bend_length <= 1e-9) & ~unchanged_ankle)
        raise ValueError(f'{side} contact foot IK has an undefined knee bend plane at samples {indexes[:8].tolist()}')
    bend /= np.maximum(bend_length[:, None], 1e-12)
    solved = hip + axis * along[:, None] + bend * np.sqrt(np.maximum(height_squared, 0.))[:, None]
    # Keep the near-zero fallback only where the source pole cannot define an
    # IK plane. With a valid pole, solving through the deadzone keeps exact-key
    # samples continuous with their nearby native-contact samples.
    preserve_degenerate = unchanged_ankle & (
        ~pole_defined | (bend_length <= 1e-9))
    return np.where(preserve_degenerate[:, None], knee, solved)


def _rotate_about_unit_axis(direction, axis, angle):
    """Rotate each row of ``direction`` about the matching unit ``axis``."""
    direction = np.asarray(direction, dtype=float)
    axis = np.asarray(axis, dtype=float)
    angle = np.asarray(angle, dtype=float)[:, None]
    cosine, sine = np.cos(angle), np.sin(angle)
    cross = np.cross(axis, direction)
    dot = np.sum(axis * direction, axis=1, keepdims=True)
    return direction * cosine + cross * sine + axis * dot * (1. - cosine)


def _solve_interpolated_contact_leg(hip, knee, source_ankle, ankle, foot, pivot,
                                    thigh_length, shin_length, side,
                                    side_axis=None):
    """Solve an interpolated contact chain, rotating sub-tolerance reach excess.

    Exact keyframe poses are preserved before contact sampling ever reaches this
    helper. Between keys the contact material track and the hip interpolate
    independently, so a Hermite sample can place the derived ankle slightly
    outside the rigid two-bone maximum even though every stored key is
    reachable. That overshoot is an interpolation property, not an unreachable
    key pose.

    A rigid foot anchored at ``pivot`` (the contact toe point, or the bound shoe
    material point in native mode) still has one rotational degree of freedom
    that can move the ankle without moving the contact. Rotate the whole foot
    about that pivot by the minimal angle that brings the ankle onto the reach
    sphere. The contact point and every bone length stay exact, so the playback
    material gates are unchanged instead of inheriting a translation residual.
    Only a sub-tolerance upper over-reach is repaired. Larger over-reach and any
    under-reach still raise the typed ``ContactFootIKUnreachable`` so genuine
    infeasibility is not hidden.
    """
    hip = np.asarray(hip, dtype=float)
    ankle = np.asarray(ankle, dtype=float)
    foot = np.asarray(foot, dtype=float)
    pivot = np.asarray(pivot, dtype=float)
    reach_axis = None if side_axis is None else np.asarray(side_axis, dtype=float)
    try:
        return (_solve_knee(hip, knee, source_ankle, ankle, thigh_length,
                            shin_length, side), ankle, foot, reach_axis)
    except ContactFootIKUnreachable as error:
        from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS

        distance = np.asarray(error.distance, dtype=float)
        minimum = np.asarray(error.minimum, dtype=float)
        maximum = np.asarray(error.maximum, dtype=float)
        lower_deficit = minimum - distance
        upper_excess = distance - maximum
        radius = ankle - pivot
        radius_length = np.linalg.norm(radius, axis=1)
        arm = hip - pivot
        arm_length = np.linalg.norm(arm, axis=1)
        # Repairability is a property of each sample. A batch-wide gate would
        # make a repairable sample's pose depend on which other cursors were
        # queried with it (sparse derivative probes vs dense admission), so
        # only the genuinely unrepairable samples may fail, and only they are
        # reported.
        unreachable = np.zeros(len(distance), dtype=bool)
        unreachable[np.asarray(error.samples, dtype=int)] = True
        safe_radius = np.maximum(radius_length, 1e-12)
        safe_arm = np.maximum(arm_length, 1e-12)
        axis_candidates = np.cross(radius / safe_radius[:, None], arm)
        axis_length = np.linalg.norm(axis_candidates, axis=1)
        needs_repair = unreachable & (upper_excess > 0.)
        unrepairable = unreachable & (
            (lower_deficit > 1e-8)
            | ~np.isfinite(upper_excess)
            | (upper_excess > PLAYBACK_CONTACT_LIMIT_METERS + 1e-12)
            | (radius_length <= 1e-9) | (arm_length <= 1e-9)
            | ~np.isfinite(radius_length) | ~np.isfinite(arm_length)
            | (needs_repair & (axis_length <= 1e-12)))
        if np.any(unrepairable):
            if np.array_equal(np.flatnonzero(unrepairable), np.sort(error.samples)):
                raise
            raise ContactFootIKUnreachable(
                side, np.flatnonzero(unrepairable), hip, ankle, minimum, maximum, distance
            ) from error
        target = maximum * (1. - 1e-9)
        cosine = ((radius_length ** 2 + arm_length ** 2 - target ** 2)
                  / (2. * safe_radius * safe_arm))
        cosine = np.clip(cosine, -1., 1.)
        current_cosine = np.sum(radius * arm, axis=1) / (safe_radius * safe_arm)
        current_cosine = np.clip(current_cosine, -1., 1.)
        angle = np.arccos(current_cosine) - np.arccos(cosine)
        angle = np.where(needs_repair, angle, 0.)
        axis = axis_candidates / np.maximum(axis_length, 1e-12)[:, None]
        rotated_radius = _rotate_about_unit_axis(radius, axis, angle)
        projected = pivot + rotated_radius
        projected_foot = pivot + _rotate_about_unit_axis(foot - pivot, axis, angle)
        if reach_axis is not None:
            reach_axis = _rotate_about_unit_axis(reach_axis, axis, angle)
        knee_solution = _solve_knee(
            hip, knee, source_ankle, projected, thigh_length, shin_length, side)
        return knee_solution, projected, projected_foot, reach_axis


def _unit_row(vector):
    vector = np.asarray(vector, dtype=float)
    length = float(np.linalg.norm(vector))
    if not np.isfinite(length) or length <= 1e-12:
        raise ValueError('supported full-sole frame is degenerate')
    return vector / length


def _fullsole_heading_rotation(source_normal, source_heading,
                               target_normal, target_heading):
    """Closest proper rotation mapping the sole plane while keeping heading.

    Reuses the same construction as the joint-plant full-sole helper: the sole
    plane normal is mapped exactly and the in-plane heading is preserved when it
    is defined, so the horizontal foot direction does not drift.
    """
    source_normal = _unit_row(source_normal)
    target_normal = _unit_row(target_normal)
    source_heading = source_heading - source_normal * np.dot(source_heading, source_normal)
    target_heading = target_heading - target_normal * np.dot(target_heading, target_normal)
    if np.linalg.norm(source_heading) <= 1e-8 or np.linalg.norm(target_heading) <= 1e-8:
        return Rotation.align_vectors(
            target_normal[None, :], source_normal[None, :])[0].as_matrix()
    source_heading = _unit_row(source_heading)
    target_heading = _unit_row(target_heading)
    return Rotation.align_vectors(
        np.stack((target_normal, target_heading)),
        np.stack((source_normal, source_heading)))[0].as_matrix()


def _project_fullsole_contact(support, intermediate, distal, material, target,
                              raw_axis, material_normal, target_normal, side):
    """Lay a stationary full sole on its plane about the material anchor.

    The rendered sole is rigidly attached to the ankle/foot frame. The rotation
    that maps the current sole normal onto the observed support normal (while
    preserving the in-plane heading) is applied to the whole shoe; the ankle is
    then placed so the material anchor stays exactly on its stationary target.
    The proximal leg chain is re-solved by the caller, so only bone lengths (not
    the reconstructed knee position) are preserved.
    """
    count = len(support)
    material_normal = np.asarray(material_normal, dtype=float)
    target_normal = np.asarray(target_normal, dtype=float)
    if material_normal.shape != (count, 3) or target_normal.shape != (count, 3):
        raise ValueError('supported full-sole normals must match the chain shape')
    if not np.isfinite(material_normal).all() or not np.isfinite(target_normal).all():
        raise ValueError('supported full-sole normals must be finite')
    distal_vector = distal - intermediate
    distal_length = np.linalg.norm(distal_vector, axis=1)
    if np.any(distal_length <= 1e-10):
        raise ValueError('supported full-sole projection has a zero-length foot bone')
    forward = distal_vector / distal_length[:, None]
    anchor_offset = material - intermediate
    rotations = np.empty((count, 3, 3), dtype=float)
    new_intermediate = np.empty((count, 3), dtype=float)
    for index in range(count):
        source_normal = _unit_row(material_normal[index])
        plane_normal = _unit_row(target_normal[index])
        rotation = _fullsole_heading_rotation(
            source_normal, forward[index], plane_normal, forward[index])
        offset = anchor_offset[index]
        rotations[index] = rotation
        new_intermediate[index] = target[index] - rotation @ offset
    new_distal = new_intermediate + np.einsum('fij,fj->fi', rotations, distal_vector)
    new_axis = np.einsum('fij,fj->fi', rotations, np.asarray(raw_axis, dtype=float))
    new_bone = new_distal - new_intermediate
    new_bone /= np.linalg.norm(new_bone, axis=1, keepdims=True)
    new_axis -= new_bone * np.sum(new_axis * new_bone, axis=1, keepdims=True)
    new_axis_length = np.linalg.norm(new_axis, axis=1, keepdims=True)
    if np.any(new_axis_length <= 1e-10):
        raise ValueError('supported full-sole projection produced a degenerate side axis')
    new_axis /= new_axis_length
    return new_intermediate, new_distal, new_axis, rotations


def project_supported_material_contact(support_point, intermediate_joint, bone_end,
                                       material_point, target, side_axis, side, *,
                                       material_normal=None, target_normal=None):
    """Reach a material target while keeping the proximal support point fixed.

    The support-to-intermediate and intermediate-to-material lengths define a
    two-link chain. The returned rotation transports both the distal bone and
    its side axis, so callers can re-bake the corresponding terminal FK pose.

    When ``material_normal`` (current rendered sole normal) and ``target_normal``
    (observed support plane normal) are supplied the role-aware full-sole pose is
    enforced: the whole rigid sole is laid on the support plane while the anchor
    and chain reach are preserved. Otherwise the legacy single-point behaviour is
    returned unchanged.
    """
    arrays = [np.asarray(value, dtype=float) for value in (
        support_point, intermediate_joint, bone_end, material_point, target, side_axis)]
    if any(value.ndim != 2 or value.shape[1] != 3 for value in arrays):
        raise ValueError('supported material projection inputs must have shape (frames, 3)')
    count = len(arrays[0])
    if count <= 0 or any(value.shape != (count, 3) for value in arrays):
        raise ValueError('supported material projection inputs must have matching nonempty shapes')
    if any(not np.isfinite(value).all() for value in arrays):
        raise ValueError('supported material projection inputs must be finite')
    support, intermediate, distal, material, destination, raw_axis = arrays
    if material_normal is not None and target_normal is not None:
        return _project_fullsole_contact(
            support, intermediate, distal, material, destination, raw_axis,
            material_normal, target_normal, str(side))
    first_length = np.linalg.norm(intermediate - support, axis=1)
    second_vector = material - intermediate
    second_length = np.linalg.norm(second_vector, axis=1)
    distal_vector = distal - intermediate
    distal_length = np.linalg.norm(distal_vector, axis=1)
    axis_length = np.linalg.norm(raw_axis, axis=1)
    if np.any(first_length <= 1e-10) or np.any(second_length <= 1e-10):
        raise ValueError('supported material projection has a zero-length chain link')
    if np.any(distal_length <= 1e-10) or np.any(axis_length <= 1e-10):
        raise ValueError('supported material projection has an undefined distal frame')

    new_intermediate = _solve_knee(
        support, intermediate, material, destination,
        first_length, second_length, str(side))
    source_direction = second_vector / second_length[:, None]
    target_vector = destination - new_intermediate
    target_length = np.linalg.norm(target_vector, axis=1)
    if np.any(target_length <= 1e-10):
        raise ValueError('supported material projection has an undefined target direction')
    target_direction = target_vector / target_length[:, None]

    rotations = np.empty((count, 3, 3), dtype=float)
    distal_axis = distal_vector / distal_length[:, None]
    projected_axis = raw_axis - distal_axis * np.sum(raw_axis * distal_axis, axis=1, keepdims=True)
    projected_axis_length = np.linalg.norm(projected_axis, axis=1)
    if np.any(projected_axis_length <= 1e-10):
        raise ValueError('supported material projection side axis is collinear with the distal bone')
    projected_axis /= projected_axis_length[:, None]
    for index, (source, target_direction_row) in enumerate(zip(
            source_direction, target_direction)):
        cross = np.cross(source, target_direction_row)
        cosine = float(np.clip(np.dot(source, target_direction_row), -1., 1.))
        skew = np.asarray([[0., -cross[2], cross[1]],
                           [cross[2], 0., -cross[0]],
                           [-cross[1], cross[0], 0.]])
        if cosine > -1. + 1e-10:
            rotations[index] = np.eye(3) + skew + (skew @ skew) / (1. + cosine)
        else:
            axis = projected_axis[index] - source * np.dot(projected_axis[index], source)
            axis_length = np.linalg.norm(axis)
            if axis_length <= 1e-10:
                basis = np.eye(3)[int(np.argmin(np.abs(source)))]
                axis = basis - source * np.dot(basis, source)
                axis_length = np.linalg.norm(axis)
            axis /= axis_length
            rotations[index] = 2. * np.outer(axis, axis) - np.eye(3)

    new_distal = new_intermediate + np.einsum('fij,fj->fi', rotations, distal_vector)
    new_axis = np.einsum('fij,fj->fi', rotations, projected_axis)
    new_bone_direction = new_distal - new_intermediate
    new_bone_direction /= np.linalg.norm(new_bone_direction, axis=1, keepdims=True)
    new_axis -= new_bone_direction * np.sum(new_axis * new_bone_direction, axis=1, keepdims=True)
    new_axis_length = np.linalg.norm(new_axis, axis=1, keepdims=True)
    if np.any(new_axis_length <= 1e-10):
        raise ValueError('supported material projection produced a degenerate side axis')
    new_axis /= new_axis_length
    return new_intermediate, new_distal, new_axis, rotations


def validate_native_track_options(tracks):
    """The fitter and renderer must decode the same v2 projection contract."""
    if set(tracks) - {'version', 'left', 'right', 'projectionMode'}:
        raise ValueError('contactFootTracks has unsupported fields')
    if tracks.get('projectionMode', 'key_preserving') not in ('key_preserving', 'continuous'):
        raise ValueError('contactFootTracks has unsupported projectionMode')


def sample_contact_foot_tracks(rig, cursors, points, *, wrap=False, preserve_keys=True,
                               native_foot_geometry=None, foot_scale=None,
                               return_side_axes=False, sampled_coordinates=None,
                               _contact_reach_out=None):
    """Apply optional contact foot tracks to already sampled fixed-rig points.

    Exact key samples are returned unchanged. Between keys, a contacted toe
    follows a C1 world-space Hermite track while ankle and knee are rebuilt as
    a rigid, branch-preserving two-bone chain.

    ``sampled_coordinates`` optionally supplies the current coordinates at
    these cursors for material-axis transport. Coordinate-space derivative
    probes must vary these together with ``points``; immutable reference
    frames, episode targets, and the original rig clock remain unchanged.
    """
    tracks = rig.get('contactFootTracks')
    if _contact_reach_out is not None:
        _contact_reach_out.clear()
        _contact_reach_out.update(
            margins=np.zeros((len(cursors), 2, 2)),
            active=np.zeros((len(cursors), 2), dtype=bool))
    if tracks is None:
        sampled = np.asarray(points, dtype=float).copy()
        from exercise_motion_pkg.material_axes import material_axes
        axes = material_axes(
            rig, cursors, wrap=wrap, coordinates=sampled_coordinates) or {}
        return (sampled, axes) if return_side_axes else sampled
    if not isinstance(tracks, dict) or tracks.get('version') not in (1, 2):
        raise ValueError('contactFootTracks has an unsupported or malformed version')
    if tracks.get('version') == 2 and type(tracks.get('version')) is not int:
        raise ValueError('contactFootTracks has an unsupported or malformed version')
    if tracks['version'] == 2:
        validate_native_track_options(tracks)
        return _sample_native_material_contact_tracks(
            rig, cursors, points, wrap=wrap, preserve_keys=preserve_keys,
            native_foot_geometry=native_foot_geometry, foot_scale=foot_scale,
            return_side_axes=return_side_axes, sampled_coordinates=sampled_coordinates,
            _contact_reach_out=_contact_reach_out)

    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    count = len(rig.get('coordinates', ()))
    names = list(rig['jointNames'])
    if count < 2 or not np.isfinite(cursors).all():
        raise ValueError('contact foot sampling requires finite cursors and at least two rig frames')
    sampled = np.asarray(points, dtype=float).copy()
    if sampled.shape != (len(cursors), len(names), 3) or not np.isfinite(sampled).all():
        raise ValueError('sampled points must have shape (queries, joints, 3) and be finite')

    normalized = np.mod(cursors, count) if wrap else np.clip(cursors, 0., count - 1.)
    first = np.floor(normalized).astype(int)
    last = (first + 1) % count if wrap else np.minimum(first + 1, count - 1)
    alpha = normalized - first
    exact_key = np.isclose(normalized, np.round(normalized), atol=1e-12, rtol=0.)
    smooth_limiter = rig.get('interpolation') != 'limited_quaternion_hermite_v1'
    offsets = np.asarray(rig['offsets'], dtype=float)

    for side in ('left', 'right'):
        if side not in tracks:
            continue
        indices = {part: names.index(f'{side}_{part}') if f'{side}_{part}' in names else None
                   for part in ('hip', 'knee', 'ankle', 'foot')}
        if any(index is None for index in indices.values()):
            raise ValueError(f'{side} contact foot track requires a complete hip-knee-ankle-foot chain')
        track = _validated_side_track(tracks[side], count, side)
        target_toe, target_direction, weight = _sample_leg_track(
            track, first, last, alpha, wrap=wrap, smooth_limiter=smooth_limiter)
        active_queries = (weight > 0.) & (~exact_key | (not preserve_keys))
        if not np.any(active_queries):
            continue

        hip_index, knee_index = indices['hip'], indices['knee']
        ankle_index, toe_index = indices['ankle'], indices['foot']
        base_toe = sampled[:, toe_index].copy()
        toe = base_toe + weight[:, None] * (target_toe - base_toe)
        base_direction = sampled[:, toe_index] - sampled[:, ankle_index]
        base_length = np.linalg.norm(base_direction, axis=1)
        if np.any(base_length[active_queries] <= 1e-9):
            raise ValueError(f'{side} sampled contact foot has a zero-length direction')
        base_direction /= np.maximum(base_length[:, None], 1e-12)
        direction = (1. - weight[:, None]) * base_direction + weight[:, None] * target_direction
        direction_length = np.linalg.norm(direction, axis=1)
        if np.any(direction_length[active_queries] <= 1e-9):
            raise ValueError(f'{side} sampled contact foot direction is undefined')
        direction /= np.maximum(direction_length[:, None], 1e-12)

        foot_length = float(np.linalg.norm(offsets[toe_index]))
        thigh_length = float(np.linalg.norm(offsets[knee_index]))
        shin_length = float(np.linalg.norm(offsets[ankle_index]))
        if not np.isfinite(foot_length) or foot_length <= 1e-9:
            raise ValueError(f'{side} fixed-rig foot length is invalid')
        if (not np.isfinite(thigh_length) or thigh_length <= 1e-9
                or not np.isfinite(shin_length) or shin_length <= 1e-9):
            raise ValueError(f'{side} fixed-rig leg lengths are invalid')
        ankle = toe - direction * foot_length
        active_hip = sampled[active_queries, hip_index]
        knee, effective_ankle, effective_toe, _ = _solve_interpolated_contact_leg(
            active_hip, sampled[active_queries, knee_index], sampled[active_queries, ankle_index],
            ankle[active_queries], toe[active_queries], toe[active_queries],
            thigh_length, shin_length, side)
        sampled[active_queries, toe_index] = effective_toe
        sampled[active_queries, ankle_index] = effective_ankle
        sampled[active_queries, knee_index] = knee
    return (sampled, {}) if return_side_axes else sampled


def _native_mirrored_leg_sampling_authority(rig, tracks):
    """Observed leg that may drive a mirrored sample-time pair, or ``None``.

    This mirrors ``mirrored_leg_coupling_authority`` at the sample clock. The
    native track already carries source ownership, so exactly one active side
    with no contralateral active frame or episode identifies the observed
    chain. Legitimate asymmetric exercises remain independent by not declaring
    the mirrored leg policy.
    """
    execution = rig.get('_canonicalExecutionForSampling') or {}
    if execution.get('legs') != 'mirrored' or not isinstance(tracks, dict):
        return None
    coordinates = np.asarray(rig.get('coordinates', ()), dtype=float)
    if coordinates.ndim != 2 or len(coordinates) == 0:
        return None
    count = len(coordinates)
    active_by_side = {}
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            active_by_side[side] = np.zeros(count, dtype=bool)
            continue
        active = np.asarray(track.get('active', ()), dtype=bool)
        if active.shape != (count,):
            return None
        active_by_side[side] = active
    left_any = bool(np.any(active_by_side['left']))
    right_any = bool(np.any(active_by_side['right']))
    if left_any == right_any:
        return None
    driver = 'left' if left_any else 'right'
    opposite = 'right' if driver == 'left' else 'left'
    opposite_track = tracks.get(opposite)
    if isinstance(opposite_track, dict) and opposite_track.get('episodes'):
        return None
    try:
        from exercise_motion_pkg.rig_coordinates import decode_rig
        exact_mirror = mirrored_leg_pairs_in_phase(
            decode_rig(rig, coordinates), list(rig['jointNames']))
    except (KeyError, TypeError, ValueError, IndexError):
        # The in-phase verdict is the authorization for coupling a stored
        # mirror pair. An undecodable or incomplete clip is unverified, so it
        # must fail closed instead of falling back to per-query contact weight.
        return None
    return driver, exact_mirror


def _legacy_contact_query_frames(raw_bone, raw_axis, forward, lateral, weight, episodes, side):
    """Blend each fixed-length native frame with its contact projection weight."""
    def dot(left, right):
        # Match the scalar dot/norm arithmetic used by signed-margin probes.
        return (left[:, None, :] @ right[:, :, None])[:, 0]

    def unit(vectors):
        length = np.sqrt(dot(vectors, vectors))
        return vectors / np.maximum(length, 1e-100), length[:, 0]

    w = weight[:, None]
    raw_forward, raw_length = unit(raw_bone)
    blended_forward, forward_length = unit((1.-w)*raw_forward + w*forward)
    raw_lateral, lateral_length = unit(raw_axis - raw_forward*dot(raw_axis, raw_forward))
    blended_lateral = (1.-w)*raw_lateral + w*lateral
    blended_lateral, blended_length = unit(
        blended_lateral - blended_forward*dot(blended_lateral, blended_forward))
    invalid = (
        (np.fromiter((episode is None for episode in episodes), dtype=bool, count=len(episodes)),
         'active native contact query has no episode'),
        (raw_length <= 1e-10, 'legacy support query has a zero-length foot bone'),
        (forward_length <= 1e-10, 'legacy contact foot direction is undefined'),
        (lateral_length <= 1e-10, 'legacy support query has a degenerate side axis'),
        (blended_length <= 1e-10, 'legacy contact side axis is degenerate'),
    )
    errors = [(int(rows[0]), order, message) for order, (mask, message) in enumerate(invalid)
              if (rows := np.flatnonzero(mask)).size]
    if errors:
        # Preserve query-first validation and error reporting.
        raise ValueError(f'{side} {min(errors)[2]}')
    return blended_forward, blended_lateral, np.cross(blended_lateral, blended_forward)


def _sample_native_material_contact_tracks(rig, cursors, points, *, wrap, preserve_keys,
                                           native_foot_geometry=None, foot_scale=None,
                                           return_side_axes=False, measure_unprotected_reach=False,
                                           signed_reach_margins=False,
                                           sampled_coordinates=None,
                                           _contact_reach_out=None):
    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    count = len(rig.get('coordinates', ()))
    names = list(rig['jointNames'])
    tracks = rig['contactFootTracks']
    if count < 2 or not np.isfinite(cursors).all():
        raise ValueError('native contact sampling requires finite cursors and at least two rig frames')
    points = np.asarray(points, dtype=float)
    sampled = points.copy()
    reach_rows = np.zeros((len(cursors), 2, 2), dtype=float)
    reach_active = np.zeros((len(cursors), 2), dtype=bool)
    if sampled.shape != (len(cursors), len(names), 3) or not np.isfinite(sampled).all():
        raise ValueError('sampled points must have shape (queries, joints, 3) and be finite')
    normalized = np.mod(cursors, count) if wrap else np.clip(cursors, 0., count - 1.)
    first = np.floor(normalized).astype(int)
    last = (first + 1) % count if wrap else np.minimum(first + 1, count - 1)
    alpha = normalized - first
    exact_key = np.isclose(normalized, np.round(normalized), atol=1e-12, rtol=0.)
    smooth_limiter = rig.get('interpolation') != 'limited_quaternion_hermite_v1'
    offsets = np.asarray(rig['offsets'], dtype=float)
    active_native = any(np.any(np.asarray(track.get('active'), dtype=bool))
                        for side, track in tracks.items() if side in {'left', 'right'})
    geometry = None
    sampled_side_axes = {}
    active_queries_by_side = {}
    contact_weights_by_side = {}
    from exercise_motion_pkg.material_axes import material_axes
    original_side_axes = material_axes(
        rig, normalized, wrap=wrap, coordinates=sampled_coordinates) or {}
    if 'materialFrames' not in rig:
        from exercise_motion_pkg.rig_coordinates import native_material_sampling_payload
        material_payload = native_material_sampling_payload(rig)
        if material_payload is not None:
            from exercise_motion_pkg.shoe_geometry import _sample_material_foot_geometry
            original_side_axes = {
                side: frame['lateral'] for side, frame in
                _sample_material_foot_geometry(material_payload, normalized, points).items()}
    else:
        sampled_side_axes = {side: axes.copy() for side, axes in original_side_axes.items()}
    protected_joint_masks = {}
    if 'supportJointTracks' in rig:
        from exercise_motion_pkg.support_joint_tracks import sample_support_joint_mask
        support_tracks = rig.get('_supportJointTracksForSampling')
        if support_tracks is None:
            raise ValueError('supportJointTracks were not validated for sampling')
        protected_names = [f'{side}_{part}' for side in ('left', 'right')
                           for part in ('knee', 'ankle', 'foot')]
        protected_joint_masks = {
            joint: sample_support_joint_mask(
                support_tracks, joint, cursors, count, wrap=wrap)
            for joint in protected_names
        }
    if active_native:
        from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
        geometry = validated_native_foot_geometry(native_foot_geometry)
        try:
            foot_scale = float(foot_scale)
        except (TypeError, ValueError, OverflowError):
            foot_scale = float('nan')
        if geometry is None or not np.isfinite(foot_scale) or foot_scale <= 0.:
            raise ValueError('native contact sampling requires root nativeFootGeometry and canonical footScale')
    for side in ('left', 'right'):
        if side not in tracks:
            continue
        track = _validated_native_side_track(tracks[side], count, side)
        active, directions, side_axes, anchor_ids = track
        indices = {part: names.index(f'{side}_{part}') if f'{side}_{part}' in names else None
                   for part in ('hip', 'knee', 'ankle', 'foot')}
        if any(index is None for index in indices.values()):
            raise ValueError(f'{side} native contact track requires a complete leg chain')
        direction = _sample_track_directions(
            directions, first, last, alpha, wrap=wrap,
            smooth_limiter=smooth_limiter)
        axes = hermite_samples(
            side_axes, first, last, alpha, wrap=wrap,
            smooth_limiter=smooth_limiter)
        axes -= direction * np.sum(axes * direction, axis=1, keepdims=True)
        axis_length = np.linalg.norm(axes, axis=1)
        if np.any((axis_length <= 1e-9) & (active[first] | active[last])):
            raise ValueError(f'{side} native contact side axis is collinear with the foot direction')
        axes /= np.maximum(axis_length[:, None], 1e-12)
        if 'materialPhaseTrack' in rig and side in original_side_axes:
            # A continuous phase already owns between-key material orientation.
            # Keep the contact track's placement and exact-key authority; do
            # not blend a second independent yaw/roll curve into that phase.
            fractional = ~exact_key
            phase_bone = sampled[fractional, indices['foot']] - sampled[fractional, indices['ankle']]
            phase_forward = phase_bone / np.linalg.norm(phase_bone, axis=1, keepdims=True)
            phase_side = original_side_axes[side][fractional].copy()
            phase_side -= phase_forward * np.sum(phase_side * phase_forward, axis=1, keepdims=True)
            direction[fractional] = phase_forward
            axes[fractional] = phase_side / np.linalg.norm(phase_side, axis=1, keepdims=True)
        sampled_side_axes[side] = (original_side_axes[side].copy()
                                   if 'materialFrames' in rig else axes.copy())
        original_side_axes.setdefault(side, axes.copy())
        episode_by_frame = _native_episode_by_frame(tracks[side])
        start_active, end_active = active[first], active[last]
        smooth = alpha * alpha * (3. - 2. * alpha)
        weight = np.where(start_active & end_active, 1.,
                          np.where(start_active, 1. - smooth,
                                   np.where(end_active, smooth, 0.)))
        same_contact = _native_interval_contact_mask(
            start_active, end_active, first, last, episode_by_frame, anchor_ids)
        if 'materialPhaseTrack' in rig:
            # Endpoint bindings do not authorize a fractional contact across
            # conflicting anchor/plane/mode episodes, even when both are active.
            weight[~exact_key & ~same_contact] = 0.
        if tracks.get('projectionMode') != 'continuous':
            weight[start_active & end_active & ~same_contact] = 0.
        # A continuous-contact producer retracts its stored keys onto the
        # same material manifold. Fading its correction at every source key
        # introduces artificial slip; only contact activity may fade it.
        # Legacy artifacts retain the key-preserving contract by default.
        if preserve_keys and tracks.get('projectionMode') != 'continuous':
            # Exact keys keep their stored pose. Fade only the between-key
            # contact projection to zero at both endpoints so the sampled path
            # meets those keys continuously (with zero correction slope).
            bump = 16. * alpha**2 * (1. - alpha)**2
            weight = np.where(exact_key, weight, weight * bump)
        protected_knee = protected_joint_masks.get(
            f'{side}_knee', np.zeros(len(cursors), dtype=bool))
        protected_ankle = protected_joint_masks.get(
            f'{side}_ankle', np.zeros(len(cursors), dtype=bool))
        protected_foot = protected_joint_masks.get(
            f'{side}_foot', np.zeros(len(cursors), dtype=bool))
        pinned_distal_support = protected_ankle | protected_foot
        supported_active_queries = (
            (weight > 0.) & protected_knee & ~pinned_distal_support)
        # A validated ankle/foot support owns that joint's interpolated world
        # position just as firmly as a knee support owns the proximal pivot.
        # The knee-pivot projector is not valid for those intervals: it would
        # buy material-point contact by translating the protected ankle. Keep
        # the raw sampled chain instead so the physical contact gates report
        # any residual; do not fabricate a pin or silently claim contact.
        legacy_active_queries = ((weight > 0.) & (~exact_key | (not preserve_keys))
                                 & ~protected_knee & ~pinned_distal_support)
        active_queries = legacy_active_queries | supported_active_queries
        active_queries_by_side[side] = active_queries
        contact_weights_by_side[side] = weight
        episode_for_query = []
        for a, b, start_on, end_on in zip(first, last, start_active, end_active):
            candidate = episode_by_frame.get(int(a)) if start_on else None
            if candidate is None and end_on:
                candidate = episode_by_frame.get(int(b))
            episode_for_query.append(candidate)
        ankle_i, foot_i = indices['ankle'], indices['foot']
        cache_queries = ((weight > 0.) | (exact_key & preserve_keys & active[first]))
        if np.any(cache_queries):
            from exercise_motion_pkg.shoe_geometry import shoe_vertices
            from exercise_motion_pkg.shoe_regions import shoe_triangles
            from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
            triangles = shoe_triangles()
            binding_queries = np.flatnonzero(cache_queries)
            mesh_ball_q = sampled[binding_queries, ankle_i] + direction[binding_queries] * float(np.linalg.norm(offsets[foot_i]))
            shoes_q = shoe_vertices(
                sampled[binding_queries, ankle_i], mesh_ball_q, axes[binding_queries],
                None, foot_scale, native_geometry=geometry['sides'][side])
            # The frame convention already supports batches. Compute only this
            # invocation's queried frames once, without changing ordered binding
            # validation or retaining any geometry across poses/probes.
            forward, lateral, up, current_lengths = native_foot_bone_frame(
                sampled[binding_queries, ankle_i], mesh_ball_q,
                axes[binding_queries])
            bindings = [episode_for_query[query] for query in binding_queries]
            if any(episode is None for episode in bindings):
                raise ValueError(f'{side} active native contact query has no episode')
            triangle_indices = np.asarray([episode['triangleIndex'] for episode in bindings], dtype=int)
            if np.any(triangle_indices >= len(triangles)):
                raise ValueError(f'{side} native contact triangle is outside shoe topology')
            bary = np.asarray([episode['barycentric'] for episode in bindings], dtype=float)
            local = np.asarray([episode['materialOffsetLocalMeters'] for episode in bindings], dtype=float)
            reference = np.asarray([episode['referenceLengthMeters'] for episode in bindings], dtype=float)
            vertices = shoes_q[np.arange(len(binding_queries))[:, None], triangles[triangle_indices]]
            actual = (bary[:, None, :] @ vertices)[:, 0]
            offset = ((forward * local[:, :1] + lateral * local[:, 1:2] + up * local[:, 2:])
                      * (current_lengths / reference[:, None]))
            expected = sampled[binding_queries, ankle_i] + offset
            if not np.allclose(actual, expected, atol=1e-7, rtol=0.):
                raise ValueError(f'{side} native contact cache differs from its mesh binding')
        if not np.any(active_queries):
            continue
        hip_i, knee_i = indices['hip'], indices['knee']
        bone_length = float(np.linalg.norm(offsets[foot_i]))
        thigh_length = float(np.linalg.norm(offsets[knee_i]))
        shin_length = float(np.linalg.norm(offsets[ankle_i]))
        if min(bone_length, thigh_length, shin_length) <= 1e-9:
            raise ValueError(f'{side} native contact leg lengths are invalid')
        forward, lateral = direction, axes
        ankle = sampled[:, ankle_i].copy()
        foot = sampled[:, foot_i].copy()
        material_pivots = np.zeros_like(ankle)
        # The fitter measures only the unprotected hip-to-ankle branch here.
        # Protected knee/material chains retain their independent hard checks.
        for query in np.flatnonzero(supported_active_queries if not measure_unprotected_reach
                                   else np.zeros(len(cursors), dtype=bool)):
            episode = episode_for_query[query]
            if episode is None:
                raise ValueError(f'{side} protected support query has no native material episode')
            raw_ankle = sampled[query, ankle_i]
            raw_foot = sampled[query, foot_i]
            raw_bone = raw_foot - raw_ankle
            raw_length = float(np.linalg.norm(raw_bone))
            if raw_length <= 1e-10:
                raise ValueError(f'{side} protected support query has a zero-length foot bone')
            raw_forward = raw_bone / raw_length
            original_lateral = original_side_axes[side][query]
            original_lateral = _unit_row(
                original_lateral - raw_forward * float(np.dot(original_lateral, raw_forward)))
            target_lateral = _unit_row(
                axes[query] - raw_forward * float(np.dot(axes[query], raw_forward)))
            raw_lateral = (1. - weight[query]) * original_lateral + weight[query] * target_lateral
            raw_lateral_length = float(np.linalg.norm(raw_lateral))
            if raw_lateral_length <= 1e-10:
                raise ValueError(f'{side} protected support query has a degenerate side axis')
            raw_lateral /= raw_lateral_length
            if is_native_rolling_interval_episode(episode):
                toe_point = raw_ankle + raw_forward * raw_length
                lowest, normal = native_lowest_admissible_sole_point(
                    raw_ankle, toe_point, raw_lateral, episode,
                    geometry['sides'][side], foot_scale)
                correction = (float(episode['planeOffsetMeters'])
                              - float(np.dot(normal, lowest))) * normal
                material_point = lowest
                target = lowest + weight[query] * correction
                new_ankle, new_foot, new_axis, _ = project_supported_material_contact(
                    sampled[query:query + 1, knee_i],
                    sampled[query:query + 1, ankle_i],
                    sampled[query:query + 1, foot_i],
                    material_point[None, :], target[None, :], raw_lateral[None, :], side)
                sampled[query, ankle_i] = new_ankle[0]
                sampled[query, foot_i] = new_foot[0]
                axes[query] = new_axis[0]
                sampled_side_axes[side][query] = new_axis[0]
                continue
            raw_up = np.cross(raw_lateral, raw_forward)
            local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
            reference_length = float(episode['referenceLengthMeters'])
            material_offset = ((raw_forward * local[0] + raw_lateral * local[1]
                                + raw_up * local[2]) * (raw_length / reference_length))
            material_point = raw_ankle + material_offset
            if episode['mode'] == 'verticalOnly':
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
                target = material_point + (
                    float(episode['planeOffsetMeters']) - np.dot(normal, material_point)) * normal
            else:
                target = np.asarray(episode['targetWorld'], dtype=float)
            target = material_point + weight[query] * (target - material_point)
            material_normal = target_normal = None
            sole_local = episode.get('soleNormalLocalMeters')
            if (str(episode.get('regionRole')) == 'full_sole'
                    and str(episode.get('mode')) == 'stationary'
                    and sole_local is not None):
                local_normal = np.asarray(sole_local, dtype=float)
                raw_up = np.cross(raw_lateral, raw_forward)
                material_normal = (raw_forward * local_normal[0]
                                   + raw_lateral * local_normal[1]
                                   + raw_up * local_normal[2])[None, :]
                target_normal = np.asarray(
                    episode['surfaceNormal'], dtype=float)[None, :]
                # Plane alignment is part of the same correction as the
                # material anchor. Fade its rotation with the anchor so a
                # preserved key is not approached through a different shoe
                # orientation.
                blended_normal = raw_up + weight[query] * (
                    target_normal[0] - raw_up)
                blended_length = float(np.linalg.norm(blended_normal))
                if blended_length <= 1e-10:
                    raise ValueError('native full-sole contact normal interpolation is degenerate')
                target_normal = (blended_normal / blended_length)[None, :]
            new_ankle, new_foot, new_axis, _ = project_supported_material_contact(
                sampled[query:query + 1, knee_i],
                sampled[query:query + 1, ankle_i],
                sampled[query:query + 1, foot_i],
                material_point[None, :], target[None, :], raw_lateral[None, :], side,
                material_normal=material_normal, target_normal=target_normal)
            if material_normal is not None:
                # Full-sole flattening is a rigid shoe patch, so re-solve the
                # knee from the fixed hip; bone lengths are preserved and the
                # reconstructed knee is free to articulate.
                try:
                    new_knee = _solve_knee(
                        sampled[query:query + 1, hip_i],
                        sampled[query:query + 1, knee_i],
                        sampled[query:query + 1, ankle_i], new_ankle,
                        np.array([np.linalg.norm(offsets[knee_i])]),
                        np.array([np.linalg.norm(offsets[ankle_i])]), side)
                except ValueError:
                    # Unreachable flat anchored sole: keep the legacy point
                    # projection instead of fabricating reach.
                    new_ankle, new_foot, new_axis, _ = (
                        project_supported_material_contact(
                            sampled[query:query + 1, knee_i],
                            sampled[query:query + 1, ankle_i],
                            sampled[query:query + 1, foot_i],
                            material_point[None, :], target[None, :],
                            raw_lateral[None, :], side))
                else:
                    sampled[query, knee_i] = new_knee[0]
            sampled[query, ankle_i] = new_ankle[0]
            sampled[query, foot_i] = new_foot[0]
            axes[query] = new_axis[0]
            sampled_side_axes[side][query] = new_axis[0]

        legacy_queries = np.flatnonzero(legacy_active_queries)
        if len(legacy_queries):
            # Derive every legacy query frame up front so all evidence-qualified
            # rolling observations can share one ``shoe_vertices`` call per side.
            # Validation order and messages mirror the former scalar loop and
            # every derived array stays invocation-local (no cross-pose cache).
            legacy_episodes = [episode_for_query[query] for query in legacy_queries]
            legacy_raw_ankle = ankle[legacy_queries]
            (legacy_blended_forward, legacy_blended_lateral,
             legacy_blended_up) = _legacy_contact_query_frames(
                foot[legacy_queries] - legacy_raw_ankle, original_side_axes[side][legacy_queries],
                forward[legacy_queries], lateral[legacy_queries], weight[legacy_queries],
                legacy_episodes, side)
            sampled_side_axes[side][legacy_queries] = legacy_blended_lateral
            rolling_local = np.asarray(
                [is_native_rolling_interval_episode(episode) for episode in legacy_episodes],
                dtype=bool)
            rolling_lowest = {}
            rolling_normal = {}
            if np.any(rolling_local):
                episode_roles = [str(episode.get('regionRole') or 'full_sole')
                                 for episode in legacy_episodes]
                normals = np.asarray([np.asarray(episode['surfaceNormal'], dtype=float)
                                      for episode in legacy_episodes], dtype=float)
                toe_points = legacy_raw_ankle + legacy_blended_forward * bone_length
                rolling_queries_local = np.flatnonzero(rolling_local)
                lowest_batch, normal_batch = _native_lowest_admissible_sole_points(
                    legacy_raw_ankle[rolling_local], toe_points[rolling_local],
                    legacy_blended_lateral[rolling_local], normals[rolling_local],
                    [episode_roles[index] for index in rolling_queries_local],
                    geometry['sides'][side], foot_scale)
                for local_index, lowest, normal in zip(
                        rolling_queries_local, lowest_batch, normal_batch):
                    rolling_lowest[int(local_index)] = lowest
                    rolling_normal[int(local_index)] = normal
            for local_index, query in enumerate(legacy_queries):
                weight_at_query = float(weight[query])
                if tracks.get('projectionMode') == 'continuous':
                    # Interpolate the two endpoint contact *operators*, not
                    # their solved knees. A stationary-to-plane handoff must
                    # not disable projection for the entire interval.
                    def displacement(episode):
                        normal = np.asarray(episode['surfaceNormal'], dtype=float)
                        if is_native_rolling_interval_episode(episode):
                            cached_episode = legacy_episodes[local_index]
                            if (rolling_local[local_index]
                                    and episode.get('regionRole') == cached_episode.get('regionRole')
                                    and np.array_equal(normal, cached_episode['surfaceNormal'])):
                                material = rolling_lowest[local_index]
                            else:
                                material, _ = native_lowest_admissible_sole_point(
                                    legacy_raw_ankle[local_index],
                                    legacy_raw_ankle[local_index]
                                    + legacy_blended_forward[local_index]*bone_length,
                                    legacy_blended_lateral[local_index], episode,
                                    geometry['sides'][side], foot_scale)
                        else:
                            local = np.asarray(episode['materialOffsetLocalMeters'])
                            material = legacy_raw_ankle[local_index] + (
                                legacy_blended_forward[local_index]*local[0]
                                + legacy_blended_lateral[local_index]*local[1]
                                + legacy_blended_up[local_index]*local[2]
                            ) * bone_length / float(episode['referenceLengthMeters'])
                        shift = (np.asarray(episode['targetWorld'])-material
                                 if episode['mode'] == 'stationary' else
                                 normal*(episode['planeOffsetMeters']-normal@material))
                        return shift, material
                    start_episode = episode_by_frame.get(int(first[query]))
                    end_episode = episode_by_frame.get(int(last[query]))
                    shift, pivot = displacement(start_episode or end_episode)
                    if start_active[query] and end_active[query]:
                        end_shift, end_pivot = displacement(end_episode)
                        shift = (1.-smooth[query])*shift + smooth[query]*end_shift
                        pivot = (1.-smooth[query])*pivot + smooth[query]*end_pivot
                    ankle[query] = legacy_raw_ankle[local_index] + weight_at_query*shift
                    foot[query] = ankle[query] + legacy_blended_forward[local_index]*bone_length
                    material_pivots[query] = pivot + weight_at_query*shift
                    continue
                if rolling_local[local_index]:
                    episode = legacy_episodes[local_index]
                    lowest = rolling_lowest[local_index]
                    normal = rolling_normal[local_index]
                    correction = (float(episode['planeOffsetMeters'])
                                  - float(np.dot(normal, lowest))) * normal
                    ankle[query] = legacy_raw_ankle[local_index] + weight_at_query * correction
                    foot[query] = (ankle[query]
                                   + legacy_blended_forward[local_index] * bone_length)
                    material_pivots[query] = lowest + weight_at_query * correction
                    continue
                episode = legacy_episodes[local_index]
                local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
                material_offset = ((legacy_blended_forward[local_index] * local[0]
                                    + legacy_blended_lateral[local_index] * local[1]
                                    + legacy_blended_up[local_index] * local[2])
                                   * (bone_length
                                      / float(episode['referenceLengthMeters'])))
                material_point = legacy_raw_ankle[local_index] + material_offset
                if episode['mode'] == 'verticalOnly':
                    normal = np.asarray(episode['surfaceNormal'], dtype=float)
                    target = material_point + (
                        float(episode['planeOffsetMeters'])
                        - np.dot(normal, material_point)) * normal
                else:
                    target = np.asarray(episode['targetWorld'], dtype=float)
                target = material_point + weight_at_query * (target - material_point)
                ankle[query] = target - material_offset
                foot[query] = (ankle[query]
                               + legacy_blended_forward[local_index] * bone_length)
                material_pivots[query] = target
        if np.any(legacy_active_queries):
            if measure_unprotected_reach or _contact_reach_out is not None:
                side_index = ('left', 'right').index(side)
                distance = np.linalg.norm(
                    ankle[legacy_active_queries] - sampled[legacy_active_queries, hip_i], axis=1)
                lower = distance - max(abs(thigh_length - shin_length), 1e-9)
                upper = thigh_length + shin_length - distance
                # Preserve the old violation-only API for existing fitters.
                # The trajectory owner needs interior distances as well: a
                # successful fallback onto the reach sphere is not evidence
                # of a differentiable contact trajectory.
                reach_rows[legacy_active_queries, side_index, 0] = (
                    lower if signed_reach_margins or _contact_reach_out is not None
                    else np.maximum(-lower, 0.))
                reach_rows[legacy_active_queries, side_index, 1] = (
                    upper if signed_reach_margins or _contact_reach_out is not None
                    else np.maximum(-upper, 0.))
                reach_active[legacy_active_queries, side_index] = True
                if measure_unprotected_reach:
                    continue
            try:
                knee, effective_ankle, effective_foot, effective_axis = _solve_interpolated_contact_leg(
                    sampled[legacy_active_queries, hip_i], sampled[legacy_active_queries, knee_i],
                    sampled[legacy_active_queries, ankle_i], ankle[legacy_active_queries],
                    foot[legacy_active_queries], material_pivots[legacy_active_queries],
                    thigh_length, shin_length, side,
                    side_axis=sampled_side_axes[side][legacy_active_queries])
            except ContactFootIKUnreachable as error:
                error.bind_sampling_context(
                    np.flatnonzero(legacy_active_queries), cursors[legacy_active_queries])
                raise
            sampled[legacy_active_queries, ankle_i] = effective_ankle
            sampled[legacy_active_queries, foot_i] = effective_foot
            sampled[legacy_active_queries, knee_i] = knee
            if effective_axis is not None:
                sampled_side_axes[side][legacy_active_queries] = effective_axis

    if measure_unprotected_reach:
        return reach_rows, reach_active
    if _contact_reach_out is not None:
        # Capture before mirrored-leg postprocessing; these are the signed
        # pre-repair distances, not a certificate for the corrected playback.
        _contact_reach_out.update(margins=reach_rows, active=reach_active)

    execution = rig.get('_canonicalExecutionForSampling') or {}
    authority = (None if execution.get('legs') != 'mirrored' else
                 _native_mirrored_leg_sampling_authority(rig, tracks))
    if authority is not None and sampled_side_axes:
        driver_side, exact_mirror_pair = authority
        left_active = active_queries_by_side.get('left', np.zeros(len(cursors), dtype=bool))
        right_active = active_queries_by_side.get('right', np.zeros(len(cursors), dtype=bool))
        if exact_mirror_pair:
            # A mirror pair is a symmetry constraint, not a per-episode contact
            # correction. The driver's own contact weight drops to zero between
            # two keys that belong to different contacts, but the stored keys
            # are still exact mirrors. Leaving the opposite side uncoupled for
            # that interval snaps it back to its independent path and shows up
            # as a frame-boundary velocity discontinuity. Couple whenever a
            # contact correction is present on either enclosing key instead.
            driver_track = tracks.get(driver_side)
            driver_active = (np.asarray(driver_track.get('active'), dtype=bool)
                             if isinstance(driver_track, dict) else None)
            if driver_active is None or driver_active.shape != (count,):
                raise ValueError('mirrored native contact driver track is unavailable')
            unilateral = driver_active[first] | driver_active[last]
        else:
            unilateral = left_active ^ right_active
        if preserve_keys:
            mirror_at_key = np.zeros(len(cursors), dtype=bool)
            if exact_mirror_pair and 'materialPhaseTrack' in rig:
                # The phase curve can move the two raw legs independently.
                # Where both incident intervals already use the same inferred
                # mirror, omitting it at the key alone creates a point jump.
                # This does not grant support to a previously unknown interval.
                previous = (first - 1) % count if wrap else np.maximum(first - 1, 0)
                interior = np.ones(len(cursors), dtype=bool) if wrap else (
                    (first > 0) & (first < count - 1))
                mirror_at_key = (interior & driver_active[previous]
                                 & driver_active[first] & driver_active[last])
            unilateral &= ~exact_key | mirror_at_key
        if np.any(unilateral):
            from exercise_motion_pkg.render_geometry import _vec_cross, transport_sides
            left_hip_i = names.index('left_hip')
            right_hip_i = names.index('right_hip')
            left_indices = [names.index(f'left_{part}') for part in ('hip', 'knee', 'ankle', 'foot')]
            right_indices = [names.index(f'right_{part}') for part in ('hip', 'knee', 'ankle', 'foot')]
            offset_lengths = np.asarray([
                np.linalg.norm(offsets[names.index(f'{side}_{part}')])
                for side in ('left', 'right') for part in ('knee', 'ankle', 'foot')
            ]).reshape(2, 3)
            if not np.allclose(offset_lengths[0], offset_lengths[1], atol=1e-6, rtol=1e-6):
                raise ValueError('mirrored native contact sampling requires equal paired leg lengths')
            hip_axis = sampled[:, right_hip_i] - sampled[:, left_hip_i]
            hip_length = np.linalg.norm(hip_axis, axis=1)
            if np.any(hip_length[unilateral] <= 1e-9):
                raise ValueError('mirrored native contact sampling requires distinct hip anchors')
            hip_axis /= np.maximum(hip_length[:, None], 1e-12)
            all_unilateral = np.flatnonzero(unilateral)
            if exact_mirror_pair:
                groups = [(driver_side == 'left', all_unilateral)]
            else:
                left_mask = left_active[all_unilateral]
                groups = []
                if np.any(left_mask):
                    groups.append((True, all_unilateral[left_mask]))
                if np.any(~left_mask):
                    groups.append((False, all_unilateral[~left_mask]))
            empty_mask = np.zeros(len(cursors), dtype=bool)
            for driver_is_left, q_idx in groups:
                d_side = 'left' if driver_is_left else 'right'
                opposite_side = 'right' if driver_is_left else 'left'
                opposite_protected = (
                    protected_joint_masks.get(f'{opposite_side}_ankle', empty_mask)[q_idx]
                    | protected_joint_masks.get(f'{opposite_side}_foot', empty_mask)[q_idx])
                q_idx = q_idx[~opposite_protected]
                if not q_idx.size:
                    continue
                normals = hip_axis[q_idx]
                weights = (np.ones(q_idx.size, dtype=float) if exact_mirror_pair
                           else np.asarray(contact_weights_by_side[d_side][q_idx], dtype=float))
                driver_indices = left_indices if driver_is_left else right_indices
                opposite_indices = right_indices if driver_is_left else left_indices
                knee_protected = protected_joint_masks.get(
                    f'{opposite_side}_knee', empty_mask)[q_idx]
                for segment in range(1, len(driver_indices)):
                    seg_mask = ~knee_protected if segment == 1 else np.ones(q_idx.size, dtype=bool)
                    sq = q_idx[seg_mask]
                    if not sq.size:
                        continue
                    sn = normals[seg_mask]
                    sw = weights[seg_mask]
                    driver_parent, driver_joint = driver_indices[segment - 1:segment + 1]
                    opposite_parent, opposite_joint = opposite_indices[segment - 1:segment + 1]
                    original = points[sq, opposite_joint] - points[sq, opposite_parent]
                    driver_vec = sampled[sq, driver_joint] - sampled[sq, driver_parent]
                    mirrored = driver_vec - 2.0 * np.sum(driver_vec * sn, axis=1, keepdims=True) * sn
                    if exact_mirror_pair:
                        orig_len = np.linalg.norm(original, axis=1, keepdims=True)
                        mir_len = np.linalg.norm(mirrored, axis=1, keepdims=True)
                        offset = np.where(
                            mir_len > 1e-12,
                            mirrored * (orig_len / np.maximum(mir_len, 1e-12)),
                            original)
                    else:
                        orig_len = np.linalg.norm(original, axis=1, keepdims=True)
                        mir_len = np.linalg.norm(mirrored, axis=1, keepdims=True)
                        u = original / np.maximum(orig_len, 1e-12)
                        v = mirrored / np.maximum(mir_len, 1e-12)
                        cross = _vec_cross(u, v)
                        sin_a = np.linalg.norm(cross, axis=1)
                        cos_a = np.clip(np.sum(u * v, axis=1), -1., 1.)
                        valid_axis = (sin_a > 1e-12) & (orig_len[:, 0] > 1e-12) & (mir_len[:, 0] > 1e-12)
                        antiparallel = (~valid_axis) & (cos_a < 0.) & (orig_len[:, 0] > 1e-12) & (mir_len[:, 0] > 1e-12)
                        theta = np.arctan2(sin_a, cos_a) * sw
                        k = cross / np.maximum(sin_a[:, None], 1e-12)
                        # k is orthogonal to original so the (k . original) term vanishes.
                        offset = (original * np.cos(theta)[:, None]
                                  + _vec_cross(k, original) * np.sin(theta)[:, None])
                        offset = np.where(
                            valid_axis[:, None], offset,
                            np.where(antiparallel[:, None], offset, original))
                        for bad in np.flatnonzero(antiparallel):
                            rotation, _ = Rotation.align_vectors(
                                mirrored[bad:bad + 1], original[bad:bad + 1])
                            offset[bad] = Rotation.from_rotvec(
                                rotation.as_rotvec() * sw[bad]).apply(original[bad])
                    sampled[sq, opposite_joint] = sampled[sq, opposite_parent] + offset

                driver_axis_all = sampled_side_axes.get(d_side)
                if driver_axis_all is not None:
                    if (driver_axis_all.shape != (len(cursors), 3)
                            or not np.isfinite(driver_axis_all[q_idx]).all()):
                        raise ValueError('mirrored native contact driver side axis is unavailable')
                    d_axis = driver_axis_all[q_idx]
                    inferred_axis = -(d_axis - 2.0 * np.sum(d_axis * normals, axis=1, keepdims=True) * normals)
                    forward = sampled[q_idx, opposite_indices[3]] - sampled[q_idx, opposite_indices[2]]
                    forward_length = np.linalg.norm(forward, axis=1, keepdims=True)
                    if np.any(forward_length <= 1e-9):
                        raise ValueError('mirrored native contact sampling produced a zero-length foot bone')
                    forward /= forward_length
                    inferred_axis -= forward * np.sum(inferred_axis * forward, axis=1, keepdims=True)
                    axis_length = np.linalg.norm(inferred_axis, axis=1, keepdims=True)
                    if np.any(axis_length <= 1e-9):
                        raise ValueError('mirrored native contact side axis became collinear')
                    inferred_axis /= axis_length
                    orig_forward = points[q_idx, opposite_indices[3]] - points[q_idx, opposite_indices[2]]
                    orig_forward /= np.linalg.norm(orig_forward, axis=1, keepdims=True)
                    orig_opp_all = original_side_axes.get(opposite_side)
                    if orig_opp_all is None:
                        od = original_side_axes[d_side][q_idx]
                        orig_axis = -(od - 2.0 * np.sum(od * normals, axis=1, keepdims=True) * normals)
                    else:
                        orig_axis = orig_opp_all[q_idx]
                    orig_axis = transport_sides(orig_axis, orig_forward, forward, orig_axis)
                    twist = np.arctan2(
                        np.sum(forward * _vec_cross(orig_axis, inferred_axis), axis=1),
                        np.sum(orig_axis * inferred_axis, axis=1)) * weights
                    blended_axis = (orig_axis * np.cos(twist)[:, None]
                                    + _vec_cross(forward, orig_axis) * np.sin(twist)[:, None])
                    if opposite_side not in sampled_side_axes:
                        original_opposite = original_side_axes.get(opposite_side)
                        if original_opposite is not None:
                            sampled_side_axes[opposite_side] = np.asarray(
                                original_opposite, dtype=float).copy()
                        else:
                            original_driver = np.asarray(
                                original_side_axes[d_side], dtype=float)
                            reflected_original = original_driver.copy()
                            valid_hip = hip_length > 1e-9
                            reflected_original[valid_hip] -= 2. * np.sum(
                                original_driver[valid_hip] * hip_axis[valid_hip],
                                axis=1, keepdims=True) * hip_axis[valid_hip]
                            sampled_side_axes[opposite_side] = -reflected_original
                    sampled_side_axes[opposite_side][q_idx] = blended_axis

    return (sampled, sampled_side_axes) if return_side_axes else sampled


def _unwrapped_track_yaw(directions, *, wrap):
    raw_yaw = np.arctan2(directions[:, 0], directions[:, 2])
    return np.unwrap(np.tile(raw_yaw, 3) if wrap else raw_yaw)


def _sample_track_directions(directions, first, last, alpha, *, wrap, smooth_limiter):
    yaw = _unwrapped_track_yaw(directions, wrap=wrap)[:, None]
    if wrap:
        count = len(directions)
        yaw_first, yaw_last = first + count, last + count
        yaw_last += (last <= first) * count
    else:
        yaw_first, yaw_last = first, last
    pitch = np.arctan2(directions[:, 1],
                       np.linalg.norm(directions[:, [0, 2]], axis=1))[:, None]
    sampled_yaw = hermite_samples(
        yaw, yaw_first, yaw_last, alpha, wrap=False,
        smooth_limiter=smooth_limiter)[:, 0]
    sampled_pitch = hermite_samples(
        pitch, first, last, alpha, wrap=wrap,
        smooth_limiter=smooth_limiter)[:, 0]
    return np.column_stack((np.cos(sampled_pitch) * np.sin(sampled_yaw),
                            np.sin(sampled_pitch),
                            np.cos(sampled_pitch) * np.cos(sampled_yaw)))
