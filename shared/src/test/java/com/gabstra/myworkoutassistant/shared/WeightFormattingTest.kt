package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Test

class WeightFormattingTest {
    @Test
    fun wholeWeightsAreCompactAfterRoundingAndFractionsKeepPrecision() {
        assertEquals("80", formatWeight(80.0))
        assertEquals("80", formatWeight(79.999999))
        assertEquals("0", formatWeight(-0.001))
        assertEquals("12.50", formatWeight(12.5))
        assertEquals("12.05", formatWeight(12.05))
    }
}
