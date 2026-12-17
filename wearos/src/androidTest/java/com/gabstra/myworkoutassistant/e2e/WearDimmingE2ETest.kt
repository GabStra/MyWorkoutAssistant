package com.gabstra.myworkoutassistant.e2e

import android.provider.Settings
import android.view.WindowManager
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.test.click
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.performTouchInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import com.gabstra.myworkoutassistant.composables.decorativeAnimationsEnabled
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.DimmingPreferences
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationLoadScreenFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.WearDimmingCalibrationHost
import com.gabstra.myworkoutassistant.e2e.fixtures.WearDimmingRegularSetHost
import com.gabstra.myworkoutassistant.screens.ExercisePreviewScenario
import com.gabstra.myworkoutassistant.screens.ExercisePreviewSetType
import com.gabstra.myworkoutassistant.screens.buildExercisePreviewFixture
import java.util.UUID
import kotlin.math.abs
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Production-component proof that the real [com.gabstra.myworkoutassistant.composables.KeepOn]
 * composable writes the dimmed/awake brightness values to the real Wear activity window after
 * the configured inactivity delay, for both a regular set screen and a calibration load
 * screen.
 *
 * Safety: this class intentionally does NOT extend [WearBaseE2ETest]. That base class clears
 * workout/recovery preferences, deletes unfinished workout histories from the active profile
 * database, and seeds the active profile by overwriting its `WorkoutStore` via
 * `WorkoutStoreRepository.forActiveProfile(...).saveWorkoutStore(...)`. On emulator-5680 the
 * active profile already lost data, so none of those operations may run here.
 *
 * Instead the tests render the existing production-screen preview hosts inside the production
 * `KeepOn`. The dimming gate is the real shared `WorkoutViewModel.enableDimming` value
 * (exercise `keepScreenOn` + state-derived dimming state), not a fixture flag. No
 * `AppViewModel.initApplicationContext`, repository, database, profile switch, pairing, or
 * data-layer call is made. Brightness is read from `Window.attributes.screenBrightness`, which
 * is the exact value production writes; screenshots are not used as proof.
 *
 * Remaining coverage gap: this does not execute `MainActivity`'s route-to-KeepOn wiring
 * (`currentRoute == Screen.Workout.route`). Claim only the production KeepOn + shared gate +
 * production set/calibration screens.
 */
@RunWith(AndroidJUnit4::class)
class WearDimmingE2ETest {

    @get:Rule
    val composeRule = createComposeRule()

    private val targetContext
        get() = InstrumentationRegistry.getInstrumentation().targetContext

    @Volatile private var animationsEnabled: Boolean? = null

    @Composable
    private fun ObserveDisplay() {
        val enabled = decorativeAnimationsEnabled
        SideEffect { animationsEnabled = enabled }
    }

    @Test
    fun regularSet_dimsAfterProductionInactivity_andWakesOnTouch() {
        val fixture = buildExercisePreviewFixture(
            ExercisePreviewScenario(
                name = "Dimming Regular Set",
                setType = ExercisePreviewSetType.WEIGHT,
            )
        )
        assertGateFollowsExerciseKeepScreenOn(fixture.viewModel, fixture.state.exerciseId)

        composeRule.setContent {
            WearDimmingRegularSetHost(fixture) { ObserveDisplay() }
        }
        composeRule.waitForIdle()

        waitForText(anchorText = "Preview Exercise", timeoutMs = 8_000)
        val awakeRate = currentWindowAttribute { preferredRefreshRate }
        assertDimsAfterInactivityThenWakesOnTouch(anchorText = "Preview Exercise")

        advanceToDimmedState()
        composeRule.runOnIdle { fixture.viewModel.lightScreenUp() }
        composeRule.waitForIdle()
        assertTrue("Programmatic wake should restore animations", animationsEnabled == true)
        assertTrue("Programmatic wake should restore the window rate",
            currentWindowAttribute { preferredRefreshRate } == awakeRate)
    }

    @Test
    fun calibrationLoad_dimsAfterProductionInactivity_andWakesOnTouch() {
        val fixture = CalibrationLoadScreenFixture.create(targetContext)
        assertGateFollowsExerciseKeepScreenOn(fixture.viewModel, fixture.exercise.id)

        composeRule.setContent {
            WearDimmingCalibrationHost(fixture) { ObserveDisplay() }
        }
        composeRule.waitForIdle()

        waitForText(anchorText = "Set load for", timeoutMs = 10_000)
        assertDimsAfterInactivityThenWakesOnTouch(
            anchorText = CalibrationLoadScreenFixture.EXERCISE_NAME
        )
    }

