"""How well a video suits reconstruction: ``score_window`` over windows spread across it, plus what one window
cannot tell. A ranking preference and a warning, never a rejection.

Candidates are ranked on each measure separately and the ranks added, so no new thresholds or weights are fitted.
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
from pathlib import Path

import numpy as np

from exercise_motion_v2 import cache, track2d
from exercise_motion_v2.discovery import edge, prefilter
from exercise_motion_v2.discovery import policy as P
from exercise_motion_v2.discovery.model import ClientError, Window
from exercise_motion_v2.discovery.prefilter import _dominant, score_window
from exercise_motion_v2.source import repetition
from exercise_motion_v2.source.repetition import repetition_spans, shots
from exercise_motion_v2.track2d import clean, torso_segment

JOINTS = {5: "left_shoulder", 6: "right_shoulder", 7: "left_elbow", 8: "right_elbow", 9: "left_wrist",
          10: "right_wrist", 11: "left_hip", 12: "right_hip", 13: "left_knee", 14: "right_knee",
          15: "left_ankle", 16: "right_ankle"}
ARM, LEG = ("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle")
# The definition's regions as joint parts, and the limb chain whose movement shows each.
REGIONS = {"hands": ("wrist",), "elbows": ("elbow",), "shoulders": ("shoulder",), "torso": ("shoulder", "hip"),
           "hips": ("hip",), "knees": ("knee",), "feet": ("ankle",), "upper_limb": ARM, "lower_limb": LEG}
CHAINS = {"upper_limb": ARM, "hands": ARM, "elbows": ARM, "lower_limb": LEG, "feet": LEG, "knees": LEG, "hips": LEG}


def spread_windows(duration_s: float) -> list[tuple[float, float]]:
    """At most ``SUITABILITY_SPAN_S`` of ``WINDOW_S`` windows, spread from the start of the video to its end."""
    length = min(P.WINDOW_S, duration_s)
    count = max(1, min(int(duration_s // length), int(P.SUITABILITY_SPAN_S // P.WINDOW_S)))
    return [(float(start), float(start + length)) for start in np.linspace(0.0, duration_s - length, count)] \
        if count > 1 else [((duration_s - length) / 2, (duration_s + length) / 2)]


def _frames(windows: list, width: int, height: int) -> list[dict]:
    frames = []
    for start, samples in windows:
        for n, people in enumerate(samples):
            main = _dominant(people)
            joints = {} if main is None else {
                name: [float(main[1][k, 0]) / width, float(main[1][k, 1]) / height]
                for k, name in JOINTS.items() if main[1][k, 2] >= P.MIN_KEYPOINT_CONFIDENCE}
            frames.append({"sourceTimeSec": start + n / P.POSE_SAMPLE_FPS, "joints": joints})
    return frames


def _observed(frames: list[dict], regions: list[str]) -> float:
    """Legacy ``reconstruction_observability``: average and worst coverage of the needed joints, and their gaps."""
    parts = dict.fromkeys(p for r in regions for p in REGIONS.get(r, ())) or dict.fromkeys(ARM + LEG)
    seen = np.array([[f"{side}_{part}" in f["joints"] for side in ("left", "right") for part in parts]
                     for f in frames])
    gap = longest = np.zeros(seen.shape[1])
    for row in seen:
        gap = np.where(row, 0, gap + 1)
        longest = np.maximum(longest, gap)
    coverage = seen.mean(axis=0)
    return float(.5 * coverage.mean() + .3 * coverage.min() + .2 * (1 - longest.max() / len(frames)))


def _in_plane(frames: list[dict], aspect: float, chains: list) -> float:
    """Share of the moving limbs' change that happens across the image.

    A limb that swings in the image plane moves its tip and keeps its drawn length; one that swings in depth mostly
    changes length. Both are in torso lengths, so the ratio compares between videos.
    """
    torsos = [t[1] for f in frames if (t := torso_segment(f["joints"], aspect))]
    if not torsos:
        return 0.0
    torso, shares = float(np.median(torsos)), []
    for chain in chains:
        for side in ("left", "right"):
            names = [f"{side}_{part}" for part in chain]
            track = np.array([[f["joints"][n] for n in names] for f in frames
                              if all(n in f["joints"] for n in names)], float).reshape(-1, len(names), 2) * (aspect, 1.0)
            if len(track) < 8:
                continue
            travel = np.linalg.norm(np.subtract(*np.percentile(track[:, 2] - track[:, 0], (95, 5), axis=0))) / torso
            lengths = np.linalg.norm(np.diff(track, axis=1), axis=-1)
            stretch = np.subtract(*np.percentile(lengths, (95, 5), axis=0)).sum() / torso
            shares.append((travel, travel / max(travel + stretch, 1e-9)))
    # the limb that moves most speaks: a resting side has no direction
    return float(max(shares)[1]) if shares else 0.0


def _feet_cropped(windows: list, height: int) -> bool:
    """Legacy ``required_feet_cropped``: no ankle ever seen and the body running off the bottom of the frame."""
    mains = [main for _, samples in windows for people in samples if (main := _dominant(people))]
    if len(mains) < 8 or any((m[1][[15, 16], 2] >= P.MIN_KEYPOINT_CONFIDENCE).any() for m in mains):
        return False
    return float(np.mean([m[0][3] >= .97 * height for m in mains])) >= .9


def measure(windows: list, width: int, height: int, contract: dict) -> dict:
    """``windows``: (start_s, detector samples) pairs. Returns measures (larger is better) and warnings."""
    moving = contract.get("completionMode") != "stable_hold"
    scored = [score_window(samples, width, height, moving) for _, samples in windows]
    best = max(scored, key=lambda s: (not s.blocking, s.score))
    frames, aspect = _frames(windows, width, height), width / height
    cleaned = clean(frames, aspect)
    longest = max(shots(frames, aspect), key=lambda r: r[1] - r[0], default=(0, 0))
    chains = list(dict.fromkeys(CHAINS[r] for r in contract.get("primaryMovingRegions", ()) if r in CHAINS))
    values = {"pose": best.score,
              "usable_windows": float(np.mean([not s.blocking for s in scored])),
              "observed": _observed(frames, contract.get("mustBeVisibleRegions")
                                    or contract.get("primaryMovingRegions") or []),
              "in_plane": _in_plane(cleaned[longest[0]:longest[1]], aspect, chains or [ARM, LEG])}
    warnings = list(best.blocking)
    if moving:
        values["repetitions"] = len(repetition_spans(
            frames, aspect, closing_only=True, regions=tuple(contract.get("primaryMovingRegions") or ())))
    if contract.get("groundContactMode") == "continuous":
        cropped = _feet_cropped(windows, height)
        values["feet_in_frame"] = float(not cropped)
        warnings += ["required_ground_support_cropped"] if cropped else []
    return {"values": values, "warnings": warnings}


def rank(measures: list[dict | None]) -> list[int]:
    """Indices, best first. ``None`` (not measurable) goes last; ties keep the given order.

    The given order (title match, then search order) counts as one more measure: it carries the equipment and
    variant named in the title, which the detector cannot see.
    """
    known = [i for i, m in enumerate(measures) if m is not None]
    total = {i: float(n) for n, i in enumerate(known)}
    for key in sorted({k for i in known for k in measures[i]["values"]}):
        values = np.array([measures[i]["values"].get(key, 0.0) for i in known])
        for i, value in zip(known, values):
            total[i] += float((values > value).sum()) + 0.5 * float((values == value).sum() - 1)
    return sorted(known, key=lambda i: (total[i], i)) + [i for i, m in enumerate(measures) if m is None]

def survey(path: Path, detector: edge.PoseDetector, contract: dict) -> dict:
    """``measure`` over windows spread across ``path``, cached by the video's content."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    code = [hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
            for module in (sys.modules[__name__], prefilter, P, repetition, track2d)]
    stored = cache.entry("suitability", "measures.json", digest, Path(detector.model_path).name, code,
                         [contract.get(k) for k in ("primaryMovingRegions", "mustBeVisibleRegions",
                                                    "completionMode", "groundContactMode")])
    if stored.is_file():
        return json.loads(stored.read_text())
    duration = edge.duration_s(path)
    windows, width, height = [], 0, 0
    for start, end in spread_windows(duration):
        try:
            samples, width, height = detector.samples(path, Window(start, end))
        except ClientError:
            continue  # a window at the very end can hold no frame
        windows.append((start, samples))
    if not windows:
        raise ClientError(f"no frames to measure: {path.name}")
    out = measure(windows, width, height, contract)
    stored.parent.mkdir(parents=True, exist_ok=True)
    partial = stored.with_suffix(f".{threading.get_ident()}.part")
    partial.write_text(json.dumps(out))
    partial.replace(stored)
    return out
