"""A cheap look at a video before reconstruction: a few short bursts through ViTPose-H."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import cv2
import numpy as np

from exercise_motion_v2.discovery import edge
from exercise_motion_v2.discovery.model import ClientError
from exercise_motion_v2.people import fast_people

BURSTS, BURST_FRAMES, BURST_FPS = 6, 9, 6.0  # six 1.5 s looks spread over the video
FRAME_WIDTH = 960
SEEN = 0.5  # keypoint score at which a joint counts as seen

# Set where 75 cached videos, labelled by eye, separate; nothing else measured here does (see ``screen_video``).
# (shoulder, hip width over torso length): side views 0.06-0.44, front views 0.47 and up. Three-quarter views
# run 0.10-0.76, across both, so either requirement may take or leave one.
FRONT_VIEW_RATIO = 0.47
MIN_WHOLE_BODY = 0.6    # 4+ of 6 spread-out bursts full-body; tolerates intro/outro or brief overhead crops
MIN_USABLE_SHARE = 0.5  # policy: half the looks must show someone at all
MAX_OTHER_PEOPLE = 0.5  # coaches, classes and two-view composites 0.56-1.0; passers-by 0.0

# COCO-17 (left, right) indices
PAIRS = {"shoulder": (5, 6), "elbow": (7, 8), "wrist": (9, 10), "hip": (11, 12), "knee": (13, 14), "ankle": (15, 16)}
ARMS, LEGS = ((5, 7, 9), (6, 8, 10)), ((11, 13, 15), (12, 14, 16))
# The definition's moving regions as limbs; an unknown or absent region leaves all four in play.
REGION_LIMBS = {"upper_limb": ARMS, "hands": ARMS, "elbows": ARMS,
                "lower_limb": LEGS, "feet": LEGS, "knees": LEGS, "hips": LEGS}

Detector = Callable[[list], list]  # BGR images -> per image a list of (17, 3) people


@dataclass(frozen=True)
class ScreenResult:
    ok: bool
    score: float
    reasons: tuple[str, ...]
    measurements: dict


def sample_bursts(path: Path) -> list[list[np.ndarray]]:
    """``BURSTS`` runs of consecutive BGR frames, spread between the start and the end of the video."""
    duration = edge.duration_s(path)
    width, height = edge.probe_size(path)
    if width > FRAME_WIDTH:
        width, height = FRAME_WIDTH, round(height * FRAME_WIDTH / width / 2) * 2
    length = BURST_FRAMES / BURST_FPS
    bursts = []
    for start in np.unique(np.linspace(0.04, 0.96, BURSTS) * max(duration - length, 0.0)):
        raw = edge._run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-vf",
                         f"fps={BURST_FPS},scale={width}:{height}", "-frames:v", str(BURST_FRAMES),
                         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], 120)
        frames = np.frombuffer(raw, np.uint8).reshape(-1, height, width, 3)
        if len(frames):
            bursts.append(list(frames))
    if not bursts:
        raise ClientError(f"no frames to screen: {path.name}")
    return bursts


def _box(person: np.ndarray):
    seen = person[5:][person[5:, 2] >= SEEN]
    if len(seen) < 3:
        return None
    return np.r_[seen[:, :2].min(0), seen[:, :2].max(0)]


def _subject(burst: list[list[np.ndarray]]) -> tuple[list, list]:
    """Per frame the followed person (or None), and whether someone else of comparable size is there."""
    subject, others, previous = [], [], None
    for people in burst:
        found = [(box, person) for person in people if (box := _box(person)) is not None]
        if not found:
            subject.append(None)
            others.append(False)
            continue
        areas = [float(np.prod(box[2:] - box[:2])) for box, _ in found]
        centres = [(box[:2] + box[2:]) / 2 for box, _ in found]
        at = int(np.argmax(areas)) if previous is None else \
            int(np.argmin([np.linalg.norm(c - previous) for c in centres]))
        previous = centres[at]
        subject.append(found[at][1])
        others.append(any(n != at and area >= 0.4 * areas[at] for n, area in enumerate(areas)))
    return subject, others


def _torso(person: np.ndarray) -> float | None:
    ends = []
    for part in ("shoulder", "hip"):
        points = person[list(PAIRS[part])]
        points = points[points[:, 2] >= SEEN, :2]
        if not len(points):
            return None
        ends.append(points.mean(0))
    return float(np.linalg.norm(ends[0] - ends[1]))


UPPER_ONLY_REGIONS = frozenset({"upper_limb", "hands", "elbows", "torso"})
UPPER_PAIRS = ("shoulder", "elbow", "wrist", "hip")
_LOWER_BODY_TERMS = (
    "squat", "lunge", "deadlift", "calf", "step-up", "step up", "split", "hip thrust", "glute bridge",
    "nordic", "leg curl", "leg extension", "leg press", "clamshell", "walk", "carry", "thruster", "clean",
    "snatch", "jerk", "hip airplane", "back extension", "pedal", "climb", "burpee",
)
_UPPER_BODY_TERMS = (
    "curl", "triceps", "french press", "skull crusher", "shoulder press", "overhead press", "bench press",
    "floor press", "chest press", "chest fly", "cable fly", "dumbbell fly", "lateral raise", "front raise",
    "rear delt", "shrug", "scapular", "wrist", "face pull", "pull-up", "pull up", "chin-up", "chin up",
    "row", "pulldown", "pushdown", "dip", "push-up", "push up", "pallof",
)


def allow_cropped_legs(contract: dict | None) -> bool:
    """True when only the upper body + trunk/hips must be visible to screen a video."""
    if not contract:
        return False
    regions = {r for r in (contract.get("primaryMovingRegions") or ()) if r}
    if regions:
        return regions <= UPPER_ONLY_REGIONS
    label = f"{contract.get('exerciseKey') or ''} {contract.get('exerciseName') or ''}".lower()
    if any(t in label for t in _LOWER_BODY_TERMS):
        return False
    support = (contract.get("startPoseConstraints") or {}).get("supportMode")
    if support in ("seated", "hanging"):
        return True
    return any(t in label for t in _UPPER_BODY_TERMS)


def required_pairs(moving_regions: Sequence[str] = (), cropped_legs_ok: bool = False) -> tuple[str, ...]:
    """Full body by default; upper-body-only exercises only require trunk/hips + arms inside the frame."""
    if cropped_legs_ok:
        return UPPER_PAIRS
    regions = {r for r in moving_regions if r}
    if regions and regions <= UPPER_ONLY_REGIONS:
        return UPPER_PAIRS
    return tuple(PAIRS.keys())


def _whole(person: np.ndarray, width: int, height: int,
           pairs: Sequence[str] = tuple(PAIRS.keys())) -> bool:
    """Every required body part is seen inside the picture on at least one side (a side view hides the far one)."""
    margin = 0.01 * min(width, height)

    def inside(k):
        x, y, score = person[k]
        return score >= SEEN and margin <= x <= width - margin and margin <= y <= height - margin

    return all(inside(left) or inside(right) for part in pairs for left, right in (PAIRS[part],))


def _moving(subject: list, torso: float, limbs: Sequence) -> dict[tuple, float]:
    """Per limb, how far its end travels from its root, in torso lengths."""
    travel = {}
    for limb in limbs:
        root, _, tip = limb
        track = np.array([p[tip, :2] - p[root, :2] for p in subject
                          if p is not None and p[tip, 2] >= SEEN and p[root, 2] >= SEEN])
        travel[limb] = 0.0 if len(track) < 4 else \
            float(np.linalg.norm(np.subtract(*np.percentile(track, (90, 10), axis=0))) / torso)
    return travel


def _swaps(subject: list, torso: float) -> tuple[int, int]:
    """(left/right exchanges, steps where one could be told) between neighbouring frames."""
    swapped = eligible = 0
    for a, b in zip(subject, subject[1:]):
        if a is None or b is None:
            continue
        for pair in map(list, PAIRS.values()):
            p, q = a[pair], b[pair]
            if min(p[:, 2].min(), q[:, 2].min()) < SEEN \
                    or min(np.linalg.norm(x[0, :2] - x[1, :2]) for x in (p, q)) < 0.25 * torso:
                continue
            eligible += 1
            direct = np.linalg.norm(p[:, :2] - q[:, :2], axis=1).sum()
            swapped += np.linalg.norm(p[:, :2] - q[::-1, :2], axis=1).sum() < 0.5 * direct
    return swapped, eligible


def _camera_drift(frames: list, subject: list) -> float | None:
    """Background travel over one burst as a share of the diagonal; None when the background has no texture."""
    grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]
    height, width = grays[0].shape
    mask = np.full((height, width), 255, np.uint8)
    for person in subject:
        if person is not None and (box := _box(person)) is not None:
            pad = 0.15 * (box[2:] - box[:2])
            x0, y0 = np.maximum(box[:2] - pad, 0).astype(int)
            x1, y1 = (box[2:] + pad).astype(int)
            mask[y0:y1, x0:x1] = 0
    steps = []
    for a, b in zip(grays, grays[1:]):
        points = cv2.goodFeaturesToTrack(a, 200, 0.01, 8, mask=mask)
        if points is None or len(points) < 12:
            continue
        moved, status, _ = cv2.calcOpticalFlowPyrLK(a, b, points, None)
        kept = status.ravel() == 1
        if kept.sum() >= 12:
            steps.append(np.median((moved - points)[kept].reshape(-1, 2), axis=0))
    if len(steps) < len(grays) // 2:
        return None
    drift = np.abs(np.cumsum(steps, axis=0)).max(axis=0)
    return float(np.linalg.norm(drift) / np.hypot(width, height))


def measure(bursts: list, detections: list, moving_regions: Sequence[str] = (),
            cropped_legs_ok: bool = False) -> dict:
    """``detections``: per burst, per frame, the people found. None means nothing could be measured.

    Bursts without a subject (titles, talking heads cut off at the chest) only count against ``usable_share``.
    """
    limbs = tuple(dict.fromkeys(limb for region in moving_regions for limb in REGION_LIMBS.get(region, ()))) \
        or ARMS + LEGS
    pairs = required_pairs(moving_regions, cropped_legs_ok=cropped_legs_ok)
    height, width = bursts[0][0].shape[:2]
    rows, views, sizes, scores = [], [], [], []
    swapped = eligible = 0
    for frames, found in zip(bursts, detections):
        subject, others = _subject(found)
        people = [p for p in subject if p is not None]
        torsos = [t for p in people if (t := _torso(p))]
        if len(people) < 0.7 * len(frames) or not torsos:
            continue
        torso = float(np.median(torsos))
        travel = _moving(subject, torso, limbs)
        top = max(travel.values())
        moving = [limb for limb, t in travel.items() if t >= 0.5 * top] if top >= 0.15 else list(limbs)
        joints = [k for limb in moving for k in limb]
        limb_scores = np.array([[p[k, 2] for k in joints] for p in people])
        scores.append(float(np.minimum(limb_scores, 1.0).mean()))
        for p in people:
            seps = [np.linalg.norm(p[a, :2] - p[b, :2]) for a, b in (PAIRS["shoulder"], PAIRS["hip"])
                    if min(p[a, 2], p[b, 2]) >= SEEN]
            if seps and (own := _torso(p)):
                views.append(float(np.mean(seps)) / max(own, 0.5 * torso))
            box = _box(p)
            sizes.append(float(max(box[2:] - box[:2])) / height)
        a, b = _swaps(subject, torso)
        swapped, eligible = swapped + a, eligible + b
        rows.append({"whole": float(np.mean([_whole(p, width, height, pairs) for p in people])),
                     "limbs": float((limb_scores >= SEEN).mean()),
                     "travel": top,
                     "others": float(np.mean(others)),
                     "drift": _camera_drift(frames, subject)})

    def median(values):
        values = [v for v in values if v is not None]
        return round(float(np.median(values)), 3) if values else None

    return {"usable_share": round(len(rows) / len(bursts), 3),
            "whole_body": median(r["whole"] for r in rows),
            "limb_visibility": median(r["limbs"] for r in rows),
            "limb_score": median(scores),
            "limb_travel": median(r["travel"] for r in rows),
            "swap_rate": round(swapped / eligible, 3) if eligible >= 20 else None,
            "view_ratio": median(views),
            "body_size": median(sizes),
            "camera_drift": median(r["drift"] for r in rows),
            "other_people": median(r["others"] for r in rows)}


def screen_video(path: Path, motion_view: str, moving_regions: Sequence[str] = (),
                 detect: Detector = fast_people, cropped_legs_ok: bool = False) -> ScreenResult:
    """Whether ``path`` is worth reconstructing. ``motion_view``: the view the movement needs, "side", "front"
    or "either". ``moving_regions``: the definition's ``primaryMovingRegions``, to read the right limbs.

    ``ok`` is False only for ``reasons``; ``score`` (0-1, larger is better) ranks videos. Limb confidence,
    left/right exchanges, limb travel, body size and camera drift are measured but reject nothing: they did not
    separate good videos from poor ones. The view is the median over the whole video.
    Raises ``ClientError`` when the file cannot be read.
    """
    if motion_view not in ("side", "front", "either"):
        raise ValueError(f"unknown motion view: {motion_view}")
    bursts = sample_bursts(Path(path))
    flat = detect([frame for burst in bursts for frame in burst])
    ends = np.cumsum([0] + [len(burst) for burst in bursts])
    values = measure(bursts, [flat[a:b] for a, b in zip(ends, ends[1:])], moving_regions,
                     cropped_legs_ok=cropped_legs_ok)
    if values["usable_share"] < MIN_USABLE_SHARE:
        return ScreenResult(False, 0.0, ("no_person",), values)
    ratio = values["view_ratio"]
    front = ratio is not None and ratio >= FRONT_VIEW_RATIO
    # Track-stable background people (e.g. spin class or mirror reflection) only demote score via other_people;
    # keep rejecting when swaps occur or swap_rate could not be measured reliably.
    swapped = values["swap_rate"] is None or values["swap_rate"] > 0.0
    checks = {"body_not_in_frame": values["whole_body"] < MIN_WHOLE_BODY,
              "second_person": values["other_people"] > MAX_OTHER_PEOPLE and swapped}
    # Three-quarter views overlap both front and side ratios (0.10-0.76), so view mismatch demotes ``score`` via
    # ``fit`` below instead of hard-rejecting usable candidates before reconstruction.
    reasons = tuple(name for name, bad in checks.items() if bad)
    fit = 1.0  # how squarely the camera shows the plane the movement needs
    if motion_view != "either" and ratio is not None:
        short = FRONT_VIEW_RATIO - ratio if motion_view == "front" else ratio - 0.25
        fit = float(np.clip(1.0 - short / 0.4, 0.0, 1.0))
        if front != (motion_view == "front"):
            fit *= 0.4
    score = values["usable_share"] * values["whole_body"] * (1.0 - values["other_people"]) * fit \
        * (1.0 - min((values["camera_drift"] or 0.0) * 5.0, 0.5))
    return ScreenResult(not reasons, round(float(score), 3), reasons, values)
