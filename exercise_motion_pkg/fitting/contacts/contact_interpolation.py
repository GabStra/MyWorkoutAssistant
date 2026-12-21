"""Contact-aware fixed-rig sampling that preserves closed leg chains."""

from __future__ import annotations

from exercise_motion_pkg.contact_sampling import (
    ContactFootIKUnreachable, _fullsole_heading_rotation, _legacy_contact_query_frames,
    _native_episode_by_frame, _native_interval_contact_mask, _native_lowest_admissible_sole_points,
    _native_material_point, _native_mirrored_leg_sampling_authority, _native_rolling_interval_id,
    _native_vertical_planes_match, _project_fullsole_contact, _rotate_about_unit_axis,
    _sample_leg_track, _sample_native_material_contact_tracks, _sample_track_directions,
    _solve_interpolated_contact_leg, _solve_knee, _unit_row, _unwrapped_track_yaw,
    _validated_side_track, build_contact_foot_tracks, is_native_rolling_interval_episode,
    mirrored_leg_pairs_in_phase, native_lowest_admissible_sole_point, native_rolling_interval_continues,
    project_supported_material_contact, rebind_native_contact_geometry, sample_contact_foot_tracks,
    validate_native_track_options,
)
from exercise_motion_pkg.contact_tracks import (
    _validated_native_side_track, suppress_native_foot_pins, validate_native_contact_track_geometry,
)

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES
from exercise_motion_pkg.rig_interpolation import hermite_samples


def native_material_contact_tracks(rig, keypoints, pinned_mask, side_axes, episodes,
                                   *, anchor_ids=None, cyclic=False, evidence=None):
    """Build v2 tracks after every active native episode has a bound material point."""
    names = list(rig.names if hasattr(rig, 'names') else rig['jointNames'])
    points = np.asarray(keypoints, dtype=float)
    pinned = np.asarray(pinned_mask, dtype=bool)
    axes = {side: np.asarray((side_axes or {}).get(side), dtype=float)
            for side in ('left', 'right')}
    identities = None if anchor_ids is None else np.asarray(anchor_ids, dtype=object)
    count = len(points)
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or pinned.shape != points.shape[:2] or not np.isfinite(points).all()
            or identities is not None and identities.shape != pinned.shape):
        raise ValueError('native contact track inputs are malformed')
    result = {'version': 2}
    for side in ('left', 'right'):
        foot_name, ankle_name = f'{side}_foot', f'{side}_ankle'
        if foot_name not in names or ankle_name not in names:
            continue
        side_axis = axes[side]
        if side_axis.shape != (count, 3) or not np.isfinite(side_axis).all():
            raise ValueError(f'{side} native contact track needs finite pose-aware side axes')
        ankle_i, foot_i = names.index(ankle_name), names.index(foot_name)
        direction = points[:, foot_i] - points[:, ankle_i]
        lengths = np.linalg.norm(direction, axis=1)
        if np.any(lengths <= 1e-9):
            raise ValueError(f'{side} native contact track has a zero-length foot bone')
        active = pinned[:, foot_i]
        side_episodes = _ordered_native_episodes(
            list((episodes or {}).get(side, [])), side)
        result[side] = {
            'active': active.tolist(),
            'directions': (direction / lengths[:, None]).tolist(),
            'sideAxes': side_axis.tolist(),
            'anchorIds': (identities[:, foot_i].tolist() if identities is not None
                          else [None] * count),
            'episodes': side_episodes,
        }
        _validated_native_side_track(result[side], count, side)
    # Normalise contiguous leftover fragments first: a fragment can sit at the
    # loop seam, and the seam reconciliation below must win over its neighbour.
    reconcile_fragment_material_targets(result)
    if cyclic:
        reconcile_cyclic_seam_material_targets(result)
    # A one-frame full-sole patch inside a longer pivot run binds the same
    # material point but a different region label, so the fragment reconciler
    # skips it and it keeps a spurious second world target plus sole flattening.
    # Demote it to the bordering pivot (heel lift) after the seam has settled
    # the neighbouring targets so all three share one stationary target. The
    # demotion is gated on the producer's retained per-frame sole review: a
    # short full sole that the source actually observed stays authoritative.
    reconcile_full_sole_fragment_targets(result, evidence)
    return result


def _ordered_native_episodes(episodes, side):
    """Return episodes in the ascending frame order every playback path requires.

    Production binding groups and prioritises contacts by anchor ownership, so
    its emission order is not necessarily the frame order (a nested exact
    episode can be bound before the umbrella run that starts earlier). The
    serialized playback contract validates episodes as a strictly ascending,
    non-overlapping sequence; sort the producer output instead of relying on
    consumers to tolerate an arbitrary order.
    """
    def frame_bounds(episode):
        if not isinstance(episode, dict):
            raise ValueError(f'{side} native contact episode is malformed')
        start, end = episode.get('startFrame'), episode.get('endFrame')
        if (isinstance(start, bool) or not isinstance(start, int)
                or isinstance(end, bool) or not isinstance(end, int)):
            raise ValueError(f'{side} native contact episode frame bounds are malformed')
        return start, end

    return sorted(episodes, key=frame_bounds)


def _same_native_material_identity(first, second, tolerance=1e-6):
    """True only when two episodes describe the same stationary shoe material point."""
    anchor = first.get('anchorId')
    if anchor is None or anchor != second.get('anchorId'):
        return False
    return _same_native_material_geometry(first, second, tolerance)


