package com.gabstra.myworkoutassistant.screens

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ExercisePageIndicatorMaskTest {
    @Test
    fun `only the exercise detail page owns the indicator mask`() {
        assertTrue(ExerciseHorizontalPage.EXERCISE_DETAIL.hostsWorkoutIndicators())

        ExerciseHorizontalPage.entries
            .filterNot { it == ExerciseHorizontalPage.EXERCISE_DETAIL }
            .forEach { page ->
                assertFalse(
                    "$page must not use the indicator mask",
                    page.hostsWorkoutIndicators(),
                )
            }
    }
}
