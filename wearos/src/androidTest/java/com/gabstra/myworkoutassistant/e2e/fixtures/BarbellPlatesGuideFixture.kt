package com.gabstra.myworkoutassistant.e2e.fixtures

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.workout.pages.PlateUiStep
import com.gabstra.myworkoutassistant.composables.workout.pages.PlatesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.formatPlateConfigurationLabel
import com.gabstra.myworkoutassistant.composables.workout.pages.navigablePlateUiSteps
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.PlateCalculator
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID
import kotlin.math.abs

/**
 * Deterministic source of the production [PlatesPage] barbell guide.
 *
 * The fixture builds the same production state that a live set would carry: a [Barbell]
 * equipment catalog entry, a [WorkoutState.Set], and the plate-change result produced by
 * [PlateCalculator.calculatePlateChanges]. The page itself then derives its navigable display
 * steps and loaded-route options through production code.
 */
object BarbellPlatesGuideFixture {
    const val BAR_WEIGHT_KG = 9.0
    const val START_WEIGHT_KG = 100.0
    const val TARGET_WEIGHT_KG = 97.5

    const val PICKER_BAR_WEIGHT_KG = 20.0
    const val PICKER_START_WEIGHT_KG = 100.0

    /** Physically meaningful 100.00 kg load: 9 kg bar + 2 × 45.5 kg per side. */
    val STARTING_PLATES = listOf(20.0, 10.0, 5.0, 5.0, 5.0, 0.5)

    /** Physically meaningful 97.50 kg load: 9 kg bar + 2 × 44.25 kg per side. */
    val TARGET_PLATES = listOf(20.0, 10.0, 5.0, 5.0, 2.5, 1.25, 0.5)

    /** First work set of the picker scenario, loaded with the compact 20 + 20 kg per side stack. */
    val PICKER_CURRENT_PLATES = listOf(20.0, 20.0)

    /**
     * A long, physically valid 40 kg per-side stack. It is deliberately dense so the picker
     * renders a multi-group label and the option list scrolls well beyond one screen.
     */
    val PICKER_DENSE_PLATES = listOf(10.0, 5.0, 5.0, 5.0, 5.0, 2.5, 2.5, 2.5, 1.25, 1.25)

    /** Remaining work sets that every starting configuration must be able to reach. */
    val PICKER_TARGET_WEIGHTS_KG = listOf(100.0, 105.0, 110.0)

    private val EXERCISE_ID = UUID.fromString("4e2f8f5b-83ef-4f96-9663-6d46ee8b6e21")
    private val EQUIPMENT_ID = UUID.fromString("7d8a1a44-77ef-4f0f-9af6-0f6e1f57af80")
    private val SET_ID = UUID.fromString("ebd0116a-c545-4aae-8e0c-74e5ecdd733d")

    private val PICKER_EXERCISE_ID = UUID.fromString("b3c4d5e6-f708-4a1b-9c2d-3e4f5a6b7c8d")
    private val PICKER_EQUIPMENT_ID = UUID.fromString("c4d5e6f7-0819-4b2c-8d3e-4f5a6b7c8d9e")
    private val PICKER_SET_IDS = listOf(
        UUID.fromString("d5e6f708-192a-4c3d-9e4f-5a6b7c8d9e0f"),
        UUID.fromString("e6f70819-2a3b-4d4e-8f5a-6b7c8d9e0f1a"),
        UUID.fromString("f708192a-3b4c-4e5f-9a6b-7c8d9e0f1a2b"),
    )

    private val AVAILABLE_PLATES = listOf(
        Plate(weight = 20.0, thickness = 20.0),
        Plate(weight = 10.0, thickness = 15.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 2.5, thickness = 5.0),
        Plate(weight = 1.25, thickness = 3.0),
        Plate(weight = 0.5, thickness = 2.0),
    )

