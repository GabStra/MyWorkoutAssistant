package com.gabstra.myworkoutassistant.e2e

import androidx.room.Room
import androidx.room.withTransaction
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import android.content.Context
import com.gabstra.myworkoutassistant.shared.*
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.sync.mergeIncomingWorkoutHistory
import com.gabstra.myworkoutassistant.shared.sync.CompletedHistoryDigest
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearBackupHistoryRetentionE2ETest {
    @Test
    fun partialPhoneBackupPreservesWatchOnlyCompletedSessionAndNewerProgression() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).build()
        try {
            fun history(): WorkoutHistory {
                val date = LocalDate.of(2026, 11, 19)
                return WorkoutHistory(id = UUID.randomUUID(), workoutId = UUID.randomUUID(), date = date,
                    time = LocalTime.NOON, startTime = LocalDateTime.of(date, LocalTime.NOON), duration = 1200,
                    heartBeatRecords = emptyList(), isDone = true, hasBeenSentToHealth = false, globalId = UUID.randomUUID())
            }
            val watchOnly = history()
            val shared = history()
            val localSet = SetHistory(id = UUID.randomUUID(), workoutHistoryId = watchOnly.id,
                exerciseId = UUID.randomUUID(), setId = UUID.randomUUID(), order = 0u,
                startTime = null, endTime = null, setData = WeightSetData(10, 20.0, 200.0), skipped = false)
            val sharedSet = localSet.copy(id = UUID.randomUUID(), workoutHistoryId = shared.id)
            val localRest = RestHistory(id = UUID.randomUUID(), workoutHistoryId = watchOnly.id,
                scope = RestHistoryScope.INTRA_EXERCISE, setData = RestSetData(60, 60, SetSubCategory.WorkSet),
                startTime = null, endTime = null, restSetId = UUID.randomUUID(), order = 0u)
            val sharedRest = localRest.copy(id = UUID.randomUUID(), workoutHistoryId = shared.id)
            val newerProgression = ExerciseSessionProgression(id = UUID.randomUUID(), workoutHistoryId = shared.id,
                exerciseId = UUID.randomUUID(), expectedSets = emptyList(), progressionState = ProgressionState.PROGRESS,
                vsExpected = Ternary.EQUAL, vsPrevious = Ternary.ABOVE, previousSessionVolume = 10.0,
                expectedVolume = 20.0, executedVolume = 30.0, version = 2u)
            val watchOnlyProgression = newerProgression.copy(id = UUID.randomUUID(), workoutHistoryId = watchOnly.id)
            db.workoutHistoryDao().insertAll(watchOnly, shared)
            db.setHistoryDao().insertAllWithVersionCheck(localSet, sharedSet)
            db.restHistoryDao().insertAllWithVersionCheck(localRest, sharedRest)
            db.exerciseSessionProgressionDao().insertAll(newerProgression, watchOnlyProgression)
            val incoming = AppBackup(
                WorkoutStore = WorkoutStore(workouts = emptyList(), birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 5.0),
                WorkoutHistories = listOf(shared), SetHistories = emptyList(), ExerciseInfos = emptyList(),
                WorkoutSchedules = emptyList(), WorkoutRecords = emptyList(),
                ExerciseSessionProgressions = listOf(newerProgression.copy(version = 1u, executedVolume = 1.0)),
            )
            db.withTransaction { mergeIncomingWorkoutHistory(db, incoming) }
            assertEquals(watchOnly, db.workoutHistoryDao().getWorkoutHistoryById(watchOnly.id))
            assertEquals(listOf(localSet), db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(watchOnly.id))
            assertEquals(listOf(localRest), db.restHistoryDao().getByWorkoutHistoryId(watchOnly.id))
            assertEquals(listOf(sharedSet), db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(shared.id))
            assertEquals(listOf(sharedRest), db.restHistoryDao().getByWorkoutHistoryId(shared.id))
            assertEquals(watchOnlyProgression, db.exerciseSessionProgressionDao().getExerciseSessionProgressionById(watchOnlyProgression.id))
            assertEquals(newerProgression, db.exerciseSessionProgressionDao().getExerciseSessionProgressionById(newerProgression.id))
            val localDigest = CompletedHistoryDigest.of(shared, listOf(sharedSet), listOf(sharedRest), listOf(newerProgression))
            val incompleteDigest = CompletedHistoryDigest.of(shared, emptyList(), listOf(sharedRest), listOf(newerProgression))
            check(localDigest != incompleteDigest)
            val conflictingBackup = incoming.copy(
                WorkoutHistories = listOf(shared.copy(duration = 1)),
                SetHistories = listOf(sharedSet.copy(skipped = true)),
                RestHistories = listOf(sharedRest.copy(version = 99u)),
            )
            db.withTransaction { mergeIncomingWorkoutHistory(db, conflictingBackup, setOf(shared.id)) }
            assertEquals(shared, db.workoutHistoryDao().getWorkoutHistoryById(shared.id))
            assertEquals(sharedSet, db.setHistoryDao().getSetHistoryById(sharedSet.id))
            assertEquals(sharedRest, db.restHistoryDao().getById(sharedRest.id))
        } finally {
            db.close()
        }
    }
}
