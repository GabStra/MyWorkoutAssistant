import json
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from exercise_motion_v2.discovery import definition, equipment, movement
from exercise_motion_v2.discovery.model import Source, Window
from exercise_motion_v2.discovery.review import search_sources


def contract(kind=None, *accessories, contacts=(), **definition):
    context = {"requiredAccessories": [{"name": name} for name in accessories],
               "exerciseDefinition": {"contacts": list(contacts), **definition}}
    if kind:
        context["primaryEquipment"] = {"type": kind}
    return {"motionContext": context}


def seen(held, dumbbells=0, hands=2, empty=0, shared=False, bench=False, rack=False, side=False, front=False):
    return {"held": held, "dumbbells": dumbbells, "handsSeen": hands, "emptyHandsSeen": empty,
            "sideView": side, "frontView": front, "sharedWeight": shared, "benchUsed": bench, "rackSeen": rack}


def test_implement_kind_count_and_supports_must_match():
    pair = contract("DUMBBELLS", "Adjustable Bench")
    assert not equipment.mismatch(pair, seen("dumbbell", 2, bench=True))
    assert not equipment.mismatch(pair, seen("dumbbell", 1, hands=1, bench=True))  # side view hides the far hand
    assert equipment.mismatch(pair, seen("dumbbell", 1, empty=1, bench=True))
    assert equipment.mismatch(pair, seen("dumbbell", 1, shared=True, bench=True))
    assert not equipment.mismatch(pair, seen("dumbbell", 1, shared=True, bench=True, side=True))
    assert equipment.mismatch(pair, seen("dumbbell", 2))  # no bench
    one = contract("DUMBBELL")
    assert not equipment.mismatch(one, seen("dumbbell", 1, empty=1))
    assert not equipment.mismatch(one, seen("dumbbell", 1, shared=True))
    assert equipment.mismatch(one, seen("dumbbell", 2))
    assert equipment.mismatch(contract("BARBELL", "Squat Rack"), seen("bar", shared=True))
    single = contract("PLATELOADEDCABLE", cableHandle="single")
    assert not equipment.mismatch(single, seen("cable_handle", shared=True))
    assert equipment.mismatch(single, seen("cable_handle"))
    assert equipment.mismatch(single, seen("cable_handle", empty=2, shared=True))  # nothing is held
    assert not equipment.mismatch(contract("PLATELOADEDCABLE"), seen("cable_handle", empty=1))  # one-arm pull
    assert not equipment.mismatch(contract(None, "Rings"), seen("rings_or_straps"))
    assert not equipment.mismatch(contract(), seen("nothing", empty=2))
    assert equipment.mismatch(contract(), seen("dumbbell", 2))
    floor = contract("DUMBBELLS", contacts=[{"on": "floor", "part": "upper_back"}])
    assert equipment.mismatch(floor, seen("dumbbell", 2, bench=True))
    assert equipment.mismatch(pair, {})


def test_a_bench_the_definition_does_not_have_is_rejected():
    used = seen("dumbbell", 2, bench=True)
    assert equipment.mismatch(contract("DUMBBELLS"), used)
    assert not equipment.mismatch(contract("DUMBBELLS"), seen("dumbbell", 2))
    for declared in (contract("DUMBBELLS", "Step Platform"),
                     contract("DUMBBELLS", contacts=[{"on": "bench_or_box", "part": "hip"}]),
                     {**contract("DUMBBELLS"), "startPoseConstraints": {"supportMode": "seated"}}):
        assert not equipment.mismatch(declared, used)
    assert not equipment.mismatch(contract("MACHINE"), seen("nothing", bench=True, empty=2))


def test_a_bench_in_half_the_looks_counts():
    class Looker:
        def ask(self, prompt, images, timeout):
            return json.dumps(seen("dumbbell", 2, bench=images[0] in (b"1", b"2")))
    assert equipment.observe(Looker(), [b"0", b"1", b"2", b"3"])["benchUsed"] is True


