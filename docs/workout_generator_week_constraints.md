# Session budgets and weekly training rotation

Use `maximum_session_seconds` and `training_rotation` on a rolling plan or a phase. For example, the following plan repeats three sessions each week and changes the prescription for one movement across those sessions. Replace the illustrative definition ID with one from the selected exercise library.

```json
{
  "goals": ["Strength", "Hypertrophy"],
  "start_date": "2030-01-07",
  "weeks": 4,
  "sessions_per_week": 3,
  "constraints": "Three full-body sessions named A, B and C.",
  "maximum_session_seconds": 3600,
  "training_rotation": [
    {
      "session": "A", "movement": "horizontal push", "quality": "strength",
      "exerciseReferences": ["press-definition-id"],
      "minimumSets": 3, "maximumSets": 3, "minimumReps": 4, "maximumReps": 6
    },
    {
      "session": "B", "movement": "horizontal push", "quality": "hypertrophy",
      "exerciseReferences": ["press-definition-id"],
      "minimumSets": 2, "maximumSets": 3, "minimumReps": 8, "maximumReps": 12
    },
    {
      "session": "C", "movement": "horizontal push", "quality": "muscular endurance",
      "exerciseReferences": ["press-definition-id"],
      "minimumSets": 2, "maximumSets": 2, "minimumReps": 15, "maximumReps": 20
    }
  ]
}
```

A phase inherits both fields. It may tighten the ceiling and replace the rotation. An empty rotation clears inherited exposures for that phase. A single-week request uses `auditTargets.maximumSessionSeconds` and `auditTargets.trainingRotation` with the same rows. Only a single-week request can use library positions such as `LIBRARY_0`.

Each row identifies exactly one named workout. Approved alternatives contribute to the same set count. Each selected working set must satisfy one range per row. Use minimum and/or maximum bounds for `Reps`, `Seconds`, `DistanceMeters` or `Calories`, such as `minimumDistanceMeters` and `maximumDistanceMeters`. A movement reference can contribute to one row per session. Warm-ups and calibration are excluded from the dose. Quality labels describe intent. They do not determine loads, prove physiological adaptation or imply unrequested rep ranges.

The ceiling applies to each generated session. The preview and exported audit include estimated elapsed time. The audit breaks down work, warm-up, calibration, recovery, setup, transitions and timed blocks. Estimates use the upper rep count, prescribed tempo when supplied, otherwise three seconds per rep plus handling time. Generated warm-up ramps default to two minutes and equipment switches to 20 seconds. Allow a buffer for real-world delays. Work without a bounded duration, such as a distance-only effort without a time cap, cannot pass a hard ceiling. External activities are outside this check.

Infeasible targets require a revised prescription or explicit approval of changed requirements. The generator does not automatically reduce approved minimums or rest periods.

## Concurrent training calendar

Set `concurrent_schedule` on a rolling plan or phase to assign one weekday per named session. A phase schedule replaces the plan schedule. Give the scheduler the demands and intensity of each session. The following example keeps three generated workouts off a Sunday practice day.

```json
{
  "goals": ["Strength", "Endurance"],
  "start_date": "2030-01-07",
  "weeks": 12,
  "sessions_per_week": 3,
  "maximum_session_seconds": 3600,
  "external_sessions": [
    {"activity": "Practice", "weekday": 7, "intensity": "hard", "demands": ["quads"]}
  ],
  "concurrent_schedule": {
    "sessions": [
      {"session": "Full body A", "intensity": "hard", "demands": ["quads", "chest"]},
      {"session": "Intervals", "intensity": "hard", "demands": ["quads"]},
      {"session": "Full body B", "intensity": "moderate", "weekdays": [1, 3, 5]}
    ],
    "minimumRecoveryDays": 1,
    "avoidExternalDays": true
  }
}
```

Calendar inputs and `schedulePreview.isoWeekdays` use Monday 1 through Sunday 7. The existing draft field `trainingDays` uses Monday 0 through Sunday 6. Omit draft weekdays for automatic placement. Supplied days stay fixed. For standalone generation, put the calendar in `concurrentSchedule` and outside activities in its `externalSessions` list.

To schedule two workouts on Wednesday, set `allowSameDay: true` in the concurrent schedule and give both named sessions `weekdays: [3]`. List them in training order, for example `AM Run` and `PM Strength`. The app shows those names, without setting alarms. Count both in weekly frequency and list Wednesday once in approved training days. Each session has its own time budget and attendance credit. Positive minimum rest days prohibit sharing. Hard-effort recovery rules still apply.

The scheduler tries distinct weekdays for all other sessions, favors spacing overlapping hard efforts and avoids conflicts with external activities where possible. Empty demands mean general demand. Use consistent demand keys across sessions. The ranking is a planning heuristic based on declared intent. It does not measure fatigue or infer intensity from the exercises.

