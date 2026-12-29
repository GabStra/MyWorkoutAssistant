# Linux (Ubuntu) development setup

Ported from Windows on 2026-12-18. Verified items are marked **[verified]**; everything else is untested.

## Python / movement generator
- Interpreter: `.venv-linux/bin/python` (project + FECO deps). Scripts are PowerShell (`pwsh` is at `~/.local/bin/pwsh`).
- Focused Linux tests **[verified, 114 passed / 22 skipped]**:
  ```bash
  .venv-linux/bin/python -m pytest -q tests/test_docker_nvidia_passthrough.py tests/test_linux_llama_server_ownership.py \
    tests/test_linux_motion_wrapper_lock.py tests/test_linux_warm_worker_gpu_args.py tests/test_motion_preflight_body_model.py \
    tests/test_gvhmr_runner.py tests/test_llama_mmproj_device_selection.py tests/test_motion_docker_health.py tests/test_coupled_solver_execution.py
  ```
- Linux launcher pieces: `scripts/motion_posix_supervisor.py` (process group tied to launcher), per-launcher lock, psutil-based llama listener ownership checks, workout-plan wrapper default port **18761**.

## Vision (llama.cpp)
See `tools/llama.cpp/README-LINUX.md`. CUDA build, RTX 4070 SUPER (~65 tok/s) and Tesla P40 (~33 tok/s); both serve vision. Models live in `work/local-models/Qwen3.5-9B-Q6_K`. Override with `EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND`. The P40 can host the projector (`--mmproj-device CUDA1`) if the RTX is shared with another service.

## GVHMR (Docker)
Image `myworkoutassistant/gvhmr:torch2.3-cu121`. The NVIDIA container runtime is not configured, so use the opt-in direct-device mode (no daemon changes):
```bash
EXERCISE_MOTION_DOCKER_NVIDIA_MODE=devices .venv-linux/bin/python -m exercise_motion_pkg.cli gvhmr-run \
  --input-video work/retained/ohp/source.mp4 --output-root work/retained/ohp/gvhmr-run \
  --logs-dir work/retained/ohp/gvhmr-logs --gpus device=0 --timeout-seconds 1200
```
**[verified]** 57 frames in ~48-55 s on the RTX, outputs owned by UID 1000. Other env vars: `EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE`, `EXERCISE_MOTION_GVHMR_LAZY_START`.

## Android
Toolchain lives outside the repo at `../android-tools/{jdk,sdk}` (JDK 21, SDK); `local.properties` points `sdk.dir` there.
```bash
export JAVA_HOME=$PWD/../android-tools/jdk ANDROID_HOME=$PWD/../android-tools/sdk
./gradlew :mobile:compileDebugKotlin :wearos:compileDebugKotlin
```
**[verified]** `:mobile:assembleDebug`, `:mobile:assembleDebugAndroidTest`, and `:wearos:assembleDebug` succeed (APKs in `mobile/build/outputs/apk/debug/`, `wearos/build/outputs/apk/debug/`). `:shared:testDebugUnitTest`: 794 of 795 pass (only the stale migration test fails).
(`adb` is in `$ANDROID_HOME/platform-tools`.) The first run downloads many dependencies; keep the daemon warm.

