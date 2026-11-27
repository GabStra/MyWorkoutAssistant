package com.gabstra.myworkoutassistant.e2e

import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.lifecycle.ViewModelProvider
import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.e2e.fixtures.MultipleSetsAndRestsWorkoutStoreFixture
import com.gabstra.myworkoutassistant.e2e.helpers.WearWorkoutStateMutationHelper
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.lang.reflect.Field
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Regression for the live "unsaved session" completion recovery route.
 *
 * The old release could leave [WorkoutViewModel.persistenceDatabase] bound to one Room pool
 * while [WorkoutViewModel.exerciseSessionProgressionDao] belonged to another pool for the same
 * profile file. The final completion runs a DB-only transaction on the persistence database
 * and writes through the progression DAO inside it, so the second pool hits SQLITE_BUSY and
 * the completion transaction rolls back.
 *
 * This test reproduces that exact condition on the retained live ViewModel without racing the
 * app: the app's own shared [AppDatabase] stays the persistence database (so the outer
 * transaction is serialized with all other app writes), and only the progression DAO is
 * injected from a separate, pre-opened Room instance for the same profile file. It then
 * verifies the full live recovery route:
 *  - the final completion fails with the SQLITE_BUSY database lock coming from the progression
 *    DAO, and nothing is persisted;
 *  - the sentinel final set stays in the live ViewModel;
 *  - an activity configuration recreation keeps the same ViewModel/session while rebinding the
 *    progression DAO onto the shared instance;
 *  - the live-session recovery prompt is dismissed (not resumed, not discarded);
 *  - retrying the completion succeeds and persists the sentinel final set and exactly one
 *    completed history.
 */
@RunWith(AndroidJUnit4::class)
class WearCompletionDbMismatchRecoveryE2ETest : WearBaseE2ETest() {

    private companion object {
        const val SENTINEL_REPS = 7
        const val SENTINEL_WEIGHT = 110.0
        const val TARGET_PACKAGE = "com.gabstra.myworkoutassistant.syncsafe"
    }

    override fun prepareAppStateBeforeLaunch() {
        MultipleSetsAndRestsWorkoutStoreFixture.setupWorkoutStore(context)
        if (InstrumentationRegistry.getArguments().getString("recovery_test_progression") == "off") {
            val repository = WorkoutStoreRepository.forActiveProfile(context)
            val store = repository.getWorkoutStore()
            repository.saveWorkoutStore(store.copy(workouts = store.workouts.map { workout ->
                workout.copy(workoutComponents = workout.workoutComponents.map { component ->
                    if (component is Exercise) component.copy(progressionMode = ProgressionMode.OFF) else component
                })
            }))
        }
    }

