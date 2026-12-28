"""Contract-driven reference projection and independent negative controls."""
from dataclasses import asdict, replace
from pathlib import Path
import json

import numpy as np
import pytest

from exercise_motion_pkg.fitting.anatomy.fit_geometry import canonical_bilateral_reference
from exercise_motion_v2.contracts import Candidate, Execution, FitResult, PoseTrack, SourceClip, Verdict
from exercise_motion_v2.fit.canonical import bilateral_reference, plant_feet, planted_leg_checks, technique_target
from exercise_motion_v2.orchestrate.clips import load_clips
from exercise_motion_v2.orchestrate.emit import cleaned_motion
from exercise_motion_v2.render.payload import build_payload
from exercise_motion_v2.validate.technique import technique_checks

PAIR = Path(__file__).parents[1] / "fixtures/motion_v2/pair/clips.json"


@pytest.fixture(scope="module")
def observed():
    doc = json.loads(PAIR.read_text())[1]
    payload = json.loads(Path(doc["contact_path"]).read_text())
    names = tuple(payload["jointNames"])
    points = np.array([[f["controlledSourceJoints"][n] for n in names] for f in payload["frames"]])
    return PoseTrack(np.arange(len(points)) / payload["fps"], points, names, np.ones(points.shape[:2]))


def test_pair_declarations_are_approved_input():
    clips, _ = load_clips(PAIR)
    for clip, row in zip(clips, json.loads(PAIR.read_text()), strict=True):
        wear = json.loads(Path(row["contact_path"]).read_text())
        definition = wear["exerciseMotionContract"]["motionContext"]["exerciseDefinition"]
        assert definition["review"]["status"] == "approved"
        assert clip.execution == Execution(**definition["bilateralExecution"])


@pytest.mark.parametrize("policy", [Execution(arms="mirrored"), Execution(legs="mirrored"),
                                    Execution(torso="sagittal"), Execution("mirrored", "mirrored", "sagittal")])
def test_bilateral_reference_matches_legacy_without_editing_source(observed, policy):
    points, names = observed.joints.copy(), observed.joint_names
    expected = canonical_bilateral_reference(points, names, {k: v for k, v in asdict(policy).items() if v})
    actual = bilateral_reference(points, names, policy)
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(points, observed.joints)
    assert all(c.passed for c in technique_checks(actual, names, policy))


@pytest.mark.parametrize("alternating", [False, True])
def test_free_arms_preserve_unilateral_and_alternating_motion(observed, alternating):
    n = observed.joint_names
    x = observed.joints.copy()
    phase = np.sin(np.arange(len(x)) * 2 * np.pi / len(x))
    x[:, n.index("left_wrist"), 1] += .2 * phase
    if alternating:
        x[:, n.index("right_wrist"), 1] -= .2 * phase
    x[:, :, 0] += np.linspace(0, 1, len(x))[:, None]
    pose = replace(observed, joints=x)
    assert technique_target(pose, Execution()) is pose
    only_legs = bilateral_reference(x, n, Execution(legs="mirrored"))
    for name in ("left_wrist", "right_wrist", "pelvis"):
        np.testing.assert_array_equal(only_legs[:, n.index(name)], x[:, n.index(name)])
    assert not all(c.passed for c in technique_checks(x, n, Execution(arms="mirrored")))
    lifted = np.arange(len(x)) < len(x) // 2
    seen = replace(pose, observed_contact={"left_foot": lifted, "right_foot": ~lifted})
    with pytest.raises(ValueError, match="foot leaving the ground"):
        technique_target(seen, Execution(stance="stationary_bilateral"))


def test_sagittal_head_only_required_for_full_mirror_without_override(observed):
    names = observed.joint_names
    policy = Execution("mirrored", "mirrored", "sagittal")
    points = bilateral_reference(observed.joints, names, policy)
    across = points[:, names.index("right_hip")] - points[:, names.index("left_hip")]
    points[:, names.index("head")] += .02 * across / np.linalg.norm(across, axis=1, keepdims=True)
    failed = [c for c in technique_checks(points, names, policy) if not c.passed]
    assert [c.name for c in failed] == ["technique:head"]
    assert failed[0].value == pytest.approx(.02)
    for free in (replace(policy, head="unconstrained"), replace(policy, arms="unconstrained"),
                 replace(policy, legs="unconstrained"), replace(policy, torso="unconstrained")):
        assert all(c.passed for c in technique_checks(points, names, free))


