"""What the person in the selected cut moves, measured from its 2D track: a definition drafted from text cannot
know it. Completion mode and left/right coordination are not measured: the track did not decide them reliably.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from exercise_motion_v2.track2d import clean, torso_segment

LIMBS = {"upper_limb": ("shoulder", "elbow", "wrist"), "lower_limb": ("hip", "knee", "ankle")}
# Degrees an angle must sweep for its region to count as moving. On the repetition windows of the 16 cached
# movements, still limbs and hips reach 33 and working ones start at 42. A torso rotating less (a ring row
# sweeps 26, a still split squat 33) cannot be told from a still one.
MOVES_DEG = 35.0
SEEN = 0.5            # keypoint confidence at which a joint counts as seen
SEEN_SHARE = 0.5      # share of frames a joint chain must be seen in to be measured
# Torso lengths a wrist travels against the trunk. Hands holding a bar on the trunk read up to 0.44 (front view,
# foreshortened); hands that carry it read 0.73 and more (bench press, row, overhead press).
HAND_TRAVEL_TORSOS = 0.6
# Definition bar positions where the trunk carries the bar.
TRUNK_BAR = ("upper_back", "front_rack")


def _sweep(degrees: np.ndarray) -> float:
    turned = np.degrees(np.unwrap(np.radians(degrees)))
    return float(np.percentile(turned, 95) - np.percentile(turned, 5))


def _direction(vectors: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(vectors[:, 0], vectors[:, 1]))


def _seen(frames: Sequence[dict], aspect: float) -> list[tuple[dict, object]]:
    """``(confident joints, torso segment)`` of each cleaned frame that shows the torso."""
    frames = clean([{**f, "joints": {n: p for n, p in f["joints"].items()
                                      if f.get("jointConfidence", {}).get(n, 1.0) >= SEEN}} for f in frames], aspect)
    return [(f["joints"], t) for f in frames if (t := torso_segment(f["joints"], aspect))]


def _mid(joints: dict, part: str, aspect: float) -> np.ndarray:
    ends = [joints[n][:2] for n in (f"left_{part}", f"right_{part}") if n in joints]
    return np.mean(ends, axis=0) * (aspect, 1.0)


def hand_travel(frames: Sequence[dict], aspect: float) -> float | None:
    """Torso lengths the farther-moving wrist travels from the shoulders, in the trunk's own frame, so neither a
    tipping trunk nor a moving body counts; ``None`` when neither wrist is seen enough."""
    seen = [joints for joints, _ in _seen(frames, aspect)]
    if len(seen) < 8:
        return None
    trunk = np.array([_mid(j, "shoulder", aspect) - _mid(j, "hip", aspect) for j in seen])
    length = np.linalg.norm(trunk, axis=1)
    along = trunk / np.maximum(length, 1e-9)[:, None]
    travels = []
    for name in ("left_wrist", "right_wrist"):
        at = [i for i, j in enumerate(seen) if name in j]
        if len(at) < max(8, SEEN_SHARE * len(seen)):
            continue
        offset = np.array([np.array(seen[i][name][:2]) * (aspect, 1.0) - _mid(seen[i], "shoulder", aspect) for i in at])
        u = along[at]
        local = np.stack([(offset * u).sum(1), offset[:, 1] * u[:, 0] - offset[:, 0] * u[:, 1]], 1)
        travels.append(float(np.linalg.norm(np.ptp(np.percentile(local, (5, 95), axis=0), axis=0))))
    return round(max(travels) / float(np.median(length)), 2) if travels else None


def measure(frames: Sequence[dict], aspect: float) -> dict[str, float]:
    """Degrees swept per ``"<side> <region>"`` and by the ``torso``; unseen chains are absent.

    A limb moves when its middle joint bends, or its upper segment turns both in the picture and against the
    trunk: hanging from a tipping trunk turns it only against the trunk, carried by it only in the picture.
    The hips move when the thigh turns against the trunk.
    """
    seen = _seen(frames, aspect)
    if len(seen) < 8:
        return {}

    def point(joints, part):
        return _mid(joints, part, aspect)

    trunk = np.array([point(j, "hip") - point(j, "shoulder") for j, _ in seen])
    out = {"torso": _sweep(_direction(trunk))}
    for region, chain in LIMBS.items():
        for side in ("left", "right"):
            names = [f"{side}_{part}" for part in chain]
            at = [i for i, (j, _) in enumerate(seen) if all(n in j for n in names)]
            if len(at) < max(8, SEEN_SHARE * len(seen)):
                continue
            points = np.array([[seen[i][0][n][:2] for n in names] for i in at]) * (aspect, 1.0)
            upper, lower = points[:, 1] - points[:, 0], points[:, 2] - points[:, 1]
            picture, against = _direction(upper), _direction(upper) - _direction(trunk[at])
            bend = np.abs((_direction(lower) - _direction(upper) + 180.0) % 360.0 - 180.0)
            out[f"{side} {region}"] = max(_sweep(bend), min(_sweep(picture), _sweep(against)))
            if region == "lower_limb":
                out[f"{side} hips"] = _sweep(against)
    return {name: round(value, 1) for name, value in out.items()}


def moving_regions(measured: dict[str, float]) -> list[str]:
    """The definition's regions that move on either side."""
    return [region for region in ("upper_limb", "lower_limb", "hips", "torso")
            if any(value >= MOVES_DEG for name, value in measured.items() if name.split()[-1] == region)]


def apply(contract: dict, measured: dict[str, float], travel: float | None = None) -> dict:
    """``contract`` with the measured moving regions, and what it said before; unchanged when nothing moves.

    A declared torso stays: a small trunk rotation is below what the track shows.
    Arms whose hands stay on the trunk (``travel``, from ``hand_travel``) while it carries the bar are holding it:
    their angles read as moving when the upper arm points at the camera.
    """
    moving = moving_regions(measured)
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or {}
    if (definition.get("barPosition") in TRUNK_BAR and travel is not None and travel < HAND_TRAVEL_TORSOS):
        moving = [region for region in moving if region != "upper_limb"]
    if not moving:
        return contract
    declared = list(contract.get("primaryMovingRegions") or [])
    if "torso" in declared and "torso" not in moving:
        moving.append("torso")
    facts = {"primaryMovingRegions": moving,
             "referenceRegions": [r for r in contract.get("referenceRegions") or [] if r not in moving],
             "mustBeVisibleRegions": list(dict.fromkeys([*contract.get("mustBeVisibleRegions", []), *moving]))}
    out = {**contract, **facts, "measuredMovement": {
        "degrees": measured, "handTravelTorsos": travel, "declaredMovingRegions": declared}}
    if spec := contract.get("observableMotionSpec"):
        out["observableMotionSpec"] = {**spec, **facts}
    return out
