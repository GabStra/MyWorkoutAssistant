package com.gabstra.myworkoutassistant.e2e

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.e2e.helpers.TestWorkoutStoreSeeder
import com.gabstra.myworkoutassistant.services.RunningTrackingService
import com.gabstra.myworkoutassistant.shared.fromJSONToWorkoutPlanPackage
import com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCue
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearRunningCueE2ETest : WearBaseE2ETest() {
    private val firstCue = "Relax shoulders"
    private val nextCue = "Easy stride"
    private val plan by lazy {
        val assets = InstrumentationRegistry.getInstrumentation().context.assets
        fromJSONToWorkoutPlanPackage(assets.open("running_hr_targets.json").bufferedReader().use { it.readText() })
    }

    override fun seedWorkoutStore() {
        val run = plan.workouts.first()
        val exercise = (run.workoutComponents.single() as Exercise).copy(
            timedCues = listOf(TimedExerciseCue(0, firstCue), TimedExerciseCue(7, nextCue)),
        )
        TestWorkoutStoreSeeder.seedWorkoutStore(
            context, TestWorkoutStoreSeeder.createDefaultTestWorkoutStore().copy(
                workouts = listOf(run.copy(workoutComponents = listOf(exercise))),
                exerciseDefinitions = plan.exerciseDefinitions,
            ),
        )
    }

    @Test
    fun runCuesUseActiveTimeAcrossPauseAndResume() {
        val driver = createWorkoutDriver()
        fun clickControl(description: Int) {
            val label = context.getString(description)
            val button = requireNotNull(device.wait(Until.findObject(By.desc(label)), 5000)) { "Missing $label" }
            driver.clickObjectOrAncestor(button)
        }
        startWorkout(plan.workouts.first().name)
        check(!device.hasObject(By.text(firstCue)))
        try {
            clickControl(R.string.run_cd_start_run)
            check(device.wait(Until.hasObject(By.text(firstCue)), 5000)) { "Missing start cue" }
            device.pressBack()
            clickControl(R.string.run_cd_pause_run)
            val clock = RunningTrackingService.state
            val pausedAt = runBlocking {
                withTimeout(5000) { clock.first { it.paused }.elapsedTimeMillis }
            }
            check(pausedAt < 7000)
            check(!device.wait(Until.hasObject(By.text(nextCue)), 7500)) { "Cue fired while paused" }
            assertEquals(pausedAt, clock.value.elapsedTimeMillis)
            clickControl(R.string.run_cd_resume_run)
            check(device.wait(Until.hasObject(By.text(nextCue)), 10000)) { "Missing cue after resume" }
            check(clock.value.elapsedTimeMillis >= 7000)
        } finally {
            RunningTrackingService.stop(context)
        }
    }
}
