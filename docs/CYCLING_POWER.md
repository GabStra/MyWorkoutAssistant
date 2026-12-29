# Bluetooth cycling power

## Scope and setup

Wear **Settings → Cycling power (BLE) → Find power meter** selects one standard
Bluetooth Cycling Power peripheral for freeform recordings and programmed workouts.
On the phone, select a meter in **Settings → Cycling power meter**. Each device
stores its own selection. In the phone workout editor, enable **Connect cycling
power meter** and sync the workout to the watch if it will run there. The device
running the workout attempts to connect during preparation and records received
samples in workout history. Connection failure does not block the workout; use
the connection status to retry. It is
independent of the existing watch/Samsung/Polar/WHOOP heart-rate selection and
does not create/delete OS bonds. Forget removes only this feature's watch-local
selection. Nearby devices permission and enabled Bluetooth are required (location
permission for scanning on Android 11).

In the exercise editor, optionally enter a minimum and maximum power in watts.
During that exercise's sets, both workout screens display the range and whether
the latest reported power is below, inside, or above it. This is an instantaneous
reading, not a smoothed value or a control command to the pedals. Empty bounds
mean no target. Targets are attached to the workout's exercise prescription.

For Favero Assioma DUO, activate and configure the pedals using the Favero app,
set the correct crank length and perform the manufacturer's first-installation
calibration. Wake the pedals and disconnect competing Bluetooth consumers before
scanning. Use the default combined Bluetooth channel, **not dual-channel L/R**:
this app connects to one peripheral and never doubles or sums the reported power.
The selection is snapshotted for the recording; changing settings does not switch
the meter mid-session.

The freeform and programmed workout screens show watts, cadence (rpm) and left balance (%), when
present. Missing cadence/balance is unknown, not zero. Power is **not heart rate**
and is not used by the HR calorie estimate. This implementation does not add
ANT+, vendor cycling dynamics, firmware updates, or calibration/control-point
writes. Update both apps before syncing new power
recordings to the phone.

## Transport and storage contract

- Discover standard service `0x1818`; subscribe to measurement `0x2A63` through
  CCCD `0x2902`. Stream readiness follows descriptor acknowledgement and an actual
  valid notification, never merely a GATT connection.
- Signed little-endian watts; optional balance uses half-percent units and is
  labelled left only when the measurement reference flag says left. Crank counter
  and event time are unsigned 16-bit, with time in 1/1024 s and rollover-aware
  cadence. Truncated optional fields invalidate the packet.
- Drop stale-GATT callbacks, clear stale readings, and reset cadence on reconnect.
  Connection timeout is 20 seconds, silence timeout 15 seconds, with at most three
  automatic retries (5/10/15-second delays) per connection request. Restart the
  recording for a fresh attempt after exhaustion. Zero watts is valid data.
- Existing MCF3 session chunks carry appended `CYCLING_POWER` sensor ordinal 8
  and `BLE_CYCLING_POWER` source ordinal 5. Existing ordinals are unchanged.
  `x=watts`, `y=cadence rpm or NaN`, `z=left balance percent or NaN`, `w=absent`.
  The existing capture writer, compressed export, phone transfer and Python loader
  consume these samples; no separate unsynced log or database migration.
- Recorded timestamps belong to the received notification. Preparation readings
  prove readiness but are not re-dated or recorded as new measurements.
- BLE addresses stay in the local selection, not sample payloads. Captured data
  identifies the generic CPS source; it does not persist a device serial/address.

## Evidence and limitations

Primary references:

- [Favero FAQ](https://cycling.favero.com/faq/): G020 explicitly lists Bluetooth
  power, cadence and dual-sided L/R balance; A020 describes the default mode and
  optional dual-channel setting; calibration/activation guidance is also provided.
- [Bluetooth Cycling Power Service 1.1](https://www.bluetooth.com/specifications/specs/cycling-power-service-1-1/)
- [Bluetooth Assigned Numbers](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Assigned_Numbers/out/en/index-en.html)
- [Bluetooth GATT Specification Supplement](https://btprodspecificationrefs.blob.core.windows.net/gatt-specification-supplement/GATT_Specification_Supplement.pdf),
  sections 3.75–3.75.3 (2026-09-09 edition).

Tests use standard-format synthetic frames, not captures from the user's pedals.
An emulator and unit-test GATT doubles cannot establish radio compatibility,
actual pedal pairing or a real disconnect/reconnect. Physical verification needs
an updated BLE-capable Wear device, charged/activated Assioma DUO in default
combined mode, permissions, and a ride/spin with a known comparison power/cadence
display. Phone sync verification additionally needs a connected phone.

## One-time 20-minute FTP assessment

Import [the 55-minute template](../workout_templates/FTP-20.json) as a workout plan with the updated phone and watch. Select the meter on the recording device and verify live watts before starting. The five timed steps are 15 minutes of progressive warm-up, a 5-minute hard effort, 10 minutes easy, a 20-minute evenly paced best effort, and 5 minutes easy. The assessment uses its own exercise and set. Other bike sessions do not trigger it.

The completion recap and phone history calculate a provisional estimate from stored power samples. The marked countdown must last 20 minutes. The estimate uses 95% of the time-weighted average watts during that effort, rounded once at the end. See the [FTP20 review](https://pubmed.ncbi.nlm.nih.gov/34304689/) for limitations. No power zones or profile thresholds are changed.

The calculation requires a normally completed workout, one marked timer, one uninterrupted segment, a positive mean and monotonic sample timestamps. To allow for Bluetooth notification timing, the observed span must be 1197–1201 seconds with no gap over five seconds. These are data-quality safeguards. Coasting at zero watts counts. Inadequate data yields an unavailable result. The app cannot verify maximal effort, calibration or the athlete's readiness.
