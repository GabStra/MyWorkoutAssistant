"""Contact fusion, alternation, source agreement, bar placement, approval, review and fallback controls."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.alternation import alternation_check, loop_problem
from exercise_motion_v2.contracts import SMPL_NAMES, digest
from exercise_motion_v2.discovery import definition
from exercise_motion_v2.discovery.model import ClientError, Window
from exercise_motion_v2.orchestrate import bake_adapter, final_review, intent, stagefactory
from exercise_motion_v2.physics.grip import palm_center
from exercise_motion_v2.physics.grip_held import select_held
from exercise_motion_v2.physics.hold import hold_bar
from exercise_motion_v2.source.contact_fusion import fuse
from exercise_motion_v2.source.load import SourceError
from exercise_motion_v2.source.projection import ContactSpan, SourceEvidence
from exercise_motion_v2.validate.source_agreement import Observation, source_agreement
from motion_fixtures import at, bone_lengths, standing, swing

STATIC = ("left_ankle", "left_foot", "right_ankle", "right_foot", "left_wrist", "right_wrist")


def static(p, frames=30):
    return {"jointNames": list(STATIC), "probability": [[p] * 4 + [0., 0.]] * frames}


def fused(evidence=SourceEvidence(), **kwargs):
    return fuse(evidence, names=SMPL_NAMES, joints=standing(), track_parents=np.arange(30), **kwargs)


def test_stationary_predictions_claim_planted_feet_and_report_gaps():
    result, record = fused(static=static(.99))
    assert sorted(c.joint for c in result.contacts) == ["left_foot", "right_foot"]
    assert all((c.start_ratio, c.end_ratio) == (0., 1.) for c in result.contacts)
    assert record["sources"] == ["gvhmr"] and "feco" in record["unavailable"]
    for probability in (.05, .5):  # moving, or undecided: no contact either way
        assert not fused(static=static(probability))[0].contacts


def test_disagreement_drops_the_contact_and_foreign_receipts_are_rejected():
    visual = SourceEvidence(contacts=(ContactSpan("left_foot", 0., 1.),), covered_feet=("left_foot",))
    result, record = fused(visual, static=static(.05))
    assert not [c for c in result.contacts if c.joint == "left_foot"]
    assert record["conflicts"]["left_foot"] == 30 and "left_foot" in result.covered_feet
    with pytest.raises(SourceError, match="do not match"):
        fused(static=static(.99, frames=12))
    feco = {"identity": {"sourceVideoSha256": "a", "poseSha256": "b"}, "result": {}, "resultSha256": "c"}
    with pytest.raises(SourceError, match="another video or pose"):
        fused(feco=feco, pose_record={"sourceVideoSha256": "other"}, exposure_parents=list(range(30)))


def curls(left, right):
    points = standing(90)
    for side, angles in (("left", left), ("right", right)):
        points = swing(points, (side + "_wrist", side + "_hand"), side + "_elbow", angles)
    return points


def pulse(start, frames=30):
    angles = np.zeros(90)
    angles[start:start + frames] = 2. * np.sin(np.linspace(0, np.pi, frames))
    return angles


def test_alternation_requires_each_side_once_in_turn():
    assert alternation_check(curls(pulse(8), pulse(50)), SMPL_NAMES).passed
    assert "same time" in loop_problem(curls(pulse(20), pulse(20)), SMPL_NAMES) or "all move together" in \
        loop_problem(curls(pulse(20), pulse(20)), SMPL_NAMES)
    assert not alternation_check(curls(pulse(20), np.zeros(90)), SMPL_NAMES).passed
    twice = pulse(2, 20) + pulse(62, 20)
    assert "one excursion per side" in loop_problem(curls(twice, pulse(32, 20)), SMPL_NAMES)


FRONTAL = np.array([[0., 0., -1.], [0., 1., 0.], [1., 0., 0.]])
TIMES = np.arange(30) / 30.


def observe(points):
    camera = points @ FRONTAL.T
    image = np.stack([camera[..., 0], -camera[..., 1]], axis=-1)
    return Observation(TIMES, image, np.ones(image.shape[:2]), SMPL_NAMES, FRONTAL, (1., 0.), False)


def test_source_agreement_flags_a_different_pose_and_exchanged_sides_only():
    angles = np.linspace(0, 1.3, 30)
    shown = swing(standing(), ("left_elbow", "left_wrist", "left_hand"), "left_shoulder", angles, axis=0)
    report, gaps = source_agreement(shown, SMPL_NAMES, TIMES, observe(shown))
    assert not gaps and report["limbs"]["left_arm"]["judged"]
    _, gaps = source_agreement(standing(), SMPL_NAMES, TIMES, observe(shown))
    assert any(g.startswith("source_disagreement:left_arm") for g in gaps)
    swapped = [at(n.replace("left_", "x_").replace("right_", "left_").replace("x_", "right_")) for n in SMPL_NAMES]
    _, gaps = source_agreement(shown[:, swapped], SMPL_NAMES, TIMES, observe(shown))  # same shape, labels exchanged
    assert any("sides_may_be_swapped" in g for g in gaps)


def held_forward(x):
    points = standing()
    for name in ("left_elbow", "right_elbow"):
        points[:, at(name), 0] += x / 2
    for name in ("left_wrist", "right_wrist", "left_hand", "right_hand"):
        points[:, at(name), 0] += x
    return points


def clearances(points):
    return select_held(points, SMPL_NAMES, "BARBELL").margins_m


def test_bar_inside_the_body_is_pushed_out_with_constant_spacing_and_bones():
    inside = held_forward(0.)
    inside[:, at("left_wrist"), 2] += np.linspace(0, .06, 30)
    assert clearances(inside).min() < 0
    held = hold_bar(inside, SMPL_NAMES, 30., loop=False)
    assert clearances(held).min() >= 0
    spacing = np.linalg.norm(palm_center(held, SMPL_NAMES, "right") - palm_center(held, SMPL_NAMES, "left"), axis=1)
    assert np.ptp(spacing) < .005
    np.testing.assert_allclose(bone_lengths(held), bone_lengths(inside), atol=1e-6)
    np.testing.assert_array_equal(held[:, :at("left_elbow")], inside[:, :at("left_elbow")])


def test_clear_bar_is_left_where_it_is():
    clear = held_forward(.3)
    assert clearances(clear).min() > .006
    np.testing.assert_allclose(hold_bar(clear, SMPL_NAMES, 30., loop=False), clear, atol=.003)


EXERCISE = {"id": "e1", "name": "Cable Curl", "exerciseType": "STRENGTH", "equipmentId": "d",
            "primaryEquipment": {"id": "d", "type": "DUMBBELLS", "name": "Dumbbells"}, "requiredAccessories": [],
            "muscleGroups": [], "secondaryMuscleGroups": []}


def reply():
    pose = {k: v[0] for k, v in definition.POSE_ENUMS.items()}
    values = {k: v[0] for k, v in definition.ENUMS.items()}
    return {**values, "contacts": [], **{k: "Curl the weight up and down." for k in definition.SENTENCES},
            "startPosition": "standing", "endPosition": "standing",
            "requiredPhases": ["lift the weight up fully"], "primaryMovingRegions": ["upper_limb"],
            "referenceRegions": ["torso"], "startPoseConstraints": pose, "endPoseConstraints": pose}


def test_approval_needs_the_digest_of_exactly_the_reviewed_document():
    review = definition.review_document(EXERCISE, definition.build_contract(EXERCISE, reply()))
    confirmation = definition.review_digest(review)[:16]
    assert definition.approve(review, confirmation, "2026-01-01T00:00:00Z")["status"] == "approved"
    for bad in ("", confirmation[:8], "0" * 16):
        with pytest.raises(definition.DefinitionError, match="confirmation"):
            definition.approve(review, bad, "2026-01-01T00:00:00Z")
    review["contract"]["definingAction"] = "something else entirely now"
    with pytest.raises(definition.DefinitionError):
        definition.approve(review, confirmation, "2026-01-01T00:00:00Z")
    with pytest.raises(definition.DefinitionError, match="differs"):
        definition.approve(review, definition.review_digest(review)[:16], "2026-01-01T00:00:00Z")
    with pytest.raises(definition.DefinitionError):
        definition.build_contract(EXERCISE, {**reply(), "completionMode": "whatever"})


def test_body_position_settles_what_the_model_cannot_contradict():
    side = {**reply(), "completionMode": "stable_hold", "startPosition": "lying_on_side",
            "endPosition": "lying_on_side", "groundContactMode": "none", "arms": "mirrored"}
    contract = definition.build_contract(EXERCISE, side)
    pose = contract["startPoseConstraints"]
    assert (pose["supportMode"], pose["torsoOrientation"], pose["stance"]) == ("lying", "horizontal", "any")
    assert contract["bilateralExecution"]["arms"] == "unconstrained" and contract["groundContactMode"] == "continuous"
    for bad in ({**side, "endPosition": "standing"}, {**reply(), "definingAction": "Hold this isom"}):
        with pytest.raises(definition.DefinitionError):
            definition.build_contract(EXERCISE, bad)


def test_output_review_judges_intent_and_only_warns_about_the_video():
    """Frozen, wrongly equipped and wrong-handed figures fail on their joints; the video is never consulted."""
    def figure(swing_deg=90.0, holding="right", moving="right"):
        frames = []
        for t in np.linspace(0, 2 * np.pi, 12):
            joints = {}
            for side, x in (("left", .2), ("right", -.2)):
                bend = np.radians(swing_deg * (1 - np.cos(t)) / 2) if side == moving else 0.0
                joints.update({f"{side}_shoulder": [x, 1.4, 0], f"{side}_elbow": [x, 1.1, 0],
                               f"{side}_wrist": [x, 1.1 - .3 * np.cos(bend), .3 * np.sin(bend)],
                               f"{side}_hip": [x / 2, .9, 0], f"{side}_knee": [x / 2, .5, 0],
                               f"{side}_ankle": [x / 2, .1, 0]})
            frames.append({"joints": joints})
        dumbbell = {"kind": "DUMBBELL", "contacts": {f"{holding}_hand": [0, 0, 0]}}
        return {"frames": frames, "equipmentConstraints": {"scene": {"objects": [dumbbell]}}}

    contract = {"completionMode": "return_to_start", "primaryMovingRegions": ["upper_limb"],
                "referenceRegions": ["torso"], "motionContext": {"primaryEquipment": {"type": "DUMBBELL"}}}

    def failed(payload):
        return {key for key, problems in intent.judge(payload, contract)[0].items() if problems}

    assert failed(figure()) == set()
    assert failed(figure(swing_deg=0.0)) == {"movementMatchesIntent"}
    assert failed(figure(holding="left")) == {"movementMatchesIntent"}
    assert failed({**figure(), "equipmentConstraints": {}}) == {"equipmentPlacement"}


def test_frozen_or_straight_joints_are_measured_against_the_detector():
    """A figure with straight frozen elbows and knees must fail where the person bends them."""
    names = [f"{side}_{joint}" for side in ("left", "right")
             for joint in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")]
    bent = {"shoulder": [.5, .2], "elbow": [.5, .3], "wrist": [.6, .3], "hip": [.5, .5], "knee": [.6, .5],
            "ankle": [.6, .6]}
    pose = {"imageWidth": 100, "imageHeight": 100, "frames": [
        {"sourceTimeSec": t / 10, "joints": {n: bent[n.split("_")[1]] for n in names},
         "jointConfidence": {n: .9 for n in names}} for t in range(4)]}

    def rows(points):
        return [{"joints": {n: [*points[n.split("_")[1]], 0.] for n in names}} for _ in range(4)]

    times = [t / 10 for t in range(4)]
    assert final_review.joint_mismatches(rows(bent), times, pose) == ([], 4)
    straight = {"shoulder": [.5, .2], "elbow": [.5, .3], "wrist": [.5, .4], "hip": [.5, .5], "knee": [.5, .6],
                "ankle": [.5, .7]}
    bad, measured = final_review.joint_mismatches(rows(straight), times, pose)
    assert measured == 4 and len(bad) == 4


class Client:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def ask(self, prompt, images, timeout_s):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_source_review_fails_closed_and_is_bound_to_its_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(final_review.edge, "review_frames", lambda video, window: [b"frame"])
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"one")
    verdict = {**{key: True for key in final_review.SOURCE_CRITERIA}, "reason": "ok"}
    passed = final_review.review_source(video, Window(0, 1), {}, Client(json.dumps(verdict)))
    assert passed.passed
    record = tmp_path / "review.json"
    final_review.save_review(record, passed)
    assert final_review.review_is_current(record, passed.subject)
    video.write_bytes(b"two")
    changed = final_review.review_source(video, Window(0, 1), {}, Client(json.dumps(verdict)))
    assert not final_review.review_is_current(record, changed.subject)
    for answer in (ClientError("down"), "not json", json.dumps({**verdict, "bodyVisible": "yes"})):
        client = Client(answer)
        review = final_review.review_source(video, Window(0, 1), {}, client)
        assert not review.passed and review.status == "unavailable" and client.calls == final_review.ATTEMPTS


@pytest.mark.parametrize("extra,reason", [(["--wave-manifest", "w.json"], "no v2 equivalent"),
                                          ([], "no prepared v2Clip")])
def test_bake_adapter_forwards_the_untouched_arguments_when_v2_cannot_serve(tmp_path, monkeypatch, extra, reason):
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps({"exercises": [{"slug": "x", "exerciseMotionContract": {"a": 1},
                                                     "motionContext": {"b": 2}, "candidates": [{}]}]}))
    calls = []
    monkeypatch.setattr(bake_adapter, "run_legacy", lambda argv: calls.append(argv) or 7)
    argv = ["bake-and-rank", "--candidates-json", str(candidates), "--workspace", str(tmp_path / "w"), *extra]
    args = SimpleNamespace(legacy_args=list(argv), engine="v2", v2_backend=None, accept_no_visual_review=False,
                           three_module=None, llama_url="")
    assert bake_adapter.command(args) == 7 and calls == [argv]
    assert reason in json.loads((tmp_path / "w" / bake_adapter.ADAPTER_RECEIPT).read_text())["fallbackReason"]
    monkeypatch.delenv(bake_adapter.ENGINE_ENV, raising=False)
    args.engine = None
    assert bake_adapter.command(args) == 7 and len(calls) == 2  # v2 is the default and still falls back
    (tmp_path / "w" / bake_adapter.ADAPTER_RECEIPT).unlink()
    monkeypatch.setenv(bake_adapter.ENGINE_ENV, "legacy")
    assert bake_adapter.command(args) == 7 and len(calls) == 3
    assert not (tmp_path / "w" / bake_adapter.ADAPTER_RECEIPT).exists()  # the switch-back runs no v2 code


def test_generation_gaps_follow_supported_equipment():
    contract = definition.build_contract(
        {**EXERCISE, "primaryEquipment": {"id": "d", "type": "BARBELL", "name": "Barbell"}},
        {**reply(), "barPosition": "upper_back"})
    assert definition.generation_gaps(contract, {}) == []


def test_a_barbell_definition_must_say_where_the_bar_is_carried():
    barbell = {**EXERCISE, "primaryEquipment": {"id": "d", "type": "BARBELL", "name": "Barbell"}}
    assert "barPosition" in definition.draft_schema(barbell)["required"]
    assert "barPosition" not in definition.draft_schema(EXERCISE)["required"]
    with pytest.raises(definition.DefinitionError, match="barPosition"):
        definition.build_contract(barbell, reply())
    contract = definition.build_contract(barbell, {**reply(), "barPosition": "other"})
    assert definition.generation_gaps(contract, {}) == ["barPosition 'other' is not supported"]
    del contract["motionContext"]["exerciseDefinition"]["barPosition"]
    assert definition.NO_BAR_POSITION in definition.consistency_problems(contract)


def test_measured_completeness_overrides_only_that_criterion(tmp_path, monkeypatch):
    from exercise_motion_v2.orchestrate import final_review as review

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"clip")
    said = {key: key != "completeRepetition" for key in review.SOURCE_CRITERIA}
    monkeypatch.setattr(review.edge, "review_frames", lambda video, window: [])
    monkeypatch.setattr(review, "_definition_text", lambda contract: "")
    monkeypatch.setattr(review, "_ask", lambda *args: review.Review("source", "s", "reviewed", dict(said), "r", 1))
    window = review.Window(0.0, 1.0)
    assert not review.review_source(video, window, {}, None).passed
    assert review.review_source(video, window, {}, None, measured=True).passed
    said["sameExercise"] = False
    assert not review.review_source(video, window, {}, None, measured=True).passed


@pytest.mark.parametrize("report,mode,rejected", [
    ({"motionUnexplained": 1.0, "directionErrorDeg": 3.0}, "return_to_start", ["movementMatchesVideo"]),
    ({"motionUnexplained": 1.0, "directionErrorDeg": 3.0}, "stable_hold", []),
    ({"motionUnexplained": 0.9, "directionErrorDeg": 75.0, "trunkDirectionErrorDeg": 20.0},
     "return_to_start", ["postureMatchesVideo"]),
    ({"judged": False}, "return_to_start", []),  # nothing observed: warn, never reject
])
def test_video_comparison_rejects_only_what_the_camera_observed(tmp_path, report, mode, rejected):
    from exercise_motion_v2.orchestrate.final_review import against_video
    (tmp_path / "manifest.json").write_text(json.dumps({"movement": {"sourceAgreement": {"videoMatch": report}}}))
    problems, _ = against_video(tmp_path / "wear" / "skeleton.preview.json", {"completionMode": mode})
    assert [key for key, found in problems.items() if found] == rejected


@pytest.mark.parametrize("row, rejected", [
    ({"videoRange": 1.5, "rangeRatio": 0.8, "timing": 0.9, "excess": 0.1}, False),
    ({"videoRange": 1.5, "rangeRatio": 0.25, "timing": 0.9, "excess": 0.0}, True),
    ({"videoRange": 1.5, "rangeRatio": 0.9, "timing": -0.4, "excess": 0.0}, True),
    ({"videoRange": 0.2, "rangeRatio": 4.0, "timing": 0.0, "excess": 0.6}, True),
    ({"videoRange": 0.2, "rangeRatio": 0.1, "timing": 0.0, "excess": 0.1}, False),  # a still limb has no timing
])
def test_each_limb_must_follow_its_own_video_limb(row, rejected):
    assert bool(final_review._limbs({"left_arm": row})[0]) is rejected


def test_a_limb_inferred_from_the_other_side_is_not_judged_against_its_unusable_track():
    row = {"videoRange": 0.8, "rangeRatio": 0.2, "timing": 0.3, "excess": 0.0}
    assert final_review._limbs({"left_leg": row, "right_leg": row}, held=("left_leg",)) == (
        ["right_leg covers 20% of the video's range"],
        ["left_leg is inferred, not compared", "right_leg moves out of step (0.30)"])


def test_a_declared_floor_contact_rejects_raised_hips():
    height = {"pelvis": 0, "spine1": .1, "spine2": .2, "spine3": .3, "neck": .5, "head": .65}
    base = {j: [x, .1, 0] for j, x in height.items()}
    for side, z in (("left", .1), ("right", -.1)):
        base.update({f"{side}_{part}": [x, .1, z * k] for part, x, k in (
            ("hip", 0, 1), ("knee", -.4, 1), ("ankle", -.8, 1), ("shoulder", .42, 2), ("elbow", .42, 4),
            ("wrist", .42, 6))})
    names = list(base)

    def lifted(by):
        joints = {n: [p[0], p[1] + by * (n in ("pelvis", "left_hip", "right_hip")), p[2]] for n, p in base.items()}
        heights = stagefactory.trunk_surface_heights([[joints[n] for n in names]] * 4, names, 0.0)
        payload = {"frames": [{"joints": joints}] * 4, "trunkSurfaceHeightM": heights}
        contract = {"completionMode": "return_to_start", "contacts": [
            {"part": "hip", "role": "bears", "when": "throughout", "on": "floor"}]}
        return intent.judge(payload, contract)[0]["supportContact"]

    assert lifted(0.0) == []
    assert lifted(0.2)


def test_output_client_asks_only_for_the_unmeasured_answer():
    from exercise_motion_v2.orchestrate import final_review
    for stage in ("source", "output"):
        final_review.vision_client(stage)
    assert final_review.vision_client("output") is not None


@pytest.mark.parametrize("mode", ["stable_hold", "return_to_start"])
def test_every_output_check_is_one_the_stored_verdict_is_held_to(tmp_path, mode):
    """A check missing from either list rejects every figure that passes it (or none at all)."""
    from exercise_motion_v2.orchestrate import final_review, intent
    payload = tmp_path / "wear" / "skeleton.preview.json"
    video = final_review.against_video(payload, {"completionMode": mode})[0]
    stated = {"movementMatchesIntent", "positionMatchesIntent", "anatomyPlausible", "equipmentPlacement",
              "supportContact"}
    assert set(video) | stated == set(final_review.OUTPUT_CRITERIA)


def test_a_cable_definition_states_where_the_pulley_is_and_it_reaches_the_clip():
    cable = {**EXERCISE, "primaryEquipment": {"id": "c", "name": "Cable", "type": "CABLE"}, "equipmentId": "c"}
    assert {"cableFrom", "cableHeight"} <= set(definition.draft_schema(cable)["required"])
    with pytest.raises(definition.DefinitionError, match="cableFrom"):
        definition.build_contract(cable, reply())
    built = definition.build_contract(cable, {**reply(), "cableFrom": "side", "cableHeight": "middle"})
    assert built["motionContext"]["exerciseDefinition"]["cableFrom"] == "side"


def test_stationary_stance_needs_feet_that_can_stand():
    stationary = {**reply(), "stance": "stationary_bilateral"}
    for position, stance in (("standing", "stationary_bilateral"), ("kneeling", "unconstrained"),
                             ("hanging", "unconstrained")):
        built = definition.build_contract(EXERCISE, {**stationary, "startPosition": position, "endPosition": position})
        assert built["bilateralExecution"]["stance"] == stance


def test_seated_forward_lean_is_distinct_from_an_upright_seat():
    foot = dict(part="foot", count="both", on="floor", onBodyPart="none", role="bears", when="throughout")
    built = definition.build_contract(EXERCISE, {**reply(), "startPosition": "seated_hinged",
                                                 "endPosition": "seated", "stance": "stationary_bilateral",
                                                 "completionMode": "return_to_start", "contacts": [foot]})
    assert built["startPoseConstraints"]["torsoOrientation"] == "hinged"
    assert built["endPoseConstraints"]["torsoOrientation"] == "upright"
    assert built["bilateralExecution"]["stance"] == "stationary_bilateral"
    for pose in ("startPoseConstraints", "endPoseConstraints"):
        assert built[pose]["supportMode"] == "seated"
        assert built[pose]["kneeState"] == "flexed"


def test_plan_cues_reach_the_draft():
    plan = {"equipments": [], "exerciseDefinitions": [{"id": "e1", "name": "Crunch", "exerciseType": "WEIGHT",
            "planningProfile": {"inferred": {"setupCue": "Kneel below the pulley."}, "sourced": {}}}]}
    exercise = definition.find_exercise(plan, "crunch")
    assert "Kneel below the pulley." in definition.draft_prompt(exercise)


def test_plan_facts_settle_what_the_model_gets_wrong():
    counted = {**EXERCISE, "exerciseType": "WEIGHT", "planCues": {"limbMode": "unilateral"}}
    assert "stable_hold" not in definition.draft_schema(counted)["properties"]["completionMode"]["enum"]
    built = definition.build_contract(counted, {**reply(), "arms": "mirrored", "legs": "mirrored"})
    assert set(built["bilateralExecution"].values()) == {"unconstrained"}
    one = {**EXERCISE, "primaryEquipment": {"id": "d", "type": "DUMBBELL", "name": "Dumbbell"}}
    row = {"part": "foot", "count": "both", "on": "floor", "onBodyPart": "none", "role": "bears", "when": "throughout"}
    lying = definition.build_contract(one, {**reply(), "arms": "mirrored", "startPosition": "lying_on_back",
                                            "endPosition": "lying_on_back", "contacts": [row, row]})
    assert lying["handRelationship"] == "rigid_pair" and lying["startPoseConstraints"]["kneeState"] == "flexed"
    assert lying["motionContext"]["exerciseDefinition"]["contacts"] == [row]


def test_a_position_states_what_it_rests_on():
    nonsense = {"part": "knee", "count": "both", "on": "body", "onBodyPart": "knee", "role": "bears",
                "when": "throughout"}
    built = definition.build_contract(EXERCISE, {**reply(), "startPosition": "kneeling", "endPosition": "kneeling",
                                                 "contacts": [nonsense]})
    rows = built["motionContext"]["exerciseDefinition"]["contacts"]
    assert [(row["part"], row["on"], row["role"]) for row in rows] == [("knee", "floor", "bears")]


def test_the_pulley_height_of_a_draft_comes_from_its_own_question():
    from exercise_motion_v2.orchestrate import definitions

    cable = {**EXERCISE, "primaryEquipment": {"id": "c", "name": "Cable", "type": "CABLE"}, "equipmentId": "c"}

    class Asked:
        def ask(self, prompt, images=(), timeout_s=0, schema=None):
            if prompt.startswith("Set up the cable machine"):
                return json.dumps({"cableFrom": "behind", "cableHeight": "high", "cableHandle": "bar"})
            if schema is None:  # the critic
                return json.dumps({})
            return json.dumps({**reply(), "cableFrom": "front", "cableHeight": "middle", "cableHandle": "single"})

    stated = definitions.draft_contract(cable, Asked())["motionContext"]["exerciseDefinition"]
    assert (stated["cableFrom"], stated["cableHeight"], stated["cableHandle"]) == ("front", "high", "single")
    assert definition.cable_setup(EXERCISE | {"primaryEquipment": None}) is None


def test_a_limb_is_compared_with_the_video_in_its_own_length():
    from exercise_motion_v2.validate.video_match import _limb_motion

    swing = np.linspace(0.0, np.pi / 2, 20)
    arm = np.stack([np.cos(swing), np.sin(swing)], -1)
    longer = _limb_motion([("left_shoulder_elbow", 40.0 * arm, 60.0 * arm, 1.0)])["left_arm"]
    assert longer["excess"] == pytest.approx(0.0, abs=1e-9)  # the same swing, drawn on a longer arm
    still = np.repeat(arm[:1], 20, axis=0)
    wider = _limb_motion([("left_shoulder_elbow", 40.0 * still, 40.0 * arm, 1.0)])["left_arm"]
    assert wider["excess"] > 0.9  # the figure swings an arm the video holds still
