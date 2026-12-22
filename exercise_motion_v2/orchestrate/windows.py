"""When a local video's given window is rejected, find other repetition windows in the whole video.

Only the cheap 2D detector sees the video here (sampled to ``SEARCH_FPS``); each proposed window then
goes through the same review, reconstruction and gates as any other.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterator

from ..reconstruct import cache as shared, observe
from ..source import mirrored_parts, repetition_spans

SEARCH_FPS = 10.0
MAX_ALTERNATIVES = 4


def sampled_pose(video: Path, cache: Path, model: str) -> tuple[list[dict], float]:
    """(detector frames at about ``SEARCH_FPS``, width over height) of the whole ``video``."""
    digest = hashlib.sha256(Path(video).read_bytes()).hexdigest()
    stored = shared.entry("detections", "video_pose.json", digest, model, SEARCH_FPS, observe._code())
    if not cache.exists() and stored.exists():
        shared.copy(stored, cache)
    if cache.exists():
        kept = json.loads(cache.read_text())
        if (kept["video"], kept["model"]) == (digest, model):
            return kept["frames"], kept["aspect"]
    width, height, fps, _ = observe._probe(video)
    stride = max(1, round(fps / SEARCH_FPS))
    detector, frames, previous = observe._detector(model), [], None
    for n, image in enumerate(observe._frames(video, width, height)):
        if n % stride:
            continue
        result = detector(image, verbose=False)[0]
        joints = {}
        if result.keypoints is not None and len(result.boxes):
            boxes = result.boxes.xyxy.cpu().numpy()
            person = observe._follow(boxes, previous)
            previous = (boxes[person, :2] + boxes[person, 2:]) / 2
            joints = {observe.COCO_JOINTS[k]: [float(x) / width, float(y) / height]
                      for k, (x, y, score) in enumerate(result.keypoints.data[person].cpu().numpy())
                      if k in observe.COCO_JOINTS and score >= observe.MIN_JOINT_CONFIDENCE}
        frames.append({"sourceTimeSec": n / fps, "joints": joints})
    cache.parent.mkdir(parents=True, exist_ok=True)
    observe._write(cache, {"video": digest, "model": model, "aspect": width / height, "frames": frames})
    shared.copy(cache, stored)
    return frames, width / height


def alternatives(a, state: dict, clips: list) -> Iterator[dict]:
    """The selected rows; then, if a local video gave no accepted clip, its other repetition windows.

    Appended rows join ``state['selected']``, so a later run reuses them. Stops at the first accepted one.
    """
    yield from list(state["selected"])
    if clips or a.prepared_only or not a.video or not state["selected"]:
        return
    contract = json.loads(a.contract.read_text())
    if contract.get("completionMode", "return_to_start") != "return_to_start":
        return
    first = state["selected"][0]
    frames, aspect = sampled_pose(Path(first["video"]), a.out_dir / "video_pose.json", a.pose_model)
    tried = [row.get("repetition") or [row["start"], row["end"] or float("inf")]
             for row in state["selected"]]
    closing = repetition_spans(frames, aspect, limit=MAX_ALTERNATIVES + len(tried), closing_only=True)
    added = 0
    for start, end in repetition_spans(frames, aspect, limit=MAX_ALTERNATIVES + len(tried),
                                       mirrored=mirrored_parts(contract.get("bilateralExecution"))):
        start, end = round(start, 3), round(end, 3)
        if any(min(end, high) - max(start, low) > 0.5 * (end - start) and high - low < 2 * (end - start)
               for low, high in tried):
            continue  # the same window again
        row = {"id": first["id"], "video": first["video"], "start": start, "end": end, "searched": True,
               "measured": any(abs(start - a) < 0.01 and abs(end - b) < 0.01 for a, b in closing)}
        state["selected"].append(row)
        yield row
        added += 1
        if clips or added == MAX_ALTERNATIVES:
            return