    @Test
    fun finalSetCompletion_failsOnCrossPoolDao_andRetryAfterRecreationPersistsSentinelOnce() {
        check(context.packageName == TARGET_PACKAGE) {
            "This regression must run against the isolated package $TARGET_PACKAGE, was ${context.packageName}"
        }

        val sharedDb = AppDatabase.getDatabase(context)
        val databaseName = Profiles.databaseName(Profiles.activeProfileId(context))

        // Build and fully open the second Room instance before the workout starts so that no
        // connection setup happens while the app is mid-workout. Its pool is deliberately
        // distinct from the app's shared pool for the same profile file.
        val independentDb = buildAndWarmIndependentDatabase(databaseName)
        assertNotSame(
            "The injected progression pool must be a distinct Room instance from the shared database",
            sharedDb,
            independentDb
        )

        startWorkout(MultipleSetsAndRestsWorkoutStoreFixture.getWorkoutName())

        // Walk to the final weight set through the normal flow: complete set 1, skip its rest.
        require(
            WearWorkoutStateMutationHelper.completeCurrentSet(
                device = device,
                context = context,
                timeoutMs = 20_000,
                forceNotSend = true
            )
        ) { "Completing the first set did not advance the workout" }
        require(
            WearWorkoutStateMutationHelper.skipCurrentRest(
                device = device,
                timeoutMs = 15_000,
                forceNotSend = true
            )
        ) { "Skipping the rest did not advance to the final set" }

        val viewModel = requireNotNull(appViewModelOf(currentResumedActivity())) {
            "No resumed activity exposing AppViewModel"
        }
        val finalSetId = requireNotNull(
            (viewModel.workoutState.value as? WorkoutState.Set)?.set?.id
        ) { "Workout is not on a final Set state before injection" }

        require(
            WearWorkoutStateMutationHelper.updateCurrentWeightSet(
                device = device,
                actualReps = SENTINEL_REPS,
                actualWeight = SENTINEL_WEIGHT
            )
        ) { "Could not write the sentinel final set values into the live ViewModel" }
        assertSentinelFinalSet(viewModel, finalSetId, stage = "before completion attempt")

        // The production persistence database must already be the app's shared instance.
        assertSame(
            "persistenceDatabase must already be bound to the app's shared database",
            sharedDb,
            readFieldOnMain(viewModel, "persistenceDatabase")
        )

        // Inject only the progression DAO from the independent pool. This is the owning defect:
        // persistenceDatabase and exerciseSessionProgressionDao no longer share a connection pool.
        setProgressionDaoOnMain(viewModel, independentDb)
        assertSame(
            "exerciseSessionProgressionDao must be rebound to the independent pool",
            independentDb.exerciseSessionProgressionDao(),
            readFieldOnMain(viewModel, "exerciseSessionProgressionDao")
        )

        // Trigger the real final completion; it must fail while the pools are mismatched.
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            viewModel.storeSetData()
            viewModel.pushAndStoreWorkoutData(isDone = true, context = context, forceNotSend = true)
            viewModel.goToNextState()
        }
        val failed = waitUntil(30_000) {
            viewModel.completionPushState.value is CompletionPushState.Failed
        }
        assertTrue(
            "Final completion must fail while persistenceDatabase and exerciseSessionProgressionDao " +
                "belong to different pools; state=${viewModel.completionPushState.value}",
            failed
        )
        assertTrue("The failed session must remain on the completion screen", viewModel.workoutState.value is WorkoutState.Completed)
        println("DB_MISMATCH_COMPLETION_STATE=${viewModel.completionPushState.value}")

        // Prove the failure cause from the production completion log rather than by running an
        // extra transaction from the test (which could race the app's own writes).
        val failureEvidence = captureCompletionFailureEvidence()
        println("DB_MISMATCH_FAILURE_EVIDENCE_BEGIN")
        println(failureEvidence.take(6000))
        println("DB_MISMATCH_FAILURE_EVIDENCE_END")
        assertTrue(
            "The completion failure must be a SQLite database lock. Evidence:\n$failureEvidence",
            failureEvidence.contains("SQLITE_BUSY", ignoreCase = true) ||
                failureEvidence.contains("database is locked", ignoreCase = true)
        )
        assertTrue(
            "The locked write must come from the injected progression DAO path. Evidence:\n$failureEvidence",
            failureEvidence.contains("ExerciseSessionProgressionDao") ||
                failureEvidence.contains("deleteByWorkoutHistoryId")
        )

        // Nothing may be committed by the failed completion.
        runBlocking {
            val workoutId = viewModel.selectedWorkout.value.id
            val completed = sharedDb.workoutHistoryDao().getAllWorkoutHistoriesByIsDone(true)
                .filter { it.workoutId == workoutId }
            assertTrue(
                "A failed completion must not persist a completed history row; found ${completed.size}",
                completed.isEmpty()
            )
        }

        // The live unsaved session must retain the exact sentinel final set.
        assertSentinelFinalSet(viewModel, finalSetId, stage = "after failed completion")

        // ---- Activity configuration recreation ----
        val activityBefore = requireNotNull(currentResumedActivity()) {
            "No resumed activity before recreation"
        }
        val progressionBefore = readFieldOnMain(viewModel, "exerciseSessionProgressionDao")

        device.executeShellCommand("cmd uimode night yes")