def test_arm_mirroring_preserves_travel_and_independent_foot_contacts(observed):
    policy = Execution(arms="mirrored")
    count = len(observed.joints)
    left = np.arange(count) < count // 2
    travel = np.linspace([0., 0., 0.], [.5, 0., -.2], count)[:, None]
    moving = replace(observed, joints=observed.joints + travel,
                     observed_contact={"left_foot": left, "right_foot": ~left})
    result = technique_target(moving, policy)
    np.testing.assert_allclose(result.joints, technique_target(observed, policy).joints + travel, atol=1e-12)
    np.testing.assert_array_equal(result.observed_contact["left_foot"], left)
    np.testing.assert_array_equal(result.observed_contact["right_foot"], ~left)
    assert all(c.passed for c in technique_checks(result.joints, result.joint_names, policy))
    with pytest.raises(ValueError, match="foot leaving the ground"):
        technique_target(moving, replace(policy, stance="stationary_bilateral"))


def test_planted_knee_on_a_sloped_leg_stays_over_a_turned_out_foot(observed):
    """A wide, turned-out stance: the pitched ankle->toe line must not tilt the knee off the foot's line."""
    n, points = observed.joint_names, observed.joints.copy()
    for side, out in (("left", -1.), ("right", 1.)):
        hip, knee, ankle, foot = (n.index(f"{side}_{part}") for part in ("hip", "knee", "ankle", "foot"))
        points[:, ankle] = points[:, hip] + [out * .3, -.7, 0.]
        points[:, knee] = (points[:, hip] + points[:, ankle]) * .5 + [0., 0., .1]
        points[:, foot] = points[:, ankle] + [out * .08, -.06, .12]
    checks = {c.name: c for c in planted_leg_checks(plant_feet(points, n), n, ("left", "right"))}
    assert checks["plantedKneeOverToes"].value < 1e-6


def test_approved_mirroring_survives_a_fit_the_filter_leaves_alone(observed, monkeypatch):
    from exercise_motion_v2.fit import stabilize
    from exercise_motion_v2.orchestrate import stagefactory

    policy = Execution(arms="mirrored")
    pose = replace(technique_target(observed, policy), execution=policy)
    n, joints = pose.joint_names, pose.joints.copy()
    joints[:, n.index("left_wrist"), 1] += .02  # what the optimiser leaves between the two sides
    fit = FitResult(joints, np.zeros((len(joints), 1)), (), 0., 1, 480)
    monkeypatch.setattr(stagefactory, "v2_fit", lambda *args: fit)
    monkeypatch.setattr(stabilize, "stabilize",
                        lambda points, *args, **kwargs: stabilize.Stabilized(points, False, "range lost", 0., 0.))
    result = stagefactory.build_stages({}).fit(pose, None)
    assert all(c.passed for c in technique_checks(result.joints, n, policy))


def test_cleaned_and_wear_preserve_repeated_parent_ordinals_and_inference_clock(observed):
    n = len(observed.joints)
    clip = SourceClip("sha", 0., 0., 30., "dynamic")
    fit = FitResult(observed.joints, np.zeros((n, 1)), (), 0., 0, 480)
    indices = 70 + np.maximum(0, np.arange(n) - 1)
    meta = dict(sourceFrameIndices=indices, inferenceFrameIndices=10 + np.arange(n), sourceTimesSec=indices / 29.97)
    c = Candidate(clip, observed, fit, Verdict(()), meta=meta)
    wear, cleaned = build_payload(c), cleaned_motion(c)
    assert wear["source"]["activeEndFrame"] == indices[-1]
    for i, (a, b) in enumerate(zip(wear["frames"], cleaned["frames"], strict=True)):
        assert a["sourceFrameIndex"] == b["sourceFrameIndex"] == indices[i]
        assert a["sourceTimeSec"] == b["sourceTimeSec"] == indices[i] / 29.97
        assert b["inferenceFrameIndex"] == 10 + i


