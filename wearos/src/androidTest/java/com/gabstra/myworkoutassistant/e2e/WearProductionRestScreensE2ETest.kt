package com.gabstra.myworkoutassistant.e2e

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.uiautomator.By
import androidx.test.uiautomator.StaleObjectException
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.e2e.driver.WearWorkoutDriver
import com.gabstra.myworkoutassistant.e2e.fixtures.ExerciseToExerciseRestWorkoutStoreFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.MultipleSetsAndRestsWorkoutStoreFixture
import java.io.File
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Reaches the production Wear rest screens through the real workout flow:
 *
 * - a rest inserted between two sets of the same exercise (RestScreen timer page)
 * - a rest inserted between two exercises (RestScreen timer page and ExercisesPage rest page)
 *
 * The assertions use production resources/semantics instead of previews or fixture-only UI.
 */
@RunWith(AndroidJUnit4::class)
class WearProductionRestScreensE2ETest : WearBaseE2ETest() {
    private lateinit var workoutDriver: WearWorkoutDriver

    @Before
    override fun baseSetUp() {
        super.baseSetUp()
        workoutDriver = createWorkoutDriver()
    }

    @Test
    fun betweenSetRest_showsRestTimerAndUpcomingSetInformation() {
        MultipleSetsAndRestsWorkoutStoreFixture.setupWorkoutStore(context)
        launchAppFromHome()
        startWorkout(MultipleSetsAndRestsWorkoutStoreFixture.getWorkoutName())

        reachRestScreen()

        assertRestTimerPageVisibleWithRunningTimer()
        assertUpcomingSet(
            exerciseName = "Bench Press",
            weightText = "100.00",
            repsText = "8",
        )
        assertNoObsoleteNextExerciseWording()

        captureScreenshot("between-set-rest-timer.png")
    }

    @Test
    fun betweenExerciseRest_showsRestTimerAndRestExercisesPage() {
        ExerciseToExerciseRestWorkoutStoreFixture.setupWorkoutStore(context)
        launchAppFromHome()
        startWorkout(ExerciseToExerciseRestWorkoutStoreFixture.getWorkoutName())

        reachRestScreen()

        assertRestTimerPageVisibleWithRunningTimer()
        assertUpcomingSet(
            exerciseName = "Barbell Row",
            weightText = "70.00",
            repsText = "10",
        )
        assertNoObsoleteNextExerciseWording()
        captureScreenshot("between-exercise-rest-timer.png")

        require(workoutDriver.navigateToExercisesPage()) {
            "Exercises page did not appear from the inter-exercise rest screen"
        }

        val formattedRest = FormatTime(BETWEEN_EXERCISE_REST_SECONDS)
        require(
            device.wait(
                Until.hasObject(By.text(context.getString(R.string.page_exercises_rest_title))),
                3_000,
            )
        ) { "Exercises rest page did not show its Rest title" }
        require(
            device.wait(
                Until.hasObject(By.text(context.getString(R.string.components_table_time_only))),
                3_000,
            )
        ) { "Exercises rest page did not show its TIME table label" }

        val restDurationDescription = context.getString(
            R.string.components_rest_duration_row,
            formattedRest,
        )
        require(
            device.wait(Until.hasObject(By.desc(restDurationDescription)), 3_000)
        ) { "Exercises rest page did not expose the rest duration row: $restDurationDescription" }

        val restRowText = context.getString(R.string.page_exercises_rest, formattedRest)
        require(
            device.wait(Until.hasObject(By.text(restRowText)), 3_000)
        ) { "Exercises rest page did not show the rest row: $restRowText" }
        assertNoObsoleteNextExerciseWording()

        captureScreenshot("between-exercise-rest-exercises-page.png")
    }

    private fun reachRestScreen() {
        workoutDriver.completeCurrentSet()
        dismissTutorialIfPresent(TutorialContext.REST_SCREEN, 2_000)

        require(
            device.wait(Until.hasObject(WearRestScreenSelector.byDescription()), 5_000)
        ) { "Production rest screen did not appear after completing the set" }
    }

