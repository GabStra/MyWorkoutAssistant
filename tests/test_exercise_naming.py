import pytest

from exercise_library_generator_pkg.generator import _normalize_and_filter_candidates, _validate_candidate
from workout_generator_pkg.exercise_naming import prescription_fields
from workout_generator_pkg.planning_tools import PlanningInputError, audit_workout_plan
from workout_generator_pkg.programming_policy import resolve_exercise_choices
from test_workout_generator_planning_tools import planning_case, capability_requirement_messages


def test_new_catalog_distinguishes_implement_count_not_shared_bench():
    equipment = {"equipments": [
        {"id": "one", "type": "DUMBBELL", "name": "Dumbbell"},
        {"id": "pair", "type": "DUMBBELLS", "name": "Dumbbell Pair"}],
        "accessoryEquipments": [{"id": "bench", "name": "Adjustable Bench"}]}
    candidates = [dict(name="DB BULGARIAN SPLIT SQUAT", exerciseType="WEIGHT",
                       equipmentId=item["id"], bodyWeightPercentage=None,
                       requiredAccessoryEquipmentIds=["bench"]) for item in equipment["equipments"]]
    result, rejected = _normalize_and_filter_candidates(candidates, equipment)
    assert not rejected
    assert {row["equipmentId"]: row["name"] for row in result} == {
        "one": "Single-Dumbbell Bulgarian Split Squat", "pair": "Dumbbell Bulgarian Split Squat"}
    assert all(row["requiredAccessoryEquipmentIds"] == ["bench"] for row in result)
    with pytest.raises(ValueError, match="prescription"):
        _validate_candidate(dict(candidates[0], name="Squat 3 x 10 RPE 8"), equipment)


def test_alias_lookup_never_overrules_an_exact_or_ambiguous_identity():
    equipment = {"exerciseDefinitions": [{"name": "Dumbbell Bicep Curl", "id": "legacy"}]}

    def resolve(name):
        return resolve_exercise_choices({"exerciseSelection": {"requiredNames": [name]}}, equipment)["required"]

    assert resolve("Dumbbell Biceps Curl") == {"legacy"}
    equipment["exerciseDefinitions"].append({"name": "Dumbbell Biceps Curl", "id": "new"})
    assert resolve("Dumbbell Biceps Curl") == {"new"}
    with pytest.raises(PlanningInputError):
        resolve("DB Biceps Curl")


def test_preview_preserves_library_binding_and_uses_prescription_label():
    equipment, _, stored, draft = planning_case()
    equipment["exerciseDefinitions"][0]["name"] = "PUSH-UP"
    result = audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert result["passed"]
    entry = result["planIndex"]["exercises"][0]
    assert entry["libraryDefinitionId"] == "press" and entry["name"] == "PUSH-UP"
    assert entry["nameOverride"] == "Push-Up"
    assert "| Push-Up |" in result["preview"]


@pytest.mark.parametrize("library,source,expected", [
    ("Dumbbell Bicep Curl", "ALTERNATING DB SUPINATED CURL", "Alternating Supinated Dumbbell Curl"),
    ("Dumbbell Biceps Curl", "DB CURL 3x10", None),
    ("Barbell Calf Raise", None, None),
    ("Dumbbell Farmer's Carry", None, None),
    ("Barbell Calf Raise", "STANDING BARBELL CALF RAISE", "Standing Barbell Calf Raise"),
    ("Seated Dumbbell Press", "STANDING DB PRESS", "Standing Dumbbell Press"),
    ("Dumbbell Lateral Raise (Single Dumbbell)", None, "Single-Dumbbell Lateral Raise"),
    ("Weighted Vest Nordic Curl", None, "Weighted Vest Nordic Hamstring Curl"),
    ("Reverse Nordic Curl", None, None),
    ("Dumbbell Woodchopper", None, "Dumbbell Woodchop"),
])
def test_labels_use_only_compatible_movement_evidence(library, source, expected):
    from workout_generator_pkg.exercise_naming import movement_variant
    if source and movement_variant(library, source):
        assert movement_variant(library, source) == expected
        with pytest.raises(ValueError, match="movement variant"):
            prescription_fields({"name": library}, source)
    else:
        assert prescription_fields({"name": library}, source).get("nameOverride") == expected
