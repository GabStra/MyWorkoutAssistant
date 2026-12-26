# motion_v2 physics: contact, support, equipment, anatomical limits

Code: `exercise_motion_v2/physics/` (imports `contracts`, numpy, scipy only). Tests: `tests/motion_v2/test_physics_{parity,units}.py`.
Entry point `physics.evaluate(points, names, fps, pads=None, infer_pads=False) -> PhysicsReport`. It measures; it never moves joints or pads.

## Calculation owners
| Calculation | Owner | Notes |
|---|---|---|
| unit/projection/angle helpers | `geometry.py` | only place for these |
| torso volume (14 rings x 8 + apex) | `torso.py` | **exact** (<1e-15 m) vs legacy `native_torso_shell_geometry` on both retained clips |
| pad frame, bench inference, signed pad gap | `support.py` | gap = lowest shell vertex in pad footprint along pad normal; + lifted, - penetration |
| sole points, floor level, foot clearance, contact runs -> `contracts.Contact` | `ground.py` | pose-only decision (see failure cases) |
| hinge angles, bone-length constancy | `articulation.py` | |
| hand-to-handle distance | `grip.py` | |
| measured checks / known gaps | `__init__.py` | `Check(owner="physics")`; policy verdict stays in validate |

## Essential algorithms and invariants
* Foot: heel/ball/toe points from ankle->toe; floor = median lowest-sole height of quietest frames; contact = sole within 2 cm and toe speed <= 0.25 m/s. Invariant: no floor invented from moving feet only; sole height < 0 is penetration, never clamped in measurements (only the stored `Contact.max_gap_m` is clamped >= 0).
* Pad contact: one stationary backrest + seat for the whole clip (never a moving seat); each pad centred between the shell's extreme gaps *inside its own footprint* (a global torso minimum can sit on the other pad). Invariants: gap measured per frame on unmodified joints; penetration limit 12 mm (roadmap); a uniform pad shift only trades gap for penetration (retained incline: 19.29/14.41 mm), so gaps are reported, not corrected.
* Articulation: interior hinge angle >= 5 deg (fold limit), bone length within 5% of median.
* Grip: hand joint to handle segment distance, world frame.

## Failure cases handled (raise `ValueError`)
indeterminate shoulder/spine direction, posterior normal not pointing up (<0.05) or parallel to forward, unresolved footprint, footprint missing the shell, non-finite points / shape mismatch, missing torso joints.

## Measured results (retained Phase 8/9 skeletons in /var/tmp/motion8.ASqgRcSq/A8/pair)
* Incline press (106 f), retained pad poses: backrest max gap **8.312 mm**, seat **5.857 mm**; backrest lifted 28 frames, seat 27 (>0.1 mm); max penetration 10.97/8.55 mm (< 12 mm). Per-frame gaps match legacy `bench_contact.contact_errors` to <1e-9 m. Reported by `known_gaps`, never masked.
* `infer_bench` (v2 re-inference, no scene): 9.63/7.20 mm, 31 frames lifted, within 2 mm per-frame of the retained pads; the retained scene pads came from a later legacy adjustment that v2 does not replicate.
* Floor: lateral both feet 71/71 contact = legacy. Incline left 106/106 = legacy. **Incline right foot: legacy `active` 59/106, v2 106/106** (sole height -0.66..3.2 mm in both legacy-active and legacy-inactive frames). Legacy decision comes from source-video observation (`exercise_visual_contact` evidence), which is not in the v2 pose contract; v2 pose geometry cannot reproduce it. Open item for source/validate owners.
* Lateral raise has no pads; articulation: bone drift < 5%, no folded hinges on both clips.

## Acceptance tests
`test_torso_shell_matches_legacy_exactly`, `test_incline_support_gap_is_measured_not_masked` (8.31/5.86 mm, 27 frames, penetration pass), `test_inferred_bench_reproduces_retained_gaps`, `test_floor_contacts_vs_legacy_decisions`, `test_articulation_on_retained_clips`, plus synthetic units (pad sign/footprint, run extraction, lifted foot, folded elbow, grip clamp).

