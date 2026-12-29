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
import com.gabstra.myworkoutassistant.screens.CalibrationLoadScreen
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

/**
 * Deterministic source of the production calibration-load screen.
 *
 * The fixture builds the calibration state directly instead of restoring a phone backup or
 * driving workout selection/navigation. It mirrors the app's real barbell calibration state:
 * a [WorkoutState.CalibrationLoadSelection] followed by the managed work set, backed by the
 * production [AppViewModel], state machine, equipment catalog, and composable.
 */
object CalibrationLoadScreenFixture {
    const val EXERCISE_NAME = "Calibrated Barbell Bench Press"
    const val LOAD_WEIGHT_KG = 1000.0
    const val CALIBRATION_REPS = 5

    private val EXERCISE_ID = UUID.fromString("f7b7f0a9-31b5-49a8-a2ef-8d4ef8d5d8d7")
    private val EQUIPMENT_ID = UUID.fromString("5b3f2e8e-9f53-4f39-9e0c-6f2f1f9f6d5c")
    private val CALIBRATION_SET_ID = UUID.fromString("a5a2a1e5-7c10-4a04-9c50-3d09b8e1c111")
    private val WORK_SET_ID = UUID.fromString("c9d4b9e2-64f8-4d62-93d8-1f9d2d9b2222")

    fun create(context: Context): CalibrationLoadScreenScenario {
        val equipment = Barbell(
            id = EQUIPMENT_ID,
            name = "Heavy Test Barbell",
            // One 490 kg plate per side plus the 20 kg bar produces a 1000.00 kg total,
            // which exercises the full-length formatted load value in CalibrationLoadPage.
            availablePlates = listOf(Plate(weight = 490.0, thickness = 10.0)),
            sleeveLength = 200,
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
        val calibrationState = WorkoutState.CalibrationLoadSelection(
            exerciseId = exercise.id,
            calibrationSet = calibrationSet,
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(
                WeightSetData(
                    actualReps = CALIBRATION_REPS,
                    actualWeight = LOAD_WEIGHT_KG,
                    volume = LOAD_WEIGHT_KG * CALIBRATION_REPS,
                )
            ),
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
                states = listOf(calibrationState, managedWorkSetState),
                startIndex = 0,
            ),
        )
        setCurrentWorkoutState(viewModel, calibrationState)

        return CalibrationLoadScreenScenario(
            context = context.applicationContext,
            viewModel = viewModel,
            state = calibrationState,
            exercise = exercise,
            equipment = equipment,
            formattedLoad = "${equipment.formatWeight(LOAD_WEIGHT_KG)}\u202fkg",
        )
    }
}

data class CalibrationLoadScreenScenario(
    val context: Context,
    val viewModel: AppViewModel,
    val state: WorkoutState.CalibrationLoadSelection,
    val exercise: Exercise,
    val equipment: Barbell,
    val formattedLoad: String,
)

@Composable
fun CalibrationLoadScreenFixtureContent(
    fixture: CalibrationLoadScreenScenario,
    modifier: Modifier = Modifier,
    onWeightSelected: (Double) -> Unit = {},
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
            CalibrationLoadScreen(
                viewModel = fixture.viewModel,
                hapticsViewModel = hapticsViewModel,
                state = fixture.state,
                navController = navController,
                hearthRateChart = { _ -> },
                onWeightSelected = onWeightSelected,
            )
        }
    }
}
