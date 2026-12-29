package com.gabstra.myworkoutassistant.e2e

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.swipeDown
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.test.swipe
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.screens.WorkoutPowerCueVisualScenario
import java.io.File
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearPowerCueVisualE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test
    fun cueFollowsShortVerticalSwipeAndHorizontalPageChange() {
        var showCue by mutableStateOf(false)
        composeRule.setContent { WorkoutPowerCueVisualScenario(showCue, cueText = "Relax shoulders") }
        composeRule.onNodeWithTag("exercise-vertical-pager").performTouchInput {
            swipe(center, center.copy(y = height * 0.30f), durationMillis = 450)
        }
        composeRule.onNodeWithContentDescription("set timer").assertIsDisplayed()
        composeRule.runOnIdle { showCue = true }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.onNodeWithTag("exercise-vertical-pager").performTouchInput { swipeDown() }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.onNodeWithTag("exercise-horizontal-pager").performTouchInput { swipeRight() }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.runOnIdle { showCue = false }
        composeRule.onNodeWithTag("workout-cue-banner").assertDoesNotExist()
    }

    @Test
    fun capturePowerAndTimedCueOnWorkoutScreen() {
        var showCue by mutableStateOf(false)
        var italian by mutableStateOf(false)
        composeRule.setContent { WorkoutPowerCueVisualScenario(showCue, italian) }
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val directory = File(instrumentation.targetContext.getExternalFilesDir(null), "power-cue-visual").apply { mkdirs() }
        val device = UiDevice.getInstance(instrumentation)
        composeRule.waitForIdle()
        composeRule.onNodeWithContentDescription("set timer").assertDoesNotExist()
        fun timerBounds() = composeRule.onNodeWithText("00:25").fetchSemanticsNode().boundsInRoot
        val initialTimer = timerBounds()
        composeRule.runOnIdle { showCue = true }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        assertTrue("Banner moved timer", timerBounds() == initialTimer)
        assertTrue(device.takeScreenshot(File(directory, "cue.png")))
        composeRule.onNodeWithTag("exercise-vertical-pager").performTouchInput { swipeUp() }
        composeRule.waitForIdle()
        composeRule.onNodeWithTag("cycling-power-overlay").assertIsDisplayed()
        composeRule.onNodeWithContentDescription("set timer").assertIsDisplayed()
        assertTrue(device.takeScreenshot(File(directory, "power.png")))
        composeRule.onNodeWithTag("exercise-vertical-pager").performTouchInput { swipeDown() }
        composeRule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        composeRule.onNodeWithContentDescription("set timer").assertDoesNotExist()
        composeRule.runOnIdle { showCue = false; italian = true }
        composeRule.onNodeWithTag("workout-cue-banner").assertDoesNotExist()
        assertTrue("Dismissing banner moved timer", timerBounds() == initialTimer)
        composeRule.onNodeWithTag("exercise-vertical-pager").performTouchInput { swipeUp() }
        composeRule.waitForIdle()
        composeRule.onNodeWithTag("cycling-power-overlay").assertIsDisplayed()
        assertTrue(device.takeScreenshot(File(directory, "power-it.png")))
    }
}
