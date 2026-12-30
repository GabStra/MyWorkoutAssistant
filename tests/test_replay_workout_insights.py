import json

from scripts.replay_workout_insights import Replay, load_profile, set_check, template_plan


def work_set(history, sequence, reps, weight=40.0):
    return {"id": f"{history}-{sequence}", "workoutHistoryId": history, "exerciseId": "bench",
            "exerciseNameSnapshot": "Bench", "executionSequence": {"data": sequence}, "skipped": False,
            "setData": {"type": "WeightSetData", "actualReps": reps, "actualWeight": weight}}


def backup():
    days = {"old": "2026-01-01", "today": "2026-01-08", "future": "2026-01-15"}
    return {
        "WorkoutStore": {},
        "WorkoutHistories": [{"id": key, "date": day, "isDone": True} for key, day in days.items()],
        "SetHistories": [work_set("old", 1, 8), work_set("old", 2, 7),
                         work_set("today", 1, 9), work_set("today", 2, 5),
                         work_set("future", 1, 12, 99.0)],
    }


def replay():
    return Replay(backup(), {}, {})


def history(name):
    return next(h for h in backup()["WorkoutHistories"] if h["id"] == name)


def test_brief_has_nothing_from_later_sets_or_sessions():
    brief = replay().brief(history("today"), work_set("today", 1, 9))

    assert "Today: 40 kg x 9\n" in brief
    assert "load +0 kg, reps +1" in brief
    assert "7 days ago: 40 kg x 8, 7" in brief
    assert "99 kg" not in brief


def test_sets_without_execution_sequence_are_ordered_by_start_time():
    data = backup()
    today = [r for r in data["SetHistories"] if r["workoutHistoryId"] == "today"]
    for minute, record in enumerate(today):
        del record["executionSequence"]
        record["startTime"] = f"2026-01-08T10:0{minute}:00"
    data["SetHistories"].reverse()

    brief = Replay(data, {}, {}).brief(history("today"), today[0])

    assert "Today: 40 kg x 9\n" in brief


def test_full_backup_loads_only_the_active_profile(tmp_path):
    path = tmp_path / "full.json"
    path.write_text(json.dumps({
        "format": "myworkoutassistant.fullBackup", "activeProfileId": "me",
        "sharedStore": {"workouts": [{"id": "w"}]},
        "profiles": [{"profileId": "me", "backup": backup()},
                     {"profileId": "other", "backup": {"WorkoutHistories": []}}],
    }))

    data, workouts, _ = load_profile(path)

    assert len(data["WorkoutHistories"]) == 3
    assert list(workouts) == ["w"]


def test_template_is_used_as_the_plan_only_when_it_cannot_leak_results():
    exercise = {"id": "bench", "progressionMode": "OFF", "sets": [
        {"type": "WeightSet", "weight": 40.0, "reps": 8}, {"type": "RestSet", "timeInSeconds": 90},
        {"type": "WeightSet", "weight": 40.0, "reps": 8}]}
    workout = {"creationDate": "2026-01-01"}
    day = {"date": "2026-01-08"}

    assert template_plan(day, workout, exercise) == ([(40.0, 8), (40.0, 8)], 90)
    assert template_plan({**day, "origin": "USER_IMPORTED"}, workout, exercise) == ([], None)
    assert template_plan(day, {"creationDate": "2026-01-09"}, exercise) == ([], None)
    assert template_plan(day, workout, {**exercise, "progressionMode": "AUTO_REGULATION"}) == ([], None)


def test_bodyweight_plan_is_shown_as_added_load_like_the_sets():
    data = backup()
    record = work_set("today", 1, 6)
    record["setData"] = {"type": "BodyWeightSetData", "actualReps": 6, "additionalWeight": 7.0,
                         "relativeBodyWeightInKg": 65.0}
    data["SetHistories"][2] = record
    data["ExerciseSessionProgressions"] = [{"workoutHistoryId": "today", "exerciseId": "bench",
                                            "expectedSets": [{"weight": 72.0, "reps": 5}]}]
    today = next(h for h in data["WorkoutHistories"] if h["id"] == "today")

    brief = Replay(data, {}, {}).brief(today, record)

    assert "7 kg added x 5" in brief
    assert "72 kg" not in brief


def test_no_sets_are_left_once_the_plan_is_done():
    data = backup()
    data["ExerciseSessionProgressions"] = [{"workoutHistoryId": "today", "exerciseId": "bench",
                                            "expectedSets": [{"weight": 40.0, "reps": 8}] * 2}]
    loaded = Replay(data, {}, {})
    first, second = data["SetHistories"][2:4]

    assert loaded.sets_left(history("today"), first) == 1
    assert loaded.sets_left(history("today"), second) == 0
    assert loaded.sets_left(history("old"), data["SetHistories"][0]) is None


def test_set_check_judges_reps_against_the_range_when_there_is_one():
    data = {"type": "WeightSetData", "actualReps": 7, "actualWeight": 63.0}

    assert set_check(data, (62.0, 9), (6, 10)) == "7 reps is inside the 6-10 rep range; load 1 kg above the plan"
    assert set_check(data, (63.0, 9), None) == "2 reps short of the planned 9; load as planned"
    assert set_check(data, None, None) == ""


def test_pause_between_sides_is_not_reported_as_the_rest_between_sets():
    def rest(identifier, sequence, seconds):
        return {"id": identifier, "workoutHistoryId": "today", "executionSequence": {"data": sequence},
                "startTime": "2026-01-08T10:00:00", "endTime": f"2026-01-08T10:0{seconds // 60}:{seconds % 60:02}",
                "setData": {"type": "RestSetData", "startTimer": seconds}}

    data = backup()
    today = data["SetHistories"][2:4]
    today[1]["executionSequence"] = {"data": 4}
    data["RestHistories"] = [rest("between-sets", 2, 105), rest("between-sides", 3, 30)]
    workouts = {"w": {"workoutComponents": [{"type": "Exercise", "id": "bench", "intraSetRestInSeconds": 30}]}}
    day = {**history("today"), "workoutId": "w"}

    assert Replay(data, workouts, {}).rest_before(day, today[1]) == 105


def test_a_rule_speaks_once_per_exercise_and_not_after_the_last_set():
    data = backup()
    data["ExerciseSessionProgressions"] = [{"workoutHistoryId": "today", "exerciseId": "bench",
                                            "expectedSets": [{"weight": 50.0, "reps": 8}] * 3}]
    first, second = data["SetHistories"][2:4]
    loaded = Replay(data, {}, {})

    assert loaded.message(history("today"), first) == "You used 40 kg; today's plan says 50 kg."
    assert loaded.message(history("today"), second) == "5 reps, short of the planned 8. Go lighter or rest longer."

    data["ExerciseSessionProgressions"][0]["expectedSets"].pop()
    assert Replay(data, {}, {}).message(history("today"), second) == ""
