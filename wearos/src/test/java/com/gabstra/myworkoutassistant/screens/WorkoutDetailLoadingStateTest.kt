package com.gabstra.myworkoutassistant.screens

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Regression for the full-screen "Checking session" loader that appeared when navigating back
 * to the workout detail destination: the record check is already settled in the view model, so a
 * new composition must not restart the loader (or its 300 ms minimum-display window).
 */
class WorkoutDetailLoadingStateTest {

    @Test
    fun reEntryAfterSettledCheckDoesNotShowLoader() {
        assertFalse(
            shouldShowWorkoutDetailLoading(
                isCheckingWorkoutRecord = false,
                minimumDisplayStartedAtMs = null,
            )
        )
    }

    @Test
    fun pendingRecordCheckShowsLoaderEvenWithoutMinimumWindow() {
        assertTrue(
            shouldShowWorkoutDetailLoading(
                isCheckingWorkoutRecord = true,
                minimumDisplayStartedAtMs = null,
            )
        )
    }

    @Test
    fun loaderStaysUntilTheStartedCheckReachesItsMinimumWindow() {
        val startedAt = 1_000L
        assertTrue(
            shouldShowWorkoutDetailLoading(
                isCheckingWorkoutRecord = false,
                minimumDisplayStartedAtMs = startedAt,
            )
        )
        assertEquals(200L, workoutDetailLoadingRemainingMs(startedAt, nowMs = 1_100L))
        assertEquals(0L, workoutDetailLoadingRemainingMs(startedAt, nowMs = 1_300L))
        assertEquals(0L, workoutDetailLoadingRemainingMs(startedAt, nowMs = 5_000L))
    }
}
