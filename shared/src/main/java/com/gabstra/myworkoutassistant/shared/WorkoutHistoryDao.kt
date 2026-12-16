package com.gabstra.myworkoutassistant.shared


import androidx.room.Dao;
import androidx.room.Insert;
import androidx.room.OnConflictStrategy;
import androidx.room.Query;
import androidx.room.Transaction
import androidx.room.Update
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

data class WorkoutHistoryIndexEntry(
    val id: UUID,
    val startTime: java.time.LocalDateTime,
    val isDone: Boolean,
    val version: UInt,
)

data class WorkoutHistoryWithoutSamples(
    val id: UUID,
    val workoutId: UUID,
    val date: LocalDate,
    val time: LocalTime,
    val startTime: java.time.LocalDateTime,
    val duration: Int,
    val restRmssdMs: Double?,
    val restSdnnMs: Double?,
    val sweatLossMl: Int?,
    val skinTempStartC: Float?,
    val skinTempMaxC: Float?,
    val heartRateSource: String?,
    val isDone: Boolean,
    val hasBeenSentToHealth: Boolean,
    val globalId: UUID,
    val version: UInt,
    val endReason: com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason,
    val runningResults: List<com.gabstra.myworkoutassistant.shared.running.RunningResult>,
    val recurringSessionId: UUID?,
    val origin: WorkoutHistoryOrigin,
    val startTimeKnown: Boolean,
    val durationKnown: Boolean,
    val recordedWorkoutName: String?,
    val recordedPrescriptionLabel: String?,
    val recordedPrescriptionOrdinal: Int?,
)

private fun WorkoutHistory.withoutSamplesForUpdate() = WorkoutHistoryWithoutSamples(
    id, workoutId, date, time, startTime, duration, restRmssdMs, restSdnnMs,
    sweatLossMl, skinTempStartC, skinTempMaxC, heartRateSource, isDone,
    hasBeenSentToHealth, globalId, version, endReason, runningResults,
    recurringSessionId, origin, startTimeKnown, durationKnown,
    recordedWorkoutName, recordedPrescriptionLabel, recordedPrescriptionOrdinal,
)

@Dao
interface WorkoutHistoryDao {
    @Query("""
        SELECT * FROM workout_history
        WHERE recurringSessionId = :sessionId
           OR (recurringSessionId IS NULL AND globalId IN (:globalIds)
               AND (:sessionId IS NULL OR recordedWorkoutName IS NULL))
        ORDER BY date, time, id
    """)
    suspend fun getSessionHistories(sessionId: UUID?, globalIds: List<UUID>): List<WorkoutHistory>

    @Query("""
        SELECT id, workoutId, date, time, duration, durationKnown, endReason, runningResults
        FROM workout_history WHERE isDone = 1 ORDER BY date, time, id
    """)
    suspend fun getPlanningSessions(): List<PlanningSession>

    @Query("SELECT historyId FROM workout_history_deletion")
    suspend fun getWorkoutHistoryDeletionIds(): List<UUID>

    @Query("SELECT historyId FROM workout_history_deletion")
    fun observeWorkoutHistoryDeletionIds(): kotlinx.coroutines.flow.Flow<List<UUID>>

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertDeletionTombstones(tombstones: List<WorkoutHistoryDeletion>)

    @Query("DELETE FROM workout_history_deletion WHERE historyId IN (:ids)")
    suspend fun deleteDeletionTombstones(ids: List<UUID>)

    @Transaction
    suspend fun restoreHistories(histories: List<WorkoutHistory>) {
        if (histories.isEmpty()) return
        deleteDeletionTombstones(histories.map { it.id })
        insertAll(*histories.toTypedArray())
    }

    @Query("DELETE FROM workout_history WHERE id IN (:ids)")
    suspend fun deleteHistoriesByIds(ids: List<UUID>)

    @Query("SELECT * FROM workout_history WHERE workoutId IN (:workoutIds)")
    suspend fun getWorkoutHistoriesByWorkoutIds(workoutIds: List<UUID>): List<WorkoutHistory>

    /** Record only existing completed rows, then remove those rows atomically. */
    @Transaction
    suspend fun deleteCompletedHistoriesWithTombstones(ids: List<UUID>) {
        if (ids.isEmpty()) return
        val completedIds = getCompletedWorkoutHistoriesByIds(ids).map { it.id }
        if (completedIds.isEmpty()) return
        insertDeletionTombstones(completedIds.map(::WorkoutHistoryDeletion))
        deleteHistoriesByIds(completedIds)
    }

