# Phase 10 rendering and export (exercise_motion_v2/render)

Code: `exercise_motion_v2/render/{payload,sampler,views}.py` (229 lines). Tests: `tests/motion_v2/test_render_export.py`.
Opt-in only; legacy `exercise_motion_pkg` is untouched.

## What production must produce
1. **Payload** (`kind: "wearPreviewSkeleton"`, `schemaVersion: 1`), consumed by `motion-renderer/.../SkeletonMotionPreview.kt::parseWearSkeleton` (Wear raw resources, mobile, E2E assets). Read keys:
   - Required: `frames[].joints{name:[x,y,z]}`, `bounds{minX..maxZ}`; `fps` (default 30).
   - Optional, used when present: `frames[].boneSides{"a->b":[x,y,z]}`, `frames[].shoeOrientation{left,right:{forward,side}}`, `loop.enabled` / `playbackMode` ("once"|"loop"), `fixedRig` (+ `canonicalExecution`, shared object phase), `nativeFootGeometry`, `renderFloorY`, `groundContactMode`, `footRestPitchRadians{left,right}`, `wearDisplay`/`selectedPreviewSettings`/`bakedPreviewConfiguration` (camera yaw/pitch, `wearCoordinateNormalization`).
   - Everything else in the legacy baked payload (artifactState, exerciseMotionContract, gates, sourceFootSupportEvidence, ...) is provenance, not read by any renderer.
   - Coordinates: metres, +y up, x/z centred on the bounds midpoint, y floor-referenced (`renderFloorY` 0).
2. **Playback**: cursor = fractional frame index. Loop wraps modulo `count`; the interval `[count-1, count)` blends last key into key 0 (seam). Non-loop clamps. Android uses limited quaternion Hermite on `fixedRig` and joint smoothing otherwise; v2 `sampler.sample` is the deterministic linear (or cyclic Catmull-Rom) reference with identical cursor semantics.
3. **Views**: front (u=x, v=y), side (u=z, v=y), top (u=x, v=-z). One fixed frustum per clip from all frames (`views.frustum`) so phases are comparable. Phase cursors `sampler.phase_cursors` include last key, mid-seam (`count-0.5`), key 0 and just past the wrap.

## Invariants
- Export is pure and deterministic (equal Candidate => byte-equal JSON); non-finite joints and shape mismatches raise.
- Exporter owns only: key names, frame clock, bounds, loop block, xz centring. It never edits joints beyond a rigid xz translation, never hides the seam (seam metrics are computed from the exported keys), and never overrides required keys via extras.
- Fit/physics own `fixedRig`, `boneSides`, `shoeOrientation`, `nativeFootGeometry`; they pass them via `Candidate.meta['export_extras']` / `['frame_extras']`. The source stage passes its real frame clock via `meta['sourceTimesSec']`.
- Known gaps stay visible: incline seam (right_hand 27.2 mm max, 10.4 mm mean over joints) and lateral wrist seam are measured by `seam_metrics`, not smoothed.

## Acceptance tests (all in test_render_export.py, 13 pass on retained inputs)
Per-field equality vs the retained legacy baked payloads (incline source-1 106 f, lateral full-input 71 f, both under `/var/tmp/motion9.Bs89STlE/A3/pair/*/wear/`; `MOTION9_DIR` overrides; tests skip if absent): joints (1e-12), key order, frame/time/source indices, fps, bounds (1e-12), loop block, seam metrics vs the winner's `loopBridgeQualityMetrics` (incline 0.010376475764912525 avg / 0.027186687371190416 max, right_hand), wrap and fractional seam sampling, three-view framing, determinism, rejection of bad input, extras passthrough.

Known legacy deltas (documented, asserted): lateral `loop.durationSec` is `frames/fps` (2.3667) in legacy but last-minus-first (2.3333) in v2 (v2 adds `periodSec = frames/fps`); legacy `sourceTimeSec` uses the 29.97 fps source clock, so it is supplied by the source stage rather than derived.

## Complexity (render/*.py): 229 lines; 15 functions; max function 42 lines / 11 branches (`build_payload`); all others <= 18 lines / 12 branches (`validate_payload`, flat checks); max 4 args; no shared mutable state.

