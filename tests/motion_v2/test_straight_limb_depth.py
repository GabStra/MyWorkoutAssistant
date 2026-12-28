"""A limb the images show straight is not held to a sideways offset per bone."""
from types import SimpleNamespace

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.contracts import Execution
from exercise_motion_v2.dynamics.rig import I
from exercise_motion_v2.dynamics.smooth import Fit, FitInput

from motion_fixtures import standing

VIEW = np.array([[1., 0, 0], [0, -1., 0]])


def side_camera():
    return Rotation.from_euler("y", 15, degrees=True).as_matrix()


def side_fit(joints, execution, equipment=(), handles=()):
    frames, camera, scale = len(joints), side_camera(), 400.
    pose = SimpleNamespace(execution=execution, observed_contact={}, bar_position=None, equipment=(), stepping=(), raised_feet=False,
                           acting_side="both", grip=None)
    clip = SimpleNamespace(held_limbs=(), moving_regions=(), motion_pattern=None, contacts=())
    u = joints @ (VIEW @ camera).T * scale + 500
    fit = Fit(FitInput(candidate=SimpleNamespace(clip=clip, pose=pose), target=joints, current=joints, floor=0.,
                       times=np.arange(frames) / 30, u=u, w=np.ones((frames, 24)), camera=camera,
                       image_transform=(scale, 0, 0, 0, 500, 500), spine_uv=np.zeros((frames, 3, 2)),
                       spine_w=np.zeros(frames), contacts=(), handles=handles, equipment=equipment, hold=False))
    return fit


def test_a_foreshortened_forearm_cannot_straighten_the_other_arm():
    joints = standing()
    fit = side_fit(joints, Execution(arms="mirrored"))
    # One forearm is fully visible and bent. The other projects to a short line
    # directly below its elbow, then comes back into view at full extension.
    elbow, wrist = I("left_elbow"), I("left_wrist")
    fit.u[:, wrist] = fit.u[:, elbow] + [100., 0.]
    elbow, wrist = I("right_elbow"), I("right_wrist")
    fit.u[0, wrist] = fit.u[0, elbow] + [0., 10.]
    fit.build()

    for side in ("left", "right"):
        assert fit.straight[side, "wrist"][0] == 0.
        assert fit.straight[side, "wrist"][1] > .9


def test_a_limb_seen_straight_is_not_held_to_a_sideways_offset_per_bone():
    """Standing seen from the side: the left arm hangs straight, the right one is bent at the elbow."""
    joints = standing()
    for name in ("right_wrist", "right_hand"):
        joints[:, I(name), 0] += .2
        joints[:, I(name), 1] += .12
    fit = side_fit(joints, Execution())
    z = fit.build()
    before = fit.residual(z)
    x, weight, terms, agreed = fit.depth

    def change(side):
        moved = [(j, p, t + .1 if j == I(f"{side}_wrist") else t) for j, p, t in terms]
        fit.depth = (x, weight, moved, agreed)
        return float(np.abs(fit.residual(z) - before).max())

    assert change("left") < 1e-6
    assert change("right") > 1.


def test_hands_together_on_one_weight_do_not_make_the_arms_straight():
    """Elbows out to bring both hands to one dumbbell bend in no sagittal plane: a side view shows a straight line."""
    joints = standing()
    for held, straight in (((), True), (("both",), False)):
        fit = side_fit(joints, Execution(arms="mirrored"), ("DUMBBELL",) if held else (), held)
        fit.build()
        for side in ("left", "right"):
            assert (fit.straight[side, "wrist"].max() > .9) == straight
            assert straight or not fit.straight[side, "wrist"].any()
            assert fit.straight[side, "ankle"].max() > .9
