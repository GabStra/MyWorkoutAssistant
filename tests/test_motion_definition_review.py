import json
import hashlib
from pathlib import Path
import subprocess

import pytest

from exercise_motion_pkg.definition_review import approve_definition_review, export_definition_review
from exercise_motion_pkg.youtube import (
    exercise_motion_action_definition_review_reason,
    load_workout_plan_exercises,
    normalize_definition_exercise_motion_contract_response,
)


@pytest.fixture
def files(tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"exerciseDefinitions": [
        {"id": "pull", "name": "High Pull", "equipmentId": "bar", "motionContext": {"extra": "preserved"}},
        {"id": "other", "name": "Squat"},
    ]}))
    target = load_workout_plan_exercises(plan)[0]
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps({"exercises": [{
        "exerciseId": target.exercise_id, "exerciseName": target.name, "motionContext": target.motion_context,
        "status": "needs_definition_review",
        "exerciseMotionContract": {
            "status": "generated", "actionDefinitionAuthority": "unresolved",
            "definingAction": "A provisional target action.", "completionMode": "distinct_end_state",
        },
    }]}))
    return dict(plan_path=plan, candidates_path=candidates, exercise_id="pull",
                review_path=tmp_path / "review.json"), tmp_path / "approved-plan.json"


def test_export_edit_approve_reload_and_resume_target_admission(files):
    arguments, output = files
    original = arguments["plan_path"].read_bytes()
    review = export_definition_review(**arguments)
    assert review["status"] == "pending"
    assert "exerciseDefinition" not in load_workout_plan_exercises(arguments["plan_path"])[0].motion_context
    review["definition"]["definingAction"] = "Reviewed defining action and finish."
    arguments["review_path"].write_text(json.dumps(review))
    result = approve_definition_review(**{k: v for k, v in arguments.items() if k != "candidates_path"}, output_path=output)
    assert result["updatedOccurrences"] == 1
    assert arguments["plan_path"].read_bytes() == original
    before, after = json.loads(original), json.loads(output.read_text())
    assert after["exerciseDefinitions"][1] == before["exerciseDefinitions"][1]
    exercise = load_workout_plan_exercises(output)[0]
    assert exercise.motion_context["extra"] == "preserved"
    assert exercise.motion_context["exerciseDefinition"]["review"]["status"] == "approved"
    contract = normalize_definition_exercise_motion_contract_response({
        "movementType": "repetition", "completionMode": "return_to_start",
        "definingAction": "Conflicting model proposal.",
    }, exercise=exercise, source="llm")
    assert contract["definingAction"] == review["definition"]["definingAction"]
    assert contract["completionMode"] == "distinct_end_state"
    assert exercise_motion_action_definition_review_reason(contract) is None


def test_reviewed_phase_graph_is_persisted_with_the_approved_definition(files):
    arguments, output = files
    review = export_definition_review(**arguments)
    phases = ["Push-up from dumbbell-handle plank", "Row on each side", "Squat clean", "Overhead press"]
    review["definition"]["requiredPhases"] = phases
    arguments["review_path"].write_text(json.dumps(review))

    approve_definition_review(
        **{key: value for key, value in arguments.items() if key != "candidates_path"},
        output_path=output,
    )

    definition = load_workout_plan_exercises(output)[0].motion_context["exerciseDefinition"]
    assert definition["requiredPhases"] == phases
    assert definition["review"]["reviewArtifactSha256"] == hashlib.sha256(
        arguments["review_path"].read_bytes()
    ).hexdigest()


@pytest.mark.parametrize("mutation", ["equipment", "invalid_definition", "wrong_exercise"])
def test_stale_or_invalid_review_never_writes_a_plan(files, mutation):
    arguments, output = files
    review = export_definition_review(**arguments)
    if mutation == "equipment":
        payload = json.loads(arguments["plan_path"].read_text())
        payload["exerciseDefinitions"][0]["equipmentId"] = "different-equipment"
        arguments["plan_path"].write_text(json.dumps(payload))
    elif mutation == "invalid_definition":
        review["definition"]["completionMode"] = "unknown"
    else:
        review["exerciseId"] = "other"
    arguments["review_path"].write_text(json.dumps(review))
    with pytest.raises(ValueError):
        approve_definition_review(**{k: v for k, v in arguments.items() if k != "candidates_path"}, output_path=output)
    assert not output.exists()