    /** Tombstone all completed sessions in this profile, leaving incomplete sessions untouched. */
    @Transaction
    suspend fun deleteAllCompletedHistoriesWithTombstones() {
        deleteCompletedHistoriesWithTombstones(getCompletedWorkoutHistoryIds())
    }

    @Transaction
    suspend fun deleteAllHistoriesWithCompletedTombstones() {
        deleteAllCompletedHistoriesWithTombstones()
        deleteAll()
    }

    @Transaction
    suspend fun deleteWorkoutHistoriesForWorkoutsWithTombstones(workoutIds: List<UUID>) {
        if (workoutIds.isEmpty()) return
        val histories = getWorkoutHistoriesByWorkoutIds(workoutIds)
        val completedIds = histories.filter { it.isDone }.map { it.id }
        val incompleteIds = histories.filterNot { it.isDone }.map { it.id }
        deleteCompletedHistoriesWithTombstones(completedIds)
        if (incompleteIds.isNotEmpty()) deleteHistoriesByIds(incompleteIds)
    }

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun saveCompletionSyncJournal(entry: CompletionSyncJournal)

    @Query("SELECT * FROM completion_sync_journal ORDER BY rowid")
    suspend fun getCompletionSyncJournal(): List<CompletionSyncJournal>

    @Query("""
        SELECT j.historyId FROM completion_sync_journal j
        WHERE NOT EXISTS (SELECT 1 FROM workout_history h WHERE h.id = j.historyId)
          AND NOT EXISTS (SELECT 1 FROM completion_recovery r WHERE r.historyId = j.historyId)
    """)
    suspend fun getOrphanedCompletionIds(): List<UUID>

    @Query("DELETE FROM completion_sync_journal")
    suspend fun clearCompletionJournal()

    @Query("DELETE FROM completion_recovery")
    suspend fun clearCompletionRecovery()

    @Query("DELETE FROM completion_sync_journal WHERE historyId IN (:ids)")
    suspend fun deleteCompletionSyncJournal(ids: List<UUID>)

    @Query("SELECT EXISTS(SELECT 1 FROM retired_sync_sender WHERE sender = :sender)")
    suspend fun isRetiredSyncSender(sender: String): Boolean

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun retireSyncSender(sender: RetiredSyncSender)

    @Query("SELECT * FROM incoming_sync_fence WHERE id = 1")
    suspend fun getIncomingSyncFence(): IncomingSyncFence?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun saveIncomingSyncFence(fence: IncomingSyncFence)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun saveCompletionRecovery(intent: CompletionRecovery)

    @Query("SELECT * FROM completion_recovery ORDER BY rowid")
    suspend fun getPendingCompletionRecoveries(): List<CompletionRecovery>

    @Query("SELECT * FROM completion_recovery WHERE historyId = :id")
    suspend fun getCompletionRecovery(id: UUID): CompletionRecovery?

    @Query("DELETE FROM completion_recovery WHERE historyId = :id")
    suspend fun deleteCompletionRecovery(id: UUID)

    @Query("SELECT * FROM workout_history WHERE id = :id")
    suspend fun getWorkoutHistoryById(id: UUID): WorkoutHistory?

    @Query("SELECT * FROM workout_history WHERE id IN (:ids)")
    suspend fun getWorkoutHistoriesByIds(ids: List<UUID>): List<WorkoutHistory>

    //create a query to check if a workout history exists for a specific workout that returns a bool
    @Query("SELECT EXISTS(SELECT * FROM workout_history WHERE workoutId = :workoutId)")
    suspend fun workoutHistoryExistsByWorkoutId(workoutId: UUID): Boolean

    @Query(
        """
        SELECT * FROM workout_history
        WHERE workoutId = :workoutId AND isDone = :isDone
        ORDER BY startTime DESC, version DESC, time DESC, date DESC, id DESC
        LIMIT 1
        """
    )
    suspend fun getLatestWorkoutHistoryByWorkoutId(workoutId: UUID,isDone: Boolean = true): WorkoutHistory?

    @Query(
        """
        SELECT * FROM workout_history
        WHERE workoutId = :workoutId AND isDone = 1 AND id != :excludedId
        ORDER BY startTime DESC, version DESC, time DESC, date DESC, id DESC
        LIMIT :limit
        """
    )
    suspend fun getRecentDoneWorkoutHistoriesByWorkoutId(
        workoutId: UUID,
        excludedId: UUID,
        limit: Int,
    ): List<WorkoutHistory>

