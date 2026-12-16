package com.gabstra.myworkoutassistant.preview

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
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPage
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.screens.AutoRegulationRIRScreen
import com.gabstra.myworkoutassistant.screens.CalibrationLoadScreen
import com.gabstra.myworkoutassistant.screens.CalibrationRIRScreen
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

/**
 * Deterministic main-source fixtures for the Wear calibration and auto-regulation
 * selection screens.
 *
 * These mirror the state produced by the calibration E2E fixtures
 * (`CalibrationLoadScreenFixture` / `CalibrationRirScreenFixture`) and the production
 * state machine, but live in `main` so `@Preview` declarations can render the real
 * screens without depending on `androidTest`.
 */

internal data class CalibrationLoadPreviewScenario(
    val viewModel: AppViewModel,
    val state: WorkoutState.CalibrationLoadSelection,
)

internal data class CalibrationRirPreviewScenario(
    val viewModel: AppViewModel,
    val state: WorkoutState.CalibrationRIRSelection,
)

internal data class AutoRegulationRirPreviewScenario(
    val viewModel: AppViewModel,
    val state: WorkoutState.AutoRegulationRIRSelection,
)

private val CALIBRATION_EXERCISE_ID = UUID.fromString("f7b7f0a9-31b5-49a8-a2ef-8d4ef8d5d8d7")
private val CALIBRATION_EQUIPMENT_ID = UUID.fromString("5b3f2e8e-9f53-4f39-9e0c-6f2f1f9f6d5c")
private val CALIBRATION_SET_ID = UUID.fromString("a5a2a1e5-7c10-4a04-9c50-3d09b8e1c111")
private val CALIBRATION_WORK_SET_ID = UUID.fromString("c9d4b9e2-64f8-4d62-93d8-1f9d2d9b2222")

private val RIR_EXERCISE_ID = UUID.fromString("2f0f1c55-6d5f-4c4a-b3f7-0dce4c6a9a10")
private val RIR_EQUIPMENT_ID = UUID.fromString("8d8f7c3e-2f91-4a9c-8f0e-7b7c5b5d9e21")
private val RIR_CALIBRATION_SET_ID = UUID.fromString("8f2a6d4b-1c3e-4e9b-a6d0-5c1f9b8e7a32")
private val RIR_WORK_SET_ID = UUID.fromString("b0c9d5e1-7f42-4a83-9c61-3e2d8a1f4b43")