## Legacy classification (41,634 lines `fitting/contacts`, 12,614 `fitting/anatomy`, 852 `publication/physics_sim.py`, 74 `contracts/equipment_relationships.py`)
Evidence levels: **P** = proven by differential test above; **S** = judged from file role/size only (not proven; do not claim savings).
| Legacy group | Lines | Class | Level |
|---|---|---|---|
| `bench_contact.py` (infer_bench, gaps) | 283 | replaced by `support.py` (+ `torso.py`) | P (gaps <1e-9 m) |
| torso shell part of `render_geometry.py` (`native_torso_shell_geometry`, `upper_back_material_quads`, bindings) | ~250 of 748 | replaced by `torso.py` (185 lines incl. axes) | P (exact). Render must consume `torso_shell` to keep one owner |
| elbow/knee hinge + bone length checks in `anatomy_constraints`, `articulation_*` (~1.3k) | ~1,300 | essential math is `articulation.py`; legacy adds branch-flip repair, source envelopes, phase tolerance | S (v2 only measures; envelopes/repair belong to fit) |
| floor/foot: `foot_*`, `ground*`, `heel_*`, `sole_*`, `shoe_*`, `contact_heel_pitch`, `native_foot_geometry` (~9k) | ~9,000 | mesh-level shoe/heel pitch exceeds joint-only contract; sole-point model is the minimal essential; 1 of 4 foot tracks disagrees | S, partial P |
| contact interpolation/sampling/tracks/constraints/pinning (`contact_interpolation` 3,088, `contact_sampling`, `contact_constraints`, `fit_projection`, ...) | ~14,000 | cache/replay/interpolation plumbing around playback re-materialisation; replaceable only if v2 render owns dense sampling | S |
| support/stationarity evidence (`support_*`, `stationarity_*`, `source_support_*`, `observed_pins`) | ~9,000 | source-observation evidence (video-derived); belongs to source stage, not physics | S |
| equipment scene/constraints/grasp (`equipment_*`, 2.2k) | ~2,200 | grip distance and pad scene are essential (~100 lines in v2); scene inference of dumbbell poses not yet ported | S |
| `physics_sim.py` | 852 | not studied in depth; no v2 equivalent yet | S |

Honest saving claim: only the P rows (~530 legacy lines) are demonstrably replaced, by 548 v2 lines (all physics code incl. floor/articulation/grip not yet equivalent). Net savings from physics are currently ~0; the benefit is structural (pure functions, one owner) and the unproven S rows are potential, not claimed.

## Remaining legacy dependencies
None in production code. Tests import legacy (`render_geometry`, `bench_contact`) as references only.

## Not done / risks
Dumbbell pose/grip scene inference, shoe mesh clearance against pads (`shoe_pad_clearance`), heel pitch, per-foot source-observation contacts, dense (sub-frame) sampling of gaps, `physics_sim.py` port. Floor/contact thresholds (2 cm, 0.25 m/s, 5 deg) are v2 policy values, validated only on two clips.

