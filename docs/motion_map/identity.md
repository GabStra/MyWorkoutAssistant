# Cache and identity register

The table and gaps below describe the flat baseline. See the [current Phase 5 comparison](#phase-5-comparison). At `2aafd78db` the source lists below resolve to existing files. Counts are distinct entries after expanding shared lists. They describe the current policy, not proof that every semantic dependency is covered. For each move, record the old logical key, real implementation path, affected producers and expected misses in the batch review. A shim alone never covers a moved implementation.

| Scope and owner | What must follow the implementation |
|---|---|
| Stages · `stage_cache.file_identity`, `cache_key_with_components`, `load_stage_with_reason` | Resolved path **and** content, ordered inputs, settings and output verification. Relocating a listed input changes the key even with identical bytes. Keep missing-file handling, attempt scope, locks and atomic writes. Use `changed_key_components` to explain misses. |
| Fit · `fit_cache.FIT_CACHE_SOURCE_MODULES` (218), `fit_cache_source_paths`, `fit_cache_source_namespace` | Ordered length-prefixed basenames and bytes. `fit_runtime` re-exports the list and paths and wraps the namespace for `CandidateFitSession`. Keep versioned repairs/trajectories, namespace, `fit_input_key` and `budget_key` (resolved path, namespace, cleaned motion digest) separate. A path-only move can preserve the namespace if order, names and bytes survive. |
| Bake · `bake_and_rank._bake_path_code_digest_source`, `bake_preview_loops_with_playwright` | Local named-call closure, constants and designated classes with whole-file fallback. The checkpoint also names 89 Python files and four shared inputs alongside the preview HTML. Externalizing a function loses its body from that closure. Add the new owner to the explicit Playwright inputs, including any moved browser assets. Preserve the unrelated orchestration hit for this scoped digest. |
| Selected sections · `_selected_section_bake_code_digest` | Local bake digest plus sorted content hashes keyed by fit basenames and `pipeline.py`, `chain_depth_correction.py`. Check exported `selectedSectionBakePathCodeDigest` and review video `bakePathCodeDigest` on read and write. Basename collisions silently collapse dependencies. |
| Decisions · `bake_and_rank.candidate_decision_identity`, `_selection_code_identity`, `validate_final_output_with_caption_images` | Distinct terminal (107), selection (17) and final validator (10) lists share `_SHARED_BAKE_CODE_INPUTS` (4). Preserve evidence, media/model hashes, prompt, frame and contract inputs. Selection and final validators hash all of `bake_and_rank.py`, so even edits outside the scoped bake path can invalidate them. |
| Support · `source_support_stage.support_dependency_fingerprint`, `bake_and_rank.pending_inference_dependency_token` | `_DISPOSITION_CODE_MODULES` (17) plus FECO review/inference when configured, cut, contract, receipts, landmarks and policy. Pending has separate inferred-foot and source-support code hashes. Preserve deliberate path and clock exclusions in that token. |
| Frames and review | Check `source_frame_cache.build_source_frame_index`, `segment_detection.detection_cache_key`, `discovery_vision._discovery_frames`, `pose_prefilter.refresh_legacy_spread_pose_evidence`. In bake check `detection_executor_identity` (inspected class/function source), `source_review_sample_frames`, `browser_compatible_video_path`, `stabilize_reconstruction_inference_video_to_yolo_track`, `render_review_window_contact_sheet`, `render_video_window_contact_sheet` and `refine_kinematic_plan_with_native_boundary_pose`. `preview.preview_runtime_signature` hashes preview, `wear_exact_mesh.js`, temporal quality and render geometry bytes in order. Include extracted JS and keep HTML embedding aligned. |
| Reconstruction · `pipeline.run_generation_pipeline`, `gvhmr_runtime_dependency_paths`, `reconstruction_runtime_identity`, `reconstruction_content_cache_key` | Separate processing checkpoint inputs from local/global reconstruction reuse. Relocate the 28 explicit processing files, runner, inference, warm worker and PKL export paths. Preserve Dockerfile, runtime/source tree, model, input video and backend identity. The global GVHMR key includes resolved dependency path strings and bytes. Compare local manifest and global key separately. |
| Solver · `solver_result_cache.request_key`, `loaded_module_hashes`, `dependencies_unchanged` | Protocol-5 request bytes plus Python/NumPy/SciPy versions, loaded package-relative source hashes and budget guard. Anchor `PACKAGE_ROOT` at the package, not the new cache directory. Missing or changed recorded files invalidate reuse. Preserve feasible-only admission. |
| Witnesses and replay | `source_coupled_inference.NativeRestorationProbe._producer_digest`, `SourceCoupledInference.restore_conic_contract` → `identity`, `scripts/replay_movement_case.py` → `source_identity` and `coupled_solver_execution._source_conic_worker` producer sources scan **flat** Python files. Before nesting, use a sorted recursive package-relative inventory including initializers. Version changed digests and expect broad first misses. `_source_conic_snapshot_hashes` is already recursive. Keep its full-tree verification and isolated import origin checks. |

**Service identity.** `run_exercise_motion_workout_plan.ps1` joins schema version, commit, status, tracked diff, untracked content and submodule worktree digests from `Get-MotionSourceIdentity`. Compare the submitted source and service configuration fingerprints with the loaded worker before dispatch. A changed checkout can require a new service even with unchanged stage keys. Never bypass dirty-worktree or stale-worker checks.

**Coverage gaps.** A static walk of the 218 tracked files including local imports found one outgoing package edge, `youtube → bake_and_rank`, explicitly exempted by the fit test. Review each extracted target of that edge before carrying over the exception. The fit test currently uses stems and one-level imports. Make it recursive before nesting. Replace sibling-only `with_name` lookups with package-root resolution, retain unique logical IDs where safe, reject duplicate IDs and verify real files exist. A missing sentinel that stays constant after an edit cannot prove coverage.

**Serialized compatibility.** Solver requests, restoration checkpoints, coupled parallel margins/residuals, probe and tail cloudpickle jobs may refer to importable class or function names. Re-export the same objects at historical qualified paths while supported. New objects can still serialize under new names. Check trusted pre-move fixtures in a clean process and new writes against rollback readers, or isolate new records in a versioned namespace. In particular `SolverResultCache.lookup` unpickles before dependency checks and does not catch missing modules or attributes. Preserve GVHMR torch/joblib interoperability separately. Never test against live caches or workers.

**Repeat for each new move.** In private fixtures change each new dependency alone, require affected misses, restore bytes and verify unchanged repeat hits. Include equal-size edits with restored mtime, path-only moves, duplicate basenames, nested implementations behind unchanged shims, unrelated orchestration edits and both FECO configurations. Compare same-candidate receipts, decisions and budgets. Start with `tests/test_controlled_motion_pipeline.py -k fit_cache_identity`, `tests/test_motion_stage_checkpoints.py -k 'bake_path_code_digest or selected_section_code_digest or selected_section_cache_digest'`, `tests/test_motion_input_cache_identity.py` and `tests/test_coupled_solver_execution.py -k solver_result_cache`. Add isolated old/new pickle and recursive manifest cases before the first affected move.

## Phase 4 comparison

No producer moved or changed its dependency lists. Compare raw checkout bytes, including CRLF. A Git archive alone changed unrelated hashes. The controlled baseline used unchanged checkout files and the original source for edited modules with working-tree line endings restored. Local comparisons are in `/tmp/phase4.ucFBfbyy/{check,after}.json`. SHA-256 prefixes below identify this batch only.

| Scope | Before → after | Explanation |
|---|---|---|
| Fit namespace | `343cd99954ac` → `1ef1b7681279` | 14 of 218 tracked files changed. CLI, service, wave and bake orchestration are outside this list. |
| Local bake | `5b1402c4dcfc` → `5affdc712535` | Three additional reachable helpers for range export, failure result and pitch calibration. Mutating each changed the digest. Shortlist and materialized metric mutations did not. |
| Selected section | `4673212b6d25` → `2b41959e1682` | Both local bake and tracked fit inputs changed. |
| Selection | Four changed entries | Bake, source frame clock, source metrics and source pose metrics. Other entries matched. |
| Solver | 18 changed files rejected when recorded | Each old hash failed the current dependency check. Current loaded hashes passed. Actual requests invalidate only on recorded dependencies or other existing key changes. |
| Reconstruction | Processing miss then hit on each revision | Isolated processing replay attributed the changed input to `pipeline.py`. GVHMR content identity remained stable. |

Repeated identity reads matched. Nineteen focused cache and budget cases passed, including path/content replacement, selected section and browser-free restoration. Retained stages loaded under their recorded keys. This does not claim that a new code-dependent request would hit an old checkpoint. Expect conservative misses for whole-file terminal, validator and witness dependencies. No shared records were refreshed.

## Phase 5 comparison

The starting point was the [Phase 4 working tree](splits.md#verification-receipts). The table shows SHA-256 prefixes from fixed private inputs with the same checkout paths. The observation cache move preserved the entire pilot column. Local receipts live under `/tmp/motion-phase45.lcY9Xl91/p5` and can expire.

| Producer | Phase 4 | Recursive guards | NVIDIA pilot |
|---|---|---|---|
| fit | 1ef1b7681279 | 67f8cbc78e97 | d5f2a5116a26 |
| bakeLocal | 5affdc712535 | 691c85102ac6 | 691c85102ac6 |
| bake | 4429d99bad1e | 792877b34765 | 980a76af1b51 |
| selectedSection | 2b41959e1682 | 13514eef84c5 | 2a1b2a305f5e |
| terminal | d9d302f4ae1a | 70d48876098d | b3568e935308 |
| selectionCode | 90672bbd7ec3 | a5aab634c43a | a5aab634c43a |
| gvhmr | c612a1be8b88 | c612a1be8b88 | c612a1be8b88 |
| supportFECOFalse | 84bb96980eb2 | 84bb96980eb2 | 84bb96980eb2 |
| supportFECOTrue | 6a73b9128ecc | 6a73b9128ecc | 6a73b9128ecc |

- The fit list now has 220 entries. Its ordered, length-prefixed IDs and the selected-section map use package-relative POSIX paths. The adapter, initializer and implementation are distinct. Duplicate IDs fail. Recursive closure allows only the existing `youtube → bake_and_rank` exception. The resolver itself participates in fit, bake and terminal identity.
- Updating the selected-section helper changed the local bake closure and whole-file selection identity in the guard batch. Expect conservative whole-file validator misses too. The pilot then changed the explicit fit manifest. GVHMR inputs, device behavior and both support configurations stayed stable.
- Witness and checkpoint digests retain the old format for flat inventories. Nested inventories use a v2 marker, length-prefixed paths and content hashes. Conic producer manifests and replay include nested initializers. Both moves change full-tree witnesses. Loaded solver hashes reject mutations of recorded files. Private edits included equal-size replacements with restored modification times.
- `keys.py` captured production keys before browser execution. `proof.py` exercised private fit and stage records with those keys. Changed keys missed and repeat reads hit. Replaying the previous reader restored the previous keys and rejected incompatible records. Restore each batch as a unit, including its inventory, adapters and packaging. Quarantine new records separately and keep shared caches intact.
- The combined checkout reproduced the Phase 4 projection residual and sparse Jacobian, four saved-key stage loads and exact retained pose, dense margins, clocks and terminal decisions for 104 incline and 71 lateral frames. This was readback only. Fresh runtime, worker behavior, visual playback and the incline side gap remain open.

## Completed migration

These SHA-256 prefixes use the same fixed private media and normalized checkout paths. The selected digest and fit namespace use package-relative identities. The fit manifest now contains 559 distinct sources including parent initializers. The one scoped exclusion is the YouTube composition entry point calling bake, which has its own selected-path digest.

| Producer | Observation cache | Contacts | Reconstruction and review | Final |
|---|---|---|---|---|
| bake | dc89e5068736 | 4ed562669af3 | 918e909734a8 | e1bc903f4b85 |
| bakeLocal | 691c85102ac6 | 691c85102ac6 | 691c85102ac6 | 55285a4031da |
| fit | 1eb5cf563b94 | 95b38d1caf42 | 0fa69772a1ad | c5659aa46aaa |
| gvhmr | c612a1be8b88 | c612a1be8b88 | 7e92e1dd63a4 | 7e92e1dd63a4 |
| selectedSection | 848612d8838b | ff438abfb200 | 9854b23913d3 | e7b675bd84fc |
| selectionCode | 976cf3216c9c | 5f2810391f9b | ba3f82f00443 | bb3e1e17d9f3 |
| supportFECOFalse | 84bb96980eb2 | d80f812e831c | f79f1b695531 | 57c54a62ddfa |
| supportFECOTrue | 6a73b9128ecc | 520666977457 | 193a0413e6e8 | 0e0687c02166 |
| terminal | 240efc6b38a3 | 8966c4b87085 | 137d561928c5 | 25891ed4a296 |

The reconstruction change comes from binding the host runner and its adapter. Solver and orchestration moves retained that key. The final bake path changed because its implementation now reads neighboring inputs from the package root. Terminal, selection, support and fit identities bind their listed adapters and extracted sources. Expect cold misses for changed keys. No retained record was rewritten.

New replay seals include both solver execution and serialization. Unsealed implementations count as drift. Only recorded digest owners can explain a digest mismatch. Negative cases rejected unrelated stance-mask and probe changes. Private edits with restored mtimes invalidated fit, selected-section, solver and witness evidence. Restoring the original bytes restored the keys. First reads with changed identities missed and repeated reads hit.

For rollback restore a whole batch together with its adapters, source registry, setuptools list, readers, map and tests. Preserve unrelated work. Recompute the manifest and verify the prior keys before using earlier private records. Use the earlier reader for older internal pickles if required. Repeat the boundary, wheel, caller and retained-evidence checks.

The final live groups recorded 96 common checks, 129 timing and playback, 96 physical, 27 replay and identity, 16 host and preview, 12 bake and policy, five runtime and 26 solver, receipt and deployment passes. Groups can overlap. The additional support group had 54 passes, one skip and four failures reproduced on the starting snapshot. Two concern hanging-hand trajectory and retained interval samples in `test_body_support_trajectory_authority.py`. Both variants of the unknown-patch case fail in `test_support_contact_authority.py`. These remain open alongside the baseline failures. No full suite or fresh generation was run.

The retained incline press and lateral raise matched at 104 and 71 frames, including 213 and 218 dense margin families on nominal and shifted grids, terminal decisions and saved checkpoint reads. The projection residual and sparse Jacobian matched byte for byte. This evidence does not establish fresh playback or resolve the incline side-view gap.

## Phase 6 verification

Comparison against the uncommitted Phase 5 release at `2aafd78db`. Keys use the same media and checkout paths. The raw bake key also binds absolute paths. At a constant private path restoring the prior files restored the raw key too.

| Producer | Phase 5 | Phase 6 | First read of prior record |
|---|---|---|---|
| bake | e1bc903f4b85 | ad97d8fdbb0c | miss |
| bakeLocal | 55285a4031da | 55285a4031da | hit |
| fit | c5659aa46aaa | fe068d6409dd | miss |
| gvhmr | 7e92e1dd63a4 | 7e92e1dd63a4 | hit |
| selectedSection | e7b675bd84fc | d4aa606b04c3 | miss |
| selectionCode | bb3e1e17d9f3 | 1149d33fc9da | miss |
| supportFECOFalse | 57c54a62ddfa | 57c54a62ddfa | hit |
| supportFECOTrue | 0e0687c02166 | 0e0687c02166 | hit |
| terminal | 25891ed4a296 | 9347e591a4b7 | miss |

All nine repeat reads hit. Same-size file edits with restored mtime now invalidate source video, model and preview memos on Linux. Device, inode, size, mtime and ctime describe a local version. Content digests and the existing model fields remain authoritative. The source-cut materialization receipt is still a hint. Its caller verifies the output clock, source lineage and interval before reuse. No stage was excluded from its existing source coverage to avoid a miss.

A private source mutation invalidated fit, selected-section, solver dependency and witness evidence. Byte restoration recovered the previous keys. Roll back the changed owners, shared stamp, tests and map together using the matching package and reader. Check the full source inventory before reuse. No retained cache was rewritten. The standalone GVHMR worker still memoizes by path, size and mtime. An import-only probe reproduced stale hashes after in-place rewrites with restored mtime. Address this in a coordinated worker update before relying on such replacements.

The final focused groups recorded 629 passing invocations, 11 failures and eight skips, with overlap. The four support failures above matched the prior list. Seven additional failures reproduced on the Phase 5 snapshot. Two saved solver trials lack local files, two source support routing expectations disagree with current policy, two clock fixtures fail on variable-rate or retimed media, and a gauge test expects the old `frames` argument name. Three preview tests and one alignment test now patch the production owner and pass. No acceptance or retry threshold changed.

The wheel installed all 632 modules. Retained incline press and lateral raise matched at 104 and 71 frames, including 213 and 218 dense margin families on both grids, terminal decisions, four checkpoint reads, and the projection residual and sparse Jacobian. The private dense and gate checks took 2.81 s and 1.83 s respectively. Fresh runtime, device playback, the incline side-view gap and the missing original woodchopper fit remain open.

The incline checkpoint refers to the baked input. Dense checks used the separate archived 104-frame fit, byte-checked against the baseline fit. Lateral raise used the already fitted 71-frame artifact. All 96 historical image hashes verified on disk. Phase 6 did not render new frames. Seven final graph checks also passed.

## Phase 7 fixed-source integration

The private run at `88678f260` uses the two [baseline](../exercise_motion_baselines.md) source windows. Start with `/var/tmp/motion7.ozIDzT6p/phase7.md`. The inputs are retained videos, clocks, exact phase and support evidence, contracts and explicit GVHMR reconstruction files. These files are supplied inputs, so no reconstruction cache hit or new GPU reconstruction is claimed. Both generation and bake checkpoints were initially absent. The production generator re-sanitized the original inference clips, normalized the reconstructions, ran cleanup and generated new previews. Both raw kinematic findings also occur on retained inputs. Production cleanup recovery passed all four cases.

The private `2aafd78db` comparison used the same reconstructions and settings as the migrated package. Maximum raw and cleaned joint coordinate differences between those runs were zero for both exercises. Against the older workspaces, raw joint coordinates differed by up to 2.22 × 10⁻¹⁶ m. Cleaned differences reached 10.23 mm for incline and 7.05 mm for lateral. The detected incline start changed from 16 to 14 with end 119 unchanged. Feeding the saved raw JSON through the normalized input path reproduced both archived cleaned joint arrays and the original start of 16. Keep these lineages separate. Never substitute the retained interval or fit to obtain a matching digest.

The standalone worker memo returned stale hashes after in-place and atomic replacement of both source and copy with the same size and restored mtime. The private patch in `worker/worker.patch` adds device, inode and ctime to the local version. Four mutation tests failed before and passed after, alongside two existing tests. The checkout script is a direct container mount and part of the reconstruction identity. Preserve immutable inputs through each job and coordinate replacement and key invalidation with the next worker deployment. No live worker was patched or restarted.

Changing only the joint coordinates in a private replay kept the maximum difference at floating-point scale through canonicalization, cleanup and camera retention. The first large change appeared in `_align_body_to_source_pose` (9.60 mm incline, 7.08 mm lateral). Both versions used the same 80-evaluation limit and produced identical fresh objectives. This is sensitivity to the input of the source-guided trajectory fit. Do not round inputs, extend budgets or change admission criteria to force old output.

Retained payloads rendered in the current browser reproduced 96/96 reference images. The normalized JSON controls recovered every fitted joint position, yet their frames lack the two forearm roll axes carried by the reconstruction route. The JSON route has no SMPL retarget sidecar. Swapping only the frame records restored all three reference views at cursor zero in both cases. Support evidence also differs, including the relocated clock receipt and incline FECO counts. Only an in-memory support substitution was used to explain the pose hashes. Neither probe supplied acceptance evidence. Verify full skeleton hashes and actual images in addition to the narrower pose digest.

## Phase 8 combined rollback

The isolated before, combined and restored installations use the same fixed input and path for each comparison. See `/var/tmp/motion8.ASqgRcSq/rollback4` for `verified.log`, `attribution.log`, `receipt.log`, `alias.log`, `final-tests.log` and the three reader installations. The combined package changes nine of ten key variants. These source probes measure invalidation scope. They do not predict the live hit rate.

| Producer | Result and reason |
|---|---|
| GVHMR | Unchanged worker and inputs. |
| FECO support, both settings | The support readiness source participates even when inference is off. |
| Fit and selected section | Conservative source sets include geometry, alignment, cleanup and fitting. |
| Bake, raw bake and local bake | Fit and preview sources affect the broad hashes. The local bake digest changed with the bake owner. Compare raw paths at the same root. |
| Selection code and terminal | Bake changes selection. Wave, fit and preview sources also participate in terminal validation. |

The service and source-motion cleanup edits independently changed none of these ten probes. Each installed wheel matched all 632 sources and passed 19 replay tests. Four retained stage envelopes were readable under stored keys. Mixed readers rejected mismatched records and exercised repeat hits, corruption, failed replacement and concurrent reads. The restored installation reproduced all 763 scoped files, ten keys and prior record reads. Seven changed tests were restored separately in scratch. Roll back sources, launchers, assets, readers and worker as one matched set. Leave retained records untouched.

The standalone worker still returned stale identities in four of six mutation cases, including same-size replacement with restored mtime. The isolated Phase 7 patch passed all six. Keep job inputs immutable and coordinate any deployment, restart and new identity separately. No live worker changed.
