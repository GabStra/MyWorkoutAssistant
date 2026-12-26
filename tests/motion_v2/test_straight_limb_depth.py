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


def test_a_limb_seen_straight_is_not_held_to_a_sideways_offset_per_bone():
    """Standing seen from the side: the left arm hangs straight, the right one is bent at the elbow."""
    joints = standing()
    for name in ("right_wrist", "right_hand"):
        joints[:, I(name), 0] += .2
        joints[:, I(name), 1] += .12
    frames, camera, scale = len(joints), side_camera(), 400.
    pose = SimpleNamespace(execution=Execution(), observed_contact={}, bar_position=None, equipment=(),
                           acting_side="both", grip=None)
    clip = SimpleNamespace(held_limbs=(), moving_regions=(), motion_pattern=None, contacts=())
    u = joints @ (VIEW @ camera).T * scale + 500
    fit = Fit(FitInput(candidate=SimpleNamespace(clip=clip, pose=pose), target=joints, current=joints, floor=0.,
                       times=np.arange(frames) / 30, u=u, w=np.ones((frames, 24)), camera=camera,
                       image_transform=(scale, 0, 0, 0, 500, 500), spine_uv=np.zeros((frames, 3, 2)),
                       spine_w=np.zeros(frames), contacts=(), handles=(), equipment=(), hold=False))
    z = fit.build()
    before = fit.residual(z)
    x, weight, terms, agreed = fit.depth

    def change(side):
        moved = [(j, p, t + .1 if j == I(f"{side}_wrist") else t) for j, p, t in terms]
        fit.depth = (x, weight, moved, agreed)
        return float(np.abs(fit.residual(z) - before).max())

    assert change("left") < 1e-6
    assert change("right") > 1.
