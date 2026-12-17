package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.sortedLatestFirst
import com.gabstra.myworkoutassistant.shared.workout.model.isNormallyCompleted
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartReadinessEvaluator
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

/**
 * One completed prior session together with every set row recorded for it.
 *
 * The rows are the source of truth for the read-only last-session page: exercise names and set
 * data are rendered from these stored records, never reconstructed from the current template.
 */
internal data class LastCompletedSession(
    val history: WorkoutHistory,
    val setHistories: List<SetHistory>,
    val restHistories: List<RestHistory>,
)

/**
 * Picks the most recent normally completed session for the same logical workout.
 *
 * Matching is by [WorkoutHistory.globalId], the identity shared by every version of a workout,
 * so an edit that created a new version does not hide the previous session. In-progress records
 * are rejected by [isNormallyCompleted] and the active session id is excluded explicitly as a
 * second guard. Other workouts (and therefore other profiles' stores) never match.
 */
internal fun selectLastCompletedSession(
    histories: List<WorkoutHistory>,
    workoutGlobalId: UUID,
    currentWorkoutHistoryId: UUID? = null,
): WorkoutHistory? {
    return histories
        .asSequence()
        .filter { it.isNormallyCompleted() }
        .filter { it.globalId == workoutGlobalId }
        .filter { currentWorkoutHistoryId == null || it.id != currentWorkoutHistoryId }
        .toList()
        .sortedLatestFirst()
        .firstOrNull()
}

/**
 * Chooses the workout snapshot to render for [history].
 *
 * The recorded version is preferred because its exercise names and set ids are exactly what the
 * user performed, including exercises that were later deleted from the current template. If the
 * version is gone or not executable, the current template is used and rows are matched by order.
 */
internal fun resolveLastSessionWorkout(
    history: WorkoutHistory,
    workouts: List<Workout>,
    currentWorkout: Workout,
): Workout {
    val recordedWorkout = workouts.firstOrNull { it.id == history.workoutId }
    return recordedWorkout
        ?.takeIf { WorkoutStartReadinessEvaluator.evaluate(it).isReady }
        ?: currentWorkout
}

/**
 * Returns a store copy where [workout] is startable in the read-only preview session machine.
 *
 * The copy is only ever passed to a transient preview view model; it is never persisted, so the
 * user's stored workout and prior history are left untouched.
 */
internal fun WorkoutStore.withStartableWorkout(workout: Workout): WorkoutStore {
    val startable = if (workout.enabled && workout.isActive) workout else workout.copy(
        enabled = true,
        isActive = true,
    )
    return copy(workouts = workouts.filterNot { it.id == startable.id } + startable)
}

private val setHistoryExecutionOrder: Comparator<SetHistory> =
    compareBy<SetHistory> { it.executionSequence ?: UInt.MAX_VALUE }
        .thenBy { it.startTime?.toString().orEmpty() }
        .thenBy { it.order }

/**
 * Maps stored set rows onto the ordered set ids of one exercise in the rendered state machine.
 *
 * Exact set-id matches are used first, which is the normal case when the recorded workout version
 * is still available. Remaining rows are zipped onto remaining states in execution order, which
 * covers a version whose set ids changed after the session was recorded. Rest rows are excluded
 * because they belong to rest display rows, not exercise set rows.
 */
internal fun matchSetHistoriesToStates(
    exerciseId: UUID,
    orderedSetIds: List<UUID>,
    histories: List<SetHistory>,
): Map<UUID, SetHistory> {
    if (orderedSetIds.isEmpty() || histories.isEmpty()) return emptyMap()

    val candidates = histories
        .filter { it.exerciseId == exerciseId }
        .filter { it.setData !is RestSetData }
        .sortedWith(setHistoryExecutionOrder)
    if (candidates.isEmpty()) return emptyMap()

    val bySetId = candidates.associateBy { it.setId }
    val assigned = LinkedHashMap<UUID, SetHistory>()
    val usedHistoryIds = mutableSetOf<UUID>()

    orderedSetIds.forEach { setId ->
        bySetId[setId]?.let { history ->
            assigned[setId] = history
            usedHistoryIds += history.id
        }
    }

    val remainingSetIds = orderedSetIds.filter { it !in assigned }
    val remainingHistories = candidates.filter { it.id !in usedHistoryIds }
    remainingSetIds.zip(remainingHistories).forEach { (setId, history) ->
        assigned[setId] = history
    }

    return assigned
}

/**
 * The name to display for an exercise in the last-session page.
 *
 * A recorded substitution snapshot wins because it is the name the user actually trained. When no
 * snapshot exists the name from the recorded workout version (or current template) is retained.
 */
internal fun resolveExerciseDisplayName(
    exercise: Exercise,
    historiesForExercise: List<SetHistory>,
): String {
    return historiesForExercise
        .firstNotNullOfOrNull { history ->
            history.exerciseNameSnapshot?.trim()?.takeIf { it.isNotEmpty() }
        }
        ?: exercise.name
}
