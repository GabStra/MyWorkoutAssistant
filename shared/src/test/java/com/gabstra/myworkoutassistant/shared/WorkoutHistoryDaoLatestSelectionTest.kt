package com.gabstra.myworkoutassistant.shared

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class WorkoutHistoryDaoLatestSelectionTest {
    private lateinit var db: AppDatabase

    @Before
    fun setup() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()
    }

    @After
    fun tearDown() {
        db.close()
    }

    @Test
    fun getLatestWorkoutHistoryByWorkoutId_prefersLaterStartTimeOnSameDay() = runBlocking {
        val workoutId = UUID.randomUUID()
        val globalId = UUID.randomUUID()
        val day = LocalDate.of(2026, 4, 1)
        val earlierHistory = history(
            workoutId = workoutId,
            globalId = globalId,
            startTime = LocalDateTime.of(day, LocalTime.of(9, 0)),
            version = 1u
        )
        val laterHistory = history(
            workoutId = workoutId,
            globalId = globalId,
            startTime = LocalDateTime.of(day, LocalTime.of(18, 0)),
            version = 1u
        )

        db.workoutHistoryDao().insertAll(earlierHistory, laterHistory)

        val latest = db.workoutHistoryDao().getLatestWorkoutHistoryByWorkoutId(workoutId)

        assertEquals(laterHistory.id, latest?.id)
    }

    @Test
    fun getLatestWorkoutHistoryByWorkoutId_prefersHigherVersionWhenStartTimeMatches() = runBlocking {
        val workoutId = UUID.randomUUID()
        val globalId = UUID.randomUUID()
        val startTime = LocalDateTime.of(2026, 4, 1, 18, 0)
        val olderVersion = history(
            workoutId = workoutId,
            globalId = globalId,
            startTime = startTime,
            version = 1u
        )
        val newerVersion = history(
            workoutId = workoutId,
            globalId = globalId,
            startTime = startTime,
            version = 3u
        )

        db.workoutHistoryDao().insertAll(olderVersion, newerVersion)

        val latest = db.workoutHistoryDao().getLatestWorkoutHistoryByWorkoutId(workoutId)

        assertEquals(newerVersion.id, latest?.id)
    }

    @Test
    fun versionCheckedMergePreservesNewerHistoryAndAcceptsCompletion() = runBlocking {
        val dao = db.workoutHistoryDao()
        val initial = history(UUID.randomUUID(), UUID.randomUUID(), LocalDateTime.of(2026, 4, 1, 18, 0), 5u)
            .copy(isDone = false, heartBeatRecords = listOf(100, 110))
        dao.insert(initial)

        dao.insertAllWithVersionCheck(initial.copy(version = 4u, heartBeatRecords = listOf(70)))
        assertEquals(initial, dao.getWorkoutHistoryById(initial.id))

        val completion = initial.copy(isDone = true, version = 3u, heartBeatRecords = listOf(120, 130))
        dao.insertAllWithVersionCheck(completion)
        assertEquals(completion, dao.getWorkoutHistoryById(initial.id))
    }

    @Test
    fun compactCompletedBackupPreservesExistingSamplesAndAcceptsNewRows() = runBlocking {
        val dao = db.workoutHistoryDao()
        val existing = history(UUID.randomUUID(), UUID.randomUUID(), LocalDateTime.of(2026, 4, 1, 18, 0), 2u)
            .copy(heartBeatRecords = listOf(100, 110), ibiRecords = listOf(listOf(600), listOf(550)),
                heartRateStreams = mapOf("WATCH_SENSOR" to listOf(100, 110)),
                heartRateStreamTimes = mapOf("WATCH_SENSOR" to listOf(0L, 1000L)),
                heartRateStreamsStartEpochMs = 123L)
        dao.insert(existing)
        val incoming = existing.copy(duration = 900, version = 3u, heartBeatRecords = emptyList(),
            ibiRecords = emptyList(), heartRateStreams = emptyMap(), heartRateStreamTimes = emptyMap(),
            heartRateStreamsStartEpochMs = null)
        val newHistory = incoming.copy(id = UUID.randomUUID())
        dao.insertCompactCompletedWithVersionCheck(incoming, newHistory)
        assertEquals(existing.copy(duration = 900, version = 3u), dao.getWorkoutHistoryById(existing.id))
        assertEquals(newHistory, dao.getWorkoutHistoryById(newHistory.id))

        dao.insertWithVersionCheck(incoming.copy(version = 4u), preserveMissingSamples = true)
        assertEquals(existing.copy(duration = 900, version = 4u), dao.getWorkoutHistoryById(existing.id))
    }

    @Test
    fun compactBackupOmitsCompletedSamplesButRetainsActiveSamples() {
        val completed = history(UUID.randomUUID(), UUID.randomUUID(), LocalDateTime.of(2026, 4, 1, 18, 0), 2u)
            .copy(heartBeatRecords = listOf(100), ibiRecords = listOf(listOf(600)),
                heartRateStreams = mapOf("WATCH_SENSOR" to listOf(100)),
                heartRateStreamTimes = mapOf("WATCH_SENSOR" to listOf(0L)), heartRateStreamsStartEpochMs = 123L)
        val active = completed.copy(id = UUID.randomUUID(), isDone = false)
        val referenced = completed.copy(id = UUID.randomUUID())
        val record = WorkoutRecord(UUID.randomUUID(), referenced.workoutId, referenced.id, 0u, UUID.randomUUID())
        val backup = AppBackup(
            WorkoutStore(birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 0.0),
            listOf(completed, active, referenced), emptyList(), emptyList(), emptyList(), listOf(record), emptyList(),
        ).withoutCompletedHeartRateSamples()
        val decoded = fromJSONtoAppBackup(fromAppBackupToJSON(backup))
        assertEquals(true, decoded.OmitCompletedHeartRateSamples)
        assertEquals(emptyList<Int>(), decoded.WorkoutHistories[0].heartBeatRecords)
        assertEquals(emptyMap<String, List<Int>>(), decoded.WorkoutHistories[0].heartRateStreams)
        assertEquals(active.heartBeatRecords, decoded.WorkoutHistories[1].heartBeatRecords)
        assertEquals(active.heartRateStreams, decoded.WorkoutHistories[1].heartRateStreams)
        assertEquals(referenced.heartBeatRecords, decoded.WorkoutHistories[2].heartBeatRecords)
    }

    private fun history(
        workoutId: UUID,
        globalId: UUID,
        startTime: LocalDateTime,
        version: UInt
    ): WorkoutHistory = WorkoutHistory(
        id = UUID.randomUUID(),
        workoutId = workoutId,
        date = startTime.toLocalDate(),
        time = startTime.toLocalTime(),
        startTime = startTime,
        duration = 600,
        heartBeatRecords = emptyList(),
        isDone = true,
        hasBeenSentToHealth = false,
        globalId = globalId,
        version = version
    )
}
