"""Live source observations for one selected window: exact exposure clock, frame-exact cut and 2D pose.

These produce the receipts the source stage already verifies (``source.evidence``). Camera registration
is not produced here: the source stage fits it from the reconstruction's camera orientation and this pose.
"""
from __future__ import annotations

import hashlib
import functools
import json
import subprocess
from pathlib import Path

import numpy as np

from .. import resources
from .. import cache
from ..weights import local_weights
from . import vitpose

COCO_EARS = (3, 4)
COCO_JOINTS = {5: "left_shoulder", 6: "right_shoulder", 7: "left_elbow", 8: "right_elbow", 9: "left_wrist",
               10: "right_wrist", 11: "left_hip", 12: "right_hip", 13: "left_knee", 14: "right_knee",
               15: "left_ankle", 16: "right_ankle"}
MIN_JOINT_CONFIDENCE = 0.35
MAX_MISSING_FRAME_RATIO = 0.1
DETECT_BATCH = 32


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path: Path, document: dict) -> Path:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(document), encoding="utf-8")
    tmp.replace(path)
    return path


def _probe(video: Path) -> tuple[int, int, float, list[float]]:
    """(width, height, average fps, presentation time of every decoded frame).

    Listing frame times decodes the whole video, so one file is probed once per process.
    """
    stat = Path(video).stat()
    return _probe_file(Path(video), stat.st_size, stat.st_mtime_ns)


@functools.lru_cache(maxsize=32)
def _probe_file(video: Path, size: int, modified_ns: int) -> tuple[int, int, float, list[float]]:
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
               "stream=width,height,avg_frame_rate:frame=best_effort_timestamp_time", "-of", "json", str(video)]
    doc = json.loads(subprocess.run(command, capture_output=True, check=True, timeout=300).stdout)
    stream = doc["streams"][0]
    numerator, denominator = map(float, stream["avg_frame_rate"].split("/"))
    times = [float(f["best_effort_timestamp_time"]) for f in doc["frames"]]
    if not times or numerator <= 0 or denominator <= 0 or np.any(np.diff(times) <= 0):
        raise ValueError(f"unusable frame clock in {video.name}")
    return int(stream["width"]), int(stream["height"]), numerator / denominator, times


def _code() -> str:
    """Detections and cuts made by other code are not reused."""
    here = Path(__file__)
    return "".join(_sha(path) for path in (here, here.with_name("vitpose.py"),
                                           here.parent / "container" / "vitpose_serve.py"))


def cut_window(parent: Path, start_s: float, end_s: float, out: Path) -> tuple[Path, Path, float]:
    """Cut [start_s, end_s) on parent frame ordinals. Returns (video, clock receipt, fps)."""
    clock_path = out.with_suffix(".source_frame_clock.json")
    if out.exists() and clock_path.exists():
        clock = json.loads(clock_path.read_text())
        if clock["outputVideoSha256"] == _sha(out) and clock["sourceVideoSha256"] == _sha(parent):
            return out, clock_path, clock["outputFps"]
    kept = cache.entry("cuts", "window.mp4", _sha(parent), start_s, end_s, _code())
    kept_clock = kept.with_name("clock.json")
    if kept.exists() and kept_clock.exists():
        clock = json.loads(kept_clock.read_text())
        if clock["outputVideoSha256"] == _sha(kept):
            cache.copy(kept, out)
            cache.copy(kept_clock, clock_path)
            return out, clock_path, clock["outputFps"]
    _, _, fps, times = _probe(parent)
    origin = times[0]
    chosen = [i for i, t in enumerate(times) if start_s <= t - origin and (end_s <= start_s or t - origin < end_s)]
    if len(chosen) < 5:
        raise ValueError("selected window has fewer than five frames")
    out.parent.mkdir(parents=True, exist_ok=True)
    trim = f"trim=start_frame={chosen[0]}:end_frame={chosen[-1] + 1},setpts=N/({fps!r}*TB),scale=trunc(iw/2)*2:trunc(ih/2)*2"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(parent), "-vf", trim, "-an", "-r", repr(fps),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", str(out)], check=True, timeout=900)
    written = len(_probe(out)[3])
    if written != len(chosen):
        raise ValueError(f"cut wrote {written} frames for {len(chosen)} exposures")
    rows = [{"outputFrameIndex": n, "sourceFrameIndex": i, "sourceTimeSec": times[i] - origin}
            for n, i in enumerate(chosen)]
    _write(clock_path, {"schemaVersion": "2", "sourceVideoSha256": _sha(parent), "outputVideoSha256": _sha(out),
                        "outputFps": fps, "outputFrameCount": len(rows), "frames": rows})
    cache.copy(out, kept)
    cache.copy(clock_path, kept_clock)  # last: its presence marks the pair complete
    return out, clock_path, fps


def _frames(video: Path, width: int, height: int, *, stride: int = 1):
    cmd = ["ffmpeg", "-v", "error", "-i", str(video)]
    if stride > 1:
        # Push frame striding into ffmpeg so discarded frames never cross the rawvideo pipe.
        cmd += ["-vf", f"select=not(mod(n\\,{stride}))", "-fps_mode", "vfr"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    try:
        size = width * height * 3
        while len(data := process.stdout.read(size)) == size:
            yield np.frombuffer(data, np.uint8).reshape(height, width, 3)
    finally:
        process.stdout.close()
        if process.wait() != 0:
            raise ValueError(f"could not decode {video.name}")


def _follow(boxes: np.ndarray, previous: np.ndarray | None) -> int:
    """Keep one subject: the largest person first, then the nearest box centre."""
    if previous is None:
        return int(np.argmax((boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])))
    centres = (boxes[:, :2] + boxes[:, 2:]) / 2
    return int(np.argmin(np.linalg.norm(centres - previous, axis=1)))


