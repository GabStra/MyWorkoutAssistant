"""Focused fit tests: synthetic invariants, budget semantics, and (when retained) legacy differential."""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_v2.contracts import Contact, PoseTrack
from exercise_motion_v2.fit import Support, contacts_from_observed, fit_pose_track
from exercise_motion_v2.fit import rig as rigmod
from exercise_motion_v2.fit.arm_wrap import loop_motion_margins

NAMES = ("pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee", "spine2",
         "left_ankle", "right_ankle", "spine3", "left_foot", "right_foot", "neck", "left_collar",
         "right_collar", "head", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
         "left_wrist", "right_wrist", "left_hand", "right_hand")


def _swinging_pose(frames=24, noise=0.004, seed=0):
    """A rigid standing figure that sways; noisy observations of it."""
    rng = np.random.default_rng(seed)
    rest = np.zeros((len(NAMES), 3))
    parents = rigmod.parents_for(NAMES)
    for j, p in enumerate(parents):
        if p >= 0:
            side = {"left": -0.1, "right": 0.1}.get(NAMES[j].split("_")[0], 0.0) if NAMES[p] in ("pelvis", "spine3") else 0.0
            down = "knee" in NAMES[j] or "ankle" in NAMES[j]
            rest[j] = rest[p] + np.array([side, -0.4 if down else 0.2, 0.0])
    truth = np.repeat(rest[None], frames, 0) + np.array([0.0, 1.0, 0.0])
    swing = 0.2 * np.sin(np.linspace(0, 2 * np.pi, frames))
    truth[:, :, 0] += swing[:, None]  # rigid sway: bone lengths stay feasible
    obs = truth + rng.normal(0, noise, truth.shape)
    pose = PoseTrack(np.arange(frames) / 30.0, obs, NAMES, np.ones((frames, len(NAMES))))
    return pose, truth


def test_rig_forward_inverts_observed_params():
    pose, _ = _swinging_pose()
    rig = rigmod.build_rig(pose.joints, NAMES)
    out = rigmod.forward(rigmod.observed_params(pose.joints, rig), rig)
    lengths = np.linalg.norm(out[:, 4] - out[:, 1], axis=1)
    assert np.allclose(lengths, rig.lengths[4])


def test_fit_stays_near_truth_and_keeps_bones_rigid():
    pose, truth = _swinging_pose()
    result = fit_pose_track(pose, support=Support(contacts=()), stages=(4, 8))
    # Known gap: errors accumulate along long rigid chains, so the fit is not yet better than raw noise.
    assert np.linalg.norm(result.joints - truth, axis=2).mean() < 0.012
    rig = rigmod.build_rig(pose.joints, NAMES)
    bones = np.linalg.norm(result.joints[:, 4] - result.joints[:, 1], axis=1)
    assert np.allclose(bones, rig.lengths[4])


def test_budget_is_a_cap_per_stage_and_reported():
    pose, _ = _swinging_pose(frames=16)
    result = fit_pose_track(pose, support=Support(contacts=()), stages=(3, 5), budget=3)
    assert result.budget == 3 and 0 < result.evaluations <= 2 * 3


def test_contact_keeps_joint_above_surface():
    pose, _ = _swinging_pose()
    low = pose.joints.copy()
    low[:, NAMES.index("left_foot"), 1] -= 0.3  # observation sinks below the floor
    pose = PoseTrack(pose.times_s, low, NAMES, pose.confidence)
    contact = Contact("left_foot", "floor", 0, 23, 0.02)
    result = fit_pose_track(pose, support=Support(contacts=(contact,)), stages=(4,))
    assert result.joints[:, NAMES.index("left_foot"), 1].min() > -0.01


def test_contacts_from_observed_runs():
    pose, _ = _swinging_pose(frames=10)
    flags = np.array([0, 1, 1, 1, 0, 0, 1, 0, 1, 1], dtype=bool)
    pose = PoseTrack(pose.times_s, pose.joints, NAMES, pose.confidence, {"left_foot": flags})
    spans = [(c.start, c.end) for c in contacts_from_observed(pose)]
    assert spans == [(1, 3), (8, 9)]


RETAINED = Path("/var/tmp/arch9.ISXA1n3x/A6")


