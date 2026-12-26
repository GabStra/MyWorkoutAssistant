"""Moving regions measured from the selected cut, and what generation does with them."""
import numpy as np

from exercise_motion_v2.discovery import definition, movement
from exercise_motion_v2.orchestrate import definitions, intent


def _turn(origin, degrees, length):
    radians = np.radians(degrees)  # from straight down the picture
    return origin + length * np.array([np.sin(radians), np.cos(radians)])


def _frames(arm, leg):
    """A lying person seen from the side; ``arm`` and ``leg`` are each limb's swing in degrees per frame."""
    frames = []
    for a, b in zip(arm, leg):
        joints = {}
        for side, shift in (("left", 0.0), ("right", .01)):
            shoulder, hip = np.array([.6, .5 + shift]), np.array([.4, .5 + shift])
            elbow, knee = _turn(shoulder, 180 + a, .1), _turn(hip, 180 + b, .12)
            joints.update({f"{side}_shoulder": shoulder, f"{side}_hip": hip, f"{side}_elbow": elbow,
                           f"{side}_wrist": _turn(elbow, 180 + a, .1), f"{side}_knee": knee,
                           f"{side}_ankle": _turn(knee, 180 + b, .12)})
        frames.append({"sourceTimeSec": len(frames) / 10, "joints": {n: p.tolist() for n, p in joints.items()}})
    return frames


SWING = 45 * (1 - np.cos(np.linspace(0, 4 * np.pi, 60)))


def test_the_limbs_that_swing_are_measured_as_moving():
    assert movement.moving_regions(movement.measure(_frames(SWING * 0, SWING), 1.0)) == ["lower_limb", "hips"]
    assert movement.moving_regions(movement.measure(_frames(SWING, SWING), 1.0)) == ["upper_limb", "lower_limb", "hips"]
    assert movement.moving_regions(movement.measure(_frames(SWING * 0, SWING * 0), 1.0)) == []


def test_the_measurement_replaces_the_declared_regions_and_keeps_an_unseen_torso():
    contract = {"primaryMovingRegions": ["lower_limb", "torso"], "referenceRegions": ["upper_limb"]}
    out = movement.apply(contract, movement.measure(_frames(SWING, SWING), 1.0))
    assert out["primaryMovingRegions"] == ["upper_limb", "lower_limb", "hips", "torso"]
    assert out["referenceRegions"] == []
    assert out["measuredMovement"]["declaredMovingRegions"] == ["lower_limb", "torso"]
    assert movement.apply(contract, {"torso": 1.0}) is contract  # nothing measured to move: a hold


def test_a_mirrored_limb_is_not_asked_to_alternate():
    class Figure:
        signals = {("elbow", s): SWING for s in ("left", "right")}

        def __init__(self):
            self.signals = {**Figure.signals, ("arm", "left"): SWING * 2, ("arm", "right"): SWING * 2,
                            ("arm_outward", "left"): SWING, ("arm_outward", "right"): SWING,
                            ("knee", "left"): SWING, ("knee", "right"): SWING[::-1] * 0 + 90 - SWING,
                            ("leg", "left"): SWING, ("leg", "right"): 90 - SWING}

        excursion = intent._Figure.excursion
        region = intent._Figure.region

    contract = {"completionMode": "alternating_pair", "primaryMovingRegions": ["upper_limb", "lower_limb"],
                "bilateralExecution": {"arms": "mirrored", "legs": "unconstrained"}}
    assert intent._movement(Figure(), contract, []) == []


