from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import re
import sys
from collections import defaultdict
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from workout_generator_pkg.exercise_variants import resolve_exercise_variants
from exercise_motion_pkg.artifact_state import (
    build_packaged_artifact_state,
    validate_artifact_state,
)
from exercise_motion_pkg.review_window import validate_final_output_review_window
from exercise_motion_pkg.acceptance import postprocess_geometry_rejections, source_selection_clearance_is_current
from exercise_motion_pkg.bake_and_rank import (
    SOURCE_SELECTION_POLICY_VERSION,
    source_selection_clearance_for_workspace,
)
from exercise_motion_pkg.youtube import EXERCISE_MOTION_CONTRACT_POLICY_VERSION, extract_workout_plan_exercises


MOVEMENT_FORMAT = "wear_skeleton_json_v1"
MOVEMENT_COMPRESSION = "gzip+base64"
BUNDLE_MOVEMENT_FORMAT = "wear_movement_bundle_json_v2"
BUNDLE_MOVEMENT_COMPRESSION = "gzip+base64"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Attach generated wear skeleton movement JSON files to a workout-plan or exercise-library package "
            "using a workout motion summary or exercise-library revalidation report."
        )
    )
    parser.add_argument(
        "--workout-plan-package-json",
        required=True,
        help="Source WorkoutPlanPackage JSON to enrich.",
    )
    parser.add_argument(
        "--motion-summary-json",
        required=True,
        help=(
            "workout_motion_generation_summary.json or exercise_library_revalidation_report.json "
            "produced by the movement pipeline."
        ),
    )
    parser.add_argument(
        "--output-json",
        required=True,
        help="Destination WorkoutPlanPackage JSON with movement refs and movement backups.",
    )
    parser.add_argument(
        "--movement-id-prefix",
        default="exercise-motion",
        help="Prefix used when creating ExerciseMovementRef movementId values.",
    )
    parser.add_argument(
        "--strict-id-match",
        action="store_true",
        help="Do not fall back to normalized exercise-name matching when exercise ids do not match.",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Write the package even when no generated movements can be attached.",
    )
    parser.add_argument("--source-reference-mapping-json", help="Explicit approved source-to-target attachment bindings.")
    parser.add_argument("--demonstration-producer-records-json",
                        help="Trusted producer/store receipt index for approved v2 members.")
    return parser


def load_json_file(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def normalize_key(value: Any) -> str:
    return str(value).strip().lower()


def normalize_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).strip().lower())


def is_approved_summary_item(summary_item: dict[str, Any]) -> bool:
    """Only attach movements with an explicit successful pipeline status."""
    status = summary_item.get("status")
    return isinstance(status, str) and normalize_key(status) in {"completed", "valid"}


def iter_motion_summary_items(summary: dict[str, Any]):
    items = summary.get("exercises")
    if not isinstance(items, list):
        items = summary.get("results")
    return items if isinstance(items, list) else []


def revalidated_selection_motion_path(
    summary_item: dict[str, Any],
    *,
    summary_path: Path,
    summary: dict[str, Any],
) -> Path | None:
    selected_path = resolve_motion_path(
        summary_item.get("selectedWearSkeletonPath"),
        summary_path,
        summary,
    )
    if selected_path is not None:
        return selected_path
    workspace = resolve_motion_path(summary_item.get("workspace"), summary_path, summary)
    if workspace is None or not workspace.is_dir():
        return None
    selected_dir = workspace / "selected"
    selected_manifest_path = selected_dir / "selection_manifest.json"
    if selected_manifest_path.exists():
        try:
            selected_manifest = load_json_file(selected_manifest_path)
            selected = selected_manifest.get("selected") if isinstance(selected_manifest, dict) else None
            if isinstance(selected, dict):
                selected_path = resolve_motion_path(
                    selected.get("selectedWearSkeletonPath"),
                    summary_path,
                    summary,
                )
                if selected_path is not None:
                    return selected_path
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    copied_skeletons = sorted(selected_dir.glob("*_wear_skeleton.json"))
    return copied_skeletons[0].resolve() if len(copied_skeletons) == 1 else None


def selection_manifest_path_for_summary_item(
    summary_item: dict[str, Any],
    *,
    summary_path: Path,
    summary: dict[str, Any],
) -> Path | None:
    manifest_path = resolve_motion_path(
        summary_item.get("selectionManifestPath"),
        summary_path,
        summary,
    )
    if manifest_path is not None:
        return manifest_path

    workspace = resolve_motion_path(summary_item.get("workspace"), summary_path, summary)
    if workspace is None or not workspace.is_dir():
        return None
    candidate = workspace / "selected" / "selection_manifest.json"
    return candidate.resolve() if candidate.is_file() else None


