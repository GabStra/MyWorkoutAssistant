package com.gabstra.myworkoutassistant.shared.workout.presentation

import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory

fun orderWorkoutsForPresentation(workouts: List<Workout>): List<Workout> =
    groupWorkoutsForPresentation(workouts).flatten()

/** Keep each session at its first position; prescription order only applies inside it. */
fun groupWorkoutsForPresentation(workouts: List<Workout>): List<List<Workout>> =
    workouts.groupBy { Triple(it.workoutPlanId, it.recurringSessionId, if (it.recurringSessionId == null) it.id else null) }
        .values.map { group -> group.sortedBy { it.prescriptionOrdinal ?: Int.MAX_VALUE } }

/** Imported plans may already include the prescription label in the stored name. */
fun Workout.sessionDisplayName(): String {
    val label = prescriptionLabel?.trim()?.takeIf { it.isNotEmpty() } ?: return name
    if (recurringSessionId == null) return name
    return name.removePrefix("$label · ").removeSuffix(" · $label").ifBlank { name }
}

/** Never substitute the current template for a recording. Legacy rows may use their exact version. */
fun WorkoutHistory.prescriptionDisplayLabel(version: Workout?, prescriptionWord: String): String? {
    val legacy = version?.takeIf {
        recordedWorkoutName == null && it.id == workoutId && it.globalId == globalId &&
            (recurringSessionId == null || recurringSessionId == it.recurringSessionId)
    }
    if (recurringSessionId == null && legacy?.recurringSessionId == null) return null
    return (recordedPrescriptionLabel ?: legacy?.prescriptionLabel)?.takeIf { it.isNotBlank() }
        ?: (recordedPrescriptionOrdinal ?: legacy?.prescriptionOrdinal)?.let { "$prescriptionWord $it" }
        ?: prescriptionWord
}
