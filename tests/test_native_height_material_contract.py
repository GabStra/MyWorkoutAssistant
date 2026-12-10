"""Native height-only contacts own a calibrated shoe material plane."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.contact_interpolation import (
    native_height_material_plane_residuals,
    native_material_playback_residuals,
    suppress_native_foot_pins,
)
from exercise_motion_pkg.foot_geometry import shoe_vertices
from exercise_motion_pkg.material_region_support import shoe_triangles


def _height_track(anchor_ids=(None, None), *, mode='verticalOnly',
                  normal=(0., 1., 0.), plane=0., target_world=None,
                  starts=(0,), ends=(1,)):
    episodes = []
    for index, (start, end) in enumerate(zip(starts, ends)):
        stored = anchor_ids[min(start, len(anchor_ids) - 1)]
        anchor = (str(stored) if stored is not None
                  else f'native-material:left:{index}:{start}:{end}')
        episode = {
            'startFrame': start,
            'endFrame': end,
            'anchorId': anchor,
            'regionRole': 'forefoot',
            'mode': mode,
            'primitiveId': 'wearShoe:left_ankle->left_foot',
            'triangleIndex': 0,
            'barycentric': [1., 0., 0.],
            'materialOffsetLocalMeters': [0., 0., 0.],
            'referenceLengthMeters': .1,
            'surfaceNormal': list(normal),
            'planeOffsetMeters': float(plane),
        }
        if mode == 'stationary':
            episode['targetWorld'] = list(
                target_world if target_world is not None else [0., 0., 0.])
        episodes.append(episode)
    return {
        'version': 2,
        'left': {
            'active': [True] * 2,
            'directions': [[0., 0., 1.], [0., 0., 1.]],
            'sideAxes': [[1., 0., 0.], [1., 0., 0.]],
            'anchorIds': list(anchor_ids),
            'episodes': episodes,
        },
    }


def _points(ankle_y=.01):
    return np.asarray([[
        [0., ankle_y, 0.],
        [0., ankle_y, .1],
    ], [
        [0., ankle_y, 0.],
        [0., ankle_y, .1],
    ]], dtype=float)


def test_floating_height_only_contact_is_measured_without_anchor_ids():
    names = ['left_ankle', 'left_foot']
    offsets = np.asarray([[0., 0., 0.], [0., 0., .1]])
    tracks = _height_track(anchor_ids=(None, None))

    residual, metrics = native_material_playback_residuals(
        _points(), names, offsets, tracks, [.5], return_metrics=True)

    assert metrics['available'] is True
    assert metrics['sampleCount'] == 1
    np.testing.assert_allclose(residual[0], [0., .01, 0.], atol=1e-12)

    # Playback preserves the stored key pose, so the key itself must be
    # measured instead of being excluded as an "exact key".
    key_residual, key_metrics = native_material_playback_residuals(
        _points(), names, offsets, tracks, [0.], return_metrics=True)
    assert key_metrics['sampleCount'] == 1
    np.testing.assert_allclose(key_residual[0], [0., .01, 0.], atol=1e-12)


def test_height_only_material_residual_is_tangent_free_and_not_a_joint_target():
    names = ['left_ankle', 'left_foot']
    offsets = np.asarray([[0., 0., 0.], [0., 0., .1]])
    tracks = _height_track(anchor_ids=(None, None))
    floating = native_material_playback_residuals(
        _points(), names, offsets, tracks, [.5])

    tangent = _points()
    tangent[:, :, 0] += .30
    tangent[:, :, 2] -= .20
    tangentially_moved = native_material_playback_residuals(
        tangent, names, offsets, tracks, [.5])
    np.testing.assert_allclose(tangentially_moved, floating, atol=1e-12)

    # The fit composes its height-only mask through the same suppression
    # playback uses: a native-owned foot row never becomes a joint-to-floor
    # target.
    height_mask = np.zeros((2, len(names)), dtype=bool)
    height_mask[:, names.index('left_foot')] = True
    suppressed = suppress_native_foot_pins(height_mask, names, tracks)
    assert not suppressed.any()


def test_height_only_actual_shoe_material_plane_is_checked():
    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    geometry = fixture['reference']
    names = ['left_ankle', 'left_foot']
    triangle = shoe_triangles()[11]
    barycentric = np.asarray([.2, .3, .5])
    ankle = np.asarray([0., 0., 0.])
    foot = np.asarray([.134302, 0., 0.])
    side_axis = np.asarray([0., 0., 1.])
    mesh = shoe_vertices(
        ankle, foot, side_axis, None, 1., native_geometry=geometry['sides']['left'])
    material = barycentric @ mesh[triangle]
    plane = float(material[1])
    points = np.repeat(np.asarray([[ankle, foot]]), 2, axis=0)
    tracks = _height_track(anchor_ids=(None, None), plane=plane)
    tracks['left']['episodes'][0].update(
        triangleIndex=11, barycentric=[.2, .3, .5])
    side_axes = {'left': np.tile(side_axis, (2, 1))}

    on_plane, on_plane_metrics = native_height_material_plane_residuals(
        points, names, tracks, [0., 1.], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    assert on_plane_metrics['sampleCount'] == 2
    assert float(np.max(np.abs(on_plane), initial=0.)) <= 1e-12

    floating = points.copy()
    floating[:, :, 1] += .01
    residual, metrics = native_height_material_plane_residuals(
        floating, names, tracks, [0., 1.], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    assert metrics['sampleCount'] == 2
    np.testing.assert_allclose(residual[0], [0., .01, 0.], atol=1e-9)

    tangent = floating.copy()
    tangent[:, :, 0] += .5
    tangent[:, :, 2] -= .25
    tangent_residual = native_height_material_plane_residuals(
        tangent, names, tracks, [0., 1.], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1.)
    np.testing.assert_allclose(tangent_residual, residual, atol=1e-9)

    # An exact contact key remains owned when the next key starts a new episode.
    adjacent = _height_track(starts=(0, 1), ends=(0, 1), plane=plane)
    for episode in adjacent['left']['episodes']:
        episode.update(triangleIndex=11, barycentric=[.2, .3, .5])
    _, boundary_keys = native_height_material_plane_residuals(
        floating, names, adjacent, [0., 1.], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    assert boundary_keys['sampleCount'] == 2


def test_height_only_dense_playback_uses_track_frame_count_not_sample_count():
    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    geometry = fixture['reference']
    names = ['left_ankle', 'left_foot']
    angle = .134302
    points = np.asarray([
        [[0., 0., 0.], [angle, 0., 0.]],
        [[0., .001, 0.], [angle, .001, 0.]],
        [[0., .002, 0.], [angle, .002, 0.]],
    ])
    tracks = _height_track(anchor_ids=(None, None))
    side_axes = {'left': np.tile([0., 0., 1.], (len(points), 1))}

    residual, metrics = native_height_material_plane_residuals(
        points, names, tracks, [0., .5, 1.], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)

    # Three dense queries over a two-frame track must still measure; the track
    # is validated against its own frame count, not the playback sample count.
    assert metrics['sampleCount'] == len(points)
    assert residual.shape == (len(points), 3)


def test_height_only_episode_boundary_and_stationary_ownership_are_preserved():
    names = ['left_ankle', 'left_foot']
    offsets = np.asarray([[0., 0., 0.], [0., 0., .1]])
    adjacent = _height_track(
        anchor_ids=(None, None), starts=(0, 1), ends=(0, 1))
    boundary = native_material_playback_residuals(
        _points(), names, offsets, adjacent, [.5])
    assert boundary.shape[1] == 0
    _, boundary_keys = native_material_playback_residuals(
        _points(), names, offsets, adjacent, [0., 1.], return_metrics=True)
    assert boundary_keys['sampleCount'] == 2

    stationary = _height_track(
        anchor_ids=('anchor-a', 'anchor-a'), mode='stationary',
        target_world=[0., 0., 0.])
    # Stationary playback still owns exact keys through its XYZ anchor; the
    # height-only key measurement must not redefine that contract.
    _, stationary_key_metrics = native_material_playback_residuals(
        _points(), names, offsets, stationary, [0.], return_metrics=True)
    assert stationary_key_metrics['sampleCount'] == 0
    stationary_mid = native_material_playback_residuals(
        _points(), names, offsets, stationary, [.5])
    assert stationary_mid.shape == (1, 3)
    np.testing.assert_allclose(stationary_mid[0], [0., .01, 0.], atol=1e-12)


def test_opposite_plane_normals_require_opposite_offsets():
    from exercise_motion_pkg.contact_interpolation import _native_vertical_planes_match

    upward = {'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 2.}
    downward_same_plane = {'surfaceNormal': [0., -1., 0.], 'planeOffsetMeters': -2.}
    downward_other_plane = {'surfaceNormal': [0., -1., 0.], 'planeOffsetMeters': 2.}
    assert _native_vertical_planes_match(upward, downward_same_plane)
    assert not _native_vertical_planes_match(upward, downward_other_plane)


def _cyclic_tail_tracks(*, frame_zero_active, same_anchor=True):
    track = {
        'version': 2,
        'left': {
            'active': [frame_zero_active, True, True],
            'directions': [[0., 0., 1.]] * 3,
            'sideAxes': [[1., 0., 0.]] * 3,
            'anchorIds': (['native-material:left:t'] * 3 if same_anchor
                          else ['native-material:left:t0',
                                'native-material:left:t1',
                                'native-material:left:t1']),
            'episodes': [{
                'startFrame': 0 if same_anchor else 1,
                'endFrame': 2,
                'anchorId': ('native-material:left:t' if same_anchor
                             else 'native-material:left:t1'),
                'regionRole': 'forefoot',
                'mode': 'verticalOnly',
                'primitiveId': 'wearShoe:left_ankle->left_foot',
                'triangleIndex': 11,
                'barycentric': [.2, .3, .5],
                'materialOffsetLocalMeters': [0., 0., 0.],
                'referenceLengthMeters': .1,
                'surfaceNormal': [0., 1., 0.],
                'planeOffsetMeters': 0.,
            }],
        },
    }
    return track


def test_cyclic_playback_tail_keeps_wrapped_interval_identity():
    """Quarter frames past the final key belong to the wrap interval.

    A cyclic dense clock samples the seam continuation after the last
    keyframe. Clamping those cursors into the last frame attributes a released
    foot to the previous episode's plane and fabricates a height-only error
    the renderer never produces; continuous seam contact must stay owned.
    """
    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'native_foot_geometry_v1.json').read_text())
    geometry = fixture['reference']
    names = ['left_ankle', 'left_foot']
    # One sampled row for the tail cursor 2.25 with the sole lifted off plane.
    points = np.asarray([[[0., .05, 0.], [.134302, .05, 0.]]])
    side_axes = {'left': np.asarray([[0., 0., 1.]])}

    released = _cyclic_tail_tracks(frame_zero_active=False, same_anchor=False)
    _, wrapped = native_height_material_plane_residuals(
        points, names, released, [2.25], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., wrap=True, return_metrics=True)
    assert wrapped['sampleCount'] == 0

    # The pre-fix clamp measured the seam continuation against the released
    # episode's plane instead of failing to belong to it.
    _, clamped = native_height_material_plane_residuals(
        points, names, released, [2.25], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    assert clamped['sampleCount'] == 1

    continuous = _cyclic_tail_tracks(frame_zero_active=True)
    seam_residual, seam_contact = native_height_material_plane_residuals(
        points, names, continuous, [2.25], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., wrap=True, return_metrics=True)
    assert seam_contact['sampleCount'] == 1
    assert float(np.max(np.abs(seam_residual[0, :3]))) >= .04

def _provenance_contact(joint, *, source, **overrides):
    contact = {
        'jointName': joint, 'supportKind': 'foot', 'contactMotion': 'stationary',
        'startFrame': 0, 'endFrame': 1, 'startRatio': 0., 'endRatio': 1.,
        'source': source,
    }
    contact.update(overrides)
    return contact


def test_inferred_source_pose_ankle_does_not_suppress_native_fullsole_rows():
    names = ['left_ankle', 'left_foot']
    tracks = _height_track(anchor_ids=(None, None), starts=(0,), ends=(1,))
    pinned = np.ones((2, len(names)), dtype=bool)

    inferred = _provenance_contact(
        'left_ankle',
        source='source_pose_stationary_ankle_excluding_observed_airborne')
    suppressed = suppress_native_foot_pins(
        pinned, names, tracks,
        support_evidence={'contacts': [inferred]})
    # The native episode owns the foot and the reconstructed ankle position is
    # only a prior, so neither endpoint remains an observed world pin.
    assert not suppressed.any()

    genuine = _provenance_contact(
        'left_ankle', source='observed_foot_ground_anchor',
        supportKind='observed_foot_patch', surfaceKind='ground')
    retained = suppress_native_foot_pins(
        pinned, names, tracks,
        support_evidence={'contacts': [genuine]})
    # A verified observed world ankle anchor is not native-owned and stays.
    assert retained[:, names.index('left_ankle')].all()
    assert not retained[:, names.index('left_foot')].any()


def test_fit_contact_mask_demotes_inferred_ankle_but_keeps_observed_contact():
    from exercise_motion_pkg.sequence_stabilization import (
        contact_mask, fit_contact_mask,
    )

    names = ['left_ankle', 'left_foot']
    payload = {'groundContactMode': 'continuous', 'jointNames': names,
               'frames': [{'joints': {}}, {'joints': {}}]}

    inferred_support = {
        'contacts': [_provenance_contact(
            'left_ankle',
            source='source_pose_stationary_ankle_excluding_observed_airborne')],
    }
    source_mask = contact_mask(payload, names, 2, support_evidence=inferred_support)
    assert source_mask[:, names.index('left_ankle')].all()
    # Source coverage keeps the inferred row; the fit pin mask does not.
    assert not fit_contact_mask(
        payload, names, 2, support_evidence=inferred_support).any()

    observed_support = {
        'contacts': [{
            'jointName': 'left_foot', 'supportKind': 'exact_timed_visual_contact',
            'contactState': 'full_sole', 'contactMotion': 'stationary',
            'surfaceKind': 'ground', '_fitFrameBounds': [0, 1],
            '_fitFrameCount': 2,
        }],
    }
    observed_mask = fit_contact_mask(
        payload, names, 2, support_evidence=observed_support)
    assert observed_mask[:, names.index('left_foot')].all()


def test_inferred_mesh_sole_ground_requires_validated_ground_review(monkeypatch):
    """Inferred mesh grounding needs a validated stationary ground full sole."""
    from exercise_motion_pkg import body_support_observation
    from exercise_motion_pkg.contact_interpolation import (
        _inferred_mesh_sole_ground_eligible,
    )

    answer = {
        'leftFoot': 'stationary_full_sole',
        'leftFootSurface': 'ground',
        'leftFootContactContinuity': 'continuous',
        'leftFootSurfaceMotion': 'stationary',
    }
    monkeypatch.setattr(
        body_support_observation, 'validated_body_support_answer',
        lambda observation: dict(answer))

    evidence = {'bodySupportObservation': {'status': 'observed'}}
    assert _inferred_mesh_sole_ground_eligible(evidence, 'left', 'left_foot') is True

    elevated = dict(evidence, elevatedSupportSurfaces=[{'surface': 'box'}])
    assert _inferred_mesh_sole_ground_eligible(elevated, 'left', 'left_foot') is False

    for field, value in (
            ('leftFoot', 'moving'),
            ('leftFootSurface', 'raised_surface'),
            ('leftFootContactContinuity', 'intermittent'),
            ('leftFootSurfaceMotion', 'sliding')):
        altered = dict(answer)
        altered[field] = value
        monkeypatch.setattr(
            body_support_observation, 'validated_body_support_answer',
            lambda observation, altered=altered: dict(altered))
        assert _inferred_mesh_sole_ground_eligible(
            evidence, 'left', 'left_foot') is False

    monkeypatch.setattr(
        body_support_observation, 'validated_body_support_answer',
        lambda observation: None)
    assert _inferred_mesh_sole_ground_eligible(evidence, 'left', 'left_foot') is False

def test_split_stationary_material_uses_one_reference_and_transport_gauge():
    from exercise_motion_pkg.contact_interpolation import (
        stationary_material_reference_frames, transport_native_material_world_fields,
    )
    tracks = _cyclic_tail_tracks(frame_zero_active=True)
    track = tracks['left']
    base = dict(track['episodes'][0], mode='stationary', regionRole='full_sole',
                targetWorld=[0., 0., 0.])
    first = dict(base, startFrame=0, endFrame=0)
    last = dict(base, startFrame=2, endFrame=2)
    track['episodes'] = [first, last]
    track['active'][1] = False
    track['anchorIds'][1] = None
    rows = stationary_material_reference_frames(track, first, 3)
    np.testing.assert_array_equal(rows, [0, 2])
    np.testing.assert_array_equal(rows, stationary_material_reference_frames(track, last, 3))
    translation = np.array([[0., 0., 0.], [.1, 0., 0.], [.04, 0., 0.]])
    transport_native_material_world_fields(tracks, translation)
    np.testing.assert_allclose(first['targetWorld'], [.02, 0., 0.], atol=1e-12)
    np.testing.assert_allclose(first['targetWorld'], last['targetWorld'], atol=1e-12)
    last['anchorId'] = 'other'
    np.testing.assert_array_equal(
        stationary_material_reference_frames(track, first, 3), [0])


def test_free_foot_clearance_never_lifts_contact_or_seam_frames(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as jp

    count = 6
    encoded = np.zeros((count, 3), dtype=float)
    tracks = {
        'version': 2,
        'left': {
            'active': [True, True, False, False, False, False],
            'directions': [[0., 0., 1.]] * count,
            'sideAxes': [[1., 0., 0.]] * count,
            'anchorIds': [None] * count,
            'episodes': [],
        },
    }
    cursors = np.asarray([0.5, 2.5, 4.5])
    clearance = {'left': np.asarray([-0.005, -0.005, -0.005])}
    monkeypatch.setattr(
        jp, '_native_playback_sole_clearance',
        lambda *args, **kwargs: (cursors, clearance))
    lifted = {}

    def fake_lift(rig, coordinates, side, lifts):
        lifted[side] = sorted(np.flatnonzero(np.asarray(lifts) > 0).tolist())
        return np.asarray(coordinates, dtype=float).copy()

    monkeypatch.setattr(jp, '_lift_free_foot_frames', fake_lift)
    corrected, report = jp._free_foot_playback_clearance(
        None, encoded, tracks, {}, 1.0, 0.0, {}, False,
        limit=0.002, iterations=1)

    # Frames 0/1 are contact-owned; 5 is the loop endpoint. Only interior free
    # frames incident to a penetrated free interval may be lifted.
    assert lifted['left'] == [2, 3, 4]
    assert report['liftedFrameCountBySide'] == {'left': 3, 'right': 0}
    np.testing.assert_array_equal(corrected, encoded)

def test_free_foot_clearance_rejects_a_worsening_lift(monkeypatch):
    """A lift that increases rendered sole penetration must be rejected."""
    from exercise_motion_pkg import joint_plant_initialization as jp

    count = 6
    encoded = np.zeros((count, 3), dtype=float)
    tracks = {
        'version': 2,
        'left': {
            'active': [False] * count,
            'directions': [[0., 0., 1.]] * count,
            'sideAxes': [[1., 0., 0.]] * count,
            'anchorIds': [None] * count,
            'episodes': [],
        },
    }
    cursors = np.asarray([1.5, 3.5])
    calls = {'n': 0}

    def worsening_measurement(*args, **kwargs):
        # The pre-clearance pose penetrates 5 mm; every lifted iterate 10 mm.
        value = -0.005 if calls['n'] == 0 else -0.010
        calls['n'] += 1
        return cursors, {'left': np.full(len(cursors), value)}

    monkeypatch.setattr(jp, '_native_playback_sole_clearance', worsening_measurement)
    monkeypatch.setattr(
        jp, '_lift_free_foot_frames',
        lambda rig, coordinates, side, lifts: np.asarray(coordinates, dtype=float) + 0.01)

    corrected, report = jp._free_foot_playback_clearance(
        None, encoded, tracks, {}, 1.0, 0.0, {}, False,
        limit=0.002, iterations=1)

    assert report['rejectedRegression'] is True
    assert report['finalWorstPenetrationMeters'] > report['baselineWorstPenetrationMeters']
    np.testing.assert_array_equal(corrected, encoded)


def test_fullsole_endpoint_projection_gets_its_own_bounded_window():
    """The owning projection must not inherit an exhausted optimizer clock."""
    from exercise_motion_pkg.controlled_motion import (
        FULLSOLE_ENDPOINT_PROJECTION_SECONDS,
        fullsole_endpoint_projection_schedule,
    )

    now = 1000.0
    deadline, reclaimed = fullsole_endpoint_projection_schedule(
        repair_deadline=now + 12.0, now=now)
    assert reclaimed is False
    assert deadline == now + 12.0

    # The 6.2459 mm failure ran with a 0 s repair window: the TRF silently
    # returned the unprojected iterate. The owner still gets a bounded slice.
    for exhausted in (now, now - 40.0, None):
        deadline, reclaimed = fullsole_endpoint_projection_schedule(
            repair_deadline=exhausted, now=now)
        assert reclaimed is True
        assert deadline == now + FULLSOLE_ENDPOINT_PROJECTION_SECONDS

def test_root_shift_probe_omits_full_material_clock_for_two_frame_slice(monkeypatch):
    """A 2-frame root-shift probe cannot carry the full material-frame clock."""
    import types
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg import rig_playback

    names = [f'j{i}' for i in range(4)]
    rig = types.SimpleNamespace(
        names=names, parents=[-1, 0, 1, 2], order=[0, 1, 2, 3],
        offsets=np.zeros((4, 3)), active=[0, 1, 2, 3],
        material_frames={'referenceCoordinates': np.zeros((9, 3))})
    coords = np.zeros((5, 3 + 3 * len(names)))
    pinned = np.zeros((5, len(names)), dtype=bool)
    pinned[:, 0] = True
    targets = np.zeros((5, len(names), 3))
    seen = {}

    def fake_sample_rig(payload, cursors, *, wrap=False, **kwargs):
        seen['payload'] = payload
        return np.zeros((len(cursors), len(names), 3))

    monkeypatch.setattr(rig_playback, 'sample_rig', fake_sample_rig)
    out = cm._root_shift_failing_playback_intervals(
        coords, rig, pinned, targets, cyclic=False, failing=[0], passes=1)
    assert 'materialFrames' not in seen['payload']
    assert out.shape == coords.shape
    # A full-clock sample still carries the material binding unchanged.
    full = cm._sampling_payload(rig, np.zeros((9, coords.shape[1])))
    assert full['materialFrames'] is rig.material_frames

# --- Unresolved ankle-height relative contract (v1552) -----------------

from exercise_motion_pkg.contact_constraints import (  # noqa: E402
    HEIGHT_CONTRACT_KIND,
    height_only_contact_contract,
    height_only_contract_heights,
    height_only_contract_residuals,
)


def _ankle_relative_evidence(start, end, *, side='left', source=(
        'exact_visual_contact_and_independent_stationary_ankle_height_only'),
        ankle_bounds=None, ankle_motion='stationary'):
    contact = {
        'jointName': f'{side}_foot',
        'supportKind': 'observed_foot_patch',
        'surfaceKind': 'ground',
        'contactState': 'toe_only',
        'contactMotion': 'stationary',
        'verticalOnly': True,
        'worldHeightResolved': False,
        'startFrame': int(start),
        'endFrame': int(end),
    }
    if source is not None:
        contact['source'] = source
    first, last = ankle_bounds if ankle_bounds is not None else (start, end)
    return {
        'contacts': [contact],
        'feet': {side: {
            'jointName': f'{side}_ankle',
            'continuousSupport': False,
            'contactIntervals': [{
                'jointName': f'{side}_ankle',
                'contactMotion': ankle_motion,
                'supportKind': 'foot',
                'startFrame': int(first),
                'endFrame': int(last),
                'sourceStartTimeSec': first / 30.,
                'sourceEndTimeSec': last / 30.,
                'sourceTimeBasis': 'absolute_source_video',
            }],
        }},
    }


def _ankle_points(count=7, *, ankle_y=.1):
    names = ['left_ankle', 'left_foot']
    points = np.zeros((count, len(names), 3), dtype=float)
    points[:, 0, 1] = ankle_y
    points[:, 1, 1] = ankle_y - .12
    points[:, 1, 2] = np.linspace(0., .12, count)
    return names, points


def test_unresolved_height_contract_uses_the_observed_ankle_not_the_foot():
    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)

    contract = height_only_contact_contract(points, evidence, names, floor=-.5)

    assert contract['kind'] == HEIGHT_CONTRACT_KIND
    assert contract['coverage']['absoluteFrameJointCount'] == 0
    ankle = names.index('left_ankle')
    foot = names.index('left_foot')
    assert contract['relativeMask'][1:6, ankle].all()
    assert not contract['relativeMask'][:, foot].any()
    episode = contract['episodes'][0]
    assert episode['observedJoint'] == 'left_ankle'
    assert episode['emittedJoint'] == 'left_foot'
    assert (episode['startFrame'], episode['endFrame']) == (1, 5)
    # The nominal foot joint is never centered independently.
    np.testing.assert_allclose(
        contract['targets'][1:6, foot, 1],
        points[1:6, foot, 1],
    )


@pytest.mark.parametrize('runs,fit_count,expected', [
    ([[12, 56]], 61, [(12, 56)]),
    ([[12, 20], [30, 56]], 61, [(12, 20), (30, 56)]),
    ([], 61, []),
    ([[12, 56]], 101, []),
])
def test_ankle_height_contract_consumes_fit_runs_without_retiming_source(
        runs, fit_count, expected):
    from copy import deepcopy
    from exercise_motion_pkg.contact_constraints import ankle_height_only_stationary_episodes

    names, points = _ankle_points(61)
    evidence = _ankle_relative_evidence(52, 96, ankle_bounds=(12, 56))
    contact = evidence['contacts'][0]
    contact.update(startRatio=.52, endRatio=.96, _fitFrameRuns=runs,
                   _fitFrameCount=fit_count, anchorGroupId='source-foot-52-96')
    # Keep raw source-row identity even when a row expands into several runs.
    evidence['contacts'].insert(0, {'jointName': 'unrelated'})
    interval = evidence['feet']['left']['contactIntervals'][0]
    interval.update(sourceStartTimeSec=52/30., sourceEndTimeSec=96/30.,
                    anchorGroupId='source-ankle-52-96')
    original = deepcopy(evidence)

    episodes, _ = ankle_height_only_stationary_episodes(evidence, names, 61)
    assert [(row['startFrame'], row['endFrame']) for row in episodes] == expected
    for row in episodes:
        assert row['sourceContactIndex'] == 1
        assert row['ankleIntervalIndex'] == 0
        assert row['anchorGroupId'] == 'source-foot-52-96'
        assert row['ankleIntervalAnchorGroupId'] == 'source-ankle-52-96'
        assert row['ankleSourceStartTimeSec'] == 52/30.
        assert row['ankleSourceEndTimeSec'] == 96/30.
    contract = height_only_contact_contract(points, evidence, names, floor=-.5)
    mask = np.zeros(61, dtype=bool)
    for first, last in expected:
        mask[first:last + 1] = True
    np.testing.assert_array_equal(contract['relativeMask'][:, 0], mask)
    assert not contract['absoluteMask'][:, 1].any()
    assert evidence == original


def test_inferred_material_support_cannot_discharge_ankle_height_evidence():
    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)
    anchor = 'inferred-qualified-stationary:left:1:5'
    tracks = {'version': 2, 'left': {
        'active': [False, True, True, True, True, True, False],
        'directions': [[0., 0., 1.]] * 7,
        'sideAxes': [[1., 0., 0.]] * 7,
        'anchorIds': [None] + [anchor] * 5 + [None],
        'episodes': [{
        'anchorId': 'inferred-qualified-stationary:left:1:5',
        'mode': 'stationary', 'startFrame': 1, 'endFrame': 5,
        'targetWorld': [0., 0., 0.],
        'regionRole': 'forefoot',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': 0, 'barycentric': [1., 0., 0.],
        'materialOffsetLocalMeters': [0., 0., .1],
        'referenceLengthMeters': .1,
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
    }]}}
    contract = height_only_contact_contract(
        points, evidence, names, floor=-.5, native_tracks=tracks)
    assert contract['relativeMask'][1:6, names.index('left_ankle')].all()
    bobbing = points.copy()
    bobbing[1:6, names.index('left_ankle'), 1] += [-.006, 0., .006, 0., 0.]
    assert np.abs(height_only_contract_residuals(bobbing, contract)).max() > .002


def test_unresolved_ankle_stationarity_survives_common_placement_and_toe_pitch():
    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)
    contract = height_only_contact_contract(points, evidence, names, floor=-.5)
    baseline = height_only_contract_residuals(points, contract)
    assert np.abs(baseline).max() == 0.

    # A legitimate common translation must cancel out of the relative gate.
    translated = points.copy()
    translated[:, :, 1] += .035
    np.testing.assert_allclose(
        height_only_contract_residuals(translated, contract), baseline, atol=1e-12)

    # Rotating/pitching the foot changes toe height without disturbing the
    # independently observed ankle stationarity.
    pitched = points.copy()
    pitched[1:6, names.index('left_foot'), 1] += np.linspace(-.02, .02, 5)
    np.testing.assert_allclose(
        height_only_contract_residuals(pitched, contract), baseline, atol=1e-12)


def test_unresolved_ankle_bobbing_is_rejected_while_pairwise_range_is_allowed():
    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)
    contract = height_only_contact_contract(points, evidence, names, floor=-.5)
    ankle = names.index('left_ankle')

    # 2 mm deviation from the one shared episode height is the unchanged bound;
    # the resulting pairwise range may legitimately reach 4 mm.
    allowed = points.copy()
    allowed[1:6, ankle, 1] += np.array([-.002, .002, 0., 0., 0.])
    assert np.abs(height_only_contract_residuals(allowed, contract)).max() <= .002 + 1e-12

    bobbing = points.copy()
    bobbing[1:6, ankle, 1] += np.array([-.006, 0., .006, 0., 0.])
    assert np.abs(height_only_contract_residuals(bobbing, contract)).max() > .002


def test_unresolved_ankle_episode_is_not_split_by_native_foot_ownership(monkeypatch):
    from exercise_motion_pkg import contact_interpolation

    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)

    def fake_suppress(mask, _names, _tracks, **_kwargs):
        result = np.asarray(mask, dtype=bool).copy()
        result[3, _names.index('left_foot')] = False
        return result

    monkeypatch.setattr(contact_interpolation, 'suppress_native_foot_pins', fake_suppress)
    contract = height_only_contact_contract(
        points, evidence, names, native_tracks={'version': 2})

    ankle = names.index('left_ankle')
    # Identity precedes suppression: the whole 1..5 ankle episode remains one
    # contract even where native material owns the nominal foot row.
    assert contract['relativeMask'][1:6, ankle].all()
    assert contract['coverage']['measuredEpisodeCount'] == 1


def test_resolved_world_height_anchor_still_rejects_a_common_shift():
    names = ['left_ankle', 'left_foot']
    points = np.zeros((7, len(names), 3), dtype=float)
    points[:, 0, 1] = .1
    points[:, 1, 1] = 0.
    evidence = {'contacts': [{
        'jointName': 'left_foot',
        'supportKind': 'observed_foot_patch',
        'surfaceKind': 'ground',
        'contactState': 'toe_only',
        'contactMotion': 'stationary',
        'verticalOnly': True,
        'startFrame': 1,
        'endFrame': 5,
    }]}
    contract = height_only_contact_contract(points, evidence, names, floor=0.)

    assert contract['absoluteMask'][1:6, names.index('left_foot')].all()
    assert not contract['relativeMask'].any()
    assert np.abs(height_only_contract_residuals(points, contract)).max() == 0.
    shifted = points.copy()
    shifted[:, :, 1] += .005
    assert np.abs(height_only_contract_residuals(shifted, contract)).max() > .002


def test_singleton_or_generic_false_height_rows_do_not_pass_vacuously():
    names, points = _ankle_points()
    singleton = _ankle_relative_evidence(3, 3)
    contract = height_only_contact_contract(points, singleton, names, floor=-.5)
    assert contract['available'] is False
    assert contract['coverage']['singletonEpisodeCount'] == 1
    assert not contract['relativeMask'].any()

    generic = _ankle_relative_evidence(1, 5, source=None)
    generic_contract = height_only_contact_contract(points, generic, names, floor=-.5)
    assert generic_contract['available'] is False
    assert generic_contract['coverage']['unmatchedContactCount'] == 1
    assert 'no_explicit_stationary_ankle_source' in (
        generic_contract['coverage']['unmatchedReasons'])
    assert not generic_contract['relativeMask'].any()

def test_projection_uses_one_shared_ankle_height_and_leaves_the_toe_free():
    from exercise_motion_pkg.contact_constraints import (
        height_only_contract_projection_targets,
    )

    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)
    ankle = names.index('left_ankle')
    foot = names.index('left_foot')
    points[1:6, ankle, 1] += np.array([-.004, -.002, 0., .002, .004])
    contract = height_only_contact_contract(points, evidence, names, floor=-.5)

    targets = height_only_contract_projection_targets(points, contract)
    shared = targets[1:6, ankle, 1]
    np.testing.assert_allclose(shared, shared[0], atol=1e-12)
    assert abs(shared[0] - points[1:6, ankle, 1].mean()) < 1e-12
    # The nominal foot/toe target is untouched, so pivot pitch stays free.
    np.testing.assert_allclose(targets[1:6, foot, 1], points[1:6, foot, 1])

def test_relative_ankle_contract_does_not_clear_the_independent_shoe_gate():
    from exercise_motion_pkg.foot_geometry import validate_material_shoes

    fixture = json.loads((Path(__file__).parent / 'fixtures'
                          / 'sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    pose = np.asarray([fixture['joints'][name] for name in names], dtype=float)
    pose[:, 1] += 1.2
    ankle = names.index('left_ankle')
    toe = names.index('left_foot')
    pose[ankle] = [pose[ankle, 0], .12, pose[ankle, 2]]
    pose[toe] = [pose[ankle, 0] + .021, .001, pose[ankle, 2]]
    points = np.tile(pose, (2, 1, 1))
    joints = dict(zip(names, pose.tolist()))
    evidence = _ankle_relative_evidence(0, 1)
    payload = {
        'frames': [{'timeSec': i / 30., 'joints': joints} for i in range(2)],
        'jointNames': names,
        'renderFloorY': 0.,
        'footRestPitchRadians': {},
        'loop': {'enabled': False},
        'sourceFootSupportEvidence': evidence,
    }

    contract = height_only_contact_contract(points, evidence, names, floor=0.)
    assert contract['relativeMask'][0:2, ankle].any()

    # The relative ankle contract is a height nuisance only.  The actual
    # oriented shoe still penetrates the floor and must keep failing.
    shoes = validate_material_shoes(
        payload, points, np.array([0., 1.]), floor_limit=.002, contact_limit=.002)
    assert shoes['passed'] is False
    assert shoes['maximumSurfacePenetrationMeters'] > .002


def test_final_pose_contract_exposes_one_shared_episode_scalar():
    from exercise_motion_pkg.contact_constraints import (
        HEIGHT_CONTRACT_EVALUATION,
        HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE,
        height_only_contract_sample_residuals,
    )

    names, points = _ankle_points()
    evidence = _ankle_relative_evidence(1, 5)
    contract = height_only_contact_contract(points, evidence, names, floor=-.5)
    assert contract['version'] == HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE
    assert contract['evaluation'] == HEIGHT_CONTRACT_EVALUATION

    # A non-key sample array must reuse the keyframe scalar instead of
    # re-centering its own subset.
    heights = height_only_contract_heights(points, contract)
    samples = points[1:6].copy()
    episode_ids = np.full(samples.shape[:2], -1, dtype=int)
    episode_ids[:, names.index('left_ankle')] = 0
    active = np.zeros(samples.shape[:2], dtype=bool)
    active[:, names.index('left_ankle')] = True
    baseline = height_only_contract_sample_residuals(
        samples, contract, heights, episode_ids=episode_ids, active=active)
    assert np.abs(baseline).max() == 0.

    translated = samples.copy()
    translated[:, names.index('left_ankle'), 1] += .02
    shifted_heights = {key: value + .02 for key, value in heights.items()}
    np.testing.assert_allclose(
        height_only_contract_sample_residuals(
            translated, contract, shifted_heights,
            episode_ids=episode_ids, active=active),
        baseline, atol=1e-12)

    bobbing = samples.copy()
    bobbing[:, names.index('left_ankle'), 1] += np.array([-.006, 0., .006, 0., 0.])
    assert np.abs(height_only_contract_sample_residuals(
        bobbing, contract, heights,
        episode_ids=episode_ids, active=active)).max() > .002

    # Toe articulation is independent of ankle stationarity.
    pitched = samples.copy()
    pitched[:, names.index('left_foot'), 1] += np.linspace(-.01, .01, len(samples))
    np.testing.assert_allclose(
        height_only_contract_sample_residuals(
            pitched, contract, heights,
            episode_ids=episode_ids, active=active),
        baseline, atol=1e-12)


def _load_native_geometry():
    return json.loads((Path(__file__).parent / 'fixtures'
                       / 'native_foot_geometry_v1.json').read_text())['reference']


def _sole_binding(geometry, ankle, foot, side_axis, role='forefoot'):
    """Exact triangle/barycentric binding plus its compact local offset cache."""
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame

    triangles = shoe_triangles()
    triangle_index = 11
    barycentric = np.asarray([.2, .3, .5])
    mesh = shoe_vertices(ankle, foot, side_axis, None, 1.,
                         native_geometry=geometry['sides']['left'])
    point = barycentric @ mesh[triangles[triangle_index]]
    forward, lateral, up, length = native_foot_bone_frame(
        np.asarray(ankle)[None], np.asarray(foot)[None], np.asarray(side_axis)[None])
    reference = float(np.asarray(length).reshape(-1)[0])
    delta = point - ankle
    local = np.asarray([float(delta @ forward[0]), float(delta @ lateral[0]),
                        float(delta @ up[0])])
    return triangle_index, barycentric, local, reference


def _rolling_track(geometry, ankle, foot, side_axis, plane, *, interval_id,
                   role='forefoot', count=2):
    triangle_index, barycentric, local, reference = _sole_binding(
        geometry, ankle, foot, side_axis, role)
    episodes = [{
        'startFrame': index, 'endFrame': index,
        'anchorId': f'native-material:left:{index}:{index}',
        'regionRole': role, 'mode': 'verticalOnly',
        'primitiveId': 'wearShoe:left_ankle->left_foot',
        'triangleIndex': triangle_index, 'barycentric': barycentric.tolist(),
        'materialOffsetLocalMeters': local.tolist(),
        'referenceLengthMeters': reference,
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': float(plane),
    } for index in range(count)]
    if interval_id is not None:
        for episode in episodes:
            episode['supportIntervalId'] = interval_id
    direction = np.asarray(foot, dtype=float) - np.asarray(ankle, dtype=float)
    direction /= np.linalg.norm(direction)
    return {
        'version': 2,
        'left': {
            'active': [True] * count,
            'directions': [direction.tolist()] * count,
            'sideAxes': [np.asarray(side_axis).tolist()] * count,
            'anchorIds': [None] * count,
            'episodes': episodes,
        },
    }


def test_evidence_qualified_adjacent_singletons_measure_fractional_sole():
    """Adjacent qualified rolling keys own the fractional sample between them."""
    geometry = _load_native_geometry()
    ankle = np.asarray([0., .01, 0.])
    foot = np.asarray([.134302, .01, 0.])
    side_axis = np.asarray([0., 0., 1.])
    from exercise_motion_pkg.contact_interpolation import (
        native_lowest_admissible_sole_point)
    lowest, _ = native_lowest_admissible_sole_point(
        ankle, foot, side_axis,
        {'surfaceNormal': [0., 1., 0.], 'regionRole': 'forefoot'},
        geometry['sides']['left'], 1.)
    plane = float(lowest[1]) - .01
    names = ['left_ankle', 'left_foot']
    points = np.asarray([[ankle, foot]])
    side_axes = {'left': np.asarray([side_axis])}

    qualified = _rolling_track(geometry, ankle, foot, side_axis, plane,
                               interval_id='interval-a')
    residual, metrics = native_height_material_plane_residuals(
        points, names, qualified, [.5], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    assert metrics['sampleCount'] == 1
    np.testing.assert_allclose(residual[0], [0., .01, 0.], atol=1e-9)

    # Same singleton endpoints without interval evidence stay unqualified; the
    # stored keys alone must not be treated as continuous rolling support.
    unqualified = _rolling_track(geometry, ankle, foot, side_axis, plane,
                                 interval_id=None)
    _, unqualified_metrics = native_height_material_plane_residuals(
        points, names, unqualified, [.5], side_axes=side_axes,
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    assert unqualified_metrics['sampleCount'] == 0
    _, stored_metrics = native_height_material_plane_residuals(
        np.repeat(points, 2, axis=0), names, unqualified, [0., 1.],
        side_axes={'left': np.repeat(side_axes['left'], 2, axis=0)},
        native_geometry=geometry, foot_scale=1., return_metrics=True)
    from exercise_motion_pkg.rig_playback import _native_height_grid_coverage

    assert _native_height_grid_coverage(stored_metrics, unqualified_metrics, shifted=True) == (
        True, 'no_owned_rows')
    assert not _native_height_grid_coverage(
        stored_metrics, unqualified_metrics, shifted=False)[0]
    assert not _native_height_grid_coverage(
        unqualified_metrics, unqualified_metrics, shifted=True)[0]
    assert _native_height_grid_coverage(stored_metrics, metrics, shifted=True) == (
        True, 'complete')
    assert _native_height_grid_coverage(
        stored_metrics, {**metrics, 'available': False, 'sampleCount': 0}, shifted=True) == (
        False, 'missing')

    rig_names = ['left_hip', 'left_knee', 'left_ankle', 'left_foot']
    rig_points = np.asarray([[np.asarray([0., .8, 0.]), np.asarray([.1, .4, 0.]),
                              ankle, foot]])
    offsets = np.asarray([[0., 0., 0.], [0., -.4, 0.], [0., -.4, 0.],
                          [0., 0., .134302]])

    playback, playback_metrics = native_material_playback_residuals(
        rig_points, rig_names, offsets, qualified, [.5],
        native_geometry=geometry, foot_scale=1.,
        fractional_side_axes={'left': np.asarray([side_axis])},
        return_metrics=True)
    assert playback_metrics['sampleCount'] == 1
    np.testing.assert_allclose(playback[0], [0., .01, 0.], atol=1e-9)

    _, playback_unqualified = native_material_playback_residuals(
        rig_points, rig_names, offsets, unqualified, [.5],
        native_geometry=geometry, foot_scale=1.,
        fractional_side_axes={'left': np.asarray([side_axis])},
        return_metrics=True)
    assert playback_unqualified['sampleCount'] == 0


def test_sparse_unknown_and_airborne_gaps_do_not_bridge_rolling_interval():
    from exercise_motion_pkg.contact_interpolation import (
        _native_visible_rolling_interval_ids)

    def evidence(states, mapping):
        return {'sourceVideoSha256': 'digest', 'visibleContactSupport': {
            'verification': {'passed': True}, 'sourceVideoSha256': 'digest',
            'states': {'left': states}, 'fitFrameStateIndices': mapping}}

    continuous = _native_visible_rolling_interval_ids(
        evidence('GGG', [0, 1, 2]), 'left', 3)
    assert continuous[0] == continuous[1] == continuous[2] is not None

    # Two fit frames map across an observable but unknown native state: the
    # adjacent stored keys must not be joined into one interval.
    unknown_gap = _native_visible_rolling_interval_ids(
        evidence('GUG', [0, 2]), 'left', 2)
    assert unknown_gap == [None, None]

    airborne_gap = _native_visible_rolling_interval_ids(
        evidence('GAG', [0, 2]), 'left', 2)
    assert airborne_gap == [None, None]

    # A verified but non-monotonic mapping is unresolved rather than bridged.
    non_monotonic = _native_visible_rolling_interval_ids(
        evidence('GG', [1, 0]), 'left', 2)
    assert non_monotonic == [None, None]


def test_visible_contact_binder_stamps_only_continuous_visible_runs():
    from exercise_motion_pkg.contact_interpolation import (
        build_native_foot_contact_tracks)

    geometry = _load_native_geometry()
    names = ['left_hip', 'right_hip', 'left_knee', 'left_ankle', 'left_foot']
    ankle = np.asarray([0., .01, 0.])
    foot = np.asarray([.134302, .01, 0.])
    base = np.asarray([[0., .8, 0.], [.2, .8, 0.], [.1, .4, 0.], ankle, foot])
    points = np.tile(base, (2, 1, 1))
    pinned = np.zeros((2, len(names)), dtype=bool)
    pinned[:, names.index('left_foot')] = True
    side_axes = {'left': np.tile([0., 0., 1.], (2, 1))}
    digest = 'digest'

    def visible(index):
        return {
            'jointName': 'left_foot', 'supportKind': 'observed_visible_contact',
            'contactState': 'full_sole', 'contactMotion': 'rolling',
            'surfaceKind': 'ground', 'verticalOnly': True,
            'startFrame': index, 'endFrame': index,
            '_fitFrameBounds': [index, index], '_fitFrameCount': 2,
            'sourceVideoSha256': digest,
            'visibleContactState': 'grounded_lowest_surface',
            'visibleContactSource': 'verified_source_video_pixels',
        }

    def evidence(states, mapping):
        return {
            'sourceVideoSha256': digest,
            'contacts': [visible(0), visible(1)],
            'bodySupport': {'status': 'confirmed', 'coplanarGroups': [{
                'joints': ['left_foot'], 'normal': [0., 1., 0.],
                'planeOffsetMeters': 0.}]},
            'visibleContactSupport': {
                'verification': {'passed': True}, 'sourceVideoSha256': digest,
                'frameCount': 2, 'states': {'left': states},
                'fitFrameStateIndices': mapping,
            },
        }

    continuous, _ = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, side_axes,
        evidence('GG', [0, 1]), geometry, floor=0.)
    ids = [episode.get('supportIntervalId')
           for episode in continuous['left']['episodes']]
    assert ids and all(value == ids[0] and value for value in ids)

    split, _ = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, side_axes,
        evidence('GAG', [0, 2]), geometry, floor=0.)
    assert all(episode.get('supportIntervalId') is None
               for episode in split['left']['episodes'])


def _rolling_sampling_case(ankle, foot, side_axis):
    geometry = _load_native_geometry()
    from exercise_motion_pkg.contact_interpolation import (
        native_lowest_admissible_sole_point)
    lowest, _ = native_lowest_admissible_sole_point(
        ankle, foot, side_axis,
        {'surfaceNormal': [0., 1., 0.], 'regionRole': 'forefoot'},
        geometry['sides']['left'], 1.)
    plane = float(lowest[1]) - .01
    track = _rolling_track(geometry, ankle, foot, side_axis, plane,
                           interval_id='interval-a')
    names = ['left_hip', 'left_knee', 'left_ankle', 'left_foot']
    hip = np.asarray([0., .6, 0.])
    knee = np.asarray([.1, .2, 0.])
    offsets = np.asarray([[0., 0., 0.], knee - hip, np.asarray(ankle) - knee,
                          np.asarray(foot) - np.asarray(ankle)])
    rig = {'jointNames': names, 'coordinates': np.zeros((2, 3)),
           'offsets': offsets, 'contactFootTracks': track}
    points = np.asarray([[hip, knee, np.asarray(ankle), np.asarray(foot)]])
    return geometry, rig, points, plane


def test_toe_pivot_preserves_orientation_and_whole_sole_clearance():
    ankle = np.asarray([0., .02, 0.])
    foot = np.asarray([.12, -.005, 0.])  # toe pitched down
    side_axis = np.asarray([0., 0., 1.])
    geometry, rig, points, plane = _rolling_sampling_case(ankle, foot, side_axis)
    from exercise_motion_pkg.contact_interpolation import sample_contact_foot_tracks

    sampled, axes = sample_contact_foot_tracks(
        rig, [.5], points, native_foot_geometry=geometry, foot_scale=1.,
        return_side_axes=True)
    direction = sampled[0, 3] - sampled[0, 2]
    raw_direction = foot - ankle
    np.testing.assert_allclose(
        direction / np.linalg.norm(direction),
        raw_direction / np.linalg.norm(raw_direction), atol=1e-9)
    mesh = shoe_vertices(sampled[0, 2], sampled[0, 3], axes['left'][0], None, 1.,
                         native_geometry=geometry['sides']['left'])
    assert float(np.min(mesh[:, 1])) >= plane - 1e-8
    assert abs(float(np.min(mesh[:, 1])) - plane) <= 1e-8
    # The heel is not flattened onto the plane by a toe pivot.
    assert float(np.max(mesh[:, 1])) > plane + .02


def test_lateral_tilt_uses_the_lowest_sole_edge_and_clears_the_whole_shoe():
    ankle = np.asarray([0., .02, 0.])
    foot = np.asarray([.134302, .02, 0.])
    side_axis = np.asarray([.35, 0., .9367])  # rolled onto one sole edge
    geometry, rig, points, plane = _rolling_sampling_case(ankle, foot, side_axis)
    from exercise_motion_pkg.contact_interpolation import sample_contact_foot_tracks

    sampled, axes = sample_contact_foot_tracks(
        rig, [.5], points, native_foot_geometry=geometry, foot_scale=1.,
        return_side_axes=True)
    mesh = shoe_vertices(sampled[0, 2], sampled[0, 3], axes['left'][0], None, 1.,
                         native_geometry=geometry['sides']['left'])
    assert float(np.min(mesh[:, 1])) >= plane - 1e-8
    assert abs(float(np.min(mesh[:, 1])) - plane) <= 1e-8


def test_rolling_interval_does_not_bridge_an_unverified_seam():
    from exercise_motion_pkg.contact_interpolation import (
        _native_interval_contact_mask, native_rolling_interval_continues,
        _validated_native_side_track)

    plane = {'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.}
    first = {'startFrame': 1, 'endFrame': 1, 'mode': 'verticalOnly',
             'supportIntervalId': 'same', **plane}
    last = {'startFrame': 0, 'endFrame': 0, 'mode': 'verticalOnly',
            'supportIntervalId': 'same', **plane}
    assert not native_rolling_interval_continues(first, last)
    mask = _native_interval_contact_mask(
        np.asarray([True]), np.asarray([True]), np.asarray([1]), np.asarray([0]),
        {1: first, 0: last}, [None, None])
    assert not mask[0]

    adjacent = {'startFrame': 1, 'endFrame': 1, 'mode': 'verticalOnly',
                'supportIntervalId': 'same', **plane}
    zero = {'startFrame': 0, 'endFrame': 0, 'mode': 'verticalOnly',
            'supportIntervalId': 'same', **plane}
    assert native_rolling_interval_continues(zero, adjacent)

    stationary = {'startFrame': 0, 'endFrame': 1, 'anchorId': 'a',
                  'regionRole': 'full_sole', 'mode': 'stationary',
                  'primitiveId': 'wearShoe:left_ankle->left_foot',
                  'triangleIndex': 0, 'barycentric': [1., 0., 0.],
                  'materialOffsetLocalMeters': [0., 0., 0.],
                  'referenceLengthMeters': .1, 'targetWorld': [0., 0., 0.],
                  'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': 0.,
                  'supportIntervalId': 'not-allowed'}
    track = {'active': [True, True], 'directions': [[0., 0., 1.]] * 2,
             'sideAxes': [[1., 0., 0.]] * 2, 'anchorIds': ['a', 'a'],
             'episodes': [stationary]}
    import pytest as _pytest
    with _pytest.raises(ValueError, match='support interval identity'):
        _validated_native_side_track(track, 2, 'left')


def test_production_sample_rig_owns_fractional_rolling_interval():
    from exercise_motion_pkg.rig_playback import sample_rig

    ankle = np.asarray([0., .02, 0.])
    foot = np.asarray([.134302, .02, 0.])
    side_axis = np.asarray([0., 0., 1.])
    geometry, _, _, plane = _rolling_sampling_case(ankle, foot, side_axis)
    hip = np.asarray([0., .6, 0.])
    knee = np.asarray([.1, .2, 0.])
    names = ['left_hip', 'left_knee', 'left_ankle', 'left_foot']
    offsets = np.asarray([[0., 0., 0.], knee - hip, ankle - knee, foot - ankle])

    def rig(interval_id):
        return {
            'jointNames': names, 'parents': [-1, 0, 1, 2], 'order': [0, 1, 2, 3],
            'rotationJointNames': [], 'offsets': offsets,
            'coordinates': np.tile(hip, (2, 1)),
            'contactFootTracks': _rolling_track(
                geometry, ankle, foot, side_axis, plane, interval_id=interval_id),
            'interpolation': 'linear',
        }

    sampled = sample_rig(rig('interval-a'), [.5],
                         native_foot_geometry=geometry, foot_scale=1.)
    mesh = shoe_vertices(sampled[0, 2], sampled[0, 3], side_axis, None, 1.,
                         native_geometry=geometry['sides']['left'])
    assert float(np.min(mesh[:, 1])) == pytest.approx(plane, abs=1e-9)

    unqualified = sample_rig(rig(None), [.5],
                             native_foot_geometry=geometry, foot_scale=1.)
    np.testing.assert_allclose(unqualified[0, 2], ankle, atol=1e-12)
    np.testing.assert_allclose(unqualified[0, 3], foot, atol=1e-12)


def test_optimizer_material_residuals_share_rolling_fractional_sole():
    from exercise_motion_pkg.support_geometry import (
        _native_foot_material_contact_residuals)

    ankle = np.asarray([0., .01, 0.])
    foot = np.asarray([.134302, .01, 0.])
    side_axis = np.asarray([0., 0., 1.])
    geometry, _, _, plane = _rolling_sampling_case(ankle, foot, side_axis)
    names = ['left_ankle', 'left_foot']
    points = np.asarray([[ankle, foot]])

    def residuals(interval_id):
        track = _rolling_track(geometry, ankle, foot, side_axis, plane,
                               interval_id=interval_id)['left']
        evidence = {'nativeFootGeometry': geometry, '_nativeFootScale': 1.,
                    '_nativeFootMaterialTracks': {'version': 2, 'left': track}}
        return _native_foot_material_contact_residuals(
            points, names, evidence, frame_positions=np.asarray([.5]))[0]

    measured = residuals('interval-a')
    assert measured.shape[0] == 1
    assert abs(float(measured[0, 0]) - .01) <= 1e-9
    # The whole-shoe penetration row must not hide a lowered heel.
    assert float(measured[0, 1]) <= 1e-9

    unqualified = residuals(None)
    assert float(np.max(np.abs(unqualified), initial=0.)) <= 1e-12
