import copy

from exercise_motion_pkg import body_support_observation as bso
from exercise_motion_pkg import foot_contact_observation as fco

DIGEST = "a" * 64
OTHER = "b" * 64
POSE = {"sourceVideoSha256": DIGEST, "frames": [{"t": 0.0}, {"t": 0.1}], "imageWidth": 4, "imageHeight": 3}
LANDMARKS = {"sourceVideoSha256": DIGEST, "modelSha256": "m" * 64, "observationCacheVersion": 3,
             "policyVersion": fco.POLICY_VERSION, "frames": [{"left_ankle": [0.1, 0.2]}] * 5}


def _observation(digest=DIGEST):
    return {"sourceVideoSha256": digest, "answer": "stub"}


def _review(digest=DIGEST, decision="stationary_full_sole_ground"):
    return {"sourceVideoSha256": digest, "feet": {"left": {"decisions": [decision]}}}


def _evidence(**extra):
    return {"sourceVideoSha256": DIGEST,
            "contacts": [{"jointName": "left_ankle", "contactMotion": "stationary"}], **extra}


def _stub_validators(monkeypatch):
    monkeypatch.setattr(bso, "validated_body_support_answer",
                        lambda body: {"leftFoot": "stationary_full_sole"} if isinstance(body, dict) else None)
    monkeypatch.setattr(bso, "validated_body_support_contact_timeline",
                        lambda body, expected_video_sha256=None: [] if isinstance(body, dict) else None)


def _classified(monkeypatch, evidence, landmarks=LANDMARKS, alignment=None):
    monkeypatch.setattr(fco, "classify_foot_contacts", lambda *a, **k: {"available": False, "contacts": [], "feet": {}})
    return fco.add_observed_foot_contacts(evidence, landmarks, POSE, depth_alignment=alignment)


def _freshness(evidence, landmarks=LANDMARKS, alignment=None):
    return fco.foot_patch_freshness(evidence, landmarks, alignment, POSE)


def test_patch_is_stamped_and_idempotent(monkeypatch):
    _stub_validators(monkeypatch)
    out = _classified(monkeypatch, _evidence())
    assert out["footPatchEvidence"]["classificationInputsIdentity"]
    assert _freshness(out) == "current"
    again = _classified(monkeypatch, copy.deepcopy(out))
    assert (again["footPatchEvidence"]["classificationInputsIdentity"]
            == out["footPatchEvidence"]["classificationInputsIdentity"])


def test_versioned_patch_goes_stale_when_a_validated_observation_arrives(monkeypatch):
    _stub_validators(monkeypatch)
    out = _classified(monkeypatch, _evidence())
    out["bodySupportObservation"] = _observation()
    assert _freshness(out) == "stale"


def test_changed_dense_sole_review_invalidates_the_classification(monkeypatch):
    _stub_validators(monkeypatch)
    out = _classified(monkeypatch, _evidence(stationarySoleIntervalReview=_review()))
    assert _freshness(out) == "current"
    out["stationarySoleIntervalReview"] = _review(decision="stationary_forefoot_ground")
    assert _freshness(out) == "stale"


def test_changed_landmark_content_with_same_frame_count_and_model_is_stale(monkeypatch):
    _stub_validators(monkeypatch)
    out = _classified(monkeypatch, _evidence())
    moved = {**LANDMARKS, "frames": [{"left_ankle": [0.9, 0.9]}] * 5}
    assert _freshness(out, moved) == "stale"


def test_camera_alignment_and_floor_distance_changes_invalidate(monkeypatch):
    _stub_validators(monkeypatch)
    alignment = {"sourceVideoSha256": DIGEST, "cameraGroundPlane": {"normal": [0, 1, 0], "rmsError": 0.01},
                 "videoFloorDistanceObservations": {"left_ankle": [0.1, 0.2]}}
    out = _classified(monkeypatch, _evidence(), alignment=alignment)
    assert _freshness(out, alignment=alignment) == "current"
    worse = copy.deepcopy(alignment)
    worse["cameraGroundPlane"]["rmsError"] = 0.2
    assert _freshness(out, alignment=worse) == "stale"
    moved = copy.deepcopy(alignment)
    moved["videoFloorDistanceObservations"]["left_ankle"] = [0.5, 0.6]
    assert _freshness(out, alignment=moved) == "stale"


def test_changed_source_pose_invalidates(monkeypatch):
    _stub_validators(monkeypatch)
    out = _classified(monkeypatch, _evidence())
    other_pose = {**POSE, "frames": [{"t": 0.0}, {"t": 0.2}]}
    assert fco.foot_patch_freshness(out, LANDMARKS, None, other_pose) == "stale"


def test_wrong_video_evidence_cannot_influence_classification(monkeypatch):
    _stub_validators(monkeypatch)
    plain = _evidence()
    for key, value in (("bodySupportObservation", _observation(OTHER)),
                       ("stationarySoleIntervalReview", _review(OTHER))):
        foreign = _evidence(**{key: value})
        assert (fco.foot_patch_input_identity(plain, LANDMARKS, None, POSE)
                == fco.foot_patch_input_identity(foreign, LANDMARKS, None, POSE))
    assert (fco.foot_patch_input_identity(plain, LANDMARKS, None, POSE)
            != fco.foot_patch_input_identity(_evidence(bodySupportObservation=_observation()), LANDMARKS, None, POSE))


def test_known_stale_without_landmarks_stays_stale_but_unchanged_is_unverifiable(monkeypatch):
    _stub_validators(monkeypatch)
    out = _classified(monkeypatch, _evidence())
    assert _freshness(out, landmarks=None) == "unverifiable"
    out["bodySupportObservation"] = _observation()
    assert _freshness(out, landmarks=None) == "stale"


def test_unstamped_legacy_patch_refreshes_only_with_validated_inputs(monkeypatch):
    _stub_validators(monkeypatch)
    legacy = _evidence(footPatchEvidence={"policyVersion": fco.POLICY_VERSION})
    assert _freshness(legacy) == "current"
    legacy["bodySupportObservation"] = _observation()
    assert _freshness(legacy) == "stale"
    legacy["bodySupportObservation"] = _observation(OTHER)
    assert _freshness(legacy) == "current"
    legacy["stationarySoleIntervalReview"] = _review()
    assert _freshness(legacy) == "stale"


def test_refresh_preserves_negative_review_and_provenance(monkeypatch):
    _stub_validators(monkeypatch)
    review = {"status": "reviewed_negative"}
    out = _classified(monkeypatch, _evidence(reviewedNegativeSupport=review, sourceProvenance="exact_source"))
    assert out["reviewedNegativeSupport"] == review and out["sourceProvenance"] == "exact_source"
