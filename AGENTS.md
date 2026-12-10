# Agent Instructions

## Debugging

- Always investigate the deeper design flaw behind a failure, not only its immediate symptom. Trace the actual failing artifact through its producers, consumers and shared ownership boundaries; prefer fixing the owning shared code over local workarounds, extra prompt instructions or weaker validation. Before claiming a root cause, verify causality with a controlled replay or focused regression, and distinguish the proven blocker from downstream behavior that remains untested.
- Re-evaluate the assumptions, limits and priorities behind unresolved outcomes, even when a candidate passes hard validation. When a change could resolve current failures, propose it with the evidence, expected benefits, remaining gaps and tradeoffs; do not silently relax an approved requirement. Compare controlled alternatives before repeating model repairs.

## Multi-agent work

Follow the current global `AGENTS.md` for worker routing, delegation, ownership, and reporting. If permitted workers cannot perform authorized work, continue directly without repeatedly retrying an unchanged failure; preserve the same evidence and verification standards.

- For sustained work, turn the current plan into a dependency-aware work queue. Assign the critical-path implementation and its decisive verification to one owner, and concurrently assign ready, independent work that will unblock the same outcome, such as consumer integration, retained-input validation, derivative checks, or preparation of the next authorized deliverable. Reassess and dispatch newly ready work as results arrive; do not serialize independent work merely because the implementation has one writer.
- Give each parallel assignment an exact artifact and authority, concrete downstream use, non-overlapping file or resource ownership, decisive check, and stop condition. Serialize access to shared mutable files, the GPU and other scarce resources; read-only investigation or task-local verification may run alongside the implementation owner when it does not contend. Do not launch duplicate investigations or rerun unchanged expensive stages.
- The parent must actively integrate results and advance the critical path, not equate parallel activity, isolated helpers, worker completion or passing synthetic tests with delivery. Keep one current handoff, propagate verified findings to affected owners, and verify the actual production caller, same-candidate checks and requested user-visible outcome before reporting completion. If a worker cannot proceed, correct its specific input or access issue once, or take ownership directly; do not repeatedly restart the same blocked assignment.

## LLM Output Design

- Do not ask the LLM to calculate, reconstruct, or repeat exact numbers or numbered references when code can own them; these are recurring failure points. Compute and validate quantities in shared code, carry structured identity and evidence provenance internally, and let the LLM select from code-provided choices or express qualitative intent. Preserve explicit user-supplied numbers as authoritative inputs. Fix fragile output boundaries instead of adding prompt instructions that demand more precise copying.

## E2E Testing

- Always run `pwsh ./scripts/run_wear_e2e.ps1` with the maximum available timeout so the run can complete and be tracked to the end (do not rely on default tool timeouts).
- Always run E2E tests via the PowerShell script (e.g., `pwsh ./scripts/run_wear_e2e.ps1`) rather than invoking Gradle directly.
- When targeting a specific test class, call `pwsh ./scripts/run_wear_e2e.ps1 -TestClass <ClassName>` using a class from the `com.gabstra.myworkoutassistant.e2e` package (do not pass a fully qualified name).
- When targeting a specific test method, provide both `-TestClass <ClassName>` (from the `com.gabstra.myworkoutassistant.e2e` package) and `-TestMethod <MethodName>`.
- For cross-device sync E2E (Wear + phone emulator), run `pwsh ./scripts/run_cross_device_sync_e2e.ps1`.
- The cross-device script requires at least one connected Wear emulator/device and one connected phone emulator/device via `adb`.
- The cross-device script installs the mobile debug app, runs Wear producer E2E (`WearCrossDeviceSyncProducerE2ETest`) via `run_wear_e2e.ps1`, then runs mobile verification (`com.gabstra.myworkoutassistant.e2e.WorkoutSyncVerificationTest`).
- To override classes, use:
  - `pwsh ./scripts/run_cross_device_sync_e2e.ps1 -WearTestClass WearCrossDeviceSyncProducerE2ETest`
  - `pwsh ./scripts/run_cross_device_sync_e2e.ps1 -MobileTestClass com.gabstra.myworkoutassistant.e2e.WorkoutSyncVerificationTest`

## Coding Conventions

