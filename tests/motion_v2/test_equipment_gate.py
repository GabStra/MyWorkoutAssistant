import json

from exercise_motion_v2.discovery import definition, equipment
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
    assert equipment.mismatch(contract("BARBELL", "Squat Rack"), seen("barbell", shared=True))
    single = contract("PLATELOADEDCABLE", cableHandle="single")
    assert not equipment.mismatch(single, seen("cable_handle", shared=True))
    assert equipment.mismatch(single, seen("cable_handle"))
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
        assert not equipment.mismatch(squat, seen("barbell", shared=True))
        assert equipment.mismatch(squat, seen("dumbbell", 2))  # the load itself is still required
    carried = contract("BARBELL", "Squat Rack", barPosition="in_hands")  # may rest on the rack between repetitions
    assert equipment.mismatch(carried, seen("barbell", shared=True)) == ["needs a squat rack; none is visible"]
    bench = contract("BARBELL", "Squat Rack", "Flat Bench", barPosition="upper_back")
    assert equipment.mismatch(bench, seen("barbell", shared=True)) == ["needs a bench or box; none is used"]


def test_a_still_grip_is_not_a_load_but_a_cable_or_weight_is():
    contract = {"motionContext": {"requiredAccessories": [{"name": "Pull-up Bar"}], "exerciseDefinition": {}}}
    seen = {"held": "fixed_grip", "dumbbells": 0, "handsSeen": 2, "emptyHandsSeen": 0, "sideView": False,
            "frontView": True, "sharedWeight": True, "benchUsed": False, "rackSeen": False}
    assert equipment.mismatch(contract, seen) == []
    for held in ("cable_handle", "dumbbell", "barbell"):
        assert any("empty hands" in why for why in equipment.mismatch(contract, {**seen, "held": held}))
    weighted = {"motionContext": {"primaryEquipment": {"type": "BARBELL"}, "exerciseDefinition": {}}}
    assert equipment.mismatch(weighted, seen)
