from pathlib import Path

from exercise_motion_pkg import source_support_stage as stage


def _attempt(bake: Path, name: str, cut=b"cut bytes"):
    workspace = bake / name
    video = workspace / "input" / "selected_segment.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(cut)
    return workspace, video


def _unresolved(**extra):
    return {"readiness": {"passed": False, "rejectionReasons": ["physical_endpoint_visibility_unresolved"]},
            "contractStatus": {}, "contradiction": False, "contractInsufficient": False,
            "timelineError": None, "steps": [], "reconstructionOnlyPendingInference": False, **extra}


def _run(monkeypatch, workspace, video, result):
    monkeypatch.setattr(stage, "_observe_source_support_stage_impl", lambda *a, **k: dict(result))
    return stage.observe_source_support_stage(workspace, video, contract={"c": 1})


def test_exhausted_cut_is_recorded_once_then_reused_by_aliases_and_reopened_by_new_evidence(tmp_path, monkeypatch):
    bake = tmp_path / "bake"
    w1, v1 = _attempt(bake, "w1")
    first = _run(monkeypatch, w1, v1, _unresolved())
    assert first["cutDisposition"]["reused"] is False
    w2, v2 = _attempt(bake, "w2")
    assert _run(monkeypatch, w2, v2, _unresolved())["cutDisposition"]["reused"] is True  # alias, same cut
    # new evidence for this cut (a reviewed receipt) reopens it
    digest = first["cutDisposition"]["cutKey"]
    receipt = bake / "source-review-cache" / "body-support" / "req" / f"body-support-{digest}-v7.json"
    receipt.parent.mkdir(parents=True); receipt.write_text("{}")
    assert _run(monkeypatch, w2, v2, _unresolved())["cutDisposition"]["reused"] is False
    assert _run(monkeypatch, w2, v2, _unresolved())["cutDisposition"]["reused"] is True
    # a different cut is a distinct decision
    w3, v3 = _attempt(bake, "w3", cut=b"another cut")
    assert _run(monkeypatch, w3, v3, _unresolved())["cutDisposition"]["reused"] is False


def test_transient_and_resolved_outcomes_never_become_dispositions(tmp_path, monkeypatch):
    bake = tmp_path / "bake"
    w, v = _attempt(bake, "w1")
    for result in (
        _unresolved(timelineError=RuntimeError("vlm")),
        _unresolved(steps=["foot_landmarks_unavailable"]),
        _unresolved(steps=["foot_endpoint_review_unavailable"]),
        {**_unresolved(), "readiness": {"passed": False, "rejectionReasons": ["source_support_observation_invalid"]}},
        {**_unresolved(), "readiness": {"passed": True}},
        _unresolved(contradiction=True),
        _unresolved(reconstructionOnlyPendingInference=True),
    ):
        assert "cutDisposition" not in _run(monkeypatch, w, v, result)
    assert not (bake / "source-review-cache" / "cut-dispositions").exists()
