package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.composables.HeartRateStatus
import com.gabstra.myworkoutassistant.composables.HrStatusBadge
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.fromJSONToWorkoutPlanPackage
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSetStateFactory
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearRunningHeartRateE2ETest {
    @get:Rule val rule = createComposeRule()

    @Test
    fun generatedRunsDriveLiveTargetAlerts() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val json = instrumentation.context.assets.open("running_hr_targets.json").bufferedReader().use { it.readText() }
        val runs = fromJSONToWorkoutPlanPackage(json).workouts.map { workout ->
            val exercise = workout.workoutComponents.single() as Exercise
            val set = exercise.sets.single() as RunningSet
            val state = WorkoutSetStateFactory().buildWorkoutSetState(
                exercise, set, 0, null, initializeSetData(set), historySet = null,
                plateChangeResult = null, exerciseInfo = null, progressionState = null,
                isWarmupSet = false, bodyWeightKg = 65.0, isUnilateral = false,
                isCalibrationSet = false, isCalibrationManagedWorkSet = false, getEquipmentById = { null }
            )
            assertEquals("TIME", exercise.runningPrescription!!.targetType.name)
            exercise.runningPrescription!!.targetValue to state
        }
        assertEquals(listOf(1200.0, 900.0, 1200.0), runs.map { it.first })
        assertEquals(listOf(55f, 50f, 55f), runs.map { it.second.lowerBoundMaxHRPercent })
        assertEquals(listOf(65f, 60f, 65f), runs.map { it.second.upperBoundMaxHRPercent })
        val app = AppViewModel()
        val haptics = HapticsViewModel(context, HapticsHelper(context))
        val index = mutableIntStateOf(0)
        val pulse = mutableIntStateOf(105)
        val status = mutableStateOf<HeartRateStatus?>(null)
        val high = context.getString(R.string.chart_hr_above_target)
        val low = context.getString(R.string.chart_hr_below_target)
        rule.mainClock.autoAdvance = false
        rule.setContent {
            val state = runs[index.intValue].second
            MyWorkoutAssistantTheme {
                Box(Modifier.fillMaxSize()) {
                    key(state.exerciseId) {
                        HeartRateCircularChart(
                            modifier = Modifier.fillMaxSize(), appViewModel = app, hapticsViewModel = haptics,
                            hr = pulse.intValue, age = 30, measuredMaxHeartRate = 195, restingHeartRate = 49,
                            lowerBoundMaxHRPercent = state.lowerBoundMaxHRPercent,
                            upperBoundMaxHRPercent = state.upperBoundMaxHRPercent,
                            onHrStatusChange = { status.value = it }
                        )
                    }
                    HrStatusBadge(status.value)
                }
            }
        }
        fun read(bpm: Int, millis: Long = 6000) {
            rule.runOnUiThread { pulse.intValue = bpm }
            rule.mainClock.advanceTimeBy(millis)
            rule.waitForIdle()
        }
        for (i in runs.indices) {
            rule.runOnUiThread { index.intValue = i }
            val floor = if (i == 1) 122 else 129
            val ceiling = if (i == 1) 137 else 144
            read(105)
            rule.onNodeWithText(low).assertDoesNotExist()
            read(ceiling + 1, 3000)
            rule.onNodeWithText(high).assertDoesNotExist()
            read(ceiling + 2, 3000)
            rule.onNodeWithText(high).assertIsDisplayed()
            read(ceiling)
            rule.onNodeWithText(high).assertDoesNotExist()
            read(floor)
            rule.onNodeWithText(low).assertDoesNotExist()
            read(floor - 1, 3000)
            read(floor - 2, 3000)
            rule.onNodeWithText(low).assertIsDisplayed()
            read(0)
            rule.onNodeWithText(low).assertDoesNotExist()
        }
    }
}