def test_existing_review_and_original_plan_cannot_be_overwritten(files):
    arguments, _output = files
    export_definition_review(**arguments)
    with pytest.raises(FileExistsError):
        export_definition_review(**arguments)
    with pytest.raises(FileExistsError):
        approve_definition_review(**{k: v for k, v in arguments.items() if k != "candidates_path"}, output_path=arguments["plan_path"])


def test_cli_requires_explicit_approval_to_persist(files, monkeypatch):
    from exercise_motion_pkg.cli import main

    arguments, output = files
    command = ["exercise-motion", "review-motion-definition",
               "--workout-plan-json", str(arguments["plan_path"]),
               "--exercise-id", arguments["exercise_id"], "--review-json", str(arguments["review_path"])]
    monkeypatch.setattr("sys.argv", [*command, "--candidates-json", str(arguments["candidates_path"])])
    main()
    assert arguments["review_path"].is_file()
    assert not output.exists()
    monkeypatch.setattr("sys.argv", [*command, "--approve", "--out-plan-json", str(output)])
    main()
    approved = load_workout_plan_exercises(output)[0].motion_context["exerciseDefinition"]
    assert approved["review"]["status"] == "approved"


def test_definition_review_before_discovery_preserves_plan_and_covers_repeated_occurrences(tmp_path):
    from copy import deepcopy
    from exercise_motion_pkg.definition_ingestion import prepare_workout_plan_definition_readiness
    from exercise_motion_pkg.definition_review import _target_fingerprint

    plan = tmp_path / "plan.json"
    payload = {"exerciseDefinitions": [
        {"id": "press", "name": "Press", "equipmentId": "bar"},
        {"id": "other-press", "name": "Press", "equipmentId": "dumbbell"},
        {"id": "unused", "name": "Unused"},
        {"id": "timer", "name": "Warm-up timer", "exerciseType": "COUNTDOWN"},
    ], "workouts": [{"workoutComponents": [
        {"type": "Exercise", "id": "monday", "exerciseDefinitionId": "press", "sets": [{"reps": 8}]},
        {"type": "Superset", "exercises": [
            {"type": "Exercise", "id": "friday", "exerciseDefinitionId": "press", "sets": [{"reps": 10}]},
            {"type": "Exercise", "id": "variant", "exerciseDefinitionId": "other-press"},
        ]},
        {"type": "Exercise", "id": "warmup", "exerciseDefinitionId": "timer"},
    ]}, {"enabled": False, "workoutComponents": [
        {"type": "Exercise", "id": "disabled", "exerciseDefinitionId": "unused"},
    ]}]}
    plan.write_text(json.dumps(payload))
    original = plan.read_bytes()
    targets = load_workout_plan_exercises(plan)
    assert [item.exercise_id for item in targets] == ["press", "other-press"]
    review_path = tmp_path / "review.json"
    review = export_definition_review(plan_path=plan, exercise_id="press", review_path=review_path)
    assert review["sourceManifest"] is None and review["status"] == "pending"
    assert prepare_workout_plan_definition_readiness(plan_path=plan)[2]["readyCount"] == 0
    fingerprint = _target_fingerprint(plan, targets[0])
    changed_dose = deepcopy(payload)
    changed_dose["workouts"][0]["workoutComponents"][0]["sets"] = [{"reps": 12}]
    plan.write_text(json.dumps(changed_dose))
    assert _target_fingerprint(plan, load_workout_plan_exercises(plan)[0]) == fingerprint
    review["definition"] = {"definingAction": "Press the bar overhead and return under control.",
                            "completionMode": "return_to_start", "variantQualifiers": [],
                            "bilateralExecution": {}}
    review["definition"]["bodySupportRequirements"] = {"required": [], "prohibited": []}
    review_path.write_text(json.dumps(review))
    output = tmp_path / "approved.json"
    result = approve_definition_review(plan_path=plan, exercise_id="press", review_path=review_path, output_path=output)
    assert result["updatedOccurrences"] == 3  # Definition and both session occurrences.
    _, _, report = prepare_workout_plan_definition_readiness(plan_path=output)
    assert report["readyCount"] == 1 and report["unresolvedCount"] == 1
    approved = json.loads(output.read_text())
    for node in [approved["exerciseDefinitions"][0], approved["workouts"][0]["workoutComponents"][0],
                 approved["workouts"][0]["workoutComponents"][1]["exercises"][0]]:
        node.pop("motionContext")
    assert approved == changed_dose
    assert json.loads(original) == payload
    assert json.loads(plan.read_text()) == changed_dose


