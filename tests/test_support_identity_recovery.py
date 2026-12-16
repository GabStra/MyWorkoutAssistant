import pytest

from exercise_motion_pkg import body_support_observation as bso


def _landmarks(low_confidence=(), swap_at=None, frames=21):
    rows = []
    for t in range(frames):
        right = [.5 + .001 * t, .8]
        if t == swap_at:
            right = [.3, .8]  # jumps onto where the left ankle was a frame ago
        rows.append({'joints': {
            'left_ankle': {'image': [.3, .8], 'confidence': .95},
            'right_ankle': {'image': right, 'confidence': .74 if t in low_confidence else .95}}})
    return {'frames': rows}


def test_below_gate_locator_between_confident_unswapped_samples_keeps_its_identity():
    recovered, version, digest = bso._recovered_identity_presentation(_landmarks(low_confidence={10}))
    assert list(recovered) == [10] and list(recovered[10]) == ['B']
    assert recovered[10]['B']['anchorFrames'] == [5, 15]
    assert recovered[10]['B']['measurementBasis'] == 'temporal_identity_continuity'
    assert version == 3 and digest


@pytest.mark.parametrize('case', [
    {'low_confidence': {1}},                      # no confident sample before it
    {'low_confidence': {10}, 'swap_at': 7},       # track could have swapped with the other foot
    {'low_confidence': {10, 15, 19}},             # nothing confident after it
])
def test_identity_is_not_recovered_without_unswapped_confident_bracketing(case):
    recovered, version, digest = bso._recovered_identity_presentation(_landmarks(**case))
    assert 10 not in recovered and 1 not in recovered
    assert (version, digest) == (2, None)


def test_confident_locators_alone_keep_the_original_presentation():
    assert bso._recovered_identity_presentation(_landmarks())[1:] == (2, None)
