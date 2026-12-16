package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import java.util.UUID

/** A watch-only row is harmless; a skipped phone row cannot be acknowledged as applied. */
internal fun phoneHistoryWasNotFullyApplied(
    protectedIds: Set<UUID>, incomingHistoryIds: Set<UUID>, phoneHistoryIds: Set<UUID>?,
): Boolean = protectedIds.any { it in incomingHistoryIds || it in phoneHistoryIds.orEmpty() }

/** Merge a partial phone backup without deleting watch-only sessions or their children.
 * The caller owns the database transaction covering the whole backup. */
internal suspend fun mergeIncomingWorkoutHistory(database: AppDatabase, backup: AppBackup, protectedHistoryIds: Set<java.util.UUID> = emptySet()) {
    val histories = database.workoutHistoryDao()
    val activeIds = backup.WorkoutRecords.mapTo(mutableSetOf()) { it.workoutHistoryId }
    val (active, regular) = backup.WorkoutHistories.filterNot { it.id in protectedHistoryIds }.partition { it.id in activeIds }
    if (active.isNotEmpty()) histories.upsertAllPreservingChildren(*active.toTypedArray())
    if (regular.isNotEmpty()) {
        if (backup.OmitCompletedHeartRateSamples == true) {
            histories.insertCompactCompletedWithVersionCheck(*regular.toTypedArray())
        } else {
            histories.insertAllWithVersionCheck(*regular.toTypedArray())
        }
    }
    database.setHistoryDao().insertAllWithVersionCheck(*backup.SetHistories.filterNot { it.workoutHistoryId in protectedHistoryIds }.toTypedArray())
    backup.RestHistories.orEmpty().filterNot { it.workoutHistoryId in protectedHistoryIds }.takeIf { it.isNotEmpty() }?.let {
        database.restHistoryDao().insertAllWithVersionCheck(*it.toTypedArray())
    }
    val incomingHistoryIds = backup.WorkoutHistories.mapTo(mutableSetOf()) { it.id }
    val validProgressions = backup.ExerciseSessionProgressions.filter { it.workoutHistoryId in incomingHistoryIds && it.workoutHistoryId !in protectedHistoryIds }
    database.exerciseSessionProgressionDao().insertAllWithVersionCheck(*validProgressions.toTypedArray())
}
