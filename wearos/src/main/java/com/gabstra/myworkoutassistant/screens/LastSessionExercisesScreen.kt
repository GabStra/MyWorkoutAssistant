package com.gabstra.myworkoutassistant.screens

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ButtonWithText
import com.gabstra.myworkoutassistant.composables.FullScreenLoadingIndicator
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.buildExercisesPageItems
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.isSetDataValid
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull
import java.time.LocalDate
import java.util.UUID

private const val LAST_SESSION_HYDRATION_TIMEOUT_MS = 20_000L

/**
 * Read-only exercise page for the most recent completed prior session of the selected workout.
 *
 * The page reuses the production [ExercisesPage] and its rows, but feeds a transient view model
 * whose states are overwritten with the stored [SetHistory] rows. Starting that model creates a
 * normal state machine for the recorded workout version; it is never persisted and is discarded
 * with the destination.
 */
@Composable
fun LastSessionExercisesScreen(
    navController: NavController,
    sourceViewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
) {
    val context = LocalContext.current
    val selectedWorkoutId by sourceViewModel.selectedWorkoutId
    val previewViewModel: AppViewModel = viewModel(
        key = "last-session-exercises-${selectedWorkoutId ?: "none"}"
    )
    val workoutState by previewViewModel.workoutState.collectAsState()

    var isLoading by remember(selectedWorkoutId) { mutableStateOf(true) }
    var isEmpty by remember(selectedWorkoutId) { mutableStateOf(false) }
    var selectedExercise by remember(selectedWorkoutId) { mutableStateOf<Exercise?>(null) }
    var selectedRestPageId by remember(selectedWorkoutId) { mutableStateOf<UUID?>(null) }
    var includedExerciseIds by remember(selectedWorkoutId) { mutableStateOf<Set<UUID>?>(null) }

    BackHandler(true) {
        navController.popBackStack()
    }

    LaunchedEffect(selectedWorkoutId) {
        isLoading = true
        isEmpty = false
        selectedExercise = null
        selectedRestPageId = null
        includedExerciseIds = null

        val workoutId = selectedWorkoutId
        val workoutStore = sourceViewModel.workoutStore
        val currentWorkout = workoutId?.let { id -> workoutStore.workouts.firstOrNull { it.id == id } }
        if (currentWorkout == null) {
            isLoading = false
            isEmpty = true
            return@LaunchedEffect
        }

        val session = sourceViewModel.loadLastCompletedSessionSnapshot(currentWorkout.globalId)
        if (session == null || session.setHistories.isEmpty()) {
            isLoading = false
            isEmpty = true
            return@LaunchedEffect
        }

        val recordedWorkout = resolveLastSessionWorkout(
            history = session.history,
            workouts = workoutStore.workouts,
            currentWorkout = currentWorkout,
        )

        previewViewModel.initApplicationContext(context.applicationContext)
        previewViewModel.initExerciseHistoryDao(context)
        previewViewModel.initRestHistoryDao(context)
        previewViewModel.initWorkoutHistoryDao(context)
        previewViewModel.initWorkoutScheduleDao(context)
        previewViewModel.initWorkoutRecordDao(context)
        previewViewModel.initExerciseInfoDao(context)
        previewViewModel.initExerciseSessionProgressionDao(context)
        previewViewModel.updateWorkoutStore(workoutStore.withStartableWorkout(recordedWorkout))
        previewViewModel.setSelectedWorkoutId(recordedWorkout.id)

        if (!previewViewModel.workoutStartReadiness().isReady) {
            isLoading = false
            isEmpty = true
            return@LaunchedEffect
        }

        if (!previewViewModel.startWorkout()) {
            isLoading = false
            isEmpty = true
            return@LaunchedEffect
        }
        previewViewModel.setWorkoutNotificationSuppressed(true)

        // Hydration performs the history/progression reads before publishing the state machine.
        withTimeoutOrNull(LAST_SESSION_HYDRATION_TIMEOUT_MS) {
            previewViewModel.isSessionHydrationInFlightFlow.first { inFlight -> !inFlight }
        }

        applyExerciseDisplayNames(previewViewModel, session.setHistories)
        val appliedAnySet = applyHistoricalSetData(previewViewModel, session.setHistories)
        val recordedExerciseIds = session.setHistories.mapNotNull { it.exerciseId }.toSet()
        val firstExercise = buildExercisesPageItems(previewViewModel)
            .firstOrNull { it.representativeExercise.id in recordedExerciseIds }
            ?.representativeExercise
        if (!appliedAnySet || firstExercise == null) {
            isLoading = false
            isEmpty = true
            return@LaunchedEffect
        }

        includedExerciseIds = recordedExerciseIds
        selectedExercise = firstExercise
        isLoading = false
    }

    when {
        isLoading -> FullScreenLoadingIndicator(
            text = stringResource(R.string.wear_last_session_loading)
        )

        isEmpty -> LastSessionEmptyState(
            onBack = { navController.popBackStack() }
        )

        else -> {
            val exercise = selectedExercise
            if (exercise == null) {
                FullScreenLoadingIndicator(
                    text = stringResource(R.string.wear_last_session_loading)
                )
            } else {
                LastSessionExercisesContent(
                    selectedExercise = exercise,
                    selectedRestPageId = selectedRestPageId,
                    workoutState = workoutState,
                    viewModel = previewViewModel,
                    hapticsViewModel = hapticsViewModel,
                    includedExerciseIds = includedExerciseIds,
                    onPageSelected = { exerciseSelection, restPageId ->
                        selectedExercise = exerciseSelection
                        selectedRestPageId = restPageId
                    },
                )
            }
        }
    }
}