- `minimumRecoveryDays` requires full intervening days between overlapping hard efforts involving a generated session, including across Sunday and Monday. Zero prevents same-day overlap. Omit it for a preference.
- `avoidExternalDays` reserves all external activity days. Variable weekdays produce warnings or block approval if a hard rule cannot be verified.
- Existing approved weekdays and minimum rest days between generated sessions still apply. Incompatible requirements block approval.

Each exported workout description shows its scheduled day. The completed plan exposes the verified calendar in `prescription.approvedSchedule`. This is a repeating weekly guide. The app advances prescriptions by completion, and the calendar does not create reminders. External activities do not count toward generated workout volume or time.

## Weekly progression inside a block

Use `weekly_progression` on a rolling phase or `weeklyProgression` on standalone generator requirements. Supply a label for each week in chronological order. Each block begins with the approved base week. Later changes apply independently to the base, so omitting a previously changed exercise restores its base prescription.

This four-week phase uses the same horizontal push in session A throughout. The approved base in this example is three sets of 4–6 reps. Allow two to four sets in the rotation and in the applicable volume and execution rules.

```json
{
  "weeks": 4,
  "focus": "Develop strength with a lighter fourth week",
  "training_rotation": [
    {
      "session": "A", "movement": "horizontal push", "quality": "strength",
      "exerciseReferences": ["press-definition-id"],
      "minimumSets": 2, "maximumSets": 4, "minimumReps": 4, "maximumReps": 6
    }
  ],
  "weekly_progression": [
    {"label": "Base"},
    {"label": "Build", "changes": [
      {"session": "A", "exerciseReference": "press-definition-id", "numWorkSets": 4}
    ]},
    {"label": "Consolidate", "changes": [
      {"session": "A", "exerciseReference": "press-definition-id", "numWorkSets": 4, "minReps": 5, "maxReps": 6}
    ]},
    {"label": "Reduce volume", "changes": [
      {"session": "A", "exerciseReference": "press-definition-id", "numWorkSets": 2}
    ]}
  ]
}
```

For bounded timers, set `durationSeconds` per working set. Changes target one exact session and one exercise definition. Enter matching counts for every member when changing superset rounds. The generator rejects ambiguous targets, changes to exact set prescriptions, switches between fixed reps and a progression range, and changes that would override native progression. Strength rest, effort and load settings stay with the base prescription.

Every week must pass the approved requirements independently, including time, rotation, volume, equipment, coverage and execution rules. The approval preview shows the changes, set counts and estimated session times when a budget is present. If a later week conflicts, revise the base or the approved weekly prescription. The generator does not silently trim that week.

### Endurance and intervals

A phase can suggest `weekly_distance_meters` and `weekly_target_calories` alongside `weekly_timed_seconds`. These are planning preferences. Use rotation bounds for mandatory per-interval targets. Reviews show the prescribed interval count, seconds, meters and calorie goals separately. Calorie goals describe the machine target, not measured energy expenditure.

For example, start with three 90-second intervals in session B, each targeting 300 meters, with 60 seconds between intervals. The second week below changes the distance and recovery. The third week returns to the base.

```json
[
  {"label": "Base"},
  {"label": "Build", "changes": [
    {"session": "B", "exerciseReference": "row-definition-id",
     "targetDistanceMeters": 325, "restBetweenSetsSeconds": 45}
  ]},
  {"label": "Reset"}
]
```

Use `targetCalories` instead of distance for a calorie goal on a timer. A run uses either `durationSeconds` or `targetDistanceMeters`. An override can change a target already present in the base. It cannot change units, infer a pace, replace indexed timers or override automatic duration progression. Recovery changes require at least two straight intervals. Superset recovery stays with the group schedule.

For a paced run, add `targetPaceSecondsPerKilometer` to the exercise. For example, `{"targetDistanceMeters": 1000, "targetPaceSecondsPerKilometer": 330}` means 1 km at 5:30/km. A bounded alternative is `{"durationSeconds": 600, "targetPaceSecondsPerKilometer": 330}`. Use one stop target per run. Pace is optional guidance for every work set of that exercise. Split different paces into separate exercises. Leave conversational runs unpaced. Explicit weekly changes can replace an existing pace in seconds per kilometer.

A distance or calorie goal alone does not establish a finish time. A prescribed pace does not guarantee completion by a deadline. With a hard session budget, prescribe bounded work such as timed intervals with a distance target or time-based runs. Each week's estimate includes the prescribed recovery.

### Using exported weeks

1. Import the completed generation’s `filepath` once. It contains the entire block. The adjacent `.weeks.json` and `.audit.json` files support verification and reuse. Keep them alongside the package.
2. Check `weekly_labels` for the order. Call `get_generated_workout` without a week for the importable package. Pass `week=2` to inspect the second prescription. Older exports with `weekly_files` still use one file per week.
3. Each named session has its own sequence. A normal completion advances its suggestion independently of the calendar and other sessions. Give repeated sessions distinct names and set each frequency to one.
4. Review the block with a fresh backup or manual feedback. The review matches sessions across all exported weeks, reports doses separately and uses the base week for comparison to the block target.