    @Query("SELECT * FROM workout_history WHERE hasBeenSentToHealth = :hasBeenSentToHealth")
    suspend fun getWorkoutHistoriesByHasBeenSentToHealth(hasBeenSentToHealth: Boolean): List<WorkoutHistory>

    @Query("SELECT * FROM workout_history")
    suspend fun getAllWorkoutHistories(): List<WorkoutHistory>

    @Query("SELECT id, startTime, isDone, version FROM workout_history")
    suspend fun getWorkoutHistoryIndex(): List<WorkoutHistoryIndexEntry>

    //get all workoutHistories with isDone = true
    @Query("SELECT * FROM workout_history WHERE isDone = :isDone")
    suspend fun getAllWorkoutHistoriesByIsDone(isDone: Boolean = true): List<WorkoutHistory>

    @Query("SELECT id FROM workout_history WHERE isDone = 1")
    suspend fun getCompletedWorkoutHistoryIds(): List<UUID>

    @Query("SELECT * FROM workout_history WHERE isDone = 1 AND id IN (:ids)")
    suspend fun getCompletedWorkoutHistoriesByIds(ids: List<UUID>): List<WorkoutHistory>

    @Query(
        """
        SELECT * FROM workout_history
        WHERE isDone = 1
        AND date >= :startInclusive
        AND date <= :endInclusive
        ORDER BY startTime ASC, date ASC, time ASC, id ASC
        """
    )
    suspend fun getCompletedWorkoutHistoriesBetweenInclusive(
        startInclusive: LocalDate,
        endInclusive: LocalDate,
    ): List<WorkoutHistory>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(workoutHistory: WorkoutHistory)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertAll(vararg workoutHistories: WorkoutHistory)

    @Update
    suspend fun update(workoutHistory: WorkoutHistory)

    @Update
    suspend fun updateAll(vararg workoutHistories: WorkoutHistory)

    /** UPDATE existing parent rows: SQLite REPLACE would cascade-delete their child records. */
    @Transaction
    suspend fun upsertAllPreservingChildren(vararg workoutHistories: WorkoutHistory) {
        if (workoutHistories.isEmpty()) return
        val existingIds = getWorkoutHistoryIndex().mapTo(mutableSetOf()) { it.id }
        val (updates, inserts) = workoutHistories.partition { it.id in existingIds }
        if (inserts.isNotEmpty()) insertAll(*inserts.toTypedArray())
        if (updates.isNotEmpty()) updateAll(*updates.toTypedArray())
    }

    @Update(entity = WorkoutHistory::class)
    suspend fun updateWithoutSamples(vararg histories: WorkoutHistoryWithoutSamples)

    @Query("SELECT * FROM workout_history WHERE workoutId = :workoutId")
    suspend fun getWorkoutsByWorkoutId(workoutId: UUID): List<WorkoutHistory>


    @Query("SELECT * FROM workout_history WHERE workoutId = :workoutId ORDER BY date")
    suspend fun getWorkoutsByWorkoutIdByDateAsc(workoutId: UUID): List<WorkoutHistory>

    @Query("SELECT * FROM workout_history WHERE workoutId = :workoutId AND date = :date")
    suspend fun getWorkoutsByWorkoutIdAndDate(workoutId: UUID, date: LocalDate): List<WorkoutHistory>

    @Query("DELETE FROM workout_history WHERE id = :id")
    suspend fun deleteById(id: UUID)

    @Query("DELETE FROM workout_history")
    suspend fun deleteAll()

    @Query("DELETE FROM workout_history WHERE isDone = :isDone")
    suspend fun deleteAllUnfinished(isDone: Boolean = false)

    //get all unfinished workout histories
    @Query("SELECT * FROM workout_history WHERE isDone = :isDone")
    suspend fun getAllUnfinishedWorkoutHistories(isDone: Boolean = false): List<WorkoutHistory>

    //delete all workout history for a specific workout
    @Query("DELETE FROM workout_history WHERE workoutId = :workoutId")
    suspend fun deleteAllByWorkoutId(workoutId: UUID)

    //add one to update workout histories
    @Query("UPDATE workout_history SET isDone = :isDone WHERE id = :id")
    suspend fun updateIsDone(id: UUID, isDone: Boolean)

    @Query("UPDATE workout_history SET hasBeenSentToHealth = :hasBeenSentToHealth WHERE id = :id")
    suspend fun updateHasBeenSentToHealth(id: UUID, hasBeenSentToHealth: Boolean)

