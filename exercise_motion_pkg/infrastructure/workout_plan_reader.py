"""Read plan and equipment files into canonical exercise entries."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..contracts.exercise_definition import (
    ExerciseEntry, NON_MOTION_EXERCISE_TYPES, REST_COMPONENT_TYPES,
    equipment_qualified_exercise_name, extract_equipment_lookup,
    extract_equipment_qualified_exercise_name, extract_exercise_equipment_id,
    extract_exercise_equipment_name, extract_exercise_id, extract_exercise_name,
    extract_source_exercise_name, normalize_exercise_name, slugify,
)


def load_workout_plan_exercises(
    plan_path: Path,
    *,
    include_disabled: bool = False,
    equipment_path: Path | None = None,
) -> list[ExerciseEntry]:
    payload = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    equipment_payload = (
        json.loads(equipment_path.read_text(encoding="utf-8-sig"))
        if equipment_path is not None
        else None
    )
    return extract_workout_plan_exercises(
        payload,
        include_disabled=include_disabled,
        equipment_payload=equipment_payload,
    )


def extract_workout_plan_exercises(
    payload: Any,
    *,
    include_disabled: bool = False,
    equipment_payload: Any | None = None,
) -> list[ExerciseEntry]:
    from workout_generator_pkg.exercise_variants import resolve_exercise_variants
    payload = resolve_exercise_variants(payload)
    store = payload.get("WorkoutStore", payload) if isinstance(payload, dict) else {}
    definitions_by_id: dict[str, dict[str, Any]] = {}
    for definition in store.get("exerciseDefinitions", []) if isinstance(store, dict) else []:
        if isinstance(definition, dict) and definition.get("id"):
            identifier = str(definition["id"])
            if identifier in definitions_by_id:
                raise ValueError(f"Duplicate exercise definition id: {identifier}")
            definitions_by_id[identifier] = definition
    equipment_by_id = extract_equipment_lookup(payload)
    if equipment_payload is not None:
        equipment_by_id.update(extract_equipment_lookup(equipment_payload, include_root_records=True))
    raw_entries: list[tuple[str | None, str, str, bool, dict[str, Any]]] = []

    def motion_context(node: dict[str, Any]) -> dict[str, Any]:
        existing_context = node.get("motionContext")
        context = dict(existing_context) if isinstance(existing_context, dict) else {}
        equipment_id = extract_exercise_equipment_id(node)
        primary = equipment_by_id.get(equipment_id) if equipment_id else None
        accessory_ids = [
            str(value).strip()
            for value in node.get("requiredAccessoryEquipmentIds") or []
            if str(value).strip()
        ]

        def equipment_summary(record: dict[str, Any] | None) -> dict[str, Any] | None:
            if not isinstance(record, dict):
                return None
            summary = {
                key: record.get(key)
                for key in ("id", "type", "name", "capabilities")
                if record.get(key) is not None
            }
            return summary or None

        derived_context = {
            "exerciseType": node.get("exerciseType"),
            "exerciseCategory": node.get("exerciseCategory"),
            "equipmentId": equipment_id,
            "requiredAccessoryEquipmentIds": accessory_ids,
            "bodyWeightPercentage": node.get("bodyWeightPercentage"),
            "muscleGroups": list(node.get("muscleGroups") or []),
            "secondaryMuscleGroups": list(node.get("secondaryMuscleGroups") or []),
            "primaryEquipment": equipment_summary(primary),
            "requiredAccessories": [
                summary
                for accessory_id in accessory_ids
                if (summary := equipment_summary(equipment_by_id.get(accessory_id))) is not None
            ],
        }
        for equipment_key in ("primaryEquipment", "requiredAccessories"):
            derived_value = derived_context[equipment_key]
            existing_value = context.get(equipment_key)
            if equipment_key == "primaryEquipment":
                if isinstance(derived_value, dict):
                    existing_record = existing_value if isinstance(existing_value, dict) else {}
                    context[equipment_key] = {**existing_record, **derived_value}
            elif isinstance(derived_value, list):
                existing_records = existing_value if isinstance(existing_value, list) else []
                merged_records: list[dict[str, Any]] = []
                used_existing: set[int] = set()
                for derived_record in derived_value:
                    derived_id = str(derived_record.get("id") or "").strip()
                    match_index = next((
                        index for index, existing_record in enumerate(existing_records)
                        if isinstance(existing_record, dict)
                        and index not in used_existing
                        and derived_id
                        and str(existing_record.get("id") or "").strip() == derived_id
                    ), None)
                    existing_record = (
                        existing_records[match_index]
                        if match_index is not None and isinstance(existing_records[match_index], dict)
                        else {}
                    )
                    if match_index is not None:
                        used_existing.add(match_index)
                    merged_records.append({**existing_record, **derived_record})
                merged_records.extend(
                    record for index, record in enumerate(existing_records)
                    if index not in used_existing and isinstance(record, dict)
                )
                context[equipment_key] = merged_records
        for key, value in derived_context.items():
            if key in {"primaryEquipment", "requiredAccessories"}:
                continue
            if value not in (None, [], {}) and key not in context:
                context[key] = value
        return {key: value for key, value in context.items() if value not in (None, [], {})}

    def is_disabled(node: dict[str, Any]) -> bool:
        if include_disabled:
            return False
        if node.get("disabled") is True:
            return True
        if node.get("isDisabled") is True:
            return True
        if node.get("enabled") is False:
            return True
        if node.get("isEnabled") is False:
            return True
        return False

    def is_rest(node: dict[str, Any], *, is_library_definition: bool = False) -> bool:
        component_type = str(
            node.get("type")
            or node.get("componentType")
            or node.get("kind")
            or node.get("exerciseType")
            or ""
        ).strip().lower()
        name = str(node.get("exerciseName") or node.get("name") or "").strip().lower()
        exercise_type = str(node.get("exerciseType") or "").strip().lower()
        return (
            component_type in REST_COMPONENT_TYPES
            or name in REST_COMPONENT_TYPES
            or (not is_library_definition and exercise_type in NON_MOTION_EXERCISE_TYPES)
        )

    def is_group_container(node: dict[str, Any]) -> bool:
        component_type = str(
            node.get("type")
            or node.get("componentType")
            or node.get("kind")
            or ""
        ).strip().lower()
        if component_type in {"superset", "circuit", "group", "round"}:
            return True
        return any(
            isinstance(node.get(key), list)
            for key in ("workoutComponents", "components", "children", "items", "supersetExercises")
        ) and "exerciseName" not in node and "exercise" not in node

    def visit(node: Any, *, is_library_definition: bool = False) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child, is_library_definition=is_library_definition)
            return
        if not isinstance(node, dict):
            return
        if is_disabled(node) or is_rest(node, is_library_definition=is_library_definition):
            return

        if node.get("exerciseDefinitionId") is not None:
            identifier = str(node["exerciseDefinitionId"])
            definition = definitions_by_id.get(identifier)
            if definition is None:
                raise ValueError(f"Exercise references missing definition: {identifier}")
            # An occurrence can change its prescription, not silently redefine the movement.
            for key in ("exerciseType", "equipmentId", "bodyWeightPercentage", "requiredAccessoryEquipmentIds"):
                if key in node and node[key] != definition.get(key):
                    raise ValueError(f"Exercise {identifier} overrides {key}; use a distinct exercise definition")
            for key, value in (node.get("motionContext") or {}).items():
                base_context = definition.get("motionContext") or {}
                if key in base_context and base_context[key] != value:
                    raise ValueError(f"Conflicting motion context for exercise definition: {identifier}")
            node = {**node, **definition, "motionContext": {
                **(definition.get("motionContext") or {}), **(node.get("motionContext") or {}),
            }}
            if is_rest(node):
                return
            is_library_definition = True

        name = None if is_group_container(node) else extract_exercise_name(node)
        if name:
            source_name = extract_source_exercise_name(node) or name
            equipment_qualified_name = (
                extract_equipment_qualified_exercise_name(node)
                or equipment_qualified_exercise_name(
                    name,
                    extract_exercise_equipment_name(node, equipment_by_id),
                )
            )
            raw_entries.append(
                (
                    extract_exercise_id(node),
                    source_name,
                    equipment_qualified_name,
                    is_library_definition,
                    motion_context(node),
                )
            )

        for key in (
            "workoutComponents",
            "components",
            "children",
            "items",
            "supersetExercises",
            "exercises",
            "exerciseComponents",
        ):
            if key in node:
                visit(node[key])

    if isinstance(payload, dict) and isinstance(payload.get("WorkoutStore"), dict):
        visit(payload["WorkoutStore"].get("workouts", []))
    elif isinstance(payload, dict) and isinstance(payload.get("workouts"), list):
        visit(payload["workouts"])
    elif isinstance(payload, dict) and isinstance(payload.get("exercises"), list):
        visit(payload["exercises"])
    elif isinstance(payload, dict) and isinstance(payload.get("exerciseDefinitions"), list):
        visit(payload["exerciseDefinitions"], is_library_definition=True)
    else:
        visit(payload)

    entries: list[ExerciseEntry] = []
    seen: set[str] = set()
    definition_contexts: dict[str, tuple[str, dict[str, Any]]] = {}
    for source_id, source_name, equipment_qualified_name, is_library_definition, context in raw_entries:
        name = equipment_qualified_name
        normalized = normalize_exercise_name(name)
        dedupe_key = (
            f"id:{str(source_id).strip().lower()}"
            if is_library_definition and source_id
            else f"name:{normalized}"
        )
        if is_library_definition and source_id:
            identity = (name, context)
            if source_id in definition_contexts and definition_contexts[source_id] != identity:
                raise ValueError(f"Conflicting motion context for exercise definition: {source_id}")
            definition_contexts[source_id] = identity
        if not normalized or dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        entries.append(
            ExerciseEntry(
                exercise_id=source_id or f"EXERCISE_{len(entries)}",
                name=name.strip(),
                slug=slugify(name),
                source_name=source_name.strip(),
                equipment_qualified_name=equipment_qualified_name.strip(),
                name_rewrite_reason=None,
                motion_context=context,
            )
        )
    return entries