@Composable
internal fun LastSessionExercisesContent(
    selectedExercise: Exercise,
    selectedRestPageId: UUID?,
    workoutState: WorkoutState,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    includedExerciseIds: Set<UUID>?,
    onPageSelected: (Exercise, UUID?) -> Unit,
) {
    ExercisesPage(
        selectedExercise = selectedExercise,
        selectedRestPageId = selectedRestPageId,
        workoutState = workoutState,
        viewModel = viewModel,
        hapticsViewModel = hapticsViewModel,
        currentExercise = selectedExercise,
        showAllAsCompleted = true,
        includedExerciseIds = includedExerciseIds,
        onPageSelected = onPageSelected,
    )
}

@Composable
private fun LastSessionEmptyState(onBack: () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(
            text = stringResource(R.string.wear_last_session_empty),
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onBackground,
            textAlign = TextAlign.Center,
        )
        Spacer(modifier = Modifier.height(12.dp))
        ButtonWithText(
            text = stringResource(R.string.wear_back),
            onClick = onBack,
        )
    }
}

/**
 * Replaces the transient session machine's prescribed values with the values actually stored for
 * the prior session. Rest rows are matched by id; exercise set rows are matched by id first and
 * then by execution order when a newer version changed set ids.
 */
internal fun applyHistoricalSetData(
    viewModel: AppViewModel,
    histories: List<SetHistory>,
): Boolean {
    val historiesByExercise = histories
        .filter { it.exerciseId != null }
        .groupBy { it.exerciseId!! }
    var appliedAny = false

    viewModel.exercisesById.keys.forEach { exerciseId ->
        val states = viewModel.getStatesForExercise(exerciseId)
            .filterIsInstance<WorkoutState.Set>()
            .distinctBy { it.set.id }
        if (states.isEmpty()) return@forEach

        val assignments = matchSetHistoriesToStates(
            exerciseId = exerciseId,
            orderedSetIds = states.map { it.set.id },
            histories = historiesByExercise[exerciseId].orEmpty(),
        )
        if (assignments.isEmpty()) return@forEach

        states.forEach { state ->
            val history = assignments[state.set.id] ?: return@forEach
            if (!isSetDataValid(state.set, history.setData)) return@forEach
            state.currentSetDataState.value = history.setData
            state.hasBeenExecuted = true
            state.skipped = history.skipped
            state.startTime = history.startTime
            appliedAny = true
        }
    }

    val restHistoriesBySetId = histories
        .filter { it.setData is RestSetData }
        .associateBy { it.setId }
    viewModel.allWorkoutStates
        .filterIsInstance<WorkoutState.Rest>()
        .forEach { state ->
            val history = restHistoriesBySetId[state.set.id] ?: return@forEach
            state.currentSetDataState.value = history.setData
            state.startTime = history.startTime
            appliedAny = true
        }

    return appliedAny
}

/**
 * Applies a recorded substitution name (when present) to the transient view model's exercise maps.
 * The stored snapshot wins; otherwise the name from the recorded workout version is kept.
 */
