"""Focused equivalence tests for batched native shoe geometry reuse.

The production residuals used to rebuild a calibrated shoe once per active
sample even though the support residual already owned a batched shoe array.
These tests pin the retained run23 coordinates (rolling interval boundaries
included) and prove that the batched paths reproduce the unchanged scalar
primitives for residuals, derivatives, region clipping and triangle ties.
"""

import json
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg import contact_interpolation as ci
from exercise_motion_pkg import foot_geometry
from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals
from exercise_motion_pkg.rig_playback import decode_rig, sample_rig_coordinates
from exercise_motion_pkg.support_geometry import _native_foot_material_contact_residuals

FIXTURE = Path(__file__).parent / 'fixtures/native_material_run23_retained.json'


def _fixture():
    payload = json.loads(FIXTURE.read_text(encoding='utf-8'))
    rig = {key: payload[key] for key in (
        'jointNames', 'parents', 'order', 'rotationJointNames',
        'interpolation', 'offsets', 'coordinates')}
    rig['offsets'] = np.asarray(rig['offsets'], dtype=float)
    points = decode_rig(rig, np.asarray(rig['coordinates'], dtype=float))
    evidence = {
        '_nativeFootMaterialTracks': payload['contactFootTracks'],
        'nativeFootGeometry': payload['nativeFootGeometry'],
        '_nativeFootScale': payload['footScale'],
    }
    return payload, rig, points, evidence


def _rolling_side_samples(points, names, tracks, side, frame):
    ankle_i, foot_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
    ankle, foot = points[frame, ankle_i], points[frame, foot_i]
    vector = foot - ankle
    forward = vector / np.linalg.norm(vector)
    axis = np.asarray(tracks[side]['sideAxes'][frame], dtype=float)
    lateral = axis - forward * np.dot(axis, forward)
    lateral /= np.linalg.norm(lateral)
    return ankle, foot, lateral


def _counting_shoe(monkeypatch):
    calls = []
    original = getattr(foot_geometry.shoe_vertices, '_counting_original',
                       foot_geometry.shoe_vertices)

    def counting(*args, **kwargs):
        calls.append(int(np.asarray(args[0]).reshape(-1, 3).shape[0]))
        return original(*args, **kwargs)

    counting._counting_original = original
    monkeypatch.setattr(foot_geometry, 'shoe_vertices', counting)
    return calls


def _scalar_lowest_shim(monkeypatch):
    original = getattr(ci._native_lowest_admissible_sole_points,
                       '_scalar_original',
                       ci._native_lowest_admissible_sole_points)

    def shim(ankles, toes, side_axes, normals, roles, side_geometry, foot_scale,
             *, mesh=None):
        out = np.empty((len(roles), 3), dtype=float)
        for index in range(len(roles)):
            out[index], _ = original(
                ankles[index:index + 1], toes[index:index + 1],
                side_axes[index:index + 1], normals[index:index + 1],
                [roles[index]], side_geometry, foot_scale)
        return out, np.asarray(normals)

    shim._scalar_original = original
    monkeypatch.setattr(ci, '_native_lowest_admissible_sole_points', shim)


def test_support_rolling_residuals_reuse_side_mesh_and_match_scalar(monkeypatch):
    payload, rig, points, evidence = _fixture()
    names, tracks = payload['jointNames'], payload['contactFootTracks']
    positions = np.arange(len(points), dtype=float)
    baseline, errors = _native_foot_material_contact_residuals(
        points, names, evidence, frame_positions=positions)
    assert errors == []

    calls = _counting_shoe(monkeypatch)
    batched, errors = _native_foot_material_contact_residuals(
        points, names, evidence, frame_positions=positions)
    assert errors == []
    np.testing.assert_array_equal(batched, baseline)
    # One batched shoe array per episode; the per-sample lowest-point queries
    # reuse those vertices instead of rebuilding a shoe per sample.
    episode_count = sum(len(tracks[side]['episodes']) for side in ('left', 'right'))
    assert len(calls) == episode_count
    batched_call_count = len(calls)

    def evaluate(values, axes=None):
        return _native_foot_material_contact_residuals(
            values, names, evidence, frame_positions=positions,
            side_axes_override=axes)[0]

    step = 1e-6
    point_direction = np.random.default_rng(7).normal(size=points.shape)
    batched_point_derivative = (
        evaluate(points + step * point_direction)
        - evaluate(points - step * point_direction)) / (2. * step)
    axes_override = {side: np.asarray(tracks[side]['sideAxes'], dtype=float)
                     for side in ('left', 'right')}
    axis_direction = np.random.default_rng(8).normal(
        size=axes_override['left'].shape)
    plus_axes = {'left': axes_override['left'] + step * axis_direction,
                 'right': axes_override['right']}
    minus_axes = {'left': axes_override['left'] - step * axis_direction,
                  'right': axes_override['right']}
    batched_axis_derivative = (
        evaluate(points, plus_axes) - evaluate(points, minus_axes)) / (2. * step)

    _scalar_lowest_shim(monkeypatch)
    scalar_calls = _counting_shoe(monkeypatch)
    scalar, errors = _native_foot_material_contact_residuals(
        points, names, evidence, frame_positions=positions)
    assert errors == []
    np.testing.assert_array_equal(scalar, baseline)
    # The scalar primitive rebuilt a shoe again for every active rolling sample.
    assert len(scalar_calls) > batched_call_count

    # Complete residual derivative equivalence in retained-coordinate and
    # side-axis directions, including rolling interval boundaries.
    scalar_point_derivative = (
        evaluate(points + step * point_direction)
        - evaluate(points - step * point_direction)) / (2. * step)
    np.testing.assert_allclose(batched_point_derivative, scalar_point_derivative,
                               rtol=1e-9, atol=1e-9)
    scalar_axis_derivative = (
        evaluate(points, plus_axes) - evaluate(points, minus_axes)) / (2. * step)
    np.testing.assert_allclose(batched_axis_derivative, scalar_axis_derivative,
                               rtol=1e-9, atol=1e-9)


