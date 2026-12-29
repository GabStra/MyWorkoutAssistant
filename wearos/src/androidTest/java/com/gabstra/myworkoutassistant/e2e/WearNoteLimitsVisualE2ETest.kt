package com.gabstra.myworkoutassistant.e2e

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.TextLayoutResult
import android.content.res.Configuration
import java.util.Locale
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.screens.ExercisePreviewPage
import com.gabstra.myworkoutassistant.screens.ExercisePreviewScenario
import com.gabstra.myworkoutassistant.screens.ExercisePreviewSetType
import com.gabstra.myworkoutassistant.screens.ExerciseScreenPreviewScenario
import com.gabstra.myworkoutassistant.screens.WorkoutPowerCueVisualScenario
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearNoteLimitsVisualE2ETest {
    @get:Rule val composeRule = createComposeRule()
    private val device get() = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
    private val directory get() = File(InstrumentationRegistry.getInstrumentation().targetContext.getExternalFilesDir(null), "note-limits").apply { mkdirs() }

    @Test fun shortCueAt26Characters() {
        val cue = "Keep a steady 90 rpm pace."
        assertEquals(26, cue.length)
        composeRule.setContent { WorkoutPowerCueVisualScenario(showCue = true, cueText = cue) }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.waitForIdle()
        assertTrue(device.takeScreenshot(File(directory, "cue-26.png")))
    }

    @Test fun shortCueWideCharactersAt26() {
        val cue = "@@@@@@ @@@@@@ @@@@@@ @@@@@"
        assertEquals(26, cue.length)
        composeRule.setContent { WorkoutPowerCueVisualScenario(showCue = true, cueText = cue) }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.waitForIdle()
        assertTrue(device.takeScreenshot(File(directory, "cue-26-wide.png")))
    }

    private fun captureExerciseCue(type: ExercisePreviewSetType, file: String, cueText: String = "Keep a steady 90 rpm pace.") {
        composeRule.setContent {
            ExerciseScreenPreviewScenario(ExercisePreviewScenario("cue_$file", type,
                previewShortCue = cueText, timedElapsedMillis = if (type == ExercisePreviewSetType.TIMED_DURATION) 35_000 else null,
                previewRunTracker = if (type == ExercisePreviewSetType.RUNNING) com.gabstra.myworkoutassistant.services.RunningTrackingState(running = true, elapsedTimeMillis = 300_000, distanceMeters = 1_000.0, locationAvailable = true) else null))
        }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.waitForIdle()
        val bannerLayouts = mutableListOf<TextLayoutResult>()
        composeRule.onNodeWithTag("workout-cue-banner")
            .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(bannerLayouts) }
        assertTrue("Banner text clipped or missing", bannerLayouts.single().let {
            it.layoutInput.text.text == cueText && !it.hasVisualOverflow
        })
        if (type == ExercisePreviewSetType.RUNNING) {
            if (cueText == "Keep a steady 90 rpm pace.") {
                val pieces = composeRule.onAllNodesWithText("rpm", substring = true).fetchSemanticsNodes()
                assertTrue("Cue must retain rpm in a visible line: $pieces", pieces.isNotEmpty())
                val layouts = mutableListOf<TextLayoutResult>()
                composeRule.onNodeWithText("rpm", substring = true)
                    .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
                assertTrue("Cue line clips its text: ${layouts.map { "${it.layoutInput.text} size=${it.size} overflow=${it.hasVisualOverflow}" }}", layouts.isNotEmpty() && layouts.none { it.hasVisualOverflow })
            }
            composeRule.onNodeWithText("3.11\u202fmi").assertIsDisplayed()
            val goal = composeRule.onNodeWithText("3.11\u202fmi").fetchSemanticsNode().boundsInRoot
            val elapsed = composeRule.onNodeWithText("05:00").fetchSemanticsNode().boundsInRoot
            val distance = composeRule.onNodeWithText("0.62\u202fmi").fetchSemanticsNode().boundsInRoot
            val pace = composeRule.onNodeWithText("08:03/mi").fetchSemanticsNode().boundsInRoot
            assertTrue("Running metrics overlap elapsed time", distance.top >= elapsed.bottom && pace.top >= elapsed.bottom)
            assertTrue("Running goal overlaps metrics", goal.top >= distance.bottom && goal.top >= pace.bottom)
        }
        if (type == ExercisePreviewSetType.WEIGHT || type == ExercisePreviewSetType.BODY_WEIGHT) {
            composeRule.onNodeWithText("TARGET REPS", substring = true).assertIsDisplayed()
            val targetNode = composeRule.onNodeWithText("TARGET REPS", substring = true).fetchSemanticsNode()
            val target = targetNode.boundsInRoot
            val viewport = composeRule.onNodeWithTag("strength-content-scroll").fetchSemanticsNode().boundsInRoot
            val targetCoordinates = targetNode.layoutInfo.coordinates!!
            val targetBottom = targetCoordinates.positionInRoot().y + targetCoordinates.size.height
            assertTrue("Rep target clipped by viewport: bottom=$targetBottom / $viewport", targetBottom <= viewport.bottom)
            val load = composeRule.onAllNodesWithText(if (type == ExercisePreviewSetType.WEIGHT) "80\u202fkg" else "20\u202fkg")
                .fetchSemanticsNodes().first { it.boundsInRoot.left in 0f..396f }.boundsInRoot
            assertTrue("Rep target overlaps load: $target / $load", target.top >= load.bottom)
        }
        assertTrue(device.takeScreenshot(File(directory, file)))
        composeRule.mainClock.advanceTimeBy(5_100)
        composeRule.onNodeWithTag("workout-cue-banner").assertDoesNotExist()
    }

    @Test fun weightCue() = captureExerciseCue(ExercisePreviewSetType.WEIGHT, "cue-weight.png")
    @Test fun weightShortCue() = captureExerciseCue(ExercisePreviewSetType.WEIGHT, "cue-weight-short.png", "Relax")
    @Test fun weightLongCue() = captureExerciseCue(ExercisePreviewSetType.WEIGHT, "cue-weight-long.png", "Keep a steady, controlled rhythm throughout.")
    @Test fun bodyWeightCue() = captureExerciseCue(ExercisePreviewSetType.BODY_WEIGHT, "cue-bodyweight.png")
    @Test fun bodyWeightLongCue() = captureExerciseCue(ExercisePreviewSetType.BODY_WEIGHT, "cue-bodyweight-long.png", "Keep a steady, controlled rhythm throughout.")
    private fun targetWithoutCue(type: ExercisePreviewSetType, file: String) {
        composeRule.setContent { ExerciseScreenPreviewScenario(ExercisePreviewScenario("no_cue_$file", type)) }
        val target = composeRule.onNodeWithText("TARGET REPS", substring = true).fetchSemanticsNode()
        val viewport = composeRule.onNodeWithTag("strength-content-scroll").fetchSemanticsNode().boundsInRoot
        val coordinates = target.layoutInfo.coordinates
        assertTrue("Rep target clipped by viewport", coordinates.positionInRoot().y + coordinates.size.height <= viewport.bottom)
        assertTrue(device.takeScreenshot(File(directory, file)))
    }
    @Test fun weightWithoutCue() = targetWithoutCue(ExercisePreviewSetType.WEIGHT, "weight-no-cue.png")
    @Test fun bodyWeightWithoutCue() = targetWithoutCue(ExercisePreviewSetType.BODY_WEIGHT, "bodyweight-no-cue.png")
    private fun editWeightUsesCompactWholeWeights(type: ExercisePreviewSetType, initial: String, next: String) {
        composeRule.setContent { ExerciseScreenPreviewScenario(ExercisePreviewScenario("edit_$type", type)) }
        composeRule.onNodeWithContentDescription("Weight value: $initial", substring = true)
            .performTouchInput { longClick() }
        composeRule.onNode(hasText("$initial\u202fkg") and hasAnyAncestor(isDialog()), useUnmergedTree = true).assertIsDisplayed()
        composeRule.onNodeWithContentDescription("Add").performClick()
        composeRule.onNode(hasText("$next\u202fkg") and hasAnyAncestor(isDialog()), useUnmergedTree = true).assertIsDisplayed()
        captureLoadEditor(type)
    }

    private fun captureLoadEditor(type: ExercisePreviewSetType) {
        // Compose idleness does not include the platform dialog enter animation.
        android.os.SystemClock.sleep(500)
        assertTrue(device.takeScreenshot(File(directory, "weight-edit-$type.png")))
    }

    private fun editPairedLoad(type: ExercisePreviewSetType) {
        composeRule.setContent {
            ExerciseScreenPreviewScenario(
                ExercisePreviewScenario(
                    "paired_load", type, pairedLoad = true,
                    weightedEffort = type == ExercisePreviewSetType.ENDURANCE,
                )
            )
        }
        composeRule.onNodeWithText("10\u202fkg × 2", useUnmergedTree = true)
            .assertIsDisplayed().performTouchInput { longClick() }
        composeRule.onNodeWithContentDescription("Add").performClick()
        composeRule.onNodeWithText("12\u202fkg × 2", useUnmergedTree = true).assertIsDisplayed()
        composeRule.waitForIdle()
        captureLoadEditor(type)
    }

    @Test fun timedLoadEditor() = editPairedLoad(ExercisePreviewSetType.TIMED_DURATION)
    @Test fun enduranceLoadEditor() = editPairedLoad(ExercisePreviewSetType.ENDURANCE)

    @Test fun weightEditingUsesCompactWholeWeights() = editWeightUsesCompactWholeWeights(ExercisePreviewSetType.WEIGHT, "80", "85")
    @Test fun bodyWeightEditingUsesCompactWholeWeights() = editWeightUsesCompactWholeWeights(ExercisePreviewSetType.BODY_WEIGHT, "20", "25")
    @Test fun largerScreenKeepsStrengthValuesLargeWithCue() {
        if (device.displayWidth < 430) return
        val showCue = mutableStateOf(false)
        composeRule.setContent {
            key(showCue.value) {
                ExerciseScreenPreviewScenario(ExercisePreviewScenario("adaptive_strength", ExercisePreviewSetType.WEIGHT,
                    previewShortCue = if (showCue.value) "Keep a steady 90 rpm pace." else null))
            }
        }
        fun valueHeight() = composeRule.onAllNodesWithText("80\u202fkg").fetchSemanticsNodes()
            .first { it.boundsInRoot.left in 0f..device.displayWidth.toFloat() }.layoutInfo.coordinates.size.height
        val withoutCue = valueHeight()
        composeRule.runOnIdle { showCue.value = true }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.waitForIdle()
        assertTrue("Strength value shrank despite available space: $withoutCue vs ${valueHeight()}", valueHeight() >= withoutCue - 1)
    }
    @Test fun italianTargetIsNotClipped() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val config = Configuration(context.resources.configuration).apply { setLocale(Locale.ITALIAN) }
        val localized = context.createConfigurationContext(config)
        composeRule.setContent {
            CompositionLocalProvider(LocalContext provides localized, LocalConfiguration provides config) {
                ExerciseScreenPreviewScenario(ExercisePreviewScenario("italian_target", ExercisePreviewSetType.WEIGHT))
            }
        }
        val results = mutableListOf<TextLayoutResult>()
        val target = composeRule.onNodeWithText("RIP. OBIETTIVO", substring = true)
        target
            .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { action -> action(results) }
        assertTrue("Italian rep target is clipped", results.isNotEmpty() && results.none { it.hasVisualOverflow })
        val screenWidth = device.displayWidth.toFloat()
        val bounds = target.fetchSemanticsNode().boundsInRoot
        assertTrue("Italian target reaches the round edge: $bounds", bounds.left >= screenWidth * .17f && bounds.right <= screenWidth * .83f)
        assertTrue(device.takeScreenshot(File(directory, "weight-italian.png")))
    }
    @Test fun timedCueDefault() = captureExerciseCue(ExercisePreviewSetType.TIMED_DURATION, "cue-timed-default.png")
    @Test fun timedLongCue() = captureExerciseCue(ExercisePreviewSetType.TIMED_DURATION, "cue-timed-long.png", "Keep a steady, controlled rhythm throughout.")
    @Test fun enduranceCue() = captureExerciseCue(ExercisePreviewSetType.ENDURANCE, "cue-endurance.png")
    @Test fun runningCue() = captureExerciseCue(ExercisePreviewSetType.RUNNING, "cue-running.png")
    @Test fun runningLongCue() = captureExerciseCue(ExercisePreviewSetType.RUNNING, "cue-running-long.png", "Keep a steady, controlled rhythm throughout.")

    @Test fun runningReadyHidesGoalAndCue() {
        composeRule.setContent {
            ExerciseScreenPreviewScenario(ExercisePreviewScenario("run_ready", ExercisePreviewSetType.RUNNING,
                previewShortCue = "Keep a steady 90 rpm pace."))
        }
        composeRule.onNodeWithContentDescription("Start run").assertIsDisplayed()
        composeRule.onNodeWithTag("workout-cue-banner").assertDoesNotExist()
        composeRule.onNodeWithText("3.11\u202fmi").assertDoesNotExist()
        composeRule.waitForIdle()
        assertTrue(device.takeScreenshot(File(directory, "run-ready.png")))
    }

    @Test fun captureFullNoteAt500Characters() {
        val sentence = "Keep a steady cadence. Relax your shoulders and breathe naturally. "
        val note = (sentence.repeat(11)).take(492) + " ENDNOTE"
        assertEquals(500, note.length)
        composeRule.setContent {
            ExerciseScreenPreviewScenario(ExercisePreviewScenario("full_note", ExercisePreviewSetType.TIMED_DURATION,
                includeTitledLinesPage = true, previewNotes = note, openPage = ExercisePreviewPage.DETAIL),
                includeWorkoutHeader = true)
        }
        composeRule.waitForIdle()
        composeRule.onNodeWithTag("exercise-horizontal-pager").performTouchInput { swipeRight() }
        device.waitForIdle()
        composeRule.onNodeWithContentDescription("set timer").assertIsDisplayed()
        composeRule.onNodeWithText("Notes").assertIsDisplayed()
        composeRule.waitForIdle()
        assertTrue(device.takeScreenshot(File(directory, "full-note-top.png")))
        repeat(8) {
            composeRule.onNodeWithTag("exercise-notes-scroll").performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, 400f) }
            composeRule.waitForIdle()
        }
        composeRule.onNodeWithText("ENDNOTE", substring = true).assertIsDisplayed()
        assertTrue(device.takeScreenshot(File(directory, "full-note-bottom.png")))
    }
}
