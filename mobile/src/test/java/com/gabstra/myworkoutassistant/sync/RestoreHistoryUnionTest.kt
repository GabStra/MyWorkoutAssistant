package com.gabstra.myworkoutassistant.sync

import android.content.Context
import com.gabstra.myworkoutassistant.replaceProfileSnapshot
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.*
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
class RestoreHistoryUnionTest {
    private lateinit var db: AppDatabase

    @Before fun setUp() {
        db = Room.inMemoryDatabaseBuilder(
            ApplicationProvider.getApplicationContext<Context>(), AppDatabase::class.java,
        ).allowMainThreadQueries().build()
    }

    @After fun tearDown() = db.close()

    @Test fun preservesLocalAndImportsBackupAndReplayIsIdempotent() = runBlocking {
        val local = history()
        db.workoutHistoryDao().insert(local)
        val incoming = history()
        restoreHistoryUnion(db, backup(listOf(incoming)))
        assertEquals(setOf(local.id, incoming.id),
            db.workoutHistoryDao().getAllWorkoutHistories().map { it.id }.toSet())
        restoreHistoryUnion(db, backup(listOf(incoming)))
        assertEquals(2, db.workoutHistoryDao().getAllWorkoutHistories().size)
    }

    @Test fun finalSnapshotCompletesMatchingCheckpointWithoutLosingEarlierSets() = runBlocking {
        val checkpoint = history().copy(isDone = false)
        val first = set(UUID.randomUUID(), checkpoint.id)
        val last = set(UUID.randomUUID(), checkpoint.id)
        val completed = checkpoint.copy(isDone = true, version = 1u, duration = 61,
            time = checkpoint.time.plusSeconds(19), completionSessionStart = checkpoint.startTime.toString())
        db.workoutHistoryDao().insert(checkpoint)
        db.setHistoryDao().insert(first)
        db.workoutRecordDao().insert(WorkoutRecord(UUID.randomUUID(), checkpoint.workoutId, checkpoint.id,
            1u, UUID.randomUUID()))
        val finalBackup = backup(listOf(completed), listOf(first, last))
        validateHistoryUnionWithoutCommit(db, finalBackup)
        assertFalse(db.workoutHistoryDao().getWorkoutHistoryById(checkpoint.id)!!.isDone)
        assertEquals(1, db.workoutRecordDao().getAll().size)
        repeat(2) { restoreHistoryUnion(db, finalBackup) }
        assertEquals(completed, db.workoutHistoryDao().getWorkoutHistoryById(checkpoint.id))
        assertEquals(setOf(first, last), db.setHistoryDao().getAllSetHistories().toSet())
        assertTrue(db.workoutRecordDao().getAll().isEmpty())
    }

    @Test fun rejectsIncompleteOrUnrelatedCheckpointContinuations() = runBlocking {
        val checkpoint = history().copy(isDone = false)
        val first = set(UUID.randomUUID(), checkpoint.id)
        db.workoutHistoryDao().insert(checkpoint)
        db.setHistoryDao().insert(first)
        val done = checkpoint.copy(isDone = true, version = 1u)
        for (incoming in listOf(
            backup(listOf(done)),
            backup(listOf(done.copy(version = 0u)), listOf(first)),
            backup(listOf(done.copy(workoutId = UUID.randomUUID())), listOf(first)),
            backup(listOf(done), listOf(first.copy(skipped = true))),
        )) {
            assertThrows(HistorySyncConflictException::class.java) {
                runBlocking { restoreHistoryUnion(db, incoming) }
            }
        }
        assertEquals(checkpoint, db.workoutHistoryDao().getWorkoutHistoryById(checkpoint.id))
    }

