from pathlib import Path

from exercise_motion_pkg import body_support_observation as bso
from exercise_motion_pkg import foot_contact_observation as fco
from exercise_motion_pkg import source_support_stage as stage


def _fake_observer(calls):
    def observe(video_path, caption_images, cache_dir, **kwargs):
        cache_dir = Path(cache_dir)
        digest = __import__("hashlib").sha256(Path(video_path).read_bytes()).hexdigest()
        cache = cache_dir / f"body-support-{digest}-v{bso.POLICY_VERSION}.json"
        if cache.is_file():
            return {"status": "observed", "cached": True}
        calls.append(str(cache_dir))
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text("{}", encoding="utf-8")
        return {"status": "observed", "cached": False}
    return observe


def _attempt(bake, name, cut=b"identical cut"):
    workspace = bake / name
    (workspace / "input").mkdir(parents=True)
    video = workspace / "input" / "selected_segment.mp4"
    video.write_bytes(cut)
    return workspace, video


def test_aliases_with_the_same_request_share_one_review(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(bso, "observe_body_support", _fake_observer(calls))
    monkeypatch.setattr(bso, "_review_model_identity", lambda caption: {"model": "m"})
    monkeypatch.setattr(bso, "_support_identity_landmarks", lambda video, digest: {"frames": [1]})
    caption = lambda *a, **k: ""
    kwargs = dict(contract={"x": 1}, require_labeled_identity=True)
    results = []
    for name in ("w1", "w2", "w3"):
        workspace, video = _attempt(tmp_path / "bake", name)
        results.append(stage.observe_support_once(workspace, video, caption, **kwargs)["cached"])
        assert any((workspace / "segment_detection" / "body_support").glob("*.json"))  # mirrored
    assert results == [False, True, True] and len(calls) == 1


def test_a_different_request_is_not_shared(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(bso, "observe_body_support", _fake_observer(calls))
    monkeypatch.setattr(bso, "_review_model_identity", lambda caption: {"model": "m"})
    monkeypatch.setattr(bso, "_support_identity_landmarks", lambda video, digest: None)
    caption = lambda *a, **k: ""
    w1, v1 = _attempt(tmp_path / "bake", "w1")
    w2, v2 = _attempt(tmp_path / "bake", "w2")
    stage.observe_support_once(w1, v1, caption, contract={}, request_identity="a")
    stage.observe_support_once(w2, v2, caption, contract={}, request_identity="b")
    other, vo = _attempt(tmp_path / "bake", "w3", cut=b"different cut")
    stage.observe_support_once(other, vo, caption, contract={}, request_identity="a")
    assert len(calls) == 3


def test_missing_landmarks_block_the_labeled_review_instead_of_downgrading(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(stage, "observe_support_once", lambda *a, **k: called.append(1))
    monkeypatch.setattr(fco, "load_cached_foot_landmarks", lambda video: None)
    monkeypatch.setattr(fco, "observe_foot_landmarks", lambda video: (_ for _ in ()).throw(RuntimeError("gpu")))
    steps = []
    video = tmp_path / "cut.mp4"; video.write_bytes(b"x")
    contract = {"groundContactMode": "continuous"}
    assert stage.finalize_foot_landmarks(video, contract=contract, steps=steps) is False
    assert steps == ["foot_landmarks_unavailable"]
    evidence = {"footPatchEvidence": {"endpointEvidencePolicyVersion": 1}}
    out = stage.ensure_foot_endpoint_review(
        tmp_path, video, contract=contract, caption_images=lambda *a, **k: "", evidence=evidence,
        source_digest="d", steps=steps, landmarks_ready=False)
    assert not called and "sourceFootEndpointObservation" not in out
    assert stage.finalize_foot_landmarks(video, contract={"groundContactMode": "none"}, steps=[]) is True


def test_landmarks_are_restored_from_cache_or_extracted_once(tmp_path, monkeypatch):
    video = tmp_path / "cut.mp4"; video.write_bytes(b"x")
    extractions = []
    monkeypatch.setattr(fco, "load_cached_foot_landmarks", lambda v: {"available": True})
    monkeypatch.setattr(fco, "observe_foot_landmarks", lambda v: extractions.append(v) or {"available": True})
    assert stage.finalize_foot_landmarks(video, contract={"groundContactMode": "continuous"}, steps=[])
    assert not extractions
    monkeypatch.setattr(fco, "load_cached_foot_landmarks", lambda v: None)
    steps = []
    assert stage.finalize_foot_landmarks(video, contract={"groundContactMode": "intermittent"}, steps=steps)
    assert len(extractions) == 1 and steps == ["foot_landmarks_extracted"]
