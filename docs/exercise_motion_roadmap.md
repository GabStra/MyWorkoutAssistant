# Exercise movement generator roadmap

**[Phase 10](#phase-10-results) remains opt-in.** The legacy scene reproduced 1,695/1,695 reference images on retained payloads. V2-generated motion matched 0/567.

**[Phase 9](#phase-9-results) reduced production code by 8,225 lines (2.67%).** Fixed-pair playback matched. Continuation batches were verified with focused parity tests and compilation. A controlled lateral-raise timing check did not reproduce the earlier >1 s slowdown; see Phase 10 for the matched replay. The incline support gap remains open. Nothing was published.

The goal is to make each stage independently understandable and testable while preserving movement quality, runtime, cache reuse and validation. Each change should leave the generator usable and easy to roll back.

## Progress

| Phase | Status | Completion evidence or exit condition |
|---|---|---|
| 1. Remove import cycles | Complete | Through `5e1d73dd6`, zero reciprocal pairs and zero nontrivial strongly connected components, including function-local imports. Keep the regression guard. |
| 2. Stabilize the baseline | Complete for known failures | Through `2aafd78db`, eight failures and fixture errors resolved. 92 focused tests passed. Full-suite coverage remains open. See Phase 7 for fresh runs. |
| 3. Establish boundaries | Mapping complete | [257 module assignments](motion_map/modules.md), [dependency rules and pilot](motion_map/README.md) and [isolated checks](../tests/test_motion_boundaries.py). Migration decisions remain open. |
| 4. Decompose large functions | Review complete | [All 51 reviewed](motion_map/splits.md). In-place extractions in 18 modules. Eight definitions now span at most 500 lines. The other 43 have documented constraints and evidence needed for further work. |
| 5. Migrate to subpackages | Complete | [632 modules](motion_map/modules.md), 2,050 imports, zero cycles and zero policy exceptions. Historical imports and standalone deployment paths preserved. See [identity checks](motion_map/identity.md#completed-migration). |
| 6. Simplify | Complete | [Private retirements](motion_map/interfaces.md#phase-6-compatibility), [shared owners](motion_map/splits.md#phase-6-ownership) and [nine identity probes](motion_map/identity.md#phase-6-verification). 632 modules, 2,052 imports, zero cycles or forbidden edges. |
| 7. Verify end to end | Verified for the fixed pair | Fresh generation from retained reconstructions, source clearance, dense checks, production selection and three-view playback complete. Incline visual concern remains. |
| 8. Deepen simplification and consolidation | Combined comparison complete for the fixed pair | [Production changes and deferrals](motion_map/phase8.md), [timing and playback](#phase-8-results). Native verification remains open. |
| 9. Reduce production code | Integrated locally | [Twelve batches and six continuation batches](#phase-9-results) against `96603f7ee`. Quality and rollback passed. Focused tests and import boundaries passed. Controlled timing recheck is in [Phase 9 continuation](#phase-9-continuation). |

### Baseline at 2026-12-21

| Measure | Before · `594d395aa` | Pushed checkpoint · `2aafd78db` |
|---|---:|---:|
| Python modules | 212 | 257 |
| Directed imports | 1,023 | 1,474 |
| Reciprocal pairs | 100 | 0 |
| Cyclic group sizes | 118, 2, 2 | None |
| Functions over 500 lines | 51 | 51 |
| Lines in `bake_and_rank.py` | 67,223 | 53,698 |
| Lines in `controlled_motion.py` | 43,327 | 36,880 |

Phase 4 ended with 257 modules, 1,474 imports and 307 boundary exceptions. Phase 5 retired all 307. The 43 definitions over 500 lines remain subject to the [Phase 4 evidence requirements](motion_map/splits.md). Counts include compatibility modules and empty initializers.

## Target architecture

The current package is `exercise_motion_pkg`. The tree describes the intended destination. Keep that import root and its CLI. The tree is logical. See [runtime compatibility](motion_map/interfaces.md) for executable paths and retirement criteria.

```text
exercise_motion_pkg/
├── contracts/           Shared data, field authority and policy definitions
├── orchestration/       Pipeline coordination, scheduling and stage transitions
├── discovery/           Source search, acquisition and candidate selection
├── source_validation/   Suitability, movement identity and phase detection
├── reconstruction/      3D reconstruction and coordinate conversion
├── fitting/
│   ├── anatomy/         Skeleton geometry, articulation and anatomical limits
│   ├── contacts/        Support, ground contact, equipment and grip
│   ├── optimization/    Objectives, derivatives, solvers and trajectories
│   └── recovery/        Restoration, fallbacks and bounded retries
├── rendering/           Playback, previews and visual evidence
├── review/              Semantic, visual and model-assisted review
├── validation/          Physical, temporal and final acceptance checks
├── publication/         Packaging, export and publication
├── caching/             Identity, invalidation, checkpoints and reuse
└── infrastructure/      Resource admission, processes and workers
```

## Phase 3 checklist

- [x] Reconcile the live module inventory with the baseline. Assign every current file one primary destination. Record mixed responsibilities, symbols to split, callers, risk and prerequisites.
- [x] Define allowed dependency directions and public interfaces. Trace callbacks, worker messages, file receipts, CLI entry points and embedded browser code alongside imports.
- [x] Decide which owners produce evidence and which consume it. Identify any lower-level code reaching back into orchestration.
- [x] Inventory cache source lists, serialized identities, import paths and external consumers affected by moves. Document expected invalidations and compatibility retirement criteria.
- [x] Specify automated boundary checks, including nested packages, re-exports, relative and function-local imports. Prove the checks detect a forbidden edge and an indirect cycle before the first move.
- [x] Reconcile the map against the checkout for missing and duplicate entries. Link it here and propose the smallest first batch with explicit files, tests, rollback and stop conditions.

The [map](motion_map/README.md) joins each [module row](motion_map/modules.md) to domain risks and prerequisites. Review the [identity register](motion_map/identity.md), [runtime edges](motion_map/interfaces.md) and [boundary checker](../scripts/architecture/check_motion_boundaries.py) together. The map records callers and owners for every adapter and implementation. The regression test rejects any new policy exception.

## Migration order

Phase 4 separated self-contained calculations, validation and evidence handling. Keep embedded preview JavaScript in place until browser and device exports can be compared. Leave stateful solver closures and orchestration decisions until their inputs, outputs and side effects are explicit.

Follow the [pilot and rollback plan](motion_map/README.md#move-sequence-and-rollback). Reconstruction primitives move earlier because source validation consumes tracking evidence and coordinate transforms. Extract directly into the intended domain when practical.

1. Recursive guards, infrastructure pilot and caching
2. Contracts, anatomy and shared geometry
3. Contacts and equipment
4. Reconstruction primitives, source validation and discovery
5. Rendering and review
6. Independent validation
7. Optimization and recovery
8. Publication and orchestration

During consolidation, remove compatibility paths only after checking all consumers. Replace implicit shared state with explicit inputs and outputs, simplify parameter lists and consolidate truly equivalent calculations.

## Verification for each batch

- Assign non-overlapping work to subagents. One integrator verifies production callers, checks concurrent ownership and records the result. Keep changes small and independently reversible.
- Use `.venv-linux/bin/python` for focused pytest and compilation. Recheck the complete import graph, including local imports. Never hide dependencies with dynamic imports or weaken a scan to pass.
- Verify path and content identity, invalidation coverage, acceptance decisions, retry budgets and resource limits. Stop and investigate unexpected changes. Avoid exercise-specific fixes.
- Refresh CodeGraph and check its coverage. Compare the same retained candidates where relevant. Label retained evidence, tests exercising changed code and fresh runs separately.
- Preserve the active run handoff, retained inputs, caches, workers and desktop safeguards. Keep generation within the authorized scope and publication stopped.

### Phase 7 results

Codex ran the fixed pair on local master at `88678f260`. See [identity and controls](motion_map/identity.md#phase-7-fixed-source-integration) and the local handoff `/var/tmp/motion7.ozIDzT6p/phase7.md`. This was a staged integration with verified handoffs at generation and bake. Source discovery, approved cuts, contracts and GVHMR predictions were reused. New normalization, cleanup, previews, fits, FECO evidence, browser renders and final selection ran locally. No worker deployment, publication or device test.

| Movement | Retained → fresh frames | Generation s | Bake s | Warm replay s | Selector s | Peak RSS KiB / scope bytes | Decision |
|---|---:|---:|---:|---:|---:|---:|---|
| Incline dumbbell bench press | 104 → 106 | 18.43 | 110.77 | 5.45 | 20.25 | 1,625,648 / 3,353,935,872 | Valid 0.9100, source-1 |
| Dumbbell lateral raise | 71 → 71 | 11.99 | 82.49 | 3.57 | 10.25 | 1,226,896 / 3,598,446,592 | Valid 0.9779, full-input |

Single observations. Each column times a separate invocation, including its own setup and waits after imports. Bake and selection include generation hits. Generation and bake each missed initially, then both hit on the paired warm replay. No solver fit was reused on the cold bakes. Peaks are the largest driver RSS and cgroup memory peak across stages, excluding GPU memory. The historical 15.10 s incline measurement was fit only and the historic lateral check used an existing fit. These numbers cannot establish a speed change.

Both winners cleared source and final render checks on the same skeleton bytes, 26/26 physical checks and both 16-subdivision grids with 213 and 218 margin families respectively. Shared source frames differed from the retained fitted joints by a median 2.28 mm and 1.28 mm respectively. The separate normalized-input controls reproduced all 104 and 71 fitted joint positions and passed at 0.9089 and 0.9246. The normalized 120-frame press failed cycle repair after 240.81 s. Its 104-frame sibling passed. The fresh PKL route produced a valid 120-frame alternative, but the selector chose the 106-frame cycle.

Front, side and top browser playback included every frame, four fractional seam positions and the first two frames again. The press lowers to frame 49 and extends with slightly different wrist paths. Elbows span 70–128°. The raise reaches its low point at 9 and peaks at 37. The arms lift slightly above shoulder height, elbows open from 101° to 161°, and feet remain planted. The wrist step across the raise seam is 63.5 mm versus 63.6 mm retained. No visible restart snap. The press still lifts clear of both pads on 27/106 frames around wrap, compared with 26/104 retained. Maximum backrest and seat gaps are 8.31 and 5.86 mm. The native and browser mesh calculations agree. A static pad shift would violate penetration limits elsewhere.

Keep the visual issue open with the coupled trajectory and bench-contact owners. Test distributed torso support across the seam with simultaneous foot, articulation and collision checks before changing geometry. Coordinate the worker memo fix separately. The original woodchopper fit remains unavailable.

## Phase 8 deeper simplification and consolidation

**Start from the verified Phase 7 handoff.** Reduce the number of places that decide the same thing, the state each operation needs and the work repeated per candidate. Keep a split only when it makes the production path easier to follow or test. File size and module count are review signals. A shorter function that merely forwards a large argument list is still unfinished.

### 8.1 Establish controls and rank the work

1. Freeze the exact revision, dirty inputs, source and artifact hashes, settings, model and tool versions, hardware, concurrency limits and cache state. Keep [retained controls](exercise_motion_baselines.md) separate from fresh outputs. Record each movement’s accepted evidence, known defects and unavailable checks. Never adopt a visible defect as the quality target.
2. Refresh CodeGraph and the recursive import scan. Reconcile the [split register](motion_map/splits.md), [module map](motion_map/modules.md), [runtime interfaces](motion_map/interfaces.md) and [identity register](motion_map/identity.md) with live callers. Start with Phase 6’s 43 definitions over 500 lines, 40 exact duplicate groups and 251 historical module paths. Rescan for new cases, near-duplicates, unused branches, pass-through wrappers, long parameter lists and mutable state shared across stages.
3. For each candidate record production callers, owner, inputs, outputs, side effects, repeated work, risk, prerequisite evidence and rollback unit. Rank by measured cost, frequency of changes, duplicated decisions and failure impact. Pilot one reversible change per dependency chain. Compare it with the unchanged path before extending the pattern.

### 8.2 Consolidate in dependency order

| Area | Work | Evidence required before integration |
|---|---|---|
| Contracts and calculations | Give units, frame and exposure clocks, coordinate transforms, interpolation, geometry, masks, support intervals, evidence provenance and version rules one owner each where semantics agree. Preserve independent acceptance checks. | Compare units, axes, tolerances, rounding, sample order and missing versus empty inputs. Exercise mirrored sides, partial support and seam boundaries. |
| State and interfaces | Trace mutable globals, captured variables, callback introspection and long argument chains. Separate immutable inputs from per-attempt state, process resources and returned results. Pass the smallest coherent values. Remove unused flags and redundant conversions. | Compare success, failure, cancellation, concurrent requests and resume. Verify cleanup, ownership of borrowed resources and isolation between candidates. |
| Discovery, review and reconstruction | Consolidate repeated source lookup, media probing, window selection, evidence parsing and reconstruction reuse. Keep model choices separate from exact calculations. | Replay identical source windows and rejected candidates. Compare ordering, exclusions, camera selection, timestamps, frame lineage, confidence and model call counts. |
| Fit and recovery | Decompose `controlled_motion`, trajectory and contact solvers around explicit inputs, residual blocks, derivative assembly, trial evaluation and recovery decisions. Reuse geometry only for the same iterate and evidence. | Compare residual values and order, sparse Jacobian structure and values, masks, objective terms, admissibility, stopping reasons, fallback choices and evaluation budgets. Check analytical derivatives against independent probes. |
| Bake, selection and scheduling | Separate `bake_and_rank` and wave coordination into candidate preparation, stage execution, validation, ranking, retry and checkpoint transitions. Keep one owner for each deadline, permit, retry budget and final decision. | Replay interrupted work, duplicate completions, competing claims, timeouts, exhausted budgets and restart. Compare selected bytes, rejection reasons, progress accounting and resource release. |
| Rendering and export | Consolidate repeated payload construction, sampling and serialization. Extract embedded preview code only with equivalent asset loading and lifecycle behavior. | Compare browser and device playback, consecutive loop and range exports, orientation, camera, contact, frame pacing, schema and packaged assets. Keep publication separate. |
| Caches and workers | Map each producer to its semantic inputs and actual readers. Remove repeated hashing, decoding and allocation only after measuring them. Investigate the standalone GVHMR worker’s stale same-size, restored-mtime hash in isolation. | Mutate relevant and irrelevant inputs independently. Check in-place edits, replacements, repeat hits, corrupt records, failed writes, eviction, concurrent reads and rollback. Preserve conservative invalidation until equivalence is proved. Coordinate any worker deployment separately. |
| Compatibility and cleanup | Migrate internal callers to canonical owners before retiring shims. Remove dead implementations, test-only indirection and obsolete configuration where supported. Consolidate fixtures without losing independent assertions. | Check Python and PowerShell launchers, dynamic imports, patch sites, CLI defaults and errors, replay seals, old pickles, installed wheel, mounted scripts and mixed-version readers. Retain any path with an unresolved consumer. |

### 8.3 Protect performance and movement quality

- **Performance.** Compare before and after on the same machine and inputs with identical limits. Measure isolated cold and warm runs separately. Record per-stage and end-to-end wall time, CPU and accelerator time where available, peak RAM and VRAM, queue waits, cache reuse, bytes read or written, model calls, solver evaluations and render counts. Alternate comparable runs to estimate noise. Report samples, median and spread for each movement. Investigate variance and repeat inconclusive measurements. Reject reproducible slowdowns, higher peak resource use or lost reuse. Never average away a regression in one movement or hide it with extra concurrency.
- **Movement.** Compare identical candidates first, then verify the integrated production path on fresh incline press and lateral raise outputs under the applicable authorization. Preserve exercise identity, anatomy, articulation, range, timing, asymmetry, support, equipment contact and temporal continuity. Check every physical and terminal decision, dense nominal and shifted grids, frame timing and loop seam. Compare front, side and top playback through every phase. Inspect press contact with both pads around the seam and raise shoulder, elbow and wrist paths through reversal. Record frame-level evidence for differences. Passing numerical checks alone cannot close a visible gap.
- **Behavior.** Require exact equality for deterministic contracts, identities and outputs where unchanged. Explain intentional source-key changes and verify their miss scope. Use existing numerical tolerances and independent validation. Never reduce sampling, freeze motion, weaken a gate, change retry policy or introduce exercise-specific behavior to obtain parity. Handle behavior fixes separately with a reproducer and a new verified control. Expand beyond the pair only for a documented generalization risk.

### 8.4 Completion and rollback

- [x] Every inventory item has a measured outcome or a retention reason, owner and specific evidence needed to revisit it. Report before and after counts for large functions, duplicate groups, adapters, shared state and repeated expensive operations. Identify the production paths that became simpler.
- [x] Each batch passes the [batch checks](#verification-for-each-batch), focused regressions and applicable negative cases. Verify the combined checkout, both indexes, zero cycles, zero forbidden imports, installed package, launchers, serialization and replay. Reproduce baseline failures separately.
- [x] Demonstrate rollback in isolation with matched code, readers, assets and worker versions. Restore prior bytes and keys, confirm prior records remain readable and protect retained caches.
- [x] Both movements meet the performance and quality requirements above. Record fresh and retained evidence separately, including timings, visual findings and unresolved risks. Revert or defer any change that cannot demonstrate safety. Leave missing required checks open.
- [x] Update the roadmap, architecture map, identity and compatibility registers, and handoff with receipts and remaining decisions. Phase 8 planning grants no additional deployment, generation or publication authority.

- [ ] Native comparison remains open for any device-facing change. No attached device. Preserve the existing browser lifecycle until then.

### Phase 8 results

At `88678f260` plus the local edits, the [batch register](motion_map/phase8.md) records 955 fewer production lines, 227 fewer branch points and five fewer exact duplicate groups. The [compatibility register](motion_map/interfaces.md#phase-8-compatibility) covers retired private names. The [rollback](motion_map/identity.md#phase-8-combined-rollback) restored 763 files and all ten key variants. No worker deployment or publication. Local evidence and handoff are in `/var/tmp/motion8.ASqgRcSq/phase8.md`.

**Timed production path.** A is the frozen Phase 7 code, B the combined package. A8/B8, A9/B9 and A10/B10 alternated sequentially with one solver core, 6 GiB per scope, no swap, leased GPU 0 for FECO and CPU fitting. Cold means empty private stage outputs with shared installed models and ordinary OS caching. Each total includes generation from the supplied reconstruction, bake, a warm replay, cleaned recovery verification and selection. Playback audit time is separate. No new discovery, VLM choice or GVHMR extraction. Times are seconds. Parentheses give maximum minus minimum.

| Movement | Total samples A → B | Median total A → B | Cold median A → B | Warm median A → B |
|---|---|---|---|---|
| Incline | 124.78, 120.95, 122.43 → 119.93, 119.08, 120.13 | 122.43 (3.83) → 119.93 (1.05) | 89.89 (2.74) → 87.65 (0.44) | 5.81 (0.58) → 5.66 (0.20) |
| Lateral | 74.80, 74.42, 74.42 → 74.57, 73.77, 74.69 | 74.42 (0.39) → 74.57 (0.92) | 52.84 (0.52) → 52.95 (0.87) | 3.80 (0.03) → 3.83 (0.05) |

Incline improved in all three pairs. Lateral was quicker twice and slower once. Reverse-order warm repeats gave B/A 3.89/3.86 and 3.82/3.85 with both cache hits preserved. Median CPU seconds were 141.74 → 139.23 and 83.19 → 83.18. Median scope peaks in MB were 2,528 → 2,529 and 2,438 → 2,438. B9 incline reached 2,673 MB once and B10 returned to 2,514 MB. Median maximum process RSS rose by 6 and 19 MiB respectively with overlapping samples. One-second whole-GPU peak samples had medians 3,905 → 3,855 and 3,905 → 3,905 MiB. Short-lived maxima varied on both sides. No repeatable end-to-end slowdown or loss of reuse was established. Small differences remain uncertain. See `release-perf.log` for every sample, stage, queue wait, block I/O, RSS, GPU activity and spread. Accelerator kernel time was unavailable.

**Acceptance and playback.** All six runs matched Phase 7 raw and cleaned frames, trajectory objectives at the 80-evaluation limit, selected frames, timing and scores. Raw validation failed as before, authorized cleaned recovery passed. Generation missed then hit twice, bake missed then hit. Two incline loops and one lateral loop rendered. Each winner had source clearance, required render evidence bound to its own bytes, all 26 physical checks and terminal acceptance. Whole-file hashes change with workspace references, fit clocks, receipt digests and the new local bake hash. No clock or pose normalization was used to compare frames.

A10, B10 and the same Phase 7 winners replayed on the combined code matched 213/218 dense margin families on both 16-subdivision grids and every front, side and top image through wrap (336 incline, 231 lateral). Separate replay of Phase 7 normalized controls matched its own 330/231 images. Retained checkpoints and wrong-key refusals were rechecked. The earlier temporary QA directory expired at reboot. Its pre-reboot comparison is in `quality/control.log`. The normalized path still lacks forearm axes. The small raw-input perturbation amplified by source alignment in Phase 7 did not recur between matched arms.

The 106-frame press scored 0.910010. The low point at 49, asymmetrical wrist paths and elbow range persist. Both pads still clear the torso on frames 0–9 and 89–105. Backrest and seat maxima are 8.31 and 5.86 mm. Moving the pads uniformly would turn the opposite extremes into 19.29 and 14.41 mm penetration, beyond 12 mm. Keep a separate coupled-support investigation open. The 71-frame raise scored 0.977949. Shoulders, elbows and wrists match through the low at 9 and reversal at 37. The 63.55 mm seam step exceeds adjacent steps of 16.60 and 15.40 mm. No new visible snap. Native device playback remains unverified because no device was attached. No browser lifecycle, packaged asset or device change was accepted.

**Verification limits.** Compilation, both indexes, 632 modules, 2,052 imports, zero cycles or forbidden edges, the changed-path regressions and isolated rollback passed. The two broader comparisons reproduced the same 37 and 18 failing cases respectively on both snapshots, plus one skipped retained fixture. These include stale source receipts, missing media, scene-service preconditions and prior retry and heel expectations. Two additional Node checks failed equally on both versions (missing grid helper in an extracted script and 236 display versus 48 contact triangles). Keep these separate from production playback. No full-suite or native-device pass is claimed.

## Phase 9 Reduce production code

Use the [Phase 8 combined inventory](motion_map/phase8.md) at `96603f7ee` as zero. Maximize verified net deletion per hour while lowering branch count and total score. Treat 3,080 lines (1%) as a progress marker. Continue through high-yield work without pausing for a milestone at that number. Count all replacement code. Give no credit for moves, formatting, compressed statements or shifting logic outside the measured package.

### Parallel batches in priority order

Reuse the inventory and retained fixtures. Start source and fit consolidation concurrently. Within each priority, rank whole repeated workflows by estimated net lines saved per hour including verification. The rows below are starting candidates. Skip low-return work and move past blocked candidates immediately, recording the missing proof.

Give each independent owner a separate worktree and one reversible batch per related family, including callers. Start the next priority as soon as higher-priority work is assigned or deferred. Serialize overlapping edits and scarce resources. One integrator combines passing batches. Apply the [retention evidence](motion_map/phase8.md#retention-by-owner-and-finding) and [split constraints](motion_map/splits.md) before reopening a candidate.

| Priority and target | Measurable outcome | Focused proof |
|---|---|---|
| 1a. Compare repeated cut preparation and rejection paths in `bake_and_rank` | Collapse equivalent decision paths and remove abstractions left without a distinct job. Compare statement counts across all callers. | Replay selected, skipped, malformed and fallback cases. Match ordered manifests, exclusions, reasons and model calls. |
| 1b. Review projection and derivative selectors in the fit loop | Route all equivalent selectors through the existing owner. Keep distinct bindings and trial policies separate. | Change the second iterate. Match masks, row order, sparse derivatives, finite differences and evaluation budgets. |
| 2a. Simplify related recovery branches in `_fit_controlled_motion_impl` (14,297 lines) | Lower its span and direct score while reducing total branches across helpers. | Replay rejection, restoration and deadline fallback. Match trajectory, solver status and event order. |
| 2b. Trace `run_source_phase` → `prepare_item_source` | Localize per-item writes and drop redundant arguments across the chain. Count writers, captures and arguments end to end. Avoid a catch-all context object. | Interleave two items, abort and resume. Match claims, cursor writes, retries, keys and single release. |
| 3. Review private forwarders first, then historical aliases and keyword adapters | Retire verified families sharing callers and rollback. Record the consumer migration and remaining count. | Check dynamic imports, patch sites, defaults, keyword errors and exceptions. Keep compatibility until external consumers drain and milestone checks pass. |

### Evidence and milestones

- **After every batch**, compile edited Python and run focused positive and negative tests through changed callers on matching inputs. Reuse unchanged file counts. Record elapsed time, checks, rollback point and actual deltas against parent and baseline in one log row. Use measured savings per hour to reorder pending work within priority. Use Phase 8 counting rules for additions, deletions, net physical lines (307,909), branches (76,235), functions (7,233) and score (83,468). Include the affected inventory count or function metric. Rework or defer patches that merely redistribute complexity or fail parity.
- **Integration milestone**, run shared [graph and index checks](#verification-for-each-batch) and recount the package once on the combined candidate. Verify installed imports, CLI, serialized fixtures, prior readers, scoped cache invalidation and isolated rollback before accepting compatibility removals. Rerun only checks invalidated by subsequent changes. Keep pre-existing failures separate.
- **Final milestone**, only with generation authorization, run the [Phase 8 comparisons](#83-protect-performance-and-movement-quality) against the frozen baseline. Alternate matched cold and warm trials for each movement. Check retained and fresh winners through independent source, render, physical, dense and terminal gates and front, side and top production playback through wrap. Reject repeatable performance or quality regressions. Keep unresolved support and device checks explicit.

### Phase 9 results

The local candidate removes **6,791 net production lines (2.21%)** across 20 files relative to `96603f7ee`. Three parallel rounds saved 1,595, 3,466 and 1,730 lines. Each row includes replacement code and measures the change from the preceding batch. The [Phase 8 counting rules](motion_map/phase8.md) count embedded browser code as physical lines. Python complexity excludes JavaScript.

| Reversible batch | Added / removed | Net lines | Branches Δ | Score Δ | Focused evidence |
|---|---:|---:|---:|---:|---|
| Recovery, reconstruction, preview, physics and source evidence | +51 / −993 | −942 | −194 | −215 | Retired unused helpers and the old contact solver copy. Support tracking matched 2,080 cases including independent joint locking at zero translation blend. |
| Source selection and CLI | +382 / −714 | −332 | −26 | −18 | 795 ordered comparisons plus parser help, defaults and rejected options. |
| Controlled fit | +214 / −400 | −186 | −31 | −26 | 2,016 trial comparisons and 105 sparse derivative checks. Kept distinct early budgets and rejected-trial restoration. |
| Wave orchestration | +181 / −316 | −135 | −29 | −26 | One final job replaced six per-exercise maps. Matched 6,859 retry cases, 144 timing traces and six executor lifetimes. |
| Browser preview | +34 / −2,067 | −2,033 | 0 | 0 | Both writers always select the exact Wear mesh. Removed hidden geometry, detached transforms and duplicate bounds calculations. The emitted module has 107 fewer functions and 443 fewer JavaScript branches including logical operators. |
| Coupled proposals and trajectory derivatives | +368 / −585 | −217 | −86 | −73 | Shared mode solves, source rays and sparse probes. Matched 48 proposals, 16 exceptions and 64 derivative traces. |
| Discovery and review | +211 / −812 | −601 | −81 | −96 | Shared review limits, chunk metadata and failure reporting. Matched 192 discovery traces, 256 vision decisions and eight report outcomes with injected providers. |
| Source and output measurements | +644 / −1,259 | −615 | −111 | −90 | Shared phase calculations, scorecards and panel transport. Matched 7,364 ordered results and 18 cold/warm protocol cases. Independent decisions and evidence checks remain separate. |
| Structural recovery, cleanup and CLI | +221 / −669 | −448 | −60 | −61 | Shared rollback, contact decisions, rotation and request construction. Removed an orientation path disabled by every caller. Matched 384 requests, 400 geometry cases, 18 contact decisions and 40 trajectories. |
| Source retries and window reviews | +430 / −802 | −372 | −38 | −36 | Cursor owns exclusions, budgets and acknowledgements. `prepare_item_source` fell from 894 to 652 lines and score 162 to 113. Matched 15,664 cases. |
| Controlled fit checkpoints | +427 / −929 | −502 | −98 | −89 | Shared eight checkpoint paths, trial admission and projection. Matched 9,260 comparisons including rejected proposals and pre-solve restoration. |
| Preview planning, rebake and ranking | +360 / −768 | −408 | −31 | −25 | Unified selection and repair decisions. Matched 2,000 plans, 162 rebakes, 1,200 rankings, 40 reviews and 20 dispatches with 40 byte-identical manifests. |
| **Combined against Phase 8** | **+3,496 / −10,287** | **−6,791** | **−785** | **−755** | **301,118 lines, 75,450 branches, 82,713 score and 1,575 fewer Python statements.** |

The largest function shrank from 14,297 to 13,914 lines and its direct score fell from 1,495 to 1,355. Functions over 500 lines fell from 43 to 40. There are 30 more Python definitions overall and still 103 functions with at least 12 parameters. The remaining 30 exact and two near-duplicate groups retain the [Phase 8 constraints](motion_map/phase8.md#retention-by-owner-and-finding). All 251 historical module paths still have package, launcher or test consumers. Keep those paths through caller migration.

**Compatibility.** Removed two unused fit helpers, `construct_named_two_grip_keys` and `NativeRestorationProbe.restore_branch_aware`. Production settings already require Qwen. Removed unreachable Clef review logic while keeping direct support and replay APIs. Bypassing the settings constructor with an unsupported backend can now raise. Kept separate source and output decisions, independent physical checks, and both stationary support contracts.

**Integration and rollback.** Compilation, both indexes and the architecture check passed across 632 modules and 2,052 imports with no cycles or forbidden edges. Installed wheels preserved historical module paths, launcher behavior and serialized fixtures. Of 5,640 historical lookups, 48 more helper names are absent than at Phase 8, including 18 unprefixed names from `bake_and_rank` and the fit constructor. No tracked callers were found. External imports remain a risk. Restore the affected batch if a consumer surfaces. Bake (including the local digest), selection, fit, both support policies and terminal keys changed. GVHMR stayed reusable. All ten keys hit on repeat. Isolated rollback restored all 763 file hashes and original keys. All 19 replay tests passed before, after and following rollback. Each of the four new patches also passed an independent reverse-apply check.

**Fixed-pair verification.** The frozen Phase 8 baseline A and combined candidate B ran sequentially under the [Phase 8 limits](#phase-8-results) with the same reconstructions and source evidence. A6/B6 and B8/A8 ran both movements. A9/B9 ran each movement back-to-back. B10/A10 repeated lateral in reverse order. Totals include cold generation and bake, warm reuse, recovery and selection. Times are seconds. Parentheses give the range width.

| Movement | Total samples A → B | Median total A → B | Cold median A → B | Warm median A → B |
|---|---|---|---|---|
| Incline press | 119.36, 124.03, 120.90 → 150.19, 134.05, 120.85 | 120.90 (4.67) → 134.05 (29.34) | 87.58 → 100.97 | 5.52 → 5.85 |
| Lateral raise | 78.06, 72.96, 73.89, 72.95 → 82.53, 77.50, 75.57, 74.10 | 73.43 (5.11) → 76.54 (8.43) | 52.24 → 53.92 | 3.74 → 3.75 |

Incline was 30.83 and 10.02 seconds slower in the first two comparisons. Back-to-back it was 0.04 seconds faster with essentially equal fit, rendering and CPU time. Lateral was slower in all four comparisons. The two back-to-back differences were 1.67 and 1.15 seconds. The last run added 0.58 seconds in generation and 0.42 in selection with equal warm time and lower peak scope memory. Cache hits, solver work and output counts matched. Performance remains open. Isolate generation and selection under matched CPU load before accepting the changes.

All measured runs matched raw and cleaned frames, trajectory objectives, selected frames, timing and scores. Raw validation still required cleaned recovery. Source clearance, render evidence, dense checks at both offsets, all 26 physical checks and terminal decisions passed on the selected pair. Fresh, retained and normalized playback matched all 1,695 front, side and top images through wrap. Consecutive loop, time and frame exports, both orientation APIs and comparison toggles matched in Chromium. The [existing incline gaps and lateral seam](#phase-8-results) remain unchanged.

**Limits and handoff.** The third round reproduced the same focused failures as its controls (one structural, twelve wave, one fit and four source). Earlier baseline failures include 46 validation and two Node geometry cases. Discovery used injected providers. No full-suite, new model, native device or publication run. Run [the read-only handoff script](../scripts/handoff_motion_phase9.sh) for a resume prompt and live diff. Earlier receipts are under `/var/tmp/motion9.Bs89STlE`, including `large/run/perf2.log`. Third-round snapshots, four reversible patches, checks and timings are under `/var/tmp/arch9.ISXA1n3x`. Local receipts may expire.

### Phase 9 continuation

Six isolated parallel workers consolidated remaining duplicate helpers and dead internal branches without changing solver objectives, validation gates, public module paths or motion payloads. Combined against the Phase 9 baseline (`301,118` lines), the continuation removes **1,434 net production lines** across 47 files. Cumulative against `96603f7ee` it removes **8,225 lines (2.67%)**. Replacement code is included. Measured totals are **299,684 physical lines, 271,748 code lines, 155,452 statements, 75,010 branches, 82,326 score and 7,316 functions**; 39 functions exceed 500 lines, 104 have at least 12 parameters, maximum span is 13,762 and maximum complexity is 1,354. Relative to the Phase 9 baseline, statements fell 696, branches 440 and score 387. The maximum span fell from 13,914 to 13,762 and maximum complexity from 1,355 to 1,354. The maximum block depth remains 12.

| Continuation owner batch | Net lines | Focused evidence |
|---|---:|---|
| `orchestration/bake_and_rank.py` | −118 | Shared source-cut post-review correction/boundary/action chain, sequential/parallel group runner, manifest-item conversion and revalidation manifest loading; dead `source_family_failure_stage` body simplified with API retained. Focused selection: 180 passed / 33 baseline-identical failures; review set 83 / 20 baseline-identical. |
| `orchestration/controlled_motion.py` | −219 | Shared inferred-admission readback, fit boundary helpers, validation/rejection and support-reference helpers, cycle-attempt and TRF projection scaffolds, shared constraint array; direct AST restoration sites preserved. Pipeline/reduced-feasibility and focused controlled tests passed with baseline-identical failures. |
| `fitting/optimization` and `fitting/recovery` | −205 | Shared leg-endpoint two-bone solve with cached bone lengths, support-episode sampler, metadata owner; removed three unreferenced functions. 38 focused tests plus selected structural tests passed; baseline failures unchanged. |
| `fitting/contacts` and `fitting/anatomy` | −212 | Shared CUDA polygon clipping loop, native-material count/batch validators, result/evidence builders; removed four unreferenced functions and five unreferenced constants. 120 focused tests passed, 4 skipped; boundaries passed; earlier failures reproduced on baseline. |
| `source_validation`, `validation`, `reconstruction` and `discovery` | −218 | Removed hardcoded-false `ground_referenced` branches and unused state from foot-contact observation, consolidated exact/strict ffmpeg sequential decode and PTS ledger, shared scorecard/window helpers, removed verified-unreferenced helpers. 78 focused tests passed; boundary edge preserved; 16 foot/body failures and one acceptance version mismatch reproduced on baseline. |
| Remaining orchestration, rendering, contracts, infrastructure, review | −462 | Shared lock descriptor/metadata across process, stage-claim and GPU locks; shared caption-kwargs and failure helpers; preview/bounds geometry reuse; removed unreferenced clef/motion-scheduler helpers and duplicate contract extraction. 38 focused tests passed, 1 skipped; boundaries passed; five PowerShell service-lease tests were not cleared against baseline. |
| **Combined continuation vs Phase 9** | **−1,434** | **299,684 lines, 75,010 branches, 82,326 score and 696 fewer statements.** |

**Controlled timing recheck.** Fresh-workspace lateral-raise generation was repeated three times per arm with alternating order: baseline median 11.272 s versus continuation candidate 11.308 s (+0.036 s, within run spread). Two cached selection runs per arm gave medians 11.66 s versus 11.80 s (+0.14 s). The earlier 0.58 s generation and 0.42 s selection split did not reproduce under these controlled repeats. Full matched end-to-end timing under the Phase 8 harness was not rerun after the continuation batches; motion, dense, terminal and playback evidence remains the Phase 9 retained-pair result. Performance therefore remains an open verification item rather than a freshly cleared claim.

**Verification and limits.** All 47 edited files compile. The combined focused run across 29 test files gave 629 passed, 9 skipped and 48 failed; all 48 failures reproduced identically on the untouched Phase 9 baseline copy (source, ffmpeg/PTS, fixture and stale-receipt failures). A further 50 motion tests passed, the boundaries/import-graph suite passed 7 tests, and three controlled-motion checks failed identically on baseline. No solver objectives, budgets, sampling parameters or independent validation decisions were relaxed. Edits change source bytes, so fit/bake/selection/final-validation cache keys miss conservatively as expected. Removed unreferenced public helpers have external-consumer risk; restore the affected file from `/var/tmp/p9work/baseline` if a consumer surfaces. Reports and rollback inputs are in `/var/tmp/p9work/{a1_bake,a2_fit,a3_opt,a4_contacts,a5_source,a6_platform}/REPORT.md`. Nothing was committed, pushed or published. The incline support gap and lateral wrist seam remain open.

## Maintaining this roadmap

After each verified batch, update the status and next action above, then append a dated entry below. Record the owner, commit or artifact, checks, unresolved risks and any change of order with its rationale. Preserve the baseline columns for comparison.

| Date | Owner and milestone | Evidence | Next decision |
|---|---|---|---|
| 2026-12-21 | Generator cleanup · Phases 1–2 | `2aafd78db` pushed, graph and focused checks passed | Map responsibilities and decide package compatibility before moving code. |
| 2026-12-21 | Codex · Phase 3 [architecture map](motion_map/README.md) at `2aafd78db` | 257 unique modules, 1,474 edges, zero cycles. Root and scoped CodeGraph hashes matched. [Negative fixtures](../tests/test_motion_boundaries.py) rejected forbidden imports, indirect cycles and inventory drift. No production moves. | Review Phase 4 solver and bake boundaries. Decide private adapter lifetime, duplicate filename IDs and fit invalidation scope before migration. |
| 2026-12-21 | Codex · Phase 4 [in-place extractions](motion_map/splits.md#verification-receipts) on `2aafd78db` | 36 integrated focused tests and six graph tests passed. Both indexes matched. Production residuals, sparse Jacobian and retained pair agreed. [Cache changes explained](motion_map/identity.md#phase-4-comparison). Separate checks reproduced 24 pre-existing failures. | Keep behavior fixes separate. Verify Phase 5 guards and pilot before further moves. |
| 2026-12-21 | Codex · Phase 5 recursive guards on the Phase 4 working tree | 36 focused tests, flat graph parity, recursive source mutations, installed assets and prior-reader checks passed. [Identity comparison](motion_map/identity.md#phase-5-comparison). | Keep package-relative IDs and conservative fit coverage. |
| 2026-12-21 | Codex · Phase 5 infrastructure pilot | 38 focused tests and three GVHMR command checks passed. Both imports share the same selectors. Four expected key changes, unchanged reconstruction key and successful rollback replay. | Preserve the runner and launcher imports. |
| 2026-12-21 | Codex · Phase 5 observation cache | 39 focused tests plus three command checks, both graph indexes, installed wheel and rollback passed. Retained pair and projection Jacobian matched Phase 4. No scoped key changes. | Review locking and stage verification before the next persistent cache move. |

Related local references include the [architecture guide](exercise_motion_architecture.md), [pipeline flow](exercise_motion_flow.md), [baseline evidence](exercise_motion_baselines.md) and [original refactoring risk review](exercise_motion_refactoring.md).
| 2026-12-21 | Codex · Phase 5.1 · Cache and process ownership | 280 / 1,497 / 301 modules / imports / exceptions. Lock, materialization, stage and content checks. | Shared contracts and leases. |
| 2026-12-21 | Codex · Phase 5.2 · Models, slots and shared geometry | 315 / 1,547 / 245 modules / imports / exceptions. Wheel, slot checks, model pickle parity and rollback. | Clock and anatomy. |
| 2026-12-21 | Codex · Phase 5.3 · Clock, measurements and source claims | 356 / 1,613 / 122 modules / imports / exceptions. Reproduced partial claim race. Five claim tests passed with serialized owner transitions. | Timing and binding. |
| 2026-12-21 | Codex · Phase 5.4 · Timing, playback and binding | 391 / 1,693 / 85 modules / imports / exceptions. 129 playback and timing checks, 29 fitting cases and 23 replay checks passed. | Source and review evidence. |
| 2026-12-21 | Codex · Phase 5.5 · Support, discovery and review | 415 / 1,776 / 42 modules / imports / exceptions. 54 support checks passed, one skipped and four failed identically before migration. | Shared numerical checks. |
| 2026-12-21 | Codex · Phase 5.6 · Numerical checks and admission | 443 / 1,861 / 0 modules / imports / exceptions. 96 physical checks passed. Retained pair and projection Jacobian matched. | Move implementations behind the verified interfaces. |
| 2026-12-21 | Codex · Phase 5.7 · Infrastructure, anatomy and contacts | 494 / 1,912 / 0 modules / imports / exceptions. 51 moves. Wheel, checkpoints and retained pair matched. | Reconstruction and independent checks. |
| 2026-12-21 | Codex · Phase 5.8 · Source, review, rendering and validation | 572 / 1,989 / 0 modules / imports / exceptions. 75 moves. Moved pipeline with host runners to keep both source paths in reconstruction keys. Five runtime and 16 host checks passed. | Solver and entry points. |
| 2026-12-21 | Codex · Phase 5.9 · Solver, recovery, publication and orchestration | 632 / 2,050 / 0 modules / imports / exceptions. 58 moves. Both indexes, wheel, historical names, rollback, replay, policy reader and retained pair verified. [Outstanding checks](motion_map/identity.md#completed-migration). | Phase 6. Keep the mounted scripts and supported adapters. |
| 2026-12-21 | Codex · Phase 6.1 · Host file identity | Same-size rewrites with restored mtime reproduced stale lineage, model and preview hits. Shared stamp and owner patch checks passed. | Preserve persistent formats and standalone deployments. |
| 2026-12-21 | Codex · Phase 6.2 · Review and solver ownership | Two transports, borrowed and owned rankers, 32 vector cases, exact event derivatives and budget comparisons matched the Phase 5 snapshot. | Keep session binding and per-client lifetimes. |
| 2026-12-21 | Codex · Phase 6.3 · Compatibility and integration | 251 historical module paths kept, 11 private definitions retired. Both indexes, wheel, key rollback and retained pair verified. [Failures and limitations](motion_map/identity.md#phase-6-verification). | Await explicit Phase 7 authorization. |
| 2026-12-21 | Codex · Phase 8 planning | Added an inventory, consolidation order, performance and playback comparisons, and rollback criteria. | Finish Phase 7 and establish verified controls before implementation. |
| 2026-12-21 | Codex · Phase 7 at `88678f260` | [Fixed-pair results](#phase-7-results), verified warm hits, pre-migration parity, four accepted winners and three-view playback. | Follow up incline support, trajectory sensitivity and coordinated worker rollout. |
| 2026-12-21 | Codex · Phase 8 on local master | [Seven batches](motion_map/phase8.md), rollback, fresh pair, normalized controls and three paired trials verified. | Keep device verification, prior failures, incline support and worker rollout separate. |
| 2026-12-21 | Codex · Phase 9 planning | [Reduction plan](#phase-9-reduce-production-code) based on `96603f7ee`. No implementation or new runtime evidence. | Start independent source and fit consolidation batches in parallel. Rank follow-ups by measured net savings per hour. |
| 2026-12-21 | Codex · Phase 9 implementation | [Two parallel rounds](#phase-9-results) removed 5,061 lines and 544 complexity points. Installed rollback passed. | Two paired trials and three-view playback complete. Keep external callers, device coverage and existing motion issues open. |
| 2026-12-21 | Codex · Phase 9 architecture | [Four more batches](#phase-9-results) removed 1,730 lines and 211 score points. Playback and rollback passed. | Investigate timing before acceptance. Keep native coverage and existing motion issues open. |
| 2026-12-21 | Parallel Phase 9 continuation | [Six continuation batches](#phase-9-continuation) removed 1,434 more lines (8,225 cumulative, 2.67%). Focused tests, compilation and boundaries passed; controlled timing recheck did not reproduce the >1 s slowdown. | Full matched pair timing/playback remains open; keep external consumers, incline support and lateral seam open. |

## Phase 10 results

2026-12-21 · Opt-in v2 replay at local base `8196c5770` plus working-tree changes. Raw timing, gate failures and image receipts (file since removed; in git history at `adb2b9236`) · [timing method and ranges](motion_v2/perf.md#phase-10-replay-2026-12-21) · [playback](motion_v2/render.md#phase-10-replay-decision-2026-12-21).

**149 v2 tests passed.** The initial run had 143 passes and one failure in `test_invalidation_on_code_change` (`AssertionError: assert 2 == 3`). A same-second, same-size rewrite reused timestamp-based bytecode. The fixture now disables bytecode writes and checks the reloaded function directly.

| Fixed source | Phase 8 and current legacy | V2 on the same source clock |
|---|---|---|
| Incline LUxWvGRpwrk, source-1 | 106 frames, 1562–1667, accepted 0.9100096711. Retained pad lift 27/106, backrest/seat maxima 8.31/5.86 mm. | Rejected twice, 41/46 checks passed on attempt 2. Alignment 1.2166× limit, two discontinuities, ground trajectory 11.60 mm vs 2 mm, both dense grids failed. Lift 67/106, maxima 10.93/10.05 mm. No wear export. |
| Lateral c_54BtU2Cic, window 2 full input | 71 frames, 364–434, accepted 0.9779494785. Both wrist seams 63.55 mm. | First attempt failed rootTravel. Second passed 46/46, selected at 0.80. Left/right wrist seams 139.18/155.43 mm, right hand 204.08 mm. Wear export present. |

Every source ordinal and timestamp matched. The combined run returned 0 for one winner, with 18/18 warm stage hits. Per-clip v2 exits were 1 and 0. The v2 checks include diagnostics and inapplicable measures, and differ from the 26 legacy physical checks. Unmeasured ranking components still use defaults. The v2 target is the cleaned source. Legacy placement, scene equipment, fixed rig, calibrated shoe geometry and playback contacts remain missing.

Five alternating cold/warm rounds per movement and arm, maximum one-minute load 5.18. Cold/warm medians in seconds for Phase 8, current legacy and v2 respectively were 93.65/5.81, 94.00/5.98 and 67.66/0.35 on incline, then 56.48/3.92, 55.99/3.75 and 46.45/0.41 on lateral. Lateral generation paired median change +0.091 s. V2 begins at retained raw joints and omits the equivalent bake. The rejected incline result and different workloads preclude a speedup claim.

The original modular viewer matched 0/1,695. Reusing the legacy Three.js scene gave exact agreement on all 1,695 retained-input images. The same scene on the v2 lateral winner and rejected incline diagnostic matched 0/567. Neither exercise has motion parity. No legacy lines claimed replaced.

### Technique and playback follow-up, 2026-12-21

The user made exercise intent, pose alignment, prescribed symmetry, movement quality and generalization the review criteria. Exact image agreement between different fits is diagnostic. The same playback still has to reproduce repeated keys. [Per-movement measurements and source comparison](motion_v2/technique_evidence.json) supersede the initial generation results above.

| Movement | Legacy retained | V2 generated from the same clock |
|---|---|---|
| Incline press, 106 frames | Elbow angle 70.0–128.3°, minimum at key 51. Pad lift 27/106, backrest and seat maxima 8.31/5.86 mm. | Both elbows 69.9–127.9°, minimum at key 53. Pad lift **39/106**, maxima **2.72/0.54 mm**. More affected frames despite smaller maxima. Wrist wrap 6.74/20.38 mm. |
| Lateral raise, 71 frames | Upper-arm elevation relative to the trunk peaked at 105.5° on key 36. Both wrist steps 63.55 mm. | Both sides peaked at 105.3° on key 37. Wrist steps **42.61/42.92 mm**. The right hand still travels about 56 mm across wrap. |

Both exercises had separate winners at 0.80 with 64 passing checks against the declared technique targets. The scores still use default ranking inputs. The validated initialization used zero LM iterations on each clip. Cold cache hits were 0/16, warm 16/16. Candidate and winner payloads matched. All source ordinals, timestamps and cleaned inference ordinals matched the selected raw windows. The initial benchmark does not measure this path.

The original cleaned-source comparison remains a separate record. On incline it fails the knee envelope, trajectory fit, support alignment and both dense grids. On lateral the maximum articulation change is 20.025° against 20°. The observed poses and contact flags are distinct from the mirrored target and inferred coupled supports. These discrepancies remain open for source fidelity review.

Reviewed front, side and top through 567 captures including wrap, with identical repeated keys. Python and the production Three.js joint sampler agreed within 1.34 × 10⁻¹⁵ m over 5,664 sample positions. Maximum dense bilateral or torso alignment errors were 0.363 mm incline and 0.847 mm lateral. Minimum sampled dumbbell clearances against body probes and the opposite implement were 2.389 and 1.659 mm. Full equipment and display-shell interaction remains unverified.

Only two real exercises have run end to end from retained reconstruction. Synthetic controls include unilateral and alternating arm motion, moving stance and single-hand grip. General discovery, live backends, other implements and support modes, full fallback equivalence, publication and matched performance remain open. Legacy remains the reference, explicit fallback and review-scene dependency. Zero replaced lines claimed.

Combined verification passed 186 v2 tests. The refreshed handoff reads the technique receipts and keeps the earlier benchmark separate.

### Phase 10 detector registration and local packaging, 2026-12-22

V2 remains opt-in. [Input provenance and separate exposure experiment](motion_v2/source.md#detector-registration-and-foot-evidence-2026-12-22) · [matched pair receipt](motion_v2/technique_evidence.json).

The production CLI with `native.json` reproduced both retained-registration v2 payloads byte for byte. Each passed 65 checks including an independent sagittal head check. Five incline and one lateral failures remain against uncorrected observations. Incline pad lift remains 39/106 versus legacy 27/106. Lateral wrist wrap remains 42.61/42.92 mm versus legacy 63.55 mm. Reused the 336 and 231 shaded captures by identical payload hash and inspected front, side and top phases and wrap. Both single-winner local libraries passed the legacy bundle validator with parent video identity separate from reconstruction identity. No publication.

One sequential single-threaded comparison measured 26.18/0.64 s cold/warm for detector registration and 26.02/0.65 s for retained inputs. Both had 0/16 cold and 16/16 warm hits. Maximum sampled starting load was 8.36. These compare v2 input paths only. No speedup claim. The first combined suite passed 201 tests before subsequent edits. Focused checks covered the later changes. Avoid repeating full runs between edits.

Discovery now defers pose windows, shares a detector per search, reuses downloads and charges frame preparation to the request budget. Reconstruction separates inference reuse from export identity, propagates input FPS and indexes spine samples by inference ordinal. Live backends remain unverified. Next integrate the exposure-based support masks, measure ranking inputs, and complete general support, equipment, discovery, live reconstruction and rollback coverage before migration. No replaced lines claimed.

### Phase 10 integrated evidence and playback, 2026-12-22

Local checkpoint `3e37b163c` preserves the previous work. The subsequent batch remains opt-in. [Current results](motion_v2/technique_evidence.json) · [input modes](motion_v2/orchestrate.md#direct-inputs-and-reuse) · latest handoff (file since removed; git history `adb2b9236`).

The CLI read both exact detector records, selected clocks and upstream foot patches directly. No cleaned registration or wear contact input was used. Reconstructing from the SHA-checked retained GVHMR outputs through SMPL reproduced all raw joints, clocks and rotations exactly (120 and 71 frames). This was a separate differential check. The pair run started at raw JSON. Live inference remains open.

| Source | Current v2 result | Open differences |
|---|---|---|
| Incline LUxWvGRpwrk, source-1 | 106 frames, 65 checks passed. Score 0.784207. Elbow range 69.91–127.94°, minimum at key 53. Original v2 payload reproduced byte for byte with 59 right-foot observations. | Five observed-source failures remain across knee envelope, trajectory, support alignment and both dense grids. Lift 39/106, gaps 2.72/0.54 mm. Legacy 27/106, gaps 8.31/5.86 mm. |
| Lateral c_54BtU2Cic, window 2 full input | 71 frames, 65 checks passed. Score 0.798043. Peak shoulder angle from hip 115.78° at key 37. Worst observed articulation change 19.641° vs 20.025° previously. No remaining observed-reference failures. | Wrist wrap 42.67/42.98 mm vs prior v2 42.61/42.92 and legacy 63.55. Loop warnings remain. |

Arm correction now distributes the same closure between endpoints by minimizing the worst observed bend change across the affected chains. Stronger uniform closure failed settling or articulation. More vertical bench settling alone would increase compression of the other pad. Neither alternative was adopted. The next physical investigation is simultaneous backrest and seat placement with the measured leg reach and per-pad compression constraints.

All 567 shaded captures were checked across front, side and top through wrap. Incline reused matching captures. Lateral was rendered again. Dense Three.js and Python rig coordinates differed by at most 1.12 × 10⁻¹⁵ m over 5,664 positions. Review pages now support pinned comparisons and slow wrap inspection. Both local contract-bound bundles matched the validated payloads and passed the legacy bundle validator.

One sequential CPU pair run took 26.28 s cold and 0.62 s warm with 0/16 and 16/16 outer cache hits. Two cold refinements were reused in both single-clip package checks. Maximum sampled starting load was 0.72. No claim about relative legacy speed. Final compilation, 174 focused tests and whitespace checks passed. V2 has 7,429 Python and 596 JS lines. Charging retained legacy gives 277,612 Python and 2,766 JS lines. No v2 function exceeds 300 lines. Zero replaced lines claimed. Run the accounting script for checkout churn including fixtures and earlier Phase 9 changes.

Migration still requires live discovery and inference, additional real movements and equipment, support and seam quality, identity and readability scoring, full fallback equivalence and matched workload measurements. Legacy remains executable. Nothing was published.