On updated phone and watch builds, eligible strength exercises use compatible completed history across the block. The app chooses loads and can progress reps within the approved range. Explicit rep targets, set counts, rests and timers stay with the selected week. The generator does not predict future loads. Older builds may disable progression on recurring workouts.

A recovery or maintenance recommendation can pause scheduled increases before a block starts. If an early review would leave the next block starting on an override, supply an amended calendar with an unchanged base through `next_spec` before committing the review.

## Adaptive weekly prescriptions

Add `adaptive_progression` to a rolling plan or phase. Use the exact session name and a stable exercise definition ID. For example, this rule starts Day A at five work sets and permits a change of one set per review.

```json
{
  "adaptive_progression": [
    {
      "session": "Day A",
      "exerciseReference": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
      "metric": "numWorkSets",
      "initial": 5,
      "minimum": 4,
      "maximum": 6,
      "step": 1
    }
  ]
}
```

Choose one metric per session and exercise. Supported metrics are `numWorkSets`, `durationSeconds`, `targetDistanceMeters` and `targetCalories`. Use whole numbers for sets and seconds. Phase rules replace plan rules. Set `adaptive_progression` to `[]` in a phase to disable inherited rules or supply a fixed `weekly_progression` there.

1. Generate and train the initial block. The app manages loads and native rep progression.
2. Call `review_training_progress` with a review date, fatigue feedback and a fresh backup. Check weekly attendance and movement outcomes in `block.review.evidence`. Repeat visits to one workout cannot replace another missed session. Performance comparisons separate named sessions even when they share an exercise. Missing or ambiguous measurements stay unknown.
3. Inspect `next_block.adaptation` for the previous value, proposed value, effective week and reason. Accept the reviewed proposal with `adapt_training_plan` and its review ID before generating the next block. The review leaves the active workouts unchanged.

The generator uses the latest verified dose. An increase requires a development block and review, at least 80% credited attendance, normal reported fatigue, no elevated outside demand, verified movement completion and evidence of improvement. Comparable gains at the same load can establish improvement without a performance rating. Reported improvement cannot override missed targets or a declining movement trend. A manual review without a backup needs a session count and explicit improvement for an increase. It can only confirm the final week's dose after full attendance through the block end.

In the example, a qualifying two-week block prescribes five sets then six. A one-week block applies the change immediately. High fatigue or a recovery or taper block can reduce five sets to four from week one. Consecutive recovery blocks avoid stacking cuts. These are conservative planning defaults. Every proposed week still has to satisfy the approved time budget, rotation and other constraints before export.

## Six-month calendar

This example uses three weekly sessions capped at an estimated hour, a scheduled recovery every fourth week and a two-week taper. Those values illustrate configuration choices. Omit the cadence to use feedback-driven recovery alone. An event defaults to one taper week.

```json
{
  "spec": {
    "goals": ["General strength", "Aerobic endurance"],
    "start_date": "2030-01-07",
    "weeks": 26,
    "block_weeks": 4,
    "sessions_per_week": 3,
    "maximum_session_seconds": 3600,
    "recovery_every_weeks": 4,
    "event_date": "2030-07-07",
    "taper_weeks": 2,
    "concurrent_schedule": {
      "sessions": [
        {"session": "Full body A", "intensity": "hard", "weekdays": [1]},
        {"session": "Full body B", "intensity": "moderate", "weekdays": [3]},
        {"session": "Full body C", "intensity": "moderate", "weekdays": [5]}
      ]
    }
  }
}
```

1. Call `create_training_plan` and inspect `get_training_calendar(plan_id)`. A calendar week starts on the plan's start weekday. The example schedules recovery in weeks 4, 8, 12, 16, 20 and 24, then tapers in weeks 25–26. Consecutive reduced phases do not compound cuts. Set custom phases to place recovery differently.
2. Check dated sessions and warnings. The calendar marks workouts on or after the event for review and leaves them in place. It shows approved dates when available and labels projected dates separately. Unscheduled sessions and variable outside activities have no invented dates. A split week shows the status of each date segment.
3. Review completed training. With adaptive rules, the generator can restore a verified pre-recovery target from week one, within one approved step, when recovery work and feedback support it. It cannot combine restoration with a further increase in the same review. With scheduled recovery, if a restored target still has room to grow and at least two full development weeks remain, the generator proposes a one-week return block. Review that week before deciding whether to increase again.
4. Check `block.review.evidence.time_budget` for measured sessions, longest duration and overrun counts. Any credited duration above the next block's ceiling holds adaptive increases and restorations for that session. Unknown durations do not count as overruns. Every generated week still has to pass the estimated time check.
5. Call `get_training_calendar` with the pending `review_id` to compare proposed dates against the saved plan. Calendar dates describe prescriptions and never establish attendance.
