# Phase 10: exercise_motion_v2 (opt-in replacement, legacy untouched)

Status: started 2026-12-21. Legacy `exercise_motion_pkg` stays the executable reference and fallback.
Nothing in v2 is wired into production CLI/launchers; opt-in only until parity, performance and rollback are proven.

[Integrated replay and measured blockers](../exercise_motion_roadmap.md#phase-10-results) · [Receipts](phase10_evidence.json). These supersede the pre-integration estimates in the area notes.

## Current movement standard

The user prioritizes the intended movement, including pose alignment, bilateral technique where specified, anatomy, support, timing, range, grip and loop continuity. Inspect the shaded production scene through the full action from front, side and top. Pixel agreement against a different fit is diagnostic. Repeated keys of the same playback must still reproduce exactly.

[Current pair results](technique_evidence.json) distinguish the observed source, prescribed technique target and fitted motion. The initial benchmark and original image comparisons in [phase10_evidence.json](phase10_evidence.json) predate the new initialization path.

## Stage chain (one owner per calculation)
reconstruct → source → technique target → support plan → initialization or fit → physics → validation → render → selection within each exercise
Contracts: `exercise_motion_v2/contracts.py`. Cache/runner: `exercise_motion_v2/stages.py`.

## Ownership (exclusive directories; no cross-edits; parent owns contracts.py, stages.py, docs/motion_v2/README.md)
| Area | Code | Spec |
|---|---|---|
| source analysis/reconstruction | exercise_motion_v2/source | docs/motion_v2/source.md |
| fitting/optimization | exercise_motion_v2/fit | docs/motion_v2/fit.md |
| physical constraints/contact | exercise_motion_v2/physics | docs/motion_v2/physics.md |
| rendering/export | exercise_motion_v2/render | docs/motion_v2/render.md |
| independent validation | exercise_motion_v2/validate | docs/motion_v2/validate.md |
| orchestration/caching | exercise_motion_v2/orchestrate | docs/motion_v2/orchestrate.md |
| lateral-raise performance | (read-only profiling) | docs/motion_v2/perf.md |

## Accounting rules
`scripts/count_motion_v2.py`. Charge the entire legacy package once for the review scene and explicit CLI fallback. Python counts exclude blank and comment lines. JavaScript and checkout churn use physical lines. Replaced-legacy savings are claimed only after a differential test proves equivalence on retained inputs. Checkout growth is reported separately.

## Fixed pair
Incline LUxWvGRpwrk source-1 (106 f); lateral c_54BtU2Cic window 2 full-input (71 f). Known incline support gap (27/106 frames) and lateral wrist seam (~63.5 mm) must stay visible, never masked.
