# Phase 8 inventory and retention decisions

The combined checkout removes **955 production Python lines and 227 branch points** from the frozen baseline at `88678f260`. The peak direct function score falls from 1,550 to 1,495. All 43 definitions above 500 lines remain. The largest still spans 14,297 lines. These are structural results. Use the [roadmap](../exercise_motion_roadmap.md) for movement quality and matched timing decisions.

The local evidence root is `/var/tmp/motion8.ASqgRcSq`. The snapshot named `release` is a private comparison input. Nothing was published or deployed. `inventory/release.tsv` and `inventory/metrics/<snapshot>.json` record ordered comparisons, hashes and per-file changes. `inventory/before` and `inventory/release` contain the full candidate lists, scanner results and rankings. Use the [module map](modules.md) for direct imports, [runtime register](interfaces.md) for dynamic consumers, [identity register](identity.md) for producer inputs and [split decisions](splits.md) for the individual large definitions.

## Production changes by batch

Each row compares with the preceding snapshot. The final row compares the two endpoints. Tests, documentation, scratch code, assets and bytecode are excluded.

| Snapshot | Production owner and change | Added / removed | Net lines | Branch points Δ | Functions Δ | Score Δ |
|---|---|---:|---:|---:|---:|---:|
| `base` | Frozen checkout, 308,864 physical lines | — | — | 76,462 | 7,234 | 83,696 |
| `final` | Timestamp comparison, sparse assembly, cut eligibility and preview geometry | +55 / −88 | −33 | −11 | −5 | −16 |
| `combined` | Wave service clears its prior stop marker before exposing recovered results | +4 / −1 | +3 | +1 | 0 | +1 |
| `integrated` | Wave support observability imports its canonical owner | +1 / −1 | 0 | 0 | 0 | 0 |
| `deep` | Source preparation, decision records, projection sparsity and contact trial rollback | +241 / −560 | −319 | −72 | +7 | −65 |
| `windows` | Shared activity selection and measured joint displacement | +103 / −133 | −30 | −17 | +3 | −14 |
| `lean` | Reuse depth samples and remove unused private reconstruction and preview functions | +31 / −500 | −469 | −104 | −10 | −114 |
| `release` | Per-exercise cursor writes, claim identity and stall tracking | +143 / −250 | −107 | −24 | +4 | −20 |
| **Combined against base** | **307,909 physical lines in 632 Python files** | **+576 / −1,531** | **−955** | **−227** | **−1** | **−228** |

The score adds one per function to branch points. The latter count conditional statements and expressions, loops, exception handlers, match arms, comprehension generators and filters, and short-circuit links. The maximum excludes decisions inside nested definitions. Maximum block depth remains 12. Lines carrying tokens, including embedded JavaScript strings, fall from 280,948 to 280,024. AST statements fall from 158,037 to 157,723. The measures overlap and do not estimate speed. See `inventory/methods.md` and `inventory/size.py`.

## What changed in production

- **Fit and recovery.** `_fit_controlled_motion_impl` shrinks from 14,500 to 14,297 lines. One projection pattern builder shares active columns within a call and preserves residual row order. The hybrid Jacobian uses the existing sparse assembly and coloring functions. Stage A shares the snapshot, outcome record, rejection and rig restoration for root and plant trials. Projection order, admissibility and budgets stay explicit. See `projection.log` and the 120 comparisons in `stage.log`. Keep Stage C separate because it can copy the candidate, preserve solver status and restore session trajectories.
- **Source and ranking.** The exact phase check runs at each retained, cached or unsegmented boundary with its own contract and rejection context. Parent fallback still bypasses malformed attempt metadata. The manifest writer captures stable context for no choice, initial ranking and confirmed cut. Hard motion reasons are gathered once per window. Source ranking falls from 1,056 to 941 lines and its direct score from 183 to 124. Preparation falls from 596 to 539 lines while its direct score rises from 74 to 76. The extra checks preserve short-circuit behavior. The failed control in `inventory/reviewB/first.log` counted skipped renders as visual failures after selection. The final code excludes skips for selection and early filtering, includes them when review returns no ranking, and preserves field order. See `both.corrected`, `fallback.corrected` and `helper-ranking.log` in that directory for 72 ranker decision comparisons and four parent-fallback probes.
- **Windows and support.** Skeleton and pixel windows share selection but keep smoothing radii 2 and 1, thresholds 0.003 and 0.01, and the skeleton-only 0.75 s expansion. Keep requested sample times separate from decoded frame count. Fusion uses measured joint points, including heels, and rejects incomplete tracks. It shares 3D chunk medians while retaining foot-only plane checks. The source pose estimator uses 2D coordinates. Do not substitute inferred heel positions or 2D distances. `inventory/reviewB/numerical.log` records 1,940 comparisons per window route and 884 full fusion comparisons with ordered JSON equality.
- **Reconstruction and preview.** Alignment samples each depth neighborhood once. Full samples still feed medians and orientation. Only exported observation rows use the existing outlier filter. A synthetic five-frame, 15-joint alignment control measured 150 → 75 neighborhood reads and median 15.389 → 8.752 ms over ten alternating pairs, with the depth provider, plane estimation, solver and projection gate substituted. See `cleanup/compare.log`, `cleanup/README.md`, `cleanup/names` and `cleanup/tracked.log`. Two old collectors and twelve unused private helpers were retired. Unknown external private consumers remain a risk. Restore callers and test patch targets with their prior producers on rollback.
- **Scheduling.** Six resume writes share one per-exercise cursor. Each transition still chooses its next key, exclusions and alternate-video preference. The reservation writes its budget separately. Preparation inside the source phase falls from 1,087 to 929 lines and its direct score from 214 to 176. The locked service falls from 603 to 583 lines while its direct score rises from 57 to 58. Claim filenames remain authoritative, deadline changes reset only their own stall tracking, and new stop requests survive recovery. See `wave/README.md`, `wave/cold-verified.log` and the guarded `*.matched` receipts. A cold import control reproduced three failures in 16 cases through the historical path and zero in 16 through the defining module. Keep the historical module for other consumers.

