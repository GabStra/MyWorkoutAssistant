package com.gabstra.myworkoutassistant.shared.utils

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveCalorieFreshnessTest {
    @Test fun staleAndInterruptedSamplesStartNewRuns() {
        val freshness = LiveCalorieFreshness()
        assertFalse(freshness.canContinue(1_000, 1_000))
        assertTrue(freshness.canContinue(1_000, 5_000))
        assertFalse(freshness.canContinue(1_000, 17_000))
        assertFalse(freshness.canContinue(18_000, 18_000))
        assertTrue(freshness.canContinue(19_000, 19_000))
        assertFalse(freshness.canContinue(40_000, 40_000))
        freshness.reset()
        assertFalse(freshness.canContinue(41_000, 41_000))
    }
}
