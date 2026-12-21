# Exercise movement generator roadmap

**Phase 6 complete. Phase 7 awaits authorization.** See the [simplification evidence](motion_map/README.md#phase-6-result) and [remaining risks](motion_map/identity.md#phase-6-verification). Keep generation and publication stopped.

The goal is to make each stage independently understandable and testable while preserving movement quality, runtime, cache reuse and validation. Each change should leave the generator usable and easy to roll back.

## Progress

| Phase | Status | Completion evidence or exit condition |
|---|---|---|
| 1. Remove import cycles | Complete | Through `5e1d73dd6`, zero reciprocal pairs and zero nontrivial strongly connected components, including function-local imports. Keep the regression guard. |
| 2. Stabilize the baseline | Complete for known failures | Through `2aafd78db`, eight failures and fixture errors resolved. 92 focused tests passed. Full-suite and fresh generation checks remain open. |
| 3. Establish boundaries | Mapping complete | [257 module assignments](motion_map/modules.md), [dependency rules and pilot](motion_map/README.md) and [isolated checks](../tests/test_motion_boundaries.py). Migration decisions remain open. |
| 4. Decompose large functions | Review complete | [All 51 reviewed](motion_map/splits.md). In-place extractions in 18 modules. Eight definitions now span at most 500 lines. The other 43 have documented constraints and evidence needed for further work. |
| 5. Migrate to subpackages | Complete | [632 modules](motion_map/modules.md), 2,050 imports, zero cycles and zero policy exceptions. Historical imports and standalone deployment paths preserved. See [identity checks](motion_map/identity.md#completed-migration). |
| 6. Simplify | Complete | [Private retirements](motion_map/interfaces.md#phase-6-compatibility), [shared owners](motion_map/splits.md#phase-6-ownership) and [nine identity probes](motion_map/identity.md#phase-6-verification). 632 modules, 2,052 imports, zero cycles or forbidden edges. |
| 7. Verify end to end | Awaiting generation authorization | Compare fresh runs against the retained pair and record acceptance, visual review, timings and remaining issues. |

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
- Preserve the active run handoff, retained inputs, caches, workers and desktop safeguards. Keep generation and publication stopped.

### Phase 7 evidence still needed

Retained incline press (104 frames) and lateral raise (71 frames) matched prior dense and terminal checks. The 96 retained image hashes matched. The incline press side-view gap remains open. The original woodchopper fit archive was unavailable, so portable fixture coverage cannot establish exact replay of that fit.

Once authorized, compare fresh runtime, peak memory, cache reuse and acceptance for both movements. Inspect front, side and top playback through every phase and loop seam. Check articulation, range, timing, asymmetry, support and contact. Investigate the incline gap and expand coverage only for a specific generalization risk.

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
