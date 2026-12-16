package com.gabstra.myworkoutassistant.sync

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
class HistoricalWatchHistoryAppendTest {
    private lateinit var database: AppDatabase

    @Test
    fun explicitCorrectionRequiresExactAncestorAndStrictlyNewerHistoryVersion() {
        assertTrue(isExplicitHistoryCorrection("ancestor", 4u, 5u, listOf("ancestor")))
        assertFalse(isExplicitHistoryCorrection("other", 4u, 5u, listOf("ancestor")))
        assertFalse(isExplicitHistoryCorrection("ancestor", 4u, 4u, listOf("ancestor")))
        assertFalse(isExplicitHistoryCorrection("ancestor", 4u, 3u, listOf("ancestor")))
        assertFalse(isExplicitHistoryCorrection("ancestor", 4u, 5u, null))
        assertFalse(isExplicitHistoryCorrection("ancestor", 4u, 5u, emptyList()))
    }

    @Before
    fun setUp() {
        database = Room.inMemoryDatabaseBuilder(
            ApplicationProvider.getApplicationContext<Context>(),
            AppDatabase::class.java,
        ).allowMainThreadQueries().build()
    }

    @After
    fun tearDown() = database.close()

    @Test
    fun appendsCompletedHistoryAndExactReplayIsNoOp() = runBlocking {
        val store = store()
        val first = appendHistoricalWatchHistory(database, store)
        assertEquals(1, first.insertedHistories)
        assertEquals(0, first.insertedSets)
        assertEquals(store.WorkoutHistory, database.workoutHistoryDao()
            .getWorkoutHistoryById(store.WorkoutHistory.id))
        assertEquals(WorkoutHistoryOrigin.USER_IMPORTED, database.workoutHistoryDao()
            .getWorkoutHistoryById(store.WorkoutHistory.id)?.origin)

        assertEquals(
            HistoricalWatchHistoryAppendResult(0, 0, 0, 0),
            appendHistoricalWatchHistory(database, store),
        )
    }

