"""Receipt/gate regressions; real model image adjudication is a separate host check."""
from contextlib import nullcontext
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import person_identity_review as review
from exercise_motion_pkg import pose_prefilter as pose


HUMAN = {"identity": "human", "uncertain": False, "allTargetsReviewed": True}
DUMMY = {
    "identity": "manufactured_dummy", "uncertain": False, "allTargetsReviewed": True,
    "manufacturedBodyVisible": True, "nonhumanConstructionVisible": True,
    "evidence": "Molded torso mounted on a stand.",
}
UNKNOWN = {"identity": "unknown", "uncertain": True, "allTargetsReviewed": True}


@pytest.fixture
def production_entry(tmp_path, monkeypatch):
    """Run the real entry/scorer, replacing only GPU detection and model review."""
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    video = tmp_path / "source.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 8, (640, 360))
    for _ in range(8):
        writer.write(np.zeros((360, 640, 3), dtype=np.uint8))
    writer.release()
    model = tmp_path / "weights.pt"
    model.write_bytes(b"test-detector")
    # Recorded first-frame QRTK detector boxes, not invented detector thresholds.
    detections = [
        pose.PoseDetection({}, (186.1514, 19.4837, 424.9117, 349.3561), .895814),
        pose.PoseDetection({}, (406.2175, 130.4301, 458.7647, 272.5205), .703265),
    ]
    monkeypatch.setenv(review.REVIEW_DIRECTORY_ENV, str(tmp_path / "review"))
    monkeypatch.setattr(pose, "resolve_pose_model_path", lambda _: str(model))
    monkeypatch.setattr(pose, "gpu_stage_lock", lambda **_: nullcontext(0.0))
    monkeypatch.setattr(pose, "exclusive_gpu_device", lambda: None)
    monkeypatch.setattr(pose, "resolve_yolo_device", lambda _: "test-double")
    monkeypatch.setattr(pose, "load_thread_local_yolo_pose_model", lambda _: object())
    monkeypatch.setattr(pose, "pose_samples_from_yolo_batch", lambda _, **kw: [
        pose.PoseSample(i / 8, list(detections)) for i in kw["frame_indices"]
    ])

    def run():
        return pose.run_yolo_pose_prefilter(
            video_path=video, settings=pose.PosePrefilterSettings(
                sample_fps=8, max_seconds=1, window_seconds=1, scan_strategy="full"))
    return run, video, detections


@pytest.mark.parametrize("decision,excluded", [(DUMMY, True), (HUMAN, False), (UNKNOWN, False),
    ({**DUMMY, "uncertain": True}, False),
    ({**DUMMY, "nonhumanConstructionVisible": False}, False)])
def test_actual_entry_keeps_human_unknown_and_requires_positive_dummy_evidence(
        production_entry, decision, excluded):
    run, _, _ = production_entry
    before = run()
    assert "multiple_people" in before.payload["blockingIssues"]
    manifest_path = Path(before.payload["personIdentityReview"]["manifest"])
    calls = []

    def caption(**kwargs):
        calls.append(kwargs)
        return json.dumps(HUMAN if len(calls) == 1 else decision)

    review.review_manifest(manifest_path, caption_images=caption, runtime_model="test-double")
    after = run()
    audit = after.payload["personIdentityReview"]
    assert bool(audit["excludedDetectionCount"]) == excluded
    assert ("multiple_people" in after.payload["blockingIssues"]) != excluded
    assert all(len(s["detections"]) == 2 for s in audit["rawSamples"])
    assert all(c["frame_paths"] for c in calls)
    # No motion/contact/phase acceptance is implied by fixing person count.
    assert after.passed is False


def test_unknown_real_person_control_prevents_all_exemptions(production_entry):
    run, _, _ = production_entry
    path = Path(run().payload["personIdentityReview"]["manifest"])
    receipt = review.review_manifest(path, caption_images=lambda **_: json.dumps(UNKNOWN),
                                     runtime_model="test-double")
    assert receipt["batches"] == []
    assert "multiple_people" in run().payload["blockingIssues"]


def test_changed_detection_cannot_reuse_receipt(production_entry):
    run, _, detections = production_entry
    before = run()
    path = Path(before.payload["personIdentityReview"]["manifest"])
    calls = []

    def caption(**_):
        calls.append(1)
        return json.dumps(HUMAN if len(calls) == 1 else DUMMY)

    review.review_manifest(path, caption_images=caption, runtime_model="test-double")
    detections[1] = pose.PoseDetection({}, (380, 100, 450, 300), .7)
    after = run()
    assert after.payload["personIdentityReview"]["bindingSha256"] != before.payload[
        "personIdentityReview"]["bindingSha256"]
    assert "multiple_people" in after.payload["blockingIssues"]


def test_changed_image_is_not_reviewed(production_entry):
    run, _, _ = production_entry
    path = Path(run().payload["personIdentityReview"]["manifest"])
    manifest = json.loads(path.read_text())
    (path.parent / manifest["humanControl"]["image"]).write_bytes(b"modified")
    with pytest.raises(ValueError, match="image changed"):
        review.review_manifest(path, caption_images=lambda **_: pytest.fail("must not call model"),
                               runtime_model="test-double")


def test_capture_retains_competing_boxes_before_exact_caller_rejects(
        production_entry, tmp_path, monkeypatch):
    from exercise_motion_pkg import bake_and_rank as bake

    _, video, detections = production_entry
    monkeypatch.delenv(review.REVIEW_DIRECTORY_ENV)
    monkeypatch.setenv(review.CAPTURE_DIRECTORY_ENV, str(tmp_path / "capture"))
    from exercise_motion_pkg.source_validation import person_identity
    monkeypatch.setattr(person_identity, "render_target", lambda *args: pytest.fail("capture is not review"))
    phase_path = tmp_path / "exact_source_phase_validation.json"
    with pytest.raises(bake.SourceCandidateRejected, match="multiple people"):
        bake.validate_exact_pre_reconstruction_source_video(
            source_video_path=video, exercise_name="Test movement",
            exercise_motion_contract=None, cache_path=phase_path)

    [receipt_path] = (tmp_path / "capture").glob("*/raw-detections.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    binding = receipt["binding"]
    assert binding["sourceSha256"] == review.digest_file(video)
    assert receipt["bindingSha256"] == review.digest_json(binding) == receipt_path.parent.name
    assert len(binding["samples"]) == 8
    assert all([d["bbox"] for d in sample["detections"]] == [list(d.bbox) for d in detections]
               for sample in binding["samples"])
    assert not phase_path.exists()
