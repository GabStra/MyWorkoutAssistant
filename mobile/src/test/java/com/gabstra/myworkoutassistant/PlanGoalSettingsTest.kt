package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.insights.planGoalLines
import com.gabstra.myworkoutassistant.shared.PlanGoal
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate
import java.util.UUID

class PlanGoalSettingsTest {
    private val planId = UUID.randomUUID()
    private val store = WorkoutStore(
        birthDateYear = 0, weightKg = 0.0, progressionPercentageAmount = 0.0,
        workoutPlans = listOf(WorkoutPlan(id = planId, name = "Base", workoutIds = emptyList(), order = 0)),
    )
    private val goal = PlanGoal("Build aerobic base", targetDate = LocalDate.of(2027, 1, 9))

    @Test
    fun savingSettingsStoresAndClearsTheGoal() {
        val saved = store.withWorkoutPlanSettings(planId, "Base", true, goal)!!

        assertEquals(goal, saved.planGoals?.get(planId.toString()))
        assertNull(saved.withWorkoutPlanSettings(planId, "Base", true, PlanGoal())!!.planGoals)
        assertNull(saved.withWorkoutPlanDeleted(planId).planGoals)
    }

    @Test
    fun goalReachesTheModelAsLabeledLines() {
        val saved = store.withWorkoutPlanSettings(planId, "Base", true, goal)!!

        assertEquals(
            listOf("Athlete's goal for Base: Build aerobic base", "Target date for Base: 2027-01-09 (10 days from today)"),
            planGoalLines(saved, listOf(planId), LocalDate.of(2026, 12, 30)),
        )
        assertEquals(emptyList<String>(), planGoalLines(store, listOf(planId, null), LocalDate.of(2026, 12, 30)))
    }
}