    /**
     * Proves the gate is the real shared gate: with the owning exercise's `keepScreenOn` true
     * dimming must be disabled, and restoring the production default (false) must enable it.
     * This is an in-memory state change only.
     */
    private fun assertGateFollowsExerciseKeepScreenOn(
        viewModel: AppViewModel,
        exerciseId: UUID,
    ) {
        setExerciseKeepScreenOn(viewModel, exerciseId, keepScreenOn = false)
        viewModel.reEvaluateDimmingForCurrentState()
        assertTrue(
            "Exercise keepScreenOn=false must enable dimming for exercise $exerciseId",
            viewModel.enableDimming.value,
        )

        setExerciseKeepScreenOn(viewModel, exerciseId, keepScreenOn = true)
        viewModel.reEvaluateDimmingForCurrentState()
        assertFalse(
            "Exercise keepScreenOn=true must disable dimming for exercise $exerciseId",
            viewModel.enableDimming.value,
        )

        setExerciseKeepScreenOn(viewModel, exerciseId, keepScreenOn = false)
        viewModel.reEvaluateDimmingForCurrentState()
        assertTrue(
            "Exercise keepScreenOn=false must re-enable dimming for exercise $exerciseId",
            viewModel.enableDimming.value,
        )
    }

    private fun setExerciseKeepScreenOn(
        viewModel: AppViewModel,
        exerciseId: UUID,
        keepScreenOn: Boolean,
    ) {
        viewModel.exercisesById = viewModel.exercisesById.mapValues { (id, exercise) ->
            if (id == exerciseId) exercise.copy(keepScreenOn = keepScreenOn) else exercise
        }
    }

    private fun assertDimsAfterInactivityThenWakesOnTouch(anchorText: String) {
        val awakeBrightness = systemBrightnessOverride()
        val awakeRate = currentWindowAttribute { preferredRefreshRate }

        waitForBrightness(
            timeoutMs = 5_000,
            description = "Window brightness was not the awake value before inactivity",
        ) { isAwake(it, awakeBrightness) }

        assertTrue("Animations should start enabled", animationsEnabled == true)
        val target = DimmingPreferences.brightnessPercent.get(targetContext) / 100f
        val expected = if (awakeBrightness < 0f) target else minOf(target, awakeBrightness)
        advanceToDimmedState()
        waitForBrightness(
            timeoutMs = 5_000,
            description = "Window never dimmed after the production inactivity delay",
        ) { abs(it - expected) <= 0.01f }
        assertTrue("Dimming should stop decorative animations", animationsEnabled == false)

        // A real injected pointer event must be observed by KeepOn's production pointer handler,
        // which restores awake window brightness immediately. The title node is inert.
        clickInertText(anchorText)
        composeRule.waitForIdle()
        assertTrue("Touch should restore the window rate",
            currentWindowAttribute { preferredRefreshRate } == awakeRate)
        assertTrue("Touch should restore animations", animationsEnabled == true)

        waitForBrightness(
            timeoutMs = 5_000,
            description = "Window brightness did not wake on touch after dimming",
        ) { isAwake(it, awakeBrightness) }
    }

    private fun advanceToDimmedState() {
        // KeepOn schedules inactivity on the composition clock, not the test thread.
        composeRule.mainClock.advanceTimeBy(DimmingPreferences.delaySeconds.get(targetContext) * 1_000L)
        composeRule.waitForIdle()
        assertTrue("Dimming should request 15 fps", currentWindowAttribute { preferredRefreshRate } == 15f)
    }

    private fun waitForText(anchorText: String, timeoutMs: Long) {
        composeRule.waitUntil(timeoutMs) {
            composeRule.onAllNodesWithText(
                anchorText,
                substring = true,
                useUnmergedTree = true,
            ).fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun clickInertText(anchorText: String) {
        val nodes = composeRule.onAllNodesWithText(
            anchorText,
            substring = true,
            useUnmergedTree = true,
        )
        val displayedIndex = nodes.fetchSemanticsNodes().indices.firstOrNull { index ->
            runCatching { nodes[index].isDisplayed() }.getOrDefault(false)
        } ?: error("Could not find displayed inert '$anchorText' label to tap for wake-up")
        nodes[displayedIndex].performTouchInput { click() }
    }

    private fun waitForBrightness(
        timeoutMs: Long,
        description: String,
        predicate: (Float) -> Boolean,
    ): Float {
        val deadline = System.currentTimeMillis() + timeoutMs
        var last = Float.NaN
        while (System.currentTimeMillis() < deadline) {
            last = currentWindowBrightness()
            if (predicate(last)) return last
            Thread.sleep(500)
        }
        last = currentWindowBrightness()
        require(predicate(last)) { "$description. lastWindowBrightness=$last" }
        return last
    }

    private fun isAwake(brightness: Float, expected: Float): Boolean = when (expected) {
        WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE -> brightness == expected
        else -> abs(brightness - expected) <= 0.02f
    }

    private fun currentWindowBrightness() = currentWindowAttribute { screenBrightness }

    private fun currentWindowAttribute(read: WindowManager.LayoutParams.() -> Float): Float {
        var value = Float.NaN
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val activity = ActivityLifecycleMonitorRegistry.getInstance()
                .getActivitiesInStage(Stage.RESUMED)
                .firstOrNull { !it.isFinishing && !it.isDestroyed }
            value = activity?.window?.attributes?.read() ?: Float.NaN
        }
        return value
    }

    private fun systemBrightnessOverride(): Float = try {
        Settings.System.getInt(
            targetContext.contentResolver,
            Settings.System.SCREEN_BRIGHTNESS,
        ).coerceIn(0, 255) / 255f
    } catch (_: Settings.SettingNotFoundException) {
        WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
    } catch (_: SecurityException) {
        WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
    }
}