private val AUTO_REG_EXERCISE_ID = UUID.fromString("6a1f3d7c-2b4e-4d8f-9a51-7c3e2d1b0a99")
private val AUTO_REG_EQUIPMENT_ID = UUID.fromString("4e2d1c0b-9a87-4f65-8e43-2d1c0b9a8765")
private val AUTO_REG_WORK_SET_ID = UUID.fromString("1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
private val AUTO_REG_NEXT_SET_ID = UUID.fromString("9f8e7d6c-5b4a-4938-8271-6f5e4d3c2b1a")

private const val REFERENCE_BODY_WEIGHT_KG = 75.0
private const val REFERENCE_BIRTH_YEAR = 1990

private fun baseWorkoutStore(equipment: Barbell): WorkoutStore = WorkoutStore(
    workouts = emptyList(),
    equipments = listOf(equipment),
    birthDateYear = REFERENCE_BIRTH_YEAR,
    weightKg = REFERENCE_BODY_WEIGHT_KG,
    progressionPercentageAmount = 0.0,
)

private fun barbell(
    id: UUID,
    name: String,
    plates: List<Plate>,
    sleeveLength: Int,
    barWeight: Double,
): Barbell = Barbell(
    id = id,
    name = name,
    availablePlates = plates,
    sleeveLength = sleeveLength,
    barWeight = barWeight,
)

private fun exercise(
    id: UUID,
    name: String,
    sets: List<WeightSet>,
    equipmentId: UUID,
    requiresLoadCalibration: Boolean,
    progressionMode: ProgressionMode,
): Exercise = Exercise(
    id = id,
    enabled = true,
    name = name,
    notes = "",
    sets = sets,
    exerciseType = ExerciseType.WEIGHT,
    minReps = 5,
    maxReps = 8,
    lowerBoundMaxHRPercent = null,
    upperBoundMaxHRPercent = null,
    equipmentId = equipmentId,
    bodyWeightPercentage = null,
    generateWarmUpSets = false,
    progressionMode = progressionMode,
    keepScreenOn = false,
    showCountDownTimer = false,
    intraSetRestInSeconds = null,
    loadJumpDefaultPct = null,
    loadJumpMaxPct = null,
    loadJumpOvercapUntil = null,
    requiresLoadCalibration = requiresLoadCalibration,
)

private fun managedWorkSetState(
    exerciseId: UUID,
    workSet: WeightSet,
    equipmentId: UUID,
    setIndex: UInt,
    isCalibrationManaged: Boolean = false,
): WorkoutState.Set = WorkoutState.Set(
    exerciseId = exerciseId,
    set = workSet,
    setIndex = setIndex,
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
    currentBodyWeight = REFERENCE_BODY_WEIGHT_KG,
    streak = 0,
    progressionState = null,
    isWarmupSet = false,
    equipmentId = equipmentId,
    isCalibrationManagedWorkSet = isCalibrationManaged,
)

internal fun buildCalibrationLoadPreviewScenario(): CalibrationLoadPreviewScenario {
    // One 490 kg plate per side plus the 20 kg bar produces a 1000.00 kg total,
    // exercising the full-length formatted load value in CalibrationLoadPage.
    val equipment = barbell(
        id = CALIBRATION_EQUIPMENT_ID,
        name = "Heavy Test Barbell",
        plates = listOf(Plate(weight = 490.0, thickness = 10.0)),
        sleeveLength = 200,
        barWeight = 20.0,
    )
    val calibrationSet = WeightSet(id = CALIBRATION_SET_ID, reps = 5, weight = 1000.0)
    val workSet = WeightSet(id = CALIBRATION_WORK_SET_ID, reps = 8, weight = 1000.0)
    val exercise = exercise(
        id = CALIBRATION_EXERCISE_ID,
        name = "Calibrated Barbell Bench Press",
        sets = listOf(calibrationSet, workSet),
        equipmentId = equipment.id,
        requiresLoadCalibration = true,
        progressionMode = ProgressionMode.OFF,
    )
    val calibrationState = WorkoutState.CalibrationLoadSelection(
        exerciseId = exercise.id,
        calibrationSet = calibrationSet,
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = mutableStateOf(
            WeightSetData(actualReps = 5, actualWeight = 1000.0, volume = 5000.0)
        ),
        equipmentId = equipment.id,
        currentBodyWeight = REFERENCE_BODY_WEIGHT_KG,
    )
    val workSetState = managedWorkSetState(
        exerciseId = exercise.id,
        workSet = workSet,
        equipmentId = equipment.id,
        setIndex = 1u,
        isCalibrationManaged = true,
    )

    val viewModel = AppViewModel()
    viewModel.exercisesById = mapOf(exercise.id to exercise)
    viewModel.workoutStore = baseWorkoutStore(equipment)
    setFieldValue(
        viewModel,
        "stateMachine",
        createPreviewWorkoutStateMachine(
            states = listOf(calibrationState, workSetState),
            startIndex = 0,
        ),
    )
    setCurrentWorkoutState(viewModel, calibrationState)
    return CalibrationLoadPreviewScenario(viewModel = viewModel, state = calibrationState)
}

internal fun buildCalibrationRirPreviewScenario(): CalibrationRirPreviewScenario {
    // 20 kg bar plus two 25 kg and two 15 kg plates gives the executed 100 kg load.
    val equipment = barbell(
        id = RIR_EQUIPMENT_ID,
        name = "Competition Test Barbell",
        plates = listOf(
            Plate(weight = 25.0, thickness = 6.0),
            Plate(weight = 15.0, thickness = 5.0),
        ),
        sleeveLength = 415,
        barWeight = 20.0,
    )
    val calibrationSet = WeightSet(id = RIR_CALIBRATION_SET_ID, reps = 5, weight = 100.0)
    val workSet = WeightSet(id = RIR_WORK_SET_ID, reps = 8, weight = 100.0)
    val exercise = exercise(
        id = RIR_EXERCISE_ID,
        name = "Calibrated Barbell Bench Press",
        sets = listOf(calibrationSet, workSet),
        equipmentId = equipment.id,
        requiresLoadCalibration = true,
        progressionMode = ProgressionMode.OFF,
    )
    val executedSetDataState = mutableStateOf<SetData>(
        WeightSetData(actualReps = 5, actualWeight = 100.0, volume = 500.0)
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
        currentBodyWeight = REFERENCE_BODY_WEIGHT_KG,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = equipment.id,
        isCalibrationSet = true,
        hasBeenExecuted = true,
    )
    val rirState = WorkoutState.CalibrationRIRSelection(
        exerciseId = exercise.id,
        calibrationSet = calibrationSet,
        setIndex = 0u,
        currentSetDataState = executedSetDataState,
        equipmentId = equipment.id,
        currentBodyWeight = REFERENCE_BODY_WEIGHT_KG,
    )
    val workSetState = managedWorkSetState(
        exerciseId = exercise.id,
        workSet = workSet,
        equipmentId = equipment.id,
        setIndex = 1u,
        isCalibrationManaged = true,
    )

    val viewModel = AppViewModel()
    viewModel.exercisesById = mapOf(exercise.id to exercise)
    viewModel.workoutStore = baseWorkoutStore(equipment)
    setFieldValue(
        viewModel,
        "stateMachine",
        createPreviewWorkoutStateMachine(
            states = listOf(executedCalibrationSetState, rirState, workSetState),
            startIndex = 1,
        ),
    )
    setCurrentWorkoutState(viewModel, rirState)
    return CalibrationRirPreviewScenario(viewModel = viewModel, state = rirState)
}

internal fun buildAutoRegulationRirPreviewScenario(): AutoRegulationRirPreviewScenario {
    val equipment = barbell(
        id = AUTO_REG_EQUIPMENT_ID,
        name = "Auto-Regulation Barbell",
        plates = listOf(
            Plate(weight = 25.0, thickness = 6.0),
            Plate(weight = 15.0, thickness = 5.0),
        ),
        sleeveLength = 415,
        barWeight = 20.0,
    )
    val executedWorkSet = WeightSet(id = AUTO_REG_WORK_SET_ID, reps = 8, weight = 100.0)
    val nextWorkSet = WeightSet(id = AUTO_REG_NEXT_SET_ID, reps = 8, weight = 102.5)
    val exercise = exercise(
        id = AUTO_REG_EXERCISE_ID,
        name = "Auto-Regulated Barbell Bench Press",
        sets = listOf(executedWorkSet, nextWorkSet),
        equipmentId = equipment.id,
        requiresLoadCalibration = false,
        progressionMode = ProgressionMode.AUTO_REGULATION,
    )
    val executedSetDataState = mutableStateOf<SetData>(
        WeightSetData(
            actualReps = 8,
            actualWeight = 100.0,
            volume = 800.0,
            autoRegulationRIR = 2.0,
        )
    )
    val executedWorkSetState = WorkoutState.Set(
        exerciseId = exercise.id,
        set = executedWorkSet,
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = executedSetDataState,
        hasNoHistory = true,
        startTime = null,
        skipped = false,
        currentBodyWeight = REFERENCE_BODY_WEIGHT_KG,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = equipment.id,
        isAutoRegulationWorkSet = true,
        hasBeenExecuted = true,
    )
    val autoRegulationState = WorkoutState.AutoRegulationRIRSelection(
        exerciseId = exercise.id,
        workSet = executedWorkSet,
        setIndex = 0u,
        currentSetDataState = executedSetDataState,
        equipmentId = equipment.id,
        currentBodyWeight = REFERENCE_BODY_WEIGHT_KG,
    )
    val nextWorkSetState = managedWorkSetState(
        exerciseId = exercise.id,
        workSet = nextWorkSet,
        equipmentId = equipment.id,
        setIndex = 1u,
    )

    val viewModel = AppViewModel()
    viewModel.exercisesById = mapOf(exercise.id to exercise)
    viewModel.workoutStore = baseWorkoutStore(equipment)
    setFieldValue(
        viewModel,
        "stateMachine",
        createPreviewWorkoutStateMachine(
            states = listOf(executedWorkSetState, autoRegulationState, nextWorkSetState),
            startIndex = 1,
        ),
    )
    setCurrentWorkoutState(viewModel, autoRegulationState)
    return AutoRegulationRirPreviewScenario(viewModel = viewModel, state = autoRegulationState)
}

@Composable
private fun PreviewFrame(
    viewModel: AppViewModel,
    content: @Composable (NavController, HapticsViewModel) -> Unit,
) {
    val context = LocalContext.current
    val navController = remember(context) { NavController(context) }
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    DisposableEffect(viewModel) {
        onDispose { viewModel.workoutTimerService.unregisterAll() }
    }

    MyWorkoutAssistantTheme {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
        ) {
            content(navController, hapticsViewModel)
        }
    }
}

