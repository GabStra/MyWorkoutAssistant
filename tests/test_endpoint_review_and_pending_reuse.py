import json
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import body_support_observation as bso
from exercise_motion_pkg import source_support_stage as stage

DIGEST = "a" * 64


def _patch_evidence(**extra):
    return {"sourceVideoSha256": DIGEST, "footPatchEvidence": {
        "endpointEvidencePolicyVersion": 1, "sourceVideoSha256": DIGEST,
        "feet": {"left": {"rayObservations": [{}]}, "right": {"rayObservations": [{}]}}}, **extra}


def _visible_review(digest=DIGEST):
    frames = [{"nativeTimeSec": t, "unmodifiedPixelsSha256": "b" * 64} for t in (0.0, .1, .2, .3, .4)]
    side = {"visibility": ["visible"] * 5, "identityContinuity": "supported"}
    return {"status": "observed", "sourceVideoSha256": digest,
            "footEndpointEvidence": {"sourceVideoSha256": digest, "frames": frames,
                                     "sides": {"left": side, "right": side}}}


def _ensure(tmp_path, monkeypatch, evidence, observer_result, mode="continuous"):
    calls = []

    def observer(*args, **kwargs):
        calls.append(kwargs)
        return observer_result

    monkeypatch.setattr(bso, "observe_body_support", observer)
    steps = []
    result = stage.ensure_foot_endpoint_review(
        tmp_path, tmp_path / "cut.mp4", contract={"groundContactMode": mode},
        caption_images=lambda *a, **k: "", evidence=evidence, source_digest=DIGEST, steps=steps)
    return result, calls, steps


def test_missing_review_is_requested_once_labeled_and_kept_apart_from_body_support(tmp_path, monkeypatch):
    from exercise_motion_pkg.source_observability import source_foot_endpoint_readiness

    evidence = _patch_evidence()
    assert source_foot_endpoint_readiness(evidence)["passed"] is False
    result, calls, steps = _ensure(tmp_path, monkeypatch, evidence, _visible_review())
    assert len(calls) == 1 and calls[0]["require_labeled_identity"] is True
    assert "bodySupportObservation" not in result and "sourceFootEndpointObservation" in result
    assert steps == ["foot_endpoint_review"]
    assert source_foot_endpoint_readiness(result)["passed"] is True


def test_cached_endpoint_review_keeps_the_same_support_identity(tmp_path, monkeypatch):
    timeline = {"status": "observed", "frames": [1, 2]}
    body = {"contactTimeline": timeline}
    evidence = _patch_evidence(bodySupportObservation=body)
    fresh, _, _ = _ensure(tmp_path, monkeypatch, evidence, _visible_review())
    cached = {**_visible_review(), "contactTimeline": dict(timeline)}
    replay, _, _ = _ensure(tmp_path, monkeypatch, evidence, cached)
    assert replay == fresh
    retained = {**evidence, "sourceFootEndpointObservation": cached}
    normalized, calls, _ = _ensure(tmp_path, monkeypatch, retained, None)
    assert normalized == fresh and not calls
    assert cached["contactTimeline"] == body["contactTimeline"] == timeline
    cached["contactTimeline"] = {"status": "unknown"}
    assert _ensure(tmp_path, monkeypatch, retained, None)[0] is retained


def test_an_existing_inconclusive_review_is_not_requested_again_and_stays_insufficient(tmp_path, monkeypatch):
    from exercise_motion_pkg.source_observability import source_foot_endpoint_readiness

    inconclusive = _visible_review()
    inconclusive["footEndpointEvidence"]["sides"]["left"]["visibility"] = ["unknown"] * 5
    evidence = _patch_evidence(sourceFootEndpointObservation=inconclusive)
    result, calls, _ = _ensure(tmp_path, monkeypatch, evidence, _visible_review())
    assert calls == [] and result is evidence
    assert source_foot_endpoint_readiness(result)["passed"] is False


