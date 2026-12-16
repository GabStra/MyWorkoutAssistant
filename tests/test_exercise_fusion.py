import numpy as np

from motion_annotation_pkg.exercise_fusion import (
    ExerciseFusion, StrokeRun, interpret_cycles, per_side_ids,
)


def test_alternation_requires_motion_and_independent_prior():
    run = StrokeRun(tuple(range(0, 120, 20)))
    motion = np.tile([2.0] * 10 + [0.1] * 10, 6)[None, :]
    channels = {"GYROSCOPE": motion, "LINEAR_ACCELERATION": motion}
    assert interpret_cycles(6, 11, False, channels, run)[0] == 12
    assert interpret_cycles(6, None, False, channels, run)[0] == 6
    assert interpret_cycles(6, 11, True, channels, run)[0] == 6
    continuous = {k: np.ones_like(v) for k, v in channels.items()}
    assert interpret_cycles(6, 11, False, continuous, run)[0] == 6


def test_per_side_is_not_inferred_from_supersets_or_equipment():
    exercises = [
        {"type": "Exercise", "id": "a", "notes": "Alternate exercises. One weight per hand."},
        {"type": "Exercise", "id": "b", "notes": "Per side: complete both sides."},
    ]
    assert set(per_side_ids(exercises)) == {"b"}
    run = StrokeRun(tuple(range(18)))
    assert interpret_cycles(18, 8, True, {}, run)[0] == 9
    assert interpret_cycles(18, 18, True, {}, run)[0] == 18


def test_sensor_reliability_uses_only_earlier_other_workouts_for_same_athlete():
    fusion = ExerciseFusion()
    runs = {name: StrokeRun(tuple(range(count))) for name, count in
            (("combined", 8), ("rotation", 8), ("acceleration", 9), ("orientation", 9))}
    key = ("one", "lift")
    fusion.observe(key, "current", 5, runs, 9, {})
    fusion.observe(key, "future", 20, runs, 9, {})
    fusion.observe(("two", "lift"), "earlier", 5, runs, 9, {})
    assert fusion.predict(key, "current", 10, runs, {}, None)[0] == 8
    fusion.observe(key, "earlier", 5, runs, 9, {})
    assert fusion.predict(key, "current", 10, runs, {}, None)[0] == 9
