package com.gabstra.myworkoutassistant.shared.workout.persistence

import android.util.Log
import com.gabstra.myworkoutassistant.shared.CompletionRecovery
import com.gabstra.myworkoutassistant.shared.CompletionSyncJournal
import com.gabstra.myworkoutassistant.shared.CompletionSyncMutex
import com.gabstra.myworkoutassistant.shared.IWorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.replaceSetsInExerciseRecursively
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.backupGson
import com.gabstra.myworkoutassistant.shared.isTemporarySessionOnlySetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.workout.history.CompletedExerciseSessionMerge
import com.gabstra.myworkoutassistant.shared.workout.history.ExerciseSessionReconstruction
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.withLock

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

class CompletionRecoveryService(
    private val dao: WorkoutHistoryDao,
    private val repository: IWorkoutStoreRepository,
    /** Session evidence used to repair rows written before the persisted-baseline fix. */
    private val setHistoryDao: SetHistoryDao? = null,
    private val restHistoryDao: RestHistoryDao? = null,
) {
    internal suspend fun apply(intent: CompletionRecovery, publish: (WorkoutStore) -> Unit = {}) {
        val gson = backupGson()
        val baseline = gson.fromJson(intent.baseline, Workout::class.java)
        val desired = gson.fromJson(intent.desired, Workout::class.java)
        // Reads happen before the store lock; the merge below is pure.
        val legacyEvidence = if (intent.producerVersion < CompletionRecovery.CURRENT_PRODUCER_VERSION) {
            loadLegacyEvidence(intent)
        } else {
            null
        }
        var reconciledJournal: String? = null
        val updated = repository.updateWorkoutStoreAtomically { store ->
            val current = store.workouts.singleOrNull { it.id == baseline.id }
                ?: throw IllegalStateException("Completion recovery workout is missing or duplicated")
            val components = when {
                // Baseline is the definition that was stored at completion time.
                current.workoutComponents == baseline.workoutComponents -> desired.workoutComponents
                // Store write landed but the recovery row was not deleted yet.
                current.workoutComponents == desired.workoutComponents -> current.workoutComponents
                // Pre-fix rows stored the session-hydrated copy as the baseline, so a plain
                // comparison misreads legitimately hydrated values as newer edits. Rebuild the
                // completion from the persisted definition plus this session's own histories.
                legacyEvidence != null -> {
                    val reconciled = reconcileLegacyRecovery(legacyEvidence, current)
                        ?: throw IllegalStateException("Completion recovery conflicts with newer workout edits")
                    if (reconciled.workoutComponents != current.workoutComponents) {
                        reconciledJournal = gson.toJson(reconciled)
                    }
                    reconciled.workoutComponents
                }
                else -> throw IllegalStateException("Completion recovery conflicts with newer workout edits")
            }
            store.copy(workouts = store.workouts.map { if (it.id == current.id) it.copy(workoutComponents = components) else it })
        } ?: throw IllegalStateException("Completion recovery was not saved")
        reconciledJournal?.let { json ->
            if (dao.getCompletionSyncJournal().any { it.historyId == intent.historyId }) {
                dao.saveCompletionSyncJournal(CompletionSyncJournal(intent.historyId, json))
            }
        }
        publish(updated)
        dao.deleteCompletionRecovery(intent.historyId)
    }

    /** Session rows that can repair a legacy (hydrated-baseline) recovery intent. */
    private data class LegacyEvidence(
        val history: WorkoutHistory,
        val setHistories: List<SetHistory>,
        val restHistories: List<RestHistory>,
    )

    private suspend fun loadLegacyEvidence(intent: CompletionRecovery): LegacyEvidence? {
        val setDao = setHistoryDao ?: return null
        val restDao = restHistoryDao ?: return null
        val history = dao.getWorkoutHistoryById(intent.historyId) ?: return null
        if (!history.isDone) return null
        val setHistories = setDao.getSetHistoriesByWorkoutHistoryId(intent.historyId)
        val restHistories = restDao.getByWorkoutHistoryId(intent.historyId)
        if (setHistories.isEmpty() && restHistories.isEmpty()) return null
        return LegacyEvidence(history, setHistories, restHistories)
    }

    /**
     * Repairs a recovery row whose baseline was the session-hydrated workout copy.
     *
     * The repaired definition is derived from actual persisted evidence only: the workout
     * definition currently stored, the committed history row, and that history's own set/rest
     * rows. The legacy row's JSON is not trusted for values. Returns null when the stored
     * definition no longer anchors this session's recorded results (a structural edit or a
     * replaced workout), so the caller keeps the conflict visible instead of overwriting it.
     */
    private fun reconcileLegacyRecovery(evidence: LegacyEvidence, current: Workout): Workout? {
        // The session must belong to this exact workout version, not a replacement.
        val history = evidence.history
        if (history.workoutId != current.id || history.globalId != current.globalId) return null

        val exercises = current.flattenExercises()
        val exercisesById = exercises.associateBy { it.id }
        val setHistoriesByExerciseId = evidence.setHistories
            .filter { it.exerciseId != null && !isTemporarySessionOnlySetData(it.setData) }
            .groupBy { it.exerciseId!! }

        for ((exerciseId, histories) in setHistoriesByExerciseId) {
            val exercise = exercisesById[exerciseId] ?: return null
            val currentSetIds = exercise.sets.mapTo(mutableSetOf()) { it.id }
            // Warmup sets are generated per session and are not part of the template, so their
            // ids are expected to be absent. Any other missing set id means the stored
            // definition was structurally edited after completion.
            val unanchored = histories.any { setHistory ->
                !isWarmupSetData(setHistory.setData) && setHistory.setId !in currentSetIds
            }
            if (unanchored) return null
        }

        val exercisesWithEvidence = exercises.filter { exercise ->
            setHistoriesByExerciseId.containsKey(exercise.id) ||
                evidence.restHistories.any { it.exerciseId == exercise.id }
        }
        if (exercisesWithEvidence.isEmpty()) return null

        val mergeByExerciseId = exercisesWithEvidence.associate { exercise ->
            exercise.id to ExerciseSessionReconstruction.mergeCompletedSession(
                templateSets = exercise.sets,
                rawSetHistoriesForExercise = setHistoriesByExerciseId[exercise.id].orEmpty(),
                allRestHistories = evidence.restHistories,
                exerciseId = exercise.id,
                preservePrescription = ExerciseSessionReconstruction.shouldPreservePrescription(exercise),
            )
        }
        return current.copy(
            workoutComponents = CompletedSessionWorkoutMerger.merge(
                templateComponents = current.workoutComponents,
                exercises = exercisesWithEvidence,
                mergeByExerciseId = mergeByExerciseId,
            )
        )
    }
    private fun Workout.flattenExercises(): List<Exercise> = workoutComponents.flatMap { component ->
        when (component) {
            is Exercise -> listOf(component)
            is Superset -> component.exercises
            else -> emptyList()
        }
    }

    private fun isWarmupSetData(setData: SetData): Boolean = when (setData) {
        is WeightSetData -> setData.subCategory == SetSubCategory.WarmupSet
        is BodyWeightSetData -> setData.subCategory == SetSubCategory.WarmupSet
        is RestSetData -> setData.subCategory == SetSubCategory.WarmupSet
        else -> false
    }

    companion object {
        /** Production wiring: recovery needs the session DAOs to repair legacy rows. */
        fun forDatabase(database: com.gabstra.myworkoutassistant.shared.AppDatabase, repository: IWorkoutStoreRepository) =
            CompletionRecoveryService(
                database.workoutHistoryDao(),
                repository,
                database.setHistoryDao(),
                database.restHistoryDao(),
            )
    }

    /**
     * Recovers pending completion intents and returns the history IDs that are still unresolved.
     *
     * [allowLegacyApply] controls whether legacy rows (producerVersion <
     * [CompletionRecovery.CURRENT_PRODUCER_VERSION]) are reconciled. A legacy row's baseline is
     * the session-hydrated copy, so a value-only edit to a set that was actually performed is
     * indistinguishable from session hydration. Automatic recovery must therefore never rewrite
     * those values: such rows stay unresolved (and their sync journal untouched) until the user
     * explicitly chooses to apply the recorded session via [allowLegacyApply] = true.
     */
    suspend fun recoverPending(
        allowLegacyApply: Boolean = false,
    ): List<java.util.UUID> = CompletionSyncMutex.mutex.withLock {
        val unresolved = mutableListOf<java.util.UUID>()
        for (intent in dao.getPendingCompletionRecoveries()) {
            if (!allowLegacyApply && intent.isLegacy()) {
                // Leave the row and any queued sync journal intact for an explicit user decision.
                unresolved.add(intent.historyId)
                continue
            }
            try {
                apply(intent)
            } catch (exception: Exception) {
                if (exception is CancellationException) throw exception
                unresolved.add(intent.historyId)
                Log.e("CompletionRecovery", "Unable to recover completed workout ${intent.historyId}", exception)
            }
        }
        unresolved
    }

    /**
     * True when at least one pending row is a legacy (ambiguous-baseline) row that requires an
     * explicit user decision before it can be applied.
     */
    suspend fun hasAmbiguousLegacyPending(): Boolean = CompletionSyncMutex.mutex.withLock {
        dao.getPendingCompletionRecoveries().any { it.isLegacy() }
    }

    private fun CompletionRecovery.isLegacy(): Boolean =
        producerVersion < CompletionRecovery.CURRENT_PRODUCER_VERSION

    /** Explicit user choice: keep the existing workout; completed history remains untouched. */
    suspend fun keepCurrentWorkout(historyIds: Collection<java.util.UUID>) = CompletionSyncMutex.mutex.withLock {
        for (historyId in historyIds) dao.deleteCompletionRecovery(historyId)
        dao.deleteCompletionSyncJournal(historyIds.toList())
    }
}
