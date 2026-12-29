# Website prototype

A browser version of the workout screens, following [the web client plan](../docs/web_client_plan.md). Open a full backup
exported from the phone app (it is read in the browser and not uploaded), or try the demo.

Screens: workouts by plan, exercise list, one set at a time with rest, timed and endurance sets, supersets, summary,
history and the 3D movement view. Results stay in the browser and can be exported; importing them into the phone app is
not built. Editing plans and exercises, history chat, cycling power and running are not on the web.

Movements from the generator can also be added as files on the Movements screen; one replaces an older movement of the
same name. Loads are pre-filled from the plan, not from last session's progression. Equipment shows in a movement only if the
movement carries it.

The build compiles `DoubleProgressionHelper`, `PlateCalculator` and `SimpleSet` from `shared` (without `@JvmStatic`,
plus `OneRM` and `Double.round` from `Utils.kt`) and the body, floor, camera and light code from `motion-renderer`.
Only the drawing is written for the web. `shim*/` and `motion/shim*/` stand in for JVM and Android types. Nothing
outside this folder is modified.

## Build and run

From the repository root:

```bash
sh ./gradlew -p web-prototype site
```

```bash
python3 -m http.server 8000 -d web-prototype/site
```

Open <http://localhost:8000>.

## On a phone

It is a website: open the address in a browser, with nothing to install. Sensors and offline use need HTTPS or `localhost`.

- **Android:** connect by USB with debugging on, run `adb reverse tcp:8000 tcp:8000`, then open `http://localhost:8000` in Chrome.
- **Wear OS watch:** needs a browser (tested with Samsung Browser). Connect with wireless debugging and use the same `adb reverse` command.
- **iPhone:** the `site` folder has to be hosted on an HTTPS address. It is a static folder.

## Check that JavaScript matches the JVM

```bash
sh ./gradlew -q -p web-prototype parityJvm > /tmp/jvm.txt
```

```bash
node -e 'import("./web-prototype/site/kotlin/web-prototype.mjs").then(m => process.stdout.write(m.parityOutput()))' | diff /tmp/jvm.txt - && echo identical
```

The 3D body, against a folder of movement JSON files (empty folder for the Java output):

```bash
sh ./gradlew -q -p web-prototype motionParityJvm --args="/path/to/movements /path/to/java-output"
```

```bash
node web-prototype/parity/motion.mjs /path/to/movements /path/to/java-output
```

## Workout calculations and sensors

Today's loads, warm-ups and calibration sets come from the app's own Kotlin, compiled at build time (`facade/Engine.kt`
and the copy task in `build.gradle.kts`). Compare the Java and web results for a set of inputs (one JSON per line):

    sh ./gradlew -p web-prototype engineParityJvm --args="<inputs.jsonl> <java.jsonl>"
    node web-prototype/parity/engine.mjs <web.jsonl> <java.jsonl>

Not the same as the watch app: a calibration result changes only the running session, not the stored workout; a finished
web session feeds the next one's starting values but not the success and failure counts behind retry and deload; history
is re-applied by a simplified copy of the app's rule (`shim/History.kt`).

Heart rate and power come from Bluetooth sensors (tested with a simulated strap only). On the Galaxy Watch7, Samsung
Browser requests no Bluetooth permission and the web has no access to the watch's own sensor, so it shows no heart rate.
Its screen wake lock held past the 60 s timeout. Motion readings stop when the screen is off.

## Tests and resuming

`./web-prototype/resume.sh` builds and serves the site; `resume.sh test` runs `tests/*.mjs` (needs `WORKOUT_BACKUP`).
State, limits and next steps: `../docs/web_prototype_handoff.md`.