## Inventory and priority

Each row in `inventory.json` identifies the module, source line, inputs, captured names, return expressions, possible direct callers, selected effects, repeated calls, risk and rollback path. The defining module owns the decision. For each retained item apply every matching rule below and the specific [split constraint](splits.md). Restore changed consumers, key readers and assets together with the recorded owner. A missing static caller does not establish that a path is unused.

| Measure | Before | Combined |
|---|---:|---:|
| Python modules / definitions with executable bodies | 632 / 7,234 | 632 / 7,233 |
| Definitions spanning over 500 lines / at least 12 parameters | 43 / 103 | 43 / 103 |
| Exact groups / members | 35 / 77 | 30 / 67 |
| Additional near groups / members | 2 / 4 | 2 / 4 |
| Historical paths / module aliases | 251 / 243 | 251 / 243 |
| Simple forwarding candidates | 84 | 84 |
| Module containers or resources / functions declaring global or nonlocal | 195 / 124 | 195 / 124 |
| Functions with captured names / signature inspection | 1,060 / 3 | 1,067 / 3 |
| Constant branches / unused named flags | 1 / 1 | 1 / 1 |
| Functions with repeated operations / expressions / additional call sites | 306 / 518 / 890 | 306 / 517 / 881 |
| Distinct rows across overlapping categories | 1,976 | 1,972 |

The seven new closures bind exact phase and selection context, two per-call support calculations and three local projection operations. None adds a process-wide container or a declared global or nonlocal binding. The selection writer replaces three copies of the manifest arguments. It adds one apparent forwarder while the old joint-coloring wrapper disappears. All nine fewer repeated call sites come from the controlled fit. This static scan covers selected hash, decode, I/O, allocation, geometry and validation calls. It does not infer executed work from syntactically identical sites.

The historical 40 in Phase 6 included `detect_window`, `_affine`, `measured` and `measured_positive`, two optional source-clock parsers and the two YouTube `close` methods. Comparing `/var/tmp/motion6.JwPYDwQY/dup.txt` with `exact` after stripping line numbers accounts for those five prior removals. The present scan groups equal argument and statement ASTs after removing docstrings, ignoring function name, decorator and return annotation. Near groups compare bodies spanning at least seven lines after replacing parameter and stored local names. These are review signals. Identical statements may read different globals, closures or records.

Every row in `rank.tsv` sorts first by duplication or repeated operations, then proximity to fitting or orchestration, then changes in the last 20 package commits through the frozen revision, risk and possible package callers. The history attributes flat paths to declared successors and counts each commit once. Bake/fit warranted first review because Phase 7 measured 110.77 s incline and 82.49 s lateral for the cold bake, versus 18.43/11.99 s generation and 20.25/10.25 s selection. Stage costs include waits. A function inherits review priority only. No duration or savings are inferred for a function. The materialized gate and two-scale source review rank high because of impact and 13 changes. Keep their independent evidence checks until tampered receipt, mismatch and retry traces agree.

The five merged exact groups cover support timestamps (`3768`), sparse assembly (`be0f`), coverage admission (`6790`), bounds center (`caef`) and point shape (`18d4`). Prefixes refer to the digests in `inventory/before/groups.json`. No new exact or near group appeared.

## Retention by owner and finding

Apply every matching row. Defer each surviving candidate until its owner can supply the listed evidence. Pins in `paths.json` identify the before and combined files.

