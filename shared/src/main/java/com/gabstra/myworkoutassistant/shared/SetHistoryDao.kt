package com.gabstra.myworkoutassistant.shared

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Transaction
import androidx.room.Update
import java.util.UUID

data class SetHistoryIndexEntry(
    val id: UUID,
    val workoutHistoryId: UUID?,
    val exerciseId: UUID?,
    val version: UInt,
)

@Dao
interface SetHistoryDao {
    @Query("SELECT * FROM set_history WHERE id IN (:ids)")
    suspend fun getByIds(ids: List<UUID>): List<SetHistory>

    @Update
    suspend fun update(row: SetHistory)
    @Query("SELECT * FROM set_history WHERE id = :id")
    suspend fun getSetHistoryById(id: UUID): SetHistory?

    @Query("SELECT * FROM set_history")
    suspend fun getAllSetHistories(): List<SetHistory>

    @Query("SELECT id, workoutHistoryId, exerciseId, version FROM set_history")
    suspend fun getSetHistoryIndex(): List<SetHistoryIndexEntry>

    @Query("SELECT * FROM set_history WHERE workoutHistoryId = :workoutHistoryId")
    suspend fun getSetHistoriesByWorkoutHistoryId(workoutHistoryId: UUID): List<SetHistory>

    @Query(
        """
        SELECT * FROM set_history 
        WHERE workoutHistoryId = :workoutHistoryId 
        ORDER BY
            CASE WHEN executionSequence IS NULL THEN 1 ELSE 0 END,
            executionSequence ASC,
            startTime ASC,
            "order" ASC
        """
    )
    suspend fun getSetHistoriesByWorkoutHistoryIdOrdered(workoutHistoryId: UUID): List<SetHistory>

    @Query("SELECT * FROM set_history WHERE workoutHistoryId = :workoutHistoryId AND setId = :setId")
    suspend fun getSetHistoryByWorkoutHistoryIdAndSetId(workoutHistoryId: UUID, setId: UUID): SetHistory?

    @Query("SELECT * FROM set_history WHERE exerciseId = :exerciseId")
    suspend fun getSetHistoriesByExerciseId(exerciseId: UUID): List<SetHistory>

    @Query("SELECT * FROM set_history WHERE workoutHistoryId = :workoutHistoryId AND exerciseId = :exerciseId")
    suspend fun getSetHistoriesByWorkoutHistoryIdAndExerciseId(workoutHistoryId: UUID,exerciseId: UUID): List<SetHistory>

    @Query(
        """
        SELECT * FROM set_history
        WHERE workoutHistoryId = :workoutHistoryId AND exerciseId = :exerciseId
        ORDER BY
            CASE WHEN executionSequence IS NULL THEN 1 ELSE 0 END,
            executionSequence ASC,
            startTime ASC,
            "order" ASC
        """
    )
    suspend fun getSetHistoriesByWorkoutHistoryIdAndExerciseIdOrdered(
        workoutHistoryId: UUID,
        exerciseId: UUID
    ): List<SetHistory>

    @Query(
        """
        SELECT * FROM set_history
        WHERE workoutHistoryId = :workoutHistoryId AND supersetId = :supersetId
        ORDER BY
            CASE WHEN executionSequence IS NULL THEN 1 ELSE 0 END,
            executionSequence ASC,
            startTime ASC,
            "order" ASC
        """
    )
    suspend fun getSetHistoriesByWorkoutHistoryIdAndSupersetIdOrdered(
        workoutHistoryId: UUID,
        supersetId: UUID
    ): List<SetHistory>


    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(setHistory: SetHistory)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertAll(vararg setHistories: SetHistory)

    @Query("DELETE FROM set_history WHERE workoutHistoryId = :workoutHistoryId")
    suspend fun deleteByWorkoutHistoryId(workoutHistoryId: UUID)

    @Transaction
    suspend fun replaceAllForWorkoutHistory(
        workoutHistoryId: UUID,
        setHistories: List<SetHistory>
    ) {
        deleteByWorkoutHistoryId(workoutHistoryId)
        insertAllWithVersionCheck(*setHistories.toTypedArray())
    }

    @Query("DELETE FROM set_history WHERE exerciseId = :exerciseId")
    suspend fun deleteByExerciseId(exerciseId: UUID)

    @Query("DELETE FROM set_history")
    suspend fun deleteAll()

    @Query("UPDATE set_history SET version = version + 1 WHERE id = :id")
    suspend fun raiseVersionById(id: UUID)

    @Transaction
    suspend fun insertAllWithVersionCheck(vararg setHistories: SetHistory) {
        if (setHistories.isEmpty()) return
        // One read + one bulk write: the per-row SELECT/INSERT loop cost ~24ms per row on Wear,
        // i.e. a minute for a full-device history.
        val existingById = getSetHistoryIndex().associateBy { it.id }
        val toWrite = setHistories.filter { setHistory ->
            val existingSetHistory = existingById[setHistory.id]
            existingSetHistory == null || setHistory.version >= existingSetHistory.version
        }
        if (toWrite.isNotEmpty()) insertAll(*toWrite.toTypedArray())
    }
}

