"""The workspace progress files callers of the workout-plan launcher read (``workout_movement_jobs.status``).

Same names and the same fields callers use as the legacy runner writes, for the v2 and the combined result.
"""
from __future__ import annotations

import json
from pathlib import Path

from .emit import slugify

NAMES = ("workout_motion_generation_checkpoint.json", "workout_motion_generation_summary.json")
STATUSES = {"completed": "completed", "failed": "failed", "timeout": "failed", "blocked": "blocked",
            "unsupported": "blocked", "needs_input": "blocked"}  # anything else is still pending


def entries(definitions: list[dict], rows: dict, out_dir: Path) -> list[dict]:
    """One report row per selected exercise that has an outcome."""
    found = []
    for definition in definitions:
        row = rows.get(definition["id"], {})
        status = STATUSES.get(row.get("status"))
        if not status:
            continue
        log = out_dir / slugify(definition["name"]) / "generate.log"
        found.append({"exerciseId": definition["id"], "exerciseName": definition["name"], "status": status,
                      "stage": "v2 generation", "error": row.get("reason") or None, "exitCode": None,
                      "logPath": str(log) if log.is_file() else None,
                      "reusedExistingSelected": bool(row.get("reused")), "selectionManifestPath": None,
                      "timings": row.get("timings", {})})
    return found


def write(directory: Path, run_id: str, outcome: str, rows: list[dict], total: int | None = None) -> None:
    successful = sum(row["status"] == "completed" for row in rows)
    document = {"schemaVersion": 2, "runId": run_id, "outcome": outcome, "engine": "exercise_motion_v2",
                "totalExerciseCount": len(rows) if total is None else total, "terminalExerciseCount": len(rows),
                "successfulExerciseCount": successful, "unsuccessfulExerciseCount": len(rows) - successful,
                "exercises": rows}
    directory.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        temporary = directory / f"{name}.v2.tmp"
        temporary.write_text(json.dumps(document, indent=2), encoding="utf-8")
        temporary.replace(directory / name)


def combine(directory: Path, run_id: str, definitions: list[dict], rows: dict, out_dir: Path, done: set[str],
            legacy_exit: int) -> None:
    """After the fallback: v2 rows for what v2 delivered, legacy's own rows for the exercises it was given."""
    path = directory / NAMES[1]
    legacy = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if legacy.get("runId") != run_id or legacy.get("engine"):
        legacy = {}
    of_legacy = {row.get("exerciseId"): row for row in legacy.get("exercises", []) if row}
    own = {row["exerciseId"]: row for row in entries(definitions, rows, out_dir)}
    combined = [own[d["id"]] if d["id"] in done else of_legacy.get(d["id"]) or own.get(d["id"]) for d in definitions]
    outcome = "stopped" if legacy_exit == 130 else legacy.get("outcome") or "completed"
    write(directory, run_id, outcome, [row for row in combined if row], len(definitions))
