"""Evidence-backed approximately planted rolling toe/heel support runs."""

import pytest

from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs


DIGEST = 'a' * 64


def _episode(side='right', role='forefoot', start=0, end=9, digest=DIGEST,
             passed=True, status='verified'):
    region_part = {
        'reference': 'registered_scene',
        'available': True,
        'maximumDisplacementPixels': 1.2,
        'minimumFeatureMaximumDisplacementPixels': 1.2,
        'stationaryFeatureCount': 4,
        'stationaryFeatureRatio': 0.5,
    }
    return {
        'episodeId': f'{side}:{role}:{start}:{end}',
        'side': side,
        'regionRole': role,
        'startFrame': start,
        'endFrame': end,
        'status': status,
        'passed': passed,
        'regionStationary': passed,
        'sourceVideoSha256': digest,
        'heel': region_part if role == 'heel' else None,
        'toe': region_part if role == 'forefoot' else None,
    }


def _evidence(episodes, *, states='toe_only', side='right', digest=DIGEST,
              elevated=None):
    return {
        'sourceVideoSha256': digest,
        'elevatedSupportSurfaces': elevated or [],
        '_fitFrameFootPatchStatesBySide': {side: [states] * 10},
        'sourceRegionMaterialStationarityEvidence': {
            'sourceVideoSha256': digest,
            'episodes': list(episodes),
        },
    }


def test_region_material_run_does_not_require_ankle_stationarity():
    evidence = _evidence([_episode()])
    runs, diagnostic = qualified_stationary_support_runs(evidence, 'right', 10)
    assert len(runs) == 1
    run = runs[0]
    assert (run['startFrame'], run['endFrame'], run['regionRole']) == (0, 9, 'forefoot')
    assert run['uncertainty']['ankleStationary'] is False
    assert run['uncertainty']['worldXyzObserved'] is False
    assert run['uncertainty']['regionMaterialStationary'] is True
    assert run['supportInterval']['sourceVideoSha256'] == DIGEST
    assert 'registered_source_material_texture' in run['inferenceBasis']
    assert diagnostic['available'] is True


def test_short_ankle_rest_does_not_discard_independent_rolling_forefoot():
    evidence = _evidence([_episode()])
    evidence['feet'] = {'right': {
        'temporalContactCoverageRatio': .3,
        'contactIntervals': [{'contactMotion': 'stationary', 'startFrame': 0, 'endFrame': 2}],
    }}
    runs, diagnostic = qualified_stationary_support_runs(evidence, 'right', 10)
    assert [(r['startFrame'], r['endFrame'], r['regionRole']) for r in runs] == [(0, 9, 'forefoot')]
    assert diagnostic['ankleEvidenceReason'] == 'ankle_stationarity_coverage_insufficient'
    assert runs[0]['uncertainty']['ankleStationary'] is False
    assert runs[0]['uncertainty']['worldXyzObserved'] is False


def test_region_material_run_merges_overlapping_windows():
    episodes = [_episode(start=0, end=12), _episode(start=3, end=15),
                _episode(start=12, end=24)]
    evidence = _evidence(episodes)
    evidence['_fitFrameFootPatchStatesBySide']['right'] = ['toe_only'] * 25
    runs, _ = qualified_stationary_support_runs(evidence, 'right', 25)
    assert [(run['startFrame'], run['endFrame']) for run in runs] == [(0, 24)]


def test_refuted_region_material_episode_is_not_planted():
    evidence = _evidence([_episode(passed=False, status='failed')])
    runs, diagnostic = qualified_stationary_support_runs(evidence, 'right', 10)
    assert runs == []
    assert diagnostic['available'] is False


def test_region_material_run_respects_airborne_states():
    evidence = _evidence([_episode()], states='unknown')
    runs, _ = qualified_stationary_support_runs(evidence, 'right', 10)
    assert runs == []
    evidence = _evidence([_episode()])
    evidence['_fitFrameFootPatchStatesBySide']['right'][5] = 'airborne'
    runs, _ = qualified_stationary_support_runs(evidence, 'right', 10)
    assert runs == []