def test_an_unavailable_or_foreign_review_is_never_attached(tmp_path, monkeypatch):
    for answer in ({"status": "unknown", "reason": "support_observer_unavailable"}, _visible_review("c" * 64)):
        result, calls, steps = _ensure(tmp_path, monkeypatch, _patch_evidence(), answer)
        assert len(calls) == 1 and "sourceFootEndpointObservation" not in result
        assert steps == ["foot_endpoint_review_unavailable"]


def test_exercises_without_ground_contact_or_without_required_rays_are_not_reviewed(tmp_path, monkeypatch):
    assert _ensure(tmp_path, monkeypatch, _patch_evidence(), _visible_review(), mode="none")[1] == []
    legacy = {"sourceVideoSha256": DIGEST, "footPatchEvidence": {"sourceVideoSha256": DIGEST}}
    assert _ensure(tmp_path, monkeypatch, legacy, _visible_review())[1] == []


PENDING = {"diagnosticBakeStarted": True, "diagnosticArtifactCount": 1, "fitStarted": True,
           "diagnosticFitOutcomes": [{"applied": False, "reason": "fit_validation_failed", "budgetLimited": False}]}


def test_pending_receipts_need_a_completed_fit_and_an_unchanged_token(tmp_path):
    workspace = tmp_path / "w1"
    preflight = {"footReconstructionHypotheses": {"sourceVideoSha256": DIGEST, "clockSha256": "x"},
                 "pendingInferenceRequirements": []}
    token = bake.pending_inference_dependency_token(_patch_evidence(), preflight)
    bake.store_pending_inference_receipt(workspace, "id", token, {"diagnosticBakeStarted": True})
    assert bake.load_pending_inference_receipt(workspace, "id", token) is None   # partial fit never reused
    bake.store_pending_inference_receipt(workspace, "id", token, PENDING)
    assert bake.load_pending_inference_receipt(workspace, "id", token)["pendingSupportInference"] == PENDING
    assert bake.load_pending_inference_receipt(workspace, "other", token) is None
    # Alias bookkeeping hashes do not reopen it; new evidence or a changed hypothesis does.
    same = {**preflight, "footReconstructionHypotheses": {"sourceVideoSha256": DIGEST, "clockSha256": "y"}}
    assert bake.pending_inference_dependency_token(_patch_evidence(), same) == token
    reviewed = bake.pending_inference_dependency_token(
        _patch_evidence(sourceFootEndpointObservation=_visible_review()), preflight)
    changed = bake.pending_inference_dependency_token(
        _patch_evidence(), {**preflight, "footReconstructionHypotheses": {"sourceVideoSha256": "d" * 64}})
    assert len({token, reviewed, changed}) == 3
    assert bake.load_pending_inference_receipt(workspace, "id", reviewed) is None


def test_reused_validation_preserves_receipt_origin_only_for_same_pose(tmp_path):
    import hashlib

    video = tmp_path / "input" / "selected_segment.mp4"
    video.parent.mkdir()
    video.write_bytes(b"selected cut")
    receipt = tmp_path / "segment_detection" / "segment_selection.json"
    receipt.parent.mkdir()
    validation = {"sourceVideoSha256": hashlib.sha256(video.read_bytes()).hexdigest(),
                  "sourcePoseReferenceSha256": "a" * 64, "cacheStatus": "computed", "passed": True}

    def persist(metrics):
        bake.update_pre_reconstruction_exact_phase_validation_manifest(
            candidate_workspace=tmp_path, validation=metrics)
        return receipt.read_bytes()

    first = persist(validation)
    reused = {**validation, "cacheStatus": "reused"}
    assert persist(reused) == first
    assert reused["cacheStatus"] == "reused"
    changed = persist({**reused, "sourcePoseReferenceSha256": "b" * 64})
    assert json.loads(changed)["exactSourcePhaseValidation"]["cacheStatus"] == "reused"
