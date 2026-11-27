package com.gabstra.myworkoutassistant.e2e

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.SemanticsNodeInteractionCollection
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationLoadScreenFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationLoadScreenFixtureContent
import com.gabstra.myworkoutassistant.e2e.fixtures.CalibrationLoadScreenScenario
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Direct, deterministic coverage of the production barbell calibration pages.
 *
 * The test injects [CalibrationLoadScreenFixture] state instead of restoring a phone backup or
 * walking selection -> detail -> preparing -> calibration. It then checks the full formatted
 * load value through Compose semantics and captures the load page plus every horizontal
 * calibration page for visual review.
 */
@RunWith(AndroidJUnit4::class)
class WearCalibrationLoadPageE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test
    fun calibrationLoad_displaysCompleteFormattedLoadValueAtNormalAndLargeFontScales() {
        val fixture = CalibrationLoadScreenFixture.create(context)
        val fontScale = mutableFloatStateOf(1f)
        setFixtureContent(fixture, fontScale)

        val captures = screenshotDirectory()
        for (scale in listOf(1f, 1.3f)) {
            composeRule.runOnIdle { fontScale.floatValue = scale }
            composeRule.waitForIdle()
            waitForDisplayedText(fixture.formattedLoad)

            assertCompleteLoadValue(fixture.formattedLoad, scale)
            assertTrue(
                "Failed to capture calibration load at font scale $scale",
                UiDevice.getInstance(instrumentation).takeScreenshot(
                    File(captures, "calibration-load-value-${scale}x.png")
                )
            )
        }
    }

    @Test
    fun calibrationHorizontalPages_reachLoadInfoExercisesAndControlsWithScreenshots() {
        val fixture = CalibrationLoadScreenFixture.create(context)
        val fontScale = mutableFloatStateOf(1.3f)
        setFixtureContent(fixture, fontScale)

        val captures = screenshotDirectory()
        waitForDisplayedText(fixture.formattedLoad)
        assertCompleteLoadValue(fixture.formattedLoad, fontScale.floatValue)
        capture(captures, "calibration-page-2-load.png")

        swipeLeftToNextPage()
        waitForDisplayedContentDescription(
            context.getString(R.string.page_exercises_cd_sets_viewer)
        )
        capture(captures, "calibration-page-3-exercises.png")

        swipeRightToPreviousPage()
        waitForDisplayedText(fixture.formattedLoad)
        assertCompleteLoadValue(fixture.formattedLoad, fontScale.floatValue)

        swipeRightToPreviousPage()
        // TitledLinesPage renders section titles in uppercase, so match the page title
        // case-insensitively instead of asserting the raw string resource casing.
        waitForDisplayedText(context.getString(R.string.wear_info_exercise), ignoreCase = true)
        assertDisplayedText(CalibrationLoadScreenFixture.EXERCISE_NAME)
        capture(captures, "calibration-page-1-info.png")

        swipeRightToPreviousPage()
        waitForDisplayedContentDescription(context.getString(R.string.page_controls_cd))
        capture(captures, "calibration-page-0-controls.png")
    }

    @Test
    fun calibrationExercisesPage_selectedLoadRowIsFullyVisibleOnInitialArrival() {
        val fixture = CalibrationLoadScreenFixture.create(context)
        val fontScale = mutableFloatStateOf(1.3f)
        setFixtureContent(fixture, fontScale)

        waitForDisplayedText(fixture.formattedLoad)
        swipeLeftToNextPage()
        waitForDisplayedContentDescription(
            context.getString(R.string.page_exercises_cd_sets_viewer)
        )

        val selectLoadLabel = context.getString(R.string.components_row_select_load)
        val weightHeader = context.getString(R.string.set_label_weight_kg)
        val footerLabel = context.getString(R.string.page_exercises_step_indicator, 1, 1)
        waitForDisplayedText(selectLoadLabel)
        waitForDisplayedText(weightHeader)
        waitForDisplayedText(footerLabel)
        composeRule.waitForIdle()

        val selectedRow = displayedNodeOrNull(
            composeRule.onAllNodesWithText(selectLoadLabel, useUnmergedTree = true)
        )
        val header = displayedNodeOrNull(
            composeRule.onAllNodesWithText(weightHeader, useUnmergedTree = true)
        )
        val footer = displayedNodeOrNull(
            composeRule.onAllNodesWithText(footerLabel, useUnmergedTree = true)
        )
        assertNotNull("Selected load row '$selectLoadLabel' is not displayed", selectedRow)
        assertNotNull("Column header '$weightHeader' is not displayed", header)
        assertNotNull("Step footer '$footerLabel' is not displayed", footer)

        val selectedRowBounds = selectedRow!!.fetchSemanticsNode().boundsInRoot
        val headerBounds = header!!.fetchSemanticsNode().boundsInRoot
        val footerBounds = footer!!.fetchSemanticsNode().boundsInRoot
        assertTrue(
            "Selected load row is clipped by the fixed column header: " +
                "row=$selectedRowBounds header=$headerBounds",
            selectedRowBounds.top >= headerBounds.bottom - 1f
        )
        assertTrue(
            "Selected load row is clipped by the footer: " +
                "row=$selectedRowBounds footer=$footerBounds",
            selectedRowBounds.bottom <= footerBounds.top + 1f
        )
    }

    private fun setFixtureContent(
        fixture: CalibrationLoadScreenScenario,
        fontScale: androidx.compose.runtime.MutableFloatState,
    ) {
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(
                LocalDensity provides Density(density.density, fontScale.floatValue)
            ) {
                CalibrationLoadScreenFixtureContent(fixture = fixture)
            }
        }
        composeRule.waitForIdle()
    }

    private fun assertCompleteLoadValue(expectedText: String, fontScale: Float) {
        val node = displayedNodeOrNull(
            composeRule.onAllNodesWithText(expectedText, useUnmergedTree = true)
        )
        assertNotNull(
            "Full load value '$expectedText' is not displayed at font scale $fontScale",
            node
        )
        val layouts = mutableListOf<TextLayoutResult>()
        node!!.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.singleOrNull()
        assertNotNull(
            "Load value '$expectedText' did not expose a text layout at font scale $fontScale",
            layout
        )
        assertEquals(
            "Load value text must be complete at font scale $fontScale",
            expectedText,
            layout!!.layoutInput.text.text
        )
        assertEquals(
            "Load value '$expectedText' must stay on one line at font scale $fontScale",
            1,
            layout.lineCount
        )
        assertFalse(
            "Load value '$expectedText' has visual overflow at font scale $fontScale",
            layout.hasVisualOverflow
        )
        assertFalse(
            "Load value '$expectedText' is ellipsized at font scale $fontScale",
            layout.isLineEllipsized(0)
        )

        val bounds = node.fetchSemanticsNode().boundsInRoot
        val rootBounds = composeRule.onRoot().fetchSemanticsNode().boundsInRoot
        assertTrue(
            "Load value '$expectedText' extends left of the screen: $bounds vs $rootBounds",
            bounds.left >= rootBounds.left - 1f
        )
        assertTrue(
            "Load value '$expectedText' extends right of the screen: $bounds vs $rootBounds",
            bounds.right <= rootBounds.right + 1f
        )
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
        assertTrue(
            "Failed to capture $name",
            UiDevice.getInstance(instrumentation).takeScreenshot(File(directory, name))
        )
    }

    private fun screenshotDirectory(): File =
        File(context.getExternalFilesDir(null), "wear-calibration-load").apply { mkdirs() }
}
