package com.gabstra.myworkoutassistant.e2e

import android.util.Base64
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.sendAppBackup
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.sync.SyncCaptureGeneration
import com.gabstra.myworkoutassistant.sync.HistorySyncConflictStore
import com.google.android.gms.wearable.Wearable
import java.util.UUID
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneRealCompletionSyncE2ETest {
    @Test fun seedHistoricalConflict() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val dao = AppDatabase.getDatabase(context).workoutHistoryDao()
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        val original = requireNotNull(dao.getWorkoutHistoryById(id))
        context.filesDir.resolve("conflict-original-duration.txt").writeText(original.duration.toString())
        dao.update(original.copy(duration = original.duration + 5))
    }
    @Test fun verifyHistoricalConflictFlagged() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        withTimeout(120_000) {
            while (id !in HistorySyncConflictStore.ids(context, Profiles.activeProfileId(context))) delay(250)
        }
        val originalDuration = context.filesDir.resolve("conflict-original-duration.txt").readText().toInt()
        check(db.workoutHistoryDao().getWorkoutHistoryById(id)?.duration == originalDuration + 5)
        check(db.workoutHistoryDao().getAllWorkoutHistories().count { it.id == id } == 1)
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).isNotEmpty())
        check(db.restHistoryDao().getByWorkoutHistoryId(id).isNotEmpty())
    }
    @Test fun removeHistoricalDetailsForRecoveryTest() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).isNotEmpty())
        db.setHistoryDao().deleteByWorkoutHistoryId(id)
    }
    @Test fun deleteHistoricalWorkoutWithTombstone() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        check(db.workoutHistoryDao().getWorkoutHistoryById(id) != null)
        db.workoutHistoryDao().deleteCompletedHistoriesWithTombstones(listOf(id))
        check(id in db.workoutHistoryDao().getWorkoutHistoryDeletionIds())
    }
    @Test fun recordBaselineBeforeHistoricalRecovery() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        check(AppDatabase.getDatabase(context).workoutHistoryDao().getWorkoutHistoryById(
            UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")) == null)
        context.filesDir.resolve("history-recovery-baseline.json").writeText(
            fromWorkoutStoreToJSON(WorkoutStoreRepository.forActiveProfile(context).getWorkoutStore())
        )
    }
    @Test fun verifyUnqueuedHistoricalRecovery() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        withTimeout(120_000) {
            while (db.workoutHistoryDao().getWorkoutHistoryById(id) == null ||
                db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).isEmpty() ||
                db.restHistoryDao().getByWorkoutHistoryId(id).isEmpty()) delay(250)
        }
        check(db.workoutHistoryDao().getWorkoutHistoryById(id)?.ibiRecords == listOf(listOf(801, 802), listOf(803)))
        check(fromWorkoutStoreToJSON(WorkoutStoreRepository.forActiveProfile(context).getWorkoutStore()) ==
            context.filesDir.resolve("history-recovery-baseline.json").readText()) { "Historical recovery changed workout definitions" }
    }
    @Test fun verifyCorrectedCompletion() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = UUID.fromString(InstrumentationRegistry.getArguments().getString("history_id"))
        val db = AppDatabase.getDatabase(context)
        val history = requireNotNull(db.workoutHistoryDao().getWorkoutHistoryById(id))
        check(history.isDone)
        val row = db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).single()
        val data = row.setData as com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
        check(data.actualReps == 12 && data.volume == 1200.0) { "Incorrect phone result: $data" }
        check(db.workoutHistoryDao().getAllWorkoutHistories().count { it.startTime == history.startTime } == 1)
        check(db.exerciseInfoDao().getExerciseInfoById(requireNotNull(row.exerciseId))?.timesCompletedInAWeek == 1)
    }

    @Test fun seedIsolatedWorkout() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val encoded = requireNotNull(InstrumentationRegistry.getArguments().getString("fixture_b64"))
        val json = Base64.decode(encoded, Base64.URL_SAFE).toString(Charsets.UTF_8)
        WorkoutStoreRepository.forActiveProfile(context).saveWorkoutStoreFromJson(json)
    }
    @Test fun rejectStaleWorkoutBeforeHistoryArrives() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = Profiles.activeProfileId(context)
        val profile = Profiles.profiles(context).first { it.id == id }
        val repo = WorkoutStoreRepository.forActiveProfile(context)
        // A background sync can overtake our captured generation. Retry that separate
        // fence rejection so this test actually reaches the completion-journal guard.
        repeat(3) {
            val (sender, generation, store) = SyncCaptureGeneration.capture(context, id) { repo.getWorkoutStore() }
            val backup = AppBackup(
                WorkoutStore = store, WorkoutHistories = emptyList(), SetHistories = emptyList(),
                ExerciseInfos = emptyList(), WorkoutSchedules = emptyList(), WorkoutRecords = emptyList(),
                ExerciseSessionProgressions = emptyList(), ProfileId = id, ProfileName = profile.name,
                IncludeWorkoutStore = true, SyncSenderId = sender, SyncGeneration = generation,
            )
            val failure = runCatching { withTimeout(90_000) { sendAppBackup(Wearable.getDataClient(context), backup, context) } }.exceptionOrNull()
                ?: error("Stale backup was accepted despite the real completion journal")
            val detail = generateSequence(failure as Throwable?) { it.cause }.mapNotNull { it.message }.joinToString(" | ")
            if ("Phone snapshot does not contain completed watch histories" in detail) return@runBlocking
            check("Older sync snapshot rejected" in detail) { "Unexpected sync failure: $detail" }
        }
        error("Background sync repeatedly overtook the test snapshot")
    }
    @Test fun verifyCompletedHistoryArrived() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = UUID.fromString(requireNotNull(InstrumentationRegistry.getArguments().getString("history_id")))
        val db = AppDatabase.getDatabase(context)
        withTimeout(45_000) {
            while (true) {
                val row = db.workoutHistoryDao().getWorkoutHistoryById(id)
                if (row?.isDone == true && db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).isNotEmpty()) break
                delay(250)
            }
        }
        val history = requireNotNull(db.workoutHistoryDao().getWorkoutHistoryById(id))
        check(history.ibiRecords == listOf(listOf(801, 802), listOf(803))) { "IBI samples were lost in transfer" }
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).any {
            it.executionSequence != null && it.supersetRound == 2u && it.supersetExerciseIndex == 1u
        }) { "Set execution metadata was lost in transfer" }
        check(db.restHistoryDao().getById(UUID.fromString("be23d9e8-c1b7-44ad-82cc-1f10b3596168"))?.executionSequence == 43u) {
            "Rest execution metadata was lost in transfer"
        }
    }
}
