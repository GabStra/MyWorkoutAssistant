"""When the given or discovered window is rejected, find other repetition windows in the whole video.

Only the cheap 2D detector sees the video here (sampled to ``SEARCH_FPS``); each proposed window then
goes through the same review, reconstruction and gates as any other.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterator

from ..contracts import normalize_execution
from .. import cache as shared
from ..reconstruct import observe
from ..source import alternating_spans, mirrored_parts, repetition_spans
from . import offload, slow_motion
from .emit import slugify

SEARCH_FPS = 10.0
MAX_ALTERNATIVES = 4
ALIKE_REFUSALS = 3  # windows of one video turned down for the same thing end that video's search


def _refused_alike(state: dict, video: str) -> bool:
    """Whether ``ALIKE_REFUSALS`` windows of ``video`` failed the same review criteria or the same gates."""
    reasons = [state.get("fitRejected", {}).get(f"{row['id']}@{row['start']}") or row.get("refused")
               for row in state["selected"] if row["video"] == video]
    return any(reasons.count(reason) >= ALIKE_REFUSALS for reason in set(filter(None, reasons)))


def _from_detection(record: Path, video_sha: str, model: str, stride: int, fps: float) -> list[dict] | None:
    """Frames sampled from an every-frame detection of the whole video, if ``record`` is one made as now."""
    if not record.exists():
        return None
    kept = json.loads(record.read_text())
    clock = record.parent / f"{record.parent.name}.source_frame_clock.json"
    made = {"detectorModel": model, "detectorCode": observe._code(),
            **(observe.vitpose.provenance() if model == observe.vitpose.MODEL else {})}
    if any(kept.get(name) != value for name, value in made.items()) or not clock.exists():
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
    stored = shared.entry("detections", "video_pose.json", digest, model, SEARCH_FPS, observe._code(),
                          observe.vitpose.provenance() if model == observe.vitpose.MODEL else {})
    key = stored.parent.name  # also names the detector checkpoint and code: a run's own file must match them too
    for found in (cache, stored):
        if found.exists():
            kept = json.loads(found.read_text())
            if kept.get("key") == key:
                if found == stored:
                    shared.copy(stored, cache)
                return kept["frames"], kept["aspect"]
    width, height, fps, times = observe._probe(video)
    stride = max(1, round(fps / SEARCH_FPS))
    frames, previous = [], None
    whole = _from_detection(detection, digest, model, stride, fps) if detection else None
    if whole is not None and len(whole) == len(times[::stride]):
        observe._write(cache, {"key": key, "aspect": width / height, "frames": whole})
        shared.copy(cache, stored)
        return whole, width / height
    sampled = observe._frames(video, width, height, stride=stride)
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
    observe._write(cache, {"key": key, "aspect": width / height, "frames": frames})
    shared.copy(cache, stored)
    return frames, width / height


def _unseen(a, state: dict, contract: dict, mode: str, number: int, video: str) -> Iterator[dict]:
    """Rows for the repetition windows of one whole ``video`` not tried yet, best first."""
    rows = [row for row in state["selected"] if row["video"] == video]
    first = rows[0]
    whole = None
    if first["start"] == 0 and first["end"] <= 0:
        name = slugify(f"{first['id']}-{first['start']:.3f}")
        whole = a.out_dir / "candidates-input" / name / "detector_pose.json"
    cache = a.out_dir / (f"video_pose-{number}.json" if number else "video_pose.json")
    frames, aspect = sampled_pose(Path(video), cache, a.pose_model, whole)
    tried = [row.get("repetition") or [row["start"], row["end"] or float("inf")] for row in rows]
    limit = MAX_ALTERNATIVES + len(tried)
    if mode == "alternating_pair":  # pairs are not measured closing: the model judges completeness
        closing, spans = [], offload.call(alternating_spans, frames, aspect, limit=limit)
    else:
        regions = tuple(contract.get("primaryMovingRegions") or ())
        closing = offload.call(repetition_spans, frames, aspect, limit=limit, closing_only=True, regions=regions)
        spans = offload.call(repetition_spans, frames, aspect, limit=limit,
                             mirrored=mirrored_parts(normalize_execution(contract.get("bilateralExecution"), contract)),
                             regions=regions)
    replays = offload.call(slow_motion.slowed_spans, Path(video)) if spans else []
    for start, end in spans:
        start, end = round(start, 3), round(end, 3)
        if slow_motion.mostly_slowed(replays, start, end):
            continue  # a replay: its motion is not at the body's own speed
        if any(min(end, high) - max(start, low) > 0.5 * (end - start) and high - low < 2 * (end - start)
               for low, high in tried):
            continue  # the same window again
        yield {"id": first["id"], "video": video, "start": start, "end": end, "searched": True,
               "measured": any(abs(start - a) < 0.01 and abs(end - b) < 0.01 for a, b in closing)}


def alternatives(a, state: dict, clips: list, want: int = 1, search: bool = True) -> Iterator[dict]:
    """The selected rows; then, if none gave an accepted clip, other repetition windows of their videos.

    Discovery judges short fixed-length windows, which rarely hold exactly one repetition, so its videos are
    searched like a local one. Videos take turns, each offering its best window first. Appended rows join
    ``state['selected']``, so a later run reuses them. Stops once ``clips`` holds ``want`` of them. A video whose
    windows keep being refused alike (``_refused_alike``) is searched no further. ``search`` False: rows only.
    """
    yield from list(state["selected"])
    if clips or a.prepared_only or not search or not state["selected"]:
        return
    contract = json.loads(a.contract.read_text())
    mode = contract.get("completionMode", "return_to_start")
    if mode not in ("return_to_start", "alternating_pair"):
        return
    videos = list(dict.fromkeys(row["video"] for row in state["selected"]))

    def fresh() -> list:
        return [(video, _unseen(a, state, contract, mode, number, video)) for number, video in enumerate(videos)]

    searches = fresh()
    added = sum(bool(row.get("searched")) for row in state["selected"])  # one cap, however often resumed
    if added >= MAX_ALTERNATIVES:
        return
    while searches:
        for entry in list(searches):
            row = None if _refused_alike(state, entry[0]) else next(entry[1], None)
            if row is None:
                searches.remove(entry)
                continue
            state["selected"].append(row)
            held = len(clips)
            yield row
            added += 1
            if len(clips) >= want or added >= MAX_ALTERNATIVES:
                return
            if len(clips) > held:  # one window at a time would start its search over here: keep that order
                searches = fresh()
                break
