"""A resting left and right support stay as far apart as they are seen, whatever the pair as a whole does."""
from dataclasses import replace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Execution
from exercise_motion_v2.dynamics.rig import I
from exercise_motion_v2.dynamics.smooth import SPREAD_M, Fit

from motion_fixtures import standing
from test_straight_limb_depth import side_fit


def test_spreading_a_resting_pair_costs_more_than_moving_it():
    joints = standing()
    contacts = tuple((f"{side}_foot", "floor", 0, len(joints)) for side in ("left", "right"))
    fit = Fit(replace(side_fit(joints, Execution(legs="mirrored")).inp, contacts=contacts))
    z = fit.build()
    assert fit.pairs
    i, j = fit.pairs[0]

    def cost(dz_i, dz_j):
        moved = z.copy()
        moved[fit.nz + 3 * i + 2] += dz_i
        moved[fit.nz + 3 * j + 2] += dz_j
        r = fit.residual(moved)
        return float(r @ r)

    # everything else holds each support alone, so what is left between the two moves is the pair's own term
    together, apart = cost(.05, .05), cost(.05, -.05)
    frames = len(joints)
    assert apart - together == pytest.approx(frames * (.1 / SPREAD_M) ** 2, rel=.01)