def test_drafting_approves_the_definition_without_a_person(tmp_path, monkeypatch):
    reply = {"startPosition": "standing", "endPosition": "standing", "movementType": "repetition",
             "completionMode": "return_to_start", "groundContactMode": "continuous",
             "implementSupportMode": "none", "handRelationship": "none", "primaryAxis": "vertical",
             "motionPattern": "joint_travel", "arms": "mirrored", "legs": "mirrored", "torso": "sagittal",
             "stance": "stationary_bilateral", "definingAction": "Bend the knees and stand up again.",
             "validStartState": "Standing tall with straight legs.", "validEndState": "Standing tall again.",
             "requiredPhases": ["Lower the hips, then stand."], "contacts": [],
             **{f"{when}PoseConstraints": {"handHeight": "any", "kneeState": "any", "stance": "any"}
                for when in ("start", "end")}}
    exercise = {"id": "1", "name": "Squat", "exerciseType": "BODY_WEIGHT", "equipmentId": None,
                "primaryEquipment": None, "requiredAccessories": [], "muscleGroups": [], "secondaryMuscleGroups": []}
    assert "primaryMovingRegions" not in definition.draft_schema(exercise)["required"]
    path = tmp_path / "squat.review.json"
    definitions._write(path, definition.review_document(exercise, definition.build_contract(exercise, reply)))
    assert definitions._approve(path, definitions._read(path)) == 0
    contract = definitions._read(tmp_path / "squat.contract.json")
    assert contract["status"] == "approved"
    assert contract["motionContext"]["exerciseDefinition"]["review"]["status"] == "approved"


def test_hands_that_stay_on_the_trunk_hold_the_bar_there_and_hands_that_press_it_carry_it():
    # A standing person from the front: the elbow reads as bending 90 degrees while the hands stay put.
    def frames(rise):
        out = []
        for i, lift in enumerate(SWING / 90):
            joints = {}
            for side, x in (("left", .45), ("right", .55)):
                joints.update({f"{side}_shoulder": [x, .3], f"{side}_hip": [x, .6], f"{side}_knee": [x, .75],
                               f"{side}_ankle": [x, .9], f"{side}_wrist": [x + .1, .28 - rise * lift],
                               f"{side}_elbow": [x + .1 * (1 - lift), .3 + .1 * (.3 + lift)]})
            out.append({"sourceTimeSec": i / 10, "joints": joints})
        return out

    contract = {"primaryMovingRegions": [], "motionContext": {"exerciseDefinition": {"barPosition": "upper_back"}}}
    measured = {"left upper_limb": 90.0, "left lower_limb": 90.0}
    assert movement.hand_travel(frames(0.0), 1.0) < movement.HAND_TRAVEL_TORSOS
    assert movement.apply(contract, measured, movement.hand_travel(frames(0.0), 1.0))["primaryMovingRegions"] == [
        "lower_limb"]
    assert movement.hand_travel(frames(.3), 1.0) > movement.HAND_TRAVEL_TORSOS
    assert movement.apply(contract, measured, movement.hand_travel(frames(.3), 1.0))["primaryMovingRegions"] == [
        "upper_limb", "lower_limb"]


def test_horizontal_arm_sweep_is_measured_relative_to_the_shoulders():
    def figure(swing, turn):
        frames = []
        for angle, yaw in zip(np.radians(swing), np.radians(turn)):
            joints = {}
            rotation = np.array([[np.cos(yaw), 0., -np.sin(yaw)], [0., 1., 0.],
                                 [np.sin(yaw), 0., np.cos(yaw)]])
            for side, sign in (("left", -1), ("right", 1)):
                shoulder = np.array([sign * .2, 1., 0.])
                arm = np.array([sign * np.sin(angle), 0., np.cos(angle)]) * .3
                for part, position in (("shoulder", shoulder), ("elbow", shoulder + arm),
                                       ("wrist", shoulder + 2 * arm), ("hip", shoulder - [0., .5, 0.]),
                                       ("knee", shoulder - [0., .7, 0.]), ("ankle", shoulder - [0., 1., 0.])):
                    joints[f"{side}_{part}"] = rotation @ position
            frames.append({"joints": joints})
        return intent._Figure(frames)

    sweep = figure(SWING, SWING)
    contract = {"primaryMovingRegions": ["upper_limb"], "bilateralExecution": {"arms": "mirrored"}}
    assert sweep.excursion("arm") < 1e-6
    assert sweep.region("upper_limb") > 80
    assert intent._movement(sweep, contract, []) == []
    assert intent._movement(sweep, {"completionMode": "stable_hold"}, [])
    assert intent._movement(figure(SWING * 0, SWING), contract, [])