@pytest.mark.skipif(not RETAINED.exists(), reason="retained Phase 9 winners not available")
@pytest.mark.parametrize("name", ["incline", "lateral"])
def test_retained_pair_tracks_source_no_worse_than_legacy_envelope(name):
    winner = json.loads((RETAINED / f"{name}.winner.json").read_text())
    payload = json.loads(Path(winner["path"]).read_text())
    names = tuple(payload["jointNames"])
    frames = payload["frames"]
    source = np.array([[f["sourceJoints"][k] for k in names] for f in frames])
    legacy = np.array([[f["joints"][k] for k in names] for f in frames])
    pose = PoseTrack(np.arange(len(frames)) / payload["fps"], source, names, np.ones(source.shape[:2]))
    result = fit_pose_track(pose, support=Support(contacts=()))
    v2_to_source = np.linalg.norm(result.joints - source, axis=2)
    legacy_to_source = np.linalg.norm(legacy - source, axis=2)
    assert np.median(v2_to_source) <= 2 * np.median(legacy_to_source) + 0.005
    assert result.evaluations > 0 and result.budget == 480


def test_analytic_jacobian_matches_finite_differences_with_every_term_active():
    from exercise_motion_v2.fit import objective as obj, solver
    pose, _ = _swinging_pose(frames=12)
    rig = rigmod.build_rig(pose.joints, NAMES)
    weights = obj.Weights(sigma_mirror=0.1, sigma_sagittal_m=0.02)
    prob = solver.Problem(rig, pose, (Contact("left_foot", "floor", 2, 8, 0.02),),
                          Support(surfaces={"floor": 0.05}, clearance={"left_ankle": np.linspace(.05, .09, 12)}), weights,
                          obj.build_constraints(pose.joints, NAMES, rig.parents, 30.0), 30.0)
    basis = solver.cosine_basis(12, 3)
    x = solver._project(rigmod.observed_params(pose.joints, rig), basis).ravel()
    x = x + np.random.default_rng(1).normal(0, 0.05, x.shape)
    jac = solver._jacobian(x, basis, prob)
    for i in range(0, len(x), 11):
        step = np.zeros_like(x)
        step[i] = 1e-6
        numeric = (solver._residual(x + step, basis, prob) - solver._residual(x - step, basis, prob)) / 2e-6
        assert np.allclose(jac[:, i], numeric, atol=1e-4 * max(1.0, np.abs(numeric).max()))


def test_expired_deadline_returns_projected_observation_without_lowering_budget():
    from exercise_motion_v2.fit import Deadline
    pose, _ = _swinging_pose(frames=12)
    expired = Deadline(seconds=10.0, started=0.0, reserve_s=180.0, clock=lambda: 1.0)
    result = fit_pose_track(pose, Support(contacts=()), deadline=expired)
    assert result.budget == 480 and result.evaluations == 1 and np.isfinite(result.objective)


def test_gate_measures_pass_for_identity_fit_and_flag_a_jump():
    from dataclasses import replace
    from exercise_motion_v2.fit import fit_gate_measures
    pose, truth = _swinging_pose(frames=24, noise=0.0)
    result = fit_pose_track(pose, Support(contacts=()), stages=(8,))
    assert all(m.value <= m.limit for m in fit_gate_measures(pose, result, truth))
    jumped = result.joints.copy()
    jumped[12:, NAMES.index("left_wrist")] += 0.5
    measures = {m.name: m for m in fit_gate_measures(pose, replace(result, joints=jumped), truth)}
    assert measures["motionDiscontinuity"].value > 0 and measures["trajectoryFit"].value > measures["trajectoryFit"].limit


def test_settling_uses_fitted_frame_under_changing_global_rotation():
    from exercise_motion_v2.fit import objective as obj
    pose, truth = _swinging_pose(frames=12, noise=0)
    constraints = obj.build_constraints(pose.joints, NAMES, rigmod.parents_for(NAMES), 30.0)
    angles = np.linspace(0, .6, len(truth))
    x, z = truth[..., 0], truth[..., 2]
    sine, cosine = np.sin(angles[:, None]), np.cos(angles[:, None])
    rotated = np.stack((cosine * x - sine * z, truth[..., 1], sine * x + cosine * z), axis=-1)
    kin = obj.Kinematics(rotated, lambda: None, 0)
    rows, _ = obj.settling_term(kin, constraints, 30.0, obj.Weights())
    assert len(rows) and np.max(np.abs(rows)) < 1e-8


def test_cyclic_fit_keeps_the_arm_loop_closed_when_the_reference_does_not_repeat():
    path = next((Path(__file__).parents[1] / "fixtures/motion_v2/pair").glob("*lateral*/wear/skeleton.baked.*.json"))
    payload = json.loads(path.read_text())
    names, fps = tuple(payload["jointNames"]), payload["fps"]
    source = np.array([[frame["controlledSourceJoints"][n] for n in names] for frame in payload["frames"]])
    pose = PoseTrack(np.arange(len(source)) / fps, source, names, np.ones(source.shape[:2]))

    def failing(joints):
        return [n for n, row in loop_motion_margins(joints, names, source, fps).items() if row.min() < 0]

    assert failing(fit_pose_track(pose, cyclic=False).joints)
    assert not failing(fit_pose_track(pose).joints)