@Composable
private fun CalibrationHeartRateOverlay(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
) {
    val heartRateChangeViewModel = remember { HeartRateChangeViewModel() }
    HeartRateCircularChart(
        modifier = modifier,
        appViewModel = viewModel,
        hapticsViewModel = hapticsViewModel,
        heartRateChangeViewModel = heartRateChangeViewModel,
        hr = 128,
        age = 30,
        measuredMaxHeartRate = null,
        restingHeartRate = null,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
    )
}

@Composable
internal fun CalibrationLoadPreviewContent() {
    val scenario = remember { buildCalibrationLoadPreviewScenario() }
    PreviewFrame(scenario.viewModel) { navController, hapticsViewModel ->
        CalibrationLoadScreen(
            viewModel = scenario.viewModel,
            hapticsViewModel = hapticsViewModel,
            state = scenario.state,
            navController = navController,
            hearthRateChart = { modifier ->
                CalibrationHeartRateOverlay(scenario.viewModel, hapticsViewModel, modifier)
            },
            onWeightSelected = {},
        )
    }
}

@Composable
internal fun CalibrationRirPreviewContent() {
    val scenario = remember { buildCalibrationRirPreviewScenario() }
    PreviewFrame(scenario.viewModel) { navController, hapticsViewModel ->
        CalibrationRIRScreen(
            viewModel = scenario.viewModel,
            hapticsViewModel = hapticsViewModel,
            state = scenario.state,
            navController = navController,
            hearthRateChart = { modifier ->
                CalibrationHeartRateOverlay(scenario.viewModel, hapticsViewModel, modifier)
            },
            onRIRConfirmed = { _, _ -> },
        )
    }
}