@pytest.mark.parametrize('role', ['full_sole', 'forefoot', 'heel'])
def test_batched_sole_helper_reuses_mesh_and_preserves_region_clipping(
        monkeypatch, role):
    payload, rig, points, evidence = _fixture()
    names, tracks = payload['jointNames'], payload['contactFootTracks']
    # A rolling interval boundary sample for the right foot.
    frame = 40
    ankle, foot, lateral = _rolling_side_samples(points, names, tracks, 'right', frame)
    geometry = payload['nativeFootGeometry']['sides']['right']
    scale = payload['footScale']
    normal = np.array([0., 1., 0.])
    mesh = foot_geometry.shoe_vertices(
        ankle[None], foot[None], lateral[None], None, scale,
        native_geometry=geometry)

    from exercise_motion_pkg.contact_interpolation import (
        _native_lowest_admissible_sole_points,
        native_lowest_admissible_sole_point,
    )
    reused, returned_normal = _native_lowest_admissible_sole_points(
        ankle[None], foot[None], lateral[None], normal[None], [role],
        geometry, scale, mesh=mesh)
    rebuilt, _ = _native_lowest_admissible_sole_points(
        ankle[None], foot[None], lateral[None], normal[None], [role],
        geometry, scale)
    episode = {'surfaceNormal': normal, 'regionRole': role}
    scalar, _ = native_lowest_admissible_sole_point(
        ankle, foot, lateral, episode, geometry, scale)
    np.testing.assert_array_equal(reused, rebuilt)
    np.testing.assert_array_equal(reused[0], scalar)
    np.testing.assert_array_equal(returned_normal, normal[None])


def _playback_cursors(points):
    return np.arange(0., len(points) - 1. + .25 + 1e-12, .25)


def test_playback_rolling_residuals_match_scalar_residual_and_derivative(monkeypatch):
    payload, rig, points, evidence = _fixture()
    names, tracks = payload['jointNames'], payload['contactFootTracks']
    cursors = _playback_cursors(points)
    sampled = decode_rig(rig, sample_rig_coordinates(rig, cursors, wrap=False))
    key_axes = {
        side: np.asarray(tracks[side]['sideAxes'], dtype=float)[
            np.clip(np.rint(cursors).astype(int), 0,
                    len(tracks[side]['active']) - 1)]
        for side in ('left', 'right')}

    def evaluate(values, axes):
        return native_material_playback_residuals(
            values, names, rig['offsets'], tracks, cursors, wrap=False,
            key_side_axes=axes, native_geometry=payload['nativeFootGeometry'],
            foot_scale=payload['footScale'])

    calls = _counting_shoe(monkeypatch)
    baseline = evaluate(sampled, key_axes)
    assert np.any(baseline)
    # Per side: one key-geometry batch plus one rolling batch.
    assert len(calls) == 4
    batched_call_count = len(calls)

    direction = np.random.default_rng(11).normal(size=sampled.shape)
    step = 1e-6
    batched_derivative = (evaluate(sampled + step * direction, key_axes)
                          - evaluate(sampled - step * direction, key_axes)) / (2. * step)

    # Replace each batched helper with the unchanged scalar primitive.
    def pose_shim(ankles, toes, side_axes, episodes, bone_length):
        return np.stack([
            ci._native_pose_material_point(a, t, x, episode, bone_length)
            for a, t, x, episode in zip(ankles, toes, side_axes, episodes)])

    def material_shim(ankles, toes, side_axes, episodes, side_geometry, foot_scale):
        return np.stack([
            ci._native_material_point(a, t, x, episode, side_geometry, foot_scale)
            for a, t, x, episode in zip(ankles, toes, side_axes, episodes)])

    monkeypatch.setattr(ci, '_native_material_points_at_poses', material_shim)
    monkeypatch.setattr(ci, '_native_pose_material_points', pose_shim)
    _scalar_lowest_shim(monkeypatch)
    scalar_calls = _counting_shoe(monkeypatch)
    scalar_baseline = evaluate(sampled, key_axes)
    np.testing.assert_array_equal(scalar_baseline, baseline)
    assert len(scalar_calls) > batched_call_count

    scalar_derivative = (evaluate(sampled + step * direction, key_axes)
                         - evaluate(sampled - step * direction, key_axes)) / (2. * step)
    np.testing.assert_allclose(batched_derivative, scalar_derivative,
                               rtol=1e-9, atol=1e-9)