    //add one to update every thing
    @Query("UPDATE workout_history SET workoutId = :workoutId, date = :date, time = :time, duration = :duration, heartBeatRecords = :heartBeatRecords, isDone = :isDone WHERE id = :id")
    suspend fun updateWorkoutHistory(id: UUID, workoutId: UUID, date: LocalDate, time: LocalTime, duration: Int, heartBeatRecords: List<Int>, isDone: Boolean)

    @Transaction
    suspend fun insertWithVersionCheck(workoutHistory: WorkoutHistory, preserveMissingSamples: Boolean = false) {
        val existingWorkoutHistory = getWorkoutHistoryById(workoutHistory.id)
        if (existingWorkoutHistory == null) {
            insert(workoutHistory)
        } else {
            val samplesOmitted = workoutHistory.heartBeatRecords.isEmpty() &&
                workoutHistory.ibiRecords.isEmpty() && workoutHistory.heartRateStreams.isEmpty() &&
                workoutHistory.heartRateStreamTimes.isEmpty()
            val merged = if (preserveMissingSamples && samplesOmitted) workoutHistory.copy(
                heartBeatRecords = existingWorkoutHistory.heartBeatRecords,
                ibiRecords = existingWorkoutHistory.ibiRecords,
                heartRateStreams = existingWorkoutHistory.heartRateStreams,
                heartRateStreamTimes = existingWorkoutHistory.heartRateStreamTimes,
                heartRateStreamsStartEpochMs = existingWorkoutHistory.heartRateStreamsStartEpochMs,
            ) else workoutHistory
            // If incoming is complete and existing is incomplete, always update
            if (!existingWorkoutHistory.isDone && workoutHistory.isDone) {
                update(merged)
                return
            }
            // Otherwise, use version check regardless of completion status.
            // This allows newer incoming phone state (including reopen/resume)
            // to replace stale completed snapshots on peers.
            if (workoutHistory.version >= existingWorkoutHistory.version) {
                update(merged)
            }
        }
    }

    @Transaction
    suspend fun insertAllWithVersionCheck(vararg workoutHistories: WorkoutHistory) {
        if (workoutHistories.isEmpty()) return
        // One read + one bulk write; the per-row lookup cost ~230ms per row on Wear.
        val existingById = getWorkoutHistoryIndex().associateBy { it.id }
        val toWrite = workoutHistories.filter { workoutHistory ->
            val existingWorkoutHistory = existingById[workoutHistory.id]
            existingWorkoutHistory == null ||
                // Incoming completion always wins over an incomplete local snapshot.
                (!existingWorkoutHistory.isDone && workoutHistory.isDone) ||
                // Otherwise the version decides, so newer phone state (including
                // reopen/resume) replaces stale completed snapshots on peers.
                workoutHistory.version >= existingWorkoutHistory.version
        }
        if (toWrite.isNotEmpty()) upsertAllPreservingChildren(*toWrite.toTypedArray())
    }

    @Transaction
    suspend fun insertCompactCompletedWithVersionCheck(vararg workoutHistories: WorkoutHistory) {
        if (workoutHistories.isEmpty()) return
        val existingById = getWorkoutHistoryIndex().associateBy { it.id }
        val toWrite = workoutHistories.filter { incoming ->
            val existing = existingById[incoming.id]
            existing == null || (!existing.isDone && incoming.isDone) || incoming.version >= existing.version
        }
        val partial = toWrite.filter { it.isDone && it.id in existingById }
        val partialIds = partial.mapTo(mutableSetOf()) { it.id }
        val full = toWrite.filterNot { it.id in partialIds }
        if (full.isNotEmpty()) upsertAllPreservingChildren(*full.toTypedArray())
        if (partial.isNotEmpty()) updateWithoutSamples(*partial.map { it.withoutSamplesForUpdate() }.toTypedArray())
    }
}

/** Explicit recorded membership wins. Only pre-snapshot rows can inherit a family by lineage. */
suspend fun WorkoutHistoryDao.historiesForSession(workout: Workout, workouts: List<Workout>): List<WorkoutHistory> {
    val sessionId = workout.recurringSessionId
    val globalIds = if (sessionId == null) listOf(workout.globalId) else {
        (workouts.filter { it.recurringSessionId == sessionId && it.isActive }
            .map { it.globalId } + workout.globalId).distinct()
    }
    return getSessionHistories(sessionId, globalIds)
}
