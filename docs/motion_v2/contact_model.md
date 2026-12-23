# General contact model (design)

Status: partly implemented (see "Measured" at the end). The rest is design only. Line numbers and counts are estimates against `1b5a42cb9` plus the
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

A list of contacts, several at once; no per-situation values. The definition states words only:

```
{part, count: one|both, on, onBodyPart, role: bears|grips|touches, when: throughout|part_of_repetition}
part: foot toes heel shin knee thigh hip shoulder elbow forearm hand lower_back upper_back front_torso side_torso head
on:   floor wall bench_or_box bar handle ball body
```

Code owns the rest, per contact: which side (floor: the lowest of the pair; otherwise the stillest remaining),
the time intervals (from observation; `throughout` means all frames), and the surface primitive: plane (any
tilt and height; floor and wall are planes), box, cylinder (bar), sphere (ball), handle point, or another body
part. A surface may move; it then carries a trajectory estimated from the contacting points. Entries of one
part are independent, so the two sides can differ.

Every declared contact is either enforced or listed as `contact_not_enforced:<part>_on_<on>:<role>:<when>`.

### Solver

1. Resolve sides, then intervals. 2. Floor gravity from the floor supports, once per clip (done).
3. Fit each surface primitive to its contacting points. 4. Project after every pass that moves joints: bearing
contacts become anchors (planted) or surface constraints (sliding) eased at interval edges, moving surfaces
drive their parts, limbs are solved with one two-bone solve and the root moves by the least that reaches.
5. Report conflicts and unenforced contacts.

### Cannot be expressed

- Which named side pairs with which (opposite hand and knee) beyond what height and stillness show.
- Order or phase of a contact change: `part_of_repetition` relies on observation to place it.
- Rolling contacts, load shares, friction, or a part of the body between the listed points.
- Object-to-object contact (bar on a rack), another person, deformable bands, irregular shapes (nearest primitive only).

### Enforced today

Floor bearing `throughout` for foot, heel, knee, hand, elbow and forearm; soles anchored on floor or box.
Everything else (walls, bars, balls, handles, body-on-body, torso, moving objects, partial intervals, grips)
is listed as not enforced; rings, cables and bench pads still use their own older rules.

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
6. `contacts` in definitions, redrafted and approved. Contracts without it keep derived behaviour, listed as a known gap.
7. Hanging and side plank.
8. Video check (can be built alongside from step 1).

## Measured (CPU replay of the cached plan run)

- Step 1 (`Contact.mode`): not added. Nothing reads it yet.
- Step 2: done. One `contacts.two_bone` replaces the three middle-joint solves; outputs match to 4e-16 m.
- Step 3: not done. Replanting mirrored or resting soles after every pass fixed no failing replay and broke the
  alternating curl, lateral raise (equipment, loop) and single-arm row (ground trajectory). It undoes dumbbell
  separation and skips regrounding.
- Declared planted feet: done. `feetSupport: planted_on_floor` (needs approval) holds both soles on one anchor even
  when no foot is ever observed touching. Ring row, with the fact set by hand in a scratch copy: five failing checks
  down to `terminal:distal_step` (a head jump at frame 14 that the unchanged replay also has). Contracts without the
  fact behave as before.
- Steps 4-7 (bench/body surfaces, held and following objects, hanging, side plank): not started. No replay yet ties a
  failure to them.
