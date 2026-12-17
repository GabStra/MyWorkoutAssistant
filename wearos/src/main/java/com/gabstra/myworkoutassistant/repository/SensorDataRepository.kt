package com.gabstra.myworkoutassistant.repository

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorManager
import android.util.Log
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.callbackFlow
import kotlin.math.roundToInt

/**
 * Entry point for accessing heart rate data using Android's Sensor API.
 */
class SensorDataRepository(
    context: Context
) {
    private val sensorManager = context.applicationContext.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val heartBeatSensor: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_HEART_RATE)

    /**
     * Checks if the device has a heart rate sensor.
     */
    fun hasHeartRateCapability(): Boolean {
        return heartBeatSensor != null
    }

    /**
     * Returns a cold flow that registers a listener for heart beat data.
     * The flow will start to emit heart beat data when activated, and stop when cancelled.
     *
     * [callbackFlow] is used to bridge between a callback-based API and Kotlin flows.
     */
    @ExperimentalCoroutinesApi
    fun heartBeatMeasureFlow() = callbackFlow {
        if (heartBeatSensor == null) {
            Log.e("SensorDataRepository", "Heart beat sensor not available")
            close()
            return@callbackFlow
        }

        val subscription = WatchHeartRate.listen(sensorManager, heartBeatSensor) { reading ->
            trySendBlocking(MeasureMessageSensor.MeasureData(reading.bpm.roundToInt()))
        }
        if (subscription == null) {
            close(IllegalStateException("Heart rate sensor registration failed"))
            return@callbackFlow
        }
        awaitClose { subscription.close() }
    }
}

sealed class MeasureMessageSensor {
    class MeasureData(
        val bpm: Int,
        /** Beat-to-beat intervals in ms; non-empty only on the Samsung tracker path. */
        val ibiList: List<Int> = emptyList(),
        /** Per-interval quality flags aligned with [ibiList]; Samsung path only. */
        val ibiStatusList: List<Int> = emptyList(),
        /** Sensor-reported HR quality status; null on the stock sensor path. */
        val heartRateStatus: Int? = null,
        val timestampMs: Long = 0L,
    ) : MeasureMessageSensor()
}
