"""Per-clip image evidence shared by every generator, on the detector's clock and image coordinates.

SpinePose's spine points, which the 2D detector does not give. Embedded as ``imageEvidence`` in the clip's
``detector_pose.json``. Monocular limb depth is left out: on the measured clips it did not agree on which
way a limb swings toward or away from the camera.
"""
from __future__ import annotations

from pathlib import Path

from ..resources import is_out_of_memory
from .spinepose import SPINE_2D, SpinePose


def build(video: Path, pose_record: dict, work_dir: Path, *, spine: SpinePose | None = None) -> dict:
    """The evidence record for ``video``, whose detector record is ``pose_record``. A missing part says why."""
    width, height = pose_record["imageWidth"], pose_record["imageHeight"]
    frames = pose_record["frames"]
    record = {"schemaVersion": 1, "sourceVideoSha256": pose_record["sourceVideoSha256"],
              "sourceFrameClockSha256": pose_record["sourceFrameClockSha256"],
              "imageWidth": width, "imageHeight": height, "coordinateSpace": "normalized_image_xy",
              "frames": [{"sourceFrameOrdinal": f["sourceFrameOrdinal"], "sourceTimeSec": f["sourceTimeSec"]}
                         for f in frames]}
    try:
        points = (spine or SpinePose()).image_points(video, work_dir)
        if len(points) != len(frames):
            raise ValueError("spine frame count differs from the detector")
        for row, seen in zip(record["frames"], points):
            found = {name: (x, y, score) for name, (x, y, score) in zip(SPINE_2D, seen) if score > 0}
            row["spine"] = {"joints": {n: [float(x) / width, float(y) / height] for n, (x, y, _) in found.items()},
                            "jointConfidence": {n: float(min(s, 1.0)) for n, (_, _, s) in found.items()}}
        record["spine"] = {"available": True, "names": list(SPINE_2D)}  # hip to neck
    except Exception as exc:  # optional evidence: say so
        if is_out_of_memory(exc):
            raise
        record["spine"] = {"available": False, "reason": f"{type(exc).__name__}: {exc}"[:200]}
    return record
