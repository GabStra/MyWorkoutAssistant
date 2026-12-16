package com.gabstra.myworkoutassistant.e2e

import android.app.NotificationManager
import android.content.Intent
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import com.gabstra.myworkoutassistant.MainActivity
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Direction
import androidx.test.uiautomator.Until
import android.os.SystemClock
import android.util.Log
import com.gabstra.myworkoutassistant.composables.SetValueSemantics
import com.gabstra.myworkoutassistant.e2e.driver.WearWorkoutDriver
import com.gabstra.myworkoutassistant.e2e.fixtures.MultipleSetsAndRestsWorkoutStoreFixture
import com.gabstra.myworkoutassistant.e2e.helpers.WearWorkoutStateMutationHelper
import com.gabstra.myworkoutassistant.shared.AppDatabase
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.Before
import org.junit.Test

class WearLeaveWorkoutE2ETest : WearBaseE2ETest() {
    private lateinit var workoutDriver: WearWorkoutDriver

    @Before
    override fun baseSetUp() {
        super.baseSetUp()
        workoutDriver = createWorkoutDriver()
    }

    /**
     * The app loads its workout store once at launch. Seeding this fixture inside the test body
     * left the running app on the base-seed store (different workout id), so the record created by
     * the session could never be resolved for "Resume" after relaunch. Seed before launch instead.
     */
    override fun prepareAppStateBeforeLaunch() {
        MultipleSetsAndRestsWorkoutStoreFixture.setupWorkoutStore(context)
    }

