package com.gabstra.myworkoutassistant.repository

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener2
import android.os.SystemClock
import android.hardware.SensorManager
import android.util.Log
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** One sensor as the watch exposes it to a third-party app. */
data class SensorInventoryEntry(
    val name: String,
    val vendor: String,
    val type: Int,
    val stringType: String,
    val minDelayUs: Int,
    val maxDelayUs: Int,
    val maxRange: Float,
    val resolution: Float,
    val powerMa: Float,
    val fifoMaxEventCount: Int,
    val fifoReservedEventCount: Int,
    val isWakeUp: Boolean,
    val highestDirectReportRateLevel: Int,
) {
    val maxRateHz: Int get() = if (minDelayUs > 0) 1_000_000 / minDelayUs else 0
}

class MotionSensorRepository(
    context: Context
) {
    private val sensorManager = context.applicationContext.getSystemService(Context.SENSOR_SERVICE) as SensorManager

    private val androidSensorTypeByMotionType = mapOf(
        MotionSensorType.ACCELEROMETER to Sensor.TYPE_ACCELEROMETER,
        MotionSensorType.GYROSCOPE to Sensor.TYPE_GYROSCOPE,
        MotionSensorType.ROTATION_VECTOR to Sensor.TYPE_ROTATION_VECTOR,
        MotionSensorType.HEART_RATE to Sensor.TYPE_HEART_RATE,
        MotionSensorType.STEP_COUNTER to Sensor.TYPE_STEP_COUNTER,
        MotionSensorType.GRAVITY to Sensor.TYPE_GRAVITY,
        MotionSensorType.LINEAR_ACCELERATION to Sensor.TYPE_LINEAR_ACCELERATION,
        MotionSensorType.PRESSURE to Sensor.TYPE_PRESSURE
    )

    fun availableSensors(): Set<MotionSensorType> =
        androidSensorTypeByMotionType
            .filterValues { sensorManager.getDefaultSensor(it) != null }
            .keys

    /** Sensors rep/phase analysis depends on; capture without them produces no usable motion data. */
    fun hasCoreSensors(): Boolean = CORE_SENSOR_TYPES.all {
        sensorManager.getDefaultSensor(androidSensorTypeByMotionType.getValue(it)) != null
    }

    fun observedSensors(config: MotionCaptureSensorConfig): Set<MotionSensorType> =
        config.enabledSensors.toSet() intersect availableSensors()

    /**
     * True when at least one sensor requested by [config] is exposed by this watch. Callers use
     * this before creating a capture session so an empty registration can never be reported as a
     * successfully started recording.
     */
    fun canCapture(config: MotionCaptureSensorConfig): Boolean = observedSensors(config).isNotEmpty()

    /**
     * Everything the watch exposes through the public SensorManager, including Samsung vendor
     * sensors and their required permissions. Logged once per process so the gated set is visible.
     */
    fun inventory(): List<SensorInventoryEntry> =
        sensorManager.getSensorList(Sensor.TYPE_ALL)
            .map { sensor ->
                SensorInventoryEntry(
                    name = sensor.name,
                    vendor = sensor.vendor,
                    type = sensor.type,
                    stringType = runCatching { sensor.stringType }.getOrDefault(""),
                    minDelayUs = sensor.minDelay,
                    maxDelayUs = sensor.maxDelay,
                    maxRange = sensor.maximumRange,
                    resolution = sensor.resolution,
                    powerMa = sensor.power,
                    fifoMaxEventCount = sensor.fifoMaxEventCount,
                    fifoReservedEventCount = sensor.fifoReservedEventCount,
                    isWakeUp = sensor.isWakeUpSensor,
                    highestDirectReportRateLevel = runCatching {
                        sensor.highestDirectReportRateLevel
                    }.getOrDefault(0),
                )
            }
            .sortedBy { it.type }

    fun logInventory(tag: String = "MotionSensors") {
        val entries = inventory()
        Log.i(tag, "sensor inventory: ${entries.size} sensors")
        entries.forEach { entry ->
            val rate = if (entry.maxRateHz > 0) "${entry.maxRateHz}Hz" else "on-change"
            Log.i(
                tag,
                "  type=${entry.type} ${entry.stringType} \"${entry.name}\" vendor=${entry.vendor} " +
                    "maxRate=$rate fifo=${entry.fifoMaxEventCount} " +
                    "wakeUp=${entry.isWakeUp} direct=${entry.highestDirectReportRateLevel}"
            )
        }
    }

    internal fun register(
        config: MotionCaptureSensorConfig,
        onSample: (MotionSensorSample) -> Unit,
    ): MotionRegistration {
        val sensors = observedSensors(config).mapNotNull { type ->
            sensorManager.getDefaultSensor(androidSensorTypeByMotionType.getValue(type))?.let { type to it }
        }
        val registration = MotionRegistration(sensorManager, onSample)
        val periodUs = if (config.sampleRateHz > 0) 1_000_000 / config.sampleRateHz else 0
        try {
            // Prefer a successfully registered linear sensor, not merely an advertised one.
            for ((type, sensor) in sensors.sortedByDescending { it.first == MotionSensorType.LINEAR_ACCELERATION }) {
                registration.register(type, sensor, maxOf(periodUs, sensor.minDelay))
            }
        } catch (error: Throwable) {
            registration.close()
            throw error
        }
        return registration
    }

    companion object {
        private val CORE_SENSOR_TYPES = setOf(
            MotionSensorType.ACCELEROMETER,
            MotionSensorType.GYROSCOPE,
            MotionSensorType.ROTATION_VECTOR
        )
    }
}