def test_region_material_run_requires_matching_source_and_ground_surface():
    foreign = _episode(digest='b' * 64)
    runs, _ = qualified_stationary_support_runs(_evidence([foreign]), 'right', 10)
    assert runs == []

    elevated = _evidence([_episode()], elevated=[{'jointName': 'right_foot'}])
    runs, _ = qualified_stationary_support_runs(elevated, 'right', 10)
    assert runs == []


def test_region_material_run_rejects_unregistered_patch():
    episode = _episode()
    episode['toe'] = {'reference': 'source_image'}
    runs, _ = qualified_stationary_support_runs(_evidence([episode]), 'right', 10)
    assert runs == []


def test_region_material_run_routes_through_native_binder():
    import json
    from pathlib import Path

    import numpy as np

    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks

    fixture = json.loads((Path(__file__).parent.parent / '.scratch'
                          / 'goal-contact-continuation' / 'native-foot-contact-owner-v270'
                          / 'native_material_contact_tracks_v2.json').read_text())
    names = ['left_hip', 'right_hip', 'left_ankle', 'left_foot']
    count = 4
    points = np.asarray([[[-.1, 1., 0.], [.1, 1., 0.], [0., .1, 0.],
                          [0., .1, .13402119093912526]]] * count)
    pinned = np.zeros((count, len(names)), dtype=bool)
    side_axes = {'left': np.asarray([[1., 0., 0.]] * count)}
    region = {
        'episodeId': 'left:toe_only:0:0:3', 'side': 'left',
        'regionRole': 'forefoot', 'startFrame': 0, 'endFrame': 3,
        'status': 'verified', 'passed': True, 'regionStationary': True,
        'sourceVideoSha256': DIGEST,
        'toe': {'reference': 'registered_scene',
                'minimumFeatureMaximumDisplacementPixels': 1.0,
                'stationaryFeatureCount': 3},
    }
    evidence = {
        '_fitFrameFootPatchStatesBySide': {'left': ['toe_only'] * count},
        'sourceRegionMaterialStationarityEvidence': {
            'sourceVideoSha256': DIGEST, 'episodes': [region]},
    }
    tracks, owned = build_native_foot_contact_tracks(
        {'jointNames': names}, points, pinned, side_axes, evidence,
        fixture['nativeFootGeometry'], floor=0.)
    assert owned[:, names.index('left_foot')].all()
    episodes = tracks['left']['episodes']
    assert len(episodes) == 1
    assert episodes[0]['regionRole'] == 'forefoot'
    assert episodes[0]['mode'] == 'stationary'
    assert episodes[0]['anchorId'].startswith('inferred-qualified-stationary:left')


def test_registered_toe_qualification_tracks_selected_clock_without_pinning_gaps():
    from copy import deepcopy
    from exercise_motion_pkg.controlled_motion import _qualify_toe_only_fit_anchors
    from exercise_motion_pkg.sequence_stabilization import contact_mask
    from exercise_motion_pkg.contact_constraints import vertical_only_contact_mask

    rows = [dict(_episode(start=21, end=26), contactState='toe_only'),
            dict(_episode(start=24, end=26, passed=False, status='failed'), contactState='toe_only'),
            dict(_episode(start=27, end=30, digest='b' * 64), contactState='toe_only')]
    evidence = _evidence(rows)
    evidence.update(_fitFrameCount=10, _fitFrameStateIndices=[20, 21, 21, 22, -1, 23, 24, 25, 26, 27],
                    footPatchEvidence={'sourceVideoSha256': DIGEST},
                    contacts=[dict(jointName='right_foot', supportKind='observed_foot_patch',
                                   contactState='toe_only', contactMotion='stationary',
                                   surfaceKind='ground', anchorGroupId='right:toe:0',
                                   verticalOnly=False, _fitFrameCount=10, _fitFrameRuns=[[0, 9]])])
    original = deepcopy(evidence)
    fit = _qualify_toe_only_fit_anchors(evidence)
    assert original == evidence
    names = ['right_foot']
    pins = contact_mask({'jointNames': names}, names, 10, support_evidence=fit)
    assert pins[:, 0].tolist() == [False, True, True, True, False, True, False, False, False, False]
    assert (vertical_only_contact_mask(fit, names, 10) == ~pins).all()
