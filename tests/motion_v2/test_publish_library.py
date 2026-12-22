"""Publish stage: receipt-backed bundle round trip, legacy wire compatibility, tamper and rejection."""
import copy
import json

import numpy as np
import pytest

from exercise_motion_v2.contracts import Candidate, Check, FitResult, PoseTrack, SourceClip, Verdict
from exercise_motion_v2.publish import bundle, member, read_library, seal, verify, write_library

CONTRACT = {"contractPolicyVersion": "p1", "demonstrationMembers": {}}


def _cand(ok=True):
    t = np.arange(4) / 30.0
    joints = np.zeros((4, 2, 3))
    clip = SourceClip("a" * 64, 0.0, 4 / 30, 30.0, "lateral-raise", clock_sha="c" * 64)
    fit = FitResult(joints, np.zeros((4, 1)), (), 0.0, 3, 10)
    return Candidate(clip, PoseTrack(t, joints, ("a", "b"), np.ones((4, 2))), fit,
                     Verdict((Check("seam", ok, 0.01, 0.02, "validate"),), ("wrist seam",)),
                     meta={"sourceVideoSha256": "b" * 64, "sourceFrameIndices": np.arange(10, 14),
                           "sourceTimesSec": 0.1 + t})


def _payload():
    return {"frames": [{"sourceFrameIndex": 10 + i, "sourceTimeSec": 0.1 + i / 30} for i in range(4)]}


def _bundle():
    m = member(_cand(), _payload(), id="m1", label="Lateral raise", role="primary", playback="loop", contract=CONTRACT)
    return bundle(CONTRACT, ["primary"], [m])


def test_bundle_verifies_and_matches_legacy_validator():
    doc = _bundle()
    assert verify(doc, CONTRACT) == []
    from exercise_motion_pkg.contracts.demonstration_bundle import validate_bundle
    assert len(validate_bundle(doc, approved_contract=CONTRACT)) == 1
    acc = doc["segments"][0]["sourceEvidence"]["acceptanceReceipt"]
    assert acc["sourceVideoSha256"] == "b" * 64
    assert acc["provenance"]["reconstructionSha256"] == "a" * 64
    assert acc["provenance"]["selectedClockSha256"] == "c" * 64
    assert acc["provenance"]["knownGaps"] == ["wrist seam"] and acc["sourceIntervalHalfOpen"] == [10, 14]


def test_rejected_candidate_is_not_published():
    with pytest.raises(ValueError, match="rejected"):
        member(_cand(False), _payload(), id="m", label="l", role="primary", playback="loop", contract=CONTRACT)


def test_tampering_is_detected():
    doc = _bundle()
    for edit in (lambda d: d["segments"][0].update(skeletonJson=d["segments"][0]["skeletonJson"] + " "),
                 lambda d: d["segments"][0]["sourceEvidence"]["acceptanceReceipt"].update(status="invalid"),
                 lambda d: d["segments"][0]["sourceEvidence"].update(roleExposures=[99])):
        bad = copy.deepcopy(doc)
        edit(bad)
        assert verify(bad, CONTRACT)
    assert verify(doc, {"other": 1})
    assert verify({**doc, "requiredRoles": ["left"]}, CONTRACT)


