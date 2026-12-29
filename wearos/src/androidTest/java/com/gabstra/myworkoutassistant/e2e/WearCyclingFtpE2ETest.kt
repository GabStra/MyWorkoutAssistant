package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertRangeInfoEquals
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.graphics.asAndroidBitmap
import android.graphics.Bitmap
import com.gabstra.myworkoutassistant.screens.ExercisePreviewScenario
import com.gabstra.myworkoutassistant.screens.ExercisePreviewSetType
import com.gabstra.myworkoutassistant.screens.ExerciseScreenPreviewScenario
import java.io.File
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.CyclingFtpIndicator
import com.gabstra.myworkoutassistant.composables.HeartRateLive
import com.gabstra.myworkoutassistant.composables.HeartRateStatus
import com.gabstra.myworkoutassistant.composables.HrStatusBadge
import com.gabstra.myworkoutassistant.composables.workoutTargetAlert
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.cycling.CyclingFtpTarget
import com.gabstra.myworkoutassistant.shared.cycling.hasPowerIndicator
import com.gabstra.myworkoutassistant.shared.cycling.resolvedPowerTarget
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearCyclingFtpE2ETest {
    @get:Rule val rule = createComposeRule()
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val exercise = Exercise(
        id = UUID.randomUUID(), enabled = true, name = "Timer", notes = "",
        sets = listOf(TimedDurationSet(UUID.randomUUID(), 600000, true, true)),
        exerciseType = ExerciseType.COUNTDOWN, minReps = 0, maxReps = 0,
        lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
        equipmentId = null, bodyWeightPercentage = null, cyclingFtpEnabled = true,
        cyclingFtpTarget = CyclingFtpTarget(60, 75),
    )

    @Test fun meterGateUnitToggleAndReturnToHeartRate() {
        val app = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val sensor = SensorDataViewModel(SensorDataRepository(context))
        var associated by mutableStateOf(false)
        var ftp by mutableStateOf<Int?>(null)
        var watts by mutableStateOf<Int?>(140)
        rule.setContent {
            MyWorkoutAssistantTheme {
                val eligible = exercise.hasPowerIndicator(true, associated, ftp)
                var power by remember(eligible) { mutableStateOf(eligible) }
                var percent by remember { mutableStateOf(true) }
                Box(Modifier.fillMaxSize()) {
                    HeartRateLive(
                        modifier = Modifier.fillMaxSize(), heartRateDisplayModifier = Modifier.testTag("hr-readout"),
                        appViewModel = app, hapticsViewModel = haptics, hrViewModel = sensor,
                        externalHeartRateControllers = emptyList(), userAge = 30,
                        lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
                        visible = !power, onCycleToPower = if (eligible) ({ power = true }) else null,
                    )
                    if (power) CyclingFtpIndicator(Modifier.fillMaxSize(), watts, ftp,
                        exercise.resolvedPowerTarget(ftp), percent, { percent = !percent }, { power = false })
                }
            }
        }
        val value = rule.onNodeWithTag("ftp-readout")
        val arc = rule.onNodeWithTag("ftp-arc")
        value.assertDoesNotExist()
        rule.runOnIdle { associated = true }
        value.assertDoesNotExist()
        rule.onNodeWithTag("hr-readout").assertIsDisplayed()
        rule.onNodeWithTag("hr-readout").performTouchInput { longClick() }
        value.assertDoesNotExist()
        arc.assertDoesNotExist()
        rule.runOnIdle { ftp = 200 }
        rule.onNodeWithText("70%\u202fFTP").assertIsDisplayed()
        arc.assertRangeInfoEquals(ProgressBarRangeInfo(70f, 0f..100f))
        value.performClick()
        rule.onNodeWithText("140\u202fW").assertIsDisplayed()
        value.performClick()
        rule.runOnIdle { watts = 230 }
        rule.onNodeWithText("115%\u202fFTP").assertIsDisplayed()
        arc.assertRangeInfoEquals(ProgressBarRangeInfo(100f, 0f..100f))
        value.performTouchInput { longClick() }
        value.assertDoesNotExist()
        rule.onNodeWithTag("hr-readout").performTouchInput { longClick() }
        value.assertIsDisplayed()
        rule.runOnIdle { watts = null }
        arc.assertDoesNotExist()
        rule.onNodeWithText("—").assertIsDisplayed()
        rule.runOnIdle { ftp = null }
        value.assertDoesNotExist()
        rule.onNodeWithTag("hr-readout").assertIsDisplayed()
        rule.runOnIdle { ftp = 200 }
        value.assertIsDisplayed()
        rule.runOnIdle { associated = false }
        value.assertDoesNotExist()
    }

    @Test fun fluctuatingWattsDriveTargetBadgeAndMaximumHeartRateTakesPriority() {
        val below = rule.onNodeWithText(context.getString(R.string.wear_power_below))
        val above = rule.onNodeWithText(context.getString(R.string.wear_power_above))
        var watts by mutableStateOf<Int?>(100)
        var hr by mutableStateOf<HeartRateStatus?>(null)
        rule.mainClock.autoAdvance = false
        rule.setContent {
            MyWorkoutAssistantTheme {
                val alert = workoutTargetAlert(hr, true, watts, exercise.resolvedPowerTarget(200))
                HrStatusBadge(alert.status, messageOverride = alert.message)
            }
        }
        fun read(value: Int?, millis: Long) {
            rule.runOnIdle { watts = value }
            rule.mainClock.advanceTimeBy(millis)
        }
        read(100, 6000)
        below.assertDoesNotExist()
        read(120, 6000)
        read(150, 1000)
        above.assertDoesNotExist()
        read(151, 3000)
        above.assertDoesNotExist()
        read(155, 3000)
        above.assertIsDisplayed()
        rule.runOnIdle { hr = HeartRateStatus.OUT_OF_MAX }
        rule.mainClock.advanceTimeBy(600)
        rule.onNodeWithText(context.getString(R.string.chart_hr_max_exceeded)).assertIsDisplayed()
        rule.runOnIdle { hr = null }
        read(119, 3000)
        read(118, 3000)
        below.assertIsDisplayed()
        read(null, 600)
        below.assertDoesNotExist()
    }

    @Test fun captureCountdownWithPowerAndCue() {
        val output = File(context.getExternalFilesDir(null), "ftp-indicator").apply { mkdirs() }
        val app = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        var showHr by mutableStateOf(false)
        var pulse by mutableStateOf(140)
        var baseline by mutableStateOf<Int?>(null)
        var percent by mutableStateOf(true)
        var watts by mutableStateOf(140)
        rule.setContent {
            val alert = workoutTargetAlert(null, true, watts, exercise.resolvedPowerTarget(baseline))
            MyWorkoutAssistantTheme {
                ExerciseScreenPreviewScenario(
                    scenario = ExercisePreviewScenario(
                        name = "ftp", setType = ExercisePreviewSetType.TIMED_DURATION,
                        exerciseTitle = if (baseline == null) "20-minute FTP test" else "Steady ride",
                        previewShortCue = if (baseline == null) "Best steady pace. No pause" else "Hold steady power.",
                        timedDurationMillis = 1_200_000, timedElapsedMillis = 485_000,
                        includeAlternateExercise = false, progressionState = null,
                    ),
                    includeWorkoutHeader = true,
                    indicator = { modifier ->
                        if (showHr || !exercise.hasPowerIndicator(true, true, baseline)) {
                            com.gabstra.myworkoutassistant.composables.HeartRateCircularChart(
                                modifier = modifier, appViewModel = app, hapticsViewModel = haptics,
                                hr = pulse, age = 30, measuredMaxHeartRate = 195, restingHeartRate = 49,
                                lowerBoundMaxHRPercent = 55f, upperBoundMaxHRPercent = 65f,
                            )
                        } else CyclingFtpIndicator(modifier, watts, baseline, exercise.resolvedPowerTarget(baseline),
                            percent, { percent = !percent }, {})
                    },
                )
                HrStatusBadge(alert.status, messageOverride = alert.message)
            }
        }
        fun capture(file: String, label: String) {
            rule.onNodeWithText(label).assertIsDisplayed()
            rule.mainClock.advanceTimeBy(800)
            rule.waitForIdle()
            File(output, "$file.png").outputStream().use { stream ->
                check(rule.onRoot().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, stream))
            }
        }
        rule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        capture("baseline", "140\u202fbpm")
        rule.runOnIdle { baseline = 200 }
        rule.onNodeWithTag("ftp-target").assertIsDisplayed()
        rule.onNodeWithTag("workout-cue-banner").assertIsDisplayed()
        capture("percent", "70%\u202fFTP")
        rule.runOnIdle { percent = false }
        capture("watts", "140\u202fW")
        rule.runOnIdle { showHr = true }
        capture("bpm", "140\u202fbpm")
        rule.runOnIdle { pulse = 150 }
        capture("bpm-outside", "150\u202fbpm")
        rule.onNodeWithText("150\u202fbpm").performClick()
        android.os.SystemClock.sleep(500) // Allow the platform touch ripple to fade before capture.
        capture("hr-percent-outside", "69%")
        rule.runOnIdle { pulse = 140 }
        capture("hr-percent", "62%")
        rule.runOnIdle { showHr = false; percent = true; watts = 160 }
        rule.mainClock.advanceTimeBy(6000)
        rule.onNodeWithText(context.getString(R.string.wear_power_above)).assertIsDisplayed()
        rule.onNodeWithTag("workout-cue-banner").assertDoesNotExist()
        capture("above", "80%\u202fFTP")
    }
}
