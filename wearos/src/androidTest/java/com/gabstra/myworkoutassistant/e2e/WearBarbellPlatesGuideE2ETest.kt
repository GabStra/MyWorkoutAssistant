package com.gabstra.myworkoutassistant.e2e

import android.graphics.Bitmap
import android.os.SystemClock
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.SemanticsNodeInteractionCollection
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.text.TextLayoutResult
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.e2e.fixtures.BarbellPlatesGuideFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.BarbellPlatesGuideFixtureContent
import com.gabstra.myworkoutassistant.e2e.fixtures.BarbellPlatesGuideScenario
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Direct, deterministic coverage of the production barbell plates guide.
 *
 * The test drives the real [com.gabstra.myworkoutassistant.composables.workout.pages.PlatesPage]
 * with a real [com.gabstra.myworkoutassistant.data.AppViewModel] and a plate-change result
 * produced by the production calculator for 100.00 -> 97.50 kg:
 * 9 kg bar + [20, 10, 5, 5, 5, 0.5] -> [20, 10, 5, 5, 2.5, 1.25, 0.5] per side.
 *
 * The fixture renders the page inside the same `WorkoutPagerPageSafeAreaPadding` +
 * `clipToBounds` wrapper the production pager uses (RestScreen PLATES branch) so the captured
 * chrome stays inside the round display edge.
 */
