package com.gabstra.myworkoutassistant.e2e

import androidx.test.uiautomator.By
import androidx.test.uiautomator.Direction
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.WorkoutRecoveryCheckpointStore
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationRequiredWorkoutStoreFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.ResumeAWorkoutHistoryFixture
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.CompletionRecovery
import com.gabstra.myworkoutassistant.shared.workout.model.SessionOwnerDevice
import kotlinx.coroutines.runBlocking
import org.junit.Test
import java.time.LocalDateTime
import java.util.UUID

class WearRecoveryTimingE2ETest : WearBaseE2ETest() {
    private val fixture = ResumeAWorkoutHistoryFixture
    private val db get() = AppDatabase.getDatabase(context)

    override fun prepareAppStateBeforeLaunch() {
        fixture.setup(context)
        runBlocking {
            val dao = db.workoutRecordDao()
            val record = requireNotNull(dao.getWorkoutRecordByWorkoutId(fixture.WORKOUT_ID))
            dao.insert(record.copy(lastActiveSyncAt = LocalDateTime.now().minusHours(5).minusMinutes(59)))
        }
    }

    @Test
    fun interruptedCalibration_dismissalPreservesManualResumeCheckpoint() {
        CalibrationRequiredWorkoutStoreFixture.setupCalibrationLoadRecovery(context)
        val store = WorkoutRecoveryCheckpointStore(context)
        val checkpoint = requireNotNull(store.load())
        launchAppFromHome()
        val driver = createWorkoutDriver()
        check(driver.waitForRecoveryDialog(5_000))
        check(device.hasObject(By.desc(context.getString(R.string.page_recovery_cd_calibration_continue))))
        driver.clickRecoveryDismiss()
        launchAppFromHome()
        assertSelectionOnly()
        check(store.load() == checkpoint) { "Dismissal must not erase the saved calibration state" }
    }

    @Test
    fun interruptedSession_dismissalSurvivesRelaunch_butDoesNotHideAnotherHistory() {
        val driver = createWorkoutDriver()
        check(driver.waitForRecoveryDialog(5_000))
        driver.clickRecoveryDismiss()
        launchAppFromHome()
        assertSelectionOnly()
        runBlocking {
            val record = requireNotNull(db.workoutRecordDao().getWorkoutRecordByWorkoutId(fixture.WORKOUT_ID))
            val history = requireNotNull(db.workoutHistoryDao().getWorkoutHistoryById(record.workoutHistoryId))
            check(!history.isDone)
            val next = history.copy(id = UUID.randomUUID())
            db.workoutHistoryDao().insert(next)
            db.workoutRecordDao().insert(record.copy(workoutHistoryId = next.id))
        }
        launchAppFromHome()
        check(driver.waitForRecoveryDialog(5_000))
    }

    @Test
    fun oldOrPhoneOwnedSession_doesNotPromptOrDeleteProgress() {
        check(createWorkoutDriver().waitForRecoveryDialog(5_000))
        val dao = db.workoutRecordDao()
        val record = runBlocking { requireNotNull(dao.getWorkoutRecordByWorkoutId(fixture.WORKOUT_ID)) }
        runBlocking { dao.insert(record.copy(lastActiveSyncAt = LocalDateTime.now().minusHours(6).minusMinutes(1))) }
        launchAppFromHome()
        assertSelectionOnly()
        val driver = createWorkoutDriver()
        val openWorkout = context.getString(R.string.wear_open_workout_cd, fixture.WORKOUT_NAME)
        val workout = requireNotNull(driver.scrollUntilFound(By.desc(openWorkout), Direction.DOWN))
        driver.clickObjectOrAncestor(workout)
        check(driver.scrollUntilFound(By.desc(context.getString(R.string.wear_resume_workout_cd)), Direction.DOWN) != null)
        runBlocking {
            check(dao.isOpenSession(record.workoutHistoryId, record.workoutId))
            dao.insert(record.copy(ownerDevice = SessionOwnerDevice.PHONE.name))
        }
        launchAppFromHome()
        assertSelectionOnly()
        check(runBlocking { dao.isOpenSession(record.workoutHistoryId, record.workoutId) })
    }

    @Test
    fun completionDecisionPrecedesResume() {
        val driver = createWorkoutDriver()
        check(driver.waitForRecoveryDialog(5_000))
        val id = UUID.randomUUID()
        val dao = db.workoutHistoryDao()
        try {
            runBlocking { dao.saveCompletionRecovery(CompletionRecovery(id, "{}", "{}")) }
            launchAppFromHome()
            check(device.hasObject(By.text(context.getString(R.string.completion_recovery_apply_title))))
            check(!driver.isRecoveryDialogVisible())
            fun click(label: Int) {
                val button = requireNotNull(driver.scrollUntilFound(By.text(context.getString(label)), Direction.DOWN))
                driver.clickObjectOrAncestor(button)
            }
            click(R.string.completion_recovery_keep)
            check(device.wait(Until.hasObject(By.text(context.getString(R.string.components_action_not_now))), 5_000))
            click(R.string.completion_recovery_keep)
            check(driver.waitForRecoveryDialog(10_000))
            check(runBlocking { dao.getCompletionRecovery(id) == null })
        } finally {
            runBlocking { dao.deleteCompletionRecovery(id) }
        }
    }

    private fun assertSelectionOnly() {
        check(device.wait(Until.hasObject(By.text("My Workout Assistant")), 5_000))
        check(!createWorkoutDriver().waitForRecoveryDialog(1_000))
    }
}
