import json

from exercise_motion_v2.discovery import equipment
from exercise_motion_v2.discovery.model import Source, Window
from exercise_motion_v2.discovery.review import search_sources


def contract(kind=None, *accessories, contacts=(), **definition):
    context = {"requiredAccessories": [{"name": name} for name in accessories],
               "exerciseDefinition": {"contacts": list(contacts), **definition}}
    if kind:
        context["primaryEquipment"] = {"type": kind}
    return {"motionContext": context}


def seen(held, dumbbells=0, hands=2, empty=0, shared=False, bench=False, rack=False, side=False):
    return {"held": held, "dumbbells": dumbbells, "handsSeen": hands, "emptyHandsSeen": empty,
            "sideView": side, "sharedWeight": shared, "benchUsed": bench, "rackSeen": rack}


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


def test_search_rejects_an_accepted_video_with_other_equipment():
    class Client:
        def ask(self, prompt, images, timeout):
            return json.dumps({"decision": "accept", "reason": "fine", **seen("dumbbell", 1, empty=1)})

    source = Source("a", "split squat", 30.0)
    outcome = search_sources([source], "split_squat", Client(), lambda s: [Window(0, 5)],
                             lambda s, w: [b""], contract=contract("DUMBBELLS"))
    assert outcome.accepted is None and "equipment mismatch" in outcome.exclusions["a"]


def test_arms_that_open_sideways_need_a_camera_that_can_see_it():
    context = {"primaryEquipment": {"type": "DUMBBELLS"}, "exerciseDefinition": {"armPath": "out_to_sides"}}

    assert equipment.mismatch({"motionContext": context}, seen("dumbbell", 2, side=True))
    assert not equipment.mismatch({"motionContext": context}, seen("dumbbell", 2))
