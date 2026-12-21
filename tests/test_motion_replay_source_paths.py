"""Compatibility of sealed fit receipts across package moves."""
import pytest

from exercise_motion_pkg.contracts import source_paths
from test_motion_fit_replay import _receipt_fixture, _seal, replay


@pytest.mark.parametrize(("name", "digest"), [
    ("sequence_geometry.py", "pose"),
    ("fit_identity.py", "source"),
])
def test_sealed_replay_tracks_only_its_own_digest_implementation(tmp_path, monkeypatch, name, digest):
    fixture = _receipt_fixture(tmp_path)
    root = tmp_path / "source"
    monkeypatch.setattr(replay, "ROOT", root)
    for path in replay.DEFAULT_CODE_MODULES:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"old")
    # Simulate both a pre-move receipt and a new seal, keeping the adapter fixed.
    monkeypatch.setattr(source_paths, "source_names", lambda filename: (filename,))
    legacy = _seal(fixture, tmp_path / "legacy")
    owner = ("fitting/contacts/pose_identity.py" if digest == "pose"
             else "fitting/anatomy/fit_source_evidence.py")
    nested = f"exercise_motion_pkg/{owner}"
    implementation = root / nested
    implementation.parent.mkdir(parents=True, exist_ok=True)
    implementation.write_bytes(b"old")
    monkeypatch.setattr(source_paths, "source_names", lambda filename: (
        (filename, owner) if filename == name else (filename,)
    ))
    sealed = _seal(fixture, tmp_path / "new")

    def validate(receipt):
        return replay._load_and_validate_bundle(
            bundle_path=receipt["bundlePath"], bundle_sha256=receipt["bundleSha256"]
        )["codeComparison"]

    assert validate(legacy)["unsealedModules"] == [nested]
    assert not validate(sealed)["concurrentOrIntentionalCodeChangeDetected"]
    implementation.write_bytes(b"new")
    comparison = validate(sealed)
    assert comparison["changedModules"] == [nested]
    assert f"exercise_motion_pkg/{name}" in comparison["baseline"]
    own = "current_pose_digest" if digest == "pose" else "current_source_evidence_digest"
    other = "current_source_evidence_digest" if digest == "pose" else "current_pose_digest"
    monkeypatch.setattr(replay, own, lambda payload: "0" * 64)
    assert validate(sealed)["changedModules"] == [nested]
    with pytest.raises(replay.ReplayError, match="digest mismatch"):
        validate(legacy)
    monkeypatch.setattr(replay, other, lambda payload: "0" * 64)
    with pytest.raises(replay.ReplayError, match="digest mismatch"):
        validate(sealed)
