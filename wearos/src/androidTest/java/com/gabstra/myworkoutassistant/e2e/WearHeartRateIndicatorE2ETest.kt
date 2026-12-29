package com.gabstra.myworkoutassistant.e2e

import android.content.res.Configuration
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.test.assertIsDisplayed
import com.gabstra.myworkoutassistant.composables.HeartRateStatus
import com.gabstra.myworkoutassistant.composables.HrStatusBadge
import java.util.Locale
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.test.click
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performTouchInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class WearHeartRateIndicatorE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    @Test
    fun italianHeartRateBadgeChangesWithZoneAndClears() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val config = Configuration(context.resources.configuration).apply { setLocale(Locale.ITALIAN) }
        val italian = context.createConfigurationContext(config).resources
        val status = mutableStateOf<HeartRateStatus?>(HeartRateStatus.HIGHER_THAN_TARGET)
        composeRule.setContent {
            CompositionLocalProvider(LocalResources provides italian) {
                MyWorkoutAssistantTheme { HrStatusBadge(status.value) }
            }
        }
        for ((state, label) in listOf(
            HeartRateStatus.HIGHER_THAN_TARGET to "Battito alto",
            HeartRateStatus.LOWER_THAN_TARGET to "Battito basso",
            HeartRateStatus.OUT_OF_MAX to "FC max superata"
        )) {
            composeRule.runOnIdle { status.value = state }
            composeRule.onNodeWithText(label).assertIsDisplayed()
            assertLabelFitsRoot(label)
            composeRule.waitForIdle()
            val captures = File(context.getExternalFilesDir(null), "hr-badge").apply { mkdirs() }
            assertTrue(UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
                .takeScreenshot(File(captures, "${state.name}.png")))
        }
        composeRule.runOnIdle { status.value = null }
        composeRule.waitForIdle()
        composeRule.onNodeWithText("FC max superata").assertDoesNotExist()
    }

    @Test
    fun captureTargetRangeLayouts() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val appViewModel = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val bottom = mutableStateOf(false)
        val fontScale = mutableStateOf(1f)
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale.value)) {
                MyWorkoutAssistantTheme {
                    HeartRateCircularChart(
                        modifier = Modifier.fillMaxSize(),
                        appViewModel = appViewModel,
                        hapticsViewModel = haptics,
                        hr = 132,
                        age = 30,
                        measuredMaxHeartRate = 200,
                        restingHeartRate = 60,
                        lowerBoundMaxHRPercent = 50f,
                        upperBoundMaxHRPercent = 100f,
                        bottomPositioned = bottom.value,
                    )
                }
            }
        }
        val captures = File(context.getExternalFilesDir(null), "hr-target-gap").apply { mkdirs() }
        for ((isBottom, scale, name) in listOf(
            Triple(false, 1f, "side-normal.png"),
            Triple(true, 1f, "bottom-normal.png"),
            Triple(true, 1.3f, "bottom-large.png"),
        )) {
            composeRule.runOnIdle { bottom.value = isBottom; fontScale.value = scale }
            composeRule.waitForIdle()
            android.os.SystemClock.sleep(300)
            assertTrue(UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
                .takeScreenshot(File(captures, name)))
        }
    }

    @Test
    fun zoneZeroIsHiddenAndSourceViewSupportsLongPressOnBothLayouts() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val appViewModel = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val bpm = mutableIntStateOf(60)
        val bottom = mutableStateOf(false)
        var sourceChanges = 0
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                HeartRateCircularChart(
                    modifier = Modifier.fillMaxSize(),
                    appViewModel = appViewModel,
                    hapticsViewModel = haptics,
                    hr = bpm.intValue,
                    age = 30,
                    measuredMaxHeartRate = 200,
                    restingHeartRate = 60,
                    lowerBoundMaxHRPercent = null,
                    upperBoundMaxHRPercent = null,
                    bottomPositioned = bottom.value,
                    sourceOverride = HeartRateSource.WATCH_SENSOR,
                    onCycleSource = { sourceChanges++ },
                )
            }
        }
        for (bottomPositioned in listOf(false, true)) {
            composeRule.runOnIdle { bottom.value = bottomPositioned; bpm.intValue = 60 }
            composeRule.onNodeWithText("Z0").assertDoesNotExist()
            composeRule.runOnIdle { bpm.intValue = 132 }
            composeRule.onNodeWithText("Z1").assertDoesNotExist()
            composeRule.onNodeWithText("132\u202fbpm").assertIsDisplayed()
        }
        composeRule.onNodeWithText("132\u202fbpm").performTouchInput { click() }
        composeRule.onNodeWithText("51%").performTouchInput { click() }
        assertLabelFitsRoot("Sensor")
        composeRule.onNodeWithText("Sensor").assertExists().performTouchInput { longClick() }
        composeRule.runOnIdle { assertEquals(1, sourceChanges) }
        composeRule.onNodeWithText("Sensor").assertExists()
    }

    @Test
    fun providerNameStaysInsideRoundScreenForLongLocalizedAndDeviceNames() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val captures = File(context.getExternalFilesDir(null), "hr-provider-visual").apply { mkdirs() }
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        val appViewModel = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val bottom = mutableStateOf(false)
        val fontScale = mutableStateOf(1f)
        val providerLabel = mutableStateOf("Chest HR strap")
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale.value)) {
                MyWorkoutAssistantTheme {
                    HeartRateCircularChart(
                        modifier = Modifier.fillMaxSize(),
                        appViewModel = appViewModel,
                        hapticsViewModel = haptics,
                        hr = 132,
                        age = 30,
                        measuredMaxHeartRate = 200,
                        restingHeartRate = 60,
                        lowerBoundMaxHRPercent = 50f,
                        upperBoundMaxHRPercent = 100f,
                        bottomPositioned = bottom.value,
                        sourceOverride = HeartRateSource.WATCH_SENSOR,
                        sourceLabelOverride = providerLabel.value,
                        onCycleSource = {},
                    )
                }
            }
        }

        for (bottomPositioned in listOf(false, true)) {
            composeRule.runOnIdle {
                bottom.value = bottomPositioned
                fontScale.value = 1f
                providerLabel.value = "Chest HR strap"
            }
            composeRule.waitForIdle()
            if (composeRule.onAllNodes(androidx.compose.ui.test.hasText("132\u202fbpm")).fetchSemanticsNodes().isNotEmpty()) {
                composeRule.onNodeWithText("132\u202fbpm").performTouchInput { click() }
            }
            if (composeRule.onAllNodes(androidx.compose.ui.test.hasText("51%")).fetchSemanticsNodes().isNotEmpty()) {
                composeRule.onNodeWithText("51%").performTouchInput { click() }
            }
            composeRule.onNodeWithText("Chest HR strap").assertExists()
            // The provider readout owns the row; the zone chip must not squeeze it.
            composeRule.onNodeWithText("Z2").assertDoesNotExist()
            assertLabelFitsRoot("Chest HR strap")
            assertTrue(device.takeScreenshot(File(captures, "provider-${if (bottomPositioned) "bottom" else "side"}.png")))

            composeRule.runOnIdle {
                fontScale.value = 1.3f
                providerLabel.value = "Polar H10 8B1C2D3E"
            }
            composeRule.waitForIdle()
            composeRule.onNodeWithText("Polar H10 8B1C2D3E").assertExists()
            assertLabelFitsRoot("Polar H10 8B1C2D3E")
            assertTrue(device.takeScreenshot(File(captures, "polar-large-${if (bottomPositioned) "bottom" else "side"}.png")))
        }
    }

    private fun assertLabelFitsRoot(label: String) {
        val root = composeRule.onRoot().fetchSemanticsNode().boundsInRoot
        val bounds = composeRule.onNodeWithText(label).fetchSemanticsNode().boundsInRoot
        assertTrue("label $label starts outside the screen: $bounds", bounds.left >= root.left)
        assertTrue("label $label ends outside the screen: $bounds", bounds.right <= root.right)
        assertTrue("label $label has no height", bounds.height > 0f)
    }
}
