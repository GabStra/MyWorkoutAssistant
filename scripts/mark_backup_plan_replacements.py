"""Mark explicit old:new plan ID pairs in a reconciled full backup for safe restore."""
import argparse
import json
from pathlib import Path
from uuid import UUID


def mark_replacements(original, reconciled, pairs):
    before, after = original["sharedStore"], reconciled["sharedStore"]
    old_plans = {plan["id"]: plan for plan in before["workoutPlans"]}
    new_plans = {plan["id"]: plan for plan in after["workoutPlans"]}
    changes = list(reconciled.get("planReplacements") or [])
    for old_id, new_id in pairs:
        if old_id in new_plans or new_id not in new_plans or old_id not in old_plans:
            raise ValueError("Expected an omitted old plan and an existing replacement")
        if any(change["previousPlan"]["id"] == old_id for change in changes):
            raise ValueError("Duplicate replacement for the same plan")
        plan = old_plans[old_id]
        rows = [w for w in before["workouts"] if w.get("workoutPlanId") == old_id]
        ids = {w["id"] for w in rows}
        if not rows or ids != set(plan["workoutIds"]):
            raise ValueError("Inconsistent source membership")
        if any(w["id"] in ids or w.get("workoutPlanId") == old_id for w in after["workouts"]):
            raise ValueError("Source workouts are still present")
        if not any(w.get("workoutPlanId") == new_id and w["id"] in new_plans[new_id]["workoutIds"]
                   for w in after["workouts"]):
            raise ValueError("Replacement is empty")
        protected = ids | {w["globalId"] for w in rows}
        for envelope in (original, reconciled):
            for profile in envelope["profiles"]:
                for table in ("WorkoutHistories", "WorkoutRecords", "WorkoutSchedules"):
                    for row in profile["backup"][table]:
                        if row.get("workoutId") in protected or row.get("globalId") in protected:
                            raise ValueError(f"Source plan is referenced in {table}")
        changes.append(dict(previousPlan=plan, previousWorkouts=rows, replacementPlanId=new_id))
    return dict(reconciled, planReplacements=changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("reconciled", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replace", action="append", required=True, nargs=2, metavar=("OLD_ID", "NEW_ID"))
    args = parser.parse_args()
    pairs = [(str(UUID(old)), str(UUID(new))) for old, new in args.replace]
    result = mark_replacements(json.loads(args.original.read_bytes()),
                               json.loads(args.reconciled.read_bytes()), pairs)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


if __name__ == "__main__":
    main()