_DETECTORS: dict = {}  # one model per (weights, card)


def _detector(model: str):
    """One load per process and card: a batch detects many clips."""
    card = resources.current_card()
    if (model, card) not in _DETECTORS:
        from ultralytics import YOLO
        _DETECTORS[model, card] = YOLO(local_weights(model))
    device = resources.torch_device(card)
    detector = _DETECTORS[model, card]
    extra = {} if device is None else {"device": device}
    if card == 0:
        extra["half"] = True  # RTX 4070 Super (sm_89) native fp16; skip on Pascal P40 (sm_61)
    return functools.partial(detector, **extra) if extra else detector


def _release_detector(card: int) -> None:
    for key in [key for key in list(_DETECTORS) if key[1] == card]:
        _DETECTORS.pop(key, None)


resources.on_release("detector", _release_detector)


def _head(keypoints, width: int, height: int) -> list[float] | None:
    """[x, y, confidence] of the middle of the head: the ears seen. Kept apart from ``joints``, which are limbs."""
    ears = [(x, y, score) for x, y, score in keypoints[list(COCO_EARS)] if score >= MIN_JOINT_CONFIDENCE]
    if not ears:
        return None
    x, y, score = np.mean(ears, axis=0)
    return [float(x) / width, float(y) / height, float(score)]


def detect_batches(model: str, images):
    """(image, result) for every image, inferred in batches; the card is free while frames decode."""
    batch: list = []

    def infer():
        def run_batch():
            results = _detector(vitpose.box_model(model))(batch, verbose=False)
            if model == vitpose.MODEL:
                results = vitpose.with_keypoints(batch, results, locked=True)
            return results

        results = resources.run_on_card("detector", run_batch, resources.DETECT_MIB)
        yield from zip(batch, results)

    for image in images:
        batch.append(image)
        if len(batch) == DETECT_BATCH:
            yield from infer()
            batch = []
    if batch:
        yield from infer()


def detect_pose(video: Path, clock_path: Path, out: Path, *, model: str) -> Path:
    """Write the detector envelope for ``video``. Too many empty frames marks it unresolved (fails closed).

    Left/right swap and teleport audits of the legacy detector receipt are not ported.
    """
    clock = json.loads(clock_path.read_text())
    video_sha, clock_sha = clock["outputVideoSha256"], _sha(clock_path)
    provenance = vitpose.provenance() if model == vitpose.MODEL else {}
    if out.exists():
        kept = json.loads(out.read_text())
        if kept["sourceVideoSha256"] == video_sha and kept["pose"]["sourceFrameClockSha256"] == clock_sha \
                and kept["detectorModel"] == model \
                and all(kept.get(key) == value for key, value in provenance.items()):
            return out
    shared = cache.entry("detections", "detector_pose.json", video_sha, clock_sha, model, provenance, _code())
    if shared.exists():
        return cache.copy(shared, out)
    width, height, fps, _ = _probe(video)
    frames, exposures, previous, missing = [], [], None, 0
    for n, (_, result) in enumerate(detect_batches(model, _frames(video, width, height))):
        joints, confidence, head = {}, {}, None
        if result.keypoints is not None and len(result.boxes):
            boxes = result.boxes.xyxy.cpu().numpy()
            person = _follow(boxes, previous)
            previous = (boxes[person, :2] + boxes[person, 2:]) / 2
            for k, (x, y, score) in enumerate(result.keypoints.data[person].cpu().numpy()):
                if k in COCO_JOINTS and score >= MIN_JOINT_CONFIDENCE:
                    joints[COCO_JOINTS[k]] = [float(x) / width, float(y) / height]
                    confidence[COCO_JOINTS[k]] = float(score)
            head = _head(result.keypoints.data[person].cpu().numpy(), width, height)
        missing += not joints
        source = clock["frames"][n]
        frames.append({"sourceFrameOrdinal": n, "sourceParentFrameIndex": source["sourceFrameIndex"],
                       "sourceTimeSec": n / fps, "sourceVideoSha256": video_sha,
                       "sourceFrameClockSha256": clock_sha, "joints": joints, "jointConfidence": confidence,
                       **({"head": head} if head else {})})
        exposures.append({"ordinal": n, "sourceParentFrameIndex": source["sourceFrameIndex"], "sourceTimeSec": n / fps})
    if len(frames) != len(clock["frames"]):
        raise ValueError("detector frame count differs from the exposure clock")
    record = {"jointNames": list(COCO_JOINTS.values()), "frames": frames, "coordinateSpace": "normalized_image_xy",
              "imageWidth": width, "imageHeight": height, "sourceVideoSha256": video_sha,
              "sourceFrameClockSha256": clock_sha,
              "sourceFrameClockEvidence": {"verified": True, "sourceVideoSha256": video_sha,
                                           "clockSha256": clock_sha, "exposures": exposures},
              "sourcePoseEvidenceAudit": {"unresolved": missing > MAX_MISSING_FRAME_RATIO * len(frames),
                                          "framesWithoutPerson": missing}}
    out.parent.mkdir(parents=True, exist_ok=True)
    _write(out, {"sourceVideoSha256": video_sha, "detectorModel": model, "detectorCode": _code(), **provenance,
                 "pose": record})
    cache.copy(out, shared)  # before later stages add their own evidence to ``out``
    return out
