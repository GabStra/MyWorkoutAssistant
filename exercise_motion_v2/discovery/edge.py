"""The only I/O in discovery: llama.cpp HTTP, yt-dlp, ffmpeg/ffprobe, YOLO pose, exclusion checkpoint."""
from __future__ import annotations

import base64
import json
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Sequence

import numpy as np

from exercise_motion_v2.discovery import policy
from exercise_motion_v2.discovery.model import ClientError, Source, Window
from exercise_motion_v2.discovery.reply import reply_schema


class LlamaCppClient:
    """OpenAI-compatible ``/v1/chat/completions`` on a llama-server; deterministic sampling."""

    def __init__(self, base_url: str = "http://127.0.0.1:8090"):
        self.url = base_url.rstrip("/") + "/v1/chat/completions"

    def ask(self, prompt: str, images: Sequence[bytes], timeout_s: float) -> str:
        parts = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()}}
                 for i in images]
        body = {"messages": [{"role": "user", "content": parts + [{"type": "text", "text": prompt}]}],
                "temperature": 0, "top_p": 1, "top_k": 1,
                "response_format": {"type": "json_schema", "json_schema": {"name": "review", "schema": reply_schema()}}}
        request = urllib.request.Request(self.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return json.load(response)["choices"][0]["message"]["content"]
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError, ValueError) as exc:
            raise ClientError(str(exc)) from exc


def _run(cmd: list[str], timeout_s: float) -> bytes:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=True).stdout
    except (subprocess.SubprocessError, OSError) as exc:
        raise ClientError(f"{cmd[0]} failed: {exc}") from exc


def search_youtube(query: str, count: int = policy.QUERY_RESULTS) -> list[Source]:
    """Flat yt-dlp search; transient failures retry up to ``SEARCH_ATTEMPTS`` times."""
    cmd = ["yt-dlp", "--flat-playlist", "-J", f"ytsearch{count}:{query}"]
    for attempt in range(policy.SEARCH_ATTEMPTS):
        try:
            entries = json.loads(_run(cmd, policy.SEARCH_TIMEOUT_S))["entries"]
            return [Source(e["id"], e.get("title") or "", float(e.get("duration") or 0), rank)
                    for rank, e in enumerate(entries) if e.get("id")]
        except (ClientError, KeyError, ValueError):
            if attempt == policy.SEARCH_ATTEMPTS - 1:
                raise ClientError(f"search failed: {query}")
    return []


def download(video_id: str, out_dir: Path) -> Path:
    """Download (or reuse) the video as mp4 capped at 720p."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for done in out_dir.glob(f"{video_id}.mp4"):
        return done
    _run(["yt-dlp", "-f", "bv*[height<=720]+ba/b[height<=720]", "--merge-output-format", "mp4",
          "-o", str(out_dir / f"{video_id}.%(ext)s"), f"https://www.youtube.com/watch?v={video_id}"], 600)
    return out_dir / f"{video_id}.mp4"


def probe_size(path: Path) -> tuple[int, int]:
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                "-of", "json", str(path)], 30)
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def motion_scores(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(times, mean absolute frame difference) sampled at ``MOTION_FPS`` on a 160x90 gray stream."""
    raw = _run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={policy.MOTION_FPS},scale=160:90,format=gray",
                "-f", "rawvideo", "-"], 600)
    frames = np.frombuffer(raw, np.uint8).reshape(-1, 90, 160).astype(np.int16)
    scores = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    return (np.arange(1, len(frames)) / policy.MOTION_FPS)[:len(scores)], scores


def review_frames(path: Path, window: Window) -> list[bytes]:
    """``FRAMES_PER_WINDOW`` JPEGs spread over the window, at most ``MAX_FRAME_WIDTH`` wide."""
    with tempfile.TemporaryDirectory() as tmp:
        fps = policy.FRAMES_PER_WINDOW / max(window.end_s - window.start_s, 1e-3)
        _run(["ffmpeg", "-v", "error", "-ss", f"{window.start_s}", "-t", f"{window.end_s - window.start_s}",
              "-i", str(path), "-vf", f"fps={fps},scale='min({policy.MAX_FRAME_WIDTH},iw)':-2",
              "-frames:v", str(policy.FRAMES_PER_WINDOW), f"{tmp}/f%02d.jpg"], 120)
        return [p.read_bytes() for p in sorted(Path(tmp).glob("f*.jpg"))]


class PoseDetector:
    """Load weights lazily and retain them only for the current discovery run."""

    def __init__(self, model_path: str = "yolo11x-pose.pt"):
        self.model_path = model_path
        self.model = None

    def samples(self, path: Path, window: Window) -> tuple[list[list[np.ndarray]], int, int]:
        w, h = probe_size(path)
        w, h = policy.MAX_FRAME_WIDTH, round(h * policy.MAX_FRAME_WIDTH / w)
        raw = _run(["ffmpeg", "-v", "error", "-ss", f"{window.start_s}", "-t", f"{window.end_s - window.start_s}",
                    "-i", str(path), "-vf", f"fps={policy.POSE_SAMPLE_FPS},scale={w}:{h},format=rgb24",
                    "-f", "rawvideo", "-"], 120)
        frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
        if not len(frames):
            raise ClientError("empty pose window")
        if self.model is None:
            from ultralytics import YOLO
            self.model = YOLO(self.model_path)
        results = self.model(list(frames[..., ::-1]), verbose=False)  # ultralytics expects BGR arrays
        return [[k for k in r.keypoints.data.cpu().numpy()] for r in results], w, h


def load_exclusions(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def save_exclusions(path: Path, exclusions: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(exclusions, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
