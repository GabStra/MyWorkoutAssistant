import json
from pathlib import Path

import pytest

from exercise_motion_pkg.fit_context import (
    prepare_inferred_stationary_ankle_authority,
)


ARTIFACT = Path(
    "build/exercise_motion/lateral-lunge-source-screen/nonmirror-followup/"
    "v3015-nicole-full-cut-fit/dumbbell-lateral-lunge-dumbbell-pair-001-vimeo-435243545/"
    "rejected-fit-0e7dda-cd12202d4781-71f098.json"
)


def _payload():
    return json.loads(ARTIFACT.read_text(encoding="utf-8"))["candidatePayload"]


def test_retained_lunge_binds_canonical_pose_clock_and_sparse_sample_ordinals():
    payload = _payload()
    authority = prepare_inferred_stationary_ankle_authority(
        payload, artifact_path=ARTIFACT)
    assert authority.joint_name == "right_ankle"
    assert authority.fit_frames == tuple(range(28, 61))
    assert authority.source_pose_samples == tuple(range(7, 16))
    assert authority.provenance == "inferred_source_pose_stationary_ankle"


def test_live_fit_source_uses_pinned_input_and_verified_receipts():
    from exercise_motion_pkg.fit_context import canonical_solver_payload_digest

    source = json.loads(ARTIFACT.read_text(encoding="utf-8"))["solverInputPayload"]
    digest = canonical_solver_payload_digest(source)
    authority = prepare_inferred_stationary_ankle_authority(
        source, expected_source_digest=digest, joint_name="right_ankle", fit_frame_bounds=(28, 60))
    assert authority.fit_frames == tuple(range(28, 61))
    assert authority.candidate_digest == digest
    with pytest.raises(ValueError, match="source_input_digest_mismatch"):
        prepare_inferred_stationary_ankle_authority(source, expected_source_digest="0" * 64)


def test_split_unresolved_patch_recovers_left_ankle_only_when_no_observed_stance_calibration():
    import copy
    from exercise_motion_pkg.fit_context import canonical_solver_payload_digest

    source = json.loads(ARTIFACT.read_text(encoding="utf-8"))["solverInputPayload"]
    digest = canonical_solver_payload_digest(source)
    with pytest.raises(ValueError, match="stationary_episode_ambiguous"):
        prepare_inferred_stationary_ankle_authority(
            source, expected_source_digest=digest, joint_name="left_ankle",
            fit_frame_bounds=(0, 76), allow_split_unresolved_patch=False)

    left_auth = prepare_inferred_stationary_ankle_authority(
        source, expected_source_digest=digest, joint_name="left_ankle",
        fit_frame_bounds=(0, 76), allow_split_unresolved_patch=True)
    assert left_auth.joint_name == "left_ankle"
    assert left_auth.fit_frames == tuple(range(0, 77))
    assert left_auth.provenance == "inferred_source_pose_stationary_ankle_split_unresolved_patch"

    bad = copy.deepcopy(source)
    bad["selectedPreviewSettings"]["sourceFootSupportEvidence"]["footPatchEvidence"]["feet"]["left"]["reason"] = "independent_foot_identity_unverified"
    with pytest.raises(ValueError, match="selection_support_evidence_mismatch|stationary_episode_ambiguous"):
        prepare_inferred_stationary_ankle_authority(
            bad, expected_source_digest=canonical_solver_payload_digest(bad),
            joint_name="left_ankle", fit_frame_bounds=(0, 76), allow_split_unresolved_patch=True)


def test_retained_inferred_episode_is_not_contact_feasible_by_omission():
    import numpy as np
    from exercise_motion_pkg.controlled_motion import (
        contact_iterate_is_feasible, contact_iterate_objective_errors,
    )

    candidate = _payload()
    authority = prepare_inferred_stationary_ankle_authority(
        candidate, artifact_path=ARTIFACT)
    names = candidate['jointNames']
    joint = names.index(authority.joint_name)
    keyframes = np.asarray([[frame['joints'][name] for name in names]
                            for frame in candidate['frames']], dtype=float)
    mask = np.zeros(keyframes.shape[:2], dtype=bool)
    mask[list(authority.fit_frames), joint] = True
    targets = keyframes.copy()
    targets[mask] = np.mean(keyframes[mask], axis=0)
    samples = np.zeros((0, len(names), 3))
    sample_mask = np.zeros((0, len(names)), dtype=bool)
    errors = contact_iterate_objective_errors(
        keyframes, targets, mask, samples, samples, sample_mask)
    assert errors[0] > .02
    assert not contact_iterate_is_feasible(*errors, 0.)


@pytest.mark.parametrize("mutate,reason", [
    (lambda p: p["sourcePoseCameraReference"]["sourceTimelineMapping"].update(
        selectedFrameClockReceiptSha256="0" * 64), "clock_receipt_digest_mismatch"),
    (lambda p: p["sourcePoseCameraReference"]["sourceTimelineMapping"].update(
        selectionReceiptSha256="0" * 64), "selection_receipt_digest_mismatch"),
    (lambda p: p["sourcePoseReference"]["frames"][7].update(sourceTimeSec=12.5),
     "pose_payload_mismatch"),
    (lambda p: p["selectedPreviewSettings"]["sourceFootSupportEvidence"][
        "footPatchEvidence"]["feet"]["right"]["states"].__setitem__(28, "airborne"),
     "selection_support_evidence_mismatch"),
])
def test_inferred_authority_rechecks_receipts_not_only_wrapper_identity(tmp_path, mutate, reason):
    wrapper = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    candidate = wrapper["candidatePayload"]
    mutate(candidate)
    artifact = tmp_path / "modified-wrapper.json"
    artifact.write_text(json.dumps(wrapper), encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        prepare_inferred_stationary_ankle_authority(candidate, artifact_path=artifact)


@pytest.mark.parametrize("mutate", [
    lambda p: p["preReconstructionSourceIntervalAuthority"].update(
        selectedSegmentSha256="0" * 64),
    lambda p: p["sourcePoseReference"]["frames"][7].update(sourceTimeSec=12.5),
    lambda p: p["selectedPreviewSettings"]["sourceFootSupportEvidence"]["contacts"][0]
        .update(endFrame=59),
    lambda p: p["selectedPreviewSettings"]["sourceFootSupportEvidence"][
        "footPatchEvidence"]["feet"]["right"]["states"].__setitem__(28, "airborne"),
])
def test_inferred_authority_rejects_receipt_or_interval_conflicts(mutate):
    payload = _payload()
    mutate(payload)
    with pytest.raises(ValueError):
        prepare_inferred_stationary_ankle_authority(payload, artifact_path=ARTIFACT)


def test_inferred_authority_rejects_different_source_clock_mapping():
    payload = _payload()
    payload["frames"][28]["sourceFrameIndex"] += 1
    with pytest.raises(ValueError, match="candidate_mismatch"):
        prepare_inferred_stationary_ankle_authority(payload, artifact_path=ARTIFACT)
