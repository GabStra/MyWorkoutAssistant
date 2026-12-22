# General contact model (design)

Status: design only, nothing implemented. Line numbers and counts are estimates against `1b5a42cb9` plus the
uncommitted diff in `.claude/worktrees/agent-a129f189025465499`. No gate or limit changes.

## Problem

Support is decided in separate places: soles (`fit/canonical.py:116-212`, `physics/grounding.py`), trunk on floor
(`physics/body.py`), knees/wrists/elbows (`body_masks`, `hold.py:62`), bench (`physics/support.py`, trunk only),
rings/bar/cable (`physics/hold.py`, `grip_held.py`). Later passes (mirroring, smoothing, grip) move joints, and
only some contacts are re-applied (`orchestrate/stagefactory.py` `smoothed`/`finished`). This is why feet slide
after mirroring, a bench with only a knee on it cannot be drawn, and rings needed their own rule.

Contracts already carry `groundContactMode`, `implementSupportMode` and `bodySupportRequirements`; v2 movement
code reads none of them. Some values are also wrong for this purpose (ring row says ground contact `none`), so
they cannot be trusted as they stand.

## Representation

```
Support(part, surface, mode)                       # from the definition, structured choices only
Contact(part, surface, mode, start, end, max_gap)  # intervals decided from observations
```

- `part`: left/right `sole`, `heel`, `toe`, `knee`, `hand`, `forearm`; `back`, `front`, `side`, `seat`, `upper_back`.
- `surface`: `floor`, `bench_seat`, `bench_back`, `bar`, `rings`, `cable`, `handle`.
- `mode`:
  - `planted`: the part does not move on the surface (sole, rowing knee and hand, side-plank forearm, hands on a pull-up bar).
  - `sliding`: stays on the surface, free along it (rolling heel, trunk on a pad).
  - `held`: the object is rigid to the part (dumbbell in hand, bar on upper back).
  - `following`: the part tracks the object's path (hands on a moving cable or swinging rings).

The `definition` command asks the model to choose `supports` from these enums. Validation rejects impossible
pairs and a supported exercise with none. Code owns all geometry and intervals. New field means re-approval.

## One projection, used everywhere

`contacts.project(joints, contacts, surfaces)`:

1. Place surfaces once per clip: floor from planted/sliding floor parts; each bench pad from whatever rests on it (trunk, knee, hand or rear foot).
2. Make anchors: one fixed point and orientation per planted interval. For mirrored execution, mirror the anchors (not only the pose).
3. Hold the trunk frame still where a trunk part is planted or sliding.
4. Translate the root by the smallest amount that lets every planted limb reach.
5. One two-bone solve for all four limbs, keeping bone lengths and the source bend direction.
6. Carry held objects; move following hands to the object path.

It runs after initialize and after every pass that moves joints (mirror, smooth, loop close, obstacle push).
If mirroring and a planted contact cannot both hold, it reports the conflict; neither rule is dropped silently.
The fit objective (`fit/objective.py:135-171`) reads the same list: planted pins all axes, sliding only the
surface normal. Physics measures the same list; render draws the surfaces it placed.

## Code replaced

| Where | Removed (about) |
|---|---|
| `fit/canonical.py:116-212` and its block in `technique_target` | 110 |
| `physics/grounding.py` (keeps shoe pitch only) | 100 |
| `physics/hold.py` `solve_arm`, `_reach`, `place_at`, `hold_rings` | 70 |
| `physics/placement.py` | 60 |
| `physics/contacts.py`, `plan.py`, `body.py`, `hold.py:62-68` | 90 |
| `orchestrate/stagefactory.py` standing/holding/re-plant glue | 80 |
| **Total removed** | **about 510** |
| **Added** (types, surfaces, projection, facts and validation) | **about 370** |

Obstacle clearance (`hold_bar`, `separate_dumbbells`, `grip_selection`) stays; it runs before the final projection.
These are v2 lines; no legacy line is claimed as replaced.

## Failing and missing cases

| Case | Contacts | Limit |
|---|---|---|
| Ring row | hands `planted`/`following` rings, heels `planted` floor | fit glitch must be rechecked |
| Rear delt fly | soles `planted`, mirrored anchors | dumbbell overlap is separate |
| Floor press | back `sliding` floor, soles `planted` | the step limit for lying bodies is separate |
| Single-arm row | knee and hand `planted` bench_seat, other sole floor | |
| Back squat | upper_back `held` bar, hands `following` it | elbow direction must come from the source |
| Split squat | front sole floor, rear foot `planted` bench_seat | still needs a video with a full repetition |
| Pushdown, Pallof | soles `planted`, hands `following` cable | |
| Side plank | forearm and lower foot `planted` floor | also needs a correct definition |
| Hanging (pull-up, leg raise) | hands `planted` bar, no floor | needs a drawn fixed bar |
| Incline legs | soles `planted` | contacts alone will not prove the knee lean is right |

## Independent check against the video

`validate/source_agreement.py` compares only limb bend and direction, never gates, and passed the incline press
with visibly wrong legs. Add, from detector and camera only:

- per-joint reprojection error per limb, relative to limb length;
- knee and ankle left/right spread compared with the source;
- every `planted` part must also be still in the 2D track, otherwise the contact claim is rejected.

Report as known gaps first. Make it a gate only after its limits are calibrated on accepted clips and on
deliberately broken ones. One camera cannot see pure depth error; that stays an anatomy and contact judgement.

## Migration

Each step is replayed on CPU for the passing exercises (incline press, lateral raise, Romanian deadlift,
hammer curl, pushdown, alternating curl) with unchanged gates, then checked end to end before the next.

1. Add `Contact.mode` and fill it from today's plan. Joints must be identical.
2. One limb solver replaces the three (`solve_arm`, `plant_feet`, `_close_knee`).
3. `project` for planted soles; delete the re-planting special cases. (rear delt fly, floor press)
4. Surfaces placed from any part. (single-arm row, split squat)
5. Held and following objects. (ring row, back squat, cables)
6. `supports` in definitions, redrafted and approved. Contracts without it keep derived behaviour, listed as a known gap.
7. Hanging and side plank.
8. Video check (can be built alongside from step 1).
