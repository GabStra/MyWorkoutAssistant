"""generate-plan with no user-provided contracts, and the progress files callers read."""
import contextlib
import json
from types import SimpleNamespace

import pytest

from exercise_motion_v2.discovery import definition
from exercise_motion_v2.orchestrate import bake_adapter, contracts_draft, report
from exercise_motion_v2.orchestrate.plan import load_contracts, selected_definitions

PLANNED = {"definingAction": "Raise both arms out to the sides, then lower them again.",
           "completionMode": "return_to_start",
           "bilateralExecution": {"arms": "mirrored", "legs": "mirrored", "torso": "sagittal",
                                  "stance": "stationary_bilateral"}}


def test_the_plans_own_definition_wins_over_the_draft():
    draft = {"definingAction": "drafted", "completionMode": "stable_hold", "bilateralExecution": {},
             "requiresReturnToStart": False, "observableMotionSpec": {},
             "motionContext": {"exerciseDefinition": {"definingAction": "drafted", "motionView": "front"}}}
    merged = contracts_draft.with_plan_definition(draft, PLANNED)
    definition = merged["motionContext"]["exerciseDefinition"]
    assert definition == {**PLANNED, "motionView": "front"} and merged["definingAction"] == PLANNED["definingAction"]
    assert merged["requiresReturnToStart"] and merged["observableMotionSpec"]["mustShowFullCycle"]
    assert draft["definingAction"] == "drafted" and contracts_draft.with_plan_definition(draft, {}) is draft


def test_the_review_document_beside_a_contract_is_not_a_second_contract(tmp_path):
    contract = {"exerciseName": "Curl", "motionContext": {}, "status": "approved"}
    (tmp_path / "curl.contract.json").write_text(json.dumps(contract))
    (tmp_path / "curl.review.json").write_text(json.dumps(
        {"status": "pending_review", "contract": {**contract, "status": "proposed"}}))
    assert load_contracts(tmp_path)["Curl"][1] == contract


def test_exercises_are_selected_by_name_id_or_slug():
    plan = {"exerciseDefinitions": [{"id": "1", "name": "Lateral Raise"}, {"id": "2", "name": "Hammer Curl"}]}
    assert [d["id"] for d in selected_definitions(plan, ["hammer-curl", "1"])] == ["1", "2"]
    assert [d["id"] for d in selected_definitions(plan, ["Hammer Curl"])] == ["2"]


def test_progress_files_cover_both_engines_after_a_fallback(tmp_path):
    definitions = [{"id": "1", "name": "Curl"}, {"id": "2", "name": "Row"}]
    rows = {"1": {"status": "completed"}, "2": {"status": "needs_input", "reason": "acting side"}}
    report.write(tmp_path, "run", "completed", report.entries(definitions, rows, tmp_path / "v2"))
    summary = tmp_path / report.NAMES[1]
    assert [r["status"] for r in json.loads(summary.read_text())["exercises"]] == ["completed", "blocked"]
    legacy = {"runId": "run", "outcome": "completed",
              "exercises": [{"exerciseId": "2", "exerciseName": "Row", "status": "completed"}]}
    summary.write_text(json.dumps(legacy))
    report.combine(tmp_path, "run", definitions, rows, tmp_path / "v2", {"1"}, 0)
    combined = json.loads(summary.read_text())
    assert combined["successfulExerciseCount"] == combined["totalExerciseCount"] == 2
    assert combined["runId"] == "run" and combined["outcome"] == "completed"
    summary.write_text(json.dumps({**legacy, "runId": "another run"}))  # a stale summary is not this run's
    report.combine(tmp_path, "run", definitions, rows, tmp_path / "v2", {"1"}, 130)
    stale = json.loads(summary.read_text())
    assert stale["outcome"] == "stopped" and stale["successfulExerciseCount"] == 1


def test_the_bake_launchers_default_arguments_do_not_send_every_request_to_legacy():
    flags = bake_adapter.parse_flags(["--candidates-json", "c.json", "--adaptive-preview-settings",
                                      "--max-adaptive-preview-settings", "2", "--no-classify-support-dominance"])
    assert bake_adapter.check_flags(flags)


