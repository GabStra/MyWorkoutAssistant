"""Evaluate height contracts and unsupported floor clearance on native contact samples."""
from __future__ import annotations

import numpy as np

from ...contact_constraints import height_only_contract_heights
from ...rig_sampling import _native_sampling_rig, sample_rig


def final_pose_contract_state(rig, coordinates, contract, *, cyclic=False,
                              contact_foot_tracks=None,
                              subframe_cursors=None,
                              keyframe_points=None,
                              keyframe_side_axes=None,
                              subframe_points=None,
                              subframe_side_axes=None):
    """One production final-pose evaluation state for a height contract.

    Keys and qualified quarter subframes are sampled through ``sample_rig``
    (socket projection plus contact-foot IK) and one keyframe-derived scalar
    per episode is measured on the final keyframes.  Objective, playback
    helper, capture roundtrip and the focused agreement regression must all
    consume this function so no consumer silently re-centers a sample subset.
    """
    coords = np.asarray(coordinates, dtype=float)
    count = len(coords)
    if count < 1:
        raise ValueError('final pose contract state requires at least one frame')
    sampling = {**rig, 'coordinates': coords}
    if contact_foot_tracks is not None:
        sampling['contactFootTracks'] = contact_foot_tracks
    elif sampling.get('contactFootTracks') is None:
        sampling.pop('contactFootTracks', None)
    if keyframe_points is None or keyframe_side_axes is None:
        key_points, sampled_key_axes = sample_rig(
            sampling, np.arange(count, dtype=float), wrap=cyclic,
            return_side_axes=True)
        if keyframe_points is None:
            keyframe_points = key_points
        if keyframe_side_axes is None:
            keyframe_side_axes = sampled_key_axes
    if subframe_cursors is None:
        interval_count = count if cyclic else count - 1
        subframe_cursors = (np.arange(interval_count)[:, None]
                            + np.array([.25, .5, .75])).ravel()
    subframe_cursors = np.asarray(subframe_cursors, dtype=float).reshape(-1)
    if subframe_points is None or subframe_side_axes is None:
        sampled_sub_points, sampled_sub_axes = sample_rig(
            sampling, subframe_cursors, wrap=cyclic, return_side_axes=True)
        if subframe_points is None:
            subframe_points = sampled_sub_points
        if subframe_side_axes is None:
            subframe_side_axes = sampled_sub_axes
    heights = height_only_contract_heights(keyframe_points, contract)
    relative = np.asarray(contract.get('relativeMask'), dtype=bool)
    episode_index = np.asarray(contract.get('episodeIndex'), dtype=int)
    first = np.floor(subframe_cursors).astype(int)
    last = ((first + 1) % count if cyclic
            else np.minimum(first + 1, count - 1))
    return {
        'keyframePoints': np.asarray(keyframe_points, dtype=float),
        'keyframeSideAxes': keyframe_side_axes,
        'subframePoints': np.asarray(subframe_points, dtype=float),
        'subframeSideAxes': subframe_side_axes,
        'subframeCursors': subframe_cursors,
        'heights': heights,
        'firstFrames': first,
        'lastFrames': last,
        'subframeEpisodeIds': episode_index[first],
        'subframeRelativeActive': (
            relative[first] & relative[last]
            & (episode_index[first] == episode_index[last])
            & (episode_index[first] >= 0)),
        'sampling': 'production_sample_rig',
        'keyframeScalar': 'episode_mean_of_final_pose_keys',
    }


def unanchored_floor_clearance_lift(rig, floor, pinned, *, cyclic, subdivisions=4):
    """A constant placement correction cannot change motion or break a loop seam."""
    if floor is None or np.any(pinned):
        return 0.0
    count = len(rig['coordinates'])
    cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    points = sample_rig(rig, cursors, wrap=cyclic)
    return max(0.0, float(floor) - float(points[:, :, 1].min()))


def free_joint_floor_clearance_lift(rig, floor, pinned, *, cyclic, subdivisions=4):
    """Raise only the unsupported interpolated path above the floor.

    Planted contacts keep their anchors; a constant root lift is recovered by
    a later freeze-root plant projection so stance does not float away.
    """
    if floor is None:
        return 0.0
    if not np.any(pinned):
        return unanchored_floor_clearance_lift(rig, floor, pinned, cyclic=cyclic, subdivisions=subdivisions)
    count = len(rig['coordinates'])
    cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    points = sample_rig(rig, cursors, wrap=cyclic)
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % count
    planted = pinned[first] & pinned[last]
    heights = np.asarray(points[:, :, 1], dtype=float)
    heights[planted] = np.inf
    lowest = float(np.min(heights))
    if not np.isfinite(lowest):
        return 0.0
    return max(0.0, float(floor) - lowest)


