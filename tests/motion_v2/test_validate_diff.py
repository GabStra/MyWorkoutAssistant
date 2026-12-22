"""Validation tests on small retained fixtures (tests/fixtures/motion_v2/validate); no /var/tmp needed.

Legacy is imported only for the acceptance-policy parity test.
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import validate_fixtures as fx  # noqa: E402

from exercise_motion_v2.contracts import Candidate, FitResult, PoseTrack, SourceClip, SourceTargets, Verdict, Check  # noqa: E402
from exercise_motion_v2.render.sampler import seam_metrics  # noqa: E402
from exercise_motion_v2.validate import decision  # noqa: E402
from exercise_motion_v2.validate import (DenseSamples, Evidence, Measure, evidence, kinematics,  # noqa: E402
                                         policy, validate_artifact, validate_raw_motion)
from exercise_motion_v2.validate.acceptance import decide  # noqa: E402
from exercise_motion_v2.validate.select import (score_components, select, selection_score,  # noqa: E402
                                               source_excursion_fidelity)

PHYSICS_GATES = list(policy.MEASURED_GATES)


def _evidence(art, meta, **overrides):
    """Passing evidence: producer measures at their limit, stored joints repeated as the dense sampler."""
    measures = tuple(Measure(n, 0.0, 1.0, "test") for n in PHYSICS_GATES)
    dense = tuple(DenseSamples(o, 16, art.cyclic, np.repeat(art.joints, 16, axis=0)) for o in (0.0, 0.5))
    base = dict(bound_to=art.digest, measures=measures, dense=dense, terminal_gate=meta["gate"])
    return Evidence(**{**base, **overrides})


def _verdict(art, ev=None, **kw):
    """Native verdict. Stand-in target: the retained reference limbs placed on the candidate's root track
    (the real fit target is placement-corrected the same way); seam numbers come from the render stage."""
    placed = art.reference - art.reference[:, art.root:art.root + 1] + art.joints[:, art.root:art.root + 1]
    targets = SourceTargets(placed, np.ones((len(art.joints) - 1, len(art.names), 1)))
    return validate_artifact(art, ev, targets=targets, seam=seam_metrics(art.joints, art.names), **kw)


@pytest.fixture(scope="module", params=["incline", "lateral"])
def winner(request):
    art, meta = fx.load(request.param)
    return request.param, art, meta


def test_recomputed_gates_agree_with_legacy_booleans(winner):
    _, art, meta = winner
    mine = {c.name: c.passed for c in _verdict(art).checks if c.name in policy.ARTIFACT_GATES}
    assert set(mine) == set(policy.ARTIFACT_GATES)
    assert all(mine[n] == meta["recorded"]["checks"][n] for n in mine), mine


def test_complete_evidence_accepts_and_lateral_seam_stays_visible(winner):
    case, art, meta = winner
    verdict = _verdict(art, _evidence(art, meta))
    assert verdict.accepted, [c for c in verdict.checks if not c.passed]
    if case == "lateral":
        assert any(g.startswith("loop_seam_step:left_wrist") and ":63.55mm_" in g for g in verdict.known_gaps)


def test_recorded_legacy_verdicts_cross_check(winner):
    _, _, meta = winner
    assert all(c.passed for c in evidence.recorded_physical_checks(meta["recorded"]["checks"]))


@pytest.mark.parametrize("breakage,expected", [
    ("unbound", {"bound:evidence"}),
    ("measure_over", {"measure:contacts"}),
    ("measure_missing", {"missing:playback"}),
    ("below_floor", {"dense0:margins", "dense0.5:margins"}),
    ("no_dense", {"dense0:supplied", "dense0.5:supplied"}),
    ])
def test_each_breakage_is_caught_by_exactly_its_gate(winner, breakage, expected):
    _, art, meta = winner
    ev = _evidence(art, meta)
    if breakage == "unbound":
        ev = replace(ev, bound_to="other")
    elif breakage == "measure_over":
        ev = replace(ev, measures=tuple(Measure(m.name, 2.0 if m.name == "contacts" else m.value, m.limit, m.owner)
                                        for m in ev.measures))
    elif breakage == "measure_missing":
        ev = replace(ev, measures=tuple(m for m in ev.measures if m.name != "playback"))
    elif breakage == "below_floor":
        low = art.joints.copy()
        low[:, :, 1] -= 0.05
        ev = replace(ev, dense=tuple(replace(d, joints=np.repeat(low, 16, axis=0)) for d in ev.dense))
    elif breakage == "no_dense":
        ev = replace(ev, dense=())
    failed = {c.name for c in _verdict(art, ev).checks if not c.passed}
    assert expected <= failed and all(f in expected or f.startswith("dense") for f in failed), failed


def test_noisy_geometry_fails_recomputed_gates(winner):
    _, art, meta = winner
    noisy = replace(art, joints=art.joints + np.random.default_rng(0).normal(0, 0.01, art.joints.shape))
    failed = {c.name for c in _verdict(noisy, _evidence(art, meta)).checks if not c.passed}
    assert {"jerk", "fixedRig", "bound:evidence"} <= failed


def test_missing_evidence_never_accepts(winner):
    assert not _verdict(winner[1]).accepted


def test_raw_120_frame_input_rejected_and_cleaned_input_accepted():
    joints, names, fps = fx.load_raw("raw")
    legacy = json.loads((fx.DIR / "incline_rawgate.json").read_text())
    verdict = validate_raw_motion(joints, names, fps)
    assert len(joints) == 120 and legacy["passed"] is False
    assert not verdict.accepted and verdict.checks[0].value == 120.0
    assert validate_raw_motion(*fx.load_raw("cleaned")).accepted


def test_source_articulation_matches_legacy_recorded_change(winner):
    case, art, _ = winner
    legacy = {"incline": 2.619899627302833, "lateral": 13.191109480525176}[case]
    assert kinematics.source_articulation_check(art.joints, art.reference, art.names).value == pytest.approx(legacy, rel=1e-9)


def test_lateral_bridge_step_is_a_visible_gap_not_a_failure():
    art, meta = fx.load("lateral")
    verdict = _verdict(art, _evidence(art, meta))
    assert verdict.accepted
    assert any(g.startswith("loop_bridge_step:") for g in verdict.known_gaps)  # legacy: 2.68x median step, 4.5% of body


def test_seam_policy_requires_numbers_for_cyclic_and_fails_far_endpoints():
    art, meta = fx.load("incline")
    ev = _evidence(art, meta)
    targets = SourceTargets(art.reference - art.reference[:, art.root:art.root + 1] + art.joints[:, art.root:art.root + 1],
                            np.ones((len(art.joints) - 1, len(art.names), 1)))
    missing = validate_artifact(art, ev, targets=targets)
    assert "missing:seam" in {c.name for c in missing.checks if not c.passed}
    far = {**seam_metrics(art.joints, art.names), "endpointMaxDistance": 0.5}
    failed = {c.name for c in validate_artifact(art, ev, targets=targets, seam=far).checks if not c.passed}
    assert failed == {"terminal:loop_endpoint"}


def test_loop_seam_measure_required_only_for_cyclic_clips():
    art, meta = fx.load("incline")
    ev = _evidence(art, meta, measures=tuple(Measure(n, 0.0, 1.0, "t") for n in PHYSICS_GATES if n != "loopSeam"))
    assert "missing:loopSeam" in {c.name for c in _verdict(art, ev).checks if not c.passed}
    open_clip = replace(art, cyclic=False)
    names = {c.name for c in _verdict(open_clip, replace(ev, dense=tuple(replace(d, cyclic=False, joints=d.joints[:-15])
                                                                       for d in ev.dense))).checks}
    assert "missing:loopSeam" not in names and "missing:seam" not in names


def test_terminal_gate_record_reflects_native_verdict(winner):
    _, art, meta = winner
    seam = seam_metrics(art.joints, art.names)
    ok = _verdict(art, _evidence(art, meta))
    record = evidence.terminal_gate_from_checks(art, ok.checks, seam)
    assert record["passed"] and record["loopBridge"]["playbackSeam"]["seamContinuous"] and not record["rejectionReasons"]
    bad = _verdict(art, _evidence(art, meta, measures=()))
    failed = evidence.terminal_gate_from_checks(art, bad.checks, seam)
    assert not failed["passed"] and "missing:bodySupport" in failed["rejectionReasons"]
    assert not failed["supportGeometry"]["passed"]


def test_legacy_terminal_replay_is_optional_parity(winner):
    _, art, meta = winner
    plain = _verdict(art, _evidence(art, meta, terminal_gate=None))
    with_parity = _verdict(art, _evidence(art, meta, terminal_gate=meta["gate"]))
    assert not [c for c in plain.checks if c.name.startswith("parity:")]
    assert with_parity.accepted and [c for c in with_parity.checks if c.name.startswith("parity:")]


@pytest.mark.parametrize("case,expected", [("incline", 0.9100096710549567), ("lateral", 0.9779494784661645)])
def test_selector_reproduces_legacy_scores(case, expected):
    _, meta = fx.load(case)
    parts = meta["scoreComponents"]
    comps = score_components(parts["identity"], phase_complete=parts["phaseCompleteness"] == 1.0,
                             source_fidelity=parts["sourceOutputFidelity"], readability=parts["readability"],
                             kinematic=parts["kinematicPlausibility"])
    assert selection_score(comps, meta["warnings"]) == pytest.approx(expected, abs=1e-12)


def _ranges(**joints):
    return {name: {"minDegrees": 10., "maxDegrees": 10. + angle} for name, angle in joints.items()}


def test_source_excursion_cannot_move_to_another_side_or_joint():
    observed = {"left": _ranges(shoulder=100, elbow=30), "right": _ranges(elbow=50)}
    fitted = {"left": _ranges(shoulder=25, elbow=120), "right": _ranges(elbow=100)}
    assert source_excursion_fidelity(dict(observed=observed, fitted=fitted, target=fitted)) == 0.5
    assert source_excursion_fidelity(dict(observed=observed, fitted=observed)) == 1.
    assert source_excursion_fidelity(dict(observed=observed, fitted={"right": fitted["right"]})) is None


def test_unilateral_excursion_ignores_stationary_side_and_splits_equal_peaks():
    observed = {"left": _ranges(knee=0), "right": _ranges(elbow=80, shoulder=80)}
    fitted = {"left": _ranges(knee=90), "right": _ranges(elbow=40, shoulder=100)}
    assert source_excursion_fidelity(dict(observed=observed, fitted=fitted)) == 0.75


@pytest.mark.parametrize("observed", [{}, {"left": _ranges(knee=0)},
                                      {"left": _ranges(shoulder=float("nan"))}, {"left": _ranges(elbow=-2)}])
def test_unmeasured_excursion_is_unknown(observed):
    assert source_excursion_fidelity(dict(observed=observed, fitted={"left": _ranges(elbow=20)})) is None


def test_select_prefers_best_accepted_and_ignores_rejected():
    clip = SourceClip("sha", 0.0, 1.0, 30.0, "x")
    pose = PoseTrack(np.array([0.0]), np.zeros((1, 1, 3)), ("a",), np.ones((1, 1)))
    fit = FitResult(np.zeros((1, 1, 3)), np.zeros((1, 1)), (), 0.0, 0, 0)
    ok, bad = Verdict(()), Verdict((Check("g", False, 1.0, 0.0, "t"),))
    best = Candidate(clip, pose, fit, ok, 0.9)
    assert select([Candidate(clip, pose, fit, bad, 0.99), Candidate(clip, pose, fit, ok, 0.5), best]) is best
    assert select([Candidate(clip, pose, fit, bad, 0.99)]) is None


ACCEPTANCE_CASES = [
    ({"loopContinuityRequired": False, "x": {"required": True, "passed": True}}, {"passed": True}, [], []),
    ({}, {"passed": True}, [], []),
    ({"a": {"required": True, "passed": None}}, {"passed": True}, [], []),
    ({"a": 1}, {"advisoryOnly": True}, [], []),
    ({"a": 1}, {"passed": True}, ["final_render_blank"], []),
    ({"a": 1}, {"passed": True}, ["source_identity_mismatch"], []),
    ({"a": 1}, {"passed": True}, ["raw_reconstruction_kinematic_artifact"], []),
    ({"a": 1}, {"passed": True}, ["source_support_observation_invalid"], []),
    ({"a": 1}, {"passed": True}, ["physical_balance_requires_review"], []),
    ({"a": 1}, {"failureOwner": "review"}, [], []),
    ({"a": 1}, {"failureOwner": "motion_output"}, [], ["wrong_motion"]),
    ({"a": 1}, {"passed": False}, [], []),
    ({"skippedReasons": ["materialized_output_skeleton_missing"]}, {"passed": True}, [], []),
]


@pytest.mark.parametrize("metrics,review,det,rev", ACCEPTANCE_CASES)
def test_acceptance_policy_matches_legacy(metrics, review, det, rev):
    from exercise_motion_pkg.validation.acceptance import decide_acceptance
    old = decide_acceptance(metrics, review, deterministic_rejections=det, review_rejections=rev)
    new = decide(metrics, review, deterministic_rejections=det, review_rejections=rev)
    assert (new.status, new.owner, new.reasons, new.can_regenerate) == (
        old.status, old.failure_owner, old.reasons, old.can_regenerate_motion)
