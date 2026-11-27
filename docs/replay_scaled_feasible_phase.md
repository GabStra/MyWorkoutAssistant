# Receipt-driven scaled Phase-I entry point

`scripts/replay_scaled_feasible_phase.py` is the single reusable entry point for
the persisted scaled Phase-I feasibility program. A producer receipt and a new
output directory are the only per-run identity inputs; no historical hashes or
frame numbers are pasted into the tool.

## Modes (explicit; no optimizer by default)

```powershell
# 1. Real SciPy API boundary only: PreparedConstraint/CanonicalConstraint,
#    weighted Hessian callback, trust-constr callback(x, state) arity.
.venv-motion/Scripts/python.exe scripts/replay_scaled_feasible_phase.py `
  --mode preflight `
  --producer-receipt .scratch/v1582-scaled-feasible-phase/run-report.json `
  --fix-receipt .scratch/workflow-execution-fix/event-restoration/source-fix-receipt-event-restoration.json `
  --output-dir .scratch/workflow-execution-fix/<new-preflight-dir>

# 2. Independent nonzero certificate over all 118 rows. Uses the deterministic
#    stored-matrix witness (z,t,h) unless an explicit --z/--t/--h is supplied.
.venv-motion/Scripts/python.exe scripts/replay_scaled_feasible_phase.py `
  --mode certificate-only `
  --producer-receipt .scratch/v1582-scaled-feasible-phase/run-report.json `
  --fix-receipt .scratch/workflow-execution-fix/event-restoration/source-fix-receipt-event-restoration.json `
  --output-dir .scratch/workflow-execution-fix/<new-certificate-dir>

# 3. One counted Phase-I solve; an explicit deadline is mandatory.
.venv-motion/Scripts/python.exe scripts/replay_scaled_feasible_phase.py `
  --mode run --phase phase1-continuation --deadline-seconds 60 `
  --producer-receipt .scratch/v1582-scaled-feasible-phase/run-report.json `
  --fix-receipt .scratch/workflow-execution-fix/event-restoration/source-fix-receipt-event-restoration.json `
  --output-dir .scratch/workflow-execution-fix/<new-run-dir>

# 4. Physically evaluate an EXISTING saved solver step with zero optimizer calls.
.venv-motion/Scripts/python.exe scripts/replay_scaled_feasible_phase.py `
  --mode evaluate-saved `
  --producer-receipt .scratch/v1582-scaled-feasible-phase/run-report.json `
  --fix-receipt .scratch/workflow-execution-fix/event-restoration/source-fix-receipt-event-restoration.json `
  --saved-step .scratch/workflow-execution-fix/seeded-phase-run-01/phase1-step.json `
  --output-dir .scratch/workflow-execution-fix/evaluate-saved-point/<new-dir>

# 5. No-optimizer certificate of the explicit event-restoration start.
.venv-motion/Scripts/python.exe scripts/replay_scaled_feasible_phase.py `
  --mode event-restoration-certificate `
  --producer-receipt .scratch/v1582-scaled-feasible-phase/run-report.json `
  --fix-receipt .scratch/workflow-execution-fix/event-restoration/source-fix-receipt-event-restoration.json `
  --saved-step .scratch/workflow-execution-fix/seeded-phase-run-01/phase1-step.json `
  --output-dir .scratch/workflow-execution-fix/event-restoration/<new-cert-dir>

# 6. ONE counted event-restoration solve (explicit deadline is mandatory).
.venv-motion/Scripts/python.exe scripts/replay_scaled_feasible_phase.py `
  --mode run --phase event-restoration --deadline-seconds <budget> `
  --producer-receipt .scratch/v1582-scaled-feasible-phase/run-report.json `
  --fix-receipt .scratch/workflow-execution-fix/event-restoration/source-fix-receipt-event-restoration.json `
  --saved-step .scratch/workflow-execution-fix/seeded-phase-run-01/phase1-step.json `
  --output-dir .scratch/workflow-execution-fix/event-restoration/<new-run-dir>
