import numpy as np
import pytest

from exercise_motion_pkg.contact_interpolation import (
    ContactFootIKUnreachable,
    build_contact_foot_tracks,
    native_material_contact_tracks,
    sample_contact_foot_tracks,
    _validated_native_side_track,
)


def _native_contact_geometry_v2():
    import json
    from pathlib import Path

    resources = Path(__file__).resolve().parents[1] / "motion-renderer" / "src" / "test" / "resources"
    return json.loads((resources / "native_material_contact_tracks_v2.json").read_bytes())["nativeFootGeometry"]


def test_legacy_contact_batch_reports_first_invalid_query():
    from exercise_motion_pkg.contact_interpolation import _legacy_contact_query_frames

    forward = np.tile([1., 0., 0.], (2, 1))
    lateral = np.tile([0., 1., 0.], (2, 1))
    # A missing episode on a later query must not mask the first query's
    # malformed foot; reversing the order reverses the failure.
    raw_bones = forward.copy()
    raw_bones[0] = 0.
    episodes = [{}, None]
    with pytest.raises(ValueError, match="zero-length foot bone"):
        _legacy_contact_query_frames(
            raw_bones, lateral, forward, lateral, np.ones(2), episodes, "left")
    with pytest.raises(ValueError, match="active native contact query has no episode"):
        _legacy_contact_query_frames(
            raw_bones[::-1], lateral, forward, lateral, np.ones(2), episodes[::-1], "left")


def test_unreachable_contact_retains_filtered_batch_clock_and_geometry():
    error = ContactFootIKUnreachable(
        'left', [1], np.zeros((3, 3)), np.ones((3, 3)),
        np.zeros(3), np.ones(3), np.array([.5, 1.2, .6]))
    error.bind_sampling_context([3, 125, 128], [1., 41.5, 42.5])
    row = error.evidence()['samples'][0]
    assert row['sampleIndex'] == 1
    assert row['sampleIndexBasis'] == 'local_solve_batch'
    assert row['queryIndex'] == 125
    assert row['frameCursor'] == 41.5
    assert row['upperReachExcessMeters'] == pytest.approx(.2)
    assert '41.5' in str(error)
    with pytest.raises(ValueError, match='match the solved batch'):
        error.bind_sampling_context([1], [41.5])


def test_nested_same_anchor_stance_episodes_resolve_to_exact_ownership():
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks

    geometry = _native_contact_geometry_v2()
    names = ['left_hip', 'right_hip', 'left_ankle', 'left_foot']
    count = 6
    points = np.asarray([
        [[-.1, 1., 0.], [.1, 1., 0.], [0., .1, 0.],
         [0., .1, 0.13402119093912526]],
    ] * count)
    pinned = np.zeros((count, len(names)), dtype=bool)
    pinned[:, names.index('left_foot')] = True
    side_axes = {'left': np.asarray([[1., 0., 0.]] * count)}

    def stance(state, bounds):
        return {
            'jointName': 'left_foot', 'contactState': state,
            'contactMotion': 'stationary', 'verticalOnly': False,
            'surfaceKind': 'ground', 'supportKind': 'observed_source_stance_interval',
            'anchorGroupId': 'left:reviewed-stance:toe',
            '_fitFrameBounds': bounds, '_fitFrameCount': count,
        }

    evidence = {'contacts': [stance('toe_only', [0, 5]),
                             stance('full_sole', [2, 3])]}
    tracks, owned = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, side_axes, evidence,
        geometry, floor=0.)
    foot = names.index('left_foot')
    np.testing.assert_array_equal(owned[:, foot], np.ones(count, dtype=bool))
    roles = {index: episode['regionRole']
             for episode in tracks['left']['episodes']
             for index in range(episode['startFrame'], episode['endFrame'] + 1)}
    assert roles == {0: 'forefoot', 1: 'forefoot', 2: 'full_sole',
                     3: 'full_sole', 4: 'forefoot', 5: 'forefoot'}
    # Reviewed stance identifies the contact interval, not a measured 3-D
    # material-point location; the latter was reconstructed from the pose.
    assert all(episode['worldXyzObserved'] is False
               for episode in tracks['left']['episodes'])
    _validated_native_side_track(tracks['left'], count, 'left')
    tracks['left']['episodes'][0]['worldXyzObserved'] = 'false'
    with pytest.raises(ValueError, match='world observation flag'):
        _validated_native_side_track(tracks['left'], count, 'left')

    conflicting = {'contacts': [
        stance('toe_only', [0, 5]),
        {**stance('full_sole', [2, 3]), 'anchorGroupId': 'left:other-stance'},
    ]}
    with pytest.raises(ValueError, match='episodes overlap'):
        build_native_foot_contact_tracks(
            {'jointNames': names}, points, pinned, side_axes, conflicting,
            geometry, floor=0.)


def _native_episode(start, end, anchor):
    return {
        'startFrame': start, 'endFrame': end, 'anchorId': anchor,
        'regionRole': 'forefoot', 'mode': 'stationary',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': 0, 'barycentric': [1., 0., 0.],
        'materialOffsetLocalMeters': [0., 0., 0.],
        'referenceLengthMeters': 1.,
        'targetWorld': [0., 0., 0.],
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
    }


@pytest.mark.parametrize("mode", ["stationary", "verticalOnly"])
def test_native_material_sample_rows_keep_fade_clock_seam_and_typed_policy(mode):
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals
    from exercise_motion_pkg.controlled_motion import native_material_contact_domain

    episode = _native_episode(0, 1, "fixed-material")
    episode["mode"] = mode
    if mode == "verticalOnly":
        episode.pop("targetWorld")
    tracks = {"version": 2, "left": {
        "active": [True, True, False],
        "directions": [[0., 0., 1.]] * 3,
        "sideAxes": [[1., 0., 0.]] * 3,
        "anchorIds": ["fixed-material", "fixed-material", None],
        "episodes": [episode],
    }}
    cursors = np.array([0., .25, 1.5, 2., 2.5, 3.])
    names = ["left_ankle", "left_foot"]
    points = np.tile([[0., .02, 0.], [0., .02, 1.]], (len(cursors), 1, 1))
    offsets = np.array([[0., 0., 0.], [0., 0., 1.]])
    axes = {"left": np.tile([1., 0., 0.], (len(cursors), 1))}
    options = dict(cyclic=True, key_side_axes=None, dense_side_axes=axes,
                   native_geometry=None, foot_scale=None, include_keyframe_clock=False)
    original = native_material_contact_domain(
        None, points, names, offsets, tracks, cursors, **options)
    samples = []
    replay = native_material_contact_domain(
        None, points, names, offsets, tracks, cursors,
        sample_rows_out=samples, **options)
    assert replay == original
    vectors = native_material_playback_residuals(
        points, names, offsets, tracks, cursors, wrap=True,
        fractional_side_axes=axes)
    fractional = [row for row in samples if row["clock"] == "playback"]
    assert [row["cursor"] for row in fractional] == [.25, 1.5, 2.5]
    np.testing.assert_allclose([row["weight"] for row in fractional], [.5625, .5, .5])
    for row in samples:
        assert row["anchorId"] == "fixed-material" and row["mode"] == mode
        np.testing.assert_array_equal(row["vector"], vectors[row["sampleIndex"]])
    np.testing.assert_allclose([row["vector"][1] for row in fractional],
                               [.01125, .01, .01])


def test_native_episode_validation_rejects_unsorted_producer_order():
    """An artifact that passes Python validation must satisfy playback order."""
    episodes = [_native_episode(3, 4, 'later'), _native_episode(0, 2, 'early'),
                _native_episode(5, 5, 'last')]
    track = {
        'active': [True] * 6,
        'directions': [[0., 0., 1.]] * 6,
        'sideAxes': [[1., 0., 0.]] * 6,
        'anchorIds': ['early', 'early', 'early', 'later', 'later', 'last'],
        'episodes': episodes,
    }
    with pytest.raises(ValueError, match='ascending frame order'):
        _validated_native_side_track(track, 6, 'left')


def test_native_material_contact_tracks_sorts_producer_episode_order():
    """Binding priority order is normalised to the playback frame order."""
    episodes = [_native_episode(3, 4, 'later'), _native_episode(0, 2, 'early'),
                _native_episode(5, 5, 'last')]
    anchor_ids = np.empty((6, 2), dtype=object)
    anchor_ids[:] = None
    anchor_ids[:, 1] = ['early', 'early', 'early', 'later', 'later', 'last']
    tracks = native_material_contact_tracks(
        {'jointNames': ['left_ankle', 'left_foot']},
        np.tile([[0., 0., 0.], [0., 0., 1.]], (6, 1, 1)),
        np.tile([[False, True]], (6, 1)),
        {'left': np.tile([[1., 0., 0.]], (6, 1))},
        {'left': [dict(episode) for episode in episodes]},
        anchor_ids=anchor_ids, cyclic=False)
    assert [(episode['startFrame'], episode['endFrame'])
            for episode in tracks['left']['episodes']] == [(0, 2), (3, 4), (5, 5)]


def test_native_knee_ik_stays_continuous_through_near_zero_target_change():
    from exercise_motion_pkg.contact_interpolation import _solve_knee

    hip = np.array([[0., 0., 0.]])
    knee = np.array([[.5, np.sqrt(.75), 0.]])
    ankle = np.array([[1., 0., 0.]])
    deltas = np.array([-0.5e-9, 0., 0.5e-9, 1e-9, 1.5e-9, 2e-9])
    solved = np.asarray([
        _solve_knee(hip, knee, ankle, ankle + [[0., delta, 0.]], 1., 1., 'right')[0]
        for delta in deltas
    ])

    # Crossing the former 1e-9 no-op threshold must not jump back to the raw
    # knee pose when its source bend plane is well-defined.
    assert np.max(np.linalg.norm(np.diff(solved, axis=0), axis=1)) < 1e-9


def test_native_knee_ik_keeps_degenerate_pole_noop_and_fail_closed_move():
    from exercise_motion_pkg.contact_interpolation import _solve_knee

    hip = np.array([[0., 0., 0.]])
    knee = np.array([[.5, 0., 0.]])
    ankle = np.array([[1., 0., 0.]])
    np.testing.assert_array_equal(
        _solve_knee(hip, knee, ankle, ankle, .5, .5, 'right'), knee)
    with pytest.raises(ValueError, match='undefined source knee pole'):
        _solve_knee(
            hip, knee, ankle, ankle + [[0., 2e-9, 0.]], .5, .5, 'right')


def test_source_contact_tracks_do_not_bridge_distinct_or_unknown_anchors():
    from exercise_motion_pkg.contact_interpolation import _sample_leg_track, _validated_side_track

    track = {'active': [True] * 4, 'toes': [[0., 0., 0.]] * 4,
             'directions': [[0., 0., 1.]] * 4,
             'anchorIds': ['first', 'first', 'second', None]}
    _, _, weights = _sample_leg_track(
        _validated_side_track(track, 4, 'left'), np.array([0, 1, 2, 3]),
        np.array([1, 2, 3, 3]), np.full(4, .5), wrap=False, smooth_limiter=True)
    np.testing.assert_array_equal(weights, [1., 0., 0., 0.])
    track['anchorIds'] = ['first']
    with pytest.raises(ValueError, match='anchor identities'):
        _validated_side_track(track, 4, 'left')


def _two_bone_frame(toe, pitch, *, hip, thigh, shin, pole):
    toe = np.asarray(toe, dtype=float)
    direction = np.array([0., np.sin(pitch), np.cos(pitch)])
    ankle = toe - .2 * direction
    reach = ankle - hip
    distance = np.linalg.norm(reach)
    axis = reach / distance
    along = (thigh**2 - shin**2 + distance**2) / (2. * distance)
    bend = pole - axis * np.dot(pole, axis)
    knee = hip + axis * along + bend / np.linalg.norm(bend) * np.sqrt(thigh**2 - along**2)
    return knee, ankle, toe


