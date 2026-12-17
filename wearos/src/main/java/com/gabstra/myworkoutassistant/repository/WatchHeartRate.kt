package com.gabstra.myworkoutassistant.repository

import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener2
import android.hardware.SensorManager
import java.io.Closeable
import kotlinx.coroutines.CompletableDeferred

/** Copy the framework-owned event before returning it to Android. Never round the recording. */
internal data class WatchReading(
    val timestampNs: Long,
    val accuracy: Int,
    val bpm: Float,
    val y: Float,
    val z: Float,
)

/**
 * The live BPM listener already requests every change with zero latency. Motion can join
 * that exact sensor without another platform callback. Never start a faster listener for
 * recording alone, or substitute another provider for the Android sensor.
 */
internal object WatchHeartRate {
    private val sources = mutableMapOf<Sensor, Source>()

    internal class Subscription(
        private val detach: () -> Unit,
        val flush: () -> CompletableDeferred<Unit>?,
    ) : Closeable {
        override fun close() = detach()
    }

    @Synchronized
    fun listen(
        manager: SensorManager,
        sensor: Sensor,
        recording: Boolean = false,
        receive: (WatchReading) -> Unit,
    ): Subscription? {
        val shareable = sensor.reportingMode == Sensor.REPORTING_MODE_ON_CHANGE && sensor.minDelay == 0
        val current = if (shareable) sources[sensor] else null
        if (recording && current == null) return null
        val source = current ?: Source(manager, sensor).also {
            if (!manager.registerListener(it, sensor, SensorManager.SENSOR_DELAY_FASTEST)) return null
            if (shareable) sources[sensor] = it
        }
        // Deliver to the recording queue before waking the live flow. Copy on subscription,
        // not on every sensor callback.
        source.listeners = if (recording) listOf(receive) + source.listeners else source.listeners + receive
        // Android delivers the current value when an on-change listener joins. Mirror
        // that behavior only within this live registration, preserving its timestamp.
        source.last?.let(receive)
        return Subscription(
            detach = {
                synchronized(this) {
                    if (receive !in source.listeners) return@synchronized
                    source.listeners -= receive
                    if (source.listeners.isEmpty()) {
                        sources.remove(sensor, source)
                        source.manager.unregisterListener(source, sensor)
                    }
                }
            },
            flush = source::flush,
        )
    }

    private class Source(val manager: SensorManager, val sensor: Sensor) : SensorEventListener2 {
        var listeners = emptyList<(WatchReading) -> Unit>()
        var last: WatchReading? = null
        private val completions = ArrayDeque<CompletableDeferred<Unit>>()

        override fun onSensorChanged(event: SensorEvent) {
            if (event.sensor != sensor) return
            val reading = WatchReading(
                event.timestamp, event.accuracy, event.values[0],
                event.values.getOrElse(1) { 0f }, event.values.getOrElse(2) { 0f }
            )
            val targets = synchronized(WatchHeartRate) {
                last = reading
                listeners
            }
            targets.forEach { it(reading) }
        }

        // Motion requests and platform acknowledgements both run on the main looper.
        fun flush(): CompletableDeferred<Unit>? {
            if (!manager.flush(this)) return null
            return CompletableDeferred<Unit>().also(completions::addLast)
        }

        override fun onFlushCompleted(sensor: Sensor) {
            if (sensor == this.sensor) completions.removeFirstOrNull()?.complete(Unit)
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
    }
}
