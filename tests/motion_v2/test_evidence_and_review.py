"""Contact fusion, alternation, source agreement, bar placement, approval, review and fallback controls."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.alternation import alternation_check, loop_problem
from exercise_motion_v2.contracts import SMPL_NAMES, digest
from exercise_motion_v2.discovery import definition
from exercise_motion_v2.discovery.model import ClientError, Window
from exercise_motion_v2.orchestrate import bake_adapter, final_review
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


def reading(**changes):
    return {"handsAboveShoulders": "no", "handsBelowHips": "yes", "handsPosition": "beside_body",
            "knees": "straight", "trunk": "upright", "equipment": "dumbbells", **changes}


def test_output_comparison_fails_frozen_broken_or_differently_equipped_figures():
    person = [reading(), reading(handsBelowHips="no"), reading()]
    assert all(final_review.compare(person, person)[0].values())
    for figure in ([reading()] * 3,
                   [{**row, "knees": "bent_backwards"} for row in person],
                   [{**row, "equipment": "barbell"} for row in person]):
        assert not all(final_review.compare(person, figure)[0].values())
    assert not final_review.compare(person, person, ["left_knee differs by 90 degrees"])[0]["matchesSource"]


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
    assert bake_adapter.command(args) == 7 and len(calls) == 2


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


def test_faceless_figure_reading_states_its_facing():
    from exercise_motion_v2.orchestrate import final_review
    assert "facing to the right" in final_review.FIGURE
    joints = {"left_shoulder": [.2, 1.4, 0], "right_shoulder": [-.2, 1.4, 0],
              "left_hip": [.1, .9, 0], "right_hip": [-.1, .9, 0]}
    for where, (x, y, z) in {"in_front": (.2, .85, .2), "behind_body": (.2, .9, -.3),
                             "out_to_the_sides": (.8, 1.4, 0), "overhead": (.25, 1.9, 0)}.items():
        hands = {"left_wrist": [x, y, z], "right_wrist": [-x, y, z]}
        assert final_review.hand_position({**joints, **hands}) == where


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
