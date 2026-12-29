package com.gabstra.myworkoutassistant.e2e

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.e2e.fixtures.RecurringCrossDeviceFixture as Fixture
import com.gabstra.myworkoutassistant.data.sendWorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.android.gms.wearable.Wearable
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearAuthoritativeRestoreE2ETest {
    @Test
    fun restoreAndSync() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        check(context.packageName.endsWith(".rxcheck"))
        val runId = requireNotNull(InstrumentationRegistry.getArguments().getString("run_id"))
        WorkoutStoreRepository.forActiveProfile(context).saveWorkoutStore(Fixture.createWorkoutStore(runId))
        val db = AppDatabase.getDatabase(context)
        val history = Fixture.completedHistory(runId)
        val sets = Fixture.completedSetHistories(runId)
        val stale = sets.first().copy(exerciseDefinitionIdSnapshot = Fixture.uuid(runId, "old-definition"))
        val watchOnly = history.copy(
            id = Fixture.uuid(runId, "watch-only"),
            date = history.date.plusDays(1), startTime = history.startTime.plusDays(1),
        )
        val watchSets = sets.map { row ->
            row.copy(
                id = Fixture.uuid(runId, "watch-only-${row.id}"), workoutHistoryId = watchOnly.id,
                startTime = row.startTime?.plusDays(1), endTime = row.endTime?.plusDays(1),
            )
        }
        db.workoutHistoryDao().insertAll(history, watchOnly)
        db.setHistoryDao().insertAll(stale, *sets.drop(1).toTypedArray(), *watchSets.toTypedArray())
        suspend fun restoredSets() = db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(history.id).toSet()
        check(stale in restoredSets() && stale != sets.first())
        // Model a recovery worker that read its payload before the restore and sent it after the receipt.
        val inFlight = WorkoutHistoryStore(
            WorkoutHistory = history,
            SetHistories = restoredSets().sortedBy { it.id.toString() },
            ExerciseInfos = emptyList(), WorkoutRecord = null, ExerciseSessionProgressions = emptyList(),
            recoveryGeneration = 0L, recoverySender = null,
        )
        fun marker(stage: String) = context.cacheDir.resolve("$runId-$stage")
        val pid = android.os.Process.myPid().toString()
        marker("ready").writeText(pid)
        withTimeout(150_000L) { while (!marker("committed").exists()) delay(100) }
        check(restoredSets() == sets.toSet()) { "Watch still has conflicting sets: ${restoredSets()}" }
        check(db.workoutHistoryDao().getWorkoutHistoryById(history.id)?.isDone == true)
        check(db.workoutHistoryDao().getWorkoutHistoryById(watchOnly.id) == watchOnly)
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(watchOnly.id).toSet() == watchSets.toSet())
        val (acknowledged, message) = sendWorkoutHistoryStore(
            dataClient = Wearable.getDataClient(context), workoutHistoryStore = inFlight,
            context = context, profileId = Profiles.activeProfileId(context), reconciliationOnly = true,
        )
        check(acknowledged) { "Late pre-restore recovery was not acknowledged: $message" }
        check(restoredSets() == sets.toSet())
        marker("verified").writeText(pid)
        withTimeout(150_000L) { while (!marker("finish").exists()) delay(100) }
    }
}
