"""Differential tests of the v2 physics stage against legacy on retained Phase 8 skeletons."""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_v2.physics import evaluate
from exercise_motion_v2.physics.support import infer_bench, pad_from_pose, pad_gaps
from exercise_motion_v2.physics.torso import torso_shell

ROOT = Path("/var/tmp/motion8.ASqgRcSq/A8/pair")
CLIPS = {
    "incline": ROOT / "incline-dumbbell-bench-press-001-luxwvgrpwrk/wear/skeleton.baked.source-1.adaptive-baseline.json",
    "lateral": ROOT / "dumbbell-lateral-raise-001-c-54btu2cic-window-02-10983-20983/wear/skeleton.baked.full-input.adaptive-baseline.json",
}


def load(key):
    if not CLIPS[key].exists():
        pytest.skip("retained skeleton not available")
    p = json.loads(CLIPS[key].read_bytes())
    names = p["jointNames"]
    pts = np.array([[f["joints"][n] for n in names] for f in p["frames"]])
    return p, names, pts


def legacy_pads(p):
    pads = []
    for o in p["equipmentConstraints"]["scene"]["objects"]:
        if o["kind"] == "BENCH":
            pose, box = o["poses"][0], o["parts"][0]
            pads.append(pad_from_pose(o["surfaceId"], pose["translation"], pose["quaternionXYZW"],
                                      box["end"][0], box["end"][2], o["supportJoints"]))
    return pads


@pytest.mark.parametrize("key", ["incline", "lateral"])
def test_torso_shell_matches_legacy_exactly(key):
    from exercise_motion_pkg.fitting.anatomy.render_geometry import native_torso_shell_geometry
    _, names, pts = load(key)
    legacy = native_torso_shell_geometry(pts, names)["vertices"]
    assert np.abs(torso_shell(pts, names) - legacy).max() < 1e-9


def test_incline_support_gap_is_measured_not_masked():
    from exercise_motion_pkg.fitting.contacts.bench_contact import contact_errors
    p, names, pts = load("incline")
    pads = legacy_pads(p)
    rep = evaluate(pts, names, p["fps"], pads=pads)
    n = len(pts)
    old = [np.asarray(g) for g in contact_errors(
        pts, names, [(o, np.tile(pd.center, (n, 1)), np.tile(pd.axes, (n, 1, 1)))
                     for o, pd in zip([{"surfaceId": x.surface, "parts": [{"end": [x.half_x, 0, x.half_z]}],
                                        "supportJoints": list(x.support_joints)} for x in pads], pads)])]
    new = {g.surface: g.gap_m for g in rep.pad_gaps}
    for pd, o in zip(pads, old):
        assert np.abs(new[pd.surface] - o).max() < 1e-9
    gaps = {g.surface: g for g in rep.pad_gaps}
    assert gaps["backrest"].max_gap_m * 1000 == pytest.approx(8.31, abs=0.01)
    assert gaps["seat"].max_gap_m * 1000 == pytest.approx(5.86, abs=0.01)
    assert int(gaps["seat"].lifted.sum()) == 27
    assert rep.known_gaps and "pads lifted" in rep.known_gaps[0]
    assert all(c.passed for c in rep.checks if c.name == "pad_penetration_m")


def test_inferred_bench_keeps_the_trunk_on_the_pads():
    """Approved over legacy's placement (mid gap range, which lifts frames by construction)."""
    from exercise_motion_v2.physics.support import PENETRATION_LIMIT_M

    p, names, pts = load("incline")
    shell = torso_shell(pts, names)
    legacy = {pd.surface: pad_gaps(shell, pd) for pd in legacy_pads(p)}
    for pad in infer_bench(pts, names, shell):
        gaps = pad_gaps(shell, pad)
        assert gaps.lifted.sum() <= legacy[pad.surface].lifted.sum()
        assert -gaps.gap_m.min() <= PENETRATION_LIMIT_M


@pytest.mark.parametrize("key", ["incline", "lateral"])
def test_observed_contact_matches_legacy_and_native_gates_pass(key):
    p, names, pts = load(key)
    tracks = p["fixedRig"]["contactFootTracks"]
    observed = {f"{s}_foot": np.array(tracks[s]["active"], bool) for s in ("left", "right")}
    rep = evaluate(pts, names, p["fps"], observed_contact=observed, reference=pts, infer_pads=key == "incline")
    for foot in rep.feet:
        assert (foot.in_contact == np.array(tracks[foot.side]["active"], bool)).all()
    failed = [m.name for m in rep.measures if m.value > m.limit]
    assert failed == [], failed
    assert abs(rep.floor_y - p["renderFloorY"]) < 0.02


def test_geometric_contact_is_kept_separate_for_incline_right_foot():
    p, names, pts = load("incline")
    tracks = p["fixedRig"]["contactFootTracks"]
    observed = {"right_foot": np.array(tracks["right"]["active"], bool)}
    right = next(f for f in evaluate(pts, names, p["fps"], observed_contact=observed).feet if f.side == "right")
    assert int(right.in_contact.sum()) == 59 and int(right.geometric_contact.sum()) > 59


def test_articulation_on_retained_clips():
    for key in ("incline", "lateral"):
        p, names, pts = load(key)
        rep = evaluate(pts, names, p["fps"])
        assert rep.articulation.bone_drift < 0.05
        assert not rep.articulation.violations
