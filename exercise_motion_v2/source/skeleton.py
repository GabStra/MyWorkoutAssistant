"""SMPL-24 skeleton constants: the single owner of joint names, parents and bone iteration."""
from __future__ import annotations

SMPL_NAMES = (
    "pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee", "spine2",
    "left_ankle", "right_ankle", "spine3", "left_foot", "right_foot", "neck",
    "left_collar", "right_collar", "head", "left_shoulder", "right_shoulder",
    "left_elbow", "right_elbow", "left_wrist", "right_wrist", "left_hand", "right_hand",
)
SMPL_PARENTS = (-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19, 20, 21)
ROOT = "pelvis"
SPAN_PAIRS = (("left_shoulder", "right_shoulder"), ("left_hip", "right_hip"))
SOCKET_TRIPLES = (("left_hip", "right_hip", "pelvis"),
                  ("left_collar", "right_collar", "spine3"),
                  ("left_collar", "right_collar", "neck"))
LIMB_CHAINS = (("collar", "shoulder", "elbow", "wrist", "hand"), ("hip", "knee", "ankle", "foot"))
SPINE = ("spine1", "spine2", "spine3")


def index_of(names) -> dict[str, int]:
    return {n: i for i, n in enumerate(names)}


def bones(names) -> list[tuple[int, int]]:
    """(child, parent) index pairs present in ``names``, parents before children."""
    idx = index_of(names)
    return [(idx[c], idx[SMPL_NAMES[p]]) for c, p in zip(SMPL_NAMES, SMPL_PARENTS)
            if p >= 0 and c in idx and SMPL_NAMES[p] in idx]

CORE = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")  # rigid together under the 2D fit
ANGLE_CHAINS = (  # joint triples whose image-plane bone directions the 2D observations constrain
    ("left_shoulder", "left_elbow", "left_wrist"), ("right_shoulder", "right_elbow", "right_wrist"),
    ("left_elbow", "left_shoulder", "left_hip"), ("right_elbow", "right_shoulder", "right_hip"),
    ("left_shoulder", "left_hip", "left_knee"), ("right_shoulder", "right_hip", "right_knee"),
    ("left_hip", "left_knee", "left_ankle"), ("right_hip", "right_knee", "right_ankle"),
)
ALIGNMENT_JOINTS = ("left_shoulder", "right_shoulder", "left_hip", "right_hip", "left_knee", "right_knee")
