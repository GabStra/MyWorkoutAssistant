package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.google.gson.JsonParseException
import org.junit.Assert.*
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

class ScheduledWorkoutProgressTest {
    private val monday = LocalDate.of(2027, 1, 11)
    private val next = monday.plusWeeks(1)
    private fun workout(name: String, order: Int = 0) = Workout(
        id = UUID.randomUUID(), name = name, description = "", workoutComponents = emptyList(),
        order = order, globalId = UUID.randomUUID(), creationDate = monday.minusDays(1), type = 0,
        scheduledDates = listOf(monday, next), timesCompletedInAWeek = 1,
    )
    private val run = workout("Run")
    private val lift = workout("Lift", 1)
    private fun store(vararg rows: Workout) = WorkoutStore(
        workouts = rows.toList(), birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 0.0,
    )
    private fun completed(workout: Workout) = WorkoutHistory(
        id = UUID.randomUUID(), workoutId = workout.id, globalId = workout.globalId,
        date = monday, time = LocalTime.NOON, startTime = monday.atTime(LocalTime.NOON),
        duration = 1200, heartBeatRecords = emptyList(), isDone = true, hasBeenSentToHealth = false,
    )

    @Test fun packageStoreAndBackupRoundTripDatesWithoutAddingEmptyFieldsToLegacyWorkouts() {
        val plan = WorkoutPlanPackage(name = "Block", workouts = listOf(run))
        val json = fromWorkoutPlanPackageToJSON(plan)
        assertTrue(json.contains("\"scheduledDates\":[\"2027-01-11\",\"2027-01-18\"]"))
        val loaded = fromJSONToWorkoutPlanPackage(json).workouts.single()
        assertEquals(run.scheduledDates, loaded.scheduledDates)
        val store = store(loaded)
        assertEquals(run.scheduledDates, fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store)).workouts.single().scheduledDates)
        val backup = AppBackup(store, emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList())
        assertEquals(run.scheduledDates, fromJSONtoAppBackup(fromAppBackupToJSON(backup)).WorkoutStore.workouts.single().scheduledDates)
        val legacy = fromWorkoutStoreToJSON(store(run.copy(scheduledDates = emptyList())))
        assertFalse(legacy.contains("scheduledDates"))
        assertTrue(fromJSONToWorkoutStore(legacy).workouts.single().scheduledDates.isEmpty())
        assertThrows(JsonParseException::class.java) {
            fromJSONToWorkoutPlanPackage(json.replace("2027-01-11", "2027-02-30"))
        }
        assertEquals(listOf(monday), fromJSONToWorkoutPlanPackage(
            json.replace("2027-01-18", "2027-01-11")
        ).workouts.single().scheduledDates)
    }

    @Test fun onlyExactCompletedSessionsCountOncePerDayAcrossVersions() {
        val prior = run.copy(id = UUID.randomUUID(), isActive = false)
        val store = store(lift, run, prior, workout("No dates").copy(scheduledDates = emptyList()))
        val logs = listOf(
            completed(prior), completed(run), completed(workout("Lift")),
            completed(lift).copy(isDone = false),
            completed(lift).copy(endReason = WorkoutSessionEndReason.FINISHED_EARLY),
            completed(lift).copy(date = next),
        )
        val goals = store.dailyWorkoutGoals(mapOf(monday to logs))
        assertEquals(setOf(monday, next), goals.keys)
        assertEquals(listOf(run, lift), goals.getValue(monday).sessions.map { it.workout })
        assertEquals(1, goals.getValue(monday).completedCount)
        assertEquals(0, goals.getValue(next).completedCount)
        assertEquals(2, store.dailyWorkoutGoals(mapOf(monday to logs + completed(lift))).getValue(monday).completedCount)
    }

    @Test fun profileVisibilityAndActiveVersionGateScheduledSessions() {
        val planId = UUID.randomUUID()
        val hidden = lift.copy(workoutPlanId = planId)
        val visible = store(run, hidden, workout("Disabled").copy(enabled = false), workout("Old").copy(isActive = false))
            .copy(workoutPlans = listOf(WorkoutPlan(planId, "Other", listOf(hidden.id), 0)),
                visibleWorkoutPlanIds = emptyList())
        assertEquals(run, visible.dailyWorkoutGoals(emptyMap()).getValue(monday).sessions.single().workout)
        assertTrue(visible.copy(visibleWorkoutIds = emptyList()).dailyWorkoutGoals(emptyMap()).isEmpty())
    }

    @Test fun weeklyGoalsAreBoundedAndCountEachScheduledDayOnce() {
        val twoRuns = run.copy(scheduledDates = listOf(monday, monday.plusDays(2), next))
        val legacy = workout("Undated").copy(scheduledDates = emptyList())
        val rows = listOf(twoRuns, legacy)
        val result = WeeklyProgressResolver.resolveForWeek(rows, listOf(
            completed(run), completed(run), completed(run).copy(date = monday.plusDays(1)),
            completed(run).copy(date = monday.plusDays(2), endReason = WorkoutSessionEndReason.FINISHED_EARLY),
            completed(legacy)
        ), monday, monday.plusDays(6), emptyList())
        assertEquals(1 to 2, result.weeklyWorkoutsByActualTarget.entries.single { it.key.globalId == run.globalId }.value)
        assertEquals(0.75, result.objectiveProgress, 0.0001)
        for (end in listOf(monday.minusDays(1), next.plusDays(13))) {
            assertEquals(legacy, WeeklyProgressResolver.goalsForWeek(rows, end).single().workout)
        }
    }

    @Test fun nextPrescriptionDoesNotDuplicateSourceCalendarDates() {
        val first = run.copy(recurringSessionId = UUID.randomUUID(), prescriptionOrdinal = 1)
        val clone = RecurringWorkoutAuthoring.cloneNext(first, listOf(first), "Next")
        assertTrue(clone.scheduledDates.isEmpty())
        assertEquals(first.scheduledDates, RecurringWorkoutAuthoring.detach(first).scheduledDates)
    }
}
