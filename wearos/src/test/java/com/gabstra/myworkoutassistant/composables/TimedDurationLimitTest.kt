package com.gabstra.myworkoutassistant.composables

import org.junit.Assert.assertEquals
import org.junit.Test

class TimedDurationLimitTest {

    @Test
    fun `increasing near the upper bound saturates and normal decrement is preserved`() {
        assertEquals(MAX_TIMED_DURATION_MILLIS, timedDurationMillisAfterDelta(MAX_TIMED_DURATION_MILLIS - 1_000, 5_000))
        assertEquals(MAX_TIMED_DURATION_MILLIS, timedDurationMillisAfterDelta(MAX_TIMED_DURATION_MILLIS, 5_000))
        assertEquals(
            MAX_TIMED_DURATION_MILLIS - 5_000,
            timedDurationMillisAfterDelta(MAX_TIMED_DURATION_MILLIS, -5_000),
        )
        assertEquals(10_000, timedDurationMillisAfterDelta(15_000, -5_000))
        assertEquals(5_000, timedDurationMillisAfterDelta(10_000, -5_000))
    }
}