def _same_native_material_geometry(first, second, tolerance=1e-6, *, ignore_role=False):
    """True when two episodes bind the same material point on the same shoe plane.

    Contact identity (the anchor id) is intentionally excluded: overlapping
    reviewed contacts can leave an anonymous one-frame fragment that binds the
    same triangle, barycentric point, local material offset and support plane as
    its neighbour. Such a fragment is a bookkeeping leftover, not a repositioned
    contact.

    ``ignore_role`` relaxes only the region label, never the material point: a
    one-frame ``full_sole`` patch can sit inside a longer forefoot/heel pivot
    while binding the *identical* material triangle and offset. That label
    mismatch is what keeps such a fragment from being reconciled as the same
    stationary point; callers that have already proven the physical binding is
    identical pass ``ignore_role=True`` so the sole-flattening label can be
    demoted (heel lift) instead of publishing a spurious second world target.
    """
    if str(first.get('mode')) != 'stationary' or str(second.get('mode')) != 'stationary':
        return False
    if first.get('primitiveId') != second.get('primitiveId'):
        return False
    if not ignore_role and first.get('regionRole') != second.get('regionRole'):
        return False
    try:
        if int(first['triangleIndex']) != int(second['triangleIndex']):
            return False
        first_bary = np.asarray(first['barycentric'], dtype=float)
        second_bary = np.asarray(second['barycentric'], dtype=float)
        first_offset = np.asarray(first['materialOffsetLocalMeters'], dtype=float)
        second_offset = np.asarray(second['materialOffsetLocalMeters'], dtype=float)
        first_reference = float(first['referenceLengthMeters'])
        second_reference = float(second['referenceLengthMeters'])
        first_normal = np.asarray(first['surfaceNormal'], dtype=float)
        second_normal = np.asarray(second['surfaceNormal'], dtype=float)
        first_plane = float(first['planeOffsetMeters'])
        second_plane = float(second['planeOffsetMeters'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return (first_bary.shape == (3,) and second_bary.shape == (3,)
            and np.allclose(first_bary, second_bary, atol=tolerance, rtol=0.)
            # The cached local material offset and its reference bone length
            # define the physical shoe point; identical triangles/barycentrics
            # can still describe a different point through these fields.
            and first_offset.shape == (3,) and second_offset.shape == (3,)
            and np.allclose(first_offset, second_offset, atol=tolerance, rtol=0.)
            and np.isfinite(first_reference) and np.isfinite(second_reference)
            and abs(first_reference - second_reference) <= tolerance
            and first_normal.shape == (3,) and second_normal.shape == (3,)
            and np.allclose(first_normal, second_normal, atol=tolerance, rtol=0.)
            and abs(first_plane - second_plane) <= tolerance)


def reconcile_cyclic_seam_material_targets(tracks):
    """Give one stationary material contact split by the loop seam a single world target.

    A cyclic clip can represent one continuous stationary shoe contact as two
    episodes: the run ending at the last frame and the run starting at frame 0.
    Each run is bound independently, so the two halves can derive different
    ``targetWorld`` anchors for the *same* material point. The loop seam then
    pins the same material to two world points, and playback interpolation
    between them registers as a stationary-contact residual.

    This reconciles only the two loop-seam halves of one stationary contact
    (identical anchor, geometry, plane and material triangle). They are given
    the midpoint world anchor so the shared material has one target across the
    seam. Released, sliding, repositioned, full-sole, height-only or otherwise
    distinct contacts keep their own targets.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        episodes = track.get('episodes')
        active = track.get('active')
        if not isinstance(episodes, list) or not isinstance(active, (list, tuple)):
            continue
        count = len(active)
        if count < 2 or not episodes:
            continue
        start_episodes = [episode for episode in episodes
                          if episode.get('startFrame') == 0]
        end_episodes = [episode for episode in episodes
                        if episode.get('endFrame') == count - 1]
        for first in start_episodes:
            for last in end_episodes:
                if first is last or not _same_native_material_identity(first, last):
                    continue
                first_target = np.asarray(first.get('targetWorld'), dtype=float)
                last_target = np.asarray(last.get('targetWorld'), dtype=float)
                if (first_target.shape != (3,) or last_target.shape != (3,)
                        or not np.isfinite(first_target).all()
                        or not np.isfinite(last_target).all()):
                    continue
                shared = 0.5 * (first_target + last_target)
                first['targetWorld'] = shared.tolist()
                last['targetWorld'] = shared.tolist()
    return tracks


def reconcile_fragment_material_targets(tracks):
    """Give a short contiguous fragment the target of its stationary neighbour.

    Overlapping reviewed contacts can split one stationary material point into
    adjacent runs where a later contact owns only the leftover frames. The
    fragment is bound independently, so it can publish a target metres-away from
    the neighbour that covers the rest of the contact. A per-frame consumer that
    pins each run's own target then jumps the whole body for one frame. Merging
    only same-material contiguous fragments (shorter than half of its neighbour)
    keeps every genuine relocation and release untouched.

    A fragment is a bookkeeping leftover only when all of the following hold:
    the runs are frame-contiguous (no observed release), both bind the exact same
    triangle, barycentric point, local material offset, reference length, support
    normal and plane offset, and the fragment is at most half as long as the run
    that owns the rest of the contact. Two comparable spans are treated as
    distinct contacts, and any repositioned material point or plane keeps its own
    target. Call this before :func:`reconcile_cyclic_seam_material_targets`; a
    seam half can itself be a fragment, and the seam target must be applied last.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        episodes = track.get('episodes')
        if not isinstance(episodes, list) or len(episodes) < 2:
            continue
        ordered = sorted(episodes, key=lambda episode: (
            int(episode.get('startFrame', 0)), int(episode.get('endFrame', 0))))
        group = [ordered[0]]
        for episode in ordered[1:]:
            previous = group[-1]
            contiguous = (int(episode.get('startFrame', -1))
                          == int(previous.get('endFrame', -2)) + 1)
            if contiguous and _same_native_material_geometry(episode, previous):
                group.append(episode)
                continue
            _share_fragment_material_target(group)
            group = [episode]
        _share_fragment_material_target(group)
    return tracks


def _share_fragment_material_target(group):
    """Unify a contiguous same-material run on the target of its longest episode.

    The longest run owns the rest of the contact and therefore its target is the
    minimal, stable authority; fragments are only rewritten when they are at most
    half its span and bind identical material geometry.
    """
    if len(group) < 2:
        return
    spans = {
        id(episode): int(episode.get('endFrame', 0)) - int(episode.get('startFrame', 0)) + 1
        for episode in group
    }
    longest = max(group, key=lambda episode: (
        spans[id(episode)], -int(episode.get('startFrame', 0))))
    longest_span = spans[id(longest)]
    target = longest.get('targetWorld')
    if target is None:
        return
    target = np.asarray(target, dtype=float)
    if target.shape != (3,) or not np.isfinite(target).all():
        return
    for episode in group:
        if episode is longest:
            continue
        fragment_span = spans[id(episode)]
        if fragment_span * 2 > longest_span:
            # Comparable spans are two real contacts, not a leftover fragment.
            continue
        if not _same_native_material_geometry(episode, longest):
            continue
        episode['targetWorld'] = target.tolist()


def _observed_toe_pivot_supports_fragment(evidence, side, start, end, count):
    """Whether the retained source review resolves every fragment frame as toe pivot.

    The episode's ``regionRole`` is a binding label, not proof that the sole was
    observed flat.  A short ``full_sole`` episode may be a bookkeeping artifact
    of a coarse contact chunk, but it may equally be a genuine brief flat sole.
    Only the producer's per-frame foot-patch review can tell them apart.

    Returns ``True`` only when the exact retained row for every fragment frame
    resolves to ``toe_only`` (an isolated ``unknown`` between observed toe
    pivots counts, matching :func:`observed_full_sole_patch_support_at_time`).
    A ``full_sole`` row, an unverified row, a missing review, or a missing
    fit-clock mapping returns ``False`` so the caller never relabels on a guess.
    """
    if side not in {'left', 'right'} or not isinstance(evidence, dict):
        return False
    patch = evidence.get('footPatchEvidence') or {}
    if patch.get('available') is not True:
        return False
    times = patch.get('sourceTimesSec')
    states = ((patch.get('feet') or {}).get(side) or {}).get('states')
    if (not isinstance(times, list) or not isinstance(states, list)
            or not times or len(times) != len(states)):
        return False
    try:
        mapping = (list(evidence['_fitFrameStateIndices'])
                   if evidence.get('_fitFrameStateIndices') is not None else None)
    except TypeError:
        mapping = None
    if mapping is not None and len(mapping) == count:
        indexes = [int(value) for value in mapping[start:end + 1]]
    elif len(states) == count:
        # Equal-length legacy tracks carry an unambiguous index mapping.
        indexes = list(range(start, end + 1))
    else:
        return False
    if len(indexes) != end - start + 1:
        return False
    from exercise_motion_pkg.contact_constraints import observed_full_sole_patch_support_at_time
    for index in indexes:
        if index < 0 or index >= len(times):
            return False
        if observed_full_sole_patch_support_at_time(
                evidence, side, times[index]) != 'toe_only':
            return False
    return True


def reconcile_full_sole_fragment_targets(tracks, evidence=None):
    """Bind a short full-sole fragment to the pivoting stationary run it splits.

    A one-frame ``full_sole`` patch can be inserted inside a longer stationary
    forefoot/heel contact while binding the exact same material point (triangle,
    barycentric, local offset, reference length, support normal and plane).  Its
    region label differs, so :func:`reconcile_fragment_material_targets` leaves
    it alone; it then publishes its own world target and sole-flattening normal.
    The pinned material point appears to jump by centimetres for a single frame,
    and the flat-sole projection can force the planted leg taut at that frame.

    This demotes only bookkeeping fragments.  A ``full_sole`` stationary episode
    that is shorter than half the longer stationary pivot run bordering it, and
    whose material binding is identical ignoring the region label, is relabelled
    to that pivot role, loses its ``soleNormalLocalMeters`` (the heel is allowed
    to lift) and adopts that run's world target.  Genuine flat-sole contact
    (comparable span), mixed pivot roles and repositioned material keep their own
    target and sole normal.

    The relabel additionally requires positive source evidence: every fragment
    frame must resolve to an observed ``toe_only`` pivot row in
    ``evidence['footPatchEvidence']``.  A short episode that the source really
    observed as ``full_sole``, or one whose fit-clock row is unverified, keeps
    its role, sole normal and world target.  When the producer supplies no
    usable provenance, no role relabel happens at all.

    Run this after :func:`reconcile_fragment_material_targets` and, for cyclic
    clips, after :func:`reconcile_cyclic_seam_material_targets`, so the fragment
    adopts the seam-reconciled target rather than one ragged half.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        episodes = track.get('episodes')
        if not isinstance(episodes, list) or len(episodes) < 2:
            continue
        count = len(track.get('active') or [])
        if not count:
            continue
        ordered = sorted(episodes, key=lambda episode: (
            int(episode.get('startFrame', 0)), int(episode.get('endFrame', 0))))
        for index, fragment in enumerate(ordered):
            if (str(fragment.get('regionRole')) != 'full_sole'
                    or str(fragment.get('mode')) != 'stationary'
                    or fragment.get('targetWorld') is None):
                continue
            fragment_start = int(fragment.get('startFrame', -1))
            fragment_end = int(fragment.get('endFrame', -2))
            if not _observed_toe_pivot_supports_fragment(
                    evidence, side, fragment_start, fragment_end, count):
                continue
            neighbours = []
            if index > 0:
                neighbours.append(ordered[index - 1])
            if index + 1 < len(ordered):
                neighbours.append(ordered[index + 1])
            candidates = []
            for neighbour in neighbours:
                if str(neighbour.get('regionRole')) == 'full_sole':
                    continue
                contiguous = (
                    int(neighbour.get('endFrame', -2)) + 1 == fragment_start
                    or fragment_end + 1 == int(neighbour.get('startFrame', -1)))
                if (contiguous and neighbour.get('targetWorld') is not None
                        and _same_native_material_geometry(
                            fragment, neighbour, ignore_role=True)):
                    candidates.append(neighbour)
            if not candidates:
                continue
            if len({str(item.get('regionRole')) for item in candidates}) != 1:
                # Mixed pivot roles on either side: no single heel-lift label.
                continue
            longest = max(candidates, key=lambda episode: (
                int(episode.get('endFrame', 0)) - int(episode.get('startFrame', 0)) + 1,
                -int(episode.get('startFrame', 0))))
            longest_span = (int(longest.get('endFrame', 0))
                            - int(longest.get('startFrame', 0)) + 1)
            fragment_span = fragment_end - fragment_start + 1
            if fragment_span * 2 > longest_span:
                # Comparable span: a real flat-sole contact, not a leftover.
                continue
            target = np.asarray(longest.get('targetWorld'), dtype=float)
            if target.shape != (3,) or not np.isfinite(target).all():
                continue
            fragment['targetWorld'] = target.tolist()
            fragment['regionRole'] = str(longest.get('regionRole'))
            fragment.pop('soleNormalLocalMeters', None)
    return tracks


def _priority_ordered_native_contacts(contacts, foot_name, count):
    """Order stationary foot contacts so narrower exact episodes own their frames.

    A reviewed stance can publish a broad forefoot/sole umbrella plus exact
    chunk episodes for the same anchor group. The narrower episode is the exact
    representation of the reviewed interval; the umbrella only fills the frames
    those exact episodes do not cover.
    """
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact

    eligible = []
    for index, contact in enumerate(contacts):
        # A height-only surface contact is not a stationary pin and therefore
        # fails ``is_stationary_contact`` by design. It still owns the vertical
        # support plane for that frame (rolling, toe/heel pivot or a lateral
        # side-of-foot tilt), so the native material binder must see it.
        if (contact.get('jointName') != foot_name
                or contact.get('contactState') not in {'heel_only', 'forefoot', 'toe_only', 'full_sole'}
                or (not is_stationary_contact(contact)
                    and contact.get('verticalOnly') is not True)):
            continue
        start, end = contact_frame_bounds(contact, count)
        if end < start:
            continue
        eligible.append((index, contact, start, end))
    anchor_spans = {}
    for _, contact, start, end in eligible:
        anchor = contact.get('anchorGroupId')
        if anchor:
            anchor_spans.setdefault(str(anchor), []).append((start, end))

    def sort_key(item):
        index, contact, start, end = item
        spans = anchor_spans.get(str(contact.get('anchorGroupId'))) or []
        nested = len(spans) > 1
        return (0 if nested else 1, (end - start) if nested else 0, index)

    return sorted(eligible, key=sort_key)


def grounded_material_target(material_points, normal, plane_offset):
    """Robust tangential material target projected onto its supplied support plane.

    ``material_points`` are the per-frame positions of the one selected shoe
    material triangle on the source pose.  Their median removes reconstruction
    drift and keeps a stationary physical point. The caller owns whether the
    supplied plane is independently observed or an inferred scene-floor gauge;
    this projection does not promote its authority. A non-finite plane offset means the
    support is unknown: the raw median is returned unchanged so no contact
    height is fabricated.
    """
    material_points = np.asarray(material_points, dtype=float)
    if (material_points.ndim != 2 or material_points.shape[1] != 3
            or not len(material_points) or not np.isfinite(material_points).all()):
        raise ValueError('material target needs finite (frames, 3) points')
    target = np.median(material_points, axis=0)
    normal = np.asarray(normal, dtype=float)
    if normal.shape != (3,) or not np.isfinite(normal).all():
        raise ValueError('material target support normal is malformed')
    try:
        plane_offset = float(plane_offset)
    except (TypeError, ValueError, OverflowError):
        return target
    if not np.isfinite(plane_offset):
        return target
    length = float(np.linalg.norm(normal))
    if length <= 1e-12:
        raise ValueError('material target support normal is degenerate')
    normal = normal / length
    return target + (plane_offset - float(np.dot(target, normal))) * normal


def _bind_native_material_episode(vertices, triangles, points, side_axes, active_frames,
                                  ankle_i, foot_i, role, normal, plane_offset,
                                  side_geometry, side, *, vertical_only=False, center_forefoot=False):
    """Bind one exact material triangle across a contiguous active frame run."""
    from exercise_motion_pkg.body_surface_geometry import (native_shoe_region_candidates,
                                        select_native_shoe_material_point)
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame

    candidates = native_shoe_region_candidates(
        vertices, triangles, points[:, ankle_i], points[:, foot_i],
        side_axes, active_frames, role)
    if center_forefoot:
        # A complete planted sole is not a single lowest corner of a tilted
        # reconstruction. Use the same anatomical location on both sides.
        edge = NATIVE_SHOE_SOLE_RING_VERTICES[-2:]
        candidates = [(i, np.isin(face, edge).astype(float) * .5)
                      for i, face in enumerate(triangles)
                      if all(vertex in face for vertex in edge)]
    binding = select_native_shoe_material_point(
        vertices, triangles, candidates, active_frames, normal, plane_offset)
    triangle_index = binding['triangleIndex']
    barycentric = np.asarray(binding['barycentric'], dtype=float)
    material = np.einsum('v,fvc->fc', barycentric,
                         vertices[active_frames][:, triangles[triangle_index]])
    local_offsets = []
    reference_length = float(side_geometry['ankleToFootJointLengthMeters'])
    for frame, point in zip(active_frames, material):
        forward, lateral, up, length = native_foot_bone_frame(
            points[frame, ankle_i], points[frame, foot_i], side_axes[frame])
        factor = float(length[0]) / reference_length
        delta = point - points[frame, ankle_i]
        local_offsets.append(np.array([np.dot(delta, forward),
                                       np.dot(delta, lateral),
                                       np.dot(delta, up)]) / factor)
    local_offset = np.median(np.asarray(local_offsets), axis=0)
    # The compact offset is only a cache; verify it against the exact selected
    # native triangle at every episode frame before publishing.
    for frame, point, offset in zip(active_frames, material, local_offsets):
        forward, lateral, up, length = native_foot_bone_frame(
            points[frame, ankle_i], points[frame, foot_i], side_axes[frame])
        rebuilt = points[frame, ankle_i] + (forward * offset[0]
            + lateral * offset[1] + up * offset[2]) * (float(length[0]) / reference_length)
        if not np.allclose(rebuilt, point, atol=1e-8, rtol=0.):
            raise ValueError(f'{side} native material binding cache changes across the episode')
    episode = {
        'triangleIndex': triangle_index, 'barycentric': binding['barycentric'],
        'materialOffsetLocalMeters': local_offset.tolist(),
        'referenceLengthMeters': reference_length,
        'surfaceNormal': normal.tolist(), 'planeOffsetMeters': plane_offset,
        'targetWorld': np.asarray(binding['targetWorld'], dtype=float).tolist(),
        # This XYZ comes from the reconstructed shoe, not a source measurement.
        'worldXyzObserved': False,
    }
    if role == 'full_sole' and not vertical_only:
        # A stationary full sole is a material plane, not a single anchor: its
        # rendered sole orientation travels with the track so every consumer can
        # impose the same ankle/sole physical pose. A height-only rolling
        # contact must not publish a sole normal: that would flatten a toe,
        # heel or side-of-foot pivot into a full-sole pose the source never made.
        episode['soleNormalLocalMeters'] = _native_sole_normal_local(
            vertices, active_frames, points, ankle_i, foot_i, side_axes, side).tolist()
    return episode


def _native_sole_normal_local(vertices, frames, points, ankle_i, foot_i,
                              side_axes, side):
    """Rendered sole-plane normal expressed in the rigid ankle/foot body frame.

    The six sole-ring samples of the native shoe are coplanar and rigidly
    attached to the ``(forward, lateral, up)`` material frame, so a single
    body-frame normal describes the rendered sole orientation at every episode
    frame. Storing it here lets every downstream consumer (encoder, sampler and
    playback) share one physical full-sole pose basis without re-deriving the
    shoe geometry.
    """
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame

    frames = np.asarray(frames, dtype=int)
    if not len(frames):
        raise ValueError(f'{side} native sole normal needs at least one frame')
    sole = np.asarray(vertices, dtype=float)[frames][:, NATIVE_SHOE_SOLE_RING_VERTICES]
    centered = sole - sole.mean(axis=1, keepdims=True)
    _, _, vectors = np.linalg.svd(centered, full_matrices=False)
    normals = vectors[:, -1, :]
    local = []
    for frame, normal in zip(frames, normals):
        forward, lateral, up, _ = native_foot_bone_frame(
            points[frame, ankle_i], points[frame, foot_i], side_axes[frame])
        if float(np.dot(normal, up)) < 0.:
            normal = -normal
        local.append([float(np.dot(normal, forward)),
                      float(np.dot(normal, lateral)),
                      float(np.dot(normal, up))])
    body = np.median(np.asarray(local, dtype=float), axis=0)
    length = float(np.linalg.norm(body))
    if not np.isfinite(length) or length <= 1e-9:
        raise ValueError(f'{side} native sole normal is degenerate')
    return body / length


def _inferred_mesh_sole_ground_eligible(evidence, side, foot_name):
    """Whether a validated visual review supports mesh-derived sole grounding.

    The source-pose ankle interval proves presence and stationarity at a
    reconstructed position; the calibrated shoe mesh supplies the only physical
    sole geometry. Grounding still needs the independent visual review to report
    the same foot as a stationary full sole on the ground with continuous
    contact, and it must never override an elevated support surface. This never
    manufactures an observed patch or an observed world point: the resulting
    episode has an ``inferred-mesh-sole`` identity and the full-sole solver
    postchecks its plane, anchor and stationarity like any native episode.
    """
    if (evidence or {}).get('elevatedSupportSurfaces'):
        return False
    if not isinstance(foot_name, str) or not foot_name.endswith('_foot'):
        return False
    from exercise_motion_pkg.contracts.foot_endpoint_evidence import source_foot_endpoint_readiness
    if not source_foot_endpoint_readiness(evidence)['passed']:
        return False
    from exercise_motion_pkg.support_answers import validated_body_support_answer, validated_body_support_contact_timeline
    observed = validated_body_support_answer((evidence or {}).get('bodySupportObservation'))
    if observed is None:
        return False
    timeline = validated_body_support_contact_timeline(
        (evidence or {}).get('bodySupportObservation'),
        expected_video_sha256=(evidence or {}).get('sourceVideoSha256'))
    # A coarse whole-clip assertion cannot overrule a finer visible contact
    # face. reviewOnly means "not a stationary pin", not "not visual evidence".
    # Refuting this global permission leaves exact observed episodes intact.
    source_side = ('right' if side == 'left' else 'left') if (
        (evidence.get('motionSpaceMapping') or {}).get('bilateralAssignment') == 'swapped'
    ) else side
    if any(row.get('side') == source_side and row.get('visible') is True
           and row.get('contactState') in {'forefoot', 'heel_only', 'airborne'}
           for row in timeline or []):
        return False
    return bool(
        observed.get(f'{side}Foot') == 'stationary_full_sole'
        and observed.get(f'{side}FootSurface') == 'ground'
        and observed.get(f'{side}FootContactContinuity') == 'continuous'
        and observed.get(f'{side}FootSurfaceMotion') == 'stationary'
    )


def _cyclic_inferred_sole_episode_pair(episodes, count):
    """Return the two inferred runs joined by the cycle seam, never observations."""
    first = [ep for ep in episodes if ep.get('startFrame') == 0]
    last = [ep for ep in episodes if ep.get('endFrame') == count - 1]
    if len(first) != 1 or len(last) != 1 or first[0] is last[0]:
        return None
    pair = first[0], last[0]
    if not all(ep.get('mode') == 'stationary'
               and ep.get('regionRole') == 'full_sole' for ep in pair):
        return None
    if (pair[0].get('primitiveId') != pair[1].get('primitiveId')
            or not np.allclose(pair[0]['surfaceNormal'], pair[1]['surfaceNormal'],
                               atol=1e-10, rtol=0.)
            or abs(pair[0]['planeOffsetMeters'] - pair[1]['planeOffsetMeters']) > 1e-10):
        return None
    return pair


def stationary_material_reference_frames(track, episode, count):
    """Reference rows for one rigid episode, including its shared seam half."""
    episodes = [episode]
    if episode.get('startFrame') == 0 or episode.get('endFrame') == count - 1:
        for other in track.get('episodes', []):
            if other is episode or not _same_native_material_identity(episode, other):
                continue
            if ((episode.get('startFrame') == 0 and other.get('endFrame') == count - 1)
                    or (other.get('startFrame') == 0
                        and episode.get('endFrame') == count - 1)):
                episodes.append(other)
    mask = np.zeros(count, dtype=bool)
    for entry in episodes:
        mask[entry['startFrame']:entry['endFrame'] + 1] = True
    mask &= np.asarray(track['active'], dtype=bool)
    if episode.get('anchorId') is not None:
        mask &= np.asarray(track['anchorIds'], dtype=object) == episode['anchorId']
    return np.flatnonzero(mask)


def _native_visible_rolling_interval_ids(evidence, side, count):
    """Map fit frames to one evidence-qualified rolling-support interval id.

    Only source states the verified visible review marked grounded or toe-only
    are eligible, and every native source state between two mapped fit frames
    must also be qualified. A sparse mapping that crosses an unknown, airborne
    or unverified source state therefore splits the run instead of bridging it.
    No cyclic wrap is inferred: the loop seam is a separate unverified interval.
    """
    empty = [None] * int(count)
    support = (evidence or {}).get('visibleContactSupport') or {}
    if (support.get('verification') or {}).get('passed') is not True:
        return empty
    digest = str((evidence or {}).get('sourceVideoSha256') or '').casefold()
    if not digest or str(support.get('sourceVideoSha256') or '').casefold() != digest:
        return empty
    states = (support.get('states') or {}).get(side)
    if not isinstance(states, str) or not states:
        return empty
    mapping = support.get('fitFrameStateIndices')
    if not isinstance(mapping, (list, tuple)) or len(mapping) != int(count):
        return empty
    if not isinstance(mapping, (list, tuple)) or count <= 0:
        return empty
    native_indices = []
    for value in mapping:
        try:
            value = int(value)
        except (TypeError, ValueError, OverflowError):
            value = -1
        native_indices.append(value)
    qualified = [0 <= index < len(states) and states[index] in 'GT'
                 for index in native_indices]
    result = list(empty)
    index = 0
    while index < count:
        if not qualified[index]:
            index += 1
            continue
        run = [index]
        last_native = native_indices[index]
        cursor = index + 1
        while cursor < count:
            next_native = native_indices[cursor]
            if (not qualified[cursor] or next_native <= last_native
                    or any(states[step] not in 'GT'
                           for step in range(last_native + 1, next_native + 1))):
                break
            run.append(cursor)
            last_native = next_native
            cursor += 1
        if len(run) >= 2:
            # The identity carries the verified source-state bounds, not just
            # the fit-frame indices, so consumers keep the source clock.
            interval_id = (f'visible-rolling:{side}:'
                           f'{native_indices[run[0]]}:{native_indices[run[-1]]}')
            for frame in run:
                result[frame] = interval_id
        index = cursor if cursor > index else index + 1
    return result


def _stationary_feco_sole(evidence, side):
    """Resolve an unmeasured heel, never overwrite a measured pivot or lift."""
    receipt = evidence.get('fecoContact') or {}
    digest = evidence.get('sourceVideoSha256')
    patch = ((evidence.get('footPatchEvidence') or {}).get('feet') or {}).get(side) or {}
    observation = evidence.get('bodySupportObservation') or {}
    observed = observation.get('observation') or {}
    states = set(patch.get('states') or ())
    return bool(
        digest and receipt.get('sourceVideoSha256') == digest
        and receipt.get('version') == 1
        and side in receipt.get('stationary', ())
        and side in receipt.get('fullSole', {})
        and observation.get('sourceVideoSha256') == digest
        and observed.get(side + 'Foot') == 'stationary_full_sole'
        and observed.get(side + 'FootSurface') == 'ground'
        and observed.get(side + 'FootContactContinuity') == 'continuous'
        and observed.get(side + 'FootSurfaceMotion') == 'stationary'
        and observed.get(side + 'FootSurfaceOrientation') == 'horizontal'
        and not evidence.get('elevatedSupportSurfaces')
        and not (((evidence.get('feet') or {}).get(side) or {}).get('returningAnkleLiftSampleRange'))
        and not states.intersection({'airborne', 'heel_only'})
        and ('toe_only' not in states or patch.get('pitchReferenceSource') == 'heel_unobserved')
    )


def stationary_sole_placement(points, names, evidence, geometry):
    """For mixed supports, infer the floor and anchor from the same level sole.

    The unsupported foot cannot contribute a second floor estimate. Using a
    pitched reconstruction toe here would displace the planted ankle when
    the native sole plane is enforced later in the closed chain.
    """
    if not geometry or not (evidence.get('bodySupport') or {}).get('stationaryJoints'):
        return points, {}
    sides = [side for side in ('left', 'right') if _stationary_feco_sole(evidence, side)]
    if len(sides) != 1:
        return points, {}
    side = sides[0]
    if not any(row.get('jointName') == side + '_foot'
               and row.get('surfaceKind') == 'ground' and row.get('contactMotion') == 'stationary'
               and not row.get('verticalOnly') and row.get('startRatio') == 0
               and row.get('endRatio') == 1 for row in evidence.get('contacts', [])):
        return points, {}
    from exercise_motion_pkg.feco_contact import condition_reference
    level = condition_reference(points, names, geometry, sides)
    forward = level[:, names.index(side + '_foot')] - level[:, names.index(side + '_ankle')]
    lateral = np.cross(forward, [0., 1., 0.])
    return level, {side: lateral / np.linalg.norm(lateral, axis=1, keepdims=True)}


_STATIONARY_CANONICAL_FLIP = np.diag([1., -1., 1.])


def _stationary_track_basis(track, frame, *, forward=None, lateral=None):
    """Orthonormal forward/lateral/up frame from a native side track key.

    The native shoe mesh is authored in ``(forward, lateral, up=cross(lateral,
    forward))`` components.  Flipping the lateral component gives a right-handed
    canonical shoe frame whose coordinates are transformed by proper rotations;
    the physical lateral axis is the negative of canonical y.  Callers may
    supply the posed forward/lateral frame explicitly (for example the solver
    baseline or material binding) instead of the stored refreshable track key.
    """
    direction = np.asarray(
        track['directions'][frame] if forward is None else forward, dtype=float)
    lateral = np.asarray(
        track['sideAxes'][frame] if lateral is None else lateral, dtype=float)
    direction_length = float(np.linalg.norm(direction))
    if direction_length <= 1e-12:
        return None
    direction = direction / direction_length
    lateral = lateral - direction * float(np.dot(lateral, direction))
    lateral_length = float(np.linalg.norm(lateral))
    if lateral_length <= 1e-12:
        return None
    lateral = lateral / lateral_length
    up = np.cross(lateral, direction)
    left_handed = np.stack((direction, lateral, up), axis=1)
    canonical = left_handed @ _STATIONARY_CANONICAL_FLIP
    return direction, lateral, up, left_handed, canonical


def stationary_material_canonical_rotation(track, side, frame, sole_normal_local,
                                           target_normal, *, forward=None,
                                           lateral=None):
    """Rotation from canonical shoe coordinates to a flat support pose.

    The native geometry stores one fixed sole normal in shoe-local components.
    Its posed world normal is mapped to the qualified support normal while the
    observed forward heading is preserved.  Applying this rotation to the
    right-handed canonical shoe coordinates gives one rigid shoe pose that can
    place every material anchor on a single support plane.  Returns ``None``
    when the track basis or normal is degenerate.
    """
    basis = _stationary_track_basis(
        track, frame, forward=forward, lateral=lateral)
    if basis is None:
        return None
    direction, _, _, left_handed, canonical = basis
    normal_local = np.asarray(sole_normal_local, dtype=float)
    normal = np.asarray(target_normal, dtype=float)
    if (normal_local.shape != (3,) or normal.shape != (3,)
            or not np.isfinite(normal_local).all() or not np.isfinite(normal).all()):
        return None
    local_length = float(np.linalg.norm(normal_local))
    normal_length = float(np.linalg.norm(normal))
    if local_length <= 1e-12 or normal_length <= 1e-12:
        return None
    normal_local = normal_local / local_length
    normal = normal / normal_length
    reference_normal = left_handed @ normal_local
    from exercise_motion_pkg.sole_orientation import _native_fullsole_material_rotation
    correction = _native_fullsole_material_rotation(
        reference_normal, direction, normal, direction)
    if correction is None or not np.isfinite(correction).all():
        return None
    rotation = correction @ canonical
    if (not np.isfinite(rotation).all()
            or abs(float(np.linalg.det(rotation)) - 1.) > 1e-6):
        return None
    return rotation


def stationary_material_support_groups(track, side, count, *, forwards=None,
                                       laterals=None):
    """Group contiguous stationary shoe episodes on one support plane.

    One physical shoe is a rigid body.  Consecutive stationary episodes on the
    same foot and support plane therefore share one world pose and one material
    side axis, even when the source contact classifier splits the interval into
    full-sole and forefoot/heel chunks.  The group also carries one pooled flat
    rotation selected from the positive full-sole rows, so per-episode source
    ankle roll cannot calibrate the same shoe differently.
    """
    if (not isinstance(track, dict) or not isinstance(track.get('episodes'), list)
            or 'active' not in track or 'directions' not in track
            or 'sideAxes' not in track):
        return []
    active = np.asarray(track['active'], dtype=bool)
    if active.shape != (int(count),):
        return []
    entries = []
    for episode in track['episodes']:
        if (not isinstance(episode, dict)
                or str(episode.get('mode')) != 'stationary'
                or str(episode.get('regionRole')) not in {'full_sole', 'forefoot', 'heel'}):
            continue
        try:
            start = int(episode['startFrame'])
            end = int(episode['endFrame'])
            normal = np.asarray(episode['surfaceNormal'], dtype=float)
            plane = float(episode['planeOffsetMeters'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (start < 0 or end < start or end >= len(active)
                or normal.shape != (3,) or not np.isfinite(normal).all()
                or not np.isfinite(plane)):
            continue
        length = float(np.linalg.norm(normal))
        if length <= 1e-12:
            continue
        rows = np.flatnonzero(active[start:end + 1]) + start
        if not len(rows):
            continue
        entries.append({
            'episode': episode, 'startFrame': start, 'endFrame': end,
            'normal': normal / length, 'plane': plane, 'rows': rows})
    entries.sort(key=lambda item: (item['startFrame'], item['endFrame']))
    raw_groups = []
    for entry in entries:
        if raw_groups:
            previous = raw_groups[-1]
            last = previous[-1]
            same_plane = (
                float(np.dot(previous[0]['normal'], entry['normal'])) >= 1. - 1e-8
                and abs(previous[0]['plane'] - entry['plane']) <= 1e-5)
            contiguous = entry['startFrame'] <= last['endFrame'] + 1
            if same_plane and contiguous:
                previous.append(entry)
                continue
        raw_groups.append([entry])
    groups = []
    for members in raw_groups:
        episodes = [member['episode'] for member in members]
        rows = np.unique(np.concatenate([member['rows'] for member in members]))
        if len(rows) < 2:
            continue
        fullsole = [
            episode for episode in episodes
            if str(episode.get('regionRole')) == 'full_sole'
            and episode.get('soleNormalLocalMeters') is not None]
        reference_frame = int(rows[0])
        rotation = None
        sole_normal_local = None
        target_normal = members[0]['normal']
        potential_reconciliation = bool(
            len(episodes) >= 2
            and all(is_unobserved_stationary_material_anchor(episode)
                    for episode in episodes))
        if fullsole and potential_reconciliation:
            normals = []
            for episode in fullsole:
                value = np.asarray(episode['soleNormalLocalMeters'], dtype=float)
                length = float(np.linalg.norm(value))
                if (value.shape != (3,) or not np.isfinite(value).all()
                        or length <= 1e-12):
                    normals = []
                    break
                normals.append(value / length)
            if normals and all(np.allclose(value, normals[0], atol=1e-5, rtol=0.)
                               for value in normals[1:]):
                sole_normal_local = normals[0]
                target_normal = np.asarray(fullsole[0]['surfaceNormal'], dtype=float)
                target_normal = target_normal / float(np.linalg.norm(target_normal))
                fullsole_rows = sorted({
                    int(row) for episode in fullsole
                    for row in range(int(episode['startFrame']),
                                     int(episode['endFrame']) + 1)
                    if active[int(row)]})
                candidates, candidate_frames = [], []
                for frame in fullsole_rows:
                    candidate = stationary_material_canonical_rotation(
                        track, side, frame, sole_normal_local, target_normal,
                        forward=(None if forwards is None else forwards[frame]),
                        lateral=(None if laterals is None else laterals[frame]))
                    if candidate is not None:
                        candidate_frames.append(frame)
                        candidates.append(candidate)
                if candidates:
                    from scipy.spatial.transform import Rotation
                    quaternions = Rotation.from_matrix(
                        np.stack(candidates, axis=0)).as_quat()
                    distances = 2. * np.arccos(np.clip(
                        np.abs(quaternions @ quaternions.T), 0., 1.))
                    best = int(np.argmin(distances.sum(axis=1)))
                    reference_frame = int(candidate_frames[best])
                    rotation = candidates[best]
        reconciled = bool(rotation is not None and potential_reconciliation)
        groups.append({
            'episodes': episodes,
            'activeFrames': rows,
            'startFrame': int(rows[0]), 'endFrame': int(rows[-1]),
            'referenceFrame': reference_frame,
            'rotation': rotation,
            'reconciled': reconciled,
            'soleNormalLocalMeters': sole_normal_local,
            'surfaceNormal': target_normal,
            'planeOffsetMeters': float(members[0]['plane']),
        })
    return groups


def reconcile_rigid_stationary_material_targets(tracks, points, names, *,
                                                side_axes=None, cyclic=False):
    """Re-sign inferred stationary material targets to one rigid shoe pose.

    Inferred full-sole and forefoot anchors are selected from the same rigid
    shoe.  Computing each target independently from the source side axis
    transports unobservable ankle roll into different world targets for the same
    shoe, so no single pose can keep both stationary.  The positive full-sole
    rows own one flat rigid rotation; every inferred target in that continuous
    stationary support group is re-expressed through that same rotation and a
    weighted translation.  Observed anchors are never edited.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks
    values = np.asarray(points, dtype=float)
    names = list(names)
    if values.ndim != 3 or values.shape[1:] != (len(names), 3):
        return tracks
    for side in ('left', 'right'):
        track = tracks.get(side)
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        if (not isinstance(track, dict) or ankle_name not in names
                or foot_name not in names):
            continue
        count = len(track.get('active') or [])
        if not count:
            continue
        ankle_i, foot_i = names.index(ankle_name), names.index(foot_name)
        bone = values[:, foot_i] - values[:, ankle_i]
        bone_lengths = np.linalg.norm(bone, axis=1)
        valid_lengths = bone_lengths[np.isfinite(bone_lengths) & (bone_lengths > 1e-9)]
        if not len(valid_lengths):
            continue
        bone_length = float(np.median(valid_lengths))
        forwards = None
        laterals = None
        axes = (side_axes or {}).get(side) if isinstance(side_axes, dict) else None
        if axes is not None:
            axes = np.asarray(axes, dtype=float)
            direction = values[:, foot_i] - values[:, ankle_i]
            lengths = np.linalg.norm(direction, axis=1, keepdims=True)
            if (axes.shape == (count, 3) and np.isfinite(axes).all()
                    and np.all(lengths > 1e-9)):
                forwards = direction / lengths
                laterals = axes
        try:
            groups = stationary_material_support_groups(
                track, side, count, forwards=forwards, laterals=laterals)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        for group in groups:
            if not group.get('reconciled'):
                continue
            rotation = np.asarray(group['rotation'], dtype=float)
            normal_local = np.asarray(group['soleNormalLocalMeters'], dtype=float)
            normal = np.asarray(group['surfaceNormal'], dtype=float)
            plane = float(group['planeOffsetMeters'])
            canonical_normal = _STATIONARY_CANONICAL_FLIP @ normal_local
            entries = []
            valid_group = True
            for episode in group['episodes']:
                if not is_unobserved_stationary_material_anchor(episode):
                    valid_group = False
                    break
                try:
                    offset = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
                    reference = float(episode['referenceLengthMeters'])
                    target = np.asarray(episode['targetWorld'], dtype=float)
                except (KeyError, TypeError, ValueError, OverflowError):
                    valid_group = False
                    break
                if (offset.shape != (3,) or not np.isfinite(offset).all()
                        or not np.isfinite(reference) or reference <= 1e-9
                        or target.shape != (3,) or not np.isfinite(target).all()):
                    valid_group = False
                    break
                factor = bone_length / reference
                canonical = factor * (_STATIONARY_CANONICAL_FLIP @ offset)
                entries.append((episode, canonical, target))
            if not valid_group or not entries:
                continue
            weights = np.asarray([
                float(int(episode['endFrame']) - int(episode['startFrame']) + 1)
                for episode, _, _ in entries], dtype=float)
            residuals, planes = [], []
            for _, canonical, target in entries:
                target_on_plane = target - (float(np.dot(target, normal)) - plane) * normal
                residual = target_on_plane - rotation @ canonical
                residual -= float(np.dot(residual, normal)) * normal
                residuals.append(residual)
                planes.append(float(np.dot(canonical_normal, canonical)))
            total_weight = float(np.sum(weights))
            if not np.isfinite(total_weight) or total_weight <= 0.:
                continue
            translation_tangent = np.sum(
                np.asarray(residuals, dtype=float) * weights[:, None], axis=0) / total_weight
            c_plane = float(np.dot(np.asarray(planes, dtype=float), weights) / total_weight)
            translation = (translation_tangent
                           + (plane - c_plane) * normal)
            for episode, canonical, _ in entries:
                episode['targetWorld'] = (
                    translation + rotation @ canonical).tolist()
    return tracks


def build_native_foot_contact_tracks(rig, keypoints, pinned_mask, side_axes, evidence,
                                     native_geometry, *, floor=None, rest_pitches=None,
                                     cyclic=False, inferred_rolling=None, inferred_floor_keys=None,
                                     stationary_stance=False):
    """Bind native material episodes from stationary or rolling support evidence."""
    from exercise_motion_pkg.body_surface_geometry import (native_shoe_region_candidates,
                                        select_native_shoe_material_point)
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact
    from exercise_motion_pkg.support_contacts import (
        is_observed_ground_contact, is_observed_support_contact, motion_support_contacts,
        contact_is_inferred_source_pose_anchor, observed_sole_plane_mask,
        fit_frame_foot_patch_states_by_side, source_contact_is_ankle_height_only,
    )
    from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs, _inferred_support_state_role
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry, native_foot_bone_frame

    names = list(rig.names if hasattr(rig, 'names') else rig['jointNames'])
    points = np.asarray(keypoints, dtype=float)
    pinned = np.asarray(pinned_mask, dtype=bool)
    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None:
        raise ValueError('native contact binding requires validated nativeFootGeometry')
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or pinned.shape != points.shape[:2] or not np.isfinite(points).all()):
        raise ValueError('native contact binding inputs are malformed')
    count = len(points)
    observed_sole_plane = observed_sole_plane_mask(evidence, names, count)
    scale = float(foot_scale_from_pose(points[0], names))
    if not np.isfinite(scale) or scale <= 0.:
        raise ValueError('native contact binding footScale is invalid')
    points, planted_axes = stationary_sole_placement(points, names, evidence, geometry)
    side_axes = {**side_axes, **planted_axes}
    tracks = {'version': 2}
    owned = np.zeros_like(pinned)
    episodes_by_side = {}
    ids_by_side = {}
    contacts = motion_support_contacts(evidence)
    inferred_patch_states = (
        fit_frame_foot_patch_states_by_side(evidence, count) if inferred_floor_keys else {})
    planes = {}
    body_support = evidence.get('bodySupport') or {}
    for group in body_support.get('coplanarGroups', []):
        joints = group.get('joints') or []
        foot_name = next((name for name in joints if str(name).endswith('_foot')), None)
        if foot_name and group.get('planeOffsetMeters') is not None:
            planes[foot_name] = (group.get('normal'), group.get('planeOffsetMeters'))
    for side in ('left', 'right'):
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or foot_name not in names:
            continue
        if side not in side_axes:
            raise ValueError(f'{side} native binding has no resolved pose-side track')
        current_side_axes = np.asarray(side_axes[side], dtype=float)
        if current_side_axes.shape != (count, 3) or not np.isfinite(current_side_axes).all():
            raise ValueError(f'{side} native binding pose-side track is malformed')
        ankle_i, foot_i = names.index(ankle_name), names.index(foot_name)
        side_geometry = geometry['sides'][side]
        vertices = np.asarray([
            shoe_vertices(points[index, ankle_i], points[index, foot_i],
                          current_side_axes[index], (rest_pitches or {}).get(side), scale,
                          native_geometry=side_geometry)
            for index in range(count)
        ], dtype=float)
        triangles = shoe_triangles()
        side_episodes, identities = [], [None] * count
        inferred_episodes = []
        owner_anchor = np.full(count, None, dtype=object)
        owner_contact = np.full(count, -1, dtype=int)
        owner_role = np.full(count, None, dtype=object)
        contact_spans = {}
        rolling_interval_ids = _native_visible_rolling_interval_ids(evidence, side, count)
        ordered_contacts = _priority_ordered_native_contacts(contacts, foot_name, count)
        qualified_runs, _ = qualified_stationary_support_runs(evidence, side, count)
        ankle_lift = ((evidence.get('feet') or {}).get(side) or {}).get('returningAnkleLiftSampleRange')
        material_forefoot = [run for run in qualified_runs
                             if ankle_lift and run['regionRole'] == 'forefoot'
                             and (run.get('supportInterval') or {}).get('sourceBasis')
                             == 'registered_source_material_texture']
        rolling = (inferred_rolling or {}).get(side)
        if (rolling and foot_name not in planes
                and not (evidence.get('elevatedSupportSurfaces') or [])
                and not any(
                    contact.get('jointName') == ankle_name and is_stationary_contact(contact)
                    for contact in contacts)
                and all(source_contact_is_ankle_height_only(contact)
                        for _, contact, _, _ in ordered_contacts)):
            if floor is None or not np.isfinite(floor):
                raise ValueError(f'{side} native contact has no authoritative support plane')
            identity = (f"inferred-rolling:{side}:{rolling['sourceVideoSha256']}:"
                        f"{rolling['sourceFrameClockReceiptSha256']}:"
                        f"{rolling['sourceTimelineResponseSha256']}")
            normal = np.array([0., 1., 0.])
            for frame in range(count):
                binding = _bind_native_material_episode(
                    vertices, triangles, points, current_side_axes, np.array([frame]),
                    ankle_i, foot_i, 'full_sole', normal, float(floor),
                    side_geometry, side, vertical_only=True)
                binding.pop('targetWorld')
                binding.update(
                    startFrame=frame, endFrame=frame, anchorId=f'{identity}:{frame}',
                    supportIntervalId=identity, regionRole='full_sole', mode='verticalOnly',
                    primitiveId=f'wearShoe:{ankle_name}->{foot_name}')
                side_episodes.append(binding)
                identities[frame] = binding['anchorId']
            owned[:, foot_i] = True
            episodes_by_side[side] = side_episodes
            ids_by_side[side] = identities
            continue
        # Unknown frames inside an independently verified stationary ankle
        # interval are not proof that contact ceased. When observed ground
        # full-sole rows sit inside such an interval, bind one continuous
        # episode across it instead of emitting isolated single-frame pins that
        # force the solved foot to jump whenever the patch state is unknown.
        # Elevated support and observed airborne frames always block the merge.
        merge_override, merge_skip = {}, set()
        if not (evidence.get('elevatedSupportSurfaces') or []):
            patch_states = (((evidence.get('footPatchEvidence') or {}).get('feet') or {})
                            .get(side) or {}).get('states')
            stationary_intervals = []
            for candidate in contacts:
                if (not isinstance(candidate, dict)
                        or str(candidate.get('jointName') or '') != ankle_name
                        or not is_stationary_contact(candidate)
                        or not contact_is_inferred_source_pose_anchor(candidate)):
                    continue
                bounds = contact_frame_bounds(candidate, count)
                if bounds[1] - bounds[0] + 1 >= 3:
                    stationary_intervals.append(bounds)
            for interval_start, interval_end in stationary_intervals:
                inside = [item for item in ordered_contacts
                          if item[1].get('contactState') == 'full_sole'
                          and interval_start <= item[2] and item[3] <= interval_end]
                if (isinstance(patch_states, list) and len(patch_states) == count
                        and any(str(patch_states[frame]).casefold() == 'airborne'
                                for frame in range(interval_start, interval_end + 1))):
                    continue
                if any(run['startFrame'] <= interval_end and interval_start <= run['endFrame']
                       for run in material_forefoot):
                    # The verified region can own the material point even if
                    # the ankle is still at rest here. Don't let an inferred
                    # full-sole extension take that space or claim the heel.
                    # Any directly observed full sole remains an ordinary row.
                    continue
                if inside and _inferred_mesh_sole_ground_eligible(evidence, side, foot_name):
                    merge_override[inside[0][0]] = (interval_start, interval_end)
                    merge_skip.update(item[0] for item in inside[1:])
                elif _inferred_mesh_sole_ground_eligible(evidence, side, foot_name):
                    # No observed full-sole row exists on this side; the only
                    # world-height authority is the calibrated shoe sole itself.
                    # Bind one labelled inferred flat-sole episode to the shared
                    # ground plane across the independently verified stationary
                    # interval. This creates no observed patch identity and no
                    # observed world pin; it is evaluated by the same full-sole
                    # solver/plane/stationarity postchecks as native evidence.
                    try:
                        binding = _bind_native_material_episode(
                            vertices, triangles, points, current_side_axes,
                            np.arange(interval_start, interval_end + 1, dtype=int),
                            ankle_i, foot_i, 'full_sole', np.array([0., 1., 0.]),
                            float(floor), side_geometry, side)
                    except (KeyError, TypeError, ValueError):
                        binding = None
                    if binding is not None:
                        binding.update({
                            'startFrame': int(interval_start),
                            'endFrame': int(interval_end),
                            'anchorId': (f'inferred-mesh-sole:{side}:'
                                         f'{interval_start}:{interval_end}'),
                            'regionRole': 'full_sole', 'mode': 'stationary',
                            'primitiveId': f'wearShoe:{ankle_name}->{foot_name}',
                        })
                        side_episodes.append(binding)
                        inferred_episodes.append(binding)
                        owned[interval_start:interval_end + 1, foot_i] = True
                        identities[interval_start:interval_end + 1] = [
                            binding['anchorId']] * (interval_end - interval_start + 1)
        # Qualified inferred stationarity: the source observes one contact
        # region (toe/forefoot/heel) on the ground and that same 2D endpoint
        # stays planted, while an independently observed ankle interval declares
        # stationarity. The dense patch state alone is not an observed world
        # pin, so this emits an explicitly inferred episode (or episodes split
        # only by an observed non-stationary landmark row) that share one
        # material point and one constant world target. A genuine slide is
        # excluded by the endpoint step/range gate; a legitimate pivot is
        # preserved because only the named contact endpoint is fixed while the
        # heel/ankle may rotate or lift. Any overlap with an observed or
        # mesh-inferred episode is left to that stronger owner.
        run_groups = {}
        for run in qualified_runs:
            if run in material_forefoot and any(
                    contact.get('contactState') == 'full_sole'
                    and start <= run['endFrame'] and run['startFrame'] <= end
                    for _, contact, start, end in ordered_contacts):
                # Don't use a region inference to overwrite a stronger sole row.
                continue
            key = (int(run['ankleInterval']['startFrame']),
                   int(run['ankleInterval']['endFrame']),
                   str(run['regionRole']))
            run_groups.setdefault(key, []).append(run)
        # A continuous model stance has one forefoot pivot even when an
        # inferred support interval alternates between point and plane rows.
        # Keep each role and its independently measured normal/coverage.
        shared_pivot = (stationary_stance and foot_name not in planes
                        and set(run_groups) == {(0, count-1, 'full_sole'), (0, count-1, 'forefoot')}
                        and len({i for runs in run_groups.values() for run in runs
                                 for i in range(run['startFrame'], run['endFrame']+1)}) == count)
        for (group_start, group_end, group_role), group_runs in run_groups.items():
            if group_role not in {'forefoot', 'heel', 'full_sole'}:
                continue
            if any(np.any(owned[int(run['startFrame']):int(run['endFrame']) + 1, foot_i])
                   for run in group_runs):
                continue
            if floor is None or not np.isfinite(float(floor)):
                continue
            active_set = {
                int(frame)
                for run in group_runs
                for frame in range(int(run['startFrame']), int(run['endFrame']) + 1)
            }
            absorbed_indices = set()
            if group_role in {'forefoot', 'heel'}:
                merge_candidates = []
                for contact_index, contact, c_start, c_end in ordered_contacts:
                    if contact_index in merge_skip or source_contact_is_ankle_height_only(contact):
                        continue
                    ground_contact = is_observed_ground_contact(contact, evidence)
                    if not ground_contact and foot_name not in planes:
                        continue
                    if _inferred_support_state_role(contact.get('contactState')) != group_role:
                        continue
                    c_vert_only = (contact.get('verticalOnly') is True or
                                   (contact.get('contactState') == 'toe_only'
                                    and contact.get('verticalOnly') is not False))
                    if c_vert_only or np.any(owned[c_start:c_end + 1, foot_i]):
                        continue
                    merge_candidates.append((contact_index, c_start, c_end))
                changed = True
                while changed:
                    changed = False
                    for contact_index, c_start, c_end in merge_candidates:
                        if contact_index in absorbed_indices:
                            continue
                        contiguous = (
                            (c_end + 1) in active_set
                            or (c_start - 1) in active_set
                            or (cyclic and c_start == 0 and (count - 1) in active_set)
                            or (cyclic and c_end == count - 1 and 0 in active_set)
                        )
                        if contiguous:
                            active_set.update(range(c_start, c_end + 1))
                            absorbed_indices.add(contact_index)
                            changed = True
            # A stationary toe anchors one point, not the shoe's plane. Bind
            # the full material normal when continuous FECO and independent
            # ground evidence resolve that plane. Keep raw patch states intact.
            if (group_role == 'forefoot' and len(active_set) == count
                    and foot_name not in planes and _stationary_feco_sole(evidence, side)):
                group_role = 'full_sole'
            active_frames = np.asarray(sorted(active_set), dtype=int)
            merged_runs = [
                {'startFrame': int(seg[0]), 'endFrame': int(seg[-1])}
                for seg in np.split(active_frames, np.flatnonzero(np.diff(active_frames) > 1) + 1)
            ]
            # A separately supplied support plane remains authoritative. Otherwise
            # ground-qualified stationarity is placed on the established scene
            # floor as an inference, not an observed world-height measurement.
            support_plane = planes.get(foot_name)
            normal, plane_offset = (support_plane if support_plane is not None
                                    else (np.array([0., 1., 0.]), float(floor)))
            try:
                binding = _bind_native_material_episode(
                    vertices, triangles, points, current_side_axes,
                    active_frames, ankle_i, foot_i, group_role,
                    np.asarray(normal, dtype=float), float(plane_offset), side_geometry, side,
                    center_forefoot=shared_pivot or (group_role == 'full_sole'
                        and len(active_set) == count and _stationary_feco_sole(evidence, side)))
            except (KeyError, TypeError, ValueError):
                # No qualified material binding: keep the existing evidence
                # path (height-only or observed rows) instead of guessing.
                continue
            # The inferred world target is the robust constant estimate of the
            # same material point across all qualified frames, not the first
            # frame's reconstructed position. Source 3D position drifts, so a
            # median minimizes the correction while keeping one fixed point.
            triangle = triangles[int(binding['triangleIndex'])]
            material_points = np.einsum(
                'v,fvc->fc', np.asarray(binding['barycentric'], dtype=float),
                vertices[active_frames][:, triangle])
            # The median owns only tangential placement. Leaving its uncalibrated
            # height as an exact material anchor can put that anchor below the
            # scene floor, making root/leg initialization physically impossible.
            # Use the inferred floor gauge without promoting sole flatness,
            # observed heel height, or any new source-plane authority.
            target = grounded_material_target(
                material_points, binding['surfaceNormal'],
                binding['planeOffsetMeters'])
            binding = {**binding, 'targetWorld': target.tolist()}
            # Keep the existing inferred anchor identity; do not add observed
            # plane/pitch evidence or change the strict native episode schema.
            anchor_id = (f'inferred-qualified-stationary:{side}:'
                         f'{int(active_frames[0])}:{int(active_frames[-1])}')
            merge_skip.update(absorbed_indices)
            for run in merged_runs:
                run_start, run_end = int(run['startFrame']), int(run['endFrame'])
                episode = {
                    **binding,
                    'startFrame': run_start, 'endFrame': run_end,
                    'anchorId': anchor_id, 'regionRole': group_role,
                    'mode': 'stationary',
                    'primitiveId': f'wearShoe:{ankle_name}->{foot_name}',
                }
                side_episodes.append(episode)
                owned[run_start:run_end + 1, foot_i] = True
                identities[run_start:run_end + 1] = [anchor_id] * (run_end - run_start + 1)
                for contact_index, contact, contact_start, contact_end in ordered_contacts:
                    contact_role = _inferred_support_state_role(contact.get('contactState'))
                    if (contact_start >= run_start and contact_end <= run_end
                            and contact_role in {group_role, 'full_sole'}):
                        merge_skip.add(contact_index)
        for contact_index, contact, start, end in ordered_contacts:
            if contact_index in merge_skip:
                continue
            if contact_index in merge_override:
                start, end = merge_override[contact_index]
            contact_spans[contact_index] = (start, end)
            ground_contact = is_observed_ground_contact(contact, evidence)
            if not ground_contact and foot_name not in planes:
                if is_observed_support_contact(contact, evidence):
                    raise ValueError(f'{side} observed native contact has no qualified support plane')
                continue
            if source_contact_is_ankle_height_only(contact):
                # An ankle-height-only fallback proves contact presence and
                # stationarity; its producer explicitly refused to resolve a
                # world height. Binding it below would hand the native material
                # episode the scene support plane anyway, letting the coordinate
                # projector drive exactly the vertical shift that the shared
                # contact rule forbids and kicking the planted-side ankle/foot
                # wherever the source pose carries the shoe above that plane.
                continue
            role = ('heel' if contact.get('contactState') == 'heel_only' else
                    'full_sole' if contact.get('contactState') == 'full_sole' else 'forefoot')
            vertical_only = (contact.get('verticalOnly') is True or
                             (contact.get('contactState') == 'toe_only'
                              and contact.get('verticalOnly') is not False))
            if (role == 'forefoot' and not vertical_only and ground_contact
                    and start == 0 and end == count - 1 and foot_name not in planes
                    and is_stationary_contact(contact) and _stationary_feco_sole(evidence, side)):
                role = 'full_sole'
            plane = planes.get(foot_name)
            if plane is not None:
                normal = np.asarray(plane[0], dtype=float)
                plane_offset = float(plane[1])
                if normal.shape != (3,) or not np.isfinite(normal).all() or np.linalg.norm(normal) <= 1e-9:
                    raise ValueError(f'{side} native contact support plane is malformed')
                normal /= np.linalg.norm(normal)
            elif ground_contact and floor is not None:
                normal, plane_offset = np.array([0., 1., 0.]), float(floor)
            else:
                raise ValueError(f'{side} native contact has no authoritative support plane')
            anchor_id = str(contact.get('anchorGroupId') or
                            f'native-material:{side}:{contact_index}:{start}:{end}')
            frame_range = np.arange(start, end + 1, dtype=int)
            occupied = frame_range[owned[frame_range, foot_i]]
            if occupied.size:
                for frame in occupied:
                    owner = int(owner_contact[frame])
                    if owner < 0:
                        continue
                    if str(owner_anchor[frame]) != anchor_id:
                        raise ValueError(f'{side} native stationary contact episodes overlap')
                    owner_start, owner_end = contact_spans[owner]
                    nested = ((owner_start <= start and end <= owner_end)
                              or (start <= owner_start and owner_end <= end))
                    if not nested:
                        raise ValueError(f'{side} native stationary contact episodes overlap')
                    if ((start, end) == (owner_start, owner_end)
                            and owner != contact_index
                            and owner_role[frame] != role):
                        raise ValueError(f'{side} native stationary contact episodes overlap')
                frame_range = frame_range[~owned[frame_range, foot_i]]
                if frame_range.size == 0:
                    continue
            runs = np.split(frame_range, np.flatnonzero(np.diff(frame_range) > 1) + 1)
            for run in runs:
                run_start, run_end = int(run[0]), int(run[-1])
                active_frames = np.arange(run_start, run_end + 1, dtype=int)
                binding = _bind_native_material_episode(
                    vertices, triangles, points, current_side_axes, active_frames,
                    ankle_i, foot_i, role, normal, plane_offset, side_geometry, side,
                    vertical_only=vertical_only,
                    center_forefoot=(role == 'full_sole' and not vertical_only and len(run) == count
                                     and _stationary_feco_sole(evidence, side)))
                binding.update({
                    'startFrame': run_start, 'endFrame': run_end,
                    'anchorId': anchor_id, 'regionRole': role,
                    'mode': 'verticalOnly' if vertical_only else 'stationary',
                    'primitiveId': f'wearShoe:{ankle_name}->{foot_name}',
                })
                if vertical_only:
                    binding.pop('targetWorld', None)
                    qualified_contact = (
                        contact.get('visibleContactSource') == 'verified_source_video_pixels'
                        or contact.get('supportKind') == 'observed_visible_contact')
                    run_frames = range(run_start, run_end + 1)
                    run_ids = {rolling_interval_ids[frame] for frame in run_frames}
                    if (qualified_contact and len(run_ids) == 1
                            and None not in run_ids):
                        binding['supportIntervalId'] = run_ids.pop()
                side_episodes.append(binding)
                owned[run_start:run_end + 1, foot_i] = True
                owner_anchor[run_start:run_end + 1] = anchor_id
                owner_contact[run_start:run_end + 1] = contact_index
                owner_role[run_start:run_end + 1] = role
                identities[run_start:run_end + 1] = [anchor_id] * (run_end - run_start + 1)
        seam_pair = (_cyclic_inferred_sole_episode_pair(inferred_episodes, count)
                     if cyclic else None)
        if seam_pair is not None:
            # The source review qualifies continuous stationary ground support.
            # The cut splits one episode, not its world position or material
            # identity. Infer a single binding from both runs before publishing;
            # never retarget an observed anchor or a fitted candidate.
            seam_frames = np.concatenate([
                np.arange(ep['startFrame'], ep['endFrame'] + 1, dtype=int)
                for ep in seam_pair])
            binding = _bind_native_material_episode(
                vertices, triangles, points, current_side_axes, seam_frames,
                ankle_i, foot_i, 'full_sole',
                np.asarray(seam_pair[0]['surfaceNormal'], dtype=float),
                float(seam_pair[0]['planeOffsetMeters']), side_geometry, side)
            anchor_id = f'inferred-mesh-sole:{side}:cyclic-seam'
            for episode in seam_pair:
                episode.update(binding, anchorId=anchor_id)
                begin, end = episode['startFrame'], episode['endFrame'] + 1
                identities[begin:end] = [anchor_id] * (end - begin)
        # A low, corroborated native patch constrains height only. It does not
        # establish sole flatness, horizontal stationarity, or a raised surface.
        if floor is not None and np.isfinite(floor) and foot_name not in planes:
            from exercise_motion_pkg.fitting.contacts.foot_material import native_support_region_height

            normal = np.array([0., 1., 0.])
            patch_states = inferred_patch_states.get(side, ('unknown',) * count)
            for frame, key in (inferred_floor_keys or {}).get(side, {}).items():
                if (identities[frame] is not None or pinned[frame, [ankle_i, foot_i]].any()
                        or patch_states[frame] in {'airborne', 'no_contact', 'moving', 'sliding'}):
                    continue
                role = key['regionRole'] if isinstance(key, dict) else 'full_sole'
                height = native_support_region_height(
                    vertices, triangles, points[:, ankle_i], points[:, foot_i],
                    current_side_axes, frame, role)
                if abs(height - floor) > .05:
                    continue
                binding = _bind_native_material_episode(
                    vertices, triangles, points, current_side_axes, np.array([frame]),
                    ankle_i, foot_i, role, normal, float(floor),
                    side_geometry, side, vertical_only=True)
                binding.pop('targetWorld')
                anchor_id = f'inferred-floor:{side}:{frame}'
                binding.update(
                    startFrame=frame, endFrame=frame, anchorId=anchor_id,
                    regionRole=role, mode='verticalOnly',
                    primitiveId=f'wearShoe:{ankle_name}->{foot_name}')
                side_episodes.append(binding)
                identities[frame] = anchor_id
                owned[frame, foot_i] = True
        side_episodes.sort(key=lambda episode: episode['startFrame'])
        episodes_by_side[side] = side_episodes
        ids_by_side[side] = identities
    if not np.any(owned):
        return None, owned
    identities = np.full(pinned.shape, None, dtype=object)
    for side, side_ids in ids_by_side.items():
        foot_name = f'{side}_foot'
        if foot_name in names:
            identities[:, names.index(foot_name)] = side_ids
    tracks = native_material_contact_tracks(
        rig, points, owned, side_axes, episodes_by_side,
        anchor_ids=identities, cyclic=cyclic, evidence=evidence)
    reconcile_rigid_stationary_material_targets(
        tracks, points, names, side_axes=side_axes, cyclic=cyclic)
    for side in ('left', 'right'):
        if side not in tracks:
            continue
        tracks[side]['anchorIds'] = ids_by_side.get(side, [None] * count)
        _validated_native_side_track(tracks[side], count, side)
    return tracks, owned


def reselect_native_material_episode_at_pose(tracks, side, names, pose, side_axis,
                                             native_geometry, foot_scale, frame_index):
    """Re-express one inferred contact point when calibration changes shoe orientation.

    Contact identity, plane, region, episode bounds, and stationary target remain
    owned by the existing episode. Only the inferred triangle/barycentric cache
    is selected again against the corrected pose, and only when the reselected
    point coincides with the episode's existing material point (the same physical
    shoe point expressed on the corrected mesh). A reselection that lands on a
    different patch is refused so the immutable ``targetWorld`` keeps owning the
    one point it was bound to.
    """
    from exercise_motion_pkg.body_surface_geometry import (native_shoe_region_candidates,
                                        select_native_shoe_material_point)
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import (native_foot_bone_frame,
                                       validated_native_foot_geometry)

    if side not in {'left', 'right'} or not isinstance(tracks, dict) or tracks.get('version') != 2:
        raise ValueError('native material episode rebind requires a v2 track and side')
    names = list(names)
    row = np.asarray(pose, dtype=float)
    if row.ndim != 2 or row.shape != (len(names), 3):
        raise ValueError('native material corrected pose must include named joints')
    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None:
        raise ValueError('native material rebind needs validated geometry')
    track = tracks.get(side) or {}
    index = int(frame_index)
    episode_index = next((i for i, ep in enumerate(track.get('episodes') or [])
                          if int(ep.get('startFrame', -1)) <= index <= int(ep.get('endFrame', -2))), None)
    if episode_index is None:
        return tracks, False
    episode = track['episodes'][episode_index]
    role = episode.get('regionRole')
    if role not in {'forefoot', 'heel', 'full_sole'}:
        raise ValueError('native material episode has no supported anatomical region')
    ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
    ankle, foot = row[ankle_i], row[foot_i]
    axis = np.asarray(side_axis, dtype=float)
    if axis.shape != (3,) or not np.isfinite(axis).all():
        raise ValueError('native material corrected side axis is malformed')
    mesh = shoe_vertices(ankle, foot, axis, None, float(foot_scale),
                         native_geometry=geometry['sides'][side])
    triangles = shoe_triangles()
    eligible = native_shoe_region_candidates(
        mesh[None], triangles, ankle[None], foot[None], axis[None], [0], role)
    binding = select_native_shoe_material_point(
        mesh[None], triangles, eligible, [0],
        np.asarray(episode['surfaceNormal'], dtype=float),
        float(episode['planeOffsetMeters']))
    old_identity = (int(episode['triangleIndex']),
                    tuple(float(x) for x in episode['barycentric']))
    new_identity = (int(binding['triangleIndex']),
                    tuple(float(x) for x in binding['barycentric']))
    if old_identity == new_identity:
        return tracks, False

    point = np.asarray(binding['barycentric'], dtype=float) @ mesh[
        triangles[binding['triangleIndex']]]
    old_point = np.asarray(episode['barycentric'], dtype=float) @ mesh[
        triangles[old_identity[0]]]
    # A new triangle/barycentric may only replace the cache when it still denotes
    # the *same* physical shoe point at this pose. The episode's ``targetWorld``
    # is the immutable world location of that point, so binding a point metres
    # away while keeping the old target would pin a different material patch to
    # the old point's world position (the unauthorised reselection). Refuse it and
    # leave the episode identity and target untouched; a genuine penetration is
    # reported/refined downstream, never repaired by swapping the material point.
    if float(np.linalg.norm(point - old_point)) > _NATIVE_MATERIAL_PATCH_TOLERANCE_METERS:
        return tracks, False
    normal = np.asarray(episode['surfaceNormal'], dtype=float)
    plane = float(episode['planeOffsetMeters'])
    if episode.get('mode') == 'verticalOnly':
        old_shift = (plane - float(np.dot(old_point, normal))) * normal
        new_shift = (plane - float(np.dot(point, normal))) * normal
    else:
        target = np.asarray(episode['targetWorld'], dtype=float)
        old_shift, new_shift = target - old_point, target - point
    old_penetration = max(0., plane - float(np.min((mesh + old_shift) @ normal)))
    new_penetration = max(0., plane - float(np.min((mesh + new_shift) @ normal)))
    if new_penetration >= old_penetration - 1e-8:
        return tracks, False
    forward, lateral, up, length = native_foot_bone_frame(
        ankle[None], foot[None], axis[None])
    reference_length = float(episode['referenceLengthMeters'])
    factor = float(np.asarray(length).reshape(-1)[0]) / reference_length
    delta = point - ankle
    local_offset = np.array([np.dot(delta, forward[0]),
                             np.dot(delta, lateral[0]),
                             np.dot(delta, up[0])]) / factor
    bound = tracks[side]['episodes'][episode_index]
    bound['triangleIndex'] = int(binding['triangleIndex'])
    bound['barycentric'] = binding['barycentric']
    bound['materialOffsetLocalMeters'] = local_offset.tolist()
    rebuilt = ankle + (forward[0] * local_offset[0]
                       + lateral[0] * local_offset[1]
                       + up[0] * local_offset[2]) * factor
    if not np.allclose(rebuilt, point, atol=1e-8, rtol=0.):
        raise ValueError('native material rebind cache does not match selected mesh point')
    _validated_native_side_track(tracks[side], len(tracks[side]['active']), side)
    return tracks, True


def reconcile_inferred_track_frames(tracks, points, names, *, side_axes):
    """Re-derive inferred material track frames from the baked pose they describe.

    ``resign_inferred_material_targets`` re-expresses an inferred anchor from the
    baked pose, so such an anchor carries no independent forward authority: its
    ``targetWorld`` is measured in the baked pose's own material frame.  A stored
    forward/side pair that has drifted from that pose then disagrees with the
    preserved keys.  Sampling reconciles the disagreement by fading a static
    offset in and out inside every single frame interval, which turns a few
    millimetres of frame mismatch into a large dense velocity spike even while
    the source pose is nearly stationary.

    For a side whose active anchors are all ``inferred-``, re-derive the track
    forward from the baked ankle-to-foot bone and the side hint from the same
    baked material axes.  Observed anchors keep their source-owned frame, so an
    intentionally different captured orientation is never overwritten.  Returns
    ``(tracks, report)`` and never mutates the input.
    """
    from copy import deepcopy

    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks, {'available': False, 'reason': 'unsupported_track_version'}
    names = list(names)
    values = np.asarray(points, dtype=float)
    count = len(values)
    axes = side_axes if isinstance(side_axes, dict) else {}
    reconciled = deepcopy(tracks)
    report = {'available': True, 'bySide': {}}
    changed = False
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        active = np.asarray(track.get('active'), dtype=bool)
        if active.shape != (count,):
            report['bySide'][side] = {'status': 'activity_clock_mismatch'}
            continue
        anchor_ids = list(track.get('anchorIds') or [])
        active_anchors = {str(anchor_ids[i]) for i in np.flatnonzero(active)
                          if i < len(anchor_ids) and anchor_ids[i]}
        if not active_anchors:
            report['bySide'][side] = {'status': 'no_active_anchor'}
            continue
        derived_anchors = {str(episode.get('anchorId')) for episode in track.get('episodes') or []
                           if is_unobserved_stationary_material_anchor(episode)}
        if any(not anchor.startswith('inferred-') and anchor not in derived_anchors
               for anchor in active_anchors):
            report['bySide'][side] = {'status': 'observed_anchor_preserved'}
            continue
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        axis_values = axes.get(side)
        if (ankle_name not in names or foot_name not in names
                or axis_values is None):
            report['bySide'][side] = {'status': 'baked_frame_unavailable'}
            continue
        axis_values = np.asarray(axis_values, dtype=float)
        if axis_values.shape != (count, 3) or not np.isfinite(axis_values).all():
            report['bySide'][side] = {'status': 'baked_frame_malformed'}
            continue
        ankle_i, foot_i = names.index(ankle_name), names.index(foot_name)
        direction = values[:, foot_i] - values[:, ankle_i]
        length = np.linalg.norm(direction, axis=1, keepdims=True)
        if np.any(length <= 1e-9):
            report['bySide'][side] = {'status': 'zero_length_foot_bone'}
            continue
        direction /= length
        lateral = axis_values - direction * np.sum(axis_values * direction, axis=1, keepdims=True)
        lateral_length = np.linalg.norm(lateral, axis=1, keepdims=True)
        if np.any(lateral_length <= 1e-9):
            report['bySide'][side] = {'status': 'degenerate_side_axis'}
            continue
        lateral /= lateral_length
        reconciled[side]['directions'] = direction.tolist()
        reconciled[side]['sideAxes'] = lateral.tolist()
        changed = True
        report['bySide'][side] = {'status': 'reconciled',
                                  'activeAnchors': sorted(active_anchors)}
    report['changed'] = changed
    return (reconciled if changed else tracks), report


def refresh_native_contact_side_axes(tracks, side_axes):
    """Pair material side hints with the track's authoritative forward vectors.

    Coordinate replay may retain source-owned directions rather than the current
    FK directions. Serialize the same lateral projection used by native geometry;
    never change that forward authority merely to make the pair orthogonal.
    """
    from copy import deepcopy
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame

    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        raise ValueError('native contact side refresh requires version 2 tracks')
    refreshed = deepcopy(tracks)
    for side in ('left', 'right'):
        if side not in tracks:
            continue
        directions = np.asarray(tracks[side]['directions'], dtype=float)
        axes = np.asarray(side_axes.get(side), dtype=float)
        if (directions.ndim != 2 or directions.shape[1:] != (3,)
                or axes.shape != directions.shape
                or not np.isfinite(directions).all() or not np.isfinite(axes).all()):
            raise ValueError(f'{side} refreshed side axes are malformed')
        # Collinear hints contain no roll information. Fail closed instead of
        # inventing a camera/global-up axis or silently freezing articulation.
        try:
            _, lateral, _, _ = native_foot_bone_frame(
                np.zeros_like(directions), directions, axes)
        except ValueError as error:
            raise ValueError(
                f'{side} refreshed side axes are collinear with foot direction') from error
        refreshed[side]['sideAxes'] = lateral.tolist()
    return refreshed


def _nearest_support_pitch_rotation(vertices, pivot, normal, plane_offset, forward):
    """Smallest pitch-only rotation satisfying every rendered vertex half-space.

    Rotate about the material pivot, not the ankle. The axis lies in the support
    plane and is perpendicular to the heading, so this does not select a new yaw.
    Return None when no pitch in the forward-facing hemisphere is feasible.
    """
    vertices, pivot, normal, forward = (
        np.asarray(value, dtype=float) for value in (vertices, pivot, normal, forward))
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices)
            or any(value.shape != (3,) for value in (pivot, normal, forward))
            or not all(np.isfinite(value).all() for value in
                       (vertices, pivot, normal, forward))
            or not np.isfinite(plane_offset)
            or not np.isclose(np.linalg.norm(normal), 1., atol=1e-8)):
        raise ValueError('support pitch geometry is malformed')
    clearance = vertices @ normal - plane_offset
    if np.min(clearance) >= -1e-10:
        return np.eye(3), 0.
    axis = np.cross(normal, forward)
    length = np.linalg.norm(axis)
    if length <= 1e-10:
        return None
    axis /= length
    relative = vertices - pivot
    parallel = np.outer(relative @ axis, axis)
    a = (relative - parallel) @ normal
    b = np.cross(axis, relative) @ normal
    c = parallel @ normal + float(pivot @ normal - plane_offset)
    # Each inequality is a*cos(theta)+b*sin(theta)+c >= 0. Feasibility
    # changes only at these analytic roots; do not depend on a sampled search.
    boundaries = [-np.pi / 2, 0., np.pi / 2]
    for cosine, sine, constant in zip(a, b, c):
        radius = np.hypot(cosine, sine)
        if radius <= 1e-14 or abs(constant) > radius:
            continue
        phase = np.arctan2(sine, cosine)
        delta = np.arccos(np.clip(-constant / radius, -1., 1.))
        for sign in (-1., 1.):
            for period in (-1, 0, 1):
                angle = phase + sign * delta + period * 2 * np.pi
                if -np.pi / 2 <= angle <= np.pi / 2:
                    boundaries.append(float(angle))
    for angle in sorted(boundaries, key=lambda value: (abs(value), value)):
        if np.min(a * np.cos(angle) + b * np.sin(angle) + c) >= -1e-10:
            x, y, z = axis
            skew = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
            rotation = (np.eye(3) + np.sin(angle) * skew
                        + (1. - np.cos(angle)) * (skew @ skew))
            return rotation, float(angle)
    return None


