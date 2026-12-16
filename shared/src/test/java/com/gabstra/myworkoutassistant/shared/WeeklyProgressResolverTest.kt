package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class WeeklyProgressResolverTest {
    @Test
    fun profileVisibilityLimitsGoalsAndHistoryEvenWithAnOlderOverride() {
        val start = LocalDate.of(2026, 12, 14)
        val planId = UUID.randomUUID()
        val allowed = workout(creationDate = start, target = 1).copy(workoutPlanId = planId)
        val prior = allowed.copy(id = UUID.randomUUID(), isActive = false, creationDate = start.minusWeeks(1))
        val hiddenSession = allowed.copy(id = UUID.randomUUID(), globalId = UUID.randomUUID())
        val hiddenPlan = workout(creationDate = start, target = 1).copy(workoutPlanId = UUID.randomUUID())
        val noPlan = workout(creationDate = start, target = 1)
        val store = WorkoutStore(
            birthDateYear = 0, weightKg = 0.0, progressionPercentageAmount = 0.0,
            workouts = listOf(allowed, prior, hiddenSession, hiddenPlan, noPlan),
            workoutPlans = listOf(
                WorkoutPlan(planId, "A", listOf(allowed.id, hiddenSession.id), 0),
                WorkoutPlan(requireNotNull(hiddenPlan.workoutPlanId), "B", listOf(hiddenPlan.id), 1),
            ),
            visibleWorkoutPlanIds = listOf(planId),
            visibleWorkoutIds = listOf(allowed.id, hiddenPlan.id, noPlan.id),
        )
        val scoped = store.weeklyProgressWorkouts()
        assertEquals(listOf(allowed, prior, noPlan), scoped)
        assertTrue(store.copy(visibleWorkoutIds = emptyList()).weeklyProgressWorkouts().isEmpty())
        assertEquals(listOf(noPlan), store.copy(visibleWorkoutPlanIds = emptyList()).weeklyProgressWorkouts())
        val result = WeeklyProgressResolver.resolveForWeek(
            scoped, listOf(history(prior.id, prior.globalId, start)), start, start.plusDays(6),
            listOf(WeeklyProgressOverride(start, store.workouts.map { it.globalId })),
        )
        assertEquals(setOf(allowed, noPlan), result.weeklyWorkoutsByActualTarget.keys)
        assertEquals(0.5, result.objectiveProgress, 0.0)
    }


    private fun workout(
        id: UUID = UUID.randomUUID(),
        globalId: UUID = UUID.randomUUID(),
        creationDate: LocalDate,
        target: Int,
        enabled: Boolean = true,
        isActive: Boolean = true,
        order: Int = 0,
        name: String = "Workout"
    ): Workout = Workout(
        id = id,
        name = name,
        description = "",
        workoutComponents = emptyList(),
        order = order,
        enabled = enabled,
        heartRateSource = com.gabstra.myworkoutassistant.shared.HeartRateSource.WATCH_SENSOR,
        creationDate = creationDate,
        previousVersionId = null,
        nextVersionId = null,
        isActive = isActive,
        timesCompletedInAWeek = target,
        globalId = globalId,
        type = 0,
        workoutPlanId = null
    )

    private fun history(
        workoutId: UUID,
        globalId: UUID,
        date: LocalDate,
        isDone: Boolean = true
    ): WorkoutHistory = WorkoutHistory(
        id = UUID.randomUUID(),
        workoutId = workoutId,
        date = date,
        time = LocalTime.NOON,
        startTime = LocalDateTime.of(date, LocalTime.NOON),
        duration = 0,
        heartBeatRecords = emptyList(),
        isDone = isDone,
        hasBeenSentToHealth = false,
        globalId = globalId,
        version = 0u
    )

    @Test
    fun noOverride_preservesDefaultWeeklyProgressComputation() {
        val weekEnd = LocalDate.of(2025, 3, 9)
        val workoutA = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 2,
            order = 0,
            name = "A"
        )
        val workoutB = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 1,
            order = 1,
            name = "B"
        )

        val snapshot = WeeklyProgressResolver.resolveForWeek(
            workouts = listOf(workoutA, workoutB),
            workoutHistoriesInWeek = listOf(
                history(workoutA.id, workoutA.globalId, LocalDate.of(2025, 3, 3)),
                history(workoutA.id, workoutA.globalId, LocalDate.of(2025, 3, 5)),
                history(workoutB.id, workoutB.globalId, LocalDate.of(2025, 3, 7)),
            ),
            weekStart = LocalDate.of(2025, 3, 3),
            weekEnd = weekEnd,
            weeklyProgressOverrides = emptyList()
        )

        assertEquals(2, snapshot.weeklyWorkoutsByActualTarget.size)
        assertEquals(2 to 2, snapshot.weeklyWorkoutsByActualTarget[workoutA])
        assertEquals(1 to 1, snapshot.weeklyWorkoutsByActualTarget[workoutB])
        assertEquals(1.0, snapshot.objectiveProgress, 0.0)
        assertEquals(setOf(workoutA.globalId, workoutB.globalId), snapshot.includedWorkoutGlobalIds)
        assertTrue(snapshot.excludedWorkoutGlobalIds.isEmpty())
        assertTrue(!snapshot.hasOverride)
    }

    @Test
    fun includeOnlyOverride_excludesUnselectedWorkoutFamilies() {
        val weekEnd = LocalDate.of(2025, 3, 9)
        val workoutA = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 2,
            order = 0,
            name = "A"
        )
        val workoutB = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 1,
            order = 1,
            name = "B"
        )

        val snapshot = WeeklyProgressResolver.resolveForWeek(
            workouts = listOf(workoutA, workoutB),
            workoutHistoriesInWeek = listOf(
                history(workoutA.id, workoutA.globalId, LocalDate.of(2025, 3, 3)),
                history(workoutB.id, workoutB.globalId, LocalDate.of(2025, 3, 7)),
            ),
            weekStart = LocalDate.of(2025, 3, 3),
            weekEnd = weekEnd,
            weeklyProgressOverrides = listOf(
                WeeklyProgressOverride(
                    weekStart = LocalDate.of(2025, 3, 3),
                    includedWorkoutGlobalIds = listOf(workoutA.globalId)
                )
            )
        )

        assertEquals(1, snapshot.weeklyWorkoutsByActualTarget.size)
        assertEquals(1 to 2, snapshot.weeklyWorkoutsByActualTarget[workoutA])
        assertEquals(0.5, snapshot.objectiveProgress, 0.0)
        assertEquals(setOf(workoutA.globalId), snapshot.includedWorkoutGlobalIds)
        assertEquals(setOf(workoutB.globalId), snapshot.excludedWorkoutGlobalIds)
        assertTrue(snapshot.hasOverride)
        assertTrue(snapshot.isOverrideBoundary)
    }

    @Test
    fun overrideUsesGlobalIdWhenEffectiveWorkoutVersionChanges() {
        val globalId = UUID.randomUUID()
        val weekEnd = LocalDate.of(2025, 3, 16)
        val versionA = workout(
            globalId = globalId,
            creationDate = LocalDate.of(2025, 3, 3),
            target = 2,
            isActive = false,
            name = "Version A"
        )
        val versionB = workout(
            globalId = globalId,
            creationDate = LocalDate.of(2025, 3, 10),
            target = 3,
            isActive = true,
            name = "Version B"
        )

        val snapshot = WeeklyProgressResolver.resolveForWeek(
            workouts = listOf(versionA, versionB),
            workoutHistoriesInWeek = listOf(
                history(versionA.id, globalId, LocalDate.of(2025, 3, 11))
            ),
            weekStart = LocalDate.of(2025, 3, 10),
            weekEnd = weekEnd,
            weeklyProgressOverrides = listOf(
                WeeklyProgressOverride(
                    weekStart = LocalDate.of(2025, 3, 10),
                    includedWorkoutGlobalIds = listOf(globalId)
                )
            )
        )

        assertEquals(1 to 3, snapshot.weeklyWorkoutsByActualTarget[versionB])
        assertEquals(setOf(globalId), snapshot.includedWorkoutGlobalIds)
    }

    @Test
    fun emptySelectionOverride_resultsInZeroProgress() {
        val weekEnd = LocalDate.of(2025, 3, 9)
        val workoutA = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 2,
            name = "A"
        )
        val workoutB = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 1,
            name = "B"
        )

        val snapshot = WeeklyProgressResolver.resolveForWeek(
            workouts = listOf(workoutA, workoutB),
            workoutHistoriesInWeek = listOf(
                history(workoutA.id, workoutA.globalId, LocalDate.of(2025, 3, 3)),
                history(workoutB.id, workoutB.globalId, LocalDate.of(2025, 3, 7)),
            ),
            weekStart = LocalDate.of(2025, 3, 3),
            weekEnd = weekEnd,
            weeklyProgressOverrides = listOf(
                WeeklyProgressOverride(
                    weekStart = LocalDate.of(2025, 3, 3),
                    includedWorkoutGlobalIds = emptyList()
                )
            )
        )

        assertTrue(snapshot.weeklyWorkoutsByActualTarget.isEmpty())
        assertEquals(0.0, snapshot.objectiveProgress, 0.0)
        assertEquals(setOf(workoutA.globalId, workoutB.globalId), snapshot.excludedWorkoutGlobalIds)
        assertTrue(snapshot.includedWorkoutGlobalIds.isEmpty())
    }

    @Test
    fun latestPriorOverride_appliesUntilReplaced() {
        val weekStart = LocalDate.of(2025, 3, 10)
        val weekEnd = LocalDate.of(2025, 3, 16)
        val workoutA = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 2,
            order = 0,
            name = "A"
        )
        val workoutB = workout(
            globalId = UUID.randomUUID(),
            creationDate = LocalDate.of(2025, 3, 3),
            target = 1,
            order = 1,
            name = "B"
        )

        val snapshot = WeeklyProgressResolver.resolveForWeek(
            workouts = listOf(workoutA, workoutB),
            workoutHistoriesInWeek = listOf(
                history(workoutA.id, workoutA.globalId, LocalDate.of(2025, 3, 10)),
                history(workoutB.id, workoutB.globalId, LocalDate.of(2025, 3, 11)),
            ),
            weekStart = weekStart,
            weekEnd = weekEnd,
            weeklyProgressOverrides = listOf(
                WeeklyProgressOverride(
                    weekStart = LocalDate.of(2025, 3, 3),
                    includedWorkoutGlobalIds = listOf(workoutA.globalId)
                ),
                WeeklyProgressOverride(
                    weekStart = LocalDate.of(2025, 3, 17),
                    includedWorkoutGlobalIds = listOf(workoutB.globalId)
                )
            )
        )

        assertEquals(setOf(workoutA.globalId), snapshot.includedWorkoutGlobalIds)
        assertEquals(LocalDate.of(2025, 3, 3), snapshot.effectiveOverrideWeekStart)
        assertTrue(!snapshot.isOverrideBoundary)
    }

    @Test
    fun prescriptionsShareOneGoalAndUntargetedSessionsRequireOptIn() {
        val start = LocalDate.of(2026, 12, 14)
        val first = workout(creationDate = start, target = 1, name = "Week 1 · A").copy(
            recurringSessionId = UUID.randomUUID(), prescriptionOrdinal = 1, prescriptionLabel = "Week 1"
        )
        val second = first.copy(id = UUID.randomUUID(), globalId = UUID.randomUUID(),
            prescriptionOrdinal = 2, prescriptionLabel = "Week 2", name = "Week 2 · A")
        val members = listOf(second, first)
        fun resolve(rows: List<Workout>, overrides: List<WeeklyProgressOverride>) =
            WeeklyProgressResolver.resolveForWeek(rows, listOf(history(second.id, second.globalId, start)),
                start, start.plusDays(6), overrides)

        val defaults = resolve(members, emptyList())
        assertEquals(mapOf(first to (1 to 1)), defaults.weeklyWorkoutsByActualTarget)
        assertEquals("A", defaults.eligibleSessions.single().workout.sessionDisplayName())
        val optional = members.map { it.copy(timesCompletedInAWeek = null) }
        assertTrue(resolve(optional, emptyList()).weeklyWorkoutsByActualTarget.isEmpty())
        val selected = resolve(optional, listOf(WeeklyProgressOverride(start, listOf(first.globalId))))
        assertEquals(setOf(first.globalId, second.globalId), selected.includedWorkoutGlobalIds)
        assertEquals(1 to 1, selected.weeklyWorkoutsByActualTarget.values.single())
        assertEquals(1.0, selected.objectiveProgress, 0.0)
    }
}
