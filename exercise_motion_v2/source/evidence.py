"""Read detector, exposure and support receipts or a retained registration for comparison."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np

from .contact import patch_contacts
from .contact_fusion import fuse
from .load import RawClip, SourceError
from .registration import register_camera
from .support_tilt import body_contacts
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
    head = np.zeros((len(frames), 3))
    for t, frame in enumerate(frames):
        if seen := frame.get("head"):
            head[t] = seen[0] * aspect, seen[1], seen[2]
    return Pose2D(np.array([f["sourceTimeSec"] for f in frames], float), joints, confidence, names,
                  head=head if head[:, 2].any() else None)


def with_spine(pose: Pose2D, detector: dict, evidence: dict | None) -> Pose2D:
    """``pose`` carrying the spine points of the clip's image evidence, if it was seen for these exposures."""
    if not evidence or not evidence.get("spine", {}).get("available"):
        return pose
    rows = evidence["frames"]
    if (evidence["sourceVideoSha256"] != detector["sourceVideoSha256"]
            or evidence["sourceFrameClockSha256"] != detector["sourceFrameClockSha256"]
            or [r["sourceFrameOrdinal"] for r in rows] != [f["sourceFrameOrdinal"] for f in detector["frames"]]):
        raise SourceError("image evidence belongs to other exposures")
    aspect, names = float(evidence["imageWidth"]) / float(evidence["imageHeight"]), evidence["spine"]["names"]
    spine = np.full((len(rows), len(names), 3), np.nan)
    spine[..., 2] = 0.0
    for t, row in enumerate(rows):
        seen = row["spine"]
        for k, name in enumerate(names):
            if name in seen["joints"]:
                x, y = seen["joints"][name]
                spine[t, k] = x * aspect, y, seen["jointConfidence"][name]
    return replace(pose, spine=spine)


def camera_from_record(record: dict) -> Camera:
    return Camera(np.asarray(record["cameraRotation"], float), tuple(record["cameraImageTransform"]),
                  record.get("bilateralAssignment") == "swapped")


def contacts_from_record(contacts: list[dict]) -> tuple[ContactSpan, ...]:
    return tuple(ContactSpan(c["jointName"], float(c["startRatio"]), float(c["endRatio"])) for c in contacts)


def _foot_contacts(baked: dict) -> list[dict]:
    evidence = baked.get("selectedPreviewSettings", {}).get("sourceFootSupportEvidence") \
        or baked.get("sourceFootSupportEvidence") or {}
    return evidence.get("contacts", [])


def _mapped_pose(raw: RawClip, record: dict, clock: dict) -> Pose2D:
    """Bind detector exposures to parent frames, including repeated reconstruction exposures."""
    video, digest = record["sourceVideoSha256"], record["sourceFrameClockSha256"]
    proof = record["sourceFrameClockEvidence"]
    if (not raw.parent_sha or clock["sourceVideoSha256"] != raw.parent_sha
            or not video or not digest or video != clock["outputVideoSha256"]
            or (raw.selected_sha is not None and raw.selected_sha != video)
            or proof["sourceVideoSha256"] != video or proof["clockSha256"] != digest
            or proof["verified"] is not True or record.get("sourcePoseEvidenceAudit", record).get("unresolved") is not False
            or record["coordinateSpace"] != "normalized_image_xy"):
        raise SourceError("unverified detector identity or clock")
    parent = {}
    for ordinal, time in zip(raw.source_frame_index, raw.source_time_s, strict=True):
        if parent.setdefault(ordinal, time) != time:
            raise SourceError("conflicting parent exposure")
    frames = record["frames"]
    if not len(frames) == len(parent) == len(clock["frames"]) == len(proof["exposures"]):
        raise SourceError("incomplete detector coverage")
    mapped = []
    for i, frame in enumerate(frames):
        exposure, source = proof["exposures"][i], clock["frames"][i]
        index = source["sourceFrameIndex"]
        if (not i == frame["sourceFrameOrdinal"] == exposure["ordinal"] == source["outputFrameIndex"]
                or not index == exposure["sourceParentFrameIndex"] == frame["sourceParentFrameIndex"]
                or source["sourceTimeSec"] != parent.get(index)
                or frame["sourceVideoSha256"] != video or frame["sourceFrameClockSha256"] != digest
                or not np.isclose(frame["sourceTimeSec"], exposure["sourceTimeSec"], atol=1e-6, rtol=0)):
            raise SourceError(f"detector exposure mismatch at {i}")
        mapped.append(dict(frame, sourceTimeSec=source["sourceTimeSec"]))
    return pose_from_record(dict(record, frames=mapped))


