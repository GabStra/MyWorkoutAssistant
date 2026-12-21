"""Dense playback admission: margin families recomputed from the sampled candidate.

A margin family is an array whose entries must stay >= DENSE_NEGATIVE_MARGIN. Families are derived
from the sampled joints (bone constancy, floor, anatomy, knot agreement) plus producer-owned families.
"""
from __future__ import annotations

import numpy as np

from ..contracts import Artifact, Check, DenseSamples, digest
from . import kinematics, policy

OWNER = "validate.dense"


def expected_sample_count(frames: int, subdivisions: int, cyclic: bool) -> int:
    return frames * subdivisions if cyclic else (frames - 1) * subdivisions + 1


def margin_families(samples: DenseSamples, art: Artifact) -> dict[str, np.ndarray]:
    joints = samples.joints
    families: dict[str, np.ndarray] = {}
    for j, bone in kinematics.bone_lengths(joints, art.parents).items():
        families[f"bone:{art.names[j]}"] = policy.RIG_CONSISTENCY_METERS - np.abs(bone - bone[0])
    for j, name in enumerate(art.names):
        families[f"floor:{name}"] = joints[:, j, 1] - art.floor_y + policy.FLOOR_LIMIT_METERS
    for rule, excess in kinematics.anatomy_excess(joints, art.names, art.parents).items():
        families[f"anatomy:{rule}"] = -excess
    if samples.offset == 0.0:
        knots = joints[:: samples.subdivisions][: len(art.joints)]
        families["knot_pose"] = policy.RIG_CONSISTENCY_METERS - np.linalg.norm(knots - art.joints[: len(knots)], axis=-1).max(axis=-1)
    families.update({f"producer:{k}": np.asarray(v, dtype=float) for k, v in samples.margins.items()})
    return families


def margin_digest(families: dict[str, np.ndarray]) -> str:
    return digest({name: np.asarray(v) for name, v in sorted(families.items())})


def dense_checks(samples: DenseSamples | None, art: Artifact, offset: float) -> list[Check]:
    tag = f"dense{offset:g}"
    if samples is None:
        return [Check(f"{tag}:supplied", False, 0.0, 1.0, OWNER)]
    families = margin_families(samples, art)
    lowest = min(float(np.min(v)) for v in families.values())
    expected = expected_sample_count(len(art.joints), policy.DENSE_SUBDIVISIONS, art.cyclic)
    return [
        Check(f"{tag}:grid", samples.subdivisions == policy.DENSE_SUBDIVISIONS and samples.offset == offset
              and len(samples.joints) == expected, float(len(samples.joints)), float(expected), OWNER),
        Check(f"{tag}:clock_cyclic", samples.cyclic is art.cyclic, 0.0, 0.0, OWNER),
        Check(f"{tag}:margins", lowest >= policy.DENSE_NEGATIVE_MARGIN, lowest, policy.DENSE_NEGATIVE_MARGIN, OWNER),
        Check(f"{tag}:families", len(families) > 0, float(len(families)), 1.0, OWNER),
    ]
