import copy
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from nonfoot_support_fixture import build_nonfoot_support_fixture, FPS
from exercise_motion_pkg.body_surface_source_review import (
    build_source_surface_review, bind_source_surface_review,
    source_surface_stage_evidence,
)
from exercise_motion_pkg.source_frame_clock import (
    build_source_frame_clock, write_source_frame_clock, source_frame_clock_path_for_video,
)
from exercise_motion_pkg.source_support_stage import _generic_body_surface_review_records


@pytest.mark.parametrize("observed_count", [1, 4])
def test_source_first_review_replays_only_observed_exposures(tmp_path, observed_count):
    video, pose_path, pose, _ = build_nonfoot_support_fixture(tmp_path, frame_count=4)
    clock_path = source_frame_clock_path_for_video(video)
    write_source_frame_clock(build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0, output_fps=FPS), output_path=clock_path)
    review = build_source_surface_review(
        video, clock_path, body_region={"name": "shoulder", "side": "left"},
        surface_id="bench", review_identity={"reviewer": "test_only"},
        limitations=["synthetic fixture; not a real contact observation"],
        samples=[{"sourceFrameIndex": index, "contactState": "direct_contact",
                  "confidence": "moderate", "basis": "synthetic test judgment", "phase": "test",
                  "visibleSurfacePolygonPixels": [[2, 2], [12, 2], [12, 8], [2, 8]],
                  "uncertaintyPixels": 2} for index in range(observed_count)])
    record = _generic_body_surface_review_records(
        {"required": [{"region": "shoulder", "side": "left", "surface": "bench"}]},
        video, pose)[0]["record"]
    result = bind_source_surface_review(
        review, record, video, pose, receipt_directory=tmp_path / "reviews",
        source_pose_reference_path=pose_path,
        source_pose_reference_sha256=hashlib.sha256(pose_path.read_bytes()).hexdigest())
    rows = result["record"]["sourceEvidence"]["observations"]
    assert [row["contactState"] for row in rows] == (
        ["direct_contact"] * observed_count + ["unknown"] * (4 - observed_count))
    assert result["record"]["surfaceEstimate"] is None
    assert review["geometryApproval"] is False
    envelope = source_surface_stage_evidence([result], video, pose)
    assert envelope["bodySurfaceContactEvidence"]["status"] == (
        "observed" if observed_count == 4 else "insufficient_evidence")
    assert envelope["bodySurfaceContactEvidence"]["reviews"][0]["contactId"] == record["contactId"]
    assert envelope["bodySurfaceContactEvidence"]["geometryApproval"] is False
    from exercise_motion_pkg.support_geometry import pre_reconstruction_source_support_readiness

    requirement = {"disposition": "required", "region": "shoulder",
                   "side": "left", "surface": "bench"}
    envelope["bodySurfaceContactEvidence"]["reviews"][0]["requirement"] = requirement
    readiness = pre_reconstruction_source_support_readiness(
        envelope, source_pose=pose, source_video_path=video)
    assert readiness["passed"] is (observed_count == 4)
    if observed_count == 4:
        incomplete_envelope = {
            "bodySurfaceContactEvidence": {
                "reviews": [{**result, "requirement": requirement}],
            },
        }
        original = pre_reconstruction_source_support_readiness(
            incomplete_envelope, source_pose=pose, source_video_path=video)
        assert original["rejectionReasons"] == [
            "body_surface_contact_source_evidence_unavailable"]
    changed = copy.deepcopy(review)
    changed["samples"][0]["imageSha256"] = "0" * 64
    with pytest.raises(ValueError, match="image bytes changed"):
        bind_source_surface_review(changed, record, video, pose,
                                   receipt_directory=tmp_path / "bad")
    changed = copy.deepcopy(review)
    changed["samples"][0]["sourceTimeSec"] = 0.1
    with pytest.raises(ValueError, match="time differs"):
        bind_source_surface_review(changed, record, video, pose,
                                   receipt_directory=tmp_path / "bad-clock")
