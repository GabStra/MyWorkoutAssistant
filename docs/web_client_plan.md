# Website plan

Status: proposal, 2026-12-29. Nothing is implemented.

## Goal

One website, opened by its address, that works on any device with a capable browser. Nothing to install.

## Which devices a web app can reach

| Device | Web client | Notes |
|---|---|---|
| iPhone, iPad | Yes | No Web Bluetooth in Safari, so no chest-strap heart rate. No Health Connect or HealthKit. |
| Android phone or tablet that can't take the APK | Yes | Web Bluetooth heart rate is possible in Chrome. |
| Apple Watch | **No** | No Safari app. Links from Messages or Mail open a limited view that reportedly can't sign in or fill forms. Third-party browser apps exist but are untested for this. |
| Wear OS watch | Only with a browser | Tested on a Galaxy Watch7 with Samsung Browser 6.0 from the Play Store; it ships with no browser. See "Found on the watch". |
| Other watches (Garmin, Fitbit, Tizen and so on) | Not planned | Each needs its own check. None is verified. |

So this plan covers **phones, tablets, computers, and watches that have a browser**. An Apple Watch needs a native watchOS app, which is a separate project (see the end).

## Recommendation

A responsive website that runs the existing Kotlin workout logic, compiled to JavaScript, under a new HTML interface. It caches its files so a page already visited still opens without a connection.

| Option | Verdict | Reason |
|---|---|---|
| Kotlin Multiplatform core + Kotlin/JS + TypeScript UI | **Recommended** | One implementation of progression, loading and validation. Works offline. |
| Rewrite the logic in TypeScript | Rejected | Two copies of exact calculations that will drift. Breaks the shared-ownership rule in `AGENTS.md`. |
| JVM server runs the logic, browser only displays | Rejected | A workout would depend on gym connectivity and a server you have to host. |
| Compose Multiplatform for web | Not now | The current screens are Android-specific, and canvas rendering needs a newer browser. |

## First release

In: pick a workout from the plan, run weight, bodyweight, timed and rest sets, supersets, load suggestions, edit actual reps and load, resume after the page is closed, send results back to the phone.

Out: plan editing, insights and LLM features, exercise movement playback, GPS running and cycling, heart rate, Health Connect, profile management.

## What makes this hard

Measured in `shared/src/main` (308 Kotlin files). The counts overlap.

| Dependency | Files | Work |
|---|---|---|
| `java.*` (UUID, `java.time` and others) | 201 | Replace with multiplatform types. |
| Gson | 47 | Keep Gson on Android at first. Add a second codec for the web and test that both agree. |
| Room | 48 | Keep Room on Android. Web stores its own records in IndexedDB. Entities that carry Room annotations need separating or mapping. |
| `android.*` | 29 | Leave in the Android module. |

- `WorkoutViewModel` is about 5,500 lines and mixes session logic with Android and Compose state. The logic the web needs has to be moved out of it.
- Only port what the first release calls, not the whole module.
- **Sync contract:** `shared/build.gradle.kts` hashes `shared/src/main/java/**` to decide whether phone and watch are compatible. Moving code to a new source set silently drops it from that hash unless the include pattern changes in the same commit.

## Getting data in and out

No server exists today. The prototype keeps data in each browser separately. **Seeing the same data on every device needs accounts and a hosted store**, which is still to be decided. The file exchange below is the fallback without one.

1. The phone exports a **web package** for one profile: plan, workouts, equipment and the history needed for load suggestions.
2. The web app imports the file and works offline.
3. The web app exports the results, and the phone imports them.

Rules:

- Build the package from an explicit list of fields. Don't reuse `FullBackup`: it can carry the remote API key (`remoteApiKey`) and sensor recordings.
- `WorkoutHistoryImportService` validates well but isn't enough as it stands. It takes only workout and set histories, so rest history and session progression would be lost. It also requires `USER_IMPORTED`, which the app treats as manually entered. Web sessions need their own origin and import path.
- Importing the same results twice must change nothing.

Automatic sync needs an account or pairing code plus a small hosted store.

## Phases

Each phase ends with a check. Don't start the next one until it passes.

