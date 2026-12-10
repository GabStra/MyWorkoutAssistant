package com.gabstra.myworkoutassistant.cycling

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import java.util.UUID
import kotlin.math.roundToInt

internal data class CyclingPowerExerciseAverage(val watts: Int, val observedSeconds: Long)

/** Time-weight only adjacent readings in the same recorded set segment, never long gaps. */
internal fun cyclingPowerExerciseAverages(
    samples: List<CyclingPowerHistorySample>,
): Map<UUID, CyclingPowerExerciseAverage> {
    val totals = mutableMapOf<UUID, Pair<Double, Long>>()
    samples.filter { it.exerciseId != null && it.setId != null && it.segmentId != null && it.elapsedRealtimeNanos != null }
        .groupBy { Triple(it.exerciseId!!, it.setId!!, it.segmentId!!) }
        .forEach { (key, segment) ->
            val ordered = segment.sortedBy { it.elapsedRealtimeNanos }
            for ((current, next) in ordered.zipWithNext()) {
                val duration = next.elapsedRealtimeNanos!! - current.elapsedRealtimeNanos!!
                if (duration <= 0L || duration > 5_000_000_000L) continue
                val previous = totals[key.first] ?: (0.0 to 0L)
                totals[key.first] = (previous.first + current.watts.toDouble() * duration) to (previous.second + duration)
            }
        }
    return totals.mapNotNull { (exerciseId, total) ->
        if (total.second <= 0) null
        else exerciseId to CyclingPowerExerciseAverage((total.first / total.second).roundToInt(), total.second / 1_000_000_000L)
    }.toMap()
}
