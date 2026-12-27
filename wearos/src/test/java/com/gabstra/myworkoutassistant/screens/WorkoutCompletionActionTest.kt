package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.workout.recap.WorkoutCompletionPrimaryAction
import com.gabstra.myworkoutassistant.shared.workout.recap.workoutCompletionExitIsSafe
import com.gabstra.myworkoutassistant.shared.workout.recap.resolveWorkoutCompletionPrimaryAction
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutCompletionActionTest {

    private fun resolve(
        persistenceSettledAndVerified: Boolean = true,
        retrySaveAvailable: Boolean = false,
        recapAvailable: Boolean = true,
        progressionDataCalculated: Boolean = true,
        progressionIsEmpty: Boolean = false,
        showingRecap: Boolean = true,
        progressionFallbackAvailable: Boolean = false,
    ) = resolveWorkoutCompletionPrimaryAction(
        persistenceSettledAndVerified = persistenceSettledAndVerified,
        retrySaveAvailable = retrySaveAvailable,
        recapAvailable = recapAvailable,
        progressionDataCalculated = progressionDataCalculated,
        progressionIsEmpty = progressionIsEmpty,
        showingRecap = showingRecap,
        progressionFallbackAvailable = progressionFallbackAvailable,
    )

    @Test
    fun runningPushKeepsTheScreenBlockedEvenWithARecap() {
        // A push that is still running means retrySaveAvailable is false and the exit must
        // stay disabled, regardless of any recap already shown from an in-memory row.
        val saving = resolve(
            persistenceSettledAndVerified = false,
            retrySaveAvailable = false,
            recapAvailable = true,
            showingRecap = true,
        )
        assertEquals(WorkoutCompletionPrimaryAction.Saving, saving.action)
        assertFalse("A running completion push must not unlock navigation", saving.enabled)
        assertFalse(
            workoutCompletionExitIsSafe(persistenceVerified = true, pushSettled = false)
        )
    }
    @Test
    fun unverifiedSaveIsNotAnExit() {
        val saving = resolve(
            persistenceSettledAndVerified = false,
            retrySaveAvailable = false,
            recapAvailable = false,
        )
        assertEquals(WorkoutCompletionPrimaryAction.Saving, saving.action)
        assertFalse("An unconfirmed save must not be actionable", saving.enabled)
    }

    @Test
    fun stalledUnverifiedSaveOffersRetryNotExit() {
        val retry = resolve(
            persistenceSettledAndVerified = false,
            retrySaveAvailable = true,
            recapAvailable = false,
        )
        assertEquals(WorkoutCompletionPrimaryAction.RetrySave, retry.action)
        assertTrue(retry.enabled)
    }

    @Test
    fun retryStaysRetryEvenWhenARecapIsVisible() {
        // The shared push may have updated the in-memory history before the durable check
        // completes; a visible recap must not unlock the exit early.
        val retry = resolve(
            persistenceSettledAndVerified = false,
            retrySaveAvailable = true,
            recapAvailable = true,
            showingRecap = true,
        )
        assertEquals(WorkoutCompletionPrimaryAction.RetrySave, retry.action)
        assertTrue(retry.enabled)
    }

    @Test
    fun verifiedWithoutRecapStillAllowsExit() {
        val done = resolve(recapAvailable = false)
        assertEquals(WorkoutCompletionPrimaryAction.Done, done.action)
        assertTrue(done.enabled)
    }

    @Test
    fun exitRequiresBothDurabilityAndSettledPush() {
        assertFalse(workoutCompletionExitIsSafe(persistenceVerified = false, pushSettled = false))
        assertFalse(workoutCompletionExitIsSafe(persistenceVerified = true, pushSettled = false))
        assertFalse(workoutCompletionExitIsSafe(persistenceVerified = false, pushSettled = true))
        assertTrue(workoutCompletionExitIsSafe(persistenceVerified = true, pushSettled = true))
    }

    @Test
    fun recapWithProgressionUsesNextThenDone() {
        val next = resolve(showingRecap = true)
        assertEquals(WorkoutCompletionPrimaryAction.Next, next.action)
        assertTrue(next.enabled)

        val done = resolve(showingRecap = false)
        assertEquals(WorkoutCompletionPrimaryAction.Done, done.action)
        assertTrue(done.enabled)
    }

    @Test
    fun emptyProgressionGoesStraightToDone() {
        val done = resolve(progressionIsEmpty = true, showingRecap = true)
        assertEquals(WorkoutCompletionPrimaryAction.Done, done.action)
        assertTrue(done.enabled)
    }

    @Test
    fun pendingProgressionLoadsThenFallsBackToAnEnabledSkip() {
        val loading = resolve(progressionDataCalculated = false)
        assertEquals(WorkoutCompletionPrimaryAction.LoadingComparison, loading.action)
        assertFalse(loading.enabled)

        val skip = resolve(
            progressionDataCalculated = false,
            progressionFallbackAvailable = true,
        )
        assertEquals(WorkoutCompletionPrimaryAction.SkipComparison, skip.action)
        assertTrue(skip.enabled)
    }
}
