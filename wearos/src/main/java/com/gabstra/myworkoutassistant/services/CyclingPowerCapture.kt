package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerReading
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType

/** Transport timestamps and optional values survive the existing MCF3 capture/sync codec. */
internal fun CyclingPowerReading.toMotionSample() = MotionSensorSample(
    sensorType = MotionSensorType.CYCLING_POWER,
    epochTimeMs = epochTimeMs,
    elapsedRealtimeNanos = elapsedRealtimeNanos,
    accuracy = 0, // BLE CPS has no Android SensorManager accuracy field.
    x = measurement.watts.toFloat(),
    y = cadenceRpm ?: Float.NaN,
    z = measurement.leftBalancePercent ?: Float.NaN,
    source = MotionSampleSource.BLE_CYCLING_POWER,
)
