package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onNodeWithText
import com.gabstra.myworkoutassistant.screens.fullEnduranceScenario
import com.gabstra.myworkoutassistant.screens.liveEnduranceScenario
import com.gabstra.myworkoutassistant.screens.noTargetScenario
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.screens.ExercisePreviewPage
import com.gabstra.myworkoutassistant.screens.ExercisePreviewScenario
import com.gabstra.myworkoutassistant.screens.ExercisePreviewSetType
import com.gabstra.myworkoutassistant.screens.ExerciseScreenPreviewScenario
import com.gabstra.myworkoutassistant.R
import java.io.File
import kotlin.math.abs
import kotlin.math.sqrt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearExerciseScreenshotE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test
    fun captureLiveEndurance() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val current = mutableStateOf(liveEnduranceScenario)
        val width = mutableStateOf(198)
        composeRule.setContent {
            key(current.value, width.value) {
                ExerciseScreenPreviewScenario(current.value, Modifier.requiredSize(width.value.dp).testTag("endurance-preview"))
            }
        }
        val notes = fullEnduranceScenario.copy(name = "endurance_notes", showTargetChip = false, openPage = ExercisePreviewPage.NOTES)
        val fullWithoutChip = fullEnduranceScenario.copy(name = "full_without_chip", showTargetChip = false)
        for (size in listOf(198, 227)) {
            for (scenario in listOf(noTargetScenario, liveEnduranceScenario, fullEnduranceScenario, fullWithoutChip, notes)) {
                composeRule.runOnIdle {
                    width.value = size
                    current.value = scenario
                }
                composeRule.waitForIdle()
                Thread.sleep(500)
                val viewport = composeRule.onNodeWithTag("endurance-preview")
                if (scenario == notes) {
                    composeRule.onNodeWithTag("exercise-notes-scroll").assertIsDisplayed()
                    composeRule.onNodeWithText("Maintain", substring = true).assertIsDisplayed()
                    composeRule.onNodeWithText("evenly.", substring = true).assertIsDisplayed()
                } else {
                    val timer = composeRule.onNodeWithText("13:02").assertIsDisplayed().fetchSemanticsNode().boundsInRoot
                    val center = viewport.fetchSemanticsNode().boundsInRoot.center.x
                    assertTrue("Timer off center: $timer", abs(timer.center.x - center) < 3f)
                    composeRule.onNodeWithText("245", substring = true).assertIsDisplayed()
                    if (scenario.calorieGoal != null) {
                        val goal = composeRule.onNodeWithText("350", substring = true).assertIsDisplayed().fetchSemanticsNode().boundsInRoot
                        assertTrue("Goal must follow timer", goal.top >= timer.bottom)
                        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
                        val screen = viewport.fetchSemanticsNode().boundsInRoot
                        val title = composeRule.onNode(
                            hasText("Main Set") and hasAnyAncestor(hasTestTag("exercise-vertical-pager"))
                        ).fetchSemanticsNode().boundsInRoot
                        val stackCenter = (title.top + goal.bottom) / 2f
                        val contentCenter = composeRule.onNodeWithTag("set-content-viewport")
                            .fetchSemanticsNode().boundsInRoot.center.y
                        assertTrue("Set stack off center: $title / $goal / $screen",
                            abs(stackCenter - contentCenter) <= screen.height * 0.015f)
                        val hr = composeRule.onNodeWithText("152", substring = true, useUnmergedTree = true).fetchSemanticsNode().boundsInRoot
                        assertTrue("Goal overlaps heart rate: $goal / $hr", goal.bottom <= hr.top)
                    }
                }
                val image = viewport.captureToImage().asAndroidBitmap()
                File(context.cacheDir, "${scenario.name}-$size.png").outputStream().use {
                    image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)
                }
            }
        }
    }

    @Test
    fun captureExercisePages() {
        val scenarios = ExercisePreviewSetType.entries.flatMap { type ->
            val pages = mutableListOf(ExercisePreviewPage.BUTTONS, ExercisePreviewPage.INFO,
                ExercisePreviewPage.DETAIL, ExercisePreviewPage.EXERCISES)
            if (type == ExercisePreviewSetType.WEIGHT || type == ExercisePreviewSetType.BODY_WEIGHT) {
                pages.add(ExercisePreviewPage.PLATES)
            }
            pages.map { page -> ExercisePreviewScenario(name = "${type.name}_${page.name}", setType = type, openPage = page) }
        }
        val current = mutableStateOf(scenarios.first())
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val device = UiDevice.getInstance(instrumentation)
        val captures = File(instrumentation.targetContext.getExternalFilesDir(null), "wear-exercise-audit").apply { mkdirs() }
        composeRule.setContent {
            key(current.value) {
                ExerciseScreenPreviewScenario(current.value, Modifier.fillMaxSize())
            }
        }
        for (scenario in scenarios) {
            composeRule.runOnIdle { current.value = scenario }
            composeRule.waitForIdle()
            val hasPlates = scenario.setType == ExercisePreviewSetType.WEIGHT ||
                scenario.setType == ExercisePreviewSetType.BODY_WEIGHT
            val pages = mutableListOf(ExercisePreviewPage.BUTTONS, ExercisePreviewPage.INFO)
            if (hasPlates) pages.add(ExercisePreviewPage.PLATES)
            pages.add(ExercisePreviewPage.DETAIL)
            pages.add(ExercisePreviewPage.EXERCISES)
            val offset = pages.indexOf(scenario.openPage) - pages.indexOf(ExercisePreviewPage.DETAIL)
            repeat(kotlin.math.abs(offset)) {
                composeRule.onRoot().performTouchInput { if (offset < 0) swipeRight() else swipeLeft() }
                composeRule.waitForIdle()
            }
            Thread.sleep(500)
            assertTrue("Failed to capture ${scenario.name}", device.takeScreenshot(File(captures, "${scenario.name}.png")))
            if (scenario.openPage == ExercisePreviewPage.DETAIL && hasPlates) {
                val weight = if (scenario.setType == ExercisePreviewSetType.WEIGHT) "80\u202fkg" else "20\u202fkg"
                val layouts = mutableListOf<TextLayoutResult>()
                val nodes = composeRule.onAllNodesWithText(weight, useUnmergedTree = true)
                val visibleIndex = nodes.fetchSemanticsNodes().indexOfFirst { it.boundsInRoot.left in 0f..device.displayWidth.toFloat() }
                assertTrue("Missing visible weight for ${scenario.name}", visibleIndex >= 0)
                nodes[visibleIndex].performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
                assertTrue("Missing weight layout for ${scenario.name}", layouts.isNotEmpty())
                assertFalse("Weight must fit in ${scenario.name}", layouts.single().hasVisualOverflow)
            }
            if (scenario.openPage == ExercisePreviewPage.DETAIL && scenario.setType == ExercisePreviewSetType.TIMED_DURATION) {
                val startNode = composeRule.onNodeWithContentDescription(instrumentation.targetContext.getString(R.string.set_cd_start))
                if (instrumentation.targetContext.resources.configuration.fontScale > 1f) startNode.performScrollTo()
                val start = startNode.assertIsDisplayed().fetchSemanticsNode().boundsInRoot
                val density = instrumentation.targetContext.resources.displayMetrics.density
                assertTrue("Start needs a 48 dp touch target: $start", start.height >= 48f * density - 1f)
                assertTrue("Start must clear the bottom indicator: $start", start.bottom <= device.displayHeight - 40f * density + 1f)
            }
            if (scenario.openPage == ExercisePreviewPage.EXERCISES) {
                val context = instrumentation.targetContext
                val column = if (hasPlates) R.string.set_label_reps else R.string.components_table_time_only
                for (label in listOf(R.string.components_table_set, column)) {
                    val nodes = composeRule.onAllNodesWithText(context.getString(label))
                    val visibleIndex = nodes.fetchSemanticsNodes().indices.firstOrNull { nodes[it].isDisplayed() } ?: -1
                    assertTrue("Missing visible header ${context.getString(label)} in ${scenario.name}", visibleIndex >= 0)
                    nodes[visibleIndex].assertIsDisplayed()
                }
                if (hasPlates) {
                    fun visibleCenter(text: String): Float {
                        val nodes = composeRule.onAllNodesWithText(text, useUnmergedTree = true)
                        val index = nodes.fetchSemanticsNodes().indices.first { nodes[it].isDisplayed() }
                        return nodes[index].fetchSemanticsNode().boundsInRoot.center.x
                    }
                    val weight = if (scenario.setType == ExercisePreviewSetType.WEIGHT) "80" else "20"
                    val reps = if (scenario.setType == ExercisePreviewSetType.WEIGHT) "8" else "12"
                    assertTrue("Weight header must align with the values", kotlin.math.abs(
                        visibleCenter(context.getString(R.string.set_label_weight_kg)) - visibleCenter(weight)
                    ) <= 4f)
                    assertTrue("Reps header must align with the values", kotlin.math.abs(
                        visibleCenter(context.getString(R.string.set_label_reps)) - visibleCenter(reps)
                    ) <= 4f)
                    assertTrue("Set header must align with the values", kotlin.math.abs(
                        visibleCenter(context.getString(R.string.components_table_set)) - visibleCenter("1")
                    ) <= 4f)
                }
            }
        }
    }

    /**
     * Deterministic visual audit for the live set indicator.
     *
     * The preview fixture registers a real [com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService]
     * timer for the selected snapshots. The service is paused so each snapshot stays frozen at the
     * requested elapsed fraction, but the display and the ring read the same production
     * `TimerUiState` a live set would publish.
     *
     * Expected fractions for a 60s countdown (the preview exercise container also holds one
     * "next exercise" child, so the per-exercise ring divides by two):
     *  - not started: 0.000
     *  - elapsed 15s / remaining 45s: 0.125
     *  - elapsed 35s / remaining 25s: 0.292
     *  - elapsed 45s / remaining 15s: 0.375
     *  - endurance over limit (45s elapsed / 45s target, auto-stop off): 0.500
     */
    @Test
    fun captureTimedSetRunningIndicator() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val device = UiDevice.getInstance(instrumentation)
        val context = instrumentation.targetContext
        val captures = File(
            context.getExternalFilesDir(null),
            "wear-exercise-audit",
        ).apply { mkdirs() }

        val scenarios = listOf(
            ExercisePreviewScenario(
                name = "timed_not_started",
                setType = ExercisePreviewSetType.TIMED_DURATION,
                openPage = ExercisePreviewPage.DETAIL,
            ),
            ExercisePreviewScenario(
                name = "timed_running_early",
                setType = ExercisePreviewSetType.TIMED_DURATION,
                openPage = ExercisePreviewPage.DETAIL,
                timedElapsedMillis = 15_000,
            ),
            ExercisePreviewScenario(
                name = "timed_running",
                setType = ExercisePreviewSetType.TIMED_DURATION,
                openPage = ExercisePreviewPage.DETAIL,
                timedElapsedMillis = 35_000,
            ),
            ExercisePreviewScenario(
                name = "timed_running_late",
                setType = ExercisePreviewSetType.TIMED_DURATION,
                openPage = ExercisePreviewPage.DETAIL,
                timedElapsedMillis = 45_000,
            ),
            ExercisePreviewScenario(
                name = "endurance_over_limit",
                setType = ExercisePreviewSetType.ENDURANCE,
                openPage = ExercisePreviewPage.DETAIL,
                enduranceOverLimit = true,
            ),
        )
        val current = mutableStateOf(scenarios.first())
        composeRule.setContent {
            key(current.value) {
                ExerciseScreenPreviewScenario(current.value, Modifier.fillMaxSize())
            }
        }

        val startDescription = context.getString(R.string.set_cd_start)
        val repeatDescription = context.getString(R.string.set_cd_repeat_set)

        fun capture(scenario: ExercisePreviewScenario): ImageBitmap {
            composeRule.runOnIdle { current.value = scenario }
            composeRule.waitForIdle()
            Thread.sleep(500)
            composeRule.waitForIdle()
            assertTrue(
                "Failed to capture ${scenario.name}",
                device.takeScreenshot(File(captures, "${scenario.name}.png")),
            )
            return composeRule.onRoot().captureToImage()
        }

        fun assertVisibleText(text: String, scenario: String) {
            val matches = composeRule.onAllNodesWithText(text, useUnmergedTree = true)
            val nodes = matches.fetchSemanticsNodes()
            assertTrue("$scenario must contain '$text' but found ${nodes.size}", nodes.isNotEmpty())
            assertTrue(
                "$scenario must display '$text'",
                nodes.indices.any { matches[it].isDisplayed() },
            )
        }

        fun segmentProgress(segmentIndex: Int = 0): Float {
            val node = composeRule
                .onNodeWithTag("exercise_indicator_segment_$segmentIndex", useUnmergedTree = true)
                .fetchSemanticsNode()
            return node.config[SemanticsProperties.ProgressBarRangeInfo].current
        }

        val notStartedImage = capture(scenarios[0])
        assertVisibleText("01:00", scenarios[0].name)
        composeRule.onNodeWithContentDescription(startDescription).assertIsDisplayed()
        composeRule.onAllNodesWithContentDescription(repeatDescription).assertCountEquals(0)
        val notStartedProgress = segmentProgress()
        assertTrue(
            "Unstarted timed set must not fill its segment: $notStartedProgress",
            notStartedProgress <= 0.01f,
        )

        val earlyImage = capture(scenarios[1])
        assertVisibleText("00:45", scenarios[1].name)
        composeRule.onAllNodesWithContentDescription(startDescription).assertCountEquals(0)
        composeRule.onAllNodesWithContentDescription(repeatDescription).assertCountEquals(0)
        val earlyProgress = segmentProgress()
        assertTrue("Early timed fraction out of range: $earlyProgress", earlyProgress in 0.10f..0.16f)

        capture(scenarios[2])
        assertVisibleText("00:25", scenarios[2].name)
        val runningProgress = segmentProgress()
        assertTrue("Running timed fraction out of range: $runningProgress", runningProgress in 0.26f..0.33f)
        val nextSegmentProgress = segmentProgress(segmentIndex = 1)
        assertTrue(
            "Only the current set segment may advance, next segment was $nextSegmentProgress",
            nextSegmentProgress <= 0.01f,
        )
        assertTrue(
            "Timer arc must advance from 45s to 25s remaining: early=$earlyProgress running=$runningProgress",
            runningProgress > earlyProgress + 0.10f,
        )

        val lateImage = capture(scenarios[3])
        assertVisibleText("00:15", scenarios[3].name)
        val lateProgress = segmentProgress()
        assertTrue("Late timed fraction out of range: $lateProgress", lateProgress in 0.34f..0.41f)
        assertTrue(
            "Timer arc must advance from 25s to 15s remaining: running=$runningProgress late=$lateProgress",
            lateProgress > runningProgress + 0.05f,
        )

        val notStartedToLateRingPixels = notStartedImage.ringDifferencePixels(lateImage)
        assertTrue(
            "Running indicator must visibly change the arc pixels (changed=$notStartedToLateRingPixels)",
            notStartedToLateRingPixels > 30,
        )
        val earlyToLateRingPixels = earlyImage.ringDifferencePixels(lateImage)
        assertTrue(
            "Arc pixels must advance between elapsed fractions (changed=$earlyToLateRingPixels)",
            earlyToLateRingPixels > 15,
        )

        capture(scenarios[4])
        assertVisibleText("00:45", scenarios[4].name)
        composeRule.onAllNodesWithContentDescription(startDescription).assertCountEquals(0)
        val enduranceProgress = segmentProgress()
        assertTrue(
            "Over-limit endurance must fill its segment, got $enduranceProgress",
            enduranceProgress in 0.45f..0.55f,
        )
    }
}

