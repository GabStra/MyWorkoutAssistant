package com.gabstra.myworkoutassistant.e2e.fixtures

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.NavController
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.screens.CalibrationRIRScreen
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

/**
 * Deterministic source of the production calibration-RIR screen.
 *
 * The fixture models the state produced by `completeCalibrationSet()`: a barbell calibration set
 * that has just been executed (5 reps at a 100 kg total) followed by the RIR selection state,
 * backed by the production [AppViewModel], state machine, equipment catalog, and composable.
 * It never restores a phone backup or drives phone-to-watch synchronization.
 */
object CalibrationRirScreenFixture {
    const val EXERCISE_NAME = "Calibrated Barbell Bench Press"
    const val LOAD_WEIGHT_KG = 100.0
    const val CALIBRATION_REPS = 5
    const val EXPECTED_RIR_TEXT = "2"

    private val EXERCISE_ID = UUID.fromString("2f0f1c55-6d5f-4c4a-b3f7-0dce4c6a9a10")
    private val EQUIPMENT_ID = UUID.fromString("8d8f7c3e-2f91-4a9c-8f0e-7b7c5b5d9e21")
    private val CALIBRATION_SET_ID = UUID.fromString("8f2a6d4b-1c3e-4e9b-a6d0-5c1f9b8e7a32")
    private val WORK_SET_ID = UUID.fromString("b0c9d5e1-7f42-4a83-9c61-3e2d8a1f4b43")

    fun create(context: Context): CalibrationRirScreenScenario {
        val equipment = Barbell(
            id = EQUIPMENT_ID,
            name = "Competition Test Barbell",
            // A 20 kg bar plus two 25 kg and two 15 kg plates gives the executed 100 kg load.
            availablePlates = listOf(
                Plate(weight = 25.0, thickness = 6.0),
                Plate(weight = 15.0, thickness = 5.0),
            ),
            sleeveLength = 415,
            barWeight = 20.0,
        )
        val calibrationSet = WeightSet(
            id = CALIBRATION_SET_ID,
            reps = CALIBRATION_REPS,
            weight = LOAD_WEIGHT_KG,
        )
        val workSet = WeightSet(
            id = WORK_SET_ID,
            reps = 8,
            weight = LOAD_WEIGHT_KG,
        )
        val exercise = Exercise(
            id = EXERCISE_ID,
            enabled = true,
            name = EXERCISE_NAME,
            notes = "",
            sets = listOf(calibrationSet, workSet),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 5,
            maxReps = 8,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = equipment.id,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = ProgressionMode.OFF,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = null,
            loadJumpMaxPct = null,
            loadJumpOvercapUntil = null,
            requiresLoadCalibration = true,
        )
        val executedSetDataState = mutableStateOf<SetData>(
            WeightSetData(
                actualReps = CALIBRATION_REPS,
                actualWeight = LOAD_WEIGHT_KG,
                volume = LOAD_WEIGHT_KG * CALIBRATION_REPS,
            )
        )
        val executedCalibrationSetState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = calibrationSet,
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = executedSetDataState,
            hasNoHistory = true,
            startTime = null,
            skipped = false,
            currentBodyWeight = 75.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = equipment.id,
            isCalibrationSet = true,
            hasBeenExecuted = true,
        )
        val calibrationRirState = WorkoutState.CalibrationRIRSelection(
            exerciseId = exercise.id,
            calibrationSet = calibrationSet,
            setIndex = 0u,
            currentSetDataState = executedSetDataState,
            equipmentId = equipment.id,
            currentBodyWeight = 75.0,
        )
        val managedWorkSetState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = workSet,
            setIndex = 1u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(
                WeightSetData(
                    actualReps = workSet.reps,
                    actualWeight = workSet.weight,
                    volume = workSet.weight * workSet.reps,
                )
            ),
            hasNoHistory = true,
            skipped = false,
            currentBodyWeight = 75.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = equipment.id,
            isCalibrationManagedWorkSet = true,
        )

        val viewModel = AppViewModel()
        viewModel.exercisesById = mapOf(exercise.id to exercise)
        viewModel.workoutStore = WorkoutStore(
            workouts = emptyList(),
            equipments = listOf(equipment),
            birthDateYear = 1990,
            weightKg = 75.0,
            progressionPercentageAmount = 0.0,
        )
        setFieldValue(
            viewModel,
            "stateMachine",
            createPreviewWorkoutStateMachine(
                states = listOf(
                    executedCalibrationSetState,
                    calibrationRirState,
                    managedWorkSetState,
                ),
                startIndex = 1,
            ),
        )
        setCurrentWorkoutState(viewModel, calibrationRirState)

        return CalibrationRirScreenScenario(
            context = context.applicationContext,
            viewModel = viewModel,
            state = calibrationRirState,
            exercise = exercise,
            equipment = equipment,
        )
    }
}

data class CalibrationRirScreenScenario(
    val context: Context,
    val viewModel: AppViewModel,
    val state: WorkoutState.CalibrationRIRSelection,
    val exercise: Exercise,
    val equipment: Barbell,
)

@Composable
fun CalibrationRirScreenFixtureContent(
    fixture: CalibrationRirScreenScenario,
    modifier: Modifier = Modifier,
) {
    MyWorkoutAssistantTheme {
        val context = LocalContext.current
        val navController = remember(context) { NavController(context) }
        val hapticsViewModel = remember(context) {
            HapticsViewModel(context, HapticsHelper(context))
        }
        DisposableEffect(fixture.viewModel) {
            onDispose {
                fixture.viewModel.workoutTimerService.unregisterAll()
            }
        }
        Box(
            modifier = modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
        ) {
            CalibrationRIRScreen(
                viewModel = fixture.viewModel,
                hapticsViewModel = hapticsViewModel,
                state = fixture.state,
                navController = navController,
                hearthRateChart = { _ -> },
                onRIRConfirmed = { _, _ -> },
            )
        }
    }
}
