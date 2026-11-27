package com.gabstra.myworkoutassistant.shared.motion

/** Presentation-safe classification shared by the phone catalog and detail screens. */
fun MotionCaptureSessionEntity.isFreeformSession(): Boolean =
    runCatching {
        MotionCaptureJson.sensorConfigFromJson(sensorConfigJson).freeform == true
    }.getOrDefault(false)

fun MotionCaptureSessionRecord.isFreeformSession(): Boolean =
    sensorConfig.freeform == true
