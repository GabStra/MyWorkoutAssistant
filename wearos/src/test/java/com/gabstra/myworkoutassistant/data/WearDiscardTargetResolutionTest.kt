package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryStateType
import com.gabstra.myworkoutassistant.shared.workout.recovery.WorkoutRecoveryCheckpoint
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class WearDiscardTargetResolutionTest {

    @Test
    fun `current history is enough when the workout record is already missing`() {
        val workoutId = UUID.randomUUID()
        val history = createHistory(workoutId)

        val target = resolveWearDiscardTarget(
            selectedWorkoutId = workoutId,
            currentWorkoutHistory = history,
            workoutRecord = null,
            persistedRecord = null,
            checkpoint = null
        )

        assertEquals(history.id, target?.workoutHistoryId)
        assertEquals(WearDiscardTargetSource.CurrentHistory, target?.source)
    }

    @Test
    fun `in-memory record is preferred over a persisted record`() {
        val workoutId = UUID.randomUUID()
        val memoryRecord = createRecord(workoutId)
        val persistedRecord = createRecord(workoutId)

        val target = resolveWearDiscardTarget(
            selectedWorkoutId = workoutId,
            currentWorkoutHistory = null,
            workoutRecord = memoryRecord,
            persistedRecord = persistedRecord,
            checkpoint = null
        )

        assertEquals(memoryRecord.workoutHistoryId, target?.workoutHistoryId)
        assertEquals(WearDiscardTargetSource.MemoryRecord, target?.source)
    }

    @Test
    fun `persisted record is used when no in-memory session is available`() {
        val workoutId = UUID.randomUUID()
        val persistedRecord = createRecord(workoutId)

        val target = resolveWearDiscardTarget(
            selectedWorkoutId = workoutId,
            currentWorkoutHistory = null,
            workoutRecord = null,
            persistedRecord = persistedRecord,
            checkpoint = null
        )

        assertEquals(persistedRecord.workoutHistoryId, target?.workoutHistoryId)
        assertEquals(WearDiscardTargetSource.DatabaseRecord, target?.source)
    }

    @Test
    fun `checkpoint supplies the history id for recovery with no record`() {
        val workoutId = UUID.randomUUID()
        val historyId = UUID.randomUUID()
        val checkpoint = createCheckpoint(workoutId, historyId)

        val target = resolveWearDiscardTarget(
            selectedWorkoutId = workoutId,
            currentWorkoutHistory = null,
            workoutRecord = null,
            persistedRecord = null,
            checkpoint = checkpoint
        )

        assertEquals(historyId, target?.workoutHistoryId)
        assertEquals(WearDiscardTargetSource.RecoveryCheckpoint, target?.source)
    }

    @Test
    fun `checkpoint for another workout does not become a discard target`() {
        val checkpoint = createCheckpoint(UUID.randomUUID(), UUID.randomUUID())

        val target = resolveWearDiscardTarget(
            selectedWorkoutId = UUID.randomUUID(),
            currentWorkoutHistory = null,
            workoutRecord = null,
            persistedRecord = null,
            checkpoint = checkpoint
        )

        assertNull(target)
    }

    @Test
    fun `checkpoint is cleared only for the discarded session or workout`() {
        val target = WearDiscardTarget(
            workoutId = UUID.randomUUID(),
            workoutHistoryId = UUID.randomUUID(),
            source = WearDiscardTargetSource.CurrentHistory
        )

        assertTrue(
            shouldClearRecoveryCheckpointForDiscardedWorkout(
                createCheckpoint(target.workoutId, target.workoutHistoryId),
                target
            )
        )
        assertTrue(
            shouldClearRecoveryCheckpointForDiscardedWorkout(
                createCheckpoint(target.workoutId, null),
                target
            )
        )
        assertFalse(
            shouldClearRecoveryCheckpointForDiscardedWorkout(
                createCheckpoint(target.workoutId, UUID.randomUUID()),
                target
            )
        )
        assertFalse(
            shouldClearRecoveryCheckpointForDiscardedWorkout(
                createCheckpoint(UUID.randomUUID(), UUID.randomUUID()),
                target
            )
        )
        assertTrue(shouldClearRecoveryCheckpointForDiscardedWorkout(null, target))
    }

    private fun createHistory(workoutId: UUID): WorkoutHistory {
        return WorkoutHistory(
            id = UUID.randomUUID(),
            workoutId = workoutId,
            date = LocalDate.of(2026, 11, 18),
            time = LocalTime.NOON,
            startTime = LocalDateTime.of(2026, 11, 18, 12, 0),
            duration = 0,
            heartBeatRecords = emptyList(),
            isDone = false,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID()
        )
    }

    private fun createRecord(workoutId: UUID): WorkoutRecord {
        return WorkoutRecord(
            id = UUID.randomUUID(),
            workoutId = workoutId,
            workoutHistoryId = UUID.randomUUID(),
            setIndex = 1u,
            exerciseId = UUID.randomUUID()
        )
    }

    private fun createCheckpoint(
        workoutId: UUID,
        workoutHistoryId: UUID?
    ): WorkoutRecoveryCheckpoint {
        return WorkoutRecoveryCheckpoint(
            workoutId = workoutId,
            workoutHistoryId = workoutHistoryId,
            stateType = RecoveryStateType.SET,
            exerciseId = null,
            setId = null,
            setIndex = 0u,
            restOrder = null,
            setStartEpochMs = null,
            updatedAtEpochMs = 0L
        )
    }
}
