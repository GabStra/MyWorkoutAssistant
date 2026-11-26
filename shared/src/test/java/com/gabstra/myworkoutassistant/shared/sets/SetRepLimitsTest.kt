package com.gabstra.myworkoutassistant.shared.sets

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SetRepLimitsTest {

    @Test
    fun `upper bound is 999 reps`() {
        assertEquals(999, MAX_SET_REPS)
        assertEquals(1, MIN_ACTUAL_SET_REPS)
    }

    @Test
    fun `increasing at the upper bound saturates instead of wrapping`() {
        assertEquals(MAX_SET_REPS, setRepsAfterDelta(MAX_SET_REPS, 1))
        assertEquals(MAX_SET_REPS, setRepsAfterDelta(MAX_SET_REPS - 2, 5))
        assertEquals(MAX_SET_REPS, setRepsAfterDelta(Int.MAX_VALUE, 1))
    }

    @Test
    fun `normal increments and decrements are preserved`() {
        assertEquals(11, setRepsAfterDelta(10, 1))
        assertEquals(5, setRepsAfterDelta(10, -5))
        assertEquals(1, setRepsAfterDelta(1, -1))
        assertEquals(998, setRepsAfterDelta(MAX_SET_REPS, -1))
    }

    @Test
    fun `stored values below the minimum are normalized on any change`() {
        assertEquals(1, setRepsAfterDelta(0, 1))
        assertEquals(1, setRepsAfterDelta(-5, 1))
        assertEquals(1, setRepsAfterDelta(Int.MIN_VALUE, -5))
    }

    @Test
    fun `increase availability reflects the upper bound`() {
        assertTrue(canIncreaseSetReps(1))
        assertTrue(canIncreaseSetReps(MAX_SET_REPS - 1))
        assertFalse(canIncreaseSetReps(MAX_SET_REPS))
        assertFalse(canIncreaseSetReps(Int.MAX_VALUE))
    }

    @Test
    fun `explicit edits coerce legacy values into range`() {
        assertEquals(MAX_SET_REPS, coerceActualSetReps(Int.MAX_VALUE))
        assertEquals(MIN_ACTUAL_SET_REPS, coerceActualSetReps(0))
        assertEquals(12, coerceActualSetReps(12))
    }
}
