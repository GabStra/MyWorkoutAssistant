"""The only I/O in discovery: llama.cpp HTTP, yt-dlp, ffmpeg/ffprobe, YOLO pose, exclusion checkpoint."""
from __future__ import annotations

import functools
import json
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Sequence

import numpy as np

from exercise_motion_v2.discovery import policy
from exercise_motion_v2.discovery.model import ClientError, Source, Window
from exercise_motion_v2 import cache, resources
from exercise_motion_v2.weights import local_weights

VIDEO_FORMAT = "bv[height<=720]/b[height<=720]"
DOWNLOAD_FRAGMENTS = 4
PARALLEL_DOWNLOADS = 1  # stay gentle on YouTube IP rate limits
_fetching: dict[str, threading.Lock] = {}
_fetching_guard = threading.Lock()


def _js_runtime_args() -> list[str]:
    """Use the installed Node.js runtime for standard yt-dlp extraction when Deno is absent."""
    if shutil.which("deno"):
        return []
    return ["--js-runtimes", "node"] if shutil.which("node") else []


def _run(cmd: list[str], timeout_s: float) -> bytes:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=True).stdout
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode(errors="replace").strip().splitlines()
        hint = f": {detail[-1][:240]}" if detail else ""
        raise ClientError(f"{cmd[0]} failed: {exc}{hint}") from exc
    except (subprocess.SubprocessError, OSError) as exc:
        raise ClientError(f"{cmd[0]} failed: {exc}") from exc


def search_youtube(query: str, count: int = policy.QUERY_RESULTS) -> list[Source]:
    """Flat yt-dlp search; transient failures retry up to ``SEARCH_ATTEMPTS`` times."""
    cmd = ["yt-dlp", *_js_runtime_args(), "--flat-playlist", "-J", f"ytsearch{count}:{query}"]
    for attempt in range(policy.SEARCH_ATTEMPTS):
        try:
            entries = json.loads(_run(cmd, policy.SEARCH_TIMEOUT_S))["entries"]
            return [Source(e["id"], e.get("title") or "", float(e.get("duration") or 0), rank)
                    for rank, e in enumerate(entries) if e.get("id")]
        except (ClientError, KeyError, ValueError):
            if attempt == policy.SEARCH_ATTEMPTS - 1:
                raise ClientError(f"search failed: {query}")
    return []


def fetch(video_id: str) -> Path:
    """The video-only mp4 (capped at 720p) in the cache every run shares, downloading it when missing.

    It is downloaded beside the entry and renamed into place, so a partial file is never reused.
    """
    kept = cache.entry("videos", f"{video_id}.mp4", video_id, VIDEO_FORMAT)
    with _fetching_guard:
        lock = _fetching.setdefault(str(kept), threading.Lock())
    with lock:
        if kept.is_file():
            return kept
        kept.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kept.parent, prefix="partial-") as partial:
            done = Path(partial) / f"{video_id}.mp4"
            # Nothing reads audio. ``-N`` fetches the pieces of a fragmented stream side by side.
            # Cap downloads to the first 60s (matches short high-yield demos) and fail fast on throttled streams.
            with resources.timed("download"):
                _run(["yt-dlp", *_js_runtime_args(), "-f", VIDEO_FORMAT, "--download-sections", "*0-60",
                      "--remux-video", "mp4", "-N", str(DOWNLOAD_FRAGMENTS),
                      "-o", str(Path(partial) / f"{video_id}.%(ext)s"),
                      f"https://www.youtube.com/watch?v={video_id}"], 180)
            if not done.is_file() or not done.stat().st_size:
                raise ClientError(f"yt-dlp wrote no video: {video_id}")
            done.replace(kept)
    return kept


def download(video_id: str, out_dir: Path) -> Path:
    """``fetch``'s video inside ``out_dir``, reusing one already there."""
    done = out_dir / f"{video_id}.mp4"
    return done if done.is_file() else cache.copy(fetch(video_id), done)


def probe_size(path: Path) -> tuple[int, int]:
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                "-of", "json", str(path)], 30)
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def duration_s(path: Path) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], 30)
    try:
        return float(out)
    except ValueError as exc:  # a broken container reports none
        raise ClientError(f"no duration: {path.name}") from exc


