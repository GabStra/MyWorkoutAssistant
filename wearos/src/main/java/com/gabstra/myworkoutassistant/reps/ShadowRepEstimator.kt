package com.gabstra.myworkoutassistant.reps

import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType.*
import kotlin.math.abs
import kotlin.math.sqrt

internal data class ShadowPrediction(
    val cycles: Int?,
    val estimate: Int?,
    val reason: String,
    val views: Map<String, Int> = emptyMap(),
    val sensors: String = "",
    val tilt: WristTilt? = null
)

internal data class WristTilt(val axis: Int, val low: Float, val high: Float) {
    val span get() = high - low
}

/** Watch-sized template matcher. Input contains no current target or confirmed rep count. */
internal object ShadowRepEstimator {
    private const val STEP = ShadowMovementGrid.SAMPLE_MS
    // Template width and peak distances below are in movement steps, not clock ticks.
    private const val WINDOW = 20
    private data class Run(val peaks: List<Int>, val period: Double, val score: Double)

    fun predict(
        samples: List<MotionSensorSample>, start: Long, end: Long,
        prior: Int?, perSide: Boolean, reliability: Map<String, Double>,
        priorTilts: List<WristTilt> = emptyList()
    ): ShadowPrediction {
        if (end - start !in 1000L..600000L) return ShadowPrediction(null, null, "window")
        val size = ((end - start) / STEP).toInt()
        val byType = samples.groupBy { it.sensorType }
        val aligned = ShadowMovementGrid.scales.mapNotNull { (type, scale) ->
            val rows = byType[type] ?: return@mapNotNull null
            align(rows, start, end, size, scale)?.let { type to it }
        }.toMap()
        val heart = byType[HEART_RATE].orEmpty().filter { it.x > 0 && it.x.isFinite() }
        val sensors = (aligned.keys + if (heart.isEmpty()) emptySet() else setOf(HEART_RATE))
            .joinToString("|") { it.name }
        if (aligned.keys.none { it != PRESSURE }) return ShadowPrediction(null, null, "coverage", sensors = sensors)
        val (axes, timestamps) = ShadowMovementGrid.resample(aligned, start, size)
            ?: return ShadowPrediction(null, null, "no_sequence", sensors = sensors)
        val views = mapOf(
            "combined" to axes.values.flatten(),
            "rotation" to axes[GYROSCOPE].orEmpty(),
            "translation" to axes[LINEAR_ACCELERATION].orEmpty(),
            "orientation" to axes[GRAVITY].orEmpty() + axes[ROTATION_VECTOR].orEmpty(),
            "acceleration" to axes[ACCELEROMETER].orEmpty()
        )
        val runs = views.mapNotNull { (name, signals) ->
            if (signals.isEmpty()) null else match(signals, timestamps, heart)?.let { name to it }
        }.toMap()
        val base = runs["combined"] ?: return ShadowPrediction(null, null, "no_sequence", sensors = sensors)
        val counts = runs.mapValues { it.value.peaks.size }
        val raw = base.peaks.size
        // When segmentation disagrees, select a count supported by other channels.
        // History only breaks ambiguity between observed candidates.
        val voted = counts.values.distinct().maxBy { candidate ->
            val support = counts.entries.sumOf { (name, value) ->
                (reliability[name] ?: 1.0) / (1.0 + abs(value - candidate))
            }
            val consistency = if (prior == null || perSide) 0.0 else 1.5 / (1 + abs(candidate - prior))
            support + consistency
        }
        val tilt = axes[GRAVITY]?.let { activeTilt(it, base) }
        val complete = tilt?.let { completeExcursions(axes.getValue(GRAVITY)[it.axis], it) }
        val count = complete ?: voted
        val recovered = if (prior != null && !perSide && abs(count - prior) >= 2 && tilt != null && axes.containsKey(GYROSCOPE)) {
            recoverPaused(axes.getValue(GRAVITY)[tilt.axis], axes.getValue(GYROSCOPE), base, tilt, priorTilts)
                ?.takeIf { abs(it - prior) < abs(count - prior) }
        } else null
        val paired = perSide && prior != null &&
            count >= prior * 1.6 && abs(count / 2 - prior) <= 2
        val sourcePeaks = base.peaks.map { ((timestamps[it] - start) / STEP).toInt() }
        val alternate = !perSide && prior != null && abs(2 * raw - prior) <= 1 &&
            abs(raw - prior) > 2 && count < 0.85 * prior && quietIntervals(aligned, sourcePeaks)
        return when {
            paired -> ShadowPrediction(count, count / 2,
                if (count % 2 == 0) "per_side" else "unpaired_stroke", counts, sensors, tilt)
            recovered != null -> ShadowPrediction(recovered, recovered, "paused_cycles", counts, sensors, tilt)
            alternate -> ShadowPrediction(raw, raw * 2, "inferred_alternation", counts, sensors, tilt)
            complete != null -> ShadowPrediction(count, count, "excursions", counts, sensors, tilt)
            else -> ShadowPrediction(count, count, "cycles", counts, sensors, tilt)
        }
    }