    /**
     * Well-stocked plate inventory for the picker scenario. The duplicates make several
     * physically plausible 40 kg per-side starting stacks reachable for the same start weight.
     */
    private val PICKER_AVAILABLE_PLATES = listOf(
        Plate(weight = 20.0, thickness = 20.0),
        Plate(weight = 20.0, thickness = 20.0),
        Plate(weight = 10.0, thickness = 15.0),
        Plate(weight = 10.0, thickness = 15.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 5.0, thickness = 10.0),
        Plate(weight = 2.5, thickness = 5.0),
        Plate(weight = 2.5, thickness = 5.0),
        Plate(weight = 2.5, thickness = 5.0),
        Plate(weight = 2.5, thickness = 5.0),
        Plate(weight = 1.25, thickness = 3.0),
        Plate(weight = 1.25, thickness = 3.0),
        Plate(weight = 0.5, thickness = 2.0),
        Plate(weight = 0.5, thickness = 2.0),
    )

    fun createChangeScenario(context: Context): BarbellPlatesGuideScenario =
        createScenario(context, targetWeightKg = TARGET_WEIGHT_KG)

    fun createAlreadyLoadedScenario(context: Context): BarbellPlatesGuideScenario =
        createScenario(context, targetWeightKg = START_WEIGHT_KG)

    /**
     * Builds the real loaded-plate picker state: one work exercise with three sets, where the
     * production calculator produces every starting configuration that can route through all
     * remaining targets. The current UI state carries the compact route, while [PICKER_DENSE_PLATES]
     * is available as a long, selectable alternative.
     */
    fun createLoadedPlatePickerScenario(context: Context): BarbellPlatesGuideScenario {
        require(abs(PICKER_BAR_WEIGHT_KG + (PICKER_CURRENT_PLATES.sum() * 2) - PICKER_START_WEIGHT_KG) < 1e-9) {
            "Picker current plates must physically total $PICKER_START_WEIGHT_KG kg"
        }
        require(abs(PICKER_BAR_WEIGHT_KG + (PICKER_DENSE_PLATES.sum() * 2) - PICKER_START_WEIGHT_KG) < 1e-9) {
            "Picker dense plates must physically total $PICKER_START_WEIGHT_KG kg"
        }
        val equipment = Barbell(
            id = PICKER_EQUIPMENT_ID,
            name = "20 kg Power Barbell",
            availablePlates = PICKER_AVAILABLE_PLATES,
            sleeveLength = 400,
            barWeight = PICKER_BAR_WEIGHT_KG,
        )
        val weightSets = PICKER_TARGET_WEIGHTS_KG.mapIndexed { index, targetWeight ->
            WeightSet(
                id = PICKER_SET_IDS[index],
                reps = 5,
                weight = targetWeight,
            )
        }
        val exercise = Exercise(
            id = PICKER_EXERCISE_ID,
            enabled = true,
            name = "Barbell Loaded Plate Picker",
            notes = "",
            sets = weightSets,
            exerciseType = ExerciseType.WEIGHT,
            minReps = 5,
            maxReps = 5,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = equipment.id,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = ProgressionMode.OFF,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
        )

        val routeOptions = PlateCalculator.calculateStartingPlateRouteOptions(
            availablePlates = PICKER_AVAILABLE_PLATES.map { it.weight },
            startingWeight = PICKER_START_WEIGHT_KG,
            targetWeights = PICKER_TARGET_WEIGHTS_KG,
            barWeight = equipment.barWeight,
        )
        require(routeOptions.size > 1) {
            "Picker scenario requires multiple loaded-plate route options, got ${routeOptions.size}"
        }
        val currentRoute = routeOptions.firstOrNull {
            it.startingPlates == PICKER_CURRENT_PLATES.sortedDescending()
        } ?: error("Production routes must include the compact ${PICKER_CURRENT_PLATES} stack")
        val denseRoute = routeOptions.firstOrNull {
            it.startingPlates == PICKER_DENSE_PLATES.sortedDescending()
        } ?: error("Production routes must include the dense ${PICKER_DENSE_PLATES} stack")
        require(denseRoute.startingPlates.size >= 8) {
            "Dense route must remain a long configuration, got ${denseRoute.startingPlates}"
        }

        val workoutStates = PICKER_TARGET_WEIGHTS_KG.mapIndexed { index, targetWeight ->
            WorkoutState.Set(
                exerciseId = exercise.id,
                set = weightSets[index],
                setIndex = index.toUInt(),
                previousSetData = null,
                currentSetDataState = mutableStateOf(
                    WeightSetData(
                        actualReps = weightSets[index].reps,
                        actualWeight = targetWeight,
                        volume = targetWeight * weightSets[index].reps,
                    )
                ),
                hasNoHistory = false,
                skipped = false,
                currentBodyWeight = 75.0,
                plateChangeResult = currentRoute.plateChangeResults[index],
                streak = 0,
                progressionState = null,
                isWarmupSet = false,
                equipmentId = equipment.id,
            )
        }
        val viewModel = createViewModel(
            exercise = exercise,
            equipment = equipment,
            workoutStates = workoutStates,
        )

        val productionRouteOptions = viewModel.getLoadedPlateRouteOptionsForCurrentSet()
        require(productionRouteOptions.map { it.startingPlates } == routeOptions.map { it.startingPlates }) {
            "ViewModel route options must match the production calculator routes"
        }
        val barOnlyLabel = context.getString(R.string.page_plates_bar_only)
        val optionLabels = productionRouteOptions.map { option ->
            formatPlateConfigurationLabel(option.startingPlates, barOnlyLabel)
        }
        val denseLabel = formatPlateConfigurationLabel(denseRoute.startingPlates, barOnlyLabel)
        val currentLabel = formatPlateConfigurationLabel(currentRoute.startingPlates, barOnlyLabel)
        require(optionLabels.count { it == denseLabel } == 1) {
            "Dense configuration label must be unique in the picker, got $optionLabels"
        }

        return BarbellPlatesGuideScenario(
            context = context.applicationContext,
            viewModel = viewModel,
            state = workoutStates.first(),
            equipment = equipment,
            formattedTargetWeight = equipment.formatWeight(PICKER_START_WEIGHT_KG),
            expectedStepCount = navigablePlateUiSteps(currentRoute.plateChangeResults.first()).size,
            loadedPickerOptionLabels = optionLabels,
            loadedPickerDenseOptionLabel = denseLabel,
            loadedPickerDensePlates = denseRoute.startingPlates,
            loadedPickerCurrentOptionLabel = currentLabel,
            followViewModelState = true,
        )
    }