def resolve_unobserved_contact_track_pitch(tracks, native_geometry, foot_scale,
                                          applicability, *, bone_lengths):
    """Explicit producer probe; legacy/unknown/observed pitch is untouched.

    Provenance is returned as a receipt rather than inferred by playback from
    missing observations. The serialized v2 track remains consumable by every
    existing renderer. Material identities, measured targets and planes remain
    bit-for-bit unchanged. Validation must never call this producer.

    This is not enabled in the fit/export path: per-key feasibility does not
    establish dense playback feasibility. Callers must reject infeasible frames
    and validate the whole returned artifact before adopting any correction.
    """
    from copy import deepcopy
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry, native_foot_marker_world

    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None or not np.isfinite(foot_scale) or foot_scale <= 0.:
        raise ValueError('support pitch resolution requires native geometry and scale')
    result = deepcopy(tracks)
    receipt = {'method': 'nearest_feasible_material_pivot_pitch_v1', 'sides': {}}
    for side in ('left', 'right'):
        if side not in result:
            continue
        track = result[side]
        _validated_native_side_track(track, len(track['active']), side)
        provenance = deepcopy((applicability.get('bySide') or {}).get(side) or {})
        details = {'sourceDirectionApplicability': provenance,
                   'correctedFrames': [], 'infeasibleFrames': []}
        receipt['sides'][side] = details
        if (provenance.get('status') != 'not_applicable'
                or provenance.get('reason') !=
                'heel_unobserved_toe_or_height_only_no_direction_obligation'
                or provenance.get('sourcePitchReference') != 'heel_unobserved'
                or provenance.get('obligations')):
            details['reason'] = 'pitch_not_affirmatively_unobserved'
            continue
        for episode in track['episodes']:
            if episode['mode'] != 'stationary':
                continue
            normal = np.asarray(episode['surfaceNormal'], dtype=float)
            target = np.asarray(episode['targetWorld'], dtype=float)
            local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
            length = float(bone_lengths[side])
            if not np.isfinite(length) or length <= 0.:
                raise ValueError('support pitch resolution requires the rig foot length')
            local = local * (length / float(episode['referenceLengthMeters']))
            for index in range(episode['startFrame'], episode['endFrame'] + 1):
                forward = np.asarray(track['directions'][index], dtype=float)
                lateral = np.asarray(track['sideAxes'][index], dtype=float)
                lateral = _unit_row(lateral - forward * np.dot(lateral, forward))
                up = np.cross(lateral, forward)
                ankle = target - (forward * local[0] + lateral * local[1] + up * local[2])
                vertices = shoe_vertices(
                    ankle, ankle + forward * length, lateral, None, foot_scale,
                    native_geometry=geometry['sides'][side])
                heel, toe = native_foot_marker_world(
                    ankle, ankle + forward * length, lateral, geometry['sides'][side])
                solved = _nearest_support_pitch_rotation(
                    vertices, target, normal, episode['planeOffsetMeters'], toe - heel)
                if solved is None:
                    details['infeasibleFrames'].append(index)
                    continue
                rotation, angle = solved
                if abs(angle) <= 1e-12:
                    continue
                track['directions'][index] = (rotation @ forward).tolist()
                track['sideAxes'][index] = (rotation @ lateral).tolist()
                details['correctedFrames'].append(
                    {'frame': index, 'pitchDeltaRadians': angle,
                     'anchorId': episode['anchorId']})
    return result, receipt


