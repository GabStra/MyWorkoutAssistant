from workout_generator_pkg.domain_ops import _materialize_exercise_definition
from workout_generator_pkg.planning_tools import build_draft_plan
from test_workout_generator_planning_tools import planning_case


def test_work_set_text_overrides_survive_plan_materialization_without_changing_defaults():
    equipment, requirements, _, draft = planning_case()
    draft_exercise = draft["workouts"][0]["exercises"][0]
    draft_exercise["shortCue"] = "Brace"
    draft_exercise["setTextOverrides"] = [
        {"workSetIndex": 0, "shortCue": "Pause at the bottom", "fullNote": "First-set detail"},
        {"workSetIndex": 2, "shortCue": "Drive smoothly"},
    ]

    plan = build_draft_plan(draft, equipment, requirements)
    exercise = plan["exercises"][0]
    assert exercise["shortCue"] == "Brace"
    assert exercise["notes"].startswith("Each repetition reaches")
    assert exercise["setTextOverrides"] == draft_exercise["setTextOverrides"]

    materialized = _materialize_exercise_definition(exercise, should_reapply_history_to_set=False)
    work_sets = [item for item in materialized["sets"] if item["type"] != "RestSet"]
    assert work_sets[0]["shortCue"] == "Pause at the bottom"
    assert work_sets[0]["fullNote"] == "First-set detail"
    assert work_sets[2]["shortCue"] == "Drive smoothly"
    assert "shortCue" not in work_sets[1]
    assert "fullNote" not in work_sets[1]
    assert all("note" not in item for item in work_sets)
    assert all("shortCue" not in item and "fullNote" not in item
               for item in materialized["sets"] if item["type"] == "RestSet")
    from workout_generator_pkg.plan_contract import _collect_contract_issues_for_exercise
    assert not any(issue.code == "set_text_override_mismatch" for issue in
                   _collect_contract_issues_for_exercise(exercise, materialized))
    work_sets[0]["fullNote"] = "wrong"
    assert any(issue.code == "set_text_override_mismatch" for issue in
               _collect_contract_issues_for_exercise(exercise, materialized))


def test_native_set_schema_allows_optional_text_fields_but_not_for_rest_sets():
    from workout_generator_pkg.constants import JSON_SCHEMA
    from jsonschema import validators

    validator = validators.validator_for(JSON_SCHEMA)(JSON_SCHEMA)
    base = {"id": "00000000-0000-0000-0000-000000000001", "type": "WeightSet",
            "reps": 8, "weight": 20.0, "subCategory": "WorkSet"}
    # Validate in the complete package so the set schema's references resolve.
    package = {"name": "Text", "equipments": [], "accessoryEquipments": [],
        "workouts": [{"id": "00000000-0000-0000-0000-000000000002",
        "name": "A", "description": "", "timesCompletedInAWeek": 1,
        "order": 0, "enabled": True, "usePolarDevice": False, "creationDate": "2026-01-01",
        "isActive": True, "globalId": "00000000-0000-0000-0000-000000000004", "type": 0,
        "workoutComponents": [{"id": "00000000-0000-0000-0000-000000000003",
            "type": "Exercise", "enabled": True, "name": "Lift", "notes": "Keep",
            "shortCue": "Brace", "sets": [{**base, "shortCue": "Pause", "fullNote": "Long detail"}],
            "exerciseType": "WEIGHT", "equipmentId": None, "bodyWeightPercentage": None,
            "generateWarmUpSets": False, "progressionMode": "OFF", "keepScreenOn": False,
            "showCountDownTimer": False, "requiresLoadCalibration": False,
            "intraSetRestInSeconds": None}]}]}
    validator.validate(package)
