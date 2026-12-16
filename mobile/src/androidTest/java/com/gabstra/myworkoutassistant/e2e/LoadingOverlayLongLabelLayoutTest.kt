package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.semantics.SemanticsProperties
import com.gabstra.myworkoutassistant.composables.SeparatedText
import kotlin.math.abs
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.composables.LoadingOverlay
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.workout.LoadingText
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Regression coverage for the gated multi-profile sync capture where a long profile name pushed
 * the status text past the screen edge. The status and profile must stay readable, centred and
 * inside the safe horizontal padding for both terminal and animated overlay states.
 */
@RunWith(AndroidJUnit4::class)
class LoadingOverlayLongLabelLayoutTest {
    @get:Rule
    val composeRule = createComposeRule()

    private val hostTag = "loading_overlay_layout_host"
    private val longLabel = "Sync complete \u00b7 E2E-gated_all_phases_20261126b-2"

    @Test
    fun styledLabelPreservesItsSpansWhenTheSeparatorWraps() {
        val label = buildAnnotatedString {
            append("Foundation · ")
            withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("Progression") }
        }
        composeRule.setContent {
            SeparatedText(label, modifier = Modifier.size(140.dp, 100.dp), style = TextStyle(fontSize = 16.sp))
        }
        val text = composeRule.onNodeWithText("Foundation\nProgression").assertIsDisplayed()
            .fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val span = text.spanStyles.single()
        assertTrue(span.item.fontWeight == FontWeight.Bold && text.text.substring(span.start, span.end) == "Progression")
    }

    @Test
    fun completedOverlayWrapsLongProfileInsideSafePadding() {
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                Box(
                    modifier = Modifier
                        .size(width = 320.dp, height = 480.dp)
                        .testTag(hostTag),
                ) {
                    LoadingOverlay(
                        isVisible = true,
                        text = longLabel,
                        useOpaqueBackground = true,
                        completed = true,
                    )
                }
            }
        }
        composeRule.waitForIdle()

        val hostBounds = composeRule.onNodeWithTag(hostTag).fetchSemanticsNode().boundsInRoot
        val textBounds = composeRule
            .onNodeWithText("Sync complete\nE2E-gated_all_phases_20261126b-2", useUnmergedTree = true)
            .assertIsDisplayed()
            .fetchSemanticsNode()
            .boundsInRoot
        val paddingPx = with(composeRule.density) { 24.dp.toPx() }

        assertTrue(
            "Completed status starts outside the safe padding: host=$hostBounds text=$textBounds",
            textBounds.left >= hostBounds.left + paddingPx - 1f,
        )
        assertTrue(
            "Completed status runs past the safe padding: host=$hostBounds text=$textBounds",
            textBounds.right <= hostBounds.right - paddingPx + 1f,
        )
        assertTrue(
            "Long completed status did not wrap: text=$textBounds",
            textBounds.height > with(composeRule.density) { 32.dp.toPx() },
        )
    }

    @Test
    fun animatedLoadingTextWrapsLongProfileInsideBounds() {
        composeRule.mainClock.autoAdvance = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                Box(
                    modifier = Modifier
                        .size(width = 320.dp, height = 480.dp)
                        .testTag(hostTag),
                ) {
                    LoadingText(
                        baseText = "Transferring data \u00b7 E2E-gated_all_phases_20261126b-2",
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        }
        composeRule.mainClock.advanceTimeBy(1_100L)

        val hostBounds = composeRule.onNodeWithTag(hostTag).fetchSemanticsNode().boundsInRoot
        val statusNode = composeRule
            .onNodeWithContentDescription(
                "Transferring data \u00b7 E2E-gated_all_phases_20261126b-2",
                useUnmergedTree = true,
            )
            .fetchSemanticsNode()
        val statusBounds = statusNode.boundsInRoot

        assertTrue(
            "Animated status starts outside its host: host=$hostBounds text=$statusBounds",
            statusBounds.left >= hostBounds.left - 1f,
        )
        assertTrue(
            "Animated status runs past its host: host=$hostBounds text=$statusBounds",
            statusBounds.right <= hostBounds.right + 1f,
        )
        assertTrue(
            "Long animated status did not wrap: text=$statusBounds",
            statusBounds.height > with(composeRule.density) { 32.dp.toPx() },
        )
    }

    @Test
    fun shortAnimatedStatusIsHorizontallyCentered() {
        composeRule.mainClock.autoAdvance = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                Box(
                    modifier = Modifier
                        .size(width = 360.dp, height = 480.dp)
                        .testTag(hostTag),
                ) {
                    LoadingText(
                        baseText = "Transferring data",
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        }
        composeRule.mainClock.advanceTimeBy(1_100L)

        val hostBounds = composeRule.onNodeWithTag(hostTag).fetchSemanticsNode().boundsInRoot
        val statusBounds = composeRule
            .onNodeWithContentDescription("Transferring data", useUnmergedTree = true)
            .fetchSemanticsNode()
            .boundsInRoot
        val hostCenterX = (hostBounds.left + hostBounds.right) / 2f
        val statusCenterX = (statusBounds.left + statusBounds.right) / 2f

        assertTrue(
            "Short animated status is not horizontally centered: host=$hostBounds status=$statusBounds",
            abs(hostCenterX - statusCenterX) <= 1f,
        )
    }

    @Test
    fun shortAnimatedStatusKeepsSingleLineLayout() {
        composeRule.mainClock.autoAdvance = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                Box(
                    modifier = Modifier
                        .size(width = 320.dp, height = 480.dp)
                        .testTag(hostTag),
                ) {
                    LoadingText(
                        baseText = "Saving",
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        }
        composeRule.mainClock.advanceTimeBy(1_100L)

        val statusBounds = composeRule
            .onNodeWithContentDescription("Saving", useUnmergedTree = true)
            .fetchSemanticsNode()
            .boundsInRoot

        assertTrue(
            "Short status regressed to multiple lines: text=$statusBounds",
            statusBounds.height <= with(composeRule.density) { 32.dp.toPx() },
        )
    }
}
