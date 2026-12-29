# Deterministic block generation

Use a structured template to keep session placement and prescribing independent of model output. In the CLI, supply `--block-template-file template.json` with the library and history inputs. For rolling plans call `generate_next_block`, review the requirements, then pass the template object as `block_template` to `resume_generation` with the user's explicit requirements approval. Inspect the returned preview before requesting generation. The MCP service needs to be restarted after a code update to expose the new argument.

An example template for a two-session calendar follows. Replace definition IDs with stable IDs from the selected library. The session names must match the approved calendar exactly.

```json
{
  "name": "Foundation",
  "roles": {
    "easy": {"kind":"run","candidates":[{"definitionId":"run-id","cue":"Speak in full sentences."}]},
    "press": {"kind":"strength","candidates":[{"definitionId":"press-id","cue":"Control the descent."}]}
  },
  "sessions": [
    {"name":"Morning","description":"Easy run","slots":[
      {"kind":"run","role":"easy","durationSeconds":1200,"hrr":[55,65],
       "acceptance":"Maintain conversational effort.","termination":"Slow to a walk if speech breaks up."}
    ]},
    {"name":"Evening","description":"Strength","slots":[
      {"kind":"strength","role":"press","quality":"strength","sets":3,"minimumSets":2}
    ]}
  ]
}
```

- Each role lists eligible alternatives for the same function. The generator filters for restrictions, available equipment, type and capability. Lower `setupTier` values rank first. Among comparable strength candidates it considers loading limits, the optional `previous` map of role to stable definition ID, progression headroom and history. Stable IDs break ties. Never infer that a setup is safe from its load capacity.
- Straight strength slots default to 5–8 reps and 150 seconds for strength, 8–12 and 90 seconds for hypertrophy, or 6–10 and 120 seconds for mixed work. Override with `reps`, `rest` and `transition` in seconds. Sets can only decrease to a supplied minimum. App-native calibration and progression own loads.
- A run or timer slot creates one continuous interval. Give exactly one of `durationSeconds` or `targetDistanceMeters`. Optional run pace uses `targetPaceSecondsPerKilometer`. A separate timed warm-up requires a separate compatible slot. Instructions in notes do not create sets.
- The generator searches up to 128 ranked combinations. The normal audit checks the approved weekly changes, adaptive targets, exercise coverage, time budgets and rotation. An unsuccessful search reports a conflict. It never authorizes a weaker requirement.
- The deterministic boundary is `generate_block` with the same template, approved context, block, library and history evaluated on the same day. Requirement extraction and independent review remain separate model stages. Exported object UUIDs are fresh on each export. Use the reviewed package for calendar linkage.
- Rolling blocks with a concurrent calendar emit `scheduledDates` for every workout. Explicit weekly sequences receive only their own dates. Undated plans retain their weekly targets. See [calendar attendance](calendar_attendance.md) for daily progress and profile selection.