def good_morning():
    """A plan exercise and a definition reply for it."""
    reply = {"definingAction": "Hinge at the hips with the bar, then stand tall again.",
             "validStartState": "Standing tall with the bar.", "validEndState": "Standing tall with the bar.",
             "requiredPhases": ["Hinge forward.", "Stand up again."], "startPosition": "standing",
             "endPosition": "standing", "movementType": "repetition", "completionMode": "return_to_start",
             "groundContactMode": "continuous", "implementSupportMode": "hands_only",
             "handRelationship": "rigid_pair", "primaryAxis": "vertical", "motionPattern": "joint_travel",
             "arms": "mirrored", "legs": "mirrored", "torso": "sagittal", "stance": "stationary_bilateral",
             "contacts": [{"part": "upper_back", "count": "both", "on": "body", "onBodyPart": "upper_back",
                           "role": "bears", "when": "throughout"}],
             "startPoseConstraints": {"handHeight": "shoulder_chest", "kneeState": "extended",
                                      "stance": "shoulder_width"},
             "endPoseConstraints": {"handHeight": "shoulder_chest", "kneeState": "extended",
                                    "stance": "shoulder_width"}, "barPosition": "upper_back"}
    exercise = {"id": "g", "name": "Good Morning", "exerciseType": "WEIGHT", "equipmentId": "b",
                "primaryEquipment": {"id": "b", "type": "BARBELL", "name": "Barbell"}, "requiredAccessories": [],
                "muscleGroups": [], "secondaryMuscleGroups": []}
    return exercise, reply


def test_a_drafted_barbell_definition_keeps_hands_on_the_bar_and_drops_self_contacts():
    exercise, reply = good_morning()
    contacts = definition.build_contract(exercise, reply)["motionContext"]["exerciseDefinition"]["contacts"]
    assert [(c["part"], c["on"]) for c in contacts if c["part"] != "foot"] == [("hand", "bar")]
    lying = {**reply, "startPosition": "lying_on_back", "endPosition": "lying_on_back", "barPosition": "front_rack"}
    assert definition.build_contract(exercise, lying)["barPosition"] == "in_hands"
    with pytest.raises(definition.DefinitionError, match="must be a sentence"):
        definition.build_contract(exercise, {**reply, "validStartState": "seated_hinged"})


def test_lying_knees_are_only_prescribed_when_the_feet_are_stated():
    exercise, reply = good_morning()
    lying = {**reply, "startPosition": "lying_on_back", "endPosition": "lying_on_back"}

    def knees(contacts):
        contract = definition.build_contract(exercise, {**lying, "contacts": contacts})
        return contract["startPoseConstraints"]["kneeState"], contract["endPoseConstraints"]["kneeState"]

    foot = {"part": "foot", "count": "both", "on": "floor", "onBodyPart": "none", "role": "bears", "when": "throughout"}
    assert knees([]) == ("any", "any")
    assert knees([foot]) == ("flexed", "flexed")
    assert knees([{**foot, "on": "bench_or_box"}]) == ("extended", "extended")


def test_a_plans_movement_definition_replaces_the_model_draft_unless_invalid(tmp_path, monkeypatch, capsys):
    exercise, reply = good_morning()
    plan = {"equipments": [exercise["primaryEquipment"]],
            "exerciseDefinitions": [{"id": "g", "name": "Good Morning", "exerciseType": "WEIGHT",
                                     "equipmentId": "b", "movementDefinition": reply}]}
    drafted = []
    monkeypatch.setattr(contracts_draft, "serving", lambda url: contextlib.nullcontext())
    monkeypatch.setattr(contracts_draft, "critiqued", lambda contract, client: contract)
    monkeypatch.setattr(contracts_draft, "draft_contract",
                        lambda ex, client: drafted.append(ex) or definition.build_contract(ex, reply))
    a, contracts = SimpleNamespace(out_dir=tmp_path, llama_url=""), {}
    assert contracts_draft.draft_missing(plan, plan["exerciseDefinitions"], contracts, a) == {} and not drafted
    contract = contracts["Good Morning"][1]
    assert contract["status"] == "approved" and contract["definingAction"] == reply["definingAction"]
    plan["exerciseDefinitions"][0]["movementDefinition"] = {**reply, "startPosition": "floating"}
    assert contracts_draft.draft_missing(plan, plan["exerciseDefinitions"], {}, a) == {} and len(drafted) == 1
    assert "movementDefinition rejected, drafting instead: startPosition" in capsys.readouterr().out


def test_a_bikes_feet_are_never_required_to_stay_planted():
    exercise, reply = good_morning()
    bike = {**exercise, "primaryEquipment": {"id": "b", "type": "CARDIO_MACHINE", "name": "Spin Bike"}}
    seated = {**reply, "startPosition": "seated", "endPosition": "seated"}
    seated.pop("barPosition")
    assert definition.build_contract(bike, seated)["bilateralExecution"]["stance"] == "unconstrained"
    assert definition.build_contract(exercise, reply)["bilateralExecution"]["stance"] == "stationary_bilateral"
