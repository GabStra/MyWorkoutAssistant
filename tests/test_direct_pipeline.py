"""Offline unit tests for the 3-stage direct-structured pipeline."""
import json

from exercise_library_generator_pkg.direct_pipeline import (
    AUDIT_PROMPT,
    DEDUP_PROMPT,
    GENERATE_PROMPT,
    REPAIR_PROMPT,
    generate_direct_library,
)


def _equipment():
    return {
        "equipments": [
            {
                "id": "db-pair",
                "name": "Dumbbell Pair",
                "type": "DUMBBELLS",
                "capabilities": ["FREE_WEIGHT"],
            }
        ],
        "accessoryEquipments": [],
    }


def _sample_exercise(name, *, setup="Stand tall holding one dumbbell in each hand at your sides.",
                     execution="Curl both dumbbells toward your shoulders, then lower with control.",
                     muscles=("FRONT_BICEPS",), secondary=("FRONT_FOREARM",)):
    return {
        "name": name,
        "exerciseType": "WEIGHT",
        "requiredAccessoryEquipmentIds": [],
        "bodyWeightPercentage": None,
        "muscleGroups": list(muscles),
        "secondaryMuscleGroups": list(secondary),
        "setupCue": setup,
        "executionCue": execution,
        "jointAction": "Elbow flexion.",
        "commonMistake": "Swinging the torso.",
        "family": "elbow_flexion",
        "patterns": ["isolation"],
        "planes": ["sagittal"],
        "laterality": "bilateral",
        "support": "unsupported",
        "bench": None,
        "progression": ["load"],
        "stabilizers": ["abs"],
        "focus": ["biceps"],
        "demands": ["grip"],
        "preparation": "floor",
    }


def test_direct_pipeline_generates_audits_repairs_and_deduplicates_offline():
    calls = []

    def fake_caller(messages, _schema):
        sys_prompt = messages[0]["content"]
        payload = json.loads(messages[1]["content"])
        if sys_prompt == GENERATE_PROMPT:
            calls.append("generate")
            return {
                "exercises": [
                    _sample_exercise("Dumbbell Biceps Curl"),
                    _sample_exercise("Dumbbell Hammer Curl", setup="Hold dumbbells."),
                    _sample_exercise("Dumbbell Standing Arm Curl"),  # duplicate of Biceps Curl
                    _sample_exercise("Impossible Hover Curl"),
                ]
            }
        if sys_prompt == AUDIT_PROMPT:
            calls.append("audit")
            reviews = []
            for ex in payload["exercises"]:
                if ex["name"] == "Dumbbell Hammer Curl" and ex["setupCue"] == "Hold dumbbells.":
                    reviews.append({"id": ex["id"], "verdict": "repair", "reason": "Specify neutral grip and stance"})
                elif ex["name"] == "Impossible Hover Curl":
                    reviews.append({"id": ex["id"], "verdict": "reject", "reason": "Physically impossible"})
                else:
                    reviews.append({"id": ex["id"], "verdict": "pass", "reason": ""})
            return {"reviews": reviews}
        if sys_prompt == REPAIR_PROMPT:
            calls.append("repair")
            return {
                "repairs": [
                    {
                        "id": ex["id"],
                        "setupCue": "Stand tall holding one dumbbell in each hand with a neutral palms-in grip.",
                        "executionCue": ex["executionCue"],
                        "muscleGroups": ex["primaryMuscles"],
                        "secondaryMuscleGroups": ex["secondaryMuscles"],
                    }
                    for ex in payload["exercises"]
                ]
            }
        if sys_prompt == DEDUP_PROMPT:
            calls.append("dedup")
            comparisons = []
            for pair in payload["pairs"]:
                names = {pair["candidate"]["name"], pair["peer"]["name"]}
                if names == {"Dumbbell Biceps Curl", "Dumbbell Standing Arm Curl"}:
                    comparisons.append({"id": pair["id"], "verdict": "duplicate", "reason": "Same standing curl"})
                else:
                    comparisons.append({"id": pair["id"], "verdict": "distinct", "reason": "Different grip/movement"})
            return {"comparisons": comparisons}
        raise AssertionError(f"Unexpected prompt: {sys_prompt[:40]}")

    report = {}
    lib = generate_direct_library(None, _equipment(), max_workers=1, coverage_report=report, caller=fake_caller)
    names = sorted(r["name"] for r in lib["exerciseDefinitions"])
    assert names == ["Dumbbell Biceps Curl", "Dumbbell Hammer Curl"]
    assert report["directPipeline"] is True
    assert calls == ["generate", "audit", "repair", "audit", "dedup"]
    # Verify repaired cue persisted cleanly into planningProfile.
    hammer = next(r for r in lib["exerciseDefinitions"] if r["name"] == "Dumbbell Hammer Curl")
    assert "neutral palms-in grip" in hammer["planningProfile"]["inferred"]["setupCue"]
    assert hammer["planningProfile"]["review"] == "independent_pass"
