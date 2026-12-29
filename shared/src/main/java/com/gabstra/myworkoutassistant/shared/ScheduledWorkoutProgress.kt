package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.workout.model.isNormallyCompleted
import java.time.LocalDate

data class ScheduledWorkout(val workout: Workout, val completed: Boolean)

data class DailyWorkoutGoal(val sessions: List<ScheduledWorkout>) {
    val completedCount = sessions.count { it.completed }
}

/**
 * The active profile owns the schedule. A prior version of the same workout can satisfy
 * its date, but a different prescription in the same recurring family cannot.
 */
fun WorkoutStore.dailyWorkoutGoals(
    historyByDate: Map<LocalDate, List<WorkoutHistory>>,
): Map<LocalDate, DailyWorkoutGoal> {
    val scheduled = weeklyProgressWorkouts().filter { it.isActive && it.scheduledDates.isNotEmpty() }
        .sortedWith(compareBy<Workout> { it.order }.thenBy { it.id })
        .distinctBy { it.globalId }
    val sessions = mutableMapOf<LocalDate, MutableList<Workout>>()
    for (workout in scheduled) {
        for (date in workout.scheduledDates.distinct()) sessions.getOrPut(date) { mutableListOf() }.add(workout)
    }
    return sessions.mapValues { (date, due) ->
        val completed = historyByDate[date].orEmpty().filter {
            it.date == date && it.isNormallyCompleted()
        }.mapTo(mutableSetOf()) { it.globalId }
        DailyWorkoutGoal(due.map { ScheduledWorkout(it, it.globalId in completed) })
    }
}
