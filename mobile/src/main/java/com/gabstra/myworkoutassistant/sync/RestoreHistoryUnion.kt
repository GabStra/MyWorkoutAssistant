package com.gabstra.myworkoutassistant.sync

import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDeletion
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import java.util.UUID

private class HistoryUnionPreflightRollback : RuntimeException()

/** Execute the actual union in a rolled-back transaction before any restore files are touched. */
suspend fun validateHistoryUnionWithoutCommit(database: AppDatabase, backup: AppBackup) {
    try {
        database.withTransaction {
            restoreHistoryUnion(database, backup)
            throw HistoryUnionPreflightRollback()
        }
    } catch (_: HistoryUnionPreflightRollback) {
        // The transaction was intentionally rolled back; every other failure is propagated.
    }
}

/**
 * Non-destructively unions the history portion of a backup into the current profile.
 *
 * Existing sessions (and their children) are never cleared. Compatible completed
 * sessions are merged; incompatible content aborts the transaction for review.
 */
suspend fun restoreHistoryUnion(database: AppDatabase, backup: AppBackup) {
    database.withTransaction {
        val histories = backup.WorkoutHistories
        require(histories.map { it.id }.distinct().size == histories.size) {
            "Duplicate workout history IDs in backup"
        }
        val sets = backup.SetHistories
        val rests = backup.RestHistories.orEmpty()
        val progressions = backup.ExerciseSessionProgressions

        fun <T, K> requireUnique(rows: List<T>, key: (T) -> K, description: String) {
            require(rows.map(key).distinct().size == rows.size) { "Duplicate $description IDs in backup" }
        }
        requireUnique(sets, { it.id }, "set history")
        requireUnique(rests, { it.id }, "rest history")
        requireUnique(progressions, { it.id }, "progression")

        val historyIds = histories.mapTo(mutableSetOf()) { it.id }
        require(sets.all { it.workoutHistoryId in historyIds }) {
            "Backup set references a missing workout history"
        }
        require(rests.all { it.workoutHistoryId in historyIds }) {
            "Backup rest references a missing workout history"
        }
        require(progressions.all { it.workoutHistoryId in historyIds }) {
            "Backup progression references a missing workout history"
        }

        val tombstoneIds = backup.PhoneDeletedHistoryIds.orEmpty().toSet()
        val localDao = database.workoutHistoryDao()
        val liveIds = localDao.getAllWorkoutHistories().mapTo(mutableSetOf()) { it.id }
        require((tombstoneIds intersect historyIds).isEmpty()) {
            "Backup contains both live history and its deletion tombstone"
        }
        require((tombstoneIds intersect liveIds).isEmpty()) {
            "Backup deletion tombstone contradicts live local history"
        }

        for (history in histories) {
            val associatedSets = sets.filter { it.workoutHistoryId == history.id }
            val associatedRests = rests.filter { it.workoutHistoryId == history.id }
            val associatedProgressions = progressions.filter { it.workoutHistoryId == history.id }
            val store = WorkoutHistoryStore(
                WorkoutHistory = history,
                SetHistories = associatedSets,
                ExerciseInfos = emptyList(),
                WorkoutRecord = null,
                ExerciseSessionProgressions = associatedProgressions,
                RestHistories = associatedRests,
            )
            if (history.isDone) {
                appendHistoricalWatchHistory(database, store)
            } else {
                require(history.id !in localDao.getWorkoutHistoryDeletionIds()) { "Incomplete history was deleted locally" }
                val existing = localDao.getWorkoutHistoryById(history.id)
                require(existing == null || existing == history) { "Incomplete workout versions differ" }
                for (row in associatedSets) database.setHistoryDao().getSetHistoryById(row.id)?.let {
                    require(it == row) { "Set identity collision" }
                }
                for (row in associatedRests) database.restHistoryDao().getById(row.id)?.let {
                    require(it == row) { "Rest identity collision" }
                }
                for (row in associatedProgressions) database.exerciseSessionProgressionDao().getExerciseSessionProgressionById(row.id)?.let {
                    require(it == row) { "Progression identity collision" }
                }
                if (existing == null) localDao.insert(history)
                val newSets = associatedSets.filter { database.setHistoryDao().getSetHistoryById(it.id) == null }
                val newRests = associatedRests.filter { database.restHistoryDao().getById(it.id) == null }
                val newProgressions = associatedProgressions.filter {
                    database.exerciseSessionProgressionDao().getExerciseSessionProgressionById(it.id) == null
                }
                if (newSets.isNotEmpty()) database.setHistoryDao().insertAll(*newSets.toTypedArray())
                if (newRests.isNotEmpty()) database.restHistoryDao().insertAll(*newRests.toTypedArray())
                if (newProgressions.isNotEmpty()) database.exerciseSessionProgressionDao().insertAll(*newProgressions.toTypedArray())
            }
        }

        if (tombstoneIds.isNotEmpty()) {
            val ids = tombstoneIds.map(::WorkoutHistoryDeletion)
            localDao.insertDeletionTombstones(ids)
        }
    }
}
