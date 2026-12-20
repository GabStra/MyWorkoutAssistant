"""JSON-safe snapshot of the constraints that produced a rejected fit candidate.

The snapshot is evidence about one concrete candidate: its pose identity, frame
clock and the actual derived contact/temporal constraints used by the fit. It
is intentionally a plain data builder, not a solver or a repair framework.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from copy import deepcopy
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from .sequence_stabilization import pose_digest


SCHEMA_VERSION = 1
KIND = "controlled_motion_fit_context"
CONTEXT_ORIGINS = ("actual_fit", "reconstructed_normal_context")
TRUSTED_ENVELOPE_SCHEMA_VERSION = 1
TRUSTED_ENVELOPE_KIND = "controlled_motion_trusted_fit_envelope"
@dataclass(frozen=True)
class VerifiedFitReplayContext:
    """Immutable verified authority bound to one source and one candidate.

    The expected digest is supplied independently by the invocation owner (or a
    trusted replay manifest); a digest stored alongside the envelope is only a
    corruption check and is never authority by itself.
    """

    envelope: object
    digest: str
    source_digest: str
    candidate_digest: str


@dataclass(frozen=True)
class InferredStationaryAnkleAuthority:
    """Source/clock-bound authority for an inferred (never observed) ankle span."""

    source_video_sha256: str
    clock_receipt_sha256: str
    pose_receipt_sha256: str
    candidate_digest: str
    joint_name: str
    fit_frames: tuple[int, ...]
    source_pose_samples: tuple[int, ...]
    source_pose_times_sec: tuple[float, ...]
    provenance: str = "inferred_source_pose_stationary_ankle"


def prepare_inferred_stationary_ankle_authority(candidate, *, artifact_path=None,
                                                 expected_source_digest=None, joint_name=None,
                                                 fit_frame_bounds=None,
                                                 allow_split_unresolved_patch=False):
    """Re-open retained producer receipts and derive a verified ankle interval.

    Unlike native endpoint authority, this grants only an inferred ankle gauge.
    All identities and frame mappings are checked against receipt bytes and the
    actual source-pose/contact producer records; payload labels are not authority.
    """
    from .bake_and_rank import source_pose_stationary_support_evidence
    from .source_frame_clock import load_verified_source_frame_clock

    def fail(reason):
        raise ValueError(f"inferred_stationary_ankle_authority_{reason}")

    if not isinstance(candidate, dict):
        fail("input_unavailable")
    try:
        candidate_digest = canonical_solver_payload_digest(candidate)
        if artifact_path is not None:
            if not isinstance(artifact_path, (str, os.PathLike)):
                fail("input_unavailable")
            wrapper_path = Path(artifact_path).expanduser().resolve(strict=True)
            wrapper = json.loads(wrapper_path.read_text(encoding="utf-8"))
            payload = wrapper["candidatePayload"]
            if not isinstance(payload, dict):
                fail("candidate_unavailable")
            if candidate_digest != canonical_solver_payload_digest(payload):
                fail("candidate_mismatch")
        else:
            # Live fitting binds to the input digest pinned by its invocation;
            # all underlying source receipts are still reopened below.
            if not isinstance(expected_source_digest, str) or candidate_digest != expected_source_digest:
                fail("source_input_digest_mismatch")
            payload = candidate
        authority = payload["preReconstructionSourceIntervalAuthority"]
        selected_video = Path(authority["selectedSegmentPath"]).resolve(strict=True)
        selected_sha = _sha256_file(selected_video)
        if (selected_sha != authority.get("selectedSegmentSha256")
                or not re.fullmatch(r"[0-9a-f]{64}", selected_sha)):
            fail("selected_video_digest_mismatch")
        clock_path = Path(payload["sourcePoseCameraReference"]["sourceTimelineMapping"][
            "selectedFrameClockReceiptPath"]).resolve(strict=True)
        clock_bytes = clock_path.read_bytes()
        clock_sha = hashlib.sha256(clock_bytes).hexdigest()
        mapping = payload["sourcePoseCameraReference"]["sourceTimelineMapping"]
        if (clock_sha != mapping.get("selectedFrameClockReceiptSha256")
                or not re.fullmatch(r"[0-9a-f]{64}", clock_sha)):
            fail("clock_receipt_digest_mismatch")
        clock = load_verified_source_frame_clock(clock_path)
        if (clock.get("outputVideoSha256") != selected_sha
                or clock.get("outputFrameCount") != mapping.get("selectedFrameCount")):
            fail("clock_video_mapping_mismatch")
        selection_path = Path(mapping["selectionReceiptPath"]).resolve(strict=True)
        selection_bytes = selection_path.read_bytes()
        if hashlib.sha256(selection_bytes).hexdigest() != mapping.get("selectionReceiptSha256"):
            fail("selection_receipt_digest_mismatch")
        selection = json.loads(selection_bytes.decode("utf-8"))
        if selection.get("selectedSegmentSha256") != selected_sha:
            fail("selection_video_mismatch")
        pose_path = Path(mapping["sourcePoseReferencePath"]).resolve(strict=True)
        pose_bytes = pose_path.read_bytes()
        if hashlib.sha256(pose_bytes).hexdigest() != mapping.get("sourcePoseReferenceSha256"):
            fail("pose_receipt_digest_mismatch")
        pose_receipt = json.loads(pose_bytes.decode("utf-8"))
        pose = pose_receipt.get("pose")
        if (not isinstance(pose, dict)
                or pose_receipt.get("sourceVideoSha256") != selected_sha
                or pose.get("sourceVideoSha256") != selected_sha):
            fail("pose_receipt_identity_mismatch")
        pose_clock_evidence = pose.get("sourceFrameClockEvidence") or {}
        # Pose provenance hashes canonical receipt JSON; the timeline mapping
        # above independently binds the raw bytes of this same receipt.
        pose_clock_sha = hashlib.sha256(json.dumps(
            clock, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()
        if (pose_clock_sha != pose_clock_evidence.get("clockSha256")
                or pose_clock_evidence.get("sourceVideoSha256") != selected_sha
                or pose_clock_evidence.get("verified") is not True):
            fail("pose_clock_mismatch")
        if canonical_solver_payload_digest(pose) != canonical_solver_payload_digest(
                payload["sourcePoseReference"]):
            fail("pose_payload_mismatch")
        # Re-run the exact deterministic source-pose stationarity producer.
        evidence = source_pose_stationary_support_evidence(
            pose, exercise_motion_contract=payload.get("exerciseMotionContract"))
        support = payload["selectedPreviewSettings"]["sourceFootSupportEvidence"]
        selected_support = (selection.get("exactSourcePhaseValidation") or {}).get(
            "sourceFootSupportEvidence") or {}
        if (selection.get("exerciseMotionContract") != payload.get("exerciseMotionContract")
                or any(support.get(key) != selected_support.get(key)
                       for key in ("contacts", "feet", "footPatchEvidence"))):
            fail("selection_support_evidence_mismatch")
        eligible = [row for row in support.get("contacts", []) if isinstance(row, dict)
                    and row.get("jointName") in ("left_ankle", "right_ankle")
                    and row.get("source") ==
                    "source_pose_stationary_ankle_excluding_observed_airborne"]
        if joint_name is not None:
            eligible = [row for row in eligible if row.get("jointName") == joint_name]
        if fit_frame_bounds is not None:
            if (not isinstance(fit_frame_bounds, (tuple, list))
                    or len(fit_frame_bounds) != 2
                    or any(type(value) is not int for value in fit_frame_bounds)):
                fail("stationary_episode_bounds_invalid")
            eligible = [row for row in eligible if
                        (row.get("startFrame"), row.get("endFrame")) == tuple(fit_frame_bounds)]
        if len(eligible) == 1:
            contact = eligible[0]
            joint_name = contact["jointName"]
            side = joint_name.split("_", 1)[0]
            interval = next((row for row in evidence.get("feet", {}).get(side, {}).get(
                "contactIntervals", []) if row.get("jointName") == joint_name
                and row.get("contactMotion") == "stationary"
                and row.get("sourceStartSample") == contact.get("sourcePoseStartSample")
                and row.get("sourceEndSample") == contact.get("sourcePoseEndSample")), None)
            if interval is None:
                fail("stationarity_not_reproduced")
            source_record = next((row for row in support.get("feet", {}).get(side, {}).get(
                "contactIntervals", []) if row == interval), None)
            if source_record != interval or contact is None:
                fail("stationarity_record_mismatch")
            first_sample, last_sample = int(interval["sourceStartSample"]), int(interval["sourceEndSample"])
            if (first_sample != contact.get("sourcePoseStartSample")
                    or last_sample != contact.get("sourcePoseEndSample")
                    or interval.get("sourceStartTimeSec") != contact.get("sourcePoseStartTimeSec")
                    or interval.get("sourceEndTimeSec") != contact.get("sourcePoseEndTimeSec")):
                fail("stationarity_interval_mismatch")
            fit_start, fit_end = int(contact["startFrame"]), int(contact["endFrame"])
            provenance = "inferred_source_pose_stationary_ankle"
        elif (allow_split_unresolved_patch
              and not eligible
              and isinstance(joint_name, str)
              and joint_name in ("left_ankle", "right_ankle")):
            side = joint_name.split("_", 1)[0]
            foot_summary = (support.get("feet") or {}).get(side) or {}
            patch_foot = ((support.get("footPatchEvidence") or {}).get("feet") or {}).get(side) or {}
            if (foot_summary.get("supportSplitByUnresolvedFootPatch") is not True
                    or patch_foot.get("reason") != "no_observed_stance_calibration"):
                fail("stationary_episode_ambiguous")
            from .contact_constraints import contact_frame_bounds
            fit_frames = payload.get("frames") or []
            frame_count = len(fit_frames)
            candidates = []
            for row in (foot_summary.get("contactIntervals") or []):
                if (not isinstance(row, dict)
                        or row.get("jointName") != joint_name
                        or row.get("contactMotion") != "stationary"):
                    continue
                bounds = (
                    (int(row["startFrame"]), int(row["endFrame"]))
                    if row.get("startFrame") is not None and row.get("endFrame") is not None
                    else contact_frame_bounds(row, frame_count)
                )
                if fit_frame_bounds is None or bounds == tuple(fit_frame_bounds):
                    candidates.append((row, bounds))
            if len(candidates) != 1:
                fail("stationary_episode_ambiguous")
            contact = None
            source_record, resolved_bounds = candidates[0]
            interval = next((row for row in evidence.get("feet", {}).get(side, {}).get(
                "contactIntervals", []) if row.get("jointName") == joint_name
                and row.get("contactMotion") == "stationary"
                and row.get("sourceStartSample") == source_record.get("sourceStartSample")
                and row.get("sourceEndSample") == source_record.get("sourceEndSample")
                and row.get("sourceStartTimeSec") == source_record.get("sourceStartTimeSec")
                and row.get("sourceEndTimeSec") == source_record.get("sourceEndTimeSec")), None)
            if interval is None:
                fail("stationarity_not_reproduced")
            first_sample, last_sample = int(interval["sourceStartSample"]), int(interval["sourceEndSample"])
            fit_start, fit_end = resolved_bounds
            provenance = "inferred_source_pose_stationary_ankle_split_unresolved_patch"
        else:
            fail("stationary_episode_ambiguous")
        frames = payload.get("frames") or []
        if not (0 <= fit_start <= fit_end < len(frames)):
            fail("candidate_frame_interval_invalid")
        pose_frames = pose.get("frames") or []
        if first_sample < 0 or last_sample < first_sample or last_sample >= len(pose_frames):
            fail("pose_sample_interval_mismatch")
        first_ordinal = pose_frames[first_sample].get("sourceFrameOrdinal")
        last_ordinal = pose_frames[last_sample].get("sourceFrameOrdinal")
        if (type(first_ordinal) is not int or type(last_ordinal) is not int
                or not first_ordinal <= fit_start <= fit_end <= last_ordinal):
            fail("candidate_interval_outside_pose_stationarity")
        # Pose sample indices address sparse detector rows; each row's ordinal
        # addresses the selected clock, whose times are in the parent timeline.
        selected_clock_rows = clock.get("frames") or []
        expected_pose_times = [float(pose_frames[i]["sourceTimeSec"])
                               for i in range(first_sample, last_sample + 1)]
        lineage = mapping.get("selectedFrameLineage") or []
        if len(lineage) != len(frames) or len(selected_clock_rows) != len(frames):
            fail("candidate_frame_mapping_unavailable")
        pose_origin = float(pose.get("sourceTimeOriginSec") or 0.)
        for i in range(first_sample, last_sample + 1):
            frame = pose_frames[i]
            ordinal = frame.get("sourceFrameOrdinal")
            if (type(ordinal) is not int or not 0 <= ordinal < len(selected_clock_rows)
                    or frame.get("sourceVideoSha256") != selected_sha
                    or frame.get("sourceFrameClockSha256") != pose_clock_sha):
                fail("pose_clock_sample_mapping_mismatch")
            row = selected_clock_rows[ordinal]
            pose_map = lineage[ordinal]
            if not isinstance(row, dict) or not isinstance(pose_map, dict):
                fail("pose_clock_sample_mapping_mismatch")
            # Pose seconds are local to the selected output clock; compare them
            # with the verified selected-frame local time.  cropStartSeconds is
            # the requested cut start and may lie between parent source frames
            # (e.g. 35.76 vs first exposure 35.7667), so subtracting it from a
            # parent exposure time introduces a sub-frame offset.
            if (frame.get("sourceParentFrameIndex") != row.get("sourceFrameIndex")
                    or pose_map.get("selectedFrameIndex") != ordinal
                    or pose_map.get("parentSourceFrameIndex") != row.get("sourceFrameIndex")
                    or not math.isclose(float(pose_map.get("parentSourceTimeSec", math.nan)),
                                        float(row.get("sourceTimeSec", math.inf)),
                                        abs_tol=1e-9, rel_tol=0.0)
                    or not math.isclose(float(frame["sourceTimeSec"]) - pose_origin,
                                        float(pose_map.get("selectedFrameTimeSec", math.nan)),
                                        abs_tol=1e-6, rel_tol=0.0)):
                fail("pose_clock_sample_mapping_mismatch")
        for frame_index in range(fit_start, fit_end + 1):
            frame = frames[frame_index]
            row = selected_clock_rows[frame_index]
            pose_map = lineage[frame_index]
            if (pose_map.get("selectedFrameIndex") != frame_index
                    or pose_map.get("parentSourceFrameIndex") != row.get("sourceFrameIndex")
                    or int(frame.get("sourceFrameIndex", -1)) != int(row.get("sourceFrameIndex", -2))
                    or not math.isclose(float(frame.get("sourceTimeSec", math.nan)),
                                        float(row.get("sourceTimeSec", math.inf)),
                                        abs_tol=1e-6, rel_tol=0.0)):
                fail("candidate_clock_frame_mapping_mismatch")
        patch = support.get("footPatchEvidence", {}).get("feet", {}).get(side, {})
        states = patch.get("states") or []
        if len(states) != len(frames) or any(
                str(states[i]).casefold() == "airborne"
                for i in range(fit_start, fit_end + 1)):
            fail("observed_airborne_conflict")
        for row in support.get("contacts", []):
            if row is contact or row.get("jointName") != joint_name:
                continue
            if row.get("source") != "source_pose_stationary_ankle_excluding_observed_airborne":
                a, b = int(row.get("startFrame", -1)), int(row.get("endFrame", -1))
                if max(a, fit_start) <= min(b, fit_end):
                    fail("observed_contact_conflict")
        return InferredStationaryAnkleAuthority(
            source_video_sha256=selected_sha, clock_receipt_sha256=clock_sha,
            pose_receipt_sha256=hashlib.sha256(pose_bytes).hexdigest(),
            candidate_digest=canonical_solver_payload_digest(candidate),
            joint_name=joint_name,
            fit_frames=tuple(range(fit_start, fit_end + 1)),
            source_pose_samples=tuple(range(first_sample, last_sample + 1)),
            source_pose_times_sec=tuple(expected_pose_times),
            provenance=provenance,
        )
    except ValueError:
        raise
    except (OSError, KeyError, TypeError, json.JSONDecodeError, UnicodeDecodeError,
            IndexError, OverflowError) as error:
        raise ValueError("inferred_stationary_ankle_authority_receipt_unavailable") from error


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_envelope_digest(envelope):
    """Digest finite, canonical JSON without an embedded digest field."""
    if not isinstance(envelope, dict):
        return None
    contents = {key: value for key, value in envelope.items()
                if key != "envelopeDigest"}
    try:
        encoded = json.dumps(contents, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def verify_trusted_fit_envelope(envelope, *, expected_digest, source_digest,
                                candidate):
    """Authenticate an envelope against invocation-pinned identities.

    Returns ``(VerifiedFitReplayContext, None)`` or ``(None, reason)``. This
    verifier intentionally does not upgrade the historical v1 ``fitContext``:
    that context's self-digest is not an independent receipt.
    """
    if not isinstance(envelope, dict):
        return None, "trusted_fit_envelope_missing"
    if envelope.get("schemaVersion") != TRUSTED_ENVELOPE_SCHEMA_VERSION:
        return None, "trusted_fit_envelope_schema_unsupported"
    if envelope.get("kind") != TRUSTED_ENVELOPE_KIND:
        return None, "trusted_fit_envelope_kind_mismatch"
    actual = canonical_envelope_digest(envelope)
    if not isinstance(expected_digest, str) or actual != expected_digest:
        return None, "trusted_fit_envelope_digest_mismatch"
    if envelope.get("envelopeDigest") not in (None, actual):
        return None, "trusted_fit_envelope_embedded_digest_mismatch"
    if not isinstance(source_digest, str) or envelope.get("sourceDigest") != source_digest:
        return None, "trusted_fit_envelope_source_mismatch"
    candidate_digest = canonical_candidate_identity_digest(candidate)
    if candidate_digest is None or envelope.get("candidateDigest") != candidate_digest:
        return None, "trusted_fit_envelope_candidate_mismatch"
    # Freeze an owned copy recursively so mutations to caller data cannot alter
    # verified authority after the boundary check.
    from types import MappingProxyType

    def freeze(value):
        if isinstance(value, dict):
            return MappingProxyType({key: freeze(item) for key, item in value.items()})
        if isinstance(value, list):
            return tuple(freeze(item) for item in value)
        return value

    frozen = freeze(deepcopy(envelope))
    return VerifiedFitReplayContext(
        envelope=frozen, digest=actual, source_digest=source_digest,
        candidate_digest=candidate_digest), None


def trusted_fit_endpoint_targets(context, *, source_digest, candidate,
                                 joint_names, fit_contact_pinned,
                                 joint_contact_pinned, fit_contact_targets,
                                 source_anchor_ids,
                                 derived_eligibility):
    """Revalidate and merge trusted derived endpoint targets at the fit boundary.

    The envelope is authenticated again here rather than relying on a caller's
    ``VerifiedFitReplayContext`` label. Authority comes from its independently
    pinned digest and the current source/candidate; source-owned anchor IDs
    determine which rows may be consumed. The observed joint pin mask is never
    modified.
    """
    from .sequence_stabilization import pose_digest as _pose_digest

    if not isinstance(context, VerifiedFitReplayContext):
        raise ValueError("trusted_fit_context_missing")
    envelope = context.envelope
    # Frozen mappings/tuples are converted to ordinary JSON containers only for
    # canonical digest verification.
    def thaw(value):
        if hasattr(value, "items"):
            return {key: thaw(item) for key, item in value.items()}
        if isinstance(value, tuple):
            return [thaw(item) for item in value]
        return value

    data = thaw(envelope)
    if (canonical_envelope_digest(data) != context.digest
            or data.get("envelopeDigest") not in (None, context.digest)
            or context.source_digest != source_digest
            or data.get("sourceDigest") != source_digest
            or context.candidate_digest != canonical_candidate_identity_digest(candidate)
            or data.get("candidateDigest") != context.candidate_digest
            or data.get("candidatePoseDigest") != _safe_pose_digest(candidate)):
        raise ValueError("trusted_fit_context_binding_mismatch")
    names = list(joint_names)
    frames = candidate.get("frames") or []
    clock = data.get("frameClock") or {}
    if (names != data.get("jointNames")
            or clock.get("frameCount") != len(frames)
            or clock.get("fps") != _finite_value(candidate.get("fps"))
            or clock.get("frameTimesSec") != _frame_times(candidate)):
        raise ValueError("trusted_fit_context_clock_or_joint_mismatch")
    fit_mask = np.asarray(fit_contact_pinned, dtype=bool)
    observed_mask = np.asarray(joint_contact_pinned, dtype=bool)
    targets = np.asarray(fit_contact_targets, dtype=float).copy()
    anchors = np.asarray(source_anchor_ids, dtype=object)
    if derived_eligibility is None:
        raise ValueError("trusted_fit_context_eligibility_unavailable")
    eligibility = np.asarray(derived_eligibility)
    shape = (len(frames), len(names))
    if (fit_mask.shape != shape or observed_mask.shape != shape
            or eligibility.shape != shape
            or eligibility.dtype.kind != "b"
            or targets.shape != (*shape, 3) or anchors.shape != shape):
        raise ValueError("trusted_fit_context_rows_shape_mismatch")
    rows = data.get("eligibleEndpointRows")
    if not isinstance(rows, list):
        raise ValueError("trusted_fit_context_rows_unavailable")
    seen = set()
    serialized_targets = targets.copy()
    placed_rows = []
    for row in rows:
        try:
            frame = row["frame"]
            joint = row["joint"]
            anchor = row["sourceAnchorId"]
            xyz = np.asarray(row["xyz"], dtype=float)
        except (KeyError, TypeError, ValueError):
            raise ValueError("trusted_fit_context_row_malformed") from None
        key = (frame, joint)
        if (type(frame) is not int or frame < 0 or frame >= len(frames)
                or joint not in names or key in seen
                or not isinstance(anchor, str) or not anchor
                or not joint.endswith(("_ankle", "_foot"))
                or xyz.shape != (3,) or not np.isfinite(xyz).all()):
            raise ValueError("trusted_fit_context_row_malformed")
        seen.add(key)
        index = names.index(joint)
        # ``fit_mask`` is initialized by the generation fitter. Immutable
        # validation deliberately skips that initializer, so a false entry
        # here is not evidence that the authenticated producer row was
        # ineligible.  The envelope is the independently pinned record of
        # fitContactPinned & ~jointContactPinned at generation; re-derive its
        # source ownership from the current source contact anchor instead.
        # Never let the candidate manufacture eligibility or observed pins.
        if (not eligibility[frame, index] or observed_mask[frame, index]
                or anchors[frame, index] != anchor):
            raise ValueError("trusted_fit_context_row_not_source_owned")
        placed_rows.append((frame, index, xyz))
    # Existing rows are already in fit gauge. Only authenticated serialized
    # envelope rows cross the placement boundary; inverse-transforming the full
    # matrix would shift untouched rows (notably when originAfterRotation != 0).
    if placed_rows:
        from .controlled_motion import _unplace_candidate_reference
        placed = np.zeros_like(targets)
        for frame, index, xyz in placed_rows:
            placed[frame, index] = xyz
        unplaced = _unplace_candidate_reference(placed, candidate)
        for frame, index, _ in placed_rows:
            serialized_targets[frame, index] = unplaced[frame, index]
    return serialized_targets, data.get("floor")


def trusted_fit_floor_payload(payload, floor):
    """Privately materialize the authenticated inferred floor; explicit wins."""
    def thaw(value):
        if isinstance(value, Mapping):
            return {key: thaw(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [thaw(item) for item in value]
        return deepcopy(value)

    if floor is None and payload.get("renderFloorY") is not None:
        return dict(payload)
    if not isinstance(floor, Mapping):
        raise ValueError("trusted_fit_context_floor_unavailable")
    floor = thaw(floor)
    result = dict(payload)
    if floor.get("floorIndependent") is True:
        if floor.get("renderFloorY") is not None or payload.get("renderFloorY") is not None:
            raise ValueError("trusted_fit_context_floor_independence_conflict")
        return result
    if result.get("renderFloorSource") == "explicit_source_floor":
        return result
    if floor.get("renderFloorY") is None:
        return result
    value = floor["renderFloorY"]
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)):
        raise ValueError("trusted_fit_context_floor_invalid")
    provenance = floor.get("renderFloorProvenance")
    if (floor.get("renderFloorSource")
            != "inferred_ground_contact_material_scene_gauge"
            or not isinstance(provenance, dict)
            or provenance.get("authority") != "inferred_scene_placement"
            or provenance.get("observedFloorHeight") is not False):
        raise ValueError("trusted_fit_context_floor_provenance_invalid")
    result["renderFloorY"] = float(value)
    result["renderFloorSource"] = floor["renderFloorSource"]
    result["renderFloorProvenance"] = deepcopy(provenance)
    return result


def canonical_solver_payload_digest(payload):
    """Canonical JSON digest for source/candidate envelope identity bindings."""
    if not isinstance(payload, dict):
        return None
    try:
        return hashlib.sha256(json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return None


_LINEAGE_KEYS = ("controlledMotionFit", "artifactState")


def canonical_candidate_identity_digest(candidate):
    """Digest of the movement artifact independent of its lineage envelope.

    The outer cycle wrapper restamps ``artifactState`` (and drops
    ``controlledMotionFit``) after the fit returns, so an accepted candidate is
    bound by its movement content, matching ``immutable_fit_output_digest``.
    """
    if not isinstance(candidate, dict):
        return None
    return canonical_solver_payload_digest(
        {key: value for key, value in candidate.items() if key not in _LINEAGE_KEYS})


def build_trusted_fit_envelope(
        source_payload, calibrated_payload, candidate, *,
        fit_contact_pinned, joint_contact_pinned, fit_contact_targets,
        source_anchor_ids, floor_report=None, floor_independent=False):
    """Build producer-owned context at the serialized-trial boundary.

    The returned digest is deliberately separate from the envelope. It is an
    invocation-local binding for the rejection callback, not a signature for
    later callers; durable replay still needs an independently trusted pin.
    """
    from .native_foot_geometry import native_foot_geometry_identity

    names = list(calibrated_payload.get("jointNames") or [])
    frames = candidate.get("frames") or []
    fit_mask = np.asarray(fit_contact_pinned, dtype=bool)
    joint_mask = np.asarray(joint_contact_pinned, dtype=bool)
    targets = np.asarray(fit_contact_targets, dtype=float)
    anchors = np.asarray(source_anchor_ids, dtype=object)
    shape = (len(frames), len(names))
    if (fit_mask.shape != shape or joint_mask.shape != shape
            or targets.shape != (*shape, 3) or anchors.shape != shape):
        raise ValueError("serialized fit context dimensions do not match")
    if list(candidate.get("jointNames") or []) != names:
        raise ValueError("serialized fit context joint order changed")
    placement = candidate.get("scenePlacement") or {}
    rotation_vector = np.asarray(placement.get("rotationVector", [0., 0., 0.]), dtype=float)
    origin = np.asarray(placement.get("originAfterRotation", [0., 0., 0.]), dtype=float)
    if (rotation_vector.shape != (3,) or origin.shape != (3,)
            or not np.isfinite(rotation_vector).all()
            or not np.isfinite(origin).all()):
        raise ValueError("serialized scene placement is invalid")
    rotation = Rotation.from_rotvec(rotation_vector)
    serialized_fit_targets = rotation.apply(targets.reshape(-1, 3)).reshape(targets.shape)
    serialized_fit_targets -= origin
    serialized_targets = []
    for frame in frames:
        references = frame.get("supportContactReferenceJoints")
        if not isinstance(references, dict):
            raise ValueError("serialized support references are unavailable")
        serialized_targets.append([references.get(name) for name in names])
    serialized_targets = np.asarray(serialized_targets, dtype=float)
    if not np.array_equal(serialized_targets, serialized_fit_targets):
        raise ValueError("serialized support references differ from selected fit targets")

    derived = fit_mask & ~joint_mask
    eligible = []
    for frame_index, joint_index in zip(*np.nonzero(derived)):
        if not names[joint_index].endswith(("_ankle", "_foot")):
            raise ValueError("derived fit pin is not a foot endpoint")
        anchor = anchors[frame_index, joint_index]
        if not isinstance(anchor, str) or not anchor:
            raise ValueError("derived endpoint has no source-owned anchor")
        eligible.append({
            "frame": int(frame_index),
            "joint": names[joint_index],
            "sourceAnchorId": anchor,
            "xyz": serialized_fit_targets[frame_index, joint_index].tolist(),
        })

    original_digest = canonical_solver_payload_digest(source_payload)
    calibrated_digest = canonical_solver_payload_digest(calibrated_payload)
    candidate_digest = canonical_candidate_identity_digest(candidate)
    if not all((original_digest, calibrated_digest, candidate_digest)):
        raise ValueError("fit envelope identity digest unavailable")
    floor_source = calibrated_payload.get("renderFloorSource")
    floor_y = calibrated_payload.get("renderFloorY")
    provenance = calibrated_payload.get("renderFloorProvenance")
    if floor_independent:
        # Source-proven: no observed ground contact needs a support plane.
        if floor_y is not None or source_payload.get("renderFloorY") is not None:
            raise ValueError("floor-independent fit carries a floor")
        floor = {"renderFloorY": None, "floorIndependent": True}
    elif floor_y is None or (floor_source is None
                             and source_payload.get("renderFloorY") is not None):
        # An unlabeled floor the source itself carries is authenticated by the
        # source digest; replay keeps it instead of an envelope-owned floor.
        floor = None
    elif (isinstance(floor_y, bool) or not isinstance(floor_y, (int, float))
          or not math.isfinite(floor_y)):
        raise ValueError("fit floor is invalid")
    else:
        floor = {
            "renderFloorY": float(floor_y),
            "renderFloorSource": floor_source,
            "renderFloorProvenance": _jsonable(provenance),
            "inferenceReport": _jsonable(floor_report),
        }
        if (floor_source == "inferred_ground_contact_material_scene_gauge"
                and (not isinstance(provenance, dict)
                     or provenance.get("authority") != "inferred_scene_placement"
                     or provenance.get("observedFloorHeight") is not False)):
            raise ValueError("inferred floor provenance is not producer-verifiable")
        if floor_source == "explicit_source_floor" and not isinstance(provenance, dict):
            raise ValueError("explicit floor provenance is unavailable")

    envelope = {
        "schemaVersion": TRUSTED_ENVELOPE_SCHEMA_VERSION,
        "kind": TRUSTED_ENVELOPE_KIND,
        "sourceDigest": original_digest,
        "calibratedSolverInputDigest": calibrated_digest,
        "candidateDigest": candidate_digest,
        "candidatePoseDigest": _safe_pose_digest(candidate),
        "nativeFootGeometryIdentity": native_foot_geometry_identity(calibrated_payload),
        "frameClock": {
            "frameCount": len(frames),
            "fps": _finite_value(candidate.get("fps")),
            "frameTimesSec": _frame_times(candidate),
        },
        "jointNames": names,
        "floor": floor,
        "eligibleEndpointRows": eligible,
    }
    digest = canonical_envelope_digest(envelope)
    if digest is None:
        raise ValueError("fit envelope serialization failed")
    envelope["envelopeDigest"] = digest
    return envelope, digest


def _finite_value(value):
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _numeric_array(value):
    """Return a JSON list copy; non-finite entries become None, never defaults."""
    if value is None:
        return None
    array = np.asarray(value, dtype=float)
    if np.isfinite(array).all():
        return array.tolist()
    finite = np.asarray(array, dtype=object)
    finite[~np.isfinite(array)] = None
    return finite.tolist()


def _jsonable(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.generic):
        return _jsonable(value.item())
    if isinstance(value, np.ndarray):
        if value.dtype.kind == "b":
            return value.astype(bool).tolist()
        if value.dtype.kind in "iuf":
            return _numeric_array(value)
        return [_jsonable(item) for item in value.tolist()]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "tolist"):
        return _jsonable(value.tolist())
    return deepcopy(value)


def _frame_times(candidate):
    times = []
    for frame in candidate.get("frames") or []:
        times.append(_finite_value((frame or {}).get("timeSec")))
    return times


def _safe_pose_digest(candidate):
    try:
        return pose_digest(candidate)
    except Exception:
        return None


def _context_digest(context):
    contents = {
        key: value for key, value in context.items() if key != "contextDigest"
    }
    encoded = json.dumps(
        contents, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_fit_context(
    candidate,
    *,
    fit_contact_pinned,
    fit_contact_targets,
    temporal_reference,
    jerk_limit,
    contact_limit,
    contact_anchor_ids=None,
    model_intent_contact_mask=None,
    native_foot_tracks=None,
    native_foot_geometry=None,
    joint_contact_pinned=None,
    joint_contact_targets=None,
    height_contact_pinned=None,
    height_contact_targets=None,
    height_contact_limit=None,
    height_contract_version=None,
    height_relative_pinned=None,
    height_relative_episode_ids=None,
    height_relative_reference_frames=None,
    height_relative_episodes=None,
    height_contract_evaluation=None,
    origin="actual_fit",
    stage="candidate_validation",
):
    """Return a JSON-safe copy of one candidate's actual fit constraint context.

    Required values that are unavailable are retained as ``None`` and reported
    through ``complete``/``unavailableReasons``. They are never replaced by
    permissive defaults.

    ``joint_contact_pinned``/``joint_contact_targets`` describe the hard
    keyframe-contact gate inputs (the validator's own pin mask and targets).
    They stay distinct from the fitting/repair targets above, which may include
    derived native-fullsole endpoints and therefore are not a hard gate.
    Omitting them means "unavailable"; they are never inferred from the fit
    mask.

    ``height_contact_pinned``/``height_contact_targets`` describe the hard
    height-only gate's own ``(frames, joints)`` mask and scalar vertical
    targets (the production gate compares each pinned joint's Y coordinate).
    ``height_contact_limit`` is that gate's actual production tolerance. They
    stay separate from the XYZ pins, are copied verbatim, and are omitted as
    ``None`` when unavailable rather than being replaced by XYZ pins or zeros.
    """
    if not isinstance(candidate, dict):
        raise TypeError("candidate must be a mapping")
    if origin not in CONTEXT_ORIGINS:
        raise ValueError(f"unsupported context origin: {origin!r}")

    joint_names = list(candidate.get("jointNames") or [])
    frame_times = _frame_times(candidate)
    reasons = []

    def required_array(name, value, shape):
        try:
            converted = _numeric_array(value)
        except (TypeError, ValueError):
            reasons.append(f"{name}_invalid")
            return None
        if converted is None:
            reasons.append(f"{name}_unavailable")
            return None
        try:
            actual = np.asarray(value)
        except (TypeError, ValueError):
            reasons.append(f"{name}_invalid")
            return converted
        if actual.shape != shape:
            reasons.append(f"{name}_shape_mismatch")
            return converted
        return converted

    shape2 = (len(frame_times), len(joint_names))
    shape3 = (len(frame_times), len(joint_names), 3)
    pinned_values = _jsonable(fit_contact_pinned)
    targets_values = required_array("fitContactTargets", fit_contact_targets, shape3)
    temporal_values = required_array(
        "temporalReferenceJoints", temporal_reference, shape3
    )
    try:
        pinned_array = (None if fit_contact_pinned is None
                        else np.asarray(fit_contact_pinned))
    except (TypeError, ValueError):
        pinned_array = None
    if pinned_array is None:
        reasons.append("fitContactPinned_unavailable")
    elif pinned_array.shape != shape2:
        reasons.append("fitContactPinned_shape_mismatch")
    elif pinned_array.dtype.kind != "b":
        reasons.append("fitContactPinned_not_boolean")

    joint_pinned_values = _jsonable(joint_contact_pinned)
    if joint_contact_pinned is not None:
        try:
            joint_pinned_array = np.asarray(joint_contact_pinned)
        except (TypeError, ValueError):
            joint_pinned_array = None
            reasons.append("jointContactPinned_invalid")
        if joint_pinned_array is not None:
            if joint_pinned_array.shape != shape2:
                reasons.append("jointContactPinned_shape_mismatch")
            elif joint_pinned_array.dtype.kind != "b":
                reasons.append("jointContactPinned_not_boolean")
    joint_targets_values = None
    if joint_contact_targets is not None:
        joint_targets_values = required_array(
            "jointContactTargets", joint_contact_targets, shape3
        )

    height_pinned_values = _jsonable(height_contact_pinned)
    if height_contact_pinned is not None:
        try:
            height_pinned_array = np.asarray(height_contact_pinned)
        except (TypeError, ValueError):
            height_pinned_array = None
            reasons.append("heightContactPinned_invalid")
        if height_pinned_array is not None:
            if height_pinned_array.shape != shape2:
                reasons.append("heightContactPinned_shape_mismatch")
            elif height_pinned_array.dtype.kind != "b":
                reasons.append("heightContactPinned_not_boolean")
    height_targets_values = None
    if height_contact_targets is not None:
        height_targets_values = required_array(
            "heightContactTargets", height_contact_targets, shape2
        )
    height_limit_value = None
    if height_contact_limit is not None:
        height_limit_value = _finite_value(height_contact_limit)
        if height_limit_value is None or height_limit_value <= 0.0:
            reasons.append("heightContactLimitMeters_invalid")
    if (height_contact_pinned is None) != (height_contact_targets is None):
        reasons.append("heightContactFields_incomplete")
    if height_contact_pinned is not None and height_limit_value is None:
        reasons.append("heightContactLimitMeters_unavailable")

    height_contract_version_value = None
    if height_contract_version is not None:
        height_contract_version_value = _finite_value(height_contract_version)
        if height_contract_version_value is None or height_contract_version_value < 1:
            reasons.append("heightContractSemanticsVersion_invalid")
        elif int(height_contract_version_value) >= 2:
            if height_relative_pinned is None:
                reasons.append("heightRelativePinned_unavailable")
            else:
                relative_pinned_array = np.asarray(height_relative_pinned)
                if relative_pinned_array.shape != shape2:
                    reasons.append("heightRelativePinned_shape_mismatch")
                elif relative_pinned_array.dtype.kind != "b":
                    reasons.append("heightRelativePinned_not_boolean")
            if height_relative_episode_ids is None:
                reasons.append("heightRelativeEpisodeIds_unavailable")
            else:
                episode_ids_array = np.asarray(height_relative_episode_ids)
                if not _integer_valued_shape(height_relative_episode_ids, shape2):
                    reasons.append("heightRelativeEpisodeIds_not_integer")
            if height_relative_reference_frames is None:
                reasons.append("heightRelativeReferenceFrames_unavailable")
            else:
                reference_array = np.asarray(height_relative_reference_frames)
                if not _integer_valued_shape(height_relative_reference_frames, shape2):
                    reasons.append("heightRelativeReferenceFrames_not_integer")
            if not isinstance(height_relative_episodes, (list, tuple)):
                reasons.append("heightRelativeEpisodes_unavailable")
            if int(height_contract_version_value) >= 3:
                evaluation = height_contract_evaluation
                if not isinstance(evaluation, dict):
                    reasons.append("heightContractEvaluation_unavailable")
                else:
                    required_rule = {
                        "sampling": "production_sample_rig",
                        "keyframeScalar": "episode_mean_of_final_pose_keys",
                        "qualifiedSamples": "quarter_frame_shared_episode_scalar",
                        "projection": "free_common_episode_offset",
                    }
                    for key, expected in required_rule.items():
                        if str(evaluation.get(key)) != expected:
                            reasons.append(f"heightContractEvaluation_{key}_mismatch")

    model_mask_values = _jsonable(model_intent_contact_mask)
    if model_intent_contact_mask is not None:
        mask_array = np.asarray(model_intent_contact_mask)
        if mask_array.shape != shape2:
            reasons.append("modelIntentContactMask_shape_mismatch")
        elif mask_array.dtype.kind != "b":
            reasons.append("modelIntentContactMask_not_boolean")

    anchor_values = _jsonable(contact_anchor_ids)
    if contact_anchor_ids is not None:
        try:
            anchor_shape = np.asarray(contact_anchor_ids, dtype=object).shape
        except (TypeError, ValueError):
            anchor_shape = None
        if anchor_shape != shape2:
            reasons.append("contactAnchorIds_shape_mismatch")

    jerk_value = _finite_value(jerk_limit)
    if jerk_value is None:
        reasons.append("jerkLimit_unavailable")
    elif jerk_value <= 0.0:
        reasons.append("jerkLimit_not_positive")
    contact_value = _finite_value(contact_limit)
    if contact_value is None:
        reasons.append("contactLimitMeters_unavailable")
    elif contact_value <= 0.0:
        reasons.append("contactLimitMeters_not_positive")

    fps_value = _finite_value(candidate.get("fps"))
    if fps_value is None or fps_value <= 0.0:
        reasons.append("fps_unavailable")
        fps_value = fps_value if fps_value is not None else None
    if not frame_times:
        reasons.append("frameCount_unavailable")
    elif any(time is None for time in frame_times):
        reasons.append("frameTimesSec_incomplete")
    if not joint_names:
        reasons.append("jointNames_unavailable")

    context = {
        "schemaVersion": SCHEMA_VERSION,
        "kind": KIND,
        "contextOrigin": origin,
        "stage": str(stage),
        "candidatePoseDigest": _safe_pose_digest(candidate),
        "frameCount": len(frame_times),
        "jointNames": joint_names,
        "fps": fps_value,
        "frameTimesSec": frame_times,
        "fitContactPinned": pinned_values,
        "fitContactTargets": targets_values,
        "jointContactPinned": joint_pinned_values,
        "jointContactTargets": joint_targets_values,
        "heightContactPinned": height_pinned_values,
        "heightContactTargets": height_targets_values,
        "heightContactLimitMeters": height_limit_value,
        "heightContractSemanticsVersion": (
            None if height_contract_version_value is None
            else int(height_contract_version_value)),
        "heightRelativePinned": (
            None if height_contract_version_value is None
            else _jsonable(height_relative_pinned)),
        "heightRelativeEpisodeIds": (
            None if height_contract_version_value is None
            else _jsonable(height_relative_episode_ids)),
        "heightRelativeReferenceFrames": (
            None if height_contract_version_value is None
            else _jsonable(height_relative_reference_frames)),
        "heightRelativeEpisodes": (
            None if height_contract_version_value is None
            else _jsonable(height_relative_episodes)),
        "heightContractEvaluation": _jsonable(height_contract_evaluation),
        "temporalReferenceJoints": temporal_values,
        "jerkLimit": jerk_value,
        "contactLimitMeters": contact_value,
        "contactAnchorIds": anchor_values,
        "modelIntentContactMask": model_mask_values,
        "nativeFootMaterialTracks": _jsonable(native_foot_tracks),
        "nativeFootGeometry": _jsonable(native_foot_geometry),
        "complete": not reasons,
        "unavailableReasons": sorted(set(reasons)),
    }
    if context["candidatePoseDigest"] is None:
        context["complete"] = False
        context["unavailableReasons"] = sorted(
            set(context["unavailableReasons"]) | {"candidatePoseDigest_unavailable"}
        )
    context["contextDigest"] = _context_digest(context)
    return context


def unavailable_fit_context(
    candidate,
    *,
    error=None,
    reason=None,
    stage="candidate_validation",
    origin="actual_fit",
):
    """Return an explicit incomplete context for a candidate that was retained."""
    if origin not in CONTEXT_ORIGINS:
        origin = "actual_fit"
    candidate = candidate if isinstance(candidate, dict) else {}
    joint_names = list(candidate.get("jointNames") or [])
    frame_times = _frame_times(candidate)
    reasons = []
    if reason:
        reasons.append(str(reason))
    if error is not None:
        reasons.append(f"fit_context_error:{type(error).__name__}:{error}")
    if not reasons:
        reasons.append("fit_context_unavailable")
    context = {
        "schemaVersion": SCHEMA_VERSION,
        "kind": KIND,
        "contextOrigin": origin,
        "stage": str(stage),
        "candidatePoseDigest": _safe_pose_digest(candidate),
        "frameCount": len(frame_times),
        "jointNames": joint_names,
        "fps": _finite_value(candidate.get("fps")),
        "frameTimesSec": frame_times,
        "fitContactPinned": None,
        "fitContactTargets": None,
        "jointContactPinned": None,
        "jointContactTargets": None,
        "heightContactPinned": None,
        "heightContactTargets": None,
        "heightContactLimitMeters": None,
        "temporalReferenceJoints": None,
        "jerkLimit": None,
        "contactLimitMeters": None,
        "contactAnchorIds": None,
        "modelIntentContactMask": None,
        "nativeFootMaterialTracks": None,
        "nativeFootGeometry": None,
        "complete": False,
        "available": False,
        "unavailableReasons": reasons,
    }
    if error is not None:
        context["error"] = f"{type(error).__name__}: {error}"
    context["contextDigest"] = _context_digest(context)
    return context


def _shape_matches(value, shape):
    if value is None:
        return False
    try:
        return np.asarray(value, dtype=float).shape == shape
    except (TypeError, ValueError):
        return False


def _finite_shape(value, shape):
    if not _shape_matches(value, shape):
        return False
    try:
        return bool(np.isfinite(np.asarray(value, dtype=float)).all())
    except (TypeError, ValueError):
        return False


def _integer_valued_shape(value, shape):
    if not _shape_matches(value, shape):
        return False
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        return False
    return bool(np.isfinite(array).all() and np.all(array == np.floor(array)))


def validate_fit_context(candidate, context):
    """Validate identity association and shape/finiteness of one context snapshot."""
    if not isinstance(context, dict):
        return {"passed": False, "reasons": ["context_not_a_mapping"]}
    reasons = []
    if context.get("schemaVersion") != SCHEMA_VERSION:
        reasons.append("unsupported_schema_version")
    if context.get("kind") != KIND:
        reasons.append("wrong_context_kind")
    if context.get("contextOrigin") not in CONTEXT_ORIGINS:
        reasons.append("unsupported_context_origin")
    if context.get("complete") is not True:
        reasons.append("context_incomplete")
        reasons.extend(str(item) for item in context.get("unavailableReasons") or [])
    if context.get("available") is False:
        reasons.append("context_unavailable")

    candidate = candidate if isinstance(candidate, dict) else {}
    frames = candidate.get("frames") or []
    joint_names = list(candidate.get("jointNames") or [])
    expected_count = len(frames)
    if context.get("frameCount") != expected_count:
        reasons.append("frame_count_mismatch")
    if list(context.get("jointNames") or []) != joint_names:
        reasons.append("joint_names_mismatch")
    candidate_fps = _finite_value(candidate.get("fps"))
    context_fps = _finite_value(context.get("fps"))
    if candidate_fps is None or context_fps is None:
        if candidate_fps != context_fps:
            reasons.append("fps_mismatch")
    elif not math.isclose(candidate_fps, context_fps, rel_tol=1e-9, abs_tol=1e-12):
        reasons.append("fps_mismatch")

    candidate_times = _frame_times(candidate)
    context_times = context.get("frameTimesSec")
    if not isinstance(context_times, list) or len(context_times) != len(candidate_times):
        reasons.append("frame_clock_mismatch")
    else:
        for expected, actual in zip(candidate_times, context_times):
            if expected is None or actual is None:
                if expected != actual:
                    reasons.append("frame_clock_mismatch")
                    break
            elif not math.isclose(float(expected), float(actual),
                                  rel_tol=1e-9, abs_tol=1e-12):
                reasons.append("frame_clock_mismatch")
                break

    actual_digest = _safe_pose_digest(candidate)
    if actual_digest is None:
        reasons.append("candidate_pose_digest_unavailable")
    elif context.get("candidatePoseDigest") != actual_digest:
        reasons.append("candidate_pose_digest_mismatch")

    stored_digest = context.get("contextDigest")
    try:
        rebuilt_digest = _context_digest(context)
    except (TypeError, ValueError):
        rebuilt_digest = None
    if stored_digest is None or rebuilt_digest != stored_digest:
        reasons.append("context_digest_mismatch")

    shape2 = (expected_count, len(joint_names))
    shape3 = (expected_count, len(joint_names), 3)
    pinned = context.get("fitContactPinned")
    if not _shape_matches(pinned, shape2):
        reasons.append("fit_contact_pinned_shape_mismatch")
    else:
        pinned_array = np.asarray(pinned)
        if pinned_array.dtype.kind != "b":
            reasons.append("fit_contact_pinned_not_boolean")
    if not _finite_shape(context.get("fitContactTargets"), shape3):
        reasons.append("fit_contact_targets_invalid")
    joint_pinned = context.get("jointContactPinned")
    if joint_pinned is not None:
        if not _shape_matches(joint_pinned, shape2):
            reasons.append("joint_contact_pinned_shape_mismatch")
        elif np.asarray(joint_pinned).dtype.kind != "b":
            reasons.append("joint_contact_pinned_not_boolean")
    joint_targets = context.get("jointContactTargets")
    if joint_targets is not None and not _finite_shape(joint_targets, shape3):
        reasons.append("joint_contact_targets_invalid")

    height_pinned = context.get("heightContactPinned")
    height_targets = context.get("heightContactTargets")
    height_limit = context.get("heightContactLimitMeters")
    if (height_pinned is not None or height_targets is not None
            or height_limit is not None):
        if height_pinned is None or height_targets is None:
            reasons.append("height_contact_fields_incomplete")
        if height_pinned is not None:
            if not _shape_matches(height_pinned, shape2):
                reasons.append("height_contact_pinned_shape_mismatch")
            elif np.asarray(height_pinned).dtype.kind != "b":
                reasons.append("height_contact_pinned_not_boolean")
        if height_targets is not None and not _finite_shape(height_targets, shape2):
            reasons.append("height_contact_targets_invalid")
        limit = _finite_value(height_limit)
        if limit is None or limit <= 0.0:
            reasons.append("height_contact_limit_invalid")

    height_version = _finite_value(context.get("heightContractSemanticsVersion"))
    if height_version is not None and int(height_version) >= 2:
        relative_pinned = context.get("heightRelativePinned")
        if not _shape_matches(relative_pinned, shape2):
            reasons.append("height_relative_pinned_shape_mismatch")
        elif np.asarray(relative_pinned).dtype.kind != "b":
            reasons.append("height_relative_pinned_not_boolean")
        for key in ("heightRelativeEpisodeIds", "heightRelativeReferenceFrames"):
            if not _integer_valued_shape(context.get(key), shape2):
                reasons.append(f"{key}_not_integer")
        if not isinstance(context.get("heightRelativeEpisodes"), (list, tuple)):
            reasons.append("height_relative_episodes_unavailable")
        if int(height_version) >= 3:
            evaluation = context.get("heightContractEvaluation")
            if not isinstance(evaluation, dict):
                reasons.append("height_contract_evaluation_unavailable")
            else:
                required_rule = {
                    "sampling": "production_sample_rig",
                    "keyframeScalar": "episode_mean_of_final_pose_keys",
                    "qualifiedSamples": "quarter_frame_shared_episode_scalar",
                    "projection": "free_common_episode_offset",
                }
                for key, expected in required_rule.items():
                    if str(evaluation.get(key)) != expected:
                        reasons.append(f"height_contract_evaluation_{key}_mismatch")

    if not _finite_shape(context.get("temporalReferenceJoints"), shape3):
        reasons.append("temporal_reference_invalid")

    jerk = _finite_value(context.get("jerkLimit"))
    if jerk is None or jerk <= 0.0:
        reasons.append("jerk_limit_invalid")
    contact = _finite_value(context.get("contactLimitMeters"))
    if contact is None or contact <= 0.0:
        reasons.append("contact_limit_invalid")

    anchor_ids = context.get("contactAnchorIds")
    if anchor_ids is not None:
        try:
            if np.asarray(anchor_ids, dtype=object).shape != shape2:
                reasons.append("contact_anchor_ids_shape_mismatch")
        except (TypeError, ValueError):
            reasons.append("contact_anchor_ids_invalid")
    model_mask = context.get("modelIntentContactMask")
    if model_mask is not None:
        if not _shape_matches(model_mask, shape2):
            reasons.append("model_intent_contact_mask_shape_mismatch")
        elif np.asarray(model_mask).dtype.kind != "b":
            reasons.append("model_intent_contact_mask_not_boolean")

    unique = sorted(set(reasons))
    return {
        "passed": not unique,
        "reasons": unique,
        "heightContractSemantics": (
            "ankle_episode_relative_final_pose_v3"
            if height_version is not None and int(height_version) >= 3
            else ("ankle_episode_relative_v2"
                  if height_version is not None and int(height_version) >= 2
                  else "legacy_absolute")),
    }
