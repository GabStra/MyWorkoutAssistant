package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.gabstra.myworkoutassistant.composables.SeparatedText
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.composables.WearSyncLoadingContent
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Regression for the gated multi-profile Wear sync capture: a long profile name was clipped by
 * the round screen edge on completion and ellipsized behind the status while processing.
 */
@RunWith(AndroidJUnit4::class)
class WearSyncStatusLayoutE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    private val profileName = "E2E-gated_profiles_20261126d-2"

    @Test
    fun counterSeparatorOnlyAppearsOnOneLine() {
        val label = mutableStateOf("Profile 1 · 1/2")
        composeRule.mainClock.autoAdvance = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                WearSyncLoadingContent(SyncPhase.COMPLETED, 1f, label.value)
            }
        }
        composeRule.mainClock.advanceTimeByFrame()
        assertTextFitsRoundScreen("Profile 1 · 1/2", maxLines = 1)
        composeRule.runOnIdle { label.value = "Recurring sync E2E · 2/2" }
        composeRule.mainClock.advanceTimeByFrame()
        assertTextFitsRoundScreen("Recurring sync E2E\n2/2", maxLines = 2)
    }

    @Test
    fun wrappedGroupsDropOnlyTheBoundaryDotAndRestoreItAfterResize() {
        val width = mutableStateOf(78.dp)
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                SeparatedText(
                    text = "20 · 10 \u200B\u00B7\u00A05.25",
                    modifier = Modifier.width(width.value),
                    style = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 14.sp),
                )
            }
        }
        composeRule.onNodeWithText("20 · 10\n5.25").assertExists()
        composeRule.runOnIdle { width.value = 180.dp }
        composeRule.onNodeWithText("20 · 10 \u200B\u00B7\u00A05.25").assertExists()
    }

    @Test
    fun longProfileWrapsInsideRoundScreenForProcessingAndCompletion() {
        val completed = mutableStateOf(false)
        composeRule.mainClock.autoAdvance = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                WearSyncLoadingContent(
                    syncPhase = if (completed.value) SyncPhase.COMPLETED else SyncPhase.PROCESSING,
                    progress = 1f,
                    profileName = profileName,
                )
            }
        }

        composeRule.mainClock.advanceTimeBy(1_100L)
        assertTextFitsRoundScreen("Processing data", maxLines = 1)
        assertTextFitsRoundScreen(profileName, maxLines = 2)
        assertStatusAboveProfile("Processing data")

        composeRule.runOnIdle { completed.value = true }
        composeRule.mainClock.advanceTimeByFrame()
        assertTextFitsRoundScreen("Sync complete", maxLines = 1)
        assertTextFitsRoundScreen(profileName, maxLines = 2)
        assertStatusAboveProfile("Sync complete")
    }

    private fun assertStatusAboveProfile(status: String) {
        val statusBounds = composeRule.onNodeWithText(status, useUnmergedTree = true)
            .fetchSemanticsNode().boundsInRoot
        val profileBounds = composeRule.onNodeWithText(profileName, useUnmergedTree = true)
            .fetchSemanticsNode().boundsInRoot
        assertTrue(
            "Profile '$profileName' should be on its own line below '$status': " +
                "status=$statusBounds profile=$profileBounds",
            profileBounds.top >= statusBounds.bottom - 1f,
        )
    }

    private fun assertTextFitsRoundScreen(text: String, maxLines: Int) {
        val node = composeRule.onNodeWithText(text, useUnmergedTree = true)
        val layouts = mutableListOf<TextLayoutResult>()
        node.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.single()
        assertFalse("'$text' clips its text layout", layout.hasVisualOverflow)
        assertTrue("'$text' uses ${layout.lineCount} lines (max $maxLines)", layout.lineCount <= maxLines)
        for (line in 0 until layout.lineCount) {
            assertFalse("'$text' line $line is ellipsized", layout.isLineEllipsized(line))
        }

        val bounds = node.fetchSemanticsNode().boundsInRoot
        val screen = composeRule.onRoot().fetchSemanticsNode().boundsInRoot
        val centerX = (screen.left + screen.right) / 2f
        val centerY = (screen.top + screen.bottom) / 2f
        val radius = minOf(screen.width, screen.height) / 2f
        val scaleX = bounds.width / layout.size.width
        val scaleY = bounds.height / layout.size.height
        for (line in 0 until layout.lineCount) {
            assertLineCornersInsideCircle(
                text = text,
                line = line,
                left = bounds.left + layout.getLineLeft(line) * scaleX,
                right = bounds.left + layout.getLineRight(line) * scaleX,
                top = bounds.top + layout.getLineTop(line) * scaleY,
                bottom = bounds.top + layout.getLineBottom(line) * scaleY,
                centerX = centerX,
                centerY = centerY,
                radius = radius,
                bounds = bounds,
            )
        }
    }

    private fun assertLineCornersInsideCircle(
        text: String,
        line: Int,
        left: Float,
        right: Float,
        top: Float,
        bottom: Float,
        centerX: Float,
        centerY: Float,
        radius: Float,
        bounds: Rect,
    ) {
        for ((x, y) in listOf(left to top, left to bottom, right to top, right to bottom)) {
            val distanceSquared = (x - centerX) * (x - centerX) + (y - centerY) * (y - centerY)
            assertTrue(
                "'$text' line $line is clipped by the round screen: line=($left,$top)-($right,$bottom), " +
                    "bounds=$bounds, screen radius=$radius",
                distanceSquared <= radius * radius + 1f,
            )
        }
    }
}
