package com.gabstra.myworkoutassistant.shared.sets

import org.junit.Assert.assertEquals
import org.junit.Test

class TimedDurationLimitsTest {

    @Test
    fun `positive delta near upper bound saturates instead of overflowing`() {
        assertEquals(
            MAX_TIMED_DURATION_MILLIS,
            timedDurationMillisAfterDelta(MAX_TIMED_DURATION_MILLIS - 1_000, 2_500),
        )
        assertEquals(
            MAX_TIMED_DURATION_MILLIS,
            timedDurationMillisAfterDelta(MAX_TIMED_DURATION_MILLIS, 5_000),
        )
    }

    @Test
    fun `upper bound is 23 hours 59 minutes 59 seconds`() {
        assertEquals(86_399_000, MAX_TIMED_DURATION_MILLIS)
        assertEquals(86_399, MAX_TIMED_DURATION_SECONDS)
    }

    @Test
    fun `legacy value above the cap is normalized on the next edit`() {
        assertEquals(
            MAX_TIMED_DURATION_MILLIS,
            timedDurationMillisAfterDelta(Int.MAX_VALUE, -5_000),
        )
        assertEquals(MAX_TIMED_DURATION_SECONDS, coerceTimedDurationSecondsForEdit(Int.MAX_VALUE))
    }

    @Test
    fun `negative delta below minimum saturates at minimum`() {
        assertEquals(MIN_TIMED_DURATION_MILLIS, timedDurationMillisAfterDelta(6_000, -2_500))
        assertEquals(MIN_TIMED_DURATION_MILLIS, timedDurationMillisAfterDelta(MIN_TIMED_DURATION_MILLIS, -5_000))
    }

    @Test
    fun `ordinary edits are preserved`() {
        assertEquals(12_500, timedDurationMillisAfterDelta(10_000, 2_500))
        assertEquals(10_000, timedDurationMillisAfterDelta(12_500, -2_500))
        assertEquals(12_345, coerceTimedDurationSecondsForEdit(12_345))
        assertEquals(0, coerceTimedDurationSecondsForEdit(-1))
        assertEquals(
            MAX_TIMED_DURATION_MILLIS - 5_000,
            timedDurationMillisAfterDelta(MAX_TIMED_DURATION_MILLIS, -5_000),
        )
    }
}