def test_numpy_gate_outcomes_serialize_as_true_booleans_and_strings_are_refused():
    from dataclasses import asdict
    from exercise_motion_v2.contracts import Check

    failed = Check("floor", np.bool_(False), .003, .002, "physics")
    assert json.loads(json.dumps(asdict(failed)))["passed"] is False
    with pytest.raises(TypeError, match="boolean"):
        Check("floor", "False", .003, .002, "physics")


def test_approved_contract_drives_execution_and_accessories_before_reconstruction(tmp_path):
    row = json.loads(PAIR.read_text())[0]
    contract = json.loads(Path(row["contact_path"]).read_text())["exerciseMotionContract"]
    contract["requiredPhases"] = ["step_lateral", "push_return_to_start"]
    contract_path = tmp_path / "contract.json"
    contract_path.write_text(json.dumps(contract))
    bench = contract["motionContext"]["requiredAccessories"][0]["id"]
    entry = dict(row, contract_path=str(contract_path), accessory_kinds={bench: "BENCH"})
    del entry["execution"], entry["equipment"]
    manifest = tmp_path / "input.json"
    manifest.write_text(json.dumps([entry]))
    (clip,), _ = load_clips(manifest)
    assert clip.lateral_step and clip.required_phases == tuple(contract["requiredPhases"])
    assert not replace(clip, required_phases=("step_forward",)).lateral_step
    assert clip.execution == Execution(**row["execution"])
    assert clip.equipment == tuple(row["equipment"]) and clip.contract_sha
    del entry["raw_motion_path"]
    entry["video_path"] = "unused"
    for mismatch in ({"execution": {}}, {"equipment": ["DUMBBELL"]}, {"accessory_kinds": {}}):
        manifest.write_text(json.dumps([{**entry, **mismatch}]))
        with pytest.raises(ValueError):
            load_clips(manifest, reconstruct=lambda *args: pytest.fail("unexpected inference"))


@pytest.mark.parametrize("regions, carried", [(["lower_limb"], "front_rack"), (["upper_limb"], "in_hands")])
def test_a_bar_rests_on_the_trunk_only_while_the_arms_hold_still(tmp_path, regions, carried):
    row = json.loads(PAIR.read_text())[0]
    contract = json.loads(Path(row["contact_path"]).read_text())["exerciseMotionContract"]
    bench = contract["motionContext"]["requiredAccessories"][0]["id"]
    contract["motionContext"]["primaryEquipment"] = {"id": contract["motionContext"].get("equipmentId", "bar"),
                                                     "type": "BARBELL"}
    contract["motionContext"]["exerciseDefinition"]["barPosition"] = "front_rack"
    contract["primaryMovingRegions"] = regions
    contract_path = tmp_path / "contract.json"
    contract_path.write_text(json.dumps(contract))
    entry = dict(row, contract_path=str(contract_path), accessory_kinds={bench: "BENCH"})
    del entry["execution"], entry["equipment"]
    manifest = tmp_path / "input.json"
    manifest.write_text(json.dumps([entry]))
    (clip,), _ = load_clips(manifest)
    assert clip.bar_position == carried


@pytest.mark.parametrize("alternating", [False, True])
def test_mirroring_is_imposed_only_when_it_keeps_the_movement(observed, alternating):
    n, x = observed.joint_names, observed.joints.copy()
    phase = .25 * np.sin(np.arange(len(x)) * 2 * np.pi / len(x))
    x[:, n.index("left_wrist"), 1] += phase
    x[:, n.index("right_wrist"), 1] += -phase if alternating else phase
    result = technique_target(replace(observed, joints=x), Execution(arms="mirrored"))
    dropped = [r for r in result.source_repairs if r.kind == "constraint_dropped"]
    if alternating:
        assert result.execution == Execution() and [r.target for r in dropped] == ["arms"]
        np.testing.assert_array_equal(result.joints, x)
    else:
        assert result.execution == Execution(arms="mirrored") and not dropped