def refresh_contact_foot_tracks(rig, keypoints, tracks, *, side_axes=None):
    """Refresh pose-derived geometry without changing contact activity or identity."""
    from copy import deepcopy

    if not isinstance(tracks, dict) or tracks.get('version') not in (1, 2):
        raise ValueError('contactFootTracks has an unsupported or malformed version')
    if tracks.get('version') == 2 and type(tracks.get('version')) is not int:
        raise ValueError('contactFootTracks has an unsupported or malformed version')
    names = list(rig.names if hasattr(rig, 'names') else rig['jointNames'])
    points = np.asarray(keypoints, dtype=float)
    if points.ndim != 3 or points.shape[1:] != (len(names), 3) or not np.isfinite(points).all():
        raise ValueError('keypoints must be finite with shape (frames, joints, 3)')
    refreshed = deepcopy(tracks)
    for side in ('left', 'right'):
        if side not in tracks:
            continue
        if tracks['version'] == 2:
            _validated_native_side_track(tracks[side], len(points), side)
        else:
            _validated_side_track(tracks[side], len(points), side)
        ankle, toe = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        direction = points[:, toe] - points[:, ankle]
        length = np.linalg.norm(direction, axis=1)
        if np.any(length <= 1e-9):
            raise ValueError(f'{side} foot track contains a zero-length ankle-to-toe vector')
        if tracks['version'] == 1:
            refreshed[side]['toes'] = points[:, toe].tolist()
        refreshed[side]['directions'] = (direction / length[:, None]).tolist()
    if tracks['version'] == 2 and side_axes is not None:
        return refresh_native_contact_side_axes(refreshed, side_axes)
    return refreshed