    private fun activeTilt(gravity: List<FloatArray>, run: Run): WristTilt? =
        gravity.mapIndexed { i, axis ->
            val active = axis.copyOfRange(run.peaks.first(), run.peaks.last()).apply { sort() }
            WristTilt(i, active[active.size / 20], active[19 * active.size / 20])
        }.maxBy { it.span }.takeIf { it.span >= 2.45f }

    /** Count end-to-end excursions directly when both ends of the set are at
     * the same resting orientation. This includes the first and last stroke even
     * when a whole template would extend beyond the recording. */
    private fun completeExcursions(axis: FloatArray, tilt: WristTilt): Int? {
        val margin = tilt.span * 0.15f
        val bottom = tilt.low + margin
        val top = tilt.high - margin
        val fromLow = axis.first() <= bottom && axis.last() <= bottom
        val fromHigh = axis.first() >= top && axis.last() >= top
        if (!fromLow && !fromHigh) return null
        var out = false
        var cycles = 0
        for (value in axis) {
            val reached = if (fromLow) value >= top else value <= bottom
            val returned = if (fromLow) value <= bottom else value >= top
            if (reached) out = true
            if (out && returned) {
                cycles++
                out = false
            }
        }
        return cycles.takeIf { it >= 4 }
    }

    /** A broken tempo can still have full excursions. Require two earlier matching ranges
     * and reject setup movements whose angular speed differs from the active run. */
    private fun recoverPaused(
        axis: FloatArray, gyro: List<FloatArray>, run: Run, tilt: WristTilt, previous: List<WristTilt>
    ): Int? {
        val spans = previous.filter {
            it.axis == tilt.axis && maxOf(abs(it.low - tilt.low), abs(it.high - tilt.high)) < it.span / 4
        }.map { it.span }.sorted()
        if (spans.size < 2) return null
        val direction = if (abs(tilt.low) > abs(tilt.high)) 1f else -1f
        val trace = FloatArray(axis.size) { direction * axis[it] }
        val excursion = 0.8f * spans[spans.size / 2]
        var low = trace.first()
        var top = 0
        var ascending = false
        val peaks = mutableListOf<Int>()
        for (i in trace.indices) {
            if (!ascending) {
                low = minOf(low, trace[i])
                if (trace[i] - low < excursion) continue
                top = i
                ascending = true
            }
            if (trace[i] > trace[top]) top = i
            if (trace[top] - trace[i] >= excursion) {
                peaks.add(top)
                ascending = false
                low = trace[i]
            }
        }
        val speeds = peaks.associateWith { peak ->
            (maxOf(0, peak - 6)..minOf(trace.lastIndex, peak + 6)).maxOf { i ->
                sqrt(gyro.sumOf { (it[i] * it[i]).toDouble() })
            }
        }
        val active = speeds.filterKeys { it in run.peaks.first()..run.peaks.last() }.values.sorted()
        if (active.size < 3) return null
        val typical = active[active.size / 2]
        var first = -1
        var last = -1
        var count = 0
        for ((peak, speed) in speeds) {
            if (speed !in 0.5 * typical..1.5 * typical) continue
            if (first < 0 || peak - last > 80) {
                if (peak > run.peaks.first() + run.period) break
                first = peak
                count = 0
            }
            count++
            last = peak
        }
        return count.takeIf { it >= 4 && last >= run.peaks.last() - run.period }
    }

