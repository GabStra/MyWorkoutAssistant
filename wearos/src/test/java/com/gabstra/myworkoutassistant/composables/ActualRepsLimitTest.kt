package com.gabstra.myworkoutassistant.composables

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ActualRepsLimitTest {

    @Test
    fun `increasing at the upper bound saturates instead of wrapping`() {
        assertEquals(MAX_ACTUAL_REPS, actualRepsAfterDelta(MAX_ACTUAL_REPS, 1))
        assertEquals(MAX_ACTUAL_REPS, actualRepsAfterDelta(MAX_ACTUAL_REPS - 2, 5))
        assertEquals(MAX_ACTUAL_REPS, actualRepsAfterDelta(Int.MAX_VALUE, 1))
    }

    @Test
    fun `normal increments and decrements are preserved`() {
        assertEquals(11, actualRepsAfterDelta(10, 1))
        assertEquals(5, actualRepsAfterDelta(10, -5))
        assertEquals(1, actualRepsAfterDelta(1, -1))
        assertEquals(MAX_ACTUAL_REPS - 1, actualRepsAfterDelta(MAX_ACTUAL_REPS, -1))
    }

    @Test
    fun `stored values below the minimum are normalized on any change`() {
        assertEquals(1, actualRepsAfterDelta(0, 1))
        assertEquals(1, actualRepsAfterDelta(-5, 1))
        assertEquals(1, actualRepsAfterDelta(Int.MIN_VALUE, -5))
    }

    @Test
    fun `increase availability reflects the upper bound`() {
        assertTrue(canIncreaseActualReps(1))
        assertTrue(canIncreaseActualReps(MAX_ACTUAL_REPS - 1))
        assertFalse(canIncreaseActualReps(MAX_ACTUAL_REPS))
    }
}
