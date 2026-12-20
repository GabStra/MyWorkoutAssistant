import copy

import numpy as np

from exercise_motion_pkg.native_material_frames import (
    apply_canonical_material_reference_mirror, material_axes,
    publish_material_frames,
)


_NAMES = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
          'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
_PARENTS = [-1, 0, 0, 1, 2, 3, 4, 5, 6]
_OFFSETS = np.asarray([
    [0., 0., 0.],
    [-.1, 1., 0.], [.1, 1., 0.],
    [-.1, -.4, 0.], [.1, -.4, 0.],
    [-.1, -.4, 0.], [.1, -.4, 0.],
    [0., 0., .2], [0., 0., .2],
])


def _payload(*, left_axis=(0., 1., 0.), right_axis=(0., 1., 0.),
             left_active=False, right_active=True, legs='mirrored',
             skew_left_knee=False):
    count = 3
    offsets = _OFFSETS.copy()
    if skew_left_knee:
        offsets[_NAMES.index('left_knee')] += [.01, 0., 0.]
    rig = {
        'version': 1, 'jointNames': list(_NAMES), 'parents': list(_PARENTS),
        'order': list(range(len(_NAMES))), 'rotationJointNames': [],
        'coordinates': np.zeros((count, 3)).tolist(),
        'interpolation': 'limited_quaternion_hermite_v2',
        'offsets': offsets.tolist(),
        'materialFrames': {
            'version': 1,
            'referenceCoordinates': np.zeros((count, 3)).tolist(),
            'referenceBoneSides': {
                'left_ankle->left_foot': [list(left_axis)] * count,
                'right_ankle->right_foot': [list(right_axis)] * count,
            },
            'stationaryLocalBindings': {},
        },
        'contactFootTracks': {
            'version': 2,
            'left': {
                'active': [left_active] * count,
                'directions': [[0., 0., 1.]] * count,
                'sideAxes': [list(left_axis)] * count,
                'anchorIds': ['left-anchor' if left_active else None] * count,
                'episodes': ([{'startFrame': 0, 'endFrame': count - 1,
                               'anchorId': 'left-anchor',
                               'regionRole': 'forefoot',
                               'mode': 'verticalOnly'}]
                             if left_active else []),
            },
            'right': {
                'active': [right_active] * count,
                'directions': [[0., 0., 1.]] * count,
                'sideAxes': [list(right_axis)] * count,
                'anchorIds': ['right-anchor' if right_active else None] * count,
                'episodes': ([{'startFrame': 0, 'endFrame': count - 1,
                               'anchorId': 'right-anchor',
                               'regionRole': 'forefoot',
                               'mode': 'verticalOnly'}]
                             if right_active else []),
            },
        },
    }
    points = np.zeros((count, len(_NAMES), 3))
    for joint, parent in enumerate(_PARENTS):
        points[:, joint] = (points[:, parent] if parent >= 0 else 0.) + offsets[joint]
    frames = [{'joints': {name: points[index, joint].tolist()
                          for joint, name in enumerate(_NAMES)}}
              for index in range(count)]
    return {'jointNames': list(_NAMES), 'frames': frames, 'fixedRig': rig,
            'canonicalExecution': {'legs': legs}}


def _mirrored_right_axis(axis, lateral):
    axis = np.asarray(axis, dtype=float)
    lateral = np.asarray(lateral, dtype=float)
    reflected = axis - 2 * np.dot(axis, lateral) * lateral
    return -reflected / np.linalg.norm(reflected)


def test_model_only_material_side_is_canonical_mirror_of_observed_side():
    payload = _payload(left_axis=(0., 1., 0.), right_axis=(0., 1., 0.))
    rig = payload['fixedRig']
    # A deliberately off-canonical model-only basis, like the calf clip's
    # 5.2-degree left material-axis departure.
    off = np.asarray([-np.sin(np.deg2rad(8.)), np.cos(np.deg2rad(8.)), 0.])
    rig['materialFrames']['referenceBoneSides']['left_ankle->left_foot'] = (
        [off.tolist()] * 3)
    rig['contactFootTracks']['left']['sideAxes'] = [off.tolist()] * 3
    observed_before = copy.deepcopy(
        rig['materialFrames']['referenceBoneSides']['right_ankle->right_foot'])
    episodes_before = copy.deepcopy(rig['contactFootTracks'])

    changed = apply_canonical_material_reference_mirror(
        rig, rig['contactFootTracks'], payload['canonicalExecution'])

    assert changed is True
    axes = material_axes(rig, np.arange(3))
    expected = _mirrored_right_axis(axes['right'][0], [1., 0., 0.])
    np.testing.assert_allclose(axes['left'][0], expected, atol=1e-12)
    # The observed side and every contact fact remain byte-identical.
    assert (rig['materialFrames']['referenceBoneSides']['right_ankle->right_foot']
            == observed_before)
    assert rig['contactFootTracks'] == episodes_before
    # Second application is a no-op because the binding is already canonical.
    assert apply_canonical_material_reference_mirror(
        rig, rig['contactFootTracks'], payload['canonicalExecution']) is True
    np.testing.assert_allclose(
        material_axes(rig, np.arange(3))['left'][0], expected, atol=1e-12)


