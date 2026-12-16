package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.workout.presentation.groupWorkoutsForPresentation
import java.time.LocalDate
import java.util.UUID

data class WeeklySessionGoal(val prescriptions: List<Workout>) {
    val workout = prescriptions.first()
    val globalIds = prescriptions.mapTo(linkedSetOf()) { it.globalId }
    private val configuredTarget = prescriptions.firstNotNullOfOrNull { it.timesCompletedInAWeek }
    val target = configuredTarget ?: 1

    fun includedBy(selection: Set<UUID>?): Boolean =
        if (selection == null) configuredTarget != null else globalIds.any { it in selection }
}

data class WeeklyProgressSnapshot(
    val weeklyWorkoutsByActualTarget: Map<Workout, Pair<Int, Int>> = emptyMap(),
    val objectiveProgress: Double = 0.0,
    val eligibleSessions: List<WeeklySessionGoal> = emptyList(),
    val includedWorkoutGlobalIds: Set<UUID> = emptySet(),
    val hasOverride: Boolean = false,
    val effectiveOverrideWeekStart: LocalDate? = null,
    val isOverrideBoundary: Boolean = false,
) {
    val excludedWorkoutGlobalIds: Set<UUID>
        get() = if (!hasOverride) {
            emptySet()
        } else {
            eligibleSessions.asSequence()
                .flatMap { it.globalIds }
                .toSet() - includedWorkoutGlobalIds
        }
}

/** Scope by current profile and active version, then keep prior versions for historical targets. */
fun WorkoutStore.weeklyProgressWorkouts(): List<Workout> {
    val selectedPlans = visibleWorkoutPlanIds?.toSet()
    val selectedWorkouts = visibleWorkoutIds?.toSet()
    val realPlans = workoutPlans.filterNot { isReservedWorkoutPlanName(it.name) }.mapTo(mutableSetOf()) { it.id }
    val current = workouts.filter { workout ->
        workout.isActive && workout.enabled &&
            (selectedWorkouts == null || workout.id in selectedWorkouts) &&
            (selectedPlans == null || workout.workoutPlanId !in realPlans || workout.workoutPlanId in selectedPlans)
    }.associateBy { it.globalId }

    return workouts.mapNotNull { version ->
        val active = current[version.globalId] ?: return@mapNotNull null
        // A historical version may have belonged to a plan that is now hidden.
        if (version.workoutPlanId == active.workoutPlanId) version else version.copy(workoutPlanId = active.workoutPlanId)
    }
}

object WeeklyProgressResolver {
    fun goalsForWeek(workouts: List<Workout>, weekEnd: LocalDate): List<WeeklySessionGoal> {
        val versions = WorkoutObjectiveVersionResolver.effectiveObjectiveVersionsForWeek(
            workouts, weekEnd, includeUntargetedPrescriptions = true
        ).values.sortedWith(compareBy<Workout> { it.order }.thenBy { it.id })
        return groupWorkoutsForPresentation(versions).map(::WeeklySessionGoal)
    }

    fun resolveForWeek(
        workouts: List<Workout>,
        workoutHistoriesInWeek: List<WorkoutHistory>,
        weekStart: LocalDate,
        weekEnd: LocalDate,
        weeklyProgressOverrides: List<WeeklyProgressOverride>,
    ): WeeklyProgressSnapshot {
        val effectiveOverride = weeklyProgressOverrides
            .asSequence()
            .filter { !it.weekStart.isAfter(weekStart) }
            .maxByOrNull { it.weekStart }
        val eligibleSessions = goalsForWeek(workouts, weekEnd)
        val selection = effectiveOverride?.includedWorkoutGlobalIds?.toSet()
        val included = eligibleSessions.filter { it.includedBy(selection) }
        val includedWorkoutGlobalIds = included.flatMapTo(linkedSetOf()) { it.globalIds }
        val counts = workoutHistoriesInWeek.asSequence().filter { it.isDone }
            .groupingBy { it.globalId }.eachCount()
        val weeklyWorkoutsByActualTarget = included.associate { goal ->
            val actual = goal.globalIds.sumOf { counts[it] ?: 0 }
            goal.workout to (actual to goal.target)
        }

        val objectiveProgress = if (weeklyWorkoutsByActualTarget.isNotEmpty()) {
            weeklyWorkoutsByActualTarget.values
                .map { (actual, target) ->
                    if (target > 0) actual.toDouble() / target else 0.0
                }
                .average()
        } else {
            0.0
        }

        return WeeklyProgressSnapshot(
            weeklyWorkoutsByActualTarget = weeklyWorkoutsByActualTarget,
            objectiveProgress = objectiveProgress,
            eligibleSessions = eligibleSessions,
            includedWorkoutGlobalIds = includedWorkoutGlobalIds,
            hasOverride = effectiveOverride != null,
            effectiveOverrideWeekStart = effectiveOverride?.weekStart,
            isOverrideBoundary = effectiveOverride?.weekStart == weekStart,
        )
    }
}
