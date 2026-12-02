"""Exact timeline points may share only a uniquely owned stationary region."""
from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.body_support_observation import (
    _enclosing_stationary_contact_anchor, materialize_stationary_sole_support,
)


def evidence():
    return {
        'sourceVideoSha256': 'a' * 64,
        'footPatchEvidence': {'sourceVideoSha256': 'a' * 64},
        'contacts': [{
            'jointName': 'left_foot', 'contactState': 'toe_only',
            'contactMotion': 'stationary', 'surfaceKind': 'ground',
            'verticalOnly': False, 'anchorGroupId': 'left:toe:0',
            'startFrame': 2, 'endFrame': 8,
        }],
    }


def point():
    return {
        'jointName': 'left_foot', 'contactState': 'toe_only', 'surfaceKind': 'ground',
        'contactTimelineSourceVideoSha256': 'a' * 64,
        '_fitFrameBounds': [4, 4], '_fitFrameCount': 10,
    }


@pytest.mark.parametrize('change', [
    {'contactMotion': 'rolling'}, {'verticalOnly': True},
    {'contactState': 'heel_only'}, {'surfaceKind': 'raised_surface'},
    {'sourceVideoSha256': 'b' * 64}, {'regionRole': 'heel'},
    {'materialPointId': 'different-material'}, {'endFrame': 3},
    {'_fitFrameRuns': [[2, 3], [5, 8]]}, {'anchorGroupId': None},
])
def test_unproven_or_different_region_does_not_inherit_anchor(change):
    value = evidence()
    value['contacts'][0].update(change)
    assert _enclosing_stationary_contact_anchor(value, point(), 10) is None


def test_unique_anchor_and_conflicting_overlap():
    value = evidence()
    assert _enclosing_stationary_contact_anchor(value, point(), 10) == 'left:toe:0'
    value['contacts'].append({**value['contacts'][0], 'anchorGroupId': 'left:toe:1'})
    assert _enclosing_stationary_contact_anchor(value, point(), 10) is None
    value['contacts'][1]['anchorGroupId'] = 'left:toe:0'
    value['contacts'][1]['airborneEpoch'] = 1
    assert _enclosing_stationary_contact_anchor(value, point(), 10) is None
    value = evidence()
    value['footPatchEvidence']['sourceVideoSha256'] = 'b' * 64
    assert _enclosing_stationary_contact_anchor(value, point(), 10) is None
    del value['sourceVideoSha256']
    assert _enclosing_stationary_contact_anchor(value, point(), 10) is None


def test_retained_lunge_points_and_actual_native_binding():
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks
    from exercise_motion_pkg.controlled_motion import _qualify_toe_only_fit_anchors
    from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes
    from exercise_motion_pkg.native_foot_geometry import (
        promote_native_foot_geometry, calibrate_avatar_foot_geometry, calibrate_source_foot_span,
    )
    from exercise_motion_pkg.native_marker_projection import source_foot_span_estimate

    root = Path(__file__).resolve().parents[1]
    paths = list((root / '.scratch/source-return-45797465-review/tail-cycle').glob('fit-*.json'))
    if len(paths) != 1:
        pytest.skip('Retained exact lunge diagnostic artifact not installed')
    payload = json.loads(paths[0].read_text())['payload']
    assert payload['sourceFootSupportEvidence']['sourceVideoSha256'] == (
        '2ad5319a9469f5bae37f20b45556317a50246365d21aea7418a2d4400e43aaf8')
    original = deepcopy(payload)
    support = _qualify_toe_only_fit_anchors(materialize_stationary_sole_support(payload))
    rows = {row['_fitFrameBounds'][0]: row for row in support['supportContacts']
            if row.get('supportKind') == 'exact_timed_visual_contact'}
    assert rows[32]['anchorGroupId'] == rows[44]['anchorGroupId'] == 'left:toe:0'
    assert rows[48]['anchorGroupId'] == 'right:toe:0'
    assert all('anchorGroupId' not in rows[index] for index in (0, 56, 89))
    assert payload == original
    geometry = calibrate_avatar_foot_geometry(promote_native_foot_geometry(payload))
    estimate = source_foot_span_estimate(payload, geometry)
    if estimate is not None:
        geometry = calibrate_source_foot_span(
            geometry, estimate['spanScale'], estimate['sourceVideoSha256'])
    payload['nativeFootGeometry'] = geometry
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names] for frame in payload['frames']])
    axes = resolved_foot_side_axes(points, names, payload['frames'])
    pinned = np.zeros(points.shape[:2], dtype=bool)
    kwargs = dict(floor=payload['renderFloorY'], rest_pitches=payload.get('footRestPitchRadians'))
    # Controlled baseline: remove only the newly propagated identities.
    baseline = deepcopy(support)
    for row in baseline['supportContacts']:
        if row.get('supportKind') == 'exact_timed_visual_contact':
            row.pop('anchorGroupId', None)
    with pytest.raises(ValueError, match='left native stationary contact episodes overlap'):
        build_native_foot_contact_tracks(
            {'jointNames': names}, points, pinned, axes, baseline, payload['nativeFootGeometry'], **kwargs)
    tracks, owned = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, axes, support, payload['nativeFootGeometry'], **kwargs)
    assert tracks is not None
    assert owned[32, names.index('left_foot')]
    assert owned[48, names.index('right_foot')]
    inferred = [row for row in tracks['right']['episodes']
                if row['anchorId'].startswith('inferred-qualified-stationary:')]
    assert inferred
    for row in inferred:
        assert row['targetWorld'][1] == pytest.approx(payload['renderFloorY'])
        assert row['planeOffsetMeters'] == pytest.approx(payload['renderFloorY'])
        assert row['anchorId'].startswith('inferred-qualified-stationary:')
        assert row['regionRole'] == 'forefoot'
        assert 'soleNormalLocalMeters' not in row  # No fabricated full-sole/pitch authority.
    provided = deepcopy(support)
    provided['bodySupport'] = {'coplanarGroups': [{
        'joints': ['right_foot'], 'normal': [0., 1., 0.],
        'planeOffsetMeters': payload['renderFloorY'] + .02,
    }]}
    provided_tracks, _ = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, axes, provided, payload['nativeFootGeometry'], **kwargs)
    for row in provided_tracks['right']['episodes']:
        assert row['targetWorld'][1] == pytest.approx(payload['renderFloorY'] + .02)
        assert row['anchorId'].startswith('inferred-qualified-stationary:')
    conflicting = deepcopy(support)
    next(row for row in conflicting['supportContacts']
         if row.get('_fitFrameBounds') == [32, 32])['anchorGroupId'] = 'distinct-source-material'
    with pytest.raises(ValueError, match='left native stationary contact episodes overlap'):
        build_native_foot_contact_tracks(
            {'jointNames': names}, points, pinned, axes, conflicting, payload['nativeFootGeometry'], **kwargs)
