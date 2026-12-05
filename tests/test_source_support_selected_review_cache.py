"""Replay selected independent M6 review through producer and cache reload."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from exercise_motion_pkg.bake_and_rank import (
    body_support_contract_evidence_status,
    load_pre_reconstruction_exact_source_phase_metrics,
    load_verified_source_pose_reference,
)
from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock
from exercise_motion_pkg.source_support_stage import (
    SELECTED_NEGATIVE_SUPPORT_REVIEW_FILENAME,
    observe_source_support_stage,
    write_json_atomic,
)


def test_selected_exact_m6_review_survives_normal_cache_reload(tmp_path):
    scratch = Path(__file__).resolve().parents[1] / ".scratch"
    root = scratch / "calf-exact-handoff"
    retained = root / "m6-clock-corrected"
    video = retained / "input/selected_segment.mp4"
    contract_path = (scratch / "movement-sol-worklist/strategy-audit/worker-production-calf"
                     / "fit-78c8f1-e2a2b30905fd-280e3f.json")
    if not video.is_file() or not contract_path.is_file():
        pytest.skip("Retained M6 source and contract are local artifacts")

    def load(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    pose = load_verified_source_pose_reference(
        retained / "segment_detection/exact_source_pose_reference.json", video)
    assert pose
    clock = load_verified_source_frame_clock(
        video.with_suffix(".source_frame_clock.json"), expected_video_path=video)
    assert [row["sourceFrameIndex"] for row in clock["frames"]] == list(range(359, 408))
    contract = load(contract_path)["exerciseMotionContract"]
    configured = load(root / "m6-current-production-support.json")["sourceSupport"]
    metrics = {
        "sourceVideoSha256": configured["sourceVideoSha256"],
        "sourceFootSupportEvidence": configured,
    }
    # Independently documented negative observations (M6-FLOOR-REVIEW.md and
    # v2333 replay). Keep fixed identities; never relabel unknown contact.
    review = {
        "schemaVersion": 1,
        "videoSha256": "fdf8e17b899473a551e73d71619f87d9708161bf0cb9f1ff0b7c1becd2ee872a",
        "clockSha256": "5d5cfa21db2a73c0fbd1387765c566a5cd3ca482bf2ad355bf03632a2822e214",
        "feet": {side: [
            {"outputFrameIndex": i, "sourceFrameIndex": 359 + i,
             "surface": "same_floor_no_local_riser",
             "heel": "clear" if 6 <= i <= 25 else "unresolved"}
            for i in range(49)
        ] for side in ("left", "right")},
    }
    segment = tmp_path / "segment_detection"
    segment.mkdir()
    validation = segment / "exact_source_phase_validation.json"
    selection = segment / "segment_selection.json"
    selected_review = segment / SELECTED_NEGATIVE_SUPPORT_REVIEW_FILENAME
    write_json_atomic(validation, {"metrics": metrics})
    write_json_atomic(selection, {
        "exactSourcePhaseValidation": {**metrics, "validationPolicyVersion": 1},
    })

    def run(*, persist=True):
        loaded = load_pre_reconstruction_exact_source_phase_metrics(tmp_path)
        return observe_source_support_stage(
            tmp_path, video, contract=contract, caption_images=None, source_pose=pose,
            source_pose_reference=pose,
            source_foot_support_evidence=loaded["sourceFootSupportEvidence"],
            contract_status_fn=body_support_contract_evidence_status, persist_evidence=persist,
        )

    assert not run(persist=False)["readiness"]["passed"]
    for mutation in (
        lambda value: value.update(videoSha256="0" * 64),
        lambda value: value.update(clockSha256="0" * 64),
        lambda value: value["feet"].pop("right"),
        lambda value: value["feet"]["right"][0].update(sourceFrameIndex=360),
    ):
        invalid = deepcopy(review)
        mutation(invalid)
        write_json_atomic(selected_review, invalid)
        result = run()
        assert result["readiness"]["rejectionReasons"] == ["native_floor_review_unverified"]
        assert not result["persisted"]

    write_json_atomic(selected_review, review)
    result = run()
    assert result["persisted"]
    assert result["readiness"]["rejectionReasons"] == ["native_floor_review_contradicts_support"]
    assert load(validation)["metrics"]["sourceFootSupportEvidence"]["reviewedNegativeSupport"] == review
    assert load(selection)["exactSourcePhaseValidation"]["sourceFootSupportEvidence"][
        "reviewedNegativeSupport"] == review

    stale = deepcopy(review)
    stale["feet"]["right"][12]["heel"] = "unresolved"
    write_json_atomic(selected_review, stale)
    assert run()["readiness"]["rejectionReasons"] == ["native_floor_review_unverified"]

    selected_review.unlink()
    reloaded = run()
    assert reloaded["evidence"]["reviewedNegativeSupport"] == review
    assert not reloaded["persisted"]
    assert reloaded["readiness"] == result["readiness"]