def test_interpolated_contact_projects_sub_tolerance_reach_overflow_only():
    """Between-key contact targets may overshoot reach by less than the dense gate.

    Stored keys stay exact. The rigid foot rotates about the unchanged contact
    toe so the ankle reaches the sphere without moving the contact or shortening
    a bone; the existing playback/material gate then measures only the original
    interpolation residual. A larger overshoot still raises the typed error.
    """
    names = ['pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., .798, 0.])
    knee, ankle, toe = _two_bone_frame(
        [0., 0., .2], 0., hip=hip, thigh=.4, shin=.4, pole=np.array([1., 0., 0.]))
    keypoints = np.asarray(
        [[np.zeros(3), hip, knee, ankle, toe]] * 3, dtype=float)
    pinned = np.zeros((len(keypoints), len(names)), dtype=bool)
    pinned[:, names.index('left_foot')] = True
    tracks = build_contact_foot_tracks(
        type('RigNames', (), {'names': names})(), keypoints, pinned)
    rig = {
        'jointNames': names,
        'coordinates': np.zeros((len(keypoints), 3)),
        'offsets': np.array([[0., 0., 0.], [0., 0., 0.], [0., -.4, 0.],
                             [0., -.4, 0.], [0., 0., .2]]),
        'contactFootTracks': tracks,
    }
    hip_i, knee_i = names.index('left_hip'), names.index('left_knee')
    ankle_i, toe_i = names.index('left_ankle'), names.index('left_foot')

    target_hip_overflow = keypoints[:1].copy()
    target_hip_overflow[0, hip_i] += [0., .004, 0.]
    repaired = sample_contact_foot_tracks(rig, [.5], target_hip_overflow)
    assert np.linalg.norm(repaired[0, ankle_i] - target_hip_overflow[0, hip_i]) \
        == pytest.approx(.8, abs=1e-9)
    assert np.linalg.norm(repaired[0, toe_i] - repaired[0, ankle_i]) \
        == pytest.approx(.2, abs=1e-9)
    assert np.linalg.norm(repaired[0, toe_i] - keypoints[0, toe_i]) \
        == pytest.approx(0., abs=1e-9)
    assert np.linalg.norm(repaired[0, knee_i] - repaired[0, hip_i]) \
        == pytest.approx(.4, abs=1e-9)
    assert np.linalg.norm(repaired[0, ankle_i] - repaired[0, knee_i]) \
        == pytest.approx(.4, abs=1e-9)

    exact_key = sample_contact_foot_tracks(rig, [1.], keypoints[1:2])
    np.testing.assert_array_equal(exact_key, keypoints[1:2])

    excessive = keypoints[:1].copy()
    excessive[0, hip_i] += [0., .008, 0.]
    with pytest.raises(ContactFootIKUnreachable):
        sample_contact_foot_tracks(rig, [.5], excessive)


def test_pose_change_refreshes_track_geometry_without_changing_source_contact():
    from copy import deepcopy
    from exercise_motion_pkg.contact_interpolation import refresh_contact_foot_tracks

    rig = {'jointNames': ['left_hip', 'left_knee', 'left_ankle', 'left_foot']}
    points = np.array([[[0., 1., 0.], [0., .5, .2], [0., 0., 0.], [0., 0., .2]]] * 3)
    pins = np.zeros((3, 4), dtype=bool)
    pins[:, 3] = True
    identities = np.full((3, 4), None, dtype=object)
    identities[:, 3] = 'observed-anchor'
    tracks = build_contact_foot_tracks(rig, points, pins, anchor_ids=identities)
    original = deepcopy(tracks)
    points[:, 2, 1] = .01
    refreshed = refresh_contact_foot_tracks(rig, points, tracks)
    assert tracks == original
    assert refreshed['left']['active'] == original['left']['active']
    assert refreshed['left']['anchorIds'] == original['left']['anchorIds']
    np.testing.assert_allclose(refreshed['left']['toes'], points[:, 3])
    expected = points[:, 3] - points[:, 2]
    expected /= np.linalg.norm(expected, axis=1)[:, None]
    np.testing.assert_allclose(refreshed['left']['directions'], expected)


def test_contact_foot_tracks_hold_toe_preserve_pitch_and_leg_chain_with_c1_transitions():
    names = ['pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., 1.2, 0.])
    pole = np.array([1., 0., 0.])
    first = _two_bone_frame([0., 0., .2], 0., hip=hip, thigh=.65, shin=.65, pole=pole)
    toe1 = np.array([0., 0., .2])
    frame1 = _two_bone_frame(toe1, 0., hip=hip, thigh=.65, shin=.65, pole=pole)
    frame2 = _two_bone_frame(toe1, .25, hip=hip, thigh=.65, shin=.65, pole=pole)
    frame3 = _two_bone_frame([.1, 0., .2], .25, hip=hip, thigh=.65, shin=.65, pole=pole)
    keypoints = np.asarray([
        [np.zeros(3), hip, *first],
        [np.zeros(3), hip, *frame1],
        [np.zeros(3), hip, *frame2],
        [np.zeros(3), hip, *frame3],
    ], dtype=float)
    # Tuple expansion above is (pelvis, hip, knee, ankle, toe), matching `names`.
    pinned = np.zeros((len(keypoints), len(names)), dtype=bool)
    pinned[1:3, names.index('left_foot')] = True
    builder_rig = type('RigNames', (), {'names': names})()
    tracks = build_contact_foot_tracks(builder_rig, keypoints, pinned)
    ankle_only = np.zeros_like(pinned)
    ankle_only[1, names.index('left_ankle')] = True
    assert build_contact_foot_tracks(builder_rig, keypoints, ankle_only)['left']['active'][1] is False

    offsets = np.zeros((len(names), 3), dtype=float)
    offsets[names.index('left_knee')] = [0., -.65, 0.]
    offsets[names.index('left_ankle')] = [0., -.65, 0.]
    offsets[names.index('left_foot')] = [0., 0., .2]
    rig = {
        'jointNames': names,
        'coordinates': np.zeros((len(keypoints), 3)),
        'offsets': offsets,
        'interpolation': 'limited_quaternion_hermite_v2',
        'contactFootTracks': tracks,
    }

    def raw_samples(cursors):
        cursors = np.asarray(cursors, dtype=float)
        lower = np.floor(cursors).astype(int)
        upper = np.minimum(lower + 1, len(keypoints) - 1)
        alpha = cursors - lower
        raw = keypoints[lower] * (1. - alpha[:, None, None]) + keypoints[upper] * alpha[:, None, None]
        # Model the renderer's inter-key toe drift while retaining exact key poses.
        raw[:, names.index('left_foot'), 0] += .02 * np.sin(np.pi * cursors)
        return raw

    queries = np.array([.5, 1., 1.5, 2., 2.5])
    raw = raw_samples(queries)
    repaired = sample_contact_foot_tracks(rig, queries, raw)
    toe_index, ankle_index, knee_index, hip_index = [
        names.index(f'left_{part}') for part in ('foot', 'ankle', 'knee', 'hip')]

    # The source-confirmed anchor removes mid-interval renderer drift.
    assert raw[0, toe_index, 0] > .015
    assert abs(repaired[0, toe_index, 0]) < abs(raw[0, toe_index, 0])
    assert repaired[2, toe_index, 0] == pytest.approx(0., abs=1e-10)
    # Exact keyframes remain untouched, including the source's heel/pitch motion.
    np.testing.assert_array_equal(repaired[[1, 3]], raw[[1, 3]])
    foot_direction = repaired[2, toe_index] - repaired[2, ankle_index]
    assert foot_direction[1] > 0.
    assert np.linalg.norm(foot_direction) == pytest.approx(.2, abs=1e-10)
    assert not np.allclose(repaired[2, knee_index], raw[2, knee_index])
    assert np.linalg.norm(repaired[2, knee_index] - repaired[2, hip_index]) == pytest.approx(.65, abs=1e-8)
    assert np.linalg.norm(repaired[2, ankle_index] - repaired[2, knee_index]) == pytest.approx(.65, abs=1e-8)
    old_axis = raw[2, ankle_index] - raw[2, hip_index]
    old_pole = raw[2, knee_index] - raw[2, hip_index]
    old_pole -= old_axis * np.dot(old_pole, old_axis) / np.dot(old_axis, old_axis)
    new_axis = repaired[2, ankle_index] - repaired[2, hip_index]
    new_pole = repaired[2, knee_index] - repaired[2, hip_index]
    new_pole -= new_axis * np.dot(new_pole, new_axis) / np.dot(new_axis, new_axis)
    assert np.dot(old_pole, new_pole) > 0.

    # Activation and release blend with zero endpoint slope, preserving C1 toe motion.
    epsilon = 1e-4
    for boundary in (1., 2.):
        samples = sample_contact_foot_tracks(
            rig, [boundary - epsilon, boundary, boundary + epsilon],
            raw_samples([boundary - epsilon, boundary, boundary + epsilon]))
        for joint in (toe_index, ankle_index, knee_index):
            incoming = (samples[1, joint] - samples[0, joint]) / epsilon
            outgoing = (samples[2, joint] - samples[1, joint]) / epsilon
            np.testing.assert_allclose(incoming, outgoing, atol=1e-2, rtol=1e-2)

    legacy_points = raw_samples([.5])
    np.testing.assert_array_equal(
        sample_contact_foot_tracks({**rig, 'contactFootTracks': None}, [.5], legacy_points),
        legacy_points)


def test_contact_track_key_preservation_can_be_disabled_for_solver_samples():
    names = ['pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., 1.2, 0.])
    point = _two_bone_frame(
        [0., 0., .2], 0., hip=hip, thigh=.65, shin=.65, pole=np.array([1., 0., 0.]))
    keypoints = np.asarray([[np.zeros(3), hip, *point] for _ in range(3)])
    pinned = np.zeros((3, len(names)), dtype=bool)
    pinned[:, names.index('left_foot')] = True
    tracks = build_contact_foot_tracks(type('RigNames', (), {'names': names})(), keypoints, pinned)
    tracks['left']['directions'][1] = [0., np.sin(.35), np.cos(.35)]
    rig = {
        'jointNames': names,
        'coordinates': np.zeros((3, 3)),
        'offsets': np.array([[0., 0., 0.], [0., 0., 0.], [0., -.65, 0.],
                             [0., -.65, 0.], [0., 0., .2]]),
        'contactFootTracks': tracks,
    }
    exact = keypoints[1:2].copy()
    exact[0, names.index('pelvis')] += [0.002, 0., 0.]
    exact[0, names.index('left_hip')] += [0.002, 0., 0.]

    preserved = sample_contact_foot_tracks(rig, [1.], exact)
    fitted = sample_contact_foot_tracks(rig, [1.], exact, preserve_keys=False)

    np.testing.assert_array_equal(preserved, exact)
    fitted_direction = fitted[0, names.index('left_foot')] - fitted[0, names.index('left_ankle')]
    assert np.arctan2(fitted_direction[1], fitted_direction[2]) == pytest.approx(.35, abs=1e-8)
    np.testing.assert_array_equal(fitted[0, names.index('left_foot')], exact[0, names.index('left_foot')])


def test_wrapped_yaw_uses_continuous_branch_across_last_to_first_key():
    names = ['pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., 1.2, 0.])
    knee, ankle, toe = _two_bone_frame(
        [0., 0., .2], 0., hip=hip, thigh=.65, shin=.65, pole=np.array([1., 0., 0.]))
    point = np.asarray([np.zeros(3), hip, knee, ankle, toe])
    yaw = np.deg2rad([0., 90., 180., -90.])
    directions = np.column_stack([np.sin(yaw), np.zeros(4), np.cos(yaw)])
    offsets = np.zeros((len(names), 3), dtype=float)
    offsets[names.index('left_knee')] = [0., -.65, 0.]
    offsets[names.index('left_ankle')] = [0., -.65, 0.]
    offsets[names.index('left_foot')] = [0., 0., .2]
    rig = {
        'jointNames': names,
        'coordinates': np.zeros((4, 3)),
        'offsets': offsets,
        'interpolation': 'limited_quaternion_hermite_v2',
        'contactFootTracks': {
            'version': 1,
            'left': {'active': [True] * 4, 'toes': [toe.tolist()] * 4,
                     'directions': directions.tolist()},
        },
    }
    sampled = sample_contact_foot_tracks(rig, [3.75], point[None], wrap=True)[0]
    actual_direction = sampled[names.index('left_foot')] - sampled[names.index('left_ankle')]
    actual_yaw = np.arctan2(actual_direction[0], actual_direction[2])
    assert actual_yaw == pytest.approx(np.deg2rad(-22.5), abs=1e-6)


def test_native_legacy_projection_reaches_preserved_key_as_weight_vanishes():
    """Zero-weight legacy projection must be the stored key pose, not a rotated foot.

    The native material track may intentionally point the foot away from the raw
    bone direction. The off-key correction still has to meet the exact stored key
    continuously when its weight envelope reaches zero.
    """
    import json
    from pathlib import Path
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    from exercise_motion_pkg.rig_interpolation import frame_boundary_velocity_jump

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    geometry = fixture['reference']
    names = ['left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., 1., 0.])
    key_pose = np.asarray(_two_bone_frame(
        [0., 0., .2], .1, hip=hip, thigh=.65, shin=.65, pole=[1., 0., 0.]))
    points = np.concatenate((hip[None, :], key_pose))[None, :, :]
    ankle, foot = points[0, 2], points[0, 3]
    foot_scale = .2
    raw_direction = foot - ankle
    raw_direction /= np.linalg.norm(raw_direction)
    # Intended material contact orientation differs from the raw foot bone,
    # reproducing the captured repair candidate's divergent contact track.
    yaw = np.deg2rad(10.)
    track_direction = np.array([
        np.cos(yaw) * raw_direction[0] + np.sin(yaw) * raw_direction[2],
        raw_direction[1],
        -np.sin(yaw) * raw_direction[0] + np.cos(yaw) * raw_direction[2],
    ])
    track_direction /= np.linalg.norm(track_direction)
    side_axis = np.array([1., 0., 0.])
    side_axis -= track_direction * np.dot(side_axis, track_direction)
    side_axis /= np.linalg.norm(side_axis)

    triangles = shoe_triangles()
    triangle_index = 11
    barycentric = np.asarray([.2, .3, .5])
    reference_length = geometry['sides']['left']['ankleToFootJointLengthMeters']
    mesh = shoe_vertices(ankle, ankle + track_direction * foot_scale, side_axis,
                         None, foot_scale, native_geometry=geometry['sides']['left'])
    target = barycentric @ mesh[triangles[triangle_index]]
    forward, lateral, up, length = native_foot_bone_frame(
        ankle, ankle + track_direction * foot_scale, side_axis)
    delta = target - ankle
    local = np.array([delta @ forward, delta @ lateral, delta @ up])
    local *= reference_length / float(length[0])
    episode = {
        'startFrame': 0, 'endFrame': 2, 'anchorId': 'left-key-anchor',
        'regionRole': 'forefoot', 'mode': 'stationary',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': triangle_index, 'barycentric': barycentric.tolist(),
        'materialOffsetLocalMeters': local.tolist(),
        'referenceLengthMeters': reference_length,
        'targetWorld': target.tolist(), 'surfaceNormal': [0., 1., 0.],
        'planeOffsetMeters': float(target[1]),
    }
    tracks = {'version': 2, 'left': {
        'active': [True] * 3,
        'directions': [track_direction.tolist()] * 3,
        'sideAxes': [side_axis.tolist()] * 3,
        'anchorIds': ['left-key-anchor'] * 3,
        'episodes': [episode],
    }}
    offsets = np.zeros((len(names), 3))
    offsets[1], offsets[2] = key_pose[0] - hip, key_pose[1] - key_pose[0]
    offsets[names.index('left_foot')] = foot - ankle
    rig = {'jointNames': names, 'coordinates': np.zeros((3, 1)).tolist(),
           'offsets': offsets.tolist(), 'interpolation': 'limited_quaternion_hermite_v1',
           'contactFootTracks': tracks}

    def sample(cursors):
        cursors = np.asarray(cursors, dtype=float).reshape(-1)
        raw = np.repeat(points, len(cursors), axis=0)
        return sample_contact_foot_tracks(
            rig, cursors, raw, native_foot_geometry=geometry, foot_scale=foot_scale)

    # The exact keys remain the stored poses.
    np.testing.assert_array_equal(sample([0., 1., 2.]), np.repeat(points, 3, axis=0))
    # Off-key samples converge to those keys as the projection weight vanishes.
    assert frame_boundary_velocity_jump(sample, [1.], 30.) < 1e-3
    near = sample([1. - 1e-4, 1. + 1e-4])
    np.testing.assert_allclose(near, np.repeat(points, 2, axis=0), atol=1e-6)
    # Full-weight material contact still uses the intended track orientation
    # and preserves the fixed bone lengths.
    full = sample([.5])[0]
    direction = full[3] - full[2]
    np.testing.assert_allclose(direction / np.linalg.norm(direction),
                               track_direction, atol=1e-9)
    assert np.linalg.norm(direction) == pytest.approx(foot_scale, abs=1e-10)
    material = full[2] + (forward * local[0] + lateral * local[1] + up * local[2]) * (
        foot_scale / reference_length)
    np.testing.assert_allclose(material, target, atol=1e-9)
    assert np.arccos(np.clip(np.dot(track_direction, raw_direction), -1., 1.)) > .1


@pytest.mark.parametrize('mode,role', [('stationary', 'full_sole'),
                                       ('verticalOnly', 'forefoot')])
def test_native_material_track_preserves_pose_basis_and_constraints(mode, role):
    from copy import deepcopy
    import json
    from pathlib import Path
    from exercise_motion_pkg.contact_interpolation import _sample_track_directions
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    from exercise_motion_pkg.rig_interpolation import hermite_samples

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    native_geometry = fixture['reference']

    names = ['left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., 1.0, 0.])
    pitches = np.asarray([.1, .55, 1.45])
    frames = [_two_bone_frame([0., 0., .2], pitch, hip=hip,
                              thigh=.65, shin=.65, pole=[1., 0., 0.])
              for pitch in pitches]
    points = np.asarray([[hip, *frame] for frame in frames], dtype=float)
    foot_scale = .20
    directions = points[:, 3] - points[:, 2]
    directions /= np.linalg.norm(directions, axis=1)[:, None]
    twists = np.radians([0., 20., 35.])
    side_axes = np.column_stack((
        np.cos(twists), -np.sin(twists) * np.cos(pitches),
        np.sin(twists) * np.sin(pitches)))
    np.testing.assert_allclose(np.sum(directions * side_axes, axis=1), 0., atol=1e-12)
    triangle_index = 11
    barycentric = np.asarray([.2, .3, .5])
    triangle = shoe_triangles()[triangle_index]
    mesh = shoe_vertices(points[0, 2], points[0, 3], side_axes[0], None,
                         foot_scale, native_geometry=native_geometry['sides']['left'])
    target_point = barycentric @ mesh[triangle]
    forward, lateral, up, length = native_foot_bone_frame(
        points[0, 2], points[0, 3], side_axes[0])
    delta = target_point - points[0, 2]
    reference_length = native_geometry['sides']['left']['ankleToFootJointLengthMeters']
    local = np.asarray([np.dot(delta, forward), np.dot(delta, lateral), np.dot(delta, up)])
    local *= reference_length / float(length[0])
    normal = np.asarray([0., 1., 0.])
    # Keep the stored key valid but slightly inside the existing contact
    # tolerance, so between-key projection has a measurable endpoint delta.
    target_point = target_point + normal * .0005
    plane_offset = float(target_point @ normal)
    episode = {
        'startFrame': 0, 'endFrame': 2, 'anchorId': 'same-native-anchor',
        'regionRole': role, 'mode': mode,
        'primitiveId': 'wearShoe:left_ankle->left_foot', 'triangleIndex': triangle_index,
        'barycentric': barycentric.tolist(),
        'materialOffsetLocalMeters': local.tolist(), 'referenceLengthMeters': reference_length,
        'surfaceNormal': normal.tolist(), 'planeOffsetMeters': plane_offset,
    }
    if mode == 'stationary':
        episode['targetWorld'] = target_point.tolist()
    tracks = {'version': 2, 'left': {
        'active': [True] * 3, 'directions': directions.tolist(),
        'sideAxes': side_axes.tolist(), 'anchorIds': ['same-native-anchor'] * 3,
        'episodes': [episode],
    }}
    rig = {'jointNames': names, 'coordinates': np.zeros((3, 1)).tolist(),
           'offsets': [[0., 0., 0.], [.65, 0., 0.], [.65, 0., 0.], [.2, 0., 0.]],
           'interpolation': 'limited_quaternion_hermite_v1',
           'contactFootTracks': tracks}
    cursor = 1.5
    sampled_points, sampled_axes = sample_contact_foot_tracks(
        rig, [cursor], points[1:2], native_foot_geometry=native_geometry,
        foot_scale=foot_scale, return_side_axes=True)
    sampled = sampled_points[0]
    expected_direction = _sample_track_directions(
        directions, np.asarray([1]), np.asarray([2]), np.asarray([.5]),
        wrap=False, smooth_limiter=False)[0]
    np.testing.assert_allclose(
        (sampled[3] - sampled[2]) / np.linalg.norm(sampled[3] - sampled[2]),
        expected_direction, atol=1e-9)
    lateral_sample = hermite_samples(side_axes, np.asarray([1]), np.asarray([2]),
                                     np.asarray([.5]), wrap=False,
                                     smooth_limiter=False)[0]
    lateral_sample -= expected_direction * np.dot(lateral_sample, expected_direction)
    lateral_sample /= np.linalg.norm(lateral_sample)
    up_sample = np.cross(lateral_sample, expected_direction)
    offset = (expected_direction * local[0] + lateral_sample * local[1]
              + up_sample * local[2]) * (.2 / reference_length)
    material = sampled[2] + offset
    if mode == 'stationary':
        np.testing.assert_allclose(material, target_point, atol=1e-9)
    else:
        assert abs(float(material @ normal) - plane_offset) <= 1e-9
        assert np.linalg.norm((material - target_point)
                              - np.dot(material - target_point, normal) * normal) > 1e-5
    assert np.linalg.norm(sampled[2] - hip) <= 1.3

    from exercise_motion_pkg.rig_interpolation import frame_boundary_velocity_jump
    from exercise_motion_pkg.rig_playback import PLAYBACK_CONTACT_LIMIT_METERS

    boundary_rig = deepcopy(rig)
    direction = directions[0].copy()
    axis = side_axes[0].copy()
    boundary_track = boundary_rig['contactFootTracks']['left']
    boundary_track['directions'] = np.repeat(direction[None, :], 3, axis=0).tolist()
    boundary_track['sideAxes'] = np.repeat(axis[None, :], 3, axis=0).tolist()

    def sample_boundary(query):
        query = np.asarray(query, dtype=float).reshape(-1)
        raw = np.repeat(points[:1], len(query), axis=0)
        return sample_contact_foot_tracks(
            boundary_rig, query, raw, native_foot_geometry=native_geometry,
            foot_scale=foot_scale)

    exact_keys = sample_boundary([0., 1.])
    np.testing.assert_array_equal(exact_keys, np.repeat(points[:1], 2, axis=0))
    assert frame_boundary_velocity_jump(sample_boundary, [1.], 30.) < 1e-3

    query = np.asarray([0., .0001, .25, .5, .75, .9999, 1.])
    raw = np.repeat(points[:1], len(query), axis=0)
    boundary, boundary_axes = sample_contact_foot_tracks(
        boundary_rig, query, raw, native_foot_geometry=native_geometry,
        foot_scale=foot_scale, return_side_axes=True)
    boundary_shoes = shoe_vertices(
        boundary[:, 2], boundary[:, 3], boundary_axes['left'], None,
        foot_scale, native_geometry=native_geometry['sides']['left'])
    material_points = np.asarray([
        barycentric @ shoe[triangle] for shoe in boundary_shoes])
    if mode == 'stationary':
        errors = np.linalg.norm(material_points - target_point, axis=1)
    else:
        errors = np.abs(material_points @ normal - plane_offset)
    assert float(np.max(errors)) <= PLAYBACK_CONTACT_LIMIT_METERS

    invalid = deepcopy(rig)
    invalid['contactFootTracks']['left']['episodes'][0]['materialOffsetLocalMeters'][0] += .01
    with pytest.raises(ValueError, match='cache differs from its mesh binding'):
        sample_contact_foot_tracks(
            invalid, [cursor], points[1:2], native_foot_geometry=native_geometry,
            foot_scale=foot_scale)


@pytest.mark.parametrize('full_fk', [False, True])
def test_unilateral_native_contact_retraction_mirrors_chain_and_shoe_axis(tmp_path, full_fk):
    from scipy.spatial.transform import Rotation
    import json
    from copy import deepcopy
    from pathlib import Path

    from exercise_motion_pkg.foot_geometry import (
        foot_scale_from_pose, sample_material_foot_points, shoe_vertices,
    )
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import (
        native_foot_bone_frame, native_foot_marker_world,
    )
    from exercise_motion_pkg.rig_playback import (
        _native_sampling_rig, decode_rig, sample_rig,
    )

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    native_geometry = fixture['reference']
    names = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
             'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
    parent_names = [None, 'pelvis', 'pelvis', 'left_hip', 'right_hip',
                    'left_knee', 'right_knee', 'left_ankle', 'right_ankle']
    parents = [-1] + [names.index(parent) for parent in parent_names[1:]]
    offsets = np.asarray([
        [0., 0., 0.], [-.12, 1., 0.], [.12, 1., 0.],
        [-.1, -.408656, 0.], [.1, -.408656, 0.],
        [.1, -.4, 0.], [-.1, -.4, 0.], [0., 0., .2], [0., 0., .2],
    ])
    rig = {
        'jointNames': names, 'parents': parents, 'order': list(range(len(names))),
        'rotationJointNames': [], 'coordinates': np.zeros((3, 3)).tolist(),
        'offsets': offsets.tolist(), 'interpolation': 'limited_quaternion_hermite_v1',
    }
    points = decode_rig(rig, rig['coordinates'])
    scale = foot_scale_from_pose(points[0], names)
    triangles = shoe_triangles()
    triangle_index, bary = 11, np.asarray([.2, .3, .5])
    tracks = {'version': 2}

    def side_track(side, active):
        ankle, foot = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        axis = np.asarray([1., 0., 0.])
        mesh = shoe_vertices(points[0, ankle], points[0, foot], axis, None,
                             scale, native_geometry=native_geometry['sides'][side])
        target = bary @ mesh[triangles[triangle_index]]
        forward, lateral, up, length = native_foot_bone_frame(
            points[0, ankle], points[0, foot], axis)
        delta = target - points[0, ankle]
        reference = native_geometry['sides'][side]['ankleToFootJointLengthMeters']
        local = np.asarray([delta @ forward, delta @ lateral, delta @ up])
        local *= reference / float(length[0])
        episode = {
            'startFrame': 0, 'endFrame': 2, 'anchorId': f'{side}:anchor',
            'regionRole': 'forefoot', 'mode': 'verticalOnly',
            'primitiveId': f'wearShoe:{side}_ankle->{side}_foot',
            'triangleIndex': triangle_index, 'barycentric': bary.tolist(),
            'materialOffsetLocalMeters': local.tolist(),
            'referenceLengthMeters': reference,
            'surfaceNormal': [0., 1., 0.],
            'planeOffsetMeters': float(target[1] + .01),
        }
        return {
            'active': [active] * 3,
            'directions': [[0., 0., 1.]] * 3,
            'sideAxes': [axis.tolist()] * 3,
            'anchorIds': [f'{side}:anchor' if active else None] * 3,
            'episodes': [episode] if active else [],
        }

    tracks['right'] = side_track('right', True)
    tracks['left'] = side_track('left', False)
    rig['contactFootTracks'] = tracks
    frames = [{'joints': {name: points[index, joint].tolist()
                          for joint, name in enumerate(names)}}
              for index in range(3)]
    payload = {
        'jointNames': names, 'frames': frames, 'fixedRig': rig,
        'nativeFootGeometry': native_geometry,
        'canonicalExecution': {'legs': 'mirrored'}, 'fps': 30.,
    }

    if full_fk:
        rig['materialFrames'] = {'version': 1, 'referenceCoordinates': deepcopy(rig['coordinates']),
            'referenceBoneSides': {f'{side}_ankle->{side}_foot': [[1., 0., 0.]]*3
                                   for side in ('left', 'right')}}
    cursor = np.asarray([1.5])
    sampling_rig = _native_sampling_rig(payload)
    sampled, axes = sample_rig(sampling_rig, cursor, return_side_axes=True)
    sampled_default = sample_rig(sampling_rig, cursor)
    assert isinstance(sampled_default, np.ndarray)
    np.testing.assert_allclose(sampled_default, sampled, atol=1e-12)
    np.testing.assert_array_equal(rig['contactFootTracks']['left']['active'], [False] * 3)
    assert rig['contactFootTracks']['left']['anchorIds'] == [None] * 3
    key_samples = sample_rig(sampling_rig, np.arange(3, dtype=float))
    np.testing.assert_allclose(key_samples, points, atol=1e-12)

    # The right material constraint remains the physical driver, while the
    # unconstrained left chain and its model axis follow the same reflection.
    normal = np.asarray([1., 0., 0.])
    for part in ('knee', 'ankle', 'foot'):
        left_i, right_i = names.index(f'left_{part}'), names.index(f'right_{part}')
        right_parent = {'knee': 'right_hip', 'ankle': 'right_knee', 'foot': 'right_ankle'}[part]
        right_offset = sampled[0, right_i] - sampled[0, names.index(right_parent)]
        left_parent = {'knee': 'left_hip', 'ankle': 'left_knee', 'foot': 'left_ankle'}[part]
        left_offset = sampled[0, left_i] - sampled[0, names.index(left_parent)]
        reflected = right_offset - 2. * np.dot(right_offset, normal) * normal
        np.testing.assert_allclose(left_offset, reflected, atol=1e-9)
    expected_left_axis = axes['right'][0] - 2. * np.dot(axes['right'][0], normal) * normal
    expected_left_axis *= -1.
    expected_left_axis /= np.linalg.norm(expected_left_axis)
    np.testing.assert_allclose(axes['left'][0], expected_left_axis, atol=1e-9)

    # The production material shoe sampler uses that transported axis.
    shoe = sample_material_foot_points(payload, cursor)['left']
    np.testing.assert_allclose(shoe['sideAxis'], axes['left'], atol=1e-9)
    left_i, ankle_i = names.index('left_foot'), names.index('left_ankle')
    left_marker = native_foot_marker_world(
        sampled[:, ankle_i], sampled[:, left_i], shoe['sideAxis'],
        native_geometry['sides']['left'])
    np.testing.assert_allclose(shoe['heel'], left_marker[0], atol=1e-9)


    np.testing.assert_allclose(shoe['toe'], left_marker[1], atol=1e-9)

    # A preserved key can differ slightly from perfect bilateral reflection.
    # Both its rigid chain and serialized material frame must remain the limit.
    asymmetric = deepcopy(payload)
    asymmetric_offsets = np.asarray(asymmetric['fixedRig']['offsets'])
    turn = Rotation.from_rotvec([0., .015, 0.])
    for part in ('knee', 'ankle', 'foot'):
        index = names.index(f'left_{part}')
        asymmetric_offsets[index] = turn.apply(asymmetric_offsets[index])
    asymmetric['fixedRig']['offsets'] = asymmetric_offsets.tolist()
    original = decode_rig(asymmetric['fixedRig'], asymmetric['fixedRig']['coordinates'])
    original_axis = Rotation.from_rotvec([0., 0., .2]).apply([1., 0., 0.])
    for index, frame in enumerate(asymmetric['frames']):
        frame['joints'] = dict(zip(names, original[index].tolist()))
        frame['boneSides'] = {f'{side}_ankle->{side}_foot': original_axis.tolist()
                             for side in ('left', 'right')}
    if full_fk:
        asymmetric['fixedRig']['materialFrames']['referenceBoneSides'] = {
            f'{side}_ankle->{side}_foot': [original_axis.tolist()]*3 for side in ('left', 'right')}
    from exercise_motion_pkg.foot_geometry import _sample_material_foot_geometry
    asym_rig = _native_sampling_rig(asymmetric)
    previous = None
    for epsilon in (1e-3, 1e-4):
        queries = np.asarray([1. - epsilon, 1., 1. + epsilon])
        poses, sample_axes = sample_rig(asym_rig, queries, return_side_axes=True)
        np.testing.assert_allclose(poses[1], original[1], atol=1e-12)
        for joint, parent in enumerate(parents):
            if parent >= 0:
                np.testing.assert_allclose(np.linalg.norm(poses[:, joint] - poses[:, parent], axis=1),
                                           np.linalg.norm(asymmetric_offsets[joint]), atol=1e-12)
        material = _sample_material_foot_geometry(
            asymmetric, queries, poses, side_axes_override=sample_axes)
        errors = [np.linalg.norm(poses[[0, 2]] - poses[1], axis=-1).max()]
        for side in ('left', 'right'):
            ankle_index, foot_index = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
            mesh = shoe_vertices(poses[:, ankle_index], poses[:, foot_index], material[side]['lateral'],
                                 None, scale, native_geometry=native_geometry['sides'][side])
            errors.append(np.linalg.norm(mesh[[0, 2]] - mesh[1], axis=-1).max())
        errors = np.asarray(errors)
        if previous is not None:
            assert np.all(errors < previous * .02), (previous, errors)
        previous = errors

    partial_points, partial_axes = sample_rig(asym_rig, [1.25], return_side_axes=True)
    right_ankle, right_foot = names.index('right_ankle'), names.index('right_foot')
    partial_mesh = shoe_vertices(partial_points[:, right_ankle], partial_points[:, right_foot],
                                partial_axes['right'], None, scale,
                                native_geometry=native_geometry['sides']['right'])
    actual_material = bary @ partial_mesh[0, triangles[triangle_index]]
    raw_material = original[1, right_ankle] + actual_material - partial_points[0, right_ankle]
    expected_material = raw_material.copy()
    expected_material[1] += (16 * .25**2 * .75**2) * (
        tracks['right']['episodes'][0]['planeOffsetMeters'] - raw_material[1])
    np.testing.assert_allclose(actual_material, expected_material, atol=1e-10)

    # Exercise the generated browser kernel on the same asymmetric material frame.
    import shutil
    import subprocess
    from exercise_motion_pkg.preview import _build_html
    node = shutil.which('node')
    three = Path(__file__).resolve().parents[1] / 'build/exercise_motion/web-assets/three.module.0.169.0.js'
    if node and three.is_file():
        html = _build_html({'title': 'mirror continuity', 'frames': [], 'jointNames': names})
        kernel = (
            html[html.index('    function wearValidateNativeFootGeometry('):html.index('    let activeNativeFootGeometry =')]
            + 'let activeNativeFootGeometry = wearValidateNativeFootGeometry(input.nativeFootGeometry);\n'
            + html[html.index('    let wearStableBodyProportions = null;'):html.index('    const perspectiveCamera = new THREE.PerspectiveCamera(')]
            + html[html.index('    function limitedRigTangent('):html.index('    function getInterpolatedFrame()')]
            + html[html.index('    function interpolateShoeOrientation('):html.index('    function interpolateFrameSourceMapping(')])
        (tmp_path / 'kernel.js').write_text(kernel, encoding='utf-8')
        queries = [0., .0001, .9999, 1., 1.0001, 1.25, 1.5]
        browser_input = {**asymmetric, 'queries': queries}
        browser_input['fixedRig'] = {**asymmetric['fixedRig'],
                                    '_canonicalExecutionForSampling': {'legs': 'mirrored'}}
        (tmp_path / 'input.json').write_text(json.dumps(browser_input), encoding='utf-8')
        (tmp_path / 'sample.mjs').write_text('''
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,' + fs.readFileSync(process.argv[2]).toString('base64'));
const input = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const playbackState = {loopable:false, frames:input.frames};
const sample = new Function('THREE', 'playbackState', 'input', fs.readFileSync(process.argv[4], 'utf8')
  + ';return interpolateFixedRig;')(THREE, playbackState, input);
console.log(JSON.stringify(input.queries.map(q => {
  const first = Math.floor(q), last = Math.min(first + 1, input.frames.length - 1);
  const pose = sample(input.fixedRig, first, last, q - first);
  return {joints:pose, axes:pose.contactSideAxes};
})));
''', encoding='utf-8')
        browser = json.loads(subprocess.check_output(
            [node, str(tmp_path / 'sample.mjs'), str(three), str(tmp_path / 'input.json'),
             str(tmp_path / 'kernel.js')], text=True, timeout=30))
        expected_points, expected_axes = sample_rig(asym_rig, queries, return_side_axes=True)
        actual_points = np.asarray([[row['joints'][name] for name in names] for row in browser])
        np.testing.assert_allclose(actual_points, expected_points, atol=1e-9)
        for index, query in enumerate(queries):
            if full_fk or query != int(query):
                np.testing.assert_allclose(browser[index]['axes']['left_ankle->left_foot'],
                                           expected_axes['left'][index], atol=1e-9)
                np.testing.assert_allclose(browser[index]['axes']['right_ankle->right_foot'],
                                           expected_axes['right'][index], atol=1e-9)

    for protected_part in ('knee', 'ankle', 'foot'):
        protected_payload = deepcopy(asymmetric)
        protected_payload['fixedRig']['supportJointTracks'] = {
            'version': 1, 'source': 'validated_stationary_body_support',
            'joints': {f'left_{protected_part}': {'episodeIds': ['support'] * 3}}}
        protected_pose = sample_rig(_native_sampling_rig(protected_payload), [.5])
        unchanged = (['left_knee'] if protected_part == 'knee' else
                     ['left_ankle', 'left_foot'] if protected_part == 'ankle' else
                     ['left_foot'])
        for joint in unchanged:
            np.testing.assert_allclose(protected_pose[0, names.index(joint)],
                                       original[0, names.index(joint)], atol=1e-12)
    right_ankle, right_foot = names.index('right_ankle'), names.index('right_foot')
    right_mesh = shoe_vertices(
        sampled[:, right_ankle], sampled[:, right_foot], axes['right'], None, scale,
        native_geometry=native_geometry['sides']['right'])
    right_contact = bary @ right_mesh[:, triangles[triangle_index]]
    assert float(right_contact[0, 1]) == pytest.approx(
        tracks['right']['episodes'][0]['planeOffsetMeters'], abs=1e-8)

    # Both-active symmetric support leaves both independently solved targets intact.
    both = deepcopy(payload)
    both['fixedRig']['contactFootTracks']['left'] = side_track('left', True)
    both_points, both_axes = sample_rig(
        _native_sampling_rig(both), cursor, return_side_axes=True)
    for part in ('knee', 'ankle', 'foot'):
        li, ri = names.index(f'left_{part}'), names.index(f'right_{part}')
        np.testing.assert_allclose(both_points[0, li, 1:], both_points[0, ri, 1:], atol=1e-8)
    assert np.isfinite(both_axes['left']).all() and np.isfinite(both_axes['right']).all()


@pytest.mark.parametrize('explicit_ankle', [False, True])
def test_native_material_owner_suppresses_only_implicit_full_sole_ankle_pin(explicit_ankle):
    from exercise_motion_pkg.contact_interpolation import suppress_native_foot_pins
    from exercise_motion_pkg.sequence_stabilization import contact_mask

    names = ['left_ankle', 'left_foot']
    foot_contact = {'jointName': 'left_foot', 'contactState': 'full_sole',
                    'contactMotion': 'stationary', 'verticalOnly': False,
                    '_fitFrameBounds': [1, 3], '_fitFrameCount': 5}
    contacts = [foot_contact]
    if explicit_ankle:
        # A genuinely observed world ankle anchor: reviewed foot-patch support
        # on the ground plane, not a reconstructed source-pose position.
        contacts.append({'jointName': 'left_ankle', 'contactState': 'full_sole',
                         'contactMotion': 'stationary', 'verticalOnly': False,
                         'supportKind': 'observed_foot_patch',
                         'surfaceKind': 'ground',
                         'source': 'observed_foot_ground_anchor',
                         '_fitFrameBounds': [1, 3], '_fitFrameCount': 5})
    evidence = {'contacts': contacts}
    pinned = contact_mask({}, names, 5, support_evidence=evidence)
    track = {'version': 2, 'left': {
        'active': [False, True, True, True, False],
        'directions': [[0., 0., 1.]] * 5,
        'sideAxes': [[-1., 0., 0.]] * 5,
        'anchorIds': [None, 'left:sole:0', 'left:sole:0', 'left:sole:0', None],
        'episodes': [{
            'startFrame': 1, 'endFrame': 3, 'anchorId': 'left:sole:0',
            'regionRole': 'full_sole', 'mode': 'stationary',
            'primitiveId': 'wearShoe:left_ankle->left_foot',
            'triangleIndex': 12, 'barycentric': [.25, .5, .25],
            'materialOffsetLocalMeters': [.1, .01, 0.],
            'referenceLengthMeters': .2, 'targetWorld': [0., 0., 0.],
            'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
        }],
    }}

    result = suppress_native_foot_pins(
        pinned, names, track, support_evidence=evidence)
    np.testing.assert_array_equal(result[:, names.index('left_foot')], np.zeros(5, dtype=bool))
    np.testing.assert_array_equal(
        result[:, names.index('left_ankle')],
        [False, explicit_ankle, explicit_ankle, explicit_ankle, False])


    evidence['bodySupport'] = {
        'required': True, 'status': 'confirmed', 'source': 'observed_full_cycle_ground_sole_contacts',
        'stationaryJoints': ['left_ankle', 'left_foot'],
        'coplanarGroups': [{'joints': ['left_foot'], 'planeOffsetMeters': 0.}],
        'soleContacts': [{'joints': ['left_knee', 'left_ankle', 'left_foot']}],
    }
    generated = suppress_native_foot_pins(pinned, names, track, support_evidence=evidence)
    np.testing.assert_array_equal(generated, result)
    contacts.append({'jointName': 'left_ankle', 'supportKind': 'observed_stationary_ankle_restraint'})
    restrained = suppress_native_foot_pins(pinned, names, track, support_evidence=evidence)
    np.testing.assert_array_equal(restrained[:, 0], pinned[:, 0])


def test_bare_untyped_full_sole_ankle_pin_is_not_an_observed_world_anchor():
    """An untagged ankle row is presence/stationarity only, never a world pin."""
    from exercise_motion_pkg.contact_interpolation import suppress_native_foot_pins
    from exercise_motion_pkg.sequence_stabilization import contact_mask

    names = ['left_ankle', 'left_foot']
    evidence = {'contacts': [
        {'jointName': 'left_foot', 'contactState': 'full_sole',
         'contactMotion': 'stationary', 'verticalOnly': False,
         '_fitFrameBounds': [1, 3], '_fitFrameCount': 5},
        # No supportKind/surfaceKind/source: the producer did not resolve this
        # ankle to a validated observed support anchor.
        {'jointName': 'left_ankle', 'contactState': 'full_sole',
         'contactMotion': 'stationary', 'verticalOnly': False,
         '_fitFrameBounds': [1, 3], '_fitFrameCount': 5},
    ]}
    pinned = contact_mask({}, names, 5, support_evidence=evidence)
    assert pinned[1:4, names.index('left_ankle')].all()
    track = {'version': 2, 'left': {
        'active': [False, True, True, True, False],
        'directions': [[0., 0., 1.]] * 5,
        'sideAxes': [[-1., 0., 0.]] * 5,
        'anchorIds': [None, 'left:sole:0', 'left:sole:0', 'left:sole:0', None],
        'episodes': [{
            'startFrame': 1, 'endFrame': 3, 'anchorId': 'left:sole:0',
            'regionRole': 'full_sole', 'mode': 'stationary',
            'primitiveId': 'wearShoe:left_ankle->left_foot',
            'triangleIndex': 12, 'barycentric': [.25, .5, .25],
            'materialOffsetLocalMeters': [.1, .01, 0.],
            'referenceLengthMeters': .2, 'targetWorld': [0., 0., 0.],
            'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
        }],
    }}
    result = suppress_native_foot_pins(pinned, names, track, support_evidence=evidence)
    np.testing.assert_array_equal(result[:, names.index('left_foot')], np.zeros(5, dtype=bool))
    np.testing.assert_array_equal(result[:, names.index('left_ankle')], np.zeros(5, dtype=bool))

def test_native_contact_binding_pre_rig_uses_joint_name_context():
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks

    geometry = _native_contact_geometry_v2()
    names = ['left_hip', 'right_hip', 'left_ankle', 'left_foot']
    points = np.asarray([
        [[-.1, 1., 0.], [.1, 1., 0.], [0., .1, 0.],
         [0., .1, .13402119093912526]],
    ] * 2)
    pinned = np.zeros((2, len(names)), dtype=bool)
    pinned[:, names.index('left_foot')] = True
    side_axes = {'left': np.asarray([[1., 0., 0.]] * 2)}
    evidence = {'contacts': [{
        'jointName': 'left_foot', 'contactState': 'full_sole',
        'contactMotion': 'stationary', 'verticalOnly': False,
        'surfaceKind': 'ground', '_fitFrameBounds': [0, 1], '_fitFrameCount': 2,
    }]}
    tracks, owned = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, side_axes, evidence,
        geometry, floor=0.)
    assert tracks['version'] == 2
    np.testing.assert_array_equal(owned[:, names.index('left_foot')], [True, True])


def test_native_contact_reselection_refuses_a_different_material_patch():
    """Reselection may only re-express the *same* physical shoe point.

    The corrected orientation in this fixture makes a neighbouring triangle the
    best support-facing candidate, but its point is centimetres from the
    episode's bound material point. Adopting it while keeping the immutable
    ``targetWorld`` would pin a different patch to the old world location, so the
    rebind must be refused and the episode identity/target left untouched.
    """
    from exercise_motion_pkg.body_surface_geometry import (
        native_shoe_region_candidates, select_native_shoe_material_point,
    )
    from exercise_motion_pkg.contact_interpolation import (
        reselect_native_material_episode_at_pose,
    )
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles

    geometry = _native_contact_geometry_v2()
    names = ['right_ankle', 'right_foot']
    pose = np.asarray([
        [-0.4323607135131624, -0.3668031489591078, 0.20551202042933472],
        [-0.5345013875674767, -0.4492445884914334, 0.17432655870431743],
    ])
    side_axis = np.asarray([-0.6116300263779256, 0.7872881914925897,
                            -0.0780129115548511])
    foot_scale = .17835098143407824
    frame = 67
    active = [True] * (frame + 1)
    direction = pose[1] - pose[0]
    direction /= np.linalg.norm(direction)
    episode = {
        'startFrame': 0, 'endFrame': frame, 'anchorId': 'right-foot-stationary-0',
        'regionRole': 'forefoot', 'mode': 'stationary',
        'primitiveId': 'wearShoe:right_ankle->right_foot',
        'triangleIndex': 26, 'barycentric': [0., 0., 1.],
        'materialOffsetLocalMeters': [.1813713, -.0012584, .0090296],
        'referenceLengthMeters': geometry['sides']['right']['ankleToFootJointLengthMeters'],
        'targetWorld': [-0.5686098393361795, -0.49793051381351106,
                        0.17250596628982107],
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': -0.49793051381351106,
    }
    tracks = {'version': 2, 'right': {
        'active': active,
        'directions': [direction.tolist()] * len(active),
        'sideAxes': [side_axis.tolist()] * len(active),
        'anchorIds': ['right-foot-stationary-0'] * len(active),
        'episodes': [episode],
    }}
    original_episode = {key: (list(value) if isinstance(value, list) else value)
                        for key, value in episode.items()}

    # The corrected pose would select a different triangle whose point is a
    # genuinely different patch, not a transported form of the bound point.
    mesh = shoe_vertices(pose[0], pose[1], side_axis, None, foot_scale,
                         native_geometry=geometry['sides']['right'])
    triangles = shoe_triangles()
    eligible = native_shoe_region_candidates(
        mesh[None], triangles, pose[0][None], pose[1][None], side_axis[None],
        [0], 'forefoot')
    candidate = select_native_shoe_material_point(
        mesh[None], triangles, eligible, [0], np.array([0., 1., 0.]),
        -0.49793051381351106)
    candidate_point = (np.asarray(candidate['barycentric'])
                       @ mesh[triangles[candidate['triangleIndex']]])
    bound_point = np.asarray([0., 0., 1.]) @ mesh[triangles[26]]
    assert np.linalg.norm(candidate_point - bound_point) > 1e-3

    rebound, changed = reselect_native_material_episode_at_pose(
        tracks, 'right', names, pose, side_axis, geometry, foot_scale, frame)
    assert changed is False
    assert rebound is tracks
    updated = rebound['right']['episodes'][0]
    assert updated == original_episode


def test_native_material_target_transport_preserves_identity_and_plane():
    """A rigid pose translation moves the target tangentially, not its plane."""
    from exercise_motion_pkg.contact_interpolation import (
        transport_native_material_world_fields,
    )

    normal = np.array([0., 1., 0.])
    plane = -0.5
    episode = {
        'startFrame': 1, 'endFrame': 1, 'anchorId': 'left-foot-stationary-1',
        'regionRole': 'full_sole', 'mode': 'stationary',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': 24, 'barycentric': [0., 0., 1.],
        'materialOffsetLocalMeters': [.18, -.001, .009],
        'referenceLengthMeters': .13,
        'surfaceNormal': normal.tolist(), 'planeOffsetMeters': plane,
        'targetWorld': [.1, plane, .2],
    }
    height_only = {
        'startFrame': 2, 'endFrame': 2, 'anchorId': 'left-foot-height-2',
        'regionRole': 'forefoot', 'mode': 'verticalOnly',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': 11, 'barycentric': [.2, .3, .5],
        'materialOffsetLocalMeters': [.05, .02, -.01],
        'referenceLengthMeters': .13,
        'surfaceNormal': normal.tolist(), 'planeOffsetMeters': plane,
    }
    tracks = {'version': 2, 'left': {
        'active': [True, True, True],
        'directions': [[0., 0., 1.]] * 3,
        'sideAxes': [[1., 0., 0.]] * 3,
        'anchorIds': ['left-foot-stationary-1', 'left-foot-stationary-1',
                      'left-foot-height-2'],
        'episodes': [episode, height_only],
    }}
    translation = np.asarray([[9., 9., 9.], [.02, .004, -.2], [9., 9., 9.]])

    transported = transport_native_material_world_fields(tracks, translation)

    assert transported is tracks
    moved = transported['left']['episodes'][0]
    # Tangential component applied, normal coordinate left on the observed plane.
    np.testing.assert_allclose(moved['targetWorld'], [.12, plane, 0.], atol=1e-12)
    assert abs(float(np.asarray(moved['targetWorld']) @ normal) - plane) < 1e-12
    assert moved['triangleIndex'] == episode['triangleIndex']
    assert moved['barycentric'] == episode['barycentric']
    assert moved['materialOffsetLocalMeters'] == episode['materialOffsetLocalMeters']
    assert moved['referenceLengthMeters'] == episode['referenceLengthMeters']
    assert transported['left']['episodes'][1] == height_only


def test_fractional_unilateral_contact_uses_full_coupling_only_when_authorized():
    import json
    from pathlib import Path

    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    from exercise_motion_pkg.rig_playback import (
        _native_sampling_rig, decode_rig, sample_rig, sample_rig_coordinates,
    )

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    native_geometry = fixture['reference']
    names = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
             'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
    parent_names = [None, 'pelvis', 'pelvis', 'left_hip', 'right_hip',
                    'left_knee', 'right_knee', 'left_ankle', 'right_ankle']
    parents = [-1] + [names.index(parent) for parent in parent_names[1:]]
    offsets = np.asarray([
        [0., 0., 0.], [-.12, 1., 0.], [.12, 1., 0.],
        [-.1, -.408656, 0.], [.1, -.408656, 0.],
        [.1, -.4, 0.], [-.1, -.4, 0.], [0., 0., .2], [0., 0., .2],
    ])
    triangles, triangle_index, bary = shoe_triangles(), 11, np.asarray([.2, .3, .5])

    def make_payload(legs='mirrored'):
        rig = {
            'jointNames': names, 'parents': parents,
            'order': list(range(len(names))), 'rotationJointNames': [],
            'coordinates': np.zeros((3, 3)).tolist(), 'offsets': offsets.tolist(),
            'interpolation': 'limited_quaternion_hermite_v1',
        }
        points = decode_rig(rig, rig['coordinates'])
        scale = foot_scale_from_pose(points[0], names)

        def side_track(side, active):
            ankle, foot = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
            axis = np.asarray([1., 0., 0.])
            mesh = shoe_vertices(points[0, ankle], points[0, foot], axis, None,
                                 scale, native_geometry=native_geometry['sides'][side])
            target = bary @ mesh[triangles[triangle_index]]
            forward, lateral, up, length = native_foot_bone_frame(
                points[0, ankle], points[0, foot], axis)
            reference = native_geometry['sides'][side]['ankleToFootJointLengthMeters']
            delta = target - points[0, ankle]
            local = np.asarray([delta @ forward, delta @ lateral, delta @ up])
            local *= reference / float(length[0])
            episode = {
                'startFrame': 0, 'endFrame': 0, 'anchorId': f'{side}:anchor',
                'regionRole': 'forefoot', 'mode': 'verticalOnly',
                'primitiveId': f'wearShoe:{side}_ankle->{side}_foot',
                'triangleIndex': triangle_index, 'barycentric': bary.tolist(),
                'materialOffsetLocalMeters': local.tolist(),
                'referenceLengthMeters': reference,
                'surfaceNormal': [0., 1., 0.],
                'planeOffsetMeters': float(target[1] + .01),
            }
            return {
                'active': [active, False, False],
                'directions': [[0., 0., 1.]] * 3,
                'sideAxes': [axis.tolist()] * 3,
                'anchorIds': [f'{side}:anchor' if active else None] * 3,
                'episodes': [episode] if active else [],
            }

        rig['contactFootTracks'] = {
            'version': 2, 'left': side_track('left', False),
            'right': side_track('right', True)}
        frames = [{'joints': dict(zip(names, points[index].tolist()))}
                  for index in range(3)]
        return {
            'jointNames': names, 'frames': frames, 'fixedRig': rig,
            'nativeFootGeometry': native_geometry,
            'canonicalExecution': {'legs': legs}, 'fps': 30.,
        }

    def raw_points(data, cursor):
        rig = dict(data['fixedRig'])
        rig.pop('contactFootTracks')
        return decode_rig(rig, sample_rig_coordinates(rig, [cursor]))

    cursor = .5
    mirrored = make_payload()
    raw = raw_points(mirrored, cursor)
    sampled = sample_rig(_native_sampling_rig(mirrored), [cursor])
    normal = sampled[0, names.index('right_hip')] - sampled[0, names.index('left_hip')]
    normal /= np.linalg.norm(normal)
    for part, parent in (('knee', 'hip'), ('ankle', 'knee'), ('foot', 'ankle')):
        left = sampled[0, names.index(f'left_{part}')] - sampled[0, names.index(f'left_{parent}')]
        right = sampled[0, names.index(f'right_{part}')] - sampled[0, names.index(f'right_{parent}')]
        np.testing.assert_allclose(left, right - 2. * np.dot(right, normal) * normal, atol=1e-9)
    assert np.linalg.norm(sampled[0, names.index('right_ankle')]
                          - raw[0, names.index('right_ankle')]) > 1e-6

    left_chain = [names.index(f'left_{part}') for part in ('knee', 'ankle', 'foot')]
    unconstrained = make_payload(legs='unconstrained')
    uncoupled = sample_rig(_native_sampling_rig(unconstrained), [cursor])
    np.testing.assert_array_equal(uncoupled[0, left_chain], raw[0, left_chain])


def test_mirrored_coupling_spans_contact_episode_transition_intervals():
    """A symmetry pair stays coupled between keys owned by different contacts.

    The driver's contact projection fades to zero across a transition interval,
    but the stored keys are still an (approximately) exact mirror. Skipping the
    coupling there leaves the opposite side on its own asymmetric path for one
    interval, which is a frame-boundary velocity discontinuity.
    """
    import json
    from pathlib import Path

    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    from exercise_motion_pkg.rig_playback import (
        _native_sampling_rig, decode_rig, sample_rig, sample_rig_coordinates,
    )

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    native_geometry = fixture['reference']
    names = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
             'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
    parents = [-1] + [names.index(parent) for parent in (
        'pelvis', 'pelvis', 'left_hip', 'right_hip',
        'left_knee', 'right_knee', 'left_ankle', 'right_ankle')]
    offsets = np.asarray([
        [0., 0., 0.], [-.12, 1., 0.], [.12, 1., 0.],
        [-.1, -.408656, 0.], [.1, -.408656, 0.],
        [.1, -.4, 0.], [-.1, -.4, 0.], [0., 0., .2], [0., 0., .2],
    ])
    triangles, triangle_index, bary = shoe_triangles(), 11, np.asarray([.2, .3, .5])
    count = 3
    # A small constant left-hip roll keeps the source pair inside the mirror
    # tolerance while giving the raw bilateral legs a measurable asymmetry.
    left_hip_roll = np.array([4e-4, 0., 0.])
    coordinates = np.zeros((count, 6))
    coordinates[:, 3:] = left_hip_roll
    rig = {
        'jointNames': names, 'parents': parents,
        'order': list(range(len(names))), 'rotationJointNames': ['left_hip'],
        'coordinates': coordinates.tolist(), 'offsets': offsets.tolist(),
        'interpolation': 'limited_quaternion_hermite_v1',
    }
    points = decode_rig(rig, rig['coordinates'])
    scale = foot_scale_from_pose(points[0], names)

    def episode(start, end, anchor):
        ankle, foot = names.index('right_ankle'), names.index('right_foot')
        axis = np.asarray([1., 0., 0.])
        mesh = shoe_vertices(points[0, ankle], points[0, foot], axis, None,
                             scale, native_geometry=native_geometry['sides']['right'])
        target = bary @ mesh[triangles[triangle_index]]
        forward, lateral, up, length = native_foot_bone_frame(
            points[0, ankle], points[0, foot], axis)
        reference = native_geometry['sides']['right']['ankleToFootJointLengthMeters']
        delta = target - points[0, ankle]
        local = np.asarray([delta @ forward, delta @ lateral, delta @ up])
        local *= reference / float(length[0])
        return {
            'startFrame': start, 'endFrame': end, 'anchorId': anchor,
            'regionRole': 'forefoot', 'mode': 'stationary',
            'primitiveId': 'wearShoe:right_ankle->right_foot',
            'triangleIndex': triangle_index, 'barycentric': bary.tolist(),
            'materialOffsetLocalMeters': local.tolist(),
            'referenceLengthMeters': reference,
            'targetWorld': target.tolist(),
            'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': float(target[1]),
        }

    anchors = ['first', 'first', 'second']
    inactive = {
        'active': [False] * count, 'directions': [[0., 0., 1.]] * count,
        'sideAxes': [[1., 0., 0.]] * count, 'anchorIds': [None] * count,
        'episodes': [],
    }
    rig['contactFootTracks'] = {
        'version': 2, 'left': inactive,
        'right': {
            'active': [True] * count, 'directions': [[0., 0., 1.]] * count,
            'sideAxes': [[1., 0., 0.]] * count, 'anchorIds': anchors,
            'episodes': [episode(0, 1, 'first'), episode(2, 2, 'second')],
        },
    }
    payload = {
        'jointNames': names,
        'frames': [{'joints': dict(zip(names, points[index].tolist()))}
                   for index in range(count)],
        'fixedRig': rig, 'nativeFootGeometry': native_geometry,
        'canonicalExecution': {'legs': 'mirrored'}, 'fps': 30.,
    }
    cursor = 1.5
    raw = decode_rig(rig, sample_rig_coordinates(rig, [cursor]))
    sampled = sample_rig(_native_sampling_rig(payload), [cursor])
    # The transition interval carries no contact projection on the driver, so
    # its position is still the raw interpolated pose.
    np.testing.assert_allclose(
        sampled[0, names.index('right_ankle')],
        raw[0, names.index('right_ankle')], atol=1e-9)
    normal = (sampled[0, names.index('right_hip')]
              - sampled[0, names.index('left_hip')])
    normal /= np.linalg.norm(normal)
    for part, parent in (('knee', 'hip'), ('ankle', 'knee'), ('foot', 'ankle')):
        left = (sampled[0, names.index(f'left_{part}')]
                - sampled[0, names.index(f'left_{parent}')])
        right = (sampled[0, names.index(f'right_{part}')]
                 - sampled[0, names.index(f'right_{parent}')])
        np.testing.assert_allclose(
            left, right - 2. * np.dot(right, normal) * normal, atol=1e-9)
    raw_left = (raw[0, names.index('left_foot')]
                - raw[0, names.index('left_ankle')])
    raw_right = (raw[0, names.index('right_foot')]
                 - raw[0, names.index('right_ankle')])
    assert np.linalg.norm(
        raw_left - (raw_right - 2. * np.dot(raw_right, normal) * normal)) > 1e-5


def _mirrored_transition_payload(*, varying_side_axes, left_hip_roll=4e-4):
    """Two-contact right-driver clip with an inactive left track and no materialFrames."""
    import json
    from pathlib import Path

    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    from exercise_motion_pkg.rig_playback import decode_rig

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    native_geometry = fixture['reference']
    names = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
             'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
    parents = [-1] + [names.index(parent) for parent in (
        'pelvis', 'pelvis', 'left_hip', 'right_hip',
        'left_knee', 'right_knee', 'left_ankle', 'right_ankle')]
    offsets = np.asarray([
        [0., 0., 0.], [-.12, 1., 0.], [.12, 1., 0.],
        [-.1, -.408656, 0.], [.1, -.408656, 0.],
        [.1, -.4, 0.], [-.1, -.4, 0.], [0., 0., .2], [0., 0., .2],
    ])
    triangles, triangle_index, bary = shoe_triangles(), 11, np.asarray([.2, .3, .5])
    count = 3
    coordinates = np.zeros((count, 6))
    coordinates[:, 3:] = np.array([left_hip_roll, 0., 0.])
    rig = {
        'jointNames': names, 'parents': parents,
        'order': list(range(len(names))), 'rotationJointNames': ['left_hip'],
        'coordinates': coordinates.tolist(), 'offsets': offsets.tolist(),
        'interpolation': 'limited_quaternion_hermite_v1',
    }
    points = decode_rig(rig, rig['coordinates'])
    scale = foot_scale_from_pose(points[0], names)

    def episode(start, end, anchor):
        ankle, foot = names.index('right_ankle'), names.index('right_foot')
        axis = np.asarray([1., 0., 0.])
        mesh = shoe_vertices(points[0, ankle], points[0, foot], axis, None,
                             scale, native_geometry=native_geometry['sides']['right'])
        target = bary @ mesh[triangles[triangle_index]]
        forward, lateral, up, length = native_foot_bone_frame(
            points[0, ankle], points[0, foot], axis)
        reference = native_geometry['sides']['right']['ankleToFootJointLengthMeters']
        delta = target - points[0, ankle]
        local = np.asarray([delta @ forward, delta @ lateral, delta @ up])
        local *= reference / float(length[0])
        return {
            'startFrame': start, 'endFrame': end, 'anchorId': anchor,
            'regionRole': 'forefoot', 'mode': 'stationary',
            'primitiveId': 'wearShoe:right_ankle->right_foot',
            'triangleIndex': triangle_index, 'barycentric': bary.tolist(),
            'materialOffsetLocalMeters': local.tolist(),
            'referenceLengthMeters': reference,
            'targetWorld': target.tolist(),
            'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': float(target[1]),
        }

    side_axes = ([[1., 0., 0.], [np.cos(.4), np.sin(.4), 0.],
                  [np.cos(.8), np.sin(.8), 0.]] if varying_side_axes
                 else [[1., 0., 0.]] * count)
    rig['contactFootTracks'] = {
        'version': 2,
        'left': {
            'active': [False] * count, 'directions': [[0., 0., 1.]] * count,
            'sideAxes': [[1., 0., 0.]] * count, 'anchorIds': [None] * count,
            'episodes': [],
        },
        'right': {
            'active': [True] * count, 'directions': [[0., 0., 1.]] * count,
            'sideAxes': side_axes,
            'anchorIds': ['first', 'first', 'second'],
            'episodes': [episode(0, 1, 'first'), episode(2, 2, 'second')],
        },
    }
    return {
        'jointNames': names,
        'frames': [{'joints': dict(zip(names, points[index].tolist()))}
                   for index in range(count)],
        'fixedRig': rig, 'nativeFootGeometry': native_geometry,
        'canonicalExecution': {'legs': 'mirrored'}, 'fps': 30.,
    }


def _sample_browser_contact_payload(tmp_path, payload, queries, *, wrap=False):
    import json
    import shutil
    import subprocess
    from pathlib import Path

    from exercise_motion_pkg.preview import _build_html

    node = shutil.which('node')
    three = Path(__file__).resolve().parents[1] / 'build/exercise_motion/web-assets/three.module.0.169.0.js'
    if not node or not three.is_file():
        pytest.skip('browser kernel requires node and the bundled three.js')

    names = payload['jointNames']

    html = _build_html({'title': 'mirror parity', 'frames': [], 'jointNames': names})
    kernel = (
        html[html.index('    function wearValidateNativeFootGeometry('):html.index('    let activeNativeFootGeometry =')]
        + 'let activeNativeFootGeometry = wearValidateNativeFootGeometry(input.nativeFootGeometry);\n'
        + html[html.index('    let wearStableBodyProportions = null;'):html.index('    const perspectiveCamera = new THREE.PerspectiveCamera(')]
        + html[html.index('    function limitedRigTangent('):html.index('    function getInterpolatedFrame()')]
        + html[html.index('    function interpolateShoeOrientation('):html.index('    function interpolateFrameSourceMapping(')])
    (tmp_path / 'kernel.js').write_text(kernel, encoding='utf-8')
    browser_input = {**payload, 'queries': queries, 'wrap': wrap}
    browser_input['fixedRig'] = {**payload['fixedRig'],
                                '_canonicalExecutionForSampling': payload.get('canonicalExecution', {})}
    (tmp_path / 'input.json').write_text(json.dumps(browser_input), encoding='utf-8')
    (tmp_path / 'sample.mjs').write_text('''
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,' + fs.readFileSync(process.argv[2]).toString('base64'));
const input = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const playbackState = {loopable:input.wrap, frames:input.frames};
const sample = new Function('THREE', 'playbackState', 'input', fs.readFileSync(process.argv[4], 'utf8')
  + ';return interpolateFixedRig;')(THREE, playbackState, input);
console.log(JSON.stringify(input.queries.map(q => {
  const first = Math.floor(q), last = input.wrap
    ? (first + 1) % input.frames.length : Math.min(first + 1, input.frames.length - 1);
  const pose = sample(input.fixedRig, first, last, q - first);
  return {joints:pose, axes:pose.contactSideAxes};
})));
''', encoding='utf-8')
    return json.loads(subprocess.check_output(
        [node, str(tmp_path / 'sample.mjs'), str(three), str(tmp_path / 'input.json'),
         str(tmp_path / 'kernel.js')], text=True, timeout=30))


def test_browser_sampled_driver_axis_matches_python_across_contact_transition(tmp_path):
    """Without materialFrames the browser must sample the driver side axis."""
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    payload = _mirrored_transition_payload(varying_side_axes=True, left_hip_roll=1e-4)
    names = payload['jointNames']
    queries = [.5, 1.5]
    expected_points, expected_axes = sample_rig(
        _native_sampling_rig(payload), queries, return_side_axes=True)
    browser = _sample_browser_contact_payload(tmp_path, payload, queries)
    actual_points = np.asarray([[row['joints'][name] for name in names] for row in browser])
    np.testing.assert_allclose(actual_points, expected_points, atol=1e-9)
    for index in range(len(queries)):
        np.testing.assert_allclose(
            browser[index]['axes']['left_ankle->left_foot'],
            expected_axes['left'][index], atol=1e-9)


def test_browser_same_anchor_does_not_bridge_stationary_to_height_only(tmp_path):
    """A reused point identity cannot extend XYZ ownership into a release."""
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    payload = _mirrored_transition_payload(varying_side_axes=True)
    payload["canonicalExecution"] = {"torso": "unconstrained"}
    track = payload["fixedRig"]["contactFootTracks"]["right"]
    track["anchorIds"] = ["first"] * 3
    track["episodes"][1]["anchorId"] = "first"
    track["episodes"][1]["mode"] = "verticalOnly"
    track["episodes"][1].pop("targetWorld")
    queries = [1., 1.125, 1.5, 1.875, 2.]
    expected = sample_rig(_native_sampling_rig(payload), queries)
    browser = _sample_browser_contact_payload(tmp_path, payload, queries)
    actual = np.asarray([[row["joints"][name] for name in payload["jointNames"]]
                         for row in browser])
    np.testing.assert_allclose(actual, expected, atol=1e-9)


@pytest.mark.parametrize('artifact', [
    'v1865-calf-producer-ownership/final_production_tail.json',
    'v1899-wood-final-playback-review/final_candidate_payload.json',
])
def test_browser_retained_rolling_contact_matches_python_real_material(tmp_path, artifact):
    """Replay the actual failure, including eighth frames, keys and loop seam.

    Track one fixed triangle/barycentric point, not the changing lowest vertex:
    agreement of height corrections alone can hide horizontal material drift.
    """
    import json
    from pathlib import Path

    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    path = Path(__file__).resolve().parents[1] / '.scratch' / artifact
    if not path.is_file():
        pytest.skip('retained production regression artifact is unavailable')
    payload = json.loads(path.read_text(encoding='utf-8'))
    rig = _native_sampling_rig(payload)
    names = payload['jointNames']
    queries = (np.arange(len(payload['frames']) * 8) / 8).tolist()
    expected, expected_axes = sample_rig(rig, queries, wrap=True, return_side_axes=True)
    browser = _sample_browser_contact_payload(tmp_path, payload, queries, wrap=True)
    actual = np.asarray([[row['joints'][name] for name in names] for row in browser])
    np.testing.assert_allclose(actual, expected, atol=1e-9, rtol=0.)
    for side in ('left', 'right'):
        actual_axes = np.asarray([row['axes'][f'{side}_ankle->{side}_foot'] for row in browser])
        np.testing.assert_allclose(actual_axes, expected_axes[side], atol=1e-9, rtol=0.)
        track = rig['contactFootTracks'].get(side)
        if not track or not track['episodes']:
            continue
        ankle, foot = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
        material_vertices = [
            shoe_vertices(points[:, ankle], points[:, foot], axes, None,
                          rig['_nativeFootScaleForSampling'],
                          native_geometry=rig['_nativeFootGeometryForSampling']['sides'][side])
            for points, axes in ((actual, actual_axes), (expected, expected_axes[side]))
        ]
        for episode in track['episodes']:
            # The active first key owns the material binding through its
            # outgoing interval, including single-key rolling observations.
            first = np.floor(queries).astype(int)
            selected = ((first >= episode['startFrame'])
                        & (first <= episode['endFrame']))
            triangle = shoe_triangles()[episode['triangleIndex']]
            material = [
                np.einsum('v,fvc->fc', episode['barycentric'], vertices[selected][:, triangle])
                for vertices in material_vertices
            ]
            np.testing.assert_allclose(material[0], material[1], atol=1e-9, rtol=0.)


def test_unverified_mirrored_authority_fails_closed_but_measured_asymmetry_keeps_fade():
    from exercise_motion_pkg.contact_interpolation import (
        _native_mirrored_leg_sampling_authority,
    )
    from exercise_motion_pkg.rig_playback import _native_sampling_rig

    tracks = {
        'left': {'active': [False] * 3},
        'right': {'active': [True] * 3},
    }
    unverified = {'coordinates': np.zeros((3, 6)).tolist(),
                  '_canonicalExecutionForSampling': {'legs': 'mirrored'}}
    assert _native_mirrored_leg_sampling_authority(unverified, tracks) is None

    asymmetric = _native_sampling_rig(
        _mirrored_transition_payload(varying_side_axes=False, left_hip_roll=.3))
    assert _native_mirrored_leg_sampling_authority(
        asymmetric, asymmetric['contactFootTracks']) == ('right', False)


def test_absent_opposite_track_never_returns_nan_side_axes():
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    payload = _mirrored_transition_payload(varying_side_axes=True)
    del payload['fixedRig']['contactFootTracks']['left']
    _, axes = sample_rig(_native_sampling_rig(payload), [0., 1.5],
                         return_side_axes=True)
    for side in ('left', 'right'):
        assert np.isfinite(axes[side]).all(), side
        np.testing.assert_allclose(np.linalg.norm(axes[side], axis=1),
                                   np.ones(len(axes[side])), atol=1e-6)


def _qualified_support_evidence(toe_points, states=None, confidence=0.95):
    count = len(toe_points)
    states = states or ['toe_only'] * count
    observations = [
        {
            'sourceFrameIndex': index,
            'sourceTimeSec': index / 30.,
            'toeImagePoint': list(point),
            'toeConfidence': confidence,
            'heelImagePoint': [point[0], point[1] - 0.02],
            'heelConfidence': confidence,
        }
        for index, point in enumerate(toe_points)
    ]
    return {
        '_fitFrameFootPatchStatesBySide': {'right': list(states)},
        'feet': {'right': {
            'contactIntervals': [{
                'startFrame': 0, 'endFrame': count - 1,
                'contactMotion': 'stationary', 'confidence': 0.9,
            }],
            'temporalContactCoverageRatio': 0.8,
        }},
        'footPatchEvidence': {
            'available': True,
            'feet': {'right': {'states': states,
                               'heelImageObservations': observations}},
        },
        'bodySupportObservation': {'contactTimeline': {'samples': [{
            'side': 'right', 'sourceFrameIndex': 4, 'contactState': 'forefoot',
            'visible': True, 'surface': 'ground', 'sourceTrackStationary': True,
        }]}},
        'contacts': [{
            'jointName': 'right_foot', 'contactState': 'toe_only',
            'contactMotion': 'stationary', 'supportKind': 'observed_foot_patch',
            'surfaceKind': 'ground', 'startFrame': 0, 'endFrame': count - 1,
        }],
    }


def test_qualified_support_runs_bridge_occlusion_but_split_on_airborne():
    from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs

    planted = [[0.5 + 0.0002 * index, 0.9] for index in range(10)]
    runs, _ = qualified_stationary_support_runs(
        _qualified_support_evidence(planted), 'right', 10)
    assert [(run['startFrame'], run['endFrame']) for run in runs] == [(0, 9)]

    states = ['toe_only'] * 10
    states[5] = 'airborne'
    runs, _ = qualified_stationary_support_runs(
        _qualified_support_evidence(planted, states), 'right', 10)
    assert [(run['startFrame'], run['endFrame']) for run in runs] == [(0, 4), (6, 9)]
    assert all(run['uncertainty']['worldXyzObserved'] is False for run in runs)


def test_qualified_support_runs_accept_toe_pivot_but_reject_endpoint_slide():
    from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs

    # The toe endpoint stays planted while a heel/higher endpoint would move;
    # the inference is about the named ground endpoint, so a pivot qualifies.
    pivot_toe = [[0.5, 0.9]] * 10
    runs, _ = qualified_stationary_support_runs(
        _qualified_support_evidence(pivot_toe), 'right', 10)
    assert runs and runs[0]['regionRole'] == 'forefoot'

    sliding_toe = [[0.5 + 0.01 * index, 0.9] for index in range(10)]
    runs, diagnostic = qualified_stationary_support_runs(
        _qualified_support_evidence(sliding_toe), 'right', 10)
    assert runs == []
    assert diagnostic['available'] is False


def test_qualified_support_runs_reject_missing_endpoint_clock():
    from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs

    planted = [[0.5, 0.9]] * 10
    evidence = _qualified_support_evidence(planted)
    observations = evidence['footPatchEvidence']['feet']['right']['heelImageObservations']
    for index in range(0, 10, 2):
        observations[index]['toeConfidence'] = 0.
    runs, _ = qualified_stationary_support_runs(evidence, 'right', 10)
    assert runs == []


def _stationarity_tracks(count=10, target=0.):
    episode = {
        'startFrame': 0, 'endFrame': count - 1, 'anchorId': 'right:toe:anchor',
        'regionRole': 'forefoot', 'mode': 'stationary',
        'primitiveId': 'wearShoe:right_ankle->right_foot',
        'triangleIndex': 0, 'barycentric': [1., 0., 0.],
        'materialOffsetLocalMeters': [0., 0., 0.],
        'referenceLengthMeters': 1.,
        'targetWorld': [target, 0., 0.],
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
    }
    return {'version': 2, 'right': {
        'active': [True] * count,
        'directions': [[0., 0., 1.]] * count,
        'sideAxes': [[1., 0., 0.]] * count,
        'anchorIds': ['right:toe:anchor'] * count,
        'episodes': [episode],
    }}


def test_support_material_stationarity_rejects_world_slide_and_accepts_plant():
    from exercise_motion_pkg.contact_interpolation import native_support_material_stationarity

    evidence = _qualified_support_evidence([[0.5, 0.9]] * 10)
    names = ['right_ankle', 'right_foot']
    tracks = _stationarity_tracks()
    axes = {'right': np.tile([1., 0., 0.], (10, 1))}

    planted = np.zeros((10, 2, 3))
    planted[:, 1, 2] = 1.
    metrics = native_support_material_stationarity(
        planted, names, tracks, axes, evidence, fps=30.)
    assert metrics['applicable'] is True
    assert metrics['passed'] is True

    sliding = planted.copy()
    sliding[:, 0, 0] = np.linspace(0., 0.12, 10)
    sliding[:, 1, 0] = sliding[:, 0, 0]
    metrics = native_support_material_stationarity(
        sliding, names, tracks, axes, evidence, fps=30.)
    assert metrics['applicable'] is True
    assert metrics['passed'] is False
    assert metrics['maximumHorizontalDeviationMeters'] > 0.1


def _inferred_track_frame_fixture(stale_yaw_degrees=2.5, anchor_id='inferred-test'):
    """One baked key pose plus a v2 track whose frame drifts from it.

    The material target is expressed in the baked pose frame, mirroring an
    inferred anchor that ``resign_inferred_material_targets`` re-derived from the
    pose. A stale track forward/side pair therefore disagrees with the preserved
    key even though the key itself already satisfies the contact target.
    """
    import json
    from pathlib import Path
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())['reference']
    names = ['left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.array([0., 1., 0.])
    pose = np.asarray(_two_bone_frame(
        [0., 0., .2], .1, hip=hip, thigh=.65, shin=.65, pole=[1., 0., 0.]))
    points = np.concatenate((hip[None, :], pose))[None, :, :]
    ankle, foot = points[0, 2], points[0, 3]
    foot_scale = .2
    raw = foot - ankle
    raw /= np.linalg.norm(raw)
    raw_side = np.array([1., 0., 0.])
    raw_side -= raw * np.dot(raw_side, raw)
    raw_side /= np.linalg.norm(raw_side)
    yaw = np.deg2rad(stale_yaw_degrees)
    stale = np.array([np.cos(yaw) * raw[0] + np.sin(yaw) * raw[2], raw[1],
                      -np.sin(yaw) * raw[0] + np.cos(yaw) * raw[2]])
    stale /= np.linalg.norm(stale)
    stale_side = raw_side - stale * np.dot(raw_side, stale)
    stale_side /= np.linalg.norm(stale_side)
    triangles, triangle_index = shoe_triangles(), 11
    barycentric = np.array([.2, .3, .5])
    reference = fixture['sides']['left']['ankleToFootJointLengthMeters']
    forward, lateral, up, length = native_foot_bone_frame(ankle, ankle + raw * foot_scale, raw_side)
    mesh = shoe_vertices(ankle, ankle + raw * foot_scale, raw_side, None, foot_scale,
                         native_geometry=fixture['sides']['left'])
    target = barycentric @ mesh[triangles[triangle_index]]
    delta = target - ankle
    local = np.array([delta @ forward, delta @ lateral, delta @ up]) * reference / float(length[0])
    episode = {
        'startFrame': 0, 'endFrame': 3, 'anchorId': anchor_id,
        'regionRole': 'forefoot', 'mode': 'stationary',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': triangle_index, 'barycentric': barycentric.tolist(),
        'materialOffsetLocalMeters': local.tolist(),
        'referenceLengthMeters': reference, 'targetWorld': target.tolist(),
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': float(target[1]),
    }
    tracks = {'version': 2, 'left': {
        'active': [True] * 4,
        'directions': [stale.tolist()] * 4,
        'sideAxes': [stale_side.tolist()] * 4,
        'anchorIds': [anchor_id] * 4,
        'episodes': [episode],
    }}
    offsets = np.zeros((4, 3))
    offsets[1], offsets[2] = pose[0] - hip, pose[1] - pose[0]
    offsets[3] = foot - ankle
    rig = {'jointNames': names, 'coordinates': [[0.]] * 4,
           'offsets': offsets.tolist(),
           'interpolation': 'limited_quaternion_hermite_v2',
           'contactFootTracks': tracks}
    return rig, np.repeat(points, 4, axis=0), names, fixture, foot_scale, raw_side, episode, target


def _dense_frame_step(points, start=2., samples=401):
    cursors = start + np.linspace(0., 1., samples)
    ankle = points[:, 2]
    return float(np.max(np.linalg.norm(np.diff(ankle, axis=0), axis=1)) * (samples - 1))


def test_dense_contact_preserves_identical_keys_without_an_inferred_frame_wiggle():
    """A stale inferred track frame must not manufacture per-frame foot motion.

    Preserved identical keys already satisfy their material target. Sampling a
    lagging inferred frame fades a static offset in and out inside every frame
    interval, producing a dense ankle spike even with zero source motion.
    Reconciling the inferred frame to the baked pose must remove that spike and
    keep the exact keys, the material target and the rigid bone lengths.
    """
    from exercise_motion_pkg.contact_interpolation import (
        reconcile_inferred_track_frames, _native_pose_material_point)

    rig, key_points, names, fixture, foot_scale, raw_side, episode, target = (
        _inferred_track_frame_fixture())
    cursors = 2. + np.linspace(0., 1., 401)
    raw_points = np.repeat(key_points[:1], len(cursors), axis=0)

    stale = sample_contact_foot_tracks(
        rig, cursors, raw_points, wrap=True,
        native_foot_geometry=fixture, foot_scale=foot_scale)
    reconciled_tracks, report = reconcile_inferred_track_frames(
        rig['contactFootTracks'], key_points, names,
        side_axes={'left': np.repeat(raw_side[None], 4, axis=0)})
    assert report['changed'] is True
    assert report['bySide']['left']['status'] == 'reconciled'
    reconciled = sample_contact_foot_tracks(
        {**rig, 'contactFootTracks': reconciled_tracks}, cursors, raw_points, wrap=True,
        native_foot_geometry=fixture, foot_scale=foot_scale)

    stale_step = _dense_frame_step(stale)
    reconciled_step = _dense_frame_step(reconciled)
    assert stale_step > 1e-3
    assert reconciled_step < 1e-12

    # Exact keys stay authoritative and the reconciled frame still measures the
    # fixed material point at its target with an unshortened foot bone.
    keys = sample_contact_foot_tracks(
        {**rig, 'contactFootTracks': reconciled_tracks}, np.arange(4.),
        key_points, wrap=True, native_foot_geometry=fixture, foot_scale=foot_scale)
    np.testing.assert_allclose(keys, key_points, atol=1e-12)
    bone_length = float(np.linalg.norm(rig['offsets'][3]))
    material = _native_pose_material_point(
        key_points[0, 2], key_points[0, 3],
        reconciled_tracks['left']['sideAxes'][0], episode, bone_length)
    np.testing.assert_allclose(material, target, atol=1e-9)


def test_reconcile_inferred_track_frames_leaves_observed_anchors_untouched():
    """Observed anchors carry independent source forward authority."""
    from exercise_motion_pkg.contact_interpolation import reconcile_inferred_track_frames

    rig, key_points, names, _, _, raw_side, _, _ = _inferred_track_frame_fixture(
        anchor_id='observed-source-anchor')
    original = rig['contactFootTracks']
    reconciled, report = reconcile_inferred_track_frames(
        original, key_points, names,
        side_axes={'left': np.repeat(raw_side[None], 4, axis=0)})
    assert reconciled is original
    assert report['changed'] is False
    assert report['bySide']['left']['status'] == 'observed_anchor_preserved'


def test_resign_inferred_targets_also_reconciles_its_track_frame():
    """The producer's resign call must leave the emitted frame Kotlin-consumable.

    ``resign_inferred_material_targets`` is the producer-facing step that
    re-expresses an inferred anchor from the baked pose. Re-deriving the target
    in the pose frame without re-deriving the stored forward/side frame would
    publish the same key/frame mismatch through the serialized artifact, so the
    two must move together.
    """
    from exercise_motion_pkg.contact_interpolation import resign_inferred_material_targets

    rig, key_points, names, fixture, foot_scale, raw_side, episode, target = (
        _inferred_track_frame_fixture())
    axis_values = np.repeat(raw_side[None], 4, axis=0)
    resigned, report = resign_inferred_material_targets(
        rig['contactFootTracks'], key_points, names,
        side_axes={'left': axis_values},
        native_geometry=fixture, foot_scale=foot_scale)
    assert report['changed'] is True
    assert report['bySide']['left'][0]['status'] == 'resigned'
    assert report['frameReconcile']['bySide']['left']['status'] == 'reconciled'

    bone = key_points[:, 3] - key_points[:, 2]
    bone /= np.linalg.norm(bone, axis=1, keepdims=True)
    np.testing.assert_allclose(resigned['left']['directions'], bone, atol=1e-12)
    lateral = axis_values - bone * np.sum(axis_values * bone, axis=1, keepdims=True)
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    np.testing.assert_allclose(resigned['left']['sideAxes'], lateral, atol=1e-12)
    np.testing.assert_allclose(
        resigned['left']['episodes'][0]['targetWorld'], target, atol=1e-9)


@pytest.mark.parametrize("authority", ["grounded", "unknown", "airborne", "observed", "raised"])
def test_resign_preserves_distinct_sole_plane_vertical_authority(authority):
    from exercise_motion_pkg.contact_interpolation import resign_inferred_material_targets

    anchor = 'source-observed' if authority in {'observed', 'raised'} else 'inferred-test'
    rig, points, names, geometry, scale, side, episode, original = (
        _inferred_track_frame_fixture(anchor_id=anchor))
    if authority == 'raised':
        original = original.copy()
        original[1] += .5
        episode['targetWorld'] = original.tolist()
    plane = float(original[1] + .023265)
    episode['planeOffsetMeters'] = plane
    mask = np.zeros((len(points), len(names)), dtype=bool)
    if authority in {'grounded', 'observed'}:
        mask[:, names.index('left_foot')] = True
    elif authority == 'airborne':
        mask[:, names.index('left_foot')] = True
        mask[2] = False
    result, _ = resign_inferred_material_targets(
        rig['contactFootTracks'], points, names,
        side_axes={'left': np.repeat(side[None], len(points), axis=0)},
        native_geometry=geometry, foot_scale=scale, sole_plane_mask=mask)
    target = result['left']['episodes'][0]['targetWorld']
    np.testing.assert_allclose(np.asarray(target)[[0, 2]], original[[0, 2]], atol=1e-9)
    assert target[1] == pytest.approx(plane if authority == 'grounded' else original[1])
    # Physical binding and source-observed targets cannot be reclassified.
    assert result['left']['episodes'][0]['barycentric'] == episode['barycentric']


def test_grounded_material_target_projects_tangential_median_onto_plane():
    """A qualified stationary contact owns its observed support plane."""
    from exercise_motion_pkg.contact_interpolation import grounded_material_target

    normal = np.array([0., 1., 0.])
    plane = -0.5
    points = np.array([
        [0.10, -0.42, 0.20], [0.12, -0.44, 0.22], [0.11, -0.40, 0.21]])
    target = grounded_material_target(points, normal, plane)
    # Tangential robust median is kept, normal height comes from the plane.
    np.testing.assert_allclose(target, [0.11, plane, 0.21], atol=1e-12)
    # Unknown support must not fabricate a contact height.
    raw = grounded_material_target(points, normal, float('nan'))
    np.testing.assert_allclose(raw, np.median(points, axis=0), atol=1e-12)


def test_split_stationary_fragments_share_one_transport_gauge():
    """Fragments of one physical anchor must not be moved apart by transport."""
    from exercise_motion_pkg.contact_interpolation import (
        transport_native_material_world_fields,
    )

    def episode(start, end):
        return {
            'startFrame': start, 'endFrame': end, 'anchorId': 'right-toe-pivot',
            'regionRole': 'forefoot', 'mode': 'stationary',
            'primitiveId': 'wearShoe:right_ankle->right_foot',
            'triangleIndex': 24, 'barycentric': [0., 0., 1.],
            'materialOffsetLocalMeters': [.1, .0, .0],
            'referenceLengthMeters': .13,
            'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
            'targetWorld': [.1, 0., .2],
        }

    tracks = {'version': 2, 'right': {
        'active': [True] * 5,
        'anchorIds': ['right-toe-pivot'] * 5,
        'episodes': [episode(0, 1), episode(3, 4)],
    }}
    translation = np.array([
        [0., 0., 0.], [.1, 0., .0], [.5, 0., .5],
        [.2, 0., .0], [.3, 0., .0]])
    transport_native_material_world_fields(tracks, translation)
    first, second = tracks['right']['episodes']
    # One gauge over the union of both fragments' frames: mean x = .15.
    np.testing.assert_allclose(first['targetWorld'], [.25, 0., .2], atol=1e-12)
    np.testing.assert_allclose(first['targetWorld'], second['targetWorld'], atol=1e-12)

def _native_sole_geometry():
    import json
    from pathlib import Path as _Path
    return json.loads((_Path(__file__).parent / 'fixtures'
                       / 'native_foot_geometry_v1.json').read_text())['reference']['sides']['left']


def _reference_lowest_full_sole(ankle, toe, side_axis, normal, geometry):
    from exercise_motion_pkg.body_surface_geometry import native_shoe_region_candidates
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles

    mesh = shoe_vertices(np.asarray(ankle)[None], np.asarray(toe)[None],
                         np.asarray(side_axis)[None], None, 1.,
                         native_geometry=geometry)
    triangles = shoe_triangles()
    eligible = native_shoe_region_candidates(
        mesh, triangles, np.asarray(ankle)[None], np.asarray(toe)[None],
        np.asarray(side_axis)[None], [0], 'full_sole')
    points = np.asarray([np.asarray(barycentric, dtype=float)
                         @ mesh[0, triangles[int(triangle)]]
                         for triangle, barycentric in eligible], dtype=float)
    return points[int(np.argmin(points @ np.asarray(normal)))]


def test_native_lowest_admissible_full_sole_matches_ordered_corner_enumeration():
    """The fast path must reproduce the exact ordered-corner reference, bit for bit."""
    from exercise_motion_pkg.contact_interpolation import native_lowest_admissible_sole_point

    geometry = _native_sole_geometry()
    poses = [
        (np.array([0., .01, 0.]), np.array([.134302, .01, 0.]), np.array([0., 0., 1.]),
         np.array([0., 1., 0.])),
        (np.array([.02, -.03, .01]), np.array([.19, .06, .13]), np.array([.2, 0., .98]),
         np.array([-.1, .992, .07]) / np.linalg.norm([-.1, .992, .07])),
        (np.array([-.05, .12, -.02]), np.array([-.02, .24, .11]), np.array([.6, 0., .8]),
         np.array([.3, .9, .2]) / np.linalg.norm([.3, .9, .2])),
    ]
    for ankle, toe, side_axis, normal in poses:
        expected = _reference_lowest_full_sole(ankle, toe, side_axis, normal, geometry)
        actual, returned = native_lowest_admissible_sole_point(
            ankle, toe, side_axis,
            {'surfaceNormal': normal, 'regionRole': 'full_sole'}, geometry, 1.)
        np.testing.assert_array_equal(actual, expected)
        np.testing.assert_array_equal(returned, normal)
        # The accepted minimum is the actual physical-cage corner, not a
        # re-normalised reconstruction.
        assert float(np.dot(actual, normal)) == float(np.dot(expected, normal))


def test_native_lowest_admissible_full_sole_tie_keeps_corner_order(monkeypatch):
    """Equal minima must select the first triangle corner, matching the reference."""
    from exercise_motion_pkg import contact_interpolation as contact
    from exercise_motion_pkg import foot_geometry
    from exercise_motion_pkg import material_region_support

    mesh = np.zeros((1, 26, 3), dtype=float)
    mesh[0, :, 1] = 1.
    mesh[0, 5, 1] = 0.
    mesh[0, 20, 1] = 0.
    monkeypatch.setattr(foot_geometry, 'shoe_vertices', lambda *args, **kwargs: mesh.copy())
    episode = {'surfaceNormal': [0., 1., 0.], 'regionRole': 'full_sole'}
    for triangles, selected in ((((5, 1, 2), (20, 3, 4)), 5),
                                (((20, 3, 4), (5, 1, 2)), 20)):
        monkeypatch.setattr(material_region_support, 'shoe_triangles',
                            lambda tris=triangles: np.asarray(tris, dtype=int))
        actual, _ = contact.native_lowest_admissible_sole_point(
            np.zeros(3), np.array([0., 0., 1.]), np.array([1., 0., 0.]),
            episode, {}, 1.)
        np.testing.assert_array_equal(actual, mesh[0, selected])


@pytest.mark.parametrize('role', ['forefoot', 'heel'])
def test_native_lowest_admissible_clipped_regions_unchanged(role):
    """Clipped forefoot/heel behaviour still comes from the region helper."""
    from exercise_motion_pkg.body_surface_geometry import native_shoe_region_candidates
    from exercise_motion_pkg.contact_interpolation import native_lowest_admissible_sole_point
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles

    geometry = _native_sole_geometry()
    ankle = np.array([0., .01, 0.])
    toe = np.array([.134302, .01, 0.])
    side_axis = np.array([0., 0., 1.])
    normal = np.array([0., 1., 0.])
    mesh = shoe_vertices(ankle[None], toe[None], side_axis[None], None, 1.,
                         native_geometry=geometry)
    triangles = shoe_triangles()
    eligible = native_shoe_region_candidates(
        mesh, triangles, ankle[None], toe[None], side_axis[None], [0], role)
    points = np.asarray([np.asarray(barycentric, dtype=float)
                         @ mesh[0, triangles[int(triangle)]]
                         for triangle, barycentric in eligible], dtype=float)
    expected = points[int(np.argmin(points @ normal))]
    actual, _ = native_lowest_admissible_sole_point(
        ankle, toe, side_axis,
        {'surfaceNormal': normal, 'regionRole': role}, geometry, 1.)
    np.testing.assert_array_equal(actual, expected)
    assert any(np.array_equal(expected, row) for row in points)


def test_native_lowest_admissible_rejects_malformed_full_sole_inputs(monkeypatch):
    from exercise_motion_pkg import contact_interpolation as contact
    from exercise_motion_pkg import foot_geometry
    from exercise_motion_pkg import material_region_support

    monkeypatch.setattr(material_region_support, 'shoe_triangles',
                        lambda: np.asarray(((0, 1, 2),), dtype=int))
    good = np.zeros((1, 3, 3), dtype=float)
    monkeypatch.setattr(foot_geometry, 'shoe_vertices', lambda *args, **kwargs: good.copy())
    episode = {'surfaceNormal': [0., 1., 0.], 'regionRole': 'full_sole'}
    with pytest.raises(ValueError, match='malformed'):
        contact.native_lowest_admissible_sole_point(
            np.zeros(3), np.array([0., 0., 1.]), np.array([1., 0., 0.]),
            {'surfaceNormal': [0., 1., 0.], 'regionRole': 'bogus'}, {}, 1.)

    bad = good.copy()
    bad[0, 0, 0] = np.nan
    monkeypatch.setattr(foot_geometry, 'shoe_vertices', lambda *args, **kwargs: bad.copy())
    with pytest.raises(ValueError, match='malformed'):
        contact.native_lowest_admissible_sole_point(
            np.zeros(3), np.array([0., 0., 1.]), np.array([1., 0., 0.]),
            episode, {}, 1.)


def test_native_lowest_admissible_full_sole_does_not_cache_across_poses():
    from exercise_motion_pkg.contact_interpolation import native_lowest_admissible_sole_point

    geometry = _native_sole_geometry()
    normal = np.array([0., 1., 0.])
    episode = {'surfaceNormal': normal, 'regionRole': 'full_sole'}
    first, _ = native_lowest_admissible_sole_point(
        np.array([0., .01, 0.]), np.array([.134302, .01, 0.]),
        np.array([0., 0., 1.]), episode, geometry, 1.)
    second, _ = native_lowest_admissible_sole_point(
        np.array([0., .21, 0.]), np.array([.134302, .21, 0.]),
        np.array([0., 0., 1.]), episode, geometry, 1.)
    assert not np.array_equal(first, second)
    np.testing.assert_allclose(np.dot(second - first, normal), .2, atol=1e-9)
    # Repeating the original pose returns the original minimum exactly.
    repeated, _ = native_lowest_admissible_sole_point(
        np.array([0., .01, 0.]), np.array([.134302, .01, 0.]),
        np.array([0., 0., 1.]), episode, geometry, 1.)
    np.testing.assert_array_equal(repeated, first)


def _batch_lowest_admissible_poses():
    """Independent poses spanning full-sole and clipped regions for batch checks."""
    return [
        (np.array([0., .01, 0.]), np.array([.134302, .01, 0.]), np.array([0., 0., 1.]),
         np.array([0., 1., 0.]), 'full_sole'),
        (np.array([.02, -.03, .01]), np.array([.19, .06, .13]), np.array([.2, 0., .98]),
         np.array([-.1, .992, .07]) / np.linalg.norm([-.1, .992, .07]), 'full_sole'),
        (np.array([-.05, .12, -.02]), np.array([-.02, .24, .11]), np.array([.6, 0., .8]),
         np.array([.3, .9, .2]) / np.linalg.norm([.3, .9, .2]), 'forefoot'),
        (np.array([.01, .2, .03]), np.array([.14, .2, .04]), np.array([.1, 0., .99]),
         np.array([0., 1., 0.]), 'heel'),
    ]


def test_native_lowest_admissible_batch_matches_scalar_with_reorder():
    """The batched helper must reproduce the scalar wrapper row for row, any order."""
    from exercise_motion_pkg.contact_interpolation import (
        _native_lowest_admissible_sole_points, native_lowest_admissible_sole_point,
    )

    geometry = _native_sole_geometry()
    poses = _batch_lowest_admissible_poses()
    ankles = np.asarray([pose[0] for pose in poses])
    toes = np.asarray([pose[1] for pose in poses])
    axes = np.asarray([pose[2] for pose in poses])
    normals = np.asarray([pose[3] for pose in poses])
    roles = [pose[4] for pose in poses]
    batch, returned_normals = _native_lowest_admissible_sole_points(
        ankles, toes, axes, normals, roles, geometry, 1.)
    np.testing.assert_array_equal(returned_normals, normals)
    scalar = np.asarray([
        native_lowest_admissible_sole_point(
            ankle, toe, axis, {'surfaceNormal': normal, 'regionRole': role}, geometry, 1.)[0]
        for ankle, toe, axis, normal, role in poses])
    np.testing.assert_array_equal(batch, scalar)
    # Scalar and batch clipped results must also agree on their support plane.
    for row, (_, _, _, normal, _) in enumerate(poses):
        assert float(batch[row] @ normal) == float(scalar[row] @ normal)
    # Scatter must follow the exact query indices, not the gather order.
    order = np.asarray([2, 0, 3, 1])
    reordered, _ = _native_lowest_admissible_sole_points(
        ankles[order], toes[order], axes[order], normals[order],
        [roles[index] for index in order], geometry, 1.)
    np.testing.assert_array_equal(reordered, scalar[order])


def test_native_lowest_admissible_batch_tie_keeps_corner_order(monkeypatch):
    """Each batch row must keep the first tied triangle corner, through reorder too."""
    from exercise_motion_pkg import contact_interpolation as contact
    from exercise_motion_pkg import foot_geometry
    from exercise_motion_pkg import material_region_support

    count = 3
    mesh = np.zeros((count, 26, 3), dtype=float)
    mesh[:, :, 1] = 1.
    mesh[:, 5, 1] = 0.
    mesh[:, 20, 1] = 0.
    mesh[1, 5, 1] = -1.  # second row has a unique lower corner 5
    monkeypatch.setattr(foot_geometry, 'shoe_vertices', lambda *args, **kwargs: mesh.copy())
    normals = np.repeat([[0., 1., 0.]], count, axis=0)
    zeros = np.zeros((count, 3))
    roles = ['full_sole'] * count

    monkeypatch.setattr(material_region_support, 'shoe_triangles',
                        lambda: np.asarray(((5, 1, 2), (20, 3, 4)), dtype=int))
    batch, _ = contact._native_lowest_admissible_sole_points(
        zeros, zeros, zeros, normals, roles, {}, 1.)
    expected = np.asarray([mesh[0, 5], mesh[1, 5], mesh[2, 5]])
    np.testing.assert_array_equal(batch, expected)

    # Swapping the triangle order flips which tied corner is first.
    monkeypatch.setattr(material_region_support, 'shoe_triangles',
                        lambda: np.asarray(((20, 3, 4), (5, 1, 2)), dtype=int))
    swapped, _ = contact._native_lowest_admissible_sole_points(
        zeros, zeros, zeros, normals, roles, {}, 1.)
    expected_swapped = np.asarray([mesh[0, 20], mesh[1, 5], mesh[2, 20]])
    np.testing.assert_array_equal(swapped, expected_swapped)



def test_native_lowest_admissible_batch_a_b_a_is_stateless():
    """Repeated poses after an intervening batch must return the identical minima."""
    from exercise_motion_pkg.contact_interpolation import _native_lowest_admissible_sole_points

    geometry = _native_sole_geometry()
    poses = _batch_lowest_admissible_poses()

    def run(rows):
        return _native_lowest_admissible_sole_points(
            np.asarray([row[0] for row in rows]), np.asarray([row[1] for row in rows]),
            np.asarray([row[2] for row in rows]), np.asarray([row[3] for row in rows]),
            [row[4] for row in rows], geometry, 1.)[0]

    first_a = run(poses[:2])
    first_b = run(poses[2:])
    again_a = run(poses[:2])
    again_b = run(poses[2:])
    np.testing.assert_array_equal(again_a, first_a)
    np.testing.assert_array_equal(again_b, first_b)
    assert not np.array_equal(first_a, first_b)


@pytest.mark.parametrize('heel_source,expected_role', [
    (None, 'forefoot'), ('visible_heel', 'forefoot'), ('heel_unobserved', 'full_sole'),
])
def test_build_native_tracks_merges_contiguous_observed_toe_with_qualified_forefoot(
        monkeypatch, heel_source, expected_role):
    """Contiguous observed stationary forefoot boundaries merge with qualified stationary forefoot."""
    from exercise_motion_pkg import contact_constraints
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks

    geometry = _native_contact_geometry_v2()
    names = ['left_hip', 'right_hip', 'right_ankle', 'right_foot']
    count = 6
    points = np.asarray([
        [[-.1, 1., 0.], [.1, 1., 0.], [0., .1, 0.], [0., .046, .13402119093912526]]
        for _ in range(count)
    ])
    # Slight drift at frame 0 and frame 5 so unmerged boundary episodes would jump.
    points[0, 3, 0] += 0.008
    points[5, 3, 0] += 0.009
    pinned = np.zeros((count, len(names)), dtype=bool)
    pinned[:, names.index('right_foot')] = True
    side_axes = {'right': np.repeat([[-1., 0., 0.]], count, axis=0)}
    evidence = {
        'contacts': [
            {
                'jointName': 'right_ankle', 'contactState': 'stationary_ankle',
                'contactMotion': 'stationary', 'surfaceKind': 'ground',
                '_fitFrameBounds': [0, count - 1], '_fitFrameCount': count,
            },
            {
                'jointName': 'right_foot', 'contactState': 'toe_only',
                'contactMotion': 'stationary', 'verticalOnly': False,
                'surfaceKind': 'ground', '_fitFrameBounds': [0, 0], '_fitFrameCount': count,
            },
            {
                'jointName': 'right_foot', 'contactState': 'toe_only',
                'contactMotion': 'stationary', 'verticalOnly': False,
                'surfaceKind': 'ground', '_fitFrameBounds': [count - 1, count - 1], '_fitFrameCount': count,
            },
        ],
    }
    qualified_run = {
        'startFrame': 1,
        'endFrame': count - 2,
        'regionRole': 'forefoot',
        'ankleInterval': {'startFrame': 0, 'endFrame': count - 1},
    }
    monkeypatch.setattr(
        contact_constraints, 'qualified_stationary_support_runs',
        lambda ev, side, n: ([qualified_run] if side == 'right' else [], {'runs': []}),
    )
    if heel_source:
        evidence.update(
            sourceVideoSha256='source',
            fecoContact=dict(version=1, stationary=['right'], fullSole={'right': 'dense_full_contact'},
                             sourceVideoSha256='source'),
            footPatchEvidence=dict(feet={'right': dict(
                states=['toe_only'] * count, pitchReferenceSource=heel_source)}),
            bodySupportObservation=dict(sourceVideoSha256='source', observation=dict(
                rightFoot='stationary_full_sole', rightFootSurface='ground',
                rightFootContactContinuity='continuous', rightFootSurfaceMotion='stationary',
                rightFootSurfaceOrientation='horizontal')))
    tracks, _ = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, side_axes, evidence,
        geometry, floor=0., cyclic=True,
    )
    episodes = tracks['right']['episodes']
    assert len(episodes) == 1
    assert episodes[0]['startFrame'] == 0
    assert episodes[0]['endFrame'] == count - 1
    assert episodes[0]['anchorId'] == f'inferred-qualified-stationary:right:0:{count - 1}'
    assert episodes[0]['regionRole'] == expected_role
    assert ('soleNormalLocalMeters' in episodes[0]) == (expected_role == 'full_sole')
    if expected_role == 'full_sole':
        assert sorted(episodes[0]['barycentric']) == [0., .5, .5]
    assert episodes[0]['worldXyzObserved'] is False
    assert evidence['contacts'][1]['contactState'] == 'toe_only'


def test_feco_follows_swapped_camera_without_mutating_source():
    from exercise_motion_pkg.contact_constraints import _swap_support_evidence_sides, rig_feco_contact
    evidence = {'fecoContact': {'stationary': ['right'], 'fullSole': {'right': 'dense_full_contact'},
                                'sides': {'right': {'fullFrames': 7}, 'left': {'fullFrames': 0}}}}
    payload = {'sourceFootSupportEvidence': evidence,
               'sourcePoseCameraReference': {'camera': {'bilateralAssignment': 'swapped'}}}
    mapped = _swap_support_evidence_sides(evidence)
    assert mapped['fecoContact'] == rig_feco_contact(payload)
    assert mapped['fecoContact']['stationary'] == ['left']
    assert mapped['fecoContact']['sides']['left']['fullFrames'] == 7
    assert _swap_support_evidence_sides(mapped) == evidence
    assert evidence['fecoContact']['stationary'] == ['right']


def _reviewed_stance_fixture(world_xyz_observed):
    """A derived-position anchor with no ``inferred-`` name prefix."""
    rig, key_points, names, fixture, foot_scale, raw_side, episode, target = (
        _inferred_track_frame_fixture(anchor_id='left:reviewed-stance:toe'))
    if world_xyz_observed is not None:
        episode['worldXyzObserved'] = world_xyz_observed
    return rig, key_points, names, fixture, foot_scale, raw_side, target


def test_unobserved_stationary_anchor_is_resigned_by_provenance_not_name():
    from exercise_motion_pkg.contact_interpolation import resign_inferred_material_targets

    rig, key_points, names, fixture, foot_scale, raw_side, target = _reviewed_stance_fixture(False)
    resigned, report = resign_inferred_material_targets(
        rig['contactFootTracks'], key_points, names,
        side_axes={'left': np.repeat(raw_side[None], 4, axis=0)},
        native_geometry=fixture, foot_scale=foot_scale)
    assert report['bySide']['left'][0]['status'] == 'resigned'
    np.testing.assert_allclose(
        resigned['left']['episodes'][0]['targetWorld'], target, atol=1e-9)


@pytest.mark.parametrize('observed', [True, None])
def test_observed_or_unlabelled_anchor_is_never_resigned(observed):
    from exercise_motion_pkg.contact_interpolation import (
        is_unobserved_stationary_material_anchor, resign_inferred_material_targets)

    rig, key_points, names, fixture, foot_scale, raw_side, _ = _reviewed_stance_fixture(observed)
    assert not is_unobserved_stationary_material_anchor(
        rig['contactFootTracks']['left']['episodes'][0])
    resigned, report = resign_inferred_material_targets(
        rig['contactFootTracks'], key_points, names,
        side_axes={'left': np.repeat(raw_side[None], 4, axis=0)},
        native_geometry=fixture, foot_scale=foot_scale)
    assert resigned is rig['contactFootTracks'] and report['changed'] is False


def test_unobserved_anchor_needs_a_complete_immutable_mesh_binding():
    from exercise_motion_pkg.contact_interpolation import is_unobserved_stationary_material_anchor

    rig, *_ = _reviewed_stance_fixture(False)
    episode = rig['contactFootTracks']['left']['episodes'][0]
    assert is_unobserved_stationary_material_anchor(episode)
    for key in ('triangleIndex', 'barycentric', 'materialOffsetLocalMeters',
                'surfaceNormal', 'planeOffsetMeters'):
        broken = {k: v for k, v in episode.items() if k != key}
        assert not is_unobserved_stationary_material_anchor(broken), key
    assert not is_unobserved_stationary_material_anchor({**episode, 'mode': 'rolling'})


def test_stationary_stance_shares_inferred_forefoot_pivot_across_sole_roles(monkeypatch):
    from exercise_motion_pkg import contact_constraints
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks

    names = ['left_hip', 'right_hip', 'right_ankle', 'right_foot']
    points = np.array([[[-.1, 1., 0.], [.1, 1., 0.], [0., .1, 0.],
                        [0., .046, .13402119093912526]]] * 6)
    points[3:, 2:, 0] += .008
    runs = [dict(startFrame=start, endFrame=start+2, regionRole=role,
                 ankleInterval=dict(startFrame=0, endFrame=5))
            for start, role in [(0, 'full_sole'), (3, 'forefoot')]]
    monkeypatch.setattr(contact_constraints, 'qualified_stationary_support_runs',
                        lambda ev, side, n: (runs if side == 'right' else [], {'runs': []}))
    tracks, _ = build_native_foot_contact_tracks(
        {'jointNames': names}, points, np.zeros((6, 4), dtype=bool),
        {'right': np.repeat([[-1., 0., 0.]], 6, axis=0)}, {},
        _native_contact_geometry_v2(), floor=0., stationary_stance=True)
    full, toe = tracks['right']['episodes']
    assert [full['regionRole'], toe['regionRole']] == ['full_sole', 'forefoot']
    for episode in (full, toe):
        assert sorted(episode['barycentric']) == [0., .5, .5]
        assert episode['worldXyzObserved'] is False
    np.testing.assert_allclose(full['materialOffsetLocalMeters'], toe['materialOffsetLocalMeters'])
    np.testing.assert_allclose(full['targetWorld'], toe['targetWorld'])
