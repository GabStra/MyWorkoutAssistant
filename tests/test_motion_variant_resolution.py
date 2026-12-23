from uuid import UUID

import pytest

from exercise_motion_pkg.youtube import extract_workout_plan_exercises


GENERIC_ID = "definition-generic"


@pytest.fixture
def plan():
    return {
        "exerciseDefinitions": [{
            "id": GENERIC_ID,
            "name": "Dumbbell Biceps Curl",
            "equipmentId": "db",
            "exerciseType": "WEIGHT",
            "motionContext": {"exerciseDefinition": {
                "definingAction": "Curl dumbbells",
                "completionMode": "repetitions",
                "variantQualifiers": [],
                "bilateralExecution": "bilateral",
            }},
        }],
        "equipments": [{"id": "db", "type": "DUMBBELL"}],
        "workouts": [{
            "workoutComponents": [
                {"id": "occurrence", "exerciseDefinitionId": GENERIC_ID,
                 "nameOverride": "Alternating Supinated Dumbbell Curl"},
                {"id": "generic", "exerciseDefinitionId": GENERIC_ID},
            ]
        }],
    }


def test_name_override_is_retained_and_variant_gets_definition_identity(plan):
    entries = extract_workout_plan_exercises(plan)

    variant = next(entry for entry in entries if "Alternating" in entry.name)
    generic = next(entry for entry in entries if "Alternating" not in entry.name)
    assert UUID(variant.exercise_id)
    assert "exerciseDefinition" not in variant.motion_context
    assert variant.name == "Alternating Supinated Dumbbell Curl"
    assert generic.exercise_id == GENERIC_ID


def test_repeated_variant_links_to_one_definition_and_preserves_programming(plan):
    from workout_generator_pkg.exercise_variants import resolve_exercise_variants
    nodes = plan["workouts"][0]["workoutComponents"]
    nodes.append(dict(nodes[0], id="second", sets=[{"reps": 8}], intraSetRestInSeconds=0))
    nodes.append(dict(nodes[0], id="third", nameOverride="Warm-up"))
    result = resolve_exercise_variants(plan)
    first, generic, second, cosmetic = result["workouts"][0]["workoutComponents"]
    assert "nameOverride" not in first
    assert first["exerciseDefinitionId"] == second["exerciseDefinitionId"] != GENERIC_ID
    assert cosmetic["exerciseDefinitionId"] == generic["exerciseDefinitionId"] == GENERIC_ID
    assert second["sets"] == nodes[2]["sets"]
    assert second["repCountingMode"] == "PER_SIDE" and second["intraSetRestInSeconds"] is None
    assert resolve_exercise_variants(result) == result
    assert len(plan["exerciseDefinitions"]) == 1


def test_duplicate_definition_ids_still_fail(plan):
    plan["exerciseDefinitions"].append(dict(plan["exerciseDefinitions"][0]))
    with pytest.raises(ValueError, match="Duplicate exercise definition id"):
        extract_workout_plan_exercises(plan)


@pytest.mark.parametrize("already_stored", [False, True])
def test_split_variant_gets_its_own_family_and_not_the_base_movement(plan, already_stored):
    from workout_generator_pkg.exercise_variants import resolve_exercise_variants
    base = plan["exerciseDefinitions"][0]
    base["exerciseFamilyId"] = "1472a061-8a16-3579-9e7c-05b54d314659"
    base["movementRef"] = {"movementId": "curl"}
    if already_stored:
        plan["exerciseDefinitions"].append(dict(base, id="stored", name="Alternating Supinated Dumbbell Curl"))
    definitions = resolve_exercise_variants(plan)["exerciseDefinitions"]
    generic, variant = sorted(definitions, key=lambda d: d["name"].startswith("Alternating"))
    # value of the app's Java UUID.nameUUIDFromBytes for this name
    assert variant["exerciseFamilyId"] == "1fff923a-a438-34d8-bf9c-6916d20c952e"
    assert "movementRef" not in variant
    assert generic["exerciseFamilyId"] == "1472a061-8a16-3579-9e7c-05b54d314659"
    assert generic["movementRef"] == {"movementId": "curl"}
