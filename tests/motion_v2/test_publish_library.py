"""Publish stage: receipt-backed bundle round trip, legacy wire compatibility, tamper and rejection."""
import copy
import json

import numpy as np
import pytest

from exercise_motion_v2.contracts import Candidate, Check, FitResult, PoseTrack, SourceClip, Verdict
from exercise_motion_v2.publish import bundle, member, read_library, verify, write_library

CONTRACT = {"contractPolicyVersion": "p1", "demonstrationMembers": {}}


def _cand(ok=True):
    t = np.arange(4) / 30.0
    joints = np.zeros((4, 2, 3))
    clip = SourceClip("a" * 64, 0.0, 4 / 30, 30.0, "lateral-raise")
    fit = FitResult(joints, np.zeros((4, 1)), (), 0.0, 3, 10)
    return Candidate(clip, PoseTrack(t, joints, ("a", "b"), np.ones((4, 2))), fit,
                     Verdict((Check("seam", ok, 0.01, 0.02, "validate"),), ("wrist seam",)),
                     meta={"sourceVideoSha256": "b" * 64})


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