| # | Work | Done when |
|---|---|---|
| 0 | Spike: compile one progression path (`DoubleProgressionHelper`, plate calculation) to JS and run it on a real iPhone. | JS results match the Android unit tests. Bundle size is recorded. |
| 1 | New multiplatform `core` module: models, equipment, sets, progression, validation. Android keeps using it. | Existing shared tests pass, both apps compile, the sync hash covers the moved files. |
| 2 | Session engine extracted from `WorkoutViewModel`. | The same recorded workout gives the same states and results on JVM and JS. |
| 3 | Web package export and results import on the phone. | Round-trip test, including a repeated import. |
| 4 | Website: workout runner, IndexedDB, service worker. | A full workout runs in airplane mode on iPhone and survives closing the tab. |
| 5 | Hosting over HTTPS, rest alerts. | Opens by its address on the target devices. |

Phase 0 decides whether the approach holds. Phases 1 and 2 are most of the work.

## Browser risks to test early

- **Lost data:** Safari can delete script-written storage after seven days of browser use without a visit. Without installation this applies to iPhone and iPad users. Keep a server copy, or at least offer an export after every workout.
- **Screen off:** assume rest timers can't alert while the screen is locked. Compute timers from timestamps and hold a screen wake lock. Test wake lock on each browser.
- **Alerts:** sound needs a prior tap, and vibration support on iOS is unverified.

## Sensor data in the browser

Researched from documentation on 2026-12-29. Nothing has been tested on a device. All of it needs HTTPS, and permission or device pairing must start from a tap.

| Data | Android (Chrome) | iPhone, iPad (Safari) |
|---|---|---|
| Heart rate from a BLE strap (standard service `0x180D`) | Yes, Web Bluetooth | No. Only through a third-party browser or extension (Bluefy, WebBLE). |
| Cycling power meter (`0x1818`) | Yes, Web Bluetooth | Same as above |
| Phone accelerometer and gyroscope | Yes, `DeviceMotionEvent` | Yes, after `DeviceMotionEvent.requestPermission()` |
| GPS | Yes, Geolocation API | Yes, Geolocation API |
| Step counter, barometer | No web API relied on | No web API |
| Heart rate from Health Connect or HealthKit | No web API | No web API |

Limits:

- Assume every stream stops when the screen locks or the app goes to the background. Hold a wake lock, and record gaps instead of filling them. This is the first thing to test.
- The motion sensors are the **phone's**. The watch app's motion capture and rep estimation expect wrist data, so phone data isn't a substitute unless the phone is strapped to the wrist or the equipment, which would need its own validation.
- Polar-specific streams that the apps read through the Polar SDK would have to be reimplemented over Web Bluetooth. Only the standard heart rate service is cheap.

Suggested order, after the first release: BLE heart rate on Android, then cycling power, then GPS. Leave motion capture out.

Phase 0 addition: a test page that shows strap heart rate and motion samples, and logs what happens when the screen locks.

Sources: [Web Bluetooth support](https://caniuse.com/web-bluetooth), [motion permission](https://developer.mozilla.org/en-US/docs/Web/API/DeviceMotionEvent/requestPermission_static), [Bluefy](https://apps.apple.com/app/id1492822055).

## Found on the watch

Galaxy Watch7 (SM-L310), Samsung Browser 6.0, 2026-12-29, served over wireless debugging.

- Pages are laid out at twice the screen width and shrunk to half size. Viewport settings don't change it; CSS `zoom` does.
- The number keypad has no decimal key and hides the point (62.5 shows as 625). Watch screens use − and + buttons.
- The workout page, real taps, offline reload and motion readings work.
- Motion stops and the wake lock is released when the screen turns off.
- Not tested: wake lock holding past the screen timeout, GPS, Bluetooth devices, sound and vibration.

## Before starting

- `shared` has uncommitted changes. Commit them before moving files.
- Confirm the target devices. If an Apple Watch is essential, the web client doesn't solve it.

## Apple Watch, if needed

A native watchOS app in Swift, reusing the core through a Kotlin/Native framework (the phase 1 module would add that target). It needs a Mac with Xcode, and distributing it beyond your own short-lived test installs needs a paid Apple developer account. Plan it separately.

## Sources

- [WebKit storage policy updates](https://webkit.org/?p=14403)
- [WebKit bug 237350: home screen web app data removed after 7 days](https://bugs.webkit.org/show_bug.cgi?id=237350)
- [Watch browsing limits](https://www.popsci.com/diy/browse-web-on-apple-watch/)
- [Web Bluetooth in Safari](https://www.testmuai.com/web-technologies/web-bluetooth-safari/)
- [Room 3.0 web support, alpha](https://android-developers.googleblog.com/2026/03/room-30-modernizing-room.html) (an alternative to separate web storage once it is stable)
