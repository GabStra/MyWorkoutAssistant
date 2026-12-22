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
from .emit import slugify

SEARCH_FPS = 10.0
MAX_ALTERNATIVES = 4


def _from_detection(record: Path, video_sha: str, model: str, stride: int, fps: float) -> list[dict] | None:
    """Frames sampled from an every-frame detection of the whole video, if ``record`` is one."""
    if not record.exists():
        return None
    kept = json.loads(record.read_text())
    clock = record.parent / f"{record.parent.name}.source_frame_clock.json"
    if kept.get("detectorModel") != model or not clock.exists():
        return None
    exposures = json.loads(clock.read_text())
    if exposures["sourceVideoSha256"] != video_sha or exposures["frames"][0]["sourceFrameIndex"] != 0:
        return None
    return [{"sourceTimeSec": n / fps, "joints": frame["joints"]}
            for n, frame in enumerate(kept["pose"]["frames"]) if not n % stride]


def sampled_pose(video: Path, cache: Path, model: str, detection: Path | None = None) -> tuple[list[dict], float]:
    """(detector frames at about ``SEARCH_FPS``, width over height) of the whole ``video``.

    ``detection`` is the whole-video detector record, when one was already made; it saves a second decode.
    """
    digest = hashlib.sha256(Path(video).read_bytes()).hexdigest()
    stored = shared.entry("detections", "video_pose.json", digest, model, SEARCH_FPS, observe._code())
    if not cache.exists() and stored.exists():
        shared.copy(stored, cache)
    if cache.exists():
        kept = json.loads(cache.read_text())
        if (kept["video"], kept["model"]) == (digest, model):
            return kept["frames"], kept["aspect"]
    width, height, fps, times = observe._probe(video)
    stride = max(1, round(fps / SEARCH_FPS))
    frames, previous = [], None
    whole = _from_detection(detection, digest, model, stride, fps) if detection else None
    if whole is not None and len(whole) == len(times[::stride]):
        observe._write(cache, {"video": digest, "model": model, "aspect": width / height, "frames": whole})
        shared.copy(cache, stored)
        return whole, width / height
    sampled = (image for n, image in enumerate(observe._frames(video, width, height)) if not n % stride)
    for n, (_, result) in enumerate(observe.detect_batches(model, sampled)):
        joints = {}
        if result.keypoints is not None and len(result.boxes):
            boxes = result.boxes.xyxy.cpu().numpy()
            person = observe._follow(boxes, previous)
            previous = (boxes[person, :2] + boxes[person, 2:]) / 2
            joints = {observe.COCO_JOINTS[k]: [float(x) / width, float(y) / height]
                      for k, (x, y, score) in enumerate(result.keypoints.data[person].cpu().numpy())
                      if k in observe.COCO_JOINTS and score >= observe.MIN_JOINT_CONFIDENCE}
        frames.append({"sourceTimeSec": n * stride / fps, "joints": joints})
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
    whole = None
    if first["start"] == 0 and first["end"] <= 0:
        name = slugify(f"{first['id']}-{first['start']:.3f}")
        whole = a.out_dir / "candidates-input" / name / "detector_pose.json"
    frames, aspect = sampled_pose(Path(first["video"]), a.out_dir / "video_pose.json", a.pose_model, whole)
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
