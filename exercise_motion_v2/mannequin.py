"""The one body definition: the low-poly mannequin's shape and mass shares.

``physics.drawn_body`` builds the mesh from these numbers and ``physics.torso``; collision, mass and solving measure that mesh
or use the helpers below, so what touches on screen touches in the simulation. The apps' player
(``SkeletonMotionPreview.kt``, ``wear_exact_mesh.js``) draws the same literals: change them together.
"""
from __future__ import annotations

import numpy as np

SIDES = ("left", "right")
NEUTRAL_HEAD_PITCH = np.pi / 6
SHOULDER_WIDENING = .075  # of the shoulder span, per side: the drawn shoulders and arms stand this far out
# start joint: (end joint, start width, end width, depth, bulge, bulge position), widths as fractions of the bone.
PROFILES = {"hip": ("knee", .27, .215, .46, 1.38, .34), "knee": ("ankle", .225, .135, .44, 1.18, .46),
            "shoulder": ("elbow", .30, .225, .44, 1.42, .30), "elbow": ("wrist", .235, .175, .42, 1.16, .40)}
LIMBS = tuple((f"{s}_{a}", f"{s}_{b}", *profile) for a, (b, *profile) in PROFILES.items() for s in SIDES)
LIMB_PART = {"hip": "thigh", "knee": "shin", "shoulder": "upper_arm", "elbow": "forearm"}
# Cap radius as a fraction of one bone, or of the larger of two.
CAPS = {"hip": ("thigh", (("hip", "knee", PROFILES["hip"][1] * .46 * .90),)),
        "shoulder": ("upper_arm", (("shoulder", "elbow", PROFILES["shoulder"][1] * .44 * .90),)),
        "elbow": ("elbow", (("shoulder", "elbow", .225 * .40), ("elbow", "wrist", .235 * .40))),
        "wrist": ("wrist", (("elbow", "wrist", .17 * .30),)),
        "knee": ("knee", (("hip", "knee", .215 * .40), ("knee", "ankle", .225 * .40)))}
ANKLE_CAP = .165 * .36
# Head rings above the neck: (height, half width, half depth) of the head's own height and width.
HEAD_RINGS = ((.20, .40, .42), (.52, .52, .52), (.82, .44, .44), (1., .22, .22))
# Closed hand: half its width along the handle, the finger thickness round it, and how far a contact may sit
# from a handle and still grip it.
FIST_HALF_M, FINGER_M, FIST_REACH_M = .038, .015, .04
# Shoe: (position heel->toe, centre lift, width scale, height scale) of the sole stations, and its cross-section.
SOLE_STATIONS = ((0., -.05, .68, .55), (.60, .12, 1., .72), (1., -.25, .80, .35))
SHOE_STATIONS = ((0., .85), (.10, .94), (.28, .97), (.48, .99), (.66, 1.), (.82, .96), (.94, .80), (1., .55))
SHOE_SECTION = np.array([(-.22, 1.), (-.55, .94), (-.82, .78), (-1., .50), (-.94, .20), (-.45, 0.),
                         (.45, 0.), (.94, .20), (1., .50), (.82, .78), (.55, .94), (.22, 1.)])
BODY_KG = 73.0
# Share of body mass, % (de Leva 1996 male mean). Where it sits and how it resists turning come from the mesh.
MASS_PERCENT = dict(pelvis=11.17, abdomen=16.33, thorax=15.96, head=6.94, upper_arm=2.71, forearm=1.62, hand=.61,
                    thigh=14.16, shank=4.33, foot=1.37)
# Joints that can carry weight on the floor or a support: the limb that ends or starts there, and which end.
CONTACT_ENDS = {"knee": ("hip", "end"), "elbow": ("shoulder", "end"), "wrist": ("elbow", "end")}
CONTACT_JOINTS = tuple(f"{s}_{j}" for j in CONTACT_ENDS for s in SIDES)


def _bone(points: np.ndarray, names, start: str) -> float:
    """Median length of a limb over both sides of (T,J,3) joints."""
    ix = {n: i for i, n in enumerate(names)}
    end = PROFILES[start][0]
    found = [np.median(np.linalg.norm(points[:, ix[f"{s}_{end}"]] - points[:, ix[f"{s}_{start}"]], axis=1))
             for s in SIDES if f"{s}_{start}" in ix and f"{s}_{end}" in ix]
    if not found:
        raise ValueError(f"no {start}-{end} bone to size the body from")
    return float(np.mean(found))


def limb_radius(start: str, length: float) -> float:
    """Radius of the capsule standing in for a drawn limb: the mean of its half width and depth at the bulge."""
    _, wide, narrow, depth, bulge, at = PROFILES[start]
    return (wide + (narrow - wide) * at) * bulge * length * (.5 + depth) * .5


def contact_height(points: np.ndarray, names, joint: str) -> float:
    """Height of a joint centre above whatever it rests on, lying on the drawn limb's face."""
    start, end = CONTACT_ENDS[joint.split("_", 1)[-1]]
    _, wide, narrow, depth, _, _ = PROFILES[start]
    return (wide if end == "start" else narrow) * depth * _bone(points, names, start)
