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

/** Reject unknown, reordered, or completion-stale stores before applying any incoming data. */
fun validateIncomingCompletionSync(
    previous: IncomingSyncFence?, sender: String?, generation: Long?,
    journal: List<CompletionSyncJournal>, current: WorkoutStore, incoming: WorkoutStore?,
    incomingHistoryIds: Set<UUID>, senderIsRetired: Boolean = false
): List<UUID> {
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
    if (journal.isEmpty()) return emptyList()
    check(journal.all { it.historyId in incomingHistoryIds }) { "Phone snapshot does not contain completed watch histories" }
    check(incoming != null) { "Sync omitted workout changes needed by this watch" }
    val gson = backupGson()
    val latestByWorkout = journal.map { entry -> entry to gson.fromJson(entry.desired, Workout::class.java) }
        .groupBy { it.second.id }
    latestByWorkout.forEach { (workoutId, entries) ->
        val desired = entries.last().second.workoutComponents
        val local = current.workouts.singleOrNull { it.id == workoutId }
        val remote = incoming.workouts.singleOrNull { it.id == workoutId }
        check(local != null && local.workoutComponents == desired && remote != null && remote.workoutComponents == desired) {
            "Phone and watch workout changes conflict; sync again after reconciling them"
        }
    }
    return journal.map { it.historyId }
}
