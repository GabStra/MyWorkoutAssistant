package com.gabstra.myworkoutassistant.cycling

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import org.junit.Assert.assertEquals
import org.junit.Test

class CyclingPowerChartDataTest {
    private fun sample(time: Long, watts: Int) = CyclingPowerHistorySample(time, watts, null, null)

    @Test
    fun preservesZeroSortsAndBreaksGapsWithoutCreatingReadings() {
        val samples = listOf(sample(21_000, 180), sample(1_500, 90), sample(2_000, 0), sample(1_000, 80))
        assertEquals(
            listOf(
                listOf(CyclingPowerChartPoint(0, 90), CyclingPowerChartPoint(1, 0)),
                listOf(CyclingPowerChartPoint(20, 180)),
            ),
            cyclingPowerChartSegments(samples),
        )
        assertEquals(emptyList<List<CyclingPowerChartPoint>>(), cyclingPowerChartSegments(emptyList()))
    }
}