/**
 * Number of changed pixels inside the indicator ring band between two composable captures.
 * The centre (timer text and action button) is ignored so the comparison only measures the arc.
 */
private fun ImageBitmap.ringDifferencePixels(other: ImageBitmap): Int {
    val first = asAndroidBitmap()
    val second = other.asAndroidBitmap()
    assertEquals("Ring captures must share a width", first.width, second.width)
    assertEquals("Ring captures must share a height", first.height, second.height)
    val width = first.width
    val height = first.height
    val firstPixels = IntArray(width * height)
    val secondPixels = IntArray(width * height)
    first.getPixels(firstPixels, 0, width, 0, 0, width, height)
    second.getPixels(secondPixels, 0, width, 0, 0, width, height)
    val centerX = width / 2f
    val centerY = height / 2f
    val maxRadius = minOf(width, height) / 2f
    var changed = 0
    for (y in 0 until height) {
        for (x in 0 until width) {
            val dx = x - centerX
            val dy = y - centerY
            val radius = sqrt(dx * dx + dy * dy) / maxRadius
            if (radius < 0.80f || radius > 0.99f) continue
            val index = y * width + x
            val a = firstPixels[index]
            val b = secondPixels[index]
            val delta = abs((a shr 16 and 0xFF) - (b shr 16 and 0xFF)) +
                abs((a shr 8 and 0xFF) - (b shr 8 and 0xFF)) +
                abs((a and 0xFF) - (b and 0xFF))
            if (delta > 48) changed++
        }
    }
    return changed
}
