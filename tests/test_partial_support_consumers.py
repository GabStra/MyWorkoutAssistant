"""Focused regressions: declared-partial contact timelines stay fail-closed."""
from __future__ import annotations

import json
from copy import deepcopy

from exercise_motion_pkg import body_support_observation as bso
from exercise_motion_pkg import source_support_stage
from exercise_motion_pkg.body_surface_activation import (
    _interval_has_no_release,
    build_inferred_activation,
    verify_inferred_activation,
)

from nonfoot_support_fixture import build_nonfoot_support_fixture


def _fixture(tmp_path):
    video, _, pose_reference, payload = build_nonfoot_support_fixture(
        tmp_path, frame_count=12, sample_frames=(0, 6))
    evidence = payload["sourceFootSupportEvidence"]
    return video, pose_reference, evidence


def _declared_partial(observed, *, missing_sample_id="left-ankle-3"):
    partial = deepcopy(observed)
    timeline = partial["contactTimeline"]
    observed_ids = [row["sampleId"] for row in timeline["samples"]]
    timeline["complete"] = False
    timeline["expectedSampleIds"] = [*observed_ids, missing_sample_id]
    timeline["missingSampleIds"] = [missing_sample_id]
    timeline["retryable"] = True
    return partial


def test_declared_partial_timeline_refuses_missing_interval_release_proof(tmp_path):
    video, pose_reference, evidence = _fixture(tmp_path)
    observed = evidence["bodySupportObservation"]
    activation = build_inferred_activation(
        observed, "left_ankle", source_video_path=video)
    assert activation is not None
    record = {
        "contactId": "left-ankle-fixed-bar",
        "sourceEvidence": {"inferredActivation": deepcopy(activation)},
    }

    partial = _declared_partial(observed)
    # Both boundary receipts remain; the missing sample lies inside the
    # inferred interval, so only the declared coverage can refuse the guess.
    assert len(partial["contactTimeline"]["samples"]) == 2
    assert bso.body_support_contact_timeline_is_complete(partial) is False
    assert _interval_has_no_release(observed, "left_ankle", 0, 6) is True
    assert _interval_has_no_release(partial, "left_ankle", 0, 6) is False
    assert build_inferred_activation(
        partial, "left_ankle", source_video_path=video) is None
    assert not verify_inferred_activation(
        record, partial, source_video_path=video,
        source_pose_reference=pose_reference)


def test_unreadable_timeline_never_proves_absence_of_release(tmp_path):
    video, _, evidence = _fixture(tmp_path)
    observed = evidence["bodySupportObservation"]
    invalid = deepcopy(observed)
    invalid["contactTimeline"]["complete"] = True
    invalid["contactTimeline"]["missingSampleIds"] = ["left-ankle-3"]
    invalid["contactTimeline"]["expectedSampleIds"] = [
        row["sampleId"] for row in observed["contactTimeline"]["samples"]]
    # A contradictory completeness claim is unreadable, so the interval must
    # not be admitted on the strength of row absence.
    assert bso.validated_body_support_contact_timeline(invalid) is None
    assert build_inferred_activation(
        invalid, "left_ankle", source_video_path=video) is None


def _complete_timeline(observed):
    complete = deepcopy(observed)
    sample_ids = [row["sampleId"] for row in complete["contactTimeline"]["samples"]]
    complete["contactTimeline"]["complete"] = True
    complete["contactTimeline"]["expectedSampleIds"] = sample_ids
    complete["contactTimeline"]["missingSampleIds"] = []
    complete["contactTimeline"]["retryable"] = False
    return complete


def _partial_timeline(observed):
    partial = deepcopy(observed)
    removed = partial["contactTimeline"]["samples"].pop()
    all_ids = [row["sampleId"] for row in observed["contactTimeline"]["samples"]]
    partial["contactTimeline"]["complete"] = False
    partial["contactTimeline"]["expectedSampleIds"] = all_ids
    partial["contactTimeline"]["missingSampleIds"] = [removed["sampleId"]]
    partial["contactTimeline"]["retryable"] = True
    return partial


def _evidence_with(evidence, observed):
    payload = dict(evidence)
    payload["bodySupportObservation"] = observed
    return payload


def _cache_path(workspace, digest):
    return (workspace / "segment_detection" / "body_support"
            / f"body-support-{digest}-v{bso.POLICY_VERSION}.json")


