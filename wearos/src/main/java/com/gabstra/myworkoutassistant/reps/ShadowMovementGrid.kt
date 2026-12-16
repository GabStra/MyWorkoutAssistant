package com.gabstra.myworkoutassistant.reps

import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType.*
import kotlin.math.sqrt

/** Surrogate path length, not a reconstruction of metric wrist position. */
internal object ShadowMovementGrid {
    const val SAMPLE_MS = 50L
    private const val REFERENCE_RATE = 1.4
    private const val PATH_STEP = 0.14

    val scales = mapOf(
        GYROSCOPE to 0.5f, LINEAR_ACCELERATION to 1.5f, ACCELEROMETER to 4f,
        GRAVITY to 4f, ROTATION_VECTOR to 0.2f, PRESSURE to 0.08f
    )

    /** Integrate movement, not time. Angular velocity scales with playback speed,
     * linear acceleration with speed squared. Smooth over a neighborhood of the
     * path so a slow negative, reversal or hold is not a new repetition. */
    fun resample(
        data: Map<MotionSensorType, List<FloatArray>>, start: Long, size: Int
    ): Pair<Map<MotionSensorType, List<FloatArray>>, LongArray>? {
        val speed = movementRate(data, size)
        val (progress, local) = smoothProgress(speed)
        val count = (progress.last() / PATH_STEP).toInt()
        if (count !in 40..8000) return null
        val times = LongArray(count)
        val positions = DoubleArray(count)
        val factors = DoubleArray(count)
        var i = 1
        for (k in 0 until count) {
            val d = (k + 0.5) * PATH_STEP
            while (i < size - 1 && progress[i] < d) i++
            val f = (d - progress[i - 1]) / (progress[i] - progress[i - 1])
            positions[k] = i - 1 + f
            times[k] = start + (positions[k] * SAMPLE_MS).toLong()
            factors[k] = (local[i] / REFERENCE_RATE).coerceIn(0.1, 8.0)
        }
        val axes = data.mapValues { (type, group) ->
            group.mapIndexed { index, axis ->
                val gravity = if (type == ACCELEROMETER) data[GRAVITY]?.get(index) else null
                val values = FloatArray(count) { k ->
                    val j = positions[k].toInt().coerceIn(0, size - 2)
                    val f = (positions[k] - j).toFloat()
                    val v = axis[j] + (axis[j + 1] - axis[j]) * f
                    val factor = factors[k].toFloat()
                    when {
                        type == GYROSCOPE -> v / factor
                        type == LINEAR_ACCELERATION -> v / (factor * factor)
                        gravity != null -> {
                            val g = gravity[j] + (gravity[j + 1] - gravity[j]) * f
                            g + (v - g) / (factor * factor)
                        }
                        else -> v
                    }
                }
                FloatArray(count) { k ->
                    if (k == 0 || k == count - 1) values[k] else (values[k - 1] + 2 * values[k] + values[k + 1]) / 4
                }
            }
        }
        return axes to times
    }

    private fun movementRate(data: Map<MotionSensorType, List<FloatArray>>, size: Int): DoubleArray {
        val gyroScale = scales.getValue(GYROSCOPE).toDouble()
        val linearScale = scales.getValue(LINEAR_ACCELERATION).toDouble()
        val gyro = data[GYROSCOPE]
        val linear = data[LINEAR_ACCELERATION]
        val pose = data[GRAVITY] ?: data[ROTATION_VECTOR] ?: data[ACCELEROMETER]
        val speed = DoubleArray(size)
        for (i in 1 until size) {
            val turn = gyro?.let { sqrt(it.sumOf { a -> a[i].toDouble() * a[i] }) * gyroScale }
                ?: sqrt(pose.orEmpty().sumOf { a ->
                    val change = (a[i] - a[i - 1]).toDouble()
                    change * change
                }) * 8
            val travel = linear?.let { sqrt(sqrt(it.sumOf { a -> a[i].toDouble() * a[i] }) * linearScale) }
            val rate = if (travel == null || travel < 0.08 && turn > 0.2) turn else travel
            speed[i] = if (rate < 0.08) 0.0 else rate
        }
        return speed
    }

    private fun smoothProgress(speed: DoubleArray): Pair<DoubleArray, DoubleArray> {
        val size = speed.size
        val distance = DoubleArray(size)
        for (i in 1 until size) distance[i] = distance[i - 1] + speed[i] * SAMPLE_MS / 1000
        // Reparameterize by local typical movement rate, retaining dwell within a stroke.
        var lo = 1
        var hi = 1
        var power = 0.0
        val progress = DoubleArray(size)
        val local = DoubleArray(size)
        for (k in 1 until size) {
            val d = distance[k]
            while (hi < size && distance[hi] <= d + 4.0) {
                power += speed[hi] * speed[hi]
                hi++
            }
            while (lo < hi && distance[lo] < d - 4.0) {
                power -= speed[lo] * speed[lo]
                lo++
            }
            val scale = power * SAMPLE_MS / 1000 / (distance[hi - 1] - distance[lo - 1]).coerceAtLeast(0.001)
            local[k] = scale
            if (speed[k] > 0.0) {
                progress[k] = progress[k - 1] + (0.75 * scale + 0.25 * speed[k]) * SAMPLE_MS / 1000
            } else progress[k] = progress[k - 1]
        }
        return progress to local
    }
}
