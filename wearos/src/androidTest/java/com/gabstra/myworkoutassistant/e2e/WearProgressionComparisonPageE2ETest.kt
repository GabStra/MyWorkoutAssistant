package com.gabstra.myworkoutassistant.e2e

import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.SemanticsNodeInteractionCollection
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.e2e.fixtures.ProgressionComparisonPageFixture
import com.gabstra.myworkoutassistant.e2e.fixtures.ProgressionComparisonPageFixtureContent
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Direct, deterministic coverage of the production previous-set / current-set comparison page.
 *
 * The fixture uses the real `ProgressionComparisonPage`, a real `AppViewModel` backed by
 * previous-session `SetHistory`, and the production state machine and weight formatter.
 * The test asserts the executed prior row and current row show distinct, fully readable
 * values and captures the rendered page for visual review.
 */
@RunWith(AndroidJUnit4::class)
class WearProgressionComparisonPageE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test
    fun progressionComparison_priorAndCurrentRowsShowReadableDistinctValues() {
        val fixture = ProgressionComparisonPageFixture.create(context)
        composeRule.setContent {
            ProgressionComparisonPageFixtureContent(scenario = fixture)
        }

        assertEquals("82.50\u202fkg", fixture.priorWeightText)
        assertEquals("85\u202fkg", fixture.currentWeightText)
        assertEquals("8", fixture.priorRepsText)
        assertEquals("9", fixture.currentRepsText)

        val previousLabel = context.getString(R.string.components_comparison_previous)
        val currentLabel = context.getString(R.string.components_comparison_current)
        waitForDisplayedText(context.getString(R.string.components_session_comparison))
        waitForDisplayedText(previousLabel)
        waitForDisplayedText(fixture.priorWeightText)
        waitForDisplayedText(currentLabel)
        waitForDisplayedText(fixture.currentWeightText)

        val pageBounds = composeRule
            .onNodeWithTag(ProgressionComparisonPageFixture.PAGE_TEST_TAG, useUnmergedTree = true)
            .fetchSemanticsNode()
            .boundsInRoot
        val previousLabelBounds = assertReadableText(previousLabel, pageBounds)
        val priorWeightBounds = assertReadableText(fixture.priorWeightText, pageBounds)
        val priorRepsBounds = assertReadableText(fixture.priorRepsText, pageBounds)
        val currentLabelBounds = assertReadableText(currentLabel, pageBounds)
        val currentWeightBounds = assertReadableText(fixture.currentWeightText, pageBounds)
        val currentRepsBounds = assertReadableText(fixture.currentRepsText, pageBounds)

        assertTrue(
            "Previous label must sit above the prior row",
            previousLabelBounds.bottom <= priorWeightBounds.top + 1f
        )
        assertTrue(
            "Prior row must sit above the current row label",
            priorWeightBounds.bottom <= currentLabelBounds.top + 1f
        )
        assertTrue(
            "Current label must sit above the current row",
            currentLabelBounds.bottom <= currentWeightBounds.top + 1f
        )
        assertTrue(
            "Prior and current values must be vertically distinct rows: " +
                "prior=$priorWeightBounds current=$currentWeightBounds",
            priorWeightBounds.bottom <= currentWeightBounds.top + 1f
        )
        assertTrue(
            "Prior weight and reps must share the prior row",
            kotlin.math.abs(priorWeightBounds.center.y - priorRepsBounds.center.y) <= 2f
        )
        assertTrue(
            "Current weight and reps must share the current row",
            kotlin.math.abs(currentWeightBounds.center.y - currentRepsBounds.center.y) <= 2f
        )
        assertTrue(
            "Rendered prior and current weights must differ",
            fixture.priorWeightText != fixture.currentWeightText
        )
        assertTrue(
            "Rendered prior and current reps must differ",
            fixture.priorRepsText != fixture.currentRepsText
        )

        captureComparison("prior-and-current-rows.png")
    }

    @Test
    fun unfinishedWeightSet_showsUnavailableStatusBelowBothValues() {
        val fixture = ProgressionComparisonPageFixture.create(context)
        val unfinished = fixture.copy(state = fixture.state.copy(hasBeenExecuted = false))
        composeRule.setContent { ProgressionComparisonPageFixtureContent(scenario = unfinished) }

        val status = context.getString(R.string.page_plates_not_available)
        waitForDisplayedText(status)
        val page = composeRule.onNodeWithTag(ProgressionComparisonPageFixture.PAGE_TEST_TAG, useUnmergedTree = true)
            .fetchSemanticsNode().boundsInRoot
        val bounds = assertReadableText(status, page)
        assertTrue(assertReadableText(fixture.priorWeightText, page).bottom <= bounds.top)
        assertTrue(assertReadableText(fixture.currentWeightText, page).bottom <= bounds.top)
        captureComparison("unavailable.png")
    }

    @Test
    fun activeCountdown_comparesTargetToPreviousResult() {
        val fixture = ProgressionComparisonPageFixture.create(context, timed = true)
        composeRule.setContent { ProgressionComparisonPageFixtureContent(scenario = fixture) }
        val status = context.getString(R.string.components_no_change)
        waitForDisplayedText(status)
        val page = composeRule.onNodeWithTag(ProgressionComparisonPageFixture.PAGE_TEST_TAG, useUnmergedTree = true)
            .fetchSemanticsNode().boundsInRoot
        assertReadableText(status, page)
        assertEquals(2, composeRule.onAllNodesWithText("01:00", useUnmergedTree = true).fetchSemanticsNodes().size)
        captureComparison("countdown.png")
    }

    private fun captureComparison(name: String) {
        val captures = File(context.getExternalFilesDir(null), "wear-progression-comparison")
            .apply { mkdirs() }
        assertTrue(UiDevice.getInstance(instrumentation).takeScreenshot(File(captures, name)))
    }

    private fun waitForDisplayedText(text: String, timeoutMs: Long = 10_000) {
        composeRule.waitUntil(timeoutMs) {
            displayedNodeOrNull(
                composeRule.onAllNodesWithText(text, useUnmergedTree = true)
            ) != null
        }
    }

    private fun assertReadableText(text: String, pageBounds: Rect): Rect {
        val node = requireNotNull(
            displayedNodeOrNull(composeRule.onAllNodesWithText(text, useUnmergedTree = true))
        ) { "Expected '$text' to be displayed" }

        val layouts = mutableListOf<TextLayoutResult>()
        node.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val measuredLayout = layouts.singleOrNull()
        assertNotNull("Text '$text' did not expose a text layout", measuredLayout)
        val layout = requireNotNull(measuredLayout)
        assertEquals("Text '$text' must render completely", text, layout.layoutInput.text.text)
        assertEquals("Text '$text' must stay on one line", 1, layout.lineCount)
        assertFalse("Text '$text' has visual overflow", layout.hasVisualOverflow)
        assertFalse("Text '$text' is ellipsized", layout.isLineEllipsized(0))

        val bounds = node.fetchSemanticsNode().boundsInRoot
        assertTrue(
            "Text '$text' extends left of the page: $bounds vs $pageBounds",
            bounds.left >= pageBounds.left - 1f
        )
        assertTrue(
            "Text '$text' extends right of the page: $bounds vs $pageBounds",
            bounds.right <= pageBounds.right + 1f
        )
        assertTrue(
            "Text '$text' extends above the page: $bounds vs $pageBounds",
            bounds.top >= pageBounds.top - 1f
        )
        assertTrue(
            "Text '$text' extends below the page: $bounds vs $pageBounds",
            bounds.bottom <= pageBounds.bottom + 1f
        )
        return bounds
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
}