@pytest.mark.parametrize("change, expected", [
    ({"exerciseDefinitionId": "missing"}, "missing definition"),
    ({"equipmentId": "different"}, "overrides equipmentId"),
    ({"motionContext": {"stance": "different"}}, "Conflicting motion context"),
])
def test_referenced_plan_rejects_missing_or_conflicting_movement_identity(tmp_path, change, expected):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"exerciseDefinitions": [{"id": "a", "name": "Press", "equipmentId": "bar"}],
        "workouts": [{"workoutComponents": [
            {"type": "Exercise", "id": "one", "exerciseDefinitionId": "a"},
            {"type": "Exercise", "id": "two", "exerciseDefinitionId": "a", **change},
        ]}]}))
    with pytest.raises(ValueError, match=expected):
        load_workout_plan_exercises(plan)


def test_cli_can_prepare_proposals_without_admitting_unapproved_discovery(files, monkeypatch, tmp_path):
    from exercise_motion_pkg import cli

    arguments, _ = files
    called = []
    def prefetch(**kwargs):
        called.append(kwargs)
        return {"counts": {"generated": 1}}
    monkeypatch.setattr(cli, "prefetch_exercise_motion_contracts", prefetch)
    monkeypatch.setattr(cli, "discover_and_rank_youtube_candidates",
                        lambda **kwargs: pytest.fail("Unapproved descriptions reached video discovery"))
    command = ["exercise-motion", "find-youtube-videos", "--workout-plan-json", str(arguments["plan_path"]),
               "--out-json", str(tmp_path / "proposals.json")]
    monkeypatch.setattr("sys.argv", [*command, "--contract-prefetch-only"])
    cli.main()
    assert len(called) == 1
    monkeypatch.setattr("sys.argv", command)
    with pytest.raises(ValueError, match="definition"):
        cli.main()


