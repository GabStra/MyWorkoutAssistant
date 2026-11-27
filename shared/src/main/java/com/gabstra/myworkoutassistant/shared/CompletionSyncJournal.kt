package com.gabstra.myworkoutassistant.shared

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
): CompletionSyncReconciliation {
    validateIncomingIdentity(previous, sender, generation, journal, current, incoming, incomingHistoryIds, senderIsRetired)
    if (journal.isEmpty()) {
        return CompletionSyncReconciliation(emptyList(), incoming, retainedPendingJournal = false)
    }
    check(incoming != null) { "Sync omitted workout changes needed by this watch" }
    val incomingStore = requireNotNull(incoming)
    val gson = backupGson()
    val latestByWorkout = journal.map { entry -> entry to gson.fromJson(entry.desired, Workout::class.java) }
        .groupBy { it.second.id }
    latestByWorkout.forEach { (workoutId, entries) ->
        val desired = entries.last().second
        val local = current.workouts.singleOrNull { it.id == workoutId }
        check(local != null && local.workoutComponents == desired.workoutComponents) {
            "Phone and watch workout changes conflict; reconcile them before syncing"
        }
        val remote = incomingStore.workouts.singleOrNull { it.id == workoutId }
        check(remote != null) { "Phone and watch workout changes conflict; sync again after reconciling them" }
        check(remote.workoutComponents == desired.workoutComponents) {
            "Phone and watch workout changes conflict; sync again after reconciling them"
        }
    }
    return CompletionSyncReconciliation(journal.map { it.historyId }, incomingStore, retainedPendingJournal = false)
}

/** Backwards-compatible entry point returning only the resolved history ids. */
fun validateIncomingCompletionSync(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, current: WorkoutStore, incoming: WorkoutStore?,
    incomingHistoryIds: Set<UUID>, senderIsRetired: Boolean = false,
    incomingSetHistories: List<SetHistory> = emptyList(),
): List<UUID> = reconcileIncomingCompletionSync(
    previous, sender, generation, journal, current, incoming,
    incomingHistoryIds, senderIsRetired, incomingSetHistories,
).journalIds

private fun validateIncomingIdentity(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, current: WorkoutStore, incoming: WorkoutStore?,
    incomingHistoryIds: Set<UUID>, senderIsRetired: Boolean,
) {
    val versioned = !sender.isNullOrBlank() && generation != null && generation > 0
    require((sender == null && generation == null) || versioned) { "Incomplete sync snapshot identity" }
    if (!versioned) {
        check(previous == null && journal.isEmpty()) { "Legacy sync cannot safely replace this watch data" }
    } else if (previous != null) {
        check(!senderIsRetired) { "A replaced phone cannot sync older snapshots" }
        if (previous.sender == sender) {
            check(generation!! > previous.generation) { "Older sync snapshot rejected" }
        } else {
            check(incoming != null) { "A replacement phone must send the complete workout store" }
            val local = current.workouts.associate { it.id to it.workoutComponents }
            val remote = incoming.workouts.associate { it.id to it.workoutComponents }
            check(local == remote) { "Phone and watch workout changes conflict; reconcile them before syncing" }
        }
    }
    if (journal.isEmpty()) return
    check(journal.all { it.historyId in incomingHistoryIds }) { "Phone snapshot does not contain completed watch histories" }
    check(incoming != null) { "Sync omitted workout changes needed by this watch" }
}
