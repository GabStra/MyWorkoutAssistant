import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.contact_interpolation import (
    _validated_native_side_track,
    reconcile_cyclic_seam_material_targets,
    reconcile_full_sole_fragment_targets,
)


def _episode(start, end, target, *, role='forefoot', triangle=26,
             offset=(.18, .0, .013), anchor='right:toe:7', sole_normal=None):
    episode = {
        'startFrame': start, 'endFrame': end, 'anchorId': anchor,
        'regionRole': role, 'mode': 'stationary',
        'primitiveId': 'wearShoe:right_ankle->right_foot',
        'triangleIndex': triangle, 'barycentric': [0., 0., 1.],
        'materialOffsetLocalMeters': list(offset), 'referenceLengthMeters': .1345,
        'surfaceNormal': [0., 1., 0.], 'planeOffsetMeters': -0.759464923,
        'targetWorld': list(target),
    }
    if role == 'full_sole':
        episode['soleNormalLocalMeters'] = list(sole_normal or (-.305, 0., .952))
    return episode


def _build_track(episodes, count):
    episodes = json.loads(json.dumps(episodes))
    anchors = [None] * count
    for episode in episodes:
        for frame in range(episode['startFrame'], episode['endFrame'] + 1):
            anchors[frame] = episode['anchorId']
    return {
        'version': 2,
        'right': {
            'active': [True] * count,
            'directions': [[0., 0., 1.]] * count,
            'sideAxes': [[1., 0., 0.]] * count,
            'anchorIds': anchors,
            'episodes': episodes,
        },
    }


def _patch_evidence(states, *, side='right', mapping=None, start_time=0.0):
    """Retained foot-patch review shaped exactly like the producer's evidence."""
    times = [start_time + index / 30. for index in range(len(states))]
    evidence = {
        'footPatchEvidence': {
            'available': True,
            'sourceTimesSec': times,
            'feet': {side: {'states': list(states)}},
        },
    }
    if mapping is not None:
        evidence['_fitFrameStateIndices'] = list(mapping)
    return evidence


def _states(count, *, toe_only=(), full_sole=()):
    states = ['unknown'] * count
    for index in toe_only:
        states[index] = 'toe_only'
    for index in full_sole:
        states[index] = 'full_sole'
    return states


