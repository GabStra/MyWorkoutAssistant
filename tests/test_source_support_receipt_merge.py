"""Focused regressions: exact-source receipts never downgrade a complete timeline.

The body-support observer cache and the exact-source phase receipt are separate
inputs to baking. The cache already refuses to downgrade a complete timeline;
these tests cover the sibling receipt writer,
``source_support_stage.persist_exact_source_support_evidence``, which previously
wrote any incoming partial timeline straight into
``exact_source_phase_validation.json`` and ``segment_selection.json``.
"""
from __future__ import annotations

import json
from copy import deepcopy

from exercise_motion_pkg import body_support_observation as bso
from exercise_motion_pkg import source_support_stage

from nonfoot_support_fixture import build_nonfoot_support_fixture


REQUEST_SHA = "request-sha-complete"
REVIEW_IDENTITY = "review-model-identity"


def _fixture(tmp_path):
    video, _, pose_reference, payload = build_nonfoot_support_fixture(
        tmp_path, frame_count=12, sample_frames=(0, 6))
    return payload["sourceFootSupportEvidence"]


def _write_receipts(workspace, digest):
    segment_detection = workspace / "segment_detection"
    segment_detection.mkdir(parents=True, exist_ok=True)
    validation_path = segment_detection / "exact_source_phase_validation.json"
    selection_path = segment_detection / "segment_selection.json"
    validation_path.write_text(json.dumps({
        "metrics": {
            "sourceVideoSha256": digest,
            "sourceFootSupportEvidence": {},
        },
    }), encoding="utf-8")
    selection_path.write_text(json.dumps({
        "exactSourcePhaseValidation": {
            "sourceVideoSha256": digest,
            "sourceFootSupportEvidence": {},
        },
    }), encoding="utf-8")
    return validation_path, selection_path


def _read_evidence(path, key):
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload[key]["sourceFootSupportEvidence"]


def _evidence_with(evidence, observed, **extra):
    payload = dict(evidence)
    payload["bodySupportObservation"] = observed
    payload.update(extra)
    return payload


def _complete(observed, *, request_sha=REQUEST_SHA):
    complete = deepcopy(observed)
    sample_ids = [row["sampleId"] for row in complete["contactTimeline"]["samples"]]
    complete["contactTimeline"].update({
        "complete": True,
        "expectedSampleIds": sample_ids,
        "missingSampleIds": [],
        "retryable": False,
        "requestSha256": request_sha,
        "reviewIdentity": REVIEW_IDENTITY,
    })
    return complete


def _partial(observed, *, request_sha=REQUEST_SHA):
    partial = deepcopy(observed)
    removed = partial["contactTimeline"]["samples"].pop()
    all_ids = [row["sampleId"] for row in observed["contactTimeline"]["samples"]]
    partial["contactTimeline"].update({
        "complete": False,
        "expectedSampleIds": all_ids,
        "missingSampleIds": [removed["sampleId"]],
        "retryable": True,
        "requestSha256": request_sha,
        "reviewIdentity": REVIEW_IDENTITY,
    })
    return partial


def test_complete_receipt_survives_same_request_partial_refresh(tmp_path):
    evidence = _fixture(tmp_path)
    digest = evidence["sourceVideoSha256"]
    workspace = tmp_path / "workspace"
    validation_path, selection_path = _write_receipts(workspace, digest)

    complete = _complete(evidence["bodySupportObservation"])
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, complete))
    for path in (validation_path, selection_path):
        persisted = _read_evidence(path, "metrics" if path is validation_path
                                   else "exactSourcePhaseValidation")
        assert bso.body_support_contact_timeline_is_complete(
            persisted["bodySupportObservation"], expected_video_sha256=digest)

    partial_observed = _partial(evidence["bodySupportObservation"])
    partial_observed["identityMarkers"] = {"marker": "refreshed"}
    partial_evidence = _evidence_with(
        evidence, partial_observed,
        refreshMarker="new-non-timeline", supportContacts=[{"contactId": "fresh"}])

    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, partial_evidence)

    for path, key in ((validation_path, "metrics"),
                      (selection_path, "exactSourcePhaseValidation")):
        persisted = _read_evidence(path, key)
        persisted_observed = persisted["bodySupportObservation"]
        # Complete coverage is never replaced by an incomplete refresh.
        assert bso.body_support_contact_timeline_is_complete(
            persisted_observed, expected_video_sha256=digest)
        assert persisted_observed["contactTimeline"]["samples"] == \
            complete["contactTimeline"]["samples"]
        # Every new non-timeline field from the refresh is preserved.
        assert persisted["refreshMarker"] == "new-non-timeline"
        assert persisted["supportContacts"] == [{"contactId": "fresh"}]
        assert persisted_observed["identityMarkers"] == {"marker": "refreshed"}
        assert persisted_observed["sourceVideoSha256"] == digest

    # The caller keeps the incoming partial evidence untouched, so the missing
    # batch remains retryable and is never relabelled as complete.
    assert partial_evidence["bodySupportObservation"]["contactTimeline"][
        "missingSampleIds"]
    assert partial_evidence["bodySupportObservation"]["contactTimeline"][
        "retryable"] is True