def motion_scores(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(times, mean absolute frame difference) sampled at ``MOTION_FPS`` on a 160x90 gray stream."""
    raw = _run(["ffmpeg", "-v", "error", "-i", str(path),
                "-vf", f"fps={policy.MOTION_FPS},scale=160:90:flags=fast_bilinear,format=gray",
                "-f", "rawvideo", "-"], 600)
    frames = np.frombuffer(raw, np.uint8).reshape(-1, 90, 160).astype(np.int16)
    scores = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    return (np.arange(1, len(frames)) / policy.MOTION_FPS)[:len(scores)], scores


def review_frames(path: Path, window: Window) -> list[bytes]:
    """``FRAMES_PER_WINDOW`` JPEGs from the window's first to its last moment.

    Both ends are included: whether a repetition returns to its start is only visible in the last frame.
    """
    last = max(window.start_s, window.end_s - policy.END_FRAME_MARGIN_S)
    return frames_at(path, [float(t) for t in np.linspace(window.start_s, last, policy.FRAMES_PER_WINDOW)])


def frames_at(path: Path, times_s: Sequence[float], width: int = policy.MAX_FRAME_WIDTH) -> list[bytes]:
    """One JPEG per requested time, at most ``width`` wide, extracted in parallel."""
    def _one(time_s: float) -> bytes:
        raw = _run(["ffmpeg", "-v", "error", "-ss", f"{max(time_s, 0.0):.4f}", "-i", str(path), "-frames:v", "1",
                    "-vf", f"scale='min({width},iw)':-2", "-f", "image2pipe", "-vcodec", "mjpeg",
                    "-q:v", "2", "-"], 60)
        if not raw:
            raise ClientError(f"no frame at {time_s:.3f}s in {path.name}")
        return raw

    if not times_s:
        return []
    with ThreadPoolExecutor(max(1, min(4, len(times_s)))) as pool:
        return list(pool.map(_one, times_s))


_POSE_MODELS: dict = {}  # one model per (weights, card): many exercises measure their videos at once
_POSE_LOCK = threading.RLock()


def _pose_model(path: str):
    card = resources.current_card()
    with _POSE_LOCK:
        if (path, card) not in _POSE_MODELS:
            from ultralytics import YOLO
            _POSE_MODELS[path, card] = YOLO(local_weights(path))
        model = _POSE_MODELS[path, card]
    device = resources.torch_device(card)
    extra = {} if device is None else {"device": device}
    if card == 0:
        extra["half"] = True  # RTX 4070 Super (sm_89) native fp16; skip on Pascal P40 (sm_61)
    return functools.partial(model, verbose=False, **extra)


def _release_pose_models(card: int) -> None:
    with _POSE_LOCK:
        for key in [key for key in list(_POSE_MODELS) if key[1] == card]:
            _POSE_MODELS.pop(key, None)


resources.on_release("detector_windows", _release_pose_models)


def default_prefilter_model() -> str:
    """Use lightweight yolo11s-pose for fast discovery prefiltering when available; ViTPose-H still runs for 3D."""
    fast = Path(__file__).resolve().parents[2] / ".tmp" / "yolo11s-pose.pt"
    return str(fast) if fast.is_file() else "yolo11x-pose.pt"


class PoseDetector:
    """Weights load lazily, once per card for the whole process, and unload when another stage needs the memory."""

    def __init__(self, model_path: str | None = None):
        self.model_path = model_path or default_prefilter_model()

    def samples(self, path: Path, window: Window) -> tuple[list[list[np.ndarray]], int, int]:
        w, h = probe_size(path)
        w, h = policy.MAX_FRAME_WIDTH, round(h * policy.MAX_FRAME_WIDTH / w)
        raw = _run(["ffmpeg", "-v", "error", "-ss", f"{window.start_s}", "-t", f"{window.end_s - window.start_s}",
                    "-i", str(path), "-vf", f"fps={policy.POSE_SAMPLE_FPS},scale={w}:{h},format=rgb24",
                    "-f", "rawvideo", "-"], 120)
        frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
        if not len(frames):
            raise ClientError("empty pose window")
        images = list(frames[..., ::-1])  # ultralytics expects BGR arrays
        def _infer():
            with _POSE_LOCK:
                return _pose_model(self.model_path)(images)

        results = resources.run_on_card("detector", _infer, resources.DETECT_MIB)
        return [[k for k in r.keypoints.data.cpu().numpy()] for r in results], w, h