        val activityAfter = requireNotNull(waitForNewResumedActivity(activityBefore, 30_000)) {
            "Activity was not recreated into a new resumed instance"
        }
        val viewModelAfter = requireNotNull(appViewModelOf(activityAfter)) {
            "Recreated activity did not expose AppViewModel"
        }
        assertSame(
            "The workout ViewModel must survive the configuration recreation",
            viewModel,
            viewModelAfter
        )

        val linearized = waitUntil(30_000) {
            readFieldOnMain(viewModel, "exerciseSessionProgressionDao") ===
                AppDatabase.getDatabase(context).exerciseSessionProgressionDao()
        }
        assertTrue(
            "Recreation must rebind exerciseSessionProgressionDao onto the shared instance",
            linearized
        )
        assertNotSame(
            "exerciseSessionProgressionDao must actually change during the rebind",
            progressionBefore,
            readFieldOnMain(viewModel, "exerciseSessionProgressionDao")
        )
        assertSame(
            "persistenceDatabase must still be the shared instance after recreation",
            AppDatabase.getDatabase(context),
            readFieldOnMain(viewModel, "persistenceDatabase")
        )
        println(
            "DB_REBIND persistence=${readFieldOnMain(viewModel, "persistenceDatabase")} " +
                "progression=${readFieldOnMain(viewModel, "exerciseSessionProgressionDao")}"
        )

        // Dismiss the live-session recovery prompt without resuming or discarding it.
        val driver = createWorkoutDriver()
        val recoveryPromptShown = driver.waitForRecoveryDialog(30_000)
        assertTrue(
            "The live unsaved session must surface a recovery prompt after recreation",
            recoveryPromptShown
        )
        driver.clickRecoveryDismiss(timeoutMs = 10_000)
        assertFalse(
            "The recovery prompt must be dismissed after clicking Dismiss",
            driver.isRecoveryDialogVisible()
        )

        // The session (and sentinel) must still be live after recreation + dismissal.
        assertSentinelFinalSet(viewModel, finalSetId, stage = "after recreation and prompt dismissal")

