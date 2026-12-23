package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import androidx.room.Entity
import androidx.room.PrimaryKey
import java.util.UUID
import kotlinx.coroutines.sync.Mutex

/** Local-only proof that a completed watch workout has not yet been observed in a phone snapshot. */
@Entity(tableName = "completion_sync_journal")
data class CompletionSyncJournal(@PrimaryKey val historyId: UUID, val desired: String)

@Entity(tableName = "incoming_sync_fence")
data class IncomingSyncFence(@PrimaryKey val id: Int = 1, val sender: String, val generation: Long)

@Entity(tableName = "retired_sync_sender")
data class RetiredSyncSender(@PrimaryKey val sender: String)

/** Serializes the DB journal and file-backed workout store across completion and incoming sync. */
object CompletionSyncMutex { val mutex = Mutex() }

/**
 * Result of validating an incoming phone snapshot against local completed-workout journals.
 *
 * [storeToApply] is the snapshot the receiver must persist after conflict checks.
 */
data class CompletionSyncReconciliation(
    val journalIds: List<UUID>,
    val storeToApply: WorkoutStore?,
    val retainedPendingJournal: Boolean,
)

/**
 * Reject unknown, reordered, or completion-stale stores before applying any incoming data.
 *
 * A legacy completion merge can produce the same values as a deliberate phone edit. Without
 * provenance, reject that ambiguity rather than silently discarding the phone's changes.
 */
fun reconcileIncomingCompletionSync(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, current: WorkoutStore, incoming: WorkoutStore?,
    incomingHistoryIds: Set<UUID>, senderIsRetired: Boolean = false,
    incomingSetHistories: List<SetHistory> = emptyList(),
    restoringOrphans: Map<UUID, UUID> = emptyMap(),
): CompletionSyncReconciliation {
    validateIncomingIdentity(previous, sender, generation, journal, current, incoming, incomingHistoryIds, senderIsRetired)
    if (journal.isEmpty()) {
        return CompletionSyncReconciliation(emptyList(), incoming, retainedPendingJournal = false)
    }
    check(incoming != null) { "Sync omitted workout changes needed by this watch" }
    val incomingStore = requireNotNull(incoming)
    val gson = backupGson()
    val latestByWorkout = journal.map { entry -> entry to gson.fromJson(entry.desired, Workout::class.java) }
        // An older local reset could leave a journal but no history or recovery intent.
        // Only retire that proof when the same phone restores the completed session and
        // both stores already agree. Live entries for this workout still validate below.
        .filterNot { (entry, desired) ->
            if (previous == null || previous.sender != sender ||
                restoringOrphans[entry.historyId] != desired.id
            ) return@filterNot false
            val local = current.workouts.singleOrNull { it.id == desired.id }
            val remote = incomingStore.workouts.singleOrNull { it.id == desired.id }
            local != null && local.workoutComponents == remote?.workoutComponents
        }
        .groupBy { it.second.id }
    latestByWorkout.forEach { (workoutId, entries) ->
        val desired = entries.last().second
        val local = current.workouts.singleOrNull { it.id == workoutId }
        val remote = incomingStore.workouts.singleOrNull { it.id == workoutId }
        // The phone replaced this version and kept it only for history: it is never performed
        // again, so its template has nothing left to protect.
        if (remote != null && !remote.isActive && remote.nextVersionId != null) return@forEach
        if (local != null && local.workoutComponents == remote?.workoutComponents &&
            local.workoutComponents != desired.workoutComponents &&
            local.matchesRetiredCountdownKeys(desired, remote, current, incomingStore)
        ) return@forEach
        check(local != null && local.withoutMovements() == desired.withoutMovements()) {
            "Phone and watch workout changes conflict; reconcile them before syncing"
        }
        check(remote != null) { "Phone and watch workout changes conflict; sync again after reconciling them" }
        check(remote.withoutMovements() == desired.withoutMovements()) {
            "Phone and watch workout changes conflict; sync again after reconciling them"
        }
    }
    return CompletionSyncReconciliation(journal.map { it.historyId }, incomingStore, retainedPendingJournal = false)
}

// Movements are presentation: completing a workout never writes them, so linking one is no conflict.
private fun Workout.withoutMovements() = workoutComponents.map { component ->
    when (component) {
        is Exercise -> component.copy(movementRef = null)
        is Superset -> component.copy(exercises = component.exercises.map { it.copy(movementRef = null) })
        else -> component
    }
}

