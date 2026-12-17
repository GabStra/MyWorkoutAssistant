package com.gabstra.myworkoutassistant.reps

import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Raw acceleration uses magnitude minus a slow gravity baseline. Gravity-free acceleration
 * instead needs a signed projection: magnitude alone can never cross a negative threshold.
 * Both paths use the same three-sample smoothing and timing rules.
 * A rep is one concentric peak above +threshold followed by an eccentric valley below
 * -threshold. Thresholds adapt to the last counted peak so soft and hard sets both register.
 *
 * Pure Kotlin only: no Android dependencies.
 */
class RepDetector(
    /** False when the input is LINEAR_ACCELERATION (gravity already removed by the platform). */
    private val subtractGravity: Boolean = true,
) {

    var reps: Int = 0
        private set

    private var axisX = 0f
    private var axisY = 0f
    private var axisZ = 0f
    private var gravityBaseline = Float.NaN
    private var lastTimestampNs = 0L

    /** Decaying magnitude of the last counted concentric peak; drives the adaptive threshold. */
    private var recentPeak = 0f

    private class MovingAverage {
        private val window = FloatArray(3)
        private var index = 0
        private var count = 0

        fun add(value: Float): Float {
            window[index] = value
            index = (index + 1) % window.size
            if (count < window.size) count++
            var sum = 0f
            for (i in 0 until count) sum += window[i]
            return sum / count
        }

        fun reset() {
            count = 0
            index = 0
        }
    }

    private val smoothX = MovingAverage()
    private val smoothY = MovingAverage()
    private val smoothZ = MovingAverage()

    private var peakTimestampNs = NO_TIMESTAMP
    private var peakMagnitude = 0f
    private var lastRepTimestampNs = NO_TIMESTAMP

    fun addSample(timestampNs: Long, ax: Float, ay: Float, az: Float) {
        val dt = (timestampNs - lastTimestampNs).coerceAtLeast(0L) / 1e9f
        lastTimestampNs = timestampNs
        if (dt > 0f) {
            recentPeak -= recentPeak * min(1f, dt / PEAK_DECAY_S)
        }

        val threshold = max(MIN_THRESHOLD, ADAPTIVE_FACTOR * recentPeak)
        val smoothed = if (subtractGravity) {
            val magnitude = sqrt(ax * ax + ay * ay + az * az)
            if (gravityBaseline.isNaN()) {
                gravityBaseline = magnitude
            } else if (dt > 0f) {
                gravityBaseline += (1f - exp(-dt / BASELINE_TAU_S)) * (magnitude - gravityBaseline)
            }
            smoothX.add(magnitude - gravityBaseline)
        } else {
            signedAcceleration(ax, ay, az, threshold)
        }

        if (peakTimestampNs == NO_TIMESTAMP) {
            if (smoothed > threshold) {
                peakTimestampNs = timestampNs
                peakMagnitude = smoothed
            }
            return
        }

        if (smoothed > peakMagnitude) peakMagnitude = smoothed
        val pairDurationNs = timestampNs - peakTimestampNs

        when {
            smoothed < -threshold -> {
                // Refractory is measured between rep completions (valleys), not from peak to
                // valley: a 3 Hz cycle lands its valley only ~167 ms after its peak.
                if (pairDurationNs <= MAX_PEAK_TO_VALLEY_NS &&
                    (lastRepTimestampNs == NO_TIMESTAMP ||
                        timestampNs - lastRepTimestampNs >= REFRACTORY_NS)
                ) {
                    reps++
                    lastRepTimestampNs = timestampNs
                    recentPeak = max(recentPeak, peakMagnitude)
                }
                peakTimestampNs = NO_TIMESTAMP
            }

            pairDurationNs > MAX_PEAK_TO_VALLEY_NS -> peakTimestampNs = NO_TIMESTAMP
        }
    }

    // Smooth before choosing an axis so an isolated off-axis reading cannot lock the
    // detector onto the wrong direction. Keep the sign through the return stroke and
    // allow the next push to establish a new direction as wrist orientation changes.
    private fun signedAcceleration(ax: Float, ay: Float, az: Float, threshold: Float): Float {
        val x = smoothX.add(ax)
        val y = smoothY.add(ay)
        val z = smoothZ.add(az)
        val projection = x * axisX + y * axisY + z * axisZ
        if (peakTimestampNs != NO_TIMESTAMP || projection < -threshold) return projection
        val magnitude = sqrt(x * x + y * y + z * z)
        if (magnitude > threshold) {
            axisX = x / magnitude
            axisY = y / magnitude
            axisZ = z / magnitude
        }
        return magnitude
    }

    fun reset() {
        reps = 0
        axisX = 0f
        axisY = 0f
        axisZ = 0f
        gravityBaseline = Float.NaN
        lastTimestampNs = 0L
        recentPeak = 0f
        smoothX.reset()
        smoothY.reset()
        smoothZ.reset()
        peakTimestampNs = NO_TIMESTAMP
        peakMagnitude = 0f
        lastRepTimestampNs = NO_TIMESTAMP
    }

    private companion object {
        const val NO_TIMESTAMP = Long.MIN_VALUE

        /** Time constant of the gravity estimate (the "~2 s running baseline"). */
        const val BASELINE_TAU_S = 2f

        /** Floor threshold in m/s²; the adaptive term can only raise it. */
        const val MIN_THRESHOLD = 1.5f
        const val ADAPTIVE_FACTOR = 0.4f

        /** Lets the adaptive threshold fall back after a hard set. */
        const val PEAK_DECAY_S = 10f

        const val MAX_PEAK_TO_VALLEY_NS = 2_500_000_000L
        const val REFRACTORY_NS = 300_000_000L
    }
}