    @Test fun divergentCompletedSessionIsRejectedWithoutChangingLocalData() = runBlocking {
        val base = history()
        db.workoutHistoryDao().insert(base)
        val received = base.copy(duration = 99)
        val receivedSet = set(UUID.randomUUID(), received.id)
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { restoreHistoryUnion(db, backup(listOf(received), sets = listOf(receivedSet))) }
        }
        assertEquals(listOf(base), db.workoutHistoryDao().getAllWorkoutHistories())
        assertTrue(db.setHistoryDao().getAllSetHistories().isEmpty())
    }

    @Test fun tombstoneContradictingBackupLiveHistoryRejectsAtomically() = runBlocking {
        val item = history()
        val tombstoned = UUID.randomUUID()
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { restoreHistoryUnion(db, backup(listOf(item), deleted = listOf(item.id, tombstoned))) }
        }
        assertTrue(db.workoutHistoryDao().getAllWorkoutHistories().isEmpty())
        assertTrue(db.workoutHistoryDao().getWorkoutHistoryDeletionIds().isEmpty())
    }

    @Test fun childIdCollisionRollsBackEarlierImports() = runBlocking {
        val owner = history()
        val conflictingOwner = history()
        val childId = UUID.randomUUID()
        db.workoutHistoryDao().insert(owner)
        db.setHistoryDao().insert(set(childId, owner.id))
        val firstIncoming = history()
        val secondIncoming = conflictingOwner
        val collidingChild = set(childId, secondIncoming.id).copy(
            setData = WeightSetData(actualReps = 8, actualWeight = 12.0, volume = 96.0),
        )
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking {
                restoreHistoryUnion(db, backup(listOf(firstIncoming, secondIncoming), sets = listOf(collidingChild)))
            }
        }
        assertNull(db.workoutHistoryDao().getWorkoutHistoryById(firstIncoming.id))
        assertEquals(owner.id, db.setHistoryDao().getSetHistoryById(childId)?.workoutHistoryId)
    }

    @Test fun incompleteSessionCanBeImportedAndReplayedButNotOverwritten() = runBlocking {
        val active = history().copy(isDone = false)
        restoreHistoryUnion(db, backup(listOf(active)))
        restoreHistoryUnion(db, backup(listOf(active)))
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { restoreHistoryUnion(db, backup(listOf(active.copy(duration = 99)))) }
        }
        assertEquals(active, db.workoutHistoryDao().getWorkoutHistoryById(active.id))
    }

    @Test fun dryRunChecksTheRealUnionWithoutPersistingIt() = runBlocking {
        val source = history()
        db.workoutHistoryDao().insert(source)
        val incoming = history()
        val data = backup(listOf(incoming))
        validateHistoryUnionWithoutCommit(db, data)
        assertEquals(listOf(source), db.workoutHistoryDao().getAllWorkoutHistories())
        restoreHistoryUnion(db, data)
        assertEquals(2, db.workoutHistoryDao().getAllWorkoutHistories().size)
    }

    @Test fun confirmedSnapshotReplacesDivergentRowsOnlyAfterSuccessfulPreview() = runBlocking {
        val local = history()
        val old = set(UUID.randomUUID(), local.id)
        val omitted = history()
        restoreHistoryUnion(db, backup(listOf(local, omitted), listOf(old)))
        val corrected = old.copy(endTime = local.startTime.plusSeconds(10))
        val replacement = backup(listOf(local), listOf(corrected))
        replaceProfileSnapshot(db, replacement, preview = true)
        assertEquals(old, db.setHistoryDao().getSetHistoryById(old.id))
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { replaceProfileSnapshot(db, backup(emptyList(), listOf(old))) }
        }
        assertEquals(2, db.workoutHistoryDao().getAllWorkoutHistories().size)
        repeat(2) { replaceProfileSnapshot(db, replacement) }
        assertEquals(listOf(local), db.workoutHistoryDao().getAllWorkoutHistories())
        assertEquals(corrected, db.setHistoryDao().getSetHistoryById(old.id))
    }

    private fun backup(
        histories: List<WorkoutHistory>,
        sets: List<SetHistory> = emptyList(),
        deleted: List<UUID> = emptyList(),
    ) = AppBackup(
        WorkoutStore(birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 2.5),
        histories, sets, emptyList(), emptyList(), emptyList(), emptyList(),
        PhoneDeletedHistoryIds = deleted,
    )

    private fun history() = WorkoutHistory(
        id = UUID.randomUUID(), workoutId = UUID.randomUUID(),
        date = LocalDate.of(2026, 12, 14), time = LocalTime.NOON,
        startTime = LocalDateTime.of(2026, 12, 14, 12, 0), duration = 42,
        heartBeatRecords = listOf(80), isDone = true, hasBeenSentToHealth = false,
        globalId = UUID.randomUUID(),
    )

    private fun set(id: UUID, historyId: UUID) = SetHistory(
        id = id, workoutHistoryId = historyId, setId = UUID.randomUUID(), order = 0u,
        startTime = null, endTime = null,
        setData = WeightSetData(actualReps = 3, actualWeight = 10.0, volume = 30.0),
        skipped = false,
    )
}
