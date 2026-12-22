"""Differential tests: v2 export vs the retained legacy baked payloads (skipped if unavailable)."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_v2.contracts import Candidate, FitResult, PoseTrack, SourceClip, Verdict
from exercise_motion_v2.render.payload import build_payload, validate_payload
from exercise_motion_v2.render.sampler import cursor_for_time, cursor_grid, phase_cursors, sample, seam_metrics
from exercise_motion_v2.render.views import frustum, project

ROOT = Path(os.environ.get("MOTION9_DIR", "/var/tmp/motion9.Bs89STlE")) / "A3/pair"
RETAINED = {
    "incline": ROOT / "incline-dumbbell-bench-press-001-luxwvgrpwrk/wear/skeleton.baked.source-1.adaptive-baseline.json",
    "lateral": ROOT / "dumbbell-lateral-raise-001-c-54btu2cic-window-02-10983-20983/wear/skeleton.baked.full-input.adaptive-baseline.json",
}
FRAMES = {"incline": 106, "lateral": 71}


def joints_of(payload: dict) -> np.ndarray:
    names = payload["jointNames"]
    return np.array([[f["joints"][n] for n in names] for f in payload["frames"]])


def candidate_from_legacy(legacy: dict, **meta) -> Candidate:
    """Feed the legacy joints back through v2 so only the exporter is under test."""
    names = tuple(legacy["jointNames"])
    joints = joints_of(legacy)
    first = legacy["frames"][0]
    clip = SourceClip("0" * 64, first["sourceTimeSec"], legacy["frames"][-1]["sourceTimeSec"],
                      first["sourceFrameIndex"] / first["sourceTimeSec"], "x")
    times = np.array([f["timeSec"] for f in legacy["frames"]])
    pose = PoseTrack(times, joints, names, np.ones(joints.shape[:2]))
    fit = FitResult(joints, np.zeros((len(times), 1)), (), 0.0, 0, 0)
    return Candidate(clip, pose, fit, Verdict(()), 0.0, meta)


@pytest.fixture(params=sorted(RETAINED))
def retained(request):
    path = RETAINED[request.param]
    if not path.exists():
        pytest.skip(f"retained payload unavailable: {path}")
    legacy = json.loads(path.read_bytes())
    assert len(legacy["frames"]) == FRAMES[request.param]
    meta = {key: legacy[key] for key in ("rootJoint", "groundContactMode", "renderFloorY", "renderFloorSource", "title")}
    meta["sourceStartFrame"] = legacy["frames"][0]["sourceFrameIndex"]
    meta["sourceTimesSec"] = [f["sourceTimeSec"] for f in legacy["frames"]]
    return request.param, legacy, build_payload(candidate_from_legacy(legacy, **meta))


def test_exported_fields_equal_legacy(retained):
    _, old, new = retained
    assert validate_payload(new) == []
    for key in ("schemaVersion", "kind", "jointNames", "rootJoint", "groundContactMode",
                "renderFloorY", "renderFloorSource", "elevatedSupportSurfaces", "title", "frameCount"):
        assert new[key] == old[key], key
    assert new["fps"] == pytest.approx(old["fps"], abs=1e-9)
    assert new["source"]["activeStartFrame"] == old["source"]["activeStartFrame"]
    assert new["source"]["activeEndFrame"] == old["source"]["activeEndFrame"]
    for a, b in zip(old["frames"], new["frames"]):
        assert a["sourceFrameIndex"] == b["sourceFrameIndex"]
        assert b["timeSec"] == pytest.approx(a["timeSec"], abs=1e-9)
        assert b["sourceTimeSec"] == pytest.approx(a["sourceTimeSec"], abs=1e-6)
        assert list(a["joints"]) == list(b["joints"])
        for name in a["joints"]:
            np.testing.assert_allclose(b["joints"][name], a["joints"][name], atol=1e-12, rtol=0)


def test_bounds_and_loop_parity(retained):
    name, old, new = retained
    for key, value in old["bounds"].items():
        np.testing.assert_allclose(new["bounds"][key], value, atol=1e-12, rtol=0)
    for key in ("enabled", "sourceStartFrame", "sourceEndFrame", "transition", "restartFadeMillis"):
        assert new["loop"][key] == old["loop"][key], key
    if name == "lateral":  # legacy writes frames/fps here; v2 writes last-first and exports periodSec separately
        assert old["loop"]["durationSec"] == pytest.approx(71 / 30)
        assert new["loop"]["durationSec"] == pytest.approx(70 / 30)
    else:
        assert new["loop"]["durationSec"] == pytest.approx(old["loop"]["durationSec"], abs=1e-9)
    assert new["loop"]["periodSec"] == pytest.approx(len(old["frames"]) / old["fps"])


def test_seam_metrics_match_legacy_gate(retained):
    name, _, new = retained
    metrics = seam_metrics(joints_of(new), new["jointNames"])
    if name == "incline":  # legacy loopBridgeQualityMetrics of the ranked winner
        assert metrics["endpointAverageDistance"] == pytest.approx(0.010376475764912525, abs=1e-12)
        assert metrics["endpointMaxDistance"] == pytest.approx(0.027186687371190416, abs=1e-12)
        assert metrics["endpointJoint"] == "right_hand"
    assert metrics["endpointMaxDistance"] > 0  # known seam stays visible, never masked


def test_sampler_wraps_and_interpolates_seam(retained):
    _, _, new = retained
    keys = joints_of(new)
    count = len(keys)
    np.testing.assert_array_equal(sample(keys, 3.0, True), keys[3])
    np.testing.assert_allclose(sample(keys, count - 0.5, True), (keys[-1] + keys[0]) / 2, atol=1e-15)
    np.testing.assert_allclose(sample(keys, count + 3.25, True), sample(keys, 3.25, True), atol=1e-12)
    np.testing.assert_array_equal(sample(keys, count + 5, False), keys[-1])
    assert cursor_for_time(count / new["fps"], new["fps"], count, True) == pytest.approx(0.0)
    assert len(cursor_grid(count, True, 4)) == 4 * count and cursor_grid(count, False)[-1] == count - 1
    smooth = sample(keys, 10.5, True, "catmull")
    assert np.isfinite(smooth).all() and np.abs(smooth - sample(keys, 10.5, True)).max() < 0.05
    assert all(0 <= c <= count for c in phase_cursors(count, True))


def test_views_frame_every_frame(retained):
    _, _, new = retained
    pts = joints_of(new)
    for view in ("front", "side", "top"):
        box, xy = frustum(pts, view), project(pts, view)
        assert box["left"] < xy[..., 0].min() and xy[..., 0].max() < box["right"]
        assert box["bottom"] < xy[..., 1].min() and xy[..., 1].max() < box["top"]


def test_deterministic_and_rejects_bad_input(retained):
    _, old, _ = retained
    cand = candidate_from_legacy(old)
    assert json.dumps(build_payload(cand)) == json.dumps(build_payload(cand))
    bad = np.array(cand.fit.joints)
    bad[0, 0, 0] = np.nan
    with pytest.raises(ValueError):
        build_payload(Candidate(cand.clip, cand.pose, FitResult(bad, cand.fit.params, (), 0.0, 0, 0), cand.verdict, 0.0))
    with pytest.raises(ValueError):
        build_payload(Candidate(cand.clip, cand.pose, cand.fit, cand.verdict, 0.0, {"export_extras": {"fps": 1}}))


def test_extras_passthrough_for_fixed_rig():
    joints = np.zeros((2, 2, 3))
    joints[1, 0, 0] = 1
    pose = PoseTrack(np.array([0.0, 1 / 30]), joints, ("pelvis", "head"), np.ones((2, 2)))
    meta = {"export_extras": {"fixedRig": {"version": 1}}, "frame_extras": [{"boneSides": {}}, {"boneSides": {}}]}
    cand = Candidate(SourceClip("0" * 64, 0.0, 0.1, 30.0, "x"), pose,
                     FitResult(joints, np.zeros((2, 1)), (), 0.0, 0, 0), Verdict(()), 0.0, meta)
    payload = build_payload(cand)
    assert payload["fixedRig"] == {"version": 1} and "boneSides" in payload["frames"][1]
    assert validate_payload(payload) == []


def test_review_gate_preserves_repeated_wrap_keys_and_rejects_a_changed_pixel(tmp_path, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from exercise_motion_v2.render import capture

    def images(payload, directory, module, cursors):
        buf = BytesIO()
        Image.new("RGBA", (560, 520), "orange").save(buf, "PNG")
        for view in capture.VIEWS:
            for index in range(len(cursors)):
                yield view, index, buf.getvalue()

    monkeypatch.setattr(capture, "review_images", images)
    payload = {"frames": [{}, {}], "loop": {"enabled": True}}
    ref = tmp_path / "expected.json"
    cursors = [0, 1, 1.25, 1.5, 1.75, 1.9, 0, 1]
    ref.write_text(json.dumps({"cursors": cursors, "hashes": {}}))
    with pytest.raises(ValueError, match="24 Phase 9 pixel mismatches"):
        capture.capture(payload, tmp_path, tmp_path, reference=ref)
    actual = json.loads((tmp_path / "images.json").read_text())
    assert actual["hashes"]["front00"] == actual["hashes"]["front06"]
    ref.write_text(json.dumps(actual))
    assert len(capture.capture(payload, tmp_path, tmp_path, reference=ref)) == 24
    actual["hashes"]["side07"] = "changed"
    ref.write_text(json.dumps(actual))
    with pytest.raises(ValueError, match="1 Phase 9 pixel mismatches"):
        capture.capture(payload, tmp_path, tmp_path, reference=ref)
