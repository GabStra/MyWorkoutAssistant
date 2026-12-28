"""Slow-motion replays edited into a video, found by their repeated frames.

A replay slowed by showing each frame two or three times moves the body at a half or a third of its real speed:
physics then asks a step, which is a short fall onto the other foot, to happen slower than gravity allows.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SIZE = (320, 180)
MOVING = 1.0            # mean gray-level change between frames that is motion, not noise
REPEAT = 0.2            # a change below this share of its neighbours' largest is the same picture again
NEIGHBOURS = 3          # frames each side that say whether the picture was moving then
WINDOW_S = 1.0
SLOWED_SHARE = 0.35     # of moving frames repeated: 1.5 times slower or more (24 shown at 30 repeats 0.2)
REAL_TIME_SHARE = 0.1


def frame_changes(video: Path) -> np.ndarray:
    """Mean absolute gray change into each frame after the first."""
    width, height = SIZE
    process = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={width}:{height},format=gray",
                                "-fps_mode", "passthrough", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    changes, previous = [], None
    with process.stdout:
        while len(data := process.stdout.read(width * height)) == width * height:
            frame = np.frombuffer(data, np.uint8).astype(np.int16)
            if previous is not None:
                changes.append(float(np.abs(frame - previous).mean()))
            previous = frame
    if process.wait() != 0:
        raise ValueError(f"could not decode {Path(video).name}")
    return np.array(changes)


def slowed_frames(changes: np.ndarray, fps: float) -> np.ndarray:
    """Per change, whether it lies in a slowed stretch.

    Only a video that also plays in real time has one: repeats all through it are a frame-rate conversion,
    which keeps real speed.
    """
    window = max(int(round(fps * WINDOW_S)), 1)
    slowed = np.zeros(len(changes), bool)
    if len(changes) < window:
        return slowed
    around = np.lib.stride_tricks.sliding_window_view(np.pad(changes, NEIGHBOURS, mode="edge"),
                                                      2 * NEIGHBOURS + 1).max(axis=1)
    moving = around > MOVING
    repeated = moving & (changes < REPEAT * around)
    total = lambda mask: np.convolve(mask, np.ones(window), mode="valid")
    judged = total(moving) >= window / 2  # a still picture says nothing about its speed
    share = total(repeated) / np.maximum(total(moving), 1)
    if not (judged & (share <= REAL_TIME_SHARE)).any():
        return slowed
    for start in np.flatnonzero(judged & (share >= SLOWED_SHARE)):
        slowed[start:start + window] = True
    return slowed


def slowed_spans(video: Path) -> list[tuple[float, float]]:
    """(start, end) in seconds of the video's slowed stretches."""
    rate = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                           "-of", "csv=p=0", str(video)], check=True, capture_output=True, text=True, timeout=30)
    number, _, per = rate.stdout.strip().rstrip(",").partition("/")
    fps = float(number) / float(per or 1)
    slowed = slowed_frames(frame_changes(video), fps)
    edges = np.flatnonzero(np.diff(np.r_[False, slowed, False].astype(int)))
    return [(a / fps, b / fps) for a, b in zip(edges[::2].tolist(), edges[1::2].tolist())]


def mostly_slowed(spans, start_s: float, end_s: float) -> bool:
    return sum(max(min(end_s, b) - max(start_s, a), 0) for a, b in spans) > 0.5 * (end_s - start_s)
