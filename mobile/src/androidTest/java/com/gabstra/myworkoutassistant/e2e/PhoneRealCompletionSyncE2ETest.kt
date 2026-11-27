package com.gabstra.myworkoutassistant.e2e

import android.util.Base64
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.sendAppBackup
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.sync.SyncCaptureGeneration
import com.google.android.gms.wearable.Wearable
import java.util.UUID
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneRealCompletionSyncE2ETest {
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
        check("Phone snapshot does not contain completed watch histories" in detail) { "Unexpected sync failure: $detail" }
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
    }
}
