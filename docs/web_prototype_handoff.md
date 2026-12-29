# Web prototype handoff (paused 29 December 2026)

A website version of the workout app for devices that cannot install it. Code: `web-prototype/`. Original
plan: `docs/web_client_plan.md` (written before the prototype; this file is newer where they differ).

## Resume

    ./web-prototype/resume.sh          # build, then serve on http://localhost:8000
    WORKOUT_BACKUP=<backup.json> ./web-prototype/resume.sh test

Needs the Java and Gradle setup the apps use, Python 3, and for tests Node and Google Chrome. Tests use a
backup exported from the phone app. The last run used
`.codex/history_library_recovery_20261109/backup_recovered_library_and_plan_20261109.json`, which is not in git.

### The build depends on uncommitted app changes

The site compiles sources from `shared/` and `motion-renderer/`. When this was committed, the working tree
held uncommitted changes to the app, and **the build fails on the committed app code alone** (checked against
`cf9afa12a`: `copyShared` cannot find code in `WorkoutProgressionService.kt`). Files the site reads that had
uncommitted changes, all under `shared/src/main/java/com/gabstra/myworkoutassistant/shared/`:

- `workout/progression/WorkoutProgressionService.kt`
- `utils/DoubleProgressionHelper.kt`
- `workoutcomponents/Exercise.kt`
- `Utils.kt`

Commit that app work (it may need other changed files to compile) before relying on a clean checkout. If a
later edit to the app moves the code the build cuts out, `copyShared` or `copyRenderer` fails and names the
missing text; update the markers in `web-prototype/build.gradle.kts`.

## Done

- Workouts by plan, one set at a time with rest, timed sets, supersets, set list, summary and history.
- Loads, warm-ups, calibration and auto-regulation from the app's own Kotlin.
- 3D movement view with the app's mesh and equipment ("Add movement files" for files not in the backup).
- Offline use, backup import, results export.
- Watch, phone and desktop layouts.

## Checks at pause

- `screens.mjs` 63 passed, `spacing.mjs` 60 passed, `engine.mjs` 11 passed, no page errors.
- Java and web load calculations matched for 72 exercises; 3D geometry matched on the 12 latest movements.
  These parity runs were not repeated at pause; see `web-prototype/README.md` for the commands.

## Next

1. **Approved, not started:** web sessions should count toward retry and deload. The app's rules are in
   `shared/.../workout/persistence/WorkoutPersistenceCoordinator.kt` (success and failure counters). Reuse
   them; on the web the inputs are read in `facade/Engine.kt` from the backup's `ExerciseInfos`
   (`site/data.js`), and nothing updates them after a web session.
2. **Approved, not started:** keep a calibrated load for the next session. It now changes only the running one
   (`calibratedWeight` in `facade/Engine.kt`).
3. Not decided: a server with a login and database (where to host it); importing web results into the phone
   app (changes app code); plan and exercise editing; running, cycling power targets, time-in-zone.

Do not publish the site without the owner's agreement.

## Devices and sensors

- **Galaxy Watch7, Samsung Browser:** works. No heart rate or cycling power (the browser requests no
  Bluetooth permission, and the web cannot read the watch's sensor). Screen wake lock held past 60 s. Motion
  stops with the screen off. GPS allowed (approximate only), no fix indoors.
- **Watch quirks:** pages are laid out at 2x (`style.css` zooms back). After a change, bump `CACHE` in
  `site/sw.js` and reload twice.
- **Heart rate strap and power meter:** simulated only, never tried on real hardware. No Web Bluetooth in
  Safari.
- **Amazfit Bip Max:** no browser found. A Zepp OS app was discussed and put off.

## Testing on a device

    adb -s <device> reverse tcp:8000 tcp:8000

then open `http://localhost:8000` on it. The device must be unlocked by its owner. The watch still holds a
copy of the backup in Samsung Browser; "Remove backup" on the start screen deletes it.
