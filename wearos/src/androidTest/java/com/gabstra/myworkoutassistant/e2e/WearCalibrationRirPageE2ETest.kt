package com.gabstra.myworkoutassistant.e2e

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.SemanticsNodeInteractionCollection
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.unit.Density
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationRirScreenFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationRirScreenFixtureContent
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationRirScreenScenario
import java.io.File
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Direct, deterministic coverage of the production barbell calibration-RIR pages.
 *
 * The test injects [CalibrationRirScreenFixture] state instead of restoring a phone backup or
 * walking selection -> detail -> preparing -> calibration. It checks the primary RIR content and
 * captures the RIR page plus every horizontal calibration page for visual review.
 */
@RunWith(AndroidJUnit4::class)
class WearCalibrationRirPageE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test
    fun calibrationRir_primaryPageShowsExerciseValueAndFormBreaksInstruction() {
        val fixture = CalibrationRirScreenFixture.create(context)
        setFixtureContent(fixture)

        val captures = screenshotDirectory()
        assertPrimaryRirPage()
        capture(captures, "calibration-rir-page-2-rir.png")
    }

    @Test
    fun calibrationRirHorizontalPages_reachExercisesInfoAndControlsWithScreenshots() {
        val fixture = CalibrationRirScreenFixture.create(context)
        setFixtureContent(fixture)

        val captures = screenshotDirectory()
        assertPrimaryRirPage()
        capture(captures, "calibration-rir-page-2-rir.png")

        swipeLeftToNextPage()
        waitForDisplayedContentDescription(
            context.getString(R.string.page_exercises_cd_sets_viewer)
        )
        capture(captures, "calibration-rir-page-3-exercises.png")

        swipeRightToPreviousPage()
        assertPrimaryRirPage()

        swipeRightToPreviousPage()
        // TitledLinesPage renders section titles in uppercase, so match the page title
        // case-insensitively instead of asserting the raw string resource casing.
        waitForDisplayedText(context.getString(R.string.wear_info_exercise), ignoreCase = true)
        assertDisplayedText(CalibrationRirScreenFixture.EXERCISE_NAME)
        capture(captures, "calibration-rir-page-1-info.png")

        swipeRightToPreviousPage()
        waitForDisplayedContentDescription(context.getString(R.string.page_controls_cd))
        capture(captures, "calibration-rir-page-0-controls.png")
    }

    private fun assertPrimaryRirPage() {
        waitForDisplayedText(CalibrationRirScreenFixture.EXERCISE_NAME)
        waitForDisplayedText(context.getString(R.string.page_calibration_label_rir))
        waitForDisplayedText(context.getString(R.string.page_calibration_form_breaks))
        waitForDisplayedContentDescription(
            context.getString(R.string.page_calibration_cd_rir_value)
        )
        assertDisplayedText(CalibrationRirScreenFixture.EXPECTED_RIR_TEXT)
    }

    private fun setFixtureContent(fixture: CalibrationRirScreenScenario) {
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(
                LocalDensity provides Density(density.density, fontScale = 1f)
            ) {
                CalibrationRirScreenFixtureContent(fixture = fixture)
            }
        }
        composeRule.waitForIdle()
    }

    private fun assertDisplayedText(text: String) {
        assertNotNull(
            "Expected text '$text' to be displayed",
            displayedNodeOrNull(composeRule.onAllNodesWithText(text, useUnmergedTree = true))
        )
    }

    private fun waitForDisplayedText(
        text: String,
        timeoutMs: Long = 5_000,
        ignoreCase: Boolean = false,
    ) {
        composeRule.waitUntil(timeoutMs) {
            displayedNodeOrNull(
                composeRule.onAllNodesWithText(text, ignoreCase = ignoreCase, useUnmergedTree = true)
            ) != null
        }
    }

    private fun waitForDisplayedContentDescription(contentDescription: String, timeoutMs: Long = 5_000) {
        composeRule.waitUntil(timeoutMs) {
            displayedNodeOrNull(
                composeRule.onAllNodesWithContentDescription(
                    contentDescription,
                    useUnmergedTree = true
                )
            ) != null
        }
    }

    private fun displayedNodeOrNull(
        nodes: SemanticsNodeInteractionCollection,
    ): SemanticsNodeInteraction? {
        val count = nodes.fetchSemanticsNodes().size
        for (index in 0 until count) {
            val node = nodes[index]
            if (runCatching { node.isDisplayed() }.getOrDefault(false)) {
                return node
            }
        }
        return null
    }

    private fun swipeLeftToNextPage() {
        composeRule.onRoot().performTouchInput { swipeLeft() }
        settlePager()
    }

    private fun swipeRightToPreviousPage() {
        composeRule.onRoot().performTouchInput { swipeRight() }
        settlePager()
    }

    private fun settlePager() {
        composeRule.waitForIdle()
        Thread.sleep(400)
        composeRule.waitForIdle()
    }

    private fun capture(directory: File, name: String) {
        composeRule.waitForIdle()
        assertTrue(
            "Failed to capture $name",
            UiDevice.getInstance(instrumentation).takeScreenshot(File(directory, name))
        )
    }

    private fun screenshotDirectory(): File =
        File(context.getExternalFilesDir(null), "wear-calibration-rir").apply { mkdirs() }
}