private fun motionBatchLatencyUs(
    type: MotionSensorType,
    detector: MotionSensorType?,
    periodUs: Int,
    fifoCapacity: Int,
    activeSet: Boolean,
): Int {
    if (periodUs <= 0 || fifoCapacity < 2) return 0
    val target = when (type) {
        detector -> if (activeSet) 100_000 else 0
        MotionSensorType.ACCELEROMETER, MotionSensorType.GYROSCOPE,
        MotionSensorType.ROTATION_VECTOR, MotionSensorType.GRAVITY,
        MotionSensorType.LINEAR_ACCELERATION -> 200_000
        MotionSensorType.PRESSURE -> 500_000
        else -> return 0
    }
    return minOf(target.toLong(), periodUs.toLong() * fifoCapacity).toInt()
}

// Anchor once: callback time includes FIFO delay and jitter, and cannot identify the sample.
private class MotionSampleClock(
    private val epochMs: Long,
    private val elapsedNs: Long,
) {
    fun epochAt(eventNs: Long): Long = epochMs + Math.floorDiv(eventNs - elapsedNs, 1_000_000L)
}

/** The default SensorManager callback looper is main. Flush requests are serialized by the owner. */
internal class MotionRegistration(
    private val manager: SensorManager,
    private val onSample: (MotionSensorSample) -> Unit,
) : SensorEventListener2 {
    private val clock = MotionSampleClock(System.currentTimeMillis(), SystemClock.elapsedRealtimeNanos())
    private val types = mutableMapOf<Int, MotionSensorType>()
    private var maxLatencyUs = 0
    private var waitingFor = mutableSetOf<Int>()
    private var pendingFlush: CompletableDeferred<Unit>? = null
    private var flushUnavailable = false
    private var heartRate: WatchHeartRate.Subscription? = null
    private var detectorSensor: Sensor? = null
    private var detectorPeriodUs = 0
    private var detectorLatencyUs = 0
    private var detectorListener: SensorEventListener2? = null
    private var lastDetectorTimestamp = Long.MIN_VALUE
    val detectorType: MotionSensorType? get() = detectorSensor?.let { types[it.type] }
    val maxBatchLatencyMs: Int get() = (maxOf(maxLatencyUs, detectorLatencyUs) + 999) / 1_000

    fun register(type: MotionSensorType, sensor: Sensor, periodUs: Int) {
        if (type == MotionSensorType.HEART_RATE) {
            heartRate = WatchHeartRate.listen(manager, sensor, recording = true) { reading ->
                onSample(
                    MotionSensorSample(
                        sensorType = type,
                        epochTimeMs = clock.epochAt(reading.timestampNs),
                        elapsedRealtimeNanos = reading.timestampNs,
                        accuracy = reading.accuracy,
                        x = reading.bpm, y = reading.y, z = reading.z,
                    )
                )
            }
            if (heartRate != null) return
        }
        val detector = detectorSensor == null &&
            (type == MotionSensorType.LINEAR_ACCELERATION || type == MotionSensorType.ACCELEROMETER)
        val listener = if (detector) newDetectorListener() else this
        var latency = motionBatchLatencyUs(
            type, if (detector) type else detectorType, periodUs, sensor.fifoMaxEventCount, activeSet = false
        )
        if (!manager.registerListener(listener, sensor, periodUs, latency)) {
            if (latency == 0 || !manager.registerListener(listener, sensor, periodUs, 0)) {
                Log.e("MotionSensors", "Registration failed for $type")
                return
            }
            latency = 0
        }
        types[sensor.type] = type
        if (detector) {
            detectorSensor = sensor
            detectorPeriodUs = periodUs
            detectorListener = listener
        } else {
            maxLatencyUs = maxOf(maxLatencyUs, latency)
        }
        Log.i("MotionSensors", "register $type: period=${periodUs}us batch=${latency}us")
    }

    private fun newDetectorListener() = object : SensorEventListener2 by this {}

    /** Switch only the detector, after flushing the old set. Android rejects duplicate
     * registrations on one listener. Subscribe the replacement before retiring the old one. */
    fun setActiveSet(active: Boolean) {
        val sensor = detectorSensor ?: return
        val type = detectorType ?: return
        val latency = motionBatchLatencyUs(type, type, detectorPeriodUs, sensor.fifoMaxEventCount, active)
        if (latency == detectorLatencyUs) return
        val replacement = newDetectorListener()
        if (!manager.registerListener(replacement, sensor, detectorPeriodUs, latency)) {
            Log.w("MotionSensors", "Could not switch $type to batch=${latency}us")
            return
        }
        manager.unregisterListener(checkNotNull(detectorListener), sensor)
        detectorListener = replacement
        detectorLatencyUs = latency
        Log.i("MotionSensors", "switch $type: period=${detectorPeriodUs}us batch=${latency}us")
    }

    override fun onSensorChanged(event: SensorEvent) {
        val type = types[event.sensor.type] ?: return
        if (type == detectorType) {
            if (event.timestamp <= lastDetectorTimestamp) return
            lastDetectorTimestamp = event.timestamp
        }
        val values = event.values
        onSample(
            MotionSensorSample(
                sensorType = type,
                epochTimeMs = clock.epochAt(event.timestamp),
                elapsedRealtimeNanos = event.timestamp,
                accuracy = event.accuracy,
                x = values.getOrElse(0) { 0f },
                y = values.getOrElse(1) { 0f },
                z = values.getOrElse(2) { 0f },
                w = if (type == MotionSensorType.ROTATION_VECTOR) values.getOrNull(3) else null,
            )
        )
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    override fun onFlushCompleted(sensor: Sensor) {
        if (waitingFor.remove(sensor.type) && waitingFor.isEmpty()) pendingFlush?.complete(Unit)
    }

    suspend fun flush() = withContext(Dispatchers.Main.immediate) {
        if (maxBatchLatencyMs == 0) return@withContext
        val fallbackMs = maxBatchLatencyMs + 50L
        if (flushUnavailable) {
            delay(fallbackMs)
            return@withContext
        }
        val done = CompletableDeferred<Unit>()
        pendingFlush = done
        waitingFor = types.keys.toMutableSet()
        try {
            val streamsFlushed = types.keys.all { it == detectorSensor?.type } ||
                requestFlush(this@MotionRegistration)
            val detectorFlushed = detectorListener?.let { requestFlush(it) } ?: true
            val sharedHeartRate = heartRate
            val heartRateDone = sharedHeartRate?.let { subscription ->
                try {
                    subscription.flush()
                } catch (error: RuntimeException) {
                    Log.w("MotionSensors", "Cannot flush heart rate", error)
                    null
                }
            }
            if (!streamsFlushed || !detectorFlushed || (sharedHeartRate != null && heartRateDone == null)) {
                flushUnavailable = true
                delay(fallbackMs)
            } else if (withTimeoutOrNull(fallbackMs + 500L) {
                    heartRateDone?.await()
                    done.await()
                } == null
            ) {
                // Don't let a late completion acknowledge a subsequent flush.
                flushUnavailable = true
            }
            if (flushUnavailable) Log.w("MotionSensors", "FIFO flush unavailable; waiting out latency instead")
        } finally {
            pendingFlush = null
            waitingFor.clear()
        }
    }

    private fun requestFlush(listener: SensorEventListener2): Boolean = try {
        manager.flush(listener)
    } catch (error: RuntimeException) {
        Log.w("MotionSensors", "Cannot flush sensor listener", error)
        false
    }

    fun close() {
        heartRate?.close()
        heartRate = null
        detectorListener?.let { manager.unregisterListener(it) }
        manager.unregisterListener(this)
    }
}