def test_held_tie_does_not_default_to_cable_handle():
    class Looker:
        def ask(self, prompt, images, timeout):
            held = "cable_handle" if images[0] in (b"0", b"2") else "dumbbell"
            return json.dumps(seen(held, 1 if held == "dumbbell" else 0))
    assert equipment.observe(Looker(), [b"0", b"1", b"2", b"3"])["held"] == "dumbbell"


def test_normalize_motion_view_preserves_sagittal_and_relaxes_multi_plane():
    assert definition.normalize_motion_view("side", {"exerciseName": "Barbell Deadlift"}) == "side"
    assert definition.normalize_motion_view("side", {"exerciseName": "Barbell Bent-Over Row"}) == "side"
    assert definition.normalize_motion_view("side", {"exerciseName": "Goblet Squat"}) == "either"
    assert definition.normalize_motion_view("side", {"exerciseName": "Chin-Up"}) == "either"
    assert definition.normalize_motion_view("front", {"exerciseName": "Incline Bench Dumbbell Rear Delt Fly"}) == "either"


def test_search_rejects_an_accepted_video_with_other_equipment():
    class Client:
        def ask(self, prompt, images, timeout):
            return json.dumps({"decision": "accept", "reason": "fine", **seen("dumbbell", 1, empty=1)})

    source = Source("a", "split squat", 30.0)
    outcome = search_sources([source], "split_squat", Client(), lambda s: [Window(0, 5)],
                             lambda s, w: [b""], contract=contract("DUMBBELLS"))
    assert outcome.accepted is None and "equipment mismatch" in outcome.exclusions["a"]


def test_the_camera_must_see_the_way_the_movement_goes():
    def viewed(view):
        return contract("DUMBBELLS", **({"motionView": view} if view else {}))

    profile, frontal = seen("dumbbell", 2, side=True), seen("dumbbell", 2, front=True)
    assert equipment.mismatch(viewed("front"), profile) and not equipment.mismatch(viewed("front"), frontal)
    assert equipment.mismatch(viewed("side"), frontal) and not equipment.mismatch(viewed("side"), profile)
    diagonal = seen("dumbbell", 2)
    for view in ("front", "side", "either", None):  # None: a definition from before the field
        assert not equipment.mismatch(viewed(view), diagonal)
    for view in ("either", None):
        assert not equipment.mismatch(viewed(view), profile) and not equipment.mismatch(viewed(view), frontal)


def test_a_missing_motion_view_is_asked_once_and_kept_on_the_definition():
    asked = []

    class Client:
        def ask(self, prompt, images=(), timeout_s=0, schema=None):
            asked.append(schema)
            return json.dumps({"travel": "sideways"})

    target = viewed = contract("DUMBBELLS", definingAction="Raise the arms out to the sides, then lower them.")
    assert equipment.motion_view(target) == "either"
    assert definition.ensure_motion_view(viewed, Client()) == "front"
    assert definition.ensure_motion_view(viewed, Client()) == "front" and len(asked) == 1
    assert target["motionContext"]["exerciseDefinition"]["motionView"] == "front"
    hold = {**contract(definingAction="Hold the position."), "completionMode": "stable_hold"}
    assert definition.ensure_motion_view(hold, Client()) == "either" and len(asked) == 1
    assert definition.ensure_motion_view({}, Client()) == "either" and len(asked) == 1


def test_a_rack_that_carries_nothing_during_the_repetitions_need_not_be_visible():
    for position in ("upper_back", "front_rack"):
        squat = contract("BARBELL", "Squat Rack", barPosition=position)
        assert not equipment.mismatch(squat, seen("bar", shared=True))
        assert equipment.mismatch(squat, seen("dumbbell", 2))  # the load itself is still required
    carried = contract("BARBELL", "Squat Rack", barPosition="in_hands")  # may rest on the rack between repetitions
    assert equipment.mismatch(carried, seen("bar", shared=True)) == ["needs a squat rack; none is visible"]
    bench = contract("BARBELL", "Squat Rack", "Flat Bench", barPosition="upper_back")
    assert equipment.mismatch(bench, seen("bar", shared=True)) == ["needs a bench or box; none is used"]