#: Maximum world displacement between two material identities that may still be
#: treated as the same physical shoe point. A different triangle/barycentric that
#: lands further away describes a *different* material point, not a transported
#: representation of the existing one.
_NATIVE_MATERIAL_PATCH_TOLERANCE_METERS = 1e-3


def is_unobserved_stationary_material_anchor(episode):
    """Whether an episode's world position is derived, not measured, and re-expressible.

    Eligibility is explicit provenance, not an anchor-name prefix: the episode
    declares ``worldXyzObserved is False``, claims stationary contact, and carries
    the complete immutable mesh binding (triangle, barycentric, material offset,
    plane) that identifies the one physical shoe point. ``inferred-`` anchors
    keep their existing eligibility. Observed anchors (``worldXyzObserved`` true
    or absent) are never eligible.
    """
    if (not isinstance(episode, dict) or str(episode.get('mode')) != 'stationary'
            or 'targetWorld' not in episode):
        return False
    if str(episode.get('anchorId') or '').startswith('inferred-'):
        return True
    if episode.get('worldXyzObserved') is not False:
        return False
    try:
        triangle = episode['triangleIndex']
        bary = np.asarray(episode['barycentric'], dtype=float)
        offset = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
        normal = np.asarray(episode['surfaceNormal'], dtype=float)
        plane = float(episode['planeOffsetMeters'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return (type(triangle) is int and triangle >= 0 and bary.shape == (3,)
            and offset.shape == (3,) and normal.shape == (3,)
            and bool(np.isfinite(bary).all() and np.isfinite(offset).all()
                     and np.isfinite(normal).all() and np.isfinite(plane)))


def resign_inferred_material_targets(tracks, points, names, *, side_axes,
                                     native_geometry, foot_scale,
                                     horizontal_limit=None, sole_plane_mask=None,
                                     coupled_floor=None):
    """Re-express an inferred stationary material anchor from the baked pose.

    An inferred horizontal support authority proves that one physical shoe
    point stayed put tangentially; it does not observe that point's normal
    coordinate. The serialized ``targetWorld`` must nevertheless be a full
    world anchor for the existing Kotlin/Python playback contract, so it is
    re-derived from the *baked* pose at the episode's immutable material
    identity (triangle/barycentric/offset unchanged), never from the stale
    reconstruction median. The re-expression is refused unless the baked
    material point is actually stationary within the shared contact limit, so a
    moving pose can never be published as a stationary full-XYZ target.
    Observed anchors (see ``is_unobserved_stationary_material_anchor``) and their
    support planes are left untouched.
    """
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks, {'available': False, 'reason': 'unsupported_track_version'}
    names = list(names)
    values = np.asarray(points, dtype=float)
    count = len(values)
    plane_mask = (np.zeros((count, len(names)), dtype=bool)
                  if sole_plane_mask is None else np.asarray(sole_plane_mask, dtype=bool))
    if plane_mask.shape != (count, len(names)):
        raise ValueError('sole plane mask must match material target frames and joints')
    axes = side_axes if isinstance(side_axes, dict) else {}
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
    geometry = validated_native_foot_geometry(native_geometry)
    if geometry is None:
        return tracks, {'available': False, 'reason': 'native_geometry_unavailable'}
    try:
        scale = float(foot_scale)
    except (TypeError, ValueError, OverflowError):
        return tracks, {'available': False, 'reason': 'foot_scale_invalid'}
    if not np.isfinite(scale) or scale <= 0.:
        return tracks, {'available': False, 'reason': 'foot_scale_invalid'}
    limit = (float(PLAYBACK_CONTACT_LIMIT_METERS) if horizontal_limit is None
             else float(horizontal_limit))
    from copy import deepcopy
    resigned = deepcopy(tracks)
    report = {'available': True, 'limitMeters': limit, 'bySide': {}}
    changed = False
    for side in ('left', 'right'):
        track = resigned.get(side)
        if not isinstance(track, dict):
            continue
        side_geometry = (geometry.get('sides') or {}).get(side)
        axis_values = axes.get(side)
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        if (side_geometry is None or axis_values is None
                or ankle_name not in names or foot_name not in names):
            continue
        axis_values = np.asarray(axis_values, dtype=float)
        if axis_values.shape != (count, 3) or not np.isfinite(axis_values).all():
            continue
        ankle_i, foot_i = names.index(ankle_name), names.index(foot_name)
        rows = []
        episodes = [episode for episode in track.get('episodes') or []
                    if is_unobserved_stationary_material_anchor(episode)]
        groups = {}
        for episode in episodes:
            groups.setdefault(str(episode['anchorId']), []).append(episode)
        for anchor, group in groups.items():
            frames_union = sorted({int(frame) for episode in group
                                   for frame in stationary_material_reference_frames(
                                       track, episode, count)})
            if not frames_union:
                rows.append({'anchorId': anchor, 'status': 'no_reference_frames'})
                continue
            identities = {
                (int(episode.get('triangleIndex', -1)),
                 tuple(np.round(np.asarray(episode.get('barycentric'), dtype=float), 9)),
                 tuple(np.round(np.asarray(
                     episode.get('materialOffsetLocalMeters'), dtype=float), 9)))
                for episode in group}
            if len(identities) != 1:
                rows.append({'anchorId': anchor,
                             'status': 'split_material_identity_mismatch'})
                continue
            identity_episode = group[0]
            material = []
            for frame in frames_union:
                bone = values[frame, foot_i] - values[frame, ankle_i]
                bone_length = float(np.linalg.norm(bone))
                if bone_length <= 1e-9:
                    material = []
                    break
                material.append(_native_pose_material_point(
                    values[frame, ankle_i], values[frame, foot_i],
                    axis_values[frame], identity_episode, bone_length))
            if not material:
                rows.append({'anchorId': anchor, 'status': 'material_point_unavailable'})
                continue
            material = np.asarray(material, dtype=float)
            target = np.mean(material, axis=0)
            # A coupled surface solve parameterizes existing full-sole floor
            # anchors in the tangent plane only. Even micrometres of seed FK
            # error must not move that plane and drop its two solver DOFs.
            # Do not infer a floor for a new contact or change observed XYZ.
            on_coupled_floor = coupled_floor is not None and all(
                e.get('regionRole') == 'full_sole'
                and e.get('worldXyzObserved') is False
                and np.isclose(e['planeOffsetMeters'], coupled_floor, atol=1e-10, rtol=0.)
                and np.isclose(e['targetWorld'][1], coupled_floor, atol=1e-10, rtol=0.)
                for e in group)
            if on_coupled_floor or np.all(plane_mask[frames_union, foot_i]):
                planes = [float(episode['planeOffsetMeters']) for episode in group]
                if (not all(np.allclose(episode['surfaceNormal'], [0., 1., 0.],
                                        atol=1e-10, rtol=0.) for episode in group)
                        or not np.isfinite(planes).all()
                        or max(planes) - min(planes) > 1e-10):
                    rows.append({'anchorId': anchor,
                                 'status': 'observed_sole_plane_conflict'})
                    continue
                # Re-sign only the inferred tangent estimate. Measured support
                # height is not a nuisance parameter of the baked pose.
                target[1] = planes[0]
            deviation = float(np.max(np.linalg.norm(
                material[:, [0, 2]] - target[[0, 2]], axis=1)))
            if deviation > limit:
                rows.append({'anchorId': anchor,
                             'status': 'baked_pose_not_stationary',
                             'maximumHorizontalDeviationMeters': deviation})
                continue
            for episode in group:
                episode['targetWorld'] = target.tolist()
            changed = True
            rows.append({
                'anchorId': anchor,
                'episodeCount': int(len(group)),
                'startFrame': int(min(int(e['startFrame']) for e in group)),
                'endFrame': int(max(int(e['endFrame']) for e in group)),
                'status': 'resigned',
                'referenceFrameCount': int(len(frames_union)),
                'maximumHorizontalDeviationMeters': deviation,
                'targetWorld': target.tolist(),
            })
        if rows:
            report['bySide'][side] = rows
    # A re-signed inferred anchor is measured in the baked pose frame, so the
    # stored forward/side frame must describe that same pose. Re-derive only the
    # inferred sides here; observed source-owned frames are untouched. Run this
    # even when the target itself needed no change, so a stale frame cannot
    # survive because the numeric target already matched.
    reconciled, frame_report = reconcile_inferred_track_frames(
        resigned, values, names, side_axes=axes)
    if frame_report.get('changed'):
        resigned = reconciled
        report['frameReconcile'] = frame_report
        changed = True
    report['changed'] = changed
    return (resigned if changed else tracks), report


def transport_native_material_world_fields(tracks, frame_translation):
    """Ride stored world material targets on a measured rigid pose translation.

    A native material episode owns an immutable physical shoe point: its
    ``triangleIndex``/``barycentric`` identity, its body-frame
    ``materialOffsetLocalMeters`` and its observed support plane never change
    here. Only ``targetWorld`` is expressed in the fitting gauge. When contact
    placement rigidly translates the pose (stance registration and the floor
    height gauge), that same material point moves with it, so the target takes
    the translation component tangential to its own support plane. The normal
    coordinate stays on the observed plane, so a real floor penetration is
    preserved rather than silently zeroed.

    ``frame_translation`` is one ``(frames, 3)`` world translation per track
    frame. Episodes without a ``targetWorld`` (height-only contacts) are left
    untouched.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return tracks
    translation = np.asarray(frame_translation, dtype=float)
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        count = len(track.get('active') or ())
        if translation.shape != (count, 3) or not np.isfinite(translation).all():
            raise ValueError('native material transport needs one finite '
                             'translation per track frame')
        episodes = track.get('episodes')
        if not isinstance(episodes, (list, tuple)):
            raise ValueError(f'{side} native material episodes are malformed')
        # One physical anchor owns exactly one world target.  A stationary
        # contact can be published as several fragments (split only by an
        # observed non-stationary landmark row) while all fragments keep the
        # same ``anchorId``.  A per-fragment start-frame gauge would move those
        # fragments apart even though the source pose still treats them as one
        # point, so every fragment of a shared anchor uses one gauge estimated
        # over the union of their support frames.
        anchor_frames = {}
        for episode in episodes:
            if not isinstance(episode, dict) or 'targetWorld' not in episode:
                continue
            anchor = episode.get('anchorId')
            if anchor is None:
                continue
            anchor_frames.setdefault(anchor, []).append(episode)
        shared_gauge = {}
        for anchor, group in anchor_frames.items():
            if len(group) < 2:
                continue
            frames = np.unique(np.concatenate([
                stationary_material_reference_frames(track, entry, count)
                for entry in group]))
            if not len(frames):
                continue
            shared_gauge[anchor] = np.mean(translation[frames], axis=0)
        for episode in episodes:
            if not isinstance(episode, dict) or 'targetWorld' not in episode:
                continue
            target = np.asarray(episode['targetWorld'], dtype=float)
            normal = np.asarray(episode.get('surfaceNormal'), dtype=float)
            try:
                plane = float(episode.get('planeOffsetMeters'))
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f'{side} native material plane offset is malformed')
            if (target.shape != (3,) or normal.shape != (3,)
                    or not np.isfinite(target).all() or not np.isfinite(normal).all()
                    or not np.isfinite(plane)):
                raise ValueError(f'{side} native material target is malformed')
            length = float(np.linalg.norm(normal))
            if length <= 1e-9:
                raise ValueError(f'{side} native material plane normal is degenerate')
            normal = normal / length
            start = episode.get('startFrame')
            if isinstance(start, bool) or not isinstance(start, int) or not 0 <= start < count:
                raise ValueError(f'{side} native material episode frame is out of range')
            anchor = episode.get('anchorId')
            if anchor in shared_gauge:
                delta = shared_gauge[anchor]
            else:
                reference_frames = stationary_material_reference_frames(track, episode, count)
                split_episode = len(reference_frames) > (
                    int(episode['endFrame']) - int(episode['startFrame']) + 1)
                # A time-varying placement correction must not split a single
                # stationary seam anchor into two targets.  Both halves share
                # one tangential gauge estimated over their combined support
                # samples.
                delta = (np.mean(translation[reference_frames], axis=0)
                         if split_episode else translation[start])
            tangential = delta - float(np.dot(delta, normal)) * normal
            episode['targetWorld'] = (target + tangential).tolist()
    return tracks


def _native_pose_material_point(ankle, foot, side_axis, episode, bone_length):
    """Material point from the candidate pose frame and cached compact offset.

    Mirrors ``supported_contact_rig._material_frame``/``_material_points`` and
    the playback sampler: the ankle-to-foot bone owns the forward axis, the
    transported side axis is projected perpendicular to it, and the cached
    offset is scaled by the serialized foot length over the episode reference.
    The frame itself is delegated to the shared support-rig helper.
    """
    from exercise_motion_pkg.supported_contact_rig import _material_frame

    frame, _ = _material_frame(
        np.asarray(ankle, dtype=float)[None],
        np.asarray(foot, dtype=float)[None],
        np.asarray(side_axis, dtype=float)[None])
    local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
    reference = float(episode['referenceLengthMeters'])
    if reference <= 1e-9:
        raise ValueError('native material pose reference length is invalid')
    offset = (frame[0] @ local) * (float(bone_length) / reference)
    return np.asarray(ankle, dtype=float) + offset


def _native_material_batch_inputs(ankles, toes, side_axes, episodes, label):
    ankles = np.asarray(ankles, dtype=float)
    toes = np.asarray(toes, dtype=float)
    side_axes = np.asarray(side_axes, dtype=float)
    episodes = list(episodes)
    count = ankles.shape[0] if ankles.ndim == 2 else -1
    if (count < 1 or ankles.ndim != 2 or ankles.shape[1] != 3
            or toes.shape != ankles.shape or side_axes.shape != ankles.shape
            or len(episodes) != count
            or not np.isfinite(ankles).all() or not np.isfinite(toes).all()
            or not np.isfinite(side_axes).all()):
        raise ValueError(f'{label} inputs are malformed')
    return ankles, toes, side_axes, episodes, count


def _native_material_points_at_poses(ankles, toes, side_axes, episodes,
                                     side_geometry, foot_scale):
    """Batched material triangle point on the calibrated shoe at many poses.

    One ``shoe_vertices`` call covers the whole batch; each query keeps its own
    episode triangle index and barycentric weights, so region clipping,
    triangle/corner order and the exact native physical cage are unchanged.
    Every derived array is invocation-local; nothing is cached across poses.
    """
    from exercise_motion_pkg.shoe_geometry import shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles

    ankles, toes, side_axes, episodes, count = _native_material_batch_inputs(
        ankles, toes, side_axes, episodes, 'native material point')
    vertices = shoe_vertices(ankles, toes, side_axes, None,
                             float(foot_scale), native_geometry=side_geometry)
    if (vertices.ndim != 3 or vertices.shape[-1] != 3
            or vertices.shape[0] != count or not np.isfinite(vertices).all()):
        raise ValueError('native material point geometry is malformed')
    triangles = shoe_triangles()
    points = np.empty((count, 3), dtype=float)
    for index, episode in enumerate(episodes):
        triangle = triangles[int(episode['triangleIndex'])]
        barycentric = np.asarray(episode['barycentric'], dtype=float)
        points[index] = barycentric @ np.asarray(
            vertices[index], dtype=float)[triangle]
    return points


def source_guided_material_trajectory_residuals(
        points, names, side_axes, source_times, trajectory, material_episode, *,
        side, native_geometry, foot_scale, source_video_sha256):
    """Score an inferred moving material target on actual key/subframe geometry.

    This is a soft trajectory proposal, separate from observed contact metrics.
    It never alters contact episodes, playback, or admission thresholds. The
    caller owns the source-to-playback clock, one fixed material identity and
    coupled sole/leg/temporal feasibility. Outside measured coverage there are
    no residuals (in particular, no invented seam constraint).
    """
    times = np.asarray(source_times, dtype=float)
    knots = np.asarray(trajectory.get('sourceTimesSec'), dtype=float)
    target = np.asarray(trajectory.get('targetWorld'), dtype=float)
    values = np.asarray(points, dtype=float)
    if (trajectory.get('kind') != 'inferred_source_guided_material_trajectory'
            or trajectory.get('sourceVideoSha256') != source_video_sha256
            or not source_video_sha256
            or trajectory.get('worldXyzObserved') is not False
            or trajectory.get('stationarityClaimed') is not False
            or times.ndim != 1 or knots.ndim != 1 or len(knots) < 3
            or target.shape != (len(knots), 3)
            or values.shape != (len(times), len(names), 3)
            or not all(np.isfinite(v).all() for v in (times, knots, target, values))
            or np.any(np.diff(knots) <= 0.)):
        raise ValueError('inferred material trajectory identity or clock is malformed')
    covered = (times >= knots[0]) & (times <= knots[-1])
    residual = np.zeros((len(times), 3))
    if not covered.any():
        return residual
    axes = np.asarray(side_axes[side], dtype=float)
    if axes.shape != (len(times), 3) or not np.isfinite(axes).all():
        raise ValueError('inferred material trajectory needs actual material axes')
    actual = _native_material_points_at_poses(
        values[covered, names.index(f'{side}_ankle')],
        values[covered, names.index(f'{side}_foot')], axes[covered],
        [material_episode] * int(covered.sum()), native_geometry['sides'][side], foot_scale)
    interpolated = np.column_stack([
        np.interp(times[covered], knots, target[:, axis]) for axis in range(3)])
    residual[covered] = actual - interpolated
    return residual


def _native_pose_material_points(ankles, toes, side_axes, episodes, bone_length):
    """Batch analytic pose-frame material points from cached compact offsets.

    Mirrors :func:`_native_pose_material_point` row for row while sharing one
    vectorised material-frame solve; each episode keeps its own cached offset
    and reference length. Nothing is cached across poses.
    """
    from exercise_motion_pkg.supported_contact_rig import _material_frame

    ankles, toes, side_axes, episodes, count = _native_material_batch_inputs(
        ankles, toes, side_axes, episodes, 'native material pose')
    frame, _ = _material_frame(ankles, toes, side_axes)
    points = np.empty((count, 3), dtype=float)
    for index, episode in enumerate(episodes):
        local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
        reference = float(episode['referenceLengthMeters'])
        if reference <= 1e-9:
            raise ValueError('native material pose reference length is invalid')
        offset = (frame[index] @ local) * (float(bone_length) / reference)
        points[index] = ankles[index] + offset
    return points


def native_height_material_plane_residuals(points, names, tracks, positions, *,
                                           side_axes, native_geometry, foot_scale,
                                           wrap=False, return_metrics=False):
    """Actual calibrated shoe material-plane error for height-only episodes.

    This is the rendered-key half of the native height-only contract: the
    material triangle carried by each ``verticalOnly`` episode is evaluated on
    the actual shoe mesh at the supplied pose (the same native geometry, side
    axes and scale the renderer uses), not on the stored track frame used for
    between-key interpolation. The returned residual is the plane-normal
    correction ``(normal*point - plane) * normal``; tangential motion is
    unconstrained. Non-height-only episodes are ignored.
    """
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry

    values = np.asarray(points, dtype=float)
    names = list(names)
    cursors = np.asarray(positions, dtype=float).reshape(-1)
    side_axes = side_axes if isinstance(side_axes, dict) else {}
    metrics = {'available': False, 'sampleCount': 0, 'expectedSampleCount': 0,
               'maximumErrorMeters': 0.,
               'bySide': {}}
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return (np.empty((len(cursors), 0), dtype=float), metrics) if return_metrics else np.empty((len(cursors), 0), dtype=float)
    if (values.ndim != 3 or values.shape[1:] != (len(names), 3)
            or values.shape[0] != len(cursors)
            or not np.isfinite(values).all() or not np.isfinite(cursors).all()):
        raise ValueError('native height material residual inputs are malformed')
    geometry = validated_native_foot_geometry(native_geometry)
    try:
        scale = float(foot_scale)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('native height material residual needs a finite foot scale') from error
    if geometry is None or not np.isfinite(scale) or scale <= 0.:
        raise ValueError('native height material residual needs calibrated native geometry')
    columns = []
    maximum = 0.
    sample_count = 0
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        frame_count = len(track.get('active', ()))
        active, _, _, _ = _validated_native_side_track(track, frame_count, side)
        normalized = np.mod(cursors, frame_count) if wrap else np.clip(
            cursors, 0., frame_count - 1.)
        first = np.floor(normalized).astype(int)
        last = (first + 1) % frame_count if wrap else np.minimum(first + 1, frame_count - 1)
        exact_key = np.isclose(normalized, np.round(normalized), atol=1e-12, rtol=0.)
        episode_by_frame = _native_episode_by_frame(track)
        same_contact = _native_interval_contact_mask(
            active[first], active[last], first, last, episode_by_frame,
            track['anchorIds'])
        key_frames = np.rint(normalized).astype(int)
        key_frames = key_frames % frame_count if wrap else np.clip(key_frames, 0, frame_count - 1)
        measured = same_contact | (exact_key & active[key_frames])
        owners = [
            (index, episode_by_frame.get(int(key_frames[index] if exact_key[index] else first[index])))
            for index in np.flatnonzero(measured)
        ]
        height_owners = [(index, episode) for index, episode in owners
                         if episode is not None and str(episode['mode']) == 'verticalOnly']
        metrics['expectedSampleCount'] += len(height_owners)
        if f'{side}_ankle' not in names or f'{side}_foot' not in names:
            continue
        axis_values = side_axes.get(side)
        if axis_values is None:
            raise ValueError(f'{side} native height material side axes are unavailable')
        axis_values = np.asarray(axis_values, dtype=float)
        if axis_values.shape != (len(cursors), 3) or not np.isfinite(axis_values).all():
            raise ValueError(f'{side} native height material side axes are malformed')
        ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        residual = np.zeros((len(cursors), 3), dtype=float)
        side_maximum = 0.
        side_count = 0
        for index, episode in height_owners:
            if is_native_rolling_interval_episode(episode) and not exact_key[index]:
                # A rolling interval owns a moving support point: evaluate the
                # actual lowest admissible sole at this fractional pose instead
                # of the previous key's fixed material point.
                material, normal = native_lowest_admissible_sole_point(
                    values[index, ankle_i], values[index, foot_i],
                    axis_values[index], episode, geometry['sides'][side], scale)
            else:
                material = _native_material_point(
                    values[index, ankle_i], values[index, foot_i], axis_values[index],
                    episode, geometry['sides'][side], scale)
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
            plane = float(episode['planeOffsetMeters'])
            correction = (float(np.dot(normal, material)) - plane) * normal
            residual[index] = correction
            side_maximum = max(side_maximum, float(np.linalg.norm(correction)))
            side_count += 1
        if side_count:
            columns.append(residual)
            metrics['bySide'][side] = {
                'sampleCount': int(side_count),
                'maximumErrorMeters': float(side_maximum),
            }
            sample_count += side_count
            maximum = max(maximum, side_maximum)
    if not columns:
        return (np.empty((len(cursors), 0), dtype=float), metrics) if return_metrics else np.empty((len(cursors), 0), dtype=float)
    residuals = np.concatenate(columns, axis=1)
    metrics.update(available=True, sampleCount=int(sample_count),
                   maximumErrorMeters=float(maximum))
    return (residuals, metrics) if return_metrics else residuals


def _native_side_playback_query(track, cursors, side, *, wrap=False,
                                continuous=False, has_native_geometry=False):
    count = len(track.get('active', ()))
    if count <= 0:
        return None
    active, directions, side_axes, anchor_ids = _validated_native_side_track(
        track, count, side)
    normalized = np.mod(cursors, count) if wrap else np.clip(cursors, 0., count - 1.)
    first = np.floor(normalized).astype(int)
    last = (first + 1) % count if wrap else np.minimum(first + 1, count - 1)
    alpha = normalized - first
    exact_key = np.isclose(normalized, np.round(normalized), atol=1e-12, rtol=0.)
    episode_by_frame = _native_episode_by_frame(track)
    start_active, end_active = active[first], active[last]
    smooth = alpha * alpha * (3. - 2. * alpha)
    weight = np.where(start_active & end_active, 1.,
                      np.where(start_active, 1. - smooth,
                               np.where(end_active, smooth, 0.)))
    same_contact = _native_interval_contact_mask(
        start_active, end_active, first, last, episode_by_frame, anchor_ids)
    weight[start_active & end_active & ~same_contact] = 0.
    if np.any(weight > 0.) and not continuous:
        envelope = 16. * alpha**2 * (1. - alpha)**2
        weight = np.where(exact_key, weight, weight * envelope)
    key_frames = np.rint(normalized).astype(int)
    key_frames = key_frames % count if wrap else np.clip(key_frames, 0, count - 1)
    key_episodes = [episode_by_frame.get(int(frame)) for frame in key_frames]
    height_only_key = np.zeros(len(cursors), dtype=bool)
    stationary_key = np.zeros(len(cursors), dtype=bool)
    for key_index in np.flatnonzero(exact_key & active[key_frames]):
        episode = key_episodes[key_index]
        if episode is None:
            continue
        mode = str(episode['mode'])
        height_only_key[key_index] = mode == 'verticalOnly'
        stationary_key[key_index] = mode == 'stationary'
    measured_key = height_only_key | (stationary_key & bool(has_native_geometry))
    weight[height_only_key] = 1.
    weight[stationary_key] = 1.
    query = (weight > 0.) & (~exact_key | measured_key)
    return (active, directions, side_axes, first, last, alpha, exact_key,
            start_active, episode_by_frame, key_frames, key_episodes,
            height_only_key, stationary_key, weight, query)


def native_material_playback_active_sides(names, tracks, positions, *,
                                         wrap=False, interpolation=None,
                                         has_native_geometry=False):
    """Return sides for which ``native_material_playback_residuals`` emits 3 columns.

    Mirrors the exact mask and episode selection logic of
    ``native_material_playback_residuals`` without computing shoe geometry so
    sparsity patterns and Jacobian point-ownership declarations stay in lockstep.
    """
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return []
    names = list(names)
    cursors = np.asarray(positions, dtype=float).reshape(-1)
    if not cursors.size:
        return []
    active_sides = []
    continuous = tracks.get('projectionMode') == 'continuous'
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None or not all(name in names for name in (f'{side}_ankle', f'{side}_foot')):
            continue
        state = _native_side_playback_query(
            track, cursors, side, wrap=wrap, continuous=continuous,
            has_native_geometry=has_native_geometry)
        if state is not None and np.any(state[-1]):
            active_sides.append(side)
    return active_sides


def native_material_playback_residuals(points, names, offsets, tracks, positions, *,
                                       wrap=False, interpolation=None,
                                       return_metrics=False, key_side_axes=None,
                                       native_geometry=None, foot_scale=None,
                                       fractional_side_axes=None, sample_rows_out=None):
    """Playback-clock material contact residuals for active native episodes.

    The playback sampler reconstructs a contacted shoe material point from the
    episode's cached material offset expressed in the pose-transported material
    frame. Supply ``fractional_side_axes`` (the same FK-transported axes used to
    serialize contact tracks) to measure that candidate frame at fractional
    samples; without it the stored track direction/side axis is still sampled so
    existing public callers and the published artifact remain supported. A fit
    that ignores the candidate frame scores a stale source frame and pins the
    inferred original ankle placement, rejecting legal rotation about the real
    material anchor.

    This evaluator reproduces the playback material geometry and clock exactly:
    same episode offset/reference length, same stored direction/side-axis
    interpolation, same anchor and endpoint weighting, and the same fade
    envelope that preserves exact keys. Between keys the residual is the
    world-space correction playback would request. Height-only episodes are
    also measured at exact keys because playback deliberately leaves stored
    poses untouched there; when actual key geometry is supplied the key row is
    evaluated on that calibrated shoe, otherwise the stored track frame is the
    only available clock. Stationary full-XYZ keys are measured on the
    calibrated actual shoe when that geometry is supplied (the keyframe anchor
    proof); without it they stay excluded because the playback clock preserves
    exact key poses. Metrics split every sample by clock (keyframe/playback) and
    by authority mode (stationary XYZ / height-only plane).

    ``sample_rows_out`` optionally receives the actual measured vectors and
    their code-owned clock/episode identities. It does not change sampling,
    weighting, geometry, metrics or acceptance limits. Callers must apply the
    existing typed policy rather than inventing bounds from these vectors.
    """
    values = np.asarray(points, dtype=float)
    names = list(names)
    cursors = np.asarray(positions, dtype=float).reshape(-1)
    empty = np.empty((len(cursors), 0), dtype=float)
    clock_mode_keys = {
        f'{clock}{kind}{suffix}': 0 if suffix == 'SampleCount' else 0.
        for clock in ('keyframe', 'playback')
        for kind in ('Stationary', 'Height')
        for suffix in ('SampleCount', 'MaximumErrorMeters')
    }
    metrics = {'available': False, 'sampleCount': 0, 'maximumErrorMeters': 0.,
               'bySide': {}, **clock_mode_keys}
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return (empty, metrics) if return_metrics else empty
    if (values.ndim != 3 or values.shape[1:] != (len(names), 3)
            or not np.isfinite(values).all() or not np.isfinite(cursors).all()):
        raise ValueError('native material playback residual inputs are malformed')
    offsets = np.asarray(offsets, dtype=float)
    if offsets.shape != (len(names), 3) or not np.isfinite(offsets).all():
        raise ValueError('native material playback residual needs finite rig offsets')
    columns = []
    maximum = 0.
    sample_count = 0
    clock_mode_totals = {
        f'{clock}{kind}': {'sampleCount': 0, 'maximumErrorMeters': 0.}
        for clock in ('keyframe', 'playback')
        for kind in ('Stationary', 'Height')
    }
    smooth_limiter = str(interpolation) != 'limited_quaternion_hermite_v1'
    continuous = tracks.get('projectionMode') == 'continuous'
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        if not all(name in names for name in
                   (f'{side}_ankle', f'{side}_foot')):
            continue
        state = _native_side_playback_query(
            track, cursors, side, wrap=wrap, continuous=continuous,
            has_native_geometry=native_geometry is not None)
        if state is None:
            continue
        (active, directions, side_axes, first, last, alpha, exact_key,
         start_active, episode_by_frame, key_frames, key_episodes,
         height_only_key, stationary_key, weight, query) = state
        ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        bone_length = float(np.linalg.norm(offsets[foot_i]))
        if not np.isfinite(bone_length) or bone_length <= 1e-9:
            raise ValueError(f'{side} native material playback foot length is invalid')
        direction = _sample_track_directions(
            directions, first, last, alpha, wrap=wrap,
            smooth_limiter=smooth_limiter)
        axes = hermite_samples(
            side_axes, first, last, alpha, wrap=wrap,
            smooth_limiter=smooth_limiter)
        axes -= direction * np.sum(axes * direction, axis=1, keepdims=True)
        axis_length = np.linalg.norm(axes, axis=1)
        if np.any((axis_length <= 1e-9) & (active[first] | active[last])):
            raise ValueError(f'{side} native material playback side axis is degenerate')
        axes /= np.maximum(axis_length[:, None], 1e-12)
        key_axes = None if key_side_axes is None else np.asarray(
            (key_side_axes or {}).get(side), dtype=float)
        if key_axes is not None and (key_axes.shape != (len(cursors), 3)
                                     or not np.isfinite(key_axes).all()):
            raise ValueError(f'{side} native key material side axes are malformed')
        playback_axes = None if fractional_side_axes is None else np.asarray(
            (fractional_side_axes or {}).get(side), dtype=float)
        if playback_axes is not None and (playback_axes.shape != (len(cursors), 3)
                                          or not np.isfinite(playback_axes).all()):
            raise ValueError(
                f'{side} native playback material side axes are malformed')
        key_geometry = None
        key_scale = None
        if native_geometry is not None:
            from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
            key_geometry = validated_native_foot_geometry(native_geometry)
            try:
                key_scale = float(foot_scale)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(
                    f'{side} native key material needs a finite foot scale') from error
            if key_geometry is None or not np.isfinite(key_scale) or key_scale <= 0.:
                raise ValueError(f'{side} native key material needs calibrated geometry')
        if not np.any(query):
            continue
        residual = np.zeros((len(cursors), 3), dtype=float)
        side_maximum = 0.
        side_count = 0
        side_totals = {
            key: {'sampleCount': 0, 'maximumErrorMeters': 0.}
            for key in clock_mode_totals
        }
        query_indices = np.flatnonzero(query)
        episodes_at = [None] * len(cursors)
        episode_geometry_modes = {}
        key_geometry_indices = []
        rolling_indices = []
        pose_indices = []
        analytic_indices = []
        for query_index in query_indices:
            key_clock = bool(exact_key[query_index])
            if key_clock:
                episode = key_episodes[query_index]
            else:
                a, b = int(first[query_index]), int(last[query_index])
                episode = (episode_by_frame.get(a) if start_active[query_index]
                           else episode_by_frame.get(b))
            if episode is None:
                raise ValueError(f'{side} active native material query has no episode')
            identity = id(episode)
            if identity not in episode_geometry_modes:
                local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
                reference = float(episode['referenceLengthMeters'])
                if (local.shape != (3,) or not np.isfinite(local).all()
                        or not np.isfinite(reference) or reference <= 0.):
                    raise ValueError(f'{side} native material episode offset is invalid')
                episode_geometry_modes[identity] = (
                    is_native_rolling_interval_episode(episode),
                    str(episode['mode']) in ('verticalOnly', 'stationary'),
                )
            rolling, material_key = episode_geometry_modes[identity]
            episodes_at[query_index] = episode
            if (key_geometry is not None and rolling
                    and (not key_clock or tracks.get('projectionMode') == 'continuous')):
                rolling_indices.append(int(query_index))
            elif key_clock and key_geometry is not None and material_key:
                key_geometry_indices.append(int(query_index))
            elif playback_axes is not None:
                pose_indices.append(int(query_index))
            else:
                analytic_indices.append(int(query_index))
        # Split the queries by geometry authority and evaluate each group with
        # one batched shoe call. The per-query episode identity, triangle,
        # barycentric anchor, region role and normal are carried unchanged, so
        # clipping, first-tie selection and the native physical cage match the
        # previous scalar path exactly. All geometry is invocation-local.
        material_at_query = np.zeros((len(cursors), 3), dtype=float)
        if key_geometry_indices:
            indices = np.asarray(key_geometry_indices, dtype=int)
            # A dense production clock may include stored keys. Its actual
            # sampled material axes cover those keys too; requiring a second
            # key-only array here crashes mixed-clock validation. Never replace
            # either actual geometry authority with the stored track direction.
            actual_key_axes = key_axes if key_axes is not None else playback_axes
            if actual_key_axes is None:
                raise ValueError(f'{side} native material keys require actual side axes')
            material_at_query[indices] = _native_material_points_at_poses(
                values[indices, ankle_i], values[indices, foot_i],
                actual_key_axes[indices], [episodes_at[index] for index in indices],
                key_geometry['sides'][side], key_scale)
        if rolling_indices:
            indices = np.asarray(rolling_indices, dtype=int)
            rolling_episodes = [episodes_at[index] for index in indices]
            rolling_axes = (playback_axes[indices] if playback_axes is not None
                            else axes[indices])
            # Explicit rolling interval: evaluate the actual lowest admissible
            # sole point of the sampled shoe, preserving source orientation and
            # imposing no fixed XYZ anchor.
            material_at_query[indices], _ = _native_lowest_admissible_sole_points(
                values[indices, ankle_i], values[indices, foot_i], rolling_axes,
                np.stack([np.asarray(episode['surfaceNormal'], dtype=float)
                          for episode in rolling_episodes]),
                [str(episode.get('regionRole') or 'full_sole')
                 for episode in rolling_episodes],
                key_geometry['sides'][side], key_scale)
        if pose_indices:
            indices = np.asarray(pose_indices, dtype=int)
            material_at_query[indices] = _native_pose_material_points(
                values[indices, ankle_i], values[indices, foot_i],
                playback_axes[indices],
                [episodes_at[index] for index in indices], bone_length)
        for query_index in analytic_indices:
            episode = episodes_at[query_index]
            local = np.asarray(episode['materialOffsetLocalMeters'], dtype=float)
            reference = float(episode['referenceLengthMeters'])
            forward = direction[query_index]
            lateral = axes[query_index]
            up = np.cross(lateral, forward)
            material_offset = ((forward * local[0] + lateral * local[1]
                                + up * local[2]) * (bone_length / reference))
            material_at_query[query_index] = (
                values[query_index, ankle_i] + material_offset)
        for query_index in query_indices:
            episode = episodes_at[query_index]
            key_clock = bool(exact_key[query_index])
            material = material_at_query[query_index]
            if str(episode['mode']) == 'verticalOnly':
                normal = np.asarray(episode['surfaceNormal'], dtype=float)
                plane = float(episode['planeOffsetMeters'])
                target = material + (plane - float(np.dot(normal, material))) * normal
            else:
                target = np.asarray(episode['targetWorld'], dtype=float)
            correction = weight[query_index] * (material - target)
            residual[query_index] = correction
            if sample_rows_out is not None:
                sample_rows_out.append({
                    'side': side, 'sampleIndex': int(query_index),
                    'cursor': float(cursors[query_index]),
                    'clock': 'keyframe' if key_clock else 'playback',
                    'mode': str(episode['mode']), 'anchorId': episode['anchorId'],
                    'weight': float(weight[query_index]),
                    'vector': correction.copy(),
                    'materialPoint': material.copy(),
                })
            if return_metrics:
                error = float(np.linalg.norm(correction))
                side_maximum = max(side_maximum, error)
                side_count += 1
                kind = (('keyframe' if key_clock else 'playback')
                        + ('Height' if str(episode['mode']) == 'verticalOnly'
                           else 'Stationary'))
                side_totals[kind]['sampleCount'] += 1
                side_totals[kind]['maximumErrorMeters'] = max(
                    side_totals[kind]['maximumErrorMeters'], error)
        columns.append(residual)
        if not return_metrics:
            continue
        metrics['bySide'][side] = {
            'sampleCount': int(side_count),
            'maximumErrorMeters': float(side_maximum),
            **{f'{key}SampleCount': int(totals['sampleCount'])
               for key, totals in side_totals.items()},
            **{f'{key}MaximumErrorMeters': float(totals['maximumErrorMeters'])
               for key, totals in side_totals.items()},
        }
        for key, totals in side_totals.items():
            clock_mode_totals[key]['sampleCount'] += int(totals['sampleCount'])
            clock_mode_totals[key]['maximumErrorMeters'] = max(
                clock_mode_totals[key]['maximumErrorMeters'],
                float(totals['maximumErrorMeters']))
        sample_count += side_count
        maximum = max(maximum, side_maximum)
    if not columns:
        return (empty, metrics) if return_metrics else empty
    residuals = np.concatenate(columns, axis=1)
    metrics.update(available=True, sampleCount=int(sample_count),
                   maximumErrorMeters=float(maximum),
                   **{f'{key}SampleCount': int(totals['sampleCount'])
                      for key, totals in clock_mode_totals.items()},
                   **{f'{key}MaximumErrorMeters': float(totals['maximumErrorMeters'])
                      for key, totals in clock_mode_totals.items()})
    return (residuals, metrics) if return_metrics else residuals


def native_support_material_stationarity(points, names, tracks, side_axes, evidence, *,
                                        fps, source_points=None):
    """Measure one fixed material point across qualified inferred support runs.

    A source may declare an ankle stationary over an interval while the dense
    foot patch only proves a toe/forefoot contact. This consumer measures the
    *same material point* carried by the owning episode at every frame of each
    qualified run. It never re-selects the lowest vertex per frame and never
    trusts an episode's own target alone: the horizontal displacement from the
    episode's world target (or the run's first material point for a height-only
    episode) is the physical stationarity residual.

    Yaw/axis dynamics are reported for the same runs. They are diagnostic unless
    an independent source foot-direction authority exists; a legitimate pivot
    about the planted endpoint must not be rejected.
    """
    from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS

    values = np.asarray(points, dtype=float)
    names = list(names)
    count = len(values)
    axes = side_axes if isinstance(side_axes, dict) else {}
    metrics = {
        'available': False,
        'applicable': False,
        'passed': True,
        'maximumHorizontalDeviationMeters': 0.,
        'maximumHorizontalSpeedMps': 0.,
        'bySide': {},
        'yawDiagnostic': {},
        'limitMeters': float(PLAYBACK_CONTACT_LIMIT_METERS),
    }
    if (not isinstance(tracks, dict) or tracks.get('version') != 2
            or values.ndim != 3 or values.shape[1:] != (len(names), 3)
            or not np.isfinite(values).all()):
        metrics['reason'] = 'inputs_unavailable'
        return metrics
    source_values = None
    if source_points is not None:
        source_values = np.asarray(source_points, dtype=float)
        if (source_values.shape != values.shape or not np.isfinite(source_values).all()):
            source_values = None
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict) or f'{side}_ankle' not in names or f'{side}_foot' not in names:
            continue
        try:
            active, _, _, _ = _validated_native_side_track(track, count, side)
        except (KeyError, TypeError, ValueError, IndexError) as error:
            metrics['bySide'][side] = {'available': False, 'reason': str(error)}
            continue
        axis_values = axes.get(side)
        if axis_values is None:
            metrics['bySide'][side] = {'available': False,
                                       'reason': 'side_axes_unavailable'}
            continue
        axis_values = np.asarray(axis_values, dtype=float)
        if axis_values.shape != (count, 3) or not np.isfinite(axis_values).all():
            metrics['bySide'][side] = {'available': False,
                                       'reason': 'side_axes_malformed'}
            continue
        runs, diagnostic = qualified_stationary_support_runs(evidence, side, count)
        side_rows = []
        side_applicable = False
        side_passed = True
        side_max_deviation = 0.
        side_max_speed = 0.
        ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        for run in runs:
            start, end = int(run['startFrame']), int(run['endFrame'])
            candidates = [episode for episode in track.get('episodes') or []
                          if episode['startFrame'] <= end and episode['endFrame'] >= start]
            stationary = [episode for episode in candidates if episode.get('mode') == 'stationary']
            episode = max(stationary or candidates,
                          key=lambda item: min(int(item['endFrame']), end)
                          - max(int(item['startFrame']), start) + 1,
                          default=None)
            row = {
                'startFrame': start,
                'endFrame': end,
                'regionRole': run['regionRole'],
                'inferenceBasis': run.get('inferenceBasis'),
                'uncertainty': run.get('uncertainty'),
            }
            if episode is None:
                row.update(applicable=False, passed=True,
                           reason='no_material_identity_for_support_run')
                side_rows.append(row)
                continue
            reference_length = float(episode['referenceLengthMeters'])
            if not np.isfinite(reference_length) or reference_length <= 0.:
                row.update(applicable=False, passed=False,
                           reason='material_reference_length_invalid')
                side_rows.append(row)
                side_passed = False
                continue
            material = []
            for frame in range(start, end + 1):
                bone = values[frame, foot_i] - values[frame, ankle_i]
                bone_length = float(np.linalg.norm(bone))
                if bone_length <= 1e-9:
                    material = []
                    break
                material.append(_native_pose_material_point(
                    values[frame, ankle_i], values[frame, foot_i],
                    axis_values[frame], episode, bone_length))
            if not material:
                row.update(applicable=False, passed=False,
                           reason='material_point_unavailable')
                side_rows.append(row)
                side_passed = False
                continue
            material = np.asarray(material, dtype=float)
            if episode.get('mode') == 'stationary':
                target = np.asarray(episode['targetWorld'], dtype=float)
                reference = target[[0, 2]]
                reference_source = 'episode_target_world'
            else:
                reference = material[0, [0, 2]].copy()
                reference_source = 'run_first_material_point'
            horizontal = material[:, [0, 2]] - reference
            deviation = np.linalg.norm(horizontal, axis=1)
            speeds = np.linalg.norm(np.diff(material[:, [0, 2]], axis=0), axis=1) * float(fps)
            max_deviation = float(np.max(deviation))
            max_speed = float(np.max(speeds)) if len(speeds) else 0.
            passed = max_deviation < float(PLAYBACK_CONTACT_LIMIT_METERS)
            side_applicable = True
            side_passed = side_passed and passed
            side_max_deviation = max(side_max_deviation, max_deviation)
            side_max_speed = max(side_max_speed, max_speed)
            forward = values[start:end + 1, foot_i] - values[start:end + 1, ankle_i]
            yaw = np.degrees(np.unwrap(np.arctan2(forward[:, 2], forward[:, 0])))
            rate = np.diff(yaw) * float(fps)
            acceleration = np.diff(rate) * float(fps) if len(rate) > 1 else np.zeros(0)
            source_rate = None
            if source_values is not None:
                source_forward = (source_values[start:end + 1, foot_i]
                                  - source_values[start:end + 1, ankle_i])
                source_yaw = np.degrees(np.unwrap(
                    np.arctan2(source_forward[:, 2], source_forward[:, 0])))
                source_rate = np.diff(source_yaw) * float(fps)
            row.update({
                'applicable': True,
                'passed': bool(passed),
                'anchorId': episode.get('anchorId'),
                'episodeMode': episode.get('mode'),
                'triangleIndex': episode.get('triangleIndex'),
                'barycentric': episode.get('barycentric'),
                'referenceSource': reference_source,
                'maximumHorizontalDeviationMeters': max_deviation,
                'maximumHorizontalSpeedMps': max_speed,
                'limitMeters': float(PLAYBACK_CONTACT_LIMIT_METERS),
                'candidateYawRateMaxDegreesPerSecond': float(np.max(np.abs(rate))) if len(rate) else 0.,
                'candidateYawAccelerationMaxDegreesPerSecondSquared': (
                    float(np.max(np.abs(acceleration))) if len(acceleration) else 0.),
                'candidateYawRateSignReversals': int(np.sum(
                    np.signbit(rate[1:]) != np.signbit(rate[:-1]))) if len(rate) > 1 else 0,
                'sourceYawRateMaxDegreesPerSecond': (
                    float(np.max(np.abs(source_rate))) if source_rate is not None and len(source_rate) else None),
                'yawGateApplied': False,
                'yawGateReason': 'independent_source_foot_direction_authority_required',
            })
            side_rows.append(row)
        metrics['bySide'][side] = {
            'available': bool(runs),
            'applicable': bool(side_applicable),
            'passed': bool(side_passed) if side_applicable else True,
            'maximumHorizontalDeviationMeters': side_max_deviation,
            'maximumHorizontalSpeedMps': side_max_speed,
            'runCount': int(len(runs)),
            'runs': side_rows,
            'diagnostic': {key: value for key, value in diagnostic.items() if key != 'runs'},
        }
        if side_applicable:
            metrics['available'] = True
            metrics['applicable'] = True
            metrics['passed'] = metrics['passed'] and side_passed
            metrics['maximumHorizontalDeviationMeters'] = max(
                metrics['maximumHorizontalDeviationMeters'], side_max_deviation)
            metrics['maximumHorizontalSpeedMps'] = max(
                metrics['maximumHorizontalSpeedMps'], side_max_speed)
    return metrics


def _native_material_required_counts_by_side(tracks):
    required_by_side = {}
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return required_by_side
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        try:
            active, _, _, _ = _validated_native_side_track(
                track, len(track.get('active', ())), side)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        episode_by_frame = _native_episode_by_frame(track)
        counts = {'keyframeStationarySampleCount': 0, 'keyframeHeightSampleCount': 0}
        for frame in np.flatnonzero(active):
            episode = episode_by_frame.get(int(frame))
            if episode is None:
                continue
            mode = str(episode.get('mode'))
            if mode == 'stationary':
                counts['keyframeStationarySampleCount'] += 1
            elif mode == 'verticalOnly':
                counts['keyframeHeightSampleCount'] += 1
        required_by_side[side] = counts
    return required_by_side


def native_material_key_sample_requirements(tracks):
    """Exact keyframe counts by native material authority mode.

    Every active integer key is a stored keyframe that playback preserves, so
    its material anchor must be measured explicitly. Returns the required
    stationary-XYZ and height-only-plane key sample counts for the calibrated
    actual-shoe half of the native material contract.
    """
    required = {'keyframeStationarySampleCount': 0, 'keyframeHeightSampleCount': 0}
    for counts in _native_material_required_counts_by_side(tracks).values():
        for key, value in counts.items():
            required[key] += value
    return required