def test_playback_pose_frame_residuals_match_scalar_primitive(monkeypatch):
    payload, rig, points, evidence = _fixture()
    names = payload['jointNames']
    frame_count = 8
    base_episode = deepcopy(payload['contactFootTracks']['left']['episodes'][0])
    base_episode.update({'startFrame': 0, 'endFrame': frame_count - 1,
                         'anchorId': 'stationary-run23', 'mode': 'stationary',
                         'targetWorld': points[0, names.index('left_foot')].tolist()})
    base_episode.pop('supportIntervalId', None)
    axes = np.asarray(payload['contactFootTracks']['left']['sideAxes'][:frame_count],
                      dtype=float)
    directions = np.asarray(
        payload['contactFootTracks']['left']['directions'][:frame_count], dtype=float)
    side_track = {
        'active': [True] * frame_count,
        'directions': directions.tolist(),
        'sideAxes': axes.tolist(),
        'anchorIds': ['stationary-run23'] * frame_count,
        'episodes': [base_episode],
    }
    tracks = {'version': 2, 'left': side_track}
    cursors = np.arange(0., frame_count - 1. + .5 + 1e-12, .5)
    sampled = decode_rig(rig, sample_rig_coordinates(rig, cursors, wrap=False))
    from exercise_motion_pkg.rig_interpolation import hermite_samples
    first = np.floor(cursors).astype(int)
    last = np.minimum(first + 1, frame_count - 1)
    fractional = hermite_samples(axes, first, last, cursors - first,
                                 wrap=False, smooth_limiter=True)
    key_axes = {'left': axes[np.clip(np.rint(cursors).astype(int), 0,
                                    frame_count - 1)]}

    def evaluate(values):
        return native_material_playback_residuals(
            values, names, rig['offsets'], tracks, cursors, wrap=False,
            key_side_axes=key_axes, fractional_side_axes={'left': fractional},
            native_geometry=payload['nativeFootGeometry'],
            foot_scale=payload['footScale'])

    baseline = evaluate(sampled)
    assert np.any(baseline)
    direction = np.random.default_rng(13).normal(size=sampled.shape)
    step = 1e-6
    batched_derivative = (evaluate(sampled + step * direction)
                          - evaluate(sampled - step * direction)) / (2. * step)

    def material_shim(ankles, toes, side_axes, episodes, side_geometry, foot_scale):
        return np.stack([
            ci._native_material_point(a, t, x, episode, side_geometry, foot_scale)
            for a, t, x, episode in zip(ankles, toes, side_axes, episodes)])

    def pose_shim(ankles, toes, side_axes, episodes, bone_length):
        return np.stack([
            ci._native_pose_material_point(a, t, x, episode, bone_length)
            for a, t, x, episode in zip(ankles, toes, side_axes, episodes)])

    monkeypatch.setattr(ci, '_native_material_points_at_poses', material_shim)
    monkeypatch.setattr(ci, '_native_pose_material_points', pose_shim)
    scalar = evaluate(sampled)
    np.testing.assert_array_equal(scalar, baseline)
    scalar_derivative = (evaluate(sampled + step * direction)
                         - evaluate(sampled - step * direction)) / (2. * step)
    np.testing.assert_allclose(batched_derivative, scalar_derivative,
                               rtol=1e-9, atol=1e-9)
