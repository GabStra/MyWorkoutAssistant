package com.gabstra.myworkoutassistant.e2e

import android.graphics.Bitmap
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Constraints
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.e2e.fixtures.WearSetBoundaryExerciseHost
import com.gabstra.myworkoutassistant.screens.ExercisePreviewFixture
import com.gabstra.myworkoutassistant.screens.ExercisePreviewScenario
import com.gabstra.myworkoutassistant.screens.ExercisePreviewSetType
import com.gabstra.myworkoutassistant.screens.buildExercisePreviewFixture
import com.gabstra.myworkoutassistant.shared.equipments.MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.MAX_SET_REPS
import com.gabstra.myworkoutassistant.shared.sets.MAX_TIMED_DURATION_MILLIS
import com.gabstra.myworkoutassistant.shared.sets.MAX_TIMED_DURATION_SECONDS
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Screen-level coverage for the highest values the shipped editors can produce.
 *
 * The previous version asserted on `Int.MAX_VALUE` reps/durations rendered directly into the set
 * composables at a forced 240 dp density. Those values can never reach the screens through the
 * editors, and the forced density hid the real round-window geometry. These tests instead seed the
 * same preview fixture the production `ExerciseScreen` uses, open its detail page, and render it
 * through the real Wear round host at the emulator's own density and window size.
 *
 * Boundaries under test (owned by shared production limits):
 * - [MAX_SET_REPS] -> "999" reps
 * - [MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG] -> "1000.00" kg (weight / additional weight)
 * - [MAX_TIMED_DURATION_MILLIS] -> "23:59:59"
 *
 * Each case asserts the value is drawn on one line, is not ellipsized or clipped by its layout,
 * stays inside the set-screen container and inside the visible round window, and captures a
 * screenshot for manual review.
 */