    @Test
    fun activeWorkout_backgroundAndRecreationDoNotPrompt() {
        startWorkout(MultipleSetsAndRestsWorkoutStoreFixture.getWorkoutName())
        check(WearWorkoutStateMutationHelper.completeCurrentSet(device, context, timeoutMs = 15_000))
        workoutDriver.skipRest()
        val set = By.descContains(SetValueSemantics.WeightSetTypeDescription)
        check(device.wait(Until.hasObject(set), 10_000))
        check(runBlocking { AppDatabase.getDatabase(context).workoutRecordDao().getAll().isNotEmpty() })
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        fun resumedActivity(): MainActivity? {
            var result: MainActivity? = null
            instrumentation.runOnMainSync {
                result = ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                    .filterIsInstance<MainActivity>().singleOrNull()
            }
            return result
        }
        val original = requireNotNull(resumedActivity())
        device.pressHome()
        check(device.wait(Until.gone(set), 5_000))
        context.startActivity(Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        })
        check(device.wait(Until.hasObject(set), 10_000))
        check(resumedActivity() === original)
        check(!workoutDriver.waitForRecoveryDialog(1_000))
        instrumentation.runOnMainSync { original.recreate() }
        val deadline = SystemClock.uptimeMillis() + 10_000
        while (SystemClock.uptimeMillis() < deadline && resumedActivity()?.let { it !== original } != true) {
            SystemClock.sleep(100)
        }
        check(requireNotNull(resumedActivity()) !== original)
        check(device.wait(Until.hasObject(set), 10_000))
        check(!workoutDriver.waitForRecoveryDialog(1_000))
    }

    @Test
    fun leaveWorkout_cancelKeepsSession_confirmPreservesAndCanResume() {
        startWorkout(MultipleSetsAndRestsWorkoutStoreFixture.getWorkoutName())
        require(
            WearWorkoutStateMutationHelper.completeCurrentSet(
                device = device,
                context = context,
                timeoutMs = 15_000
            )
        ) { "Could not complete the first set deterministically." }
        dismissTutorialIfPresent(TutorialContext.REST_SCREEN, 2_000)
        workoutDriver.skipRest()
        require(device.wait(
            Until.hasObject(By.descContains(SetValueSemantics.WeightSetTypeDescription)),
            5_000
        )) { "The deterministic second set did not become active." }

        val originalHistoryId = runBlocking {
            AppDatabase.getDatabase(context).workoutHistoryDao()
                .getAllUnfinishedWorkoutHistories().single().id
        }
        val notificationManager = context.getSystemService(NotificationManager::class.java)
        require(hasOngoingWorkoutNotification(notificationManager)) {
            "Expected the production workout notification before leaving."
        }

        openLeaveWorkoutConfirmation()
        workoutDriver.clickObjectCenter(
            device.wait(Until.findObject(By.desc("Close")), 5_000)
                ?: device.wait(Until.findObject(By.desc("Cancel")), 1_000)
                ?: error("Leave workout confirmation cancel control was not visible.")
        )
        require(device.wait(Until.gone(By.text("Your workout progress will be saved. You can resume it later.")), 5_000)) {
            "Leave workout confirmation did not close after cancellation."
        }
        // Cancelling returns to Controls, not to the primary set page: assert the preserved
        // session through the production record first, then navigate back to the set page before
        // asserting its UI. Treating the current (Controls) page as a lost set was the bug.
        val retainedHistoryId = runBlocking {
            AppDatabase.getDatabase(context).workoutHistoryDao()
                .getAllUnfinishedWorkoutHistories().singleOrNull()?.id
        }
        require(retainedHistoryId == originalHistoryId) {
            "Cancel should retain the active workout session. expected=$originalHistoryId actual=$retainedHistoryId"
        }
        require(
            workoutDriver.navigateToPagerPageUntilVisible(
                target = By.desc("Weight Set screen"),
                maxSwipesPerDirection = 6,
            )
        ) { "Could not return to the primary set page after cancelling Leave." }
        require(device.hasObject(By.descContains(SetValueSemantics.WeightSetTypeDescription))) {
            "Cancel should retain the active workout set."
        }

        openLeaveWorkoutConfirmation()
        val confirmationVisible = device.wait(
            Until.hasObject(By.text("Your workout progress will be saved. You can resume it later.")),
            5_000
        )
        require(confirmationVisible) { "Leave workout confirmation did not appear." }
        val done = device.wait(Until.findObject(By.desc("Done")), 5_000)
            ?: error("Confirmation Done control was not visible.")
        val doneBounds = done.visibleBounds
        device.swipe(doneBounds.centerX(), doneBounds.centerY(), doneBounds.centerX(), doneBounds.centerY(), 200)
        SystemClock.sleep(500)

        require(device.wait(Until.hasObject(By.text("My Workout Assistant")), 10_000)) {
            "Confirming Leave workout did not return to workout selection."
        }
        require(!hasOngoingWorkoutNotification(notificationManager)) {
            "Leave workout should dismiss the production ongoing workout notification."
        }
        val unfinished = runBlocking {
            AppDatabase.getDatabase(context).workoutHistoryDao()
                .getAllUnfinishedWorkoutHistories()
        }
        require(unfinished.singleOrNull()?.id == originalHistoryId) {
            "Leave workout should preserve the same unfinished session. histories=${unfinished.map { it.id }}"
        }
        require(
            runBlocking {
                AppDatabase.getDatabase(context).workoutRecordDao()
                    .getWorkoutRecordByWorkoutHistoryId(originalHistoryId) != null
            }
        ) { "The completed first set should remain persisted in the unfinished session." }

        launchAppFromHome()
        require(!workoutDriver.waitForRecoveryDialog(1_000)) {
            "Intentionally leaving must not trigger automatic recovery on relaunch."
        }
        workoutDriver.openWorkoutDetailAndStartOrResume(
            workoutName = MultipleSetsAndRestsWorkoutStoreFixture.getWorkoutName(),
            timeoutMs = defaultTimeoutMs
        )
        dismissTutorialIfPresent(TutorialContext.HEART_RATE, 2_000)
        val setVisible = device.wait(
            Until.hasObject(By.descContains(SetValueSemantics.WeightSetTypeDescription)),
            10_000
        )
        require(setVisible) { "Resuming the left workout did not return to a set screen." }
        val resumedHistoryId = runBlocking {
            AppDatabase.getDatabase(context).workoutHistoryDao()
                .getAllUnfinishedWorkoutHistories().singleOrNull()?.id
        }
        require(resumedHistoryId == originalHistoryId) {
            "Resume should reopen the original unfinished session. expected=$originalHistoryId actual=$resumedHistoryId"
        }
        require(device.hasObject(By.text("Bench Press"))) {
            "Resume should retain the same workout and next unfinished exercise."
        }
    }

    private fun openLeaveWorkoutConfirmation() {
        // Find Controls from the current pager page; cancellation leaves us on Controls.
        // Verify after every swipe instead of trusting a fixed swipe count: a snapping pager can
        // skip a page, and the starting page after a rest/leave path is not guaranteed.
        require(
            workoutDriver.navigateToPagerPageUntilVisible(
                target = By.desc("Workout controls page"),
                maxSwipesPerDirection = 6,
            )
        ) {
            "Could not navigate to the Controls page."
        }
        val leaveSelector = By.desc("Leave workout and resume later")
        val dialogText = "Your workout progress will be saved. You can resume it later."
        val initialAction = workoutDriver.scrollUntilFound(
            selector = leaveSelector,
            direction = Direction.DOWN,
            initialWaitMs = 1_000
        ) ?: device.wait(Until.findObject(leaveSelector), 2_000)
            ?: error("Leave workout action was not visible on Controls.")
        // The transformed list can still be settling when scrollUntilFound returns; re-read the
        // action after a settle so the tap uses its final position, and tap the node's own bounds
        // instead of a scrollable ancestor's centre.
        SystemClock.sleep(400)
        device.waitForIdle(600)
        val action = device.wait(Until.findObject(leaveSelector), 1_000) ?: initialAction
        Log.d(
            "WearLeaveWorkoutE2E",
            "Leave action bounds=${action.visibleBounds} display=${device.displayWidth}x${device.displayHeight} " +
                "hasDialogText=${device.hasObject(By.text(dialogText))}"
        )
        workoutDriver.clickObjectCenter(action)
        var dialogShown = device.wait(
            Until.hasObject(By.text(dialogText)),
            4_000
        )
        if (!dialogShown && device.hasObject(By.desc("Workout controls page"))) {
            // One re-find after the first tap failed to act: the list may have moved again.
            SystemClock.sleep(300)
            val settledAction = device.findObject(leaveSelector)
            if (settledAction != null) {
                Log.d(
                    "WearLeaveWorkoutE2E",
                    "Retrying Leave action at bounds=${settledAction.visibleBounds}"
                )
                workoutDriver.clickObjectCenter(settledAction)
                dialogShown = device.wait(Until.hasObject(By.text(dialogText)), 3_000)
            }
        }
        if (!dialogShown) {
            val artifactDir = context.getExternalFilesDir(null)
            device.takeScreenshot(File(artifactDir, "leave_failure.png"))
            device.dumpWindowHierarchy(File(artifactDir, "leave_failure_ui.xml"))
            Log.d(
                "WearLeaveWorkoutE2E",
                "Leave confirmation missing after click. artifacts=$artifactDir controlsPage=${device.hasObject(By.desc("Workout controls page"))} " +
                    "leaveExists=${device.hasObject(By.desc("Leave workout and resume later"))} " +
                    "leaveBounds=${device.findObject(By.desc("Leave workout and resume later"))?.visibleBounds}"
            )
        }
        require(dialogShown) { "Tapping Leave workout did not show its confirmation." }
    }

    private fun hasOngoingWorkoutNotification(manager: NotificationManager): Boolean =
        manager.activeNotifications.any {
            it.id == 1 && it.notification.channelId == "workout_progress_channel"
        }
}