// A library cleanup can retire a generated countdown definition while a completion
// still references it. Only translate the old zero-weight key when both stores
// agree on its replacement. All session fields still participate in equality.
private fun Workout.matchesRetiredCountdownKeys(
    desired: Workout, remote: Workout, current: WorkoutStore, incoming: WorkoutStore,
): Boolean {
    fun legacyForm(exercise: Exercise): Exercise {
        if (exercise.exerciseType != ExerciseType.COUNTDOWN || exercise.bodyWeightPercentage != null) return exercise
        val definition = current.exerciseDefinitions.singleOrNull { it.id == exercise.exerciseDefinitionId }
            ?: return exercise
        if (definition.exerciseType != ExerciseType.COUNTDOWN || definition.bodyWeightPercentage != null ||
            incoming.exerciseDefinitions.singleOrNull { it.id == definition.id } != definition
        ) return exercise
        val oldId = definition.copy(bodyWeightPercentage = 0.0).legacyDefinitionId()
        if (current.exerciseDefinitions.any { it.id == oldId } || incoming.exerciseDefinitions.any { it.id == oldId }) return exercise
        return exercise.copy(exerciseDefinitionId = oldId, bodyWeightPercentage = 0.0)
    }
    // Exercise.equals omits the definition link and placement metadata.
    val gson = backupGson()
    fun exact(a: Exercise, b: Exercise) = gson.toJsonTree(a) == gson.toJsonTree(b)
    if (gson.toJsonTree(workoutComponents) != gson.toJsonTree(remote.workoutComponents)) return false
    val savedById = desired.workoutComponents.flatMap {
        when (it) {
            is Exercise -> listOf(it)
            is Superset -> it.exercises
            else -> emptyList()
        }
    }.associateBy { it.id }
    fun restoreKey(e: Exercise): Exercise {
        val saved = savedById[e.id] ?: return e
        return if (exact(e, saved)) e else legacyForm(e)
    }
    val restored = workoutComponents.map {
        when (it) {
            is Exercise -> restoreKey(it)
            is Superset -> it.copy(exercises = it.exercises.map(::restoreKey))
            else -> it
        }
    }
    return gson.toJsonTree(restored) == gson.toJsonTree(desired.workoutComponents)
}

/** Backwards-compatible entry point returning only the resolved history ids. */
fun validateIncomingCompletionSync(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, current: WorkoutStore, incoming: WorkoutStore?,
    incomingHistoryIds: Set<UUID>, senderIsRetired: Boolean = false,
    incomingSetHistories: List<SetHistory> = emptyList(),
    restoringOrphans: Map<UUID, UUID> = emptyMap(),
): List<UUID> = reconcileIncomingCompletionSync(
    previous, sender, generation, journal, current, incoming,
    incomingHistoryIds, senderIsRetired, incomingSetHistories, restoringOrphans,
).journalIds

internal fun validateSyncOrder(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, senderIsRetired: Boolean,
) {
    val versioned = !sender.isNullOrBlank() && generation != null && generation > 0
    require((sender == null && generation == null) || versioned) { "Incomplete sync snapshot identity" }
    if (!versioned) {
        check(previous == null && journal.isEmpty()) { "Legacy sync cannot safely replace this watch data" }
    } else if (previous != null) {
        check(!senderIsRetired) { "A replaced phone cannot sync older snapshots" }
        if (previous.sender == sender) {
            check(generation!! > previous.generation) { "Older sync snapshot rejected" }
        }
    }
}

private fun validateIncomingIdentity(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, current: WorkoutStore, incoming: WorkoutStore?,
    incomingHistoryIds: Set<UUID>, senderIsRetired: Boolean,
) {
    validateSyncOrder(previous, sender, generation, journal, senderIsRetired)
    if (previous != null && previous.sender != sender) {
        check(incoming != null) { "A replacement phone must send the complete workout store" }
        val local = current.workouts.associate { it.id to it.workoutComponents }
        val remote = incoming.workouts.associate { it.id to it.workoutComponents }
        check(local == remote) { "Phone and watch workout changes conflict; reconcile them before syncing" }
    }
    if (journal.isEmpty()) return
    check(journal.all { it.historyId in incomingHistoryIds }) { "Phone snapshot does not contain completed watch histories" }
    check(incoming != null) { "Sync omitted workout changes needed by this watch" }
}
