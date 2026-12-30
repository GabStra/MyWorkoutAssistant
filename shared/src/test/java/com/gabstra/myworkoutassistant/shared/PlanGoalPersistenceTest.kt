package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate
import java.util.UUID

class PlanGoalPersistenceTest {
    private val planId = UUID.randomUUID().toString()
    private val goal = PlanGoal("Build aerobic base", "Sore left knee", LocalDate.of(2027, 3, 31))
    private val store = WorkoutStore(
        birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 2.5,
        workouts = listOf(
            Workout(
                id = UUID.randomUUID(), name = "Easy ride", description = "", workoutComponents = emptyList(),
                order = 0, creationDate = LocalDate.of(2026, 12, 1), globalId = UUID.randomUUID(), type = 0,
                intent = "Finish feeling fresh",
            )
        ),
        planGoals = mapOf(planId to goal),
    )

    @Test
    fun goalsAndIntentSurviveARoundTrip() {
        val read = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store))

        assertEquals(goal, read.planGoals?.get(planId))
        assertEquals("Finish feeling fresh", read.workouts.single().intent)
    }

    @Test
    fun unsetFieldsAreNotWritten() {
        val json = fromWorkoutStoreToJSON(
            store.copy(planGoals = null, workouts = store.workouts.map { it.copy(intent = null) })
        )

        assertFalse(json.contains("planGoals"))
        assertFalse(json.contains("\"intent\""))
    }

    @Test
    fun goalsStayWithTheProfileThatWroteThem() {
        val shared = store.sharedContentOnly()

        assertNull(shared.planGoals)
        assertEquals(store.planGoals, shared.mergedWithPersonalSettingsOf(store.personalSettingsOnly()).planGoals)
        assertNull(shared.mergedWithPersonalSettingsOf(store.copy(planGoals = null)).planGoals)
    }

    @Test
    fun planPackageCarriesAGeneratedGoal() {
        val read = fromJSONToWorkoutPlanPackage(
            fromWorkoutPlanPackageToJSON(WorkoutPlanPackage(name = "Base", planGoal = goal))
        )

        assertEquals(goal, read.planGoal)
    }
}