def test_partial_receipt_persisted_when_no_complete_exists(tmp_path):
    evidence = _fixture(tmp_path)
    digest = evidence["sourceVideoSha256"]
    workspace = tmp_path / "workspace"
    validation_path, selection_path = _write_receipts(workspace, digest)

    partial = _partial(evidence["bodySupportObservation"])
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, partial))

    for path, key in ((validation_path, "metrics"),
                      (selection_path, "exactSourcePhaseValidation")):
        persisted = _read_evidence(path, key)
        assert bso.body_support_contact_timeline_is_complete(
            persisted["bodySupportObservation"]) is False
        assert persisted["bodySupportObservation"]["contactTimeline"][
            "missingSampleIds"]


def test_complete_refresh_replaces_partial_receipt(tmp_path):
    evidence = _fixture(tmp_path)
    digest = evidence["sourceVideoSha256"]
    workspace = tmp_path / "workspace"
    validation_path, selection_path = _write_receipts(workspace, digest)

    partial = _partial(evidence["bodySupportObservation"])
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, partial))

    complete = _complete(evidence["bodySupportObservation"])
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, complete))

    for path, key in ((validation_path, "metrics"),
                      (selection_path, "exactSourcePhaseValidation")):
        persisted = _read_evidence(path, key)
        assert bso.body_support_contact_timeline_is_complete(
            persisted["bodySupportObservation"], expected_video_sha256=digest)
        assert persisted["bodySupportObservation"]["contactTimeline"][
            "missingSampleIds"] == []


def test_different_request_fingerprint_is_not_merged(tmp_path):
    evidence = _fixture(tmp_path)
    digest = evidence["sourceVideoSha256"]
    workspace = tmp_path / "workspace"
    validation_path, selection_path = _write_receipts(workspace, digest)

    complete = _complete(evidence["bodySupportObservation"], request_sha="request-a")
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, complete))

    # A refresh for a different review request cannot be spliced into the old
    # timeline. It is current for its own request, so it is persisted as the
    # current (incomplete) evidence instead of showing stale complete coverage.
    partial = _partial(evidence["bodySupportObservation"], request_sha="request-b")
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, partial))

    for path, key in ((validation_path, "metrics"),
                      (selection_path, "exactSourcePhaseValidation")):
        persisted = _read_evidence(path, key)
        timeline = persisted["bodySupportObservation"]["contactTimeline"]
        assert timeline["requestSha256"] == "request-b"
        assert timeline["missingSampleIds"]
        assert bso.body_support_contact_timeline_is_complete(
            persisted["bodySupportObservation"]) is False


def test_incoming_evidence_for_other_source_fails_closed(tmp_path):
    evidence = _fixture(tmp_path)
    digest = evidence["sourceVideoSha256"]
    workspace = tmp_path / "workspace"
    validation_path, selection_path = _write_receipts(workspace, digest)

    complete = _complete(evidence["bodySupportObservation"])
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, _evidence_with(evidence, complete))
    before = (validation_path.read_bytes(), selection_path.read_bytes())

    # Evidence wrapper claims another cut: never bind it to this receipt.
    other = dict(evidence)
    other["sourceVideoSha256"] = "0" * 64
    assert not source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, other)
    assert (validation_path.read_bytes(), selection_path.read_bytes()) == before

    # A nested observation for another cut must also fail closed.
    nested = _evidence_with(evidence, deepcopy(complete))
    nested["bodySupportObservation"]["sourceVideoSha256"] = "1" * 64
    assert not source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, nested)
    assert (validation_path.read_bytes(), selection_path.read_bytes()) == before


def test_stale_receipt_for_other_source_is_overwritten_not_merged(tmp_path):
    digest = "a" * 64
    workspace = tmp_path / "workspace"
    validation_path, selection_path = _write_receipts(workspace, digest)

    # Seed a stale complete timeline from a previous cut directly in the receipt.
    stale_observed = {
        "status": "observed",
        "source": "exact_source_visual_support_observation",
        "sourceVideoSha256": "b" * 64,
        "policyVersion": bso.POLICY_VERSION,
        "observation": {},
        "contactTimeline": {
            "schemaVersion": 1,
            "policyVersion": bso.CONTACT_TIMELINE_POLICY_VERSION,
            "source": "exact_source_visual_contact_timeline",
            "sourceVideoSha256": "b" * 64,
            "sourceClock": "video_frame_zero_seconds",
            "status": "observed",
            "complete": True,
            "expectedSampleIds": ["stale-1"],
            "missingSampleIds": [],
            "samples": [],
        },
    }
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    validation["metrics"]["sourceFootSupportEvidence"] = {
        "sourceVideoSha256": "b" * 64,
        "bodySupportObservation": stale_observed,
    }
    validation_path.write_text(json.dumps(validation), encoding="utf-8")
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    selection["exactSourcePhaseValidation"]["sourceFootSupportEvidence"] = {
        "sourceVideoSha256": "b" * 64,
        "bodySupportObservation": stale_observed,
    }
    selection_path.write_text(json.dumps(selection), encoding="utf-8")

    fresh = {
        "sourceVideoSha256": digest,
        "bodySupportObservation": {
            "status": "observed",
            "source": "exact_source_visual_support_observation",
            "sourceVideoSha256": digest,
            "policyVersion": bso.POLICY_VERSION,
            "observation": {},
        },
    }
    assert source_support_stage.persist_exact_source_support_evidence(
        workspace, digest, fresh)
    for path, key in ((validation_path, "metrics"),
                      (selection_path, "exactSourcePhaseValidation")):
        persisted = _read_evidence(path, key)
        assert persisted["sourceVideoSha256"] == digest
        assert persisted["bodySupportObservation"]["sourceVideoSha256"] == digest
        assert "contactTimeline" not in persisted["bodySupportObservation"]