def test_a_bar_is_mounted_or_lifted_as_measured_not_as_the_model_says():
    pull_up = {"motionContext": {"requiredAccessories": [{"name": "Pull-up Bar"}], "exerciseDefinition": {}}}
    weighted = {"motionContext": {"primaryEquipment": {"type": "BARBELL"}, "exerciseDefinition": {}}}
    held = {"held": "bar", "dumbbells": 0, "handsSeen": 2, "emptyHandsSeen": 0, "sideView": False,
            "frontView": True, "sharedWeight": True, "benchUsed": False, "rackSeen": False}
    assert not equipment.mismatch(pull_up, held, True) and equipment.mismatch(weighted, held, True)
    assert equipment.mismatch(pull_up, held, False) and not equipment.mismatch(weighted, held, False)
    assert not equipment.mismatch(pull_up, held) and not equipment.mismatch(weighted, held)  # not measured
    handle = {**held, "held": "cable_handle"}  # a bike's handlebar reads as one
    assert not equipment.mismatch(pull_up, handle, True)
    for other, still in (("cable_handle", False), ("cable_handle", None), ("dumbbell", True)):
        assert any("empty hands" in why for why in equipment.mismatch(pull_up, {**held, "held": other}, still))


def track(hands, body, frames=40):
    """A person whose wrists and body move vertically by ``hands``/``body`` torso lengths (torso 0.2 high)."""
    out = []
    for i in range(frames):
        phase = np.sin(2 * np.pi * i / frames) / 2
        joints = {}
        for side, x in (("left", 0.4), ("right", 0.6)):
            for part, y in (("wrist", 0.2), ("shoulder", 0.4), ("hip", 0.6), ("knee", 0.7), ("ankle", 0.8)):
                joints[f"{side}_{part}"] = [x, y + 0.2 * phase * (hands if part == "wrist" else body)]
        out.append({"sourceTimeSec": i / 30, "joints": joints})
    return out


def test_grip_still_follows_the_hands_not_the_camera():
    steady = [np.eye(3)] * 40
    assert movement.grip_still(track(0.0, 1.0), 1.0, steady) is True
    assert movement.grip_still(track(1.0, 1.0), 1.0, steady) is False  # carried
    assert movement.grip_still(track(1.0, 0.0), 1.0, steady) is False  # pressed
    assert movement.grip_still(track(0.1, 0.1), 1.0, steady) is None  # nothing really moves
    pan = [np.array([[1, 0, 0.004 * i], [0, 1, 0], [0, 0, 1.0]]) for i in range(40)]
    for hands, still in ((0.0, True), (1.0, False)):
        filmed = track(hands, 1.0)
        for frame, to_first in zip(filmed, pan):
            frame["joints"] = {n: [p[0] - to_first[0, 2], p[1]] for n, p in frame["joints"].items()}
        assert movement.grip_still(filmed, 1.0, pan) is still


def test_camera_motion_follows_the_background(tmp_path):
    cv2 = pytest.importorskip("cv2")
    scene = cv2.resize(np.random.default_rng(1).integers(0, 255, (60, 90, 3), np.uint8), (450, 300),
                       interpolation=cv2.INTER_NEAREST)
    writer = cv2.VideoWriter(str(tmp_path / "pan.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 30, (320, 240))
    for i in range(10):
        writer.write(scene[:240, 4 * i:4 * i + 320])
    writer.release()
    maps = movement.camera_motion(tmp_path / "pan.avi", [{"joints": {}}] * 10)
    assert maps[-1][0, 2] * 320 == pytest.approx(36, abs=1.5)  # the camera moved 36 pixels to the right


def test_black_frames_are_not_asked_about():
    def picture(level):
        out = BytesIO()
        Image.new("L", (8, 8), level).save(out, "PNG")
        return out.getvalue()

    asked = []

    class Looker:
        def ask(self, prompt, images, timeout):
            asked.append(images[0])
            return json.dumps(seen("bar"))

    black, lit = picture(5), picture(120)
    assert equipment.observe(Looker(), [black, lit, lit, black])["held"] == "bar" and set(asked) == {lit}
    assert equipment.observe(Looker(), [black]) == {}
