package com.gabstra.myworkoutassistant.shared.workout.session

import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.util.UUID

/** An enabled exercise that cannot contribute any executable work to a workout session. */
data class BlockedExercise(
    val exerciseId: UUID,
    val exerciseName: String,
)

/**
 * Why a stored workout cannot be turned into an executable session.
 *
 * Empty or rest-only exercises remain valid authoring/import/sync data. This blocker belongs
 * to the execution boundary only, so drafts are never rejected from the store.
 */
sealed interface WorkoutStartBlocker {
    /** Enabled exercises that have no real work set (empty, or only rest/warm-up/calibration). */
    data class ExercisesWithoutSets(val exercises: List<BlockedExercise>) : WorkoutStartBlocker
    data object NoExecutableExercises : WorkoutStartBlocker
    data object WorkoutUnavailable : WorkoutStartBlocker
}

data class WorkoutStartReadiness(
    val blocker: WorkoutStartBlocker? = null,
) {
    val isReady: Boolean get() = blocker == null

    val blockedExercises: List<BlockedExercise>
        get() = (blocker as? WorkoutStartBlocker.ExercisesWithoutSets)?.exercises.orEmpty()
}

/**
 * Shared execution-boundary validation. An exercise without a work set is a valid draft, but
 * it cannot produce executable work in a session: it would create a phantom container, an
 * empty state machine, or an empty superset round that silently drops a partner's sets. Block
 * the start instead of omitting the incomplete exercise.
 */
object WorkoutStartReadinessEvaluator {
    fun evaluate(workout: Workout): WorkoutStartReadiness {
        val enabledComponents = workout.workoutComponents.filter { it.enabled }
        if (enabledComponents.isEmpty()) {
            return WorkoutStartReadiness(WorkoutStartBlocker.NoExecutableExercises)
        }

        val exercisesWithoutSets = buildList<Exercise> {
            enabledComponents.forEach { component ->
                when (component) {
                    is Exercise -> {
                        if (!WorkoutExecutableSets.hasExecutableWorkSet(component)) add(component)
                    }
                    is Superset -> {
                        component.exercises
                            .filter { it.enabled && !WorkoutExecutableSets.hasExecutableWorkSet(it) }
                            .forEach(::add)
                    }
                    is Rest -> Unit
                }
            }
        }
        if (exercisesWithoutSets.isNotEmpty()) {
            return WorkoutStartReadiness(
                WorkoutStartBlocker.ExercisesWithoutSets(
                    exercisesWithoutSets
                        .distinctBy { it.id }
                        .map { BlockedExercise(exerciseId = it.id, exerciseName = it.name) }
                )
            )
        }

        val hasExecutableComponent = enabledComponents.any { component ->
            when (component) {
                is Exercise -> WorkoutExecutableSets.hasExecutableWorkSet(component)
                is Rest -> true
                is Superset -> component.exercises.any(WorkoutExecutableSets::hasExecutableWorkSet)
            }
        }
        if (!hasExecutableComponent) {
            return WorkoutStartReadiness(WorkoutStartBlocker.NoExecutableExercises)
        }

        return WorkoutStartReadiness()
    }
}

/** Result of a platform resume attempt. Rejections must never run the success continuation. */
enum class SessionResumeOutcome {
    RESUMED,
    NOT_RESUMED,
}
