package com.gabstra.myworkoutassistant.e2e

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.e2e.fixtures.MinimalCrossDeviceInsertedSetWorkoutStoreFixture as Fixture
import com.gabstra.myworkoutassistant.e2e.helpers.CrossDeviceWearSyncStateHelper
import com.gabstra.myworkoutassistant.e2e.helpers.WearWorkoutCompletionHelper
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.RestHistoryScope
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.sync.HistoryInventoryRequestWorker
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import java.util.concurrent.TimeUnit
import java.util.UUID
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearRealCompletionSyncSeedE2ETest {
    @Test fun rememberHistoricalConflictBaseline() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        val history = requireNotNull(AppDatabase.getDatabase(context).workoutHistoryDao().getWorkoutHistoryById(id))
        context.filesDir.resolve("conflict-original-duration.txt").writeText(history.duration.toString())
    }
    @Test fun verifyHistoricalConflictUnchanged() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        check(db.workoutHistoryDao().getWorkoutHistoryById(id)?.duration ==
            context.filesDir.resolve("conflict-original-duration.txt").readText().toInt())
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).isNotEmpty())
        check(db.restHistoryDao().getByWorkoutHistoryId(id).isNotEmpty())
    }
    @Test fun requestHistoricalInventoryDirect() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes, 15, TimeUnit.SECONDS)
        check(nodes.isNotEmpty())
        for (node in nodes) Tasks.await(Wearable.getMessageClient(context).sendMessage(
            node.id, DataLayerPaths.HISTORY_INVENTORY_CHECK_PATH,
            Profiles.activeProfileId(context).toByteArray(Charsets.UTF_8),
        ), 15, TimeUnit.SECONDS)
    }
    @Test fun requestHistoricalInventory() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        HistoryInventoryRequestWorker.schedule(context)
    }
    @Test fun verifyHistoricalDeletion() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        withTimeout(120_000) {
            while (db.workoutHistoryDao().getWorkoutHistoryById(id) != null) delay(250)
        }
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).isEmpty())
        check(db.restHistoryDao().getByWorkoutHistoryId(id).isEmpty())
    }
    @Test fun createUnqueuedHistoricalWorkout() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val db = AppDatabase.getDatabase(context)
        val sourceId = UUID.fromString(context.filesDir.resolve("real-completion-history.txt").readText().trim())
        val id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39901")
        check(db.workoutHistoryDao().getWorkoutHistoryById(id) == null)
        val source = requireNotNull(db.workoutHistoryDao().getWorkoutHistoryById(sourceId))
        db.workoutHistoryDao().insert(source.copy(id = id))
        val set = db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(sourceId).first()
        db.setHistoryDao().insert(set.copy(id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39902"), workoutHistoryId = id))
        val rest = db.restHistoryDao().getByWorkoutHistoryId(sourceId).first()
        db.restHistoryDao().insert(rest.copy(id = UUID.fromString("feaa5cd9-8e10-46d8-99b0-6a1a1da39903"), workoutHistoryId = id))
        check(db.workoutHistoryDao().getCompletionSyncJournal().none { it.historyId == id })
    }
    @Test fun seedIsolatedWorkout() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        Fixture.setupWorkoutStore(context)
        context.filesDir.resolve("real-completion-fixture.json").writeText(
            fromWorkoutStoreToJSON(WorkoutStoreRepository.forActiveProfile(context).getWorkoutStore())
        )
    }
    @Test fun sendCompletedHistory() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        runBlocking {
            val id = UUID.fromString(context.filesDir.resolve("real-completion-history.txt").readText().trim())
            val db = AppDatabase.getDatabase(context)
            val history = requireNotNull(db.workoutHistoryDao().getWorkoutHistoryById(id))
            db.workoutHistoryDao().update(history.copy(ibiRecords = listOf(listOf(801, 802), listOf(803))))
            val set = db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).first()
            db.setHistoryDao().insert(set.copy(supersetRound = 2u, supersetExerciseIndex = 1u))
            db.restHistoryDao().insert(RestHistory(
                id = UUID.fromString("be23d9e8-c1b7-44ad-82cc-1f10b3596168"),
                workoutHistoryId = id,
                scope = RestHistoryScope.INTRA_EXERCISE,
                executionSequence = 43u,
                setData = RestSetData(startTimer = 30, endTimer = 0),
                startTime = history.startTime,
                endTime = history.startTime,
                restSetId = UUID.fromString("be23d9e8-c1b7-44ad-82cc-1f10b3596169"),
                order = 0u,
            ))
        }
        CrossDeviceWearSyncStateHelper.waitForCompletedHistoryAndEnqueueSync(context)
        CrossDeviceWearSyncStateHelper.waitForWearSyncMarker(context)
    }
    @Test fun verifyCompletionJournalRetired() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = UUID.fromString(context.filesDir.resolve("real-completion-history.txt").readText().trim())
        val dao = AppDatabase.getDatabase(context).workoutHistoryDao()
        val history = requireNotNull(dao.getWorkoutHistoryById(id))
        check(history.isDone) { "Completed history missing" }
        check(history.ibiRecords == listOf(listOf(801, 802), listOf(803))) { "IBI samples changed on return sync" }
        val db = AppDatabase.getDatabase(context)
        check(db.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).any {
            it.executionSequence != null && it.supersetRound == 2u && it.supersetExerciseIndex == 1u
        }) { "Set execution metadata changed on return sync" }
        check(db.restHistoryDao().getById(UUID.fromString("be23d9e8-c1b7-44ad-82cc-1f10b3596168"))?.executionSequence == 43u) {
            "Rest execution metadata changed on return sync"
        }
        check(dao.getCompletionSyncJournal().none { it.historyId == id }) { "Journal still pending after successful sync" }
        check(dao.getIncomingSyncFence() != null) { "No versioned sync fence" }
    }
}

@RunWith(AndroidJUnit4::class)
class WearRealCompletionSyncE2ETest : WearBaseE2ETest() {
    override fun prepareAppStateBeforeLaunch() {
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
    }
    @Test fun completeWorkoutAndVerifyJournal() {
        startWorkout(Fixture.WORKOUT_NAME)
        WearWorkoutCompletionHelper.completeWorkoutViaStateMutations(
            device, context, maxSteps = 12, completionErrorMessage = "Workout did not complete", forceNotSend = true
        )
        runBlocking {
            val dao = AppDatabase.getDatabase(context).workoutHistoryDao()
            withTimeout(45_000) {
                while (true) {
                    val completed = dao.getAllWorkoutHistoriesByIsDone(true)
                    val journals = dao.getCompletionSyncJournal()
                    val match = completed.firstOrNull { history -> journals.any { it.historyId == history.id } }
                    if (match != null) {
                        context.filesDir.resolve("real-completion-history.txt").writeText(match.id.toString())
                        break
                    }
                    delay(250)
                }
            }
        }
    }
}
