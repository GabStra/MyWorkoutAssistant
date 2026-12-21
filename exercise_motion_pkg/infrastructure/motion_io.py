"""Read and write motion JSON without starting a reconstruction."""
from __future__ import annotations

import json
import math
from numbers import Real
from pathlib import Path

from ..contracts.models import MotionClip, MotionFrame
from ..contracts.reconstruction_metadata import loads_reconstruction_metadata
from .retained_paths import retained_reconstruction_path


def load_motion_json(path: Path) -> MotionClip:
    path = retained_reconstruction_path(path)
    data = loads_reconstruction_metadata(path.read_text(encoding="utf-8"))
    if "frames" in data:
        metadata = dict(data.get("metadata") or {})
        if data.get("kind") == "wearPreviewSkeleton":
            metadata["bakedWearPayload"] = {
                "kind": "wearPreviewSkeleton",
                "selectedPreviewSettings": data.get("selectedPreviewSettings") or {},
                "wearDisplay": data.get("wearDisplay") or {},
            }
        frames = [
            MotionFrame(
                time_sec=float(frame["timeSec"]),
                joints={name: _tuple3(coords) for name, coords in frame["joints"].items()},
                source_time_sec=(float(frame["sourceTimeSec"]) if frame.get("sourceTimeSec") is not None else None),
                source_frame_index=(int(frame["sourceFrameIndex"]) if frame.get("sourceFrameIndex") is not None else None),
                inference_frame_index=(int(frame["inferenceFrameIndex"]) if frame.get("inferenceFrameIndex") is not None else None),
                bone_sides=_optional_bone_sides(frame),
                bone_side_provenance=_optional_bone_side_provenance(frame),
            )
            for frame in data["frames"]
        ]
        joint_names = list(data.get("jointNames") or _derive_joint_names(frames))
        return MotionClip(
            fps=float(data["fps"]),
            joint_names=joint_names,
            frames=frames,
            source={str(k): str(v) for k, v in (data.get("source") or {}).items()},
            metadata=metadata,
        )
    if "positions" in data and "jointNames" in data:
        joint_names = [str(name) for name in data["jointNames"]]
        fps = float(data["fps"])
        frames: list[MotionFrame] = []
        for index, joint_positions in enumerate(data["positions"]):
            joints = {
                joint_names[joint_index]: _tuple3(coords)
                for joint_index, coords in enumerate(joint_positions)
            }
            frames.append(MotionFrame(time_sec=index / fps, joints=joints))
        return MotionClip(
            fps=fps,
            joint_names=joint_names,
            frames=frames,
            source={str(k): str(v) for k, v in (data.get("source") or {}).items()},
            metadata=data.get("metadata") or {},
        )
    raise ValueError(f"Unsupported motion JSON schema in {path}.")


def save_motion_json(path: Path, clip: MotionClip) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schemaVersion": 1,
        "fps": clip.fps,
        "jointNames": clip.joint_names,
        "frames": [
            {
                "timeSec": frame.time_sec,
                **({"sourceTimeSec": frame.source_time_sec} if frame.source_time_sec is not None else {}),
                **({"sourceFrameIndex": frame.source_frame_index} if frame.source_frame_index is not None else {}),
                **({"inferenceFrameIndex": frame.inference_frame_index} if frame.inference_frame_index is not None else {}),
                "joints": {
                    joint_name: [coords[0], coords[1], coords[2]]
                    for joint_name, coords in frame.joints.items()
                },
                **({"boneSides": {key: list(axis) for key, axis in frame.bone_sides.items()}}
                   if frame.bone_sides is not None else {}),
                **({"boneSideProvenance": dict(frame.bone_side_provenance)}
                   if frame.bone_side_provenance is not None else {}),
            }
            for frame in clip.frames
        ],
        "source": clip.source,
        "metadata": clip.metadata,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _tuple3(coords: list[float] | tuple[float, float, float]) -> tuple[float, float, float]:
    if len(coords) != 3:
        raise ValueError(f"Expected 3 coordinates, got {len(coords)}")
    return (float(coords[0]), float(coords[1]), float(coords[2]))


def _optional_bone_sides(frame: dict) -> dict[str, tuple[float, float, float]] | None:
    if "boneSides" not in frame:
        return None
    value = frame["boneSides"]
    if not isinstance(value, dict):
        raise ValueError("boneSides must be an object when present.")
    result = {}
    for key, axis in value.items():
        if not isinstance(key, str) or not isinstance(axis, (list, tuple)) or len(axis) != 3:
            raise ValueError("boneSides entries must map string bone keys to 3-vectors.")
        if any(isinstance(component, bool) or not isinstance(component, Real)
               or not math.isfinite(float(component)) for component in axis):
            raise ValueError("boneSides components must be finite numbers.")
        result[key] = tuple(float(component) for component in axis)
    return result


def _optional_bone_side_provenance(frame: dict) -> dict[str, str] | None:
    if "boneSideProvenance" not in frame:
        return None
    value = frame["boneSideProvenance"]
    if not isinstance(value, dict):
        raise ValueError("boneSideProvenance must be an object when present.")
    if any(not isinstance(key, str) or not isinstance(source, str)
           for key, source in value.items()):
        raise ValueError("boneSideProvenance entries must map strings to strings.")
    return dict(value)


def _derive_joint_names(frames: list[MotionFrame]) -> list[str]:
    if not frames:
        return []
    return list(frames[0].joints.keys())
