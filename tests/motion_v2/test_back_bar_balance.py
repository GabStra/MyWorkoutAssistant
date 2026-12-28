"""A bar carried on the back weighs in the balance what the simulation gives it, not as much as the body."""
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Execution
from exercise_motion_v2.dynamics.scene import DEFAULT_LOAD_KG
from exercise_motion_v2.dynamics.smooth import Fit, FitInput
from exercise_motion_v2.mannequin import BODY_KG

from motion_fixtures import standing
from test_straight_limb_depth import VIEW, side_camera


def bar_share(bar_position, load_kg):
    joints, camera = standing(), side_camera()
    pose = SimpleNamespace(execution=Execution(), observed_contact={}, bar_position=bar_position, stepping=(),
                           raised_feet=False, acting_side="both", grip=None)
    clip = SimpleNamespace(held_limbs=(), moving_regions=(), motion_pattern=None, contacts=(), load_kg=load_kg)
    frames = len(joints)
    fit = Fit(FitInput(candidate=SimpleNamespace(clip=clip, pose=pose), target=joints, current=joints, floor=0.,
                       times=np.arange(frames) / 30, u=joints @ (VIEW @ camera).T * 400 + 500,
                       w=np.ones((frames, 24)), camera=camera, image_transform=(400, 0, 0, 0, 500, 500),
                       spine_uv=np.zeros((frames, 3, 2)), spine_w=np.zeros(frames), contacts=(), handles=(),
                       equipment=("BARBELL",), hold=False))
    fit.build()
    return fit.bar_share


@pytest.mark.parametrize("load_kg, kg", [(None, DEFAULT_LOAD_KG), (40., 40.)])
def test_back_bar_weighs_its_load(load_kg, kg):
    assert bar_share("upper_back", load_kg) == pytest.approx(kg / BODY_KG)


def test_a_bar_in_the_hands_is_not_counted_on_the_back():
    assert bar_share("in_hands", 40.) == 0.