internal fun applyExerciseDisplayNames(
    viewModel: AppViewModel,
    histories: List<SetHistory>,
) {
    if (histories.isEmpty()) return
    val historiesByExercise = histories
        .filter { it.exerciseId != null }
        .groupBy { it.exerciseId!! }
    val renamedById = viewModel.exercisesById.mapValues { (exerciseId, exercise) ->
        val displayName = resolveExerciseDisplayName(
            exercise = exercise,
            historiesForExercise = historiesByExercise[exerciseId].orEmpty(),
        )
        if (displayName == exercise.name) exercise else exercise.copy(name = displayName)
    }
    viewModel.exercisesById = renamedById
    viewModel.exercisesBySupersetId = viewModel.exercisesBySupersetId.mapValues { (_, exercises) ->
        exercises.map { exercise -> renamedById[exercise.id] ?: exercise }
    }
}

private fun buildLastSessionPreviewFixture(): Pair<AppViewModel, Exercise> {
    val exerciseId = UUID.fromString("76000000-0000-0000-0000-000000000001")
    val firstSet = WeightSet(
        id = UUID.fromString("76000000-0000-0000-0000-000000000011"),
        reps = 8,
        weight = 82.5,
        subCategory = SetSubCategory.WorkSet,
    )
    val secondSet = WeightSet(
        id = UUID.fromString("76000000-0000-0000-0000-000000000012"),
        reps = 9,
        weight = 82.5,
        subCategory = SetSubCategory.WorkSet,
    )
    val exercise = Exercise(
        id = exerciseId,
        enabled = true,
        name = "Bench Press",
        notes = "",
        sets = listOf(firstSet, secondSet),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
    )
    val workout = Workout(
        id = UUID.fromString("76000000-0000-0000-0000-000000000001"),
        name = "Last session preview",
        description = "",
        workoutComponents = listOf(exercise),
        order = 0,
        enabled = true,
        heartRateSource = HeartRateSource.WATCH_SENSOR,
        creationDate = LocalDate.of(2026, 11, 1),
        isActive = true,
        globalId = UUID.fromString("76000000-0000-0000-0000-000000000002"),
        type = 0,
    )
    val firstState = WorkoutState.Set(
        exerciseId = exerciseId,
        set = firstSet,
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 8, actualWeight = 82.5, volume = 82.5 * 8)
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 75.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null,
        hasBeenExecuted = true,
    )
    val secondState = firstState.copy(
        set = secondSet,
        setIndex = 1u,
        currentSetDataState = androidx.compose.runtime.mutableStateOf(
            WeightSetData(actualReps = 9, actualWeight = 82.5, volume = 82.5 * 9)
        ),
    )
    val viewModel = AppViewModel()
    viewModel.exercisesById = mapOf(exerciseId to exercise)
    viewModel.workoutStore = WorkoutStore(
        workouts = listOf(workout),
        birthDateYear = 1990,
        weightKg = 75.0,
        progressionPercentageAmount = 0.0,
    )
    viewModel.lastSessionWorkout = workout
    setFieldValue(
        viewModel,
        "stateMachine",
        createPreviewWorkoutStateMachine(listOf(firstState, secondState)),
    )
    setCurrentWorkoutState(viewModel, firstState)
    return viewModel to exercise
}

@Preview(
    name = "Last session exercise page [Watch4 40mm]",
    group = "LastSessionExercises",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Last session exercise page [Watch7 44mm]",
    group = "LastSessionExercises",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun LastSessionExercisesPreview() {
    val context = LocalContext.current
    val (viewModel, exercise) = remember { buildLastSessionPreviewFixture() }
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }
    val workoutState by viewModel.workoutState.collectAsState()
    MyWorkoutAssistantTheme {
        ExercisesPage(
            selectedExercise = exercise,
            selectedRestPageId = null,
            workoutState = workoutState,
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            currentExercise = exercise,
            showAllAsCompleted = true,
            includedExerciseIds = setOf(exercise.id),
            onPageSelected = { _, _ -> },
        )
    }
}

@Preview(
    name = "Last session empty [Watch4 40mm]",
    group = "LastSessionExercises",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Last session empty [Watch7 44mm]",
    group = "LastSessionExercises",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun LastSessionEmptyStatePreview() {
    MyWorkoutAssistantTheme {
        LastSessionEmptyState(onBack = {})
    }
}
