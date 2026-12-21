"""Backend interface, SMPL layout, source clock and reconstruction identity (pure)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from ..contracts import digest

SMPL_JOINTS = ("pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee", "spine2", "left_ankle",
               "right_ankle", "spine3", "left_foot", "right_foot", "neck", "left_collar", "right_collar", "head",
               "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
               "left_hand", "right_hand")


class Backend(Protocol):
    """A model runner: video file -> retained result file. Runs models; never interprets them."""
    name: str
    export_version: str

    def deps(self) -> dict[str, str]:
        """Runtime identity (image id, package versions) that changes the result."""

    def infer(self, video: Path, out_dir: Path) -> Path:
        """Run the model and return the retained result path."""


@dataclass(frozen=True)
class SourceClock:
    """Parent-video clock of each PoseTrack frame (the track's own clock is inference time)."""
    frame_index: np.ndarray  # (T,) int
    time_s: np.ndarray       # (T,) seconds


def reconstruction_key(video_sha: str, rotation_deg: float, backend: Backend) -> str:
    """Identity of a reconstruction: video bytes, rotation, backend, export version, runtime deps."""
    return digest(video_sha, float(rotation_deg), backend.name, backend.export_version, backend.deps())
