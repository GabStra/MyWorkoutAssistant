package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.sync.HistorySyncSnapshot
import com.gabstra.myworkoutassistant.shared.withoutSamplesForUpdate
import java.util.UUID

/** Version ties can contain real edits. Only skip an exact persisted match. */
internal fun <T : Any> changedHistoryRows(
    incoming: List<T>,
    existing: List<T>,
    id: (T) -> UUID,
    version: (T) -> UInt,
): List<T> {
    if (incoming.isEmpty()) return emptyList()
    val byId = existing.associateBy(id)
    return incoming.filter { row ->
        val old = byId[id(row)]
        old == null || (version(row) >= version(old) && row != old)
    }
}

/** A watch-only row is harmless; a skipped phone row cannot be acknowledged as applied. */
internal fun phoneHistoryWasNotFullyApplied(
    protectedIds: Set<UUID>, incomingHistoryIds: Set<UUID>, phoneHistoryIds: Set<UUID>?,
): Boolean = protectedIds.any { it in incomingHistoryIds || it in phoneHistoryIds.orEmpty() }

/** Merge a partial phone backup without deleting watch-only sessions or their children.
 * The caller owns the database transaction covering the whole backup. */
internal suspend fun mergeIncomingWorkoutHistory(
    database: AppDatabase,
    backup: AppBackup,
    protectedHistoryIds: Set<UUID> = emptySet(),
    localSnapshot: HistorySyncSnapshot? = null,
    replaceIds: Set<UUID> = emptySet(),
) {
    val local = localSnapshot ?: HistorySyncSnapshot.load(database)
    val histories = database.workoutHistoryDao()
    // A restore supersedes the whole child collection, including removed and lower-version
    // rows. Keep the parent in place so omitted biosignals and unrelated records survive.
    for (id in replaceIds) {
        database.setHistoryDao().deleteByWorkoutHistoryId(id)
        database.restHistoryDao().deleteByWorkoutHistoryId(id)
        database.exerciseSessionProgressionDao().deleteByWorkoutHistoryId(id)
    }
    val activeIds = backup.WorkoutRecords.mapTo(mutableSetOf()) { it.workoutHistoryId }
    val existing = local.histories.associateBy { it.id }
    val incoming = backup.WorkoutHistories.filterNot { it.id in protectedHistoryIds }
    val inserts = mutableListOf<WorkoutHistory>()
    val updates = mutableListOf<WorkoutHistory>()
    val partial = mutableListOf<com.gabstra.myworkoutassistant.shared.WorkoutHistoryWithoutSamples>()
    for (row in incoming) {
        val old = existing[row.id]
        val active = row.id in activeIds
        when {
            old == null -> inserts.add(row)
            row.id !in replaceIds && !active && (old.isDone || !row.isDone) && row.version < old.version -> continue
            !active && row.isDone && backup.OmitCompletedHeartRateSamples == true -> {
                val patch = row.withoutSamplesForUpdate()
                if (patch != old.withoutSamplesForUpdate()) partial.add(patch)
            }
            row != old -> updates.add(row)
        }
    }
    // Never REPLACE an existing parent: its unchanged children are intentionally not rewritten.
    if (inserts.isNotEmpty()) histories.insertAll(*inserts.toTypedArray())
    if (updates.isNotEmpty()) histories.updateAll(*updates.toTypedArray())
    if (partial.isNotEmpty()) histories.updateWithoutSamples(*partial.toTypedArray())

    val sets = changedHistoryRows(
        backup.SetHistories.filterNot { it.workoutHistoryId in protectedHistoryIds },
        local.sets.filterNot { it.workoutHistoryId in replaceIds }, { it.id }, { it.version },
    )
    if (sets.isNotEmpty()) database.setHistoryDao().insertAll(*sets.toTypedArray())
    val rests = changedHistoryRows(
        backup.RestHistories.orEmpty().filterNot { it.workoutHistoryId in protectedHistoryIds },
        local.rests.filterNot { it.workoutHistoryId in replaceIds }, { it.id }, { it.version },
    )
    if (rests.isNotEmpty()) database.restHistoryDao().insertAll(*rests.toTypedArray())
    val incomingIds = incoming.mapTo(mutableSetOf()) { it.id }
    val steps = changedHistoryRows(
        backup.ExerciseSessionProgressions.filter { it.workoutHistoryId in incomingIds },
        local.progressions.filterNot { it.workoutHistoryId in replaceIds }, { it.id }, { it.version },
    )
    if (steps.isNotEmpty()) database.exerciseSessionProgressionDao().insertAll(*steps.toTypedArray())
}
