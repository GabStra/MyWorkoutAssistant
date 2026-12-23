package com.gabstra.myworkoutassistant.shared.motion

import java.util.Locale
/** Presentation-safe classification shared by the phone catalog and detail screens. */
fun MotionCaptureSessionEntity.isFreeformSession(): Boolean =
    runCatching {
        MotionCaptureJson.sensorConfigFromJson(sensorConfigJson).freeform == true
    }.getOrDefault(false)

fun MotionCaptureSessionRecord.isFreeformSession(): Boolean =
    sensorConfig.freeform == true

/** A freeform stopwatch time as `mm:ss.t`, or `h:mm:ss.t` from one hour. */
fun formatStopwatchRecord(millis: Long): String {
    val tenths = millis / 100
    val seconds = tenths / 10
    val minutesAndSeconds =
        String.format(Locale.ROOT, "%02d:%02d.%d", seconds / 60 % 60, seconds % 60, tenths % 10)
    return if (seconds >= 3600) "${seconds / 3600}:$minutesAndSeconds" else minutesAndSeconds
}
