# Agent Instructions

## Debugging and design

- Trace the failing artifact through its producers, consumers and shared owners. Fix the owning code. Prove causality with a controlled replay or focused regression and distinguish verified blockers from untested downstream effects.
- Revisit assumptions and priorities even after hard validation passes. Compare controlled alternatives before repeating model repairs. Explain evidence, benefits, gaps and tradeoffs before changing approved requirements. Never silently relax them.
- Shared code owns exact calculations, references, identity, validation and evidence provenance. Preserve user-supplied numbers. Let the LLM select structured choices or express qualitative intent. Fix fragile boundaries instead of asking the model to copy numbers more precisely.
- Follow project patterns, MVVM, repositories and [Kotlin conventions](https://kotlinlang.org/docs/coding-conventions.html). Use meaningful names, focused functions, shared logic and appropriate nullable types, Result or exceptions.

## Multi-agent work

- Follow global routing rules. For sustained work maintain a dependency-aware queue. Give one owner the critical implementation and decisive check. Concurrently dispatch independent work that unblocks delivery as it becomes ready.
- Define each assignment's artifact, authority, downstream use, exclusive files or resources, check and stop condition. Serialize shared writes, GPU and other scarce resources. Avoid duplicate work. Correct blocked inputs or access once, then take over directly.
- The parent maintains one current handoff, shares verified findings and integrates results. Verify the production caller, same-candidate checks and requested user-visible outcome even if workers and synthetic tests pass.

## Source navigation

- Use CodeGraph MCP `codegraph_explore` when available for ownership, callers and dependencies. Verify coverage, freshness, behavior and line references against the checkout. Use `rg` for exact text and gaps. Refresh stale indexes once, then inspect source directly if still inconsistent.
- Keep machine paths and allowed roots in local configuration. See [motion navigation](docs/exercise_motion_architecture.md) for PowerShell parsing and scoped checks.

## Exercise movement generator

- Start with source, artifact, rendered playback, failures and timings. Read the task-local handoff before resuming or delegating. For each movement record the authoritative source and artifact, passed stages, rejected approaches, blocker, owner and next decisive action. Link receipts, update decisions and verify live state.
- Favor clear, anatomically plausible motion over exact pose matching. Infer unobservable geometry, contact and motion while distinguishing observations from hypotheses. Derive shared constraints from evidence and explicit requirements. Avoid hardcoded poses, camera assumptions and exercise-specific branches unless essential.
- Optimize time to an accepted, visually verified result across exercises. Reuse valid inputs, reconstructions, caches and checks. Measure bottlenecks, bound retries and inspect evidence before another attempt. Fix reproducible bugs before regenerating. Avoid redundant model, renderer and solver work.
- Iterate on the agreed incline press and lateral raise pair. Expand only for a specific generalization risk. Report measured runtime, quality and limits without generalizing from two cases.
- Require physical checks and production playback in front, side and top views through every phase and loop seam. Preserve exercise identity, articulation, range, timing, asymmetry, support and temporal quality. Never freeze legitimate motion, weaken validation or tailor tests for acceptance.

## Verification

- Batch related edits, including follow-up adjustments. Verify the final combined state before reporting completion. Reuse coverage and add a focused regression only for an uncovered failure or material risk.
- Prefer targeted tests, parsing or compilation. For `exercise_motion_pkg` use the smallest relevant `pytest -k` subset and `python -m py_compile` on edited Python. Run all of `tests/test_exercise_motion_pkg.py` only on request or when focused coverage is insufficient. Fix and rerun failures locally first. Ask before escalating to long broad suites unless comprehensive verification was requested.
- Build for Kotlin/Java, Android resources, manifests, Gradle, dependencies, configuration or generated inputs affecting compilation or packaging. Skip builds for docs, comments and nonsemantic formatting alone.
- Request only affected app tasks. Gradle builds shared dependencies transitively. For code only use `./gradlew :mobile:compileDebugKotlin` or `./gradlew :wearos:compileDebugKotlin`. For resources, manifests or packaging use `./gradlew :mobile:assembleDebug` or `./gradlew :wearos:assembleDebug`. Combine both tasks when both apps consume the change.
- Keep the daemon warm and existing parallel/cache defaults. Escalate inconclusive or failed checks from compile to assemble to full build. Reserve full builds for explicit requests, release-critical checks or cross-module integration risk. For wrapper zip lock access denial retry the same command with escalated permissions when permitted.
- Check Kotlin, Java, resource and manifest errors. Use `read_lints` when available. Resolve compilation and lint errors immediately, verify success and report persistent failures with locations.

## E2E testing

- Always use PowerShell wrappers with the maximum available timeout and track completion. Never invoke Gradle directly for E2E.
- Wear runs use `pwsh ./scripts/run_wear_e2e.ps1`. Target a simple class name from `com.gabstra.myworkoutassistant.e2e` with `-TestClass <ClassName>`. Include that flag with `-TestMethod <MethodName>`.
- Cross-device sync requires a Wear device and phone connected via adb. Run `pwsh ./scripts/run_cross_device_sync_e2e.ps1`. It installs mobile debug, runs the Wear producer via the Wear wrapper, then verifies on mobile. Override defaults with `-WearTestClass WearCrossDeviceSyncProducerE2ETest` and `-MobileTestClass com.gabstra.myworkoutassistant.e2e.WorkoutSyncVerificationTest`.
