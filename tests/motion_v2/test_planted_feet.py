import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.smooth import planted_at


def test_a_planted_foot_takes_its_place_from_the_grounded_fit_not_the_drifting_source():
    foot, pelvis = SMPL_NAMES.index("left_foot"), SMPL_NAMES.index("pelvis")
    fit = np.zeros((10, len(SMPL_NAMES), 3))
    fit[:, foot] = [.2, 0, .1]
    source = fit + [.03, 0, 0]                                  # a steady offset between the two frames of reference
    source[:, foot, 0] += np.linspace(0, .1, 10)                # and a foot that drifts in the raw rebuild
    place = planted_at(fit, source, foot, np.ones(10, bool))
    assert np.allclose(place, [.23, .1])
    assert np.allclose(source[:, pelvis] - fit[:, pelvis], [.03, 0, 0])