def selected_review_identity(selected: dict[str, Any]) -> dict[str, Any] | None:
    identity = selected.get("selectedSkeletonIdentity")
    if isinstance(identity, dict):
        return identity

    ranking = selected.get("ranking")
    ranking_payload = ranking.get("payload") if isinstance(ranking, dict) else None
    final_validation = (
        ranking_payload.get("finalOutputValidation")
        if isinstance(ranking_payload, dict)
        else None
    )
    render_evidence = (
        final_validation.get("renderEvidence")
        if isinstance(final_validation, dict)
        else None
    )
    identity = (
        render_evidence.get("skeletonIdentity")
        if isinstance(render_evidence, dict)
        else None
    )
    return identity if isinstance(identity, dict) else None


def successful_final_validation(selected: dict[str, Any], artifact_class: str) -> dict[str, Any] | None:
    ranking = selected.get("ranking")
    ranking_payload = ranking.get("payload") if isinstance(ranking, dict) else None
    final_validation = (
        ranking_payload.get("finalOutputValidation")
        if isinstance(ranking_payload, dict)
        else None
    )
    if not isinstance(final_validation, dict) or final_validation.get("passed") is not True:
        return None
    artifact_class_gate = final_validation.get("artifactClassGate")
    if (
        not isinstance(artifact_class_gate, dict)
        or artifact_class_gate.get("passed") is not True
        or artifact_class_gate.get("artifactClass") != artifact_class
    ):
        return None
    render_evidence = final_validation.get("renderEvidence")
    if (
        not isinstance(render_evidence, dict)
        or render_evidence.get("available") is not True
        or render_evidence.get("passed") is not True
    ):
        return None
    return render_evidence


def validate_selected_movement(
    selected_path: Path,
    summary_item: dict[str, Any],
    *,
    summary_path: Path,
    summary: dict[str, Any],
) -> dict[str, Any]:
    payload, _ = _validated_selected_movement_snapshot(
        selected_path, summary_item, summary_path=summary_path, summary=summary)
    return payload


