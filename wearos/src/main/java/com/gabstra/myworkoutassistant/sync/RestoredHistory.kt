package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.sync.CompletedHistoryDigest
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import java.util.UUID

/** Select replacements inside the same transaction as the ordinary merge. Never interpret
 * absence from a phone backup as permission to delete a session on the watch. */
internal suspend fun restoredHistoryReplacements(
    db: AppDatabase,
    backup: AppBackup,
    local: HistorySyncSnapshot,
    protected: Set<UUID>,
): Set<UUID> {
    val request = backup.PendingHistoryRestore ?: return emptySet()
    require(backup.SyncSenderId != null && backup.SyncGeneration != null && backup.IncludeWorkoutStore == true)
    // A child's UUID must not be used to take a set, rest or progression away from
    // a different session (especially one that has not reached the phone yet).
    fun <T> requireSameOwners(before: List<T>, after: List<T>, id: (T) -> UUID, owner: (T) -> UUID?) {
        val existing = before.associateBy(id)
        for (row in after) {
            val original = existing[id(row)] ?: continue
            require(owner(original) == owner(row)) { "Restore would reparent a workout history row" }
        }
    }
    requireSameOwners(local.sets, backup.SetHistories, { it.id }, { it.workoutHistoryId })
    requireSameOwners(local.rests, backup.RestHistories.orEmpty(), { it.id }, { it.workoutHistoryId })
    requireSameOwners(local.progressions, backup.ExerciseSessionProgressions, { it.id }, { it.workoutHistoryId })
    val rows = backup.WorkoutHistories.associateBy { it.id }
    val existing = local.histories.associateBy { it.id }
    val sets = backup.SetHistories.groupBy { it.workoutHistoryId }
    val rests = backup.RestHistories.orEmpty().groupBy { it.workoutHistoryId }
    val steps = backup.ExerciseSessionProgressions.groupBy { it.workoutHistoryId }
    val pending = db.workoutHistoryDao().getCompletionSyncJournal().mapTo(hashSetOf()) { it.historyId }
    pending.addAll(db.workoutRecordDao().getAll().map { it.workoutHistoryId })
    val replace = mutableSetOf<UUID>()
    for (id in request.ids) {
        val incoming = requireNotNull(rows[id])
        require(incoming.isDone && id.toString() in backup.PhoneCompletedHistoryDigests.orEmpty())
        val old = existing[id] ?: continue
        if (!old.isDone || id in pending) {
            check(id !in protected && old.isDone) { "Restore overlaps an active or unsynced workout" }
            continue
        }
        if (id !in protected) continue
        val proof = local.proofs.getValue(id.toString())
        val components = backup.PhoneCompletedHistorySampleComponents?.get(id.toString()).orEmpty()
        // The wire omits raw samples. Preserve any watch-only stream for normal recovery.
        if (proof.components.any { (key, digest) -> components[key] != digest }) continue
        val children = sets[id].orEmpty()
        val pauses = rests[id].orEmpty()
        val progressions = steps[id].orEmpty()
        val expected = backup.PhoneCompletedHistorySamplelessDigests?.get(id.toString())
        require(CompletedHistoryDigest.withoutSamples(incoming, children, pauses, progressions) == expected) {
            "Incomplete restored session"
        }
        if (request.referencesOnly) {
            val phone = children.associateBy { it.id }
            val rebound = local.sets.filter { it.workoutHistoryId == id }.map { set ->
                val definition = phone[set.id]?.exerciseDefinitionIdSnapshot
                if (definition == null || set.exerciseDefinitionIdSnapshot == null) set
                else set.copy(exerciseDefinitionIdSnapshot = definition)
            }
            if (CompletedHistoryDigest.withoutSamples(old, rebound,
                    local.rests.filter { it.workoutHistoryId == id },
                    local.progressions.filter { it.workoutHistoryId == id }) != expected) continue
        }
        replace.add(id)
    }
    return replace
}
