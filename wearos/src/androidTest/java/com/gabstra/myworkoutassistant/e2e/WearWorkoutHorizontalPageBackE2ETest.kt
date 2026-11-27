package com.gabstra.myworkoutassistant.e2e

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Direction
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.e2e.driver.WearWorkoutDriver
import com.gabstra.myworkoutassistant.e2e.fixtures.WeightSetWorkoutStoreFixture
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearWorkoutHorizontalPageBackE2ETest : WearBaseE2ETest() {
    private lateinit var workoutDriver: WearWorkoutDriver

    @Before
    override fun baseSetUp() {
        super.baseSetUp()
        workoutDriver = createWorkoutDriver()
    }

    @Test
    fun backFromEveryReachableWorkoutHorizontalPageReturnsToExerciseDetail() {
        WeightSetWorkoutStoreFixture.setupWorkoutStore(context)
        launchAppFromHome()
        startWorkout(WeightSetWorkoutStoreFixture.getWorkoutName())
        assertExerciseDetailVisible()

        // The production pager order places INFO and PLATES immediately before detail.
        workoutDriver.navigateToPagerPage(Direction.RIGHT)
        device.pressBack()
        assertExerciseDetailVisible()

        workoutDriver.navigateToPagerPage(Direction.RIGHT)
        assertPageVisible(By.text("Bench Press"), "plates")
        device.pressBack()
        assertExerciseDetailVisible()

        require(workoutDriver.navigateToExercisesPage()) {
            "Could not reach the production Exercises page"
        }
        device.pressBack()
        assertExerciseDetailVisible()

        // The first horizontal page contains production workout ControlsPage.
        repeat(4) { workoutDriver.navigateToPagerPage(Direction.RIGHT) }
        require(device.wait(Until.hasObject(By.desc("Workout controls page")), 3_000)) {
            "Could not reach production workout controls"
        }
        device.pressBack()
        assertExerciseDetailVisible()
    }

    @Test
    fun backOnExerciseDetailOpensUsualWorkoutConfirmation() {
        WeightSetWorkoutStoreFixture.setupWorkoutStore(context)
        launchAppFromHome()
        startWorkout(WeightSetWorkoutStoreFixture.getWorkoutName())
        assertExerciseDetailVisible()

        device.pressBack()
        require(device.wait(Until.hasObject(By.text("Exit workout")), 5_000)) {
            "Back on exercise detail did not open the usual exit confirmation"
        }
    }

    private fun assertExerciseDetailVisible() {
        require(device.wait(Until.hasObject(By.text("100.00")), 3_000)) {
            "Exercise detail did not reappear after Back"
        }
    }

    private fun assertPageVisible(selector: androidx.test.uiautomator.BySelector, pageName: String) {
        require(device.wait(Until.hasObject(selector), 3_000)) {
            "Could not reach production $pageName page"
        }
    }
}
