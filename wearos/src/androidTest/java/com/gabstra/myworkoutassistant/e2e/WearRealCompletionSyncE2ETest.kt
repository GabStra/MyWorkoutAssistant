package com.gabstra.myworkoutassistant.e2e

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.e2e.fixtures.MinimalCrossDeviceInsertedSetWorkoutStoreFixture as Fixture
import com.gabstra.myworkoutassistant.e2e.helpers.CrossDeviceWearSyncStateHelper
import com.gabstra.myworkoutassistant.e2e.helpers.WearWorkoutCompletionHelper
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import java.util.UUID
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearRealCompletionSyncSeedE2ETest {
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
        CrossDeviceWearSyncStateHelper.waitForCompletedHistoryAndEnqueueSync(context)
        CrossDeviceWearSyncStateHelper.waitForWearSyncMarker(context)
    }
    @Test fun verifyCompletionJournalRetired() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == "com.gabstra.myworkoutassistant.syncsafe")
        val id = UUID.fromString(context.filesDir.resolve("real-completion-history.txt").readText().trim())
        val dao = AppDatabase.getDatabase(context).workoutHistoryDao()
        check(dao.getWorkoutHistoryById(id)?.isDone == true) { "Completed history missing" }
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