Emulators & paired cross-device E2E (CPU/KVM only, keeping both GPUs free):
```bash
$ANDROID_HOME/emulator/emulator -avd MWA_Phone_API35 -port 5554 -gpu swiftshader_indirect -no-window -no-audio -no-boot-anim
$ANDROID_HOME/emulator/emulator -avd MWA_Wear_API35 -port 5556 -gpu swiftshader_indirect -no-window -no-audio -no-boot-anim
$ANDROID_HOME/platform-tools/adb -s emulator-5554 forward tcp:5601 tcp:5601
```
Run `pwsh -NoProfile -File scripts/run_cross_device_alarm_e2e.ps1 ...` from the repo root with `$ANDROID_HOME/platform-tools` on `PATH` (Gradle runs in cwd). Note: on migrated Windows AVDs, `MWA_Phone_API35` prompted once for host `adbkey.pub` (`Always allow from this computer`); Wear OS pairing reports `Peer:[...,true,true]` on both sides once `tcp:5601` is forwarded; uninstall Windows-signed `com.gabstra.myworkoutassistant.debug` / `.test` on first Linux deploy (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`); and grant `adb -s <watch-serial> shell appops set com.gabstra.myworkoutassistant.debug WRITE_SETTINGS allow` after a fresh install/clear so the rotation-lock prompt does not block UI tests.

**[verified]** Paired `MWA_Phone_API35` <-> `MWA_Wear_API35` cross-device E2E (`scripts/run_cross_device_alarm_e2e.ps1`, CPU/KVM `-gpu swiftshader_indirect`, `tcp:5601` pairing): `PhoneAlarmSyncPreparationTest` (`0.498s`) -> Data Layer `workout_store.json` sync (`Alarm Trigger Workout`) -> `PhoneToWearScheduledAlarmTriggerE2ETest#syncedPhoneSchedule_triggersWearAlarmUi` (`172.444s`) all passed (`Cross-device alarm E2E completed successfully.`). Pre-existing unrelated test/UI mismatch: `WearOpenPhoneAppE2ETest.kt:19` seeds `birthDateYear = LocalDate.now().year` (`userAge = 0`), whereas `WorkoutSelectionScreen.kt:841` only renders `"Open phone app"` when `userAge == currentYear`.

**Troubleshooting a paired MWA sync timeout.** If the phone sees the watch and repeatedly times out on the first handshake, check both Google Play Services data layers before changing the app or resetting the pair. Use the actual emulator serials.

```bash
for device in emulator-5554 emulator-5556; do
    adb -s "$device" shell getprop ro.boot.qemu.avd_name
    adb -s "$device" shell am broadcast -a com.google.android.gms.wearable.EMULATOR --es operation get-pairing-status
    adb -s "$device" shell dumpsys activity service WearableService | grep -E 'nodeId +from +seqId|^ +[a-f0-9]+ +null +[0-9]+ |last sent sync seqId'
done
```

Compare the same node ID on both devices after a fresh write. In a controlled read-only MWA run, both peers reported connected while each sender's local sequence number was behind the position already recorded by the receiver. An isolated DataClient probe reproduced missing writes in both directions. Delivery resumed after each sender passed the recorded position. Reconnecting alone did not resolve it. Read-only emulator changes disappear at shutdown, so check again on a fresh boot.

A later failure in `measure_recurring_sync_ui.ps1` about missing intermediate progress is a separate check. Compare the first and final acknowledged progress times with the applied `SyncFrame` entries. On a fast local bridge the final receipt can arrive before the intermediate display delay expires. Check both instrumentation results and the UI measurement separately.

Repo hygiene: `tools/`, `work/`, and `.codex-attachments/` are in `.gitignore`. The two submodules (`third_party/GVHMR`, `third_party/UniDepth`) were checked out with CRLF and show pure line-ending noise until local submodule config matches the parent repo (writes only git config, never working-tree files):
```bash
git -C third_party/GVHMR config core.autocrlf input
git -C third_party/UniDepth config core.autocrlf input
```

## Known state of the movement solver (OHP smoke clip)
**Root cause found and fixed (shared code):** `contact_interpolation._solve_interpolated_contact_leg` repaired sub-tolerance contact over-reach only if *every* sample in the queried batch was repairable. A sample 0.3 mm over reach was repaired when sampled alone, but marked invalid (raw pre-IK geometry, up to 32 mm different) when queried together with an unrepairable one (3 mm over). The solver's sparse-row finite-difference Jacobians (small batches) therefore disagreed with dense admission (full batch): model error about 1500, trust region collapsed to 1e-9, no progress. Repairability is now per sample; validation limits are unchanged. Regression: `tests/test_contact_reach_conditioning.py::test_contact_leg_repair_is_independent_of_batch_composition` (fails without the fix).

Replay of the retained request (`work/retained/ohp-bake/`): before the fix, 4891 violated rows, worst margin -72 mm, no progress (`solver-deadline-replay-8workers`); after, 362 -> 144 rows, worst -0.14 mm, steady merit decrease 0.023 -> 0.0021 with model error ~6e-4 (`solver-replay-batchfix`, max_nfev 60, 488 s; `solver-replay-nfev250`, max_nfev 250, 774 s). Still `bounded_solver_failure` (iteration budget exhausted, convergence sub-linear); infeasibility is not proven. Cursors 7.5 and 8.5 are genuinely beyond the 3 mm reach limit at the initial point and need the hip/pose to move. Next step: investigate the slow tail (likely the left-knee immutable articulation vs reach rows) or grant a larger budget with evidence.

Earlier hypotheses ruled out: the source ankle target is flat (2e-13 m) and legs are not near lock-out (max knee interior angle 173 deg).
Unrelated pre-existing failing tests: `tests/test_rig_playback.py` (5), `tests/test_anatomical_structure.py` (1), `tests/test_coupled_trajectory_initialization.py` (2), `tests/test_final_pose_contact_ik_jacobian.py` (1), `tests/test_exercise_library_deepseek_model.py` (syntax error at collection), and Android `CompletionRecoveryMigrationTest` (lists migrations only to 78; DB is v80).
The source clip also fades to black and is a smoke fixture only (`work/retained/README.md`).

## Port status
| Item | Status |
|---|---|
| Python env, Linux launchers, Docker GVHMR, llama.cpp b13435 | done, verified |
| Vision model (`Qwen4-35B-A3B-UD-IQ4_XS` symlinked) | done, verified: Dual-GPU (`CUDA0,CUDA1`, `--split-mode layer --tensor-split 11,23 --mmproj-device CUDA0` + `ngram-mod`) hits **58.0 tok/s** text / **55.9 tok/s** vision JSON (`8.1 GiB` RTX 4070 SUPER, `12.9 GiB` Tesla P40); GVHMR-safe override documented in `tools/llama.cpp/README-LINUX.md`; `tests/test_qwen4_llama_defaults.py` (3 pass) |
| Solver batch-dependence fix + `solver-replay-long45` diagnosis | done, verified: `solver-replay-long45` exited 0 in `2194.7s` (`bounded_solver_failure`, `stopReason: bounded_restoration_without_feasible_checkpoint`, `nfev: 897` evaluation budget exhausted, `minimumHardMargin: -0.0747` on `immutable_articulation:left_knee`). Not a Linux-port bug. |
| Windows-only launcher paths (adb/emulator/gradlew/aapt suffixes, `-WindowStyle`, `C:\` defaults, taskkill, qemu lookup) | fixed via `scripts/platform_common.ps1`, `motion_platform.ps1`, `android_environment.ps1`; tests in `tests/test_linux_launcher_portability.py` (17 pass) |
| `render_wear_previews.ps1` | done, verified: ported `gradlew`, process-group lifecycle (`setsid`/`kill`), and `jstack` detection to Linux; `pwsh` AST parse clean; `tests/test_render_wear_previews_portability.py` (3 pass) |
| `workout_generator_pkg/planner_context.py` f-string; ffmpeg `-vsync`; `mcp<2` | fixed; 6 `mcp`/`planner_context` test files re-run (**44 passed**); 9 `ffmpeg`-affected files re-run (**269 passed, 28 failed** on mock-ffmpeg/contract assertions, 11 skipped) |
| FECO | preflight passes (CPU, no download) |
| Android unit tests | mobile 381/381 pass; wearos 732/742 (10 pre-existing WorkManager Robolectric init failures); shared 794/795 (1 pre-existing stale migration test) |
| Wear / cross-device E2E | **[verified]** `emulator` `37.3.10` + paired AVDs `MWA_Phone_API35` & `MWA_Wear_API35` boot under `/dev/kvm` with `-gpu swiftshader_indirect` (both GPUs stay idle) and pair over `adb -s emulator-5554 forward tcp:5601 tcp:5601` (`Peer:[...,true,true]`). **Fixed** boot-poll bug in `run_cross_device_{open_phone_app,alarm,resume_discard,sync}_e2e.ps1` and `run_wear_e2e.ps1` (`if (Get-DeviceKind $newDevice.Serial -ne $deviceKind)`), plus `WaitForExit` inline `if` syntax and pre-installing Wear APKs before starting the 20s phone observer in `run_cross_device_open_phone_app_e2e.ps1`; `tests/test_linux_launcher_portability.py` (**27 passed**). Paired `scripts/run_cross_device_alarm_e2e.ps1` passed end-to-end (`PhoneAlarmSyncPreparationTest` `0.498s` -> Data Layer sync -> `PhoneToWearScheduledAlarmTriggerE2ETest` `172.444s`). Note: `WearOpenPhoneAppE2ETest.kt:19` has a pre-existing `birthDateYear = LocalDate.now().year` vs `WorkoutSelectionScreen.kt:841` `userAge == currentYear` mismatch. |
| Repo hygiene | Added `tools/`, `work/`, `.codex-attachments/` to `.gitignore` (no tracked files affected). `third_party/GVHMR` (196 files) and `third_party/UniDepth` (192 files) had CRLF-only diffs (`diff --ignore-cr-at-eol --stat` empty); silenced via local `core.autocrlf=input` in each submodule config without touching working-tree files. |
| Full pytest suite | triaged `work/bench/suite/*.out` (743 files: 511 pass/skip-only, 230 fail/error, 2 timeouts). Breakdown: 17 missing `.scratch`/`build` fixtures, 198 pre-existing schema/contract/assertion drift, 15 Linux-port (fixed). 239 skips audited (all legitimate). Timeouts: `test_shared_llama_server` (1 test waits >420s ceiling), `test_exercise_motion_pkg` (large suite >420s). |