    private fun createScenario(
        context: Context,
        targetWeightKg: Double,
    ): BarbellPlatesGuideScenario {
        require(abs(BAR_WEIGHT_KG + (STARTING_PLATES.sum() * 2) - START_WEIGHT_KG) < 1e-9) {
            "Starting plates must physically total ${START_WEIGHT_KG} kg with a ${BAR_WEIGHT_KG} kg bar"
        }
        require(abs(BAR_WEIGHT_KG + (TARGET_PLATES.sum() * 2) - TARGET_WEIGHT_KG) < 1e-9) {
            "Target plates must physically total ${TARGET_WEIGHT_KG} kg with a ${BAR_WEIGHT_KG} kg bar"
        }
        val equipment = Barbell(
            id = EQUIPMENT_ID,
            name = "9 kg Technique Barbell",
            availablePlates = AVAILABLE_PLATES,
            sleeveLength = 200,
            barWeight = BAR_WEIGHT_KG,
        )
        val plateChangeResult = PlateCalculator.calculatePlateChanges(
            availablePlates = AVAILABLE_PLATES.map { it.weight },
            sets = listOf(targetWeightKg),
            barWeight = equipment.barWeight,
            initialPlates = STARTING_PLATES,
        ).single()
        require(plateChangeResult.previousPlates.sortedDescending() == STARTING_PLATES.sortedDescending()) {
            "Fixture must start from the 100.00 kg plate stack, got ${plateChangeResult.previousPlates}"
        }
        val expectedTargetPlates = if (abs(targetWeightKg - START_WEIGHT_KG) < 1e-9) {
            STARTING_PLATES
        } else {
            TARGET_PLATES
        }
        require(plateChangeResult.currentPlates.sortedDescending() == expectedTargetPlates.sortedDescending()) {
            "Calculator must reach the ${equipment.formatWeight(targetWeightKg)} kg plate stack, " +
                "got ${plateChangeResult.currentPlates}"
        }
        val expectedUiSteps = navigablePlateUiSteps(plateChangeResult)
        if (abs(targetWeightKg - START_WEIGHT_KG) < 1e-9) {
            require(expectedUiSteps.isEmpty()) {
                "An already-loaded 100.00 kg barbell must have no plate-change steps"
            }
        } else {
            require(
                expectedUiSteps == listOf(
                    PlateUiStep(
                        action = PlateCalculator.Companion.Action.REMOVE,
                        weights = listOf(0.5, 5.0),
                    ),
                    PlateUiStep(
                        action = PlateCalculator.Companion.Action.ADD,
                        weights = listOf(2.5, 1.25, 0.5),
                    ),
                )
            ) {
                "Expected the production 100.00 -> 97.50 kg guide to expose two steps, got $expectedUiSteps"
            }
        }

        val weightSet = WeightSet(
            id = SET_ID,
            reps = 5,
            weight = targetWeightKg,
        )
        val exercise = Exercise(
            id = EXERCISE_ID,
            enabled = true,
            name = "Barbell Plates Guide",
            notes = "",
            sets = listOf(weightSet),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 5,
            maxReps = 5,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = equipment.id,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = ProgressionMode.OFF,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
        )
        val workoutState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = weightSet,
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(
                WeightSetData(
                    actualReps = weightSet.reps,
                    actualWeight = targetWeightKg,
                    volume = targetWeightKg * weightSet.reps,
                )
            ),
            hasNoHistory = true,
            skipped = false,
            currentBodyWeight = 75.0,
            plateChangeResult = plateChangeResult,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = equipment.id,
        )

