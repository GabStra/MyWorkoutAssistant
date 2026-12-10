package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.graphics.asAndroidBitmap
import android.graphics.Bitmap
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.composables.ProgressionInfo
import com.gabstra.myworkoutassistant.composables.ProgressionSectionContent
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.screens.FreeformRecordingStatusPage
import com.gabstra.myworkoutassistant.screens.StructuredWorkoutRecap
import com.gabstra.myworkoutassistant.screens.WorkoutCompleteScreenContent
import com.gabstra.myworkoutassistant.services.FreeformHeartRateSourceState
import com.gabstra.myworkoutassistant.services.FreeformHeartRateStatus
import com.gabstra.myworkoutassistant.services.FreeformRecordingState
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class WearRecordingRecapLayoutE2ETest {
    @get:Rule val composeRule = createComposeRule()

    private fun capture(name: String) {
        composeRule.waitForIdle()
        android.os.SystemClock.sleep(300)
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val folder = File(context.getExternalFilesDir(null), "recording-recap-layout").apply { mkdirs() }
        File(folder, name).outputStream().use { output ->
            assertTrue(composeRule.onRoot().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, output))
        }
    }

    @Test fun freeformRecordingAndSavedRecapOnRoundScreen() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val scale = mutableFloatStateOf(1f)
        val saved = androidx.compose.runtime.mutableStateOf(false)
        var closeClicks = 0
        val source = FreeformHeartRateSource.WATCH_SENSOR
        val sourceState = FreeformHeartRateSourceState(source, available = true, collecting = true,
            status = FreeformHeartRateStatus.STREAMING, bpm = 132, hasProducedSample = true)
        val session = MotionCaptureSessionEntity(
            id = UUID.randomUUID(), workoutId = UUID.randomUUID(), workoutHistoryId = null,
            status = "COMPLETED", startedAtEpochMs = 100_000L, endedAtEpochMs = 700_000L,
            deviceManufacturer = "Test", deviceModel = "Watch 4", deviceName = "Watch",
            appVersion = "test", sessionDirectoryName = "test", exerciseCandidatesJson = "[]",
            sensorConfigJson = MotionCaptureJson.sensorConfigToJson(
                MotionCaptureSensorConfig(
                    freeform = true,
                    runSummary = MotionCaptureRunSummary(
                        totalDistanceMeters = 1234.0,
                        durationMillis = 600_000L,
                        movingDurationMillis = 600_000L,
                        movingDistanceMeters = 1234.0,
                    ),
                    freeformCaloriesKcal = 85,
                ),
            ),
        )
        val appViewModel = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val heartRate = HeartRateChangeViewModel()
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, scale.floatValue)) {
                MyWorkoutAssistantTheme {
                    val active = !saved.value
                    FreeformRecordingStatusPage(
                        extraHeaderSpace = 0.dp,
                        state = if (active) FreeformRecordingState(
                            status = FreeformRecordingStatus.RECORDING, startedAtEpochMs = 100_000L,
                            runningGpsEnabled = true, runDistanceMeters = 1234.0,
                            runMovingDurationMillis = 600_000L, runMovingDistanceMeters = 1234.0,
                            calorieEstimateAvailable = true, caloriesKcal = 85, caloriesPerMinute = 8,
                            heartRateSelected = true, heartRateSource = source,
                            heartRateSourceStates = mapOf(source to sourceState),
                        ) else FreeformRecordingState(status = FreeformRecordingStatus.SAVED),
                        savedSession = if (active) null else session, nowEpochMs = 700_000L,
                        distanceUnit = DistanceUnit.KILOMETERS, showCalories = true,
                        heartRateStatusText = null, showHeartRateOverlay = active,
                        heartRateOverlay = if (active) ({ HeartRateCircularChart(
                            modifier = Modifier.fillMaxSize(), appViewModel = appViewModel,
                            hapticsViewModel = haptics, heartRateChangeViewModel = heartRate,
                            hr = 132, age = 30, measuredMaxHeartRate = 200, restingHeartRate = 60,
                            lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
                            bottomPositioned = true,
                        ) }) else null,
                        onStartClick = {}, onStopClick = {}, onCloseClick = { closeClicks++ },
                    )
                }
            }
        }
        val screenBounds = composeRule.onRoot().fetchSemanticsNode().boundsInRoot
        val indicatorBounds = composeRule.onNodeWithTag("freeformVerticalPageIndicator").fetchSemanticsNode().boundsInRoot
        assertTrue("Vertical page indicator must be centered on the watch face",
            kotlin.math.abs(screenBounds.center.y - indicatorBounds.center.y) <= 1f)
        capture("freeform-recording.png")
        composeRule.runOnIdle { scale.floatValue = 1.3f }
        capture("freeform-recording-large-text.png")
        composeRule.runOnIdle { scale.floatValue = 1f }
        composeRule.onNodeWithTag("freeformVerticalPager").performTouchInput { swipeUp() }
        capture("freeform-recording-scrolled.png")
        composeRule.runOnIdle { scale.floatValue = 1.3f }
        composeRule.onNodeWithText("08:06").assertIsDisplayed()
        capture("freeform-running-large-text.png")
        composeRule.runOnIdle { scale.floatValue = 1f }
        composeRule.onNodeWithText("08:06").assertIsDisplayed()
        composeRule.onNodeWithText("132").assertIsDisplayed()
        // The live readout must be moving pace, never the legacy total-duration average pace.
        composeRule.onNodeWithText(
            context.getString(com.gabstra.myworkoutassistant.R.string.run_label_avg_pace, "km"),
        ).assertDoesNotExist()
        capture("freeform-recording-pace.png")
        composeRule.runOnIdle { saved.value = true }
        capture("freeform-recap.png")
        composeRule.onNodeWithTag("freeformStatsList").performTouchInput { swipeUp(startY = centerY + 45f, endY = centerY - 45f) }
        capture("freeform-recap-scrolled.png")
        composeRule.onNodeWithTag("freeformStatsList").performTouchInput { swipeUp(startY = centerY + 45f, endY = centerY - 45f) }
        capture("freeform-recap-calories.png")
        composeRule.runOnIdle { scale.floatValue = 1.3f }
        capture("freeform-recap-large-text.png")
        composeRule.onNodeWithTag("freeformRecapDone").performScrollTo()
        composeRule.onNodeWithTag("freeformStatsList").performTouchInput { swipeUp() }
        capture("freeform-recap-done.png")
        composeRule.onNodeWithTag("freeformRecapDone").assertIsDisplayed().performClick()
        composeRule.waitForIdle()
        assertTrue("Saved recap must remain closeable after scrolling", closeClicks == 1)
    }

    @Test fun interruptedFreeformRecapWithoutDataRemainsCloseable() {
        var closeClicks = 0
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                FreeformRecordingStatusPage(
                    extraHeaderSpace = 0.dp,
                    state = FreeformRecordingState(status = FreeformRecordingStatus.SAVED,
                        failure = com.gabstra.myworkoutassistant.services.FreeformRecordingFailure.INTERRUPTED),
                    savedSession = null, savedSessionResolved = true, nowEpochMs = 0L,
                    distanceUnit = DistanceUnit.KILOMETERS, showCalories = false,
                    heartRateStatusText = null, showHeartRateOverlay = false, heartRateOverlay = null,
                    onStartClick = {}, onStopClick = {}, onCloseClick = { closeClicks++ },
                )
            }
        }
        composeRule.onNodeWithText(context.getString(
            com.gabstra.myworkoutassistant.R.string.freeform_recording_interrupted_title)).assertIsDisplayed()
        composeRule.onNodeWithTag("freeformRecapDone").performScrollTo()
        composeRule.onNodeWithTag("freeformStatsList").performTouchInput { swipeUp() }
        composeRule.onNodeWithTag("freeformRecapDone").performClick()
        composeRule.waitForIdle()
        assertTrue("Interrupted recap must remain closeable", closeClicks == 1)
    }

    @Test fun freeformPagesKeepRunningAndSensorStatusReachable() {
        val scale = mutableFloatStateOf(1f)
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, scale.floatValue)) {
            MyWorkoutAssistantTheme {
                FreeformRecordingStatusPage(
                    extraHeaderSpace = 0.dp,
                    state = FreeformRecordingState(
                        status = FreeformRecordingStatus.RECORDING, startedAtEpochMs = 100_000L,
                        runningGpsEnabled = true, runDistanceMeters = 1234.0,
                        runMovingDurationMillis = 600_000L, runMovingDistanceMeters = 1234.0,
                        heartRateSelected = true, cyclingPowerSelected = true,
                    ),
                    savedSession = null, nowEpochMs = 700_000L,
                    distanceUnit = DistanceUnit.KILOMETERS, showCalories = false,
                    heartRateStatusText = "Sensor reconnecting", showHeartRateOverlay = true,
                    heartRateOverlay = null, onStartClick = {}, onStopClick = {}, onCloseClick = {},
                )
            }
            }
        }
        composeRule.onNodeWithTag("freeformVerticalPager").performTouchInput { swipeUp() }
        composeRule.onNodeWithText("08:06").assertIsDisplayed()
        composeRule.onNodeWithTag("freeformSecondaryElapsed_RUNNING").assertIsDisplayed()
        composeRule.onNodeWithTag("freeformVerticalPager").performTouchInput { swipeUp() }
        composeRule.onNodeWithText("Sensor reconnecting").assertIsDisplayed()
        composeRule.onNodeWithText("200 W").assertDoesNotExist()
    }

    @Test fun structuredWorkoutRecapOnRoundScreen() {
        val showProgression = androidx.compose.runtime.mutableStateOf(false)
        val scale = mutableFloatStateOf(1f)
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, scale.floatValue)) {
                MyWorkoutAssistantTheme {
                    WorkoutCompleteScreenContent(
                    workoutName = "Test Workout", progressionDataCalculated = true,
                    progressionIsEmpty = !showProgression.value,
                    recap = StructuredWorkoutRecap(3600, 250, 5234.0, 132),
                    distanceUnit = DistanceUnit.KILOMETERS,
                    persistenceSettledAndVerified = true,
                    onDoneClick = {}, progressionContent = {
                        ProgressionSectionContent(
                            inline = true, showHeader = false,
                            progressionData = listOf(ProgressionInfo("Bench Press", Ternary.ABOVE)),
                        )
                    },
                    )
                }
            }
        }
        capture("workout-recap.png")
        composeRule.onNodeWithTag("workoutRecapStats").performTouchInput { swipeUp(startY = centerY + 20f, endY = centerY - 20f) }
        capture("workout-recap-scrolled.png")
        composeRule.runOnIdle { showProgression.value = true }
        capture("workout-recap-before-progression.png")
        composeRule.onNodeWithTag("workoutCompletionPrimaryAction").performScrollTo()
        composeRule.onNodeWithTag("workoutRecapStats").performTouchInput { swipeUp() }
        capture("workout-recap-action.png")
        composeRule.onNodeWithText("Next").performClick()
        capture("workout-recap-with-progression.png")
        composeRule.runOnIdle { scale.floatValue = 1.3f; showProgression.value = false }
        capture("workout-recap-large-text.png")
        composeRule.runOnIdle { showProgression.value = true }
        capture("workout-progression-large-text.png")
    }

    @Test fun longComparisonScrollsThroughAllExercisesToDone() {
        var doneClicks = 0
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                Box(modifier = Modifier.size(198.dp).clipToBounds()) {
                    WorkoutCompleteScreenContent(
                        workoutName = "Strength", progressionDataCalculated = true,
                        progressionIsEmpty = false, persistenceSettledAndVerified = true,
                        onDoneClick = { doneClicks++ }, progressionContent = {
                            ProgressionSectionContent(
                                inline = true, showHeader = false,
                                progressionData = (1..12).map { ProgressionInfo("Exercise $it", Ternary.ABOVE) },
                            )
                        },
                    )
                }
            }
        }
        composeRule.onNodeWithText("Exercise 12").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithTag("workoutComparisonHeader").assertIsDisplayed()
        composeRule.onNodeWithTag("workoutCompletionPrimaryAction").performScrollTo()
        composeRule.onNodeWithTag("workoutRecapStats").performTouchInput { swipeUp() }
        composeRule.onNodeWithTag("workoutComparisonHeader").assertIsDisplayed()
        capture("workout-long-comparison-end.png")
        composeRule.onNodeWithTag("workoutCompletionPrimaryAction").performClick()
        composeRule.waitForIdle()
        assertTrue("Done must remain reachable after a long comparison", doneClicks == 1)
    }

    @Test fun completionWaitsForPendingProgressionAndKeepsExplicitFallback() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val fallbackAvailable = androidx.compose.runtime.mutableStateOf(false)
        var doneClicks = 0

        composeRule.setContent {
            MyWorkoutAssistantTheme {
                WorkoutCompleteScreenContent(
                    workoutName = "Pending Progression",
                    progressionDataCalculated = false,
                    progressionIsEmpty = false,
                    progressionFallbackAvailable = fallbackAvailable.value,
                    recap = StructuredWorkoutRecap(1800, 120, null, 128),
                    distanceUnit = DistanceUnit.KILOMETERS,
                    persistenceSettledAndVerified = true,
                    onDoneClick = { doneClicks++ },
                    progressionContent = {},
                )
            }
        }

        composeRule.onNodeWithTag("workoutCompletionPrimaryAction").performScrollTo()
        composeRule.onNodeWithText(context.getString(com.gabstra.myworkoutassistant.R.string.wear_completion_loading_comparison))
            .assertIsDisplayed()
            .assertIsNotEnabled()
        composeRule.onNodeWithText(context.getString(com.gabstra.myworkoutassistant.R.string.wear_done))
            .assertDoesNotExist()
        assertTrue(doneClicks == 0)

        composeRule.runOnIdle { fallbackAvailable.value = true }

        composeRule.onNodeWithText(context.getString(com.gabstra.myworkoutassistant.R.string.wear_completion_skip_comparison))
            .assertIsDisplayed()
            .assertIsEnabled()
            .performClick()
        composeRule.waitForIdle()
        assertTrue("Fallback must leave the completion screen", doneClicks == 1)
    }

    @Test fun unconfirmedSaveOffersRetryAndNeverAnExit() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val retryAvailable = androidx.compose.runtime.mutableStateOf(false)
        var doneClicks = 0
        var retryClicks = 0

        composeRule.setContent {
            MyWorkoutAssistantTheme {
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

        composeRule.onNodeWithTag("workoutCompletionStatus")
            .assertIsDisplayed()
        composeRule.onNodeWithTag("workoutCompletionPrimaryAction")
            .assertIsNotEnabled()
        composeRule.onNodeWithText(context.getString(com.gabstra.myworkoutassistant.R.string.wear_completion_retry_save))
            .assertDoesNotExist()
        assertTrue(doneClicks == 0)

        composeRule.runOnIdle { retryAvailable.value = true }

        composeRule.onNodeWithText(context.getString(com.gabstra.myworkoutassistant.R.string.wear_completion_retry_save))
            .assertIsDisplayed()
            .assertIsEnabled()
            .assertHasClickAction()
            .performClick()
        composeRule.waitForIdle()
        assertTrue("Retry must not leave the completion screen", doneClicks == 0)
        assertTrue("Retry must request another idempotent completion push", retryClicks == 1)
    }

    @Test fun verifiedPersistenceWithoutARecapStillOffersAnExit() {
        var doneClicks = 0

        composeRule.setContent {
            MyWorkoutAssistantTheme {
                WorkoutCompleteScreenContent(
                    workoutName = "Saved Session",
                    progressionDataCalculated = true,
                    progressionIsEmpty = false,
                    recap = null,
                    persistenceSettledAndVerified = true,
                    onDoneClick = { doneClicks++ },
                    progressionContent = {},
                )
            }
        }

        composeRule.onNodeWithTag("workoutCompletionPrimaryAction")
            .assertIsDisplayed()
            .assertIsEnabled()
            .performClick()
        composeRule.waitForIdle()
        assertTrue("A verified session must be closeable", doneClicks == 1)
    }

    @Test fun longRecapScrollsToExitOnSmallWatch4() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        var doneClicks = 0

        composeRule.setContent {
            MyWorkoutAssistantTheme {
                Box(modifier = Modifier.size(198.dp).clipToBounds()) {
                    WorkoutCompleteScreenContent(
                        workoutName = "Full Body Strength And Endurance Long Name",
                        progressionDataCalculated = true,
                        progressionIsEmpty = true,
                        recap = StructuredWorkoutRecap(
                            elapsedSeconds = 3 * 3_600 + 59 * 60 + 59,
                            estimatedKcal = 999,
                            totalDistanceMeters = 42_195.0,
                            averageHeartRateBpm = 187,
                            totalSessionKcal = 1_234,
                        ),
                        distanceUnit = DistanceUnit.KILOMETERS,
                        persistenceSettledAndVerified = true,
                        onDoneClick = { doneClicks++ },
                        progressionContent = {},
                    )
                }
            }
        }

        composeRule.onNodeWithTag("workoutRecapStats").assertIsDisplayed()
        composeRule.onNodeWithTag("workoutCompletionPrimaryAction")
            .performScrollTo()
            .assertIsDisplayed()
            .assertIsEnabled()
            .assertHasClickAction()
        composeRule.onNodeWithText(context.getString(com.gabstra.myworkoutassistant.R.string.wear_done))
            .assertIsDisplayed()
            .performClick()
        composeRule.waitForIdle()
        assertTrue("Done must remain reachable on a 198dp round display", doneClicks == 1)
    }
}
