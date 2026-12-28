"""Which side the video's floor claims are on, and where gravity is according to what rests on the floor.

Sides are chosen from geometry and the detector track, never from a model's left/right. Monocular gravity is
weak when the body is not upright, so floor supports also fix the floor: one rigid rotation for the whole clip
levels them, leaving articulation and every inter-joint distance unchanged.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ..mannequin import CONTACT_ENDS, contact_height
from .projection import ContactSpan, Pose2D
from .repair_record import Repair
from .skeleton import index_of

# Joint centre height above the floor when that part carries weight, beyond the knees, elbows and wrists.
RADIUS_M = {"hand": 0.025, "ankle": 0.07, "foot": 0.025}
MIN_TILT_DEG, MAX_TILT_DEG = 8.0, 100.0
MAX_RESIDUAL_M = 0.05
# Supports closer than this say nothing independent about the floor's slope: resting heights are known to
# MAX_RESIDUAL_M, which over a shorter baseline is more than the smallest slope worth correcting. A foot stacked
# on the other (side plank) sits about 0.15-0.2 m from it in a tilted reconstruction.
MIN_SPREAD_M = MAX_RESIDUAL_M / float(np.tan(np.radians(MIN_TILT_DEG)))


def body_contacts(observation: dict, pose: Pose2D) -> tuple[ContactSpan, ...]:
    """Spans for knees and hands reported continuously on the ground and still in the detector track.

    Keys per side: ``<side>Knee`` / ``<side>Hand`` in ("on_ground", "off_ground", "not_visible") and
    ``<side>KneeContactContinuity`` / ``<side>HandContactContinuity``. How many of a pair are claimed is
    taken from the observation, which ones from the track: the lowest in the picture. A claim the track
    does not support yields no span.
    """
    height = float(np.median(np.nanmax(pose.joints[:, :, 1], axis=1) - np.nanmin(pose.joints[:, :, 1], axis=1)))
    length = float(np.nanmax(np.linalg.norm(np.nanmax(pose.joints, axis=1) - np.nanmin(pose.joints, axis=1), axis=-1)))
    spans = []
    for part, joint in (("Knee", "knee"), ("Hand", "wrist")):
        claimed = sum(observation.get(side + part) == "on_ground"
                      and observation.get(side + part + "ContactContinuity") == "continuous"
                      for side in ("left", "right"))
        pair = [n for n in (f"left_{joint}", f"right_{joint}") if n in pose.names]
        pair.sort(key=lambda n: -np.median(pose.joints[:, list(pose.names).index(n), 1]))  # image rows grow down
        for name in pair[:claimed]:
            k = list(pose.names).index(name)
            travel = np.linalg.norm(np.ptp(pose.joints[:, k], axis=0))
            if np.all(pose.confidence[:, k] > 0) and travel <= 0.055 * max(height, length):
                spans.append(ContactSpan(name, 0.0, 1.0))
    return tuple(spans)


def resting_height(points: np.ndarray, names, joint: str) -> float:
    """Height of the joint centre above the surface its part rests on."""
    part = joint.split("_")[-1]
    return contact_height(points, names, joint) if part in CONTACT_ENDS else RADIUS_M[part]


def _plane(points):
    """(centroid, unit normal, second principal extent) of (N, 3)."""
    centre = points.mean(axis=0)
    _, singular, basis = np.linalg.svd(points - centre, full_matrices=False)
    return centre, basis[2], float(2 * singular[1] / np.sqrt(len(points)))


def feet_above(points: np.ndarray, names, supports) -> float:
    """How far the lowest declared foot rests above the lowest other declared floor support, when that is more
    than a support on the floor may (else 0). Only a measured gravity can say this: an inferred one tilts the
    whole body, which is what ``level_on_supports`` corrects.
    """
    idx = index_of(names)
    level = {joint: float(np.median(points[:, idx[joint], 1])) - resting_height(points, names, joint)
             for joint in supports if joint in idx}
    feet = [y for joint, y in level.items() if joint.split("_")[-1] in ("foot", "ankle")]
    others = [y for joint, y in level.items() if joint.split("_")[-1] not in ("foot", "ankle")]
    gap = min(feet) - min(others) if feet and others else 0.0
    return gap if gap > MAX_RESIDUAL_M else 0.0


def level_on_supports(points: np.ndarray, names, contacts: dict,
                      level: bool = True) -> tuple[np.ndarray, dict, tuple[Repair, ...]]:
    """``contacts`` maps joint name to a (T,) mask of bearing on the floor; returns points, contacts, record.

    Supports stacked over a lower one add nothing about the slope. Three or more spread apart give a plane,
    two give the slope along the line joining them. A stacked support still well above the level floor
    afterwards is not on it, and its claim is dropped. ``level=False`` keeps a measured gravity: nothing is turned.
    """
    idx = index_of(names)
    masks = {n: np.asarray(m, bool) for n, m in (contacts or {}).items()
             if n in idx and n.split("_")[-1] in {*RADIUS_M, *CONTACT_ENDS} and np.any(m)}

    def resting(clip, name):
        position = np.median(clip[masks[name], idx[name]], axis=0)
        return position - [0.0, resting_height(clip, names, name), 0.0]

    base: list[str] = []
    for name in sorted(masks, key=lambda n: resting(points, n)[1]):
        if all(np.linalg.norm((resting(points, name) - resting(points, other))[[0, 2]]) >= MIN_SPREAD_M
               for other in base):
            base.append(name)
    if len(base) < 2:
        return points, contacts, ()
    support = np.array([resting(points, n) for n in base])
    centre, normal, spread = _plane(support) if len(base) > 2 else (support.mean(axis=0), None, 0.0)
    if normal is None or spread < MIN_SPREAD_M:  # a line: turn only what it determines
        along = np.linalg.svd(support - centre, full_matrices=False)[2][0]
        normal = np.array([0.0, 1.0, 0.0]) - along[1] * along
        if np.linalg.norm(normal) < 1e-6:
            return points, contacts, ()
        normal /= np.linalg.norm(normal)
        if normal[1] < 0:
            normal = -normal
    elif (points.reshape(-1, 3).mean(axis=0) - centre) @ normal < 0:  # the body is on the supported side
        normal = -normal
    tilt = float(np.degrees(np.arccos(np.clip(normal[1], -1.0, 1.0))))
    out, record = points, ()
    heights = np.array([resting(points, n)[1] for n in base])
    off_level = float(np.abs(heights - np.median(heights)).max()) > MAX_RESIDUAL_M  # else it already is a floor
    if level and tilt >= MIN_TILT_DEG and off_level:
        turn = np.cross(normal, [0.0, 1.0, 0.0])
        if tilt > MAX_TILT_DEG or np.linalg.norm(turn) < 1e-9:
            return points, contacts, (Repair("support_tilt", "body", tilt, tilt, False, "tilt exceeds the bound"),)
        rotation = Rotation.from_rotvec(turn / np.linalg.norm(turn) * np.radians(tilt))
        turned = rotation.apply(points.reshape(-1, 3) - centre).reshape(points.shape) + centre

        def residual(clip):
            rest = np.array([resting(clip, n)[1] for n in base])
            floor = float(np.median(rest))
            sunk = max(0.0, floor - float(np.percentile(clip[:, :, 1].min(axis=1), 50)))
            return float(np.abs(rest - floor).max()), sunk

        (old_error, old_sunk), (new_error, new_sunk) = residual(points), residual(turned)
        reason = ("contacts still do not share a level floor"
                  if new_error > MAX_RESIDUAL_M or new_error > 0.5 * old_error
                  else "more of the body would go through the floor" if new_sunk > old_sunk + 0.02 else "")
        record = (Repair("support_tilt", "body", old_error, new_error, not reason, reason),)
        if reason:
            return points, contacts, record
        out = turned
    floor = float(np.median([resting(out, n)[1] for n in base]))
    floating = [n for n in masks if n not in base and resting(out, n)[1] - floor > MAX_RESIDUAL_M]
    record += tuple(Repair("support_claim", n, float(resting(out, n)[1] - floor), 0.0, True, "not on the floor")
                    for n in floating)
    kept = {n: np.zeros_like(m) if n in floating else m for n, m in contacts.items()}
    return out, kept, record
