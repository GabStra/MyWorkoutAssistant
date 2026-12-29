package com.gabstra.myworkoutassistant.e2e


import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.workout.recap.StructuredWorkoutRecap
import com.gabstra.myworkoutassistant.screens.WorkoutCompleteScreenContent
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import kotlin.math.abs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Data-safe geometry contract for the production workout-completion screen on a Watch 4-class
 * round display.
 *
 * The production [WorkoutCompleteScreenContent] is rendered inside a real [ComponentActivity]
 * window (not a bare Compose test host) and the content is clipped by an actual [CircleShape]
 * mask pinned to exactly 198dp. The Wear emulator panel is 454x454 px at 320 dpi (~227dp), so
 * the 198dp Watch 4 surface is expressed as an explicit test-only constraint instead of relying
 * on the emulator's larger physical window or on device display settings. The larger-text case
 * overrides only the composition [LocalDensity] font scale, never the device configuration.
 *
 * No profile, preferences, database, workout store, adb or emulator state is read or written:
 * every recap value and action state is explicit and in-memory.
 *
 * Scope boundary: this validates the component's rendered geometry and action affordances.
 * It cannot prove [MainActivity] navigation, durable completion persistence/readback, or that
 * the completion push settled before exiting. The remaining real-device test is to complete a
 * real structured workout on a Watch 4 and confirm the app only shows/permits the Done exit
 * after the session row is read back from storage and the completion push has returned.
 */