        // ---- Retry completion ----
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            viewModel.pushAndStoreWorkoutData(isDone = true, context = context, forceNotSend = true)
        }
        val succeeded = waitUntil(30_000) {
            viewModel.completionPushState.value is CompletionPushState.Succeeded
        }
        assertTrue(
            "Retry completion must succeed once the DAOs share one pool; " +
                "state=${viewModel.completionPushState.value}",
            succeeded
        )
        println("DB_RETRY_COMPLETION_STATE=${viewModel.completionPushState.value}")

        val workoutId = viewModel.selectedWorkout.value.id
        runBlocking {
            val completed = sharedDb.workoutHistoryDao().getAllWorkoutHistoriesByIsDone(true)
                .filter { it.workoutId == workoutId }
            assertEquals(
                "Exactly one completed history must be persisted for the retried session",
                1,
                completed.size
            )
            val history = completed.single()
            assertTrue("Persisted history must be done", history.isDone)

            val setHistories = sharedDb.setHistoryDao().getSetHistoriesByWorkoutHistoryId(history.id)
            val finalSetRows = setHistories.filter { it.setId == finalSetId }
            assertEquals(
                "The sentinel final set must be persisted exactly once",
                1,
                finalSetRows.size
            )
            val setData = finalSetRows.single().setData
            assertTrue(
                "The persisted final set must be WeightSetData, was ${setData::class.java.name}",
                setData is WeightSetData
            )
            setData as WeightSetData
            assertEquals(
                "Persisted final reps must match the live sentinel",
                SENTINEL_REPS,
                setData.actualReps
            )
            assertEquals(
                "Persisted final weight must match the live sentinel",
                SENTINEL_WEIGHT,
                setData.actualWeight,
                0.0
            )
        }
    }

    private fun buildAndWarmIndependentDatabase(databaseName: String): AppDatabase {
        val database = Room.databaseBuilder(
            context.applicationContext,
            AppDatabase::class.java,
            databaseName
        ).build()
        // Force the connection open (and journal-mode setup) while the app is idle on the
        // selection screen, then keep the instance alive for the later injected write.
        runBlocking {
            var lastError: Throwable? = null
            repeat(10) {
                try {
                    database.exerciseSessionProgressionDao().getAllExerciseSessionProgressions()
                    return@runBlocking
                } catch (error: Exception) {
                    lastError = error
                    SystemClock.sleep(E2ETestTimings.MEDIUM_IDLE_MS)
                }
            }
            throw IllegalStateException("Could not open the independent Room instance", lastError)
        }
        return database
    }

    private fun setProgressionDaoOnMain(viewModel: AppViewModel, database: AppDatabase) {
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            field("exerciseSessionProgressionDao").set(viewModel, database.exerciseSessionProgressionDao())
        }
    }

    private fun captureCompletionFailureEvidence(): String {
        val pid = device.executeShellCommand("pidof $TARGET_PACKAGE").trim()
        val pidArgument = if (pid.isNotEmpty()) "--pid=$pid" else ""
        return device.executeShellCommand("logcat -d -v brief $pidArgument -t 4000")
    }

    private fun assertSentinelFinalSet(viewModel: AppViewModel, finalSetId: UUID, stage: String) {
        val state = viewModel.workoutState.value
        val setData = if (state is WorkoutState.Set) {
            assertEquals("$stage: live ViewModel moved off the final set", finalSetId, state.set.id)
            state.currentSetData
        } else {
            check(state is WorkoutState.Completed) { "$stage: unexpected workout state $state" }
            viewModel.executedSetsHistory.single { it.setId == finalSetId }.setData
        }
        val data = setData as? WeightSetData
            ?: error("$stage: final set data is not WeightSetData (${setData::class.java.name})")
        assertEquals("$stage: live sentinel reps changed", SENTINEL_REPS, data.actualReps)
        assertEquals("$stage: live sentinel weight changed", SENTINEL_WEIGHT, data.actualWeight, 0.0)
    }

    private fun field(name: String): Field =
        WorkoutViewModel::class.java.getDeclaredField(name).apply { isAccessible = true }

    private fun readFieldOnMain(viewModel: AppViewModel, name: String): Any? {
        var value: Any? = null
        InstrumentationRegistry.getInstrumentation().runOnMainSync { value = field(name).get(viewModel) }
        return value
    }

    private fun currentResumedActivity(): ComponentActivity? {
        var activity: ComponentActivity? = null
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            activity = ActivityLifecycleMonitorRegistry.getInstance()
                .getActivitiesInStage(Stage.RESUMED)
                .firstOrNull { it.packageName == context.packageName } as? ComponentActivity
        }
        return activity
    }

    private fun waitForNewResumedActivity(
        previous: ComponentActivity,
        timeoutMs: Long
    ): ComponentActivity? {
        val deadline = SystemClock.uptimeMillis() + timeoutMs
        while (SystemClock.uptimeMillis() < deadline) {
            val candidate = currentResumedActivity()
            if (candidate != null && candidate !== previous && !candidate.isDestroyed) {
                return candidate
            }
            SystemClock.sleep(E2ETestTimings.SHORT_IDLE_MS)
        }
        return currentResumedActivity()?.takeIf { it !== previous }
    }

    private fun appViewModelOf(activity: ComponentActivity?): AppViewModel? {
        activity ?: return null
        var viewModel: AppViewModel? = null
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            viewModel = ViewModelProvider(activity)[AppViewModel::class.java]
        }
        return viewModel
    }

    private fun waitUntil(timeoutMs: Long, predicate: () -> Boolean): Boolean {
        val deadline = SystemClock.uptimeMillis() + timeoutMs
        while (SystemClock.uptimeMillis() < deadline) {
            if (predicate()) {
                return true
            }
            SystemClock.sleep(E2ETestTimings.SHORT_IDLE_MS)
        }
        return predicate()
    }
}