def test_library_roundtrip_keeps_external_files_byte_for_byte(tmp_path):
    rec = tmp_path / "rec"
    (rec / "raw").mkdir(parents=True)
    (rec / "cleaned").mkdir()
    (rec / "raw/motion.raw.json").write_bytes(b'{"raw": 1}')
    (rec / "cleaned/ground.metadata.json").write_bytes(b'{"g": 2}')
    manifest = write_library(tmp_path / "lib", _bundle(), reconstruction_dir=rec, contract=CONTRACT)
    assert (tmp_path / "lib/raw/motion.raw.json").read_bytes() == b'{"raw": 1}'
    assert read_library(tmp_path / "lib", CONTRACT)["format"] == "wear_movement_bundle_json_v2"
    (tmp_path / "lib/cleaned/ground.metadata.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="manifest"):
        read_library(tmp_path / "lib")
    assert json.loads(manifest.read_text())["files"].keys() >= {"bundle.json", "raw/motion.raw.json"}


def test_reconstruction_hash_cannot_replace_parent_video_identity():
    candidate = _cand()
    candidate.meta.clear()
    with pytest.raises(ValueError, match="parent video"):
        member(candidate, _payload(), id="m", label="test", role="primary", playback="loop", contract=CONTRACT)


def _reseal(doc):
    ev = doc["segments"][0]["sourceEvidence"]
    for name in ("sourceReceipt", "acceptanceReceipt"):
        ev[name].pop("receiptSha256")
        ev[name] = seal(ev[name])
    ev.pop("sourceEvidenceSha256")
    doc["segments"][0]["sourceEvidence"] = seal(ev, "sourceEvidenceSha256")


@pytest.mark.parametrize("change", [
    lambda ev: ev["acceptanceReceipt"].update(validationPassed=False),
    lambda ev: ev["acceptanceReceipt"].update(stage="source_gate"),
    lambda ev: ev["sourceReceipt"].update(stage="final_gate"),
    lambda ev: ev["acceptanceReceipt"]["provenance"].update(sourceVideoSha256="a" * 64),
    lambda ev: ev["acceptanceReceipt"]["provenance"].update(checks=[]),
    lambda ev: ev.update(contractSha256="f" * 64),
    lambda ev: ev.update(sourceIntervalHalfOpen=[True, 14]),
])
def test_resealed_invalid_evidence_is_rejected(change):
    doc = _bundle()
    change(doc["segments"][0]["sourceEvidence"])
    _reseal(doc)
    assert verify(doc, CONTRACT)


@pytest.mark.parametrize("field,value", [
    ("sourceIntervalHalfOpen", [10, 15]), ("roleExposures", [10, 10]),
    ("roleExposures", [10.0]), ("clockSha256", "d" * 64),
])
def test_matching_receipts_still_need_actual_payload_clock(field, value):
    doc = _bundle()
    ev = doc["segments"][0]["sourceEvidence"]
    for record in (ev, ev["sourceReceipt"], ev["acceptanceReceipt"]):
        record[field] = value
    _reseal(doc)
    assert verify(doc, CONTRACT)


@pytest.mark.parametrize("bad", [None, [], {"segments": {}}, {"sourceEvidence": None}, {"id": []}])
def test_malformed_segment_reports_problems(bad):
    doc = _bundle()
    doc["segments"] = [bad]
    assert verify(doc, CONTRACT)


def test_wrong_candidate_clock_cannot_be_sealed():
    payload = _payload()
    payload["frames"][1]["sourceTimeSec"] += 0.01
    with pytest.raises(ValueError, match="candidate"):
        member(_cand(), payload, id="m", label="test", role="primary", playback="loop", contract=CONTRACT)


@pytest.mark.parametrize("change", [
    lambda m: m.update(files={}), lambda m: m.update(contractSha256="f" * 64),
    lambda m: m["files"].update({"../bundle.json": "d" * 64}),
    lambda m: m["files"].pop("raw/motion.raw.json"),
])
def test_library_manifest_must_cover_actual_files(tmp_path, change):
    rec = tmp_path / "rec"
    (rec / "raw").mkdir(parents=True)
    (rec / "raw/motion.raw.json").write_text("{}")
    path = write_library(tmp_path / "lib", _bundle(), reconstruction_dir=rec)
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="manifest"):
        read_library(path.parent)


def test_independent_digest_rejects_resealed_provenance(tmp_path):
    doc = _bundle()
    ev = doc["segments"][0]["sourceEvidence"]
    trusted = {"m1": ev["sourceEvidenceSha256"]}
    write_library(tmp_path, doc)
    assert read_library(tmp_path, CONTRACT, trusted_evidence=trusted) == doc
    ev["acceptanceReceipt"]["provenance"]["knownGaps"] = []
    _reseal(doc)
    write_library(tmp_path, doc)
    with pytest.raises(ValueError, match="trusted producer"):
        read_library(tmp_path, CONTRACT, trusted_evidence=trusted)


def test_repeated_source_exposure_does_not_change_the_parent_interval():
    candidate = _cand()
    payload = _payload()
    payload["frames"][1] = payload["frames"][0].copy()
    candidate.meta["sourceFrameIndices"][1] = candidate.meta["sourceFrameIndices"][0]
    candidate.meta["sourceTimesSec"][1] = candidate.meta["sourceTimesSec"][0]
    segment = member(candidate, payload, id="m", label="test", role="primary", playback="loop", contract=CONTRACT)
    assert not verify(bundle(CONTRACT, ["primary"], [segment]))
    segment = member(candidate, payload, id="m", label="test", role="primary", playback="loop", contract=CONTRACT,
                     exposures=(11,))
    with pytest.raises(ValueError, match="role exposures"):
        bundle(CONTRACT, ["primary"], [segment])


def test_generation_contract_is_bound_before_sealing():
    from dataclasses import replace
    candidate = _cand()
    candidate = replace(candidate, clip=replace(candidate.clip, contract_sha="d" * 64))
    with pytest.raises(ValueError, match="generation contract"):
        member(candidate, _payload(), id="m", label="test", role="primary", playback="loop", contract=CONTRACT)