def test_partial_update_never_downgrades_complete_body_support_cache(tmp_path):
    video, _, evidence = _fixture(tmp_path)
    workspace = tmp_path / "workspace"
    digest = evidence["sourceVideoSha256"]
    complete = _complete_timeline(evidence["bodySupportObservation"])
    assert source_support_stage._persist_body_support_timeline_cache(
        workspace, digest, _evidence_with(evidence, complete)) is True
    cache_path = _cache_path(workspace, digest)
    complete_before = json.loads(cache_path.read_text(encoding="utf-8"))
    assert bso.body_support_contact_timeline_is_complete(
        complete_before, expected_video_sha256=digest)
    labeled_path = cache_path.with_name(cache_path.stem + "-labeled.json")
    labeled_path.write_bytes(cache_path.read_bytes())

    partial = _partial_timeline(evidence["bodySupportObservation"])
    partial_evidence = _evidence_with(evidence, partial)
    assert source_support_stage._persist_body_support_timeline_cache(
        workspace, digest, partial_evidence) is True

    after = json.loads(cache_path.read_text(encoding="utf-8"))
    assert after == complete_before
    assert bso.body_support_contact_timeline_is_complete(
        after, expected_video_sha256=digest)
    assert json.loads(labeled_path.read_text(encoding="utf-8")) == complete_before
    # The incoming partial observation keeps its explicit missing batch so the
    # caller can retry it; nothing was relabelled as complete.
    assert partial_evidence["bodySupportObservation"]["contactTimeline"][
        "missingSampleIds"]
    assert partial_evidence["bodySupportObservation"]["contactTimeline"][
        "retryable"] is True


def test_partial_timeline_is_persisted_when_no_complete_cache_exists(tmp_path):
    video, _, evidence = _fixture(tmp_path)
    workspace = tmp_path / "workspace"
    digest = evidence["sourceVideoSha256"]
    partial = _partial_timeline(evidence["bodySupportObservation"])

    assert source_support_stage._persist_body_support_timeline_cache(
        workspace, digest, _evidence_with(evidence, partial)) is True
    cached = json.loads(_cache_path(workspace, digest).read_text(encoding="utf-8"))
    assert bso.body_support_contact_timeline_is_complete(cached) is False
    assert cached["contactTimeline"]["missingSampleIds"] == [
        "left-ankle-6"]


def test_complete_update_still_replaces_a_complete_cache(tmp_path):
    video, _, evidence = _fixture(tmp_path)
    workspace = tmp_path / "workspace"
    digest = evidence["sourceVideoSha256"]
    complete = _complete_timeline(evidence["bodySupportObservation"])
    assert source_support_stage._persist_body_support_timeline_cache(
        workspace, digest, _evidence_with(evidence, complete)) is True
    cache_path = _cache_path(workspace, digest)
    first = json.loads(cache_path.read_text(encoding="utf-8"))

    complete["contactTimeline"]["priorResponses"] = ["newer-complete-response"]
    assert source_support_stage._persist_body_support_timeline_cache(
        workspace, digest, _evidence_with(evidence, complete)) is True
    updated = json.loads(cache_path.read_text(encoding="utf-8"))
    assert updated["contactTimeline"]["priorResponses"] == ["newer-complete-response"]
    assert updated != first

def test_dense_sole_append_keeps_complete_timeline_readable(tmp_path, monkeypatch):
    video, _, evidence = _fixture(tmp_path)
    complete = _complete_timeline(evidence["bodySupportObservation"])
    dense_row = {
        "sampleId": "dense-sole-appended-left-0",
        "side": "left",
        "landmark": "foot",
        "jointName": None,
        "contactState": "full_sole",
        "surface": "ground",
        "visible": True,
        "sourceTrackStationary": True,
        "sourcePoseFrameIndex": 0,
        "sourceFrameIndex": 0,
        "sourceFps": 10.0,
        "sourceTimeSec": 0.0,
    }
    monkeypatch.setattr(
        "exercise_motion_pkg.fitting.contacts.sole_support._dense_sole_review_timeline_rows", lambda *_a, **_k: [dense_row])
    dense_evidence = _evidence_with(evidence, complete)
    bso._materialize_dense_sole_review_timeline(dense_evidence, None, None)

    timeline = dense_evidence["bodySupportObservation"]["contactTimeline"]
    assert dense_row["sampleId"] in timeline["expectedSampleIds"]
    assert bso.body_support_contact_timeline_is_complete(
        dense_evidence["bodySupportObservation"])
    rows = bso.validated_body_support_contact_timeline(
        dense_evidence["bodySupportObservation"])
    assert rows is not None
    assert dense_row["sampleId"] in {row["sampleId"] for row in rows}