def test_publication_writes_the_canonical_model_side_axis():
    payload = _payload()
    rig = payload['fixedRig']
    off = np.asarray([-np.sin(np.deg2rad(5.)), np.cos(np.deg2rad(5.)), 0.])
    rig['materialFrames']['referenceBoneSides']['left_ankle->left_foot'] = (
        [off.tolist()] * 3)

    publish_material_frames(payload)

    stored = np.asarray(
        rig['materialFrames']['referenceBoneSides']['left_ankle->left_foot'])
    expected = _mirrored_right_axis([0., 1., 0.], [1., 0., 0.])
    np.testing.assert_allclose(stored, np.tile(expected, (3, 1)), atol=1e-12)
    for frame in payload['frames']:
        np.testing.assert_allclose(frame['shoeOrientation']['left']['side'],
                                   expected, atol=1e-12)


def test_publication_without_canonicalization_preserves_the_submitted_binding():
    payload = _payload()
    rig = payload['fixedRig']
    off = np.asarray([-np.sin(np.deg2rad(5.)), np.cos(np.deg2rad(5.)), 0.])
    rig['materialFrames']['referenceBoneSides']['left_ankle->left_foot'] = (
        [off.tolist()] * 3)
    frozen = copy.deepcopy(rig['materialFrames'])

    publish_material_frames(payload, canonicalize_reference=False)

    # Immutable validation may publish frame sides, but it must not author a
    # different material reference into the submitted artifact.
    assert rig['materialFrames'] == frozen
    for frame in payload['frames']:
        np.testing.assert_allclose(frame['shoeOrientation']['left']['side'],
                                   off, atol=1e-12)


def test_real_asymmetry_and_shared_ownership_are_untouched():
    for payload in (
            _payload(skew_left_knee=True),
            _payload(left_active=True, right_active=True),
            _payload(left_active=False, right_active=False),
            _payload(legs='unconstrained')):
        rig = payload['fixedRig']
        before = copy.deepcopy(rig['materialFrames'])
        changed = apply_canonical_material_reference_mirror(
            rig, rig['contactFootTracks'], payload['canonicalExecution'])
        assert changed is False
        assert rig['materialFrames'] == before


def test_bilateral_image_rays_do_not_observe_roll_of_uncalibrated_shoe():
    payload = _payload(left_axis=(.2, .98, 0), right_active=False)
    rig = payload['fixedRig']
    evidence = {'footPatchEvidence': {'feet': {
        'left': {'rayObservations': [{}], 'reason': 'no_observed_stance_calibration',
                 'states': ['unknown'] * 3},
        'right': {'rayObservations': [{}], 'observedSolePlane': {'available': True}},
    }}}
    original = copy.deepcopy(evidence)
    assert apply_canonical_material_reference_mirror(
        rig, {}, payload['canonicalExecution'], support_evidence=evidence)
    assert evidence == original
    axes = material_axes(rig, np.arange(3))
    np.testing.assert_allclose(axes['left'][0], _mirrored_right_axis(axes['right'][0], [1., 0., 0.]))
    evidence['contacts'] = [{'jointName': 'left_foot'}]
    assert not apply_canonical_material_reference_mirror(
        rig, {}, payload['canonicalExecution'], support_evidence=evidence)


def test_partial_forefoot_projection_keeps_sparse_episode_authority():
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload
    from exercise_motion_pkg.native_material_frames import partial_forefoot_stance

    sampling = _fixture_rig()
    sampling['_canonicalExecutionForSampling'] = {
        'arms': 'mirrored', 'legs': 'mirrored', 'torso': 'sagittal'}
    problem = owner_from_payload(sampling)
    tracks = problem.tracks
    for side, start, end in [('left', 0, problem.count - 1), ('right', 5, 24)]:
        track = tracks[side]
        episode = dict(track['episodes'][0], startFrame=start, endFrame=end, worldXyzObserved=False)
        track['episodes'] = [episode]
        track['active'] = [start <= i <= end for i in range(problem.count)]
        track['anchorIds'] = [episode['anchorId'] if active else None for active in track['active']]
    original = copy.deepcopy(tracks)
    candidate = partial_forefoot_stance(problem, sampling, tracks)
    assert candidate is not None and np.isfinite(candidate).all()
    from exercise_motion_pkg.native_material_frames import _legs_are_exact_mirror
    gap = ~np.asarray(tracks['right']['active'])
    assert _legs_are_exact_mirror(problem.rig.decode(candidate)[gap], problem.rig.names)
    # Deep in single support the solved root must retain its heading about
    # the planted toe, even when the gap wraps around the loop.
    pivot = np.asarray(tracks['left']['episodes'][0]['targetWorld'])
    solved = (np.asarray(sampling['coordinates'])[45, :3] - pivot)[[0, 2]]
    projected = (candidate[45, :3] - pivot)[[0, 2]]
    np.testing.assert_allclose(projected / np.linalg.norm(projected),
                               solved / np.linalg.norm(solved), atol=1e-10)
    assert tracks == original
    tracks['right']['episodes'][0]['worldXyzObserved'] = True
    assert partial_forefoot_stance(problem, sampling, tracks) is None
