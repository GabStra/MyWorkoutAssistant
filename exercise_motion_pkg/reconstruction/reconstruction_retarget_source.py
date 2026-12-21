from __future__ import annotations

import json
import hashlib
from pathlib import Path

from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from exercise_motion_pkg.reconstruction_results import load_reconstruction_results, resolve_reconstruction_coordinate_keys, select_reconstruction_subject, validate_reconstruction_frame_rate


def export_reconstruction_retarget_source(
    *,
    reconstruction_results_pkl: Path,
    output_json: Path,
    coordinate_space: str = "world",
    subject_id: int | str | None = None,
    fps: float = 30.0,
) -> Path:
    payload = build_reconstruction_retarget_source_payload(
        reconstruction_results_pkl=reconstruction_results_pkl,
        coordinate_space=coordinate_space,
        subject_id=subject_id,
        fps=fps,
    )
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_json


def build_reconstruction_retarget_source_payload(
    *,
    reconstruction_results_pkl: Path,
    coordinate_space: str = "world",
    subject_id: int | str | None = None,
    fps: float = 30.0,
) -> dict[str, object]:
    fps = validate_reconstruction_frame_rate(fps)
    raw_results = load_reconstruction_results(reconstruction_results_pkl)
    resolved_subject_id, payload = select_reconstruction_subject(raw_results, subject_id=subject_id)
    pose_key, translation_key = resolve_reconstruction_coordinate_keys(coordinate_space)

    pose = payload.get(pose_key)
    translation = payload.get(translation_key)
    betas = payload.get("betas")
    frame_ids = payload.get("frame_ids")

    if not hasattr(pose, "shape") or len(pose.shape) != 2 or pose.shape[1] != 72:  # type: ignore[attr-defined]
        raise ValueError(f"RECONSTRUCTION '{pose_key}' must be shaped like [frames, 72].")
    if not hasattr(translation, "shape") or len(translation.shape) != 2 or translation.shape[1] != 3:  # type: ignore[attr-defined]
        raise ValueError(f"RECONSTRUCTION '{translation_key}' must be shaped like [frames, 3].")
    frame_count = int(pose.shape[0])  # type: ignore[index]
    if int(translation.shape[0]) != frame_count:  # type: ignore[index]
        raise ValueError(
            f"RECONSTRUCTION '{translation_key}' frame count {translation.shape[0]} does not match pose frame count {frame_count}."  # type: ignore[index]
        )

    normalized_frame_ids = [int(value) for value in frame_ids] if frame_ids is not None else list(range(frame_count))
    if len(normalized_frame_ids) != frame_count:
        raise ValueError(
            f"RECONSTRUCTION frame_ids length {len(normalized_frame_ids)} does not match frame count {frame_count}."
        )

    return {
        "schemaVersion": 1,
        "source": "RECONSTRUCTION",
        "resultsPath": str(reconstruction_results_pkl),
        "reconstructionSha256": hashlib.sha256(reconstruction_results_pkl.read_bytes()).hexdigest(),
        "coordinateSpace": coordinate_space,
        "bodyModel": "smpl",
        "fps": fps,
        "subjectId": str(resolved_subject_id),
        "frameCount": frame_count,
        "poseKey": pose_key,
        "translationKey": translation_key,
        "poseEncoding": "smpl_local_axis_angle",
        "poseUnits": "radians",
        "poseJointNames": list(SMPL_JOINT_NAMES),
        "poseJointParents": list(SMPL_JOINT_PARENTS),
        "poseLayout": {
            "valuesPerJoint": 3,
            "rootJoint": SMPL_JOINT_NAMES[0],
            "rootSemantics": "global_orientation_in_selected_coordinate_space",
            "bodyJointSemantics": "parent_relative_local_rotation",
        },
        "frameIds": normalized_frame_ids,
        "poseAxisAngle": pose.tolist(),  # type: ignore[union-attr]
        "translations": translation.tolist(),  # type: ignore[union-attr]
        "betas": betas.tolist() if hasattr(betas, "tolist") else betas,
    }
