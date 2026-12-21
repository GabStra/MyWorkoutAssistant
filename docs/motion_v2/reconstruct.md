# 3D reconstruction (exercise_motion_v2/reconstruct)

Scope: video -> world-frame `contracts.PoseTrack` (+ source clock) and the external files `raw/motion.raw.json`, `cleaned/ground.metadata.json`.
Layering: `edge.py` is the only I/O/model module (docker, subprocess, joblib, torch/smplx); `backend`, `convert`, `align`, `ground`, `spine` are pure numpy/scipy. Imports: `contracts` only. No model is run by tests.
Status: written, not run against GVHMR/SpinePose (no GPU, per instruction). Pure parts are unit-tested; parity with legacy output is NOT claimed.

## Owners
| Calculation | Owner | Legacy owner |
|---|---|---|
| backend interface, identity | `backend.Backend`, `reconstruction_key` = digest(video sha256, rotation, backend name, export version, runtime deps) | ad-hoc cache keys in `gvhmr_runner`, `pipeline` |
| model runners | `edge.GvhmrDocker`, `edge.SpinePose` (deps = docker image id / package versions) | `gvhmr_runner` (833), `reconstruction_runner` (485), `pipeline.run_spinepose_extraction` |
| subject choice, SMPL FK, frame ids | `convert.select_subject`, `edge.smpl_world_joints`, `convert.to_track` | `reconstruction_results`, `reconstruction_convert` |
| source clock | `convert.clock_for_ids` -> `SourceClock(frame_index, time_s)` (receipt frames or `id/fps`) | `verified_frame_clock` lookup in `reconstruction_convert` |
| `motion.raw.json` | `convert.raw_document` (schemaVersion 1, same keys the source stage loads) | `motion_io.save_motion_json` |
| world alignment | `align.fit_plane` (trimmed LSQ), `rotation_between`, `fit_rigid` (Kabsch), `level_to_floor` | `video_world_alignment` (1433) |
| spine fusion | `spine.fuse_spine` (fold-angle delta, bend about spine1 lateral axis) | `spinepose_reconstruction_correction` (1056) |
| `ground.metadata.json` | `ground.ground_metadata` | `fitting/contacts/ground.generate_ground_metadata` |

## Invariants
- Output is gravity-aligned +y up, metres; inference clock = `frame_id / fps` (strictly increasing, enforced by `PoseTrack`); parent-video clock is separate provenance.
- Reconstruction directory name = identity (`work/<key[:16]>/{model,spinepose,raw,cleaned}`); reruns reuse the retained pickle (`GvhmrDocker.infer` returns an existing result).
- Non-finite/mis-shaped joints, `pose_world` not (T,72), `trans_world` not (T,3) raise. Nothing is silently converted.
- Alignment is pure: `level_to_floor` rotates a fitted floor plane to y=0 (body kept above); it never edits joints non-rigidly.
- Ground: floor = median support-surface height (joint y - 0.046 capsule), anchored to the lowest cluster when the 10-90% spread exceeds 0.15 m; render floor is emitted only with observed contacts or an applied camera alignment (otherwise `motion_bounds_only`, never promoted).
- Callers regenerate `ground_metadata` from the *cleaned* track (the edge writes it from the raw track so the file exists; legacy computed it after cleanup).

## Not done / gaps (explicit)
- Not run: GVHMR docker command, SpinePose CLI, smplx FK, `reconstruct()` end to end.
- Multi-track stitching (legacy `_stitch_track_payloads`, chunk blending): only the longest track is used.
- Not ported: `footMarkerPrior`/native `boneSides`, camera registration/trajectory, UniDepth/YOLO depth sampling that *produces* the floor points (v2 takes the plane; `fit_plane` fits it), 3-view support-joint inference (`infer_*_support_joint_names`), GPU lock/warm worker/queue (orchestrate/resources own scheduling), native-contact ground (physics owns shoe geometry), `cleanup`/`source_motion_cleanup`/`chain_depth_correction`/`yolo_track_stabilize` (source stage or fit own these).
- Spine fusion is a deliberate simplification (single fold angle, no profile selection/arm counter-rotation); unvalidated vs legacy.

## Legacy classification
Essential (kept as logic): result pickle schema (`pose_world`, `trans_world`, `betas`, `frame_ids`), SMPL FK with numpy/inspect compat shims, docker invocation + image identity, ground plane/origin rules, rotation convention (x/y about z), Kabsch/plane maths, raw JSON schema.
Replaceable: warm-worker/heartbeat/lock-file machinery (~900 lines of `reconstruction_runner`/`gvhmr_runner`), phase-timing markers, two parallel conversion paths, camera registration payloads, cleanup modules (2546 + 1853 + 434 + 360 + 302 + 290 + 437 lines belong to source/fit), 9 duplicated vector helpers in `spinepose_*`.
v2 size: 454 lines (7 files incl. `__init__`), 30 functions, 68 branch nodes (largest function `edge.reconstruct`, 33 lines; `edge.py` 172 lines holds all I/O).