        val viewModel = createViewModel(
            exercise = exercise,
            equipment = equipment,
            workoutStates = listOf(workoutState),
        )

        val loadedRouteOptions = viewModel.getLoadedPlateRouteOptionsForCurrentSet()
        require(loadedRouteOptions.any { it.startingPlates == STARTING_PLATES.sortedDescending() }) {
            "Production loaded-route calculation did not include the 100.00 kg starting stack: " +
                loadedRouteOptions.map { it.startingPlates }
        }

        return BarbellPlatesGuideScenario(
            context = context.applicationContext,
            viewModel = viewModel,
            state = workoutState,
            equipment = equipment,
            formattedTargetWeight = equipment.formatWeight(targetWeightKg),
            expectedStepCount = expectedUiSteps.size,
        )
    }

    private fun createViewModel(
        exercise: Exercise,
        equipment: Barbell,
        workoutStates: List<WorkoutState.Set>,
    ): AppViewModel {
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
                states = workoutStates,
                startIndex = 0,
            ),
        )
        setCurrentWorkoutState(viewModel, workoutStates.first())
        return viewModel
    }
}

data class BarbellPlatesGuideScenario(
    val context: Context,
    val viewModel: AppViewModel,
    val state: WorkoutState.Set,
    val equipment: Barbell,
    val formattedTargetWeight: String,
    val expectedStepCount: Int,
    val loadedPickerOptionLabels: List<String> = emptyList(),
    val loadedPickerDenseOptionLabel: String? = null,
    val loadedPickerDensePlates: List<Double> = emptyList(),
    val loadedPickerCurrentOptionLabel: String? = null,
    /**
     * When true the page renders the production [AppViewModel.workoutState] flow, so selecting a
     * loaded configuration is reflected in the rendered plate stack. Step-guide scenarios keep
     * the deterministic fixture state.
     */
    val followViewModelState: Boolean = false,
)

@Composable
fun BarbellPlatesGuideFixtureContent(
    fixture: BarbellPlatesGuideScenario,
    modifier: Modifier = Modifier,
) {
    MyWorkoutAssistantTheme {
        val context = LocalContext.current
        val observedState by fixture.viewModel.workoutState.collectAsState()
        val displayedState = if (fixture.followViewModelState) {
            observedState as? WorkoutState.Set ?: fixture.state
        } else {
            fixture.state
        }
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
            // Match the production plates page's top inset and bottom indicator spacing.
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(
                        top = WorkoutPagerPageSafeAreaPadding.calculateTopPadding(),
                        bottom = WorkoutPagerLayoutTokens.BottomIndicatorSpacing,
                    )
                    .clipToBounds()
            ) {
                PlatesPage(
                    updatedState = displayedState,
                    equipment = fixture.equipment,
                    hapticsViewModel = hapticsViewModel,
                    viewModel = fixture.viewModel,
                )
            }
        }
    }
}
