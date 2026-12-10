package com.gabstra.myworkoutassistant.shared.cycling

import java.util.UUID
import kotlin.math.roundToInt

enum class CyclingPowerDisplayMode { THREE_SECOND, INSTANTANEOUS, EXERCISE_AVERAGE }

data class CyclingPowerDisplayValues(val threeSecondWatts: Int? = null, val exerciseAverages: Map<UUID, Int> = emptyMap())

/** Time-weighted values; never bridge pauses, segment changes or sensor gaps over five seconds. */
class CyclingPowerDisplayAccumulator {
    private val recent = ArrayDeque<Pair<Long, Int>>()
    private val totals = mutableMapOf<UUID, Pair<Double, Long>>()
    private var previous: CyclingPowerHistorySample? = null

    @Synchronized fun reset() { recent.clear(); totals.clear(); previous = null }

    @Synchronized fun add(sample: CyclingPowerHistorySample): CyclingPowerDisplayValues {
        val now = sample.elapsedRealtimeNanos ?: return values(null)
        val previousReading = recent.lastOrNull()
        if (previousReading != null && (now <= previousReading.first || now - previousReading.first > 5_000_000_000L)) recent.clear()
        recent.addLast(now to sample.watts)
        val windowStart = now - 3_000_000_000L
        while (recent.size > 1 && recent.elementAt(1).first <= windowStart) recent.removeFirst()
        val ordered = recent.toList()
        var energy = 0.0
        var duration = 0L
        ordered.zipWithNext().forEach { (first, next) ->
            val span = next.first - maxOf(first.first, windowStart)
            if (span > 0) { energy += first.second.toDouble() * span; duration += span }
        }
        val last = previous
        if (sample.exerciseId != null && sample.setId != null && sample.segmentId != null &&
            last?.exerciseId == sample.exerciseId && last.setId == sample.setId && last.segmentId == sample.segmentId && last.elapsedRealtimeNanos != null) {
            val span = now - last.elapsedRealtimeNanos
            if (span in 1..5_000_000_000L) {
                val old = totals[sample.exerciseId] ?: (0.0 to 0L)
                totals[sample.exerciseId] = (old.first + last.watts.toDouble() * span) to (old.second + span)
            }
        }
        previous = sample
        return values(if (duration > 0) (energy / duration).roundToInt() else sample.watts)
    }

    private fun values(threeSecond: Int?) = CyclingPowerDisplayValues(
        threeSecond, totals.mapValues { (_, total) -> (total.first / total.second).roundToInt() },
    )
}
