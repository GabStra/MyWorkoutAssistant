package com.gabstra.myworkoutassistant.cycling

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test

class CyclingPowerExerciseAnalysisTest {
    @Test
    fun averagesObservedTimeWithoutBridgingSetsPausesOrLongGaps() {
        val exercise = UUID.randomUUID()
        val set = UUID.randomUUID()
        val first = UUID.randomUUID()
        val afterPause = UUID.randomUUID()
        fun sample(seconds: Long, watts: Int, segment: UUID) = CyclingPowerHistorySample(
            epochTimeMs = seconds * 1000, watts = watts, cadenceRpm = null, leftBalancePercent = null,
            exerciseId = exercise, setId = set, segmentId = segment, elapsedRealtimeNanos = seconds * 1_000_000_000L,
        )
        val samples = listOf(
            sample(0, 100, first), sample(2, 200, first), sample(3, 0, first), sample(4, 400, first),
            sample(10, 300, afterPause), sample(11, 300, afterPause), sample(20, 999, afterPause),
            CyclingPowerHistorySample(21_000, 999, null, null),
        )
        assertEquals(CyclingPowerExerciseAverage(140, 5), cyclingPowerExerciseAverages(samples)[exercise])
        assertEquals(emptyMap<UUID, CyclingPowerExerciseAverage>(), cyclingPowerExerciseAverages(samples.take(1)))
    }
}
