package com.gabstra.myworkoutassistant.shared.utils

import org.junit.Assert.*
import org.junit.Test

class StructuredSessionCaloriesTest {
    @Test fun integratesRestsAndBreaksAcrossPauseSourceGapAndRecovery() {
        val tracker = StructuredSessionCalories()
        tracker.sample("watch", 0, 6.0)
        tracker.sample("watch", 10_000, 12.0)
        tracker.sample("watch", 20_000, 3.0)
        assertEquals(3.0, tracker.totalKcal, 0.00001)
        tracker.breakRun()
        tracker.sample("watch", 30_000, 6.0)
        tracker.sample("strap", 40_000, 9.0)
        tracker.sample("strap", 60_000, 9.0)
        assertEquals(3.0, tracker.totalKcal, 0.00001)
        tracker.sample("strap", 70_000, 9.0)
        assertEquals(4.5, tracker.totalKcal, 0.00001)
        val resumed = StructuredSessionCalories()
        resumed.restore(tracker.totalKcal, true)
        resumed.sample("strap", 100_000, 6.0)
        assertEquals(4.5, resumed.totalKcal, 0.00001)
        resumed.sample("strap", 110_000, 6.0)
        assertEquals(5.5, resumed.totalKcal, 0.00001)
        resumed.reset()
        assertFalse(resumed.hasEstimate)
        assertEquals(0.0, resumed.totalKcal, 0.0)
    }
}
