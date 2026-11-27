package com.gabstra.myworkoutassistant.shared.viewmodels

import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.coroutines.TestDispatcherProvider
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.util.UUID

/**
 * Focused regressions for the shared dimming gate.
 *
 * Dimming eligibility is derived from the workout state, and calibration / auto-regulation
 * selection screens own the same exercise as their surrounding set entry. Before the fix
 * [WorkoutViewModel.reEvaluateDimmingForCurrentState] ignored those states, so a workout that
 * starts on (or resumes into) a calibration screen never enabled the [KeepOn] dim timer.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
@OptIn(ExperimentalCoroutinesApi::class)
class WorkoutViewModelDimmingTest {

    private lateinit var viewModel: WorkoutViewModel
    private lateinit var workoutStateFlow: MutableStateFlow<WorkoutState>
    private val exerciseId = UUID.randomUUID()

    @Before
    fun setup() {
        val dispatcher = UnconfinedTestDispatcher()
        Dispatchers.setMain(dispatcher)
        viewModel = WorkoutViewModel(TestDispatcherProvider(dispatcher))

        val workoutStateField = WorkoutViewModel::class.java.getDeclaredField("_workoutState")
        workoutStateField.isAccessible = true
        @Suppress("UNCHECKED_CAST")
        workoutStateFlow = workoutStateField.get(viewModel) as MutableStateFlow<WorkoutState>
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun calibrationLoadSelection_enablesDimming() {
        enterState(calibrationLoadState(), keepScreenOn = false)

        assertTrue(
            "Calibration load selection must enable dimming for a dimmable exercise.",
            viewModel.currentScreenDimmingState.value
        )
        assertTrue(viewModel.enableDimming.value)
    }

    @Test
    fun calibrationRirSelection_enablesDimming() {
        enterState(calibrationRirState(), keepScreenOn = false)

        assertTrue(viewModel.currentScreenDimmingState.value)
        assertTrue(viewModel.enableDimming.value)
    }

    @Test
    fun autoRegulationRirSelection_enablesDimming() {
        enterState(autoRegulationRirState(), keepScreenOn = false)

        assertTrue(viewModel.currentScreenDimmingState.value)
        assertTrue(viewModel.enableDimming.value)
    }

    @Test
    fun dialogDismissal_restoresDimmingOnCalibrationScreens() {
        enterState(calibrationLoadState(), keepScreenOn = false)
        viewModel.setDimming(false) // dialog opened
        assertFalse(viewModel.enableDimming.value)

        viewModel.reEvaluateDimmingForCurrentState() // dialog dismissed

        assertTrue(viewModel.currentScreenDimmingState.value)
        assertTrue(viewModel.enableDimming.value)
    }

    @Test
    fun calibrationState_honoursExerciseKeepScreenOn() {
        enterState(restState(), keepScreenOn = false)
        assertTrue("Rest should be dimmable", viewModel.enableDimming.value)

        // Same workout now moves to a calibration screen whose exercise forces the screen on.
        enterState(calibrationLoadState(), keepScreenOn = true)

        assertFalse(viewModel.currentScreenDimmingState.value)
        assertFalse(viewModel.enableDimming.value)
    }

    @Test
    fun regularSet_honoursExerciseKeepScreenOn() {
        enterState(setState(), keepScreenOn = true)
        assertFalse(viewModel.enableDimming.value)

        enterState(setState(), keepScreenOn = false)
        assertTrue(viewModel.enableDimming.value)
    }

    @Test
    fun explicitKeepOnToggle_suspendsAndRestoresDimming() {
        enterState(setState(), keepScreenOn = false)
        assertTrue(viewModel.enableDimming.value)

        viewModel.toggleKeepScreenOn()
        assertFalse("Explicit keep-screen-on must suspend dimming", viewModel.enableDimming.value)

        viewModel.toggleKeepScreenOn()
        assertTrue("Turning the override off must restore dimming", viewModel.enableDimming.value)
    }

    private fun enterState(state: WorkoutState, keepScreenOn: Boolean) {
        viewModel.exercisesById = mapOf(exerciseId to exercise(keepScreenOn))
        workoutStateFlow.value = state
        viewModel.reEvaluateDimmingForCurrentState()
    }

    private fun exercise(keepScreenOn: Boolean) = Exercise(
        id = exerciseId,
        enabled = true,
        name = "Dimming Test Exercise",
        notes = "",
        sets = emptyList(),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 5,
        maxReps = 10,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        keepScreenOn = keepScreenOn,
    )

    private fun setData() = WeightSetData(actualReps = 8, actualWeight = 80.0, volume = 640.0)

    private fun weightSet() = WeightSet(UUID.randomUUID(), reps = 8, weight = 80.0)

    private fun calibrationLoadState() = WorkoutState.CalibrationLoadSelection(
        exerciseId = exerciseId,
        calibrationSet = weightSet(),
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = mutableStateOf(setData()),
        equipmentId = null,
        currentBodyWeight = 75.0,
    )

    private fun calibrationRirState() = WorkoutState.CalibrationRIRSelection(
        exerciseId = exerciseId,
        calibrationSet = weightSet(),
        setIndex = 0u,
        currentSetDataState = mutableStateOf(setData()),
        equipmentId = null,
        currentBodyWeight = 75.0,
    )

    private fun autoRegulationRirState() = WorkoutState.AutoRegulationRIRSelection(
        exerciseId = exerciseId,
        workSet = weightSet(),
        setIndex = 0u,
        currentSetDataState = mutableStateOf(setData()),
        equipmentId = null,
        currentBodyWeight = 75.0,
    )

    private fun setState() = WorkoutState.Set(
        exerciseId = exerciseId,
        set = weightSet(),
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = mutableStateOf(setData()),
        hasNoHistory = true,
        skipped = false,
        currentBodyWeight = 75.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null,
    )

    private fun restState() = WorkoutState.Rest(
        set = RestSet(UUID.randomUUID(), 60),
        order = 0u,
        currentSetDataState = mutableStateOf(setData()),
        exerciseId = exerciseId,
    )
}