    /**
     * The timer page renders the visual `wear_rest_label` header, but UiAutomator's accessibility
     * tree for that page does not expose it as a text node. Production exposes the page through
     * `wear_rest_screen_description` plus the timer/next-set texts, so assert those instead.
     *
     * The literal `REST` text is asserted on the ExercisesPage rest row, where it is exposed.
     */
    private fun assertRestTimerPageVisibleWithRunningTimer() {
        val restRoot = device.findObject(WearRestScreenSelector.byDescription())
            ?: error("Rest screen root was not found")
        val timerText = findTimerText(restRoot)
            ?: error("Rest screen did not show a MM:SS timer")
        val timerSeconds = parseTimerSeconds(timerText)
        require(timerSeconds in 1..BETWEEN_EXERCISE_REST_SECONDS) {
            "Rest timer '$timerText' was outside the expected 1..$BETWEEN_EXERCISE_REST_SECONDS window"
        }
    }

    private fun assertUpcomingSet(
        exerciseName: String,
        weightText: String,
        repsText: String,
    ) {
        val upNextLabel = context.getString(R.string.page_exercises_up_next)
        require(device.wait(Until.hasObject(By.text(upNextLabel)), 3_000)) {
            "Rest screen did not show the '$upNextLabel' label"
        }
        require(device.wait(Until.hasObject(By.text(exerciseName)), 3_000)) {
            "Rest screen did not show the upcoming exercise '$exerciseName'"
        }
        require(device.wait(Until.hasObject(By.text(weightText)), 3_000)) {
            "Rest screen did not show the upcoming set weight '$weightText'"
        }
        require(device.wait(Until.hasObject(By.text(repsText)), 3_000)) {
            "Rest screen did not show the upcoming set reps '$repsText'"
        }
    }

    private fun assertNoObsoleteNextExerciseWording() {
        require(!device.hasObject(By.descContains("Rest page next exercise"))) {
            "Obsolete 'Rest page next exercise' semantics are still present"
        }

        val obsoleteTexts = listOf("NEXT EXERCISE", "Next Exercise", "Next exercise")
        obsoleteTexts.forEach { obsoleteText ->
            require(!device.hasObject(By.text(obsoleteText))) {
                "Obsolete next-exercise wording '$obsoleteText' is still visible"
            }
        }
        require(!device.hasObject(By.descContains("Next exercise"))) {
            "Obsolete next-exercise semantics are still present"
        }
    }

    private fun findTimerText(root: UiObject2): String? {
        val queue = ArrayDeque<UiObject2>()
        queue.add(root)

        while (queue.isNotEmpty()) {
            val current = queue.removeFirst()
            val text = runCatching { current.text }.getOrNull()
            if (!text.isNullOrBlank() && text.matches(TIMER_PATTERN)) {
                return text
            }
            val children = try {
                current.children
            } catch (_: StaleObjectException) {
                emptyList()
            }
            children.forEach(queue::addLast)
        }

        return null
    }

    private fun parseTimerSeconds(timerText: String): Int {
        val parts = timerText.split(":")
        require(parts.size == 2) { "Unexpected rest timer format: $timerText" }
        val minutes = parts[0].toIntOrNull()
        val seconds = parts[1].toIntOrNull()
        require(minutes != null && seconds != null) {
            "Rest timer '$timerText' was not numeric"
        }
        return (minutes * 60) + seconds
    }

    private fun captureScreenshot(name: String) {
        val directory = File(context.getExternalFilesDir(null), SCREENSHOT_DIRECTORY)
            .apply { mkdirs() }
        val screenshot = File(directory, name)
        require(device.takeScreenshot(screenshot)) {
            "Failed to capture rest screen screenshot $screenshot"
        }
    }

    private companion object {
        private const val BETWEEN_EXERCISE_REST_SECONDS = 60
        private const val SCREENSHOT_DIRECTORY = "wear-production-rest-screens"
        private val TIMER_PATTERN = Regex("\\d{2}:\\d{2}")
    }
}