@Composable
internal fun AutoRegulationRirPreviewContent() {
    val scenario = remember { buildAutoRegulationRirPreviewScenario() }
    PreviewFrame(scenario.viewModel) { navController, hapticsViewModel ->
        AutoRegulationRIRScreen(
            viewModel = scenario.viewModel,
            hapticsViewModel = hapticsViewModel,
            state = scenario.state,
            navController = navController,
            hearthRateChart = { modifier ->
                CalibrationHeartRateOverlay(scenario.viewModel, hapticsViewModel, modifier)
            },
        )
    }
}

@WearDevicePreviews
@Composable
private fun CalibrationRowsLoadPreview() {
    val scenario = remember { buildCalibrationLoadPreviewScenario() }
    CalibrationRowsPreviewContent(scenario.viewModel, scenario.state, scenario.state.exerciseId)
}

@WearDevicePreviews
@Composable
private fun CalibrationRowsRirPreview() {
    val scenario = remember { buildCalibrationRirPreviewScenario() }
    CalibrationRowsPreviewContent(scenario.viewModel, scenario.state, scenario.state.exerciseId)
}

@Composable
private fun CalibrationRowsPreviewContent(viewModel: AppViewModel, state: WorkoutState, exerciseId: UUID) {
    val exercise = viewModel.exercisesById.getValue(exerciseId)
    PreviewFrame(viewModel) { _, hapticsViewModel ->
        ExercisesPage(
            selectedExercise = exercise,
            workoutState = state,
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = exercise,
            onPageSelected = { _, _ -> },
        )
    }
}