@RunWith(AndroidJUnit4::class)
class WearCompletionRoundDisplayE2ETest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComponentActivity>()

    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun verifiedRecapWithLongNameFitsWatch4RoundSurfaceAndDoneIsClickable() {
        var doneClicks = 0
        setVerifiedRecapContent(fontScale = 1f) { doneClicks++ }

        val surface = watch4RoundSurface()
        assertWatch4RoundSurface(surface)

        composeRule.onNodeWithTag(RECAP_STATS_TAG, useUnmergedTree = true)
            .assertIsDisplayed()


        val nameNode = composeRule.onNodeWithText(WORKOUT_NAME, useUnmergedTree = true)
        nameNode.assertIsDisplayed()
        assertTextLinesInsideRoundSurface(nameNode, surface, "long workout name")

        val timeNode = composeRule.onNodeWithTag(RECAP_TIME_TAG, useUnmergedTree = true)
        timeNode.assertIsDisplayed()
        assertTextLinesInsideRoundSurface(timeNode, surface, "recap elapsed time")

        val doneLabel = context.getString(R.string.wear_completion_close_app)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).performScrollTo()
        composeRule.onNodeWithTag(RECAP_STATS_TAG).performTouchInput { swipeUp() }
        assertPrimaryActionInsideRoundSurface(doneLabel, surface, enabled = true)

        composeRule.onNodeWithText(doneLabel)
            .assertIsDisplayed()
            .assertHasClickAction()
            .performClick()
        composeRule.waitForIdle()
        assertEquals("Done must be the reachable exit for a verified and settled session", 1, doneClicks)
    }

    @Test
    fun largerTextKeepsDoneInsideWatch4RoundSurface() {
        var doneClicks = 0
        setVerifiedRecapContent(fontScale = 1.3f) { doneClicks++ }

        val surface = watch4RoundSurface()
        assertWatch4RoundSurface(surface)

        val nameNode = composeRule.onNodeWithText(WORKOUT_NAME, useUnmergedTree = true)
        nameNode.assertIsDisplayed()
        assertTextLinesInsideRoundSurface(nameNode, surface, "long workout name at 1.3x text")

        val doneLabel = context.getString(R.string.wear_completion_close_app)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).performScrollTo()
        composeRule.onNodeWithTag(RECAP_STATS_TAG).performTouchInput { swipeUp() }
        assertPrimaryActionInsideRoundSurface(doneLabel, surface, enabled = true)

        composeRule.onNodeWithText(doneLabel)
            .assertIsDisplayed()
            .assertHasClickAction()
            .performClick()
        composeRule.waitForIdle()
        assertEquals("Done must remain reachable with larger text", 1, doneClicks)
    }

    @Test
    fun recapLabelsWrapWithoutTruncationAtLargeText() {
        setVerifiedRecapContent(fontScale = 1.3f) {}
        listOf(
            R.string.wear_recap_total_calories,
            R.string.wear_recap_average_heart_rate,
        ).forEach { labelRes ->
            val node = composeRule.onNodeWithText(context.getString(labelRes), useUnmergedTree = true)
            node.performScrollTo()
            val layouts = mutableListOf<TextLayoutResult>()
            node.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
            val layout = layouts.single()
            assertTrue("Recap label must not overflow: ${context.getString(labelRes)}", !layout.hasVisualOverflow)
            assertTrue("Recap label must not be ellipsized", (0 until layout.lineCount).none { layout.isLineEllipsized(it) })
        }
        composeRule.onNodeWithText(context.getString(R.string.wear_recap_active_calories)).assertDoesNotExist()
        val distanceLabel = context.getString(R.string.wear_recap_distance)
        val distanceNode = composeRule.onNodeWithText(distanceLabel, useUnmergedTree = true)
        distanceNode.performScrollTo()
        val distanceLayouts = mutableListOf<TextLayoutResult>()
        distanceNode.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(distanceLayouts) }
        assertTrue("Distance label must wrap without overflow", !distanceLayouts.single().hasVisualOverflow)
    }

    @Test
    fun recapWithoutSessionTotalLabelsTheAvailableEstimateAsActive() {
        setVerifiedRecapContent(1f, WATCH4_RECAP.copy(totalSessionKcal = null)) {}
        composeRule.onNodeWithText(context.getString(R.string.wear_recap_active_calories))
            .performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText(context.getString(R.string.wear_recap_total_calories)).assertDoesNotExist()
    }

    @Test
    fun unconfirmedSaveShowsDisabledSavingThenReachableRetryNotExit() {
        var doneClicks = 0
        var retryClicks = 0
        val retryAvailable = mutableStateOf(false)

        composeRule.setContent {
            Watch4RoundSurface(fontScale = 1f) {
                WorkoutCompleteScreenContent(
                    workoutName = "Slow Save",
                    progressionDataCalculated = false,
                    progressionIsEmpty = false,
                    recap = null,
                    persistenceSettledAndVerified = false,
                    retrySaveAvailable = retryAvailable.value,
                    onDoneClick = { doneClicks++ },
                    onRetrySaveClick = { retryClicks++ },
                    progressionContent = {},
                )
            }
        }

        val surface = watch4RoundSurface()
        assertWatch4RoundSurface(surface)

        val savingLabel = context.getString(R.string.wear_completion_saving)
        // The saving status and the disabled primary action intentionally share the same
        // text; assert the status node's own text instead of relying on global uniqueness.
        composeRule.onNodeWithTag(COMPLETION_STATUS_TAG, useUnmergedTree = true)
            .assertIsDisplayed()
            .assertTextEquals(savingLabel)

        val doneLabel = context.getString(R.string.wear_completion_close_app)
        composeRule.onNodeWithText(doneLabel).assertDoesNotExist()

        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).performScrollTo()
        composeRule.onNodeWithTag(RECAP_STATS_TAG).performTouchInput { swipeUp() }
        assertPrimaryActionInsideRoundSurface(savingLabel, surface, enabled = false)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).assertIsNotEnabled()

        composeRule.runOnIdle { retryAvailable.value = true }

        composeRule.onNodeWithTag(COMPLETION_STATUS_TAG, useUnmergedTree = true)
            .assertTextEquals(context.getString(R.string.wear_completion_save_pending))

        val retryLabel = context.getString(R.string.wear_completion_retry_save)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).performScrollTo()
        composeRule.onNodeWithTag(RECAP_STATS_TAG).performTouchInput { swipeUp() }
        assertPrimaryActionInsideRoundSurface(retryLabel, surface, enabled = true)

        composeRule.onNodeWithText(retryLabel)
            .assertIsDisplayed()
            .assertHasClickAction()
            .performClick()
        composeRule.waitForIdle()
        assertEquals("Retry must not leave the completion screen", 0, doneClicks)
        assertEquals("Retry must request another idempotent completion push", 1, retryClicks)
    }

    @Test
    fun loadingComparisonOffersReachableSkipInsideWatch4RoundSurface() {
        var doneClicks = 0
        val fallbackAvailable = mutableStateOf(false)

        composeRule.setContent {
            Watch4RoundSurface(fontScale = 1f) {
                WorkoutCompleteScreenContent(
                    workoutName = WORKOUT_NAME,
                    progressionDataCalculated = false,
                    progressionIsEmpty = false,
                    progressionFallbackAvailable = fallbackAvailable.value,
                    recap = WATCH4_RECAP,
                    distanceUnit = DistanceUnit.KILOMETERS,
                    persistenceSettledAndVerified = true,
                    onDoneClick = { doneClicks++ },
                    progressionContent = {},
                )
            }
        }

        val surface = watch4RoundSurface()
        assertWatch4RoundSurface(surface)

        val doneLabel = context.getString(R.string.wear_completion_close_app)
        composeRule.onNodeWithText(doneLabel).assertDoesNotExist()

        val loadingLabel = context.getString(R.string.wear_completion_loading_comparison)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).performScrollTo()
        composeRule.onNodeWithTag(RECAP_STATS_TAG).performTouchInput { swipeUp() }
        assertPrimaryActionInsideRoundSurface(loadingLabel, surface, enabled = false)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).assertIsNotEnabled()

        composeRule.runOnIdle { fallbackAvailable.value = true }

        val skipLabel = context.getString(R.string.wear_completion_skip_comparison)
        composeRule.onNodeWithTag(PRIMARY_ACTION_TAG).performScrollTo()
        composeRule.onNodeWithTag(RECAP_STATS_TAG).performTouchInput { swipeUp() }
        assertPrimaryActionInsideRoundSurface(skipLabel, surface, enabled = true)

        composeRule.onNodeWithText(skipLabel)
            .assertIsDisplayed()
            .assertHasClickAction()
            .performClick()
        composeRule.waitForIdle()
        assertEquals("Skipping the comparison must leave the completion screen", 1, doneClicks)
    }

    @Test
    fun ftpEstimateFitsRoundWatch() {
        val result = com.gabstra.myworkoutassistant.shared.cycling.FtpAssessment(220.0)
        setVerifiedRecapContent(1f, WATCH4_RECAP.copy(ftpAssessment = result)) {}
        val node = composeRule.onNodeWithTag("workoutRecapFtp", useUnmergedTree = true)
        node.performScrollTo().assertIsDisplayed().assertTextEquals(context.getString(R.string.ftp_estimate, 209).replace(" W", "\u202fW"))
        assertTextLinesInsideRoundSurface(node, watch4RoundSurface(), "estimated FTP")
        composeRule.onNodeWithText(context.getString(R.string.ftp_power_average, 220).replace(" W", "\u202fW"))
            .performScrollTo().assertIsDisplayed()
    }

    private fun setVerifiedRecapContent(
        fontScale: Float,
        result: StructuredWorkoutRecap = WATCH4_RECAP,
        onDone: () -> Unit,
    ) {
        composeRule.setContent {
            Watch4RoundSurface(fontScale = fontScale) {
                WorkoutCompleteScreenContent(
                    workoutName = WORKOUT_NAME,
                    progressionDataCalculated = true,
                    progressionIsEmpty = true,
                    recap = result,
                    distanceUnit = DistanceUnit.KILOMETERS,
                    persistenceSettledAndVerified = true,
                    onDoneClick = onDone,
                    progressionContent = {},
                )
            }
        }
    }

    @Composable
    private fun Watch4RoundSurface(
        fontScale: Float,
        content: @Composable () -> Unit,
    ) {
        val baseDensity = LocalDensity.current
        CompositionLocalProvider(
            LocalDensity provides Density(baseDensity.density, fontScale),
        ) {
            MyWorkoutAssistantTheme {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center,
                ) {
                    Box(
                        modifier = Modifier
                            .size(WATCH4_SURFACE_DP)
                            .clip(CircleShape)
                            .background(Color.Black)
                            .testTag(ROUND_SURFACE_TAG),
                    ) {
                        content()
                    }
                }
            }
        }
    }

    private fun watch4RoundSurface(): Rect =
        composeRule.onNodeWithTag(ROUND_SURFACE_TAG).fetchSemanticsNode().boundsInRoot

    private fun assertWatch4RoundSurface(surface: Rect) {
        assertTrue(
            "The round surface must be square, got $surface",
            abs(surface.width - surface.height) <= 1f,
        )
        val sideDp = with(composeRule.density) { surface.width.toDp().value }
        assertTrue(
            "The round surface must model a 198dp Watch 4 display, got ${sideDp}dp ($surface)",
            abs(sideDp - WATCH4_SURFACE_DP.value) <= 1f,
        )
    }

    private fun assertPrimaryActionInsideRoundSurface(
        label: String,
        surface: Rect,
        enabled: Boolean,
    ) {
        val button = composeRule.onNodeWithTag(PRIMARY_ACTION_TAG)
        button.assertIsDisplayed()
        if (enabled) {
            button.assertIsEnabled()
            button.assertHasClickAction()
        } else {
            button.assertIsNotEnabled()
        }

        assertRectEdgesInsideRoundSurface(button, surface, "primary action '$label'")
        val bounds = button.fetchSemanticsNode().boundsInRoot
        assertTrue(
            "Primary action '$label' must stay clear of the round bottom mask edge: $bounds vs $surface",
            bounds.bottom <= surface.bottom - 2f,
        )

        val labelNode = primaryActionLabelNode(label)
        labelNode.assertIsDisplayed()
        assertTextLinesInsideRoundSurface(labelNode, surface, "primary action label '$label'")
    }

    /**
     * Resolves the label rendered inside the primary action only. Some states (for example an
     * unconfirmed save) deliberately render the same text in the status area, so a global text
     * lookup is ambiguous; scoping to the action's subtree keeps the geometry check meaningful.
     */
    private fun primaryActionLabelNode(label: String): SemanticsNodeInteraction =
        composeRule.onNode(
            hasText(label) and hasAnyAncestor(hasTestTag(PRIMARY_ACTION_TAG)),
            useUnmergedTree = true,
        )

    private fun assertRectEdgesInsideRoundSurface(
        node: SemanticsNodeInteraction,
        surface: Rect,
        description: String,
    ) {
        val bounds = node.fetchSemanticsNode().boundsInRoot
        val points = listOf(
            "center" to bounds.center,
            "left edge" to Offset(bounds.left, bounds.center.y),
            "right edge" to Offset(bounds.right, bounds.center.y),
            "top edge" to Offset(bounds.center.x, bounds.top),
            "bottom edge" to Offset(bounds.center.x, bounds.bottom),
        )
        points.forEach { (name, point) ->
            assertPointInsideRoundSurface(point, surface, "$description $name", bounds)
        }
    }

    private fun assertTextLinesInsideRoundSurface(
        node: SemanticsNodeInteraction,
        surface: Rect,
        description: String,
    ) {
        val layouts = mutableListOf<TextLayoutResult>()
        node.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.singleOrNull()
        assertTrue(
            "$description must expose exactly one text layout, got ${layouts.size}",
            layout != null,
        )
        if (layout == null) return

        val bounds = node.fetchSemanticsNode().boundsInRoot
        val scaleX = if (layout.size.width > 0) bounds.width / layout.size.width else 1f
        val scaleY = if (layout.size.height > 0) bounds.height / layout.size.height else 1f
        for (line in 0 until layout.lineCount) {
            val left = bounds.left + layout.getLineLeft(line) * scaleX
            val right = bounds.left + layout.getLineRight(line) * scaleX
            val top = bounds.top + layout.getLineTop(line) * scaleY
            val bottom = bounds.top + layout.getLineBottom(line) * scaleY
            listOf(
                "$description line $line top-left" to Offset(left, top),
                "$description line $line top-right" to Offset(right, top),
                "$description line $line bottom-left" to Offset(left, bottom),
                "$description line $line bottom-right" to Offset(right, bottom),
            ).forEach { (name, point) ->
                assertPointInsideRoundSurface(point, surface, name, bounds)
            }
        }
    }

    private fun assertPointInsideRoundSurface(
        point: Offset,
        surface: Rect,
        description: String,
        nodeBounds: Rect,
    ) {
        val centerX = (surface.left + surface.right) / 2f
        val centerY = (surface.top + surface.bottom) / 2f
        val radius = minOf(surface.width, surface.height) / 2f
        val dx = point.x - centerX
        val dy = point.y - centerY
        assertTrue(
            "$description is clipped by the round display mask: point=$point, " +
                "node=$nodeBounds, surface=$surface, radius=$radius",
            dx * dx + dy * dy <= radius * radius + 1f,
        )
    }

    private companion object {
        const val ROUND_SURFACE_TAG = "wearCompletionRoundSurface"
        const val PRIMARY_ACTION_TAG = "workoutCompletionPrimaryAction"
        const val RECAP_STATS_TAG = "workoutRecapStats"
        const val RECAP_TIME_TAG = "workoutRecapTime"
        const val COMPLETION_STATUS_TAG = "workoutCompletionStatus"
        val WATCH4_SURFACE_DP = 198.dp

        const val WORKOUT_NAME = "Full Body Strength And Endurance Long Name"

        val WATCH4_RECAP = StructuredWorkoutRecap(
            elapsedSeconds = 3 * 3_600 + 59 * 60 + 59,
            estimatedKcal = 987,
            totalDistanceMeters = 42_195.0,
            averageHeartRateBpm = 187,
            totalSessionKcal = 1_234,
        )
    }
}