| Owner or category | Reason to retain and evidence for reopening |
|---|---|
| Fit | Event order, native rebinding and budgets couple constraints and recovery. Replay a changed second iterate with masks, residual order, sparse derivatives, finite differences, progress, rejected trials and deadline fallback. Preserve independent terminal checks and inspect pad contact through wrap. |
| Orchestration | Review, rejection, checkpoint and release share attempt state. Require expired claims, interrupted selection, duplicate completion, retries, restart and controlled queue/permit traces. |
| Source | Windows, camera, cut evidence and crop lineage bind the selected input. Replay identical and rejected sources with clocks, exclusions, confidence, sidecars and model calls recorded. |
| Contract | Acceptance must independently reject stale or malformed evidence. Compare round-off, missing and empty records, side, exposure, seam, partial support and version changes. |
| Runtime | Process lifetime, lock, file and GPU lease state have independent owners. Test competing readers, restored mtime, replacements, corruption, write failure, eviction and restart. Keep the mounted worker unchanged until a separate coordinated rollout. |
| Render | Device/browser state, axes and asset signatures can diverge. Require matched consecutive loop and range exports, orientation, pacing, contact and device evidence before extracting browser state. |
| Compatibility / adapter | External imports, mounted paths, patch sites and pickles are not exhausted by a package scan. Require consumer migration, wheel and serialized fixture parity, CLI coverage, confirmed drain and rollback readers. |
| Large / wide | Preserve the state and failure boundaries in the Phase 4 split register. Match callback order, exceptions, cleanup, default arguments and stop reasons before extracting inputs. |
| Module state / shared binding / closure | Containers include policy tables and resources, some read-only in practice. Establish actual writers and lifetime first. Require concurrent candidates, abort and resumed run to have isolated state, matching cache keys and no double release. |
| Forward / introspection | Bound clocks, borrowed resources, exact keywords and entry points can be part of the call contract. Exercise bound/unbound callables, legacy signature adapters, keyword rejection and exception propagation before removal. |
| Repeat | Identical calls can observe different files, mutating arrays, iterations or mutually exclusive branches. Profile a repeated hit in one attempt with identical semantic inputs and demonstrate stable invalidation and peak memory before reuse. |
| Constant branch | The dead four-corner alternative inside `render_geometry.directional_ring` at line 373 is unreachable. The preview signature hashes this file. Bundle deletion with a deliberate signature change and prove identical zero/nonzero bevel vertices, winding, contact and scoped misses. |
| Unused flag | `build_loop_ranking_prompt(allow_settings_recommendations=False)` remains a tested historical call in `test_exercise_motion_pkg.py` at 38063. Preserve its accepted keyword until consumer migration and prompt parity are proved. |

### Individual surviving groups

| Digest prefixes | Decision and evidence |
|---|---|
| 123a, 1799, 2038, 2ea7, 9ce2, bd3c, dd48, dfdc, e8d9, eace | Keep short vector helpers at the current layer. Require scalar and broadcast shape, singularity, precision, default axis and Jacobian checks before sharing across anatomy, reconstruction, preview or publication. |
| 24f8, 8224, fa1d | Vertical speed, root selection and sole extrema depend on frame order, available joints and local ground interpretation. Check cropped endpoints, absent joints and partial support on both sides. |
| 25d1, 2ba3, 2c7b, 619f, 643e, ad72 | Joint lookup, derivative selectors, projections and GPU index closures bind different arrays and layouts. Compare mutable bindings, index order and same-iterate derivative results before moving. |
| 696c, 6bc0, fe6b | JSON parsing, semantic questions and clearance assertions run at separate trust boundaries. Test duplicate keys, model routing, malformed replies, rejected receipts and cache attribution. |
| 1ef8, b72b, c70f | Hash and lock helpers have distinct readers or lease owners. Verify version stamps, read races, clock origin, recovery and deployment isolation first. |
| 15af, 49c3, a071, 8f8e, c232 | Entrypoints, unrelated lane limits and timestamp emitters bind separate process globals or policies. Require launch, override, environment, clock injection and shutdown parity. |
| Near 260b, 9b73 | Discovery and rendering medians cross layers. The two unpack closures capture different solver state. Require empty and even-length sample tests, independent per-trial coordinate and shape checks and unchanged dependency direction. |

## Reproduce the inventory

Run from the checkout root while the private snapshots exist. Choose a free CPU in the current affinity set. The original scan used CPU 23. Use new output directory names for a fresh scan.

```bash
R=/var/tmp/motion8.ASqgRcSq
I="$R/inventory"
taskset -c 23 .venv-linux/bin/python -B "$I/size.py" "$R"/{base,final,combined,integrated,deep,windows,lean,release}
taskset -c 23 .venv-linux/bin/python -B "$I/scan.py" "$R/base/exercise_motion_pkg" "$I/recheck-base"
taskset -c 23 .venv-linux/bin/python -B "$I/scan.py" "$R/release/exercise_motion_pkg" "$I/recheck-release"
.venv-linux/bin/python -B "$I/compare.py" recheck-base recheck-release
```

Name matches can include unrelated calls or omit dynamic dispatch. The forward scan checks simple call-only bodies. Flag detection checks selected parameter prefixes and branch detection checks literal tests. `inventory/astmine.py` also compares contiguous statement shapes and eight-node sequences in the largest orchestration owners. Recheck captures, input versions and order before extending a match to another owner.
