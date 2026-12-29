# Calendar attendance

Use `get_training_calendar` with a fresh backup and the same profile that owns the plan.

```python
calendar = get_training_calendar(
    plan_id, first_week=1, last_week=3,
    history_backup="workout-backup.json", profile="Athlete",
    as_of="2027-01-20",
)
```

The cutoff defaults to the server's local date when you supply a backup. Passing only `as_of` reads the plan's bound snapshot. Use a cutoff covered by the snapshot so later sessions do not appear missed. Omitting both history and the cutoff preserves the schedule-only calendar.

Each week includes seven `daily_goals` entries. On a day with a run and a lift, a completed run gives 1/2 and the day is partial. A second run cannot satisfy the lift. Each scheduled session also has its own `status`.

| Status | Meaning |
| --- | --- |
| `complete` | All assigned sessions finished normally on their scheduled date. |
| `partial` | Some sessions finished, or an assigned session started but did not finish normally. |
| `due` | Scheduled for the cutoff date and no matching visit yet. |
| `missed` | Date has passed without a matching visit in the selected history. |
| `upcoming` | After the cutoff date. |
| `unknown` | No approved prescription, the workout is missing from this backup, or the result cannot be established. |
| `external` | Only an outside activity is scheduled. |
| `unscheduled` | No dated activities. |

Attendance uses the actual local workout date and the exact workout ID or an unambiguous version of it. Native weekly workouts must match the prescription ordinal for that block week. An external class is listed separately and never contributes to the app session count. Attendance does not establish that the athlete met a pace, load or effort target. This read-only view leaves the plan and the training review unchanged.