```

## Event-restoration phase (x = (y, t))

The restored phase keeps the original v1567 model origin (`q = q0 + B z`,
`z = 0.03 y`) and the original source receipt/vectors/clocks. It does not
relabel run-03 as q0. The recovered run-03 point is only the continuation
start `z*` (saved `seeded-phase-run-01/phase1-step.json`) and the actual
comparison baseline.

* Variables: 103, `y[0..101]` and `t` at index 102. `h` is **not** a decision
  variable; the recovered elastic allowance is fixed.
* Objective: minimize `t` alone. `t_start` is the maximum finite branch ratio
  at `z*`, not the old q0 `t0`; an explicit `1e-3` lift changes `t` only and is
  never progress. Retention compares the model branch maximum at the iterate,
  never the lift or a heading-only metric.
* Every severe identity keeps both finite unsquared branch epigraphs and both
  no-growth ceilings. The ceiling is `min(old cap, physical_rhs + floor *
  modelVhat(z*))`; all 18 rows tighten on the current data, so the recovered
  start is a boundary row set (12 boundary rows, 106 keep-feasible rows), not a
  strict-interior point.
* Non-severe neighbours never use a zero tangent: a closed gate keeps the
  detector candidate-norm guard; an open non-event requires both zero-violation
  branch caps. Integer `metricSampleIndex`/clock identities are preserved.
* Right and left model headings are bounded by their model values at `z*`;
  the final strict 15 degree gate is unchanged and separate.
* The linear cost row is `Jtr·(z - z*) <= 0`. Actual full cost, actual event
  no-growth and no-new identities are a separate production-admission domain;
  they are never installed as stored-affine caps.

`event-restoration-certificate` reconstructs every row from the stored arrays,
runs the real SciPy constraint/weighted-Hessian/callback boundary through a
probe that raises before `minimize`, and enters no optimizer. `--mode run
--phase event-restoration` is the single future counted solve; it requires the
saved start and an explicit deadline, performs no capture/model rebuild, and
writes `event-restoration-step.json` with the anchor z and fixed h.

When actual events are cleared but the right heading still fails, heading
closure must preserve the last admitted event/heading/cost ceilings and the
cleared-event feasibility; it must not reset to old q0 caps or require a strict
event improvement after clearance. That terminal phase is not implemented in
this CLI and is not authorized automatically.

`evaluate-saved` decodes the saved `coefficients` (z) through the shared
phase-aware decoder (`h` for Phase I, `t` for event restoration; equal dimension
does not make them interchangeable), cross-checks `z == radius *
scaledCoefficients[:102]`, re-certifies all 118 program/independent/original
rows, performs one no-solve capture to recover the exact production rig and q0,
applies `q = q0 + B z` through the production pose/serialization owners,
persists the actual candidate with provenance, and runs the unchanged immutable
25 owner against the original generation report. For a restoration step the
actual comparison baseline is the recovered anchor `q0 + B z*`, not the
original q0. It never calls an optimizer, rebuilds the model/Jacobian, or uses
the candidate as its own reference. A restoration step is retained only when
the actual event maximum strictly decreases beyond the existing comparison
tolerance, every original identity is non-growing with no new identity, both
actual headings do not regress, actual cost does not increase, and all prior
immutable passes remain. Height-closed or right-heading-non-worse alone is not
progress. The final strict 15 degree gate and 25/25 admission are unchanged.

`--phase phase1-continuation` evaluates `15 + h`, requires `h < h0` and left
non-growth, and never applies the final 15 degree gate. `--phase
final-acceptance` additionally applies the unchanged final strict gate; the
immutable 25/25 owner is not duplicated here. A passing continuation is not
final admission.

## Receipt contract

The producer receipt must carry `identity.candidate(+Sha256)`,
`identity.solverInput(+Sha256)`, `identity.code`, `radius`, `operators`
(`basisSha256`, `residualJacobianSha256`, `residualJacobianShape`),
`jacobian.baselineResidual`, and either `identity.persistedArtifacts` or
`modelCompleteSha256`/`certificateSha256`. Artifacts are resolved from the
receipt directory (or an `artifactsDir` field). The v1582 certificate receipt is
self-contained.

The v1586 execution receipt is not a self-contained producer receipt: it has no
artifact directory and no `jacobian.baselineResidual`. Minimal fields needed to
use it directly are an artifact path/directory mapping and the producer baseline
residual (vector or path + hash). Without them, the entry point fails before
optimizer entry.

## Evidence semantics

Preflight reports `algebraApiReady` only. `certificate-only` reports
`certificateOnly.ready`, the 118 independent row agreements, unit-labelled
normalized and physical tolerances, column 44, and the separate Phase-I and
final gates. Neither mode captures, builds a production model, or calls an
optimizer. `evaluate-saved` reports the decoded z/h, the q=q0+Bz provenance,
the actual fixed-event/contact/heading/height/cost admission vector, the
immutable 25 checks of the serialized candidate, and a decision that keeps the
parent 23/25 acceptance authority unless the saved point is physically
retained.
