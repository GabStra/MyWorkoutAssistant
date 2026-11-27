package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.repository.MeasureMessageSensor
import com.gabstra.myworkoutassistant.screens.FreeformHeartRateIndicator
import com.gabstra.myworkoutassistant.services.FreeformHeartRateSampleMapper
import com.gabstra.myworkoutassistant.services.FreeformHeartRateSourceState
import com.gabstra.myworkoutassistant.services.FreeformHeartRateStatus
import com.gabstra.myworkoutassistant.services.FreeformRecordingState
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.services.HeartRateTimeBase
import com.gabstra.myworkoutassistant.services.withHeartRateSourceStateUpdate
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Drives the actual freeform recording indicator composable with deterministic sensor readings.
 * The readings go through the production sample mapper and state reducer before rendering, so this
 * covers the producer -> service state -> ring path without a physical heart-rate sensor.
 */
@RunWith(AndroidJUnit4::class)
class WearFreeformHeartRateIndicatorE2ETest {
    @get:Rule
    val composeRule = createComposeRule()

    @Test
    fun simulatedSamplesDriveRingAndLinkDropClearsRetainedBpm() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val appViewModel = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val heartRateChanges = HeartRateChangeViewModel()
        val watch = FreeformHeartRateSource.WATCH_SENSOR
        val state = mutableStateOf(
            FreeformRecordingState(
                status = FreeformRecordingStatus.RECORDING,
                heartRateSelected = true,
                heartRateSource = watch,
                heartRateSources = setOf(watch),
                heartRateCollecting = true,
                heartRateSourceStates = mapOf(
                    watch to FreeformHeartRateSourceState(
                        source = watch,
                        available = true,
                        collecting = true,
                        status = FreeformHeartRateStatus.PREPARING,
                    ),
                ),
            )
        )

        composeRule.setContent {
            MyWorkoutAssistantTheme {
                FreeformHeartRateIndicator(
                    state = state.value,
                    appViewModel = appViewModel,
                    hapticsViewModel = haptics,
                    heartRateChangeViewModel = heartRateChanges,
                    age = 30,
                    measuredMaxHeartRate = 200,
                    restingHeartRate = 60,
                    onCycleSource = {},
                    modifier = Modifier.fillMaxSize(),
                )
            }
        }

        val disconnected = context.getString(R.string.chart_cd_disconnected)
        composeRule.onNodeWithContentDescription(disconnected).assertExists()

        composeRule.runOnIdle {
            state.value = state.value.publishSimulatedReading(watch, bpm = 142)
        }
        composeRule.onNodeWithContentDescription(disconnected).assertDoesNotExist()
        composeRule.onNodeWithText("142").assertExists()

        composeRule.runOnIdle {
            state.value = state.value.withHeartRateSourceStateUpdate(
                source = watch,
                bpmBySource = state.value.heartRateBpmBySource,
                preferredSource = watch,
            ) { current -> current.copy(status = FreeformHeartRateStatus.DISCONNECTED) }!!
        }
        composeRule.onNodeWithText("142").assertDoesNotExist()
        composeRule.onNodeWithContentDescription(disconnected).assertExists()
    }

    private fun FreeformRecordingState.publishSimulatedReading(
        source: FreeformHeartRateSource,
        bpm: Int,
    ): FreeformRecordingState {
        val reading = MeasureMessageSensor.MeasureData(bpm = bpm)
        assertTrue(FreeformHeartRateSampleMapper.isUsableReading(reading))
        val mapped = FreeformHeartRateSampleMapper.toSample(
            sample = reading,
            source = source,
            timeBase = HeartRateTimeBase(
                epochAtAnchorMs = 1_700_000_000_000L,
                elapsedAtAnchorNanos = 5_000_000_000L,
            ),
            arrivalEpochMs = 1_700_000_010_000L,
            arrivalElapsedNanos = 15_000_000_000L,
            previousElapsedNanos = null,
        )
        assertEquals(bpm.toFloat(), mapped?.x)
        return withHeartRateSourceStateUpdate(
            source = source,
            bpmBySource = heartRateBpmBySource + (source to bpm),
            preferredSource = source,
        ) { current ->
            current.copy(
                available = true,
                collecting = true,
                status = FreeformHeartRateStatus.STREAMING,
                bpm = bpm,
                hasProducedSample = true,
            )
        }!!
    }
}
