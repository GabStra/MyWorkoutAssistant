package com.gabstra.myworkoutassistant.e2e

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Direction
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.time.LocalDateTime
import java.util.UUID
import kotlinx.coroutines.runBlocking
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPageRestSemantics
import com.gabstra.myworkoutassistant.e2e.driver.WearWorkoutDriver
import com.gabstra.myworkoutassistant.e2e.fixtures.ExerciseToExerciseRestWorkoutStoreFixture
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearExerciseRestExercisesPageE2ETest : WearBaseE2ETest() {
    private lateinit var workoutDriver: WearWorkoutDriver

    @Before
    override fun baseSetUp() {
        super.baseSetUp()
        workoutDriver = createWorkoutDriver()
    }

    @Test
    fun previousSession_showsRecordedRowsSeparatelyFromLiveSets() {
        val workout = ExerciseToExerciseRestWorkoutStoreFixture.setupWorkoutStore(context)
        val start = LocalDateTime.now().minusDays(1)
        val history = WorkoutHistory(
            id = UUID.randomUUID(), workoutId = workout.id, globalId = workout.globalId,
            date = start.toLocalDate(), time = start.toLocalTime(), startTime = start,
            duration = 180, heartBeatRecords = emptyList(), isDone = true, hasBeenSentToHealth = false,
        )
        val rows = workout.workoutComponents.filterIsInstance<Exercise>().mapIndexed { index, exercise ->
            val weight = 85.0 - 20 * index
            SetHistory(
                id = UUID.randomUUID(), workoutHistoryId = history.id, exerciseId = exercise.id,
                setId = exercise.sets.first().id, order = 0u, executionSequence = index.toUInt(),
                startTime = start.plusMinutes(index.toLong()), endTime = start.plusMinutes(index + 1L),
                setData = WeightSetData(actualWeight = weight, actualReps = 7, volume = weight * 7),
                skipped = false,
            )
        }
        runBlocking {
            val database = AppDatabase.getDatabase(context)
            database.workoutHistoryDao().insert(history)
            database.setHistoryDao().insertAll(*rows.toTypedArray())
        }
        launchAppFromHome()
        startWorkout(workout.name)
        workoutDriver.navigateToPagerPage(Direction.LEFT)
        val previous = context.getString(R.string.page_previous_session_step_indicator, 1, 2)
        require(device.wait(Until.hasObject(By.text(previous)), 4_000))
        require(device.hasObject(By.text("85")))
        device.waitForIdle()
        device.takeScreenshot(java.io.File(context.getExternalFilesDir(null), "previous.png"))
        val x = device.displayWidth / 2
        device.swipe(x, device.displayHeight * 2 / 3, x, device.displayHeight / 3, 18)
        require(device.wait(Until.hasObject(By.text(context.getString(R.string.page_previous_session_step_indicator, 2, 2))), 3_000))
        require(device.hasObject(By.text("65")))
        device.waitForIdle()
        workoutDriver.navigateToPagerPage(Direction.LEFT)
        device.waitForIdle()
        require(device.wait(Until.hasObject(By.desc(context.getString(R.string.page_exercises_cd_sets_viewer))), 3_000))
        require(device.hasObject(By.text("Bench Press")))
    }

    @Test
    fun exercisesPage_showsStandaloneRestPageBetweenExercises() {
        ExerciseToExerciseRestWorkoutStoreFixture.setupWorkoutStore(context)
        launchAppFromHome()
        startWorkout(ExerciseToExerciseRestWorkoutStoreFixture.getWorkoutName())

        workoutDriver.completeCurrentSet()
        dismissTutorialIfPresent(TutorialContext.REST_SCREEN, 2_000)

        val restVisible = device.wait(Until.hasObject(By.textContains(":")), 5_000)
        require(restVisible) { "Rest screen did not appear after completing first exercise" }

        val onExercisesPage = workoutDriver.navigateToExercisesPage()
        require(onExercisesPage) { "Exercises page did not appear from inter-exercise rest" }

        val restDurationVisible = device.wait(
            Until.hasObject(By.descContains(ExercisesPageRestSemantics.restDurationRowDescription(""))),
            3_000
        )
        require(restDurationVisible) { "Rest duration row semantics were not visible on ExercisesPage" }

        val upNextVisible = device.wait(
            Until.hasObject(By.text("UP NEXT")),
            3_000
        )
        require(upNextVisible) { "UP NEXT label was not visible on the inter-exercise rest page" }

        val nextExerciseVisible = device.wait(
            Until.hasObject(By.desc(ExercisesPageRestSemantics.nextExerciseDescription("Barbell Row"))),
            3_000
        )
        require(nextExerciseVisible) { "Next exercise semantics were not visible on inter-exercise rest page" }
    }

    @Test
    fun exercisesPage_pagesOnlyOnFreshSwipeAtListEdge() {
        ExerciseToExerciseRestWorkoutStoreFixture.setupWorkoutStore(context, setsPerExercise = 8)
        launchAppFromHome()
        startWorkout(ExerciseToExerciseRestWorkoutStoreFixture.getWorkoutName())
        require(workoutDriver.navigateToExercisesPage())

        fun stepCenter(index: Int): Int {
            device.waitForIdle()
            val label = context.getString(R.string.page_exercises_step_indicator, index, 3)
            val counter = requireNotNull(device.wait(Until.findObject(By.text(label)), 3_000)) {
                "Expected $label"
            }
            return counter.visibleBounds.centerY()
        }

        fun assertSetVisible(number: Int) {
            // The reps column can contain the same number as the expected set.
            val visible = device.wait(Until.findObjects(By.text(number.toString())), 3_000)
            require(visible.orEmpty().any { it.visibleBounds.centerX() < device.displayWidth / 3 }) {
                "Set $number not visible in the set column"
            }
        }

        val footerCenter = stepCenter(1)
        fun assertStep(index: Int) {
            require(stepCenter(index) == footerCenter) { "Step counter moved on page $index" }
        }

        fun scrollSets(up: Boolean) {
            val x = device.displayWidth / 2
            val start = device.displayHeight / 5
            val end = device.displayHeight / 10
            if (up) device.swipe(x, device.displayHeight - start, x, end, 32)
            else device.swipe(x, start, x, device.displayHeight - end, 32)
        }

        fun turnPage(up: Boolean) {
            // A short, slow drag should work without relying on fling velocity.
            val x = device.displayWidth / 2
            val center = device.displayHeight / 2
            val delta = device.displayHeight / 20 * if (up) 1 else -1
            device.swipe(x, center + delta, x, center - delta, 110)
        }

        fun flick(up: Boolean, steps: Int = 7) {
            val x = device.displayWidth / 2
            val y = device.displayHeight / 2
            val delta = device.displayHeight / 16 * if (up) -1 else 1
            device.swipe(x, y, x, y + delta, steps)
        }

        scrollSets(up = true)
        assertStep(1)
        assertSetVisible(8)
        flick(up = true)
        assertStep(2)
        turnPage(up = false)
        assertStep(1)
        turnPage(up = true)
        assertStep(2)
        turnPage(up = true)
        assertStep(3)
        scrollSets(up = true)
        assertStep(3)
        assertSetVisible(8)
        scrollSets(up = false)
        assertStep(3)
        assertSetVisible(1)
        flick(up = false)
        assertStep(2)
        // One step injects DOWN and UP with no intermediate MOVE.
        flick(up = false, steps = 1)
        assertStep(1)
        // Returning through rest should preserve the edge, not reset to the first set.
        assertSetVisible(8)
    }
}
