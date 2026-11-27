package com.gabstra.myworkoutassistant.shared.workout.persistence

import android.util.Log
import com.gabstra.myworkoutassistant.shared.CompletionRecovery
import com.gabstra.myworkoutassistant.shared.IWorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.replaceSetsInExerciseRecursively
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.backupGson
import com.gabstra.myworkoutassistant.shared.workout.history.CompletedExerciseSessionMerge
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.withLock
import com.gabstra.myworkoutassistant.shared.CompletionSyncMutex

/**
 * Single implementation of "apply a completed session to its workout template".
 *
 * Both the watch completion producer (which writes the journal) and the phone receiver that
 * ingests completed watch histories must use this so their workout components stay identical.
 */
object CompletedSessionWorkoutMerger {
    fun merge(
        templateComponents: List<WorkoutComponent>,
        exercises: List<Exercise>,
        mergeByExerciseId: Map<UUID, CompletedExerciseSessionMerge>,
    ): List<WorkoutComponent> {
        var components = templateComponents
        for (exercise in exercises) {
            val merge = mergeByExerciseId[exercise.id] ?: continue
            components = replaceSetsInExerciseRecursively(components, exercise, merge.mergedSets())
        }
        for (exercise in exercises) {
            if (!exercise.requiresLoadCalibration) continue
            components = updateExerciseById(components, exercise.id) { it.copy(requiresLoadCalibration = false) }
        }
        return components
    }

    private fun updateExerciseById(
        components: List<WorkoutComponent>,
        exerciseId: UUID,
        transform: (Exercise) -> Exercise,
    ): List<WorkoutComponent> = components.map { component ->
        when (component) {
            is Exercise -> if (component.id == exerciseId) transform(component) else component
            is Superset -> component.copy(
                exercises = component.exercises.map { exercise ->
                    if (exercise.id == exerciseId) transform(exercise) else exercise
                }
            )
            else -> component
        }
    }
}

class CompletionRecoveryService(private val dao: WorkoutHistoryDao, private val repository: IWorkoutStoreRepository) {
    internal suspend fun apply(intent: CompletionRecovery, publish: (WorkoutStore) -> Unit = {}) {
        val gson = backupGson()
        val baseline = gson.fromJson(intent.baseline, Workout::class.java)
        val desired = gson.fromJson(intent.desired, Workout::class.java)
        val updated = repository.updateWorkoutStoreAtomically { store ->
            val current = store.workouts.singleOrNull { it.id == baseline.id }
                ?: throw IllegalStateException("Completion recovery workout is missing or duplicated")
            if (current.workoutComponents != baseline.workoutComponents && current.workoutComponents != desired.workoutComponents) {
                throw IllegalStateException("Completion recovery conflicts with newer workout edits")
            }
            store.copy(workouts = store.workouts.map { if (it.id == baseline.id) it.copy(workoutComponents = desired.workoutComponents) else it })
        } ?: throw IllegalStateException("Completion recovery was not saved")
        publish(updated)
        dao.deleteCompletionRecovery(intent.historyId)
    }

    /** Returns unresolved history IDs so callers can keep failures visible until resolved. */
    suspend fun recoverPending(): List<java.util.UUID> = CompletionSyncMutex.mutex.withLock {
        val unresolved = mutableListOf<java.util.UUID>()
        for (intent in dao.getPendingCompletionRecoveries()) {
            try { apply(intent) } catch (exception: Exception) {
                if (exception is CancellationException) throw exception
                unresolved.add(intent.historyId)
                Log.e("CompletionRecovery", "Unable to recover completed workout ${intent.historyId}", exception)
            }
        }
        unresolved
    }

    /** Explicit user choice: keep the existing workout; completed history remains untouched. */
    suspend fun keepCurrentWorkout(historyIds: Collection<java.util.UUID>) = CompletionSyncMutex.mutex.withLock {
        for (historyId in historyIds) dao.deleteCompletionRecovery(historyId)
        dao.deleteCompletionSyncJournal(historyIds.toList())
    }
}
