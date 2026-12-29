package com.gabstra.myworkoutassistant.e2e

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.longClick
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.screens.CyclingPowerPickerContent
import com.gabstra.myworkoutassistant.screens.CyclingPowerConnectingContent
import com.gabstra.myworkoutassistant.screens.WorkoutCyclingPowerPage
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CyclingPowerPickerE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test fun longPressPowerChangesDisplayMode() {
        composeRule.setContent {
            var mode by remember { mutableIntStateOf(0) }
            MyWorkoutAssistantTheme {
                WorkoutCyclingPowerPage(watts = 185, cadence = "90", left = "49", right = "51", statusText = "",
                    targetText = null, displayLabel = if (mode == 0) "3S POWER" else "INSTANT POWER",
                    onChangeDisplayMode = { mode++ })
            }
        }
        composeRule.onNodeWithText("185\u202fW", useUnmergedTree = true).performTouchInput { longClick() }
        composeRule.onNodeWithText("INSTANT POWER", useUnmergedTree = true).assertIsDisplayed()
    }

    @Test fun disconnectedPowerUsesSensorOffIcon() {
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                WorkoutCyclingPowerPage(watts = null, cadence = "—", left = "—", right = "—",
                    statusText = "Disconnected", targetText = null, sensorDisconnected = true)
            }
        }
        composeRule.onNodeWithTag("cycling-power-disconnected", useUnmergedTree = true).assertIsDisplayed()
        composeRule.onNodeWithText("Disconnected").assertDoesNotExist()
    }

    @Test fun animatedSearchCanBeDismissed() {
        var dismissed = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                CyclingPowerPickerContent(emptyList(), CyclingPowerStatus.SCANNING,
                    onScan = {}, onSelect = {}, onDismiss = { dismissed = true })
            }
        }
        composeRule.onNodeWithText(InstrumentationRegistry.getInstrumentation().targetContext.getString(R.string.wear_power_pick_skip)).assertIsDisplayed().performClick()
        composeRule.runOnIdle { assertEquals(true, dismissed) }
    }

    @Test fun animatedConnectionCanBeDismissed() {
        var dismissed = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                CyclingPowerConnectingContent(CyclingPowerStatus.FAILED, onDismiss = { dismissed = true })
            }
        }
        composeRule.onNodeWithText(InstrumentationRegistry.getInstrumentation().targetContext.getString(R.string.wear_skip)).assertIsDisplayed().performClick()
        composeRule.runOnIdle { assertEquals(true, dismissed) }
    }

    @Test fun selectedDiscoveredPedalIsReturned() {
        val pedal = CyclingPowerDevice("AA:BB:CC:DD:EE:FF", "Assioma DUO")
        var selected: CyclingPowerDevice? = null
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                CyclingPowerPickerContent(listOf(pedal), CyclingPowerStatus.SCANNING,
                    onScan = {}, onSelect = { selected = it }, onDismiss = {})
            }
        }
        composeRule.onNodeWithTag("cyclingPowerPicker").assertIsDisplayed()
        composeRule.onNodeWithText("Assioma DUO").performScrollTo().assertIsDisplayed().performClick()
        composeRule.runOnIdle { assertEquals(pedal, selected) }
    }
}
