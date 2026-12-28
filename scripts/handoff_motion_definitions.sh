#!/usr/bin/env bash
# Read-only handoff: movement definitions written by the exercise generator. Starts no model, test or render.
# Usage: bash scripts/handoff_motion_definitions.sh [plan.json]
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
export GIT_OPTIONAL_LOCKS=0
plan=${1:-workouts/mcp/4ff61e41-4aca-4ef3-b592-ac3bdf570044/workouts/workout_plan_2026-12-15_084958.json}
cat docs/motion_v2/handoff_definitions_prompt.md
printf '\n## Checkout\n'
git log -1 --format='HEAD %h %s'
printf 'Uncommitted generator files (keep them):\n'
git status --short -- exercise_library_generator_pkg workout_generator_pkg
py=.venv-linux/bin/python
[[ -x "$py" ]] || { echo "Missing $py" >&2; exit 1; }
PYTHONPATH=. "$py" -B - "$plan" <<'PYTHON'
import json
import sys
from exercise_motion_v2.discovery.definition import draft_schema, list_exercises

rows = list_exercises(json.load(open(sys.argv[1])))
print(f"\n## Text cues already present in {sys.argv[1]}")
for row in rows:
    print(f"- {row['name']}: {', '.join(sorted(row.get('planCues') or {})) or 'none'}")
# Fields added per implement; print one schema for each distinct shape.
shapes = {}
for row in rows:
    schema = draft_schema(row)
    shapes.setdefault(tuple(schema["required"]), (row["name"], schema))
for name, schema in shapes.values():
    print(f"\n## Schema of movementDefinition, as for {name}")
    print(json.dumps(schema))
PYTHON