def test_resume_reopens_definition_review_after_target_approval(files, tmp_path):
    arguments, output = files
    export_definition_review(**arguments)
    approve_definition_review(**{k: v for k, v in arguments.items() if k != "candidates_path"}, output_path=output)
    before = hashlib.sha256(arguments["plan_path"].read_bytes()).hexdigest()
    after = hashlib.sha256(output.read_bytes()).hexdigest()
    manifest = tmp_path / "pending-discovery.json"
    manifest.write_text(json.dumps({
        "exercises": [{"status": "needs_definition_review", "reason": "target_action_definition_unresolved"}],
        "wrapperDiscoverySignature": {"schemaVersion": 1, "policyVersion": 1,
            "argumentsSha256": "args", "exercisePlanSha256": before, "equipmentSha256": ""},
    }))
    script = tmp_path / "check-resume.ps1"
    script.write_text('''param($Runner, $Candidates, $Before, $After)
$ErrorActionPreference = 'Stop'
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Runner, [ref]$null, [ref]$null)
foreach ($name in @('Get-DefinitionReviewReason', 'Test-DiscoveryStageReady')) {
    $node = $ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name}.GetNewClosure(), $true)
    . ([scriptblock]::Create($node.Extent.Text))
}
$discoveryStagePolicyVersion = 1
$item = [pscustomobject]@{exerciseCandidatesPath=$Candidates; discoveryArgumentsSha256='args'; exercisePlanSha256=$Before; equipmentSha256=''}
$payload = Get-Content -LiteralPath $Candidates -Raw | ConvertFrom-Json
if (-not (Test-DiscoveryStageReady -WorkItem $item -Payload $payload)) { throw 'Unchanged pending review was not reusable' }
$item.exercisePlanSha256 = $After
if (Test-DiscoveryStageReady -WorkItem $item -Payload $payload) { throw 'Approved definition did not reopen discovery' }
''')
    runner = Path(__file__).resolve().parents[1] / "scripts/run_exercise_motion_workout_plan.ps1"
    result = subprocess.run(["pwsh", "-NoProfile", "-File", str(script), str(runner), str(manifest), before, after],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("intent", [None, {"arms": "mirrored", "legs": "unconstrained"}, {}])
def test_bilateral_execution_review_round_trip(files, intent):
    from exercise_motion_pkg.definition_ingestion import prepare_workout_plan_definition_readiness
    from exercise_motion_pkg.youtube import exercise_motion_contract_for_prompt, exercise_motion_contract_prompt_body

    arguments, output = files
    review = export_definition_review(**arguments)
    if intent is not None:
        review["definition"]["bilateralExecution"] = intent
    review["definition"]["bodySupportRequirements"] = {"required": [], "prohibited": []}
    arguments["review_path"].write_text(json.dumps(review))
    approve_definition_review(
        **{key: value for key, value in arguments.items() if key != "candidates_path"}, output_path=output,
    )
    _effective, entries, report = prepare_workout_plan_definition_readiness(
        plan_path=arguments["plan_path"], approved_registry_path=output,
    )
    registry_definition = json.loads(output.read_text())["exerciseDefinitions"][0][
        "motionContext"]["exerciseDefinition"]
    definition = registry_definition
    contract = normalize_definition_exercise_motion_contract_response({
        "movementType": "repetition", "completionMode": "return_to_start",
        "bilateralExecution": {"legs": "mirrored"}, "bilateralExecutionAuthority": "structured_definition",
    }, exercise=entries[0], source="llm")
    if intent is None:
        assert report["readyCount"] == 0
        assert report["readinessByExerciseId"]["pull"]["reason"] == "model_execution_intent_unresolved"
        assert "bilateralExecution" not in definition
        assert "bilateralExecution" not in contract
        assert "bilateralExecutionAuthority" not in contract
    else:
        assert report["readyCount"] == 1
        definition = _effective["exerciseDefinitions"][0]["motionContext"]["exerciseDefinition"]
        assert definition["bilateralExecution"] == intent
        assert contract["bilateralExecution"] == intent
        assert contract["bilateralExecutionAuthority"] == "structured_definition"
        if intent:
            assert exercise_motion_contract_for_prompt(contract)["bilateralExecution"] == intent
            assert "bilateralExecution" not in exercise_motion_contract_prompt_body(
                exercise_motion_contract_for_prompt(contract))
            assert contract["bilateralExecution"] == intent


@pytest.mark.parametrize("intent", [{"feet": "mirrored"}, {"arms": "symmetric"}, {"arms": []}, [], None])
def test_invalid_bilateral_execution_review_is_rejected(files, intent):
    arguments, output = files
    review = export_definition_review(**arguments)
    review["definition"]["bilateralExecution"] = intent
    arguments["review_path"].write_text(json.dumps(review))
    with pytest.raises(ValueError, match="bilateralExecution"):
        approve_definition_review(
            **{key: value for key, value in arguments.items() if key != "candidates_path"}, output_path=output,
        )
    assert not output.exists()


def test_approved_demonstration_member_intent_round_trips_as_performer_relative(files):
    arguments, output = files
    review = export_definition_review(**arguments)
    review["definition"]["bilateralExecution"] = {}
    review["definition"]["bodySupportRequirements"] = {"required": [], "prohibited": []}
    review["definition"]["demonstrationMembers"] = {
        "semantics": "performer_relative",
        "members": [
            {"id": "outbound", "role": "left", "playback": "once", "startingHip": "left"},
            {"id": "return", "role": "right", "playback": "loop", "startingHip": "right"},
        ],
    }
    arguments["review_path"].write_text(json.dumps(review))
    approve_definition_review(
        **{key: value for key, value in arguments.items() if key != "candidates_path"},
        output_path=output,
    )
    from exercise_motion_pkg.definition_ingestion import prepare_workout_plan_definition_readiness
    _, entries, report = prepare_workout_plan_definition_readiness(
        plan_path=arguments["plan_path"], approved_registry_path=output)
    assert report["readyCount"] == 1
    assert entries[0].motion_context["exerciseDefinition"]["demonstrationMembers"] == review[
        "definition"]["demonstrationMembers"]


@pytest.mark.parametrize("mutation", ["insert", "delete", "change", "null"])
def test_registry_demonstration_members_must_match_hash_bound_review(files, mutation):
    from exercise_motion_pkg.definition_ingestion import prepare_workout_plan_definition_readiness

    arguments, output = files
    review = export_definition_review(**arguments)
    members = {"semantics": "performer_relative", "members": [
        {"id": "outbound", "role": "left", "playback": "once"},
    ]}
    if mutation in {"delete", "change"}:
        review["definition"]["demonstrationMembers"] = members
    review["definition"]["bilateralExecution"] = {}
    review["definition"]["bodySupportRequirements"] = {"required": [], "prohibited": []}
    arguments["review_path"].write_text(json.dumps(review))
    approve_definition_review(
        **{key: value for key, value in arguments.items() if key != "candidates_path"},
        output_path=output,
    )
    registry = json.loads(output.read_text())
    approved = registry["exerciseDefinitions"][0]["motionContext"]["exerciseDefinition"]
    if mutation == "insert":
        approved["demonstrationMembers"] = members
    elif mutation == "delete":
        approved.pop("demonstrationMembers")
    elif mutation == "change":
        approved["demonstrationMembers"] = {
            "semantics": "performer_relative", "members": [
                {"id": "replacement", "role": "right", "playback": "loop"},
            ],
        }
    else:
        approved["demonstrationMembers"] = None
    output.write_text(json.dumps(registry))

    _, _, report = prepare_workout_plan_definition_readiness(
        plan_path=arguments["plan_path"], approved_registry_path=output,
    )
    assert report["readinessByExerciseId"]["pull"]["reason"] == (
        "approved_definition_differs_from_reviewed_proposal"
    )


def test_demonstration_member_review_rejects_duplicate_ids_separately(files):
    arguments, output = files
    review = export_definition_review(**arguments)
    review["definition"]["demonstrationMembers"] = {
        "semantics": "performer_relative",
        "members": [{"id": "same", "role": "left", "playback": "loop"},
                    {"id": "same", "role": "right", "playback": "loop"}],
    }
    arguments["review_path"].write_text(json.dumps(review))
    with pytest.raises(ValueError, match="demonstration member identity"):
        approve_definition_review(
            **{key: value for key, value in arguments.items() if key != "candidates_path"},
            output_path=output)
    assert not output.exists()


def test_demonstration_intent_rejects_unknown_semantics(files):
    arguments, output = files
    review = export_definition_review(**arguments)
    review["definition"]["demonstrationMembers"] = {
        "semantics": "screen_relative",
        "members": [{"id": "valid", "role": "left", "playback": "loop"}],
    }
    arguments["review_path"].write_text(json.dumps(review))
    with pytest.raises(ValueError, match="performer_relative"):
        approve_definition_review(
            **{key: value for key, value in arguments.items() if key != "candidates_path"},
            output_path=output)
    assert not output.exists()
