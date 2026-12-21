"""Portable rigid-pair playback and optional replay of the original woodchopper fit."""
from copy import deepcopy
import hashlib
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint
from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
from exercise_motion_pkg.rig_coordinates import decode_rig
from exercise_motion_pkg.rig_playback import free_material_floor_clearance_lift
from test_contact_interpolation import _native_contact_geometry_v2
from test_controlled_motion_pipeline import accepted_payload


_ARCHIVE = Path(__file__).resolve().parents[1] / ".scratch/wood-resume-handoff/fresh-production-fit-final.pkl"
_ARCHIVE_SHA256 = "cc0e22ddd9a04e9068964da9988149a55e0f05baa013377bba141bd62f474c94"


@pytest.fixture(params=["portable", "archive"] if _ARCHIVE.is_file() else ["portable"])
def rigid_pair_payload(request):
    if request.param == "archive":
        import pickle

        raw = _ARCHIVE.read_bytes()
        if hashlib.sha256(raw).hexdigest() != _ARCHIVE_SHA256:
            raise ValueError("Unexpected archived fit digest")
        return pickle.loads(raw)[0]

    payload = _moving_rigid_pair()
    _bind_exposure_clock(payload)
    # Place the synthetic floor at the soles, below the lowest joint center.
    unpinned = np.zeros((len(payload["frames"]), len(payload["jointNames"])), dtype=bool)
    payload["renderFloorY"] -= free_material_floor_clearance_lift(payload, unpinned, cyclic=False)
    return payload


def _moving_rigid_pair():
    # Exercise the original 241-key playback length with a moving fixed rig.
    # Rotate the whole stance so the grip moves while its spacing stays fixed.
    payload = accepted_payload()
    payload.pop("controlledMotionFit")
    rig = payload["fixedRig"]
    coordinates = np.repeat(rig["coordinates"][:1], 241, axis=0)
    yaw = 3 + 3 * rig["rotationJointNames"].index("pelvis") + 1
    coordinates[:, yaw] += .35 * np.sin(np.linspace(0., 2 * np.pi, len(coordinates)))
    rig["coordinates"] = coordinates.tolist()
    points = decode_rig(rig, coordinates)
    payload["renderFloorY"] = float(points[:, :, 1].min())
    names = payload["jointNames"]
    # Sample 24 fps source exposures on a 30 fps playback clock.
    payload["frames"] = [
        {"timeSec": i / payload["fps"], "sourceTimeSec": (i * 24 // payload["fps"]) / 24,
         "sourceFrameIndex": i * 24 // payload["fps"], "joints": dict(zip(names, pose.tolist()))}
        for i, pose in enumerate(points)
    ]
    constraint = calibrated_grip_constraint(
        {"equipmentConstraints": {"handRelationship": "rigid_pair"}}, points, names)
    payload["equipmentConstraints"] = constraint
    return payload


def _bind_exposure_clock(payload):
    """Bind the moving rig to a selected 30 Hz clip from a 24 Hz parent."""
    payload["nativeFootGeometry"] = _native_contact_geometry_v2()
    payload["fixedRig"]["contactFootTracks"] = {"version": 2}
    lineage, samples = [], []
    for index, frame in enumerate(payload["frames"]):
        frame["inferenceFrameIndex"] = index
        frame["controlledSourceJoints"] = deepcopy(frame["joints"])
        lineage.append(dict(selectedFrameIndex=index, selectedFrameTimeSec=frame["timeSec"],
                            parentSourceFrameIndex=frame["sourceFrameIndex"],
                            parentSourceTimeSec=frame["sourceTimeSec"]))
        # A duplicated exposure carries one observation even when playback interpolates.
        if index == 0 or frame["sourceFrameIndex"] != lineage[-2]["parentSourceFrameIndex"]:
            samples.append({"sourceTimeSec": frame["timeSec"],
                            "joints": {name: point[:2] for name, point in frame["joints"].items()}})
    source = {"sourceVideoSha256": "a" * 64, "frames": samples}
    payload["sourcePoseReference"] = source
    payload["sourcePoseCameraReference"] = {
        "sourcePose": source,
        "coordinateReference": {"frames": deepcopy(payload["frames"])},
        "sourceTimelineMapping": {
            "schemaVersion": 1, "verified": True, "mappingKind": "selected_segment_to_parent_source",
            "selectedSegmentSha256": source["sourceVideoSha256"], "parentSourceSha256": "b" * 64,
            "selectedFrameClockReceiptSha256": "c" * 64, "selectedOutputFps": payload["fps"],
            "selectedFrameCount": len(lineage), "selectedFrameLineage": lineage,
            "sourcePosePayloadSha256": _canonical_source_pose_sha256(source),
        },
    }
