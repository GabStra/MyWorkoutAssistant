# Exercise movement generator • start here

Follow the failing artifact back to its producer. Match the exercise, candidate, interval and skeleton digest before comparing two decisions.

| Question | Read first |
|---|---|
| Which process owns the next action, wait, retry or cache key? | [Plan to playback](exercise_motion_flow.md) |
| What must stay identical, and which measurements used simulated costs? | [Retained pair and regression checks](exercise_motion_baselines.md) |
| Which dependency can change safely first? | [Risks and incremental refactoring order](exercise_motion_refactoring.md) |

**Current state** belongs to the run owner in the local `build/exercise_motion/<run>/HANDOFF.md`. For the December overlap investigation, use `jen2-overlap-o87UitBn`. Check the latest entry and actual receipts before resuming. This guide grants no authority to restart, repair or publish. [Earlier throughput design](exercise_motion_throughput_handoff_design.md) is historical context.

## Trace callers in Codex

On this Ubuntu checkout, the project-local Codex configuration starts CodeGraph against the **repository root**. Use `codegraph_explore` with a question such as “Who calls run_staged_bake_wave_manifest?” Confirm the CLI and service callers against live source. The root index includes tests. Its watcher updates while the server runs. If the tool is missing, check `codex mcp get codegraph` and start a fresh session. Check `CODEGRAPH_TELEMETRY=0 codegraph status .` for the root index. Use the separate refresh below for PowerShell or a scoped coverage check.

## Refresh the motion mirror and PowerShell inventory

From the checkout root on Linux, use the project interpreter, CodeGraph 1.6.7 and PowerShell 7. The [refresh script](../scripts/motion_navigation/index.py) creates or synchronizes a private mirror in ignored build output. No agent installation, Git hook, background watcher or global configuration is needed. After switching branches, editing sources or cleaning build output, rerun the first command. Only edit the original files.

```bash
.venv-linux/bin/python scripts/motion_navigation/index.py
.venv-linux/bin/python scripts/motion_navigation/index.py --check
export CODEGRAPH_TELEMETRY=0
graph=build/motion-navigation/source
codegraph callers run_staged_bake_wave_manifest -p "$graph"
codegraph callers SkeletonMotionPreview -p "$graph"
.venv-linux/bin/python scripts/motion_navigation/measure.py
```

For PowerShell, look up definitions and call sites by command name. Read the original file at the reported line. The [native parser](../scripts/motion_navigation/commands.ps1) does not execute the scripts.

```bash
pwsh -NoProfile -Command '
  (Get-Content -Raw build/motion-navigation/powershell.json | ConvertFrom-Json).commands |
    Where-Object command -eq Publish-StagedBakeQueueRequest |
    Format-Table file,line,caller,definition'
```

At `594d395aa`, the mirror covers 236 Python files, the standalone mesh JavaScript and 12 Kotlin files. The PowerShell inventory covers 17 scripts/modules, 278 definitions and 59 command sites without static names. Scope is the generator package, motion and movement scripts, named supporting scripts, renderer and selected app consumers. See `PATTERNS` for the exact boundary. Tests, other app paths, generated HTML, external libraries, services and retained artifacts are outside this graph.

- **Freshness.** Both modes compare the SQLite file hashes and PowerShell inventory against live SHA-256 values, then recheck the checkout. The five required calls are CLI main and service execution → manifest handler, supervisor launch → queue publisher, and mobile and Wear wrappers → shared renderer. A graph status check alone only sees the mirror. If validation fails, inspect the named source, parser diagnostics or intentional rename. After a tool upgrade check the SQLite schema. For a damaged graph, run `CODEGRAPH_TELEMETRY=0 codegraph index build/motion-navigation/source` and refresh once. If still inconsistent use live source. Leave the October 6 `.codebase-memory` snapshot alone.
- **Coverage.** File coverage does not guarantee edge coverage. PowerShell callers are nearest lexical functions, including nested script blocks. Resolve dynamic calls, dot-sourcing, worker messages, embedded JavaScript and artifact handoffs in source. Distinguish imports from calls in Kotlin. CodeGraph reported no cycles even though [stage_cache](../exercise_motion_pkg/stage_cache.py#L217) imports [fit_runtime](../exercise_motion_pkg/fit_runtime.py#L14) locally and the reverse import is eager. Use the [AST measurement](../scripts/motion_navigation/measure.py) for package imports and confirm actual use before extracting code.
