package com.gabstra.myworkoutassistant.shared.cycling

import org.junit.Assert.*
import org.junit.Test
import java.util.UUID

class CyclingPowerDisplayTest {
    @Test fun rollingAndExerciseAveragesRespectGapsAndSegments() {
        val accumulator = CyclingPowerDisplayAccumulator()
        val exercise = UUID.randomUUID()
        val set = UUID.randomUUID()
        val firstSegment = UUID.randomUUID()
        fun sample(seconds: Long, watts: Int, segment: UUID? = firstSegment) = CyclingPowerHistorySample(
            seconds * 1000, watts, null, null, exercise, set, segment, seconds * 1_000_000_000L,
        )
        assertEquals(100, accumulator.add(sample(1, 100)).threeSecondWatts)
        assertEquals(100, accumulator.add(sample(2, 200)).threeSecondWatts)
        val third = accumulator.add(sample(3, 300))
        assertEquals(150, third.threeSecondWatts)
        assertEquals(150, third.exerciseAverages[exercise])
        val afterGap = accumulator.add(sample(20, 400))
        assertEquals(400, afterGap.threeSecondWatts)
        assertEquals(150, afterGap.exerciseAverages[exercise])
        val secondSegment = UUID.randomUUID()
        accumulator.add(sample(21, 500, secondSegment))
        val resumed = accumulator.add(sample(22, 600, secondSegment))
        assertEquals(267, resumed.exerciseAverages[exercise])
        accumulator.reset()
        assertTrue(accumulator.add(sample(30, 50)).exerciseAverages.isEmpty())
    }
}
