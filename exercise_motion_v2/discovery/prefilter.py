"""Pose prefilter decision math. Keypoints arrive from the edge (COCO-17, pixels, per sampled frame)."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from exercise_motion_v2.discovery import policy as P

REQUIRED = np.arange(5, 17)        # COCO shoulders..ankles, the joints a full-body source must show
UPPER_REQUIRED = np.arange(5, 13)   # COCO shoulders..hips, for upper-body-only exercises
_MICRO_ROM_TERMS = ("shrug", "scapular", "retraction", "protraction", "wrist", "calf")


def is_micro_rom(contract: dict | None) -> bool:
    """True for small-excursion exercises whose real movement is below 7% of full body height."""
    if not contract:
        return False
    label = f"{contract.get('exerciseKey') or ''} {contract.get('exerciseName') or ''}".lower()
    return any(term in label for term in _MICRO_ROM_TERMS)


@dataclass(frozen=True)
class PoseScore:
    score: float
    blocking: tuple[str, ...]


def _box(person: np.ndarray, joints: np.ndarray = REQUIRED):
    seen = person[joints][person[joints, 2] >= P.MIN_KEYPOINT_CONFIDENCE]
    if len(seen) < 3:
        return None
    return seen[:, 0].min(), seen[:, 1].min(), seen[:, 0].max(), seen[:, 1].max()


def _dominant(people: list[np.ndarray], joints: np.ndarray = REQUIRED):
    boxes = [(b, p) for p in people if (b := _box(p, joints)) is not None]
    return max(boxes, key=lambda bp: (bp[0][2] - bp[0][0]) * (bp[0][3] - bp[0][1]), default=None)


def _unit(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


def _camera_stability(boxes: list, w: int, h: int) -> float:
    if len(boxes) < 3:
        return 0.5
    centers = np.array([((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in boxes])
    scale = np.array([(b[3] - b[1]) / h for b in boxes])
    step = np.median(np.hypot(*np.diff(centers, axis=0).T)) / math.hypot(w, h)
    return _unit(1 - step / 0.12 - (scale.max() - scale.min()) / max(np.median(scale), 1e-6) / 1.25)


def _joint_ranges(dom: list, boxes: list, joints: np.ndarray = REQUIRED) -> np.ndarray:
    """Per required joint: travel of its box-centred track in body heights (NaN when rarely seen)."""
    tracks = np.full((len(dom), len(joints), 2), np.nan)
    for i, (p, b) in enumerate(zip(dom, boxes)):
        ok = p[joints, 2] >= P.MIN_KEYPOINT_CONFIDENCE
        tracks[i, ok] = p[joints][ok, :2] - [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
    height = max(float(np.median([b[3] - b[1] for b in boxes])), 1.0)
    span = np.nanmax(tracks, axis=0) - np.nanmin(tracks, axis=0)
    rare = np.isfinite(tracks[..., 0]).sum(axis=0) < max(3, len(dom) // 2)
    return np.where(rare, np.nan, np.hypot(*span.T) / height)


def score_window(samples: list[list[np.ndarray]], width: int, height: int, requires_motion: bool = True,
                 cropped_legs_ok: bool = False, allow_micro_rom: bool = False) -> PoseScore:
    """``samples``: per frame, one (17, 3) array per detected person. ``requires_motion`` is False for holds."""
    joints = UPPER_REQUIRED if cropped_legs_ok else REQUIRED
    picks = [_dominant(f, joints) for f in samples]
    present = [p for p in picks if p]
    if not present:
        return PoseScore(0.0, ("no_person_detected",))
    boxes, dom = [b for b, _ in present], [p for _, p in present]
    big = lambda f: sum(1 for p in f if (b := _box(p, joints)) and (b[3] - b[1]) / height >= P.SIGNIFICANT_PERSON_SCALE)  # noqa: E731
    counts = np.array([big(f) for f in samples])
    single = float((counts == 1).mean())
    seen = np.array([p[joints, 2] >= P.MIN_KEYPOINT_CONFIDENCE for p in dom])
    coverage = float(seen.mean())
    joint_cov = seen.mean(axis=0)
    whole = coverage * len(present) / len(samples)
    scale = float(np.median([(b[3] - b[1]) / height for b in boxes]))
    margin = max(8.0, min(width, height) * 0.04)
    xy = np.array([p[joints, :2] for p in dom])
    inside = (xy >= margin).all(-1) & (xy[..., 0] <= width - margin) & (xy[..., 1] <= height - margin)
    crop = float(inside[seen].mean()) if seen.any() else 0.0
    camera = _camera_stability(boxes, width, height)
    ranges = _joint_ranges(dom, boxes, joints) if len(dom) >= 3 else np.full(len(joints), np.nan)
    motion = _unit(np.nanmax(ranges) / P.MOTION_STRENGTH_FULL_RANGE) if np.isfinite(ranges).any() else 0.0
    active = np.nan_to_num(ranges) >= P.ACTIVE_JOINT_MIN_RANGE
    active_vis = float(joint_cov[active].mean()) if active.any() else 0.0
    w = P.SCORE_WEIGHTS
    score = _unit(single * w["single"] + coverage * w["coverage"] + whole * w["visibility"]
                  + _unit(scale / P.MIN_BODY_SCALE) * w["scale"] + crop * w["crop"] + camera * w["camera"]
                  + motion * w["motion"] + active_vis * w["active"])
    checks = {"multiple_people": float((counts > 1).mean()) > 1.0 - P.MIN_SINGLE_PERSON_RATIO,
              "no_person_detected": float((counts == 0).mean()) > 1.0 - P.MIN_SINGLE_PERSON_RATIO,
              "low_keypoint_coverage": coverage < P.MIN_KEYPOINT_COVERAGE,
              "low_required_joint_visibility": whole < P.MIN_WHOLE_VISIBILITY
              or np.percentile(joint_cov, 10) < P.MIN_JOINT_P10_COVERAGE,
              "small_body": scale < P.MIN_BODY_SCALE, "cropped_body": crop < P.FULL_BODY_SAFE_RATIO,
              "camera_or_track_instability": camera < P.MIN_CAMERA_STABILITY,
              "weak_body_joint_motion": requires_motion and not allow_micro_rom and motion < P.MIN_MOTION_STRENGTH,
              "low_active_joint_visibility": requires_motion and not allow_micro_rom and active_vis < P.MIN_ACTIVE_VISIBILITY}
    return PoseScore(score, tuple(name for name, bad in checks.items() if bad))