def test_full_sole_fragment_is_demoted_to_pivot_and_joins_its_target():
    count = 21
    target_a = [.1733, -.7595, .1192]
    target_pivot = [.1830, -.7595, .1219]
    episodes = [
        _episode(0, 4, target_a, anchor='right:toe:7'),
        _episode(5, 5, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:5:5'),
        _episode(6, 20, target_pivot, anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)
    evidence = _patch_evidence(_states(count, toe_only=range(2, 9)))

    reconcile_full_sole_fragment_targets(tracks, evidence)

    fragment = tracks['right']['episodes'][1]
    assert fragment['regionRole'] == 'forefoot'
    assert 'soleNormalLocalMeters' not in fragment
    # Adopts the longer bordering pivot run's world target; the outer runs keep theirs.
    np.testing.assert_allclose(fragment['targetWorld'], target_pivot, atol=0.0)
    np.testing.assert_allclose(tracks['right']['episodes'][0]['targetWorld'], target_a, atol=0.0)
    _validated_native_side_track(tracks['right'], count, 'right')


def test_observed_brief_full_sole_fragment_keeps_role_target_and_sole_normal():
    """A short full sole the source really observed is not a bookkeeping fragment."""
    count = 21
    target_fragment = [.1851, -.7595, .1245]
    episodes = [
        _episode(0, 4, [.1733, -.7595, .1192], anchor='right:toe:7'),
        _episode(5, 5, target_fragment, role='full_sole',
                 anchor='native-material:right:2:5:5'),
        _episode(6, 20, [.1830, -.7595, .1219], anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)
    evidence = _patch_evidence(_states(count, full_sole=range(4, 7)))

    reconcile_full_sole_fragment_targets(tracks, evidence)

    fragment = tracks['right']['episodes'][1]
    assert fragment['regionRole'] == 'full_sole'
    assert fragment['soleNormalLocalMeters'] == [-.305, 0., .952]
    np.testing.assert_allclose(fragment['targetWorld'], target_fragment, atol=0.0)
    # The bordering pivot runs must stay untouched too.
    np.testing.assert_allclose(tracks['right']['episodes'][0]['targetWorld'],
                               [.1733, -.7595, .1192], atol=0.0)
    np.testing.assert_allclose(tracks['right']['episodes'][2]['targetWorld'],
                               [.1830, -.7595, .1219], atol=0.0)


def test_unverified_patch_row_does_not_authorize_relabelling():
    count = 21
    episodes = [
        _episode(0, 4, [.1733, -.7595, .1192], anchor='right:toe:7'),
        _episode(5, 5, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:5:5'),
        _episode(6, 20, [.1830, -.7595, .1219], anchor='right:toe:7'),
    ]
    for evidence in (None, _patch_evidence(_states(count))):
        tracks = _build_track(episodes, count)
        reconcile_full_sole_fragment_targets(tracks, evidence)
        fragment = tracks['right']['episodes'][1]
        assert fragment['regionRole'] == 'full_sole'
        assert 'soleNormalLocalMeters' in fragment
        np.testing.assert_allclose(fragment['targetWorld'], [.1851, -.7595, .1245], atol=0.0)


def test_isolated_unknown_between_observed_toe_pivots_supports_reconciliation():
    """The retained calf row at the fragment frame is unknown between toe pivots."""
    count = 21
    episodes = [
        _episode(0, 4, [.1733, -.7595, .1192], anchor='right:toe:7'),
        _episode(5, 5, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:5:5'),
        _episode(6, 20, [.1830, -.7595, .1219], anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)
    states = _states(count, toe_only=(3, 4, 6, 7))
    assert states[5] == 'unknown'

    reconcile_full_sole_fragment_targets(tracks, _patch_evidence(states))

    fragment = tracks['right']['episodes'][1]
    assert fragment['regionRole'] == 'forefoot'
    assert 'soleNormalLocalMeters' not in fragment


def test_fit_clock_mapping_selects_the_observed_patch_row():
    count = 21
    states = _states(40, toe_only=range(14, 18))
    mapping = list(range(10, 31))
    episodes = [
        _episode(0, 4, [.1733, -.7595, .1192], anchor='right:toe:7'),
        _episode(5, 5, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:5:5'),
        _episode(6, 20, [.1830, -.7595, .1219], anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)

    # Fragment frame 5 maps to row 15, which is an observed toe pivot.
    reconcile_full_sole_fragment_targets(
        tracks, _patch_evidence(states, mapping=mapping))
    assert tracks['right']['episodes'][1]['regionRole'] == 'forefoot'

    # The same mapping onto a full-sole row must preserve the observation.
    states[15] = 'full_sole'
    tracks = _build_track(episodes, count)
    reconcile_full_sole_fragment_targets(
        tracks, _patch_evidence(states, mapping=mapping))
    assert tracks['right']['episodes'][1]['regionRole'] == 'full_sole'


def test_full_sole_fragment_with_a_different_material_binding_is_left_alone():
    count = 21
    episodes = [
        _episode(0, 4, [.1733, -.7595, .1192], anchor='right:toe:7'),
        _episode(5, 5, [.1851, -.7595, .1245], role='full_sole', triangle=27,
                 anchor='native-material:right:2:5:5'),
        _episode(6, 20, [.1830, -.7595, .1219], anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)

    reconcile_full_sole_fragment_targets(
        tracks, _patch_evidence(_states(count, toe_only=range(2, 9))))

    fragment = tracks['right']['episodes'][1]
    assert fragment['regionRole'] == 'full_sole'
    assert 'soleNormalLocalMeters' in fragment
    np.testing.assert_allclose(fragment['targetWorld'], [.1851, -.7595, .1245], atol=0.0)


def test_comparable_full_sole_span_is_not_demoted():
    count = 25
    episodes = [
        _episode(0, 8, [.1733, -.7595, .1192], anchor='right:toe:7'),
        _episode(9, 14, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:9:14'),
        _episode(15, 24, [.1830, -.7595, .1219], anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)

    reconcile_full_sole_fragment_targets(
        tracks, _patch_evidence(_states(count, toe_only=range(7, 17))))

    fragment = tracks['right']['episodes'][1]
    assert fragment['regionRole'] == 'full_sole'
    assert 'soleNormalLocalMeters' in fragment


def test_mixed_pivot_roles_do_not_demote_the_fragment():
    count = 21
    episodes = [
        _episode(0, 9, [.1733, -.7595, .1192], role='heel', anchor='right:heel:1'),
        _episode(10, 10, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:10:10'),
        _episode(11, 20, [.1830, -.7595, .1219], role='forefoot', anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)

    reconcile_full_sole_fragment_targets(
        tracks, _patch_evidence(_states(count, toe_only=range(8, 13))))

    assert tracks['right']['episodes'][1]['regionRole'] == 'full_sole'


def test_pipeline_settles_seam_midpoint_onto_the_demoted_fragment():
    """Seam reconciler moves the two pivot halves; demotion then binds the fragment."""
    count = 21
    target_a = [.1733, -.7595, .1192]
    target_b = [.1830, -.7595, .1219]
    episodes = [
        _episode(0, 9, target_a, anchor='right:toe:7'),
        _episode(10, 10, [.1851, -.7595, .1245], role='full_sole',
                 anchor='native-material:right:2:10:10'),
        _episode(11, 20, target_b, anchor='right:toe:7'),
    ]
    tracks = _build_track(episodes, count)
    evidence = _patch_evidence(_states(count, toe_only=range(8, 13)))

    reconcile_cyclic_seam_material_targets(tracks)
    reconcile_full_sole_fragment_targets(tracks, evidence)

    targets = [episode['targetWorld'] for episode in tracks['right']['episodes']]
    midpoint = list(0.5 * (np.asarray(target_a) + np.asarray(target_b)))
    for target in targets:
        np.testing.assert_allclose(target, midpoint, atol=1e-15)
    assert all(episode['regionRole'] == 'forefoot'
               for episode in tracks['right']['episodes'])
    _validated_native_side_track(tracks['right'], count, 'right')


def _retained_calf_sources():
    root = Path(__file__).resolve().parents[1]
    result = (root / '.scratch' / 'goal-contact-continuation'
              / 'astra-calf-boundary-v738' / 'result.json')
    candidate = (root / '.scratch' / 'goal-contact-continuation'
                 / 'calf-reach-replay-v730' / 'run-v730'
                 / 'rejected-candidates' / 'rejected-001-31c89cf52346fd96.json')
    return result, candidate


@pytest.mark.skipif(not all(path.is_file() for path in _retained_calf_sources()),
                    reason='retained calf evidence unavailable')
def test_retained_calf_frame_fifteen_fragment_follows_observed_toe_pivot():
    """Replay the exact v1777 calf track against its retained per-frame review."""
    from exercise_motion_pkg.contact_constraints import (
        _fit_local_timed_support_evidence,
        observed_full_sole_patch_support_at_time,
    )

    result_path, candidate_path = _retained_calf_sources()
    result = json.loads(result_path.read_text())
    payload = json.loads(candidate_path.read_text())['candidatePayload']
    count = payload['frameCount']
    evidence = _fit_local_timed_support_evidence(
        payload, payload['sourceFootSupportEvidence'])
    mapping = evidence['_fitFrameStateIndices']
    assert mapping[15] == 244
    assert observed_full_sole_patch_support_at_time(
        evidence, 'right', evidence['footPatchEvidence']['sourceTimesSec'][244]
    ) == 'toe_only'

    def build(episodes):
        anchors = [None] * count
        for episode in episodes:
            for frame in range(episode['startFrame'], episode['endFrame'] + 1):
                anchors[frame] = episode['anchorId']
        return {'version': 2, 'right': {
            'active': [True] * count,
            'directions': [[0., 0., 1.]] * count,
            'sideAxes': [[1., 0., 0.]] * count,
            'anchorIds': anchors,
            'episodes': episodes,
        }}

    tracks = build(json.loads(json.dumps(result['episodes'])))
    fragment = next(episode for episode in tracks['right']['episodes']
                    if episode['regionRole'] == 'full_sole')
    assert (fragment['startFrame'], fragment['endFrame']) == (15, 15)

    reconcile_full_sole_fragment_targets(tracks, evidence)

    assert fragment['regionRole'] == 'forefoot'
    assert 'soleNormalLocalMeters' not in fragment
    # The longer bordering run [16, 52] owns the shared target.
    np.testing.assert_allclose(fragment['targetWorld'],
                               [.18297871377982944, -.7594649230135978,
                                .12194432324308262], atol=1e-9)

    # Controlled alternative: the same retained row observed as flat sole keeps
    # the fragment's role, normal and target exactly as published.
    flat = json.loads(json.dumps(evidence))
    states = flat['footPatchEvidence']['feet']['right']['states']
    states[243:246] = ['full_sole'] * 3
    assert observed_full_sole_patch_support_at_time(
        flat, 'right', flat['footPatchEvidence']['sourceTimesSec'][244]
    ) == 'full_sole'
    tracks = build(json.loads(json.dumps(result['episodes'])))
    keep = next(episode for episode in tracks['right']['episodes']
                if episode['regionRole'] == 'full_sole')
    before = json.loads(json.dumps(keep))
    reconcile_full_sole_fragment_targets(tracks, flat)
    assert keep == before