## Legacy classification (physical lines)
- `rendering/preview.py` 11,204: Python 4,188 before the HTML template (clip prep, loop detection, world alignment, wear export `build_wear_skeleton_payload` ~40% essential data logic, ~3,000 replaceable by the pipeline's single coordinate frame), HTML/CSS ~20, embedded JS ~7,013 (Three.js scene, camera, UI, review overlays). **Essential**: payload schema (replaced here), ortho frustum fit (replaced, `views.py`), seam/loop metrics (replaced). **Not yet replaced**: the JS is the only three-view production renderer; v2 has projection/framing but no WebGL scene. Do not claim JS savings until a v2 renderer passes the 1,695-image match.
- `reconstruction_smpl_preview.py` 535, `raw_preview.py` 309, `transition_contact_sheets.py` 76: review-only; replaceable once views are captured from the v2 renderer.
- `orchestration/bake_and_rank.py` playback/bake functions (`bake_preview_loops_with_playwright` etc., ~34k-line file): drive Chromium to bake settings and gate frames; replaceable by `build_payload` + `sampler` only after fixedRig fitting moves to v2.
- `publication/*` 1,192: bundle/receipt verification; keep until orchestrate owns provenance.
- Android `motion-renderer` 6,127 Kotlin lines: external contract, never counted as replaceable.
- Legacy dependencies of v2 render: none imported.

## Chromium three-view render (not run now)
Available locally: playwright with chromium-1259 (`~/.cache/ms-playwright`) and `/usr/bin/google-chrome`. A headless launch with `--allow-file-access-from-files --use-angle=swiftshader --enable-unsafe-swiftshader` (legacy `launch_chromium_browser` flags) returned Chromium 160 with WebGL2 in a probe. Run (parent, serialized, no GPU needed):
`.venv-linux/bin/python -c "..."` driving the legacy `preview/motion_preview.html` or the baked payload through the legacy renderer pages at yaw/pitch per view, capturing at `phase_cursors`; compare against `/var/tmp/motion9.Bs89STlE/fixed/pair/*/images.json` hashes. A v2 page is still needed for a legacy-free path.

## v2 viewer (Three.js, modular) and capture
Assets (`render/assets/`, ES modules, one responsibility each): `rig.js` fixed-rig FK + limited quaternion Hermite (92), `playback.js` cursor/wrap/bracket + shoe extras (53), `contact.js` contact hook (11, solver NOT ported), `camera.js` legacy yaw/pitch ortho + projected frustum fit + front/side/top/review (49), `scene.js` renderer/lights/floor (20), `body.js` shaded limbs/joints/head/shoes (71), `equipment.js` equipmentScene v1 parts (76), `automation.js` `window.exerciseMotionAutomation` v2 (68), `main.js` wiring (46), `debug_stick.{js,html}` 2D stick figure, debug only (116). Python: `page.py` assembler (22), `capture.py` edge driver (52), `rig_extras.py` (36).
Automation v2 methods: getPayloadSummary, getAvailableBakeOptions, getRenderedSupportSurfaces, getRenderedJointPositions, inspectFixedRigFrame, configure({view}), selectLoop (0/-1 only), selectFrameRange, selectTimeRange, exportWearSkeleton / bakeLoop / bakeFrameRange / bakeTimeRange (payload slices), renderFrame, renderFrames. Views: front (yaw 0), side (yaw 90), top (pitch 90), review (payload wearDisplay yaw/pitch, legacy 135/35.26).
Needs: a three.module.js URL at the edge (`capture(payload, out_dir, three_module_path)`; legacy keeps `preview/three.module.0.169.0.js`). Verified only by `node --check`, `py_compile` and the boundaries test; no render was run for this version.

### Still unported from legacy preview.py / wear_exact_mesh.js (~9.2k lines)
- Exact wear mesh: stable limb sides, spine/torso rings, smooth torso tube, ankle caps, native shoe shells v3 (`wearBuildHumanoid`, `wearFootShellV3`, ~2k lines), hand solids, collision clearance; body.js is a primitive stand-in.
- Contact solving in `interpolateFixedRig` (native heel/toe material points, rolling episodes, mirrored legs, material frames, neck-socket projection, material phase tracks).
- Joint-track smoothing for payloads without fixedRig (`smoothJointTracks`), shared-object phase playback, inferred shared object/capsules.
- Review UI/tuning controls, VLM review style, manual rotation, foot/hand lock IK, section/loop detection, URL params, baked-wear focus framing, comparison overlays, elevated-surface meshes, movement grid.
- Rotation reconciliation and limb-orientation inspection APIs, `renderBakedWear*`, adaptive bake options.

## Gate measures (render/gates.py, 79 lines)
`measure_playback(payload, method="linear"|"catmull") -> (Measure rows, diagnostics)`, owner `render`, pass iff value <= limit. Rows: `renderPayload` (structural problems, limit 0); `playback` (max knot velocity jump, C1 sampler only, limit 0.001*body_scale, legacy `velocity_jump`); `loopSeam` (cyclic only: knot-0 rendered velocity jump; limit 0.001*scale for C1, 0.25*scale non-C1 like the legacy proxy fallback). `body_scale` and the 5-point one-sided derivative are ported from legacy. Diagnostics (never gate, never smoothed): stored-sample seam proxies (position jump, step excess vs 0.004*scale, velocity mismatch), endpoint metrics, and joints whose wrap step exceeds every in-cycle step (lateral wrist 63.5 mm, incline hands 27 mm). Retained check: linear sampling fails `loopSeam` (0.958 and 2.396 vs 0.195 m/s); Catmull-Rom passes (0.0 vs 0.00078) because it is C1 by construction, so positional seam quality rests on the proxies, as in legacy. Not definable from legacy here: the legacy `playback` check name is the whole rig/contact playback physical check (floor/contact/foot-patch residuals, needs the contact solver and fixedRig); `motionDiscontinuity`'s track metrics (`track_discontinuity_metrics`) and `seamClosureScore` were not ported; legacy fixedRig seam limits may be payload-supplied.
