# Retained movement replay

Run from the repository with its motion environment and repository `PYTHONPATH`:

```powershell
$env:PYTHONPATH = (Get-Location).Path
$env:PYTHONIOENCODING = 'utf-8'
.venv-motion/Scripts/python.exe scripts/replay_movement_case.py `
  --capture .scratch/v1535-repro/fit-result/rejected-fit-1.json `
  --output-dir .scratch/my-new-immutable-replay
```

This uses the existing production immutable validator and generation authority.
It accepts `report` or `fitReport` beside `candidatePayload`. The exact
`solverInput` is read from the capture; if absent, supply `--solver-input`.
Do not substitute a similar source pose for a missing exact solver input.
Accepted captures may carry `candidatePayload.controlledMotionFit`.

The new output directory contains `result.json`: input/code hashes, pose and
context identity, elapsed time, the full production report, and each named
coupled check (`null` means unavailable, including on exceptions/early exits).
Exit 0 means all applicable immutable checks passed; exit 2 means rejected or
incomplete. This is not visual acceptance or permission to publish.

An existing output directory is refused. Inputs and historical baselines are
never rewritten. Compare vectors only with matching source/configuration,
candidate clock, authority and code identities. A changed source clip is not a
matched code regression. No optimizer, reconstruction or source review is run.
For a new fit, use the existing `replay_controlled_motion_fit.py` capture option;
this command does not authorize or launch fits.

For the captured full-sole camera-yaw decision, use the same command with
`--yaw-state <state.json>` instead of `--capture`. The state contains
`stage: "native_fullsole_camera_yaw"`, the exact `args` and `kwargs` from that
production call, and optionally its original `result`. Arrays are JSON lists.
This replays only that stage; it never prepares source evidence or optimizes the
movement. Exit 0 means the stage replay executed, **not movement acceptance**:
`passed` remains false and all coupled checks remain explicitly unavailable.
Do not construct this state from a different pose or silently substitute inputs.