- Always follow good coding conventions and best practices when writing code.
- Follow DRY (Don't Repeat Yourself) principles - extract repeated code into reusable functions, classes, or utilities.
- Use meaningful variable and function names that clearly express their purpose and intent.
- Keep functions focused and single-purpose - avoid functions that do multiple unrelated things.
- Follow Kotlin coding conventions as defined in the official Kotlin style guide (https://kotlinlang.org/docs/coding-conventions.html).
- Use appropriate design patterns and architectural principles (e.g., MVVM, Repository pattern) consistently throughout the codebase.
- Write clean, readable code with appropriate comments where necessary, but prefer self-documenting code over excessive comments.
- Handle errors appropriately - use try-catch blocks, nullable types, and Result types where appropriate.
- Maintain consistency with existing codebase patterns and conventions.

## Codebase Memory MCP

- When codebase-memory is available, start with its graph tools for symbol ownership, call paths, dependencies, and architecture. Use `search_graph`, `trace_path`, `query_graph`, and `get_architecture` as appropriate, then retrieve relevant indexed source with `get_code_snippet`.
- Check `check_index_coverage` for the exact files before relying on graph results. If coverage is partial, unusable, or reports changed metadata, inspect the current files directly. Reindex when source content is newer than the index; if the same freshness warning remains after a completed refresh, do not loop reindexing—use direct source for that path.
- Use `rg` or direct source reads for exact text, recent edits, and parser gaps. Treat the graph as a navigation aid; verify behavior and line references against the current working tree.
- Keep machine-specific MCP executable paths and allowed-root settings in local Codex configuration; do not commit absolute paths tied to one developer's installation.

## Exercise Movement Generator Working Principles

- Default to correcting reconstructed motion for clear, anatomically plausible execution even when the result is less faithful to the source pose. Preserve exercise identity, full phases, timing intent, asymmetry where required, and supported/inferred evidence provenance; do not weaken physical or playback validation to achieve the correction.
- Treat inference as the normal reconstruction method for geometry, support and motion that a single camera cannot determine. Preserve the distinction between observed evidence and inferred hypotheses; validate the resulting movement physically and in playback rather than requiring unobservable metric source geometry or presenting estimates as observations.
- For sustained movement-generation work, keep one concise task-local current-state handoff and read it before resuming or delegating. Record each movement's current artifact and source authority, verified passed stages, failed or rejected approaches, remaining blocker, owner, and next decisive action; link to detailed receipts rather than copying logs. Update it when a decision changes, and verify live state before acting. Reuse valid source, reconstruction, and passing checks; repeat a stage only when new evidence shows it is necessary. Judge progress by accepted, visually verified movements, not by isolated gate passes or investigation count.
- Optimize for the highest practical movement quality across the widest possible range of exercises, with the shortest time and fewest attempts needed to produce a genuinely usable result. Evaluate speed and quality together; neither faster rejection nor a higher automated acceptance count is sufficient evidence of improvement.
- Prefer generic fixes to shared logic over exercise-name branches, hardcoded poses, camera-specific assumptions, or per-exercise tuning. Derive constraints from observed motion, support contacts, and explicit requirements. Distinguish clip-specific evidence from reusable logic, and introduce exceptions only when the exercise actually requires different behavior.
- Start with the actual source, generated artifact, rendered playback, failure evidence, and stage timings. Identify the owning failure layer before changing code or launching another expensive attempt. Do not repeatedly regenerate to compensate for a reproducible processing or validation bug.
- Keep both test additions and test runs to the minimum that provides meaningful confidence. Reuse existing coverage and add a focused regression only for a concrete failure or material risk that is not already covered. Avoid duplicate tests, tests that merely mirror the implementation, and accumulating checks or rerunning passing checks without new evidence. Batch related changes and perform the smallest sufficient final verification.
- Use the agreed two-exercise test base for controlled iteration, reusing retained inputs and valid cached stages. Expand testing only to answer a specific unresolved generalization risk. A passing result for those two exercises is not proof that every exercise works.
- Measure bottlenecks and prioritize changes that reduce total time to a good result: avoid redundant model calls, repeated rendering, unnecessary solver work, and unbounded retries. Keep attempts bounded and inspect their evidence before deciding what to run next.
- Judge success from the actual production-rendered movement as well as appropriate automated checks. Inspect front, side and top views across the full movement phases and loop seam. Preserve legitimate articulation, motion range, support geometry, and temporal quality. Do not obtain acceptance by freezing valid motion, weakening validation to hide a defect, or tailoring a test to make a failing result pass. Report verified quality, runtime, and remaining limitations honestly.

## Build and Compilation

- Keep verification scoped to the change. Do not run broad or full Python test files/suites by default when a targeted test, parser check, or compile check covers the edited path.
- During active iteration, batch related edits and run verification once the user has settled the requested behavior or a natural implementation checkpoint has been reached. Do not start a build or compile after every individual tweak.
- If the user changes a value or requests another closely related adjustment while verification is pending, incorporate the adjustment and verify the final combined state rather than treating each intermediate state as a separate build checkpoint.
- A final scoped verification is still required before reporting the implementation complete; batching changes delays verification but does not remove it.
- For `exercise_motion_pkg` changes, prefer the smallest relevant `pytest -k ...` subset plus `python -m py_compile` for edited Python files. Run `tests/test_exercise_motion_pkg.py` in full only when explicitly requested or when the change is broad enough that focused tests cannot give meaningful coverage.
- If a focused test failure suggests wider fallout, fix the specific issue and rerun the focused test first; ask before escalating to long-running broad suites unless the user has already requested comprehensive verification.
- Run a build when changes can affect app binaries or compilation outputs, including:
  - Kotlin/Java source files
  - Android resources (`res/`), manifests, or Gradle build scripts
  - Dependency/version/configuration changes
  - Generated code inputs (e.g., Room entities/DAOs, KSP-related sources)
- A build is NOT required for non-runtime/non-compilation changes only, such as:
  - Documentation (`*.md`), comments-only edits, or planning notes
  - Pure formatting/text changes that do not alter code/resource semantics
- Prefer the fastest sufficient verification command first (to keep iteration fast). Request only the owning app task; Gradle builds required `shared` dependencies transitively:
  - Kotlin/Java-only changes limited to mobile: `./gradlew :mobile:compileDebugKotlin`
  - Kotlin/Java-only changes limited to Wear: `./gradlew :wearos:compileDebugKotlin`
  - Shared Kotlin/Java changes used by only one app path: compile that affected app with `./gradlew :mobile:compileDebugKotlin` or `./gradlew :wearos:compileDebugKotlin`
  - Kotlin/Java changes affecting both apps, including shared changes consumed by both: `./gradlew :mobile:compileDebugKotlin :wearos:compileDebugKotlin`
  - Mobile app changes affecting resources/manifests/packaging: `./gradlew :mobile:assembleDebug`
  - Wear app changes affecting resources/manifests/packaging: `./gradlew :wearos:assembleDebug`
  - Changes affecting both apps' resources/manifests/packaging: `./gradlew :mobile:assembleDebug :wearos:assembleDebug`
- Do not add `--parallel` or `--build-cache` routinely because both are already enabled in `gradle.properties`. Add command-line overrides only when intentionally differing from the project defaults.
- Keep the Gradle daemon warm across an active editing session; do not stop it between ordinary verification runs.
- Use full builds (`./gradlew :mobile:build` or `./gradlew build`) only when explicitly requested, for release-critical validation, or when changes span multiple modules with potential integration impact.
- For specific modules, prefer debug variants before full build:
  - `./gradlew :module:compileDebugKotlin` (code-only)
  - `./gradlew :module:assembleDebug` (code + resources/manifest)
- If a fast-path command fails or is inconclusive, escalate to the next level (compile -> assemble -> full build).
- If compilation errors are found, fix them immediately before proceeding with other tasks or reporting completion.
- Do not leave code in a broken or uncompilable state. All code changes must result in a successfully compiling project.
- Check for both Kotlin and Java compilation errors, as well as resource and manifest errors.
- If build errors persist after attempts to fix them, clearly report the specific errors and their locations to the user rather than leaving the code in a broken state.
- If Gradle fails with `gradle-*.zip.lck (Access is denied)`, rerun the same Gradle command with escalated permissions so wrapper lock access is available.
- Use `read_lints` tool to check for linter errors after code changes and address any issues found.
