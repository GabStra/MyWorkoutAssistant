package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.screens.WorkoutPreparationStep
import com.gabstra.myworkoutassistant.screens.resolveWorkoutPhaseRenderModel
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutScreenPhaseRenderModelTest {

    @Test
    fun resumingShowsOnlyDedicatedLoadingUi() {
        val model = resolveWorkoutPhaseRenderModel(
            sessionPhase = WorkoutSessionPhase.RESUMING,
            isRefreshing = false,
            reloadingMessage = "Reloading your workout",
            resumingMessage = "Resuming your workout"
        )

        assertEquals("Resuming your workout", model.loadingMessage)
        assertFalse(model.showHeader)
        assertEquals(null, model.preparationStep)
        assertFalse(model.renderActiveContent)
        assertFalse(model.renderCompletedContent)
    }

    @Test
    fun activeShowsHeaderAndWorkoutContent() {
        val model = resolveWorkoutPhaseRenderModel(
            sessionPhase = WorkoutSessionPhase.ACTIVE,
            isRefreshing = false,
            reloadingMessage = "Reloading your workout",
            resumingMessage = "Resuming your workout"
        )

        assertTrue(model.showHeader)
        assertTrue(model.renderActiveContent)
        assertEquals(null, model.preparationStep)
        assertFalse(model.renderCompletedContent)
    }

    @Test
    fun powerSetupExcludesHeartRatePreparationUntilFinished() {
        for (phase in listOf(WorkoutSessionPhase.PREPARING, WorkoutSessionPhase.READY)) {
            fun render(pending: Boolean) = resolveWorkoutPhaseRenderModel(
                sessionPhase = phase,
                isRefreshing = false,
                reloadingMessage = "",
                resumingMessage = "",
                powerPreparationPending = pending,
            )
            assertEquals(WorkoutPreparationStep.POWER, render(true).preparationStep)
            assertEquals(WorkoutPreparationStep.HEART_RATE, render(false).preparationStep)
        }
    }

    @Test
    fun preparingKeepsPreparationContentAndHidesHeader() {
        val model = resolveWorkoutPhaseRenderModel(
            sessionPhase = WorkoutSessionPhase.PREPARING,
            isRefreshing = false,
            reloadingMessage = "Reloading your workout",
            resumingMessage = "Resuming your workout"
        )

        assertEquals(WorkoutPreparationStep.HEART_RATE, model.preparationStep)
        assertFalse(model.showHeader)
        assertFalse(model.renderActiveContent)
        assertFalse(model.renderCompletedContent)
    }
}
