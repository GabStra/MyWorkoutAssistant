"""Locate and fingerprint a review target in a resolved workout plan."""
from dataclasses import asdict
import json

from workout_generator_pkg.exercise_variants import resolve_exercise_variants

from ..contracts.definition_digest import _digest
from ..contracts.exercise_definition import extract_exercise_id, extract_exercise_name


def _exercise_nodes(node, target):
    if isinstance(node, list):
        for child in node:
            yield from _exercise_nodes(child, target)
    elif isinstance(node, dict):
        if (node.get("exerciseDefinitionId") == target.exercise_id
                or (extract_exercise_id(node) == target.exercise_id
                    and extract_exercise_name(node) in {target.name, target.source_name, target.equipment_qualified_name})):
            yield node
            return
        for key in ("WorkoutStore", "workouts", "exerciseDefinitions", "workoutComponents", "components",
                    "children", "items", "supersetExercises", "exercises", "exerciseComponents"):
            if key in node:
                yield from _exercise_nodes(node[key], target)


def _target_fingerprint(plan_path, target):
    plan = resolve_exercise_variants(json.loads(plan_path.read_text(encoding="utf-8-sig")))
    nodes = list(_exercise_nodes(plan, target))
    if not nodes:
        raise ValueError("No writable exercise with this explicit id was found in the plan")
    # Description approval follows movement identity, not weekly doses or placement.
    return _digest(asdict(target))
