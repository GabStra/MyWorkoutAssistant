"""Audit a retained contact hypothesis without changing its contact authority.

The ray/plane result is conditional on the supplied camera, plane and marker
correspondence. Sensitivities are not calibrated uncertainty bounds.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def intersect_orthographic_plane(projection, offset, image_point, normal, plane_offset):
    """Invert an affine image ray, rejecting unidentifiable ground depth.

    Image perturbations use the projection's image units. Plane perturbations
    use metres along a unit normal. No stationarity or material identity is
    inferred by this calculation.
    """
    projection = np.asarray(projection, dtype=float)
    offset = np.asarray(offset, dtype=float)
    image_point = np.asarray(image_point, dtype=float)
    normal = np.asarray(normal, dtype=float)
    if (projection.shape != (2, 3) or offset.shape != (2,)
            or image_point.shape != (2,) or normal.shape != (3,)
            or not all(np.isfinite(value).all() for value in
                       (projection, offset, image_point, normal, plane_offset))
            or not np.isclose(np.linalg.norm(normal), 1.)):
        raise ValueError("finite affine camera and unit support normal required")
    design = np.vstack((projection, normal))
    if np.linalg.matrix_rank(design) != 3:
        raise ValueError("camera ray is parallel to the support plane")
    inverse = np.linalg.solve(design, np.eye(3))
    point = inverse @ np.r_[image_point - offset, plane_offset]
    return {
        "point": point,
        "imageJacobian": inverse[:, :2],
        "planeJacobian": inverse[:, 2],
        "conditionNumber": float(np.linalg.cond(design)),
    }


def audit(seed_path, payload_path, evidence_path, landmarks_path, scope_path):
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
    from exercise_motion_pkg.contact_interpolation import ContactFootIKUnreachable
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, decode_rig, sample_rig

    paths = dict(seed=seed_path, payload=payload_path, evidence=evidence_path,
                 landmarks=landmarks_path, scope=scope_path)
    loaded = {key: json.loads(path.read_text()) for key, path in paths.items()}
    seed, payload = loaded["seed"], loaded["payload"]
    payload["nativeFootGeometry"] = seed["nativeFootGeometry"]
    payload["sourceFootSupportEvidence"] = loaded["evidence"]
    names, frames = seed["jointNames"], seed["frames"]
    points = np.asarray([[frame["joints"][name] for name in names] for frame in frames])
    constraint = cm._prepare_source_projection_fit_constraints(
        payload, frames, names, points, np.zeros(points.shape[:2], dtype=bool),
        foot_scale_from_pose(points[0], names))
    if not constraint.get("available"):
        raise ValueError(constraint.get("reason"))
    projection, offset = constraint["projection"], constraint["offset"]
    landmarks = loaded["landmarks"]
    height = float(landmarks["imageHeight"])
    # Production source observations normalize BOTH pixel axes by image height.
    image_scale = np.array([landmarks["imageWidth"] / height, 1.])
    episodes = seed["fixedRig"]["contactFootTracks"]["left"]["episodes"]
    results = []
    for episode in episodes:
        indices = np.arange(episode["startFrame"], episode["endFrame"] + 1)
        markers = {}
        for name in ("left_toe", "left_heel"):
            image = np.asarray([landmarks["frames"][i]["joints"][name]["image"]
                                for i in indices]) * image_scale
            median = np.median(image, axis=0)
            inverse = intersect_orthographic_plane(
                projection, offset, median, episode["surfaceNormal"],
                episode["planeOffsetMeters"])
            markers[name] = {
                "imageMedian": median.tolist(),
                "conditionalGroundIntersection": inverse["point"].tolist(),
                "maximumMetersPerPixel": float(np.linalg.norm(
                    inverse["imageJacobian"] / height, ord=2)),
                "metersPerMeterMarkerHeightError": float(np.linalg.norm(
                    inverse["planeJacobian"])),
                "conditionNumber": inverse["conditionNumber"],
                "maximumObservedImageDeviationPixels": float(np.max(
                    np.linalg.norm(image - median, axis=1)) * height),
            }
        results.append({"anchorId": episode["anchorId"],
                        "targetWorld": episode["targetWorld"],
                        "materialOffsetLocalMeters": episode["materialOffsetLocalMeters"],
                        "markers": markers})
    reach = sum(np.linalg.norm(seed["fixedRig"]["offsets"][names.index(name)])
                for name in ("left_knee", "left_ankle"))
    feasibility = []
    for sample in loaded["scope"]["evidence"]["samples"]:
        cursor = float(sample["frameCursor"])
        left = int(np.floor(cursor))
        right = min(left + 1, len(frames) - 1)
        alpha = cursor - left
        hip = ((1. - alpha) * np.asarray(frames[left]["sourceJoints"]["left_hip"])
               + alpha * np.asarray(frames[right]["sourceJoints"]["left_hip"]))
        margin = reach - np.linalg.norm(hip - sample["ankleTargetMeters"])
        feasibility.append({"frameCursor": cursor, "sourceHipReachMarginMeters": float(margin)})
    # Controlled diagnostic only: change the common pelvis, not either target,
    # foot phase, rotation, material frame or individual leg length.
    source_root = np.asarray([frame["sourceJoints"]["pelvis"] for frame in frames])
    root_trials = {}
    cursors = np.arange(41., len(frames) - 1 + .01, .25)
    for mode in ("retained", "source_pelvis_height", "source_pelvis_xyz"):
        rig = deepcopy(seed["fixedRig"])
        coordinates = np.asarray(rig["coordinates"], dtype=float)
        before = coordinates[:, :3].copy()
        if mode == "source_pelvis_height":
            coordinates[:, 1] = source_root[:, 1]
        elif mode == "source_pelvis_xyz":
            coordinates[:, :3] = source_root
        rig["coordinates"] = coordinates.tolist()
        trial_payload = deepcopy(seed)
        trial_payload["fixedRig"] = rig
        for frame, row in zip(trial_payload["frames"], decode_rig(rig, coordinates)):
            frame["joints"] = dict(zip(names, row.tolist()))
        sampling_rig = _native_sampling_rig(trial_payload)
        trial = {"maximumRootShiftMeters": float(np.max(
            np.linalg.norm(coordinates[:, :3] - before, axis=1))),
            "cursors": cursors.tolist()}
        try:
            sampled = sample_rig(sampling_rig, cursors, wrap=True)
            trial["bothLegsReachableInSampler"] = bool(np.isfinite(sampled).all())
            full_clock = np.arange(0., len(frames), .25)
            try:
                full_sampled = sample_rig(sampling_rig, full_clock, wrap=True)
                trial["fullClockBothLegsReachableInSampler"] = bool(
                    np.isfinite(full_sampled).all())
            except ContactFootIKUnreachable as error:
                trial.update(fullClockBothLegsReachableInSampler=False,
                             fullClockFailure=error.evidence())
        except ContactFootIKUnreachable as error:
            trial.update(bothLegsReachableInSampler=False, failure=error.evidence())
        root_trials[mode] = trial
    return {
        "inputs": {key: {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                   for key, path in paths.items()},
        "projection": projection.tolist(), "offset": offset.tolist(),
        "cameraProvenance": constraint.get("sourceCalibrationProvenance"),
        "sourcePointOffsetBySide": constraint.get("sourceFootPointOffsetBySide"),
        "anatomicalMarkerCalibrations": constraint.get("sourceFootAnatomicalMarkerCalibrations"),
        "episodes": results,
        "sameRigidPoseMaterialOffsetComparison": {
            "targetSeparationMeters": float(np.linalg.norm(
                np.asarray(episodes[-1]["targetWorld"]) - episodes[0]["targetWorld"])),
            "localMaterialPointSeparationMeters": float(np.linalg.norm(
                np.asarray(episodes[-1]["materialOffsetLocalMeters"])
                - episodes[0]["materialOffsetLocalMeters"])),
            "interpretation": (
                "At reference scale, a common rigid pose preserves this local distance. "
                "Transport using different reconstructed ankle translations is not "
                "independent evidence of a common world plant."),
        },
        "sourceHipFeasibility": feasibility,
        "secondStanceCommonRootTrials": root_trials,
        "authorityStatus": "not_established",
        "limitations": [
            "Anatomical toe/heel landmarks are not identified ground material points.",
            "Camera, marker-height and plane uncertainty are not bounded by this receipt.",
            "Image return is not proof of rigid 3D stationarity; no anchors were merged.",
            "Interpolated source hip reach is necessary, not sufficient for joint pelvis/leg feasibility.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("seed", "payload", "evidence", "landmarks", "scope", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.seed, args.payload, args.evidence, args.landmarks, args.scope)
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps({"output": str(args.output), "authorityStatus": result["authorityStatus"],
                      "episodes": result["episodes"],
                      "minimumSourceHipReachMarginMeters": min(
                          row["sourceHipReachMarginMeters"] for row in result["sourceHipFeasibility"])},
                     indent=2))


if __name__ == "__main__":
    main()
