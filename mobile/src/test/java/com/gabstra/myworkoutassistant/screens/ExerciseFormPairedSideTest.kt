package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.util.UUID

class ExerciseFormPairedSideTest {
    @Test
    fun onlyExplicitlyPairedTimersPersistSideRest() {
        assertEquals(30, pairedSideRestForSave(ExerciseType.COUNTDOWN, isUnilateral = true, intraSetRestSeconds = 30))
        assertEquals(30, pairedSideRestForSave(ExerciseType.COUNTUP, isUnilateral = true, intraSetRestSeconds = 30))
        assertNull(pairedSideRestForSave(ExerciseType.COUNTDOWN, isUnilateral = false, intraSetRestSeconds = 0))
        assertNull(pairedSideRestForSave(ExerciseType.RUNNING, isUnilateral = true, intraSetRestSeconds = 0))
    }

    @Test
    fun strengthExerciseTypesPreserveIntentionalPairedSideRest() {
        assertEquals(30, pairedSideRestForSave(ExerciseType.WEIGHT, isUnilateral = true, intraSetRestSeconds = 30))
        assertEquals(0, pairedSideRestForSave(ExerciseType.BODY_WEIGHT, isUnilateral = true, intraSetRestSeconds = 0))
        assertNull(pairedSideRestForSave(ExerciseType.WEIGHT, isUnilateral = false, intraSetRestSeconds = 30))
    }

    @Test
    fun formGateMatchesSharedExercisePairedSideSupport() {
        ExerciseType.entries.forEach { exerciseType ->
            val exercise = exercise(exerciseType)
            assertEquals(
                "Mismatch for $exerciseType",
                exercise.supportsPairedSideExecution,
                exerciseTypeSupportsPairedSideExecution(exerciseType),
            )
        }
    }

    private fun exercise(exerciseType: ExerciseType) = Exercise(
        id = UUID.randomUUID(),
        enabled = true,
        name = "Exercise",
        notes = "",
        sets = emptyList(),
        exerciseType = exerciseType,
        minReps = 5,
        maxReps = 8,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        intraSetRestInSeconds = 0,
    )
}