def native_active_contact_ownership(tracks, *, count, cursors=None, cyclic=False, subdivisions=4):
    """Per-foot cursor ownership from the active native material contact tracks.

    A native side track that is active at a cursor binds that shoe's material to
    a physical support target. The shoe is anchored geometry, not free flight, so
    a rig-wide floor lift must not use its vertices to justify a global
    translation. Ownership is the union of the two frames enclosing each cursor,
    matching how interpolated playback reaches the measured samples.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return {}
    if cursors is None:
        cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    first = np.floor(np.asarray(cursors, dtype=float)).astype(int)
    last = np.ceil(np.asarray(cursors, dtype=float)).astype(int) % count
    ownership = {}
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        active = np.asarray(track.get('active'), dtype=bool)
        if active.shape != (count,) or not active.any():
            continue
        ownership[side] = active[first] | active[last]
    return ownership


def _free_material_sampling_rig(rig, owned, cursors):
    """Ephemeral sampling view that drops contact samples the free-foot measure discards.

    The free outsole measure only scores cursors a side does not own; those owned
    cursors are excluded from the result, so the sampler must not run their
    contact IK. A cursor is contact-corrected only when one of its enclosing
    frames is active, and those are exactly the cursors ``owned`` marks, so
    deactivating an owned side leaves every free cursor unchanged. Mirrored-leg
    playback can still use an owned side as the unilateral driver of the free
    contralateral chain, so such a driver keeps its samples.
    """
    tracks = rig.get('contactFootTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2 or not owned:
        return rig
    execution = rig.get('_canonicalExecutionForSampling') or {}
    empty = np.zeros(len(np.asarray(cursors).reshape(-1)), dtype=bool)
    left = empty if owned.get('left') is None else np.asarray(owned['left'], dtype=bool)
    right = empty if owned.get('right') is None else np.asarray(owned['right'], dtype=bool)
    drivers = set()
    if execution.get('legs') == 'mirrored':
        if np.any(left & ~right):
            drivers.add('left')
        if np.any(right & ~left):
            drivers.add('right')
    masked = dict(tracks)
    for side in ('left', 'right'):
        track = masked.get(side)
        if track is None or side not in owned or side in drivers:
            continue
        masked[side] = {
            **track,
            'active': [False] * len(track['active']),
            'anchorIds': [None] * len(track['anchorIds']),
            'episodes': [],
        }
    return {**rig, 'contactFootTracks': masked}


def free_material_floor_clearance_lift(payload, pinned, *, cyclic, subdivisions=4):
    """Measure outsole clearance on dense playback, excluding verified plants."""
    floor = payload.get('renderFloorY')
    pitches = payload.get('footRestPitchRadians') or {}
    if floor is None:
        return 0.0

    from ...shoe_geometry import _sample_material_foot_geometry, foot_scale_from_pose, shoe_vertices
    from ...contact_exposures import contact_frame_bounds
    from ...support_contacts import (
        motion_space_support_evidence, motion_support_contacts, observed_ground_contact_mask,
    )

    rig = _native_sampling_rig(payload)
    frames, names = payload['frames'], payload['jointNames']
    count = len(frames)
    pinned = np.asarray(pinned, dtype=bool)
    if pinned.shape != (count, len(names)):
        raise ValueError('pinned mask must match playback frame and joint counts')
    cursors = np.arange(count * subdivisions if cyclic else (count - 1) * subdivisions + 1) / subdivisions
    owned = native_active_contact_ownership(
        (payload.get('fixedRig') or {}).get('contactFootTracks'),
        count=count, cursors=cursors, cyclic=cyclic)
    points, side_axes = sample_rig(
        _free_material_sampling_rig(rig, owned, cursors), cursors, wrap=cyclic,
        return_side_axes=True)
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % count
    evidence = motion_space_support_evidence(payload)
    ground = observed_ground_contact_mask(evidence, names, count)
    full_sole = np.zeros_like(ground)
    for contact in motion_support_contacts(evidence):
        if contact.get('contactState') == 'full_sole' and contact.get('jointName') in names:
            start, end = contact_frame_bounds(contact, count)
            joint = str(contact['jointName'])
            joints = [joint]
            if joint.endswith(('_ankle', '_foot')):
                side = joint.split('_', 1)[0]
                joints = [f'{side}_ankle', f'{side}_foot']
            for name in joints:
                if name in names:
                    full_sole[start:end + 1, names.index(name)] = True

    axes = _sample_material_foot_geometry(
        payload, cursors, points, side_axes_override=side_axes)
    scale = foot_scale_from_pose(
        np.asarray([frames[0]['joints'][name] for name in names]), names)
    maximum_lift = 0.0
    for side in ('left', 'right'):
        ankle_name, toe_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or toe_name not in names:
            continue
        pitch = float(pitches[side]) if side in pitches else None
        ankle, toe = names.index(ankle_name), names.index(toe_name)
        planted = (pinned[first, toe] & pinned[last, toe]
                   & full_sole[first, toe] & full_sole[last, toe]
                   & ground[first, toe] & ground[last, toe])
        free = ~planted
        side_owned = owned.get(side)
        if side_owned is not None:
            free &= ~side_owned
        if not np.any(free):
            continue
        vertices = shoe_vertices(
            points[:, ankle], points[:, toe], axes[side]['lateral'], pitch, scale,
            orientation=axes[side].get('orientation'),
            native_geometry=axes[side].get('nativeGeometry'))
        minimum = float(vertices[free, :, 1].min())
        maximum_lift = max(maximum_lift, float(floor) - minimum)
    return max(0.0, maximum_lift)
