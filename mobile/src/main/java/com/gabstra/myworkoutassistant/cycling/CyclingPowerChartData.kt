package com.gabstra.myworkoutassistant.cycling

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample

internal data class CyclingPowerChartPoint(val elapsedSeconds: Long, val watts: Int)

/** Use one observed sample per second and never connect across a silent BLE interval. */
internal fun cyclingPowerChartSegments(samples: List<CyclingPowerHistorySample>): List<List<CyclingPowerChartPoint>> {
    if (samples.isEmpty()) return emptyList()
    val ordered = samples.sortedBy { it.epochTimeMs }
    val start = ordered.first().epochTimeMs
    val points = ordered.map { CyclingPowerChartPoint((it.epochTimeMs - start) / 1000, it.watts) }
        .associateBy { it.elapsedSeconds }.values.toList()
    val segments = mutableListOf<MutableList<CyclingPowerChartPoint>>()
    points.forEach { point ->
        val current = segments.lastOrNull()
        if (current == null || point.elapsedSeconds - current.last().elapsedSeconds >= 15) {
            segments.add(mutableListOf(point))
        } else {
            current.add(point)
        }
    }
    return segments
}
