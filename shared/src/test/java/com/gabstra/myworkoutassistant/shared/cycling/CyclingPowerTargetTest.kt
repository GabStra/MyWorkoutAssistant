package com.gabstra.myworkoutassistant.shared.cycling

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutComponentAdapter
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.google.gson.GsonBuilder
import java.util.UUID
import org.junit.Assert.assertNull

class CyclingPowerTargetTest {
    @Test
    fun exerciseTargetSurvivesWorkoutSerializationAndOldExerciseHasNoTarget() {
        val gson = GsonBuilder().registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter()).create()
        val exercise = Exercise(
            id = UUID.randomUUID(), enabled = true, name = "Bike", notes = "", sets = emptyList(),
            exerciseType = ExerciseType.COUNTDOWN, minReps = 0, maxReps = 0,
            lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = null, bodyWeightPercentage = null, cyclingPowerTarget = CyclingPowerTarget(120, 180),
        )
        val json = gson.toJsonTree(exercise, WorkoutComponent::class.java).asJsonObject
        assertEquals(exercise.cyclingPowerTarget, (gson.fromJson(json, WorkoutComponent::class.java) as Exercise).cyclingPowerTarget)
        json.remove("cyclingPowerTarget")
        assertNull((gson.fromJson(json, WorkoutComponent::class.java) as Exercise).cyclingPowerTarget)
    }
    @Test
    fun targetBoundsAreInclusiveAndInvalidRangesAreRejected() {
        val target = CyclingPowerTarget(100, 150)
        assertEquals(CyclingPowerTargetStatus.BELOW, target.classify(99))
        assertEquals(CyclingPowerTargetStatus.IN_RANGE, target.classify(100))
        assertEquals(CyclingPowerTargetStatus.IN_RANGE, target.classify(150))
        assertEquals(CyclingPowerTargetStatus.ABOVE, target.classify(151))
        assertThrows(IllegalArgumentException::class.java) { CyclingPowerTarget(151, 150) }
        assertThrows(IllegalArgumentException::class.java) { CyclingPowerTarget(-1, 150) }
    }
}