def _validated_selected_movement_snapshot(
    selected_path: Path,
    summary_item: dict[str, Any],
    *,
    summary_path: Path,
    summary: dict[str, Any],
) -> tuple[dict[str, Any], bytes]:
    movement_bytes = selected_path.read_bytes()
    try:
        movement_payload = json.loads(movement_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Selected wear skeleton is not valid JSON: {selected_path}") from exc
    if not isinstance(movement_payload, dict) or not isinstance(movement_payload.get("frames"), list):
        raise ValueError(f"Selected wear skeleton has no frame array: {selected_path}")

    try:
        movement_state = validate_artifact_state(
            movement_payload.get("artifactState"),
            movement_payload=movement_payload,
        )
    except ValueError as exc:
        raise ValueError(f"Selected wear skeleton has invalid artifact state: {selected_path}: {exc}") from exc
    if movement_state["terminal"] is not True:
        raise ValueError(f"Selected wear skeleton is not a terminal artifact: {selected_path}")

    manifest_path = selection_manifest_path_for_summary_item(
        summary_item,
        summary_path=summary_path,
        summary=summary,
    )
    if manifest_path is None:
        raise ValueError(
            f"Selected wear skeleton has no selection manifest for review parity: {selected_path}"
        )
    try:
        selection_manifest = load_json_file(manifest_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not load selected movement manifest: {manifest_path}") from exc
    if (
        not isinstance(selection_manifest, dict)
        or selection_manifest.get("selectionStatus") != "selected"
    ):
        raise ValueError(f"Selection manifest does not approve a selected movement: {manifest_path}")
    selected = selection_manifest.get("selected") if isinstance(selection_manifest, dict) else None
    if not isinstance(selected, dict):
        raise ValueError(f"Selected movement manifest has no selected artifact: {manifest_path}")
    if selected.get("artifactState") != movement_state:
        raise ValueError(
            f"Selected skeleton artifact state differs from its selection manifest: {selected_path}"
        )

    source_workspace_value = selected.get("sourceCandidateWorkspace")
    if source_workspace_value:
        source_workspace = Path(str(source_workspace_value))
        if not source_workspace.is_absolute():
            source_workspace = manifest_path.parent / source_workspace
    else:
        source_workspace = Path(str(selected.get("candidateWorkspace") or ""))
    source_required = selection_manifest.get("preReconstructionSourceValidationEnabled") is not False
    source_explicitly_disabled = selection_manifest.get(
        "preReconstructionSourceValidationExplicitlyDisabled"
    ) is True
    selected_exercise_name = str(selected.get("exerciseName") or "").strip()
    if not selected_exercise_name:
        raise ValueError(
            f"Selection manifest has no exercise identity for source-selection clearance: {manifest_path}"
        )
    selected_candidate = selected.get("candidate") if isinstance(selected.get("candidate"), dict) else {}
    selected_ranking = selected.get("ranking") if isinstance(selected.get("ranking"), dict) else {}
    selected_ranking_payload = selected_ranking.get("payload") if isinstance(selected_ranking.get("payload"), dict) else {}
    selected_contract = selected_ranking_payload.get("exerciseMotionContract")
    if selected_contract is None:
        selected_contract = selected_candidate.get("exerciseMotionContract")
    if selected_contract is not None and (
        not isinstance(selected_contract, dict)
        or selected_contract.get("contractPolicyVersion")
        != EXERCISE_MOTION_CONTRACT_POLICY_VERSION
    ):
        observed_policy_version = (
            selected_contract.get("contractPolicyVersion")
            if isinstance(selected_contract, dict)
            else None
        )
        raise ValueError(
            "Selected exercise motion contract policy version "
            f"{observed_policy_version!r} is not current "
            f"(expected {EXERCISE_MOTION_CONTRACT_POLICY_VERSION})"
        )
    failures = postprocess_geometry_rejections(movement_payload, selected_contract)
    if failures:
        raise ValueError(f"Selected movement failed final geometry checks: {failures}: {selected_path}")
    if movement_payload.get("nativeFootGeometry"):
        from exercise_motion_pkg.bake_and_rank import _selected_section_bake_code_digest
        from exercise_motion_pkg.acceptance import selected_bake_code_problem
        if selected_bake_code_problem(movement_payload, _selected_section_bake_code_digest()["sha256"]):
            raise ValueError(f"Selected movement requires current post-processing: {selected_path}")
    clearance = selected.get("sourceSelectionClearance")
    selected_source_value = selected.get("selectedInputVideoPath")
    selected_source_path = Path(str(selected_source_value)) if selected_source_value else None
    if selected_source_path is not None and not selected_source_path.is_absolute():
        selected_source_path = manifest_path.parent / selected_source_path
    current_clearance = source_selection_clearance_for_workspace(
        source_workspace,
        required=source_required,
        explicitly_disabled=source_explicitly_disabled,
        expected_exercise_name=selected_exercise_name,
        expected_contract=selected_contract if isinstance(selected_contract, dict) else None,
    )
    if (
        not isinstance(clearance, dict)
        or clearance.get("status") != "cleared"
        or not source_selection_clearance_is_current(
            selection_manifest,
            source_policy_version=SOURCE_SELECTION_POLICY_VERSION,
            selected_source_path=selected_source_path,
            expected_exercise_name=selected_exercise_name,
            expected_contract=selected_contract if isinstance(selected_contract, dict) else None,
        )
        or not isinstance(clearance, dict)
        or clearance != current_clearance
    ):
        raise ValueError(
            f"Selection manifest has no current source-selection clearance: {manifest_path}"
        )

    render_evidence = successful_final_validation(selected, movement_state["artifactClass"])
    if render_evidence is None:
        raise ValueError(f"Selection manifest has no passing final render validation: {manifest_path}")
    try:
        validate_final_output_review_window(
            render_evidence.get("reviewWindow"),
            artifact_state=movement_state,
            movement_payload=movement_payload,
        )
    except ValueError as exc:
        raise ValueError(
            f"Selection manifest final review window does not match the selected artifact: {manifest_path}: {exc}"
        ) from exc

    review_identity = selected_review_identity(selected)
    if not isinstance(review_identity, dict):
        raise ValueError(f"Selection manifest has no final review identity: {manifest_path}")
    rendered_identity = render_evidence.get("skeletonIdentity")
    if not isinstance(rendered_identity, dict):
        raise ValueError(f"Final render validation has no skeleton identity: {manifest_path}")
    if any(
        review_identity.get(key) != rendered_identity.get(key)
        for key in ("sha256", "frameCount")
    ):
        raise ValueError(f"Selection identity differs from final render review: {manifest_path}")
    expected_hash = review_identity.get("sha256")
    expected_frame_count = review_identity.get("frameCount")
    actual_hash = hashlib.sha256(movement_bytes).hexdigest()
    if expected_hash != actual_hash or expected_frame_count != len(movement_payload["frames"]):
        raise ValueError(
            f"Selected skeleton differs from the final reviewed artifact: {selected_path}"
        )
    return movement_payload, movement_bytes


def movement_id_for(prefix: str, exercise_id: Any, exercise_name: Any) -> str:
    raw_key = str(exercise_id).strip() if exercise_id is not None and str(exercise_id).strip() else ""
    if not raw_key:
        raw_key = normalize_name(exercise_name) or "movement"
    return f"{prefix}:{raw_key}"


def gzip_base64(data: bytes) -> str:
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as gzip_file:
        gzip_file.write(data)
    return base64.b64encode(output.getvalue()).decode("ascii")


def iter_package_exercises(workout_plan_package: dict[str, Any]):
    for definition_index, definition in enumerate(
        workout_plan_package.get("exerciseDefinitions") or []
    ):
        if isinstance(definition, dict):
            yield definition, f"exerciseDefinitions[{definition_index}]"

    for workout_index, workout in enumerate(workout_plan_package.get("workouts") or []):
        if not isinstance(workout, dict):
            continue
        for component_index, component in enumerate(workout.get("workoutComponents") or []):
            yield from iter_component_exercises(
                component,
                f"workouts[{workout_index}].workoutComponents[{component_index}]",
            )


def iter_component_exercises(component: Any, location: str):
    if not isinstance(component, dict):
        return

    component_type = component.get("type")
    if component_type == "Exercise":
        yield component, location
        return

    if component_type == "Superset":
        for exercise_index, exercise in enumerate(component.get("exercises") or []):
            if isinstance(exercise, dict):
                yield exercise, f"{location}.exercises[{exercise_index}]"
        return

    if "sets" in component and "name" in component:
        yield component, location


def resolve_motion_path(path_value: Any, summary_path: Path, summary: dict[str, Any]) -> Path | None:
    if path_value is None:
        return None

    raw_path = str(path_value).strip()
    if not raw_path:
        return None

    path = Path(raw_path)
    candidates = [path]

    if not path.is_absolute():
        candidates.append(summary_path.parent / path)
        workspace_root = summary.get("workspaceRoot")
        if workspace_root:
            candidates.append(Path(str(workspace_root)) / path)

    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()

    return None


def existing_backups_by_key(workout_plan_package: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    backups: dict[tuple[str, str], dict[str, Any]] = {}
    for field_name in ("exerciseMovements", "ExerciseMovements"):
        for backup in workout_plan_package.get(field_name) or []:
            if not isinstance(backup, dict):
                continue
            movement_ref = backup.get("movementRef")
            if not isinstance(movement_ref, dict):
                continue
            movement_id = str(movement_ref.get("movementId") or "").strip()
            content_hash = str(movement_ref.get("contentHash") or "").strip().lower()
            if movement_id and content_hash:
                backups[(movement_id, content_hash)] = backup
    return backups


def json_identity(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def approved_motion_context_matches(actual: Any, expected: dict[str, Any]) -> bool:
    if not isinstance(actual, dict):
        return False
    actual = deepcopy(actual)
    definition, expected_definition = actual.get("exerciseDefinition", {}), expected.get("exerciseDefinition", {})
    if not isinstance(definition, dict) or not isinstance(expected_definition, dict):
        return False
    review, expected_review = definition.get("review", {}), expected_definition.get("review", {})
    if not isinstance(review, dict) or not isinstance(expected_review, dict):
        return False
    approved_at = expected_review.get("approvedAtUtc")
    if approved_at is not None and review.get("approvedAtUtc") != approved_at:
        try:
            observed = datetime.fromisoformat(review["approvedAtUtc"])
            approved = datetime.fromisoformat(approved_at)
        except (KeyError, TypeError, ValueError):
            return False
        if observed.utcoffset() is None or approved.utcoffset() is None or observed != approved:
            return False
        # Older PowerShell converted this timestamp to local time while copying context.
        review["approvedAtUtc"] = approved_at
    return all(actual.get(key) == value for key, value in expected.items())


def load_source_reference_bindings(path: Path | None, package: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    document = load_json_file(path)
    bindings = document.get("bindings") if isinstance(document, dict) else None
    if not isinstance(bindings, list) or not bindings:
        raise ValueError("Source-reference mapping needs nonempty bindings.")
    result = {}
    target_ids = set()
    for binding in bindings:
        if not isinstance(binding, dict) or binding.get("motionReferenceOnly") is not True or binding.get("allowedDifference") != "external_load_not_shown":
            raise ValueError("Source-reference binding must explicitly approve only external load not shown.")
        source_id, target_id = binding.get("sourceReferenceDefinitionId"), binding.get("targetDefinitionId")
        if not isinstance(source_id, str) or not source_id or not isinstance(target_id, str) or not target_id or source_id == target_id:
            raise ValueError("Source-reference binding needs distinct source and target definition IDs.")
        if source_id in result or target_id in target_ids:
            raise ValueError("Ambiguous source-reference binding.")
        def referenced_path(key: str) -> Path:
            value = binding.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f"Source-reference binding is missing {key}.")
            candidate = Path(value)
            return candidate if candidate.is_absolute() else path.parent / candidate
        source_plan = load_json_file(referenced_path("sourcePlanPath"))
        def definition(plan: dict[str, Any], identifier: str) -> dict[str, Any]:
            matches = [row for row in plan.get("exerciseDefinitions", []) if isinstance(row, dict) and row.get("id") == identifier]
            if len(matches) != 1:
                raise ValueError(f"Source-reference definition missing or ambiguous: {identifier}")
            return matches[0]
        source, target = definition(source_plan, source_id), definition(package, target_id)
        for label, value in (("sourceDefinition", source), ("targetDefinition", target),
                             ("sourceMotionContext", source.get("motionContext")), ("targetMotionContext", target.get("motionContext"))):
            if binding.get(label + "Sha256") != json_identity(value):
                raise ValueError(f"Stale source-reference {label} identity.")
        approval_path = referenced_path("approvalPath")
        if binding.get("approvalSha256") != hashlib.sha256(approval_path.read_bytes()).hexdigest():
            raise ValueError("Stale source-reference approval digest.")
        approval = load_json_file(approval_path)
        if (approval.get("authority") != "explicit_user_approval" or approval.get("exportedExerciseUnchanged") is not True
            or approval.get("exerciseName") != target.get("name") or approval.get("sourceReferenceExerciseName") != source.get("name")
            or not approval.get("allowedDifference") or not approval.get("userAnswer")):
            raise ValueError("Source-reference approval does not authorize these identities.")
        source_context, target_context = source.get("motionContext") or {}, target.get("motionContext") or {}
        source_action, target_action = source_context.get("exerciseDefinition") or {}, target_context.get("exerciseDefinition") or {}
        for key in ("completionMode", "requiredPhases", "bilateralExecution"):
            if not source_action.get(key) or source_action.get(key) != target_action.get(key):
                raise ValueError(f"Source-reference movement requirement differs: {key}")
        for key in ("exerciseType", "bodyWeightPercentage", "requiredAccessoryEquipmentIds"):
            if source.get(key) != target.get(key):
                raise ValueError(f"Source-reference movement requirement differs: {key}")
        if ({key: value for key, value in source.items() if key not in {"id", "name", "equipmentId", "motionContext"}}
            != {key: value for key, value in target.items() if key not in {"id", "name", "equipmentId", "motionContext"}}):
            raise ValueError("Source-reference contains other definition differences.")
        for accessory_id in source.get("requiredAccessoryEquipmentIds") or []:
            for plan in (source_plan, package):
                accessories = [row for row in plan.get("accessoryEquipments", []) if row.get("id") == accessory_id]
                if len(accessories) != 1:
                    raise ValueError("Source-reference accessory identity is missing or ambiguous.")
            source_type = next(row.get("type") for row in source_plan["accessoryEquipments"] if row.get("id") == accessory_id)
            target_type = next(row.get("type") for row in package["accessoryEquipments"] if row.get("id") == accessory_id)
            if source_type != target_type:
                raise ValueError("Source-reference accessory type differs.")
        equipment = [row for row in package.get("equipments", []) if isinstance(row, dict) and row.get("id") == target.get("equipmentId")]
        if source.get("equipmentId") is not None or not target.get("equipmentId") or len(equipment) != 1 or not equipment[0].get("type"):
            raise ValueError("Source-reference equipment difference must be an absent external load with a defined target equipment type.")
        # Action wording and variant qualifiers may express the explicitly approved load difference.
        def remaining_context(context: dict[str, Any]) -> dict[str, Any]:
            action = {key: value for key, value in context.get("exerciseDefinition", {}).items()
                      if key not in {"definingAction", "variantQualifiers", "review", "source"}}
            return {**context, "exerciseDefinition": action}
        if remaining_context(source_context) != remaining_context(target_context):
            raise ValueError("Source-reference contains other motion-context differences.")
        result[source_id] = {**binding, "sourceDefinition": source, "targetDefinition": target,
                             "sourcePlan": source_plan, "approval": approval}
        target_ids.add(target_id)
    return result


def source_reference_generation_plan(package: dict[str, Any], mapping_path: Path) -> dict[str, Any]:
    """Use approved reference identities for generation while leaving the export untouched."""
    bindings = load_source_reference_bindings(mapping_path, package)
    from exercise_motion_pkg.youtube import extract_workout_plan_exercises
    target_entries = {
        entry.exercise_id: entry
        for entry in extract_workout_plan_exercises(package)
    }
    source_entries_by_target: dict[str, Any] = {}
    for binding in bindings.values():
        source_id = binding["sourceReferenceDefinitionId"]
        source_entries = [
            entry for entry in extract_workout_plan_exercises(binding["sourcePlan"])
            if entry.exercise_id == source_id
        ]
        if len(source_entries) != 1:
            raise ValueError(f"Source-reference exercise entry missing or ambiguous: {source_id}")
        source_context = source_entries[0].motion_context
        sparse_context = binding["sourceDefinition"].get("motionContext") or {}

        def contains_approved_fields(actual: Any, expected: Any) -> bool:
            if isinstance(expected, dict):
                return isinstance(actual, dict) and all(
                    key in actual and contains_approved_fields(actual[key], value)
                    for key, value in expected.items()
                )
            if isinstance(expected, list):
                return isinstance(actual, list) and actual == expected
            return type(actual) is type(expected) and actual == expected

        if not contains_approved_fields(source_context, sparse_context):
            raise ValueError(f"Source-reference sparse motion context is not contained in source exercise entry: {source_id}")
        source_entries_by_target[binding["targetDefinitionId"]] = source_context
    replacements = {binding["targetDefinitionId"]: binding["sourceDefinition"] for binding in bindings.values()}
    existing_ids = {row.get("id") for row in package.get("exerciseDefinitions", [])}
    if any(source["id"] in existing_ids for source in replacements.values()):
        raise ValueError("Source-reference identity already exists in the target plan.")
    plan = json.loads(json.dumps(package))
    plan["exerciseDefinitions"] = json.loads(json.dumps([
        replacements.get(row.get("id"), row) for row in plan["exerciseDefinitions"]]))
    plan["motionSourceReferenceBindings"] = [
        {"targetDefinitionId": binding["targetDefinitionId"],
         "targetExerciseName": binding["targetDefinition"]["name"],
         "sourceReferenceDefinitionId": binding["sourceReferenceDefinitionId"],
         "sourceReferenceExerciseName": binding["sourceDefinition"]["name"],
         # Generation rewrites prescription identity to the source exercise,
         # but staged source review must still use the approved target motion
         # requirements. Keep this validated pair in the derived plan so the
         # staged-wave consumer can recover it without changing source keys.
         "motionReferenceOnly": binding["motionReferenceOnly"],
         "allowedDifference": binding["allowedDifference"],
         "approvalPath": binding["approvalPath"],
         "approvalSha256": binding["approvalSha256"],
         "sourceMotionContext": json.loads(json.dumps(binding["sourceDefinition"].get("motionContext") or {})),
         "sourceMotionContextSha256": binding["sourceMotionContextSha256"],
         "sourceExerciseMotionContext": json.loads(json.dumps(
             source_entries_by_target[binding["targetDefinitionId"]]
         )),
         "sourceExerciseMotionContextSha256": json_identity(
             source_entries_by_target[binding["targetDefinitionId"]]
         ),
         "targetMotionContext": json.loads(json.dumps(binding["targetDefinition"].get("motionContext") or {})),
         "targetMotionContextSha256": binding["targetMotionContextSha256"],
         "sourceDefinitionSha256": binding["sourceDefinitionSha256"],
         "targetDefinitionSha256": binding["targetDefinitionSha256"],
         "targetDefinition": json.loads(json.dumps(binding["targetDefinition"])),
         "targetExerciseMotionContext": json.loads(json.dumps(
             target_entries[binding["targetDefinitionId"]].motion_context
             if binding["targetDefinitionId"] in target_entries
             else binding["targetDefinition"].get("motionContext") or {}
         )),
         "targetExerciseMotionContextSha256": json_identity(
             target_entries[binding["targetDefinitionId"]].motion_context
             if binding["targetDefinitionId"] in target_entries
             else binding["targetDefinition"].get("motionContext") or {}
         ),
         "targetExerciseSlug": (
             target_entries[binding["targetDefinitionId"]].slug
             if binding["targetDefinitionId"] in target_entries else None
         )}
        for binding in bindings.values()
    ]

    def rewrite_references(value: Any) -> None:
        if isinstance(value, dict):
            target = value.get("exerciseDefinitionId")
            if target in replacements:
                source = replacements[target]
                value["exerciseDefinitionId"] = source["id"]
                for key in ("equipmentId", "motionContext", "name"):
                    if key in value:
                        if key in source:
                            value[key] = json.loads(json.dumps(source[key]))
                        else:
                            value.pop(key)
            for child in value.values():
                rewrite_references(child)
        elif isinstance(value, list):
            for child in value:
                rewrite_references(child)

    rewrite_references(plan)
    return plan


def main() -> int:
    args = build_parser().parse_args()
    producer_records = (load_json_file(Path(args.demonstration_producer_records_json))
                       if args.demonstration_producer_records_json else None)

    package_path = Path(args.workout_plan_package_json).resolve()
    summary_path = Path(args.motion_summary_json).resolve()
    output_path = Path(args.output_json).resolve()

    workout_plan_package = resolve_exercise_variants(load_json_file(package_path), in_place=True)
    if not isinstance(workout_plan_package, dict):
        raise ValueError("Workout-plan package JSON root must be an object.")

    summary = load_json_file(summary_path)
    if not isinstance(summary, dict):
        raise ValueError("Motion summary JSON root must be an object.")
    bindings = load_source_reference_bindings(
        Path(args.source_reference_mapping_json).resolve() if args.source_reference_mapping_json else None,
        workout_plan_package,
    )
    used_bindings: set[str] = set()
    reference_audit = []
    approved_ids = [item.get("exerciseId") for item in iter_motion_summary_items(summary)
                    if isinstance(item, dict) and is_approved_summary_item(item)]
    if any(binding["targetDefinitionId"] in approved_ids for binding in bindings.values()):
        raise ValueError("Mapped target also has an approved direct source result; attachment is ambiguous.")

    id_index: dict[str, list[tuple[dict[str, Any], str]]] = defaultdict(list)
    name_index: dict[str, list[tuple[dict[str, Any], str]]] = defaultdict(list)
    targets = extract_workout_plan_exercises(workout_plan_package)
    target_ids = {normalize_key(target.exercise_id) for target in targets}
    for exercise, location in iter_package_exercises(workout_plan_package):
        definition_id = exercise.get("exerciseDefinitionId")
        exercise_id = exercise.get("id")
        if location.startswith("exerciseDefinitions[") and normalize_key(exercise_id) not in target_ids:
            continue
        if definition_id is not None:
            if normalize_key(definition_id) not in target_ids:
                continue
            id_index[normalize_key(definition_id)].append((exercise, location))
        elif exercise_id is not None and str(exercise_id).strip():
            id_index[normalize_key(exercise_id)].append((exercise, location))

        exercise_name = exercise.get("name")
        normalized_name = normalize_name(exercise_name)
        if normalized_name:
            name_index[normalized_name].append((exercise, location))

    movement_backups = existing_backups_by_key(workout_plan_package)
    attached_count = 0
    skipped_unapproved_count = 0
    warning_count = 0

    for summary_item in iter_motion_summary_items(summary):
        if not isinstance(summary_item, dict):
            continue
        if not is_approved_summary_item(summary_item):
            skipped_unapproved_count += 1
            continue

        exercise_id = summary_item.get("exerciseId")
        exercise_name = summary_item.get("exerciseName")
        binding = bindings.get(exercise_id)
        attachment_id = binding["targetDefinitionId"] if binding else exercise_id
        if binding and exercise_id in used_bindings:
            raise ValueError(f"Ambiguous duplicate mapped source result: {exercise_id}")
        selected_path = revalidated_selection_motion_path(
            summary_item,
            summary_path=summary_path,
            summary=summary,
        )
        if selected_path is None:
            continue

        matches = []
        match_source = ""
        if attachment_id is not None and str(attachment_id).strip():
            matches = id_index.get(normalize_key(attachment_id), [])
            match_source = "id"

        if not matches and not binding and not args.strict_id_match:
            normalized_name = normalize_name(exercise_name)
            if normalized_name:
                matches = name_index.get(normalized_name, [])
                match_source = "name"

        if not matches:
            warning_count += 1
            print(
                f"warning: no package exercise matched summary exercise "
                f"id={exercise_id!r} name={exercise_name!r}",
                file=sys.stderr,
            )
            continue

        movement_payload, movement_bytes = _validated_selected_movement_snapshot(
            selected_path,
            summary_item,
            summary_path=summary_path,
            summary=summary,
        )
        manifest_path = selection_manifest_path_for_summary_item(
            summary_item, summary_path=summary_path, summary=summary)
        selected_record = load_json_file(manifest_path).get("selected") if manifest_path else None
        selected_contract = None
        if isinstance(selected_record, dict):
            ranking_payload = (selected_record.get("ranking") or {}).get("payload") or {}
            candidate = selected_record.get("candidate") or {}
            selected_contract = (ranking_payload.get("exerciseMotionContract")
                                 or candidate.get("exerciseMotionContract"))
        member_intent = selected_contract.get("demonstrationMembers") if isinstance(selected_contract, dict) else None
        if member_intent is not None:
            from exercise_motion_pkg.demonstration_bundle import verify_producer_receipts
            bundle_path = summary_item.get("selectedWearSkeletonPath")
            bundle = movement_payload
            if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_MOVEMENT_FORMAT:
                raise ValueError("approved demonstration intent requires a v2 bundle")
            verify_producer_receipts(bundle, approved_contract=member_intent,
                                     producer_records=producer_records)
            raise ValueError("v2 trusted producer record publication is not wired to the package backup store")
        if binding:
            manifest_path = selection_manifest_path_for_summary_item(summary_item, summary_path=summary_path, summary=summary)
            selected = load_json_file(manifest_path)["selected"]
            candidate = selected.get("candidate") or {}
            ranking_payload = (selected.get("ranking") or {}).get("payload") or {}
            contract = ranking_payload.get("exerciseMotionContract") or candidate.get("exerciseMotionContract") or {}
            source = binding["sourceDefinition"]
            selected_exercise_id = selected.get("exerciseId")
            if selected_exercise_id is None or selected_exercise_id == "":
                selected_exercise_id = exercise_id
            if (exercise_name != source.get("name") or selected.get("exerciseName") != source.get("name")
                or selected_exercise_id != exercise_id
                or not approved_motion_context_matches(contract.get("motionContext"), source.get("motionContext", {}))):
                raise ValueError("Mapped selected source does not match its approved source definition/context.")
            used_bindings.add(exercise_id)
            reference_audit.append({key: value for key, value in binding.items()
                                    if key not in {"sourceDefinition", "targetDefinition"}} | {
                "sourceExerciseName": exercise_name, "selectionManifestPath": str(manifest_path),
                "selectedSkeletonSha256": hashlib.sha256(movement_bytes).hexdigest(),
            })
        packaged_artifact_state = build_packaged_artifact_state(
            movement_payload["artifactState"],
            package_class="packaged_movement",
        )

        content_hash = hashlib.sha256(movement_bytes).hexdigest()
        movement_id = movement_id_for(args.movement_id_prefix, attachment_id, exercise_name)
        movement_ref = {
            "movementId": movement_id,
            "contentHash": content_hash,
            "format": MOVEMENT_FORMAT,
            "version": 1,
        }

        for exercise, _location in matches:
            exercise["movementRef"] = movement_ref
            attached_count += 1

        movement_backups[(movement_id, content_hash)] = {
            "movementRef": movement_ref,
            "packagedArtifactState": packaged_artifact_state,
            "compressedJsonBase64": gzip_base64(movement_bytes),
            "compression": MOVEMENT_COMPRESSION,
        }

        print(
            f"attached {match_source}: {exercise_name or exercise_id} -> "
            f"{len(matches)} exercise(s), {selected_path}"
        )

    if set(bindings) != used_bindings and not args.allow_empty:
        raise ValueError(f"Unused source-reference bindings: {sorted(set(bindings) - used_bindings)}")
    if reference_audit:
        workout_plan_package.setdefault("sourceReferenceAttachmentAudit", []).extend(reference_audit)
    workout_plan_package["exerciseMovements"] = list(movement_backups.values())
    workout_plan_package.pop("ExerciseMovements", None)

    if attached_count == 0 and not args.allow_empty:
        raise RuntimeError(
            "No generated movements were attached. Check that the summary has selectedWearSkeletonPath "
            "entries and that exercise ids or names match the workout-plan package."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_output_path = output_path.with_name(f".{output_path.name}.{os.getpid()}.tmp")
    try:
        with temporary_output_path.open("w", encoding="utf-8") as handle:
            json.dump(workout_plan_package, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary_output_path, output_path)
    finally:
        temporary_output_path.unlink(missing_ok=True)

    # The PowerShell caller matches its requested absolute path. A junction
    # may resolve to a different string; verify the file before acknowledging it.
    requested_path = Path(os.path.abspath(args.output_json))
    if not requested_path.samefile(output_path):
        raise RuntimeError("Published movement package does not match the requested destination")
    print(
        f"wrote {requested_path} with {attached_count} exercise movement ref attachment(s), "
        f"{len(movement_backups)} movement backup(s), "
        f"{skipped_unapproved_count} unapproved result(s) skipped, {warning_count} warning(s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