## Follow-up (observed contact, grip scene, shoe clearance, dense gaps, Contact list)
New: `ground.FootClearance` keeps `geometric_contact` and `observed_contact` separately; `in_contact` = observed when `PoseTrack.observed_contact` is supplied. `grip.py` infers the dumbbell handle (`infer_handle`, grip `neutral|pronated` chosen by the caller). `shoe.py` models the shoe as an ankle->toe oriented box (+ edge midpoints) with ankle->toe pitch, `shoe_pad_penetration` into the pad slab. `dense.py` samples pad gaps at 16 subdivisions, offsets 0 and 0.5, loop-closed. `contacts.py` emits `contracts.Contact` rows for floor (observed decision) and pad supports (frames within 12 mm, `max_gap_m` = measured worst gap). `PhysicsReport` carries `dense_gaps`, `shoe_penetration_m`, `heel_pitch_rad`; checks add `shoe_pad_penetration_m` and dense pad penetration.
Measured on retained incline (one cheap run, no new test files): observed floor contact left 106 / right 59 (= legacy), geometric 106/106 kept separately; inferred-bench dense gaps 9.63/7.20 mm (offset 0) and 9.60/7.19 (offset 0.5) over 1696 samples each, support gap still reported; shoe-in-pad penetration 0 mm; pronated handle axis |cos| = 1.0 vs legacy, **handle centre error 24 mm** (legacy's displayed-joint palm offset not ported).
Not verified: dense/shoe/Contact-list code has no dedicated differential tests (user paused testing until final); shoe box is a coarse stand-in for legacy native shoe mesh; dense axes are interpolated, not legacy rig re-materialisation.

## SupportPlan and native physics gates (code-only pass; tests paused)
* `contracts.SupportPlan` / `LegChain` appended (floor_y, contacts, rest pitch per side, joint height above shoe sole per joint, closed-chain legs as arrays). Producer: `plan.build_support_plan`; legs: `chain.build_chain`; exact two-bone/target-sphere ankle solver `chain.reachable_ankle` (port of `supported_contact_rig._reachable_ankle`, for the orchestrator to inject into fit).
* `shoe.py` now models the sole (3 beveled rings + tips, legacy generic shoe sole vertices, rest pitch from planted frames); `ground.py` measures sole height from it, so offsets come from foot geometry and pitch, not constants.
* `gates.py`/`margins.py`: `physics_gates(...) -> (measures, {offset: {family: margin}})`; families contact, shoe, support, equipment, supportAlignment. Gate table with legacy limit sources is the `gates.py` docstring.
* Gate definitions that are NOT faithful ports: sourceFootContactArticulation (legacy = video camera-heading sub-gates; v2 = planted-foot pitch deviation vs rest, 15 deg from STATIONARY_INTERVAL_PITCH_TOLERANCE_DEGREES); sourceSupportAuthority and sourceSupportTrajectory (legacy bodies are inside the 32k-line controlled_motion; v2 definitions are pose-based re-derivations with legacy thresholds SUPPORT_TOLERANCE 5 mm and localContactRangeRatio 0.055); groundTrajectory (legacy = dense stance readback; v2 = dense sole height error on contact samples); equipment (only the rigid-pair spacing; independent hands -> `not_applicable:physics`, matching legacy `required: False`); supportAlignment roll baseline uses the reference roll (stricter than legacy's stationary-median).
* Smoke run on retained poses with legacy contact tracks as observed contact: incline passes patch clock, articulation (3.3 deg), authority (4.4 mm), alignment; **fails** heightOnlyContacts (4.1 mm) and groundTrajectory (4.4 mm); lateral fails heightOnlyContacts (7.4 mm) and groundTrajectory (9.3 mm). Cause: the generic shoe sole is not the legacy native shoe mesh, so planted sole height varies by several mm over the clip. Offsets measured: incline toe joint 1.3 mm / ankle 66.7 mm above sole, lateral 1.8 / 50.6 mm; legacy fits put the toe 10 / 4.5 mm above floor, so the native shoe mesh (not ported) accounts for the remaining ~8.7 / 2.7 mm.
* Not ported from legacy support: native foot geometry/anatomy calibration, `contact_heel_pitch` (1,665 lines) full heel-pitch solver, `coupled_trajectory_initialization` (6,886 lines) support initialization and its time budget logic, mirrored-leg authority coupling, distributed point contact and full-sole rotation about a pinned ankle.

## Native foot geometry port
`native_foot.py` (asset loader + pure parsing; the only file access in physics) reads `physics/assets/native_foot_geometry_v1.json` (heel/toe marker offsets in the ankle->foot bone frame, reference bone length, model-derived width; copied from the retained Phase 8 skeleton). `shoe.shoe_vertices` builds the native cage sole polyline: markers scaled by live bone length / reference length, three stations (0, .6, 1) interpolated heel->toe, sole points at +-0.4 half-width, one station half-height below the centre (legacy vertices 5/6 of each ring). Replaces the generic three-ring sole.
Result on retained poses with legacy observed contact: all eight native gates pass on both clips (heightOnlyContacts 0.47 / 1.43 mm, groundTrajectory 0.69 / 1.61 mm vs 2 mm); native sole varies 0.8 mm (incline) / 2.8 mm (lateral) over the clip (generic sole: 4-9 mm). Inferred floor sits 2.8 / 3.3 mm below legacy render floor 0 (it is inferred from the sole, not copied).
Unported: display shell (`native_foot_shell_vertices`, v3/v4 upper shaping, tips), calibration producers (`calibrate_source_foot_span`, `calibrate_avatar_foot_geometry`, hash/identity qualification, `upgrade_native_foot_profile`), per-frame rendered bone side axes (v2 uses the hip axis for the lateral), material motion/rolling (`native_shoe_material_motion`), heel pitch solver.

## Integrated support and implements update

The active path uses a single set of stationary bench planes inferred from the declared target. Constrain compression when placing the planes, then allow bounded vertical body correction only on planned near-contact intervals. The initializer closes the legs while preserving measured shoe pitch where feasible. Near extension it can adjust pitch within the original physical bound. Mirrored legs use a shared projection mask, while validation continues to read the distinct observed contacts. A geometric contact hypothesis never changes those observations.

The paired or single dumbbell selector evaluates a constant grip convention over the clip, using both the measured forearm directions and collision probes. Dense measurements follow the exported translations and quaternion rotations through wrap. The independent rigid-pair gate remains separate. These checks cover probes along the body, handles against the torso shell, and conservative pair clearance. Full implement contact with the floor, equipment frame and detailed hand geometry remains open. The generic sole geometry is uncalibrated.

## Body definition

`exercise_motion_v2/mannequin.py` (with the trunk rings in `physics/torso.py`) is the one body. `physics/drawn_body.py`
builds the mesh the player draws from it. Collision spheres (`dynamics/humanoid.contact_points`) lie on that mesh,
segment centres of mass and inertia are those of its solids (mass shares: de Leva), resting heights of knees, elbows
and wrists are its limb depths, and limb capsules for pads and implements are its limb widths. To change the body,
change the numbers or the mesh builder; everything else measures them. The apps' player (`SkeletonMotionPreview.kt`,
`wear_exact_mesh.js`) still carries its own copy of the same literals and must be changed together.

Not yet derived from it: the trunk and head capsules in `grip_selection._body_probes`, and the drawn arms standing
`SHOULDER_WIDENING` outside their joints, which implements and pad limbs do not follow.
