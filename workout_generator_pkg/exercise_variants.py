"""Materialize technique-specific definitions before review, search or export."""
import copy
import json
import uuid

from .exercise_contracts import is_alternating
from .exercise_naming import name_key, movement_variant


def build_exercise_definition_id(definition):
    """Return the deterministic schema-v2 ID for definition-owned content."""
    content = {
        key: copy.deepcopy(value)
        for key, value in definition.items()
        if key != "id"
    }
    stable_content = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"mwa-exercise-definition-v2:{stable_content}")
    )


def resolve_exercise_variants(package, *, in_place=False):
    """Split explicit movement variants, not cosmetic labels or coaching cues."""
    store = package.get("WorkoutStore", package) if isinstance(package, dict) else None
    if not isinstance(store, dict) or not store.get("exerciseDefinitions") or not store.get("workouts"):
        return package
    result = package if in_place else copy.deepcopy(package)
    store = result.get("WorkoutStore", result)
    library = store["exerciseDefinitions"]
    by_id = {d["id"]: d for d in library if isinstance(d, dict) and d.get("id")}
    if len(by_id) != sum(bool(isinstance(d, dict) and d.get("id")) for d in library):
        raise ValueError("Duplicate exercise definition id")
    replaced, used = set(), set()

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
            return
        if not isinstance(node, dict):
            return
        identifier = node.get("exerciseDefinitionId")
        base = by_id.get(identifier)
        override = node.get("nameOverride")
        if base and isinstance(override, str) and override.strip() and base.get("name"):
            variant = movement_variant(base["name"], override)
            if variant:
                fields = ("exerciseType", "equipmentId", "requiredAccessoryEquipmentIds", "bodyWeightPercentage")
                if any(k in node and node[k] != base.get(k) for k in fields):
                    raise ValueError(f"Exercise {identifier} overrides its equipment or type")
                matches = [d for d in library if name_key(d.get("name") or "") == name_key(variant)
                           and all(d.get(k) == base.get(k) for k in fields)]
                if len(matches) > 1:
                    raise ValueError(f"Ambiguous exercise variant: {variant}")
                if matches:
                    target = matches[0]
                else:
                    target = copy.deepcopy(base)
                    target["name"] = variant
                    for key in ("movementRef", "motionContext", "exerciseName", "reviewedExecution"):
                        target.pop(key, None)
                    target["id"] = build_exercise_definition_id(target)
                    if target["id"] in by_id:
                        raise ValueError(f"Conflicting variant id: {variant}")
                    library.append(target)
                    by_id[target["id"]] = target
                replaced.add(identifier)
                node["exerciseDefinitionId"] = target["id"]
                node["name"] = target["name"]
                for key in ("movementRef", "motionContext", "exerciseName", "reviewedExecution"):
                    node.pop(key, None)
                    if key in target:
                        node[key] = copy.deepcopy(target[key])
        resolved = by_id.get(node.get("exerciseDefinitionId"))
        if resolved and override == resolved.get("name") == node.get("name"):
            node.pop("nameOverride", None)
        if (resolved and resolved.get("exerciseType") in ("WEIGHT", "BODY_WEIGHT")
                and node.get("intraSetRestInSeconds") == 0
                and node.get("repCountingMode") in (None, "PER_SIDE")
                and is_alternating({}, resolved)):
            # Legacy packages encoded per-side reps as two separate bouts.
            # An alternating sequence counts per side without a side switch.
            node["intraSetRestInSeconds"] = None
            node["repCountingMode"] = "PER_SIDE"
        used.add(node.get("exerciseDefinitionId"))
        for key in ("workoutComponents", "components", "children", "items", "supersetExercises",
                    "exercises", "exerciseComponents"):
            visit(node.get(key))

    visit(store["workouts"])
    if replaced:
        store["exerciseDefinitions"] = [d for d in library if d.get("id") not in replaced - used]
    return result