@RunWith(AndroidJUnit4::class)
class WearExtremeSetValueE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    private val context
        get() = InstrumentationRegistry.getInstrumentation().targetContext

    private var composedDensity = 0f
    private var composedScreenWidthDp = 0

    @Test
    fun weightSetDetail_rendersMaxRepsAndMaxEquipmentWeightFullyVisible() {
        val weightText = "${formatWeight(MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG)}\u202fkg"
        val repsText = MAX_SET_REPS.toString()
        val fixture = buildBoundaryFixture(ExercisePreviewSetType.WEIGHT) { state ->
            state.currentSetData = WeightSetData(
                actualReps = MAX_SET_REPS,
                actualWeight = MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG,
                volume = MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG * MAX_SET_REPS,
            )
        }

        launchOnProductionExerciseScreen(fixture)
        val root = composeRule.onRoot().fetchSemanticsNode()
        val setScreenDescription = context.getString(R.string.components_semantics_weight_set_screen)
        val weightBounds = assertValueFullyVisible(weightText, root, setScreenDescription)
        val repsBounds = assertValueFullyVisible(repsText, root, setScreenDescription)
        assertTrue(
            "Weight $weightBounds must not overlap reps $repsBounds",
            weightBounds.right <= repsBounds.left + 0.5f,
        )
        assertExerciseTitleIsDisplayed()
        captureScreenshot("weight-detail-max-reps-and-equipment-weight")
    }

    @Test
    fun bodyWeightSetDetail_rendersMaxRepsAndMaxAdditionalWeightFullyVisible() {
        val weightText = "${formatWeight(MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG)}\u202fkg"
        val repsText = MAX_SET_REPS.toString()
        val fixture = buildBoundaryFixture(ExercisePreviewSetType.BODY_WEIGHT) { state ->
            state.currentSetData = BodyWeightSetData(
                actualReps = MAX_SET_REPS,
                additionalWeight = MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG,
                relativeBodyWeightInKg = BODY_WEIGHT_KG,
                volume = (BODY_WEIGHT_KG + MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG) * MAX_SET_REPS,
            )
        }

        launchOnProductionExerciseScreen(fixture)
        val root = composeRule.onRoot().fetchSemanticsNode()
        val setScreenDescription = context.getString(R.string.components_semantics_body_weight_set_screen)
        val weightBounds = assertValueFullyVisible(weightText, root, setScreenDescription)
        val repsBounds = assertValueFullyVisible(repsText, root, setScreenDescription)
        assertTrue(
            "Additional weight $weightBounds must not overlap reps $repsBounds",
            weightBounds.right <= repsBounds.left + 0.5f,
        )
        assertExerciseTitleIsDisplayed()
        captureScreenshot("bodyweight-detail-max-reps-and-additional-weight")
    }

    @Test
    fun timedDurationSetDetail_rendersMaxDurationFullyVisible() {
        val durationText = FormatTime(MAX_TIMED_DURATION_SECONDS)
        assertEquals("Max timed duration must format as 23:59:59", "23:59:59", durationText)
        val fixture = buildBoundaryFixture(ExercisePreviewSetType.TIMED_DURATION) { state ->
            state.currentSetData = TimedDurationSetData(
                startTimer = MAX_TIMED_DURATION_MILLIS,
                endTimer = MAX_TIMED_DURATION_MILLIS,
                autoStart = false,
                autoStop = true,
            )
        }

        launchOnProductionExerciseScreen(fixture)
        val root = composeRule.onRoot().fetchSemanticsNode()
        val setScreenDescription = context.getString(R.string.components_semantics_timed_duration_set_screen)
        val pageBounds = composeRule
            .onNodeWithContentDescription(setScreenDescription, useUnmergedTree = true)
            .fetchSemanticsNode()
            .boundsInRoot
        // The screen sizes the timer against the page circle after its first placement, so wait
        // for that settled width before reading the final screenshot bounds.
        composeRule.waitUntil(timeoutMillis = VALUE_RENDER_TIMEOUT_MILLIS) {
            val matches = composeRule.onAllNodesWithText(durationText, useUnmergedTree = true)
            if (matches.fetchSemanticsNodes().isEmpty()) {
                false
            } else {
                boundsFitSetPageCircle(
                    matches[0].fetchSemanticsNode().boundsInRoot,
                    pageBounds,
                )
            }
        }
        val durationBounds = assertValueFullyVisible(durationText, root, setScreenDescription)
        assertBoundsInsideSetPageCircle("Max duration", durationBounds, pageBounds)
        assertExerciseTitleIsDisplayed()
        assertTimedSetStartFullyVisible(root, pageBounds, durationBounds)
        captureScreenshot("timed-duration-detail-max-duration")
    }

    /**
     * Builds and seeds the preview fixture before any composition, so the first frame already
     * carries the boundary value instead of mutating live state after rendering.
     */
    private fun buildBoundaryFixture(
        setType: ExercisePreviewSetType,
        configureState: (WorkoutState.Set) -> Unit,
    ): ExercisePreviewFixture {
        val fixture = buildExercisePreviewFixture(
            ExercisePreviewScenario("Set Value Boundary ${setType.name}", setType),
        )
        configureState(fixture.state)
        return fixture
    }

    /**
     * Renders the real [com.gabstra.myworkoutassistant.screens.ExerciseScreen] through the round
     * host and verifies it used the emulator's density and window width rather than an override.
     */
    private fun launchOnProductionExerciseScreen(fixture: ExercisePreviewFixture) {
        composeRule.setContent {
            composedDensity = LocalDensity.current.density
            composedScreenWidthDp = LocalConfiguration.current.screenWidthDp
            WearSetBoundaryExerciseHost(fixture = fixture, modifier = Modifier)
        }
        composeRule.waitForIdle()

        val metrics = context.resources.displayMetrics
        assertEquals(
            "ExerciseScreen host must use the emulator density ${metrics.density}",
            metrics.density.toDouble(),
            composedDensity.toDouble(),
            0.0001,
        )
        assertEquals(
            "ExerciseScreen host must use the emulator screen width",
            context.resources.configuration.screenWidthDp,
            composedScreenWidthDp,
        )
    }

    /**
     * Finds the single on-screen node rendering [text], then asserts it is a single unclipped line
     * fully contained by its set-screen container and by the round window.
     */
    private fun assertValueFullyVisible(
        text: String,
        root: SemanticsNode,
        setScreenContentDescription: String,
    ): Rect {
        // A couple of set screens resolve their equipment-weight list asynchronously after the
        // first frame (BodyWeightSetScreen gates the weight column on available weights).
        composeRule.waitUntil(timeoutMillis = VALUE_RENDER_TIMEOUT_MILLIS) {
            composeRule.onAllNodesWithText(text, useUnmergedTree = true)
                .fetchSemanticsNodes()
                .isNotEmpty()
        }
        val rootBounds = root.boundsInRoot
        val matches = composeRule.onAllNodesWithText(text, useUnmergedTree = true)
        val visibleIndices = matches.fetchSemanticsNodes().indices.filter { index ->
            val bounds = matches[index].fetchSemanticsNode().boundsInRoot
            matches[index].isDisplayed() &&
                bounds.left >= rootBounds.left - 0.5f &&
                bounds.right <= rootBounds.right + 0.5f &&
                bounds.top >= rootBounds.top - 0.5f &&
                bounds.bottom <= rootBounds.bottom + 0.5f
        }
        assertEquals(
            "Expected exactly one on-screen '$text' value, found ${visibleIndices.size}",
            1,
            visibleIndices.size,
        )

        val node = matches[visibleIndices.single()]
        node.assertIsDisplayed()
        val layouts = mutableListOf<TextLayoutResult>()
        node.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        assertTrue("Missing measured layout for '$text'", layouts.isNotEmpty())
        val layout = layouts.single()
        assertEquals("'$text' must be displayed on one line", 1, layout.lineCount)
        assertFalse("'$text' has visual text overflow", layout.hasVisualOverflow)
        assertFalse("'$text' must not be ellipsized", layout.isLineEllipsized(0))

        val bounds = node.fetchSemanticsNode().boundsInRoot
        val containerBounds = composeRule
            .onNodeWithContentDescription(setScreenContentDescription, useUnmergedTree = true)
            .fetchSemanticsNode()
            .boundsInRoot
        assertTrue(
            "'$text' $bounds must stay inside its set-screen container $containerBounds",
            bounds.left >= containerBounds.left - 0.5f &&
                bounds.right <= containerBounds.right + 0.5f &&
                bounds.top >= containerBounds.top - 0.5f &&
                bounds.bottom <= containerBounds.bottom + 0.5f,
        )
        assertTextFitsRoundWindow(text, bounds, layout, rootBounds)
        return bounds
    }

    private fun assertTextFitsRoundWindow(
        text: String,
        textBounds: Rect,
        layout: TextLayoutResult,
        windowBounds: Rect,
    ) {
        val centerX = windowBounds.center.x
        val centerY = windowBounds.center.y
        val radius = minOf(windowBounds.width, windowBounds.height) / 2f
        val scaleX = if (layout.size.width > 0) textBounds.width / layout.size.width else 1f
        val scaleY = if (layout.size.height > 0) textBounds.height / layout.size.height else 1f
        for (line in 0 until layout.lineCount) {
            val left = textBounds.left + layout.getLineLeft(line) * scaleX
            val right = textBounds.left + layout.getLineRight(line) * scaleX
            val top = textBounds.top + layout.getLineTop(line) * scaleY
            val bottom = textBounds.top + layout.getLineBottom(line) * scaleY
            for ((x, y) in listOf(
                left to top,
                left to bottom,
                right to top,
                right to bottom,
            )) {
                val dx = x - centerX
                val dy = y - centerY
                assertTrue(
                    "'$text' line $line extends outside the round window: " +
                        "line=($left,$top)-($right,$bottom), window=$windowBounds",
                    dx * dx + dy * dy <= radius * radius,
                )
            }
        }
    }

    /**
     * The long fixture name must be present in the same settled state that is screenshotted, and
     * it must stay a single fading line at its requested title size. This catches a title that is
     * removed from the detail composition, scrolled out of the visible round window, or reverted
     * to the old multi-line ellipsized layout.
     */
    private fun assertExerciseTitleIsDisplayed() {
        val rootBounds = composeRule.onRoot().fetchSemanticsNode().boundsInRoot
        val titleMatches = composeRule.onAllNodesWithText(
            "Preview Exercise",
            substring = true,
            useUnmergedTree = true,
        )
        val visibleTitleIndices = titleMatches.fetchSemanticsNodes().indices.filter { index ->
            val node = titleMatches[index]
            val bounds = node.fetchSemanticsNode().boundsInRoot
            node.isDisplayed() &&
                bounds.top >= rootBounds.top - 0.5f &&
                bounds.bottom <= rootBounds.bottom + 0.5f
        }
        assertTrue(
            "Expected the long exercise title on the settled detail page, found none",
            visibleTitleIndices.isNotEmpty(),
        )
        visibleTitleIndices.forEach { index ->
            val titleNode = titleMatches[index]
            val layouts = mutableListOf<TextLayoutResult>()
            titleNode.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
            assertTrue("Missing measured layout for the exercise title", layouts.isNotEmpty())
            val titleLayout = layouts.single()
            assertEquals(
                "Exercise detail title must render as a single fading line, not wrap/ellipsize",
                1,
                titleLayout.lineCount,
            )
            assertTrue(
                "Long exercise detail title must be measured unbounded for the FadingText marquee",
                titleLayout.layoutInput.constraints.maxWidth == Constraints.Infinity,
            )
        }
    }

    /**
     * The start action must sit *below* the timer value, keep a 48dp touch target, stay above the
     * page's 40dp bottom content inset, and keep its *visible* 40dp circular face inside the
     * opaque core of the set-detail page's circular mask.
     *
     * The semantics node is the invisible 48dp hit box, not the 40dp button: only the circle is
     * painted. Requiring the hit box's square corners to fit would reject a button that is fully
     * visible near the narrowing bottom chord, so the circle is checked instead.
     */
    private fun assertTimedSetStartFullyVisible(
        root: SemanticsNode,
        pageBounds: Rect,
        timerBounds: Rect,
    ) {
        val startDescription = context.getString(R.string.set_cd_start)
        val node = composeRule
            .onNodeWithContentDescription(startDescription, useUnmergedTree = true)
            .assertIsDisplayed()
            .fetchSemanticsNode()
        val bounds = node.boundsInRoot
        val rootBounds = root.boundsInRoot
        val bottomContentInsetPx = TIMED_SET_BOTTOM_INSET_DP * composedDensity
        val minimumTouchTargetPx = MIN_START_TOUCH_TARGET_DP * composedDensity
        val visibleDiameterPx = TIMED_SET_INLINE_ACTION_VISUAL_DIAMETER_DP * composedDensity
        val visibleFaceTopPx = bounds.center.y - visibleDiameterPx / 2f
        assertTrue(
            "Start action must sit below the timer value: visible face top=$visibleFaceTopPx, " +
                "timer bottom=${timerBounds.bottom}",
            visibleFaceTopPx >= timerBounds.bottom - 0.5f,
        )
        assertTrue(
            "Start action $bounds must keep a ${MIN_START_TOUCH_TARGET_DP}dp touch target",
            bounds.width >= minimumTouchTargetPx - 0.5f &&
                bounds.height >= minimumTouchTargetPx - 0.5f,
        )
        assertTrue(
            "Start action's ${TIMED_SET_INLINE_ACTION_VISUAL_DIAMETER_DP}dp visual face must " +
                "fit inside its touch target $bounds",
            visibleDiameterPx <= bounds.width + 0.5f &&
                visibleDiameterPx <= bounds.height + 0.5f,
        )
        assertTrue(
            "Start action $bounds must stay above the bottom fade " +
                "(root=$rootBounds, inset=${TIMED_SET_BOTTOM_INSET_DP}dp)",
            bounds.bottom <= rootBounds.bottom - bottomContentInsetPx + 0.5f,
        )
        assertCircleInsideSetPageCircle(
            label = "Start action visual face",
            center = bounds.center,
            radius = visibleDiameterPx / 2f,
            pageBounds = pageBounds,
        )
    }

    /**
     * Mirrors ExerciseScreen's `circleMask(radiusOffset = 16.dp, fadeWidth = 5.dp)` on the
     * set-detail page. The set screen's semantics container fills the masked page node, so its
     * bounds are the circle's bounds. Every corner must be inside the opaque core, not merely
     * inside the geometric window or the fading outer band.
     */
    private fun assertBoundsInsideSetPageCircle(
        label: String,
        bounds: Rect,
        pageBounds: Rect,
    ) {
        val radius = setPageCircleCoreRadius(pageBounds)
        assertTrue("$label circle radius must be positive (page=$pageBounds)", radius > 0f)
        assertTrue(
            "$label $bounds extends into the set-detail page's circular fade " +
                "(page=$pageBounds, coreRadius=${radius}px)",
            boundsFitSetPageCircle(bounds, pageBounds),
        )
    }

    /**
     * A circular visible face is contained by the opaque core when its centre plus its radius
     * stays inside the radial core and inside the mask's vertical opaque band. The surrounding
     * square hit box is irrelevant because it is never painted.
     */
    private fun assertCircleInsideSetPageCircle(
        label: String,
        center: Offset,
        radius: Float,
        pageBounds: Rect,
    ) {
        val coreRadius = setPageCircleCoreRadius(pageBounds)
        val pageCenter = pageBounds.center
        val dx = center.x - pageCenter.x
        val dy = center.y - pageCenter.y
        val distance = kotlin.math.sqrt(dx * dx + dy * dy)
        assertTrue("$label circle radius must be positive", radius > 0f)
        assertTrue(
            "$label at $center (r=${radius}px) extends into the set-detail page's circular " +
                "fade (page=$pageBounds, coreRadius=${coreRadius}px, distance=${distance}px)",
            distance + radius <= coreRadius + 0.5f,
        )
        val fadePx = TIMED_PAGE_CIRCLE_FADE_WIDTH_DP * composedDensity
        assertTrue(
            "$label at $center (r=${radius}px) enters the page's vertical fade " +
                "(page=$pageBounds, fade=${fadePx}px)",
            center.y - radius >= pageBounds.top + fadePx - 0.5f &&
                center.y + radius <= pageBounds.bottom - fadePx + 0.5f,
        )
    }

    private fun boundsFitSetPageCircle(bounds: Rect, pageBounds: Rect): Boolean {
        val radius = setPageCircleCoreRadius(pageBounds)
        if (radius <= 0f) return false
        val center = pageBounds.center
        return listOf(
            bounds.left to bounds.top,
            bounds.left to bounds.bottom,
            bounds.right to bounds.top,
            bounds.right to bounds.bottom,
        ).all { (x, y) ->
            val dx = x - center.x
            val dy = y - center.y
            dx * dx + dy * dy <= radius * radius
        }
    }

    private fun setPageCircleCoreRadius(pageBounds: Rect): Float =
        pageBounds.width / 2f -
            (TIMED_PAGE_CIRCLE_RADIUS_OFFSET_DP + TIMED_PAGE_CIRCLE_FADE_WIDTH_DP) * composedDensity

    private fun captureScreenshot(name: String) {
        val directory = File(context.getExternalFilesDir(null), SCREENSHOT_DIRECTORY).apply { mkdirs() }
        val file = File(directory, "$name.png")
        val bitmap = composeRule.onRoot().captureToImage().asAndroidBitmap()
        file.outputStream().use { stream ->
            bitmap.compress(Bitmap.CompressFormat.PNG, 100, stream)
        }
        assertTrue("Failed to capture screenshot $file", file.length() > 0L)
    }

    private companion object {
        const val SCREENSHOT_DIRECTORY = "wear-set-value-boundaries"
        const val BODY_WEIGHT_KG = 75.0
        const val VALUE_RENDER_TIMEOUT_MILLIS = 5_000L
        const val TIMED_SET_BOTTOM_INSET_DP = 40f
        const val MIN_START_TOUCH_TARGET_DP = 48f
        // Matches WearSecondaryIconButtonSize: the action paints a 40dp circle.
        const val TIMED_SET_INLINE_ACTION_VISUAL_DIAMETER_DP = 40f
        // Must match ExerciseScreen's page circleMask applied to the detail page.
        const val TIMED_PAGE_CIRCLE_RADIUS_OFFSET_DP = 16f
        const val TIMED_PAGE_CIRCLE_FADE_WIDTH_DP = 5f
    }
}
