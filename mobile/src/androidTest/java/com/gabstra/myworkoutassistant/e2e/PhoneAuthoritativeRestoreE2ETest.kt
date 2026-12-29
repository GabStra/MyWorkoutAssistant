package com.gabstra.myworkoutassistant.e2e

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.e2e.fixtures.RecurringCrossDeviceFixture as Fixture
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.FullBackup
import com.gabstra.myworkoutassistant.shared.ProfileBackup
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.sync.HistorySyncConflictStore
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import com.gabstra.myworkoutassistant.restoreSelectedSnapshot
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneAuthoritativeRestoreE2ETest {
    @Test
    fun restoreAndSync() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        check(context.packageName.endsWith(".rxcheck"))
        val runId = requireNotNull(InstrumentationRegistry.getArguments().getString("run_id"))
        val store = Fixture.createWorkoutStore(runId)
        val history = Fixture.completedHistory(runId)
        val sets = Fixture.completedSetHistories(runId)
        val watchOnlyId = Fixture.uuid(runId, "watch-only")
        val profile = Profiles.activeProfile(context)
        val backup = AppBackup(
            WorkoutStore = store, WorkoutHistories = listOf(history), SetHistories = sets,
            ExerciseInfos = emptyList(), WorkoutSchedules = emptyList(), WorkoutRecords = emptyList(),
            ExerciseSessionProgressions = emptyList(), ProfileId = profile.id,
        )
        val snapshot = FullBackup(
            sharedStore = store, activeProfileId = profile.id,
            profiles = listOf(ProfileBackup(profile.id, profile.name, backup)),
        )
        fun marker(stage: String) = context.cacheDir.resolve("$runId-$stage")
        val pid = android.os.Process.myPid().toString()
        marker("ready").writeText(pid)
        withTimeout(120_000L) { while (!marker("start").exists()) delay(100) }
        HistorySyncConflictStore.mark(context, profile.id, history.id)
        check(history.id in HistorySyncConflictStore.ids(context, profile.id))
        restoreSelectedSnapshot(context, snapshot, marker("staged").apply { mkdirs() }, replaceAllProfiles = true)
        val pending = requireNotNull(HistorySyncConflictStore.pending(context, profile.id))
        check(!pending.referencesOnly && pending.ids == listOf(history.id))
        check(history.id in HistorySyncConflictStore.ids(context, profile.id))
        val db = AppDatabase.getDatabase(context, profile.id)
        check(db.workoutHistoryDao().getWorkoutHistoryById(watchOnlyId) == null)
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(history.id).toSet() == sets.toSet())

        check(PhoneToWatchSyncCoordinator.requestManualSyncToWatch(context)) {
            "Manual sync could not reach the Wear endpoint"
        }
        withTimeout(120_000L) {
            PhoneToWatchSyncCoordinator.manualSyncUiState.first { it?.phase == SyncPhase.COMPLETED }
        }
        check(HistorySyncConflictStore.pending(context, profile.id) == null)
        marker("committed").writeText(pid)
        withTimeout(120_000L) {
            while (!marker("verified").exists() ||
                db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(watchOnlyId).size != sets.size
            ) delay(200)
        }
        check(db.workoutHistoryDao().getAllWorkoutHistories().filter { it.isDone }.map { it.id }.toSet() ==
            setOf(history.id, watchOnlyId))
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(history.id).toSet() == sets.toSet())
        val recovered = db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(watchOnlyId)
        check(recovered.associate { it.setId to it.exerciseDefinitionIdSnapshot } ==
            sets.associate { it.setId to it.exerciseDefinitionIdSnapshot })
        check(HistorySyncConflictStore.ids(context, profile.id).isEmpty()) {
            "Restore conflict persisted or returned after reconciliation"
        }
        check(HistorySyncConflictStore.pending(context, profile.id) == null)
        check(HistorySyncConflictStore.superseded(context, profile.id, history.id, null, 0L))
        check(!HistorySyncConflictStore.superseded(context, profile.id, watchOnlyId, null, 0L))
    }
}
