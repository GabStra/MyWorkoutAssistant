"""I/O edge for retained source evidence (2D pose + registered camera + foot-contact spans)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .projection import Camera, ContactSpan, Pose2D, SourceEvidence


def pose_from_record(record: dict) -> Pose2D:
    names = tuple(record["jointNames"])
    frames = record["frames"]
    aspect = float(record["imageWidth"]) / float(record["imageHeight"])  # x is expressed in image heights
    joints = np.full((len(frames), len(names), 2), np.nan)
    confidence = np.zeros((len(frames), len(names)))
    for t, frame in enumerate(frames):
        for k, name in enumerate(names):
            if name in frame["joints"]:
                joints[t, k] = np.array(frame["joints"][name][:2]) * (aspect, 1.0)
                confidence[t, k] = frame.get("jointConfidence", {}).get(name, 1.0)
    return Pose2D(np.array([f["sourceTimeSec"] for f in frames], float), joints, confidence, names)


def camera_from_record(record: dict) -> Camera:
    return Camera(np.asarray(record["cameraRotation"], float), tuple(record["cameraImageTransform"]),
                  record.get("bilateralAssignment") == "swapped")


def contacts_from_record(contacts: list[dict]) -> tuple[ContactSpan, ...]:
    return tuple(ContactSpan(c["jointName"], float(c["startRatio"]), float(c["endRatio"])) for c in contacts)


def _foot_contacts(baked: dict) -> list[dict]:
    evidence = baked.get("selectedPreviewSettings", {}).get("sourceFootSupportEvidence") \
        or baked.get("sourceFootSupportEvidence") or {}
    return evidence.get("contacts", [])


def load_evidence(cleaned_path: str | Path, baked_path: str | Path | None = None) -> SourceEvidence:
    """Pose and camera from a cleaned motion's retained pre-cleanup registration; contacts from a baked payload."""
    registration = json.loads(Path(cleaned_path).read_text())["metadata"]["sourcePoseRegistration"]
    contacts = ()
    if baked_path is not None:
        contacts = contacts_from_record(_foot_contacts(json.loads(Path(baked_path).read_text())))
    return SourceEvidence(pose_from_record(registration["sourcePose"]),
                          camera_from_record(registration["camera"]), contacts)