@RunWith(AndroidJUnit4::class)
class WearBarbellPlatesGuideE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test
    fun barbellPlatesGuide_100To97Point5ShowsBothStepsAndTargetWithScreenshots() {
        val fixture = BarbellPlatesGuideFixture.createChangeScenario(context)
        setFixtureContent(fixture)

        val captures = screenshotDirectory()
        val targetText = context.getString(R.string.page_plates_target, fixture.formattedTargetWeight)
            .replace(" kg", "\u202fkg")
        val firstStepText = context.getString(R.string.page_plates_step, 1, fixture.expectedStepCount)
        val secondStepText = context.getString(R.string.page_plates_step, 2, fixture.expectedStepCount)
        val previousDescription = context.getString(R.string.page_nav_cd_previous)
        val nextDescription = context.getString(R.string.page_nav_cd_next)

        waitForDisplayedText(targetText)
        waitForDisplayedText(firstStepText)
        assertDisplayedText(targetText)

        composeRule.onNodeWithContentDescription(previousDescription)
            .assertIsDisplayed()
            .assertIsNotEnabled()
        composeRule.onNodeWithContentDescription(nextDescription)
            .assertIsDisplayed()
            .assertIsEnabled()
        capture(captures, "step-1-remove-0.5-and-5.png")

        composeRule.onNodeWithContentDescription(nextDescription).performClick()

        waitForDisplayedText(secondStepText)
        assertDisplayedText(targetText)
        composeRule.onNodeWithContentDescription(previousDescription)
            .assertIsDisplayed()
            .assertIsEnabled()
        composeRule.onNodeWithContentDescription(nextDescription)
            .assertIsDisplayed()
            .assertIsNotEnabled()
        capture(captures, "step-2-add-2.5-1.25-0.5.png")
    }

    @Test
    fun barbellPlatesGuide_alreadyLoadedStateShowsLoadedFooterWithoutStepNavigation() {
        val fixture = BarbellPlatesGuideFixture.createAlreadyLoadedScenario(context)
        setFixtureContent(fixture)

        val captures = screenshotDirectory()
        val targetText = context.getString(R.string.page_plates_target, fixture.formattedTargetWeight)
            .replace(" kg", "\u202fkg")
        waitForDisplayedText(targetText)
        waitForDisplayedText(context.getString(R.string.page_plates_already_loaded))
        assertDisplayedText(targetText)

        val stepNodes = composeRule
            .onAllNodesWithText(context.getString(R.string.page_plates_step, 1, 1))
            .fetchSemanticsNodes()
        assertTrue("Already-loaded barbell must not show step navigation", stepNodes.isEmpty())
        val previousNodes = composeRule
            .onAllNodesWithContentDescription(context.getString(R.string.page_nav_cd_previous))
            .fetchSemanticsNodes()
        val nextNodes = composeRule
            .onAllNodesWithContentDescription(context.getString(R.string.page_nav_cd_next))
            .fetchSemanticsNodes()
        assertTrue("Already-loaded barbell must not show previous-step navigation", previousNodes.isEmpty())
        assertTrue("Already-loaded barbell must not show next-step navigation", nextNodes.isEmpty())

        capture(captures, "already-loaded-100.png")
    }

    @Test
    fun barbellPlatesGuide_loadedConfigurationPickerScrollsAndSelectsRealConfigurations() {
        val fixture = BarbellPlatesGuideFixture.createLoadedPlatePickerScenario(context)
        setFixtureContent(fixture)

        val captures = screenshotDirectory()
        val targetText = context.getString(R.string.page_plates_target, fixture.formattedTargetWeight)
            .replace(" kg", "\u202fkg")
        val changeLoadedPlatesDescription =
            context.getString(R.string.page_plates_cd_change_loaded_plates)
        val pickerTitle = context.getString(R.string.components_what_is_loaded)
        val currentSuffix = context.getString(R.string.components_current_label)
        val cancelText = context.getString(R.string.components_action_cancel)
        val currentOptionLabel = requireNotNull(fixture.loadedPickerCurrentOptionLabel)
        val denseOptionLabel = requireNotNull(fixture.loadedPickerDenseOptionLabel)
        val optionLabels = fixture.loadedPickerOptionLabels

        assertTrue(
            "The real loaded-plate picker needs several plausible configurations",
            optionLabels.size > 1,
        )
        assertTrue(
            "The dense configuration must use a long plate stack",
            fixture.loadedPickerDensePlates.size >= 8,
        )

        waitForDisplayedText(targetText)
        composeRule.onNodeWithContentDescription(changeLoadedPlatesDescription)
            .assertIsDisplayed()
            .assertIsEnabled()
        capture(captures, "picker-entry-page.png")

        composeRule.onNodeWithContentDescription(changeLoadedPlatesDescription).performClick()
        waitForDisplayedText(pickerTitle)
        waitForProductionUiToSettle()
        capture(captures, "picker-open-top.png")
        scrollPickerTo(hasText(currentOptionLabel))
        composeRule.onNodeWithText(currentOptionLabel)
            .assertIsDisplayed()
            .assertIsNotEnabled()
        assertDisplayedText(currentSuffix)

        for (label in optionLabels) {
            scrollPickerTo(hasText(label))
            val option = composeRule.onNodeWithText(label)
                .assertIsDisplayed()
            if (label == currentOptionLabel) {
                option.assertIsNotEnabled()
            } else {
                option.assertIsEnabled()
            }
            if (label == denseOptionLabel) {
                assertDenseLabelWrapsWithoutDanglingSeparator(denseOptionLabel)
                capture(captures, "picker-dense-configuration.png")
            }
        }

        scrollPickerTo(hasText(denseOptionLabel))
        composeRule.onNodeWithText(denseOptionLabel).performClick()
        composeRule.waitUntil(5_000) { !isDisplayedText(pickerTitle) }
        composeRule.waitUntil(5_000) {
            (fixture.viewModel.workoutState.value as? WorkoutState.Set)
                ?.loadedPlateConfigurationOverride
                ?.sortedDescending() == fixture.loadedPickerDensePlates.sortedDescending()
        }
        val selectedOverride = (fixture.viewModel.workoutState.value as? WorkoutState.Set)
            ?.loadedPlateConfigurationOverride
        assertEquals(
            "Selecting the dense option must apply that production route",
            fixture.loadedPickerDensePlates.sortedDescending(),
            selectedOverride?.sortedDescending(),
        )
        waitForDisplayedText(targetText)
        composeRule.waitForIdle()
        waitForProductionUiToSettle()
        capture(captures, "picker-after-dense-selection.png")

        composeRule.onNodeWithContentDescription(changeLoadedPlatesDescription)
            .assertIsDisplayed()
            .performClick()
        waitForDisplayedText(pickerTitle)
        waitForProductionUiToSettle()
        scrollPickerTo(hasText(cancelText))
        composeRule.onNodeWithText(cancelText)
            .assertIsDisplayed()
            .assertIsEnabled()
        capture(captures, "picker-bottom-cancel.png")
        composeRule.onNodeWithText(cancelText).performClick()
        composeRule.waitUntil(5_000) { !isDisplayedText(pickerTitle) }
    }

    /**
     * Checks the visible label for clipping and dangling separators, including when it wraps.
     */
    private fun assertDenseLabelWrapsWithoutDanglingSeparator(label: String) {
        val labelNode = composeRule.onNodeWithText(label, useUnmergedTree = true)
        val layouts = mutableListOf<TextLayoutResult>()
        labelNode.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        assertTrue("The dense plate label must expose its measured layout", layouts.isNotEmpty())
        val layout = layouts.single()
        assertFalse("The complete dense plate label must not be clipped: $label", layout.hasVisualOverflow)
        val text = layout.layoutInput.text.text
        for (lineIndex in 0 until layout.lineCount) {
            val line = text.substring(
                layout.getLineStart(lineIndex),
                layout.getLineEnd(lineIndex, visibleEnd = true),
            ).trimEnd()
            assertFalse(
                "Line ${lineIndex + 1} must not end with a dangling separator: '$line'",
                line.endsWith('\u00B7'),
            )
        }
    }

    private fun setFixtureContent(fixture: BarbellPlatesGuideScenario) {
        composeRule.setContent {
            BarbellPlatesGuideFixtureContent(fixture = fixture)
        }
        composeRule.waitForIdle()
    }

    private fun scrollPickerTo(textMatcher: SemanticsMatcher) {
        composeRule.onAllNodes(hasScrollAction()).onLast().performScrollToNode(textMatcher)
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
    ) {
        composeRule.waitUntil(timeoutMs) {
            displayedNodeOrNull(
                composeRule.onAllNodesWithText(text, useUnmergedTree = true)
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

    private fun isDisplayedText(text: String): Boolean =
        displayedNodeOrNull(
            composeRule.onAllNodesWithText(text, useUnmergedTree = true)
        ) != null

    /**
     * Compose dialog windows run their platform enter/exit transition outside the Compose test
     * clock, so [composeRule.waitForIdle] can return while the picker is still fading/scaling in
     * over the page underneath. Poll real device frames until consecutive captures are identical
     * so screenshots record the settled production UI instead of an intermediate transition frame.
     */
    private fun waitForProductionUiToSettle(
        timeoutMs: Long = 10_000,
        stableFrameCount: Int = 2,
    ) {
        val device = UiDevice.getInstance(instrumentation)
        device.waitForIdle()
        val deadline = SystemClock.uptimeMillis() + timeoutMs
        var previousFrame: Bitmap? = null
        var consecutiveStableFrames = 0
        try {
            while (SystemClock.uptimeMillis() < deadline) {
                val frame = requireNotNull(device.takeScreenshot()) {
                    "Failed to capture a device frame while waiting for the production UI to settle"
                }
                if (previousFrame?.sameAs(frame) == true) {
                    consecutiveStableFrames++
                    if (consecutiveStableFrames >= stableFrameCount) {
                        frame.recycle()
                        return
                    }
                } else {
                    consecutiveStableFrames = 0
                }
                previousFrame?.recycle()
                previousFrame = frame
                SystemClock.sleep(16)
            }
        } finally {
            previousFrame?.recycle()
        }
        throw AssertionError("Production UI did not settle within ${timeoutMs}ms")
    }

    private fun capture(directory: File, name: String) {
        assertTrue(
            "Failed to capture $name",
            UiDevice.getInstance(instrumentation).takeScreenshot(File(directory, name))
        )
    }

    private fun screenshotDirectory(): File =
        File(context.getExternalFilesDir(null), "wear-barbell-plates-guide").apply { mkdirs() }
}