    private fun align(
        rows: List<MotionSensorSample>, start: Long, end: Long, size: Int, scale: Float
    ): List<FloatArray>? {
        val type = rows.first().sensorType
        val dimensions = when (type) { PRESSURE -> 1; ROTATION_VECTOR -> 4; else -> 3 }
        val data = List(dimensions) { FloatArray(size) }
        var previous = start
        var position = 0
        var last: FloatArray? = null
        for (row in rows) {
            val t = row.epochTimeMs
            if (t < previous) continue
            val values = when (dimensions) {
                1 -> floatArrayOf(row.x)
                4 -> floatArrayOf(row.x, row.y, row.z, row.w ?: continue)
                else -> floatArrayOf(row.x, row.y, row.z)
            }
            if (values.any { !it.isFinite() }) continue
            if (t - previous > 1000L) return null
            val before = last ?: values
            if (dimensions == 4 && values.indices.sumOf { (values[it] * before[it]).toDouble() } < 0) {
                for (i in values.indices) values[i] = -values[i]
            }
            while (position < size && start + position * STEP <= t) {
                val f = (start + position * STEP - previous).toFloat() / (t - previous).coerceAtLeast(1)
                for (i in values.indices) data[i][position] = (before[i] + f * (values[i] - before[i])) / scale
                position++
            }
            previous = t
            last = values
        }
        if (end - previous > 1000 || position == 0) return null
        data.forEach { it.fill(it[position - 1], position) }
        return data
    }

    private fun quietIntervals(axes: Map<MotionSensorType, List<FloatArray>>, peaks: List<Int>): Boolean {
        val gyro = axes[GYROSCOPE] ?: return false
        val acceleration = axes[LINEAR_ACCELERATION] ?: return false
        val signals = gyro + acceleration
        val quiet = peaks.zipWithNext().count { (a, b) ->
            if (b <= a) return@count false
            val power = (a until b).map { i -> signals.sumOf { (it[i] * it[i]).toDouble() } }.sorted()
            val high = power[3 * power.size / 4]
            high > 0.01 && power[power.size / 4] < high / 16
        }
        return quiet >= 0.6 * (peaks.size - 1)
    }

    private fun match(signals: List<FloatArray>, timestamps: LongArray, heart: List<MotionSensorSample>): Run? {
        // Center each window independently. Use every other sample within a template
        // and cap anchor count so long setup periods cannot cause quadratic work.
        val n = signals.first().size - WINDOW + 1
        val width = signals.size * WINDOW / 2
        val vectors = FloatArray(n * width)
        val energy = FloatArray(n)
        for (i in 0 until n) {
            var offset = i * width
            for (axis in signals) {
                var mean = 0f
                for (j in 0 until WINDOW step 2) mean += axis[i + j]
                mean /= WINDOW / 2
                for (j in 0 until WINDOW step 2) {
                    val value = axis[i + j] - mean
                    vectors[offset++] = value
                    energy[i] += value * value
                }
            }
        }
        var best: Run? = null
        val similarity = FloatArray(n)
        for (anchor in 0 until n step maxOf(4, n / 120)) {
            if (energy[anchor] < 2) continue
            for (i in 0 until n) {
                var dot = 0f
                val left = anchor * width
                val right = i * width
                for (j in 0 until width) dot += vectors[left + j] * vectors[right + j]
                similarity[i] = 2 * dot / (energy[anchor] + energy[i])
            }
            val peaks = mutableListOf<Int>()
            for (i in 1 until n - 1) {
                if (similarity[i] < 0.58f || similarity[i] <= similarity[i-1] || similarity[i] < similarity[i+1]) continue
                if (peaks.isEmpty() || i - peaks.last() >= 13) peaks.add(i)
                else if (similarity[i] > similarity[peaks.last()]) peaks[peaks.lastIndex] = i
            }
            var first = 0
            for (limit in 1..peaks.size) {
                if (limit < peaks.size && peaks[limit] - peaks[limit - 1] <= 68) continue
                val run = peaks.subList(first, limit)
                first = limit
                if (run.size < 4) continue
                val gaps = run.zipWithNext { a, b -> b - a }
                val period = gaps.average()
                val variation = sqrt(gaps.sumOf { (it - period) * (it - period) } / gaps.size) / period
                // This is variation in movement extent, not the time between repetitions.
                if (variation > 0.35) continue
                var score = run.sumOf { similarity[it].toDouble() } * (1 - variation)
                if (score * 1.05 <= (best?.score ?: 0.0)) continue
                val pulse = heart.filter { it.epochTimeMs in timestamps[run.first()]..timestamps[run.last() + WINDOW - 1] }
                if (pulse.size >= 8) {
                    val rise = pulse.takeLast(4).map { it.x }.average() - pulse.take(4).map { it.x }.average()
                    score *= 1 + 0.05 * (rise / 15).coerceIn(0.0, 1.0)
                }
                if (score > (best?.score ?: 0.0)) best = Run(run.map { it + WINDOW / 2 }, period, score)
            }
        }
        return best
    }
}