    @Test
    fun divergentSameHistoryRejectsWithoutChangingStoredParent() = runBlocking {
        val original = store()
        appendHistoricalWatchHistory(database, original)
        val conflicting = original.copy(
            WorkoutHistory = original.WorkoutHistory.copy(duration = 99),
        )

        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { appendHistoricalWatchHistory(database, conflicting) }
        }
        assertEquals(original.WorkoutHistory, database.workoutHistoryDao()
            .getWorkoutHistoryById(original.WorkoutHistory.id))
        assertTrue(database.setHistoryDao().getAllSetHistories().isEmpty())
    }

    @Test
    fun rejectsUnfinishedHistoryBeforeWriting() = runBlocking {
        val pending = store().let {
            it.copy(WorkoutHistory = it.WorkoutHistory.copy(isDone = false))
        }
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { appendHistoricalWatchHistory(database, pending) }
        }
        assertTrue(database.workoutHistoryDao().getAllWorkoutHistories().isEmpty())
    }

    @Test
    fun childIdCollisionRollsBackNewParent() = runBlocking {
        val existing = store()
        val existingSet = set(UUID.randomUUID(), existing.WorkoutHistory.id)
        database.workoutHistoryDao().insert(existing.WorkoutHistory)
        database.setHistoryDao().insert(existingSet)
        val incoming = store()
        val incomingSet = set(existingSet.id, incoming.WorkoutHistory.id)

        assertThrows(IllegalArgumentException::class.java) {
            runBlocking {
                appendHistoricalWatchHistory(
                    database,
                    incoming.copy(SetHistories = listOf(incomingSet)),
                )
            }
        }
        assertEquals(1, database.workoutHistoryDao().getAllWorkoutHistories().size)
        assertEquals(existingSet, database.setHistoryDao().getSetHistoryById(existingSet.id))
    }

    @Test
    fun missingSetIsAddedWithoutChangingPhoneHealthExportFlag() = runBlocking {
        val original = store()
        val phoneHistory = original.WorkoutHistory.copy(hasBeenSentToHealth = true)
        database.workoutHistoryDao().insert(phoneHistory)
        val missingSet = set(UUID.randomUUID(), phoneHistory.id)
        val result = appendHistoricalWatchHistory(database, original.copy(SetHistories = listOf(missingSet)))
        assertEquals(1, result.insertedSets)
        assertEquals(phoneHistory, database.workoutHistoryDao().getWorkoutHistoryById(phoneHistory.id))
        assertEquals(missingSet, database.setHistoryDao().getSetHistoryById(missingSet.id))
    }

    @Test
    fun mergesMissingSetMetadataButRejectsConflictingValues() = runBlocking {
        val original = store()
        val row = set(UUID.randomUUID(), original.WorkoutHistory.id)
        appendHistoricalWatchHistory(database, original.copy(SetHistories = listOf(row)))
        val enriched = row.copy(equipmentNameSnapshot = "Bike", version = 1u)
        appendHistoricalWatchHistory(database, original.copy(SetHistories = listOf(enriched)))
        assertEquals(enriched, database.setHistoryDao().getSetHistoryById(row.id))
        assertThrows(HistorySyncConflictException::class.java) {
            runBlocking { appendHistoricalWatchHistory(database, original.copy(SetHistories = listOf(enriched.copy(equipmentNameSnapshot = "Other")))) }
        }
        assertEquals(enriched, database.setHistoryDao().getSetHistoryById(row.id))
    }

    @Test
    fun missingSamplesAreRecoveredButConflictingSamplesDoNotReplacePhoneData() = runBlocking {
        val original = store()
        val phoneHistory = original.WorkoutHistory.copy(heartBeatRecords = emptyList())
        database.workoutHistoryDao().insert(phoneHistory)
        appendHistoricalWatchHistory(database, original)
        assertEquals(original.WorkoutHistory, database.workoutHistoryDao().getWorkoutHistoryById(phoneHistory.id))
        val conflicting = original.copy(WorkoutHistory = original.WorkoutHistory.copy(heartBeatRecords = listOf(100)))
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { appendHistoricalWatchHistory(database, conflicting) }
        }
        assertEquals(original.WorkoutHistory, database.workoutHistoryDao().getWorkoutHistoryById(phoneHistory.id))
    }

    @Test
    fun recoversWatchOnlyIbiWithoutDiscardingPhoneHeartbeats() = runBlocking {
        val original = store()
        val phone = original.WorkoutHistory.copy(ibiRecords = emptyList())
        val watch = original.WorkoutHistory.copy(
            heartBeatRecords = emptyList(),
            ibiRecords = listOf(listOf(810, 790)),
        )
        database.workoutHistoryDao().insert(phone)

        appendHistoricalWatchHistory(database, original.copy(WorkoutHistory = watch))

        assertEquals(
            phone.copy(ibiRecords = watch.ibiRecords),
            database.workoutHistoryDao().getWorkoutHistoryById(phone.id),
        )
        // A partial replay must not clear an earlier mismatch warning.
        assertFalse(historyExactlyMatches(database, original.copy(WorkoutHistory = watch)))
        assertTrue(historyExactlyMatches(database, original.copy(WorkoutHistory = phone.copy(ibiRecords = watch.ibiRecords))))
    }

    @Test
    fun mergesMatchingSamplePrefixesAndRejectsDifferentMeasurements() = runBlocking {
        val original = store()
        val phone = original.WorkoutHistory.copy(
            heartBeatRecords = listOf(80, 90),
            ibiRecords = listOf(listOf(800)),
            heartRateStreams = mapOf("WATCH" to listOf(80)),
        )
        val watch = phone.copy(
            heartBeatRecords = listOf(80, 90, 100),
            ibiRecords = listOf(listOf(800), listOf(900)),
            heartRateStreams = mapOf("WATCH" to listOf(80, 90)),
        )
        database.workoutHistoryDao().insert(phone)
        appendHistoricalWatchHistory(database, original.copy(WorkoutHistory = watch))
        assertEquals(watch, database.workoutHistoryDao().getWorkoutHistoryById(phone.id))
        val conflict = watch.copy(heartBeatRecords = listOf(80, 91, 100))
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { appendHistoricalWatchHistory(database, original.copy(WorkoutHistory = conflict)) }
        }
        assertEquals(watch, database.workoutHistoryDao().getWorkoutHistoryById(phone.id))
    }

    @Test
    fun deliberateDeletionBlocksLateRecoveryUntilExplicitRestore() = runBlocking {
        val original = store()
        val withSet = original.copy(SetHistories = listOf(set(UUID.randomUUID(), original.WorkoutHistory.id)))
        appendHistoricalWatchHistory(database, withSet)
        database.workoutHistoryDao().deleteCompletedHistoriesWithTombstones(listOf(original.WorkoutHistory.id))
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { appendHistoricalWatchHistory(database, withSet) }
        }
        assertTrue(database.workoutHistoryDao().getAllWorkoutHistories().isEmpty())
        database.workoutHistoryDao().restoreHistories(listOf(original.WorkoutHistory))
        assertEquals(1, appendHistoricalWatchHistory(database, withSet).insertedSets)
    }

    @Test
    fun correctionReplacesOnlyMatchingRevisionAndRetryIsIdempotent() = runBlocking {
        val base = store()
        val parent = base.WorkoutHistory
        val row = set(UUID.randomUUID(), parent.id)
        val original = base.copy(SetHistories = listOf(row))
        appendHistoricalWatchHistory(database, original)
        val digest = com.gabstra.myworkoutassistant.shared.sync.CompletedHistoryDigest.of(
            parent, listOf(row), emptyList(), emptyList()
        )
        val edited = original.copy(
            WorkoutHistory = parent.copy(version = parent.version.inc()),
            SetHistories = listOf(row.copy(version = 1u, setData = WeightSetData(4, 10.0, 40.0))),
            correctionBaseDigests = listOf(digest)
        )
        val invalid = edited.copy(RestHistories = emptyList(), SetHistories = emptyList())
        assertTrue(runCatching { appendHistoricalWatchHistory(database, invalid) }.exceptionOrNull() is HistorySyncConflictException)
        repeat(2) { appendHistoricalWatchHistory(database, edited) }
        assertTrue(runCatching { appendHistoricalWatchHistory(database, original) }.isFailure)
        assertTrue(historyExactlyMatches(database, edited))
        assertEquals(1, database.workoutHistoryDao().getAllWorkoutHistories().size)
    }

    private fun store(): WorkoutHistoryStore {
        val id = UUID.randomUUID()
        val history = WorkoutHistory(
            id = id,
            workoutId = UUID.randomUUID(),
            date = LocalDate.of(2026, 12, 14),
            time = LocalTime.NOON,
            startTime = LocalDateTime.of(2026, 12, 14, 12, 0),
            duration = 42,
            heartBeatRecords = listOf(80, 90),
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID(),
            origin = WorkoutHistoryOrigin.USER_IMPORTED,
            startTimeKnown = false,
            durationKnown = false,
            completionSessionStart = "source-session",
        )
        return WorkoutHistoryStore(history, emptyList(), emptyList(), null, emptyList())
    }

    private fun set(id: UUID, historyId: UUID) = SetHistory(
        id = id,
        workoutHistoryId = historyId,
        exerciseId = null,
        setId = UUID.randomUUID(),
        order = 0u,
        startTime = null,
        endTime = null,
        setData = WeightSetData(actualReps = 3, actualWeight = 10.0, volume = 30.0),
        skipped = false,
    )
}
