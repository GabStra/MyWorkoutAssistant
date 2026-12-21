"""Timeline admission must consume the latest derivation in every write mode."""
import hashlib

import pytest

from exercise_motion_pkg import body_support_observation as bso
from exercise_motion_pkg import foot_contact_observation as fco
from exercise_motion_pkg import source_support_stage as stage
from exercise_motion_pkg import support_evidence
from exercise_motion_pkg.infrastructure import verified_frame_clock as source_frame_clock
from exercise_motion_pkg.source_support_tracking import FOOT_MATERIAL_POLICY_VERSION


@pytest.mark.parametrize(
    "receipt_problem, expected_reason",
    [
        (None, "native_floor_review_contradicts_support"),
        ("clock", "native_floor_review_unverified"),
        ("missing_rows", "native_floor_review_unverified"),
    ],
)
def test_native_floor_review_vetoes_retained_source_claims(
    tmp_path, monkeypatch, receipt_problem, expected_reason,
):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"selected source")
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    clock_path = source_frame_clock.source_frame_clock_path_for_video(video)
    clock_path.write_bytes(b"verified clock fixture")
    monkeypatch.setattr(
        source_frame_clock, "load_verified_source_frame_clock",
        lambda path, *, expected_video_path: {
            "outputVideoSha256": digest, "frames": [{"sourceFrameIndex": 11}],
        },
    )
    evidence = {
        "sourceVideoSha256": digest,
        "stationarySoleIntervalReview": {"feet": {"right": {"frameObservations": [{
            "outputFrameIndex": 0, "sourceFrameIndex": 11,
            "contactState": "full_sole_stationary_raised_surface",
        }]}}},
        "reviewedNegativeSupport": {
            "schemaVersion": 1,
            "videoSha256": digest,
            "clockSha256": ("0" * 64 if receipt_problem == "clock"
                            else hashlib.sha256(clock_path.read_bytes()).hexdigest()),
            "feet": {"right": [] if receipt_problem == "missing_rows" else [{
                "outputFrameIndex": 0, "sourceFrameIndex": 11,
                "heel": "clear", "surface": "same_floor_no_local_riser",
            }]},
        },
    }

    result = support_evidence.pre_reconstruction_source_support_readiness(
        evidence, source_video_path=video, ground_contact_mode="continuous",
    )

    assert not result["passed"]
    assert result["rejectionReasons"] == [expected_reason]


@pytest.mark.parametrize("persist,save_succeeds", [(False, True), (True, True), (True, False)])
@pytest.mark.parametrize("identity", ["matching", "different", "missing"])
def test_timeline_reclassification_refreshes_readiness(
    tmp_path, monkeypatch, persist, save_succeeds, identity,
):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"selected source")
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    timeline = {
        "schemaVersion": 1,
        "policyVersion": bso.CONTACT_TIMELINE_POLICY_VERSION,
        "source": "exact_source_visual_contact_timeline",
        "sourceVideoSha256": digest if identity == "matching" else "other",
        "sourceClock": "video_frame_zero_seconds",
        "status": "observed",
        "samples": [{
            "sampleId": "contact-right-pose-0", "sourceTimeSec": 0.0,
            "side": "right", "contactState": "forefoot", "surface": "ground",
            "visible": True, "sourceTrackStationary": True,
            "sourceFps": 30.0, "sourceFrameIndex": 0, "sourcePoseFrameIndex": 0,
        }],
    }
    if identity == "missing":
        timeline.pop("sourceVideoSha256")
    monkeypatch.setattr(bso, "source_support_observation_needed", lambda *a, **k: False)
    monkeypatch.setattr(bso, "observe_body_support", lambda *a, **k: {})
    monkeypatch.setattr(bso, "materialize_knee_support", lambda *a, **k: None)
    monkeypatch.setattr(bso, "_contact_timeline_candidates", lambda *a, **k: [1])
    monkeypatch.setattr(bso, "observe_foot_contact_timeline", lambda *a, **k: timeline)
    monkeypatch.setattr(bso, "observe_stationary_sole_intervals", lambda *a, **k: None)
    monkeypatch.setattr(bso, "source_sole_review_side_eligibility", lambda *a, **k: None)
    monkeypatch.setattr(fco, "observe_foot_landmarks", lambda *a, **k: {})
    classified = []

    def classify(evidence, *args, **kwargs):
        classified.append(True)
        return {**evidence, "contacts": [{"jointName": "right_foot"}]}

    monkeypatch.setattr(fco, "add_observed_foot_contacts", classify)
    evaluated = []

    def readiness(evidence, **kwargs):
        passed = bool(evidence.get("contacts"))
        evaluated.append(passed)
        return {"passed": passed, "status": "ready" if passed else "incomplete",
                "rejectionReasons": [] if passed else ["stationary_contact_evidence_unavailable"]}

    monkeypatch.setattr(support_evidence, "pre_reconstruction_source_support_readiness", readiness)
    writes = []

    def save(*args):
        writes.append(True)
        return save_succeeds

    result = stage.observe_source_support_stage(
        tmp_path, video, contract={}, caption_images=None,
        source_pose={"frames": [{"sourceTimeSec": 0.0}]},
        source_pose_reference=None,
        source_foot_support_evidence={
            "sourceVideoSha256": digest, "contacts": [],
            "footPatchEvidence": {
                "policyVersion": fco.POLICY_VERSION,
                "materialStationarityPolicyVersion": FOOT_MATERIAL_POLICY_VERSION,
            },
        },
        contract_status_fn=lambda *a, **k: {"status": "not_required", "failures": []},
        persist_evidence=persist, persist_fn=save, write_repair_marker=False,
    )
    expected = identity == "matching"
    assert evaluated[0] is False
    assert evaluated[-1] is expected
    assert bool(classified) is expected
    assert result["readiness"]["passed"] is (expected and (not persist or save_succeeds))
    assert result["persisted"] is (persist and save_succeeds)
    assert bool(writes) is persist
    if persist and not save_succeeds:
        assert "source_support_evidence_persistence_unavailable" in result["readiness"]["rejectionReasons"]
