package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.StringWriter
import java.time.LocalDate
import java.util.UUID

class FullBackupTimedSetTest {
    @Test
    fun streamedBackupRoundTripsTimedSets() {
        val timed = TimedDurationSet(UUID.randomUUID(), 30000, autoStart = true, autoStop = true)
        val exercise = Exercise(UUID.randomUUID(), true, "Timer", "", listOf(timed),
            ExerciseType.COUNTDOWN, 0, 0, null, null, null, null)
        val workout = Workout(UUID.randomUUID(), "Workout", "", listOf(exercise), 0,
            creationDate = LocalDate.of(2026, 1, 1), globalId = UUID.randomUUID(), type = 0)
        val store = WorkoutStore(workouts = listOf(workout), equipments = emptyList(),
            accessoryEquipments = emptyList(), workoutPlans = emptyList(), birthDateYear = 0,
            weightKg = 0.0, progressionPercentageAmount = 0.0)
        val persisted = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store))
        val persistedExercise = persisted.workouts.single().workoutComponents.single() as Exercise
        assertEquals(timed, persistedExercise.sets.single())
        val backup = FullBackup(sharedStore = store)
        val output = StringWriter()

        writeFullBackupToJSON(backup, output) { }

        val restored = fromJSONToFullBackup(output.toString())
        val restoredExercise = restored.sharedStore.workouts.single().workoutComponents.single() as Exercise
        assertEquals(timed, restoredExercise.sets.single())
    }
}