def _seen_feet(support: dict) -> tuple[str, ...]:
    """Feet the observer could actually see. An unseen foot is no evidence either way."""
    return tuple(side + "_foot" for side in ("left", "right")
                 if support["observation"][side + "Foot"] != "not_visible")


def _stationary_support(support: dict, video: str, pose: Pose2D) -> tuple[ContactSpan, ...]:
    """Only explicit continuous ground observations corroborated by stationary ankle tracks."""
    if support["sourceVideoSha256"] != video or support["status"] != "observed" or support["unresolvedClaims"]:
        raise SourceError("unverified visual support")
    observed = support["observation"]
    contacts = []
    for side in ("left", "right"):
        key = side + "Foot"
        if (observed[key] != "stationary_full_sole" or observed[key + "Surface"] != "ground"
                or observed[key + "SurfaceMotion"] != "stationary"
                or observed[key + "ContactContinuity"] != "continuous"):
            continue
        ankle = pose.names.index(side + "_ankle")
        span = np.median(np.nanmax(pose.joints[:, :, 1], axis=1) - np.nanmin(pose.joints[:, :, 1], axis=1))
        travel = np.linalg.norm(np.ptp(pose.joints[:, ankle], axis=0))
        if (not np.all(pose.confidence[:, ankle] > 0) or not 0 < span
                or not travel <= 0.055 * span or np.max(np.diff(pose.times_s)) > 0.5):
            raise SourceError("continuous support lacks stationary ankle evidence")
        contacts.append(ContactSpan(side + "_foot", 0., 1.))
    return tuple(contacts)


def load_evidence(cleaned_path: str | Path, baked_path: str | Path | None = None, *,
                  raw: RawClip | None = None, clock_path: str | Path | None = None) -> SourceEvidence:
    """Read detector observations or replay a retained registration for comparison."""
    doc = json.loads(Path(cleaned_path).read_text())
    contacts = ()
    covered = ()
    if clock_path:
        if "pose" not in doc or "clock" in doc:
            raise SourceError("external clock requires standalone detector observations")
        doc["clock"] = json.loads(Path(clock_path).read_text())
        if doc.get("sourceVideoSha256") != doc["pose"]["sourceVideoSha256"]:
            raise SourceError("detector envelope identity mismatch")
    if "pose" in doc:
        if raw is None or raw.camera_rotation is None:
            raise SourceError("detector registration requires reconstruction camera")
        pose = _mapped_pose(raw, doc["pose"], doc["clock"])
        pose = with_spine(pose, doc["pose"], doc.get("imageEvidence"))
        camera = register_camera(raw, pose, raw.camera_rotation)
        if "support" in doc:
            if baked_path is not None:
                raise SourceError("ambiguous contact evidence")
            contacts = _stationary_support(doc["support"], doc["pose"]["sourceVideoSha256"], pose)
            contacts += body_contacts(doc["support"]["observation"], pose)
            covered = _seen_feet(doc["support"])
    else:
        registration = doc["metadata"]["sourcePoseRegistration"]
        pose = pose_from_record(registration["sourcePose"])
        camera = camera_from_record(registration["camera"])
    if baked_path is not None:
        contact_doc = json.loads(Path(baked_path).read_text())
        if "metrics" in contact_doc:
            contact_doc = contact_doc["metrics"]["sourceFootSupportEvidence"]["footPatchEvidence"]
        if "sourceTimesSec" in contact_doc or "observation" in contact_doc:
            if raw is None or "pose" not in doc:
                raise SourceError("foot observations require detector exposure evidence")
            covered = ("left_foot", "right_foot")
            if "observation" in contact_doc:
                covered = _seen_feet(contact_doc)
                contacts = _stationary_support(contact_doc, doc["pose"]["sourceVideoSha256"], pose)
            else:
                contacts = patch_contacts(contact_doc, doc["pose"], raw.source_frame_index)
        else:
            rows = _foot_contacts(contact_doc)
            if not rows:
                raise SourceError("missing retained foot contacts")
            contacts = contacts_from_record(rows)
    evidence = SourceEvidence(pose, camera, contacts, covered)
    if raw is None:
        return evidence
    feco = doc.get("feco") if "pose" in doc else None
    evidence, record = fuse(
        evidence, names=raw.track.joint_names, joints=raw.track.joints, track_parents=raw.source_frame_index,
        static=raw.static_joints, feco=feco, pose_record=doc.get("pose") if feco else None,
        exposure_parents=[f["sourceFrameIndex"] for f in doc["clock"]["frames"]] if feco else None)
    return replace(evidence, record=record)
